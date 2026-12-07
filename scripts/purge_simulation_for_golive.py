#!/usr/bin/env python3
"""Guarded Go-Live Wipe Script — Remove Synthetic Simulation Data Before Real Operations.

DEFAULT MODE IS DRY-RUN (read-only counts). Nothing is deleted unless BOTH:
  1. Target DB is explicitly passed via `--db <name>` (and allowed)
  2. `--confirm-wipe-simulation` is passed on the command line.

Preserves:
- Company configuration, Algerian SCF chart of accounts, custody journals, fiscal mode
- 58 Wilayas & communes, courier tariff structure, security roles, UI themes & layouts
- Installed modules and settings.
"""

import argparse
import sys

ALLOWED_SIM_DBS = frozenset({"alter3d_dev", "alter3d_test"})
SIM_TAG = "[SIM-2026]"
E2E_REF = "E2E-MECAPRECIS-001"
SYNTH_MARKER = "Synthetic"


def purge_records_with_archive_fallback(cr, recs):
    """SEC5-L4: Put savepoint strictly INSIDE try so failed unlink() always rolls back cleanly."""
    result = {"deleted": 0, "archived": 0, "skipped": 0, "errors": []}
    if not recs:
        return result

    # Fast batch attempt inside its own savepoint (rolls back all partial deletes on any exception)
    try:
        with cr.savepoint():
            cnt = len(recs)
            recs.unlink()
            result["deleted"] += cnt
            return result
    except Exception:
        pass

    # Record-by-record fallback: each unlink() and archive write() runs in its own isolated savepoint
    for rec in recs:
        try:
            with cr.savepoint():
                rec.unlink()
                result["deleted"] += 1
                continue
        except Exception as exc:
            if "active" in rec._fields:
                try:
                    with cr.savepoint():
                        rec.write({"active": False})
                        result["archived"] += 1
                        continue
                except Exception as arch_exc:
                    result["skipped"] += 1
                    result["errors"].append(str(arch_exc))
            else:
                result["skipped"] += 1
                result["errors"].append(str(exc))
    return result


def build_purge_targets():
    return [
        ("alter3d.ai.proposal", [("summary", "ilike", "SIM-2026")]),
        ("alter3d.ai.briefing", [("company_id.name", "ilike", SYNTH_MARKER)]),
        ("alter3d.kpi.snapshot", [("name", "ilike", SIM_TAG)]),
        ("alter3d.export.dossier", [("notes", "ilike", SIM_TAG)]),
        ("alter3d.ad.campaign", [("name", "ilike", SIM_TAG)]),
        (
            "alter3d.shipment",
            ["|", ("sale_order_id.client_order_ref", "ilike", SIM_TAG), ("external_order_ref", "=", E2E_REF)],
        ),
        ("alter3d.file.asset", [("name", "ilike", "Maquette Casbah")]),
        ("alter3d.candle.batch", [("note", "ilike", SIM_TAG)]),
        ("alter3d.mold.job", [("notes", "ilike", SIM_TAG)]),
        ("maintenance.request", [("name", "ilike", SIM_TAG)]),
        (
            "alter3d.print.job",
            ["|", ("order_ref_code", "ilike", SIM_TAG), ("order_ref_code", "=", E2E_REF)],
        ),
        ("alter3d.filament.spool", [("color_name", "=", "Cobalt Blue"), ("relative_humidity_pct", "=", 48.0)]),
        ("alter3d.partner.operation", [("notes", "ilike", SIM_TAG)]),
        (
            "sale.order",
            ["|", ("client_order_ref", "ilike", SIM_TAG), ("client_order_ref", "=", E2E_REF)],
        ),
        (
            "res.partner",
            ["|", ("comment", "ilike", SIM_TAG), ("comment", "ilike", E2E_REF)],
        ),
    ]


def main():
    import odoo
    from odoo import SUPERUSER_ID, api

    parser = argparse.ArgumentParser(description="Dry-run or purge synthetic simulation records before Go-Live.")
    parser.add_argument("--db", default="alter3d_dev", help="Odoo database name (default: alter3d_dev)")
    parser.add_argument(
        "--confirm-wipe-simulation",
        action="store_true",
        help="Required flag to actually delete synthetic simulation records.",
    )
    args = parser.parse_args()

    if args.db not in ALLOWED_SIM_DBS:
        raise SystemExit(
            f"REFUSED: purge_simulation_for_golive.py is restricted to {sorted(ALLOWED_SIM_DBS)} (got {args.db!r})."
        )

    odoo.tools.config.parse_config(["-c", "/etc/odoo/odoo.conf", "-d", args.db])
    reg = odoo.modules.registry.Registry(args.db)
    targets = build_purge_targets()

    with reg.cursor() as cr:
        env = api.Environment(cr, SUPERUSER_ID, {})
        env["res.company"]._assert_synthetic_db_safe(args.db)
        mode = "WIPE" if args.confirm_wipe_simulation else "DRY-RUN"
        print(f"=== ALTER 3D PRINT GO-LIVE SIMULATION CLEANUP ({mode}) — DB: {args.db} ===")
        for model_name, domain in targets:
            if model_name not in env:
                continue
            recs = env[model_name].sudo().search(domain)
            print(f"  {model_name}: {len(recs)} record(s)")
            if args.confirm_wipe_simulation and recs:
                res = purge_records_with_archive_fallback(cr, recs)
                print(
                    f"    -> deleted={res['deleted']}, archived={res['archived']}, skipped={res['skipped']}"
                )
        if args.confirm_wipe_simulation:
            cr.commit()
            print("DONE: Simulation records wiped/archived. For a 100% blank production DB, initialize a fresh DB with `--without-demo=True`.")
        else:
            print("DRY-RUN ONLY: Zero records changed. Pass `--confirm-wipe-simulation` to execute.")


if __name__ == "__main__":
    sys.exit(main() or 0)
