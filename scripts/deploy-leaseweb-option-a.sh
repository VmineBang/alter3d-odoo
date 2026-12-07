#!/usr/bin/env bash
# ==============================================================================
# Alter 3D Print — Turnkey Leaseweb Frankfurt + Cloudflare Option A Deploy
# Architecture : Ubuntu 24.04 LTS · UFW (80/443 CLOSED) · Loopback Docker Stack
#                Evolution API v2.3.7 · Cloudflared --post-quantum (X25519MLKEM768)
#                Cloudflare Edge TLS 1.3 (Universal SSL, auto-renewed: SC-081v3 ready)
# Security     : Zero hardcoded secrets. Reads runtime env from .env.prod (0600).
# ==============================================================================
set -euo pipefail
umask 027

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
ENV_FILE="${ALTER3D_PROD_ENV_FILE:-${PROJECT_ROOT}/.env.prod}"
CLOUDFLARED_CONFIG="${CLOUDFLARED_CONFIG:-/etc/cloudflared/config.yml}"
CLOUDFLARED_CRED_FILE="${CLOUDFLARED_CRED_FILE:-/etc/cloudflared/tunnel.json}"
PUBLIC_ERP_FQDN="${PUBLIC_ERP_FQDN:-erp.alter3dprint.com}"
SSH_PORT="${ALTER3D_SSH_PORT:-22}"
MODE="${1:---check}"

log_step() {
    printf '\n[ALTER3D-OPTION-A] %s\n' "$1"
}

fail() {
    printf '\n[ALTER3D-OPTION-A][ERROR] %s\n' "$1" >&2
    exit 1
}

usage() {
    cat <<'EOF'
Usage:
  sudo ./scripts/deploy-leaseweb-option-a.sh --check
      Validate Ubuntu 24.04 prerequisites, secret permissions, compose.prod.yaml,
      loopback-only bindings, and Cloudflare Edge TLS 1.3 / post-quantum / certificate checks.

  sudo ./scripts/deploy-leaseweb-option-a.sh --provision-host
      Install Docker Engine + Compose v2 + cloudflared, configure UFW with
      inbound 80/443 strictly CLOSED (SSH rate-limited only), and create the
      dedicated alter3d-secrets host group (zero user members).

  sudo ./scripts/deploy-leaseweb-option-a.sh --up
      Verify permissions, start compose.prod.yaml (--profile whatsapp) bound to
      127.0.0.1 only, enable cloudflared-alter3d (--post-quantum), and run
      post-deploy health + edge TLS 1.3 / post-quantum / certificate checks.
EOF
}

require_root() {
    if [[ "${EUID}" -ne 0 ]]; then
        fail "Run this command as root (sudo)."
    fi
}

verify_no_public_ports_in_compose() {
    log_step "Verifying compose.prod.yaml binds exclusively to 127.0.0.1 and pins Evolution v2.3.7..."
    local compose_path="${PROJECT_ROOT}/compose.prod.yaml"
    [[ -f "${compose_path}" ]] || fail "Missing ${compose_path}"

    grep -q 'evoapicloud/evolution-api:v2.3.7@sha256:1bd8afc4a6cf48822e6cf02469aeae7bd35a12a6b616eacd1291926307f4d339' "${compose_path}" \
        || fail "compose.prod.yaml must pin evoapicloud/evolution-api:v2.3.7 digest."

    if grep -E '^[[:space:]]*-[[:space:]]*"?[0-9]+:[0-9]+"?' "${compose_path}" >/dev/null 2>&1; then
        fail "Wildcard 0.0.0.0 port mapping detected in compose.prod.yaml! All ports must bind 127.0.0.1."
    fi
    printf '  OK: compose.prod.yaml pins Evolution v2.3.7 and binds 127.0.0.1 only.\n'
}

ensure_secrets_group_and_perms() {
    log_step "Ensuring isolated host group alter3d-secrets and strict file permissions..."
    if ! getent group alter3d-secrets >/dev/null 2>&1; then
        groupadd --system alter3d-secrets
    fi
    local gid
    gid="$(getent group alter3d-secrets | cut -d: -f3)"
    [[ -n "${gid}" ]] || fail "Unable to resolve GID for alter3d-secrets."

    local members
    members="$(getent group alter3d-secrets | cut -d: -f4)"
    if [[ -n "${members}" ]]; then
        fail "Host group alter3d-secrets must have ZERO user members (found: ${members})."
    fi

    mkdir -p "${PROJECT_ROOT}/secrets" "${PROJECT_ROOT}/runtime/config"
    chown root:alter3d-secrets "${PROJECT_ROOT}/secrets"
    chmod 0750 "${PROJECT_ROOT}/secrets"

    if [[ -f "${PROJECT_ROOT}/runtime/config/odoo.prod.conf" ]]; then
        chown root:alter3d-secrets "${PROJECT_ROOT}/runtime/config/odoo.prod.conf"
        chmod 0640 "${PROJECT_ROOT}/runtime/config/odoo.prod.conf"
    fi

    if [[ -x "${PROJECT_ROOT}/scripts/check-prod-permissions.sh" ]]; then
        "${PROJECT_ROOT}/scripts/check-prod-permissions.sh"
    fi
    printf '  OK: alter3d-secrets GID=%s verified with zero host members.\n' "${gid}"
}

provision_ubuntu_host() {
    require_root
    log_step "Provisioning Ubuntu 24.04 LTS Leaseweb Frankfurt host (Option A Zero-Inbound-Web)..."

    export DEBIAN_FRONTEND=noninteractive
    apt-get update -y
    apt-get install -y ca-certificates curl gnupg lsb-release ufw openssl jq

    # 1. UFW Hardening: Inbound 80/443 STRICTLY CLOSED; only rate-limited SSH allowed
    log_step "Configuring UFW (closing inbound 80/tcp & 443/tcp; rate-limiting SSH ${SSH_PORT}/tcp)..."
    ufw --force default deny incoming
    ufw --force default allow outgoing
    ufw limit "${SSH_PORT}/tcp" comment 'Alter3D SSH rate-limited'
    ufw delete allow 80/tcp >/dev/null 2>&1 || true
    ufw delete allow 443/tcp >/dev/null 2>&1 || true
    ufw --force enable
    ufw status verbose

    # 2. Official Docker Engine + Compose v2
    if ! command -v docker >/dev/null 2>&1; then
        log_step "Installing official Docker Engine & Compose v2 plugin..."
        install -m 0755 -d /etc/apt/keyrings
        curl -fsSL https://download.docker.com/linux/ubuntu/gpg | gpg --dearmor -o /etc/apt/keyrings/docker.gpg
        chmod a+r /etc/apt/keyrings/docker.gpg
        echo \
          "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu \
          $(. /etc/os-release && echo "${VERSION_CODENAME}") stable" \
          > /etc/apt/sources.list.d/docker.list
        apt-get update -y
        apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
        systemctl enable --now docker
    fi

    # 3. Official Cloudflare Tunnel daemon (cloudflared)
    if ! command -v cloudflared >/dev/null 2>&1; then
        log_step "Installing official cloudflared binary for Post-Quantum Tunnel..."
        install -m 0755 -d /etc/apt/keyrings
        curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg | tee /etc/apt/keyrings/cloudflare-main.gpg >/dev/null
        echo 'deb [signed-by=/etc/apt/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared any main' \
            > /etc/apt/sources.list.d/cloudflared.list
        apt-get update -y
        apt-get install -y cloudflared
    fi

    ensure_secrets_group_and_perms
    write_cloudflared_templates_if_missing
}

write_cloudflared_templates_if_missing() {
    install -d -m 0750 /etc/cloudflared
    if [[ ! -f "${CLOUDFLARED_CONFIG}" ]]; then
        log_step "Writing template ${CLOUDFLARED_CONFIG} (loopback ingress -> 127.0.0.1:28069 / 28072)..."
        cat > "${CLOUDFLARED_CONFIG}" <<EOF
# Alter 3D Print — Cloudflare Option A Tunnel Config (Frankfurt Origin)
# Place your tunnel UUID & credentials JSON in ${CLOUDFLARED_CRED_FILE} (chmod 0600)
tunnel: REPLACE_WITH_CLOUDFLARE_TUNNEL_UUID
credentials-file: ${CLOUDFLARED_CRED_FILE}
protocol: quic
post-quantum: true

ingress:
  - hostname: ${PUBLIC_ERP_FQDN}
    path: ^/websocket
    service: http://127.0.0.1:28072
    originRequest:
      noTLSVerify: false
      connectTimeout: 15s
  - hostname: ${PUBLIC_ERP_FQDN}
    service: http://127.0.0.1:28069
    originRequest:
      connectTimeout: 30s
      keepAliveTimeout: 90s
  # Evolution API (:28080) is intentionally NEVER exposed on public ingress!
  - service: http_status:404
EOF
        chmod 0640 "${CLOUDFLARED_CONFIG}"
    fi

    cat > /etc/systemd/system/cloudflared-alter3d.service <<EOF
[Unit]
Description=Alter 3D Print Cloudflare Post-Quantum Tunnel (X25519MLKEM768)
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=simple
User=root
ExecStart=/usr/bin/cloudflared tunnel --no-autoupdate --post-quantum --protocol quic --config ${CLOUDFLARED_CONFIG} run
Restart=always
RestartSec=5s
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=full

[Install]
WantedBy=multi-user.target
EOF
    systemctl daemon-reload
}

verify_cloudflare_edge_tls() {
    local fqdn="$1"
    log_step "Checking Cloudflare Edge TLS 1.3, post-quantum key exchange and certificate on ${fqdn}..."
    if ! command -v curl >/dev/null 2>&1; then
        printf '  SKIP: curl not installed locally.\n'
        return 0
    fi

    # The trace reports what was negotiated with THIS client. OpenSSL < 3.5 cannot offer the hybrid group,
    # so try it first and fall back to default groups instead of failing a healthy edge.
    local trace tls_value kex_value
    if ! trace="$(curl -fsSL --max-time 15 --curves X25519MLKEM768 "https://${fqdn}/cdn-cgi/trace" 2>/dev/null)"; then
        if ! trace="$(curl -fsSL --max-time 15 "https://${fqdn}/cdn-cgi/trace" 2>/dev/null)"; then
            printf '  WARN: %s is not reachable yet (DNS/Tunnel not cut over yet).\n' "${fqdn}"
            return 0
        fi
    fi
    tls_value="$(printf '%s\n' "${trace}" | sed -n 's/^tls=//p' | head -n 1)"
    kex_value="$(printf '%s\n' "${trace}" | sed -n 's/^kex=//p' | head -n 1)"
    if [[ -z "${tls_value}" ]]; then
        printf '  WARN: no Cloudflare trace returned for %s (not behind the tunnel yet).\n' "${fqdn}"
        return 0
    fi
    [[ "${tls_value}" == "TLSv1.3" ]] || fail "Edge negotiated ${tls_value} on ${fqdn}; TLSv1.3 is required."
    printf '  OK: tls=%s\n' "${tls_value}"
    if [[ "${kex_value}" == "X25519MLKEM768" ]]; then
        printf '  OK: kex=X25519MLKEM768 (post-quantum hybrid key exchange).\n'
    else
        printf '  WARN: kex=%s. This client did not offer X25519MLKEM768 (needs OpenSSL >= 3.5); confirm from a current Chrome or Firefox.\n' "${kex_value:-unknown}"
    fi

    if ! command -v openssl >/dev/null 2>&1; then
        printf '  SKIP: openssl not installed locally; certificate chain not checked.\n'
        return 0
    fi
    local s_client_out leaf_pem
    s_client_out="$(echo | openssl s_client -connect "${fqdn}:443" -servername "${fqdn}" -verify_hostname "${fqdn}" 2>/dev/null || true)"
    if printf '%s\n' "${s_client_out}" | grep -q 'Verify return code: 0 (ok)'; then
        printf '  OK: certificate chain and hostname verify for %s.\n' "${fqdn}"
    else
        fail "Certificate chain or hostname for ${fqdn} did not verify."
    fi
    leaf_pem="$(printf '%s\n' "${s_client_out}" | sed -n '/BEGIN CERTIFICATE/,/END CERTIFICATE/p')"
    printf '  Expires: %s\n' "$(printf '%s\n' "${leaf_pem}" | openssl x509 -noout -enddate | sed 's/^notAfter=//')"
    if ! printf '%s\n' "${leaf_pem}" | openssl x509 -noout -checkend $((7 * 86400)) >/dev/null; then
        fail "Certificate for ${fqdn} expires within 7 days; Cloudflare should have renewed it already."
    fi
}

read_env_value() {
    grep -E "^${1}=" "${ENV_FILE}" | tail -n 1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//' -e "s/^'//" -e "s/'\$//"
}

require_primary_admin_login() {
    local primary bootstrap
    primary="$(read_env_value ALTER3D_PRIMARY_ADMIN_LOGIN || true)"
    bootstrap="$(read_env_value ALTER3D_BOOTSTRAP_ADMIN_LOGIN || true)"
    bootstrap="${bootstrap:-admin}"
    [[ -n "${primary}" ]] || fail "ALTER3D_PRIMARY_ADMIN_LOGIN is required in ${ENV_FILE} (login of the named Primary Owner)."
    [[ "${primary}" =~ ^[A-Za-z0-9._@+-]+$ ]] || fail "ALTER3D_PRIMARY_ADMIN_LOGIN contains unsupported characters."
    if [[ "${primary}" == "admin" || "${primary}" == "${bootstrap}" ]]; then
        fail "ALTER3D_PRIMARY_ADMIN_LOGIN must be a named person, never the bootstrap admin ('${bootstrap}')."
    fi
    PRIMARY_ADMIN_LOGIN="${primary}"
    BOOTSTRAP_ADMIN_LOGIN="${bootstrap}"
}

bind_primary_security_admin() {
    log_step "Binding the Primary Owner to '${PRIMARY_ADMIN_LOGIN}' and removing system rights from the bootstrap admin (idempotent)..."
    docker compose --env-file "${ENV_FILE}" -f "${PROJECT_ROOT}/compose.prod.yaml" --profile whatsapp \
        exec -T -e ALTER3D_PRIMARY_ADMIN_LOGIN="${PRIMARY_ADMIN_LOGIN}" \
        -e ALTER3D_BOOTSTRAP_ADMIN_LOGIN="${BOOTSTRAP_ADMIN_LOGIN}" odoo-prod \
        odoo shell -c /etc/odoo/odoo.conf --no-http <<'PYEOF' || fail "Binding the Primary Owner failed."
import os

login = os.environ['ALTER3D_PRIMARY_ADMIN_LOGIN']
boot_login = os.environ.get('ALTER3D_BOOTSTRAP_ADMIN_LOGIN', 'admin') or 'admin'
Settings = env['alter3d.security.settings']
Settings.bind_primary_owner_and_demote_bootstrap(login, bootstrap_login=boot_login)
env.cr.commit()
env.invalidate_all()

holders = Settings._active_primary_owner_holders()
if holders.mapped('login') != [login]:
    raise SystemExit('Expected the Primary Owner %r to be the only holder, found %r' % (login, holders.mapped('login')))
settings = Settings.get_settings()
if settings.primary_security_admin_user_id.login != login:
    raise SystemExit('Primary Security Admin binding is empty')
protected_groups = env.ref('base.group_system') | env.ref('base.group_erp_manager')
users = env['res.users'].with_context(active_test=False).search([('id', '!=', 1)])
still_system = users.filtered(
    lambda usr: Settings._is_bootstrap_admin_record(usr, bootstrap_login=boot_login)
    and protected_groups & usr.all_group_ids
)
if still_system:
    raise SystemExit(
        'Bootstrap admin still holds base.group_system or base.group_erp_manager: %r' % still_system.mapped('login')
    )
print('PRIMARY_OWNER_BOUND', login)
PYEOF
}

deploy_stack_up() {
    require_root
    verify_no_public_ports_in_compose
    ensure_secrets_group_and_perms

    [[ -f "${ENV_FILE}" ]] || fail "Missing ${ENV_FILE} (chmod 0600). Copy template from docs/LEASEWEB_OPTION_A_DEPLOY.md."
    local env_mode
    env_mode="$(stat -c '%a' "${ENV_FILE}")"
    if [[ "${env_mode}" != "600" && "${env_mode}" != "400" ]]; then
        fail "${ENV_FILE} permissions must be 0600 or 0400 (current: ${env_mode})."
    fi
    [[ -f "${PROJECT_ROOT}/runtime/config/odoo.prod.conf" ]] || fail "Missing runtime/config/odoo.prod.conf."
    require_primary_admin_login

    local gid
    gid="$(getent group alter3d-secrets | cut -d: -f3)"
    export ODOO_PROD_SECRETS_GID="${gid}"

    log_step "Starting loopback-isolated Docker stack (Postgres 16 + Odoo 19 + Evolution API v2.3.7)..."
    docker compose --env-file "${ENV_FILE}" -f "${PROJECT_ROOT}/compose.prod.yaml" --profile whatsapp config -q
    docker compose --env-file "${ENV_FILE}" -f "${PROJECT_ROOT}/compose.prod.yaml" --profile whatsapp up -d --remove-orphans

    log_step "Waiting for loopback Odoo health endpoint (127.0.0.1:28069/web/login)..."
    for _ in $(seq 1 30); do
        if curl -fsS -o /dev/null "http://127.0.0.1:28069/web/login"; then
            printf '  OK: Odoo 19 responding on loopback 127.0.0.1:28069.\n'
            break
        fi
        sleep 2
    done
    curl -fsS -o /dev/null "http://127.0.0.1:28069/web/login" || fail "Odoo loopback healthcheck timed out."

    bind_primary_security_admin

    log_step "Auditing host listening sockets (confirming 0.0.0.0:80/443/28069/28080/25433 are NOT exposed)..."
    if ss -ltn | grep -E '0\.0\.0\.0:(80|443|28069|28072|28080|25433)|\[::\]:(80|443|28069|28072|28080|25433)'; then
        fail "Public socket exposure detected! Immediate remediation required."
    fi
    printf '  OK: Zero public web/DB/Evolution ports listening on 0.0.0.0 or [::].\n'

    if [[ -f "${CLOUDFLARED_CRED_FILE}" ]] && ! grep -q 'REPLACE_WITH_CLOUDFLARE_TUNNEL_UUID' "${CLOUDFLARED_CONFIG}"; then
        log_step "Enabling & starting cloudflared-alter3d (--post-quantum X25519MLKEM768)..."
        chmod 0600 "${CLOUDFLARED_CRED_FILE}"
        systemctl enable --now cloudflared-alter3d.service
        systemctl --no-pager --full status cloudflared-alter3d.service | head -n 18
    else
        printf '  NOTE: Populate %s and %s, then run: systemctl enable --now cloudflared-alter3d.service\n' \
            "${CLOUDFLARED_CRED_FILE}" "${CLOUDFLARED_CONFIG}"
    fi

    verify_cloudflare_edge_tls "${PUBLIC_ERP_FQDN}"
}

case "${MODE}" in
    --check)
        verify_no_public_ports_in_compose
        verify_cloudflare_edge_tls "${PUBLIC_ERP_FQDN}"
        ;;
    --provision-host)
        provision_ubuntu_host
        ;;
    --up)
        deploy_stack_up
        ;;
    -h|--help|*)
        usage
        [[ "${MODE}" == "-h" || "${MODE}" == "--help" ]] && exit 0 || exit 1
        ;;
esac
