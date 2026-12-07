from datetime import timedelta

from odoo import Command, api, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import HttpCase, TransactionCase, tagged

from odoo.addons.alter3d_security.tests.common_rc import (
    assert_all_write_routes_refused,
    assert_company_validator_reflection,
    assert_refused,
    assert_state_unchanged,
    assert_two_company_isolation,
)


@tagged('post_install', '-at_install')
class TestPhase20Ecommerce(TransactionCase):
    """Phase 20 (SHOPIFY-12-CONFIRMED): Storefronts, collections, bundles, coupons, COD preview, carts & reviews."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.company_b = cls.env.ref('alter3d_core.company_alter_candle_synthetic')
        cls.company_c = cls.env['res.company'].create({'name': 'Isolated Third Co P20 (Synthetic)'})

        Users = cls.env['res.users'].with_context(no_reset_password=True)
        grp_owner = cls.env.ref('alter3d_security.group_alter3d_owner')
        grp_manager = cls.env.ref('alter3d_security.group_alter3d_manager')
        grp_sales = cls.env.ref('alter3d_security.group_alter3d_sales')
        grp_operator = cls.env.ref('alter3d_security.group_alter3d_printer_operator')

        cls.owner_a = Users.create({
            'name': 'P20 Owner A',
            'login': 'p20.owner.a@synthetic.alter3d.local',
            'email': 'p20.owner.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([grp_owner.id])],
        })
        cls.owner_b = Users.create({
            'name': 'P20 Owner B',
            'login': 'p20.owner.b@synthetic.alter3d.local',
            'email': 'p20.owner.b@synthetic.alter3d.local',
            'company_id': cls.company_b.id,
            'company_ids': [Command.set([cls.company_b.id])],
            'group_ids': [Command.set([grp_owner.id])],
        })
        cls.owner_dual = Users.create({
            'name': 'P20 Owner Dual',
            'login': 'p20.owner.dual@synthetic.alter3d.local',
            'email': 'p20.owner.dual@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id, cls.company_b.id])],
            'group_ids': [Command.set([grp_owner.id])],
        })
        cls.manager_a = Users.create({
            'name': 'P20 Manager A',
            'login': 'p20.manager.a@synthetic.alter3d.local',
            'email': 'p20.manager.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([grp_manager.id])],
        })
        cls.manager_c = Users.create({
            'name': 'P20 Manager C',
            'login': 'p20.manager.c@synthetic.alter3d.local',
            'email': 'p20.manager.c@synthetic.alter3d.local',
            'company_id': cls.company_c.id,
            'company_ids': [Command.set([cls.company_c.id])],
            'group_ids': [Command.set([grp_manager.id])],
        })
        cls.sales_a = Users.create({
            'name': 'P20 Sales A',
            'login': 'p20.sales.a@synthetic.alter3d.local',
            'email': 'p20.sales.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([grp_sales.id])],
        })
        cls.operator_a = Users.create({
            'name': 'P20 Operator A',
            'login': 'p20.operator.a@synthetic.alter3d.local',
            'email': 'p20.operator.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([grp_operator.id])],
        })

        cls.wilaya_16 = cls.env.ref('alter3d_shipping.dz_wilaya_16')
        cls.wilaya_31 = cls.env.ref('alter3d_shipping.dz_wilaya_31')
        cls.wilaya_50 = cls.env.ref('alter3d_shipping.dz_wilaya_50')
        cls.commune_bez = cls.env.ref('alter3d_shipping.dz_commune_16_bab_ezzouar')
        cls.commune_oran = cls.env.ref('alter3d_shipping.dz_commune_31_oran')

        # Seed company-scoped Yalidine courier accounts
        owner_env_a = api.Environment(cls.env.cr, cls.owner_a.id, {'allowed_company_ids': [cls.company_a.id]})
        cls.yalidine_a = owner_env_a['alter3d.courier.account'].with_company(cls.company_a.id).create({
            'name': 'P20 Yalidine Alter 3D Print',
            'company_id': cls.company_a.id,
            'courier_code': 'yalidine',
            'is_default': True,
        })
        cls.yalidine_a.action_seed_58_wilaya_tariffs()

        # Seed company-scoped products with price floors
        cls.prod_a1_tmpl = cls.env['product.template'].with_company(cls.company_a.id).create({
            'name': 'Support Manette PS5 3D (P20)',
            'company_id': cls.company_a.id,
            'alter3d_catalog_type': 'print_service',
            'list_price': 2500.0,
            'alter3d_min_sale_price_dzd': 2000.0,
            'sale_ok': True,
        })
        cls.prod_a1 = cls.prod_a1_tmpl.product_variant_id

        cls.prod_a2_tmpl = cls.env['product.template'].with_company(cls.company_a.id).create({
            'name': 'Moule Silicone Pâtisserie (P20)',
            'company_id': cls.company_a.id,
            'alter3d_catalog_type': 'mold_silicone',
            'list_price': 3000.0,
            'alter3d_min_sale_price_dzd': 2400.0,
            'sale_ok': True,
        })
        cls.prod_a2 = cls.prod_a2_tmpl.product_variant_id

        cls.prod_b1_tmpl = cls.env['product.template'].with_company(cls.company_b.id).create({
            'name': 'Bougie Layl Ambre (P20)',
            'company_id': cls.company_b.id,
            'alter3d_catalog_type': 'candle',
            'list_price': 1800.0,
            'alter3d_min_sale_price_dzd': 1400.0,
            'sale_ok': True,
        })
        cls.prod_b1 = cls.prod_b1_tmpl.product_variant_id

        # Seed company-scoped customers (consented, unconsented, opted-out)
        cls.cust_a_consented = cls.env['res.partner'].with_company(cls.company_a.id).create({
            'name': 'Sami Consented P20',
            'company_id': cls.company_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0551900101',
            'alter3d_wa_phone': '0551900101',
            'alter3d_wa_link_state': 'linked',
            'alter3d_wa_transactional_consent': 'granted',
            'alter3d_wa_opt_out': False,
            'alter3d_wa_language': 'ar',
        })
        cls.cust_a_unconsented = cls.env['res.partner'].with_company(cls.company_a.id).create({
            'name': 'Rania Unconsented P20',
            'company_id': cls.company_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0661900102',
            'alter3d_wa_transactional_consent': 'unknown',
            'alter3d_wa_opt_out': False,
        })
        cls.cust_a_stop = cls.env['res.partner'].with_company(cls.company_a.id).create({
            'name': 'Kamel Stop P20',
            'company_id': cls.company_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0771900103',
            'alter3d_wa_opt_out': True,
        })
        cls.cust_b = cls.env['res.partner'].with_company(cls.company_b.id).create({
            'name': 'Lina Layl P20',
            'company_id': cls.company_b.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0551900201',
        })

        # Seed dual-brand storefronts
        cls.storefront_a = owner_env_a['alter3d.storefront'].with_company(cls.company_a.id).create({
            'name': 'Alter 3D Print Online',
            'code': 'alter-3d-print-main',
            'company_id': cls.company_a.id,
            'brand_profile': 'alter_studio',
            'is_default': True,
            'default_courier_account_id': cls.yalidine_a.id,
        })
        owner_env_b = api.Environment(cls.env.cr, cls.owner_b.id, {'allowed_company_ids': [cls.company_b.id]})
        cls.storefront_b = owner_env_b['alter3d.storefront'].with_company(cls.company_b.id).create({
            'name': 'Layl Boutique (On Hold)',
            'code': 'layl-boutique',
            'company_id': cls.company_b.id,
            'brand_profile': 'layl',
            'is_default': True,
        })

    def _as(self, user, company=None):
        co = company or user.company_id
        return api.Environment(self.env.cr, user.id, {'allowed_company_ids': [co.id]})

    def test_01_dual_brand_storefronts_and_smart_manual_collections(self):
        """Dual-brand Alter 3D Print (01-cobalt #166FFF active) vs Layl (#221E1B on hold) + smart/manual collections."""
        self.assertEqual(self.storefront_a.brand_theme_code, '01-cobalt')
        self.assertEqual(self.storefront_a.primary_color_hex, '#166FFF')
        self.assertEqual(self.storefront_a.secondary_color_hex, '#111318')
        self.assertEqual(self.storefront_a.storefront_state, 'active')
        self.assertEqual(self.storefront_a.domain_name, 'alter3dprint.com')
        self.assertTrue(self.storefront_a.enable_drawer_cart)
        self.assertTrue(self.storefront_a.enable_dynamic_wilaya_cod)
        self.assertTrue(self.storefront_a.enable_order_tracking_portal)

        self.assertEqual(self.storefront_b.primary_color_hex, '#221E1B')
        self.assertEqual(self.storefront_b.storefront_state, 'on_hold')

        sales_env = self._as(self.sales_a, self.company_a)
        col_manual = sales_env['alter3d.store.collection'].with_company(self.company_a.id).create({
            'name': 'Accessoires Gaming 3D',
            'slug': 'accessoires-gaming-3d',
            'company_id': self.company_a.id,
            'storefront_id': self.storefront_a.id,
            'collection_type': 'manual',
            'is_published': True,
            'product_tmpl_ids': [Command.set([self.prod_a1_tmpl.id])],
            'seo_title': 'Accessoires Gaming 3D Algérie',
            'seo_description': 'Supports manettes imprimés en 3D livrés 58 wilayas.',
        })
        self.assertEqual(col_manual.product_count, 1)

        col_smart = sales_env['alter3d.store.collection'].with_company(self.company_a.id).create({
            'name': 'Moules Pro',
            'slug': 'moules-pro',
            'company_id': self.company_a.id,
            'storefront_id': self.storefront_a.id,
            'collection_type': 'smart',
            'smart_catalog_type': 'mold_silicone',
            'smart_only_web_ready': False,
        })
        col_smart.action_refresh_smart_products()
        self.assertIn(self.prod_a2_tmpl, col_smart.product_tmpl_ids)
        self.assertNotIn(self.prod_b1_tmpl, col_smart.product_tmpl_ids)

    def test_02_bundles_upsells_price_floor_and_order_expansion(self):
        """Buy 2 save 10% upsell, starter kit sale.order.line expansion & strict price-floor refusal."""
        owner_env = self._as(self.owner_a, self.company_a)
        sales_env = self._as(self.sales_a, self.company_a)

        # Valid Buy 2 Save 10%: 2 * 2500 = 5000, 10% off -> 2250/unit >= 2000 floor -> 4500 DA
        bundle_qty2 = owner_env['alter3d.product.bundle'].with_company(self.company_a.id).create({
            'name': 'Pack 2 Supports PS5 (-10%)',
            'code': 'BUY2-PS5',
            'company_id': self.company_a.id,
            'storefront_id': self.storefront_a.id,
            'bundle_type': 'qty_break',
            'discount_mode': 'percentage',
            'discount_pct': 10.0,
            'min_trigger_qty': 2.0,
            'line_ids': [
                Command.create({'product_id': self.prod_a1.id, 'quantity': 2.0, 'unit_price_dzd': 2500.0}),
            ],
        })
        self.assertEqual(bundle_qty2.regular_total_dzd, 5000.0)
        self.assertEqual(bundle_qty2.bundle_price_dzd, 4500.0)
        self.assertEqual(bundle_qty2.savings_dzd, 500.0)
        self.assertTrue(bundle_qty2.price_floor_compliant)

        # Price-floor breach: 30% off 2500 = 1750 < 2000 floor -> MUST raise ValidationError (RC-5)!
        assert_state_unchanged(
            self,
            self.env,
            ['alter3d.product.bundle', 'alter3d.product.bundle.line'],
            lambda: owner_env['alter3d.product.bundle'].with_company(self.company_a.id).create({
                'name': 'Illegal Below-Floor Bundle',
                'code': 'BAD-FLOOR',
                'company_id': self.company_a.id,
                'discount_mode': 'percentage',
                'discount_pct': 30.0,
                'line_ids': [
                    Command.create({'product_id': self.prod_a1.id, 'quantity': 2.0, 'unit_price_dzd': 2500.0}),
                ],
            }),
        )

        # Expand starter kit onto a draft sale.order as Sales
        starter_kit = owner_env['alter3d.product.bundle'].with_company(self.company_a.id).create({
            'name': 'Starter Kit Atelier 3D',
            'code': 'KIT-ATELIER',
            'company_id': self.company_a.id,
            'bundle_type': 'starter_kit',
            'discount_mode': 'percentage',
            'discount_pct': 10.0,
            'line_ids': [
                Command.create({'product_id': self.prod_a1.id, 'quantity': 1.0, 'unit_price_dzd': 2500.0}),
                Command.create({'product_id': self.prod_a2.id, 'quantity': 1.0, 'unit_price_dzd': 3000.0}),
            ],
        })
        so = sales_env['sale.order'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'partner_id': self.cust_a_consented.id,
            'alter3d_order_channel': 'website',
        })
        created_lines = sales_env['alter3d.product.bundle'].browse(starter_kit.id).action_expand_to_sale_order(so, bundle_qty=1.0)
        self.assertEqual(len(created_lines), 2)
        # (2500 + 3000) * 0.90 = 4950 DA
        self.assertAlmostEqual(so.amount_untaxed, 4950.0, places=2)

    def test_03_promo_coupons_and_wilaya_cod_checkout_preview_with_pro08(self):
        """Promo coupons (percentage/fixed/free_shipping, atomic max_uses) + compute_cod_checkout_preview + PRO-08."""
        owner_env = self._as(self.owner_a, self.company_a)
        sales_env = self._as(self.sales_a, self.company_a)
        now = fields.Datetime.now()

        cp_pct = owner_env['alter3d.promo.coupon'].with_company(self.company_a.id).create({
            'name': 'Welcome 10%',
            'code': 'alter10',
            'company_id': self.company_a.id,
            'discount_type': 'percentage',
            'discount_value': 10.0,
            'min_order_dzd': 2000.0,
            'max_uses': 1,
            'date_start': now - timedelta(hours=1),
            'date_end': now + timedelta(days=5),
        })
        self.assertEqual(cp_pct.code, 'ALTER10')

        cp_free_ship = owner_env['alter3d.promo.coupon'].with_company(self.company_a.id).create({
            'name': 'Free Delivery Promo',
            'code': 'FREESHIP',
            'company_id': self.company_a.id,
            'discount_type': 'free_shipping',
            'discount_value': 0.0,
            'min_order_dzd': 2000.0,
        })
        cp_expired = owner_env['alter3d.promo.coupon'].with_company(self.company_a.id).create({
            'name': 'Expired Promo',
            'code': 'OLD50',
            'company_id': self.company_a.id,
            'discount_type': 'fixed_dzd',
            'discount_value': 500.0,
            'date_start': now - timedelta(days=10),
            'date_end': now - timedelta(days=1),
        })

        # Direct usage_count write refused (RC-2)
        assert_refused(self, cp_pct.write, {'usage_count': 99})

        # 1. Preview Home vs Stop-Desk in Oran (Wilaya 31: Home=650 DA, Stop-Desk=400 DA)
        sf_sales = sales_env['alter3d.storefront'].browse(self.storefront_a.id)
        prev_home = sf_sales.compute_cod_checkout_preview(
            wilaya_id=self.wilaya_31.id,
            delivery_type='home',
            lines=[{'product_id': self.prod_a1.id, 'qty': 2}],
            coupon_code='ALTER10',
            partner_id=self.cust_a_consented.id,
        )
        # Subtotal 5000, 10% promo = 500, Home shipping Oran = 650 -> Grand total = 5150
        self.assertEqual(prev_home['product_subtotal_dzd'], 5000.0)
        self.assertEqual(prev_home['promo_discount_dzd'], 500.0)
        self.assertEqual(prev_home['shipping_fee_dzd'], 650.0)
        self.assertEqual(prev_home['grand_total_dzd'], 5150.0)
        self.assertEqual(prev_home['cod_risk_level'], 'low')
        self.assertFalse(prev_home['deposit_required'])
        self.assertEqual(prev_home['deposit_required_dzd'], 0.0)

        prev_sd_free = sf_sales.compute_cod_checkout_preview(
            wilaya_id=self.wilaya_31.id,
            delivery_type='stop_desk',
            lines=[{'product_id': self.prod_a1.id, 'qty': 1}],
            coupon_code='FREESHIP',
            commune_id=self.commune_oran.id,
        )
        self.assertEqual(prev_sd_free['base_shipping_fee_dzd'], 400.0)
        self.assertEqual(prev_sd_free['shipping_discount_dzd'], 400.0)
        self.assertEqual(prev_sd_free['shipping_fee_dzd'], 0.0)
        self.assertEqual(prev_sd_free['grand_total_dzd'], 2500.0)

        # Expired coupon and unsupported Stop-Desk (Wilaya 50) raise ValidationError
        assert_refused(
            self,
            sf_sales.compute_cod_checkout_preview,
            self.wilaya_16.id,
            'home',
            [{'product_id': self.prod_a1.id, 'qty': 1}],
            coupon_code=cp_expired.code,
        )
        assert_refused(
            self,
            sf_sales.compute_cod_checkout_preview,
            self.wilaya_50.id,
            'stop_desk',
            [{'product_id': self.prod_a1.id, 'qty': 1}],
        )

        # Atomic redemption on sale.order respects max_uses=1
        so1 = sales_env['sale.order'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'partner_id': self.cust_a_consented.id,
            'alter3d_wilaya_id': self.wilaya_16.id,
            'alter3d_shipping_fee_dzd': 450.0,
            'order_line': [Command.create({'product_id': self.prod_a1.id, 'product_uom_qty': 2.0, 'price_unit': 2500.0})],
        })
        sales_env['alter3d.promo.coupon'].browse(cp_pct.id).action_apply_to_sale_order(so1)
        self.assertEqual(cp_pct.sudo().usage_count, 1)
        self.assertAlmostEqual(so1.amount_untaxed, 4500.0, places=2)
        self.assertEqual(so1.alter3d_promo_coupon_id, cp_pct)

        # Second order attempting same max_uses=1 coupon is refused without incrementing usage_count
        so2 = sales_env['sale.order'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'partner_id': self.cust_a_consented.id,
            'order_line': [Command.create({'product_id': self.prod_a1.id, 'product_uom_qty': 2.0, 'price_unit': 2500.0})],
        })
        assert_refused(self, sales_env['alter3d.promo.coupon'].browse(cp_pct.id).action_apply_to_sale_order, so2)
        self.assertEqual(cp_pct.sudo().usage_count, 1)

        # PRO-08 High-Risk COD preview: seed 2 returned COD shipments for a customer
        risky_cust = self.env['res.partner'].with_company(self.company_a.id).create({
            'name': 'Risky Retour Customer P20',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0558887766',
        })
        for idx in range(2):
            shp = owner_env['alter3d.shipment'].with_company(self.company_a.id).create({
                'company_id': self.company_a.id,
                'courier_account_id': self.yalidine_a.id,
                'partner_id': risky_cust.id,
                'recipient_name': risky_cust.name,
                'recipient_phone': '0558887766',
                'delivery_type': 'home',
                'wilaya_id': self.wilaya_16.id,
                'street_address': f'Rue Test {idx}, Alger',
                'order_product_amount_dzd': 2500.0,
                'is_cod': True,
            })
            shp.action_book_shipment()
            shp.action_set_simulated_tracking_stage('returned')
            shp.action_sync_tracking()
            self.assertEqual(shp.state, 'returned')

        prev_risk = sf_sales.compute_cod_checkout_preview(
            wilaya_id=self.wilaya_16.id,
            delivery_type='home',
            lines=[{'product_id': self.prod_a2.id, 'qty': 2}],
            partner_id=risky_cust.id,
        )
        # 6000 product + 450 Alger Home = 6450 DA; 20% deposit = 1290 DA (>= 1000 min)
        self.assertEqual(prev_risk['cod_risk_level'], 'high_deposit_required')
        self.assertTrue(prev_risk['deposit_required'])
        self.assertEqual(prev_risk['deposit_required_dzd'], 1290.0)
        self.assertEqual(prev_risk['cod_payable_on_delivery_dzd'], 5160.0)

    def test_04_abandoned_cart_r21_consent_gated_recovery_and_conversion(self):
        """PRO-12 / R-21 30-min Darja WA recovery strictly consent/STOP gated, idempotent + 1-click SO convert."""
        sales_env = self._as(self.sales_a, self.company_a)
        now = fields.Datetime.now()

        # 1. Too recent (< 30 min) refused without DB mutation (RC-5)
        cart_recent = sales_env['alter3d.abandoned.cart'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'storefront_id': self.storefront_a.id,
            'cart_token': 'P20-RECENT-01',
            'partner_id': self.cust_a_consented.id,
            'wilaya_id': self.wilaya_16.id,
            'abandoned_at': now - timedelta(minutes=10),
            'line_ids': [Command.create({'product_id': self.prod_a1.id, 'quantity': 1.0})],
        })
        assert_state_unchanged(
            self,
            self.env,
            ['alter3d.whatsapp.message'],
            cart_recent.action_queue_darja_whatsapp_recovery,
        )
        self.assertEqual(cart_recent.state, 'open')

        # 2. Unconsented & STOP opted-out customers strictly refused (R-21, RC-5)
        for idx, partner in enumerate((self.cust_a_unconsented, self.cust_a_stop), start=1):
            bad_cart = sales_env['alter3d.abandoned.cart'].with_company(self.company_a.id).create({
                'company_id': self.company_a.id,
                'storefront_id': self.storefront_a.id,
                'cart_token': f'P20-NOCONSENT-{idx}',
                'partner_id': partner.id,
                'wilaya_id': self.wilaya_16.id,
                'abandoned_at': now - timedelta(minutes=45),
                'line_ids': [Command.create({'product_id': self.prod_a1.id, 'quantity': 1.0})],
            })
            assert_state_unchanged(
                self,
                self.env,
                ['alter3d.whatsapp.message'],
                bad_cart.action_queue_darja_whatsapp_recovery,
            )
            self.assertEqual(bad_cart.state, 'open')

        # 3. Consented customer >= 30 min queues Darja WhatsApp recovery cleanly & idempotently
        cart_ok = sales_env['alter3d.abandoned.cart'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'storefront_id': self.storefront_a.id,
            'cart_token': 'P20-OK-01',
            'partner_id': self.cust_a_consented.id,
            'wilaya_id': self.wilaya_16.id,
            'commune_id': self.commune_bez.id,
            'delivery_type': 'stop_desk',
            'abandoned_at': now - timedelta(minutes=40),
            'line_ids': [Command.create({'product_id': self.prod_a1.id, 'quantity': 2.0})],
        })
        msg1 = cart_ok.action_queue_darja_whatsapp_recovery()
        self.assertEqual(cart_ok.state, 'recovery_sent')
        self.assertEqual(cart_ok.recovery_wa_message_id, msg1)
        self.assertFalse(msg1.is_promotional)
        self.assertEqual(msg1.message_category, 'transactional')

        # Idempotent second call returns identical message with zero duplicates
        msg2 = cart_ok.action_queue_darja_whatsapp_recovery()
        self.assertEqual(msg1.id, msg2.id)

        # 4. 1-click convert to draft website COD sale.order (idempotent)
        so = cart_ok.action_convert_to_sale_order()
        self.assertEqual(cart_ok.state, 'converted')
        self.assertEqual(cart_ok.converted_order_id, so)
        self.assertEqual(so.state, 'draft')
        self.assertEqual(so.alter3d_order_channel, 'website')
        self.assertTrue(so.is_cod)
        self.assertEqual(so.alter3d_shipping_fee_dzd, 300.0)
        self.assertAlmostEqual(so.amount_untaxed, 5000.0, places=2)
        self.assertEqual(cart_ok.action_convert_to_sale_order().id, so.id)

    def test_05_moderated_product_reviews_and_verified_buyer(self):
        """Moderated customer reviews: 1..5 bounds, pending->approved/rejected, verified buyer, rating summary."""
        sales_env = self._as(self.sales_a, self.company_a)
        owner_env = self._as(self.owner_a, self.company_a)

        # Confirmed order for verified buyer proof
        so_confirmed = owner_env['sale.order'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'partner_id': self.cust_a_consented.id,
            'order_line': [Command.create({'product_id': self.prod_a1.id, 'product_uom_qty': 1.0, 'price_unit': 2500.0})],
        })
        so_confirmed.action_confirm()

        # Invalid rating (0 or 6) refused
        assert_refused(self, sales_env['alter3d.product.review'].with_company(self.company_a.id).create, {
            'company_id': self.company_a.id,
            'product_tmpl_id': self.prod_a1_tmpl.id,
            'reviewer_name': 'Bad Rating',
            'rating': 6,
            'comment': 'Out of bounds',
        })

        rev1 = sales_env['alter3d.product.review'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'storefront_id': self.storefront_a.id,
            'product_tmpl_id': self.prod_a1_tmpl.id,
            'partner_id': self.cust_a_consented.id,
            'reviewer_name': 'Sami A.',
            'sale_order_id': so_confirmed.id,
            'rating': 5,
            'title': 'Qualité top',
            'comment': 'Finition 3D très propre et livraison rapide.',
        })
        self.assertEqual(rev1.state, 'pending')
        self.assertTrue(rev1.is_verified_buyer)
        # Forged direct state write refused (RC-2)
        assert_refused(self, rev1.write, {'state': 'approved'})
        self.assertEqual(self.prod_a1_tmpl.alter3d_approved_review_count, 0)

        rev1.action_approve_review(note='Verified customer')
        self.assertEqual(rev1.state, 'approved')
        self.assertEqual(rev1.moderated_by, self.sales_a)
        self.prod_a1_tmpl.invalidate_recordset(['alter3d_approved_review_count', 'alter3d_average_rating'])
        self.assertEqual(self.prod_a1_tmpl.alter3d_approved_review_count, 1)
        self.assertEqual(self.prod_a1_tmpl.alter3d_average_rating, 5.0)

        rev2 = sales_env['alter3d.product.review'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'product_tmpl_id': self.prod_a1_tmpl.id,
            'reviewer_name': 'Spammer',
            'rating': 1,
            'comment': 'Spam link',
        })
        self.assertFalse(rev2.is_verified_buyer)
        rev2.action_reject_review(note='Spam')
        self.assertEqual(rev2.state, 'rejected')
        self.prod_a1_tmpl.invalidate_recordset(['alter3d_approved_review_count', 'alter3d_average_rating'])
        self.assertEqual(self.prod_a1_tmpl.alter3d_approved_review_count, 1)

    def test_06_two_company_isolation_operator_rbac_refusals_and_reflection(self):
        """RC-1, RC-3, RC-9: Operator RBAC refusals, 2-company isolation across all P20 models & view checks."""
        op_env = self._as(self.operator_a, self.company_a)
        sales_env = self._as(self.sales_a, self.company_a)
        owner_a_env = self._as(self.owner_a, self.company_a)
        owner_b_env = self._as(self.owner_b, self.company_b)

        # Operator strictly refused on ALL Phase 20 models (read & write routes)
        for model_name, cvals in (
            ('alter3d.storefront', {'name': 'Op Store', 'code': 'op-store', 'company_id': self.company_a.id}),
            ('alter3d.store.collection', {'name': 'Op Col', 'slug': 'op-col', 'company_id': self.company_a.id}),
            ('alter3d.product.bundle', {'name': 'Op Bundle', 'code': 'OP-B', 'company_id': self.company_a.id}),
            ('alter3d.promo.coupon', {'name': 'Op Coupon', 'code': 'OP10', 'company_id': self.company_a.id}),
            ('alter3d.abandoned.cart', {'cart_token': 'OP-CART', 'company_id': self.company_a.id}),
            ('alter3d.product.review', {'product_tmpl_id': self.prod_a1_tmpl.id, 'reviewer_name': 'Op', 'rating': 5, 'comment': 'x', 'company_id': self.company_a.id}),
        ):
            assert_all_write_routes_refused(self, op_env, model_name, create_vals=cvals)

        with self.assertRaises(AccessError):
            op_env['alter3d.storefront'].browse(self.storefront_a.id).read(['name'])
        with self.assertRaises(AccessError):
            op_env['alter3d.storefront'].browse(self.storefront_a.id).compute_cod_checkout_preview(
                self.wilaya_16.id, 'home', [{'product_id': self.prod_a1.id, 'qty': 1}]
            )

        # Sales cannot create/edit storefront, bundle, or promo coupon (Owner/Manager only)
        assert_all_write_routes_refused(
            self,
            sales_env,
            'alter3d.storefront',
            create_vals={'name': 'Sales Store', 'code': 'sales-store', 'company_id': self.company_a.id},
            target_rec=self.storefront_a,
            write_vals={'name': 'Hacked'},
        )
        assert_all_write_routes_refused(
            self,
            sales_env,
            'alter3d.promo.coupon',
            create_vals={'name': 'Sales Promo', 'code': 'SALES50', 'company_id': self.company_a.id},
        )

        # 2-company isolation across Storefronts, Coupons, Reviews
        users_by_grant = {
            'only_a': self.owner_a,
            'only_b': self.owner_b,
            'dual': self.owner_dual,
            'no_grant': self.manager_c,
        }
        assert_two_company_isolation(
            self,
            'alter3d.storefront',
            self.storefront_a,
            self.storefront_b,
            users_by_grant=users_by_grant,
            company_a=self.company_a,
            company_b=self.company_b,
            read_fields=['id', 'name', 'code'],
        )

        cp_a = owner_a_env['alter3d.promo.coupon'].with_company(self.company_a.id).create({
            'name': 'Co A Coupon', 'code': 'ISOA10', 'company_id': self.company_a.id,
        })
        cp_b = owner_b_env['alter3d.promo.coupon'].with_company(self.company_b.id).create({
            'name': 'Co B Coupon', 'code': 'ISOB10', 'company_id': self.company_b.id,
        })
        assert_two_company_isolation(
            self,
            'alter3d.promo.coupon',
            cp_a,
            cp_b,
            users_by_grant=users_by_grant,
            company_a=self.company_a,
            company_b=self.company_b,
            read_fields=['id', 'code', 'name'],
        )

        # RC-9 reflection & views check
        assert_company_validator_reflection(
            self,
            self.env,
            model_prefixes=(
                'alter3d.storefront',
                'alter3d.store.',
                'alter3d.product.bundle',
                'alter3d.promo.',
                'alter3d.abandoned.',
                'alter3d.product.review',
                'alter3d.launch.',
            ),
        )
        for model_name in (
            'alter3d.storefront',
            'alter3d.store.collection',
            'alter3d.product.bundle',
            'alter3d.promo.coupon',
            'alter3d.abandoned.cart',
            'alter3d.product.review',
            'alter3d.launch.campaign',
            'alter3d.launch.entry',
        ):
            views = owner_a_env[model_name].get_views([(False, 'list'), (False, 'form')])
            self.assertEqual(set(views['views']), {'list', 'form'})

    def test_07_coming_soon_countdown_field_and_qweb_template(self):
        """Persisted UTC countdown_target_at + safe public launch QWeb template (no website dep, zero leaks)."""
        self.assertTrue(self.storefront_a.countdown_target_at)
        delta = self.storefront_a.countdown_target_at - fields.Datetime.now()
        self.assertGreaterEqual(delta.total_seconds(), 29 * 86400)
        self.assertLessEqual(delta.total_seconds(), 31 * 86400)

        custom_target = (fields.Datetime.now() + timedelta(days=30, hours=4)).replace(microsecond=0)
        owner_env = self._as(self.owner_a, self.company_a)
        owner_env['alter3d.storefront'].browse(self.storefront_a.id).write({
            'countdown_target_at': custom_target,
        })
        iso_str = self.env['alter3d.storefront'].sudo()._get_public_countdown_target_iso()
        self.assertRegex(iso_str, r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$')
        self.assertEqual(iso_str, custom_target.strftime('%Y-%m-%dT%H:%M:%SZ'))
        # Same instant on every request: no relative per-request fallback
        self.assertEqual(self.env['alter3d.storefront'].sudo()._get_public_countdown_target_iso(), iso_str)

        html = self.env['ir.ui.view'].sudo()._render_template(
            'alter3d_ecommerce.coming_soon_page',
            {
                'countdown_target_iso': iso_str,
                'target_label_fr': '26 décembre 2026 à 20:00 (heure d\'Alger)',
                'target_label_en': '26 December 2026, 20:00 (Algiers time)',
                'initial_lang': 'fr',
                'live_url': '',
                'campaign_state': 'none',
                'verification_mode': 'live',
                'csrf_token': 'synthetic-csrf',
                'terms_fr': '',
                'terms_en': '',
                'privacy_fr': '',
                'privacy_en': '',
                'wilayas': [{'code': '16', 'name': 'Alger'}],
                'support_whatsapp_url': 'https://wa.me/213770043133',
            },
        )
        if isinstance(html, bytes):
            html = html.decode('utf-8')

        for marker in (
            'ls-logo__facet',
            'aria-label="Alter 3D Print"',
            '#0b0c12',
            'id="ls-app"',
            'id="ls-antigravity"',
            '/alter3d_ecommerce/static/src/launch/',
            iso_str,
        ):
            self.assertIn(marker, html)

        # Zero XSS unsafe sinks, zero external CDNs, zero internal partner/financial leaks
        for forbidden in (
            'innerHTML',
            't-raw',
            't-out',
            'https://cdn',
            'https://fonts.googleapis',
            'https://unpkg',
            self.cust_a_consented.name,
            self.cust_a_consented.phone,
            self.company_a.name,
            'Alter 3D Print Online',
        ):
            self.assertNotIn(forbidden, html)


@tagged('post_install', '-at_install')
class TestPhase20ComingSoonHttp(HttpCase):
    """Public unauthenticated HTTP checks for /coming-soon and /alter-launch."""

    def test_01_public_coming_soon_routes_200_and_zero_leaks(self):
        """Unauthenticated visitors get HTTP 200 on /coming-soon & /alter-launch with brand, strict CSP & XSS safety."""
        if getattr(self, 'session', None):
            self.logout()
        self.opener.cookies.clear()
        for route in ('/coming-soon', '/alter-launch'):
            resp = self.url_open(route, allow_redirects=False)
            self.assertEqual(resp.status_code, 200)
            self.assertIn('text/html', resp.headers.get('Content-Type', ''))
            self.assertEqual(resp.headers.get('X-Content-Type-Options'), 'nosniff')
            self.assertIn("default-src 'none'", resp.headers.get('Content-Security-Policy', ''))
            body = resp.content.decode('utf-8')

            self.assertTrue(body.lstrip().startswith('<!DOCTYPE html>'))
            self.assertRegex(body, r'data-target-iso="(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z)?"')
            for expected in ('ls-logo__facet', 'aria-label="Alter 3D Print"', '#0b0c12', 'ls-antigravity'):
                self.assertIn(expected, body)

            for leaked in (
                'access_token',
                'alter3d_min_sale_price_dzd',
                'high_risk_cod_deposit',
                'synthetic.alter3d.local',
                'Odoo',
            ):
                self.assertNotIn(leaked, body)

        # XSS query injection check on ?lang=
        xss_resp = self.url_open('/coming-soon?lang=<script>alert(1)</script>', allow_redirects=False)
        self.assertEqual(xss_resp.status_code, 200)
        xss_body = xss_resp.content.decode('utf-8')
        self.assertIn('data-initial-lang="fr"', xss_body)
        self.assertNotIn('<script>alert(1)</script>', xss_body)

        # Valid EN override works cleanly
        en_resp = self.url_open('/coming-soon?lang=en', allow_redirects=False)
        self.assertEqual(en_resp.status_code, 200)
        self.assertIn('data-initial-lang="en"', en_resp.content.decode('utf-8'))
