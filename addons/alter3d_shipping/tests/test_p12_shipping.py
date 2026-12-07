import base64

from odoo import Command, api
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.service.model import call_kw
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.alter3d_security.tests.common_rc import (
    assert_company_validator_reflection,
    assert_no_sentinel_leak,
    assert_refused,
    assert_state_forge_refused,
    assert_state_unchanged,
    assert_two_company_isolation,
)


@tagged('post_install', '-at_install')
class TestPhase12Shipping(TransactionCase):
    """Phase 12 (P12-01..P12-07, INT-01, R-20, 58 Wilayas, COD, RC-1..RC-9) test suite."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.company_b = cls.env.ref('alter3d_core.company_alter_candle_synthetic')
        cls.admin_user = cls.env.ref('base.user_admin')
        cls.settings = cls.env['alter3d.security.settings'].get_settings()

        for co in (cls.company_a, cls.company_b):
            if hasattr(co, '_alter3d_chart_ref') and not co._alter3d_chart_ref('l10n_dz_411'):
                cls.env['account.chart.template'].try_loading('dz', company=co, install_demo=False)
            if hasattr(co, '_alter3d_apply_scf_fixups'):
                co._alter3d_apply_scf_fixups()
            if hasattr(co, '_alter3d_ensure_custody_journals'):
                co._alter3d_ensure_custody_journals()

        cls.group_owner = cls.env.ref('alter3d_security.group_alter3d_owner')
        cls.group_manager = cls.env.ref('alter3d_security.group_alter3d_manager')
        cls.group_shipping = cls.env.ref('alter3d_security.group_alter3d_shipping')
        cls.group_sales = cls.env.ref('alter3d_security.group_alter3d_sales')
        cls.group_finance = cls.env.ref('alter3d_security.group_alter3d_finance')
        cls.group_operator = cls.env.ref('alter3d_security.group_alter3d_printer_operator')

        Users = cls.env['res.users']
        cls.owner_a = Users.create({
            'name': 'P12 Owner A',
            'login': 'p12_owner_a',
            'email': 'p12.owner.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_b = Users.create({
            'name': 'P12 Owner B',
            'login': 'p12_owner_b',
            'email': 'p12.owner.b@synthetic.alter3d.local',
            'company_id': cls.company_b.id,
            'company_ids': [Command.set([cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_dual = Users.create({
            'name': 'P12 Owner Dual',
            'login': 'p12_owner_dual',
            'email': 'p12.owner.dual@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id, cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.shipping_a = Users.create({
            'name': 'P12 Shipping A',
            'login': 'p12_shipping_a',
            'email': 'p12.shipping.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_shipping.id])],
        })
        cls.sales_a = Users.create({
            'name': 'P12 Sales A',
            'login': 'p12_sales_a',
            'email': 'p12.sales.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_sales.id])],
        })
        cls.finance_a = Users.create({
            'name': 'P12 Finance A',
            'login': 'p12_finance_a',
            'email': 'p12.finance.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_finance.id])],
        })
        cls.operator_a = Users.create({
            'name': 'P12 Operator A',
            'login': 'p12_operator_a',
            'email': 'p12.operator.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_operator.id])],
        })

        cls.settings.with_user(cls.admin_user).write({
            'primary_security_admin_user_id': cls.owner_a.id,
        })

        cls.customer_a = cls.env['res.partner'].with_company(cls.company_a.id).create({
            'name': 'Client Oran Synthétique',
            'company_id': cls.company_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0551122334',
            'street': '14 Boulevard Millénium, Oran',
        })
        cls.customer_b = cls.env['res.partner'].with_company(cls.company_b.id).create({
            'name': 'Client Candle Alger Synthétique',
            'company_id': cls.company_b.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0661223344',
            'street': '8 Rue Didouche Mourad, Alger',
        })

        cls.wilaya_16 = cls.env.ref('alter3d_shipping.dz_wilaya_16')
        cls.wilaya_31 = cls.env.ref('alter3d_shipping.dz_wilaya_31')
        cls.wilaya_50 = cls.env.ref('alter3d_shipping.dz_wilaya_50')
        cls.commune_bez = cls.env.ref('alter3d_shipping.dz_commune_16_bab_ezzouar')
        cls.commune_oran = cls.env.ref('alter3d_shipping.dz_commune_31_oran')
        cls.commune_bbm = cls.env.ref('alter3d_shipping.dz_commune_50_bbm')

        owner_env_a = api.Environment(cls.env.cr, cls.owner_a.id, {'allowed_company_ids': [cls.company_a.id]})
        cls.yalidine_a = owner_env_a['alter3d.courier.account'].with_company(cls.company_a.id).create({
            'name': 'Yalidine Alter 3D (Sim)',
            'company_id': cls.company_a.id,
            'courier_code': 'yalidine',
            'is_default': True,
        })
        cls.yalidine_a.action_seed_58_wilaya_tariffs()

        cls.zr_a = owner_env_a['alter3d.courier.account'].with_company(cls.company_a.id).create({
            'name': 'ZR Express Alter 3D (Sim)',
            'company_id': cls.company_a.id,
            'courier_code': 'zr_express',
        })
        cls.ecom_a = owner_env_a['alter3d.courier.account'].with_company(cls.company_a.id).create({
            'name': 'Ecom Delivery Alter 3D (Sim)',
            'company_id': cls.company_a.id,
            'courier_code': 'ecom_delivery',
        })

        owner_env_b = api.Environment(cls.env.cr, cls.owner_b.id, {'allowed_company_ids': [cls.company_b.id]})
        cls.yalidine_b = owner_env_b['alter3d.courier.account'].with_company(cls.company_b.id).create({
            'name': 'Yalidine Alter Candle (Sim)',
            'company_id': cls.company_b.id,
            'courier_code': 'yalidine',
            'is_default': True,
        })

    def _as_user(self, user, company=None):
        co = company or user.company_id
        return api.Environment(self.env.cr, user.id, {'allowed_company_ids': [co.id]})

    def test_01_58_wilayas_tariffs_stopdesk_vs_home_and_modular_couriers(self):
        """P12-01..P12-05 & INT-01: 58 wilayas, Home vs Stop-Desk tariffs, Yalidine + ZR + Ecom simulation."""
        self.assertEqual(self.env['alter3d.dz.wilaya'].search_count([]), 58)
        self.assertEqual(self.yalidine_a.transport_mode, 'simulation')
        self.assertEqual(len(self.yalidine_a.tariff_ids), 58)

        ship_env = self._as_user(self.shipping_a, self.company_a)
        # Stop-Desk Oran (Wilaya 31): stop_desk fee 400 DA vs Home fee 650 DA
        shp_sd = ship_env['alter3d.shipment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'courier_account_id': self.yalidine_a.id,
            'partner_id': self.customer_a.id,
            'recipient_name': 'Karim Oran',
            'recipient_phone': '0551122334',
            'delivery_type': 'stop_desk',
            'wilaya_id': self.wilaya_31.id,
            'commune_id': self.commune_oran.id,
            'order_product_amount_dzd': 3500.0,
            'is_cod': True,
        })
        self.assertEqual(shp_sd.shipping_fee_dzd, 400.0)
        self.assertEqual(shp_sd.cod_expected_dzd, 3900.0)
        self.assertEqual(shp_sd.stop_desk_code, 'YAL-31-ORN')

        shp_sd.action_book_shipment()
        self.assertEqual(shp_sd.state, 'booked')
        self.assertTrue(shp_sd.tracking_number.startswith('YAL-31-'))
        self.assertTrue(shp_sd.has_bordereau)
        self.assertFalse(shp_sd.bordereau_attachment_id.public)
        pdf_raw = base64.b64decode(shp_sd.bordereau_attachment_id.sudo().datas)
        self.assertTrue(pdf_raw.startswith(b'%PDF-1.4'))

        # Home delivery without street address must refuse and leave state unchanged (RC-5)
        shp_bad_home = ship_env['alter3d.shipment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'courier_account_id': self.yalidine_a.id,
            'partner_id': self.customer_a.id,
            'recipient_name': 'Amel Alger',
            'recipient_phone': '0551122334',
            'delivery_type': 'home',
            'wilaya_id': self.wilaya_16.id,
            'street_address': '',
            'order_product_amount_dzd': 2000.0,
        })
        assert_state_unchanged(
            self,
            self.env,
            ['alter3d.shipment', 'alter3d.shipment.event', 'ir.attachment'],
            shp_bad_home.action_book_shipment,
        )
        self.assertEqual(shp_bad_home.state, 'draft')

        # Stop-Desk on remote Wilaya 50 (has_stop_desk=False) must refuse (RC-5)
        shp_bad_sd = ship_env['alter3d.shipment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'courier_account_id': self.yalidine_a.id,
            'partner_id': self.customer_a.id,
            'recipient_name': 'Client BBM',
            'recipient_phone': '0551122334',
            'delivery_type': 'stop_desk',
            'wilaya_id': self.wilaya_50.id,
            'commune_id': self.commune_bbm.id,
            'order_product_amount_dzd': 2000.0,
        })
        assert_state_unchanged(
            self,
            self.env,
            ['alter3d.shipment', 'alter3d.shipment.event', 'ir.attachment'],
            shp_bad_sd.action_book_shipment,
        )

        # Modular ZR Express & Ecom Delivery adapters book cleanly in simulation mode
        for acc, prefix in ((self.zr_a, 'ZRE-16-'), (self.ecom_a, 'ECM-16-')):
            shp = ship_env['alter3d.shipment'].with_company(self.company_a.id).create({
                'company_id': self.company_a.id,
                'courier_account_id': acc.id,
                'partner_id': self.customer_a.id,
                'recipient_name': 'Modular Courier Client',
                'recipient_phone': '0551122334',
                'delivery_type': 'home',
                'wilaya_id': self.wilaya_16.id,
                'street_address': '12 Rue Didouche, Alger',
                'order_product_amount_dzd': 4000.0,
            })
            shp.action_book_shipment()
            self.assertEqual(shp.state, 'booked')
            self.assertTrue(shp.tracking_number.startswith(prefix))
            self.assertTrue(shp.has_bordereau)

    def test_02_r20_auto_lookup_before_retry_prevents_duplicate_bordereau_and_manual_override(self):
        """R-20: 3s internet hiccup enters booking_unknown; retry runs Auto-Lookup with zero duplicate bordereaux."""
        ship_env = self._as_user(self.shipping_a, self.company_a)
        shp = ship_env['alter3d.shipment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'courier_account_id': self.yalidine_a.id,
            'partner_id': self.customer_a.id,
            'recipient_name': 'Nadia Bab Ezzouar',
            'recipient_phone': '0559988776',
            'delivery_type': 'stop_desk',
            'wilaya_id': self.wilaya_16.id,
            'commune_id': self.commune_bez.id,
            'order_product_amount_dzd': 5000.0,
            'simulation_fault_mode': 'timeout_after_remote_create',
        })

        # Step 1: Transient hiccup after remote parcel creation -> enters booking_unknown cleanly
        shp.action_book_shipment()
        self.assertEqual(shp.state, 'booking_unknown')
        self.assertFalse(shp.has_bordereau)
        idem_first = shp.idempotency_key
        self.assertTrue(idem_first)

        # Step 2: 1-Click Retry runs R-20 Auto-Lookup FIRST and recovers exact remote parcel
        shp.action_retry_booking()
        self.assertEqual(shp.state, 'booked')
        self.assertEqual(shp.idempotency_key, idem_first)
        self.assertEqual(shp.tracking_source, 'auto_lookup_recovery')
        self.assertTrue(shp.has_bordereau)
        first_trk = shp.tracking_number
        first_att_id = shp.bordereau_attachment_id.id

        # Step 3: Repeated booking / retry calls are strictly idempotent (zero duplicate attachments/events)
        shp.action_book_shipment()
        shp.action_retry_booking()
        self.assertEqual(shp.tracking_number, first_trk)
        self.assertEqual(shp.bordereau_attachment_id.id, first_att_id)
        att_count = self.env['ir.attachment'].sudo().search_count([
            ('res_model', '=', 'alter3d.shipment'),
            ('res_id', '=', shp.id),
        ])
        self.assertEqual(att_count, 1)

        # Step 4: R-20 1-click manual tracking override when booked via courier web portal
        shp_manual = ship_env['alter3d.shipment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'courier_account_id': self.yalidine_a.id,
            'partner_id': self.customer_a.id,
            'recipient_name': 'Yacine Oran',
            'recipient_phone': '0551122334',
            'delivery_type': 'home',
            'wilaya_id': self.wilaya_31.id,
            'street_address': '22 Hai El Yasmine, Oran',
            'order_product_amount_dzd': 2500.0,
        })
        wiz = ship_env['alter3d.shipment.manual.tracking.wizard'].create({
            'shipment_id': shp_manual.id,
            'tracking_number': 'yal-portal-7788',
        })
        wiz.action_apply_manual_tracking()
        self.assertEqual(shp_manual.state, 'booked')
        self.assertEqual(shp_manual.tracking_number, 'YAL-PORTAL-7788')
        self.assertEqual(shp_manual.tracking_source, 'manual')

    def test_03_tracking_sync_cod_mismatch_hold_and_owner_finance_adjustment(self):
        """P12-06, P12-07 & R-20: Tracking checkpoints, COD mismatch hold, and 1-click fee/retour settlement."""
        ship_env = self._as_user(self.shipping_a, self.company_a)
        fin_env = self._as_user(self.finance_a, self.company_a)
        sales_env = self._as_user(self.sales_a, self.company_a)

        shp = ship_env['alter3d.shipment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'courier_account_id': self.yalidine_a.id,
            'partner_id': self.customer_a.id,
            'recipient_name': 'Client COD Alger',
            'recipient_phone': '0554433221',
            'delivery_type': 'home',
            'wilaya_id': self.wilaya_16.id,
            'street_address': '5 Rue Hassiba Ben Bouali, Alger',
            'order_product_amount_dzd': 6000.0,
            'is_cod': True,
        })
        # 6000 product + 450 home shipping = 6450 DA expected COD
        self.assertEqual(shp.cod_expected_dzd, 6450.0)
        shp.action_book_shipment()

        # Sync tracking -> in_transit -> undelivered_attempt -> delivered (stops reminders)
        shp.action_set_simulated_tracking_stage('in_transit')
        shp.action_sync_tracking()
        self.assertEqual(shp.state, 'in_transit')

        shp.action_set_simulated_tracking_stage('undelivered_attempt')
        shp.action_sync_tracking()
        self.assertEqual(shp.undelivered_days_logged, 1)
        self.assertFalse(shp.stop_undelivered_reminders)

        shp.action_set_simulated_tracking_stage('delivered')
        shp.action_sync_tracking()
        self.assertEqual(shp.state, 'delivered')
        self.assertTrue(shp.stop_undelivered_reminders)

        # Sales and Shipping are refused from reconciling COD (Owner/Finance only)
        with self.assertRaises(AccessError):
            sales_env['alter3d.shipment'].browse(shp.id).action_record_cod_remittance(6450.0)
        with self.assertRaises(AccessError):
            ship_env['alter3d.shipment'].browse(shp.id).action_record_cod_remittance(6450.0)

        # Courier reports 6300 DA instead of 6450 DA -> automatic mismatch_hold!
        fin_shp = fin_env['alter3d.shipment'].browse(shp.id)
        fin_shp.action_record_cod_remittance(
            collected_dzd=6300.0,
            courier_fee_dzd=450.0,
            cod_fee_dzd=65.0,
            payout_ref='YAL-PAYOUT-001',
        )
        self.assertEqual(shp.cod_reconciliation_state, 'mismatch_hold')
        self.assertEqual(shp.cod_variance_dzd, -150.0)

        # Finance / Owner resolves COD fee adjustment in 1 click and posts balanced GL entry
        fin_shp.action_adjust_cod_or_retour_fee(
            adjustment_note='Approved courier COD fee difference',
            adjusted_cod_fee_dzd=65.0,
            post_settlement_entry=True,
        )
        self.assertEqual(shp.cod_reconciliation_state, 'reconciled')
        self.assertTrue(shp.cod_settlement_move_id)
        self.assertEqual(shp.cod_settlement_move_id.state, 'posted')

    def test_04_rc4_zero_secret_leak_isolation_cost_privacy_and_rpc_guards(self):
        """RC-1..RC-9: Secret masking, zero leak on error, 2-company isolation, cost hiding & call_kw guards."""
        owner_env = self._as_user(self.owner_a, self.company_a)
        sales_env = self._as_user(self.sales_a, self.company_a)
        op_env = self._as_user(self.operator_a, self.company_a)

        sentinel_id = 'YAL_MERCHANT_SECRET_ID_998877'
        sentinel_tok = 'YAL_SUPER_SECRET_BEARER_TOKEN_445566'
        sentinel_hook = 'YAL_WEBHOOK_SIGNING_SECRET_112233'
        sentinel_phone = '0557788991'

        acc_owner = owner_env['alter3d.courier.account'].browse(self.yalidine_a.id)
        acc_owner.write({
            'api_id_secret': sentinel_id,
            'api_token_secret': sentinel_tok,
            'webhook_secret': sentinel_hook,
        })

        # Even Owner read(), search_read(), web_search_read() mask raw secret bytes & export_data() refuses!
        owner_read = acc_owner.read(['api_id_secret', 'api_token_secret', 'webhook_secret', 'api_token_masked'])[0]
        self.assertNotIn(sentinel_id, str(owner_read))
        self.assertNotIn(sentinel_tok, str(owner_read))
        self.assertNotIn(sentinel_hook, str(owner_read))
        self.assertTrue(owner_read['api_token_masked'].startswith('••••'))

        OwnerAcc = owner_env['alter3d.courier.account'].with_company(self.company_a.id)
        owner_sr = OwnerAcc.search_read(
            [('id', '=', self.yalidine_a.id)],
            ['api_id_secret', 'api_token_secret', 'webhook_secret'],
        )
        self.assertEqual(len(owner_sr), 1)
        for sent in (sentinel_id, sentinel_tok, sentinel_hook):
            self.assertNotIn(sent, str(owner_sr))
        for sf in ('api_id_secret', 'api_token_secret', 'webhook_secret'):
            self.assertTrue(owner_sr[0][sf].startswith('••••'))

        owner_wsr = OwnerAcc.web_search_read(
            domain=[('id', '=', self.yalidine_a.id)],
            specification={'api_id_secret': {}, 'api_token_secret': {}, 'webhook_secret': {}},
        )
        for sent in (sentinel_id, sentinel_tok, sentinel_hook):
            self.assertNotIn(sent, str(owner_wsr))

        for sf in ('api_id_secret', 'api_token_secret', 'webhook_secret'):
            with self.assertRaises(AccessError):
                acc_owner.export_data([sf])

        # Sales & Operator with forged install_mode=True context cannot read/filter/group secrets or shipping costs
        for actor_env in (sales_env, op_env):
            with self.assertRaises(AccessError):
                call_kw(
                    actor_env['alter3d.courier.account'],
                    'read',
                    [[self.yalidine_a.id], ['api_token_secret']],
                    {'context': {'install_mode': True}},
                )
            fg = call_kw(
                actor_env['alter3d.courier.account'],
                'fields_get',
                [['api_token_secret']],
                {'context': {'install_mode': True}},
            )
            self.assertNotIn('api_token_secret', fg)
            with self.assertRaises(AccessError):
                call_kw(
                    actor_env['alter3d.courier.account'],
                    'search',
                    [[('api_token_secret', 'ilike', 'YAL')]],
                    {'context': {'install_mode': True}},
                )
            # Private credential helper is blocked over RPC
            with self.assertRaises(AccessError):
                call_kw(actor_env['alter3d.courier.account'], '_get_raw_credentials', [[self.yalidine_a.id]], {})

        # RC-4: Trigger adapter 401 failure containing raw secrets & verify zero leakage in exc/logs/chatter
        shp_probe = owner_env['alter3d.shipment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'courier_account_id': self.yalidine_a.id,
            'partner_id': self.customer_a.id,
            'recipient_name': 'Probe Recipient',
            'recipient_phone': sentinel_phone,
            'delivery_type': 'home',
            'wilaya_id': self.wilaya_16.id,
            'street_address': '10 Rue Probe, Alger',
            'order_product_amount_dzd': 1500.0,
            'simulation_fault_mode': 'auth_error_leak_probe',
        })
        assert_no_sentinel_leak(
            self,
            self.env,
            [sentinel_id, sentinel_tok, sentinel_phone],
            shp_probe.action_book_shipment,
        )

        # RC-2: Forged state & private token writes refused
        assert_state_forge_refused(self, sales_env, 'alter3d.shipment', shp_probe)
        assert_refused(self, sales_env['alter3d.shipment.event'].create, {
            'company_id': self.company_a.id,
            'shipment_id': shp_probe.id,
            'event_key': 'FORGED',
            'event_type': 'delivered',
            'status_label': 'Forged',
        })

        # Cost privacy on shipment internal packaging / net impact fields
        with self.assertRaises(AccessError):
            call_kw(
                sales_env['alter3d.shipment'],
                'read',
                [[shp_probe.id], ['internal_packaging_cost_dzd']],
                {'context': {'install_mode': True}},
            )

        # RC-3: Strict 2-company isolation across Alter 3D Print and Alter Candle
        owner_b_env = self._as_user(self.owner_b, self.company_b)
        shp_b = owner_b_env['alter3d.shipment'].with_company(self.company_b.id).create({
            'company_id': self.company_b.id,
            'courier_account_id': self.yalidine_b.id,
            'partner_id': self.customer_b.id,
            'recipient_name': 'Client Candle B',
            'recipient_phone': '0661223344',
            'delivery_type': 'home',
            'wilaya_id': self.wilaya_16.id,
            'street_address': '8 Rue Didouche, Alger',
            'order_product_amount_dzd': 2200.0,
        })
        assert_two_company_isolation(
            self,
            'alter3d.shipment',
            shp_probe,
            shp_b,
            {'only_a': self.owner_a, 'only_b': self.owner_b, 'dual': self.owner_dual},
            self.company_a,
            self.company_b,
        )

        # RC-9 reflection & UI view rendering across roles
        assert_company_validator_reflection(
            self,
            self.env,
            model_prefixes=('alter3d.courier', 'alter3d.shipment'),
        )
        for user in (self.owner_a, self.shipping_a, self.sales_a, self.finance_a):
            u_env = self._as_user(user, self.company_a)
            views = u_env['alter3d.shipment'].get_views([(False, 'list'), (False, 'form')])
            self.assertEqual(set(views['views']), {'list', 'form'})

    def test_05_yalidine_cod_remaining_balance_sync_to_devis_and_mismatch_hold(self):
        """Pic 9: Upfront paid vs 50% COD balance sync into sale.order & mismatch hold when courier collects wrong COD."""
        owner_env = self._as_user(self.owner_a, self.company_a)
        ship_env = self._as_user(self.shipping_a, self.company_a)
        sales_env = self._as_user(self.sales_a, self.company_a)

        svc = owner_env['product.product'].with_company(self.company_a.id).create({
            'name': 'Custom Functional Housing (Pic 9)',
            'type': 'service',
            'company_id': self.company_a.id,
            'list_price': 10000.0,
        })

        # Case A: 100% paid upfront on Devis -> courier only collects shipping fee -> NO duplicate payment created
        so_full = sales_env['sale.order'].with_company(self.company_a.id).create({
            'partner_id': self.customer_a.id,
            'company_id': self.company_a.id,
            'alter3d_wilaya_id': self.wilaya_16.id,
            'alter3d_delivery_type': 'home',
            'order_line': [Command.create({'product_id': svc.id, 'product_uom_qty': 1.0, 'price_unit': 10000.0})],
        })
        sales_env['sale.order'].browse(so_full.id).action_confirm()
        upfront_full = sales_env['alter3d.sale.payment'].with_company(self.company_a.id).create({
            'order_id': so_full.id,
            'kind': 'balance',
            'method': 'cash',
            'amount': 10000.0,
            'reference': 'CASH-FULL-1',
        })
        owner_env['alter3d.sale.payment'].browse(upfront_full.id).action_owner_verify()
        self.assertAlmostEqual(so_full.alter3d_balance_due, 0.0, places=2)

        shp_full = ship_env['alter3d.shipment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'courier_account_id': self.yalidine_a.id,
            'sale_order_id': so_full.id,
            'partner_id': self.customer_a.id,
            'recipient_name': self.customer_a.name,
            'recipient_phone': '0551122334',
            'delivery_type': 'home',
            'wilaya_id': self.wilaya_16.id,
            'street_address': '14 Bd Millenium, Oran',
            'order_product_amount_dzd': 0.0,
            'shipping_fee_dzd': 450.0,
            'is_cod': True,
        })
        shp_full.action_book_shipment()
        shp_full.action_set_simulated_tracking_stage('delivered')
        shp_full.action_sync_tracking()
        self.assertEqual(shp_full.cod_amount_match_state, 'paid_upfront')
        self.assertEqual(len(so_full.alter3d_payment_ids), 1)

        # Case B: 50% deposit upfront (5,000 DA) + Yalidine COD collects remaining 5,000 DA + 450 DA shipping = 5,450 DA
        so_half = sales_env['sale.order'].with_company(self.company_a.id).create({
            'partner_id': self.customer_a.id,
            'company_id': self.company_a.id,
            'alter3d_wilaya_id': self.wilaya_16.id,
            'alter3d_delivery_type': 'home',
            'order_line': [Command.create({'product_id': svc.id, 'product_uom_qty': 1.0, 'price_unit': 10000.0})],
        })
        sales_env['sale.order'].browse(so_half.id).action_confirm()
        dep_pay = sales_env['alter3d.sale.payment'].with_company(self.company_a.id).create({
            'order_id': so_half.id,
            'kind': 'deposit',
            'method': 'baridimob',
            'amount': 5000.0,
            'reference': 'BMOB-DEP-1',
        })
        owner_env['alter3d.sale.payment'].browse(dep_pay.id).action_owner_verify()
        self.assertAlmostEqual(so_half.alter3d_balance_due, 5000.0, places=2)

        shp_half = ship_env['alter3d.shipment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'courier_account_id': self.yalidine_a.id,
            'sale_order_id': so_half.id,
            'partner_id': self.customer_a.id,
            'recipient_name': self.customer_a.name,
            'recipient_phone': '0551122334',
            'delivery_type': 'home',
            'wilaya_id': self.wilaya_16.id,
            'street_address': '14 Bd Millenium, Oran',
            'order_product_amount_dzd': 5000.0,
            'shipping_fee_dzd': 450.0,
            'is_cod': True,
        })
        self.assertAlmostEqual(shp_half.cod_expected_dzd, 5450.0, places=2)
        shp_half.action_book_shipment()
        shp_half.action_set_simulated_tracking_stage('delivered')
        shp_half.action_sync_tracking()
        self.assertEqual(shp_half.cod_amount_match_state, 'exact_match')
        cod_pay = shp_half.cod_sale_payment_id
        self.assertTrue(cod_pay)
        self.assertEqual(cod_pay.method, 'courier_cod')
        self.assertEqual(cod_pay.state, 'draft')
        self.assertAlmostEqual(cod_pay.amount, 5000.0, places=2)
        self.assertAlmostEqual(cod_pay.courier_collected_dzd, 5450.0, places=2)
        self.assertEqual(cod_pay.shipment_id.id, shp_half.id)

        # Owner records remittance & verifies Devis payment in 1 step -> idempotent (no duplicate) & balance hits 0
        owner_env['alter3d.shipment'].browse(shp_half.id).action_record_cod_remittance(
            collected_dzd=5450.0,
            courier_fee_dzd=450.0,
            verify_devis_payment=True,
        )
        so_half.invalidate_recordset(['alter3d_paid_amount', 'alter3d_balance_due'])
        self.assertEqual(len(so_half.alter3d_payment_ids), 2)
        self.assertEqual(cod_pay.state, 'verified')
        self.assertAlmostEqual(so_half.alter3d_balance_due, 0.0, places=2)
        self.assertEqual(shp_half.cod_amount_match_state, 'exact_match')

        # Case C: Mismatched short COD collected -> mismatch_hold & draft payment never auto-verified
        so_short = sales_env['sale.order'].with_company(self.company_a.id).create({
            'partner_id': self.customer_a.id,
            'company_id': self.company_a.id,
            'alter3d_wilaya_id': self.wilaya_16.id,
            'alter3d_delivery_type': 'home',
            'order_line': [Command.create({'product_id': svc.id, 'product_uom_qty': 1.0, 'price_unit': 8000.0})],
        })
        sales_env['sale.order'].browse(so_short.id).action_confirm()
        shp_short = ship_env['alter3d.shipment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'courier_account_id': self.yalidine_a.id,
            'sale_order_id': so_short.id,
            'partner_id': self.customer_a.id,
            'recipient_name': self.customer_a.name,
            'recipient_phone': '0551122334',
            'delivery_type': 'home',
            'wilaya_id': self.wilaya_16.id,
            'street_address': '14 Bd Millenium, Oran',
            'order_product_amount_dzd': 8000.0,
            'shipping_fee_dzd': 450.0,
            'is_cod': True,
            'simulated_cod_collected_dzd': 7950.0,
        })
        shp_short.action_book_shipment()
        shp_short.action_set_simulated_tracking_stage('delivered')
        shp_short.action_sync_tracking()
        self.assertEqual(shp_short.cod_amount_match_state, 'mismatch')
        self.assertEqual(shp_short.cod_reconciliation_state, 'mismatch_hold')
        self.assertEqual(shp_short.cod_sale_payment_id.state, 'draft')
        self.assertAlmostEqual(shp_short.cod_sale_payment_id.amount, 7500.0, places=2)
        self.assertAlmostEqual(shp_short.cod_variance_dzd, -500.0, places=2)

    def test_06_cod_verified_immutability_yalidine_parcel_error_amount_cap_and_dup_guard(self):
        """High #1, High #3 & Medium #6: verified payment immutability, /parcels/ outage safety, amount_total cap & SO dup guard."""
        from unittest.mock import patch
        from odoo.addons.alter3d_shipping.models.courier_adapter import TransientCourierHiccup, YalidineCourierAdapter

        owner_env = self._as_user(self.owner_a, self.company_a)
        ship_env = self._as_user(self.shipping_a, self.company_a)
        sales_env = self._as_user(self.sales_a, self.company_a)

        svc = owner_env['product.product'].with_company(self.company_a.id).create({
            'name': 'Regression COD Fixture (P12)',
            'type': 'service',
            'company_id': self.company_a.id,
            'list_price': 6000.0,
            'taxes_id': [Command.clear()],
        })
        so = sales_env['sale.order'].with_company(self.company_a.id).create({
            'partner_id': self.customer_a.id,
            'company_id': self.company_a.id,
            'alter3d_wilaya_id': self.wilaya_16.id,
            'alter3d_delivery_type': 'home',
            'order_line': [Command.create({'product_id': svc.id, 'product_uom_qty': 1.0, 'price_unit': 6000.0, 'tax_ids': [Command.clear()]})],
        })
        sales_env['sale.order'].browse(so.id).action_confirm()

        # 1. amount_total cap rejects product COD exceeding order total
        with self.assertRaises(ValidationError):
            ship_env['alter3d.shipment'].with_company(self.company_a.id).create({
                'company_id': self.company_a.id,
                'courier_account_id': self.yalidine_a.id,
                'sale_order_id': so.id,
                'partner_id': self.customer_a.id,
                'recipient_name': self.customer_a.name,
                'recipient_phone': '0551122334',
                'delivery_type': 'home',
                'wilaya_id': self.wilaya_16.id,
                'street_address': '14 Bd Millenium, Oran',
                'order_product_amount_dzd': 6500.0,
                'is_cod': True,
            })

        # 2. action_create_alter3d_shipment repeat click returns existing active shipment instead of creating a duplicate
        act1 = sales_env['sale.order'].browse(so.id).action_create_alter3d_shipment()
        act2 = sales_env['sale.order'].browse(so.id).action_create_alter3d_shipment()
        self.assertEqual(act1['res_id'], act2['res_id'])
        self.assertEqual(len(so.alter3d_shipment_ids), 1)
        shp = owner_env['alter3d.shipment'].browse(act1['res_id'])
        shp.action_book_shipment()

        # 3. Yalidine /parcels/ error omits cod_collected_dzd and never triggers false mismatch_hold on delivered sync
        adapter = YalidineCourierAdapter(self.yalidine_a)

        def _mock_http(method, url, headers, payload=None, timeout=12):
            if '/histories/' in url:
                return {'data': [{'status': 'Livré', 'date_status': '2026-11-29 11:00:00'}]}
            if '/parcels/' in url:
                raise TransientCourierHiccup('Simulated Yalidine /parcels/ 502 outage')
            return {}

        with patch.object(YalidineCourierAdapter, '_http_json', side_effect=_mock_http):
            events = adapter._live_fetch_tracking(shp, {'api_id': 'x', 'api_token': 'y'})
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]['event_type'], 'delivered')
        self.assertNotIn('cod_collected_dzd', events[0])

        with patch.object(YalidineCourierAdapter, 'fetch_tracking_events', return_value=events):
            ship_env['alter3d.shipment'].browse(shp.id).action_sync_tracking()
        self.assertEqual(shp.state, 'delivered')
        self.assertEqual(shp.cod_reconciliation_state, 'pending_collection')
        self.assertEqual(shp.cod_amount_match_state, 'pending')

        # 4. Verified payment immutability: exact remittance verifies payment; subsequent retries & mismatch must NOT raise AccessError
        expected = shp.cod_expected_dzd
        shp.action_record_cod_remittance(collected_dzd=expected, courier_fee_dzd=shp.shipping_fee_dzd, verify_devis_payment=True)
        pay = shp.cod_sale_payment_id
        self.assertEqual(pay.state, 'verified')
        self.assertAlmostEqual(pay.amount, 6000.0, places=2)

        # Retry with exact match succeeds cleanly
        shp.action_record_cod_remittance(collected_dzd=expected, courier_fee_dzd=shp.shipping_fee_dzd, verify_devis_payment=True)
        self.assertEqual(shp.cod_amount_match_state, 'exact_match')
        self.assertEqual(pay.state, 'verified')

        # Subsequent mismatch variance flags mismatch_hold + cod_variance_dzd without mutating the verified payment
        shp.action_record_cod_remittance(collected_dzd=expected - 200.0, courier_fee_dzd=shp.shipping_fee_dzd, verify_devis_payment=False)
        self.assertEqual(shp.cod_amount_match_state, 'mismatch')
        self.assertEqual(shp.cod_reconciliation_state, 'mismatch_hold')
        self.assertAlmostEqual(shp.cod_variance_dzd, -200.0, places=2)
        self.assertAlmostEqual(pay.amount, 6000.0, places=2)

    def test_10_sec3_l4_unremitted_courier_cod_verify_blocked_until_remittance(self):
        """SEC3-L4: courier_cod draft cannot be verified into Bank custody before remittance is reconciled."""
        owner_env = self._as_user(self.owner_a, self.company_a)
        ship_env = self._as_user(self.shipping_a, self.company_a)
        sales_env = self._as_user(self.sales_a, self.company_a)

        svc = owner_env['product.product'].with_company(self.company_a.id).create({
            'name': 'SEC3-L4 Custom Print',
            'type': 'service',
            'company_id': self.company_a.id,
            'list_price': 4000.0,
            'taxes_id': [Command.clear()],
        })
        so = sales_env['sale.order'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'partner_id': self.customer_a.id,
            'alter3d_wilaya_id': self.wilaya_16.id,
            'alter3d_delivery_type': 'home',
            'order_line': [Command.create({
                'product_id': svc.id,
                'product_uom_qty': 1.0,
                'price_unit': 4000.0,
                'tax_ids': [Command.clear()],
            })],
        })
        sales_env['sale.order'].browse(so.id).action_confirm()
        shp = ship_env['alter3d.shipment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'courier_account_id': self.yalidine_a.id,
            'sale_order_id': so.id,
            'partner_id': self.customer_a.id,
            'recipient_name': self.customer_a.name,
            'recipient_phone': '0550112233',
            'delivery_type': 'home',
            'wilaya_id': self.wilaya_16.id,
            'street_address': 'Hydra, Alger',
            'order_product_amount_dzd': 4000.0,
            'is_cod': True,
        })
        shp.action_book_shipment()
        shp.action_set_simulated_tracking_stage('delivered')
        shp.action_sync_tracking()
        self.assertEqual(shp.state, 'delivered')
        self.assertEqual(shp.cod_reconciliation_state, 'pending_collection')
        cod_pay = owner_env['alter3d.sale.payment'].browse(shp.sudo().cod_sale_payment_id.id)
        self.assertTrue(cod_pay)
        self.assertEqual(cod_pay.method, 'courier_cod')
        self.assertEqual(cod_pay.state, 'draft')

        # Direct Owner verification BEFORE courier remittance is strictly refused (prevents inflated Bank balance)
        with self.assertRaises(ValidationError):
            cod_pay.action_owner_verify()
        cod_pay.invalidate_recordset(['state', 'move_id'])
        self.assertEqual(cod_pay.state, 'draft')
        self.assertFalse(cod_pay.move_id)

        # Once remittance is reconciled, Owner verification posts cleanly to Bank custody
        shp_owner = owner_env['alter3d.shipment'].browse(shp.id)
        shp_owner.action_record_cod_remittance(
            collected_dzd=shp_owner.cod_expected_dzd,
            courier_fee_dzd=shp_owner.shipping_fee_dzd,
            payout_ref='YAL-L4-REMIT-01',
            verify_devis_payment=False,
        )
        self.assertEqual(shp_owner.cod_reconciliation_state, 'reconciled')
        cod_pay.action_owner_verify()
        cod_pay.invalidate_recordset(['state', 'move_id'])
        self.assertEqual(cod_pay.state, 'verified')
        self.assertTrue(cod_pay.move_id)

    def _cod_order(self, owner_env, sales_env, name):
        svc = owner_env['product.product'].with_company(self.company_a.id).create({
            'name': name,
            'type': 'service',
            'company_id': self.company_a.id,
            'list_price': 4000.0,
            'taxes_id': [Command.clear()],
        })
        so = sales_env['sale.order'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'partner_id': self.customer_a.id,
            'alter3d_wilaya_id': self.wilaya_16.id,
            'alter3d_delivery_type': 'home',
            'order_line': [Command.create({
                'product_id': svc.id, 'product_uom_qty': 1.0, 'price_unit': 4000.0, 'tax_ids': [Command.clear()],
            })],
        })
        sales_env['sale.order'].browse(so.id).action_confirm()
        return so

    def test_12_cod_gate_needs_a_real_shipment_and_paid_full_waits_for_courier_cash(self):
        """LOW-2 / LOW-3: a typed courier_cod payment is not a COD shipment; delivered is not yet paid."""
        owner_env = self._as_user(self.owner_a, self.company_a)
        ship_env = self._as_user(self.shipping_a, self.company_a)
        sales_env = self._as_user(self.sales_a, self.company_a)
        fin_env = self._as_user(self.finance_a, self.company_a)

        so_typed = self._cod_order(owner_env, sales_env, 'LOW2 Typed COD Print')
        typed_bl = fin_env['alter3d.bon.livraison'].browse(so_typed.sudo().alter3d_bl_ids.id)
        sales_env['alter3d.sale.payment'].with_company(self.company_a.id).create({
            'order_id': so_typed.id, 'kind': 'balance', 'method': 'courier_cod', 'amount': 1.0,
            'reference': 'YAL-COD-LOW2',
        })
        typed_bl.invalidate_recordset()
        self.assertFalse(typed_bl.has_cod_order)
        for mode in ('cod', 'auto'):
            with self.assertRaises(ValidationError):
                typed_bl.action_approve_payment_gate(mode=mode)
        self.assertEqual(typed_bl.payment_gate_state, 'pending')

        so = self._cod_order(owner_env, sales_env, 'LOW3 Real COD Print')
        bl = fin_env['alter3d.bon.livraison'].browse(so.sudo().alter3d_bl_ids.id)
        shp = ship_env['alter3d.shipment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'courier_account_id': self.yalidine_a.id,
            'sale_order_id': so.id,
            'partner_id': self.customer_a.id,
            'recipient_name': self.customer_a.name,
            'recipient_phone': '0550112233',
            'delivery_type': 'home',
            'wilaya_id': self.wilaya_16.id,
            'street_address': 'Hydra, Alger',
            'order_product_amount_dzd': 4000.0,
            'is_cod': True,
        })
        bl.invalidate_recordset()
        self.assertFalse(bl.has_cod_order)
        for mode in ('cod', 'auto'):
            with self.assertRaises(ValidationError):
                bl.action_approve_payment_gate(mode=mode)
        self.assertEqual(bl.payment_gate_state, 'pending')

        shp.action_book_shipment()
        bl.invalidate_recordset()
        self.assertTrue(bl.has_cod_order)
        bl.action_approve_payment_gate(mode='cod')
        self.assertEqual(bl.payment_gate_state, 'cod_authorized')

        shp.action_set_simulated_tracking_stage('delivered')
        shp.action_sync_tracking()
        self.assertEqual(shp.state, 'delivered')
        self.assertEqual(shp.cod_reconciliation_state, 'pending_collection')
        bl.invalidate_recordset()
        self.assertEqual(bl.payment_gate_state, 'cod_authorized')
        self.assertEqual(bl.paid_amount, 0.0)

        fin_shp = fin_env['alter3d.shipment'].browse(shp.id)
        fin_shp.action_record_cod_remittance(
            collected_dzd=fin_shp.cod_expected_dzd,
            courier_fee_dzd=fin_shp.shipping_fee_dzd,
            payout_ref='YAL-LOW3-REMIT',
        )
        self.assertEqual(fin_shp.cod_reconciliation_state, 'reconciled')
        bl.invalidate_recordset()
        self.assertEqual(bl.payment_gate_state, 'paid_full')

        # MED-1: booking_unknown, returned, and shipping-padded short product COD never open Lock 1
        so_short = self._cod_order(owner_env, sales_env, 'MED1 Short COD Product')
        bl_short = fin_env['alter3d.bon.livraison'].browse(so_short.sudo().alter3d_bl_ids.id)
        shp_short_cod = ship_env['alter3d.shipment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'courier_account_id': self.yalidine_a.id,
            'sale_order_id': so_short.id,
            'partner_id': self.customer_a.id,
            'recipient_name': self.customer_a.name,
            'recipient_phone': '0550112233',
            'delivery_type': 'home',
            'wilaya_id': self.wilaya_16.id,
            'street_address': 'Hydra, Alger',
            'order_product_amount_dzd': 3500.0,
            'is_cod': True,
        })
        shp_short_cod.action_book_shipment()
        # Even if cod_expected_dzd (3500 + shipping fee) >= 4000, product portion (3500) < 4000 unpaid -> refused
        bl_short.invalidate_recordset()
        self.assertFalse(bl_short.has_cod_order)
        with self.assertRaises(ValidationError):
            bl_short.action_approve_payment_gate(mode='cod')

        # booking_unknown (unconfirmed API timeout via real R-20 workflow) must never open Lock 1 either
        so_unk = self._cod_order(owner_env, sales_env, 'MED1 Unknown Booking COD')
        bl_unk = fin_env['alter3d.bon.livraison'].browse(so_unk.sudo().alter3d_bl_ids.id)
        shp_unk = ship_env['alter3d.shipment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'courier_account_id': self.yalidine_a.id,
            'sale_order_id': so_unk.id,
            'partner_id': self.customer_a.id,
            'recipient_name': self.customer_a.name,
            'recipient_phone': '0550112233',
            'delivery_type': 'home',
            'wilaya_id': self.wilaya_16.id,
            'street_address': 'Hydra, Alger',
            'order_product_amount_dzd': 4000.0,
            'is_cod': True,
            'simulation_fault_mode': 'timeout_after_remote_create',
        })
        shp_unk.action_book_shipment()
        self.assertEqual(shp_unk.state, 'booking_unknown')
        bl_unk.invalidate_recordset()
        self.assertFalse(bl_unk.has_cod_order)
        with self.assertRaises(ValidationError):
            bl_unk.action_approve_payment_gate(mode='cod')

        so_ret = self._cod_order(owner_env, sales_env, 'MED1 Returned COD Parcel')
        bl_ret = fin_env['alter3d.bon.livraison'].browse(so_ret.sudo().alter3d_bl_ids.id)
        shp_ret_cod = ship_env['alter3d.shipment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'courier_account_id': self.yalidine_a.id,
            'sale_order_id': so_ret.id,
            'partner_id': self.customer_a.id,
            'recipient_name': self.customer_a.name,
            'recipient_phone': '0550112233',
            'delivery_type': 'home',
            'wilaya_id': self.wilaya_16.id,
            'street_address': 'Hydra, Alger',
            'order_product_amount_dzd': 4000.0,
            'is_cod': True,
        })
        shp_ret_cod.action_book_shipment()
        shp_ret_cod.action_set_simulated_tracking_stage('returned')
        shp_ret_cod.action_sync_tracking()
        self.assertEqual(shp_ret_cod.state, 'returned')
        bl_ret.invalidate_recordset()
        self.assertFalse(bl_ret.has_cod_order)
        with self.assertRaises(ValidationError):
            bl_ret.action_approve_payment_gate(mode='cod')

    def test_11_wave6_1541_communes_yalidine_official_label_pdf_and_ssrf_allowlist(self):
        """Wave 6: 1,541 Algerian communes across 58 wilayas, official Yalidine label PDF & strict SSRF allowlist."""
        import io
        import urllib.error
        from unittest.mock import patch
        from odoo.addons.alter3d_shipping.models.courier_adapter import YalidineCourierAdapter

        # 1. Verify all 1,541 official Algerian Baladiyat seeded across all 58 wilayas
        Commune = self.env['alter3d.dz.commune']
        Wilaya = self.env['alter3d.dz.wilaya']
        total_communes = Commune.search_count([])
        self.assertGreaterEqual(total_communes, 1541)
        all_wilayas = Wilaya.search([])
        self.assertEqual(len(all_wilayas), 58)
        empty_wilayas = all_wilayas.filtered(lambda w: not w.commune_ids)
        self.assertFalse(empty_wilayas, f'Every Wilaya 01..58 must have communes; empty: {empty_wilayas.mapped("code")}')

        # Existing XML stop-desk communes remain 100% preserved & re-seeding is strictly idempotent
        self.assertTrue(self.commune_bez.has_stop_desk)
        self.assertEqual(self.commune_bez.stop_desk_code, 'YAL-16-BEZ')
        self.assertEqual(self.commune_oran.stop_desk_code, 'YAL-31-ORN')
        inserted_again = Commune.sudo()._seed_1541_algerian_communes()
        self.assertEqual(inserted_again, 0)
        self.assertEqual(Commune.search_count([]), total_communes)

        # 2. Owner-only Yalidine .env loader refuses non-Owner & strictly skips under test_enable
        sales_env = self._as_user(self.sales_a, self.company_a)
        owner_env = self._as_user(self.owner_a, self.company_a)
        with self.assertRaises(AccessError):
            sales_env['alter3d.courier.account'].browse(self.yalidine_a.id).action_load_yalidine_secrets_env()
        skip_res = owner_env['alter3d.courier.account'].browse(self.yalidine_a.id).action_load_yalidine_secrets_env()
        self.assertTrue(skip_res.get('skipped'))
        self.assertEqual(skip_res.get('reason'), 'test_enable')

        # 3. Official Yalidine label PDF download helper + strict SSRF refusal
        adapter = YalidineCourierAdapter(self.yalidine_a)
        sentinel_tok = 'YAL_LIVE_LABEL_TOKEN_SECRET_889900'
        creds = {'api_id': 'YAL_ID_1122', 'api_token': sentinel_tok}

        ssrf_urls = [
            'http://api.yalidine.app/v1/labels/YAL-1.pdf',
            'https://169.254.169.254/latest/meta-data/',
            'https://127.0.0.1/internal.pdf',
            'https://localhost/internal.pdf',
            'https://evil-yalidine.app/labels/YAL-1.pdf',
            'https://attacker.example.com/yalidine.app/YAL-1.pdf',
            'https://user:pass@api.yalidine.app/labels/YAL-1.pdf',
            'https://api.yalidine.app:8443/labels/YAL-1.pdf',
            'file:///etc/passwd',
        ]
        for bad_url in ssrf_urls:
            with self.assertRaises(ValidationError, msg=f'Must refuse SSRF URL: {bad_url}'):
                adapter._download_official_label_pdf(bad_url, creds)

        official_pdf = b'%PDF-1.4\n% Official Yalidine Bordereau\n1 0 obj <<>> endobj\n%%EOF\n'

        class _FakePdfResp(io.BytesIO):
            def __init__(self, payload, final_url='https://api.yalidine.app/labels/YAL-99.pdf'):
                super().__init__(payload)
                self._final_url = final_url

            def geturl(self):
                return self._final_url

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc_val, exc_tb):
                self.close()
                return False

        with patch('urllib.request.urlopen', return_value=_FakePdfResp(official_pdf)):
            fetched = adapter._download_official_label_pdf('https://api.yalidine.app/labels/YAL-99.pdf', creds)
        self.assertEqual(fetched, official_pdf)

        # Redirect to non-allowlisted host after open is refused
        with patch('urllib.request.urlopen', return_value=_FakePdfResp(official_pdf, final_url='https://169.254.169.254/meta')):
            with self.assertRaises(ValidationError):
                adapter._download_official_label_pdf('https://yalidine.com/print/YAL-99.pdf', creds)

        # Non-PDF payload without shipment fallback raises ValidationError
        with patch('urllib.request.urlopen', return_value=_FakePdfResp(b'<html>Not a PDF</html>')):
            with self.assertRaises(ValidationError):
                adapter._download_official_label_pdf('https://yalidine.app/print/YAL-99.pdf', creds)

        # Live create & lookup attach official PDF when available, and redact secrets on unreachable fallback
        ship_env = self._as_user(self.shipping_a, self.company_a)
        shp = ship_env['alter3d.shipment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'courier_account_id': self.yalidine_a.id,
            'partner_id': self.customer_a.id,
            'recipient_name': 'Client Official Label',
            'recipient_phone': '0551122334',
            'delivery_type': 'home',
            'wilaya_id': self.wilaya_16.id,
            'street_address': '10 Rue Didouche, Alger',
            'order_product_amount_dzd': 3000.0,
        })
        idem = 'SHP-W6-OFFICIAL-1'
        with patch.object(
            YalidineCourierAdapter,
            '_http_json',
            return_value={idem: {'tracking': 'YAL-16-OFF99', 'label': 'https://yalidine.app/labels/YAL-16-OFF99.pdf'}},
        ), patch('urllib.request.urlopen', return_value=_FakePdfResp(official_pdf, 'https://yalidine.app/labels/YAL-16-OFF99.pdf')):
            booked = adapter._live_create_parcel(shp, idem, creds)
        self.assertEqual(booked['tracking_number'], 'YAL-16-OFF99')
        self.assertEqual(booked['bordereau_pdf_bytes'], official_pdf)

        with patch.object(
            YalidineCourierAdapter,
            '_http_json',
            return_value={'data': [{'tracking': 'YAL-16-OFF99', 'label': 'https://api.yalidine.com/labels/YAL-16-OFF99.pdf', 'last_status': 'Centre'}]},
        ), patch('urllib.request.urlopen', return_value=_FakePdfResp(official_pdf, 'https://api.yalidine.com/labels/YAL-16-OFF99.pdf')):
            looked = adapter._live_lookup_parcel(shp, idem, creds)
        self.assertTrue(looked['found'])
        self.assertEqual(looked['bordereau_pdf_bytes'], official_pdf)

        # Unreachable label URL containing a raw token: the error is scrubbed (RC-4) and NEVER replaced by a fake label
        def _boom_urlopen(req, timeout=12):
            raise urllib.error.URLError(f'Connection reset for X-API-TOKEN={sentinel_tok}')

        def _unreachable_call():
            with patch('urllib.request.urlopen', side_effect=_boom_urlopen):
                with self.assertRaises(ValidationError):
                    adapter._download_official_label_pdf('https://yalidine.app/labels/YAL-16-OFF99.pdf', creds)
                missing_pdf, missing_state = adapter._official_label_or_missing(
                    'https://yalidine.app/labels/YAL-16-OFF99.pdf', creds, 'YAL-16-OFF99',
                )
            self.assertEqual((missing_pdf, missing_state), (b'', 'official_missing'))

        assert_no_sentinel_leak(self, self.env, [sentinel_tok], _unreachable_call)

    def test_12_sec_m4_official_label_never_faked_and_credentials_stay_on_api_host(self):
        """SEC-M4: live booking survives a label outage with label_state=official_missing; credentials never reach a CDN."""
        import io
        import urllib.error
        import urllib.request
        from unittest.mock import patch
        from odoo.addons.alter3d_shipping.models.courier_adapter import (
            YalidineCourierAdapter, _AllowlistedRedirectHandler, _build_synthetic_bordereau_pdf,
        )

        adapter = YalidineCourierAdapter(self.yalidine_a)
        creds = {'api_id': 'YAL_ID_SEC_M4', 'api_token': 'YAL_TOKEN_SEC_M4_SECRET_4471'}
        official_pdf = b'%PDF-1.4\n% Official Yalidine Bordereau\n%%EOF\n'

        class _Resp(io.BytesIO):
            def __init__(self, payload, final_url):
                super().__init__(payload)
                self._final_url = final_url

            def geturl(self):
                return self._final_url

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.close()
                return False

        # (a) simulation labels are visibly marked
        shp_sim = self._as_user(self.shipping_a, self.company_a)['alter3d.shipment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'courier_account_id': self.yalidine_a.id,
            'partner_id': self.customer_a.id,
            'recipient_name': 'Client Marquage',
            'recipient_phone': '0551122335',
            'delivery_type': 'home',
            'wilaya_id': self.wilaya_16.id,
            'street_address': '12 Rue Didouche, Alger',
            'order_product_amount_dzd': 2500.0,
        })
        self.assertIn(b'SIMULATION - DOCUMENT NON VALABLE POUR EXPEDITION', _build_synthetic_bordereau_pdf(shp_sim, 'YAL-SIM-1', 'Yalidine Express'))
        shp_sim.action_book_shipment()
        self.assertEqual(shp_sim.label_state, 'simulation')
        self.assertIn(b'SIMULATION', base64.b64decode(shp_sim.bordereau_attachment_id.sudo().datas))

        # (b) credentials are sent to api.yalidine.app only, never to a CDN host or across a redirect
        seen = []

        def _capture(req, timeout=12):
            seen.append(req)
            return _Resp(official_pdf, req.full_url)

        with patch('urllib.request.urlopen', side_effect=_capture):
            adapter._download_official_label_pdf('https://api.yalidine.app/labels/A.pdf', creds)
            adapter._download_official_label_pdf('https://cdn.yalidine.app/labels/B.pdf', creds)
        api_req, cdn_req = seen
        self.assertEqual(api_req.headers.get('X-api-token'), creds['api_token'])
        self.assertNotIn('X-api-token', cdn_req.headers)
        self.assertNotIn('X-api-id', cdn_req.headers)
        handler = _AllowlistedRedirectHandler(adapter._validate_official_label_url)
        origin = urllib.request.Request(
            'https://api.yalidine.app/labels/A.pdf',
            headers={'X-API-ID': 'i', 'X-API-TOKEN': 't', 'Accept': 'application/pdf'},
            method='GET',
        )
        to_cdn = handler.redirect_request(origin, io.BytesIO(), 302, 'Found', {}, 'https://cdn.yalidine.app/labels/A.pdf')
        self.assertNotIn('X-api-token', to_cdn.headers)
        self.assertNotIn('X-api-id', to_cdn.headers)
        to_api = handler.redirect_request(origin, io.BytesIO(), 302, 'Found', {}, 'https://api.yalidine.app/labels/B.pdf')
        self.assertIn('X-api-token', to_api.headers)

        # (c) live booking with the label CDN down: booking and tracking survive, no fake PDF is attached
        shp = self._as_user(self.shipping_a, self.company_a)['alter3d.shipment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'courier_account_id': self.yalidine_a.id,
            'partner_id': self.customer_a.id,
            'recipient_name': 'Client Label Panne',
            'recipient_phone': '0551122336',
            'delivery_type': 'home',
            'wilaya_id': self.wilaya_16.id,
            'street_address': '14 Rue Didouche, Alger',
            'order_product_amount_dzd': 2800.0,
        })

        def _fake_http(method, url, headers, payload=None, timeout=12):
            if method == 'GET':
                if shp.tracking_number:
                    return {'data': [{
                        'tracking': 'YAL-16-SEC77',
                        'label': 'https://api.yalidine.app/labels/YAL-16-SEC77.pdf',
                        'last_status': 'Centre',
                    }]}
                return {'data': []}
            return {payload[0]['order_id']: {
                'tracking': 'YAL-16-SEC77', 'label': 'https://api.yalidine.app/labels/YAL-16-SEC77.pdf',
            }}

        def _down(req, timeout=12):
            raise urllib.error.URLError(f'CDN unreachable X-API-TOKEN={creds["api_token"]}')

        live_patches = (
            patch.object(YalidineCourierAdapter, '_http_json', side_effect=_fake_http),
            patch.object(YalidineCourierAdapter, '_assert_live_allowed_if_not_simulation', return_value=True),
            patch.object(YalidineCourierAdapter, '_get_credentials_and_sentinels', return_value=(creds, [creds['api_token']])),
        )
        for lp in live_patches:
            lp.start()
            self.addCleanup(lp.stop)
        with patch('urllib.request.urlopen', side_effect=_down):
            shp.action_book_shipment()
        self.assertEqual(shp.state, 'booked')
        self.assertEqual(shp.tracking_number, 'YAL-16-SEC77')
        self.assertFalse(shp.has_bordereau)
        self.assertEqual(shp.label_state, 'official_missing')
        self.assertEqual(shp.bordereau_badge_label, 'Bordereau officiel manquant')
        self.assertFalse(self.env['ir.attachment'].sudo().search_count([
            ('res_model', '=', 'alter3d.shipment'), ('res_id', '=', shp.id),
        ]))

        # (d) retry stays honest while the CDN is down, then attaches the official PDF once it recovers
        with patch('urllib.request.urlopen', side_effect=_down):
            with self.assertRaises(UserError):
                self._as_user(self.shipping_a, self.company_a)['alter3d.shipment'].browse(shp.id).action_retry_official_bordereau()
        with patch('urllib.request.urlopen', side_effect=lambda req, timeout=12: _Resp(official_pdf, req.full_url)):
            self._as_user(self.shipping_a, self.company_a)['alter3d.shipment'].browse(shp.id).action_retry_official_bordereau()
        self.assertEqual(shp.label_state, 'official_ok')
        self.assertTrue(shp.has_bordereau)
        stored = base64.b64decode(shp.bordereau_attachment_id.sudo().datas)
        self.assertEqual(stored, official_pdf)
        self.assertNotIn(b'SIMULATION', stored)
        with self.assertRaises(ValidationError):
            self._as_user(self.shipping_a, self.company_a)['alter3d.shipment'].browse(shp.id).action_retry_official_bordereau()

    def test_13_sec_l8_secrets_loader_is_scoped_to_the_selected_accounts(self):
        """SEC-L8: an empty selection never loads secrets onto every company's Yalidine account."""
        owner_env = self._as_user(self.owner_a, self.company_a)
        Account = owner_env['alter3d.courier.account']
        with self.assertRaises(ValidationError):
            Account.browse([]).action_load_yalidine_secrets_env()
        with self.assertRaises(ValidationError):
            Account.action_load_yalidine_secrets_env()
        with self.assertRaises(UserError):
            Account.browse(self.yalidine_b.id).action_load_yalidine_secrets_env()
        with self.assertRaises(UserError):
            self._as_user(self.sales_a, self.company_a)['alter3d.courier.account'].browse([]).action_load_yalidine_secrets_env()
        self.assertTrue(Account.browse(self.yalidine_a.id).action_load_yalidine_secrets_env().get('skipped'))


@tagged('post_install', '-at_install')
class TestSecAuditShippingCommunes(TransactionCase):
    """SEC-N4: exactly 1,541 communes, XML stop-desk hubs aligned with the canonical list, safe upgrade merge."""

    LEGACY_SPELLINGS = {
        'dz_commune_15_tizi_ouzou': ('Tizi Ouzou', 'Tizi-Ouzou'),
        'dz_commune_16_cheraga': ('Chéraga', 'Cheraga'),
        'dz_commune_19_setif': ('Sétif', 'Setif'),
        'dz_commune_31_oran': ('Oran Es Senia', 'Es Senia'),
    }

    def test_n4_database_has_exactly_1541_unique_communes(self):
        Commune = self.env['alter3d.dz.commune'].with_context(active_test=False)
        self.assertEqual(Commune.search_count([]), 1541)
        pairs = [(c.wilaya_id.id, c.name) for c in Commune.search([])]
        self.assertEqual(len(pairs), len(set(pairs)))
        legacy_names = [old for old, _new in self.LEGACY_SPELLINGS.values()]
        self.assertFalse(Commune.search_count([('name', 'in', legacy_names)]))
        for xmlid, (_old, canonical) in self.LEGACY_SPELLINGS.items():
            rec = self.env.ref(f'alter3d_shipping.{xmlid}')
            self.assertEqual(rec.name, canonical)
            self.assertTrue(rec.has_stop_desk)
            self.assertTrue(rec.stop_desk_code)

    def test_n4_pre_migrate_merges_legacy_duplicates_and_repoints_references(self):
        import importlib.util
        from pathlib import Path

        mig_path = Path(__file__).resolve().parents[1] / 'migrations' / '19.0.1.0.2' / 'pre-migrate.py'
        spec = importlib.util.spec_from_file_location('sec_n4_pre_migrate', mig_path)
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)

        cr = self.env.cr
        Commune = self.env['alter3d.dz.commune'].with_context(active_test=False)
        cr.execute('CREATE TABLE sec_n4_commune_ref (id serial PRIMARY KEY, commune_id integer REFERENCES alter3d_dz_commune(id))')
        legacy = {}
        for xmlid, (old, canonical) in self.LEGACY_SPELLINGS.items():
            keep = self.env.ref(f'alter3d_shipping.{xmlid}')
            cr.execute('UPDATE alter3d_dz_commune SET name = %s WHERE id = %s', (old, keep.id))
            dup = Commune.create({'wilaya_id': keep.wilaya_id.id, 'name': canonical})
            cr.execute('INSERT INTO sec_n4_commune_ref (commune_id) VALUES (%s) RETURNING id', (dup.id,))
            legacy[xmlid] = (keep.id, dup.id, cr.fetchone()[0])
        self.env.invalidate_all()
        self.assertEqual(Commune.search_count([]), 1545)

        migration.migrate(cr, False)
        self.env.invalidate_all()
        self.assertEqual(Commune.search_count([]), 1545, 'fresh installs (no previous version) must be left alone')

        migration.migrate(cr, '19.0.1.0.1')
        self.env.invalidate_all()
        self.assertEqual(Commune.search_count([]), 1541)
        for xmlid, (keep_id, dup_id, ref_id) in legacy.items():
            cr.execute('SELECT commune_id FROM sec_n4_commune_ref WHERE id = %s', (ref_id,))
            self.assertEqual(cr.fetchone()[0], keep_id)
            self.assertFalse(Commune.browse(dup_id).exists())
            self.assertEqual(self.env.ref(f'alter3d_shipping.{xmlid}').name, self.LEGACY_SPELLINGS[xmlid][1])

        migration.migrate(cr, '19.0.1.0.1')
        self.env.invalidate_all()
        self.assertEqual(Commune.search_count([]), 1541, 'second run must be a no-op')
