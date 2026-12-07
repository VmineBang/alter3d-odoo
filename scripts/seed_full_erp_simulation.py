#!/usr/bin/env python3
"""Full Dual-Owner (Amine & Chahine) End-to-End Alter 3D Print ERP Simulation (Dev/Staging DB Only).

Populates realistic, connected synthetic operations across all 24 Phases in `alter3d_dev`
under both Operational Co-Owners (Chamil AMINE and Cherouat Chahine) so every screen,
workflow, approval trail, and AI Assistant query can be tested live and captured in the
Light-Mode Operations Manual.

SAFETY:
- Refuses to execute on any database not in ALLOWED_DEV_DBS.
- Zero external HTTP dispatches (all WhatsApp, Yalidine, Bambu, AI & ElevenLabs records stay
  strictly in offline simulation mode).
- Cleanly reversible via `scripts/purge_simulation_for_golive.py --db alter3d_dev --confirm-wipe-simulation`.
"""

import base64
import io
import os
import sys
import zipfile
from datetime import timedelta

import odoo
from odoo import Command, SUPERUSER_ID, api, fields

ALLOWED_DEV_DBS = {"alter3d_dev", "alter3d_test"}
SIM_TAG = "[SIM-2026]"


def _png_b64(bg=(240, 244, 250), accent=(22, 111, 255)):
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (160, 160), bg)
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((14, 14, 146, 146), radius=24, outline=accent, width=8)
    draw.ellipse((46, 46, 114, 114), outline=(15, 23, 42), width=6)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue())


def _sample_3mf_bytes(part_name="Boitier_Capteur_IP65.stl", weight_g=145.0):
    png = base64.b64decode(_png_b64())
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "Metadata/slice_info.config",
            f"""<?xml version="1.0" encoding="UTF-8"?>
<config><plate>
  <metadata key="index" value="1"/>
  <metadata key="prediction" value="7200"/>
  <metadata key="weight" value="{weight_g}"/>
  <filament id="1" type="PETG" color="#166FFF" used_g="{weight_g}" used_m="48.2"/>
  <object name="{part_name}" identify_id="201"/>
</plate></config>""",
        )
        zf.writestr("Metadata/plate_1.png", png)
        zf.writestr("Metadata/top_1.png", png)
    return buf.getvalue()


def _safe_step(cr, label, results, fn):
    try:
        with cr.savepoint():
            results[label] = fn()
    except Exception as exc:
        results[label] = f"WARN: {type(exc).__name__}: {exc}"


def run_full_simulation(db_name="alter3d_dev"):
    if db_name not in ALLOWED_DEV_DBS:
        raise RuntimeError(
            f"Refused: seed_full_erp_simulation.py runs only on {sorted(ALLOWED_DEV_DBS)}, got {db_name!r}"
        )

    # First ensure the core E2E Mecaprecis chain exists
    scripts_dir = os.path.dirname(os.path.abspath(__file__))
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    try:
        import seed_e2e_workshop_demo
        seed_e2e_workshop_demo.run_seed(db_name)
    except Exception as exc:
        print(f"BASE_SEED_NOTE: {exc}")

    odoo.tools.config.parse_config(["-c", "/etc/odoo/odoo.conf", "-d", db_name])
    reg = odoo.modules.registry.Registry(db_name)
    results = {}

    with reg.cursor() as cr:
        su = api.Environment(cr, SUPERUSER_ID, {})
        from seed_e2e_workshop_demo import _assert_synthetic_db_safe
        company, amine = _assert_synthetic_db_safe(su, db_name)
        candle_co = (
            su.ref("alter3d_core.company_alter_candle_synthetic", raise_if_not_found=False)
            or su["res.company"].with_context(active_test=False).search([("name", "ilike", "Layl")], limit=1)
        )
        if candle_co and not candle_co.active:
            candle_co.sudo().write({"active": True})
        cid = company.id
        linked_cids = [cid] + ([candle_co.id] if candle_co else [])
        results["company"] = f"{company.name} (id={cid})"

        # 0. Ensure Both Co-Owners (Amine & Chahine) + Admin Bootstrap are Operational Owners in Alter 3D Print + Layl
        grp_owner = su.ref("alter3d_security.group_alter3d_owner")
        grp_manager = su.ref("alter3d_security.group_alter3d_manager")
        grp_partner = su.ref("alter3d_security.group_alter3d_partner", raise_if_not_found=False)
        owner_groups = [grp_owner.id, grp_manager.id] + ([grp_partner.id] if grp_partner else [])

        amine = su["res.users"].search([("login", "=", "owner1.synthetic")], limit=1)
        chahine = su["res.users"].search([("login", "=", "owner2.synthetic")], limit=1)
        admin_u = su["res.users"].search([("login", "=", "alter3d_bootstrap_admin")], limit=1)
        if amine:
            amine.write({
                "name": "Chamil AMINE",
                "company_id": cid,
                "company_ids": [Command.link(c) for c in linked_cids],
                "group_ids": [Command.link(g) for g in owner_groups],
                "lang": "fr_FR",
            })
            amine.partner_id.write({"phone": "0550000191"})
        if chahine:
            chahine.write({
                "name": "Cherouat Chahine",
                "company_id": cid,
                "company_ids": [Command.link(c) for c in linked_cids],
                "group_ids": [Command.link(g) for g in owner_groups],
                "lang": "fr_FR",
            })
            chahine.partner_id.write({"phone": "0550000192"})
        if admin_u:
            admin_u.write({
                "company_id": cid,
                "company_ids": [Command.link(c) for c in linked_cids],
                "group_ids": [Command.link(g) for g in owner_groups],
                "lang": "fr_FR",
            })
        su.flush_all()
        su.invalidate_all()
        su.registry.clear_cache()

        amine_env = api.Environment(cr, amine.id if amine else SUPERUSER_ID, {"allowed_company_ids": [cid], "company_id": cid})
        chahine_env = api.Environment(cr, chahine.id if chahine else SUPERUSER_ID, {"allowed_company_ids": [cid], "company_id": cid})
        sales_u = su["res.users"].search([("login", "=", "sales.synthetic")], limit=1) or amine
        ship_u = su["res.users"].search([("login", "=", "shipping.synthetic")], limit=1) or chahine
        op_u = su["res.users"].search([("login", "=", "operator.synthetic")], limit=1) or chahine
        sales_env = api.Environment(cr, sales_u.id, {"allowed_company_ids": [cid], "company_id": cid})
        ship_env = api.Environment(cr, ship_u.id, {"allowed_company_ids": [cid], "company_id": cid})
        op_env = api.Environment(cr, op_u.id, {"allowed_company_ids": [cid], "company_id": cid})

        # Ensure custody journals & chart of accounts exist
        if hasattr(company, "_alter3d_apply_scf_fixups"):
            company._alter3d_apply_scf_fixups()
        if hasattr(company, "_alter3d_ensure_custody_journals"):
            company._alter3d_ensure_custody_journals()

        results["owners"] = f"Amine(id={amine.id}, login={amine.login}) & Chahine(id={chahine.id}, login={chahine.login})"

        # 1. Dual-Owner Shareholding & Partner Operations (Amine <-> Chahine)
        def _seed_partner_ops():
            POp = amine_env["alter3d.partner.operation"].with_company(cid)
            op1 = POp.sudo().search([("company_id", "=", cid), ("notes", "ilike", f"{SIM_TAG} Apport imprimante")], limit=1)
            if not op1:
                op1 = POp.create({
                    "company_id": cid,
                    "partner_user_id": amine.id,
                    "partner_label": "Chamil AMINE",
                    "operation_type": "capital_contribution",
                    "amount": 185000.0,
                    "date": fields.Date.today() - timedelta(days=5),
                    "notes": f"{SIM_TAG} Apport imprimante Bambu Lab P1S + AMS (Amine -> validé par Chahine)",
                })
                if op1.state == "draft" and hasattr(op1, "action_approve"):
                    chahine_env["alter3d.partner.operation"].browse(op1.id).action_approve()
            op2 = POp.sudo().search([("company_id", "=", cid), ("notes", "ilike", f"{SIM_TAG} Avance cire")], limit=1)
            if not op2:
                op2 = chahine_env["alter3d.partner.operation"].with_company(cid).create({
                    "company_id": cid,
                    "partner_user_id": chahine.id,
                    "partner_label": "Cherouat Chahine",
                    "operation_type": "expense_reimbursement",
                    "amount": 28500.0,
                    "date": fields.Date.today() - timedelta(days=2),
                    "notes": f"{SIM_TAG} Avance cire soja & silicone RTV-2 (Chahine -> validé par Amine)",
                })
                if op2.state == "draft" and hasattr(op2, "action_approve"):
                    amine_env["alter3d.partner.operation"].browse(op2.id).action_approve()
            return f"ops=[{op1.name}:{op1.state}, {op2.name}:{op2.state}]"

        _safe_step(cr, "partner_ops", results, _seed_partner_ops)

        # 2. Additional Realistic Algerian Clients & Suppliers
        dz_country = su.ref("base.dz", raise_if_not_found=False)
        clients = {}

        def _seed_contacts():
            Partner = amine_env["res.partner"].with_company(cid)
            specs = [
                ("arch", "Cabinet Architecture Casbah", "customer", "+213 550 00 01 02", "contact@casbah-arch.synthetic.local", "18 Rue Didouche Mourad", "Alger Centre", "fr"),
                ("hotel", "Hôtel El Aurassi Events", "customer", "+213 550 00 01 03", "events@aurassi-sim.synthetic.local", "2 Bd Frantz Fanon", "Alger", "fr"),
                ("yasmine", "Yasmine Benali (Oran)", "customer", "+213 550 00 01 04", "yasmine.benali@synthetic.local", "12 Bd Millénium", "Oran", "ar"),
                ("sup_fil", "Maghreb 3D Filament Import", "supplier", "+213 550 00 01 05", "ventes@maghreb3d.synthetic.local", "Zone Activité Baba Ali", "Alger", "fr"),
                ("sup_chem", "Chimie Silicone & Cire Blida", "supplier", "+213 550 00 01 06", "commandes@chimie-blida.synthetic.local", "Route de Boufarik", "Blida", "fr"),
            ]
            for key, name, role, phone, email, street, city, lang in specs:
                rec = Partner.sudo().search([("company_id", "=", cid), ("name", "=", name)], limit=1)
                if not rec:
                    vals = {
                        "name": name,
                        "company_id": cid,
                        "alter3d_partner_role": role,
                        "phone": phone,
                        "email": email,
                        "street": street,
                        "city": city,
                        "country_id": dz_country.id if dz_country else False,
                        "comment": f"{SIM_TAG} Contact simulation complet",
                    }
                    if role == "customer":
                        vals.update({
                            "customer_rank": 1,
                            "alter3d_first_source": "whatsapp",
                            "alter3d_wa_phone": phone.replace(" ", ""),
                            "alter3d_wa_language": lang,
                        })
                    else:
                        vals["supplier_rank"] = 1
                    rec = Partner.create(vals)
                if role == "customer" and rec.alter3d_wa_transactional_consent != "granted":
                    rec.action_wa_grant_order_updates()
                clients[key] = rec
            return f"seeded={len(clients)} contacts"

        _safe_step(cr, "contacts", results, _seed_contacts)

        # 2b. Ensure Workshop 3D Printers & Client Piece Intake exist (SEC-R10 N1: non-empty pages 09 & 13)
        def _seed_printers_and_pieces():
            Printer = su["alter3d.printer"].with_company(cid)
            p_field = "printer_model" if "printer_model" in Printer._fields else ("model_key" if "model_key" in Printer._fields else None)
            created_p = []
            for pname, pcode, pmodel in (
                ("Bambu Lab P1S + AMS (Atelier 01)", "PRT-P1S-01", "bambu_p1s_ams"),
                ("Bambu Lab A1 + AMS Lite (Atelier 02)", "PRT-A1-02", "bambu_a1_ams_lite"),
            ):
                pr = Printer.search([("company_id", "=", cid), ("name", "ilike", pname.split("(")[0].strip())], limit=1)
                if not pr:
                    pvals = {"name": pname, "code": pcode, "company_id": cid, "ownership_type": "owned_fleet"}
                    if p_field:
                        pvals[p_field] = pmodel
                    pr = Printer.create(pvals)
                created_p.append(pr.name)

            Piece = su["alter3d.client.piece"].with_company(cid)
            p_owner = clients.get("arch") or su["res.partner"].search([("company_id", "=", cid), ("alter3d_partner_role", "=", "customer")], limit=1)
            created_cp = []
            if p_owner:
                for cp_name, cp_notes in (
                    ("Engrenage pompe hydraulique — modèle cassé (Ø18 mm)", f"{SIM_TAG} 2 dents cassées ; alésage Ø18 mm mesuré."),
                    ("Boîtier capteur pression industrielle — rétro-conception", f"{SIM_TAG} Scan 3D + tolérance ±0.15 mm PETG."),
                ):
                    cp = Piece.search([("company_id", "=", cid), ("piece_name", "=", cp_name)], limit=1)
                    if not cp:
                        cp = Piece.create({
                            "company_id": cid,
                            "partner_id": p_owner.id,
                            "piece_name": cp_name,
                            "intake_purpose": "print_copy",
                            "quantity": 1,
                            "declared_value_dzd": 3500.0,
                            "is_fragile_disclaimer_accepted": True,
                            "intake_condition_notes": cp_notes,
                            "expected_return_date": fields.Date.today() + timedelta(days=4),
                        })
                    if cp.state == "draft" and hasattr(cp, "action_mark_received"):
                        cp.action_mark_received()
                    if cp.state == "received" and hasattr(cp, "action_start_work"):
                        cp.action_start_work()
                    created_cp.append(cp.name)
            return f"printers={created_p}, pieces={created_cp}"

        _safe_step(cr, "printers_pieces", results, _seed_printers_and_pieces)

        # 3. Products, Spools & Stock Requests (Approved by Chahine)
        products = {}

        def _seed_inventory_and_spools():
            Prod = amine_env["product.product"].with_company(cid)
            prod_specs = [
                ("arch_model", "Maquette Architecturale Résidence 1/100", "service", "print_service", "pla", "Blanc Mat", 42000.0, 14500.0),
                ("hotel_tro", "Trophée & Présentoir Event 3D PETG Or", "consu", "print_service", "petg", "Or Satiné", 1850.0, 620.0),
                ("lampe_3d", "Lampe Lithophane 3D Personnalisée (LED)", "consu", "print_service", "pla", "Ivoire", 1850.0, 620.0),
                ("sil_rtv", "Silicone RTV-2 Platinum (kg)", "consu", "mold_silicone", "silicone_rtv2", "Translucide", 5800.0, 3900.0),
                ("mold_fin", "Moule Silicone Cylindre Nervuré 4 Cavités", "consu", "mold_silicone", "silicone_rtv2", "Bleu", 16500.0, 6800.0),
            ]
            for key, name, ptype, ctype, mat, color, price, cost in prod_specs:
                rec = Prod.sudo().search([("company_id", "=", cid), ("name", "=", name)], limit=1)
                if not rec:
                    vals = {
                        "name": name,
                        "type": ptype,
                        "company_id": cid,
                        "list_price": price,
                        "standard_price": cost,
                        "taxes_id": [Command.clear()],
                    }
                    if ptype == "consu":
                        vals["is_storable"] = True
                    if "alter3d_catalog_type" in Prod._fields and ctype:
                        try:
                            vals["alter3d_catalog_type"] = ctype
                        except Exception:
                            pass
                    if mat and "alter3d_material_type" in Prod._fields:
                        vals["alter3d_material_type"] = mat
                    if color and "alter3d_color_name" in Prod._fields:
                        vals["alter3d_color_name"] = color
                    rec = Prod.create(vals)
                products[key] = rec

            # Seed stock quants for Alter 3D Print storable items (zero candle items in Alter 3D Print!)
            wh = su["stock.warehouse"].search([("company_id", "=", cid)], limit=1)
            if wh:
                Quant = su["stock.quant"].with_company(cid)
                for key, qty in (("hotel_tro", 40.0), ("lampe_3d", 20.0), ("sil_rtv", 15.0), ("mold_fin", 10.0)):
                    p = products.get(key)
                    if p and p.qty_available < qty:
                        Quant._update_available_quantity(p, wh.lot_stock_id, qty - max(0.0, float(p.qty_available or 0.0)))

            # Seed an extra filament spool needing drying (shows live Watchdog alert!)
            Spool = su["alter3d.filament.spool"].with_company(cid)
            dry_sp = Spool.search([
                ("company_id", "=", cid), ("color_name", "=", "Cobalt Blue"), ("relative_humidity_pct", "=", 48.0)
            ], limit=1)
            if not dry_sp:
                fil_prod = Prod.sudo().search([
                    ("company_id", "=", cid),
                    ("alter3d_catalog_type", "=", "filament"),
                    ("name", "ilike", "PETG"),
                ], limit=1)
                if not fil_prod:
                    fil_prod = Prod.create({
                        "name": "Filament PETG HF Cobalt 1kg",
                        "type": "consu",
                        "is_storable": True,
                        "tracking": "lot",
                        "company_id": cid,
                        "alter3d_catalog_type": "filament",
                        "alter3d_material_type": "petg",
                        "alter3d_color_name": "Cobalt Blue",
                        "list_price": 4500.0,
                        "standard_price": 2800.0,
                        "taxes_id": [Command.clear()],
                    })
                Lot = su["stock.lot"].with_company(cid)
                lot = Lot.search([("company_id", "=", cid), ("name", "=", "LOT-SIM-PETG-COBALT-01")], limit=1)
                if not lot:
                    lot = Lot.create({
                        "name": "LOT-SIM-PETG-COBALT-01",
                        "product_id": fil_prod.id,
                        "company_id": cid,
                    })
                dry_sp = Spool.create({
                    "company_id": cid,
                    "product_id": fil_prod.id,
                    "lot_id": lot.id,
                    "filament_brand": "bambu_lab",
                    "material_type": "PETG",
                    "color_name": "Cobalt Blue",
                    "color_hex": "#166FFF",
                    "initial_net_grams": 1000,
                    "remaining_grams": 420,
                    "state": "active",
                    "in_drybox": False,
                    "relative_humidity_pct": 48.0,
                })
            return f"products={len(products)}, dry_spool={dry_sp.name}"

        _safe_step(cr, "inventory_spools", results, _seed_inventory_and_spools)

        # 4. Multi-Order Sales & Custody Payments (CCP by Chahine, Banque by Amine, Draft Quote)
        orders = {}

        def _seed_sales_and_payments():
            SO = amine_env["sale.order"].with_company(cid)
            w16 = su.ref("alter3d_shipping.dz_wilaya_16", raise_if_not_found=False)
            w31 = su.ref("alter3d_shipping.dz_wilaya_31", raise_if_not_found=False)

            # Order A: Architecture B2B — 42,000 DA paid by Banque (verified by Amine)
            so_arch = SO.sudo().search([("company_id", "=", cid), ("client_order_ref", "=", f"{SIM_TAG}-ARCH-01")], limit=1)
            if not so_arch and clients.get("arch") and products.get("arch_model"):
                so_arch = SO.create({
                    "company_id": cid,
                    "partner_id": clients["arch"].id,
                    "user_id": amine.id,
                    "client_order_ref": f"{SIM_TAG}-ARCH-01",
                    "alter3d_order_channel": "whatsapp",
                    "alter3d_wilaya_id": w16.id if w16 else False,
                    "alter3d_delivery_type": "home",
                    "order_line": [Command.create({
                        "product_id": products["arch_model"].id,
                        "name": "Maquette Résidence Les Pins 1/100 (PLA Blanc + Socle) [SIM-2026]",
                        "product_uom_qty": 1.0,
                        "price_unit": 42000.0,
                        "tax_ids": [Command.clear()],
                    })],
                })
                so_arch.action_confirm()
                pay_bank = amine_env["alter3d.sale.payment"].with_company(cid).create({
                    "order_id": so_arch.id,
                    "kind": "balance",
                    "method": "bank",
                    "amount": 42000.0,
                    "reference": "VIR-BEA-2026-4410",
                    "notes": f"{SIM_TAG} Virement bancaire B2B vérifié par Amine",
                })
                amine_env["alter3d.sale.payment"].browse(pay_bank.id).action_owner_verify()
            orders["arch"] = so_arch

            # Order B: Hotel 3D Printed Trophies — 44,400 DA (24 units), 50% CCP verified by Chahine
            so_hotel = SO.sudo().search([("company_id", "=", cid), ("client_order_ref", "=", f"{SIM_TAG}-HOTEL-02")], limit=1)
            if not so_hotel and clients.get("hotel") and products.get("hotel_tro"):
                so_hotel = chahine_env["sale.order"].with_company(cid).create({
                    "company_id": cid,
                    "partner_id": clients["hotel"].id,
                    "user_id": chahine.id,
                    "client_order_ref": f"{SIM_TAG}-HOTEL-02",
                    "alter3d_order_channel": "whatsapp",
                    "alter3d_wilaya_id": w16.id if w16 else False,
                    "alter3d_delivery_type": "home",
                    "order_line": [Command.create({
                        "product_id": products["hotel_tro"].id,
                        "name": "Lot 24 Trophées & Présentoirs Event 3D PETG Or [SIM-2026]",
                        "product_uom_qty": 24.0,
                        "price_unit": 1850.0,
                        "tax_ids": [Command.clear()],
                    })],
                })
                so_hotel.action_confirm()
                pay_ccp = chahine_env["alter3d.sale.payment"].with_company(cid).create({
                    "order_id": so_hotel.id,
                    "kind": "deposit",
                    "method": "ccp",
                    "amount": 22200.0,
                    "reference": "CCP-BMOB-88291",
                    "notes": f"{SIM_TAG} Acompte 50% BaridiMob vérifié par Chahine",
                })
                chahine_env["alter3d.sale.payment"].browse(pay_ccp.id).action_owner_verify()
            orders["hotel"] = so_hotel

            # Order C: Yasmine Oran — Stop-Desk Yalidine COD (3D printed lithophane lamps in stock)
            so_oran = SO.sudo().search([("company_id", "=", cid), ("client_order_ref", "=", f"{SIM_TAG}-ORAN-03")], limit=1)
            if not so_oran and clients.get("yasmine") and products.get("lampe_3d"):
                so_oran = chahine_env["sale.order"].with_company(cid).create({
                    "company_id": cid,
                    "partner_id": clients["yasmine"].id,
                    "user_id": chahine.id,
                    "client_order_ref": f"{SIM_TAG}-ORAN-03",
                    "alter3d_order_channel": "website",
                    "alter3d_is_cod_order": True,
                    "alter3d_wilaya_id": w31.id if w31 else False,
                    "alter3d_delivery_type": "stop_desk",
                    "order_line": [Command.create({
                        "product_id": products["lampe_3d"].id,
                        "name": "Pack 4 Lampes Lithophane 3D Personnalisées — Livraison Oran [SIM-2026]",
                        "product_uom_qty": 4.0,
                        "price_unit": 1850.0,
                        "tax_ids": [Command.clear()],
                    })],
                })
                so_oran.action_confirm()
            orders["oran"] = so_oran

            # Order D: Open Draft Devis awaiting customer confirmation
            so_draft = SO.sudo().search([("company_id", "=", cid), ("client_order_ref", "=", f"{SIM_TAG}-DRAFT-04")], limit=1)
            if not so_draft and clients.get("arch") and products.get("mold_fin"):
                so_draft = SO.create({
                    "company_id": cid,
                    "partner_id": clients["arch"].id,
                    "user_id": amine.id,
                    "client_order_ref": f"{SIM_TAG}-DRAFT-04",
                    "alter3d_order_channel": "whatsapp",
                    "order_line": [Command.create({
                        "product_id": products["mold_fin"].id,
                        "name": "Moule Silicone Sur-Mesure 4 Cavités [SIM-2026]",
                        "product_uom_qty": 1.0,
                        "price_unit": 16500.0,
                        "tax_ids": [Command.clear()],
                    })],
                })
            orders["draft"] = so_draft
            return f"orders={[o.name for o in orders.values() if o]}"

        _safe_step(cr, "sales_payments", results, _seed_sales_and_payments)

        # 5. CAD File Vault + Print Job on Bambu A1
        def _seed_vault_and_print():
            Asset = amine_env["alter3d.file.asset"].with_company(cid)
            asset = Asset.sudo().search([("company_id", "=", cid), ("name", "ilike", "Boitier Capteur IP65")], limit=1)
            if not asset and orders.get("arch"):
                raw_3mf = _sample_3mf_bytes()
                a_vals = {
                    "company_id": cid,
                    "name": "Boitier Capteur IP65 (Maquette Casbah)",
                    "res_model": "sale.order",
                    "res_id": orders["arch"].id,
                    "asset_kind": "cad_3mf",
                    "file_format": "3mf",
                    "draft_filename": "Boitier_Capteur_IP65.3mf",
                    "draft_file_data": base64.b64encode(raw_3mf),
                    "estimated_grams": 145.0,
                    "estimated_hours": 2.0,
                    "printer_model_hint": "Bambu Lab A1",
                }
                asset = Asset.create(a_vals)
                if hasattr(asset, "action_approve_asset"):
                    asset.action_approve_asset()
                elif hasattr(asset, "action_approve_version"):
                    asset.action_approve_version()
            Job = amine_env["alter3d.print.job"].with_company(cid)
            job2 = Job.sudo().search([("company_id", "=", cid), ("order_ref_code", "=", f"{SIM_TAG}-PRT-ARCH")], limit=1)
            if not job2 and orders.get("arch"):
                job2 = Job.create({
                    "company_id": cid,
                    "sale_order_id": orders["arch"].id,
                    "partner_id": clients["arch"].id,
                    "order_ref_code": f"{SIM_TAG}-PRT-ARCH",
                    "job_type": "customer",
                    "required_material": "PLA",
                    "required_color": "Blanc Mat",
                    "required_nozzle_mm": "0.4",
                    "requested_qty": 1.0,
                    "priority": "2",
                    "image_1920": _png_b64((235, 243, 255), (22, 111, 255)),
                    "notes": f"{SIM_TAG} Maquette résidence en file d'attente sur Bambu A1",
                })
            return f"asset={asset.name if asset else '-'}, job={job2.name if job2 else '-'}"

        _safe_step(cr, "vault_and_print", results, _seed_vault_and_print)

        # 6. Silicone RTV-2 Mold (Alter 3D Print) & Scented Candle Batch (Layl)
        def _seed_molds_and_candles():
            Mold = amine_env["alter3d.mold.job"].with_company(cid)
            mold = Mold.sudo().search([("company_id", "=", cid), ("notes", "ilike", f"{SIM_TAG} Moule Bougie")], limit=1)
            if not mold and products.get("sil_rtv"):
                mold = Mold.create({
                    "company_id": cid,
                    "partner_id": clients["hotel"].id if clients.get("hotel") else False,
                    "mold_family": "platinum_silicone",
                    "is_commercial": True,
                    "is_food_contact": False,
                    "silicone_shore_hardness_a": 20,
                    "molds_planned_qty": 2,
                    "selling_price_dzd": 16500.0,
                    "primary_material_product_id": products["sil_rtv"].id,
                    "planned_primary_grams": 1200.0,
                    "labor_hours": 3.5,
                    "labor_rate_per_hr": 800.0,
                    "notes": f"{SIM_TAG} Moule Bougie Cylindre Nervuré 4 cavités (suivi Chahine)",
                })
            batch = None
            if candle_co:
                ccid = candle_co.id
                layl_env = api.Environment(
                    cr, amine.id if amine else SUPERUSER_ID, {"allowed_company_ids": [ccid, cid], "company_id": ccid}
                )
                if not candle_co.alter3d_candles_enabled:
                    layl_env["res.company"].browse(ccid).action_alter3d_enable_candles()
                LProd = layl_env["product.product"].with_company(ccid)
                uom_kg = su.ref("uom.product_uom_kgm", raise_if_not_found=False)
                uom_unit = su.ref("uom.product_uom_unit", raise_if_not_found=False)
                layl_prods = {}
                for k, pname, uom_rec, price, cost in (
                    ("candle", "Bougie Layl Oud & Ambre (220g)", uom_unit, 1850.0, 620.0),
                    ("wax", "Cire de Soja Layl (kg)", uom_kg, 2200.0, 1450.0),
                    ("frag", "Fragrance Oud & Ambre Layl (kg)", uom_kg, 18000.0, 11200.0),
                    ("wick", "Mèche Coton CD-10 Layl", uom_unit, 45.0, 18.0),
                    ("jar", "Pot Verre Ambré 220g Layl", uom_unit, 260.0, 150.0),
                ):
                    p = LProd.sudo().search([("company_id", "=", ccid), ("name", "=", pname)], limit=1)
                    if not p:
                        pvals = {
                            "name": pname,
                            "type": "consu",
                            "is_storable": True,
                            "company_id": ccid,
                            "list_price": price,
                            "standard_price": cost,
                            "taxes_id": [Command.clear()],
                        }
                        if uom_rec:
                            pvals["uom_id"] = uom_rec.id
                        if "alter3d_catalog_type" in LProd._fields:
                            pvals["alter3d_catalog_type"] = "candle"
                        p = LProd.create(pvals)
                    layl_prods[k] = p
                wh_l = su["stock.warehouse"].search([("company_id", "=", ccid)], limit=1)
                if wh_l:
                    Quant = su["stock.quant"].with_company(ccid)
                    for k, qty in (("wax", 40.0), ("frag", 5.0), ("wick", 500.0), ("jar", 200.0)):
                        p = layl_prods[k]
                        if p.with_company(ccid).qty_available < qty:
                            Quant._update_available_quantity(p, wh_l.lot_stock_id, qty)
                Bom = layl_env["mrp.bom"].sudo().with_company(ccid)
                bom = Bom.search([
                    ("company_id", "=", ccid),
                    ("product_tmpl_id", "=", layl_prods["candle"].product_tmpl_id.id),
                ], limit=1)
                if not bom:
                    bom = Bom.create({
                        "company_id": ccid,
                        "product_tmpl_id": layl_prods["candle"].product_tmpl_id.id,
                        "product_id": layl_prods["candle"].id,
                        "product_qty": 24.0,
                        "bom_line_ids": [
                            Command.create({"product_id": layl_prods["wax"].id, "product_qty": 5.28}),
                            Command.create({"product_id": layl_prods["frag"].id, "product_qty": 0.42}),
                            Command.create({"product_id": layl_prods["wick"].id, "product_qty": 24.0}),
                            Command.create({"product_id": layl_prods["jar"].id, "product_qty": 24.0}),
                        ],
                    })
                Batch = layl_env["alter3d.candle.batch"].with_company(ccid)
                batch = Batch.sudo().search([("company_id", "=", ccid), ("note", "ilike", f"{SIM_TAG} Lot Oud")], limit=1)
                if not batch:
                    batch = Batch.create({
                        "company_id": ccid,
                        "product_id": layl_prods["candle"].id,
                        "bom_id": bom.id,
                        "wax_product_id": layl_prods["wax"].id,
                        "fragrance_product_id": layl_prods["frag"].id,
                        "wick_product_id": layl_prods["wick"].id,
                        "jar_product_id": layl_prods["jar"].id,
                        "qty": 24.0,
                        "wax_qty": 5.28,
                        "fragrance_qty": 0.42,
                        "cure_hours": 48.0,
                        "unit_sale_price_dzd": 1850.0,
                        "wick_size": "cd_10",
                        "note": f"{SIM_TAG} Lot Oud & Ambre Hôtel El Aurassi — 24 bougies",
                    })
            return f"mold={mold.name if mold else '-'}, candle_batch={batch.name if batch else '-'}"

        _safe_step(cr, "molds_candles", results, _seed_molds_and_candles)

        # 7. Preventive Printer Maintenance & Client Repair Ticket (SEC-R10 N1: non-empty workshop maintenance board)
        def _seed_maintenance():
            Maint = su["maintenance.request"].with_company(cid)
            Equip = su["maintenance.equipment"].with_company(cid)
            Team = su["maintenance.team"].with_company(cid)
            m_team = Team.search([("company_id", "in", [cid, False])], limit=1)
            if not m_team:
                m_team = Team.create({
                    "name": "Équipe Maintenance Atelier Alter 3D Print",
                    "company_id": cid,
                })
            eq_p1s = Equip.search([("company_id", "=", cid), ("name", "ilike", "Bambu Lab P1S")], limit=1)
            if not eq_p1s:
                eq_vals = {
                    "name": "Bambu Lab P1S + AMS (Atelier 01)",
                    "company_id": cid,
                    "alter3d_machine_class": "fdm_bambu",
                }
                if "maintenance_team_id" in Equip._fields:
                    eq_vals["maintenance_team_id"] = m_team.id
                eq_p1s = Equip.create(eq_vals)
            elif "maintenance_team_id" in Equip._fields and eq_p1s.maintenance_team_id.company_id and eq_p1s.maintenance_team_id.company_id.id != cid:
                eq_p1s.write({"maintenance_team_id": m_team.id})
            mreq = Maint.search([("company_id", "=", cid), ("name", "ilike", f"{SIM_TAG} Buse P1S")], limit=1)
            if not mreq:
                mreq = Maint.create({
                    "company_id": cid,
                    "maintenance_team_id": m_team.id,
                    "name": f"{SIM_TAG} Buse P1S 0.4mm trempée + graissage tiges carbone",
                    "equipment_id": eq_p1s.id,
                    "maintenance_type": "preventive",
                    "owner_user_id": amine.id if amine else SUPERUSER_ID,
                    "user_id": chahine.id if chahine else SUPERUSER_ID,
                    "description": "Contrôle préventif 250h sur Bambu Lab P1S + nettoyage extrudeur.",
                })
            mreq2 = Maint.search([("company_id", "=", cid), ("name", "ilike", f"{SIM_TAG} Calibration")], limit=1)
            if not mreq2:
                mreq2 = Maint.create({
                    "company_id": cid,
                    "maintenance_team_id": m_team.id,
                    "name": f"{SIM_TAG} Calibration capteur filament AMS Lite A1",
                    "equipment_id": eq_p1s.id,
                    "maintenance_type": "corrective",
                    "owner_user_id": chahine.id if chahine else SUPERUSER_ID,
                    "user_id": amine.id if amine else SUPERUSER_ID,
                    "description": "Nettoyage optique capteur bobine PETG + test de chargement automatique.",
                })
            return f"maintenance=[{mreq.name}, {mreq2.name}]"

        _safe_step(cr, "maintenance", results, _seed_maintenance)

        # 8. Shipments (Yalidine Stop-Desk Oran + ZR Express)
        def _seed_shipments():
            Shp = ship_env["alter3d.shipment"].with_company(cid)
            yal = su["alter3d.courier.account"].search([("company_id", "=", cid), ("courier_code", "=", "yalidine")], limit=1)
            if not yal:
                yal = amine_env["alter3d.courier.account"].with_company(cid).create({
                    "name": "Yalidine Express (Sim)",
                    "company_id": cid,
                    "courier_code": "yalidine",
                    "is_default": True,
                })
                yal.action_seed_58_wilaya_tariffs()
            w31 = su.ref("alter3d_shipping.dz_wilaya_31", raise_if_not_found=False)
            c_oran = su.ref("alter3d_shipping.dz_commune_31_oran", raise_if_not_found=False)
            shp_oran = Shp.sudo().search([("company_id", "=", cid), ("sale_order_id", "=", orders["oran"].id)], limit=1) if orders.get("oran") else Shp.browse()
            if not shp_oran and orders.get("oran") and w31:
                shp_oran = Shp.create({
                    "company_id": cid,
                    "courier_account_id": yal.id,
                    "sale_order_id": orders["oran"].id,
                    "partner_id": clients["yasmine"].id,
                    "recipient_name": clients["yasmine"].name,
                    "recipient_phone": "0550000104",
                    "delivery_type": "stop_desk",
                    "wilaya_id": w31.id,
                    "commune_id": c_oran.id if c_oran else False,
                    "order_product_amount_dzd": orders["oran"].amount_total,
                    "is_cod": True,
                })
                shp_oran.action_book_shipment()
                shp_oran.action_set_simulated_tracking_stage("in_transit")
                shp_oran.action_sync_tracking()
            return f"shipment_oran={shp_oran.name if shp_oran else '-'} ({shp_oran.state if shp_oran else '-'})"

        _safe_step(cr, "shipping", results, _seed_shipments)

        # 9. Digital Channels: Launch Campaign, Social Accounts, Ads ROI & Export Dossier
        def _seed_digital_growth():
            out = []
            # Social Hub accounts: strictly 1 clean card per platform per company (no duplicate "(En pause)" clones)
            Soc = amine_env["alter3d.social.account"].with_company(cid)
            SocAll = su["alter3d.social.account"].with_context(active_test=False)
            soc_specs = (
                (10, "instagram", "Instagram — Alter 3D Print", "@alter3dprint.dz", 14800, 1240, 86, 194000, 6.4),
                (20, "facebook", "Facebook — Alter 3D Print", "@alter3dprint.dz", 9250, 480, 64, 118000, 4.8),
                (30, "messenger", "Messenger — Alter 3D Print", "@alter3dprint.dz", 3120, 210, 0, 42500, 11.2),
                (40, "tiktok", "TikTok — Alter 3D Print", "@alter3dprint.dz", 22400, 3150, 52, 485000, 8.7),
                (50, "telegram", "Telegram — Alter 3D Print", "@alter3dprint_dz", 1850, 165, 38, 27400, 9.1),
            )
            for seq_no, plat, label, handle, subs, growth, posts, views, eng in soc_specs:
                existing_all = SocAll.search([("company_id", "=", cid), ("platform", "=", plat)], order="id asc")
                exact_handle = existing_all.filtered(lambda a: (a.handle or "").strip().lower() == handle.lower())[:1]
                active_rows = existing_all.filtered("active")
                if exact_handle:
                    acc = exact_handle
                elif active_rows:
                    acc = sorted(
                        active_rows,
                        key=lambda a: (
                            int(a.subscribers_count or 0),
                            0 if (a.handle or "").endswith(".hold") else 1,
                            -a.id,
                        ),
                        reverse=True,
                    )[0]
                elif existing_all:
                    acc = existing_all[0]
                else:
                    acc = Soc.create({
                        "sequence": seq_no,
                        "company_id": cid,
                        "name": label,
                        "platform": plat,
                        "handle": handle,
                        "subscribers_count": subs,
                        "subscribers_growth_30d": growth,
                        "posts_count": posts,
                        "total_views_30d": views,
                        "engagement_rate_pct": eng,
                        "transport_mode": "simulation",
                    })
                dups = (existing_all - acc).filtered("active")
                if dups:
                    dups.write({"active": False})
                upd_vals = {
                    "active": True,
                    "sequence": seq_no,
                    "name": label,
                    "subscribers_count": max(int(acc.subscribers_count or 0), subs),
                    "subscribers_growth_30d": max(int(acc.subscribers_growth_30d or 0), growth),
                    "posts_count": max(int(acc.posts_count or 0), posts),
                    "total_views_30d": max(int(acc.total_views_30d or 0), views),
                    "engagement_rate_pct": acc.engagement_rate_pct or eng,
                }
                handle_taken = SocAll.search_count([
                    ("company_id", "=", cid),
                    ("platform", "=", plat),
                    ("handle", "=", handle),
                    ("id", "!=", acc.id),
                ])
                if not handle_taken:
                    upd_vals["handle"] = handle
                acc.sudo().write(upd_vals)
                out.append(f"{plat}:{acc.subscribers_count}")

            # Ads ROI campaign with parallel FX
            Ad = amine_env["alter3d.ad.campaign"].with_company(cid)
            ad = Ad.sudo().search([("company_id", "=", cid), ("name", "ilike", f"{SIM_TAG} Meta Reels")], limit=1)
            if not ad:
                linked_so_ids = [o.id for o in orders.values() if o and o.state in ("sale", "done")]
                ad = Ad.create({
                    "company_id": cid,
                    "name": f"{SIM_TAG} Meta Reels — Moules & Impression 3D Alger",
                    "platform": "meta_ads",
                    "foreign_currency": "EUR",
                    "parallel_rate_dzd": 248.0,
                    "manual_spend_foreign": 120.0,
                    "sale_order_ids": [Command.set(linked_so_ids)] if linked_so_ids else [],
                    "notes": f"{SIM_TAG} Campagne Reels Alger + Oran",
                })
            out.append(f"ad={ad.campaign_code}")

            # Export Dossier (B2B sample Tunisia)
            Exp = amine_env["alter3d.export.dossier"].with_company(cid)
            exp = Exp.sudo().search([("company_id", "=", cid), ("notes", "ilike", f"{SIM_TAG} Export")], limit=1)
            if not exp:
                tn = su.ref("base.tn", raise_if_not_found=False)
                eur = su.ref("base.EUR", raise_if_not_found=False)
                exp = Exp.create({
                    "company_id": cid,
                    "destination_country_id": tn.id if tn else False,
                    "destination_city_port": "Tunis — Port de Radès",
                    "export_currency_id": eur.id if eur else False,
                    "incoterm": "FOB",
                    "hs_code": "3926.90",
                    "declared_export_amount": 1850.0,
                    "packages_count": 4,
                    "net_weight_kg": 18.5,
                    "gross_weight_kg": 21.0,
                    "notes": f"{SIM_TAG} Export moules techniques silicone + prototypes PETG",
                })
            out.append(f"export={exp.name}")
            return ", ".join(out)

        _safe_step(cr, "digital_growth", results, _seed_digital_growth)

        # 10. Analytics KPI Snapshot, Watchdog Briefing & Dual-Owner AI Assistant Turns (Amine + Chahine)
        def _seed_analytics_and_ai():
            # Fresh KPI Snapshot
            Kpi = amine_env["alter3d.kpi.snapshot"].with_company(cid)
            snap = Kpi.sudo().search([("company_id", "=", cid), ("name", "ilike", f"{SIM_TAG}")], limit=1)
            if not snap:
                snap = Kpi.create({
                    "company_id": cid,
                    "name": f"{SIM_TAG} Synthèse Direction Alter 3D Print",
                    "dashboard_scope": "financial",
                    "as_of_date": fields.Date.today(),
                })
                if hasattr(snap, "action_recompute_snapshot"):
                    snap.action_recompute_snapshot()

            # Morning Owner Briefing & Watchdog
            Brief = amine_env["alter3d.ai.briefing"].with_company(cid)
            brief = Brief.sudo().search([("company_id", "=", cid), ("briefing_date", "=", fields.Date.today())], limit=1)
            if not brief:
                brief = Brief.create({
                    "company_id": cid,
                    "briefing_type": "morning",
                    "briefing_date": fields.Date.today(),
                    "language": "french",
                })
                if hasattr(brief, "action_generate_briefing"):
                    brief.action_generate_briefing()

            # Pre-seed ElevenLabs Voice Engine option (simulation by default, ready for API key)
            Voice = amine_env["alter3d.ai.voice.engine"].with_company(cid)
            el_eng = Voice.sudo().search([("company_id", "=", cid), ("adapter_kind", "=", "elevenlabs")], limit=1)
            if not el_eng:
                Voice.create({
                    "name": "ElevenLabs Alter 3D Print Voice (Prêt pour clé API)",
                    "company_id": cid,
                    "adapter_kind": "elevenlabs",
                    "transport_mode": "simulation",
                    "voice_profile_name": "Alter 3D Print Multilingual FR/Darja",
                    "elevenlabs_voice_id": "JBFqnCBsd6RMkjVDRZzb",
                    "elevenlabs_model_id": "eleven_multilingual_v2",
                    "endpoint_url": "https://api.elevenlabs.io/v1/text-to-speech",
                    "is_default": False,
                })

            # Pre-seed Ollama Local + Gemini AI Provider options (simulation by default, ready for key)
            Prov = amine_env["alter3d.ai.provider"].with_company(cid)
            for pkind, pname, mname, ep in (
                ("ollama_local", "Ollama Local ($0 Privé sur PC)", "qwen2.5:7b", "http://host.docker.internal:11434"),
                ("google_gemini", "Google Gemini 2.5 Flash (Prêt pour clé API)", "gemini-2.5-flash", "https://generativelanguage.googleapis.com"),
            ):
                if not Prov.sudo().search([("company_id", "=", cid), ("provider_kind", "=", pkind)], limit=1):
                    Prov.create({
                        "name": pname,
                        "company_id": cid,
                        "provider_kind": pkind,
                        "model_name": mname,
                        "endpoint_url": ep,
                        "transport_mode": "simulation",
                        "max_daily_tokens": 100000,
                        "is_default": False,
                    })

            # Real AI Assistant conversations from BOTH Chahine and Amine (plus 1 pending Draft Proposal!)
            ch_thread = chahine_env["alter3d.ai.thread"].with_company(cid).search(
                [("company_id", "=", cid), ("user_id", "=", chahine.id), ("state", "=", "active")], limit=1
            )
            if not ch_thread:
                ch_thread = chahine_env["alter3d.ai.thread"].with_company(cid).create({
                    "company_id": cid,
                    "title": "Cherouat Chahine — Console Atelier",
                })
            if not ch_thread.ai_message_ids:
                ch_thread.action_ask_copilot("État des imprimantes et bobines ouvertes")
                ch_thread.action_ask_copilot("Atelier bougies et moules en cours")

            am_thread = amine_env["alter3d.ai.thread"].with_company(cid).search(
                [("company_id", "=", cid), ("user_id", "=", amine.id), ("state", "=", "active")], limit=1
            )
            if not am_thread:
                am_thread = amine_env["alter3d.ai.thread"].with_company(cid).create({
                    "company_id": cid,
                    "title": "Chamil AMINE — Cockpit Direction",
                })
            if not any("Qu’a fait Chahine" in (m.prompt_text or "") for m in am_thread.ai_message_ids):
                am_thread.action_ask_copilot("Résumé complet de l’atelier")
                am_thread.action_ask_copilot("Ventes, devis et reste à encaisser")
                am_thread.action_ask_copilot("Qu’a fait Chahine cette semaine ?")

            # Create 1 fresh draft proposal if none pending so Amine can test Approuver/Rejeter on Dashboard
            if not amine_env["alter3d.ai.proposal"].with_company(cid).search_count([("company_id", "=", cid), ("state", "=", "draft")]):
                am_thread.action_ask_copilot("Planifier un rappel pour contrôler la bobine PETG à sécher")

            # Also ensure alter3d_bootstrap_admin has its own active thread cleanly
            if admin_u:
                adm_env = api.Environment(cr, admin_u.id, {"allowed_company_ids": [cid], "company_id": cid})
                adm_thr = adm_env["alter3d.ai.thread"].with_company(cid).search(
                    [("company_id", "=", cid), ("user_id", "=", admin_u.id), ("state", "=", "active")], limit=1
                )
                if not adm_thr:
                    adm_thr = adm_env["alter3d.ai.thread"].with_company(cid).create({
                        "company_id": cid,
                        "title": "Amine (Admin) — Console IA",
                    })
                if not adm_thr.ai_message_ids:
                    adm_thr.action_ask_copilot("Trésorerie (Espèces / CCP / Banque)")

            return f"kpi={snap.name}, briefing={brief.name}, ai_turns_amine={len(am_thread.ai_message_ids)}, ai_turns_chahine={len(ch_thread.ai_message_ids)}"

        _safe_step(cr, "analytics_and_ai", results, _seed_analytics_and_ai)

        # 11. Synthetic WhatsApp Inbox & Contacts (100% fictitious 05500001xx + synthetic @lid #1684)
        def _seed_synthetic_whatsapp_inbox():
            WaSess = su["alter3d.whatsapp.session"]
            sim_sess = WaSess.search([
                ("company_id", "=", cid),
                ("transport_mode", "=", "simulation"),
            ], limit=1)
            if not sim_sess:
                sim_sess = WaSess._get_or_create_company_session(company)
            if sim_sess.transport_mode != "simulation":
                raise RuntimeError("SEC5-M1: Refusing to seed synthetic WhatsApp messages on a live session.")

            WaContact = su["alter3d.whatsapp.contact"]
            synth_contacts = [
                ("213550000101@s.whatsapp.net", "0550000101", "Atelier MécaPrécis (Sim)"),
                ("213550000102@s.whatsapp.net", "0550000102", "Labo Biotech Médéa (Sim)"),
                ("213550000103@s.whatsapp.net", "0550000103", "Hôtel El Aurassi Events (Sim)"),
                ("213550000104@s.whatsapp.net", "0550000104", "Studio Design Yasmine (Sim)"),
            ]
            for rjid, ph, pname in synth_contacts:
                if not WaContact.search([("company_id", "=", cid), ("remote_jid", "=", rjid)], limit=1):
                    WaContact.create({
                        "company_id": cid,
                        "session_id": sim_sess.id,
                        "remote_jid": rjid,
                        "normalized_phone": ph,
                        "push_name": pname,
                        "is_synthetic": True,
                    })

            WaMsg = su["alter3d.whatsapp.message"]
            c_meca = clients.get("meca")
            c_yasmine = clients.get("yasmine")
            synth_msgs = [
                (
                    f"SIM-WA-IN-01-{cid}",
                    {
                        "company_id": cid,
                        "session_id": sim_sess.id,
                        "direction": "inbound",
                        "template_family": "inbound_reply",
                        "message_category": "transactional",
                        "state": "delivered",
                        "partner_id": c_meca.id if c_meca else False,
                        "recipient_phone": "0550000101",
                        "sender_display_name": "Atelier MécaPrécis (Sim)",
                        "inbound_link_state": "linked" if c_meca else "unlinked",
                        "rendered_body": "Salam, les 12 supports capteurs PETG sont bien confirmés pour demain matin.",
                        "is_synthetic": True,
                    },
                ),
                (
                    f"SIM-WA-IN-02-{cid}",
                    {
                        "company_id": cid,
                        "session_id": sim_sess.id,
                        "direction": "inbound",
                        "template_family": "inbound_reply",
                        "message_category": "transactional",
                        "state": "delivered",
                        "partner_id": c_yasmine.id if c_yasmine else False,
                        "recipient_phone": "0550000104",
                        "sender_display_name": "Studio Design Yasmine (Sim)",
                        "inbound_link_state": "linked" if c_yasmine else "unlinked",
                        "rendered_body": "Bonjour, j'ai bien reçu le suivi Yalidine Stop-Desk Oran, merci !",
                        "is_synthetic": True,
                    },
                ),
                (
                    f"SIM-WA-LID-1684-{cid}",
                    {
                        "company_id": cid,
                        "session_id": sim_sess.id,
                        "direction": "inbound",
                        "template_family": "inbound_reply",
                        "message_category": "transactional",
                        "state": "delivered",
                        "partner_id": False,
                        "recipient_phone": "lid:9900001684",
                        "original_lid_id": "9900001684",
                        "sender_display_name": "WhatsApp #1684",
                        "inbound_link_state": "unlinked",
                        "attachment_kind": "voice_ogg_opus",
                        "is_voice_note": True,
                        "voice_duration_sec": 10.0,
                        "rendered_body": "🎤 Message vocal (0:10) — Demande devis pièce mécanique",
                        "is_synthetic": True,
                    },
                ),
            ]
            created_cnt = 0
            for idem_key, mvals in synth_msgs:
                if not WaMsg.search([("company_id", "=", cid), ("idempotency_key", "=", idem_key)], limit=1):
                    row = dict(mvals, idempotency_key=idem_key)
                    WaMsg._create_inbound_message_internal(row)
                    created_cnt += 1
            return f"contacts={len(synth_contacts)}, messages_created={created_cnt}"

        _safe_step(cr, "synthetic_whatsapp", results, _seed_synthetic_whatsapp_inbox)

        # 12. Ops Health Check
        def _seed_health():
            HC = amine_env["alter3d.system.health.check"].with_company(cid)
            hc = HC.sudo().search([("company_id", "=", cid)], order="id desc", limit=1)
            if not hc:
                hc = HC.create({"company_id": cid})
                if hasattr(hc, "action_run_health_scan"):
                    hc.action_run_health_scan()
            return f"health={hc.name if hc else '-'}"

        _safe_step(cr, "ops_health", results, _seed_health)

        cr.commit()

    print("=== FULL DUAL-OWNER ERP SIMULATION (AMINE & CHAHINE) COMPLETE ===")
    for k, v in results.items():
        print(f"  {k}: {v}")
    return results


if __name__ == "__main__":
    raw_args = sys.argv[1:]
    if len(raw_args) >= 2 and raw_args[0] == "--db":
        target_db = raw_args[1]
    elif raw_args and not raw_args[0].startswith("-"):
        target_db = raw_args[0]
    else:
        target_db = os.environ.get("ODOO_DEV_DB", "alter3d_dev")
    run_full_simulation(target_db)
