import hashlib
import json

from odoo import Command, api
from odoo.exceptions import AccessError
from odoo.service.model import call_kw
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.alter3d_security.tests.common_rc import (
    assert_all_write_routes_refused,
    assert_company_validator_reflection,
    assert_no_sentinel_leak,
    assert_refused,
    assert_state_unchanged,
    assert_two_company_isolation,
)


@tagged('post_install', '-at_install')
class TestPhase21LandingCod(TransactionCase):
    """Phase 21: 1-Page Algerian COD Funnels, 1-Step Order Creation, PRO-08 Risk, RC-4 Pixels & Isolation."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.company_b = cls.env.ref('alter3d_core.company_alter_candle_synthetic')
        cls.company_c = cls.env['res.company'].create({'name': 'Isolated Third Co P21 (Synthetic)'})

        Users = cls.env['res.users'].with_context(no_reset_password=True)
        grp_owner = cls.env.ref('alter3d_security.group_alter3d_owner')
        grp_manager = cls.env.ref('alter3d_security.group_alter3d_manager')
        grp_sales = cls.env.ref('alter3d_security.group_alter3d_sales')
        grp_operator = cls.env.ref('alter3d_security.group_alter3d_printer_operator')

        cls.owner_a = Users.create({
            'name': 'P21 Owner A',
            'login': 'p21.owner.a@synthetic.alter3d.local',
            'email': 'p21.owner.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([grp_owner.id])],
        })
        cls.owner_b = Users.create({
            'name': 'P21 Owner B',
            'login': 'p21.owner.b@synthetic.alter3d.local',
            'email': 'p21.owner.b@synthetic.alter3d.local',
            'company_id': cls.company_b.id,
            'company_ids': [Command.set([cls.company_b.id])],
            'group_ids': [Command.set([grp_owner.id])],
        })
        cls.owner_dual = Users.create({
            'name': 'P21 Owner Dual',
            'login': 'p21.owner.dual@synthetic.alter3d.local',
            'email': 'p21.owner.dual@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id, cls.company_b.id])],
            'group_ids': [Command.set([grp_owner.id])],
        })
        cls.manager_a = Users.create({
            'name': 'P21 Manager A',
            'login': 'p21.manager.a@synthetic.alter3d.local',
            'email': 'p21.manager.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([grp_manager.id])],
        })
        cls.manager_c = Users.create({
            'name': 'P21 Manager C',
            'login': 'p21.manager.c@synthetic.alter3d.local',
            'email': 'p21.manager.c@synthetic.alter3d.local',
            'company_id': cls.company_c.id,
            'company_ids': [Command.set([cls.company_c.id])],
            'group_ids': [Command.set([grp_manager.id])],
        })
        cls.sales_a = Users.create({
            'name': 'P21 Sales A',
            'login': 'p21.sales.a@synthetic.alter3d.local',
            'email': 'p21.sales.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([grp_sales.id])],
        })
        cls.operator_a = Users.create({
            'name': 'P21 Operator A',
            'login': 'p21.operator.a@synthetic.alter3d.local',
            'email': 'p21.operator.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([grp_operator.id])],
        })

        cls.wilaya_16 = cls.env.ref('alter3d_shipping.dz_wilaya_16')
        cls.wilaya_31 = cls.env.ref('alter3d_shipping.dz_wilaya_31')
        cls.wilaya_50 = cls.env.ref('alter3d_shipping.dz_wilaya_50')
        cls.commune_bez = cls.env.ref('alter3d_shipping.dz_commune_16_bab_ezzouar')
        cls.commune_oran = cls.env.ref('alter3d_shipping.dz_commune_31_oran')

        owner_env_a = api.Environment(cls.env.cr, cls.owner_a.id, {'allowed_company_ids': [cls.company_a.id]})
        owner_env_b = api.Environment(cls.env.cr, cls.owner_b.id, {'allowed_company_ids': [cls.company_b.id]})

        cls.yalidine_a = owner_env_a['alter3d.courier.account'].with_company(cls.company_a.id).create({
            'name': 'P21 Yalidine A',
            'company_id': cls.company_a.id,
            'courier_code': 'yalidine',
            'is_default': True,
        })
        cls.yalidine_a.action_seed_58_wilaya_tariffs()

        cls.storefront_a = owner_env_a['alter3d.storefront'].with_company(cls.company_a.id).create({
            'name': 'P21 Alter 3D Print',
            'code': 'p21-alter-studio',
            'company_id': cls.company_a.id,
            'brand_profile': 'alter_studio',
            'default_courier_account_id': cls.yalidine_a.id,
        })
        cls.storefront_b = owner_env_b['alter3d.storefront'].with_company(cls.company_b.id).create({
            'name': 'P21 Layl',
            'code': 'p21-layl',
            'company_id': cls.company_b.id,
            'brand_profile': 'layl',
        })

        cls.hero_prod_a = cls.env['product.template'].with_company(cls.company_a.id).create({
            'name': 'Lampe Lithophane 3D (P21)',
            'company_id': cls.company_a.id,
            'alter3d_catalog_type': 'print_service',
            'list_price': 4000.0,
            'alter3d_min_sale_price_dzd': 3200.0,
            'sale_ok': True,
        }).product_variant_id

        cls.hero_prod_b = cls.env['product.template'].with_company(cls.company_b.id).create({
            'name': 'Bougie Oud Nuit (P21)',
            'company_id': cls.company_b.id,
            'alter3d_catalog_type': 'candle',
            'list_price': 2200.0,
            'alter3d_min_sale_price_dzd': 1700.0,
            'sale_ok': True,
        }).product_variant_id

        cls.funnel_a = owner_env_a['alter3d.cod.funnel'].with_company(cls.company_a.id).create({
            'name': 'Funnel Lithophane 3D Alger',
            'slug': 'lithophane-3d-dz',
            'company_id': cls.company_a.id,
            'storefront_id': cls.storefront_a.id,
            'headline_fr': 'Lampe Lithophane 3D Personnalisée — Livraison 58 Wilayas',
            'headline_ar_darja': 'لامبا ليثوفان 3D باسمك وصورتك — توصيل لـ 58 ولاية',
            'hero_product_id': cls.hero_prod_a.id,
            'whatsapp_click_to_chat_line': 'line_1_owner',
            'meta_pixel_id': '123456789012345',
            'tiktok_pixel_id': 'C9ABCDEF0123456789',
            'is_published': True,
            'views_count': 100,
        })
        cls.funnel_b = owner_env_b['alter3d.cod.funnel'].with_company(cls.company_b.id).create({
            'name': 'Funnel Bougie Layl',
            'slug': 'bougie-layl-dz',
            'company_id': cls.company_b.id,
            'storefront_id': cls.storefront_b.id,
            'headline_fr': 'Bougie Artisanale Layl — Cire Naturelle',
            'headline_ar_darja': 'شمعة ليل الطبيعية بعطر العود والعنبر',
            'hero_product_id': cls.hero_prod_b.id,
            'meta_pixel_id': '999888777666555',
        })

    def _as(self, user, company=None):
        co = company or user.company_id
        return api.Environment(self.env.cr, user.id, {'allowed_company_ids': [co.id]})

    def test_01_one_step_cod_order_creation_and_phone_validation(self):
        """1-step COD submission validates 05/06/07 phones, upserts customer, creates website COD draft SO."""
        sales_env = self._as(self.sales_a, self.company_a)
        Sub = sales_env['alter3d.cod.submission']

        # Invalid Algerian phones rejected without mutating DB (RC-5)
        for bad_phone in ('12345', '021556677', '0855112233', '+33612345678'):
            assert_state_unchanged(
                self,
                self.env,
                ['alter3d.cod.submission', 'res.partner', 'sale.order', 'alter3d.pixel.event.outbox'],
                lambda p=bad_phone: Sub.submit_cod_order(self.funnel_a, {
                    'customer_name': 'Invalid Phone Client',
                    'customer_phone': p,
                    'wilaya_id': self.wilaya_16.id,
                    'delivery_type': 'home',
                }),
            )

        # Unsupported Stop-Desk on Wilaya 50 refused cleanly
        assert_state_unchanged(
            self,
            self.env,
            ['alter3d.cod.submission', 'sale.order'],
            lambda: Sub.submit_cod_order(self.funnel_a, {
                'customer_name': 'BBM StopDesk Client',
                'customer_phone': '0551445566',
                'wilaya_id': self.wilaya_50.id,
                'delivery_type': 'stop_desk',
            }),
        )

        # Valid 1-step COD submission with Pack 2 (-10%) + Oran Stop-Desk (400 DA)
        raw_phone = '+213 551 22 33 44'
        raw_email = 'Amine.Client@Example.DZ'
        sub1 = Sub.submit_cod_order(self.funnel_a, {
            'customer_name': 'Youssef Oran',
            'customer_phone': raw_phone,
            'customer_email': raw_email,
            'wilaya_id': self.wilaya_31.id,
            'commune_id': self.commune_oran.id,
            'delivery_type': 'stop_desk',
            'quantity_offer_code': 'qty_2',
            'wa_consent_granted': True,
        })
        self.assertEqual(sub1.state, 'order_created')
        self.assertEqual(sub1.customer_phone_normalized, '0551223344')
        self.assertEqual(sub1.partner_id.company_id, self.company_a)
        self.assertEqual(sub1.partner_id.alter3d_partner_role, 'customer')
        self.assertEqual(sub1.partner_id.alter3d_first_source, 'website')

        so = sub1.sale_order_id
        self.assertTrue(so)
        self.assertEqual(so.state, 'draft')
        self.assertEqual(so.alter3d_order_channel, 'website')
        self.assertTrue(so.is_cod)
        # Pack 2: 2 * 4000 * 0.90 = 7200 DA + 400 DA Stop-Desk Oran = 7600 DA
        self.assertAlmostEqual(so.amount_untaxed, 7200.0, places=2)
        self.assertEqual(so.alter3d_shipping_fee_dzd, 400.0)
        self.assertEqual(sub1.total_cod_dzd, 7600.0)

        # Funnel conversion KPI updated (1 order / 100 views = 1.0%)
        self.funnel_a.invalidate_recordset(['orders_count', 'conversion_rate_pct'])
        self.assertEqual(self.funnel_a.orders_count, 1)
        self.assertEqual(self.funnel_a.conversion_rate_pct, 1.0)

        # Distinct second order by same phone reuses existing company-scoped res.partner
        sub2 = Sub.submit_cod_order(self.funnel_a, {
            'idempotency_key': 'SECOND-INTENTIONAL-ORDER',
            'customer_name': 'Youssef Oran',
            'customer_phone': '0551223344',
            'wilaya_id': self.wilaya_16.id,
            'delivery_type': 'home',
            'quantity_offer_code': 'qty_1',
        })
        self.assertEqual(sub2.partner_id.id, sub1.partner_id.id)
        self.assertNotEqual(sub2.sale_order_id.id, sub1.sale_order_id.id)

    def test_02_duplicate_submission_idempotency_and_pixel_outbox_zero_pii(self):
        """Duplicate COD submit is strictly idempotent; Meta CAPI & TikTok outbox hash PII (SHA-256) with zero HTTP."""
        sales_env = self._as(self.sales_a, self.company_a)
        Sub = sales_env['alter3d.cod.submission']

        raw_phone = '0661778899'
        raw_email = 'Nadia.Buyer@Test.DZ'
        payload = {
            'customer_name': 'Nadia Alger',
            'customer_phone': raw_phone,
            'customer_email': raw_email,
            'wilaya_id': self.wilaya_16.id,
            'commune_id': self.commune_bez.id,
            'delivery_type': 'home',
            'street_address': '12 Rue Didouche, Alger',
            'quantity_offer_code': 'qty_1',
        }
        sub_first = Sub.submit_cod_order(self.funnel_a, payload)
        sub_retry = Sub.submit_cod_order(self.funnel_a, payload)

        # Exact same submission, partner, draft order, and pixel events — zero duplicates!
        self.assertEqual(sub_first.id, sub_retry.id)
        self.assertEqual(sub_first.sale_order_id.id, sub_retry.sale_order_id.id)

        # Both Meta CAPI & TikTok received deduplicated Purchase + Lead events (4 total)
        events = sub_first.pixel_event_ids
        self.assertEqual(len(events), 4)
        self.assertEqual(set(events.mapped('platform')), {'meta_capi', 'tiktok_events'})
        self.assertEqual(set(events.mapped('event_name')), {'Purchase', 'Lead'})
        self.assertTrue(all(ev.transport_mode == 'simulation' for ev in events))

        # Verify Meta CAPI spec SHA-256 hashing & ZERO plaintext PII in payload_json!
        expected_ph_sha = hashlib.sha256(b'213661778899').hexdigest()
        expected_em_sha = hashlib.sha256(b'nadia.buyer@test.dz').hexdigest()
        for ev in events:
            self.assertEqual(ev.ph_sha256, expected_ph_sha)
            self.assertEqual(ev.em_sha256, expected_em_sha)
            self.assertNotIn(raw_phone, ev.payload_json)
            self.assertNotIn('661778899', ev.payload_json)
            self.assertNotIn(raw_email.lower(), ev.payload_json.lower())
            parsed = json.loads(ev.payload_json)
            self.assertIn(expected_ph_sha, json.dumps(parsed))

        # Dispatch in simulation mode (zero outbound HTTP) -> sent_sim & immutable
        events.action_dispatch_events()
        self.assertTrue(all(ev.state == 'sent_sim' for ev in events))
        self.assertTrue(all(ev.provider_trace_id.startswith('SIM-') for ev in events))
        assert_refused(self, events[0].write, {'event_value_dzd': 1.0})
        assert_refused(self, events[0].unlink)

    def test_03_pro08_high_risk_flag_queues_lead_only(self):
        """PRO-08: Customer with >= 2 COD retours enters high_risk_hold, requires deposit & queues Lead only."""
        owner_env = self._as(self.owner_a, self.company_a)
        sales_env = self._as(self.sales_a, self.company_a)

        risky_phone = '0770998877'
        risky_partner = self.env['res.partner'].with_company(self.company_a.id).create({
            'name': 'Fake COD Repeat P21',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': risky_phone,
        })
        for idx in range(2):
            shp = owner_env['alter3d.shipment'].with_company(self.company_a.id).create({
                'company_id': self.company_a.id,
                'courier_account_id': self.yalidine_a.id,
                'partner_id': risky_partner.id,
                'recipient_name': risky_partner.name,
                'recipient_phone': risky_phone,
                'delivery_type': 'home',
                'wilaya_id': self.wilaya_16.id,
                'street_address': f'Cité Retour {idx}, Alger',
                'order_product_amount_dzd': 4000.0,
                'is_cod': True,
            })
            shp.action_book_shipment()
            shp.action_set_simulated_tracking_stage('returned')
            shp.action_sync_tracking()

        sub_risky = sales_env['alter3d.cod.submission'].submit_cod_order(self.funnel_a, {
            'customer_name': risky_partner.name,
            'customer_phone': risky_phone,
            'wilaya_id': self.wilaya_16.id,
            'delivery_type': 'home',
            'quantity_offer_code': 'qty_1',
        })
        self.assertEqual(sub_risky.state, 'high_risk_hold')
        self.assertEqual(sub_risky.cod_risk_level, 'high_deposit_required')
        self.assertTrue(sub_risky.deposit_required)
        self.assertGreaterEqual(sub_risky.deposit_required_dzd, 1000.0)
        # High-risk COD queues ONLY Lead (no Purchase event polluting ad optimization!)
        self.assertEqual(set(sub_risky.pixel_event_ids.mapped('event_name')), {'Lead'})

    def test_04_rc4_pixel_token_masking_across_read_search_export_group(self):
        """RC-4: Meta CAPI & TikTok tokens masked on read/search_read/web_search_read & blocked on export/_read_group."""
        owner_env = self._as(self.owner_a, self.company_a)
        mgr_env = self._as(self.manager_a, self.company_a)
        sales_env = self._as(self.sales_a, self.company_a)
        op_env = self._as(self.operator_a, self.company_a)

        sent_meta = 'EAA_META_CAPI_SUPER_SECRET_TOKEN_991122'
        sent_tt = 'TT_EVENTS_API_SUPER_SECRET_TOKEN_778899'

        funnel_owner = owner_env['alter3d.cod.funnel'].browse(self.funnel_a.id)
        funnel_owner.write({
            'meta_capi_token_secret': sent_meta,
            'tiktok_events_token_secret': sent_tt,
        })

        # 1. Owner read(), search_read(), web_search_read() strictly mask tokens!
        r_owner = funnel_owner.read(['meta_capi_token_secret', 'tiktok_events_token_secret', 'meta_capi_token_masked'])[0]
        self.assertNotIn(sent_meta, str(r_owner))
        self.assertNotIn(sent_tt, str(r_owner))
        self.assertTrue(r_owner['meta_capi_token_secret'].startswith('••••'))
        self.assertTrue(r_owner['tiktok_events_token_secret'].startswith('••••'))

        OwnerModel = owner_env['alter3d.cod.funnel'].with_company(self.company_a.id)
        sr_owner = OwnerModel.search_read(
            [('id', '=', self.funnel_a.id)],
            ['meta_capi_token_secret', 'tiktok_events_token_secret'],
        )
        self.assertNotIn(sent_meta, str(sr_owner))
        self.assertNotIn(sent_tt, str(sr_owner))
        self.assertTrue(sr_owner[0]['meta_capi_token_secret'].startswith('••••'))

        wsr_owner = OwnerModel.web_search_read(
            domain=[('id', '=', self.funnel_a.id)],
            specification={'meta_capi_token_secret': {}, 'tiktok_events_token_secret': {}},
        )
        self.assertNotIn(sent_meta, str(wsr_owner))
        self.assertNotIn(sent_tt, str(wsr_owner))

        # 2. Owner export_data, _search, _read_group, formatted_read_group on secret fields REFUSED!
        for sf in ('meta_capi_token_secret', 'tiktok_events_token_secret'):
            with self.assertRaises(AccessError):
                funnel_owner.export_data([sf])
            with self.assertRaises(AccessError):
                OwnerModel.search([(sf, 'ilike', 'SECRET')])
            with self.assertRaises(AccessError):
                OwnerModel._read_group([], groupby=[sf], aggregates=['__count'])
            with self.assertRaises(AccessError):
                OwnerModel.formatted_read_group([], groupby=[sf], aggregates=['__count'])

        # 3. Manager, Sales, and Operator blocked across all RPC routes (even with forged install_mode=True)
        for actor_env in (mgr_env, sales_env, op_env):
            with self.assertRaises(AccessError):
                call_kw(
                    actor_env['alter3d.cod.funnel'],
                    'read',
                    [[self.funnel_a.id], ['meta_capi_token_secret']],
                    {'context': {'install_mode': True}},
                )
            fg = call_kw(
                actor_env['alter3d.cod.funnel'],
                'fields_get',
                [['meta_capi_token_secret', 'tiktok_events_token_secret']],
                {'context': {'install_mode': True}},
            )
            self.assertNotIn('meta_capi_token_secret', fg)
            self.assertNotIn('tiktok_events_token_secret', fg)
            with self.assertRaises(AccessError):
                call_kw(
                    actor_env['alter3d.cod.funnel'],
                    'search',
                    [[('meta_capi_token_secret', 'ilike', 'EAA')]],
                    {'context': {'install_mode': True}},
                )
            with self.assertRaises(AccessError):
                call_kw(
                    actor_env['alter3d.cod.funnel'],
                    '_get_raw_pixel_tokens',
                    [[self.funnel_a.id]],
                    {},
                )

        # Manager cannot rotate pixel tokens (Owner-only) & zero sentinel leak on refusal
        with self.assertRaises(AccessError):
            mgr_env['alter3d.cod.funnel'].browse(self.funnel_a.id).write({
                'meta_capi_token_secret': 'SENTINEL_MGR_PIXEL_TRY_4455',
            })
        assert_no_sentinel_leak(
            self,
            self.env,
            ['SENTINEL_MGR_PIXEL_TRY_4455'],
            lambda: mgr_env['alter3d.cod.funnel'].browse(self.funnel_a.id).write({
                'meta_capi_token_secret': 'SENTINEL_MGR_PIXEL_TRY_4455',
            }),
        )

        # Operator refused on all Phase 21 models
        for model_name, cvals in (
            ('alter3d.cod.funnel', {
                'name': 'Op Funnel',
                'slug': 'op-funnel',
                'headline_fr': 'x',
                'headline_ar_darja': 'x',
                'hero_product_id': self.hero_prod_a.id,
                'company_id': self.company_a.id,
            }),
            ('alter3d.cod.submission', {
                'funnel_id': self.funnel_a.id,
                'customer_name': 'Op',
                'customer_phone': '0551112233',
                'wilaya_id': self.wilaya_16.id,
                'company_id': self.company_a.id,
            }),
        ):
            assert_all_write_routes_refused(self, op_env, model_name, create_vals=cvals)

    def test_05_two_company_isolation_reflection_and_views(self):
        """RC-3 & RC-9: Strict 2-company isolation across Funnels, Submissions, Pixel Outbox + reflection & views."""
        owner_a_env = self._as(self.owner_a, self.company_a)
        owner_b_env = self._as(self.owner_b, self.company_b)

        sub_a = owner_a_env['alter3d.cod.submission'].submit_cod_order(self.funnel_a, {
            'idempotency_key': 'ISO-SUB-A-01',
            'customer_name': 'Client Iso A',
            'customer_phone': '0550101010',
            'wilaya_id': self.wilaya_16.id,
            'delivery_type': 'home',
        })
        sub_b = owner_b_env['alter3d.cod.submission'].submit_cod_order(self.funnel_b, {
            'idempotency_key': 'ISO-SUB-B-01',
            'customer_name': 'Client Iso B',
            'customer_phone': '0550101010',
            'wilaya_id': self.wilaya_16.id,
            'delivery_type': 'home',
        })
        # Same phone in Company B creates completely separate Company B partner!
        self.assertNotEqual(sub_a.partner_id.id, sub_b.partner_id.id)
        self.assertEqual(sub_a.partner_id.company_id, self.company_a)
        self.assertEqual(sub_b.partner_id.company_id, self.company_b)

        users_by_grant = {
            'only_a': self.owner_a,
            'only_b': self.owner_b,
            'dual': self.owner_dual,
            'no_grant': self.manager_c,
        }
        assert_two_company_isolation(
            self,
            'alter3d.cod.funnel',
            self.funnel_a,
            self.funnel_b,
            users_by_grant=users_by_grant,
            company_a=self.company_a,
            company_b=self.company_b,
            read_fields=['id', 'name', 'slug'],
        )
        assert_two_company_isolation(
            self,
            'alter3d.cod.submission',
            sub_a,
            sub_b,
            users_by_grant=users_by_grant,
            company_a=self.company_a,
            company_b=self.company_b,
            read_fields=['id', 'name', 'state'],
        )
        assert_two_company_isolation(
            self,
            'alter3d.pixel.event.outbox',
            sub_a.pixel_event_ids[0],
            sub_b.pixel_event_ids[0],
            users_by_grant=users_by_grant,
            company_a=self.company_a,
            company_b=self.company_b,
            read_fields=['id', 'name', 'event_id'],
        )

        # RC-9 reflection & UI views check
        assert_company_validator_reflection(
            self,
            self.env,
            model_prefixes=('alter3d.cod.', 'alter3d.pixel.'),
        )
        for model_name in ('alter3d.cod.funnel', 'alter3d.cod.submission', 'alter3d.pixel.event.outbox'):
            views = owner_a_env[model_name].get_views([(False, 'list'), (False, 'form')])
            self.assertEqual(set(views['views']), {'list', 'form'})
