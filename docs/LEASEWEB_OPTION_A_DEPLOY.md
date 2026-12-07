# Leaseweb Frankfurt + Cloudflare Option A Deployment Runbook

Target architecture: Leaseweb Cloud VPS (`FRA-01` Frankfurt, Ubuntu 24.04 LTS) + Cloudflare Post-Quantum Tunnel (`--post-quantum` / `X25519MLKEM768`) + Cloudflare Edge `TLS 1.3` (Universal SSL certificate, renewed by Cloudflare) + Loopback-Isolated Docker Stack (`Odoo 19` + `PostgreSQL 16` + `Evolution API v2.3.7`) + Cloudflare Email Routing + Brevo Free Transactional SMTP.

---

## 1. Topology & Zero-Exposed-Port Guarantee

```text
Client / Mobile App (Algeria / Europe)
   │  HTTPS TLS 1.3 · X25519MLKEM768 key exchange (Cloudflare Edge + WAF + Rate Limit)
   ▼
Cloudflare Edge (FRA / MRS / ALG PoPs)
   │  Outbound-only QUIC Tunnel (--post-quantum X25519MLKEM768)
   ▼
Leaseweb Frankfurt VPS (Ubuntu 24.04 LTS — UFW Inbound 80/443 CLOSED, SSH 22 Rate-Limited)
   ├── cloudflared-alter3d.service
   │     ├── erp.alter3dprint.com/websocket  ──► 127.0.0.1:28072 (Odoo Gevent / Bus)
   │     └── erp.alter3dprint.com/*          ──► 127.0.0.1:28069 (Odoo HTTP + /bienvenue + /alter-mobile)
   └── compose.prod.yaml (bridge: alter3d_odoo_prod_net)
         ├── odoo-prod      (127.0.0.1:28069, 127.0.0.1:28072)
         ├── evolution-api  (127.0.0.1:28080 — internal http://evolution-api:8080 ONLY, NEVER public!)
         └── postgres       (127.0.0.1:25433 — dedicated NOSUPERUSER roles for Odoo & Evolution)
```

---

## 2. Step 1: Provision Leaseweb Frankfurt VPS & Harden Host

1. Provision a Leaseweb Cloud VPS in Frankfurt (`FRA-01`) running Ubuntu 24.04 LTS (recommended minimum: `4 vCPU / 8 GB RAM / 80 GB NVMe`).
2. Add SSH Ed25519 public keys for operational administration and disable password SSH login in `/etc/ssh/sshd_config` (`PasswordAuthentication no`, `PermitRootLogin prohibit-password`).
3. Clone the repository to `/opt/alter3d-odoo` and run host provisioning:

```bash
sudo mkdir -p /opt/alter3d-odoo
cd /opt/alter3d-odoo
sudo chmod +x scripts/deploy-leaseweb-option-a.sh
sudo ./scripts/deploy-leaseweb-option-a.sh --provision-host
```

What `--provision-host` enforces automatically:
- UFW Firewall sets `default deny incoming`, applies `ufw limit 22/tcp`, and deletes any `80/tcp` or `443/tcp` inbound rules so the origin IP cannot be scanned or bypassed around Cloudflare WAF.
- Installs Docker Engine, Compose v2, and the official `cloudflared` APT repository.
- Creates system group `alter3d-secrets` with zero host user members, setting `0750` on `secrets/` and `0640` on `runtime/config/odoo.prod.conf`.

---

## 3. Step 2: Secret Files & `.env.prod` (Zero Secrets in Git)

Create `/opt/alter3d-odoo/.env.prod` owned by `root:root` with mode `0600`:

```bash
sudo install -m 0600 /dev/null /opt/alter3d-odoo/.env.prod
sudo nano /opt/alter3d-odoo/.env.prod
```

Populate with freshly generated CSPRNG credentials (`openssl rand -hex 32`):

```dotenv
POSTGRES_USER=alter3d_pg_admin
POSTGRES_PASSWORD=<GENERATE_WITH_OPENSSL_RAND_HEX_32>
POSTGRES_DB=postgres

ODOO_DB_USER=alter3d_odoo_app
ODOO_DB_PASSWORD=<GENERATE_WITH_OPENSSL_RAND_HEX_32>
ODOO_PROD_DB=alter3d_prod

EVOLUTION_DB_USER=alter3d_evo_app
EVOLUTION_DB_PASSWORD=<GENERATE_WITH_OPENSSL_RAND_HEX_32>
EVOLUTION_PROD_DB=alter3d_evolution
EVOLUTION_DATABASE_URI=postgresql://alter3d_evo_app:<URLENCODED_EVO_DB_PASSWORD>@postgres:5432/alter3d_evolution?schema=public

EVOLUTION_API_KEY=<GENERATE_WITH_OPENSSL_RAND_HEX_32>
CONFIG_SESSION_PHONE_VERSION=2.3000.1056402182

# Login of the named person who is Primary Owner (Line 1 stays private to this user).
# Required: --up stops if it is empty, `admin`, or equal to the bootstrap login.
ALTER3D_PRIMARY_ADMIN_LOGIN=<LOGIN_OF_CHAMIL_AMINE>
ALTER3D_BOOTSTRAP_ADMIN_LOGIN=admin
```

Create the Primary Owner's internal Odoo user first (Settings -> Users), with the Operational Owner role. `--up` binds `alter3d.security.settings.primary_security_admin_user_id` to that exact login, gives `group_alter3d_primary_owner` to that user only (removing it from anyone else), commits, and checks the binding is set. The step is safe to re-run. After the bind, only that user (or the server console) can grant or remove the Primary Owner group. The bootstrap `admin` account can no longer create or edit users, roles or company grants, so it cannot give `base.group_system` or `base.group_erp_manager` back to itself, whether directly, through another group that implies them, or from the group side. The Primary Owner (or the server console) can still manage the recovery account, including switching it off. Until a Primary Owner is bound, `admin` keeps these powers so that first setup and recovery still work.

The same step also removes `base.group_system` and `base.group_erp_manager` from the bootstrap `admin` account, together with every group that implies either of them (it keeps `base.group_user`). It then checks that neither is left, and `--up` checks it again after the commit. It also removes the Primary Owner group from any other user who holds it, directly or through another group. Without this, `admin` could create a scheduled action or server action that runs as `uid=1` and bypass every Primary Owner check. The technical account `uid=1` (`SUPERUSER_ID`) can only be edited from the server console: not even the Primary Owner can change it through the web interface. From now on, only the Primary Owner (or the server console) can create, edit or delete scheduled actions, server actions, record rules and access rights. Anyone else gets "Seul le Propriétaire Principal (ou la console serveur) peut modifier…".

Scheduled actions that belonged to the demoted `admin` account, or to a Primary Owner who has just been replaced, pass to the new Primary Owner in the same step. Jobs owned by `uid=1` stay as they are, and inactive jobs stay inactive. A job still runs under the user named on it: that user can run the job's own action when the scheduler ticks, and nobody else can run it by hand. The "Run Manually" button (`method_direct_trigger`) is for the Primary Owner or the server console only, whoever the job belongs to. If a job is running at the moment the step runs, Odoo refuses to edit it and the step stops with a "currently being executed" message; run `--up` again a minute later.

Emergency recovery is done from the server over SSH, as `uid=1`, never through the bootstrap account:

```bash
docker compose --env-file "${ENV_FILE}" -f compose.prod.yaml --profile whatsapp \
    exec odoo-prod odoo shell -c /etc/odoo/odoo.conf --no-http
```

Incoming mail server setup, which switches the mail-fetch scheduled action on or off, falls under the same rule: do it as the Primary Owner or from the server console.

Populate `/opt/alter3d-odoo/runtime/config/odoo.prod.conf` (`root:alter3d-secrets`, mode `0640`):
- `proxy_mode = True`
- `list_db = False`
- `admin_passwd` hashed with PBKDF2/Argon2
- `db_host = postgres`, `db_user = alter3d_odoo_app`, `db_name = alter3d_prod`

Place Yalidine API credentials (if live courier booking is used) in `/opt/alter3d-odoo/secrets/yalidine.env` (`root:alter3d-secrets`, mode `0640`), then load them from Expéditions -> Comptes Transporteurs -> Charger secrets Yalidine.

---

## 4. Step 3: Cloudflare Option A Post-Quantum Tunnel & Edge TLS

### 4.1 Create the Tunnel
On a workstation or on the VPS:

```bash
cloudflared tunnel login
cloudflared tunnel create alter3d-fra-prod
```

Copy the generated `<TUNNEL_UUID>.json` to `/etc/cloudflared/tunnel.json` (`chmod 0600`) and update `/etc/cloudflared/config.yml` with the `tunnel:` UUID:

```yaml
tunnel: <TUNNEL_UUID>
credentials-file: /etc/cloudflared/tunnel.json
protocol: quic
post-quantum: true

ingress:
  - hostname: erp.alter3dprint.com
    path: ^/websocket
    service: http://127.0.0.1:28072
  - hostname: erp.alter3dprint.com
    service: http://127.0.0.1:28069
  - service: http_status:404
```

Route DNS in Cloudflare to the tunnel:

```bash
cloudflared tunnel route dns alter3d-fra-prod erp.alter3dprint.com
```

### 4.2 Enforce Edge TLS 1.3 + WAF Rate Limiting
Certificate lifetimes: CA/Browser Forum Ballot SC-081v3 caps the validity of public TLS certificates at 200 days from 15 March 2026, **100 days from 15 March 2027**, and 47 days from 15 March 2029. The public certificate lives on the Cloudflare edge and Cloudflare Universal SSL renews it automatically, so nobody renews anything by hand and the VPS never holds a public certificate. No key-type change is needed.

In the Cloudflare Dashboard for `alter3dprint.com`:
1. Under SSL/TLS -> Edge Certificates:
   - Set Minimum TLS Version to `TLS 1.3`.
   - Keep TLS 1.3 set to `Enabled`. Cloudflare then negotiates the `X25519MLKEM768` post-quantum hybrid key exchange with every client that offers it (current Chrome, Firefox, Edge, Safari).
   - Set Always Use HTTPS and HSTS to `Enabled` (`max-age=31536000; includeSubDomains`).
2. Under Security -> WAF -> Rate Limiting Rules:
   - Rule 1 (`/web/login` & `/alter-mobile/api/session`): block for 10 min when `> 15 POST requests / 1 min` per IP.
   - Rule 2 (`/bienvenue/*` WhatsApp Onboarding sheet): block for 10 min when `> 30 requests / 1 min` per IP.

---

## 5. Step 4: Cloudflare Email Routing + Brevo Free Outbound SMTP

### 5.1 Inbound `@alter3dprint.com` via Cloudflare Email Routing ($0/month)
1. In Cloudflare Dashboard -> Email -> Email Routing, click Enable Email Routing (adds Cloudflare MX + SPF records automatically).
2. Add & verify destination inboxes for Amine & Chahine, then create routing rules:
   - `contact@alter3dprint.com` forwards to the shared operations inbox.
   - `devis@alter3dprint.com` forwards to the commercial inbox.
   - `amine@alter3dprint.com` forwards to Chamil AMINE.
   - `chahine@alter3dprint.com` forwards to Cherouat Chahine.

### 5.2 Outbound Branded Email via Brevo Free SMTP (300 emails/day, $0/month)
1. In Brevo -> Senders, Domains & Dedicated IPs -> Domains, add `alter3dprint.com` and publish the Brevo DKIM TXT/CNAME records in Cloudflare DNS.
2. Combine SPF in a single TXT record on `alter3dprint.com`:
   ```text
   v=spf1 include:_spf.mx.cloudflare.net include:spf.brevo.com -all
   ```
3. Add a strict DMARC TXT record on `_dmarc.alter3dprint.com`:
   ```text
   v=DMARC1; p=quarantine; adkim=s; aspf=s; rua=mailto:contact@alter3dprint.com
   ```
4. In Brevo -> SMTP & API, generate a dedicated SMTP key (never your account password) and configure Odoo under Paramètres -> Technique -> Serveurs de messagerie sortants:
   - Set SMTP Server to `smtp-relay.brevo.com`.
   - Set SMTP Port to `587` (`TLS (STARTTLS)`).
   - Enter your Brevo SMTP login as Username.
   - Paste your Brevo SMTP key as Password.
   - Restrict the FROM Filter to `alter3dprint.com`.
5. Customize each co-founder's Cobalt/Carbon 3D email signature under Paramètres -> Utilisateurs -> Préférences -> Signature Email 3D. Under Option 4A, Devis, Proforma, BL, and Facture emails always open as reviewable drafts (`✉ Brouillon Email`) and never auto-send without human click.

---

## 6. Step 5: Launch Stack & Verify End-to-End

```bash
cd /opt/alter3d-odoo
sudo ./scripts/deploy-leaseweb-option-a.sh --up
```

`--up` ends the Odoo step with `PRIMARY_OWNER_BOUND <login>`. If that line is missing, the Primary Owner is not bound and the legacy fallback (lowest-ID Owner) decides who reads Line 1: fix `ALTER3D_PRIMARY_ADMIN_LOGIN` and run `--up` again.

Verify post-quantum tunnel & Edge TLS certificate from any external machine:

```bash
# 1. Confirm cloudflared post-quantum QUIC tunnel is active
sudo journalctl -u cloudflared-alter3d.service -n 30 --no-pager | grep -iE 'post-quantum|quic|registered'

# 2. Confirm TLS 1.3 + X25519MLKEM768 as negotiated by Cloudflare's edge with this client
#    (--curves needs OpenSSL 3.5 or newer; without it expect kex=X25519, which is a client limit, not an edge fault)
curl -fsSL --curves X25519MLKEM768 https://erp.alter3dprint.com/cdn-cgi/trace | grep -E '^(tls|kex)='

# 3. Confirm the certificate chain verifies and note its expiry
echo | openssl s_client -connect erp.alter3dprint.com:443 -servername erp.alter3dprint.com -verify_hostname erp.alter3dprint.com 2>/dev/null \
  | grep 'Verify return code'
echo | openssl s_client -connect erp.alter3dprint.com:443 -servername erp.alter3dprint.com 2>/dev/null | openssl x509 -noout -enddate

# 4. Confirm zero public ports are open on the Leaseweb VPS public IP
nmap -Pn -p 80,443,28069,28072,28080,25433 <LEASEWEB_PUBLIC_IPV4>
```

---

## 7. Step 6: Evolution API v2.3.7 Pairing & Line Privacy (`WA-LINE-PRIVACY-01`)

1. Sign in to `https://erp.alter3dprint.com` as Chamil AMINE (Primary Owner).
2. Open WhatsApp -> Paramètres WhatsApp:
   - Ligne 1 (Amine): set `Confidentialité` = `Privée (Amine uniquement)` (`private_primary_owner`) so private chats remain strictly invisible to all other ERP users, or `Partagée` if desired.
   - Ligne 2 (Atelier / Associés): set `Confidentialité` = `Partagée (Équipe / Associés)` (`shared_company`) and keep `Accueil auto-fiche client (/bienvenue)` enabled (`auto_onboarding_enabled = True`).
3. Click Connecter QR to pair via Evolution API `v2.3.7` (`http://evolution-api:8080` over the internal Docker bridge).
