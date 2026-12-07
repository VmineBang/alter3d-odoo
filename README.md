<div align="center">

![Alter 3D Print ERP](docs/assets/alter3d-hero-banner.png)

<p>
  <img src="https://img.shields.io/badge/Odoo-19.0%20Community-714B67?style=for-the-badge&logo=odoo&logoColor=white" alt="Odoo 19.0" />
  <img src="https://img.shields.io/badge/PostgreSQL-16-336791?style=for-the-badge&logo=postgresql&logoColor=white" alt="PostgreSQL 16" />
  <img src="https://img.shields.io/badge/OWL%202-Cobalt%20UI-166FFF?style=for-the-badge" alt="OWL 2" />
  <img src="https://img.shields.io/badge/Capacitor-Mobile%20App-1199EE?style=for-the-badge&logo=capacitor&logoColor=white" alt="Capacitor Mobile" />
  <img src="https://img.shields.io/badge/Cloudflare-Post--Quantum%20Tunnel-F38020?style=for-the-badge&logo=cloudflare&logoColor=white" alt="Cloudflare Tunnel" />
  <img src="https://img.shields.io/badge/License-LGPL--3.0-22C55E?style=for-the-badge" alt="LGPL-3" />
</p>

<h3>Industrial Additive Manufacturing, Custom Prototyping &amp; Operations Platform</h3>

<p>
  Built on <strong>Odoo 19.0 Community</strong> for <strong>Alter 3D Print</strong> (Algeria) &mdash; unifying CAD/3MF quoting,
  Bambu Lab fleet telemetry, gram-level filament inventory, silicone mold casting, 3-caisse DZD treasury,
  58-wilaya Yalidine COD shipping, dual-line WhatsApp CRM, and a synchronized Capacitor mobile app.
</p>

</div>

---

## Interface Showcase

<table>
  <tr>
    <td width="50%">
      <strong>Cobalt Dark Workspace &amp; Lateral Navigation Rail</strong><br/>
      <img src="docs/assets/01-workspace-overview-dark.png" alt="Alter 3D Print ERP Overview Dashboard" />
    </td>
    <td width="50%">
      <strong>Open-Shelf Modular Applications Launcher</strong><br/>
      <img src="docs/assets/02-apps-dock-dark.png" alt="Open Shelf Applications Launcher" />
    </td>
  </tr>
  <tr>
    <td width="50%">
      <strong>Gram-Tracked Filament Spools, Moisture &amp; Polymer Filters</strong><br/>
      <img src="docs/assets/03-bambu-fleet-spools.png" alt="Gram-Tracked Filament Spools & Moisture Matrix" />
    </td>
    <td width="50%">
      <strong>Commercial Quotes, Deposits &amp; Branded Algerian Documents</strong><br/>
      <img src="docs/assets/04-sales-devis.png" alt="Commercial Quotes & Orders" />
    </td>
  </tr>
</table>

<p align="center">
  <strong>Synchronized Mobile App (Android Capacitor &mdash; Dark, Mix &amp; Light Modes, FR/EN)</strong><br/>
  <img src="docs/assets/05-mobile-app-3skins.png" alt="Alter 3D Print Mobile App Dark Mix Light" />
</p>

---

## Production Architecture

```mermaid
flowchart LR
    U["Browser / Android App (FR/EN)"] -->|"TLS 1.3 + X25519MLKEM768"| CF["Cloudflare Edge WAF &amp; Rate Limits"]
    CF -->|"Post-Quantum QUIC Tunnel (0 inbound web ports)"| CFD["cloudflared Daemon"]
    CFD -->|"127.0.0.1:28069"| ODOO["Odoo 19.0 Community (26 Custom Add-ons)"]
    CFD -->|"127.0.0.1:28072 (/websocket)"| GEV["Odoo Gevent Bus"]
    ODOO -->|"NOSUPERUSER Role (alter3d_odoo)"| PG["PostgreSQL 16"]
    ODOO -->|"Internal Bridge Only"| EVO["Evolution API v2.3.7 (WhatsApp)"]
    EVO -->|"NOSUPERUSER Role (alter3d_evolution)"| PG
```

---

## Domain Architecture (26 Custom Modules)

| Domain | Add-ons | Key Capabilities |
| :--- | :--- | :--- |
| **Core &amp; Governance** | `alter3d_core`, `alter3d_security`, `alter3d_ops_hardening`, `alter3d_workspace_ui` | Multi-company isolation, 12-role RBAC matrix, Primary Owner technical lock, audit log with hash chain, Dark/Light/Mix Cobalt UI &amp; role-scoped dashboards. |
| **Commercial &amp; Treasury** | `alter3d_contacts`, `alter3d_sales`, `alter3d_finance`, `alter3d_documents`, `alter3d_analytics` | Separated Customer/Supplier role tables, Devis &rarr; Proforma &rarr; BL &rarr; Facture workflow, Bon Simplifi&eacute; &amp; Official VAT fiscal modes, 3-Caisse DZD treasury, GL reconciliation (`0.00 DA` drift), SVG-branded A4/A6 print layouts. |
| **3D Production &amp; Hardware** | `alter3d_files`, `alter3d_print_engine`, `alter3d_filament`, `alter3d_printer_hub`, `alter3d_bambu_iot`, `alter3d_molds`, `alter3d_maintenance`, `alter3d_candles` | Private STL/3MF/STEP/OBJ/GLB file vault, 3MF mesh/weight parser, gram-tracked filament spools, immutable print attempts, Bambu Lab P1S/A1 AMS integration, silicone mold batching, preventive maintenance &amp; candle MTS. |
| **Logistics &amp; Messaging** | `alter3d_shipping`, `alter3d_whatsapp`, `alter3d_social_hub`, `alter3d_ai_copilot` | 58-wilaya Yalidine Home/Stop-Desk tariffs, COD anti-retour scoring, dual-line WhatsApp (private Line 1 + shared operations Line 2), customer onboarding form (`/bienvenue`), pluggable assistant gateway with PII scrubbing. |
| **Commerce &amp; Mobile** | `alter3d_ecommerce`, `alter3d_landing_cod`, `alter3d_ads_roi`, `alter3d_export`, `mobile_app/` | Dual storefront engine, COD landing funnels, parallel-market EUR/USD true net ROAS tracker, export dossiers, and Capacitor mobile app (`cleartext: false`). |

---

## Security &amp; Reliability Guarantees

- **Zero Inbound Web Ports**: Production runs behind a Cloudflare Post-Quantum (`X25519MLKEM768`) tunnel; UFW closes ports `80`, `443`, `5432`, `28069`, and `28080` externally.
- **Primary Owner Authority Lock**: Production binding promotes one named Primary Owner, strips `base.group_system` and `base.group_erp_manager` from the bootstrap `admin` account, guards `ir.cron`, `ir.actions.server`, `ir.rule`, `ir.model.access`, and `res.groups` server-side, and keeps `uid=1` console-only.
- **Least-Privilege PostgreSQL Roles**: Dedicated `NOSUPERUSER` database roles separate Odoo (`alter3d_prod`) from Evolution API (`alter3d_evolution`) with revoked cross-database access.
- **Verified Accounting Integrity**: Automated installation, idempotent upgrade (`377/377` tests), and 12-scenario double-entry GL reconciliation (`0.00 DA` drift).

---

## Local Development Quickstart

```powershell
# 1. Create local environment file (never commit .env)
Copy-Item .env.example .env

# 2. Boot isolated local Docker stack (127.0.0.1:28069)
powershell -ExecutionPolicy Bypass -File scripts/up.ps1

# 3. Run static hygiene checks & full install/upgrade test suite
powershell -ExecutionPolicy Bypass -File scripts/check-source.ps1
powershell -ExecutionPolicy Bypass -File scripts/test-odoo.ps1
powershell -ExecutionPolicy Bypass -File scripts/run-wave6-audit.ps1
```

## Production Deployment

See [docs/LEASEWEB_OPTION_A_DEPLOY.md](docs/LEASEWEB_OPTION_A_DEPLOY.md) and [docs/MAINTENANCE_UPDATES_AND_SECURITY_PLAYBOOK.md](docs/MAINTENANCE_UPDATES_AND_SECURITY_PLAYBOOK.md) for the hardened Ubuntu 24.04 LTS + Docker Compose + Cloudflare Tunnel deployment and encrypted off-site backup runbook.

---

<p align="center">
  <strong>Alter 3D Print</strong> &middot; <a href="https://alter3dprint.com">alter3dprint.com</a> &middot; Licensed under LGPL-3.0
</p>
