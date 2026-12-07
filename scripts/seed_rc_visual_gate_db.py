#!/usr/bin/env python3
"""Deterministic, Idempotent Pure-Synthetic DB Seed for RC Visual & WCAG Gates (05 & 06).

Ensures a freshly initialized or freshly tested `alter3d_test` (or `alter3d_dev`) database has:
  1. Active `fr_FR` language and `l10n_dz` chart of accounts on synthetic operational companies.
  2. Canonical synthetic users:
     - `alter3d_bootstrap_admin` ("Alter 3D Print Bootstrap Admin (Synthetic)")
     - `owner1.synthetic` ("Chamil AMINE")
     - `owner2.synthetic` ("Cherouat Chahine")
     - `mobile.empty.synthetic` ("Empty Company Mobile") scoped exclusively to an empty
       dedicated company `"Empty Company (Synthetic)"`, with password derived via
       `derive_empty_mobile_password(admin_password)`.
  3. Full dual-owner synthetic ERP simulation via `seed_full_erp_simulation.py`.
  4. Verified `(0, 0, 0, 0, 0)` operational counts on `"Empty Company (Synthetic)"`.

SAFETY:
- Refuses to execute on any database outside `ALLOWED_DEV_DBS`.
- Enforces `SEC4-L4` / `SEC5-M1` synthetic-company and zero-live-session checks before writing,
  then calls `res.company._assert_synthetic_db_safe(db_name)` before commit (rolling back on refusal).
- Never prints credentials.
"""
import hashlib
import os
import sys
from pathlib import Path

ALLOWED_DEV_DBS = {"alter3d_dev", "alter3d_test"}
CANONICAL_BOOTSTRAP_ADMIN_NAME = "Alter 3D Print Bootstrap Admin (Synthetic)"
EMPTY_MOBILE_COMPANY_NAME = "Empty Company (Synthetic)"
EMPTY_MOBILE_LOGIN = "mobile.empty.synthetic"
EMPTY_MOBILE_DERIVATION_SUFFIX = ":mobile.empty.synthetic:rc18"


def derive_empty_mobile_password(admin_password: str) -> str:
    """Single source of truth for the distinct synthetic `mobile.empty.synthetic` password."""
    override = os.environ.get("ALTER3D_EMPTY_MOBILE_PASSWORD")
    if override:
        return override
    return hashlib.sha256(
        (str(admin_password) + EMPTY_MOBILE_DERIVATION_SUFFIX).encode("utf-8")
    ).hexdigest()[:24]


def _load_secret_file(path_str: str) -> None:
    p = Path(path_str)
    if not p.is_file():
        return
    for raw_line in p.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


def run_seed_visual_gate_db(db_name: str = "alter3d_test") -> dict:
    if db_name not in ALLOWED_DEV_DBS:
        raise RuntimeError(
            f"Refused: seed_rc_visual_gate_db.py runs only on {sorted(ALLOWED_DEV_DBS)}, got {db_name!r}"
        )

    _load_secret_file("/run/alter3d_secrets/visual_gate.env")
    admin_login = os.environ.get("BOOT_ADMIN_LOGIN") or os.environ.get("ODOO_SYNTHETIC_ADMIN_LOGIN")
    admin_pw = os.environ.get("BOOT_ADMIN_PW") or os.environ.get("ODOO_SYNTHETIC_ADMIN_PASSWORD")
    if not admin_login or not admin_pw:
        raise RuntimeError("Missing BOOT_ADMIN_LOGIN / BOOT_ADMIN_PW for synthetic visual gate seed.")

    empty_pw = derive_empty_mobile_password(admin_pw)

    import odoo
    from odoo import Command, SUPERUSER_ID, api

    odoo.tools.config.parse_config(["-c", "/etc/odoo/odoo.conf", "-d", db_name])
    reg = odoo.modules.registry.Registry(db_name)

    with reg.cursor() as cr:
        su = api.Environment(cr, SUPERUSER_ID, {})
        synth_co = su.ref("alter3d_core.company_alter_3d_print_synthetic", raise_if_not_found=False)
        if not synth_co:
            raise RuntimeError(
                "SEC4-L4 Refused: synthetic company alter3d_core.company_alter_3d_print_synthetic is missing."
            )
        for model_name in (
            "alter3d.whatsapp.session",
            "alter3d.courier.account",
            "alter3d.ai.provider",
            "alter3d.ai.voice.engine",
        ):
            if model_name in su:
                live_cnt = su[model_name].sudo().search_count(
                    [("transport_mode", "=", "live"), ("live_authorized", "=", True)]
                )
                if live_cnt:
                    raise RuntimeError(
                        f"SEC4-L4 Refused: DB {db_name!r} has {live_cnt} live-authorized {model_name} record(s)."
                    )
        if "alter3d.whatsapp.message" in su:
            real_msg_cnt = su["alter3d.whatsapp.message"].sudo().search_count([("is_synthetic", "=", False)])
            if real_msg_cnt:
                raise RuntimeError(
                    f"SEC5-M1 Refused: DB {db_name!r} has {real_msg_cnt} non-synthetic WhatsApp message(s)."
                )

        fr_lang = su["res.lang"].with_context(active_test=False).search([("code", "=", "fr_FR")], limit=1)
        if fr_lang and not fr_lang.active:
            fr_lang.write({"active": True})

        dz_country = su.ref("base.dz", raise_if_not_found=False)
        candle_co = su.ref("alter3d_core.company_alter_candle_synthetic", raise_if_not_found=False)
        if candle_co and not candle_co.active:
            candle_co.write({"active": True})

        # Dedicated empty synthetic company for Gate 06 reachable empty-Odoo mobile proof
        empty_co = su["res.company"].with_context(active_test=False).search(
            [("name", "=", EMPTY_MOBILE_COMPANY_NAME)], limit=1
        )
        if not empty_co:
            co_vals = {"name": EMPTY_MOBILE_COMPANY_NAME}
            if dz_country:
                co_vals["country_id"] = dz_country.id
            empty_co = su["res.company"].create(co_vals)
        elif not empty_co.active:
            empty_co.write({"active": True})

        for co in [c for c in (synth_co, candle_co) if c]:
            has_sale = su["account.journal"].with_company(co).search(
                [("company_id", "=", co.id), ("type", "=", "sale")], limit=1
            )
            if not has_sale:
                su["account.chart.template"].try_loading("dz", company=co, install_demo=False)

        if "stock.warehouse" in su and hasattr(su["stock.warehouse"], "_bootstrap_company_warehouses_and_zones"):
            su["stock.warehouse"]._bootstrap_company_warehouses_and_zones()

        grp_user = su.ref("base.group_user")
        grp_sys = su.ref("base.group_system")
        grp_owner = su.ref("alter3d_security.group_alter3d_owner")
        grp_mgr = su.ref("alter3d_security.group_alter3d_manager")
        grp_partner = su.ref("alter3d_security.group_alter3d_partner", raise_if_not_found=False)
        grp_sales = su.ref("sales_team.group_sale_salesman_all_leads", raise_if_not_found=False)
        grp_acc = su.ref("account.group_account_invoice", raise_if_not_found=False)

        linked_cids = [synth_co.id] + ([candle_co.id] if candle_co else [])
        owner_gids = [g.id for g in (grp_user, grp_owner, grp_mgr, grp_partner) if g]
        admin_gids = [g.id for g in (grp_user, grp_sys, grp_owner, grp_mgr, grp_partner) if g]
        empty_gids = [g.id for g in (grp_user, grp_mgr, grp_sales, grp_acc) if g]

        def upsert_user(login, name, pw, co_id, co_ids, gids, email):
            user = su["res.users"].with_context(active_test=False).search([("login", "=", login)], limit=1)
            vals = {
                "name": name,
                "login": login,
                "password": pw,
                "email": email,
                "active": True,
                "lang": "fr_FR",
                "company_id": co_id,
                "company_ids": [Command.set(co_ids)],
                "group_ids": [Command.link(g) for g in gids],
            }
            if user:
                user.write(vals)
            else:
                vals["group_ids"] = [Command.set(gids)]
                user = su["res.users"].create(vals)
            return user

        upsert_user(
            admin_login,
            CANONICAL_BOOTSTRAP_ADMIN_NAME,
            admin_pw,
            synth_co.id,
            linked_cids,
            admin_gids,
            "bootstrap.admin@synthetic.alter3d.local",
        )
        upsert_user(
            "owner1.synthetic",
            "Chamil AMINE",
            admin_pw,
            synth_co.id,
            linked_cids,
            owner_gids,
            "owner1@synthetic.alter3d.local",
        )
        upsert_user(
            "owner2.synthetic",
            "Cherouat Chahine",
            admin_pw,
            synth_co.id,
            linked_cids,
            owner_gids,
            "owner2@synthetic.alter3d.local",
        )
        upsert_user(
            EMPTY_MOBILE_LOGIN,
            "Empty Company Mobile",
            empty_pw,
            empty_co.id,
            [empty_co.id],
            empty_gids,
            "mobile.empty@synthetic.alter3d.local",
        )
        su.flush_all()
        su["res.company"]._assert_synthetic_db_safe(db_name)
        cr.commit()

    # Run full dual-owner synthetic simulation on Alter 3D Print (Synthetic)
    scripts_dir = str(Path(__file__).resolve().parent)
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import seed_full_erp_simulation

    seed_full_erp_simulation.run_full_simulation(db_name)

    # Final assertion: empty synthetic company has strictly zero operational records
    with reg.cursor() as cr:
        su = api.Environment(cr, SUPERUSER_ID, {})
        empty_co = su["res.company"].search([("name", "=", EMPTY_MOBILE_COMPANY_NAME)], limit=1)
        assert empty_co, f"Missing {EMPTY_MOBILE_COMPANY_NAME}"
        counts = (
            su["sale.order"].search_count([("company_id", "=", empty_co.id)]),
            su["alter3d.print.job"].search_count([("company_id", "=", empty_co.id)]),
            su["alter3d.filament.spool"].search_count([("company_id", "=", empty_co.id)]),
            su["alter3d.shipment"].search_count([("company_id", "=", empty_co.id)]),
            su["alter3d.whatsapp.contact"].search_count([("company_id", "=", empty_co.id)]),
        )
        assert counts == (0, 0, 0, 0, 0), f"{EMPTY_MOBILE_COMPANY_NAME} is not empty: {counts}"
        empty_u = su["res.users"].search([("login", "=", EMPTY_MOBILE_LOGIN)], limit=1)
        assert empty_u and empty_u.company_id.id == empty_co.id and empty_u.company_ids.ids == [empty_co.id], (
            "mobile.empty.synthetic company isolation failed"
        )
        admin_u = su["res.users"].search([("login", "=", admin_login)], limit=1)
        assert admin_u and admin_u.name == CANONICAL_BOOTSTRAP_ADMIN_NAME, (
            f"Unexpected bootstrap admin name: {admin_u.name if admin_u else None!r}"
        )

    summary = {
        "db": db_name,
        "empty_company_id": empty_co.id,
        "empty_company_counts": counts,
        "empty_mobile_login": EMPTY_MOBILE_LOGIN,
        "admin_display_name": CANONICAL_BOOTSTRAP_ADMIN_NAME,
    }
    print(f"RC_VISUAL_GATE_DB_SEEDED: {summary}")
    return summary


if __name__ == "__main__":
    raw_args = sys.argv[1:]
    if len(raw_args) >= 2 and raw_args[0] == "--db":
        target_db = raw_args[1]
    elif raw_args and not raw_args[0].startswith("-"):
        target_db = raw_args[0]
    else:
        target_db = os.environ.get("ODOO_TEST_DB", "alter3d_test")
    run_seed_visual_gate_db(target_db)
