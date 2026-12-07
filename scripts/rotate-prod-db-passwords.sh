#!/usr/bin/env bash
# Rotate the production PostgreSQL application passwords to the values now in .env.
#
#   bash scripts/rotate-prod-db-passwords.sh [--login admin] [--password-stdin]
#
# Run on the VPS as the non-root deployment user after editing ODOO_DB_PASSWORD,
# EVOLUTION_DB_PASSWORD and EVOLUTION_DATABASE_URI in .env (a value containing $ goes in
# single quotes; percent-encode $ as %24 inside the URI). Everything that can refuse (sudo,
# .env syntax, the dedicated group and file permissions, Compose agreement, your Odoo
# password) runs before the role script, and nothing after it needs sudo or input. If it
# stops after that point, fix the cause and run it again: every step is repeatable.
# ROTATION_VERIFIED_OK prints only after Odoo is healthy, the new database passwords work
# and an Odoo login succeeds. If the SSH session drops, the current step finishes first.
set -Eeuo pipefail

LOGIN=admin
PASSWORD_STDIN=0
while [ $# -gt 0 ]; do
  case "$1" in
    --login) [[ $# -ge 2 ]] || { echo "ROTATION_REFUSED: missing value for $1" >&2; exit 2; }; LOGIN="$2"; shift 2 ;;
    --password-stdin) PASSWORD_STDIN=1; shift ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "ROTATION_REFUSED: unknown argument: $1" >&2; exit 2 ;;
  esac
done

cd "$(dirname "$0")/.."
umask 077
DC=(docker compose -f compose.prod.yaml)
CONF=runtime/config/odoo.prod.conf
PREFLIGHT="$CONF.preflight"
LOG=runtime/logs/rotate-prod-db-passwords.log
mkdir -p runtime/logs
STAGE=preflight
CHANGED=0
DONE=0

# Stage lines go to the log first, so they survive a dropped SSH session.
note() {
  printf '%s stage=%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$STAGE" "$*" >>"$LOG" 2>/dev/null || true
  printf '%s\n' "$*" 2>/dev/null || true
}
stage() { STAGE="$1"; note "== rotation: $1"; }
refuse() { note "ROTATION_REFUSED: $*"; exit 2; }
check_permissions() {
  local output
  output="$(bash scripts/check-prod-permissions.sh "$@" 2>&1)" || { note "$output"; return 1; }
  note "$output"
}
on_exit() {
  local rc=$?
  trap - EXIT
  rm -f "$PREFLIGHT" || true
  if [ "$DONE" != 1 ]; then
    if [ "$CHANGED" = 1 ]; then
      note "ROTATION_INCOMPLETE (exit $rc) at stage $STAGE: database passwords may already have changed, so Odoo may be unable to connect. Fix the cause, then run this script again."
    else
      note "ROTATION_ABORTED (exit $rc) at stage $STAGE: no database password was changed."
    fi
  fi
  exit "$rc"
}
trap on_exit EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

stage preflight
[ "$(id -u)" -ne 0 ] || refuse "run as the non-root deployment user, without sudo"
for tool in docker pwsh python3 sudo curl flock stat find getent; do
  command -v "$tool" >/dev/null || refuse "missing tool: $tool"
done
[ -f .env ] || refuse ".env is missing"
[ -f "$CONF" ] || refuse "$CONF is missing (run the first installation first)"
exec 9>runtime/config/.rotation.lock
if ! flock -n 9; then
  # A run whose SSH session dropped finishes its current step first; leave its files alone.
  trap - EXIT
  note "ROTATION_REFUSED: another rotation is still running. Wait for it to finish, read $LOG, then run this again."
  exit 2
fi

stage sudo
note "Checking sudo before anything changes (you may be asked for your password)."
sudo -v || refuse "sudo was not confirmed"

stage login-password
if [ "$PASSWORD_STDIN" = 1 ]; then
  IFS= read -r LOGIN_PASSWORD || refuse "no Odoo password on stdin"
else
  [ -t 0 ] || refuse "no terminal for the password prompt (use --password-stdin)"
  IFS= read -rsp "Odoo password of '$LOGIN' (used only to prove login works): " LOGIN_PASSWORD
  printf '\n'
fi
[ -n "$LOGIN_PASSWORD" ] || refuse "empty Odoo password"

stage render-check
# The renderer's messages name variables and line numbers, never values.
RENDER_OUTPUT="$(NO_COLOR=1 pwsh -NoProfile -File scripts/render-prod-config.ps1 -OutPath "$PREFLIGHT" 2>&1)" || {
  note "$RENDER_OUTPUT"
  refuse ".env was refused by render-prod-config.ps1 (see the message above)"
}
conf_value() { sed -n "s/^$1 = //p" "$2"; }
ODOO_USER="$(conf_value db_user "$PREFLIGHT")"
ODOO_PW="$(conf_value db_password "$PREFLIGHT")"
DB="$(conf_value db_name "$PREFLIGHT")"

# The group and secrets/ are checked before the configuration is given to that group, so a
# refusal changes no ownership. Both mounts are checked before any container or password change.
stage permissions
SECRETS_GID="$(bash scripts/check-prod-permissions.sh --gid-only 2>&1)" \
  || { note "$SECRETS_GID"; refuse "the dedicated group for Odoo was refused (see the message above)"; }
check_permissions --secrets-only || refuse "the permissions of secrets/ were refused (see the message above)"
sudo chown "$(id -un):$SECRETS_GID" "$CONF" || refuse "cannot give group $SECRETS_GID read access to $CONF"
chmod 0640 "$CONF"
check_permissions || refuse "the production file permissions were refused (see the message above)"

# The values PostgreSQL will receive, read from a throwaway container of the same service.
stage compose-agreement
compose_env() { "${DC[@]}" run --rm --no-deps -T --entrypoint printenv postgres "$1" 2>/dev/null; }
C_PW="$(compose_env ODOO_DB_PASSWORD)" || refuse "cannot read the values Compose gives postgres"
C_USER="$(compose_env ODOO_DB_USER)"
C_DB="$(compose_env ODOO_PROD_DB)"
{ [ "$C_PW" = "$ODOO_PW" ] && [ "$C_USER" = "$ODOO_USER" ] && [ "$C_DB" = "$DB" ]; } \
  || refuse "Docker Compose and the Odoo configuration read .env differently (ODOO_DB_*)"
rm -f "$PREFLIGHT"
EVO_USER="$(compose_env EVOLUTION_DB_USER)"
EVO_PW="$(compose_env EVOLUTION_DB_PASSWORD)"
EVO_DB="$(compose_env EVOLUTION_PROD_DB)"

OLD_ODOO_PW=""
OLD_EVO_PW=""
if [ -n "$("${DC[@]}" ps -q --status running postgres)" ]; then
  OLD_ODOO_PW="$("${DC[@]}" exec -T postgres printenv ODOO_DB_PASSWORD || true)"
  OLD_EVO_PW="$("${DC[@]}" exec -T postgres printenv EVOLUTION_DB_PASSWORD || true)"
fi

published_port() { "${DC[@]}" "$@" 2>/dev/null | awk -F: 'NF > 1 {print $NF}'; }
odoo_url() {
  local port
  port="$(published_port port odoo-prod 8069 || true)"
  [ -n "$port" ] || port="$(sed -n 's/^ODOO_PROD_HTTP_PORT=//p' .env)"
  printf 'http://127.0.0.1:%s' "${port:-28069}"
}
odoo_health() {
  local id
  id="$("${DC[@]}" ps -q odoo-prod 2>/dev/null)"
  [ -n "$id" ] && docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$id" || true
}
check_login() {
  printf '%s\n' "$LOGIN_PASSWORD" |
    python3 scripts/check_prod_login.py --url "$(odoo_url)" --db "$DB" --login "$LOGIN" \
      --expect accepted --password-stdin
}

stage login-precheck
if [ "$(odoo_health)" = healthy ]; then
  rc=0
  check_login || rc=$?
  if [ "$rc" = 1 ]; then
    refuse "Odoo refuses that password now (or it is the initial password)"
  elif [ "$rc" != 0 ]; then
    note "Odoo login cannot be checked right now (exit $rc); continuing so an interrupted rotation can be repaired."
  fi
else
  note "Odoo is not healthy now; continuing so an interrupted rotation can be repaired."
fi

stage postgres-recreate
"${DC[@]}" up -d --wait postgres
for _ in $(seq 1 60); do
  "${DC[@]}" exec -T postgres pg_isready -q -h 127.0.0.1 && break
  sleep 2
done
"${DC[@]}" exec -T postgres pg_isready -q -h 127.0.0.1

stage role-update
CHANGED=1
ROLE_OUTPUT="$("${DC[@]}" exec -T postgres bash /docker-entrypoint-initdb.d/10-init-prod-roles.sh 2>&1)" || {
  ROLE_OUTPUT="${ROLE_OUTPUT//"$ODOO_PW"/[redacted]}"
  note "${ROLE_OUTPUT//"$EVO_PW"/[redacted]}"
  false
}
M1_LINE="$(grep '\[M1-OK\]' <<<"$ROLE_OUTPUT")"
note "$M1_LINE"

stage render
RENDER_OUTPUT="$(NO_COLOR=1 pwsh -NoProfile -File scripts/render-prod-config.ps1 2>&1)" || { note "$RENDER_OUTPUT"; false; }
chmod 0640 "$CONF"
check_permissions

stage recreate-odoo
"${DC[@]}" up -d --wait --wait-timeout 300 --force-recreate odoo-prod

stage recreate-evolution
EVOLUTION_RECREATED=no
if [ -n "$("${DC[@]}" --profile whatsapp ps -a -q evolution-api)" ]; then
  "${DC[@]}" --profile whatsapp up -d --wait --wait-timeout 300 --force-recreate evolution-api
  EVO_PORT="$(published_port --profile whatsapp port evolution-api 8080)"
  for _ in $(seq 1 90); do
    curl -fs -o /dev/null --max-time 5 "http://127.0.0.1:${EVO_PORT:-28080}/" && break
    sleep 2
  done
  curl -fsS -o /dev/null --max-time 5 "http://127.0.0.1:${EVO_PORT:-28080}/"
  EVOLUTION_RECREATED=yes
fi

stage verify-database
pg_login() {
  PGPASSWORD="$2" "${DC[@]}" exec -T -e PGPASSWORD postgres \
    psql -h postgres -U "$1" -d "$3" -tAc 'SELECT current_user;' 2>&1
}
for role in odoo evolution; do
  if [ "$role" = odoo ]; then user="$ODOO_USER" new="$ODOO_PW" old="$OLD_ODOO_PW" database="$DB"
  else user="$EVO_USER" new="$EVO_PW" old="$OLD_EVO_PW" database="$EVO_DB"; fi
  [ "$(pg_login "$user" "$new" "$database")" = "$user" ] || { note "new password of $user does not work"; false; }
  note "NEW_PASSWORD_ACCEPTED role=$user"
  if [ -z "$old" ] || [ "$old" = "$new" ]; then
    note "PREVIOUS_PASSWORD_CHECK role=$user skipped: this run captured no different previous password"
  elif answer="$(pg_login "$user" "$old" "$database")"; then
    note "previous password of $user is still accepted"; false
  else
    grep -q 'password authentication failed' <<<"$answer" || { note "previous password check of $user failed for another reason"; false; }
    note "PREVIOUS_PASSWORD_REFUSED role=$user"
  fi
done

stage verify-odoo
[ "$(odoo_health)" = healthy ] || { note "odoo-prod is not healthy"; false; }
check_login

DONE=1
STAGE=done
note "ROTATION_VERIFIED_OK odoo=healthy login=$LOGIN db_roles=$ODOO_USER,$EVO_USER evolution_recreated=$EVOLUTION_RECREATED"
unset LOGIN_PASSWORD ODOO_PW EVO_PW OLD_ODOO_PW OLD_EVO_PW C_PW
