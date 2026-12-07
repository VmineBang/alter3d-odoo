# ALTER3D Odoo 19.0 OCA Add-ons (LGPL-3 Only)

This directory is bind-mounted read-only into the `odoo:19.0` container at `/mnt/oca-addons`.

## Policy & Licensing Rules
- **Allowed license**: Strictly `LGPL-3` (with clean `LGPL-3` transitive dependencies and clean file headers — zero GPL/AGPL headers). **Never** add modules with non-`LGPL-3` headers or paid licenses here unless an explicit signed owner licensing exception is recorded in `decisions/`.
- **Pinning**: Every OCA repository or module placed here must be pinned to a verified `19.0` branch commit SHA recorded in [planning/OCA_MODULES_CATALOG.md](../planning/OCA_MODULES_CATALOG.md) and below.

## Vendored LGPL-3 Modules (`OCA/web` — Active Phases 0–13)

- **Source Repository:** `https://github.com/OCA/web`
- **Branch:** `19.0`
- **Cloned Commit SHA:** `381766628f66f5b5ade52bae4b2db692b852a6fe`
- **License Audit (`2026-11-24`):** Verified `"license": "LGPL-3"` in each `__manifest__.py`, clean `LGPL-3.0 or later` file headers across all source files, Python `py_compile` & XML well-formedness clean, and `LF` line endings enforced.

| Module | Version | License | Native Odoo Depends | Purpose in ALTER3D |
|---|---|---|---|---|
| `web_responsive` | `19.0.1.1.2` | `LGPL-3` | `web`, `web_tour`, `mail` | Responsive UI shell, App Drawer, sticky headers, and mobile/PWA layout (`APP-01`, `OD-04`, `P19`). |
| `web_company_context_highlight` | `19.0.1.0.0` | `LGPL-3` | `web`, `base_setup` | Highlights the company switcher when multiple companies are active to guard against accidental cross-company entry (`B-01`). |
| `web_notify` | `19.0.1.0.1` | `LGPL-3` | `web`, `bus`, `base`, `mail` | Real-time bus toast warnings (`V-D8`, `APP-01`, printer/maintenance alerts). |

## Phases 2–13 Candidate Audit Decisions
- **`stock_readonly` (`OCA/stock-logistics-workflow` `19.0`):** Intentionally omitted in Phase 2 (`planning/PHASE_2_DESIGN.md`) to keep the dependency graph minimal; exact per-role ACLs, cost-hiding guards, and `alter3d.stock.request` are enforced directly in `addons/alter3d_inventory`.
- **`account_statement_base` (`OCA/account-reconcile` `19.0`, commit `fa7be059`):** Audited and **not vendored** in Phase 3 (`planning/PHASE_3_4_DESIGN.md` §6) because `models/account_bank_statement_line.py` line 2 carries a non-`LGPL-3` header; native Odoo `19.0` bank statement reconciliation covers `P3-05` cleanly.
- **`mrp_bom_tracking` (`OCA/manufacture` `19.0`) & `base_cron_exclusion` (`OCA/server-tools` `19.0`):** Intentionally omitted in Wave 2 (`Phases 8–13`) to keep external OCA surface minimal; native `mrp.bom` / `mrp.production` + `alter3d_candles` (`Phase 11`) and PostgreSQL `SELECT ... FOR UPDATE` + idempotent keys in `alter3d_bambu_iot`, `alter3d_shipping`, and `alter3d_whatsapp` satisfy all concurrency and audit requirements under pure `LGPL-3`.

## Remaining Future Candidate Modules (Subject to File-Level Header Audit Before Vendoring)
- `OCA/server-tools` (`19.0`): `base_view_inheritance_extension` (`19.0.1.0.1`, optional candidate for Phase 19 UI restyling)

## Refresh / Verification Checklist
1. Confirm `__manifest__.py` declares `'license': 'LGPL-3'`, version `19.0.*`, clean `LGPL-3` headers across every `.py`/`.js`/`.xml` file, and zero non-`LGPL-3` dependencies.
2. Record the upstream repository URL, branch, and exact commit SHA above and in [planning/OCA_MODULES_CATALOG.md](../planning/OCA_MODULES_CATALOG.md).
3. Run `scripts/check-source.ps1` and `scripts/test-odoo.ps1` after adding or updating any OCA module.
