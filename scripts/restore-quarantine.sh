#!/usr/bin/env bash
# Restore one backup run into the network-isolated quarantine stack and verify it.
#
#   bash scripts/restore-quarantine.sh --dump <dir>/alter3d_prod_online_<stamp>.dump \
#        --media <dir>/alter3d_prod_media_2am_<stamp>.tar.gz [--db alter3d_prod] [--login admin]
#
# Run as the non-root deployment user, normally on files produced by
# backup-split-online.ps1 -FetchOffsite (each needs its .sha256). Creates only
# alter3d_odoo_quarantine_* volumes and networks and refuses to run while they exist.
# Asks for the Odoo password in use at backup time (--password-stdin reads it from stdin).
# Prints QUARANTINE_RESTORE_VERIFIED_OK only after every check passes.
set -Eeuo pipefail

die() { printf 'QUARANTINE_REFUSED: %s\n' "$*" >&2; exit 2; }

DB=alter3d_prod
LOGIN=admin
PASSWORD_STDIN=0
DUMP=""
MEDIA=""
while [ $# -gt 0 ]; do
  case "$1" in
    --dump) [[ $# -ge 2 ]] || die "missing value for $1"; DUMP="$2"; shift 2 ;;
    --media) [[ $# -ge 2 ]] || die "missing value for $1"; MEDIA="$2"; shift 2 ;;
    --db) [[ $# -ge 2 ]] || die "missing value for $1"; DB="$2"; shift 2 ;;
    --login) [[ $# -ge 2 ]] || die "missing value for $1"; LOGIN="$2"; shift 2 ;;
    --password-stdin) PASSWORD_STDIN=1; shift ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) die "unknown argument: $1" ;;
  esac
done

[ "$(id -u)" -ne 0 ] || die "run as the non-root deployment user, without sudo"
for tool in docker pwsh python3 openssl sha256sum realpath; do
  command -v "$tool" >/dev/null || die "missing tool: $tool"
done
[[ "$DB" =~ ^[A-Za-z0-9_]+$ ]] || die "invalid database name"
[ -n "$DUMP" ] && [ -n "$MEDIA" ] || die "--dump and --media are required"
DUMP="$(realpath -e -- "$DUMP")" || die "dump file not found"
MEDIA="$(realpath -e -- "$MEDIA")" || die "media archive not found"
[[ "$(basename "$DUMP")" == "${DB}"_online_*.dump ]] || die "dump name must be ${DB}_online_<stamp>.dump"
[[ "$(basename "$MEDIA")" == "${DB}"_media_2am_*.tar.gz ]] || die "media name must be ${DB}_media_2am_<stamp>.tar.gz"
for artifact in "$DUMP" "$MEDIA"; do
  [ -f "$artifact.sha256" ] || die "missing checksum file $artifact.sha256"
  ( cd "$(dirname "$artifact")" && sha256sum -c --quiet "$(basename "$artifact").sha256" ) \
    || die "checksum mismatch for $artifact"
done
cd "$(dirname "$0")/.."

VOLUMES="$(docker volume ls --format '{{.Name}}')" || die "cannot list Docker volumes"
if grep -Eqx 'alter3d_odoo_quarantine_(pgdata|filestore)' <<<"$VOLUMES"; then
  die "quarantine volumes already exist; remove them first: docker compose --env-file runtime/quarantine/quarantine.env -f compose.quarantine.yaml --profile view down -v"
fi

PORT="${QUARANTINE_HTTP_PORT:-38069}"
[[ "$PORT" =~ ^[0-9]{2,5}$ ]] || die "QUARANTINE_HTTP_PORT must be a port number"
if [ "$PASSWORD_STDIN" = 1 ]; then
  IFS= read -r LOGIN_PASSWORD || die "no password on stdin"
else
  [ -t 0 ] || die "no terminal for the password prompt (use --password-stdin)"
  IFS= read -rsp "Odoo password of '$LOGIN' at backup time: " LOGIN_PASSWORD
  echo
fi
[ -n "$LOGIN_PASSWORD" ] || die "empty password"

Q=runtime/quarantine
mkdir -p "$Q"
chmod 700 "$Q"
secret() { openssl rand -hex 24; }
(
  umask 077
  {
    echo "POSTGRES_USER=alter3d_pg_admin"
    echo "POSTGRES_PASSWORD=$(secret)"
    echo "POSTGRES_DB=postgres"
    echo "ODOO_DB_USER=alter3d_odoo"
    echo "ODOO_DB_PASSWORD=$(secret)"
    echo "ODOO_PROD_DB=$DB"
    echo "ODOO_ADMIN_PASSWD=$(secret)"
    echo "EVOLUTION_DB_USER=alter3d_evolution"
    echo "EVOLUTION_DB_PASSWORD=$(secret)"
    echo "EVOLUTION_PROD_DB=alter3d_evolution"
    echo "QUARANTINE_HTTP_PORT=$PORT"
  } > "$Q/quarantine.env"
)
DC=(docker compose --env-file "$Q/quarantine.env" -f compose.quarantine.yaml)
STAGE=render
trap 'rc=$?; if [ "$rc" != 0 ]; then printf "QUARANTINE_RESTORE_FAILED at stage %s (exit %s). The copy has no network route. Inspect it or remove it with:\n  docker compose --env-file %s -f compose.quarantine.yaml --profile view down -v\n" "$STAGE" "$rc" "$Q/quarantine.env" >&2; fi' EXIT
stage() { STAGE="$1"; printf '== quarantine: %s\n' "$1"; }

stage render
pwsh -NoProfile -File scripts/render-prod-config.ps1 -EnvFilePath "$Q/quarantine.env" \
  -TemplatePath config/odoo.quarantine.conf.template -OutPath "$Q/odoo.conf"
# Readable by the Odoo user inside the container; the 0700 folder keeps other host users out.
chmod 0644 "$Q/odoo.conf"

stage postgres
"${DC[@]}" up -d --wait postgres
for _ in $(seq 1 60); do
  LOGS="$("${DC[@]}" logs postgres 2>&1)"
  grep -q '\[M1-OK\]' <<<"$LOGS" && "${DC[@]}" exec -T postgres pg_isready -q -h 127.0.0.1 && break
  sleep 2
done
grep -q '\[M1-OK\]' <<<"$LOGS"
"${DC[@]}" exec -T postgres pg_isready -q -h 127.0.0.1

stage database
psql_admin() { "${DC[@]}" exec -T postgres psql -U alter3d_pg_admin -v ON_ERROR_STOP=1 "$@"; }
psql_admin -d postgres -qc "DROP DATABASE IF EXISTS ${DB};"
psql_admin -d postgres -qc "CREATE DATABASE ${DB} OWNER alter3d_odoo;"
psql_admin -d postgres -qc "REVOKE ALL ON DATABASE ${DB} FROM PUBLIC, alter3d_evolution; GRANT CONNECT, TEMPORARY ON DATABASE ${DB} TO alter3d_odoo;"
"${DC[@]}" cp "$DUMP" postgres:/tmp/alter3d_restore.dump
"${DC[@]}" exec -T postgres pg_restore -U alter3d_pg_admin -d "$DB" --no-owner --role=alter3d_odoo --exit-on-error /tmp/alter3d_restore.dump
"${DC[@]}" exec -T postgres rm -f /tmp/alter3d_restore.dump
WRONG_OWNERS="$(psql_admin -d "$DB" -tAc "SELECT count(*) FROM pg_tables WHERE schemaname = 'public' AND tableowner <> 'alter3d_odoo';")"
TABLES="$(psql_admin -d "$DB" -tAc "SELECT count(*) FROM pg_tables WHERE schemaname = 'public';")"
echo "DATABASE_RESTORED tables=$TABLES not_owned_by_alter3d_odoo=$WRONG_OWNERS"
[ "$WRONG_OWNERS" = 0 ] && [ "$TABLES" -gt 0 ]

stage filestore
"${DC[@]}" run --rm --no-deps -T --entrypoint true odoo
docker run --rm --network none \
  -v alter3d_odoo_quarantine_filestore:/target -v "$(dirname "$MEDIA"):/in:ro" \
  postgres:16@sha256:3950ad7c3148ca2175ef1b6c36c9efbf78957ae8fbe8b3a5d7c35af50500382f \
  sh -c 'rm -rf /target/filestore /target/sessions && tar -xzf "/in/$1" -C /target && rm -rf /target/sessions && test -d "/target/filestore/$2" && echo "FILESTORE_RESTORED files=$(find "/target/filestore/$2" -type f | wc -l)"' \
  sh "$(basename "$MEDIA")" "$DB"

stage neutralize
[ "$(docker network inspect --format '{{.Internal}}' alter3d_odoo_quarantine_net)" = true ]
"${DC[@]}" run --rm --no-deps -T --entrypoint odoo odoo neutralize -c /etc/odoo/odoo.conf -d "$DB"
OUTPUT="$("${DC[@]}" run --rm --no-deps -T --entrypoint odoo odoo shell -c /etc/odoo/odoo.conf -d "$DB" --no-http \
  < scripts/quarantine_apply_and_verify.py 2>&1)" || { tail -40 <<<"$OUTPUT"; false; }
grep -E '^(QUARANTINE|ACTIVE_|WHATSAPP|COURIERS|AI_|VOICE_|SOCIAL_|COD_|PIXEL_|ATTACHMENTS)' <<<"$OUTPUT" || true
grep -qx 'QUARANTINE_CHECKS_OK' <<<"$OUTPUT" || { tail -40 <<<"$OUTPUT"; false; }

stage start
"${DC[@]}" up -d --wait --wait-timeout 300 odoo
GW_IP="$(docker network inspect --format '{{range .IPAM.Config}}{{println .Gateway}}{{end}}' alter3d_odoo_quarantine_net | awk 'NF {print; exit}')"
"${DC[@]}" exec -T -e QUARANTINE_GW_IP="$GW_IP" odoo python3 - <<'PY'
import os
import socket
import sys

for target in (('1.1.1.1', 443), ('8.8.8.8', 53)):
    try:
        socket.create_connection(target, timeout=4).close()
        print(f'EGRESS_OPEN {target}')
        sys.exit(1)
    except OSError:
        pass

gw_ip = (os.environ.get('QUARANTINE_GW_IP') or '').strip()
if not gw_ip:
    print('MISSING_QUARANTINE_GATEWAY_IP')
    sys.exit(1)
for port in (22, 80, 443, 25433, 28069):
    try:
        socket.create_connection((gw_ip, port), timeout=2).close()
        print(f'GATEWAY_PORT_OPEN {(gw_ip, port)}')
        sys.exit(1)
    except OSError:
        pass

try:
    socket.getaddrinfo('example.com', 443)
    print('EGRESS_DNS_RESOLVES example.com')
    sys.exit(1)
except OSError:
    print(f'EGRESS_BLOCKED gateway={gw_ip}')
PY

stage login
"${DC[@]}" --profile view up -d --wait view
URL="http://127.0.0.1:$PORT"
python3 scripts/check_prod_login.py --url "$URL" --db "$DB" --login admin --expect refused --initial-password
printf '%s\n' "$LOGIN_PASSWORD" |
  python3 scripts/check_prod_login.py --url "$URL" --db "$DB" --login "$LOGIN" --expect accepted --password-stdin
unset LOGIN_PASSWORD

stage done
echo "QUARANTINE_RESTORE_VERIFIED_OK db=$DB view=$URL"
echo "Inspect through an SSH tunnel: ssh -N -L $PORT:127.0.0.1:$PORT <user>@<server>"
echo "Remove when done: docker compose --env-file $Q/quarantine.env -f compose.quarantine.yaml --profile view down -v"
