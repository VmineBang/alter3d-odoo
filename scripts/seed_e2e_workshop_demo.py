#!/usr/bin/env python3
"""Idempotent End-to-End Alter 3D Print Workshop Operation Simulation (Synthetic Dev DB Only).

Exercises the real Odoo ORM workflow across every operational screen so the owner can
inspect one connected real-world operation from Client Intake -> Confirmed Devis ->
50% Verified Deposit -> 3D Print Job + Multi-Part .3mf Preview -> Spool Consumption ->
Printer Queue -> QC Pass -> Yalidine Shipment & Bordereau + COD Remainder ->
Transactional WhatsApp Audit Trail (strictly synthetic, zero external dispatch).
"""

import base64
import io
import os
import sys
import zipfile
from datetime import timedelta

import odoo
from odoo import Command, SUPERUSER_ID, api, fields


DEMO_TAG = "E2E-MECAPRECIS-001"
ALLOWED_DEV_DBS = {"alter3d_dev", "alter3d_test"}
SYNTHETIC_DEMO_PHONE_DISPLAY = "+213 550 00 01 01"
SYNTHETIC_DEMO_PHONE_RAW = "+213550000101"


def _assert_synthetic_db_safe(su_env, db_name):
    """SEC4-L4: Delegate to core res.company._assert_synthetic_db_safe(db_name) so dev/test/CI share one guard."""
    return su_env["res.company"]._assert_synthetic_db_safe(db_name)


def _build_demo_part_png_b64(accent=(22, 111, 255)):
    """Generate a clean valid 128x128 synthetic part preview PNG using Pillow."""
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (128, 128), (24, 28, 40))
    draw = ImageDraw.Draw(img)
    draw.ellipse((18, 18, 110, 110), outline=accent, width=10)
    draw.ellipse((44, 44, 84, 84), fill=(24, 28, 40), outline=(226, 232, 240), width=4)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue())


def _build_synthetic_3mf_bytes():
    """Build a valid minimal Bambu-compatible .3mf ZIP with slice info and PNG preview."""
    png_bytes = base64.b64decode(_build_demo_part_png_b64())
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "Metadata/slice_info.config",
            """<?xml version="1.0" encoding="UTF-8"?>
<config>
  <plate>
    <metadata key="index" value="1"/>
    <metadata key="prediction" value="11100"/>
    <metadata key="weight" value="240.0"/>
    <filament id="1" type="PETG" color="#166FFF" used_g="240.0" used_m="79.5"/>
    <object name="Engrenage_Hydraulique_D18_x6.stl" identify_id="101"/>
    <object name="Bague_Renfort_PETG_x6.stl" identify_id="102"/>
  </plate>
</config>""",
        )
        zf.writestr("Metadata/plate_1.png", png_bytes)
        zf.writestr("Metadata/top_1.png", png_bytes)
    return buf.getvalue()


def run_seed(db_name="alter3d_dev"):
    if db_name not in ALLOWED_DEV_DBS:
        raise RuntimeError(f"Refused: seed_e2e_workshop_demo.py may only run on {sorted(ALLOWED_DEV_DBS)}, got {db_name!r}")

    odoo.tools.config.parse_config(["-c", "/etc/odoo/odoo.conf", "-d", db_name])
    reg = odoo.modules.registry.Registry(db_name)
    with reg.cursor() as cr:
        su_env = api.Environment(cr, SUPERUSER_ID, {})
        company, owner = _assert_synthetic_db_safe(su_env, db_name)
        env = api.Environment(cr, owner.id, {"allowed_company_ids": [company.id], "company_id": company.id})
        cid = company.id
        summary = {"company": company.name}

        # 1. Customer (res.partner)
        Partner = env["res.partner"].with_company(cid)
        partner = Partner.sudo().search([
            ("company_id", "=", cid),
            ("name", "=", "Atelier MécaPrécis Alger"),
            ("alter3d_partner_role", "=", "customer"),
        ], limit=1)
        if not partner:
            dz_country = env.ref("base.dz", raise_if_not_found=False)
            partner = Partner.create({
                "name": "Atelier MécaPrécis Alger",
                "company_id": cid,
                "alter3d_partner_role": "customer",
                "alter3d_first_source": "whatsapp",
                "phone": SYNTHETIC_DEMO_PHONE_DISPLAY,
                "email": "contact@mecaprecis.synthetic.local",
                "street": "Zone Industrielle Garidi, Lot 14",
                "city": "Kouba, Alger",
                "country_id": dz_country.id if dz_country else False,
                "alter3d_wa_phone": SYNTHETIC_DEMO_PHONE_RAW,
                "alter3d_wa_language": "fr",
            })
        if partner.alter3d_wa_transactional_consent != "granted":
            partner.action_wa_grant_order_updates()
        summary["customer"] = f"{partner.ref} · {partner.name} (id={partner.id})"

        # 2. Client Physical Piece Intake (alter3d.client.piece)
        Piece = env["alter3d.client.piece"].with_company(cid)
        piece = Piece.sudo().search([
            ("company_id", "=", cid),
            ("partner_id", "=", partner.id),
            ("piece_name", "ilike", "Engrenage pompe hydraulique"),
        ], limit=1)
        if not piece:
            piece = Piece.create({
                "company_id": cid,
                "partner_id": partner.id,
                "piece_name": "Engrenage pompe hydraulique — modèle cassé (Ø18 mm)",
                "intake_purpose": "print_copy",
                "quantity": 1,
                "declared_value_dzd": 3500.0,
                "is_fragile_disclaimer_accepted": True,
                "intake_condition_notes": "2 dents cassées sur pignon d'origine ; alésage Ø18 mm contrôlé au pied à coulisse.",
                "expected_return_date": fields.Date.today() + timedelta(days=4),
            })
        if piece.state == "draft":
            piece.action_mark_received()
        if piece.state == "received":
            piece.action_start_work()
        summary["client_piece"] = f"{piece.name} · {piece.state} (id={piece.id})"

        # 3. Confirmed Devis / Sale Order (sale.order)
        SaleOrder = env["sale.order"].with_company(cid)
        order = SaleOrder.sudo().search([
            ("company_id", "=", cid),
            ("partner_id", "=", partner.id),
            ("client_order_ref", "=", DEMO_TAG),
        ], limit=1)
        if not order:
            prod = env["product.product"].sudo().with_company(cid).search([
                ("name", "ilike", "Custom 3D Print Part"),
            ], limit=1) or env["product.product"].sudo().with_company(cid).search([("sale_ok", "=", True)], limit=1)
            order = SaleOrder.create({
                "company_id": cid,
                "partner_id": partner.id,
                "client_order_ref": DEMO_TAG,
                "order_line": [
                    Command.create({
                        "product_id": prod.id,
                        "name": "Engrenage renforcé PETG HF — Série de 12 pièces (Ø18 mm, tolérance ±0.15 mm)",
                        "product_uom_qty": 12.0,
                        "price_unit": 1500.0,
                    }),
                ],
            })
        if order.state in ("draft", "sent"):
            order.action_confirm()
        summary["sale_order"] = f"{order.name} · {order.state} · {order.amount_total:,.2f} DA (id={order.id})"

        # 4. Verified 50% Deposit Payment (alter3d.sale.payment)
        Payment = env["alter3d.sale.payment"].with_company(cid)
        deposit = Payment.sudo().search([
            ("order_id", "=", order.id),
            ("reference", "=", "BMOB-E2E-9000DA"),
        ], limit=1)
        if not deposit:
            deposit = Payment.create({
                "order_id": order.id,
                "kind": "deposit",
                "method": "baridimob",
                "amount": 9000.0,
                "reference": "BMOB-E2E-9000DA",
                "notes": "Acompte 50% vérifié avant lancement impression série 12 engrenages PETG HF.",
            })
        if deposit.state == "draft":
            deposit.action_owner_verify()
        summary["deposit_payment"] = (
            f"{deposit.name} · {deposit.state} · {deposit.amount:,.2f} DA · "
            f"move={deposit.move_id.name if deposit.move_id else 'none'} (id={deposit.id})"
        )

        # 5. 3D Print Job + Multi-Part .3mf Preview + Spool Deduction + Printer Queue + QC Pass
        PrintJob = env["alter3d.print.job"].with_company(cid)
        job = PrintJob.sudo().search([
            ("company_id", "=", cid),
            ("order_ref_code", "=", DEMO_TAG),
        ], limit=1)
        spool = env["alter3d.filament.spool"].sudo().search([
            ("company_id", "=", cid),
            ("material_type", "=", "PETG"),
            ("state", "=", "active"),
        ], limit=1) or env["alter3d.filament.spool"].sudo().search([
            ("company_id", "=", cid),
            ("state", "=", "active"),
        ], limit=1)
        printer_p1s = env["alter3d.printer"].sudo().search([
            ("company_id", "=", cid),
            ("printer_model", "=", "bambu_p1s_ams"),
        ], limit=1) or env["alter3d.printer"].sudo().search([("company_id", "=", cid)], limit=1)

        if not job:
            vals = {
                "company_id": cid,
                "job_type": "customer",
                "priority": "1",
                "order_ref_code": DEMO_TAG,
                "partner_id": partner.id,
                "sale_order_id": order.id,
                "sale_line_id": order.order_line[:1].id if order.order_line else False,
                "required_material": spool.material_type if spool else "PETG",
                "required_nozzle_mm": "0.4",
                "requested_qty": 12,
                "selling_price_dzd": 18000.0,
            }
            if "estimated_grams" in PrintJob._fields:
                vals["estimated_grams"] = 240.0
            if "estimated_filament_grams" in PrintJob._fields:
                vals["estimated_filament_grams"] = 240.0
            if "estimated_print_minutes" in PrintJob._fields:
                vals["estimated_print_minutes"] = 185
            if "estimated_duration_minutes" in PrintJob._fields:
                vals["estimated_duration_minutes"] = 185
            if "part_name" in PrintJob._fields:
                vals["part_name"] = "Engrenage hydraulique PETG HF (x12)"
            if "allocated_spool_id" in PrintJob._fields and spool:
                vals["allocated_spool_id"] = spool.id
            if "spool_id" in PrintJob._fields and spool:
                vals["spool_id"] = spool.id
            if "printer_id" in PrintJob._fields and printer_p1s:
                vals["printer_id"] = printer_p1s.id
            job = PrintJob.create(vals)

            # Attach synthetic .3mf file & extract piece previews if supported
            if "slicer_3mf_file" in PrintJob._fields:
                b64_3mf = base64.b64encode(_build_synthetic_3mf_bytes())
                upd_3mf = {"slicer_3mf_file": b64_3mf}
                if "slicer_3mf_filename" in PrintJob._fields:
                    upd_3mf["slicer_3mf_filename"] = "Engrenage_Hydraulique_PETG_x12.3mf"
                job.write(upd_3mf)
                if hasattr(job, "action_extract_3mf_piece_previews"):
                    try:
                        job.action_extract_3mf_piece_previews()
                    except Exception:
                        pass

        # Ensure assembly parts exist on PJ/00021 so design approval & real workflow run end-to-end
        if not job.part_ids and job.state == "draft":
            png_preview = _build_demo_part_png_b64((22, 111, 255))
            png_ring = _build_demo_part_png_b64((6, 182, 212))
            Part = env["alter3d.print.job.part"].with_company(cid)
            Part.create([
                {
                    "job_id": job.id,
                    "name": "Engrenage hydraulique Ø18 mm (x12)",
                    "quantity": 1.0,
                    "material_type": spool.material_type if spool else "PETG",
                    "color_name": "Gris Argent PETG HF",
                    "nozzle_mm": "0.4",
                    "estimated_grams": 180.0,
                    "estimated_purge_grams": 12.0,
                    "estimated_hours": 2.4,
                    "image_1920": png_preview,
                },
                {
                    "job_id": job.id,
                    "name": "Bague de renfort centrale (x12)",
                    "quantity": 1.0,
                    "material_type": spool.material_type if spool else "PETG",
                    "color_name": "Gris Argent PETG HF",
                    "nozzle_mm": "0.4",
                    "estimated_grams": 42.0,
                    "estimated_purge_grams": 6.0,
                    "estimated_hours": 0.7,
                    "image_1920": png_ring,
                },
            ])

        # Link piece to order & print job
        piece_upd = {}
        if not piece.sale_order_id:
            piece_upd["sale_order_id"] = order.id
        if not piece.print_job_id:
            piece_upd["print_job_id"] = job.id
        if piece_upd:
            piece.write(piece_upd)

        # Progress Print Job cleanly through REAL workshop states:
        # draft -> design_approved -> queued -> printing -> succeeded -> post_processing -> qc_pending -> ready
        if job.state == "draft":
            job.action_approve_design()
        if job.state == "design_approved":
            if hasattr(job, "action_auto_allocate_spool"):
                try:
                    job.action_auto_allocate_spool()
                except Exception:
                    pass
            job.action_queue()
        if job.state == "queued":
            att = job.attempt_ids[:1]
            if att and att.state == "queued":
                att.action_start_printing()
        if job.state == "printing":
            att = job.attempt_ids.filtered(lambda a: a.state == "printing")[:1]
            if att:
                att.action_mark_succeeded(actual_grams=240.0, actual_hours=3.1)
        if job.state == "post_processing":
            job.action_complete_postproc()
        if job.state == "qc_pending":
            if not job.qc_check_ids.filtered(lambda q: q.result == "pass"):
                qc_model = job._fields["qc_check_ids"].comodel_name
                env[qc_model].with_company(cid).create({
                    "job_id": job.id,
                    "attempt_id": job.attempt_ids[:1].id if job.attempt_ids else False,
                    "dimensional_ok": True,
                    "surface_ok": True,
                    "result": "pass",
                    "notes": "Contrôle au pied à coulisse Ø18.02 mm conforme (±0.15 mm), adhésion PETG HF validée.",
                })
            job.action_mark_ready()

        # Record realistic filament consumption on PETG spool if untouched (1000g -> 760g)
        if spool and float(spool.consumed_grams or 0.0) == 0.0:
            try:
                spool.with_user(owner).action_consume_grams(240.0)
            except Exception:
                pass

        # Ensure a linked Printer Queue Slot exists & completed
        QueueSlot = env["alter3d.printer.queue.slot"].with_company(cid)
        qslot = QueueSlot.sudo().search([
            ("company_id", "=", cid),
            ("job_id", "=", job.id),
        ], limit=1)
        if not qslot and printer_p1s:
            now_dt = fields.Datetime.now()
            qslot = QueueSlot.create({
                "company_id": cid,
                "printer_id": printer_p1s.id,
                "job_id": job.id,
                "scheduled_start": now_dt - timedelta(hours=3, minutes=15),
                "scheduled_end": now_dt - timedelta(minutes=10),
                "required_material": spool.material_type if spool else "PETG",
                "required_nozzle_mm": "0.4",
            })
            try:
                qslot.action_run_preflight_check()
            except Exception:
                pass
        summary["print_job"] = (
            f"{job.name} · state={job.state} · parts={len(job.part_ids)} · "
            f"qc_pass={bool(job.qc_check_ids.filtered(lambda q: q.result == 'pass'))} · "
            f"spool={spool.name if spool else 'none'} (rem={spool.remaining_grams if spool else 0:.0f}g) · "
            f"slot={qslot.name if qslot else 'none'}"
        )

        # 6. Yalidine Shipment & Bordereau + COD Remainder (9 000 DA + 500 DA shipping = 9 500 DA)
        Shipment = env["alter3d.shipment"].with_company(cid)
        shipment = Shipment.sudo().search([
            ("company_id", "=", cid),
            ("sale_order_id", "=", order.id),
        ], limit=1)
        if not shipment:
            courier = env["alter3d.courier.account"].sudo().search([
                ("company_id", "=", cid),
                ("name", "ilike", "Yalidine"),
            ], limit=1) or env["alter3d.courier.account"].sudo().search([("company_id", "=", cid)], limit=1)
            wilaya_16 = env["alter3d.dz.wilaya"].sudo().search([("code", "=", "16")], limit=1) or env["alter3d.dz.wilaya"].sudo().search([], limit=1)
            commune_kouba = env["alter3d.dz.commune"].sudo().search([
                ("wilaya_id", "=", wilaya_16.id),
                ("name", "ilike", "Kouba"),
            ], limit=1) if wilaya_16 else False
            shipment = Shipment.create({
                "company_id": cid,
                "courier_account_id": courier.id,
                "sale_order_id": order.id,
                "print_job_id": job.id,
                "external_order_ref": DEMO_TAG,
                "partner_id": partner.id,
                "recipient_name": partner.name,
                "recipient_phone": SYNTHETIC_DEMO_PHONE_RAW,
                "delivery_type": "home",
                "wilaya_id": wilaya_16.id,
                "commune_id": commune_kouba.id if commune_kouba else False,
                "street_address": "Zone Industrielle Garidi, Lot 14, Kouba, Alger",
                "package_description": "12× Engrenages hydrauliques PETG HF — Série Atelier MécaPrécis",
                "weight_kg": 0.45,
                "is_cod": True,
                "order_product_amount_dzd": 9000.0,
                "shipping_fee_dzd": 500.0,
                "cod_expected_dzd": 9500.0,
            })
        if shipment.state == "draft":
            try:
                shipment.action_book_shipment()
            except Exception as exc:
                summary["shipment_book_note"] = str(exc)
        summary["shipment"] = (
            f"{shipment.name} · state={shipment.state} · tracking={shipment.tracking_number or 'draft'} · "
            f"COD={shipment.cod_expected_dzd:,.2f} DA · bordereau={shipment.has_bordereau} (id={shipment.id})"
        )

        # 7. Transactional WhatsApp Audit Timeline (Strictly Local Synthetic Records — ZERO External HTTP)
        from odoo.addons.alter3d_whatsapp.models.whatsapp_template_message import _WA_MSG_TOKEN

        WaSession = env["alter3d.whatsapp.session"].sudo()
        WaMsg = env["alter3d.whatsapp.message"].sudo()
        # SEC4-L4: Attach strictly to a simulation session, never to a live WhatsApp session
        wa_sess = WaSession.search([
            ("company_id", "=", cid),
            ("transport_mode", "=", "simulation"),
            ("session_state", "=", "connected"),
        ], limit=1) or WaSession.search([
            ("company_id", "=", cid),
            ("transport_mode", "=", "simulation"),
        ], limit=1)
        wa_refs = []
        if wa_sess:
            timeline = [
                (
                    f"DEMO-E2E-{DEMO_TAG}-01",
                    "outbound",
                    "devis_sent",
                    f"Salam Atelier MécaPrécis, votre devis {order.name} (12× engrenages PETG HF · 18 000 DA) est prêt. Acompte 50% (9 000 DA) pour lancement.",
                ),
                (
                    f"DEMO-E2E-{DEMO_TAG}-02",
                    "inbound",
                    "inbound_reply",
                    "Wa alaykoum salam, reçu BaridiMob 9 000 DA envoyé (réf BMOB-E2E-9000DA). Merci de lancer la série.",
                ),
                (
                    f"DEMO-E2E-{DEMO_TAG}-03",
                    "outbound",
                    "order_ready",
                    f"Acompte 9 000 DA vérifié ({deposit.name}). Série {job.name} imprimée en PETG HF et contrôlée QC.",
                ),
                (
                    f"DEMO-E2E-{DEMO_TAG}-04",
                    "outbound",
                    "shipping_tracking",
                    f"Colis {shipment.name} expédié via Yalidine (suivi : {shipment.tracking_number or 'YLD-E2E'}). Reste COD à la livraison : 9 500 DA.",
                ),
            ]
            for idem, direction, fam, body in timeline:
                existing_m = WaMsg.search([("company_id", "=", cid), ("idempotency_key", "=", idem)], limit=1)
                if not existing_m:
                    if direction == "inbound":
                        res_in = wa_sess._ingest_evolution_message_item({
                            "message_id": idem,
                            "from_phone": SYNTHETIC_DEMO_PHONE_RAW,
                            "pushName": partner.name,
                            "text": body,
                        })
                        existing_m = WaMsg.search([
                            ("company_id", "=", cid),
                            ("provider_message_id", "=", idem),
                        ], limit=1) or WaMsg.browse(res_in.get("message_id") or 0)
                        if existing_m and existing_m.exists():
                            existing_m._write_msg_guarded({"is_synthetic": True}, _token=_WA_MSG_TOKEN)
                    else:
                        existing_m = WaMsg.with_user(owner).with_company(cid).create({
                            "company_id": cid,
                            "session_id": wa_sess.id,
                            "partner_id": partner.id,
                            "sale_order_id": order.id,
                            "shipment_id": shipment.id,
                            "direction": "outbound",
                            "message_category": "transactional",
                            "template_family": fam,
                            "recipient_phone": SYNTHETIC_DEMO_PHONE_RAW,
                            "sender_display_name": partner.name,
                            "language": "fr",
                            "rendered_body": body,
                            "typing_delay_sec": 6,
                            "attachment_kind": "none",
                            "idempotency_key": idem,
                            "is_synthetic": True,
                        })
                        existing_m._write_msg_guarded({"state": "sent", "is_synthetic": True}, _token=_WA_MSG_TOKEN)
                if existing_m and existing_m.exists():
                    if fam == "shipping_tracking" and shipment.tracking_number and shipment.tracking_number not in (existing_m.rendered_body or ""):
                        existing_m._write_msg_guarded({"rendered_body": body}, _token=_WA_MSG_TOKEN)
                    wa_refs.append(existing_m.name)
        summary["whatsapp_trail"] = wa_refs

        # 8. Confirm printers have real Bambu Lab photos (never grey piece thumbnails)
        printers_info = []
        for p in env["alter3d.printer"].sudo().search([("company_id", "=", cid)]):
            printers_info.append(f"{p.code} ({p.name}, model={p.printer_model}, photo_bytes={len(p.printer_photo_128 or b'')})")
        summary["printers"] = printers_info

        cr.commit()
        for k, v in summary.items():
            print(f"E2E_{k.upper()}: {v}")


if __name__ == "__main__":
    target_db = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("ALTER3D_DEV_DB", "alter3d_dev")
    run_seed(target_db)
