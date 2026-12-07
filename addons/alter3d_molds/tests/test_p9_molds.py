import base64

from odoo import Command, api
from odoo.exceptions import AccessError, ValidationError
from odoo.service.model import call_kw
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.alter3d_security.tests.common_rc import (
    assert_company_validator_reflection,
    assert_state_unchanged,
    assert_two_company_isolation,
)


@tagged('post_install', '-at_install')
class TestPhase9Molds(TransactionCase):
    """Phase 9 (P9-01..P9-05, R-17, MOLDS-01, LEGAL-01, PRO-03, PRO-06, RC-1..RC-9) tests."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.company_b = cls.env.ref('alter3d_core.company_alter_candle_synthetic')
        cls.admin_user = cls.env.ref('base.user_admin')
        cls.settings = cls.env['alter3d.security.settings'].get_settings()

        cls.group_owner = cls.env.ref('alter3d_security.group_alter3d_owner')
        cls.group_manager = cls.env.ref('alter3d_security.group_alter3d_manager')
        cls.group_production = cls.env.ref('alter3d_security.group_alter3d_production')
        cls.group_operator = cls.env.ref('alter3d_security.group_alter3d_printer_operator')
        cls.group_sales = cls.env.ref('alter3d_security.group_alter3d_sales')
        cls.group_finance = cls.env.ref('alter3d_security.group_alter3d_finance')
        cls.group_warehouse = cls.env.ref('alter3d_security.group_alter3d_warehouse')

        Users = cls.env['res.users']
        cls.owner_a = Users.create({
            'name': 'P9 Owner A',
            'login': 'p9_owner_a',
            'email': 'p9.owner.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_b = Users.create({
            'name': 'P9 Owner B',
            'login': 'p9_owner_b',
            'email': 'p9.owner.b@synthetic.alter3d.local',
            'company_id': cls.company_b.id,
            'company_ids': [Command.set([cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_dual = Users.create({
            'name': 'P9 Owner Dual',
            'login': 'p9_owner_dual',
            'email': 'p9.owner.dual@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id, cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.production_a = Users.create({
            'name': 'P9 Production A',
            'login': 'p9_production_a',
            'email': 'p9.prod.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_production.id])],
        })
        cls.operator_a = Users.create({
            'name': 'P9 Operator A',
            'login': 'p9_operator_a',
            'email': 'p9.op.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_operator.id])],
        })
        cls.sales_a = Users.create({
            'name': 'P9 Sales A',
            'login': 'p9_sales_a',
            'email': 'p9.sales.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_sales.id])],
        })
        cls.finance_a = Users.create({
            'name': 'P9 Finance A',
            'login': 'p9_finance_a',
            'email': 'p9.finance.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_finance.id])],
        })
        cls.warehouse_a = Users.create({
            'name': 'P9 Warehouse A',
            'login': 'p9_warehouse_a',
            'email': 'p9.wh.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_warehouse.id])],
        })

        cls.settings.with_user(cls.admin_user).write({
            'primary_security_admin_user_id': cls.owner_a.id,
        })

        cls.uom_gram = cls.env.ref('uom.product_uom_gram')
        cls.uom_unit = cls.env.ref('uom.product_uom_unit')

        cls.wh_a = cls.env['stock.warehouse'].search([('company_id', '=', cls.company_a.id)], limit=1)
        if not cls.wh_a:
            cls.wh_a = cls.env['stock.warehouse'].create({
                'name': 'P9 Main WH A',
                'code': 'P9WA',
                'company_id': cls.company_a.id,
                'is_alter3d_main_warehouse': True,
            })
        cls.wh_a.alter3d_ensure_zones()

        cls.wh_b = cls.env['stock.warehouse'].search([('company_id', '=', cls.company_b.id)], limit=1)
        if not cls.wh_b:
            cls.wh_b = cls.env['stock.warehouse'].create({
                'name': 'P9 Main WH B',
                'code': 'P9WB',
                'company_id': cls.company_b.id,
                'is_alter3d_main_warehouse': True,
            })
        cls.wh_b.alter3d_ensure_zones()

        cls.customer_a = cls.env['res.partner'].with_company(cls.company_a.id).create({
            'name': 'Chocolaterie Alger Alpha (Synthetic)',
            'company_id': cls.company_a.id,
            'customer_rank': 1,
            'alter3d_partner_role': 'customer',
        })
        cls.customer_other = cls.env['res.partner'].with_company(cls.company_a.id).create({
            'name': 'Savonnerie Beta (Synthetic)',
            'company_id': cls.company_a.id,
            'customer_rank': 1,
            'alter3d_partner_role': 'customer',
        })
        cls.customer_b = cls.env['res.partner'].with_company(cls.company_b.id).create({
            'name': 'Candle Buyer B (Synthetic)',
            'company_id': cls.company_b.id,
            'customer_rank': 1,
            'alter3d_partner_role': 'customer',
        })

        Product = cls.env['product.product'].with_company(cls.company_a.id)
        cls.prod_plat_sil_food = Product.create({
            'name': 'Platinum RTV-2 Silicone Food-Grade (g)',
            'type': 'consu',
            'is_storable': True,
            'tracking': 'lot',
            'uom_id': cls.uom_gram.id,
            'company_id': cls.company_a.id,
            'alter3d_catalog_type': 'mold_silicone',
            'is_food_contact': True,
            'food_grade_cert_ref': 'CACQE-SIL-2026-01',
            'standard_price': 6.0,
        })
        cls.prod_tin_sil = Product.create({
            'name': 'Tin-Cure RTV-2 Silicone Non-Food (g)',
            'type': 'consu',
            'is_storable': True,
            'tracking': 'lot',
            'uom_id': cls.uom_gram.id,
            'company_id': cls.company_a.id,
            'alter3d_catalog_type': 'mold_silicone',
            'is_food_contact': False,
            'standard_price': 3.5,
        })
        cls.prod_petg_sheet_food = Product.create({
            'name': 'Clear PETG Thermoforming Sheet Food-Grade',
            'type': 'consu',
            'is_storable': True,
            'tracking': 'lot',
            'uom_id': cls.uom_unit.id,
            'company_id': cls.company_a.id,
            'alter3d_catalog_type': 'mold_silicone',
            'is_food_contact': True,
            'food_grade_cert_ref': 'CACQE-PETG-2026-88',
            'standard_price': 450.0,
        })
        cls.prod_uncert_sheet = Product.create({
            'name': 'Industrial HIPS Sheet (Uncertified)',
            'type': 'consu',
            'is_storable': True,
            'tracking': 'none',
            'uom_id': cls.uom_unit.id,
            'company_id': cls.company_a.id,
            'alter3d_catalog_type': 'mold_silicone',
            'is_food_contact': False,
            'standard_price': 300.0,
        })
        cls.prod_frp_resin = Product.create({
            'name': 'Fiberglass FRP Shell Resin & Mat (g)',
            'type': 'consu',
            'is_storable': True,
            'tracking': 'none',
            'uom_id': cls.uom_gram.id,
            'company_id': cls.company_a.id,
            'alter3d_catalog_type': 'mold_silicone',
            'standard_price': 2.2,
        })
        cls.prod_pc_raw = Product.create({
            'name': 'Polycarbonate Rigid Clamshell Resin (g)',
            'type': 'consu',
            'is_storable': True,
            'tracking': 'none',
            'uom_id': cls.uom_gram.id,
            'company_id': cls.company_a.id,
            'alter3d_catalog_type': 'mold_silicone',
            'standard_price': 4.0,
        })
        cls.prod_finished_mold = Product.create({
            'name': 'Finished Custom Mold (Stock Unit)',
            'type': 'consu',
            'is_storable': True,
            'tracking': 'none',
            'uom_id': cls.uom_unit.id,
            'company_id': cls.company_a.id,
            'alter3d_catalog_type': 'mold_silicone',
            'standard_price': 2500.0,
            'list_price': 12000.0,
        })
        cls.prod_mold_service = Product.create({
            'name': 'Custom Mold Engineering Service',
            'type': 'service',
            'company_id': cls.company_a.id,
            'list_price': 20000.0,
        })

        # Create traceable stock lots & seed initial stock via Phase 2 2-step stock request
        Lot = cls.env['stock.lot'].with_company(cls.company_a.id)
        cls.lot_plat_sil = Lot.create({
            'product_id': cls.prod_plat_sil_food.id,
            'company_id': cls.company_a.id,
            'is_food_contact': True,
            'food_grade_cert_ref': 'CACQE-LOT-SIL-01',
        })
        cls.lot_tin_sil = Lot.create({
            'product_id': cls.prod_tin_sil.id,
            'company_id': cls.company_a.id,
            'is_food_contact': False,
        })
        cls.lot_petg_food = Lot.create({
            'product_id': cls.prod_petg_sheet_food.id,
            'company_id': cls.company_a.id,
            'is_food_contact': True,
            'food_grade_cert_ref': 'CACQE-LOT-PETG-09',
        })

        wh_env = api.Environment(cls.env.cr, cls.warehouse_a.id, {'allowed_company_ids': [cls.company_a.id]})
        owner_env = api.Environment(cls.env.cr, cls.owner_a.id, {'allowed_company_ids': [cls.company_a.id]})
        req = wh_env['alter3d.stock.request'].with_company(cls.company_a.id).create({
            'company_id': cls.company_a.id,
            'warehouse_id': cls.wh_a.id,
            'location_id': cls.wh_a.lot_stock_id.id,
            'request_type': 'adjustment',
            'reason': 'Seed Phase 9 mold polymers, sheets, FRP & PC stock',
            'line_ids': [
                Command.create({'product_id': cls.prod_plat_sil_food.id, 'lot_id': cls.lot_plat_sil.id, 'counted_qty': 5000.0}),
                Command.create({'product_id': cls.prod_tin_sil.id, 'lot_id': cls.lot_tin_sil.id, 'counted_qty': 5000.0}),
                Command.create({'product_id': cls.prod_petg_sheet_food.id, 'lot_id': cls.lot_petg_food.id, 'counted_qty': 50.0}),
                Command.create({'product_id': cls.prod_uncert_sheet.id, 'counted_qty': 50.0}),
                Command.create({'product_id': cls.prod_frp_resin.id, 'counted_qty': 8000.0}),
                Command.create({'product_id': cls.prod_pc_raw.id, 'counted_qty': 3000.0}),
            ],
        })
        req.action_submit()
        owner_env['alter3d.stock.request'].browse(req.id).action_approve_and_post()

    def _as(self, user, company=None):
        co = company or user.company_id
        return api.Environment(self.env.cr, user.id, {'allowed_company_ids': [co.id]})

    def _make_verified_order(self, partner, total_amount=20000.0, verified_paid=10000.0):
        owner_env = self._as(self.owner_a, self.company_a)
        so_vals = {
            'partner_id': partner.id,
            'company_id': self.company_a.id,
            'order_line': [Command.create({
                'product_id': self.prod_mold_service.id,
                'product_uom_qty': 1.0,
                'price_unit': total_amount,
            })],
        }
        if 'alter3d_order_channel' in owner_env['sale.order']._fields:
            sel = owner_env['sale.order']._fields['alter3d_order_channel'].selection
            if isinstance(sel, list) and sel:
                so_vals['alter3d_order_channel'] = sel[0][0]
        so = owner_env['sale.order'].with_company(self.company_a.id).create(so_vals)
        if verified_paid > 0.0:
            pay = owner_env['alter3d.sale.payment'].create({
                'order_id': so.id,
                'kind': 'deposit',
                'method': 'cash',
                'amount': verified_paid,
                'reference': 'MOLD-DEP-50',
            })
            pay.action_owner_verify()
        return so

    def test_01_master_bucks_golden_rules_print_job_and_amortization(self):
        """P9-01, MOLDS-01 & R-17: Golden engineering rules, Print Job link, and upfront vs N-mold amortization."""
        assert_company_validator_reflection(self, self.env, ('alter3d.',))

        owner_env = self._as(self.owner_a, self.company_a)
        prod_env = self._as(self.production_a, self.company_a)

        # Golden Rule: Draft angle < 2.0 deg must be refused
        with self.assertRaises(ValidationError):
            prod_env['alter3d.mold.master'].create({
                'name': 'Bad Low-Draft Buck',
                'company_id': self.company_a.id,
                'mold_family': 'thermoformed_plastic',
                'draft_angle_deg': 1.2,
                'vent_holes_count': 4,
            })

        # Golden Rule: Thermoforming requires >= 1 micro vent hole
        with self.assertRaises(ValidationError):
            prod_env['alter3d.mold.master'].create({
                'name': 'Ventless Thermo Buck',
                'company_id': self.company_a.id,
                'mold_family': 'thermoformed_plastic',
                'draft_angle_deg': 3.0,
                'vent_holes_count': 0,
            })

        # Valid Master Positive Buck linked to CAD asset + Print Job
        master = prod_env['alter3d.mold.master'].create({
            'name': 'Chocolate Bar Master Buck',
            'company_id': self.company_a.id,
            'mold_family': 'thermoformed_plastic',
            'master_method': 'sla_resin',
            'draft_angle_deg': 3.0,
            'vent_holes_count': 8,
            'vent_diameter_mm': 0.4,
            'cavity_spacing_mm': 10.0,
            'is_food_contact': True,
            'food_grade_cert_ref': 'SLA-BIO-COAT-2026',
            'ip_ownership': 'alter3d_catalog',
            'estimated_life_pulls': 20,
        })
        asset = owner_env['alter3d.file.asset'].create({
            'name': 'chocolate_bar_buck.3mf',
            'company_id': self.company_a.id,
            'res_model': 'alter3d.mold.master',
            'res_id': master.id,
            'asset_kind': 'cad_3mf',
            'file_format': '3mf',
            'estimated_grams': 180.0,
            'estimated_hours': 5.0,
            'draft_filename': 'chocolate_bar_buck.3mf',
            'draft_file_data': base64.b64encode(b'SYNTHETIC_3MF_PAYLOAD_V1').decode('ascii'),
        })
        owner_env['alter3d.mold.master'].browse(master.id).write({
            'design_asset_id': asset.id,
            'design_version_id': asset.current_version_id.id,
            'manual_tooling_cost_dzd': 6000.0,
        })
        master_owner = owner_env['alter3d.mold.master'].browse(master.id)
        self.assertTrue(master_owner.design_sha256)
        pjob = master.action_create_master_print_job()
        self.assertEqual(pjob.job_type, 'mold_master')
        self.assertEqual(master.print_job_id.id, pjob.id)
        master.action_mark_ready()
        self.assertEqual(master.state, 'ready')

        # R-17 Upfront vs Amortized-Over-N costing comparison
        job_upfront = owner_env['alter3d.mold.job'].create({
            'company_id': self.company_a.id,
            'mold_family': 'thermoformed_plastic',
            'is_commercial': False,
            'internal_purpose': 'Catalog upfront check',
            'is_food_contact': True,
            'master_id': master.id,
            'master_cost_policy': 'upfront',
            'warehouse_id': self.wh_a.id,
            'primary_material_product_id': self.prod_petg_sheet_food.id,
            'primary_material_lot_id': self.lot_petg_food.id,
            'planned_primary_grams': 4.0,
            'molds_planned_qty': 4,
            'selling_price_dzd': 25000.0,
        })
        job_amort = owner_env['alter3d.mold.job'].create({
            'company_id': self.company_a.id,
            'mold_family': 'thermoformed_plastic',
            'is_commercial': False,
            'internal_purpose': 'Catalog N=20 amortization check',
            'is_food_contact': True,
            'master_id': master.id,
            'master_cost_policy': 'amortized_n',
            'amortize_over_molds': 20,
            'warehouse_id': self.wh_a.id,
            'primary_material_product_id': self.prod_petg_sheet_food.id,
            'primary_material_lot_id': self.lot_petg_food.id,
            'planned_primary_grams': 4.0,
            'molds_planned_qty': 4,
            'selling_price_dzd': 25000.0,
        })
        self.assertGreater(job_upfront.master_cost_absorbed_dzd, job_amort.master_cost_absorbed_dzd)
        self.assertAlmostEqual(
            job_amort.master_cost_absorbed_dzd,
            round((master_owner.master_creation_cost_dzd / 20.0) * 4, 2),
            places=2,
        )

    def test_02_all_five_mold_families_real_time_scrap_and_tooling_contract(self):
        """P9-02..P9-05, MOLDS-01 & R-17: All 5 mold families + real-time waste scrap + tooling cycle contract."""
        owner_env = self._as(self.owner_a, self.company_a)
        sales_env = self._as(self.sales_a, self.company_a)
        prod_env = self._as(self.production_a, self.company_a)
        Quant = self.env['stock.quant'].sudo()

        so_ok = self._make_verified_order(self.customer_a, total_amount=20000.0, verified_paid=12000.0)
        master_plat = owner_env['alter3d.mold.master'].create({
            'name': 'Artisan Soap Bar Master',
            'company_id': self.company_a.id,
            'mold_family': 'platinum_silicone',
            'draft_angle_deg': 2.5,
            'vent_holes_count': 4,
            'is_food_contact': True,
            'food_grade_cert_ref': 'PLAT-MASTER-CERT',
            'manual_tooling_cost_dzd': 3000.0,
        })
        master_plat.action_mark_ready()

        # 1) Platinum Silicone with real-time waste scrap (R-17) + Reusable Tooling Creation
        sil_before = Quant._get_available_quantity(self.prod_plat_sil_food, self.wh_a.lot_stock_id, lot_id=self.lot_plat_sil)
        fg_before = Quant._get_available_quantity(self.prod_finished_mold, self.wh_a.lot_stock_id)

        job_plat_sales = sales_env['alter3d.mold.job'].create({
            'company_id': self.company_a.id,
            'mold_family': 'platinum_silicone',
            'is_commercial': True,
            'partner_id': self.customer_a.id,
            'sale_order_id': so_ok.id,
            'selling_price_dzd': 20000.0,
            'is_food_contact': True,
            'master_id': master_plat.id,
            'warehouse_id': self.wh_a.id,
            'primary_material_product_id': self.prod_plat_sil_food.id,
            'primary_material_lot_id': self.lot_plat_sil.id,
            'planned_primary_grams': 450.0,
            'finished_mold_product_id': self.prod_finished_mold.id,
            'molds_planned_qty': 2,
            'create_reusable_tooling': True,
        })
        job_plat = prod_env['alter3d.mold.job'].browse(job_plat_sales.id)
        job_plat.action_lock_master_and_deposit()
        self.assertEqual(job_plat.state, 'master_ready')
        job_plat.action_pour_or_form()
        self.assertEqual(job_plat.state, 'in_production')

        # R-17: Spilled silicone pot deducted immediately into Scrap zone + consumption ledger
        job_plat.action_record_waste_scrap(45.0, reason='Spilled A+B silicone degassing pot')
        self.assertAlmostEqual(job_plat.waste_scrap_grams, 45.0, places=2)
        self.assertAlmostEqual(
            Quant._get_available_quantity(self.prod_plat_sil_food, self.wh_a.lot_stock_id, lot_id=self.lot_plat_sil),
            sil_before - 495.0,
            places=2,
        )
        self.assertAlmostEqual(
            Quant._get_available_quantity(self.prod_plat_sil_food, self.wh_a.alter3d_scrap_loc_id, lot_id=self.lot_plat_sil),
            45.0,
            places=2,
        )

        job_plat.action_mark_curing()
        job_plat.action_demold_qc()
        job_plat.action_complete_mold_job(produced_qty=2, scrapped_qty=0)
        self.assertEqual(job_plat.state, 'completed')
        self.assertEqual(master_plat.actual_pulls_count, 2)
        self.assertAlmostEqual(
            Quant._get_available_quantity(self.prod_finished_mold, self.wh_a.lot_stock_id),
            fg_before + 2.0,
            places=2,
        )
        self.assertTrue(job_plat.tooling_id)
        tooling = job_plat.tooling_id
        owner_env['alter3d.mold.tooling'].browse(tooling.id).write({'max_cycles': 3})
        self.assertEqual(tooling.sudo()._record_pour_cycles(cycles=2, source_ref='CND-001'), 2)
        self.assertEqual(tooling.state, 'ready')
        # Exceeding max_cycles refused!
        with self.assertRaises(ValidationError):
            tooling.sudo()._record_pour_cycles(cycles=2, source_ref='CND-OVER')
        # Hitting max_cycles (3) succeeds and auto-retires tooling!
        self.assertEqual(tooling.sudo()._record_pour_cycles(cycles=1, source_ref='CND-002'), 3)
        self.assertEqual(tooling.state, 'retired')
        with self.assertRaises(ValidationError):
            tooling.sudo()._record_pour_cycles(cycles=1, source_ref='CND-RETIRED')

        # 2) Composite Sink Lave-Main (30-40 Shore A Silicone Liner + Fiberglass FRP Shell)
        with self.assertRaises(ValidationError):
            prod_env['alter3d.mold.job'].create({
                'company_id': self.company_a.id,
                'mold_family': 'composite_mother_mold',
                'is_commercial': False,
                'internal_purpose': 'Too soft Shore A refusal check',
                'silicone_shore_hardness_a': 20,
                'warehouse_id': self.wh_a.id,
            })
        sink_job = prod_env['alter3d.mold.job'].create({
            'company_id': self.company_a.id,
            'mold_family': 'composite_mother_mold',
            'is_commercial': False,
            'internal_purpose': 'Lave-Main Bathroom Basin Mother Mold',
            'silicone_shore_hardness_a': 35,
            'frp_shell_layers': 4,
            'warehouse_id': self.wh_a.id,
            'primary_material_product_id': self.prod_tin_sil.id,
            'primary_material_lot_id': self.lot_tin_sil.id,
            'planned_primary_grams': 800.0,
            'secondary_material_product_id': self.prod_frp_resin.id,
            'planned_secondary_grams': 1200.0,
            'molds_planned_qty': 1,
        })
        sink_job.action_lock_master_and_deposit()
        sink_job.action_pour_or_form()
        sink_job.action_demold_qc()
        sink_job.action_complete_mold_job()
        self.assertEqual(sink_job.state, 'completed')
        self.assertGreater(owner_env['alter3d.mold.job'].browse(sink_job.id).frp_shell_cost_dzd, 0.0)

        # 3) Rigid 2-Piece Polycarbonate (PC) Pillar Candle Clamshell
        with self.assertRaises(ValidationError):
            prod_env['alter3d.mold.job'].create({
                'company_id': self.company_a.id,
                'mold_family': 'rigid_clamshell_pc',
                'is_commercial': False,
                'clamshell_halves': 1,
                'warehouse_id': self.wh_a.id,
            })
        pc_job = prod_env['alter3d.mold.job'].create({
            'company_id': self.company_a.id,
            'mold_family': 'rigid_clamshell_pc',
            'is_commercial': False,
            'internal_purpose': 'Ribbed Pillar Candle 2-Piece PC Clamshell',
            'pc_tooling_alloy': '7075_t6_aluminum',
            'clamshell_halves': 2,
            'warehouse_id': self.wh_a.id,
            'primary_material_product_id': self.prod_pc_raw.id,
            'planned_primary_grams': 300.0,
        })
        pc_job.action_lock_master_and_deposit()
        pc_job.action_pour_or_form()
        pc_job.action_demold_qc()
        pc_job.action_complete_mold_job()
        self.assertEqual(pc_job.state, 'completed')

        # 4) Thermoformed Clear PETG Chocolate Tray (Food-Contact)
        thermo_job = prod_env['alter3d.mold.job'].create({
            'company_id': self.company_a.id,
            'mold_family': 'thermoformed_plastic',
            'is_commercial': False,
            'internal_purpose': 'Clear PETG Chocolate Mold Tray',
            'is_food_contact': True,
            'thermo_sheet_polymer': 'petg',
            'thermo_sheet_thickness_mm': 0.8,
            'warehouse_id': self.wh_a.id,
            'primary_material_product_id': self.prod_petg_sheet_food.id,
            'primary_material_lot_id': self.lot_petg_food.id,
            'planned_primary_grams': 5.0,
            'molds_planned_qty': 5,
        })
        thermo_job.action_lock_master_and_deposit()
        thermo_job.action_pour_or_form()
        thermo_job.action_demold_qc()
        thermo_job.action_complete_mold_job()
        self.assertEqual(thermo_job.state, 'completed')

        # 5) Tin-Cure Silicone (Non-Food Craft Mold)
        tin_job = prod_env['alter3d.mold.job'].create({
            'company_id': self.company_a.id,
            'mold_family': 'tin_silicone',
            'is_commercial': False,
            'internal_purpose': 'Jesmonite Planter Mold (Non-Food)',
            'is_food_contact': False,
            'warehouse_id': self.wh_a.id,
            'primary_material_product_id': self.prod_tin_sil.id,
            'primary_material_lot_id': self.lot_tin_sil.id,
            'planned_primary_grams': 350.0,
        })
        tin_job.action_lock_master_and_deposit()
        tin_job.action_pour_or_form()
        tin_job.action_demold_qc()
        tin_job.action_complete_mold_job()
        self.assertEqual(tin_job.state, 'completed')

    def test_03_legal01_food_contact_hard_refusal_pro03_deposit_and_pro06_ip(self):
        """LEGAL-01 hard refusal, PRO-03 mandatory 50% verified deposit + Owner override, PRO-06 client-exclusive IP."""
        owner_env = self._as(self.owner_a, self.company_a)
        prod_env = self._as(self.production_a, self.company_a)
        sales_env = self._as(self.sales_a, self.company_a)

        # LEGAL-01: Food-Contact Tin-Cure Silicone MUST BE REFUSED
        with self.assertRaises(ValidationError):
            prod_env['alter3d.mold.job'].create({
                'company_id': self.company_a.id,
                'mold_family': 'tin_silicone',
                'is_commercial': False,
                'is_food_contact': True,
                'warehouse_id': self.wh_a.id,
            })

        # LEGAL-01: Food-Contact Uncertified raw sheet MUST BE REFUSED
        with self.assertRaises(ValidationError):
            prod_env['alter3d.mold.job'].create({
                'company_id': self.company_a.id,
                'mold_family': 'thermoformed_plastic',
                'is_commercial': False,
                'is_food_contact': True,
                'warehouse_id': self.wh_a.id,
                'primary_material_product_id': self.prod_uncert_sheet.id,
            })

        # PRO-06: Client-Exclusive Master Buck cannot be used for a different customer or internal catalog!
        excl_master = prod_env['alter3d.mold.master'].create({
            'name': 'Chocolaterie Alpha Exclusive Emblem Buck',
            'company_id': self.company_a.id,
            'mold_family': 'thermoformed_plastic',
            'draft_angle_deg': 3.5,
            'vent_holes_count': 6,
            'is_food_contact': True,
            'food_grade_cert_ref': 'EXCL-FOOD-2026',
            'ip_ownership': 'client_exclusive',
            'exclusive_partner_id': self.customer_a.id,
        })
        excl_master.action_mark_ready()
        with self.assertRaises(ValidationError):
            sales_env['alter3d.mold.job'].create({
                'company_id': self.company_a.id,
                'mold_family': 'thermoformed_plastic',
                'is_commercial': True,
                'partner_id': self.customer_other.id,
                'is_food_contact': True,
                'master_id': excl_master.id,
                'warehouse_id': self.wh_a.id,
            })

        # PRO-03: 40% verified deposit blocks lock -> 50% unblocks!
        so_partial = self._make_verified_order(self.customer_a, total_amount=10000.0, verified_paid=4000.0)
        job_dep_sales = sales_env['alter3d.mold.job'].create({
            'company_id': self.company_a.id,
            'mold_family': 'thermoformed_plastic',
            'is_commercial': True,
            'partner_id': self.customer_a.id,
            'sale_order_id': so_partial.id,
            'is_food_contact': True,
            'master_id': excl_master.id,
            'ip_ownership': 'client_exclusive',
            'warehouse_id': self.wh_a.id,
            'primary_material_product_id': self.prod_petg_sheet_food.id,
            'primary_material_lot_id': self.lot_petg_food.id,
            'planned_primary_grams': 2.0,
        })
        job_dep = prod_env['alter3d.mold.job'].browse(job_dep_sales.id)
        self.assertFalse(job_dep.deposit_gate_satisfied)
        with self.assertRaises(ValidationError):
            job_dep.action_lock_master_and_deposit()

        # Pay remaining 1,000 DA (reaching 5,000 / 10,000 = 50.0%) and Owner verifies
        pay2 = owner_env['alter3d.sale.payment'].create({
            'order_id': so_partial.id,
            'kind': 'deposit',
            'method': 'cash',
            'amount': 1000.0,
            'reference': 'MOLD-DEP-TOPUP',
        })
        pay2.action_owner_verify()
        job_dep.invalidate_recordset(['deposit_gate_satisfied', 'deposit_pct_paid'])
        self.assertTrue(job_dep.deposit_gate_satisfied)
        job_dep.action_lock_master_and_deposit()
        self.assertEqual(job_dep.state, 'master_ready')

        # PRO-03 Owner override: non-Owner refused, Owner logged
        so_unpaid = self._make_verified_order(self.customer_other, total_amount=15000.0, verified_paid=0.0)
        job_ov_sales = sales_env['alter3d.mold.job'].create({
            'company_id': self.company_a.id,
            'mold_family': 'tin_silicone',
            'is_commercial': True,
            'partner_id': self.customer_other.id,
            'sale_order_id': so_unpaid.id,
            'warehouse_id': self.wh_a.id,
            'primary_material_product_id': self.prod_tin_sil.id,
            'primary_material_lot_id': self.lot_tin_sil.id,
            'planned_primary_grams': 200.0,
        })
        job_ov = prod_env['alter3d.mold.job'].browse(job_ov_sales.id)
        with self.assertRaises(AccessError):
            sales_env['alter3d.mold.job'].browse(job_ov.id).action_owner_override_deposit('Sales forging override')
        with self.assertRaises(AccessError):
            job_ov.action_owner_override_deposit('Production forging override')
        owner_env['alter3d.mold.job'].browse(job_ov.id).action_owner_override_deposit('Trusted B2B contract')
        job_ov.action_lock_master_and_deposit()
        self.assertEqual(job_ov.state, 'master_ready')

    def test_04_cost_hiding_views_rc_isolation_and_call_kw_probes(self):
        """RC-1..RC-9, cost/commercial privacy, get_views() safety & @api.private call_kw blocks."""
        owner_a_env = self._as(self.owner_a, self.company_a)
        owner_b_env = self._as(self.owner_b, self.company_b)
        owner_dual_env = self._as(self.owner_dual, self.company_a)
        prod_env = self._as(self.production_a, self.company_a)
        op_env = self._as(self.operator_a, self.company_a)
        sales_env = self._as(self.sales_a, self.company_a)
        fin_env = self._as(self.finance_a, self.company_a)

        master_a = owner_a_env['alter3d.mold.master'].create({
            'name': 'Isolation Master A',
            'company_id': self.company_a.id,
            'mold_family': 'platinum_silicone',
            'draft_angle_deg': 3.0,
            'vent_holes_count': 4,
            'manual_tooling_cost_dzd': 5000.0,
        })
        master_b = owner_b_env['alter3d.mold.master'].create({
            'name': 'Isolation Master B',
            'company_id': self.company_b.id,
            'mold_family': 'rigid_clamshell_pc',
            'draft_angle_deg': 2.5,
            'vent_holes_count': 2,
        })
        assert_two_company_isolation(
            self,
            'alter3d.mold.master',
            master_a,
            master_b,
            {'only_a': self.owner_a, 'only_b': self.owner_b, 'dual': self.owner_dual},
            self.company_a,
            self.company_b,
            read_fields=['id', 'name', 'state'],
        )

        # Tooling cross-company check on _record_pour_cycles
        tooling_b = owner_b_env['alter3d.mold.tooling'].create({
            'name': 'Candle Tooling B',
            'company_id': self.company_b.id,
            'mold_family': 'rigid_clamshell_pc',
            'max_cycles': 50,
        })
        with self.assertRaises(AccessError):
            owner_a_env['alter3d.mold.tooling'].sudo(False).browse(tooling_b.id)._record_pour_cycles(1, 'CROSS')

        job_a = prod_env['alter3d.mold.job'].create({
            'company_id': self.company_a.id,
            'mold_family': 'platinum_silicone',
            'is_commercial': False,
            'internal_purpose': 'Privacy Probe Job',
            'master_id': master_a.id,
            'warehouse_id': self.wh_a.id,
            'primary_material_product_id': self.prod_plat_sil_food.id,
            'primary_material_lot_id': self.lot_plat_sil.id,
            'planned_primary_grams': 100.0,
        })

        # get_views() works cleanly for all workshop & commercial roles without stripped-field errors
        for env_role in (owner_a_env, fin_env, prod_env, op_env, sales_env):
            for model_name in ('alter3d.mold.master', 'alter3d.mold.tooling', 'alter3d.mold.job', 'alter3d.mold.consumption'):
                views = env_role[model_name].get_views([(False, 'list'), (False, 'form')])
                self.assertIn('views', views)

        # Strict Cost-Hiding on Sales, Production & Operator
        for env_restricted in (sales_env, prod_env, op_env):
            fg = env_restricted['alter3d.mold.job'].fields_get()
            self.assertNotIn('total_production_cost_dzd', fg)
            self.assertNotIn('margin_dzd', fg)
            rows = env_restricted['alter3d.mold.job'].browse(job_a.id).read()
            self.assertNotIn('total_production_cost_dzd', rows[0])
            with self.assertRaises(AccessError):
                env_restricted['alter3d.mold.job'].browse(job_a.id).read(['total_production_cost_dzd'])
            with self.assertRaises(AccessError):
                env_restricted['alter3d.mold.job']._read_group([], groupby=[], aggregates=['total_production_cost_dzd:sum'])
            with self.assertRaises(AccessError):
                env_restricted['alter3d.mold.job'].formatted_read_group([], groupby=[], aggregates=['margin_dzd:sum'])
            with self.assertRaises(AccessError):
                env_restricted['alter3d.mold.job'].search([('total_production_cost_dzd', '>', 0.0)])

        # Operator cannot read commercial partner / SO / price fields
        op_fg = op_env['alter3d.mold.job'].fields_get()
        self.assertNotIn('partner_id', op_fg)
        self.assertNotIn('selling_price_dzd', op_fg)

        # State-forge & @api.private call_kw probes
        with self.assertRaises(AccessError):
            call_kw(owner_a_env['alter3d.mold.job'], 'write', [[job_a.id], {'state': 'completed'}], {})
        with self.assertRaises(AccessError):
            call_kw(owner_a_env['alter3d.mold.job'], '_write_mold_guarded', [[job_a.id], {'state': 'completed'}], {})
        with self.assertRaises(AccessError):
            call_kw(owner_a_env['alter3d.mold.master'], '_write_master_guarded', [[master_a.id], {'state': 'ready'}], {})
        with self.assertRaises(AccessError):
            call_kw(owner_a_env['alter3d.mold.tooling'], '_record_pour_cycles', [[tooling_b.id], 1], {})

        # Unchanged state check on failed direct write
        assert_state_unchanged(
            self,
            self.env,
            ['alter3d.mold.job'],
            lambda: owner_a_env['alter3d.mold.job'].browse(job_a.id).write({'state': 'in_production'}),
        )

        # Sales cannot perform workshop pour or lock actions
        with self.assertRaises(AccessError):
            sales_env['alter3d.mold.job'].browse(job_a.id).action_lock_master_and_deposit()

        # F2 regression: post-Draft freeze stops LEGAL-01 tin->platinum swap & PRO-03 pricing edits
        so_f2 = self._make_verified_order(self.customer_a, total_amount=18000.0, verified_paid=9000.0)
        job_f2_sales = sales_env['alter3d.mold.job'].create({
            'company_id': self.company_a.id,
            'mold_family': 'tin_silicone',
            'is_commercial': True,
            'partner_id': self.customer_a.id,
            'sale_order_id': so_f2.id,
            'selling_price_dzd': 18000.0,
            'is_food_contact': False,
            'warehouse_id': self.wh_a.id,
            'primary_material_product_id': self.prod_tin_sil.id,
            'primary_material_lot_id': self.lot_tin_sil.id,
            'planned_primary_grams': 200.0,
        })
        job_f2_prod = prod_env['alter3d.mold.job'].browse(job_f2_sales.id)
        job_f2_prod.action_lock_master_and_deposit()
        job_f2_prod.action_pour_or_form()
        job_f2_prod.action_demold_qc()
        self.assertEqual(job_f2_prod.state, 'qc_pending')

        for actor_env in (sales_env, prod_env, op_env, owner_a_env):
            job_proxy = actor_env['alter3d.mold.job']
            with self.assertRaises(AccessError):
                call_kw(job_proxy, 'write', [[job_f2_sales.id], {
                    'mold_family': 'platinum_silicone',
                    'primary_material_product_id': self.prod_plat_sil_food.id,
                    'is_food_contact': True,
                }], {})
        with self.assertRaises(AccessError):
            call_kw(sales_env['alter3d.mold.job'], 'write', [[job_f2_sales.id], {'selling_price_dzd': 100.0}], {})
        with self.assertRaises(AccessError):
            call_kw(sales_env['alter3d.mold.job'], 'write', [[job_f2_sales.id], {'notes': 'Sales touching locked job'}], {})
        job_f2_prod.write({'notes': 'QC verified post-pour note'})
        self.assertEqual(job_f2_prod.mold_family, 'tin_silicone')
        self.assertFalse(job_f2_prod.is_food_contact)
