#!/usr/bin/env bash
# Permission check for the two protected mounts of production Odoo: odoo.prod.conf and secrets/.
#
#   bash scripts/check-prod-permissions.sh                 full check, prints PROD_PERMISSIONS_OK
#   bash scripts/check-prod-permissions.sh --gid-only      check the group only, prints its GID
#   bash scripts/check-prod-permissions.sh --secrets-only  group and secrets/, before a caller
#                                                          re-owns the configuration file
#
# Run from the project folder as the non-root deployment user. It changes nothing and opens
# no file under secrets/: only owners, groups and modes are read. Any refusal exits 2.
#
# The group is the one Docker Compose will really give odoo-prod. It must be the host group
# alter3d-secrets, with no member and no account using it as primary group, and never 101
# (the Odoo container's own group, which is messagebus on Ubuntu 24.04).
set -Eeuo pipefail

GROUP_NAME=alter3d-secrets
CONF=runtime/config/odoo.prod.conf
SECRETS=secrets

refuse() { printf 'PROD_PERMISSIONS_REFUSED: %s\n' "$*" >&2; exit 2; }
trap 'refuse "the check itself failed at line $LINENO"' ERR

MODE=full
case "$#:${1:-}" in
  0:) ;;
  1:--gid-only) MODE=gid ;;
  1:--secrets-only) MODE=secrets ;;
  1:-h | 1:--help) sed -n '2,14p' "$0"; exit 0 ;;
  *) refuse "unknown argument: $*" ;;
esac

DEPLOY_UID="$(id -u)"
[ "$DEPLOY_UID" -ne 0 ] || refuse "run as the non-root deployment user, without sudo"
for tool in docker python3 getent stat find sort awk; do
  command -v "$tool" >/dev/null || refuse "missing tool: $tool"
done
[ -f compose.prod.yaml ] || refuse "run from the project folder (compose.prod.yaml is not here)"

# Compose resolves .env, quoting and shell overrides, so this is what the container receives.
# Its output holds passwords: it is parsed and never printed.
compose_config() { docker compose -f compose.prod.yaml config "$@"; }
CONFIG="$(compose_config --format json 2>/dev/null)" || {
  REASON="$(compose_config --quiet 2>&1 || true)"
  case "$REASON" in
    *ODOO_PROD_SECRETS_GID*) refuse "ODOO_PROD_SECRETS_GID is not set in .env (OVH guide 2.3)" ;;
    *) refuse "Docker Compose cannot load compose.prod.yaml: run 'docker compose -f compose.prod.yaml config --quiet'" ;;
  esac
}
GROUPS_GIVEN="$(printf '%s' "$CONFIG" | python3 -I -c '
import json, sys
for group in json.load(sys.stdin)["services"]["odoo-prod"].get("group_add") or []:
    print(group)
')"
unset CONFIG
[ -n "$GROUPS_GIVEN" ] \
  || refuse "compose.prod.yaml gives odoo-prod no dedicated group (an older release?), so these permissions do not apply to it"
[[ "$GROUPS_GIVEN" != *$'\n'* ]] || refuse "compose.prod.yaml must give odoo-prod exactly one extra group"
GID="$GROUPS_GIVEN"
[[ "$GID" =~ ^[1-9][0-9]{0,8}$ ]] || refuse "ODOO_PROD_SECRETS_GID must be a plain positive number, not '$GID'"
[ "$GID" != 101 ] || refuse "GID 101 is the Odoo container's own group (messagebus on Ubuntu 24.04): choose a dedicated one"

# Every group entry that has this GID or this name; there must be exactly one, ours.
ALL_GROUPS="$(getent group)"
ENTRIES="$({
  printf '%s\n' "$ALL_GROUPS"
  getent group "$GID" || true
  getent group "$GROUP_NAME" || true
} | awk -F: -v gid="$GID" -v name="$GROUP_NAME" '$3 == gid || $1 == name' | sort -u)"
[ -n "$ENTRIES" ] \
  || refuse "no host group has GID $GID: create it with 'sudo groupadd --gid $GID $GROUP_NAME'"
FOREIGN="$(awk -F: -v name="$GROUP_NAME" '$1 != name {print $1}' <<<"$ENTRIES")"
[ -z "$FOREIGN" ] \
  || refuse "GID $GID belongs to the host group '${FOREIGN//$'\n'/, }': choose an unused GID"
[[ "$ENTRIES" != *$'\n'* ]] || refuse "the host group $GROUP_NAME is defined more than once"
IFS=: read -r _ _ entry_gid members <<<"$ENTRIES"
[ "$entry_gid" = "$GID" ] \
  || refuse "the host group $GROUP_NAME has GID $entry_gid, but ODOO_PROD_SECRETS_GID is $GID"
[ -z "$members" ] || refuse "the host group $GROUP_NAME has members ($members): no account may belong to it"
ALL_ACCOUNTS="$(getent passwd)"
[ -n "$ALL_ACCOUNTS" ] || refuse "cannot list host accounts"
PRIMARY="$(awk -F: -v gid="$GID" '$4 == gid {printf "%s ", $1}' <<<"$ALL_ACCOUNTS")"
[ -z "$PRIMARY" ] || refuse "GID $GID is the primary group of: ${PRIMARY% }. No account may use it"

if [ "$MODE" = gid ]; then
  printf '%s\n' "$GID"
  exit 0
fi

wanted="$DEPLOY_UID:$GID"
hint="(wanted owner:group $wanted; run the OVH guide 2.3 block and the Playbook commands)"
[ -f "$CONF" ] && [ ! -L "$CONF" ] || refuse "$CONF is missing or is not a regular file"
if [ "$MODE" = full ]; then
  found="$(stat -c '%u:%g %a' "$CONF")"
  [ "$found" = "$wanted 640" ] || refuse "$CONF is $found, wanted $wanted 640"
fi
[ -d "$SECRETS" ] && [ ! -L "$SECRETS" ] || refuse "$SECRETS/ is missing or is not a folder"
# Folders 0750 (setgid allowed), files 0640, nothing else, everything owned the same way.
WRONG="$(find "$SECRETS" ! \( -uid "$DEPLOY_UID" -gid "$GID" \
  \( \( -type d \( -perm 0750 -o -perm 2750 \) \) -o \( -type f -perm 0640 \) \) \) \
  -exec stat -c '%n is %u:%g %a (%F)' {} +)"
[ -z "$WRONG" ] || refuse "wrong permissions under $SECRETS/ $hint:
$(head -n 10 <<<"$WRONG")"

if [ "$MODE" = secrets ]; then
  printf 'PROD_SECRETS_OK gid=%s %s/=0750,0640\n' "$GID" "$SECRETS"
  exit 0
fi
printf 'PROD_PERMISSIONS_OK gid=%s %s=0640 %s/=0750,0640\n' "$GID" "$CONF" "$SECRETS"
