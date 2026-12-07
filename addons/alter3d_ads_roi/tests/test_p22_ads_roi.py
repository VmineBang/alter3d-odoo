from odoo import Command, api, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged

from odoo.addons.alter3d_security.tests.common_rc import (
    assert_all_write_routes_refused,
    assert_company_validator_reflection,
    assert_refused,
    assert_two_company_isolation,
)


@tagged('post_install', '-at_install')
class TestPhase22AdsRoi(TransactionCase):
    """Phase 22 (PRO-09 / ADS-FX-01): Parallel-Market FX Ads ROAS, Retour Deduction, Privacy & Isolation."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.company_b = cls.env.ref('alter3d_core.company_alter_candle_synthetic')
        if not cls.company_b.active:
            cls.company_b.sudo().write({'active': True})
        cls.company_c = cls.env['res.company'].create({'name': 'Isolated Third Co P22 (Synthetic)'})

        Users = cls.env['res.users'].with_context(no_reset_password=True)
        grp_owner = cls.env.ref('alter3d_security.group_alter3d_owner')
        grp_finance = cls.env.ref('alter3d_security.group_alter3d_finance')
        grp_sales = cls.env.ref('alter3d_security.group_alter3d_sales')
        grp_operator = cls.env.ref('alter3d_security.group_alter3d_printer_operator')
        grp_manager = cls.env.ref('alter3d_security.group_alter3d_manager')
        grp_tech = cls.env.ref('alter3d_security.group_alter3d_technician')

        cls.owner_dual = Users.create({
            'name': 'P22 Owner Dual',
            'login': 'p22.owner.dual@synthetic.alter3d.local',
            'email': 'p22.owner.dual@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id, cls.company_b.id])],
            'group_ids': [Command.set([grp_owner.id])],
        })
        cls.finance_a = Users.create({
            'name': 'P22 Finance A',
            'login': 'p22.finance.a@synthetic.alter3d.local',
            'email': 'p22.finance.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([grp_finance.id])],
        })
        cls.finance_b = Users.create({
            'name': 'P22 Finance B',
            'login': 'p22.finance.b@synthetic.alter3d.local',
            'email': 'p22.finance.b@synthetic.alter3d.local',
            'company_id': cls.company_b.id,
            'company_ids': [Command.set([cls.company_b.id])],
            'group_ids': [Command.set([grp_finance.id])],
        })
        cls.finance_c = Users.create({
            'name': 'P22 Finance C',
            'login': 'p22.finance.c@synthetic.alter3d.local',
            'email': 'p22.finance.c@synthetic.alter3d.local',
            'company_id': cls.company_c.id,
            'company_ids': [Command.set([cls.company_c.id])],
            'group_ids': [Command.set([grp_finance.id])],
        })
        cls.sales_a = Users.create({
            'name': 'P22 Sales A',
            'login': 'p22.sales.a@synthetic.alter3d.local',
            'email': 'p22.sales.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([grp_sales.id])],
        })
        cls.operator_a = Users.create({
            'name': 'P22 Operator A',
            'login': 'p22.operator.a@synthetic.alter3d.local',
            'email': 'p22.operator.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([grp_operator.id])],
        })
        cls.manager_a = Users.create({
            'name': 'P22 Manager A',
            'login': 'p22.manager.a@synthetic.alter3d.local',
            'email': 'p22.manager.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([grp_manager.id])],
        })
        cls.tech_a = Users.create({
            'name': 'P22 Tech A',
            'login': 'p22.tech.a@synthetic.alter3d.local',
            'email': 'p22.tech.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([grp_tech.id])],
        })

    def _as(self, user, company):
        return api.Environment(self.env.cr, user.id, {'allowed_company_ids': [company.id]})

    def test_01_parallel_fx_bank_rate_refusal_and_retour_adjusted_roas(self):
        """ADS-FX-01: Refuse bank FX rates; compute true parallel DZD spend & deduct Yalidine retour losses."""
        assert_company_validator_reflection(self, self.env)
        owner_a = self._as(self.owner_dual, self.company_a)

        # Bank-rate flags and official ~146 DZD/EUR bank rates MUST be refused
        with self.assertRaises(ValidationError):
            owner_a['alter3d.parallel.fx.rate'].with_company(self.company_a.id).create({
                'company_id': self.company_a.id,
                'currency_code': 'EUR',
                'parallel_rate_dzd': 248.0,
                'is_bank_rate': True,
            })
        with self.assertRaises(ValidationError):
            owner_a['alter3d.parallel.fx.rate'].with_company(self.company_a.id).create({
                'company_id': self.company_a.id,
                'currency_code': 'EUR',
                'parallel_rate_dzd': 248.0,
                'rate_source': 'official_bank',
            })
        with self.assertRaises(ValidationError):
            owner_a['alter3d.parallel.fx.rate'].with_company(self.company_a.id).create({
                'company_id': self.company_a.id,
                'currency_code': 'USD',
                'parallel_rate_dzd': 135.0,
            })

        fx_eur = owner_a['alter3d.parallel.fx.rate'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'currency_code': 'EUR',
            'rate_date': fields.Date.from_string('2026-11-26'),
            'parallel_rate_dzd': 248.0,
            'rate_source': 'parallel_square',
        })
        self.assertAlmostEqual(fx_eur.effective_rate_dzd, 248.0, places=2)

        customer = owner_a['res.partner'].with_company(self.company_a.id).create({
            'name': 'P22 Meta Buyer Alger',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0552223344',
            'street': '10 Rue Didouche Mourad, Alger',
        })
        prod = owner_a['product.product'].with_company(self.company_a.id).create({
            'name': 'P22 3D Custom Stand',
            'type': 'service',
            'company_id': self.company_a.id,
            'standard_price': 1000.0,
            'list_price': 6000.0,
            'taxes_id': [Command.clear()],
        })

        so_delivered = owner_a['sale.order'].with_company(self.company_a.id).create({
            'partner_id': customer.id,
            'company_id': self.company_a.id,
            'order_line': [Command.create({
                'product_id': prod.id,
                'product_uom_qty': 2.0,
                'price_unit': 6000.0,
                'tax_ids': [Command.clear()],
            })],
        })
        so_delivered.action_confirm()  # 12,000 DA revenue, 2,000 DA COGS

        so_returned = owner_a['sale.order'].with_company(self.company_a.id).create({
            'partner_id': customer.id,
            'company_id': self.company_a.id,
            'order_line': [Command.create({
                'product_id': prod.id,
                'product_uom_qty': 1.0,
                'price_unit': 5000.0,
                'tax_ids': [Command.clear()],
            })],
        })
        so_returned.action_confirm()

        courier = owner_a['alter3d.courier.account'].with_company(self.company_a.id).create({
            'name': 'P22 Yalidine Test',
            'company_id': self.company_a.id,
            'courier_code': 'yalidine',
        })
        w16 = self.env.ref('alter3d_shipping.dz_wilaya_16')

        shp_ok = owner_a['alter3d.shipment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'courier_account_id': courier.id,
            'sale_order_id': so_delivered.id,
            'partner_id': customer.id,
            'recipient_name': customer.name,
            'recipient_phone': '0552223344',
            'delivery_type': 'home',
            'wilaya_id': w16.id,
            'street_address': '10 Rue Didouche Mourad, Alger',
            'order_product_amount_dzd': 12000.0,
            'is_cod': True,
        })
        shp_ok.action_book_shipment()
        shp_ok.action_set_simulated_tracking_stage('delivered')
        shp_ok.action_sync_tracking()

        shp_ret = owner_a['alter3d.shipment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'courier_account_id': courier.id,
            'sale_order_id': so_returned.id,
            'partner_id': customer.id,
            'recipient_name': customer.name,
            'recipient_phone': '0552223344',
            'delivery_type': 'home',
            'wilaya_id': w16.id,
            'street_address': '10 Rue Didouche Mourad, Alger',
            'order_product_amount_dzd': 5000.0,
            'estimated_retour_fee_dzd': 300.0,
            'is_cod': True,
        })
        shp_ret.action_book_shipment()
        shp_ret.action_set_simulated_tracking_stage('returned')
        shp_ret.action_sync_tracking()

        # Campaign spending 10.0 EUR at 248.0 DZD/EUR = 2,480.00 DZD true parallel spend
        campaign = owner_a['alter3d.ad.campaign'].with_company(self.company_a.id).create({
            'name': 'P22 Meta Reels Campaign',
            'company_id': self.company_a.id,
            'platform': 'meta_ads',
            'foreign_currency': 'EUR',
            'fx_rate_id': fx_eur.id,
            'parallel_rate_dzd': 248.0,
            'sale_order_ids': [Command.set([so_delivered.id, so_returned.id])],
            'spend_log_ids': [
                Command.create({
                    'spend_date': fields.Date.from_string('2026-11-26'),
                    'foreign_currency': 'EUR',
                    'spend_foreign': 10.0,
                    'parallel_rate_dzd': 248.0,
                    'impressions': 4500,
                    'clicks': 100,
                }),
            ],
        })

        self.assertAlmostEqual(campaign.spend_foreign, 10.0, places=2)
        self.assertAlmostEqual(campaign.true_spend_dzd, 2480.0, places=2)
        self.assertEqual(campaign.orders_count, 2)
        self.assertEqual(campaign.delivered_orders_count, 1)
        self.assertEqual(campaign.returned_shipments_count, 1)
        self.assertAlmostEqual(campaign.gross_orders_dzd, 17000.0, places=2)
        self.assertAlmostEqual(campaign.retour_shipping_loss_dzd, 300.0, places=2)
        # Delivered 12,000 - 300 Yalidine retour loss = 11,700 DA net revenue
        self.assertAlmostEqual(campaign.delivered_net_revenue_dzd, 11700.0, places=2)
        self.assertAlmostEqual(campaign.true_cpa_dzd, 2480.0, places=2)
        self.assertAlmostEqual(campaign.net_roas_ratio, round(11700.0 / 2480.0, 2), places=2)
        # Net Profit = 11,700 net rev - 2,000 COGS - 2,480 parallel ads = 7,220 DA
        self.assertAlmostEqual(campaign.net_profit_after_ads_dzd, 7220.0, places=2)

    def test_02_financial_privacy_refusal_and_two_company_isolation(self):
        """Sales/Operator/Manager/Technician refused on parallel FX & ad spend; strict 2-company isolation."""
        fin_a = self._as(self.finance_a, self.company_a)
        fin_b = self._as(self.finance_b, self.company_b)

        camp_a = fin_a['alter3d.ad.campaign'].with_company(self.company_a.id).create({
            'name': 'P22 Co A TikTok Campaign',
            'company_id': self.company_a.id,
            'platform': 'tiktok_ads',
            'foreign_currency': 'USD',
            'parallel_rate_dzd': 232.0,
            'spend_foreign': 25.0,
        })
        camp_b = fin_b['alter3d.ad.campaign'].with_company(self.company_b.id).create({
            'name': 'P22 Co B Meta Campaign',
            'company_id': self.company_b.id,
            'platform': 'meta_ads',
            'foreign_currency': 'EUR',
            'parallel_rate_dzd': 249.0,
            'spend_foreign': 30.0,
        })
        self.assertAlmostEqual(camp_a.true_spend_dzd, 5800.0, places=2)

        # Sales & Manager cannot read/search/group/export financial fields or mutate campaigns
        for non_fin_user in (self.sales_a, self.manager_a):
            u_env = self._as(non_fin_user, self.company_a)
            fmeta = u_env['alter3d.ad.campaign'].fields_get()
            self.assertNotIn('true_spend_dzd', fmeta)
            self.assertNotIn('net_profit_after_ads_dzd', fmeta)
            self.assertNotIn('parallel_rate_dzd', fmeta)

            with self.assertRaises(AccessError):
                u_env['alter3d.ad.campaign'].browse(camp_a.id).read(['true_spend_dzd'])
            with self.assertRaises(AccessError):
                u_env['alter3d.ad.campaign'].browse(camp_a.id).read(['net_roas_ratio'])
            with self.assertRaises(AccessError):
                u_env['alter3d.ad.campaign'].search([('true_spend_dzd', '>', 0)])
            with self.assertRaises(AccessError):
                u_env['alter3d.ad.campaign'].formatted_read_group(
                    domain=[], groupby=['platform'], aggregates=['true_spend_dzd:sum']
                )
            with self.assertRaises(AccessError):
                u_env['alter3d.ad.campaign'].browse(camp_a.id).export_data(['name', 'true_spend_dzd'])

            assert_all_write_routes_refused(
                self,
                u_env,
                'alter3d.ad.campaign',
                create_vals={
                    'name': 'Unauth Campaign',
                    'company_id': self.company_a.id,
                    'platform': 'meta_ads',
                    'foreign_currency': 'EUR',
                    'parallel_rate_dzd': 248.0,
                },
                target_rec=camp_a,
                write_vals={'name': 'Hijack'},
            )
            assert_refused(
                self,
                u_env['alter3d.parallel.fx.rate'].create,
                [{'company_id': self.company_a.id, 'currency_code': 'EUR', 'parallel_rate_dzd': 248.0}],
            )

        # Operator & Technician have zero access even to campaign headers
        for shop_user in (self.operator_a, self.tech_a):
            shop_env = self._as(shop_user, self.company_a)
            with self.assertRaises(AccessError):
                shop_env['alter3d.ad.campaign'].browse(camp_a.id).read(['name'])
            with self.assertRaises(AccessError):
                shop_env['alter3d.ad.campaign'].browse(camp_a.id).read(['true_spend_dzd'])

        # 2-company isolation across Finance A, Finance B, Owner Dual, and No-Grant Finance C
        assert_two_company_isolation(
            self,
            'alter3d.ad.campaign',
            camp_a,
            camp_b,
            users_by_grant={
                'only_a': self.finance_a,
                'only_b': self.finance_b,
                'dual': self.owner_dual,
                'no_grant': self.finance_c,
            },
            company_a=self.company_a,
            company_b=self.company_b,
            read_fields=['id', 'name', 'true_spend_dzd', 'net_roas_ratio'],
        )

        # Security audit regression: get_latest_parallel_rate must enforce Finance/Owner RBAC and company grant
        for unauth_u in (self.sales_a, self.operator_a, self.tech_a):
            with self.assertRaises(AccessError):
                self._as(unauth_u, self.company_a)['alter3d.parallel.fx.rate'].get_latest_parallel_rate(
                    company=self.company_a, currency_code='EUR'
                )
        with self.assertRaises(AccessError):
            self._as(self.finance_b, self.company_b)['alter3d.parallel.fx.rate'].get_latest_parallel_rate(
                company=self.company_a, currency_code='EUR'
            )
        self.assertGreater(
            self._as(self.finance_a, self.company_a)['alter3d.parallel.fx.rate'].get_latest_parallel_rate(
                company=self.company_a, currency_code='EUR'
            ),
            0.0,
        )
