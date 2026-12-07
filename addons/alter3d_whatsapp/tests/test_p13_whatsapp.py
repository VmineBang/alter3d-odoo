import base64
import hashlib
import hmac
import io
import json
import secrets
import urllib.error
import urllib.request
from unittest.mock import patch

from odoo import Command, api
from odoo.exceptions import AccessError, ValidationError
from odoo.service.model import call_kw
from odoo.tests.common import HttpCase, TransactionCase, tagged

from odoo.addons.alter3d_security.tests.common_rc import (
    assert_company_validator_reflection,
    assert_no_sentinel_leak,
    assert_refused,
    assert_state_unchanged,
    assert_two_company_isolation,
)


@tagged('post_install', '-at_install')
class TestPhase13Whatsapp(TransactionCase):
    """Phase 13 (P13-01..P13-05, Evolution HMAC, R-21 Promo OFF, STOP, Vocaux, PRO-07, RC-1..RC-9) tests."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.company_b = cls.env.ref('alter3d_core.company_alter_candle_synthetic')
        cls.admin_user = cls.env.ref('base.user_admin')
        cls.settings = cls.env['alter3d.security.settings'].get_settings()

        cls.group_owner = cls.env.ref('alter3d_security.group_alter3d_owner')
        cls.group_manager = cls.env.ref('alter3d_security.group_alter3d_manager')
        cls.group_sales = cls.env.ref('alter3d_security.group_alter3d_sales')
        cls.group_shipping = cls.env.ref('alter3d_security.group_alter3d_shipping')
        cls.group_purchasing = cls.env.ref('alter3d_security.group_alter3d_purchasing')
        cls.group_operator = cls.env.ref('alter3d_security.group_alter3d_printer_operator')
        cls.group_warehouse = cls.env.ref('alter3d_security.group_alter3d_warehouse')

        Users = cls.env['res.users']
        # Isolate existing owners in company_a if any, or verify Dual Owners (owner1_a + owner2_a)
        cls.owner1_a = Users.create({
            'name': 'P13 Owner 1 A',
            'login': 'p13_owner1_a',
            'email': 'p13.owner1.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner2_a = Users.create({
            'name': 'P13 Owner 2 A',
            'login': 'p13_owner2_a',
            'email': 'p13.owner2.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_b = Users.create({
            'name': 'P13 Owner B',
            'login': 'p13_owner_b',
            'email': 'p13.owner.b@synthetic.alter3d.local',
            'company_id': cls.company_b.id,
            'company_ids': [Command.set([cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_dual = Users.create({
            'name': 'P13 Owner Dual',
            'login': 'p13_owner_dual',
            'email': 'p13.owner.dual@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id, cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.manager_a = Users.create({
            'name': 'P13 Manager A',
            'login': 'p13_manager_a',
            'email': 'p13.manager.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_manager.id])],
        })
        cls.sales_a = Users.create({
            'name': 'P13 Sales A',
            'login': 'p13_sales_a',
            'email': 'p13.sales.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_sales.id])],
        })
        cls.shipping_a = Users.create({
            'name': 'P13 Shipping A',
            'login': 'p13_shipping_a',
            'email': 'p13.shipping.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_shipping.id])],
        })
        cls.purchasing_a = Users.create({
            'name': 'P13 Purchasing A',
            'login': 'p13_purchasing_a',
            'email': 'p13.purchasing.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_purchasing.id])],
        })
        cls.operator_a = Users.create({
            'name': 'P13 Operator A',
            'login': 'p13_operator_a',
            'email': 'p13.operator.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_operator.id])],
        })

        cls.settings.with_user(cls.admin_user).write({
            'primary_security_admin_user_id': cls.owner1_a.id,
        })
        cls.owner1_a.partner_id.sudo().write({'phone': '0550111001'})
        cls.owner2_a.partner_id.sudo().write({'phone': '0550111002'})

        owner1_env = api.Environment(cls.env.cr, cls.owner1_a.id, {'allowed_company_ids': [cls.company_a.id]})
        cls.webhook_secret = 'EVO_HMAC_WEBHOOK_SECRET_2026_SYN'
        cls.api_key_sentinel = 'EVO_API_KEY_SENTINEL_887766'
        cls.session_a = owner1_env['alter3d.whatsapp.session'].with_company(cls.company_a.id).create({
            'name': 'Alter 3D Evolution Dry-Run',
            'company_id': cls.company_a.id,
            'instance_name': 'alter3d_p13_sim_a',
            'api_key_secret': cls.api_key_sentinel,
            'webhook_hmac_secret': cls.webhook_secret,
            'is_default': True,
        })

        owner_b_env = api.Environment(cls.env.cr, cls.owner_b.id, {'allowed_company_ids': [cls.company_b.id]})
        cls.session_b = owner_b_env['alter3d.whatsapp.session'].with_company(cls.company_b.id).create({
            'name': 'Alter Candle Evolution Dry-Run',
            'company_id': cls.company_b.id,
            'instance_name': 'alter3d_p13_sim_b',
            'webhook_hmac_secret': 'EVO_CANDLE_SECRET_SYN',
            'is_default': True,
        })

        cls.customer_a = owner1_env['res.partner'].with_company(cls.company_a.id).create({
            'name': 'Client WhatsApp Alger',
            'company_id': cls.company_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0552233445',
            'street': '15 Rue Hassiba, Alger',
            'alter3d_wa_language': 'fr',
        })
        cls.supplier_a = owner1_env['res.partner'].with_company(cls.company_a.id).create({
            'name': 'Fournisseur Industriel Synthétique',
            'company_id': cls.company_a.id,
            'alter3d_partner_role': 'supplier',
            'supplier_rank': 1,
        })
        cls.service_prod_a = owner1_env['product.product'].with_company(cls.company_a.id).create({
            'name': 'Custom Print Part P13',
            'type': 'service',
            'company_id': cls.company_a.id,
            'list_price': 3000.0,
            'taxes_id': [Command.clear()],
        })

    def _as_user(self, user, company=None):
        co = company or user.company_id
        return api.Environment(self.env.cr, user.id, {'allowed_company_ids': [co.id]})

    def _sign_hmac(self, raw_bytes):
        return 'sha256=' + hmac.new(self.webhook_secret.encode('utf-8'), raw_bytes, hashlib.sha256).hexdigest()

    def test_01_evolution_session_webhook_hmac_replay_and_stop_opt_out(self):
        """P13-01, P13-02 & PH-TD-09: Simulation default, HMAC webhook guard, replay dedupe & STOP opt-out."""
        self.assertEqual(self.session_a.transport_mode, 'simulation')
        self.assertEqual(self.session_a.provider_mode, 'evolution_baileys')
        self.assertTrue(self.session_a.promotions_locked_off)

        owner_env = self._as_user(self.owner1_a, self.company_a)
        # Attempting to unlock promotions on session must raise ValidationError leaving DB unchanged (RC-5)
        assert_state_unchanged(
            self,
            self.env,
            ['alter3d.whatsapp.session'],
            lambda: owner_env['alter3d.whatsapp.session'].browse(self.session_a.id).write({'promotions_locked_off': False}),
        )

        # Bad or missing HMAC signature is refused and leaves DB untouched (RC-5)
        bad_body = json.dumps({'message_id': 'EVO-IN-001', 'from_phone': '0559900112', 'text': 'Salam'}).encode('utf-8')
        assert_state_unchanged(
            self,
            self.env,
            ['alter3d.whatsapp.message', 'res.partner'],
            lambda: self.session_a.process_inbound_webhook(bad_body, signature_header='sha256=deadbeef'),
        )

        # Valid HMAC from unknown phone lands in unlinked queue without auto-linking any customer (PH-TC-05)
        res1 = self.session_a.process_inbound_webhook(bad_body, signature_header=self._sign_hmac(bad_body))
        self.assertFalse(res1['deduplicated'])
        self.assertEqual(res1['link_state'], 'unlinked')
        msg1 = self.env['alter3d.whatsapp.message'].sudo().browse(res1['message_id'])
        self.assertFalse(msg1.partner_id)

        # Replaying identical provider message_id is deduplicated idempotently
        res_dup = self.session_a.process_inbound_webhook(bad_body, signature_header=self._sign_hmac(bad_body))
        self.assertTrue(res_dup['deduplicated'])
        self.assertEqual(res_dup['message_id'], res1['message_id'])

        # Grant order updates on customer_a, then send inbound 'STOP' via signed webhook -> auto-opts-out!
        self.customer_a.action_wa_grant_order_updates()
        self.assertEqual(self.customer_a.alter3d_wa_transactional_consent, 'granted')
        stop_body = json.dumps({
            'message_id': 'EVO-IN-STOP-01',
            'from_phone': '+213552233445',
            'text': 'STOP',
        }).encode('utf-8')
        stop_res = self.session_a.process_inbound_webhook(stop_body, signature_header=self._sign_hmac(stop_body))
        self.assertTrue(stop_res['opt_out_applied'])
        self.assertTrue(self.customer_a.alter3d_wa_opt_out)
        self.assertEqual(self.customer_a.alter3d_wa_transactional_consent, 'refused')

    def test_02_r21_promotions_off_and_stop_opt_out_refused_with_db_unchanged(self):
        """R-21 & RC-5: Promotional/broadcast messages and STOP opted-out contacts raise ValidationError with DB unchanged."""
        sales_env = self._as_user(self.sales_a, self.company_a)
        owner_env = self._as_user(self.owner1_a, self.company_a)
        watched = ['alter3d.whatsapp.template', 'alter3d.whatsapp.message']

        # Grant consent on customer first to isolate promo refusal from consent refusal
        cust = owner_env['res.partner'].with_company(self.company_a.id).create({
            'name': 'Client Promo Probe',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0553344556',
        })
        # Sending while consent is still 'unknown' is refused (RC-5)
        assert_state_unchanged(
            self,
            self.env,
            watched,
            lambda: sales_env['alter3d.whatsapp.message'].dispatch_transactional_event(
                company=self.company_a,
                template_family='devis_sent',
                partner=cust,
                context_vars={'customer_name': cust.name, 'order_number': 'S001'},
            ),
        )

        cust.action_wa_grant_order_updates()

        # 1) Attempting promotional template creation -> ValidationError, DB unchanged (RC-5)
        exc_tmpl = assert_state_unchanged(
            self,
            self.env,
            watched,
            lambda: owner_env['alter3d.whatsapp.template'].create({
                'name': 'Eid Promo Blast',
                'company_id': self.company_a.id,
                'template_family': 'promotional',
                'body_fr': 'Promo -30%',
                'body_ar': 'تخفيض',
            }),
        )
        self.assertIsInstance(exc_tmpl, ValidationError)

        # 2) Attempting promotional or broadcast message creation -> ValidationError, DB unchanged (RC-5)
        for bad_vals in (
            {'is_promotional': True, 'template_family': 'devis_sent'},
            {'is_broadcast': True, 'template_family': 'devis_sent'},
            {'message_category': 'promotional', 'template_family': 'devis_sent'},
            {'template_family': 'broadcast'},
        ):
            payload = {
                'company_id': self.company_a.id,
                'session_id': self.session_a.id,
                'partner_id': cust.id,
                'recipient_phone': '0553344556',
                'rendered_body': 'Promo Interdite',
                'idempotency_key': 'BAD-PROMO-KEY',
            }
            payload.update(bad_vals)
            exc_msg = assert_state_unchanged(
                self,
                self.env,
                watched,
                lambda p=payload: sales_env['alter3d.whatsapp.message'].create(p),
            )
            self.assertIsInstance(exc_msg, ValidationError)

        # 3) Customer opts out via 1-click STOP -> subsequent transactional send raises ValidationError, DB unchanged!
        cust.action_wa_stop_opt_out()
        self.assertTrue(cust.alter3d_wa_opt_out)
        exc_stop = assert_state_unchanged(
            self,
            self.env,
            watched,
            lambda: sales_env['alter3d.whatsapp.message'].dispatch_transactional_event(
                company=self.company_a,
                template_family='devis_sent',
                partner=cust,
                context_vars={'customer_name': cust.name, 'order_number': 'S002'},
                idempotency_key='STOP-BLOCKED-1',
            ),
        )
        self.assertIsInstance(exc_stop, ValidationError)

        # Even bypassing partner_id and passing the opted-out phone number directly is refused (RC-5)!
        exc_phone_stop = assert_state_unchanged(
            self,
            self.env,
            watched,
            lambda: owner_env['alter3d.whatsapp.message'].create({
                'company_id': self.company_a.id,
                'session_id': self.session_a.id,
                'template_family': 'owner_approval_alert',
                'owner_user_id': self.owner1_a.id,
                'recipient_phone': '+213 553 34 45 56',
                'rendered_body': 'Bypass attempt',
                'idempotency_key': 'STOP-BLOCKED-2',
            }),
        )
        self.assertIsInstance(exc_phone_stop, ValidationError)

    def test_03_devis_ready_bordereau_pdf_vocaux_ogg_opus_and_quarantine(self):
        """P13-03, P13-04 & AI-01: Transactional families, private Bordereau PDF, .ogg/opus Vocaux & 4-12s delay."""
        owner_env = self._as_user(self.owner1_a, self.company_a)
        ship_env = self._as_user(self.shipping_a, self.company_a)

        cust_ar = owner_env['res.partner'].with_company(self.company_a.id).create({
            'name': 'أمينة وهران',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0662334455',
            'street': '10 Rue Larbi Ben Mhidi, Oran',
            'alter3d_wa_language': 'ar',
        })
        cust_ar.action_wa_grant_order_updates()

        so = owner_env['sale.order'].with_company(self.company_a.id).create({
            'partner_id': cust_ar.id,
            'company_id': self.company_a.id,
            'alter3d_order_channel': 'whatsapp',
            'order_line': [Command.create({
                'product_id': self.service_prod_a.id,
                'product_uom_qty': 1.0,
                'price_unit': 4500.0,
                'tax_ids': [Command.clear()],
            })],
        })
        so.action_send_wa_devis()
        devis_msg = self.env['alter3d.whatsapp.message'].sudo().search([
            ('company_id', '=', self.company_a.id),
            ('sale_order_id', '=', so.id),
            ('template_family', '=', 'devis_sent'),
        ], limit=1)
        self.assertTrue(devis_msg)
        self.assertEqual(devis_msg.state, 'sent')
        self.assertEqual(devis_msg.language, 'ar')
        self.assertTrue(4 <= devis_msg.typing_delay_sec <= 12)

        # Book Yalidine shipment and send Bordereau PDF + tracking on WhatsApp
        yal_acc = owner_env['alter3d.courier.account'].with_company(self.company_a.id).create({
            'name': 'Yalidine P13 Test',
            'company_id': self.company_a.id,
            'courier_code': 'yalidine',
        })
        wilaya_31 = self.env.ref('alter3d_shipping.dz_wilaya_31')
        shp = ship_env['alter3d.shipment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'courier_account_id': yal_acc.id,
            'sale_order_id': so.id,
            'partner_id': cust_ar.id,
            'recipient_name': cust_ar.name,
            'recipient_phone': '0662334455',
            'delivery_type': 'home',
            'wilaya_id': wilaya_31.id,
            'street_address': '10 Rue Larbi Ben Mhidi, Oran',
            'order_product_amount_dzd': 4500.0,
        })
        shp.action_book_shipment()
        shp.action_send_wa_bordereau_tracking()
        trk_msg = self.env['alter3d.whatsapp.message'].sudo().search([
            ('company_id', '=', self.company_a.id),
            ('shipment_id', '=', shp.id),
            ('template_family', '=', 'shipping_tracking'),
        ], limit=1)
        self.assertTrue(trk_msg)
        self.assertEqual(trk_msg.attachment_kind, 'pdf_a6')
        self.assertEqual(trk_msg.document_attachment_id.id, shp.bordereau_attachment_id.id)
        self.assertEqual(trk_msg.attachment_sha256, shp.bordereau_sha256)

        # AI-01 .ogg/opus Voice Note (Vocaux) dispatch succeeds; invalid .mp3 or bad typing delay fails (RC-5)
        voc_msg = ship_env['alter3d.whatsapp.message'].dispatch_transactional_event(
            company=self.company_a,
            template_family='order_ready',
            partner=cust_ar,
            context_vars={'customer_name': cust_ar.name, 'order_number': so.name, 'product': 'Pièce 3D'},
            idempotency_key='VOCAUX-OGG-01',
            voice_spec={
                'filename': 'note_vocale_darja_01.ogg',
                'mime_type': 'audio/ogg; codecs=opus',
                'duration_sec': 9.5,
                'tts_engine': 'ar_dz_tts',
                'transcript': 'السلام عليكم، الطلب تاعك راهو واجد',
                'human_approved': True,
            },
        )
        self.assertTrue(voc_msg.is_voice_note)
        self.assertEqual(voc_msg.attachment_kind, 'voice_ogg_opus')
        self.assertEqual(voc_msg.state, 'sent')

        assert_state_unchanged(
            self,
            self.env,
            ['alter3d.whatsapp.message'],
            lambda: ship_env['alter3d.whatsapp.message'].dispatch_transactional_event(
                company=self.company_a,
                template_family='order_ready',
                partner=cust_ar,
                idempotency_key='VOCAUX-BAD-MP3',
                voice_spec={'filename': 'bad.mp3', 'mime_type': 'audio/ogg; codecs=opus', 'duration_sec': 5.0},
            ),
        )
        assert_state_unchanged(
            self,
            self.env,
            ['alter3d.whatsapp.template'],
            lambda: owner_env['alter3d.whatsapp.template'].create({
                'name': 'Fast Bot Typing',
                'company_id': self.company_a.id,
                'template_family': 'devis_sent',
                'typing_delay_sec': 1,
                'body_fr': 'Test',
                'body_ar': 'تجربة',
            }),
        )

        # P13-04 Post-restore quarantine blocks outbound sends until Owner releases it
        owner_env['alter3d.whatsapp.session'].browse(self.session_a.id).action_enter_post_restore_quarantine()
        assert_state_unchanged(
            self,
            self.env,
            ['alter3d.whatsapp.message'],
            lambda: ship_env['alter3d.whatsapp.message'].dispatch_transactional_event(
                company=self.company_a,
                template_family='order_ready',
                partner=cust_ar,
                idempotency_key='QUARANTINE-BLOCKED',
            ),
        )
        owner_env['alter3d.whatsapp.session'].browse(self.session_a.id).action_release_post_restore_quarantine()

    def test_04_pro07_dual_owner_push_and_whatsapp_escalation_across_all_4_triggers(self):
        """PRO-07: >= 100k DA PO, failed print, 0g spool depletion, and 50% mold deposit hold alert BOTH Owners."""
        pur_env = self._as_user(self.purchasing_a, self.company_a)
        owner1_env = self._as_user(self.owner1_a, self.company_a)
        op_env = self._as_user(self.operator_a, self.company_a)

        # Trigger 1: >= 100,000 DA TTC Purchase Order created by Purchasing
        po_big = pur_env['purchase.order'].with_company(self.company_a.id).create({
            'partner_id': self.supplier_a.id,
            'company_id': self.company_a.id,
            'order_line': [Command.create({
                'product_id': self.service_prod_a.id,
                'name': 'Thermoformer Vacuum Pump',
                'product_qty': 1.0,
                'price_unit': 145000.0,
                'tax_ids': [Command.clear()],
            })],
        })
        po_alert = self.env['alter3d.owner.alert'].sudo().search([
            ('company_id', '=', self.company_a.id),
            ('alert_type', '=', 'po_high_value'),
            ('res_model', '=', 'purchase.order'),
            ('res_id', '=', po_big.id),
        ], limit=1)
        self.assertTrue(po_alert)
        self.assertTrue(po_alert.push_dispatched)
        # Must notify BOTH owner1_a and owner2_a (and owner_dual), NEVER bootstrap admin!
        self.assertIn(self.owner1_a.id, po_alert.notified_owner_ids.ids)
        self.assertIn(self.owner2_a.id, po_alert.notified_owner_ids.ids)
        self.assertNotIn(self.admin_user.id, po_alert.notified_owner_ids.ids)
        self.assertGreaterEqual(po_alert.wa_dispatched_count, 2)

        # Non-owner cannot acknowledge PRO-07 alert; Operational Owner acknowledges cleanly
        assert_refused(self, pur_env['alter3d.owner.alert'].browse(po_alert.id).action_acknowledge)
        owner1_env['alter3d.owner.alert'].browse(po_alert.id).action_acknowledge()
        self.assertEqual(po_alert.state, 'acknowledged')

        # Trigger 2 & 3: Failed 3D Print Attempt + 0g Spool Depletion
        wh_a = self.env['stock.warehouse'].search([('company_id', '=', self.company_a.id)], limit=1)
        if not wh_a:
            wh_a = self.env['stock.warehouse'].create({
                'name': 'P13 WH A',
                'code': 'P13A',
                'company_id': self.company_a.id,
                'is_alter3d_main_warehouse': True,
            })
        wh_a.alter3d_ensure_zones()
        pla_prod = owner1_env['product.product'].with_company(self.company_a.id).create({
            'name': 'PLA Spool P13',
            'type': 'consu',
            'is_storable': True,
            'tracking': 'lot',
            'uom_id': self.env.ref('uom.product_uom_gram').id,
            'company_id': self.company_a.id,
            'alter3d_catalog_type': 'filament',
            'alter3d_material_type': 'pla',
            'standard_price': 3.5,
        })
        lot = owner1_env['stock.lot'].with_company(self.company_a.id).create({
            'product_id': pla_prod.id,
            'company_id': self.company_a.id,
        })
        self.env['stock.quant'].sudo()._update_available_quantity(
            pla_prod.sudo(), wh_a.lot_stock_id, 50.0, lot_id=lot.sudo()
        )
        spool = owner1_env['alter3d.filament.spool'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'product_id': pla_prod.id,
            'lot_id': lot.id,
            'warehouse_id': wh_a.id,
            'material_type': 'PLA',
            'initial_net_grams': 50.0,
            'remaining_grams': 50.0,
        })
        spool.action_activate()

        pjob = owner1_env['alter3d.print.job'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'job_type': 'internal',
            'required_material': 'PLA',
            'part_ids': [Command.create({'name': 'Test Part', 'estimated_grams': 50.0, 'estimated_hours': 1.0})],
        })
        pjob.action_approve_design()
        pjob.action_queue()
        att = op_env['alter3d.print.attempt'].browse(pjob.attempt_ids[0].id)
        att.action_start_printing()

        # Drain spool to exact 0g -> auto-triggers spool_depleted_0g PRO-07 alert!
        op_env['alter3d.filament.spool'].browse(spool.id).action_consume_grams(grams=50.0, job=pjob.id, attempt=att.id)
        self.assertEqual(spool.state, 'depleted')
        spool_alert = self.env['alter3d.owner.alert'].sudo().search([
            ('company_id', '=', self.company_a.id),
            ('alert_type', '=', 'spool_depleted_0g'),
            ('res_id', '=', spool.id),
        ], limit=1)
        self.assertTrue(spool_alert)
        self.assertIn(self.owner1_a.id, spool_alert.notified_owner_ids.ids)
        self.assertIn(self.owner2_a.id, spool_alert.notified_owner_ids.ids)

        # Fail print attempt -> auto-triggers print_failed PRO-07 alert!
        att.action_fail_adhesion()
        fail_alert = self.env['alter3d.owner.alert'].sudo().search([
            ('company_id', '=', self.company_a.id),
            ('alert_type', '=', 'print_failed'),
            ('res_id', '=', att.id),
        ], limit=1)
        self.assertTrue(fail_alert)

        # Trigger 4: Mold PRO-03 50% Deposit Hold escalation
        mold_job = owner1_env['alter3d.mold.job'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'mold_family': 'platinum_silicone',
            'is_commercial': True,
            'partner_id': self.customer_a.id,
            'selling_price_dzd': 28000.0,
        })
        mold_job.action_escalate_pro07_deposit_hold()
        dep_alert = self.env['alter3d.owner.alert'].sudo().search([
            ('company_id', '=', self.company_a.id),
            ('alert_type', '=', 'deposit_or_credit_hold'),
            ('res_model', '=', 'alter3d.mold.job'),
            ('res_id', '=', mold_job.id),
        ], limit=1)
        self.assertTrue(dep_alert)

    def test_05_rc4_zero_secret_phone_leak_isolation_and_rpc_guards(self):
        """RC-1..RC-9: Zero secret/phone leak, 2-company isolation, @api.private & forged context refusal."""
        sales_env = self._as_user(self.sales_a, self.company_a)
        op_env = self._as_user(self.operator_a, self.company_a)
        owner_b_env = self._as_user(self.owner_b, self.company_b)

        raw_phone_sentinel = '0778899112'
        # RC-4: Refused operation with secret & raw phone never leaks sentinels in exception, logs, or chatter
        assert_no_sentinel_leak(
            self,
            self.env,
            [self.api_key_sentinel, self.webhook_secret, raw_phone_sentinel],
            lambda: sales_env['alter3d.whatsapp.message'].create({
                'company_id': self.company_a.id,
                'session_id': self.session_a.id,
                'template_family': 'promotional',
                'recipient_phone': raw_phone_sentinel,
                'rendered_body': 'Blocked promo',
            }),
        )

        # Forged install_mode=True context & @api.private RPC calls are refused
        for actor_env in (sales_env, op_env):
            with self.assertRaises(AccessError):
                call_kw(
                    actor_env['alter3d.whatsapp.session'],
                    'read',
                    [[self.session_a.id], ['api_key_secret', 'webhook_hmac_secret']],
                    {'context': {'install_mode': True}},
                )
            with self.assertRaises(AccessError):
                call_kw(actor_env['alter3d.whatsapp.session'], '_get_raw_wa_secrets', [[self.session_a.id]], {})
            with self.assertRaises(AccessError):
                call_kw(actor_env['alter3d.owner.alert'], '_trigger_pro07_alert', [], {
                    'company': self.company_a.id,
                    'alert_type': 'po_high_value',
                    'res_model': 'purchase.order',
                    'res_id': 1,
                    'record_ref': 'FORGED',
                    'summary': 'Forged',
                    'idempotency_key': 'FORGED',
                })

        # RC-3: Strict 2-company isolation across Alter 3D Print and Alter Candle
        tmpl_a = self.env['alter3d.whatsapp.template']._get_or_bootstrap_family_template(self.company_a, 'devis_sent')
        tmpl_b = self.env['alter3d.whatsapp.template']._get_or_bootstrap_family_template(self.company_b, 'devis_sent')
        assert_two_company_isolation(
            self,
            'alter3d.whatsapp.template',
            tmpl_a,
            tmpl_b,
            {'only_a': self.owner1_a, 'only_b': self.owner_b, 'dual': self.owner_dual},
            self.company_a,
            self.company_b,
        )
        assert_two_company_isolation(
            self,
            'alter3d.whatsapp.session',
            self.session_a,
            self.session_b,
            {'only_a': self.owner1_a, 'only_b': self.owner_b, 'dual': self.owner_dual},
            self.company_a,
            self.company_b,
        )

        # RC-9 reflection & UI view rendering
        assert_company_validator_reflection(
            self,
            self.env,
            model_prefixes=('alter3d.whatsapp', 'alter3d.owner.alert'),
        )
        for user in (self.owner1_a, self.sales_a, self.shipping_a):
            u_env = self._as_user(user, self.company_a)
            views = u_env['alter3d.whatsapp.message'].get_views([(False, 'list'), (False, 'form')])
            self.assertEqual(set(views['views']), {'list', 'form'})
        owner_b_views = owner_b_env['alter3d.whatsapp.session'].get_views([(False, 'list'), (False, 'form')])
        self.assertEqual(set(owner_b_views['views']), {'list', 'form'})

    def test_06_f3_adversarial_rpc_consent_disable_and_read_group_regressions(self):
        """F3a-F3d regressions: partner_id=False consent, forged owner_approval_alert, @api.private, disable switch & _read_group."""
        owner_env = self._as_user(self.owner1_a, self.company_a)
        mgr_env = self._as_user(self.manager_a, self.company_a)
        sales_env = self._as_user(self.sales_a, self.company_a)
        ship_env = self._as_user(self.shipping_a, self.company_a)
        op_env = self._as_user(self.operator_a, self.company_a)
        watched = ['alter3d.whatsapp.template', 'alter3d.whatsapp.message', 'alter3d.owner.alert']

        cust_unknown = owner_env['res.partner'].with_company(self.company_a.id).create({
            'name': 'Client Unknown Consent F3a',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0771234567',
        })
        self.assertEqual(cust_unknown.alter3d_wa_transactional_consent, 'unknown')

        cust_granted = owner_env['res.partner'].with_company(self.company_a.id).create({
            'name': 'Client Granted Consent F3a',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0779876543',
        })
        cust_granted.action_wa_grant_order_updates()

        # F3a-1: Omitting partner_id (partner_id=False) on customer family over call_kw is REFUSED (RC-5)!
        exc_nopartner = assert_state_unchanged(
            self,
            self.env,
            watched,
            lambda: call_kw(
                sales_env['alter3d.whatsapp.message'],
                'create',
                [[{
                    'company_id': self.company_a.id,
                    'session_id': self.session_a.id,
                    'partner_id': False,
                    'template_family': 'devis_sent',
                    'recipient_phone': '0771234567',
                    'rendered_body': 'No-partner bypass attempt',
                    'idempotency_key': 'F3A-NOPARTNER-1',
                }]],
                {},
            ),
        )
        self.assertIsInstance(exc_nopartner, ValidationError)

        # F3a-2: Passing a consented partner_id while targeting an unconsented customer's phone is ALSO refused!
        exc_swap_phone = assert_state_unchanged(
            self,
            self.env,
            watched,
            lambda: call_kw(
                sales_env['alter3d.whatsapp.message'],
                'create',
                [[{
                    'company_id': self.company_a.id,
                    'session_id': self.session_a.id,
                    'partner_id': cust_granted.id,
                    'template_family': 'devis_sent',
                    'recipient_phone': '0771234567',
                    'rendered_body': 'Phone swap bypass attempt',
                    'idempotency_key': 'F3A-SWAPPHONE-1',
                }]],
                {},
            ),
        )
        self.assertIsInstance(exc_swap_phone, ValidationError)

        # F3a-3: Sales/Shipping forging template_family='owner_approval_alert' via create() is REFUSED!
        for actor_env in (sales_env, ship_env):
            exc_forged_alert = assert_state_unchanged(
                self,
                self.env,
                watched,
                lambda env_u=actor_env: call_kw(
                    env_u['alter3d.whatsapp.message'],
                    'create',
                    [[{
                        'company_id': self.company_a.id,
                        'session_id': self.session_a.id,
                        'template_family': 'owner_approval_alert',
                        'owner_user_id': self.owner1_a.id,
                        'recipient_phone': '0550111001',
                        'rendered_body': 'Forged owner alert',
                        'idempotency_key': 'F3A-FORGED-OWNER-ALERT',
                    }]],
                    {},
                ),
            )
            self.assertIsInstance(exc_forged_alert, AccessError)

        # F3b-1: dispatch_transactional_event is @api.private and blocked over call_kw for ALL principals!
        for actor_env in (sales_env, ship_env, mgr_env, owner_env):
            with self.assertRaises(AccessError):
                call_kw(
                    actor_env['alter3d.whatsapp.message'],
                    'dispatch_transactional_event',
                    [self.company_a.id, 'owner_approval_alert', False, '0559998877'],
                    {},
                )

        # F3b-2: Public action buttons enforce explicit role + company checks over call_kw
        so_f3 = sales_env['sale.order'].with_company(self.company_a.id).create({
            'partner_id': cust_granted.id,
            'company_id': self.company_a.id,
            'order_line': [Command.create({
                'product_id': self.service_prod_a.id,
                'product_uom_qty': 1.0,
                'price_unit': 2500.0,
                'tax_ids': [Command.clear()],
            })],
        })
        for unauth_env in (op_env, ship_env):
            with self.assertRaises(AccessError):
                call_kw(unauth_env['sale.order'], 'action_send_wa_devis', [[so_f3.id]], {})

        po_f3 = self._as_user(self.purchasing_a, self.company_a)['purchase.order'].with_company(self.company_a.id).create({
            'partner_id': self.supplier_a.id,
            'company_id': self.company_a.id,
            'order_line': [Command.create({
                'product_id': self.service_prod_a.id,
                'name': 'Industrial Heater',
                'product_qty': 1.0,
                'price_unit': 120000.0,
                'tax_ids': [Command.clear()],
            })],
        })
        for unauth_env in (sales_env, op_env):
            with self.assertRaises(AccessError):
                call_kw(unauth_env['purchase.order'], 'action_escalate_pro07_owner_approval', [[po_f3.id]], {})

        # F3c: Owner action_disable_template() permanently blocks sends without re-bootstrapping a new template!
        tmpl_devis = self.env['alter3d.whatsapp.template']._get_or_bootstrap_family_template(self.company_a, 'devis_sent')
        call_kw(owner_env['alter3d.whatsapp.template'], 'action_disable_template', [[tmpl_devis.id]], {})
        self.assertEqual(tmpl_devis.state, 'disabled')
        self.assertFalse(tmpl_devis.is_family_enabled)

        exc_disabled = assert_state_unchanged(
            self,
            self.env,
            watched,
            lambda: call_kw(sales_env['sale.order'], 'action_send_wa_devis', [[so_f3.id]], {}),
        )
        self.assertIsInstance(exc_disabled, ValidationError)

        # Re-approving via Operational Owner restores sending cleanly
        call_kw(owner_env['alter3d.whatsapp.template'], 'action_owner_approve_template', [[tmpl_devis.id]], {})
        call_kw(sales_env['sale.order'], 'action_send_wa_devis', [[so_f3.id]], {})
        sent_f3 = self.env['alter3d.whatsapp.message'].sudo().search([
            ('company_id', '=', self.company_a.id),
            ('sale_order_id', '=', so_f3.id),
            ('template_family', '=', 'devis_sent'),
        ], limit=1)
        self.assertEqual(sent_f3.state, 'sent')

        # F3d: _read_group and _search (domain + order) block Evolution secrets for Owner, Manager, Sales & Operator!
        for actor_env in (owner_env, mgr_env, sales_env, op_env):
            for secret_fld in ('api_key_secret', 'instance_token_secret', 'webhook_hmac_secret'):
                with self.assertRaises(AccessError):
                    call_kw(
                        actor_env['alter3d.whatsapp.session'],
                        'formatted_read_group',
                        [[['id', '=', self.session_a.id]], [secret_fld], []],
                        {},
                    )
                with self.assertRaises(AccessError):
                    call_kw(
                        actor_env['alter3d.whatsapp.session'],
                        'formatted_read_group',
                        [[], ['transport_mode'], [f'{secret_fld}:count_distinct']],
                        {},
                    )
                with self.assertRaises(AccessError):
                    call_kw(
                        actor_env['alter3d.whatsapp.session'],
                        'search',
                        [[[secret_fld, '=like', 'EVO_%']]],
                        {},
                    )
                with self.assertRaises(AccessError):
                    call_kw(
                        actor_env['alter3d.whatsapp.session'],
                        'search',
                        [[]],
                        {'order': f'{secret_fld} asc'},
                    )

    def test_07_evolution_v2_webhook_envelopes_from_me_connection_update_and_offline_sync_guard(self):
        """Evolution v2.2.3 envelopes (messages.upsert, @lid/@s.whatsapp.net, fromMe, broadcast skip, connection.update, live sync test_enable guard)."""
        owner_env = self._as_user(self.owner1_a, self.company_a)
        sess = owner_env['alter3d.whatsapp.session'].browse(self.session_a.id)

        # 1. messages.upsert with @lid + remoteJidAlt real phone + pushName + extendedTextMessage
        lid_env = {
            'event': 'messages.upsert',
            'instance': 'alter3d_p13_sim_a',
            'data': {
                'key': {
                    'id': 'EVO-V2-LID-001',
                    'fromMe': False,
                    'remoteJid': '998877665544@lid',
                    'remoteJidAlt': '213554433221@s.whatsapp.net',
                },
                'pushName': 'Karim Proto',
                'messageTimestamp': 1764280000,
                'message': {
                    'extendedTextMessage': {
                        'text': 'Salam, je veux un devis pour 5 boitiers',
                    },
                },
            },
        }
        raw_lid = json.dumps(lid_env).encode('utf-8')
        res_lid = sess.process_inbound_webhook(raw_lid, signature_header=self._sign_hmac(raw_lid))
        self.assertFalse(res_lid['deduplicated'])
        self.assertEqual(res_lid['direction'], 'inbound')
        msg_lid = self.env['alter3d.whatsapp.message'].sudo().browse(res_lid['message_id'])
        self.assertEqual(msg_lid.recipient_phone, '0554433221')
        self.assertEqual(msg_lid.sender_display_name, 'Karim Proto')
        self.assertFalse(msg_lid.is_read_in_erp)
        self.assertEqual(msg_lid.state, 'received')

        # Replay deduplication
        res_lid_dup = sess.process_inbound_webhook(raw_lid, signature_header=self._sign_hmac(raw_lid))
        self.assertTrue(res_lid_dup['deduplicated'])

        # 2. Voice note (audioMessage) & status@broadcast / @newsletter skip
        voice_env = {
            'event': 'MESSAGES_UPSERT',
            'data': {
                'key': {'id': 'EVO-V2-AUD-002', 'fromMe': False, 'remoteJid': '213554433221@s.whatsapp.net'},
                'pushName': 'Karim Proto',
                'message': {'audioMessage': {'ptt': True, 'seconds': 14}},
            },
        }
        raw_voice = json.dumps(voice_env).encode('utf-8')
        res_voice = sess.process_inbound_webhook(raw_voice, shared_secret_header=self.webhook_secret)
        msg_voice = self.env['alter3d.whatsapp.message'].sudo().browse(res_voice['message_id'])
        self.assertTrue(msg_voice.is_voice_note)
        self.assertEqual(msg_voice.rendered_body, 'Message vocal')

        for skip_jid in ('status@broadcast', '120363000000@newsletter'):
            skip_raw = json.dumps({
                'event': 'messages.upsert',
                'data': {'key': {'id': f'SKIP-{skip_jid}', 'remoteJid': skip_jid}, 'message': {'conversation': 'ignored'}},
            }).encode('utf-8')
            skip_res = sess.process_inbound_webhook(skip_raw, shared_secret_header=self.webhook_secret)
            self.assertTrue(skip_res.get('skipped'))

        # 3. Phone-originated fromMe: true (send.message) creates outbound read message without STOP opt-out
        from_me_raw = json.dumps({
            'event': 'send.message',
            'data': {
                'key': {'id': 'EVO-V2-FROMME-003', 'fromMe': True, 'remoteJid': '213554433221@s.whatsapp.net'},
                'message': {'conversation': 'Bonjour, devis envoyé !'},
            },
        }).encode('utf-8')
        res_me = sess.process_inbound_webhook(from_me_raw, shared_secret_header=self.webhook_secret)
        msg_me = self.env['alter3d.whatsapp.message'].sudo().browse(res_me['message_id'])
        self.assertEqual(msg_me.direction, 'outbound')
        self.assertEqual(msg_me.state, 'sent')
        self.assertTrue(msg_me.is_read_in_erp)
        self.assertEqual(msg_me.idempotency_key, 'OUTBOUND-SYNC-EVO-V2-FROMME-003')

        # 4. connection.update updates session_state but NEVER overrides post-restore quarantine
        for raw_st, expected_st in (('connecting', 'qr_pending'), ('close', 'disconnected'), ('open', 'connected')):
            conn_raw = json.dumps({'event': 'connection.update', 'data': {'state': raw_st}}).encode('utf-8')
            sess.process_inbound_webhook(conn_raw, shared_secret_header=self.webhook_secret)
            self.assertEqual(sess.session_state, expected_st)

        sess.action_enter_post_restore_quarantine()
        open_raw = json.dumps({'event': 'connection.update', 'data': {'state': 'open'}}).encode('utf-8')
        sess.process_inbound_webhook(open_raw, shared_secret_header=self.webhook_secret)
        self.assertEqual(sess.session_state, 'quarantined_post_restore')
        sess.action_release_post_restore_quarantine()

        # 5. Live sync strictly skipped during test_enable (0 network calls!)
        sync_res = sess.action_sync_evolution_live()
        self.assertTrue(sync_res.get('skipped'))
        self.assertEqual(sync_res.get('reason'), 'test_enable')

        # 6. Single-call write switching to live mode with api_key_secret flushes before _check_live_session_gate
        sess_flush = owner_env['alter3d.whatsapp.session'].create({
            'name': 'Single Write Live Gate Probe',
            'company_id': self.company_a.id,
            'instance_name': 'alter3d_p13_flush_probe',
            'is_default': False,
        })
        sess_flush.write({
            'transport_mode': 'live',
            'live_authorized': True,
            'api_key_secret': 'EVO_LIVE_FLUSH_TEST_999',
        })
        self.assertEqual(sess_flush.transport_mode, 'live')
        self.assertTrue(sess_flush.live_authorized)

        # Security audit regression: WA secret guards across _read_format, export_data, formatted_read_group(ing_sets)
        sales_env = api.Environment(self.env.cr, self.sales_a.id, {'allowed_company_ids': [self.company_a.id]})
        with self.assertRaises(AccessError):
            sales_env['alter3d.whatsapp.session'].browse(sess_flush.id)._read_format(['name', 'api_key_secret'])
        with self.assertRaises(AccessError):
            owner_env['alter3d.whatsapp.session'].browse(sess_flush.id).export_data(['name', 'api_key_secret'])
        with self.assertRaises(AccessError):
            sales_env['alter3d.whatsapp.session'].formatted_read_grouping_sets(
                [],
                grouping_sets=[('api_key_secret',)],
                aggregates=['__count'],
            )
        owner_fmt = owner_env['alter3d.whatsapp.session'].browse(sess_flush.id)._read_format(['name', 'api_key_secret'])
        self.assertNotIn('EVO_LIVE_FLUSH_TEST_999', str(owner_fmt[0].get('api_key_secret') or ''))

    def test_08_wa_parameters_drawer_rpc_contact_lid_mapping_and_owner_demo_purge(self):
        """Native WhatsApp Parameters RPCs, /chat/findContacts @lid->phone/pushName mapping, JID skip & Owner demo purge."""
        owner_env = self._as_user(self.owner1_a, self.company_a)
        mgr_env = self._as_user(self.manager_a, self.company_a)
        sales_env = self._as_user(self.sales_a, self.company_a)
        op_env = self._as_user(self.operator_a, self.company_a)

        sess = owner_env['alter3d.whatsapp.session'].browse(self.session_a.id)

        # 1. /chat/findContacts @lid mapping resolves real phone & pushName while skipping broadcast/newsletter/orphan @lid
        contact_rows = [
            {
                'id': '19283746556473@lid',
                'remoteJidAlt': '213558899001@s.whatsapp.net',
                'pushName': 'Yacine Atelier',
            },
            {
                'remoteJid': 'status@broadcast',
                'pushName': 'Ignored Broadcast',
            },
            {
                'remoteJid': '12036300112233@newsletter',
                'pushName': 'Ignored Newsletter',
            },
        ]
        cmap = sess._build_evolution_contact_map(contact_rows)
        self.assertEqual(cmap['19283746556473@lid']['phone'], '0558899001')
        self.assertEqual(cmap['19283746556473@lid']['push_name'], 'Yacine Atelier')
        self.assertNotIn('status@broadcast', cmap)
        self.assertNotIn('12036300112233@newsletter', cmap)

        # Ingest message with @lid only (no remoteJidAlt on message, resolved via contact_map) -> maps to real phone!
        mapped_res = sess._ingest_evolution_message_item(
            {
                'key': {
                    'id': 'EVO-LID-CONTACTMAP-01',
                    'fromMe': False,
                    'remoteJid': '19283746556473@lid',
                },
                'messageTimestamp': 1764280500,
                'message': {'conversation': 'Salam, pièce prête ?'},
            },
            contact_map=cmap,
        )
        self.assertFalse(mapped_res.get('deduplicated'))
        self.assertTrue(mapped_res.get('message_id'))
        mapped_msg = self.env['alter3d.whatsapp.message'].sudo().browse(mapped_res['message_id'])
        self.assertEqual(mapped_msg.recipient_phone, '0558899001')
        self.assertEqual(mapped_msg.sender_display_name, 'Yacine Atelier')

        # status@broadcast, @newsletter, and @g.us are skipped; unmapped 14-digit @lid lands in unlinked queue
        for bad_jid in (
            'status@broadcast',
            '12036300998877@newsletter',
            '12036344556677@g.us',
        ):
            skip_res = sess._ingest_evolution_message_item(
                {
                    'key': {'id': f'SKIP-JID-{bad_jid}', 'fromMe': False, 'remoteJid': bad_jid},
                    'message': {'conversation': 'Should never appear in inbox'},
                },
                contact_map=cmap,
            )
            self.assertTrue(skip_res.get('skipped'), f'Expected {bad_jid} to be skipped')

        orphan_lid_res = sess._ingest_evolution_message_item(
            {
                'key': {'id': 'ORPHAN-LID-01', 'fromMe': False, 'remoteJid': '18472938472938@lid'},
                'pushName': 'Unknown LID Sender',
                'message': {'conversation': 'Bonjour sans numero'},
            },
            contact_map=cmap,
        )
        self.assertFalse(orphan_lid_res.get('skipped'))
        self.assertEqual(orphan_lid_res.get('link_state'), 'unlinked')
        orphan_lid_msg = self.env['alter3d.whatsapp.message'].sudo().browse(orphan_lid_res['message_id'])
        self.assertEqual(orphan_lid_msg.recipient_phone, 'lid:18472938472938')
        self.assertFalse(orphan_lid_msg.partner_id)
        self.assertFalse(orphan_lid_res.get('opt_out_applied'))

        # 2. rpc_get_wa_parameters_state enforces RBAC and never leaks raw secrets
        with self.assertRaises(AccessError):
            op_env['alter3d.whatsapp.session'].with_company(self.company_a.id).rpc_get_wa_parameters_state()

        sales_state = sales_env['alter3d.whatsapp.session'].with_company(self.company_a.id).rpc_get_wa_parameters_state()
        self.assertFalse(sales_state['can_manage_lines'])
        self.assertFalse(sales_state['can_purge_demo'])
        self.assertNotIn(self.api_key_sentinel, json.dumps(sales_state))

        owner_state = owner_env['alter3d.whatsapp.session'].with_company(self.company_a.id).rpc_get_wa_parameters_state()
        self.assertTrue(owner_state['can_manage_lines'])
        self.assertTrue(owner_state['can_purge_demo'])
        self.assertGreaterEqual(len(owner_state['lines']), 2)
        self.assertNotIn(self.api_key_sentinel, json.dumps(owner_state))
        self.assertNotIn(self.webhook_secret, json.dumps(owner_state))

        # 3. rpc_update_wa_instance_settings & rpc_wa_session_action enforce role guards and test_enable safety
        for unauth_env in (sales_env, op_env):
            with self.assertRaises(AccessError):
                unauth_env['alter3d.whatsapp.session'].with_company(self.company_a.id).rpc_update_wa_instance_settings(
                    sess.id, {'read_receipts': False}
                )
            with self.assertRaises(AccessError):
                unauth_env['alter3d.whatsapp.session'].with_company(self.company_a.id).rpc_wa_session_action(
                    sess.id, 'restart'
                )
        with self.assertRaises(AccessError):
            mgr_env['alter3d.whatsapp.session'].with_company(self.company_a.id).rpc_wa_session_action(
                sess.id, 'logout'
            )

        upd_res = owner_env['alter3d.whatsapp.session'].with_company(self.company_a.id).rpc_update_wa_instance_settings(
            sess.id,
            {'read_receipts': False, 'always_online': True, 'reject_calls': True},
        )
        self.assertFalse(upd_res['synced_live'])
        self.assertFalse(sess.evo_read_receipts)
        self.assertTrue(sess.evo_always_online)
        self.assertTrue(sess.evo_reject_calls)

        logout_res = owner_env['alter3d.whatsapp.session'].with_company(self.company_a.id).rpc_wa_session_action(
            sess.id, 'logout'
        )
        self.assertEqual(logout_res['executed_action'], 'logout')
        self.assertEqual(sess.session_state, 'disconnected')

        restart_res = owner_env['alter3d.whatsapp.session'].with_company(self.company_a.id).rpc_wa_session_action(
            sess.id, 'restart'
        )
        self.assertEqual(restart_res['executed_action'], 'restart')

        # 4. Owner-only 1-click Purge of non-live demo/synthetic messages preserves live rows & standard unlink guard
        live_sess = owner_env['alter3d.whatsapp.session'].create({
            'name': 'Live Keep Guard Session',
            'company_id': self.company_a.id,
            'instance_name': 'alter3d_p13_live_keep',
            'transport_mode': 'live',
            'live_authorized': True,
            'api_key_secret': 'EVO_LIVE_KEEP_SECRET_777',
            'webhook_hmac_secret': self.webhook_secret,
            'is_default': False,
        })
        live_raw = json.dumps({
            'event': 'messages.upsert',
            'data': {
                'key': {'id': 'REAL-LIVE-MSG-KEEP-01', 'fromMe': False, 'remoteJid': '213551122334@s.whatsapp.net'},
                'pushName': 'Real Client Alger',
                'message': {'conversation': 'Message client réel à conserver'},
            },
        }).encode('utf-8')
        live_ing = live_sess.process_inbound_webhook(live_raw, signature_header=self._sign_hmac(live_raw))
        live_msg = self.env['alter3d.whatsapp.message'].sudo().browse(live_ing['message_id'])
        self.assertEqual(live_msg.transport_mode, 'live')

        # Direct unlink() remains forbidden even for Owner (audit immutability!)
        with self.assertRaises(AccessError):
            owner_env['alter3d.whatsapp.message'].browse(mapped_msg.id).unlink()

        # Non-owners cannot purge demo messages (RC-5 DB unchanged)
        for non_owner_env in (sales_env, mgr_env, op_env):
            assert_state_unchanged(
                self,
                self.env,
                ['alter3d.whatsapp.message'],
                lambda env_u=non_owner_env: env_u['alter3d.whatsapp.message'].with_company(
                    self.company_a.id
                ).rpc_purge_non_live_demo_messages(),
            )

        purge_res = owner_env['alter3d.whatsapp.message'].with_company(
            self.company_a.id
        ).rpc_purge_non_live_demo_messages()
        self.assertGreaterEqual(purge_res['purged_count'], 1)
        self.assertFalse(mapped_msg.exists())
        self.assertTrue(live_msg.exists(), 'Live Evolution message must NEVER be deleted by demo purge!')

    def test_09_sec_h1_lid_spoofing_protection_explicit_lid_linking_and_utf8_signature(self):
        """SEC-H1: Reject @lid pushName/wildcard STOP spoofing, require confirmed alter3d_wa_lid, and handle non-ASCII sigs."""
        owner_env = self._as_user(self.owner1_a, self.company_a)
        sales_env = self._as_user(self.sales_a, self.company_a)
        ship_env = self._as_user(self.shipping_a, self.company_a)
        op_env = self._as_user(self.operator_a, self.company_a)
        owner_b_env = self._as_user(self.owner_b, self.company_b)

        live_sess = owner_env['alter3d.whatsapp.session'].create({
            'name': 'SEC-H1 Live Session',
            'company_id': self.company_a.id,
            'instance_name': 'alter3d_sec_h1_live',
            'transport_mode': 'live',
            'live_authorized': True,
            'api_key_secret': 'EVO_H1_KEY_001',
            'webhook_hmac_secret': self.webhook_secret,
            'is_default': False,
        })

        karim = owner_env['res.partner'].with_company(self.company_a.id).create({
            'name': 'Karim Spoof Target',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0557112233',
        })
        karim.action_wa_grant_order_updates()

        # 1. @lid messages with spoofed pushName (exact name, '%', 'Kar%') and 'STOP' must NEVER link or opt out
        spoof_cases = [
            ('SPOOF-EXACT-01', '77112233445566@lid', 'Karim Spoof Target'),
            ('SPOOF-WILDCARD-02', '77112233445567@lid', '%'),
            ('SPOOF-PREFIX-03', '77112233445568@lid', 'Kar%'),
        ]
        spoof_msg_ids = []
        for msg_id, lid_jid, spoof_name in spoof_cases:
            raw = json.dumps({
                'event': 'messages.upsert',
                'data': {
                    'key': {
                        'id': msg_id,
                        'fromMe': False,
                        'remoteJid': lid_jid,
                    },
                    'pushName': spoof_name,
                    'message': {'conversation': 'STOP'},
                },
            }).encode('utf-8')
            res = live_sess.process_inbound_webhook(raw, signature_header=self._sign_hmac(raw))
            self.assertEqual(res['link_state'], 'unlinked')
            self.assertFalse(res['opt_out_applied'])
            rec = self.env['alter3d.whatsapp.message'].sudo().browse(res['message_id'])
            raw_lid = lid_jid.split('@')[0]
            self.assertEqual(rec.recipient_phone, f'lid:{raw_lid}')
            self.assertFalse(rec.partner_id)
            self.assertEqual(rec.inbound_link_state, 'unlinked')
            self.assertFalse(rec.is_synthetic)
            spoof_msg_ids.append(rec.id)

        karim.invalidate_recordset(['alter3d_wa_opt_out', 'alter3d_wa_transactional_consent', 'alter3d_wa_lid'])
        self.assertFalse(karim.alter3d_wa_opt_out)
        self.assertEqual(karim.alter3d_wa_transactional_consent, 'granted')
        self.assertFalse(karim.alter3d_wa_lid)

        # 2. Staff confirmation helper rpc_link_wa_lid_to_partner enforces RBAC & company isolation
        first_lid_msg_id = spoof_msg_ids[0]
        for unauth_env in (op_env, ship_env, owner_b_env):
            with self.assertRaises(AccessError):
                unauth_env['res.partner'].rpc_link_wa_lid_to_partner(first_lid_msg_id, karim.id)

        link_res = sales_env['res.partner'].rpc_link_wa_lid_to_partner(first_lid_msg_id, karim.id)
        self.assertEqual(link_res['partner_id'], karim.id)
        self.assertEqual(link_res['alter3d_wa_lid'], '77112233445566')
        self.assertEqual(link_res['link_state'], 'linked')
        self.assertEqual(karim.alter3d_wa_lid, '77112233445566')
        linked_msg = self.env['alter3d.whatsapp.message'].sudo().browse(first_lid_msg_id)
        self.assertEqual(linked_msg.partner_id.id, karim.id)
        self.assertEqual(linked_msg.inbound_link_state, 'linked')

        # Duplicate LID assignment to a second customer in same company is refused
        other_cust = owner_env['res.partner'].with_company(self.company_a.id).create({
            'name': 'Second Customer Company A',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0557998877',
        })
        with self.assertRaises(ValidationError):
            sales_env['res.partner'].rpc_link_wa_lid_to_partner(first_lid_msg_id, other_cust.id)

        # Cross-company same raw_lid_id in company_b must NOT match company_a's partner
        b_lid_raw = json.dumps({
            'event': 'messages.upsert',
            'data': {
                'key': {'id': 'COB-LID-01', 'fromMe': False, 'remoteJid': '77112233445566@lid'},
                'pushName': 'Karim Spoof Target',
                'message': {'conversation': 'STOP'},
            },
        }).encode('utf-8')
        b_res = self.session_b.process_inbound_webhook(b_lid_raw, shared_secret_header='EVO_CANDLE_SECRET_SYN')
        self.assertEqual(b_res['link_state'], 'unlinked')
        self.assertFalse(b_res['opt_out_applied'])

        # 3. Subsequent message from confirmed @lid on company_a resolves to Karim and applies STOP cleanly
        confirmed_stop_raw = json.dumps({
            'event': 'messages.upsert',
            'data': {
                'key': {'id': 'CONFIRMED-LID-STOP-01', 'fromMe': False, 'remoteJid': '77112233445566@lid'},
                'pushName': 'Any Display Name',
                'message': {'conversation': 'STOP'},
            },
        }).encode('utf-8')
        confirmed_res = live_sess.process_inbound_webhook(
            confirmed_stop_raw, signature_header=self._sign_hmac(confirmed_stop_raw)
        )
        self.assertEqual(confirmed_res['link_state'], 'linked')
        self.assertTrue(confirmed_res['opt_out_applied'])
        self.assertTrue(karim.alter3d_wa_opt_out)
        self.assertEqual(karim.alter3d_wa_transactional_consent, 'refused')

        # 4. verify_webhook_signature handles non-ASCII / surrogate signatures cleanly with AccessError (never 500)
        for bad_sig in ('sha256=ééé', 'sha256=🔒', 'sha256=\ud800'):
            with self.assertRaises(AccessError):
                live_sess.verify_webhook_signature(b'{}', signature_header=bad_sig)
        with self.assertRaises(AccessError):
            live_sess.verify_webhook_signature(b'{}', shared_secret_header='clé-secrète-\ud800')

    def test_10_contact_sync_zero_unlinked_contact_media_storage_and_outbound_validation(self):
        """Pic 13 & Pic 2: alter3d.whatsapp.contact sync, zero 'Unlinked Contact'/'UC', private media & outbound validation."""
        owner_env = self._as_user(self.owner1_a, self.company_a)
        sales_env = self._as_user(self.sales_a, self.company_a)
        op_env = self._as_user(self.operator_a, self.company_a)

        live_sess = owner_env['alter3d.whatsapp.session'].create({
            'name': 'Pic 13 Contact & Media Session',
            'company_id': self.company_a.id,
            'instance_name': 'alter_line_2_pic13_probe',
            'transport_mode': 'live',
            'live_authorized': True,
            'api_key_secret': 'EVO_PIC13_KEY_777',
            'webhook_hmac_secret': self.webhook_secret,
            'session_state': 'connected',
            'is_default': False,
        })

        # 1. Pre-seed legacy unhealed messages (@lid and phone without pushName, plus legacy '[Inbound Media/Event]')
        legacy_lid_msg = self.env['alter3d.whatsapp.message']._create_inbound_message_internal({
            'company_id': self.company_a.id,
            'session_id': live_sess.id,
            'direction': 'inbound',
            'template_family': 'inbound_reply',
            'recipient_phone': 'lid:99112233445566',
            'sender_display_name': False,
            'rendered_body': '[Inbound Media/Event]',
            'attachment_kind': 'image',
            'state': 'received',
            'is_synthetic': False,
            'idempotency_key': 'PIC13-LEGACY-LID-1',
        })
        unmapped_lid_msg = self.env['alter3d.whatsapp.message']._create_inbound_message_internal({
            'company_id': self.company_a.id,
            'session_id': live_sess.id,
            'direction': 'inbound',
            'template_family': 'inbound_reply',
            'recipient_phone': 'lid:44556677889912',
            'sender_display_name': False,
            'rendered_body': 'Salam sans nom',
            'state': 'received',
            'is_synthetic': False,
            'idempotency_key': 'PIC13-UNMAPPED-LID-2',
        })
        phone_only_msg = self.env['alter3d.whatsapp.message']._create_inbound_message_internal({
            'company_id': self.company_a.id,
            'session_id': live_sess.id,
            'direction': 'inbound',
            'template_family': 'inbound_reply',
            'recipient_phone': '0770043133',
            'sender_display_name': False,
            'rendered_body': 'Prix impression 3D svp',
            'state': 'received',
            'is_synthetic': False,
            'idempotency_key': 'PIC13-PHONE-ONLY-3',
        })

        # 2. Upsert contacts from /chat/findContacts + /chat/findChats & heal existing company messages
        contacts_payload = [
            {
                'remoteJid': '99112233445566@lid',
                'remoteJidAlt': '213668241122@s.whatsapp.net',
                'pushName': 'Mourad Design Alger',
                'profilePicUrl': 'https://pps.whatsapp.net/v/t61.24694-24/avatar_mourad.jpg',
            },
        ]
        chats_payload = [
            {
                'remoteJid': '213559112233@s.whatsapp.net',
                'name': 'Nadia Médéa',
                'profilePicUrl': 'https://pps.whatsapp.net/v/t61.24694-24/avatar_nadia.jpg',
            },
        ]
        cmap = live_sess._upsert_evolution_contacts_and_heal_messages(
            contacts_resp=contacts_payload,
            chats_resp=chats_payload,
        )
        self.assertEqual(cmap['99112233445566@lid']['phone'], '0668241122')
        self.assertEqual(cmap['99112233445566@lid']['push_name'], 'Mourad Design Alger')

        legacy_lid_msg.invalidate_recordset(['recipient_phone', 'sender_display_name', 'rendered_body'])
        self.assertEqual(legacy_lid_msg.recipient_phone, '0668241122')
        self.assertEqual(legacy_lid_msg.sender_display_name, 'Mourad Design Alger')
        self.assertEqual(legacy_lid_msg.rendered_body, 'Photo')

        # Two-company isolation on alter3d.whatsapp.contact (RC-3)
        ct_a = self.env['alter3d.whatsapp.contact'].sudo().search([
            ('company_id', '=', self.company_a.id),
            ('remote_jid', '=', '99112233445566@lid'),
        ], limit=1)
        self.assertTrue(ct_a)
        ct_b = self.env['alter3d.whatsapp.contact'].sudo().create({
            'company_id': self.company_b.id,
            'session_id': self.session_b.id,
            'remote_jid': '213771009988@s.whatsapp.net',
            'normalized_phone': '0771009988',
            'push_name': 'Candle Contact B',
        })
        assert_two_company_isolation(
            self,
            'alter3d.whatsapp.contact',
            ct_a,
            ct_b,
            {'only_a': self.owner1_a, 'only_b': self.owner_b, 'dual': self.owner_dual},
            self.company_a,
            self.company_b,
        )

        # Operator cannot create/read WhatsApp contacts
        with self.assertRaises(AccessError):
            op_env['alter3d.whatsapp.contact'].search([])

        # 3. Inbound media storage (private public=False, data URI + raw base64, zero live HTTP under test_enable)
        png_1x1 = (
            b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'
            b'\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01'
            b'\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82'
        )
        data_uri_png = 'data:image/png;base64,' + base64.b64encode(png_1x1).decode('ascii')
        img_webhook = json.dumps({
            'event': 'messages.upsert',
            'data': {
                'key': {'id': 'PIC13-IMG-IN-01', 'fromMe': False, 'remoteJid': '213559112233@s.whatsapp.net'},
                'media_base64': data_uri_png,
                'message': {
                    'imageMessage': {
                        'mimetype': 'image/png',
                        'fileName': 'piece_client.png',
                        'caption': 'Voici la pièce cassée',
                    },
                },
            },
        }).encode('utf-8')
        ing_img = live_sess.process_inbound_webhook(img_webhook, signature_header=self._sign_hmac(img_webhook))
        img_msg = self.env['alter3d.whatsapp.message'].sudo().browse(ing_img['message_id'])
        self.assertEqual(img_msg.attachment_kind, 'image')
        self.assertEqual(img_msg.rendered_body, 'Voici la pièce cassée')
        self.assertEqual(img_msg.sender_display_name, 'Nadia Médéa')
        self.assertTrue(img_msg.document_attachment_id)
        self.assertFalse(img_msg.document_attachment_id.public)
        self.assertFalse(img_msg.document_attachment_id.access_token)
        self.assertEqual(img_msg.document_attachment_id.company_id.id, self.company_a.id)
        self.assertEqual(img_msg.media_mimetype, 'image/png')

        # Inbound media WITHOUT inline base64 on live session under test_enable=True makes ZERO HTTP calls & stores clean label
        doc_no_b64 = json.dumps({
            'event': 'messages.upsert',
            'data': {
                'key': {'id': 'PIC13-DOC-NOB64-02', 'fromMe': False, 'remoteJid': '213559112233@s.whatsapp.net'},
                'message': {
                    'documentWithCaptionMessage': {
                        'message': {
                            'documentMessage': {
                                'mimetype': 'application/pdf',
                                'fileName': 'plan_moule.pdf',
                            },
                        },
                    },
                },
            },
        }).encode('utf-8')
        ing_doc = live_sess.process_inbound_webhook(doc_no_b64, signature_header=self._sign_hmac(doc_no_b64))
        doc_msg = self.env['alter3d.whatsapp.message'].sudo().browse(ing_doc['message_id'])
        self.assertEqual(doc_msg.attachment_kind, 'document')
        self.assertEqual(doc_msg.rendered_body, 'Document')
        self.assertEqual(doc_msg.media_filename, 'plan_moule.pdf')
        self.assertFalse(doc_msg.document_attachment_id)

        # Disguised HTML/SVG payload in inbound media_base64 is rejected cleanly (no unsafe attachment stored)
        xss_webhook = json.dumps({
            'event': 'messages.upsert',
            'data': {
                'key': {'id': 'PIC13-XSS-BLOCK-03', 'fromMe': False, 'remoteJid': '213559112233@s.whatsapp.net'},
                'media_base64': base64.b64encode(b'<svg onload="alert(1)"></svg>').decode('ascii'),
                'message': {'imageMessage': {'mimetype': 'image/png', 'fileName': 'trap.png'}},
            },
        }).encode('utf-8')
        ing_xss = live_sess.process_inbound_webhook(xss_webhook, signature_header=self._sign_hmac(xss_webhook))
        xss_msg = self.env['alter3d.whatsapp.message'].sudo().browse(ing_xss['message_id'])
        self.assertFalse(xss_msg.document_attachment_id)

        # 4. Parameters RPC returns Google Drive encrypted storage summary
        params_state = owner_env['alter3d.whatsapp.session'].with_company(self.company_a.id).rpc_get_wa_parameters_state()
        self.assertIn('gdrive_storage', params_state)
        self.assertEqual(params_state['gdrive_storage']['encryption_cipher'], 'AES-256-GCM')
        self.assertGreaterEqual(params_state['gdrive_storage']['wa_media_count'], 1)
        self.assertGreaterEqual(params_state['gdrive_storage']['synced_contacts_count'], 2)

        # 5. Dashboard inbox name fallbacks (ZERO 'Unlinked Contact' / 'Contact non lié' / 'UC'), outbound media & Bambu hooks
        if 'alter3d.user.dashboard' in self.env:
            wa_web = sales_env['alter3d.user.dashboard'].with_company(self.company_a.id).rpc_get_whatsapp_web_state(False)
            raw_dump = json.dumps(wa_web, ensure_ascii=False)
            self.assertNotIn('Unlinked Contact', raw_dump)
            self.assertNotIn('Contact non lié', raw_dump)
            self.assertNotIn('[Inbound Media/Event]', raw_dump)
            self.assertNotIn('[Média / Événement entrant]', raw_dump)

            threads_by_person = {th['person']: th for th in wa_web['whatsapp_data']['threads']}
            self.assertIn('Mourad Design Alger', threads_by_person)
            self.assertIn('07 70 04 31 33', threads_by_person)
            self.assertEqual(threads_by_person['07 70 04 31 33']['initials'], '')
            self.assertTrue(threads_by_person['07 70 04 31 33']['is_silhouette'])
            self.assertIn('Nouveau client WhatsApp (Fiche en attente)', threads_by_person)
            self.assertEqual(threads_by_person['Nouveau client WhatsApp (Fiche en attente)']['initials'], '')
            self.assertNotIn('WhatsApp #', raw_dump)
            for th in wa_web['whatsapp_data']['threads']:
                self.assertNotEqual(th.get('initials'), 'UC')

            # Outbound media send validation on simulation session (consent, MIME allowlist, 16 MB cap, RC-5 DB invariance)
            media_cust = owner_env['res.partner'].with_company(self.company_a.id).create({
                'name': 'Client Media Outbound',
                'company_id': self.company_a.id,
                'alter3d_partner_role': 'customer',
                'customer_rank': 1,
                'phone': '0556112244',
            })
            # Unconsented customer -> refused with ir.attachment & alter3d.whatsapp.message unchanged (RC-5)
            assert_state_unchanged(
                self,
                self.env,
                ['ir.attachment', 'alter3d.whatsapp.message'],
                lambda: sales_env['alter3d.user.dashboard'].with_company(self.company_a.id).rpc_send_whatsapp_media(
                    str(media_cust.id),
                    'devis.pdf',
                    'application/pdf',
                    base64.b64encode(b'%PDF-1.4 synthetic test').decode('ascii'),
                    'Votre devis',
                    'order_ready',
                    self.session_a.id,
                ),
            )

            media_cust.action_wa_grant_order_updates()

            # Unsafe MIME (.exe / text/html) & Operator role refused with DB unchanged (RC-5)
            for bad_fname, bad_mime, bad_bytes in (
                ('payload.exe', 'application/octet-stream', b'MZ\x90\x00'),
                ('xss.html', 'text/html', b'<html><script>alert(1)</script></html>'),
            ):
                assert_state_unchanged(
                    self,
                    self.env,
                    ['ir.attachment', 'alter3d.whatsapp.message'],
                    lambda fn=bad_fname, bm=bad_mime, bb=bad_bytes: sales_env['alter3d.user.dashboard'].with_company(
                        self.company_a.id
                    ).rpc_send_whatsapp_media(
                        str(media_cust.id),
                        fn,
                        bm,
                        base64.b64encode(bb).decode('ascii'),
                        'Blocked',
                        'order_ready',
                        self.session_a.id,
                    ),
                )

            with self.assertRaises(AccessError):
                op_env['alter3d.user.dashboard'].with_company(self.company_a.id).rpc_send_whatsapp_media(
                    str(media_cust.id),
                    'ok.png',
                    'image/png',
                    data_uri_png,
                    'Test',
                    'order_ready',
                    self.session_a.id,
                )

            # Valid PDF & .3MF outbound media dispatch creates private attachment + sent message
            import io as _io
            import zipfile as _zipfile
            _zbuf = _io.BytesIO()
            with _zipfile.ZipFile(_zbuf, 'w', compression=_zipfile.ZIP_DEFLATED) as _zf:
                _zf.writestr('3D/3dmodel.model', '<?xml version="1.0"?><model/>')
            sent_res = sales_env['alter3d.user.dashboard'].with_company(self.company_a.id).rpc_send_whatsapp_media(
                str(media_cust.id),
                'boitier_v2.3mf',
                'application/octet-stream',
                base64.b64encode(_zbuf.getvalue()).decode('ascii'),
                'Modèle 3MF validé',
                'order_ready',
                self.session_a.id,
            )
            mres = sent_res['whatsapp_media_result']
            self.assertEqual(mres['state'], 'sent')
            self.assertEqual(mres['attachment_kind'], 'document')
            out_msg = self.env['alter3d.whatsapp.message'].sudo().browse(mres['message_id'])
            self.assertFalse(out_msg.document_attachment_id.public)
            self.assertEqual(out_msg.document_attachment_id.company_id.id, self.company_a.id)

            # Bambu watchtower & print queue thumbnail hook safe getattr verification
            dash_a = sales_env['alter3d.user.dashboard'].with_company(self.company_a.id).action_get_or_bootstrap_my_dashboard()
            wt_payload = dash_a._build_printers_watchtower_payload(self.company_a.id)
            self.assertIn('units', wt_payload)
            for unit in wt_payload['units']:
                self.assertIn('active_job_thumbnail_url', unit)
            pq_rows = dash_a._build_print_queue_payload(self.company_a.id)
            for row in pq_rows:
                self.assertIn('piece_thumbnail_url', row)

    def test_11_security_idor_ssrf_magic_bytes_and_r21_consent_regressions(self):
        """Audit regressions: avatar/message ir.attachment IDOR, SSRF DNS/redirect, magic bytes, 3MF XSS, R-21 consent & session_id."""
        from odoo.addons.alter3d_whatsapp.models.whatsapp_contact import (
            _NoRedirectHandler,
            _assert_avatar_host_global_ips,
            download_safe_wa_avatar_bytes,
            validate_wa_avatar_url,
        )
        from odoo.addons.alter3d_whatsapp.models.whatsapp_session import sanitize_whatsapp_text
        from odoo.addons.alter3d_whatsapp.models.whatsapp_template_message import validate_wa_media_payload

        owner_env = self._as_user(self.owner1_a, self.company_a)
        sales_env = self._as_user(self.sales_a, self.company_a)

        # (a) Non-su create/write setting avatar_attachment_id raises AccessError
        owner_alert_rec = self.env['alter3d.owner.alert'].sudo().create({
            'company_id': self.company_a.id,
            'alert_type': 'po_high_value',
            'idempotency_key': f'IDOR-PROBE-ALERT-{self.company_a.id}-1',
            'res_model': 'res.company',
            'res_id': self.company_a.id,
            'record_ref': 'IDOR-ALERT-1',
            'summary': 'Owner secret attachment probe',
        })
        private_att = self.env['ir.attachment'].sudo().create({
            'name': 'owner_secret_doc.jpg',
            'type': 'binary',
            'datas': base64.b64encode(b'\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9'),
            'mimetype': 'image/jpeg',
            'res_model': 'alter3d.owner.alert',
            'res_id': owner_alert_rec.id,
            'company_id': self.company_a.id,
            'public': False,
        })
        for actor_env in (sales_env, owner_env):
            with self.assertRaises(AccessError):
                actor_env['alter3d.whatsapp.contact'].create({
                    'company_id': self.company_a.id,
                    'remote_jid': '213550001122@s.whatsapp.net',
                    'avatar_attachment_id': private_att.id,
                })
        ct_ok = sales_env['alter3d.whatsapp.contact'].create({
            'company_id': self.company_a.id,
            'remote_jid': '213550001123@s.whatsapp.net',
            'normalized_phone': '0550001123',
            'push_name': 'Normal Contact',
        })
        for actor_env in (sales_env, owner_env):
            with self.assertRaises(AccessError):
                actor_env['alter3d.whatsapp.contact'].browse(ct_ok.id).write({
                    'avatar_attachment_id': private_att.id,
                })

        # (b) Message attachment IDOR on Finance/Owner/unrelated ir.attachment raises AccessError (DB unchanged)
        cust = owner_env['res.partner'].with_company(self.company_a.id).create({
            'name': 'IDOR Probe Client',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0554400112',
        })
        cust.action_wa_grant_order_updates()

        partner_att = self.env['ir.attachment'].sudo().create({
            'name': 'unrelated_partner_pdf.pdf',
            'type': 'binary',
            'datas': base64.b64encode(b'%PDF-1.4 unrelated'),
            'mimetype': 'application/pdf',
            'res_model': 'res.partner',
            'res_id': cust.id,
            'company_id': self.company_a.id,
            'public': False,
        })
        for bad_att in (private_att, partner_att):
            exc_idor = assert_state_unchanged(
                self,
                self.env,
                ['alter3d.whatsapp.message'],
                lambda a=bad_att: sales_env['alter3d.whatsapp.message'].create({
                    'company_id': self.company_a.id,
                    'session_id': self.session_a.id,
                    'partner_id': cust.id,
                    'template_family': 'order_ready',
                    'recipient_phone': '0554400112',
                    'rendered_body': 'IDOR test',
                    'attachment_kind': 'document' if a == partner_att else 'image',
                    'document_attachment_id': a.id,
                    'idempotency_key': f'IDOR-TEST-{a.id}',
                }),
            )
            self.assertIsInstance(exc_idor, AccessError)

        # Even pdf_a4/pdf_a6 enforces %PDF- magic bytes on linked sale.order attachments
        so_probe = sales_env['sale.order'].with_company(self.company_a.id).create({
            'partner_id': cust.id,
            'company_id': self.company_a.id,
        })
        bad_so_pdf = self.env['ir.attachment'].sudo().create({
            'name': 'fake_devis.pdf',
            'type': 'binary',
            'datas': base64.b64encode(b'<html><script>alert(1)</script></html>'),
            'mimetype': 'application/pdf',
            'res_model': 'sale.order',
            'res_id': so_probe.id,
            'company_id': self.company_a.id,
            'public': False,
        })
        exc_bad_pdf = assert_state_unchanged(
            self,
            self.env,
            ['alter3d.whatsapp.message'],
            lambda: sales_env['alter3d.whatsapp.message'].create({
                'company_id': self.company_a.id,
                'session_id': self.session_a.id,
                'partner_id': cust.id,
                'sale_order_id': so_probe.id,
                'template_family': 'devis_sent',
                'recipient_phone': '0554400112',
                'rendered_body': 'Fake PDF test',
                'attachment_kind': 'pdf_a4',
                'document_attachment_id': bad_so_pdf.id,
                'idempotency_key': 'BAD-PDF-MAGIC-TEST',
            }),
        )
        self.assertIsInstance(exc_bad_pdf, ValidationError)

        # (c) SSRF: non-https, non-allowlisted host, bad port, userinfo, non-global DNS, and redirects rejected
        bad_urls = (
            'http://pps.whatsapp.net/v/avatar.jpg',
            'https://evil.whatsapp.net/v/avatar.jpg',
            'https://sub.pps.whatsapp.net/v/avatar.jpg',
            'https://pps.whatsapp.net:8443/v/avatar.jpg',
            'https://user:pass@pps.whatsapp.net/v/avatar.jpg',
            'https://127.0.0.1/secret',
            'https://169.254.169.254/latest/meta-data/',
        )
        for bad_url in bad_urls:
            with self.assertRaises(ValidationError):
                validate_wa_avatar_url(bad_url)
            with self.assertRaises(ValidationError):
                sales_env['alter3d.whatsapp.contact'].browse(ct_ok.id).write({'profile_pic_url': bad_url})

        for bad_ip in ('127.0.0.1', '169.254.169.254', '10.0.0.5', '172.17.0.1', '192.168.1.20', '224.0.0.1', '::1'):
            with patch('socket.getaddrinfo', return_value=[(2, 1, 6, '', (bad_ip, 443))]):
                with self.assertRaises(ValidationError):
                    _assert_avatar_host_global_ips('pps.whatsapp.net')

        # Redirect handler refuses 301/302/307/308 without following
        redir_handler = _NoRedirectHandler()
        req = urllib.request.Request('https://pps.whatsapp.net/v/avatar.jpg')
        for code in (301, 302, 307, 308):
            with self.assertRaises(urllib.error.HTTPError):
                redir_handler.redirect_request(req, io.BytesIO(b''), code, 'Found', {}, 'http://127.0.0.1:8080/secret')

        class _RedirectingOpener:
            def open(self, req_obj, timeout=5):
                raise urllib.error.HTTPError(req_obj.full_url, 302, 'HTTP redirect refused (302)', {}, None)

        with patch('socket.getaddrinfo', return_value=[(2, 1, 6, '', ('157.240.22.53', 443))]):
            with self.assertRaises(urllib.error.HTTPError):
                download_safe_wa_avatar_bytes(
                    'https://pps.whatsapp.net/v/avatar.jpg',
                    opener=_RedirectingOpener(),
                    check_test_enable=False,
                )

        # Contact sync avatar cache helper must do ZERO calls under test_enable
        ct_ok.write({'profile_pic_url': 'https://pps.whatsapp.net/v/avatar.jpg'})
        self.assertEqual(ct_ok._fetch_and_cache_avatar_internal(), 0)

        # (d) Positive magic-byte validation & removal of .3mf denylist exemption
        bad_payloads = (
            ('fake.png', 'image/png', b'MZ\x90\x00FAKE_EXE'),
            ('fake.jpg', 'image/jpeg', b'\x89PNG\r\n\x1a\n\x00\x00'),
            ('fake.pdf', 'application/pdf', b'NotAPDF_Bytes'),
            ('evil.3mf', 'application/octet-stream', b'<svg onload="alert(1)"></svg>'),
            ('bom_evil.3mf', 'application/octet-stream', b'\xef\xbb\xbf<!-- c --><script>alert(1)</script>'),
            ('bom_html.png', 'image/png', b'\xef\xbb\xbf<!DOCTYPE html><html></html>'),
            ('evil.stl', 'application/octet-stream', b'solid evil\n<script>alert(1)</script>\nendsolid evil'),
            ('bad_bin.stl', 'application/octet-stream', b'\x00' * 85),
            ('evil.svg', 'image/svg+xml', b'<svg xmlns="http://www.w3.org/2000/svg"></svg>'),
        )
        for fname, mime, raw_bytes in bad_payloads:
            with self.assertRaises(ValidationError):
                validate_wa_media_payload(
                    self.env,
                    base64.b64encode(raw_bytes).decode('ascii'),
                    declared_mime=mime,
                    declared_filename=fname,
                )
        # Invalid base64 rejected (validate=True)
        with self.assertRaises(ValidationError):
            validate_wa_media_payload(
                self.env,
                'not!valid@base64===',
                declared_mime='image/png',
                declared_filename='bad.png',
            )
        # Valid ASCII STL & binary STL & MP3 & OGG & MP4 accepted
        valid_bin_stl = (b'ALTER3D STL'.ljust(80, b'\x00')) + (1).to_bytes(4, 'little') + (b'\x00' * 50)
        for v_fname, v_mime, v_bytes in (
            ('ok_ascii.stl', 'application/octet-stream', b'solid box\nendsolid box\n'),
            ('ok_bin.stl', 'application/octet-stream', valid_bin_stl),
            ('ok.mp3', 'audio/mpeg', b'ID3\x04\x00\x00\x00\x00\x00\x00'),
            ('ok.ogg', 'audio/ogg; codecs=opus', b'OggS\x00\x02\x00\x00'),
            ('ok.mp4', 'video/mp4', b'\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00'),
        ):
            res_bytes, _cm, _sf, _ak, _sha = validate_wa_media_payload(
                self.env,
                base64.b64encode(v_bytes).decode('ascii'),
                declared_mime=v_mime,
                declared_filename=v_fname,
            )
            self.assertEqual(res_bytes, v_bytes)

        # RC-4 sentinel redaction helper redacts extra_sentinels in exception text
        redacted = sanitize_whatsapp_text(
            f'Conn failed with key {self.api_key_sentinel} and phone 0552233445',
            extra_sentinels=(self.api_key_sentinel,),
        )
        self.assertNotIn(self.api_key_sentinel, redacted)
        self.assertNotIn('0552233445', redacted)

        # (e) R-21 refused consent is NEVER overwritten to granted on thread link + session_id validation + phone title
        if 'alter3d.user.dashboard' in self.env:
            refused_cust = owner_env['res.partner'].with_company(self.company_a.id).create({
                'name': 'Client Refused Consent R21',
                'company_id': self.company_a.id,
                'alter3d_partner_role': 'customer',
                'customer_rank': 1,
                'phone': '0558112299',
                'alter3d_wa_transactional_consent': 'refused',
            })
            refused_msg = self.env['alter3d.whatsapp.message']._create_inbound_message_internal({
                'company_id': self.company_a.id,
                'session_id': self.session_a.id,
                'direction': 'inbound',
                'template_family': 'inbound_reply',
                'recipient_phone': '0558112299',
                'sender_display_name': 'WhatsApp #8631',
                'rendered_body': 'Bonjour',
                'state': 'received',
                'idempotency_key': 'R21-REFUSED-LINK-PROBE',
            })
            # Display title prefers formatted phone over placeholder WhatsApp #8631 when phone digits exist
            wa_state_before = sales_env['alter3d.user.dashboard'].with_company(self.company_a.id).rpc_get_whatsapp_web_state(False)
            titles = [th['person'] for th in wa_state_before['whatsapp_data']['threads']]
            self.assertIn('05 58 11 22 99', titles)
            self.assertNotIn('WhatsApp #8631', titles)
            linkables_by_id = {lc['id']: lc for lc in wa_state_before['whatsapp_data']['linkable_customers']}
            if refused_cust.id in linkables_by_id:
                self.assertTrue(linkables_by_id[refused_cust.id]['is_refused'])
                self.assertFalse(linkables_by_id[refused_cust.id]['can_auto_grant'])

            # Linking a refused customer MUST NOT overwrite 'refused' -> 'granted'
            sales_env['alter3d.user.dashboard'].with_company(self.company_a.id).rpc_link_whatsapp_thread_to_customer(
                refused_msg.id,
                refused_cust.id,
                True,
            )
            refused_cust.invalidate_recordset(['alter3d_wa_transactional_consent', 'alter3d_wa_link_state'])
            self.assertEqual(refused_cust.alter3d_wa_link_state, 'linked')
            self.assertEqual(refused_cust.alter3d_wa_transactional_consent, 'refused')

            # Invalid non-int session_id raises ValidationError cleanly (never ValueError 500)
            with self.assertRaises(ValidationError):
                sales_env['alter3d.user.dashboard'].with_company(self.company_a.id).rpc_send_whatsapp_media(
                    str(cust.id),
                    'ok.png',
                    'image/png',
                    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
                    'Test',
                    'order_ready',
                    'invalid_session_id',
                )

    def test_12_sec3_m2_l1_l2_p1_stop_suppression_consent_attachment_and_mime_locks(self):
        """SEC3-M2, SEC3-L1, SEC3-L2 & P-1: STOP suppression, phone-matched auto-consent, res_id ownership & MIME lock."""
        owner_env = self._as_user(self.owner1_a, self.company_a)
        sales_env = self._as_user(self.sales_a, self.company_a)
        if 'alter3d.user.dashboard' not in self.env:
            return

        # 1. SEC3-M2(a): Unknown sender sends "STOP" -> persisted in alter3d.whatsapp.suppression;
        #    linking thread with grant_consent=True MUST keep consent refused and refuse outbound sends!
        stop_webhook = json.dumps({
            'event': 'messages.upsert',
            'data': {
                'key': {'id': 'SEC3-M2-STOP-UNK-1', 'fromMe': False, 'remoteJid': '213555889900@s.whatsapp.net'},
                'pushName': 'Unknown OptOut',
                'message': {'conversation': 'STOP'},
            },
        }).encode('utf-8')
        ing_stop = self.session_a.process_inbound_webhook(stop_webhook, signature_header=self._sign_hmac(stop_webhook))
        self.assertTrue(
            self.env['alter3d.whatsapp.suppression'].sudo()._is_suppressed(self.company_a.id, norm_phone='0555889900')
        )
        cust_stop_link = owner_env['res.partner'].with_company(self.company_a.id).create({
            'name': 'SEC3 M2 Stop Client',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0555889900',
        })
        link_stop_res = sales_env['alter3d.user.dashboard'].with_company(self.company_a.id).rpc_link_whatsapp_thread_to_customer(
            ing_stop['message_id'], cust_stop_link.id, True
        )
        self.assertFalse(link_stop_res.get('consent_granted'))
        self.assertTrue(link_stop_res.get('opt_out_detected'))
        cust_stop_link.invalidate_recordset(['alter3d_wa_transactional_consent', 'alter3d_wa_opt_out'])
        self.assertEqual(cust_stop_link.alter3d_wa_transactional_consent, 'refused')
        self.assertTrue(cust_stop_link.alter3d_wa_opt_out)
        with self.assertRaises(ValidationError):
            sales_env['alter3d.whatsapp.message'].dispatch_transactional_event(
                company=self.company_a,
                template_family='order_ready',
                partner=cust_stop_link,
                context_vars={'customer_name': cust_stop_link.name, 'order_number': 'SO-M2-1', 'product': 'Part'},
                idempotency_key='SEC3-M2-SEND-AFTER-STOP',
            )

        # 2. SEC3-M2(b): Linking a 0555... thread to a partner whose alter3d_wa_phone is 0666... leaves consent unchanged!
        diff_webhook = json.dumps({
            'event': 'messages.upsert',
            'data': {
                'key': {'id': 'SEC3-M2-DIFF-PH-1', 'fromMe': False, 'remoteJid': '213555776655@s.whatsapp.net'},
                'pushName': 'Different Phone',
                'message': {'conversation': 'Salam, prix svp?'},
            },
        }).encode('utf-8')
        ing_diff = self.session_a.process_inbound_webhook(diff_webhook, signature_header=self._sign_hmac(diff_webhook))
        cust_diff = owner_env['res.partner'].with_company(self.company_a.id).create({
            'name': 'SEC3 M2 Diff Number Client',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'alter3d_wa_phone': '0666112233',
        })
        diff_res = sales_env['alter3d.user.dashboard'].with_company(self.company_a.id).rpc_link_whatsapp_thread_to_customer(
            ing_diff['message_id'], cust_diff.id, True
        )
        self.assertFalse(diff_res.get('consent_granted'))
        self.assertTrue(diff_res.get('phone_confirm_required'))
        cust_diff.invalidate_recordset(['alter3d_wa_transactional_consent', 'alter3d_wa_phone'])
        self.assertEqual(cust_diff.alter3d_wa_transactional_consent, 'unknown')
        self.assertEqual(cust_diff.alter3d_wa_phone, '0666112233')

        # 3. SEC3-M2(c): Linking an @lid thread with grant_consent=True NEVER auto-grants consent!
        lid_webhook = json.dumps({
            'event': 'messages.upsert',
            'data': {
                'key': {'id': 'SEC3-M2-LID-1', 'fromMe': False, 'remoteJid': '88991122334455@lid'},
                'pushName': 'LID Client',
                'message': {'conversation': 'Bonjour'},
            },
        }).encode('utf-8')
        ing_lid = self.session_a.process_inbound_webhook(lid_webhook, signature_header=self._sign_hmac(lid_webhook))
        cust_lid = owner_env['res.partner'].with_company(self.company_a.id).create({
            'name': 'SEC3 M2 LID Client',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0770445566',
        })
        lid_res = sales_env['alter3d.user.dashboard'].with_company(self.company_a.id).rpc_link_whatsapp_thread_to_customer(
            ing_lid['message_id'], cust_lid.id, True
        )
        self.assertFalse(lid_res.get('consent_granted'))
        cust_lid.invalidate_recordset(['alter3d_wa_transactional_consent'])
        self.assertEqual(cust_lid.alter3d_wa_transactional_consent, 'unknown')

        # 4. P-1: Customer send to arbitrary unrelated recipient_phone is refused; re-opt-in after STOP requires Owner/Manager + reason
        cust_a = owner_env['res.partner'].with_company(self.company_a.id).create({
            'name': 'SEC3 P1 Customer A',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0551334455',
        })
        cust_b = owner_env['res.partner'].with_company(self.company_a.id).create({
            'name': 'SEC3 P1 Customer B',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0552667788',
        })
        cust_a.action_wa_grant_order_updates()
        cust_b.action_wa_grant_order_updates()
        with self.assertRaises(ValidationError):
            sales_env['alter3d.whatsapp.message'].create({
                'company_id': self.company_a.id,
                'session_id': self.session_a.id,
                'partner_id': cust_a.id,
                'template_family': 'order_ready',
                'recipient_phone': '0779990001',
                'rendered_body': 'Wrong number attempt',
                'idempotency_key': 'SEC3-P1-WRONG-PHONE',
            })
        # Re-opt-in after STOP without reason refused; sales re-opt-in refused; Owner with reason succeeds & audits
        with self.assertRaises(ValidationError):
            owner_env['res.partner'].browse(cust_stop_link.id).action_wa_grant_order_updates()
        with self.assertRaises(AccessError):
            sales_env['res.partner'].browse(cust_stop_link.id).action_wa_grant_order_updates(
                re_opt_in_reason='Customer asked in workshop'
            )
        owner_env['res.partner'].browse(cust_stop_link.id).action_wa_grant_order_updates(
            re_opt_in_reason='Customer requested WhatsApp updates in workshop'
        )
        cust_stop_link.invalidate_recordset(['alter3d_wa_transactional_consent', 'alter3d_wa_opt_out'])
        self.assertEqual(cust_stop_link.alter3d_wa_transactional_consent, 'granted')
        self.assertFalse(cust_stop_link.alter3d_wa_opt_out)
        self.assertFalse(
            self.env['alter3d.whatsapp.suppression'].sudo()._is_suppressed(self.company_a.id, norm_phone='0555889900')
        )

        # 5. SEC3-L1: res_id=0 attachment refused at create(); Customer A's Devis PDF refused on Customer B's message!
        sample_pdf_b64 = base64.b64encode(b'%PDF-1.4\n1 0 obj<<>>endobj\n%%EOF\n')
        att_res0 = self.env['ir.attachment'].sudo().create({
            'name': 'orphan_res0.pdf',
            'type': 'binary',
            'datas': sample_pdf_b64,
            'mimetype': 'application/pdf',
            'res_model': 'sale.order',
            'res_id': 0,
            'company_id': self.company_a.id,
            'public': False,
        })
        with self.assertRaises(AccessError):
            sales_env['alter3d.whatsapp.message'].create({
                'company_id': self.company_a.id,
                'session_id': self.session_a.id,
                'partner_id': cust_a.id,
                'template_family': 'order_ready',
                'recipient_phone': '0551334455',
                'rendered_body': 'Orphan att',
                'attachment_kind': 'document',
                'document_attachment_id': att_res0.id,
                'idempotency_key': 'SEC3-L1-RES0',
            })
        so_a = sales_env['sale.order'].with_company(self.company_a.id).create({
            'partner_id': cust_a.id,
            'company_id': self.company_a.id,
        })
        devis_a_att = self.env['ir.attachment'].sudo().create({
            'name': 'Devis_Cust_A.pdf',
            'type': 'binary',
            'datas': sample_pdf_b64,
            'mimetype': 'application/pdf',
            'res_model': 'sale.order',
            'res_id': so_a.id,
            'company_id': self.company_a.id,
            'public': False,
        })
        with self.assertRaises(AccessError):
            sales_env['alter3d.whatsapp.message'].create({
                'company_id': self.company_a.id,
                'session_id': self.session_a.id,
                'partner_id': cust_b.id,
                'sale_order_id': so_a.id,
                'template_family': 'devis_sent',
                'recipient_phone': '0552667788',
                'rendered_body': 'Cross customer quote leak',
                'attachment_kind': 'pdf_a4',
                'document_attachment_id': devis_a_att.id,
                'idempotency_key': 'SEC3-L1-CROSS-PARTNER-DEVIS',
            })

        # 6. SEC3-L2: Queued message media_filename/media_mimetype are guarded against write() AND normalized at dispatch!
        queued_pdf = sales_env['alter3d.whatsapp.message'].create({
            'company_id': self.company_a.id,
            'session_id': self.session_a.id,
            'partner_id': cust_a.id,
            'sale_order_id': so_a.id,
            'template_family': 'devis_sent',
            'recipient_phone': '0551334455',
            'rendered_body': 'Valid Devis PDF',
            'attachment_kind': 'pdf_a4',
            'document_attachment_id': devis_a_att.id,
            'media_filename': 'devis_valid.pdf',
            'media_mimetype': 'application/pdf',
            'idempotency_key': 'SEC3-L2-QUEUED-PDF',
        })
        with self.assertRaises(AccessError):
            queued_pdf.write({'media_filename': 'x.html'})
        with self.assertRaises(AccessError):
            queued_pdf.write({'media_mimetype': 'text/html'})
        # Even if a low-level row ever carried a mismatched extension, _dispatch_messages normalizes to .pdf / application/pdf
        self.env.cr.execute(
            "UPDATE alter3d_whatsapp_message SET media_filename = 'x.html' WHERE id = %s",
            (queued_pdf.id,),
        )
        queued_pdf.invalidate_recordset(['media_filename', 'media_mimetype'])
        queued_pdf._dispatch_messages()
        queued_pdf.invalidate_recordset(['media_filename', 'media_mimetype', 'state'])
        self.assertEqual(queued_pdf.state, 'sent')
        self.assertEqual(queued_pdf.media_mimetype, 'application/pdf')
        self.assertTrue((queued_pdf.media_filename or '').endswith('.pdf'))

    def test_13_sec4_l1_l2_n5_n7_suppression_lock_lid_relabel_and_refused_guard(self):
        """SEC4-L2 (suppression read-only), N5 (LID preserve/audit/partner conflict), and N7 (refused->unknown block)."""
        owner_env = self._as_user(self.owner1_a, self.company_a)
        mgr_env = self._as_user(self.manager_a, self.company_a)
        sales_env = self._as_user(self.sales_a, self.company_a)

        # 1. SEC4-L2: STOP suppression row cannot be unlinked or edited directly over RPC by Owner or Manager
        sess_sup = self.session_a
        stop_wh = json.dumps({
            'event': 'messages.upsert',
            'data': {
                'key': {'id': 'SEC4-L2-UNMATCHED-STOP', 'fromMe': False, 'remoteJid': '213550000188@s.whatsapp.net'},
                'pushName': 'Unmatched Stop Sender',
                'message': {'conversation': 'STOP'},
            },
        }).encode('utf-8')
        sess_sup.process_inbound_webhook(stop_wh, signature_header=self._sign_hmac(stop_wh))
        sup_row = self.env['alter3d.whatsapp.suppression'].sudo().search([
            ('company_id', '=', self.company_a.id),
            ('normalized_phone', '=', '0550000188'),
        ], limit=1)
        self.assertTrue(sup_row.exists())
        with self.assertRaises(AccessError):
            mgr_env['alter3d.whatsapp.suppression'].browse(sup_row.id).unlink()
        with self.assertRaises(AccessError):
            owner_env['alter3d.whatsapp.suppression'].browse(sup_row.id).unlink()
        with self.assertRaises(AccessError):
            mgr_env['alter3d.whatsapp.suppression'].browse(sup_row.id).write({'normalized_phone': '213550000199'})

        # 2. N7: Manual refused partner (even with opt_out=False) cannot be reset to unknown or opt_out=0 without audited re-opt-in
        p_refused = owner_env['res.partner'].with_company(self.company_a.id).create({
            'name': 'SEC4 N7 Refused Customer',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'alter3d_wa_phone': '0550000188',
            'alter3d_wa_transactional_consent': 'refused',
            'alter3d_wa_opt_out': False,
        })
        with self.assertRaises(ValidationError):
            sales_env['res.partner'].with_company(self.company_a.id).browse(p_refused.id).write({
                'alter3d_wa_transactional_consent': 'unknown',
            })
        with self.assertRaises(ValidationError):
            sales_env['res.partner'].with_company(self.company_a.id).browse(p_refused.id).write({
                'alter3d_wa_opt_out': 0,
            })
        # Audited Owner/Manager re-opt-in still clears suppression cleanly and records audit trail
        mgr_env['res.partner'].with_company(self.company_a.id).browse(p_refused.id).action_wa_grant_order_updates(
            re_opt_in_reason='Customer confirmed opt-in verbally at workshop counter',
        )
        self.assertEqual(p_refused.sudo().alter3d_wa_transactional_consent, 'granted')
        self.assertFalse(self.env['alter3d.whatsapp.suppression'].sudo()._is_suppressed(
            self.company_a.id, norm_phone='213550000188',
        ))

        # 3. SEC4-L1 / N5: Manual @lid -> phone contact relabel preserves original_lid_id, marks lid_relabel_unverified=True,
        # logs original_lid_id in audit, and refuses overwriting a matched customer holding a different LID.
        in_lid = self.env['alter3d.whatsapp.message']._create_inbound_message_internal({
            'company_id': self.company_a.id,
            'session_id': sess_sup.id,
            'direction': 'inbound',
            'template_family': 'inbound_reply',
            'recipient_phone': 'lid:991122334455',
            'sender_display_name': 'Mystery LID',
            'rendered_body': 'Salam 3andi soual',
            'state': 'received',
            'idempotency_key': 'SEC4-L1-LID-IN-01',
        })
        ct_manual = owner_env['alter3d.whatsapp.contact'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'session_id': sess_sup.id,
            'remote_jid': '213550000177@s.whatsapp.net',
            'normalized_phone': '213550000177',
            'push_name': 'Manual Phone Contact',
        })
        self.assertFalse(ct_manual.lid_verified_by_sync)
        owner_env['alter3d.whatsapp.session'].with_company(self.company_a.id).rpc_link_wa_lid_to_phone_contact(
            in_lid.id, ct_manual.id,
        )
        in_lid.invalidate_recordset(['recipient_phone', 'original_lid_id', 'lid_relabel_unverified'])
        self.assertEqual(in_lid.recipient_phone, '0550000177')
        self.assertEqual(in_lid.original_lid_id, '991122334455')
        self.assertTrue(in_lid.lid_relabel_unverified)
        audit_lid = self.env['alter3d.audit.log'].sudo().search([
            ('company_id', '=', self.company_a.id),
            ('event_code', '=', 'WA_LID_LINKED_TO_PHONE_CONTACT'),
        ], order='id desc', limit=1)
        self.assertIn('991122334455', audit_lid.details_json or '')

        # N5: Matched partner holding a different alter3d_wa_lid must be refused cleanly
        owner_env['res.partner'].with_company(self.company_a.id).create({
            'name': 'Existing LID Holder',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'alter3d_wa_phone': '0550000176',
            'alter3d_wa_lid': '111122223333',
        })
        ct_conflict = owner_env['alter3d.whatsapp.contact'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'session_id': sess_sup.id,
            'remote_jid': '213550000176@s.whatsapp.net',
            'normalized_phone': '213550000176',
            'push_name': 'Conflict Contact',
        })
        in_lid2 = self.env['alter3d.whatsapp.message']._create_inbound_message_internal({
            'company_id': self.company_a.id,
            'session_id': sess_sup.id,
            'direction': 'inbound',
            'template_family': 'inbound_reply',
            'recipient_phone': 'lid:444455556666',
            'sender_display_name': 'Different LID',
            'rendered_body': 'Salam',
            'state': 'received',
            'idempotency_key': 'SEC4-N5-LID-CONFLICT-01',
        })
        with self.assertRaises(ValidationError):
            owner_env['alter3d.whatsapp.session'].with_company(self.company_a.id).rpc_link_wa_lid_to_phone_contact(
                in_lid2.id, ct_conflict.id,
            )

        # RC6-F2: Non-su write to normalized_phone/lid_id on a sync-verified contact must clear lid_verified_by_sync
        ct_synced = self.env['alter3d.whatsapp.contact'].sudo().create({
            'company_id': self.company_a.id,
            'session_id': sess_sup.id,
            'remote_jid': '213550000175@s.whatsapp.net',
            'normalized_phone': '0550000175',
            'lid_id': '555566667777',
            'lid_verified_by_sync': True,
            'push_name': 'Synced Contact',
        })
        self.assertTrue(ct_synced.lid_verified_by_sync)
        owner_env['alter3d.whatsapp.contact'].with_company(self.company_a.id).browse(ct_synced.id).write({
            'normalized_phone': '0550000174',
        })
        ct_synced.invalidate_recordset(['lid_verified_by_sync', 'normalized_phone'])
        self.assertFalse(ct_synced.lid_verified_by_sync)
        in_lid3 = self.env['alter3d.whatsapp.message']._create_inbound_message_internal({
            'company_id': self.company_a.id,
            'session_id': sess_sup.id,
            'direction': 'inbound',
            'template_family': 'inbound_reply',
            'recipient_phone': 'lid:555566667777',
            'sender_display_name': 'Tampered Sync LID',
            'rendered_body': 'Bonjour',
            'state': 'received',
            'idempotency_key': 'RC6-F2-TAMPER-LID-01',
        })
        owner_env['alter3d.whatsapp.session'].with_company(self.company_a.id).rpc_link_wa_lid_to_phone_contact(
            in_lid3.id, ct_synced.id,
        )
        in_lid3.invalidate_recordset(['lid_relabel_unverified'])
        self.assertTrue(in_lid3.lid_relabel_unverified)

        # 4. SEC4-L4: Synthetic seed guard refuses staging/prod DBs, missing owner1.synthetic, and any DB with a live WA session
        with self.assertRaises(RuntimeError):
            self.env['res.company']._assert_synthetic_db_safe('alter3d_staging')
        with self.assertRaises(RuntimeError):
            self.env['res.company']._assert_synthetic_db_safe('alter3d_prod')
        if not self.env['res.users'].sudo().search([('login', '=', 'owner1.synthetic')], limit=1):
            self.env['res.users'].sudo().with_context(no_reset_password=True).create({
                'name': 'Synthetic Owner Probe',
                'login': 'owner1.synthetic',
                'email': 'owner1.probe@synthetic.local',
                'company_id': self.company_a.id,
                'company_ids': [Command.set([self.company_a.id])],
            })
        self.env['alter3d.whatsapp.session'].sudo().create({
            'name': 'SEC4 L4 Live Guard Session',
            'company_id': self.company_a.id,
            'instance_name': 'alter3d_sec4_l4_live',
            'transport_mode': 'live',
            'live_authorized': True,
            'api_key_secret': 'SYNTH_L4_LIVE_KEY_01',
        })
        with self.assertRaisesRegex(RuntimeError, r'live-authorized'):
            self.env['res.company']._assert_synthetic_db_safe('alter3d_dev')

    def test_14_concurrent_sync_savepoint_no_noop_writes_and_webhook_base64(self):
        """RC7: Verify Evolution webhook registration sets base64=True + contact/chat events, contacts.upsert webhook
        syncs contacts, repeat contact sync skips no-op writes, savepoints isolate sync errors without aborting
        caller cursor, and media key candidates prioritize original_lid_id@lid on relabelled messages."""
        import odoo
        from unittest.mock import patch

        sess = self.env['alter3d.whatsapp.session'].sudo().create({
            'name': 'RC7 Sync Hardening Session',
            'company_id': self.company_a.id,
            'instance_name': 'alter3d_rc7_sync_probe',
            'transport_mode': 'live',
            'live_authorized': True,
            'api_key_secret': 'RC7_EVO_KEY_01',
            'webhook_hmac_secret': 'RC7_WH_SECRET_01',
            'is_default': False,
        })

        # 1. Repeat _upsert_evolution_contacts_and_heal_messages on unchanged contact triggers ZERO contact write() calls
        sample_contacts = [{
            'remoteJid': '213550000181@s.whatsapp.net',
            'pushName': 'RC7 Stable Contact',
        }]
        sess._upsert_evolution_contacts_and_heal_messages(contacts_resp=sample_contacts)
        ContactModel = type(self.env['alter3d.whatsapp.contact'])
        with patch.object(ContactModel, 'write', wraps=ContactModel.write) as spy_write:
            sess._upsert_evolution_contacts_and_heal_messages(contacts_resp=sample_contacts)
        self.assertEqual(spy_write.call_count, 0, 'Unchanged WhatsApp contacts must not trigger redundant SQL UPDATEs')

        # 2. contacts.upsert webhook updates contact cache cleanly
        wh_body = json.dumps({
            'event': 'contacts.upsert',
            'data': [{
                'remoteJid': '213550000182@s.whatsapp.net',
                'pushName': 'Webhook Contact RC7',
            }],
        }).encode('utf-8')
        wh_res = sess.process_inbound_webhook(
            raw_body_bytes=wh_body,
            shared_secret_header='RC7_WH_SECRET_01',
        )
        self.assertEqual(wh_res.get('event'), 'contacts.upsert')
        self.assertTrue(wh_res.get('synced'))
        created_ct = self.env['alter3d.whatsapp.contact'].sudo().search([
            ('company_id', '=', self.company_a.id),
            ('remote_jid', '=', '213550000182@s.whatsapp.net'),
        ], limit=1)
        self.assertEqual(created_ct.push_name, 'Webhook Contact RC7')

        # 3. _sync_evolution_live_internal sends base64=True + CONTACTS_UPSERT on /webhook/set
        captured_calls = []

        def _fake_evo_http(self_sess, method, path, payload=None, api_key='', extra_sentinels=(), timeout=12):
            captured_calls.append((method, path, payload))
            if path == '/instance/fetchInstances':
                return [{'name': self_sess.instance_name, 'connectionStatus': 'open', 'ownerJid': '213550000199@s.whatsapp.net'}]
            if path.startswith('/webhook/find/'):
                return {'enabled': True, 'url': f'http://odoo-dev:8069/alter3d/whatsapp/webhook/{self_sess.id}', 'webhookBase64': False, 'events': ['MESSAGES_UPSERT']}
            return {}

        real_cfg_get = odoo.tools.config.get

        def _fake_cfg_get(key, default=None):
            if key == 'test_enable':
                return False
            return real_cfg_get(key, default)

        with patch.object(odoo.tools.config, 'get', side_effect=_fake_cfg_get), patch.object(
            type(sess), '_evolution_http_json', new=_fake_evo_http
        ):
            sess._sync_evolution_live_internal()

        wh_sets = [p for m, path, p in captured_calls if m == 'POST' and path.startswith('/webhook/set/')]
        self.assertTrue(wh_sets, 'Expected /webhook/set call when webhookBase64 was False')
        wh_cfg = wh_sets[0].get('webhook') or {}
        self.assertTrue(wh_cfg.get('base64'))
        self.assertTrue(wh_cfg.get('webhookBase64'))
        self.assertFalse(wh_cfg.get('byEvents'))
        self.assertIn('CONTACTS_UPSERT', wh_cfg.get('events') or [])
        self.assertIn('CHATS_UPSERT', wh_cfg.get('events') or [])

        # 4. Simulated SQL error inside _sync_live_from_evolution is isolated by savepoint (caller cursor remains healthy)
        from odoo.tools import mute_logger

        def _boom_sync(self_sess):
            self_sess.env.cr.execute('SELECT * FROM nonexistent_table_rc7_savepoint_probe')

        self.env.registry._alter3d_wa_sync_ts = {}
        with mute_logger('odoo.sql_db'), patch.object(odoo.tools.config, 'get', side_effect=_fake_cfg_get), patch.object(
            type(sess), '_sync_evolution_live_internal', new=_boom_sync
        ):
            sync_out = self.env['alter3d.whatsapp.session'].sudo()._sync_live_from_evolution(self.company_a.id, throttle_sec=0)
        self.assertTrue(sync_out.get('skipped'))
        # Cursor MUST remain healthy (zero InFailedSqlTransaction!)
        self.assertGreaterEqual(self.env['alter3d.whatsapp.session'].sudo().search_count([('id', '=', sess.id)]), 1)

        # 5. Relabelled @lid message prioritizes original_lid_id@lid in media download key candidates
        relabelled = self.env['alter3d.whatsapp.message']._create_inbound_message_internal({
            'company_id': self.company_a.id,
            'session_id': sess.id,
            'direction': 'inbound',
            'template_family': 'inbound_reply',
            'recipient_phone': '0550000183',
            'original_lid_id': '887766554433',
            'provider_message_id': 'RC7-MEDIA-KEY-01',
            'attachment_kind': 'image',
            'rendered_body': 'Photo',
            'state': 'received',
            'idempotency_key': 'RC7-MEDIA-CAND-01',
        })
        cands = sess._build_evolution_media_key_candidates(relabelled)
        self.assertEqual(len(cands), 2)
        self.assertEqual(cands[0]['remoteJid'], '887766554433@lid')
        self.assertEqual(cands[1]['remoteJid'], '213550000183@s.whatsapp.net')

    def test_15_sec5_l1_lid_sync_source_and_m1_synthetic_live_firewall(self):
        """SEC5-L1 & SEC5-M1: Manual LID is never promoted to sync-verified by empty/@lid-only sync;
        Evolution LID overrides manual LID; live sessions refuse synthetic/05500001xx recipients; capture guard refuses live DB."""
        owner_env = self._as_user(self.owner1_a, self.company_a)
        sess = owner_env['alter3d.whatsapp.session'].with_company(self.company_a.id).create({
            'name': 'SEC5 L1 Sync Probe Session',
            'company_id': self.company_a.id,
            'instance_name': 'alter3d_sec5_l1_probe',
            'transport_mode': 'simulation',
        })
        in_lid = self.env['alter3d.whatsapp.message']._create_inbound_message_internal({
            'company_id': self.company_a.id,
            'session_id': sess.id,
            'direction': 'inbound',
            'template_family': 'inbound_reply',
            'recipient_phone': 'lid:998877661122',
            'sender_display_name': 'WhatsApp #1122',
            'rendered_body': 'Salam khoya',
            'state': 'received',
            'is_synthetic': True,
            'idempotency_key': 'SEC5-L1-IN-01',
        })
        contact = self.env['alter3d.whatsapp.contact'].sudo().create({
            'company_id': self.company_a.id,
            'session_id': sess.id,
            'remote_jid': '213550000188@s.whatsapp.net',
            'normalized_phone': '0550000188',
            'push_name': 'SEC5 Contact Target',
            'is_synthetic': True,
        })

        # 1. Manual relabel via rpc_link_wa_lid_to_phone_contact leaves lid_verified_by_sync=False
        owner_env['alter3d.whatsapp.session'].rpc_link_wa_lid_to_phone_contact(in_lid.id, contact.id)
        contact.invalidate_recordset(['lid_id', 'lid_verified_by_sync'])
        self.assertEqual(contact.lid_id, '998877661122')
        self.assertFalse(contact.lid_verified_by_sync)

        # 2. Empty live sync AND @lid-only sync MUST NOT promote manual LID to lid_verified_by_sync=True!
        sess.sudo()._upsert_evolution_contacts_and_heal_messages({}, {}, [])
        contact.invalidate_recordset(['lid_id', 'lid_verified_by_sync'])
        self.assertEqual(contact.lid_id, '998877661122')
        self.assertFalse(contact.lid_verified_by_sync)

        sess.sudo()._upsert_evolution_contacts_and_heal_messages(
            chats_resp=[{'remoteJid': '998877661122@lid', 'pushName': 'Unverified Only LID'}],
        )
        contact.invalidate_recordset(['lid_id', 'lid_verified_by_sync'])
        self.assertFalse(contact.lid_verified_by_sync)

        # 3. Authoritative Evolution payload pairing phone JID + new LID overrides manual LID & sets verified=True
        sess.sudo()._upsert_evolution_contacts_and_heal_messages(
            contacts_resp=[{
                'remoteJid': '213550000188@s.whatsapp.net',
                'lid': '555000111222@lid',
                'pushName': 'SEC5 Contact Target',
            }],
        )
        contact.invalidate_recordset(['lid_id', 'lid_verified_by_sync'])
        self.assertEqual(contact.lid_id, '555000111222')
        self.assertTrue(contact.lid_verified_by_sync)

        # 4. SEC5-M1 / SEC4-L4: Live session refuses outbound dispatch to synthetic 05500001xx or [SIM-2026] partner
        live_sess = owner_env['alter3d.whatsapp.session'].with_company(self.company_a.id).create({
            'name': 'SEC5 Live Firewall Session',
            'company_id': self.company_a.id,
            'instance_name': 'alter3d_sec5_live_fw',
            'transport_mode': 'live',
            'live_authorized': True,
            'api_key_secret': 'EVO_SEC5_FW_KEY',
            'session_state': 'connected',
            'is_default': False,
        })
        sim_partner = owner_env['res.partner'].with_company(self.company_a.id).create({
            'name': 'Synthetic Sim Customer',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'phone': '0550000189',
            'comment': '[SIM-2026] Synthetic test customer',
            'alter3d_wa_transactional_consent': 'granted',
        })
        with self.assertRaises(ValidationError):
            owner_env['alter3d.whatsapp.message'].with_company(self.company_a.id).create({
                'company_id': self.company_a.id,
                'session_id': live_sess.id,
                'partner_id': sim_partner.id,
                'direction': 'outbound',
                'template_family': 'order_ready',
                'recipient_phone': '0550000189',
                'rendered_body': 'Commande prête',
                'idempotency_key': 'SEC5-LIVE-FW-01',
            })

        # 5. RC8-N3 / SEC5-M1: Non-owner receives AccessError; Owner receives ValidationError when a live session exists
        with self.assertRaises(AccessError):
            self.env(user=self.sales_a)['res.company'].rpc_assert_synthetic_capture_safe()
        with self.assertRaises(ValidationError):
            owner_env['res.company'].rpc_assert_synthetic_capture_safe()

    def test_16_rpc_sync_all_company_sessions_rbac_and_company_scope(self):
        """Multi-line WhatsApp sync RPC enforces staff RBAC, company isolation, and strict session_id validation."""
        owner_env = self._as_user(self.owner1_a, self.company_a)
        sales_env = self._as_user(self.sales_a, self.company_a)
        op_env = self._as_user(self.operator_a, self.company_a)

        res_owner = owner_env['alter3d.whatsapp.session'].with_company(self.company_a.id).rpc_sync_all_company_sessions()
        self.assertEqual(res_owner.get('executed_action'), 'sync_all')
        self.assertEqual(res_owner.get('company_id'), self.company_a.id)
        self.assertIn('lines', res_owner)
        self.assertIn('connected_lines', res_owner)

        res_sales = sales_env['alter3d.whatsapp.session'].with_company(self.company_a.id).rpc_sync_all_company_sessions(
            session_id=self.session_a.id
        )
        self.assertEqual(res_sales.get('executed_action'), 'sync_all')

        with self.assertRaises(AccessError):
            op_env['alter3d.whatsapp.session'].with_company(self.company_a.id).rpc_sync_all_company_sessions()

        with self.assertRaises(ValidationError):
            owner_env['alter3d.whatsapp.session'].with_company(self.company_a.id).rpc_sync_all_company_sessions(
                session_id=self.session_b.id
            )
        with self.assertRaises(ValidationError):
            owner_env['alter3d.whatsapp.session'].with_company(self.company_a.id).rpc_sync_all_company_sessions(
                session_id=True
            )

        with self.assertRaises(AccessError):
            op_env['alter3d.whatsapp.session'].browse(self.session_a.id).action_sync_evolution_live_button()
        self.assertIs(
            owner_env['alter3d.whatsapp.session'].browse(self.session_a.id).action_sync_evolution_live_button(),
            True,
        )


@tagged('post_install', '-at_install')
class TestPhase13EvolutionWebhookHttp(HttpCase):
    """HTTP regression tests for uniform 401 and non-ASCII signature handling on Evolution webhook."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.wa_session = cls.env['alter3d.whatsapp.session'].sudo().create({
            'name': 'HTTP Webhook Probe Session',
            'company_id': cls.company_a.id,
            'instance_name': 'alter3d_p13_http_probe',
            'transport_mode': 'live',
            'live_authorized': True,
            'api_key_secret': 'EVO_HTTP_KEY_991',
            'webhook_hmac_secret': 'EVO_HTTP_WEBHOOK_SECRET_991',
            'is_default': False,
        })

    def test_01_uniform_401_and_non_ascii_signature_header(self):
        payload = json.dumps({'event': 'messages.upsert', 'data': {}}).encode('utf-8')

        resp_missing = self.url_open(
            f'/alter3d/whatsapp/webhook/{self.wa_session.id}',
            data=payload,
            headers={'Content-Type': 'application/json'},
        )
        self.assertEqual(resp_missing.status_code, 401)
        self.assertEqual(json.loads(resp_missing.text), {'status': 'denied', 'reason': 'invalid_webhook_signature'})

        resp_non_ascii = self.url_open(
            f'/alter3d/whatsapp/webhook/{self.wa_session.id}',
            data=payload,
            headers={
                'Content-Type': 'application/json',
                'X-Evolution-Signature': 'sha256=\xe9\xe9\xe9',
            },
        )
        self.assertEqual(resp_non_ascii.status_code, 401)
        self.assertEqual(json.loads(resp_non_ascii.text), {'status': 'denied', 'reason': 'invalid_webhook_signature'})

        resp_unknown_sess = self.url_open(
            '/alter3d/whatsapp/webhook/99999999',
            data=payload,
            headers={
                'Content-Type': 'application/json',
                'X-Evolution-Signature': 'sha256=deadbeef',
            },
        )
        self.assertEqual(resp_unknown_sess.status_code, 401)
        self.assertEqual(
            json.loads(resp_unknown_sess.text),
            {'status': 'denied', 'reason': 'invalid_webhook_signature'},
        )

    def test_02_private_media_and_contact_avatar_http_company_and_role_isolation(self):
        """Verify /alter3d/whatsapp/media/<id> & /contact-avatar/<id> enforce company match, RBAC, CSP & Range."""
        company_b = self.env.ref('alter3d_core.company_alter_candle_synthetic')
        group_sales = self.env.ref('alter3d_security.group_alter3d_sales')
        group_owner = self.env.ref('alter3d_security.group_alter3d_owner')
        group_op = self.env.ref('alter3d_security.group_alter3d_printer_operator')

        Users = self.env['res.users'].sudo()
        pw = 'HttpMediaProbe!2026'
        sales_a = Users.create({
            'name': 'HTTP Media Sales A',
            'login': 'http_wa_media_sales_a',
            'password': pw,
            'email': 'http.wa.sales.a@synthetic.alter3d.local',
            'company_id': self.company_a.id,
            'company_ids': [Command.set([self.company_a.id])],
            'group_ids': [Command.set([group_sales.id])],
        })
        owner_b = Users.create({
            'name': 'HTTP Media Owner B',
            'login': 'http_wa_media_owner_b',
            'password': pw,
            'email': 'http.wa.owner.b@synthetic.alter3d.local',
            'company_id': company_b.id,
            'company_ids': [Command.set([company_b.id])],
            'group_ids': [Command.set([group_owner.id])],
        })
        op_a = Users.create({
            'name': 'HTTP Media Operator A',
            'login': 'http_wa_media_op_a',
            'password': pw,
            'email': 'http.wa.op.a@synthetic.alter3d.local',
            'company_id': self.company_a.id,
            'company_ids': [Command.set([self.company_a.id])],
            'group_ids': [Command.set([group_op.id])],
        })

        sample_jpeg = b'\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9'
        msg = self.env['alter3d.whatsapp.message']._create_inbound_message_internal({
            'company_id': self.company_a.id,
            'session_id': self.wa_session.id,
            'direction': 'inbound',
            'template_family': 'inbound_reply',
            'recipient_phone': '0661998877',
            'sender_display_name': 'HTTP Photo Client',
            'rendered_body': 'Photo',
            'attachment_kind': 'image',
            'state': 'received',
            'idempotency_key': 'HTTP-MEDIA-PROBE-01',
        })
        self.wa_session._attach_inbound_media_bytes(
            msg,
            base64.b64encode(sample_jpeg).decode('ascii'),
            declared_mime='image/jpeg',
            declared_filename='client_photo.jpg',
        )

        contact_a = self.env['alter3d.whatsapp.contact'].sudo().create({
            'company_id': self.company_a.id,
            'session_id': self.wa_session.id,
            'remote_jid': '213661998877@s.whatsapp.net',
            'normalized_phone': '0661998877',
            'push_name': 'HTTP Photo Client',
        })
        avatar_att = self.env['ir.attachment'].sudo().create({
            'name': 'cached_avatar.jpg',
            'type': 'binary',
            'datas': base64.b64encode(sample_jpeg),
            'mimetype': 'image/jpeg',
            'res_model': 'alter3d.whatsapp.contact',
            'res_id': contact_a.id,
            'company_id': self.company_a.id,
            'public': False,
        })
        contact_a.sudo().write({'avatar_attachment_id': avatar_att.id})

        # 1. Authorized Sales A receives 200 OK with nosniff + strict CSP + inline disposition + Range 206 support
        self.authenticate('http_wa_media_sales_a', pw)
        r_ok = self.url_open(f'/alter3d/whatsapp/media/{msg.id}')
        self.assertEqual(r_ok.status_code, 200)
        self.assertEqual(r_ok.content, sample_jpeg)
        self.assertEqual(r_ok.headers.get('X-Content-Type-Options'), 'nosniff')
        self.assertIn("default-src 'none'", r_ok.headers.get('Content-Security-Policy', ''))
        self.assertIn('inline;', r_ok.headers.get('Content-Disposition', ''))

        r_dl = self.url_open(f'/alter3d/whatsapp/media/{msg.id}?download=1')
        self.assertEqual(r_dl.status_code, 200)
        self.assertIn('attachment;', r_dl.headers.get('Content-Disposition', ''))

        r_range = self.url_open(f'/alter3d/whatsapp/media/{msg.id}', headers={'Range': 'bytes=0-3'})
        self.assertEqual(r_range.status_code, 206)
        self.assertEqual(r_range.content, sample_jpeg[:4])

        r_av = self.url_open(f'/alter3d/whatsapp/contact-avatar/{contact_a.id}')
        self.assertEqual(r_av.status_code, 200)
        self.assertEqual(r_av.content, sample_jpeg)

        # 2. Cross-company Owner B is strictly refused (403 Forbidden)
        self.authenticate('http_wa_media_owner_b', pw)
        self.assertEqual(self.url_open(f'/alter3d/whatsapp/media/{msg.id}').status_code, 403)
        self.assertEqual(self.url_open(f'/alter3d/whatsapp/contact-avatar/{contact_a.id}').status_code, 403)

        # 3. Same-company Operator A (non-WhatsApp role) is strictly refused (403 Forbidden)
        self.authenticate('http_wa_media_op_a', pw)
        self.assertEqual(self.url_open(f'/alter3d/whatsapp/media/{msg.id}').status_code, 403)
        self.assertEqual(self.url_open(f'/alter3d/whatsapp/contact-avatar/{contact_a.id}').status_code, 403)

    def test_03_http_attachment_idor_and_no_get_avatar_fetch(self):
        """Verify HTTP endpoints refuse tampered/unrelated ir.attachment IDOR and never fetch or write on GET."""
        pw = 'HttpMediaProbe!2026'
        sample_jpeg = b'\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9'
        if not self.env['res.users'].sudo().search([('login', '=', 'http_wa_idor_sales_a')], limit=1):
            group_sales = self.env.ref('alter3d_security.group_alter3d_sales')
            self.env['res.users'].sudo().create({
                'name': 'HTTP IDOR Sales A',
                'login': 'http_wa_idor_sales_a',
                'password': pw,
                'email': 'http.wa.idor.sales@synthetic.alter3d.local',
                'company_id': self.company_a.id,
                'company_ids': [Command.set([self.company_a.id])],
                'group_ids': [Command.set([group_sales.id])],
            })

        owner_alert_http = self.env['alter3d.owner.alert'].sudo().create({
            'company_id': self.company_a.id,
            'alert_type': 'po_high_value',
            'idempotency_key': f'HTTP-IDOR-ALERT-{self.company_a.id}-1',
            'res_model': 'res.company',
            'res_id': self.company_a.id,
            'record_ref': 'HTTP-IDOR-1',
            'summary': 'HTTP IDOR owner probe',
        })
        unrelated_att = self.env['ir.attachment'].sudo().create({
            'name': 'private_owner_alert.jpg',
            'type': 'binary',
            'datas': base64.b64encode(sample_jpeg),
            'mimetype': 'image/jpeg',
            'res_model': 'alter3d.owner.alert',
            'res_id': owner_alert_http.id,
            'company_id': self.company_a.id,
            'public': False,
        })
        ct_tampered = self.env['alter3d.whatsapp.contact'].sudo().create({
            'company_id': self.company_a.id,
            'session_id': self.wa_session.id,
            'remote_jid': '213661000011@s.whatsapp.net',
            'normalized_phone': '0661000011',
            'push_name': 'Tampered Avatar Contact',
            'avatar_attachment_id': unrelated_att.id,
        })
        ct_nocomp = self.env['alter3d.whatsapp.contact'].sudo().create({
            'company_id': self.company_a.id,
            'session_id': self.wa_session.id,
            'remote_jid': '213661000012@s.whatsapp.net',
            'normalized_phone': '0661000012',
            'push_name': 'No-Company Avatar Contact',
        })
        no_company_att = self.env['ir.attachment'].sudo().create({
            'name': 'global_att.jpg',
            'type': 'binary',
            'datas': base64.b64encode(sample_jpeg),
            'mimetype': 'image/jpeg',
            'res_model': 'alter3d.whatsapp.contact',
            'res_id': ct_nocomp.id,
            'company_id': self.company_a.id,
            'public': False,
        })
        ct_nocomp.sudo().write({'avatar_attachment_id': no_company_att.id})
        self.env.cr.execute('UPDATE ir_attachment SET company_id = NULL WHERE id = %s', (no_company_att.id,))
        no_company_att.invalidate_recordset()
        ct_uncached = self.env['alter3d.whatsapp.contact'].sudo().create({
            'company_id': self.company_a.id,
            'session_id': self.wa_session.id,
            'remote_jid': '213661000013@s.whatsapp.net',
            'normalized_phone': '0661000013',
            'push_name': 'Uncached Avatar Contact',
            'profile_pic_url': 'https://pps.whatsapp.net/v/uncached.jpg',
        })
        msg_tampered = self.env['alter3d.whatsapp.message']._create_inbound_message_internal({
            'company_id': self.company_a.id,
            'session_id': self.wa_session.id,
            'direction': 'inbound',
            'template_family': 'inbound_reply',
            'recipient_phone': '0661000011',
            'sender_display_name': 'Tampered Media Msg',
            'rendered_body': 'Photo',
            'attachment_kind': 'image',
            'document_attachment_id': unrelated_att.id,
            'state': 'received',
            'idempotency_key': 'HTTP-IDOR-TAMPERED-01',
        })

        self.authenticate('http_wa_idor_sales_a', pw)
        self.assertEqual(self.url_open(f'/alter3d/whatsapp/contact-avatar/{ct_tampered.id}').status_code, 403)
        self.assertEqual(self.url_open(f'/alter3d/whatsapp/contact-avatar/{ct_nocomp.id}').status_code, 403)
        self.assertEqual(self.url_open(f'/alter3d/whatsapp/media/{msg_tampered.id}').status_code, 403)

        # GET /contact-avatar/<id> with uncached avatar returns 404 without writing avatar_attachment_id
        r_uncached = self.url_open(f'/alter3d/whatsapp/contact-avatar/{ct_uncached.id}')
        self.assertEqual(r_uncached.status_code, 404)
        ct_uncached.invalidate_recordset(['avatar_attachment_id'])
        self.assertFalse(ct_uncached.avatar_attachment_id)

        # SEC3-L1: GET /media/<id> with res_id=0 attachment returns 403
        att_res0_http = self.env['ir.attachment'].sudo().create({
            'name': 'res0_http.jpg',
            'type': 'binary',
            'datas': base64.b64encode(sample_jpeg),
            'mimetype': 'image/jpeg',
            'res_model': 'sale.order',
            'res_id': 0,
            'company_id': self.company_a.id,
            'public': False,
        })
        msg_res0 = self.env['alter3d.whatsapp.message']._create_inbound_message_internal({
            'company_id': self.company_a.id,
            'session_id': self.wa_session.id,
            'direction': 'inbound',
            'template_family': 'inbound_reply',
            'recipient_phone': '0661000014',
            'sender_display_name': 'Res0 Media Msg',
            'rendered_body': 'Photo',
            'attachment_kind': 'image',
            'document_attachment_id': att_res0_http.id,
            'state': 'received',
            'idempotency_key': 'HTTP-IDOR-RES0-01',
        })
        self.assertEqual(self.url_open(f'/alter3d/whatsapp/media/{msg_res0.id}').status_code, 403)

    def test_02_wave6_public_onboarding_sheet_58_wilayas_communes_and_submit(self):
        """WA-ONBOARDING-BOT-01 HTTP: /bienvenue/<token> renders zero 'tapez 1', serves 58 wilayas/communes, and submits French fiche."""
        import re as _re

        sess_pub = self.env['alter3d.whatsapp.session'].sudo().create({
            'name': 'Wave 6 Onboarding HTTP Line',
            'company_id': self.company_a.id,
            'line_slot': 'line_2_partner',
            'visibility_mode': 'shared_company',
            'auto_onboarding_enabled': True,
            'instance_name': 'w6_http_onb_line',
            'webhook_hmac_secret': 'W6_HTTP_ONB_SECRET',
        })
        inbound_raw = json.dumps({
            'event': 'messages.upsert',
            'data': {
                'key': {'id': 'W6-HTTP-ONB-MSG-01', 'fromMe': False, 'remoteJid': '213662112233@s.whatsapp.net'},
                'pushName': 'محمد أمين شروات',
                'message': {'conversation': 'Salam, besoin impression 3D urgente'},
            },
        }).encode('utf-8')
        ing = sess_pub.process_inbound_webhook(inbound_raw, shared_secret_header='W6_HTTP_ONB_SECRET')
        self.assertTrue(ing.get('onboarding_id'))
        onb = self.env['alter3d.whatsapp.onboarding'].sudo().browse(ing['onboarding_id'])
        self.assertEqual(onb.state, 'invited')
        self.assertGreaterEqual(len(onb.token), 32)

        greet = onb.greeting_message_id
        self.assertTrue(greet.exists())
        self.assertIn('Salam, marhba bikoum chez Alter 3D Print', greet.rendered_body)
        self.assertNotIn('tapez 1', greet.rendered_body.lower())
        self.assertNotIn('tapez 2', greet.rendered_body.lower())
        self.assertIn(f'/bienvenue/{onb.token}', greet.rendered_body)

        # GET /bienvenue/<token> (public, strict CSP, 58 wilayas, zero 'tapez 1 ou 2')
        r_sheet = self.url_open(f'/bienvenue/{onb.token}')
        self.assertEqual(r_sheet.status_code, 200)
        self.assertIn("Content-Security-Policy", r_sheet.headers)
        self.assertEqual(r_sheet.headers.get('Referrer-Policy'), 'no-referrer')
        self.assertNotIn('tapez 1', r_sheet.text.lower())
        self.assertIn('Particulier', r_sheet.text)
        self.assertIn('Société / Entreprise', r_sheet.text)
        self.assertIn('Boutique en ligne', r_sheet.text)

        wilayas_count = self.env['alter3d.dz.wilaya'].sudo().search_count([('active', '=', True)])
        self.assertEqual(wilayas_count, 58)
        alger = self.env['alter3d.dz.wilaya'].sudo().search([('code', '=', '16')], limit=1)
        self.assertTrue(alger)

        # Dynamic communes endpoint for Wilaya 16
        r_comm = self.url_open(f'/bienvenue/{onb.token}/communes/{alger.id}')
        self.assertEqual(r_comm.status_code, 200)
        comm_json = json.loads(r_comm.text)
        self.assertTrue(comm_json.get('ok'))
        self.assertGreaterEqual(len(comm_json.get('communes') or []), 1)
        first_comm_id = comm_json['communes'][0]['id']

        if hasattr(self.env['alter3d.dz.commune'], '_seed_1541_algerian_communes'):
            self.assertGreaterEqual(self.env['alter3d.dz.commune'].sudo().search_count([('active', '=', True)]), 1541)

        # Live Arabic -> French Title Case transliteration endpoint
        csrf_match = _re.search(r'name="csrf_token"\s+value="([^"]+)"', r_sheet.text) or _re.search(
            r'csrfToken\s*=\s*"([^"]+)"', r_sheet.text
        )
        csrf_tok = csrf_match.group(1) if csrf_match else ''
        r_tr = self.url_open(
            f'/bienvenue/{onb.token}/transliterate',
            data={'raw_name': 'محمد أمين شروات', 'csrf_token': csrf_tok},
        )
        self.assertEqual(r_tr.status_code, 200)
        self.assertEqual(json.loads(r_tr.text).get('french_title'), 'Mohamed Amine Cherouat')

        # Submit validated client fiche -> creates res.partner, heals thread, sends polite confirmation
        r_sub = self.url_open(
            f'/bienvenue/{onb.token}/submit',
            data={
                'csrf_token': csrf_tok,
                'response_format': 'json',
                'raw_name_input': 'محمد أمين شروات',
                'french_name_title': 'Mohamed Amine Cherouat',
                'client_profile': 'company',
                'organization_name': 'sarl alter proto',
                'wilaya_id': str(alger.id),
                'commune_id': str(first_comm_id),
                'street_address': 'Zone Industrielle Bab Ezzouar',
            },
        )
        self.assertEqual(r_sub.status_code, 200)
        sub_json = json.loads(r_sub.text)
        self.assertTrue(sub_json.get('ok'))
        onb.invalidate_recordset()
        self.assertEqual(onb.state, 'validated')
        self.assertTrue(onb.partner_id)
        self.assertEqual(onb.partner_id.name, 'Mohamed Amine Cherouat')
        self.assertEqual(onb.partner_id.alter3d_name_ar, 'محمد أمين شروات')
        self.assertEqual(onb.partner_id.alter3d_client_profile, 'company')
        self.assertEqual(onb.partner_id.alter3d_wa_transactional_consent, 'granted')
        in_msg = self.env['alter3d.whatsapp.message'].sudo().browse(ing['message_id'])
        self.assertEqual(in_msg.partner_id.id, onb.partner_id.id)
        self.assertIn('Baraka Allahou fikoum', onb.confirmation_message_id.rendered_body)


@tagged('post_install', '-at_install')
class TestWave6WhatsappFeatures(TransactionCase):
    """Wave 6 TransactionCase tests: placeholder skip, interactive list, WA-LINE-PRIVACY-01, OUTBOUND-APPROVAL-4A, Auto-Pause & Funnel."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.admin_user = cls.env.ref('base.user_admin')
        cls.settings = cls.env['alter3d.security.settings'].get_settings()
        cls.group_owner = cls.env.ref('alter3d_security.group_alter3d_owner')
        cls.group_manager = cls.env.ref('alter3d_security.group_alter3d_manager')
        cls.group_sales = cls.env.ref('alter3d_security.group_alter3d_sales')

        Users = cls.env['res.users'].with_context(no_reset_password=True)
        cls.amine = Users.create({
            'name': 'Chamil AMINE W6',
            'login': 'w6_amine_owner1',
            'email': 'w6.amine@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.chahine = Users.create({
            'name': 'Cherouat Chahine W6',
            'login': 'w6_chahine_owner2',
            'email': 'w6.chahine@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.sales_u = Users.create({
            'name': 'W6 Sales Staff',
            'login': 'w6_sales_staff',
            'email': 'w6.sales@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_sales.id])],
        })
        cls.mgr_u = Users.create({
            'name': 'W6 Manager Staff',
            'login': 'w6_mgr_staff',
            'email': 'w6.mgr@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_manager.id])],
        })
        cls.settings.with_user(cls.admin_user).write({'primary_security_admin_user_id': cls.amine.id})

    def _env_as(self, user):
        return api.Environment(self.env.cr, user.id, {'allowed_company_ids': [self.company_a.id]})

    def test_01_placeholder_skip_purge_and_interactive_list_reply_parsing(self):
        """Skip Baileys placeholderMessage/keepInChatMessage, purge empty Photo stubs, and parse listResponseMessage."""
        amine_env = self._env_as(self.amine)
        sess = amine_env['alter3d.whatsapp.session'].create({
            'name': 'W6 Shared Evolution Line',
            'company_id': self.company_a.id,
            'line_slot': 'line_2_partner',
            'instance_name': 'w6_shared_line_t01',
            'webhook_hmac_secret': 'W6_T01_SECRET',
        })
        self.assertEqual(sess.visibility_mode, 'shared_company')

        # 1. placeholderMessage & keepInChatMessage must be skipped without creating fake 'Photo' rows
        before_cnt = self.env['alter3d.whatsapp.message'].sudo().search_count([('company_id', '=', self.company_a.id)])
        for stub_key, stub_msg in (
            ('W6-STUB-PLACEHOLDER-2996', {'placeholderMessage': {'type': 0}}),
            ('W6-STUB-KEEPINCHAT-6409', {'keepInChatMessage': {'key': {'id': 'X'}}}),
            ('W6-STUB-EMPTY-PROTO-01', {'protocolMessage': {'type': 5}}),
        ):
            res_stub = sess._ingest_evolution_message_item({
                'key': {'id': stub_key, 'fromMe': False, 'remoteJid': '998877662996@lid'},
                'message': stub_msg,
            })
            self.assertTrue(res_stub.get('skipped'))
            self.assertEqual(res_stub.get('reason'), 'placeholder_stub')
        after_cnt = self.env['alter3d.whatsapp.message'].sudo().search_count([('company_id', '=', self.company_a.id)])
        self.assertEqual(after_cnt, before_cnt)

        # 2. Legacy empty 'Photo' stub with attachment_kind='none' and no attachment is purged cleanly
        fake_stub = self.env['alter3d.whatsapp.message']._create_inbound_message_internal({
            'company_id': self.company_a.id,
            'session_id': sess.id,
            'direction': 'inbound',
            'template_family': 'inbound_reply',
            'recipient_phone': 'lid:29960011',
            'rendered_body': 'Photo',
            'attachment_kind': 'none',
            'state': 'received',
            'idempotency_key': 'W6-LEGACY-FAKE-PHOTO-STUB',
        })
        purged = sess._purge_empty_placeholder_photo_stubs(company_id=self.company_a.id)
        self.assertGreaterEqual(purged, 1)
        self.assertFalse(fake_stub.exists())

        # 3. Interactive listResponseMessage & buttonsResponseMessage parse human selection cleanly
        list_res = sess._ingest_evolution_message_item({
            'key': {'id': 'W6-LIST-REPLY-01', 'fromMe': False, 'remoteJid': '213551223344@s.whatsapp.net'},
            'pushName': 'Yacine Boudiaf',
            'message': {
                'listResponseMessage': {
                    'title': 'Société / Entreprise',
                    'singleSelectReply': {'selectedRowId': 'profile_company', 'title': 'Société / Entreprise'},
                },
            },
        })
        list_msg = self.env['alter3d.whatsapp.message'].sudo().browse(list_res['message_id'])
        self.assertIn('Société / Entreprise', list_msg.rendered_body)

    def test_02_line_privacy_amine_vs_chahine_and_outbound_pdf_approval(self):
        """WA-LINE-PRIVACY-01 & OUTBOUND-APPROVAL-4A: Amine private line hidden from Chahine/Sales; PDF approval gate."""
        amine_env = self._env_as(self.amine)
        chahine_env = self._env_as(self.chahine)
        sales_env = self._env_as(self.sales_u)
        mgr_env = self._env_as(self.mgr_u)

        # Creating line_1_owner defaults to visibility_mode='private_primary_owner'
        priv_line = amine_env['alter3d.whatsapp.session'].create({
            'name': 'Ligne 1 Privée Amine',
            'company_id': self.company_a.id,
            'line_slot': 'line_1_owner',
            'instance_name': 'w6_priv_amine_line',
            'webhook_hmac_secret': 'W6_PRIV_SECRET',
            'is_default': True,
        })
        self.assertEqual(priv_line.visibility_mode, 'private_primary_owner')

        shared_line = amine_env['alter3d.whatsapp.session'].create({
            'name': 'Ligne 2 Partagée Atelier',
            'company_id': self.company_a.id,
            'line_slot': 'line_2_partner',
            'instance_name': 'w6_shared_team_line',
            'webhook_hmac_secret': 'W6_SHARED_SECRET',
        })
        self.assertEqual(shared_line.visibility_mode, 'shared_company')

        # Chahine cannot create a private_primary_owner line
        with self.assertRaises(AccessError):
            chahine_env['alter3d.whatsapp.session'].create({
                'name': 'Illegal Private Line',
                'company_id': self.company_a.id,
                'line_slot': 'line_1_owner',
                'instance_name': 'w6_illegal_priv',
            })

        priv_msg = self.env['alter3d.whatsapp.message']._create_inbound_message_internal({
            'company_id': self.company_a.id,
            'session_id': priv_line.id,
            'direction': 'inbound',
            'template_family': 'inbound_reply',
            'recipient_phone': '0661998877',
            'sender_display_name': 'Contact Privé Amine',
            'rendered_body': 'Message personnel confidentiel',
            'state': 'received',
            'idempotency_key': 'W6-PRIV-MSG-01',
        })
        shared_msg = self.env['alter3d.whatsapp.message']._create_inbound_message_internal({
            'company_id': self.company_a.id,
            'session_id': shared_line.id,
            'direction': 'inbound',
            'template_family': 'inbound_reply',
            'recipient_phone': '0552998877',
            'sender_display_name': 'Client Atelier Partagé',
            'rendered_body': 'Devis impression 3D svp',
            'state': 'received',
            'idempotency_key': 'W6-SHARED-MSG-01',
        })

        # Amine sees BOTH lines & messages; Chahine and Sales see ONLY shared_company!
        amine_vis = amine_env['alter3d.whatsapp.session']._visible_session_ids_for_user(self.company_a.id)
        self.assertIn(priv_line.id, amine_vis)
        self.assertIn(shared_line.id, amine_vis)

        for other_env in (chahine_env, sales_env):
            vis_ids = other_env['alter3d.whatsapp.session']._visible_session_ids_for_user(self.company_a.id)
            self.assertNotIn(priv_line.id, vis_ids)
            self.assertIn(shared_line.id, vis_ids)
            found_msgs = other_env['alter3d.whatsapp.message'].search([('company_id', '=', self.company_a.id)])
            self.assertNotIn(priv_msg.id, found_msgs.ids)
            self.assertIn(shared_msg.id, found_msgs.ids)
            with self.assertRaises(AccessError):
                other_env['alter3d.whatsapp.message'].browse(priv_msg.id).read(['rendered_body'])

        # OUTBOUND-APPROVAL-4A: queue_pdf_for_owner_approval never auto-sends; Sales cannot approve; Manager/Owner approves
        cust = amine_env['res.partner'].create({
            'name': 'Client Approbation PDF',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'phone': '0771223344',
        })
        cust.action_wa_grant_order_updates()

        queued_pdf = sales_env['alter3d.whatsapp.message'].queue_pdf_for_owner_approval(
            company=self.company_a,
            partner=cust,
            pdf_bytes=b'%PDF-1.4\n%Alter3D synthetic devis PDF\n%%EOF',
            filename='Devis_S00999.pdf',
            caption='Votre devis Alter 3D Print',
            bon_livraison_ref='BL/2026/0001',
            session_id=shared_line.id,
        )
        self.assertEqual(queued_pdf.state, 'pending_approval')
        self.assertFalse(queued_pdf.sudo().document_attachment_id.public)
        self.assertEqual(queued_pdf.bon_livraison_ref, 'BL/2026/0001')

        with self.assertRaises(AccessError):
            sales_env['alter3d.whatsapp.message'].browse(queued_pdf.id).action_approve_and_send_outbound()

        mgr_env['alter3d.whatsapp.message'].browse(queued_pdf.id).action_approve_and_send_outbound()
        queued_pdf.invalidate_recordset()
        self.assertEqual(queued_pdf.state, 'sent')
        self.assertEqual(queued_pdf.approved_by.id, self.mgr_u.id)
        self.assertTrue(queued_pdf.approved_at)

        # Cancel flow
        queued_cancel = sales_env['alter3d.whatsapp.message'].queue_pdf_for_owner_approval(
            company=self.company_a,
            partner=cust,
            pdf_bytes=b'%PDF-1.4\n%Cancel test\n%%EOF',
            filename='BL_Cancel.pdf',
            session_id=shared_line.id,
        )
        sales_env['alter3d.whatsapp.message'].browse(queued_cancel.id).action_cancel_pending_outbound()
        queued_cancel.invalidate_recordset()
        self.assertEqual(queued_cancel.state, 'rejected_approval')

    def test_03_onboarding_human_auto_pause_and_funnel_kpis(self):
        """WA-ONBOARDING-BOT-01: Human outbound reply immediately pauses onboarding; funnel RPC aggregates periods."""
        amine_env = self._env_as(self.amine)
        sess = amine_env['alter3d.whatsapp.session'].create({
            'name': 'W6 Funnel Line',
            'company_id': self.company_a.id,
            'line_slot': 'line_2_partner',
            'auto_onboarding_enabled': True,
            'instance_name': 'w6_funnel_line',
            'webhook_hmac_secret': 'W6_FUNNEL_SECRET',
        })
        ing = sess._ingest_evolution_message_item({
            'key': {'id': 'W6-PAUSE-IN-01', 'fromMe': False, 'remoteJid': '213559001122@s.whatsapp.net'},
            'pushName': 'Karim Mansouri',
            'message': {'conversation': 'Salam'},
        })
        onb = self.env['alter3d.whatsapp.onboarding'].sudo().browse(ing['onboarding_id'])
        self.assertEqual(onb.state, 'invited')

        # Human sends a manual message from phone (fromMe=True) -> onboarding immediately transitions to paused_by_human!
        sess._ingest_evolution_message_item({
            'key': {'id': 'W6-PAUSE-HUMAN-OUT-01', 'fromMe': True, 'remoteJid': '213559001122@s.whatsapp.net'},
            'message': {'conversation': 'Marhba khouya Karim, je regarde votre fichier tout de suite'},
        })
        onb.invalidate_recordset()
        self.assertEqual(onb.state, 'paused_by_human')

        funnel = amine_env['alter3d.whatsapp.onboarding'].rpc_get_wa_onboarding_funnel_stats('30d')
        self.assertGreaterEqual(funnel['new_leads'], 1)
        self.assertIn('periods', funnel)
        self.assertIn('today', funnel['periods'])
        self.assertIn('7d', funnel['periods'])
        self.assertIn('30d', funnel['periods'])


@tagged('post_install', '-at_install')
class TestSecAuditWhatsappLinePrivacy(TransactionCase):
    """SEC-H1 / L1 / L2 / L3 / L7: Line 1 binary privacy, primary owner binding, consent honesty, onboarding limits."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.admin_user = cls.env.ref('base.user_admin')
        cls.settings = cls.env['alter3d.security.settings'].get_settings()
        cls.group_owner = cls.env.ref('alter3d_security.group_alter3d_owner')
        cls.group_primary = cls.env.ref('alter3d_security.group_alter3d_primary_owner')
        cls.group_manager = cls.env.ref('alter3d_security.group_alter3d_manager')
        cls.group_sales = cls.env.ref('alter3d_security.group_alter3d_sales')
        Users = cls.env['res.users'].with_context(no_reset_password=True)

        def _mk_user(name, login, groups):
            return Users.create({
                'name': name,
                'login': login,
                'email': f'{login}@synthetic.alter3d.local',
                'company_id': cls.company_a.id,
                'company_ids': [Command.set([cls.company_a.id])],
                'group_ids': [Command.set([g.id for g in groups])],
            })

        cls.amine = _mk_user('Chamil AMINE SEC', 'sec_amine_owner1', [cls.group_owner, cls.group_primary])
        cls.chahine = _mk_user('Cherouat Chahine SEC', 'sec_chahine_owner2', [cls.group_owner])
        cls.lookalike = _mk_user('Amine Lookalike SEC', 'sec_amine_lookalike', [cls.group_owner])
        cls.sales_u = _mk_user('SEC Sales Staff', 'sec_sales_staff', [cls.group_sales])
        cls.mgr_u = _mk_user('SEC Manager Staff', 'sec_mgr_staff', [cls.group_manager])
        cls.settings.write({'primary_security_admin_user_id': cls.amine.id})

        Sess = cls.env['alter3d.whatsapp.session']
        cls.priv_line = Sess.create({
            'name': 'SEC Ligne 1 Privée',
            'company_id': cls.company_a.id,
            'line_slot': 'line_1_owner',
            'instance_name': 'sec_priv_line',
            'webhook_hmac_secret': 'SEC_PRIV_SECRET',
            'is_default': True,
        })
        cls.shared_line = Sess.create({
            'name': 'SEC Ligne 2 Partagée',
            'company_id': cls.company_a.id,
            'line_slot': 'line_2_partner',
            'instance_name': 'sec_shared_line',
            'webhook_hmac_secret': 'SEC_SHARED_SECRET',
        })
        cls.priv_msg = cls._inbound(cls.priv_line, 'SEC-PRIV-MSG-01', '0661550001')
        cls.shared_msg = cls._inbound(cls.shared_line, 'SEC-SHARED-MSG-01', '0552550002')
        cls.priv_att = cls._attach(cls.priv_msg, 'ligne1.png')
        cls.shared_att = cls._attach(cls.shared_msg, 'ligne2.png')

    @classmethod
    def _inbound(cls, session, key, phone):
        return cls.env['alter3d.whatsapp.message']._create_inbound_message_internal({
            'company_id': cls.company_a.id,
            'session_id': session.id,
            'direction': 'inbound',
            'template_family': 'inbound_reply',
            'recipient_phone': phone,
            'sender_display_name': 'Contact SEC',
            'rendered_body': 'Photo test',
            'state': 'received',
            'idempotency_key': key,
        })

    @classmethod
    def _attach(cls, msg, name):
        return cls.env['ir.attachment'].create({
            'name': name,
            'datas': base64.b64encode(b'\x89PNG\r\n\x1a\nsec-synthetic'),
            'mimetype': 'image/png',
            'res_model': 'alter3d.whatsapp.message',
            'res_id': msg.id,
            'company_id': cls.company_a.id,
            'public': False,
        })

    def _env_as(self, user):
        return api.Environment(self.env.cr, user.id, {'allowed_company_ids': [self.company_a.id]})

    # ---- SEC-H1 -------------------------------------------------------------------------------
    def test_h1_line1_attachment_refused_on_binary_and_orm_paths(self):
        """Non-primary users cannot read Line 1 media via ir.attachment / ir.binary, and search never crashes."""
        for user in (self.chahine, self.sales_u, self.mgr_u, self.lookalike):
            env_u = self._env_as(user)
            with self.assertRaises(AccessError, msg=f'{user.login} must not read the Line 1 attachment'):
                env_u['ir.attachment'].browse(self.priv_att.id).check_access('read')
            with self.assertRaises(AccessError):
                env_u['ir.binary']._find_record(res_model='ir.attachment', res_id=self.priv_att.id)
            with self.assertRaises(AccessError):
                env_u['alter3d.whatsapp.message'].browse(self.priv_msg.id).check_access('read')
            visible = env_u['ir.attachment'].search([])
            self.assertNotIn(self.priv_att.id, visible.ids)
            only_ours = env_u['ir.attachment'].search([('id', 'in', [self.priv_att.id, self.shared_att.id])])
            self.assertEqual(only_ours.ids, [self.shared_att.id])
            self.assertTrue(env_u['ir.binary']._find_record(res_model='ir.attachment', res_id=self.shared_att.id))

        env_owner = self._env_as(self.amine)
        env_owner['ir.attachment'].browse(self.priv_att.id).check_access('read')
        self.assertTrue(env_owner['ir.binary']._find_record(res_model='ir.attachment', res_id=self.priv_att.id))
        self.assertIn(self.priv_att.id, env_owner['ir.attachment'].search([('id', '=', self.priv_att.id)]).ids)

    def test_h1_private_line_contact_and_onboarding_access_refused(self):
        """The same _check_access guard covers Line 1 contacts and onboarding sheets."""
        contact = self.env['alter3d.whatsapp.contact'].sudo().create({
            'company_id': self.company_a.id,
            'session_id': self.priv_line.id,
            'push_name': 'Contact Ligne 1',
            'normalized_phone': '0661550099',
            'remote_jid': '213661550099@s.whatsapp.net',
        })
        onb = self.env['alter3d.whatsapp.onboarding'].sudo().create({
            'company_id': self.company_a.id,
            'session_id': self.priv_line.id,
            'recipient_phone': '0661550098',
        })
        env_c = self._env_as(self.chahine)
        for rec in (contact, onb):
            with self.assertRaises(AccessError):
                env_c[rec._name].browse(rec.id).check_access('read')
            self._env_as(self.amine)[rec._name].browse(rec.id).check_access('read')

    # ---- SEC-L1 -------------------------------------------------------------------------------
    def test_l1_primary_owner_binding_has_no_bootstrap_or_name_fallback(self):
        Sess = self.env['alter3d.whatsapp.session']
        cid = self.company_a.id
        # 2-hop lock: once an active Primary Owner holds group_alter3d_primary_owner, bootstrap admin
        # cannot re-point primary_security_admin_user_id, tamper with bootstrap_admin_login,
        # deactivate/rename the holder, or escalate via transitive group implication.
        with self.assertRaises(AccessError):
            self.settings.with_user(self.admin_user).write({'primary_security_admin_user_id': self.chahine.id})
        with self.assertRaises(AccessError):
            self.settings.with_user(self.admin_user).write({'primary_security_admin_user_id': False})
        with self.assertRaises(AccessError):
            self.settings.with_user(self.admin_user).write({'bootstrap_admin_login': self.amine.login})
        with self.assertRaises(AccessError):
            self.amine.with_user(self.admin_user).write({'active': False})
        with self.assertRaises(AccessError):
            self.amine.with_user(self.admin_user).write({'login': 'admin'})
        wrapper_g1 = self.env['res.groups'].sudo().create({
            'name': 'SEC Wrapper Implying Primary Owner',
            'implied_ids': [Command.link(self.group_primary.id)],
        })
        with self.assertRaises(AccessError):
            self.env['res.groups'].with_user(self.admin_user).create({
                'name': 'SEC Transitive Escalation Group',
                'implied_ids': [Command.link(wrapper_g1.id)],
            })
        unrelated_g2 = self.env['res.groups'].sudo().create({'name': 'SEC Unrelated Group'})
        with self.assertRaises(AccessError):
            unrelated_g2.with_user(self.admin_user).write({'implied_ids': [Command.link(wrapper_g1.id)]})

        # Even if server console (SUPERUSER_ID) changes primary_security_admin_user_id while amine still holds
        # group_alter3d_primary_owner, the group holder remains sole Line 1 reader and chahine cannot self-grant.
        self.settings.write({'primary_security_admin_user_id': self.chahine.id})
        self.assertTrue(Sess._is_primary_owner_user(cid, user=self.amine))
        self.assertFalse(Sess._is_primary_owner_user(cid, user=self.chahine))
        with self.assertRaises(AccessError):
            self._env_as(self.chahine)['alter3d.whatsapp.message'].browse(self.priv_msg.id).check_access('read')
        with self.assertRaises(AccessError):
            self._env_as(self.chahine)['res.users'].browse(self.chahine.id).write({
                'group_ids': [Command.link(self.group_primary.id)],
            })

        self.settings.write({'primary_security_admin_user_id': False})
        # The bootstrap recovery admin never gets Line 1 access, even holding base.group_system and the primary group.
        self.admin_user.write({'group_ids': [Command.link(self.group_primary.id)]})
        self.assertTrue(self.admin_user.has_group('base.group_system'))
        self.assertFalse(Sess._is_primary_owner_user(cid, user=self.admin_user))
        self.admin_user.write({'group_ids': [Command.unlink(self.group_primary.id)]})
        # Group holder wins; owners with look-alike names or logins do not.
        self.assertTrue(Sess._is_primary_owner_user(cid, user=self.amine))
        self.assertFalse(Sess._is_primary_owner_user(cid, user=self.lookalike))
        self.assertFalse(Sess._is_primary_owner_user(cid, user=self.chahine))
        self.assertFalse(Sess._is_primary_owner_user(cid, user=self.sales_u))
        # Without any named holder: only the single lowest-ID active owner, never a name match.
        self.amine.write({'group_ids': [Command.unlink(self.group_primary.id)]})
        first_owner = self.env['res.users'].sudo().search([
            ('active', '=', True), ('share', '=', False), ('company_ids', 'in', [cid]),
            ('group_ids', 'in', [self.group_owner.id]),
        ], order='id asc', limit=1)
        for user in (self.amine, self.chahine, self.lookalike):
            self.assertEqual(Sess._is_primary_owner_user(cid, user=user), user.id == first_owner.id)
        # When no group holder exists yet, an explicit Primary Security Admin binding is authoritative.
        self.settings.with_user(self.admin_user).write({'primary_security_admin_user_id': self.chahine.id})
        self.assertTrue(Sess._is_primary_owner_user(cid, user=self.chahine))
        self.assertFalse(Sess._is_primary_owner_user(cid, user=self.amine))

    def test_l1_default_founder_seeding_grants_primary_owner_group_only_to_the_bound_admin(self):
        Users = self.env['res.users'].with_context(no_reset_password=True)
        settings = self.env['alter3d.security.settings'].get_settings()
        company = self.env['res.company'].create({'name': 'SEC Seed Co'})

        def _owner_user(name, login, co):
            return Users.create({
                'name': name,
                'login': login,
                'company_id': co.id,
                'company_ids': [Command.set([co.id])],
                'group_ids': [Command.set([self.group_owner.id])],
            })

        founder = _owner_user('Chamil AMINE Seed', 'sec_seed_amine', company)
        lookalike = _owner_user('Mohamed Lamine Seed', 'sec_seed_lamine', company)
        settings.write({'primary_security_admin_user_id': founder.id})
        Shareholding = self.env['alter3d.company.shareholding'].with_context(_force_seed_50_50_in_test=True)
        Shareholding.ensure_default_50_50_founder_shareholding(company)
        self.assertTrue(founder.has_group('alter3d_security.group_alter3d_primary_owner'))
        self.assertFalse(lookalike.has_group('alter3d_security.group_alter3d_primary_owner'))

        # Without a bound Primary Security Admin nobody is promoted from a name match
        other_company = self.env['res.company'].create({'name': 'SEC Seed Co Unbound'})
        named_amine = _owner_user('Chamil AMINE Unbound', 'sec_seed_amine_unbound', other_company)
        settings.write({'primary_security_admin_user_id': False})
        Shareholding.ensure_default_50_50_founder_shareholding(other_company)
        self.assertFalse(named_amine.has_group('alter3d_security.group_alter3d_primary_owner'))

    # ---- SEC-L2 -------------------------------------------------------------------------------
    def _queue_pdf(self, phone, partner_name):
        partner = self.env['res.partner'].create({
            'name': partner_name,
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'phone': phone,
        })
        self.assertEqual(partner.alter3d_wa_transactional_consent, 'unknown')
        queued = self._env_as(self.sales_u)['alter3d.whatsapp.message'].queue_pdf_for_owner_approval(
            company=self.company_a,
            partner=partner,
            pdf_bytes=b'%PDF-1.4\n%SEC synthetic bon de livraison\n%%EOF',
            filename='BL_SEC.pdf',
            session_id=self.shared_line.id,
        )
        return partner, queued

    def test_l2_owner_approval_sends_without_fabricating_consent(self):
        partner, queued = self._queue_pdf('0771550011', 'Client SEC Consentement Inconnu')
        self._env_as(self.mgr_u)['alter3d.whatsapp.message'].browse(queued.id).action_approve_and_send_outbound()
        queued.invalidate_recordset()
        partner.invalidate_recordset()
        self.assertEqual(queued.state, 'sent')
        self.assertEqual(partner.alter3d_wa_transactional_consent, 'unknown')
        audit = self.env['alter3d.audit.log'].sudo().search([
            ('event_code', '=', 'WA_OUTBOUND_PDF_APPROVED'), ('res_id', '=', queued.id),
        ])
        self.assertTrue(audit)
        self.assertIn('sent_with_owner_approval', audit[0].details_json)

    def test_l2_owner_approval_still_blocks_refused_and_stop_recipients(self):
        partner, queued = self._queue_pdf('0771550012', 'Client SEC Désabonné')
        partner.sudo()._apply_wa_stop_opt_out_internal(keyword='STOP', source='sec_test')
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self._env_as(self.mgr_u)['alter3d.whatsapp.message'].browse(queued.id).action_approve_and_send_outbound()
        queued.invalidate_recordset()
        self.assertEqual(queued.state, 'pending_approval')

    # ---- SEC-L3 -------------------------------------------------------------------------------
    def test_l3_rate_buckets_are_lru_bounded_and_never_wiped(self):
        from odoo.addons.alter3d_whatsapp.controllers import whatsapp_onboarding_controller as ctl

        ctl._RATE_BUCKETS.clear()
        with patch.object(ctl, '_RATE_MAX_BUCKETS', 8):
            current_ip = {'ip': '10.0.0.1'}
            with patch.object(ctl, '_client_ip', side_effect=lambda: current_ip['ip']):
                for _i in range(ctl._RATE_MAX_POST):
                    self.assertTrue(ctl._check_rate_limit('post'))
                self.assertFalse(ctl._check_rate_limit('post'))
                for n in range(2, 40):
                    current_ip['ip'] = f'10.0.1.{n}'
                    ctl._check_rate_limit('post')
                    current_ip['ip'] = '10.0.0.1'
                    self.assertFalse(ctl._check_rate_limit('post'), 'active bucket must survive IP rotation')
                    self.assertLessEqual(len(ctl._RATE_BUCKETS), 8)
        ctl._RATE_BUCKETS.clear()

    def test_l3_db_backed_post_quota_is_shared_across_workers(self):
        onb = self.env['alter3d.whatsapp.onboarding'].sudo().create({
            'company_id': self.company_a.id,
            'session_id': self.shared_line.id,
            'recipient_phone': '0552550077',
        })
        limit = onb._POST_MAX_PER_WINDOW
        for _i in range(limit):
            self.assertEqual(onb._consume_post_quota(), onb._POST_QUOTA_OK)
        self.assertEqual(onb._consume_post_quota(), onb._POST_QUOTA_WINDOW_LIMIT)
        self.env.cr.execute(
            "UPDATE alter3d_whatsapp_onboarding SET rate_window_start = now() at time zone 'utc' - interval '61 seconds' WHERE id = %s",
            (onb.id,),
        )
        onb.invalidate_recordset()
        self.assertEqual(onb._consume_post_quota(), onb._POST_QUOTA_OK)

    def test_l3_lifetime_post_ceiling_holds_even_when_every_window_resets(self):
        onb = self.env['alter3d.whatsapp.onboarding'].sudo().create({
            'company_id': self.company_a.id,
            'session_id': self.shared_line.id,
            'recipient_phone': '0552550078',
        })
        for _i in range(onb._POST_MAX_LIFETIME):
            self.assertEqual(onb._consume_post_quota(count_lifetime=True), onb._POST_QUOTA_OK)
            self.env.cr.execute(
                "UPDATE alter3d_whatsapp_onboarding SET rate_window_start = now() at time zone 'utc' - interval '61 seconds' WHERE id = %s",
                (onb.id,),
            )
            onb.invalidate_recordset()
        before = (onb.total_post_count, onb.post_attempt_count)
        for _i in range(3):
            self.assertEqual(onb._consume_post_quota(count_lifetime=True), onb._POST_QUOTA_LIFETIME_LIMIT)
        onb.invalidate_recordset()
        self.assertEqual(onb.total_post_count, onb._POST_MAX_LIFETIME)
        self.assertEqual((onb.total_post_count, onb.post_attempt_count), before)

    def test_l2_typing_helper_never_spends_the_lifetime_ceiling(self):
        onb = self.env['alter3d.whatsapp.onboarding'].sudo().create({
            'company_id': self.company_a.id,
            'session_id': self.shared_line.id,
            'recipient_phone': '0552550079',
        })
        for _i in range(onb._POST_MAX_PER_WINDOW):
            self.assertEqual(onb._consume_post_quota(), onb._POST_QUOTA_OK)
        self.assertEqual(onb._consume_post_quota(), onb._POST_QUOTA_WINDOW_LIMIT)
        onb.invalidate_recordset()
        self.assertEqual(onb.total_post_count, 0)
        self.assertEqual(onb.post_attempt_count, onb._POST_MAX_PER_WINDOW)

    def test_l2_window_refusal_stops_counting_and_keeps_submit_budget(self):
        onb = self.env['alter3d.whatsapp.onboarding'].sudo().create({
            'company_id': self.company_a.id,
            'session_id': self.shared_line.id,
            'recipient_phone': '0552550080',
        })
        for _i in range(onb._POST_MAX_PER_WINDOW):
            self.assertEqual(onb._consume_post_quota(count_lifetime=True), onb._POST_QUOTA_OK)
        for _i in range(3):
            self.assertEqual(onb._consume_post_quota(count_lifetime=True), onb._POST_QUOTA_WINDOW_LIMIT)
        onb.invalidate_recordset()
        self.assertEqual(onb.total_post_count, onb._POST_MAX_PER_WINDOW)
        self.assertEqual(onb.post_attempt_count, onb._POST_MAX_PER_WINDOW)

    # ---- SEC-L7 -------------------------------------------------------------------------------
    def test_l7_line_privacy_domain_keeps_line1_out_of_sudo_scans(self):
        Msg = self.env['alter3d.whatsapp.message']
        self.assertEqual(Msg._line_privacy_domain(), [])
        dom_chahine = self._env_as(self.chahine)['alter3d.whatsapp.message']._line_privacy_domain()
        scanned = Msg.sudo().search([('company_id', '=', self.company_a.id)] + dom_chahine)
        self.assertIn(self.shared_msg.id, scanned.ids)
        self.assertNotIn(self.priv_msg.id, scanned.ids)
        self.assertEqual(self._env_as(self.amine)['alter3d.whatsapp.message']._line_privacy_domain(), [])


@tagged('post_install', '-at_install')
class TestSecAuditWhatsappHttp(HttpCase):
    """SEC-H1 / L3 over real HTTP: /web/content refuses Line 1 media; /bienvenue helper routes honour expiry."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.admin_user = cls.env.ref('base.user_admin')
        cls.settings = cls.env['alter3d.security.settings'].get_settings()
        group_owner = cls.env.ref('alter3d_security.group_alter3d_owner')
        Users = cls.env['res.users'].with_context(no_reset_password=True)
        cls.pw_amine = secrets.token_urlsafe(18)
        cls.pw_chahine = secrets.token_urlsafe(18)
        cls.amine = cls._mk_user(Users, 'Chamil AMINE HTTP', 'sec_http_amine', cls.pw_amine, group_owner)
        cls.chahine = cls._mk_user(Users, 'Cherouat Chahine HTTP', 'sec_http_chahine', cls.pw_chahine, group_owner)
        cls.settings.with_user(cls.admin_user).write({'primary_security_admin_user_id': cls.amine.id})
        cls.priv_line = cls.env['alter3d.whatsapp.session'].create({
            'name': 'SEC HTTP Ligne 1',
            'company_id': cls.company_a.id,
            'line_slot': 'line_1_owner',
            'instance_name': 'sec_http_priv_line',
            'webhook_hmac_secret': 'SEC_HTTP_PRIV_SECRET',
            'is_default': True,
        })
        msg = cls.env['alter3d.whatsapp.message']._create_inbound_message_internal({
            'company_id': cls.company_a.id,
            'session_id': cls.priv_line.id,
            'direction': 'inbound',
            'template_family': 'inbound_reply',
            'recipient_phone': '0661550123',
            'sender_display_name': 'Contact HTTP',
            'rendered_body': 'Photo privée',
            'state': 'received',
            'idempotency_key': 'SEC-HTTP-PRIV-MSG',
        })
        cls.priv_att = cls.env['ir.attachment'].create({
            'name': 'ligne1_http.png',
            'datas': base64.b64encode(b'\x89PNG\r\n\x1a\nsec-http'),
            'mimetype': 'image/png',
            'res_model': 'alter3d.whatsapp.message',
            'res_id': msg.id,
            'company_id': cls.company_a.id,
            'public': False,
        })

    @classmethod
    def _mk_user(cls, Users, name, login, password, group):
        return Users.create({
            'name': name,
            'login': login,
            'password': password,
            'email': f'{login}@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([group.id])],
        })

    def test_h1_web_content_refuses_line1_media_for_non_primary_user(self):
        self.authenticate(self.chahine.login, self.pw_chahine)
        res = self.url_open(f'/web/content/{self.priv_att.id}')
        self.assertIn(res.status_code, (403, 404), '/web/content leaked Line 1 media to a non-primary owner')
        self.assertNotIn(b'sec-http', res.content)
        # /web/image answers with a placeholder on access errors; the private bytes must never be served.
        res = self.url_open(f'/web/image/{self.priv_att.id}')
        self.assertNotIn(b'sec-http', res.content)
        self.authenticate(self.amine.login, self.pw_amine)
        res = self.url_open(f'/web/content/{self.priv_att.id}')
        self.assertEqual(res.status_code, 200)
        self.assertIn(b'sec-http', res.content)

    def test_l3_helper_routes_refuse_expired_and_unknown_tokens(self):
        from datetime import timedelta
        from odoo import fields
        from odoo.addons.alter3d_whatsapp.controllers import whatsapp_onboarding_controller as ctl

        ctl._RATE_BUCKETS.clear()
        shared_line = self.env['alter3d.whatsapp.session'].create({
            'name': 'SEC HTTP Ligne 2',
            'company_id': self.company_a.id,
            'line_slot': 'line_2_partner',
            'instance_name': 'sec_http_shared_line',
            'webhook_hmac_secret': 'SEC_HTTP_SHARED_SECRET',
        })
        expired = self.env['alter3d.whatsapp.onboarding'].sudo().create({
            'company_id': self.company_a.id,
            'session_id': shared_line.id,
            'recipient_phone': '0552550101',
            'state': 'in_progress',
            'expires_at': fields.Datetime.now() - timedelta(hours=1),
        })
        alger = self.env['alter3d.dz.wilaya'].sudo().search([('code', '=', '16')], limit=1)
        self.assertEqual(self.url_open(f'/bienvenue/{expired.token}/communes/{alger.id}').status_code, 410)
        self.assertEqual(
            self.url_open(f'/bienvenue/{expired.token}/transliterate', data={'raw_name': 'محمد'}).status_code, 410,
        )
        self.assertEqual(self.url_open(f'/bienvenue/{"A" * 32}/communes/{alger.id}').status_code, 404)

        live = self.env['alter3d.whatsapp.onboarding'].sudo().create({
            'company_id': self.company_a.id,
            'session_id': shared_line.id,
            'recipient_phone': '0552550102',
            'state': 'in_progress',
        })
        codes = [
            self.url_open(f'/bienvenue/{live.token}/transliterate', data={'raw_name': 'محمد'}).status_code
            for _i in range(live._POST_MAX_PER_WINDOW + 1)
        ]
        self.assertEqual(codes[:-1], [200] * live._POST_MAX_PER_WINDOW)
        self.assertEqual(codes[-1], 429)
        ctl._RATE_BUCKETS.clear()

    def test_l3_db_ceiling_returns_429_even_when_the_in_memory_bucket_is_cleared(self):
        from odoo.addons.alter3d_whatsapp.controllers import whatsapp_onboarding_controller as ctl

        shared_line = self.env['alter3d.whatsapp.session'].create({
            'name': 'R2 HTTP Ligne 2',
            'company_id': self.company_a.id,
            'line_slot': 'line_2_partner',
            'instance_name': 'r2_http_shared_line',
            'webhook_hmac_secret': 'R2_HTTP_SHARED_SECRET',
        })
        live = self.env['alter3d.whatsapp.onboarding'].sudo().create({
            'company_id': self.company_a.id,
            'session_id': shared_line.id,
            'recipient_phone': '0552550103',
            'state': 'in_progress',
        })
        self.env.cr.execute(
            "UPDATE alter3d_whatsapp_onboarding SET post_attempt_count = %s, "
            "rate_window_start = now() at time zone 'utc' WHERE id = %s",
            (live._POST_MAX_PER_WINDOW, live.id),
        )
        live.invalidate_recordset()
        for _second_worker in range(3):
            ctl._RATE_BUCKETS.clear()
            res = self.url_open(f'/bienvenue/{live.token}/transliterate', data={'raw_name': 'محمد'})
            self.assertEqual(res.status_code, 429)
        ctl._RATE_BUCKETS.clear()

    def test_l2_exhausted_submit_budget_locks_submit_but_not_the_typing_helper(self):
        import re as _re

        from odoo.addons.alter3d_whatsapp.controllers import whatsapp_onboarding_controller as ctl

        ctl._RATE_BUCKETS.clear()
        shared_line = self.env['alter3d.whatsapp.session'].create({
            'name': 'L2 HTTP Ligne 2',
            'company_id': self.company_a.id,
            'line_slot': 'line_2_partner',
            'instance_name': 'l2_http_shared_line',
            'webhook_hmac_secret': 'L2_HTTP_SHARED_SECRET',
        })
        live = self.env['alter3d.whatsapp.onboarding'].sudo().create({
            'company_id': self.company_a.id,
            'session_id': shared_line.id,
            'recipient_phone': '0552550104',
            'state': 'in_progress',
        })
        sheet = self.url_open(f'/bienvenue/{live.token}')
        self.assertEqual(sheet.status_code, 200)
        csrf_match = _re.search(r'name="csrf_token"\s+value="([^"]+)"', sheet.text) or _re.search(
            r'csrfToken\s*=\s*"([^"]+)"', sheet.text
        )
        csrf_tok = csrf_match.group(1) if csrf_match else ''
        self.env.cr.execute(
            'UPDATE alter3d_whatsapp_onboarding SET total_post_count = %s WHERE id = %s',
            (live._POST_MAX_LIFETIME, live.id),
        )
        live.invalidate_recordset()

        helper = self.url_open(f'/bienvenue/{live.token}/transliterate', data={'raw_name': 'محمد'})
        self.assertEqual(helper.status_code, 200)

        submit_json = self.url_open(
            f'/bienvenue/{live.token}/submit',
            data={'csrf_token': csrf_tok, 'response_format': 'json', 'raw_name_input': 'x'},
        )
        self.assertEqual(submit_json.status_code, 429)
        lock_msg = 'Ce lien a atteint le nombre maximal d’envois. Demandez un nouveau lien sur WhatsApp.'
        self.assertEqual(json.loads(submit_json.text)['error'], lock_msg)
        self.assertNotIn('une minute', submit_json.text)

        submit_html = self.url_open(f'/bienvenue/{live.token}/submit', data={'csrf_token': csrf_tok})
        self.assertEqual(submit_html.status_code, 429)
        self.assertIn('Lien verrouillé', submit_html.text)
        self.assertNotIn('Réessayez dans une minute', submit_html.text)
        live.invalidate_recordset()
        self.assertEqual(live.total_post_count, live._POST_MAX_LIFETIME)
        ctl._RATE_BUCKETS.clear()
