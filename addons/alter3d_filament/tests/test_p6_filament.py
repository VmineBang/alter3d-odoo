import uuid

import odoo
from odoo import Command, SUPERUSER_ID, api
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.service.model import call_kw
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.alter3d_security.tests.common_rc import (
    assert_company_validator_reflection,
    assert_state_unchanged,
    assert_two_company_isolation,
    run_two_cursor_race,
)


@tagged('post_install', '-at_install')
class TestPhase6Filament(TransactionCase):
    """Phase 6 (P6-01..P6-07, R-16, D-4 Option A, 0g Refusal, RC-7 Concurrency, LEGAL-01, Cost Hiding) tests."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.company_b = cls.env.ref('alter3d_core.company_alter_candle_synthetic')
        cls.admin_user = cls.env.ref('base.user_admin')
        cls.settings = cls.env['alter3d.security.settings'].get_settings()

        cls.group_owner = cls.env.ref('alter3d_security.group_alter3d_owner')
        cls.group_sales = cls.env.ref('alter3d_security.group_alter3d_sales')
        cls.group_finance = cls.env.ref('alter3d_security.group_alter3d_finance')
        cls.group_operator = cls.env.ref('alter3d_security.group_alter3d_printer_operator')
        cls.group_warehouse = cls.env.ref('alter3d_security.group_alter3d_warehouse')

        Users = cls.env['res.users']
        cls.owner_a = Users.create({
            'name': 'P6 Owner A',
            'login': 'p6_owner_a',
            'email': 'p6.owner.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_b = Users.create({
            'name': 'P6 Owner B',
            'login': 'p6_owner_b',
            'email': 'p6.owner.b@synthetic.alter3d.local',
            'company_id': cls.company_b.id,
            'company_ids': [Command.set([cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_dual = Users.create({
            'name': 'P6 Owner Dual',
            'login': 'p6_owner_dual',
            'email': 'p6.owner.dual@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id, cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.sales_a = Users.create({
            'name': 'P6 Sales A',
            'login': 'p6_sales_a',
            'email': 'p6.sales.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_sales.id])],
        })
        cls.operator_a = Users.create({
            'name': 'P6 Operator A',
            'login': 'p6_operator_a',
            'email': 'p6.operator.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_operator.id])],
        })
        cls.warehouse_a = Users.create({
            'name': 'P6 Warehouse A',
            'login': 'p6_warehouse_a',
            'email': 'p6.warehouse.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_warehouse.id])],
        })

        cls.settings.with_user(cls.admin_user).write({
            'primary_security_admin_user_id': cls.owner_a.id,
        })

        cls.uom_gram = cls.env.ref('uom.product_uom_gram')
        cls.wh_a = cls.env['stock.warehouse'].search([('company_id', '=', cls.company_a.id)], limit=1)
        if not cls.wh_a:
            cls.wh_a = cls.env['stock.warehouse'].create({
                'name': 'P6 Main WH A',
                'code': 'P6WA',
                'company_id': cls.company_a.id,
                'is_alter3d_main_warehouse': True,
            })
        cls.wh_a.alter3d_ensure_zones()

        cls.wh_b = cls.env['stock.warehouse'].search([('company_id', '=', cls.company_b.id)], limit=1)
        if not cls.wh_b:
            cls.wh_b = cls.env['stock.warehouse'].create({
                'name': 'P6 Main WH B',
                'code': 'P6WB',
                'company_id': cls.company_b.id,
                'is_alter3d_main_warehouse': True,
            })
        cls.wh_b.alter3d_ensure_zones()

        cls.pla_product_a = cls.env['product.product'].with_company(cls.company_a.id).create({
            'name': 'Bambu PLA Basic Black (g)',
            'type': 'consu',
            'is_storable': True,
            'tracking': 'lot',
            'uom_id': cls.uom_gram.id,
            'company_id': cls.company_a.id,
            'alter3d_catalog_type': 'filament',
            'alter3d_material_type': 'pla',
            'standard_price': 3.333333,
        })
        cls.petg_food_product_a = cls.env['product.product'].with_company(cls.company_a.id).create({
            'name': 'Food-Grade PETG Clear (g)',
            'type': 'consu',
            'is_storable': True,
            'tracking': 'lot',
            'uom_id': cls.uom_gram.id,
            'company_id': cls.company_a.id,
            'alter3d_catalog_type': 'filament',
            'alter3d_material_type': 'petg',
            'is_food_contact': True,
            'food_grade_cert_ref': 'CACQE-DZ-2026-0091',
            'standard_price': 4.5,
        })

    def _as_user(self, user, company=None):
        co = company or user.company_id
        return api.Environment(self.env.cr, user.id, {'allowed_company_ids': [co.id]})

    def _seed_lot_stock(self, owner_env, product, lot, qty, warehouse=None, location=None):
        wh = warehouse or self.wh_a
        loc = location or wh.lot_stock_id
        req = owner_env['alter3d.stock.request'].with_company(wh.company_id.id).create({
            'company_id': wh.company_id.id,
            'warehouse_id': wh.id,
            'location_id': loc.id,
            'request_type': 'adjustment',
            'reason': f'Seed {qty} stock on {lot.name}',
            'line_ids': [Command.create({
                'product_id': product.id,
                'lot_id': lot.id,
                'counted_qty': qty,
            })],
        })
        req.action_submit()
        req.action_approve_and_post()
        return req

    def test_01_d4_option_a_activation_0g_and_auto_stock_move_plus_r16_tolerance(self):
        """P6-01, P6-03, P6-06, R-16 & D-4 Option A: 0g activation, auto stock move, tolerance & 0.01 DA snapshot."""
        wh_env = self._as_user(self.warehouse_a, self.company_a)
        owner_env = self._as_user(self.owner_a, self.company_a)
        op_env = self._as_user(self.operator_a, self.company_a)
        Quant = self.env['stock.quant'].sudo()

        lot_pla = owner_env['stock.lot'].with_company(self.company_a.id).create({
            'product_id': self.pla_product_a.id,
            'company_id': self.company_a.id,
            'alter3d_supplier_lot_ref': 'BAMBU-BATCH-01',
        })

        # Step 1: Seed 1000g sealed spool into Stock zone via Phase 2 2-Step Stock Request (R-08)
        req = wh_env['alter3d.stock.request'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'warehouse_id': self.wh_a.id,
            'location_id': self.wh_a.lot_stock_id.id,
            'request_type': 'adjustment',
            'reason': 'Initial 1000g PLA spool count',
            'line_ids': [Command.create({
                'product_id': self.pla_product_a.id,
                'lot_id': lot_pla.id,
                'counted_qty': 1000.0,
            })],
        })
        req.action_submit()
        owner_env['alter3d.stock.request'].browse(req.id).action_approve_and_post()
        self.assertAlmostEqual(
            Quant._get_available_quantity(self.pla_product_a, self.wh_a.lot_stock_id, lot_id=lot_pla),
            1000.0,
            places=2,
        )

        # Step 2: Create & Activate physical spool -> transfers Stock -> Open Spools with 0g consumed (P6-01)!
        spool = owner_env['alter3d.filament.spool'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'product_id': self.pla_product_a.id,
            'lot_id': lot_pla.id,
            'warehouse_id': self.wh_a.id,
            'material_type': 'PLA',
            'color_name': 'Black',
            'initial_net_grams': 1000.0,
            'tare_weight_grams': 220.0,
            'spool_purchase_cost_dzd': 3330.00,
            'unit_cost_per_g': 3.33,
        })
        self.assertEqual(spool.state, 'sealed')
        self.assertFalse(spool.finish, 'Unrecorded surface finish must default to False (unassigned).')
        self.assertEqual(spool.color_hex, '#222222')
        spool.write({'finish': 'matte', 'color_hex': '#1f1c24'})
        self.assertEqual(spool.finish, 'matte')
        self.assertEqual(spool.color_hex, '#1f1c24')
        spool_views = owner_env['alter3d.filament.spool'].get_views([(False, 'list'), (False, 'form'), (False, 'search')])
        for vtype in ('list', 'form', 'search'):
            self.assertIn('finish', spool_views['views'][vtype]['arch'])
            self.assertIn('color_hex', spool_views['views'][vtype]['arch'])
        self.assertAlmostEqual(spool.gross_weight_grams, 1220.0, places=2)

        spool.action_activate()
        self.assertEqual(spool.state, 'active')
        self.assertAlmostEqual(spool.remaining_grams, 1000.0, places=2)
        self.assertAlmostEqual(spool.consumed_grams, 0.0, places=2)
        self.assertTrue(spool.activation_picking_id)
        # Native stock moved to Open Spools; total company stock is still 1000.0g!
        self.assertAlmostEqual(
            Quant._get_available_quantity(self.pla_product_a, self.wh_a.lot_stock_id, lot_id=lot_pla),
            0.0,
            places=2,
        )
        self.assertAlmostEqual(
            Quant._get_available_quantity(self.pla_product_a, self.wh_a.alter3d_open_spools_loc_id, lot_id=lot_pla),
            1000.0,
            places=2,
        )

        # Step 3: Run Print Job + Attempt with R-16 purge variance (+12g on 100g estimate -> within ±15g!)
        job = owner_env['alter3d.print.job'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'job_type': 'internal',
            'required_material': 'PLA',
            'part_ids': [Command.create({'name': 'Fixture', 'estimated_grams': 90.0, 'estimated_purge_grams': 10.0, 'estimated_hours': 1.5})],
        })
        job.action_approve_design()
        job.action_auto_allocate_spool()
        self.assertEqual(job.allocated_spool_id.id, spool.id)
        job.action_queue()

        att = op_env['alter3d.print.attempt'].browse(job.attempt_ids[0].id)
        att.action_start_printing()
        cons = att.action_record_spool_consumption(grams=112.0, idempotency_key='IDEM-ATT-1')
        self.assertTrue(cons.within_purge_tolerance)
        self.assertTrue(cons.stock_picking_id)
        # 112.0 * 3.33 = 372.96 DA (0.01 DA rounding, R-16 & D-1!)
        self.assertAlmostEqual(cons.sudo().cost_snapshot_dzd, 372.96, places=2)
        self.assertAlmostEqual(spool.remaining_grams, 888.0, places=2)
        self.assertAlmostEqual(
            Quant._get_available_quantity(self.pla_product_a, self.wh_a.alter3d_open_spools_loc_id, lot_id=lot_pla),
            888.0,
            places=2,
        )

        # Idempotent retry with same key does NOT double-deduct (P6-05)!
        retry_cons = op_env['alter3d.filament.spool'].browse(spool.id).action_consume_grams(
            grams=112.0,
            job=job.id,
            attempt=att.id,
            idempotency_key='IDEM-ATT-1',
        )
        self.assertEqual(retry_cons.id, cons.id)
        self.assertAlmostEqual(spool.remaining_grams, 888.0, places=2)

        # Out-of-tolerance variance (+40g on 100g estimate > ±15g AND > ±10%) refused for Operator without reason!
        with self.assertRaises(ValidationError):
            op_env['alter3d.filament.spool'].browse(spool.id).action_consume_grams(
                grams=140.0,
                estimated_grams=100.0,
            )
        self.assertAlmostEqual(spool.remaining_grams, 888.0, places=2)

        # P6-06: Changing product standard_price later NEVER alters historical cost_snapshot_dzd!
        self.pla_product_a.sudo().write({'standard_price': 9.99})
        cons.invalidate_recordset()
        self.assertAlmostEqual(cons.sudo().cost_snapshot_dzd, 372.96, places=2)
        with self.assertRaises(AccessError):
            cons.sudo().write({'consumed_grams': 1.0})
        with self.assertRaises(AccessError):
            cons.sudo().unlink()

    def test_02_strict_0g_and_insufficient_refusal_plus_weight_wizard_and_legal01(self):
        """Strict <= 0g / depleted / insufficient refusal leaving DB untouched (RC-5), wizard & LEGAL-01."""
        owner_env = self._as_user(self.owner_a, self.company_a)
        op_env = self._as_user(self.operator_a, self.company_a)
        sales_env = self._as_user(self.sales_a, self.company_a)

        lot_small = owner_env['stock.lot'].with_company(self.company_a.id).create({
            'product_id': self.pla_product_a.id,
            'company_id': self.company_a.id,
        })

        # Creating a <= 0g spool must fail leaving DB untouched (RC-5)
        assert_state_unchanged(
            self,
            owner_env,
            ['alter3d.filament.spool'],
            lambda: owner_env['alter3d.filament.spool'].create({
                'company_id': self.company_a.id,
                'product_id': self.pla_product_a.id,
                'lot_id': lot_small.id,
                'warehouse_id': self.wh_a.id,
                'initial_net_grams': 0.0,
                'remaining_grams': 0.0,
            }),
        )

        spool_50 = owner_env['alter3d.filament.spool'].create({
            'company_id': self.company_a.id,
            'product_id': self.pla_product_a.id,
            'lot_id': lot_small.id,
            'warehouse_id': self.wh_a.id,
            'material_type': 'PLA',
            'initial_net_grams': 50.0,
            'remaining_grams': 50.0,
            'tare_weight_grams': 200.0,
            'unit_cost_per_g': 4.0,
        })

        # Consuming before activation (sealed) must raise ValidationError leaving DB untouched
        assert_state_unchanged(
            self,
            owner_env,
            ['alter3d.filament.consumption'],
            lambda: spool_50.action_consume_grams(10.0),
        )
        self.assertAlmostEqual(spool_50.remaining_grams, 50.0, places=2)

        self._seed_lot_stock(owner_env, self.pla_product_a, lot_small, 50.0)
        spool_50.action_activate()
        # F4: Operator cannot forge remaining_grams via write() or forged install_mode context (RC-5 untouched)
        exc_w1 = assert_state_unchanged(
            self,
            owner_env,
            ['alter3d.filament.spool', 'alter3d.filament.consumption'],
            lambda: call_kw(
                op_env['alter3d.filament.spool'],
                'write',
                [[spool_50.id], {'remaining_grams': 5000.0}],
                {'context': {'install_mode': True}},
            ),
        )
        self.assertIsInstance(exc_w1, AccessError)
        self.assertAlmostEqual(spool_50.remaining_grams, 50.0, places=2)

        # Consuming 60g from a 50g spool must raise ValidationError leaving 50g untouched!
        assert_state_unchanged(
            self,
            owner_env,
            ['alter3d.filament.consumption'],
            lambda: spool_50.action_consume_grams(60.0),
        )
        self.assertAlmostEqual(spool_50.remaining_grams, 50.0, places=2)

        # Consume exact 50g -> transitions to depleted (0g)
        spool_50.action_consume_grams(50.0, is_waste=True, failure_tag='nozzle')
        self.assertEqual(spool_50.state, 'depleted')
        self.assertAlmostEqual(spool_50.remaining_grams, 0.0, places=2)

        # F4: Operator cannot revive a 0g depleted spool via write(), _write_spool_guarded(), or weight wizard!
        exc_w2 = assert_state_unchanged(
            self,
            owner_env,
            ['alter3d.filament.spool', 'alter3d.filament.consumption'],
            lambda: call_kw(
                op_env['alter3d.filament.spool'],
                'write',
                [[spool_50.id], {'state': 'active', 'remaining_grams': 250.0}],
                {'context': {'install_mode': True}},
            ),
        )
        self.assertIsInstance(exc_w2, AccessError)
        with self.assertRaises(AccessError):
            call_kw(
                op_env['alter3d.filament.spool'],
                '_write_spool_guarded',
                [[spool_50.id], {'state': 'active', 'remaining_grams': 250.0}],
                {},
            )
        op_revive_wiz = op_env['alter3d.spool.weight.wizard'].create({
            'spool_id': spool_50.id,
            'input_mode': 'gross_scale',
            'measured_weight_grams': 285.0,
            'reason_tag': 'scale_sync',
        })
        exc_w3 = assert_state_unchanged(
            self,
            owner_env,
            ['alter3d.filament.spool', 'alter3d.filament.consumption'],
            lambda: op_revive_wiz.action_apply_weight_update(),
        )
        self.assertIsInstance(exc_w3, AccessError)
        self.assertEqual(spool_50.state, 'depleted')
        self.assertAlmostEqual(spool_50.remaining_grams, 0.0, places=2)

        # Re-activating or consuming from a 0g depleted spool MUST raise ValidationError leaving DB untouched!
        with self.assertRaises(ValidationError):
            spool_50.action_activate()
        assert_state_unchanged(
            self,
            owner_env,
            ['alter3d.filament.consumption'],
            lambda: spool_50.action_consume_grams(1.0),
        )

        # R-16 / F4: Owner 1-Click Update Spool Weight Wizard reactivates depleted spool (245g gross - 200g tare = 45g net)
        wiz = owner_env['alter3d.spool.weight.wizard'].create({
            'spool_id': spool_50.id,
            'input_mode': 'gross_scale',
            'measured_weight_grams': 245.0,
            'reason_tag': 'scale_sync',
        })
        wiz.action_apply_weight_update()
        spool_50.invalidate_recordset()
        self.assertEqual(spool_50.state, 'active')
        self.assertAlmostEqual(spool_50.remaining_grams, 45.0, places=2)

        # Routine Operator downward bench scale sync (238g gross - 200g tare = 38g net) succeeds via wizard
        op_sync_wiz = op_env['alter3d.spool.weight.wizard'].create({
            'spool_id': spool_50.id,
            'input_mode': 'gross_scale',
            'measured_weight_grams': 238.0,
            'reason_tag': 'scale_sync',
        })
        op_sync_wiz.action_apply_weight_update()
        spool_50.invalidate_recordset()
        self.assertAlmostEqual(spool_50.remaining_grams, 38.0, places=2)
        # Operator inflating weight beyond R-16 tolerance (+100g) is blocked
        op_inflate_wiz = op_env['alter3d.spool.weight.wizard'].create({
            'spool_id': spool_50.id,
            'input_mode': 'gross_scale',
            'measured_weight_grams': 338.0,
            'reason_tag': 'scale_sync',
        })
        with self.assertRaises(AccessError):
            op_inflate_wiz.action_apply_weight_update()
        self.assertAlmostEqual(spool_50.remaining_grams, 38.0, places=2)

        # LEGAL-01: Food-contact Print Job refuses non-food PLA spool, accepts certified PETG spool!
        food_job = owner_env['alter3d.print.job'].create({
            'company_id': self.company_a.id,
            'job_type': 'internal',
            'is_food_contact': True,
            'required_material': 'PETG',
            'part_ids': [Command.create({'name': 'Cookie Cutter', 'material_type': 'PETG', 'estimated_grams': 25.0, 'estimated_hours': 0.8})],
        })
        food_job.action_approve_design()
        with self.assertRaises(ValidationError):
            spool_50.action_consume_grams(25.0, job=food_job)

        lot_food = owner_env['stock.lot'].create({
            'product_id': self.petg_food_product_a.id,
            'company_id': self.company_a.id,
        })
        lot_food.action_verify_food_contact()
        self._seed_lot_stock(owner_env, self.petg_food_product_a, lot_food, 500.0)
        spool_food = owner_env['alter3d.filament.spool'].create({
            'company_id': self.company_a.id,
            'product_id': self.petg_food_product_a.id,
            'lot_id': lot_food.id,
            'warehouse_id': self.wh_a.id,
            'material_type': 'PETG',
            'initial_net_grams': 500.0,
            'remaining_grams': 500.0,
            'unit_cost_per_g': 4.5,
        })
        spool_food.action_activate()
        self.assertTrue(spool_food.is_food_contact)
        self.assertEqual(spool_food.food_grade_cert_ref, 'CACQE-DZ-2026-0091')
        spool_food.action_consume_grams(25.0, job=food_job)
        self.assertAlmostEqual(spool_food.remaining_grams, 475.0, places=2)

        # B-01 / B-04 Cost-Hiding on Spool & Consumption for Sales and Operator
        for r_env in (sales_env, op_env):
            self.assertNotIn('unit_cost_per_g', r_env['alter3d.filament.spool'].fields_get())
            self.assertNotIn('cost_snapshot_dzd', r_env['alter3d.filament.consumption'].fields_get())
            with self.assertRaises(AccessError):
                r_env['alter3d.filament.spool'].browse(spool_food.id).read(['unit_cost_per_g'])
            with self.assertRaises(AccessError):
                r_env['alter3d.filament.spool']._read_group([], groupby=[], aggregates=['remaining_value_dzd:sum'])
            with self.assertRaises(AccessError):
                r_env['alter3d.filament.consumption'].formatted_read_group([], groupby=[], aggregates=['cost_snapshot_dzd:sum'])

        # RC-3 Cross-Company Isolation & RC-9 Reflection & @api.private call_kw
        assert_company_validator_reflection(self, self.env, ('alter3d.',))
        prod_b = self.env['product.product'].with_company(self.company_b.id).create({
            'name': 'Candle PLA Fixture B',
            'type': 'consu',
            'tracking': 'lot',
            'company_id': self.company_b.id,
        })
        lot_b = self.env['stock.lot'].with_company(self.company_b.id).create({
            'product_id': prod_b.id,
            'company_id': self.company_b.id,
        })
        spool_b = self._as_user(self.owner_b, self.company_b)['alter3d.filament.spool'].create({
            'company_id': self.company_b.id,
            'product_id': prod_b.id,
            'lot_id': lot_b.id,
            'warehouse_id': self.wh_b.id,
            'material_type': 'PLA',
            'initial_net_grams': 500.0,
        })
        assert_two_company_isolation(
            self,
            'alter3d.filament.spool',
            spool_food,
            spool_b,
            {'only_a': self.owner_a, 'only_b': self.owner_b, 'dual': self.owner_dual},
            self.company_a,
            self.company_b,
            read_fields=['id', 'name', 'remaining_grams'],
        )
        with self.assertRaises(AccessError):
            call_kw(sales_env['alter3d.filament.spool'].browse(spool_food.id), '_consume_grams_atomic', [10.0], {})

    def test_05_filament_brands_unbranded_and_clean_grams(self):
        """Pic 11: Clean whole-gram digits (12, 0), brand selection, product.template & spool photo database."""
        import base64 as _b64

        owner_env = self._as_user(self.owner_a, self.company_a)
        Spool = owner_env['alter3d.filament.spool']
        Cons = owner_env['alter3d.filament.consumption']
        for fname in ('initial_net_grams', 'tare_weight_grams', 'remaining_grams', 'consumed_grams', 'gross_weight_grams'):
            self.assertEqual(Spool._fields[fname].get_digits(owner_env), (12, 0), f'{fname} must have 0 trailing decimal places')
        self.assertEqual(Spool._fields['unit_cost_per_g'].get_digits(owner_env), (12, 4))
        for fname in ('estimated_grams', 'consumed_grams', 'remaining_after_grams'):
            self.assertEqual(Cons._fields[fname].get_digits(owner_env), (12, 0))
        self.assertEqual(Cons._fields['unit_cost_per_g_snapshot'].get_digits(owner_env), (12, 4))
        Wiz = owner_env['alter3d.spool.weight.wizard']
        self.assertEqual(Wiz._fields['measured_weight_grams'].get_digits(owner_env), (12, 0))
        self.assertEqual(Wiz._fields['preview_net_grams'].get_digits(owner_env), (12, 0))

        tmpl = owner_env['product.template'].with_company(self.company_a.id).create({
            'name': 'Bambu PLA Matte Blue (Test)',
            'type': 'consu',
            'tracking': 'lot',
            'company_id': self.company_a.id,
            'is_alter3d_filament': True,
            'filament_brand': 'bambu_lab',
            'filament_material': 'PLA',
            'filament_color_name': 'Cobalt Blue',
            'filament_color_hex': '#166FFF',
            'filament_finish': 'matte',
        })
        self.assertTrue(tmpl.image_1920)
        self.assertTrue(tmpl.filament_official_url.startswith('https://'))
        img_bambu_blue = tmpl.image_1920
        self.assertEqual(_b64.b64decode(img_bambu_blue)[:8], b'\x89PNG\r\n\x1a\n')

        tmpl.write({'filament_brand': 'prusament', 'filament_color_hex': '#F97316'})
        self.assertNotEqual(tmpl.image_1920, img_bambu_blue)

        lot_gen = owner_env['stock.lot'].with_company(self.company_a.id).create({
            'product_id': self.pla_product_a.id,
            'company_id': self.company_a.id,
        })
        spool_gen = Spool.with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'product_id': self.pla_product_a.id,
            'lot_id': lot_gen.id,
            'warehouse_id': self.wh_a.id,
            'filament_brand': 'generic_local',
            'material_type': 'PLA',
            'color_name': 'Emerald Green',
            'color_hex': '#16A34A',
            'initial_net_grams': 1000.0,
        })
        self.assertFalse(spool_gen.finish)
        self.assertEqual(spool_gen.filament_brand, 'generic_local')
        self.assertTrue(spool_gen.image_1920)
        self.assertEqual(_b64.b64decode(spool_gen.image_1920)[:8], b'\x89PNG\r\n\x1a\n')
        img_unbranded = spool_gen.image_1920

        spool_gen.write({'filament_brand': 'bambu_lab'})
        self.assertNotEqual(spool_gen.image_1920, img_unbranded)

        # Low #8: 4-decimal unit_cost_per_g avoids ±5 DA/kg drift + SQL integer gram rounding
        lot_prec = owner_env['stock.lot'].with_company(self.company_a.id).create({
            'product_id': self.pla_product_a.id,
            'company_id': self.company_a.id,
        })
        self._seed_lot_stock(owner_env, self.pla_product_a, lot_prec, 1000.0)
        spool_prec = Spool.with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'product_id': self.pla_product_a.id,
            'lot_id': lot_prec.id,
            'warehouse_id': self.wh_a.id,
            'material_type': 'PLA',
            'initial_net_grams': 1000.0,
            'spool_purchase_cost_dzd': 3335.0,
        })
        self.assertAlmostEqual(spool_prec.unit_cost_per_g, 3.335, places=4)
        self.assertAlmostEqual(spool_prec.remaining_value_dzd, 3335.0, places=2)
        spool_prec.action_activate()
        cons_prec = spool_prec.action_consume_grams(100.0, idempotency_key='P6-PREC-100')
        self.assertEqual(cons_prec.consumed_grams, 100.0)
        self.assertAlmostEqual(cons_prec.sudo().unit_cost_per_g_snapshot, 3.335, places=4)
        self.assertAlmostEqual(cons_prec.sudo().cost_snapshot_dzd, 333.50, places=2)

    def test_06_spool_open_authority_0g_and_native_quant_shortage_refusals(self):
        """Bug 1 & Bug 2: Enforce >0g, native lot quant, and R-08/D-4 authorization on open & consume."""
        owner_env = self._as_user(self.owner_a, self.company_a)
        wh_env = self._as_user(self.warehouse_a, self.company_a)
        op_env = self._as_user(self.operator_a, self.company_a)
        Quant = self.env['stock.quant'].sudo()

        # (c) Spool without native lot quant (0g in stock.quant) is refused even for Owner & Open Spool request
        lot_no_quant = owner_env['stock.lot'].with_company(self.company_a.id).create({
            'product_id': self.pla_product_a.id,
            'company_id': self.company_a.id,
        })
        spool_no_quant = owner_env['alter3d.filament.spool'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'product_id': self.pla_product_a.id,
            'lot_id': lot_no_quant.id,
            'warehouse_id': self.wh_a.id,
            'material_type': 'PLA',
            'initial_net_grams': 1000.0,
        })
        with self.assertRaises(ValidationError):
            spool_no_quant.action_open_spool()
        self.assertEqual(spool_no_quant.state, 'sealed')

        req_no_quant = wh_env['alter3d.stock.request'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'warehouse_id': self.wh_a.id,
            'request_type': 'open_spool',
            'spool_id': spool_no_quant.id,
            'reason': 'Try opening unseeded spool',
        })
        req_no_quant.action_submit()
        with self.assertRaises(ValidationError):
            owner_env['alter3d.stock.request'].browse(req_no_quant.id).action_approve_and_post()
        self.assertEqual(spool_no_quant.state, 'sealed')

        # Partial lot quant (400g on hand vs 1000g spool) is also refused
        self._seed_lot_stock(owner_env, self.pla_product_a, lot_no_quant, 400.0)
        with self.assertRaises(ValidationError):
            spool_no_quant.action_open_spool()
        self.assertEqual(spool_no_quant.state, 'sealed')

        # (a) Operator without approved Stock Request or active Print Job is refused
        lot_op = owner_env['stock.lot'].with_company(self.company_a.id).create({
            'product_id': self.pla_product_a.id,
            'company_id': self.company_a.id,
        })
        self._seed_lot_stock(owner_env, self.pla_product_a, lot_op, 1000.0)
        spool_op = owner_env['alter3d.filament.spool'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'product_id': self.pla_product_a.id,
            'lot_id': lot_op.id,
            'warehouse_id': self.wh_a.id,
            'material_type': 'PLA',
            'initial_net_grams': 1000.0,
        })
        with self.assertRaises(AccessError):
            op_env['alter3d.filament.spool'].browse(spool_op.id).action_open_spool()
        # Forged RPC context alter3d_approved_stock_request=True over call_kw is also refused
        with self.assertRaises(AccessError):
            call_kw(
                op_env['alter3d.filament.spool'],
                'action_open_spool',
                [[spool_op.id]],
                {'context': {'alter3d_approved_stock_request': True}},
            )
        # Draft or cancelled job cannot authorize spool opening
        draft_job = owner_env['alter3d.print.job'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'job_type': 'internal',
            'required_material': 'PLA',
            'part_ids': [Command.create({'name': 'Draft Bracket', 'estimated_grams': 40.0, 'estimated_hours': 1.0})],
        })
        with self.assertRaises(ValidationError):
            op_env['alter3d.filament.spool'].browse(spool_op.id).action_open_spool(job_id=draft_job.id)
        self.assertEqual(spool_op.state, 'sealed')

        # Approved & queued job authorizes operator spool opening from Stock -> Open Spools
        draft_job.action_approve_design()
        draft_job.action_queue()
        op_env['alter3d.filament.spool'].browse(spool_op.id).action_open_spool(job_id=draft_job.id)
        spool_op.invalidate_recordset()
        self.assertEqual(spool_op.state, 'active')
        self.assertEqual(spool_op.opened_for_job_id.id, draft_job.id)
        self.assertAlmostEqual(
            Quant._get_available_quantity(self.pla_product_a, self.wh_a.alter3d_open_spools_loc_id, lot_id=lot_op, strict=True),
            1000.0,
            places=2,
        )

        # SEC13-R16-M2: Re-citing the same job to open a second sealed spool MUST be refused
        lot_op2 = owner_env['stock.lot'].with_company(self.company_a.id).create({
            'product_id': self.pla_product_a.id,
            'company_id': self.company_a.id,
        })
        self._seed_lot_stock(owner_env, self.pla_product_a, lot_op2, 1000.0)
        spool_op2 = owner_env['alter3d.filament.spool'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'product_id': self.pla_product_a.id,
            'lot_id': lot_op2.id,
            'warehouse_id': self.wh_a.id,
            'material_type': 'PLA',
            'initial_net_grams': 1000.0,
        })
        with self.assertRaisesRegex(ValidationError, r'already authorized spool'):
            op_env['alter3d.filament.spool'].browse(spool_op2.id).action_open_spool(job_id=draft_job.id)
        self.assertEqual(spool_op2.state, 'sealed')

        # SEC13-R16-M2: Material mismatch (PETG job vs PLA spool) MUST be refused
        petg_job = owner_env['alter3d.print.job'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'job_type': 'internal',
            'required_material': 'PETG',
            'part_ids': [Command.create({'name': 'PETG Cover', 'estimated_grams': 35.0, 'estimated_hours': 1.0})],
        })
        petg_job.action_approve_design()
        petg_job.action_queue()
        with self.assertRaisesRegex(ValidationError, r'Material mismatch'):
            op_env['alter3d.filament.spool'].browse(spool_op2.id).action_open_spool(job_id=petg_job.id)
        self.assertEqual(spool_op2.state, 'sealed')

        # SEC13-R16-M2: Post-print jobs (qc_pending / ready) MUST be refused for opening sealed spools
        finished_job = owner_env['alter3d.print.job'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'job_type': 'internal',
            'required_material': 'PLA',
            'part_ids': [Command.create({'name': 'Ready Bracket', 'estimated_grams': 0.0, 'estimated_hours': 0.5})],
        })
        finished_job.action_approve_design()
        finished_job.action_queue()
        att_fin = op_env['alter3d.print.attempt'].browse(finished_job.attempt_ids[0].id)
        att_fin.action_start_printing()
        att_fin.action_mark_succeeded(actual_grams=0.0, actual_hours=0.5)
        self.assertEqual(finished_job.state, 'qc_pending')
        with self.assertRaisesRegex(ValidationError, r'cannot authorize opening spool'):
            op_env['alter3d.filament.spool'].browse(spool_op2.id).action_open_spool(job_id=finished_job.id)
        owner_env['alter3d.print.quality.check'].create({
            'job_id': finished_job.id,
            'attempt_id': att_fin.id,
            'result': 'pass',
            'notes': 'RC17 M2 ready-state gate check',
        })
        owner_env['alter3d.print.job'].browse(finished_job.id).action_mark_ready()
        self.assertEqual(finished_job.state, 'ready')
        with self.assertRaisesRegex(ValidationError, r'cannot authorize opening spool'):
            op_env['alter3d.filament.spool'].browse(spool_op2.id).action_open_spool(job_id=finished_job.id)
        self.assertEqual(spool_op2.state, 'sealed')

        # RC17-M1: Job with allocated_spool_id already assigned MUST NOT authorize opening another sealed spool
        alloc_job = owner_env['alter3d.print.job'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'job_type': 'internal',
            'required_material': 'PLA',
            'part_ids': [Command.create({'name': 'Allocated Bracket', 'estimated_grams': 30.0, 'estimated_hours': 0.5})],
        })
        alloc_job.action_approve_design()
        alloc_job.action_queue()
        alloc_job.action_auto_allocate_spool()
        self.assertTrue(alloc_job.allocated_spool_id)
        with self.assertRaisesRegex(ValidationError, r'already has primary spool .* allocated'):
            op_env['alter3d.filament.spool'].browse(spool_op2.id).action_open_spool(job_id=alloc_job.id)
        self.assertEqual(spool_op2.state, 'sealed')

        # RC17-M1: Job with an attempt already pointing to a spool MUST NOT authorize opening another sealed spool
        att_job = owner_env['alter3d.print.job'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'job_type': 'internal',
            'required_material': 'PLA',
            'part_ids': [Command.create({'name': 'Attempt Linked Part', 'estimated_grams': 25.0, 'estimated_hours': 0.5})],
        })
        att_job.action_approve_design()
        att_job.action_queue()
        att_job.attempt_ids[0].sudo().write({'spool_id': spool_op.id})
        with self.assertRaisesRegex(ValidationError, r'already has spool .* assigned on print attempt'):
            op_env['alter3d.filament.spool'].browse(spool_op2.id).action_open_spool(job_id=att_job.id)
        self.assertEqual(spool_op2.state, 'sealed')

        # SEC-R17 Nit 2: Operational Owner CAN explicitly open an additional matching sealed spool for an active job
        owner_env['alter3d.filament.spool'].browse(spool_op2.id).action_open_spool(job_id=draft_job.id)
        spool_op2.invalidate_recordset()
        self.assertEqual(spool_op2.state, 'active')
        self.assertEqual(spool_op2.opened_for_job_id.id, draft_job.id)

        # Approved open_spool Stock Request also opens sealed spool cleanly
        lot_req = owner_env['stock.lot'].with_company(self.company_a.id).create({
            'product_id': self.pla_product_a.id,
            'company_id': self.company_a.id,
        })
        self._seed_lot_stock(owner_env, self.pla_product_a, lot_req, 1000.0)
        spool_req = owner_env['alter3d.filament.spool'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'product_id': self.pla_product_a.id,
            'lot_id': lot_req.id,
            'warehouse_id': self.wh_a.id,
            'material_type': 'PLA',
            'initial_net_grams': 1000.0,
        })
        open_req = wh_env['alter3d.stock.request'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'warehouse_id': self.wh_a.id,
            'request_type': 'open_spool',
            'spool_id': spool_req.id,
            'reason': 'Open PLA spool for afternoon shift',
        })
        open_req.action_submit()
        owner_env['alter3d.stock.request'].browse(open_req.id).action_approve_and_post()
        spool_req.invalidate_recordset()
        self.assertEqual(spool_req.state, 'active')
        self.assertTrue(open_req.picking_id)

        # (b) 0g initial_net_grams spool is strictly refused on activation
        lot_zero = owner_env['stock.lot'].with_company(self.company_a.id).create({
            'product_id': self.pla_product_a.id,
            'company_id': self.company_a.id,
        })
        self._seed_lot_stock(owner_env, self.pla_product_a, lot_zero, 1000.0)
        spool_zero = owner_env['alter3d.filament.spool'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'product_id': self.pla_product_a.id,
            'lot_id': lot_zero.id,
            'warehouse_id': self.wh_a.id,
            'material_type': 'PLA',
            'initial_net_grams': 1000.0,
        })
        self.env.cr.execute(
            'UPDATE alter3d_filament_spool SET initial_net_grams = 0 WHERE id = %s',
            (spool_zero.id,),
        )
        spool_zero.invalidate_recordset()
        with self.assertRaises(ValidationError):
            spool_zero.action_open_spool()
        self.assertEqual(spool_zero.state, 'sealed')

        # Bug 2 (a): Native quant shortage in Open Spools rejects consumption & downward wizard BEFORE mutating remaining_grams
        xfer_out = wh_env['alter3d.stock.request'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'warehouse_id': self.wh_a.id,
            'request_type': 'transfer',
            'location_id': self.wh_a.alter3d_open_spools_loc_id.id,
            'location_dest_id': self.wh_a.alter3d_quarantine_loc_id.id,
            'reason': 'Quarantine 950g leaving only 50g in Open Spools',
            'line_ids': [Command.create({
                'product_id': self.pla_product_a.id,
                'lot_id': lot_req.id,
                'counted_qty': 950.0,
            })],
        })
        xfer_out.action_submit()
        owner_env['alter3d.stock.request'].browse(xfer_out.id).action_approve_and_post()
        self.assertAlmostEqual(
            Quant._get_available_quantity(self.pla_product_a, self.wh_a.alter3d_open_spools_loc_id, lot_id=lot_req, strict=True),
            50.0,
            places=2,
        )
        assert_state_unchanged(
            self,
            owner_env,
            ['alter3d.filament.consumption'],
            lambda: op_env['alter3d.filament.spool'].browse(spool_req.id).action_consume_grams(120.0),
        )
        spool_req.invalidate_recordset(['remaining_grams', 'state'])
        self.assertAlmostEqual(spool_req.remaining_grams, 1000.0, places=2)
        self.assertEqual(spool_req.state, 'active')

        short_wiz = op_env['alter3d.spool.weight.wizard'].create({
            'spool_id': spool_req.id,
            'input_mode': 'net_grams',
            'measured_weight_grams': 800.0,
            'reason_tag': 'scale_sync',
        })
        with self.assertRaises(ValidationError):
            short_wiz.action_apply_weight_update()
        spool_req.invalidate_recordset(['remaining_grams'])
        self.assertAlmostEqual(spool_req.remaining_grams, 1000.0, places=2)

    def test_08_low5_spool_unlink_refused_once_its_lot_holds_stock_or_moves(self):
        """LOW-5: only a sealed spool with an unstocked, unmoved lot can be deleted."""
        owner_env = self._as_user(self.owner_a, self.company_a)
        Lot = owner_env['stock.lot'].with_company(self.company_a.id)

        def _spool(grams):
            lot = Lot.create({'product_id': self.pla_product_a.id, 'company_id': self.company_a.id})
            return owner_env['alter3d.filament.spool'].with_company(self.company_a.id).create({
                'company_id': self.company_a.id,
                'product_id': self.pla_product_a.id,
                'lot_id': lot.id,
                'warehouse_id': self.wh_a.id,
                'material_type': 'PLA',
                'initial_net_grams': grams,
            })

        mistake = _spool(1000.0)
        self.assertEqual(mistake.state, 'sealed')
        mistake.unlink()
        self.assertFalse(mistake.exists())

        stocked = _spool(1000.0)
        self.env['stock.quant'].sudo()._update_available_quantity(
            self.pla_product_a.sudo(), self.wh_a.lot_stock_id, 1000.0, lot_id=stocked.lot_id.sudo(),
        )
        with self.assertRaises(UserError) as ctx:
            stocked.unlink()
        self.assertIn('Archiver', str(ctx.exception))
        self.assertTrue(stocked.exists())
        self.assertAlmostEqual(stocked.initial_net_grams, 1000.0, places=2)


@tagged('post_install', '-at_install')
class TestPhase6ConcurrencyRC7(TransactionCase):
    """RC-7 isolated 2-cursor PostgreSQL race proving concurrent spool deductions never drop below 0g."""

    def test_01_rc7_two_cursor_atomic_spool_deduction_cannot_go_below_0g(self):
        """P6-05 & RC-7: Real 2-cursor PostgreSQL race on a 100g spool (70g vs 70g -> 1 wins, 1 refused, 30g left)."""
        dbname = self.env.cr.dbname
        pool = odoo.sql_db.db_connect(dbname)
        tag = uuid.uuid4().hex[:8]

        with pool.cursor() as setup_cr:
            s_env = api.Environment(setup_cr, SUPERUSER_ID, {})
            co = s_env['res.company'].create({
                'name': f'RC7 Spool Co {tag}',
                'currency_id': s_env.ref('base.DZD').id,
                'country_id': s_env.ref('base.dz').id,
            })
            s_env.ref('base.user_root').write({'company_ids': [Command.link(co.id)]})
            grp_op = s_env.ref('alter3d_security.group_alter3d_printer_operator')
            actor = s_env['res.users'].create({
                'name': f'RC7 Spool Op {tag}',
                'login': f'rc7_spool_op_{tag}',
                'email': f'rc7.spool.{tag}@synthetic.alter3d.local',
                'company_id': co.id,
                'company_ids': [Command.set([co.id])],
                'group_ids': [Command.set([grp_op.id])],
            })
            wh = s_env['stock.warehouse'].search([('company_id', '=', co.id)], limit=1)
            if not wh:
                wh = s_env['stock.warehouse'].create({
                    'name': f'RC7 WH {tag}',
                    'code': f'R{tag[:4]}',
                    'company_id': co.id,
                    'is_alter3d_main_warehouse': True,
                })
            wh.alter3d_ensure_zones()
            prod = s_env['product.product'].with_company(co.id).create({
                'name': f'RC7 PLA {tag}',
                'type': 'consu',
                'is_storable': True,
                'tracking': 'lot',
                'uom_id': s_env.ref('uom.product_uom_gram').id,
                'company_id': co.id,
            })
            lot = s_env['stock.lot'].with_company(co.id).create({
                'product_id': prod.id,
                'company_id': co.id,
            })
            from odoo.addons.alter3d_inventory.models.stock_warehouse_request import _authorized_stock_cursor
            with _authorized_stock_cursor(setup_cr):
                q = s_env['stock.quant'].with_company(co.id).with_context(
                    inventory_mode=True, allowed_company_ids=[co.id]
                ).create({
                    'product_id': prod.id,
                    'location_id': wh.alter3d_open_spools_loc_id.id,
                    'lot_id': lot.id,
                    'inventory_quantity': 100.0,
                })
                q.action_apply_inventory()
            spool = s_env['alter3d.filament.spool'].with_company(co.id).create({
                'company_id': co.id,
                'product_id': prod.id,
                'lot_id': lot.id,
                'warehouse_id': wh.id,
                'location_id': wh.alter3d_open_spools_loc_id.id,
                'material_type': 'PLA',
                'initial_net_grams': 100.0,
                'remaining_grams': 100.0,
                'state': 'active',
            })
            co_id, actor_id, spool_id, prod_id, lot_id = co.id, actor.id, spool.id, prod.id, lot.id
            setup_cr.commit()

        try:
            def _deduct_70_a(cr, barrier):
                c_env = api.Environment(cr, actor_id, {'allowed_company_ids': [co_id]})
                if barrier is not None:
                    barrier.wait()
                return c_env['alter3d.filament.spool'].browse(spool_id).with_company(co_id).action_consume_grams(70.0).id

            def _deduct_70_b(cr, barrier):
                c_env = api.Environment(cr, actor_id, {'allowed_company_ids': [co_id]})
                if barrier is not None:
                    barrier.wait()
                return c_env['alter3d.filament.spool'].browse(spool_id).with_company(co_id).action_consume_grams(70.0).id

            results, errors = run_two_cursor_race(
                dbname,
                _deduct_70_a,
                _deduct_70_b,
                retry_serialization=True,
                registry=self.env.registry,
            )
            winners = [r for r in results if r is not None]
            losers = [e for e in errors if e is not None]
            self.assertEqual(len(winners), 1, f'Expected exactly 1 winning deduction, got {results} / {errors}')
            self.assertEqual(len(losers), 1, f'Expected 1 ValidationError refusal, got {results} / {errors}')
            self.assertIsInstance(losers[0], ValidationError)

            with pool.cursor() as check_cr:
                v_env = api.Environment(check_cr, SUPERUSER_ID, {})
                fresh_spool = v_env['alter3d.filament.spool'].browse(spool_id)
                self.assertAlmostEqual(fresh_spool.remaining_grams, 30.0, places=2)
                self.assertAlmostEqual(fresh_spool.consumed_grams, 70.0, places=2)
                cons_count = v_env['alter3d.filament.consumption'].search_count([('spool_id', '=', spool_id)])
                self.assertEqual(cons_count, 1)
        finally:
            with pool.cursor() as clean_cr:
                c_env = api.Environment(clean_cr, SUPERUSER_ID, {})
                clean_cr.execute('DELETE FROM alter3d_filament_consumption WHERE spool_id = %s', (spool_id,))
                clean_cr.execute('DELETE FROM alter3d_filament_spool WHERE id = %s', (spool_id,))
                clean_cr.execute(
                    "SELECT to_regclass('public.stock_valuation_layer')"
                )
                if clean_cr.fetchone()[0]:
                    clean_cr.execute('DELETE FROM stock_valuation_layer WHERE product_id = %s', (prod_id,))
                clean_cr.execute('DELETE FROM stock_move_line WHERE product_id = %s', (prod_id,))
                clean_cr.execute('DELETE FROM stock_move WHERE product_id = %s', (prod_id,))
                clean_cr.execute('DELETE FROM stock_picking WHERE company_id = %s', (co_id,))
                clean_cr.execute('DELETE FROM stock_quant WHERE product_id = %s', (prod_id,))
                clean_cr.execute('DELETE FROM stock_lot WHERE id = %s', (lot_id,))
                c_env['product.product'].browse(prod_id).product_tmpl_id.write({'active': False})
                c_env['res.users'].browse(actor_id).write({'active': False})
                clean_cr.commit()

    def test_02_rc18_two_cursor_concurrent_job_spool_open_blocks_second_spool(self):
        """SEC-R17 Nit 1 / M2: Two concurrent non-Owner action_open_spool(job_id=J) calls open at most ONE spool."""
        dbname = self.env.cr.dbname
        pool = self.env.registry
        tag = uuid.uuid4().hex[:8]

        with pool.cursor() as setup_cr:
            s_env = api.Environment(setup_cr, SUPERUSER_ID, {})
            co = s_env['res.company'].create({
                'name': f'RC18 Spool Open Co {tag}',
                'currency_id': s_env.ref('base.DZD').id,
                'country_id': s_env.ref('base.dz').id,
            })
            s_env.ref('base.user_root').write({'company_ids': [Command.link(co.id)]})
            grp_op = s_env.ref('alter3d_security.group_alter3d_printer_operator')
            grp_owner = s_env.ref('alter3d_security.group_alter3d_owner')
            actor = s_env['res.users'].create({
                'name': f'RC18 Spool Op {tag}',
                'login': f'rc18_spool_op_{tag}',
                'email': f'rc18.spool.{tag}@synthetic.alter3d.local',
                'company_id': co.id,
                'company_ids': [Command.set([co.id])],
                'group_ids': [Command.set([grp_op.id])],
            })
            owner_actor = s_env['res.users'].create({
                'name': f'RC18 Spool Owner {tag}',
                'login': f'rc18_spool_owner_{tag}',
                'email': f'rc18.owner.{tag}@synthetic.alter3d.local',
                'company_id': co.id,
                'company_ids': [Command.set([co.id])],
                'group_ids': [Command.set([grp_owner.id])],
            })
            wh = s_env['stock.warehouse'].search([('company_id', '=', co.id)], limit=1)
            if not wh:
                wh = s_env['stock.warehouse'].create({
                    'name': f'RC18 WH {tag}',
                    'code': f'O{tag[:4]}',
                    'company_id': co.id,
                    'is_alter3d_main_warehouse': True,
                })
            wh.alter3d_ensure_zones()
            prod = s_env['product.product'].with_company(co.id).create({
                'name': f'RC18 PLA {tag}',
                'type': 'consu',
                'is_storable': True,
                'tracking': 'lot',
                'uom_id': s_env.ref('uom.product_uom_gram').id,
                'company_id': co.id,
            })
            lot1 = s_env['stock.lot'].with_company(co.id).create({'product_id': prod.id, 'company_id': co.id})
            lot2 = s_env['stock.lot'].with_company(co.id).create({'product_id': prod.id, 'company_id': co.id})
            from odoo.addons.alter3d_inventory.models.stock_warehouse_request import _authorized_stock_cursor
            with _authorized_stock_cursor(setup_cr):
                for lt in (lot1, lot2):
                    q = s_env['stock.quant'].with_company(co.id).with_context(
                        inventory_mode=True, allowed_company_ids=[co.id]
                    ).create({
                        'product_id': prod.id,
                        'location_id': wh.lot_stock_id.id,
                        'lot_id': lt.id,
                        'inventory_quantity': 1000.0,
                    })
                    q.action_apply_inventory()
            spool1 = s_env['alter3d.filament.spool'].with_company(co.id).create({
                'company_id': co.id,
                'product_id': prod.id,
                'lot_id': lot1.id,
                'warehouse_id': wh.id,
                'material_type': 'PLA',
                'initial_net_grams': 1000.0,
            })
            spool2 = s_env['alter3d.filament.spool'].with_company(co.id).create({
                'company_id': co.id,
                'product_id': prod.id,
                'lot_id': lot2.id,
                'warehouse_id': wh.id,
                'material_type': 'PLA',
                'initial_net_grams': 1000.0,
            })
            owner_env_setup = api.Environment(setup_cr, owner_actor.id, {'allowed_company_ids': [co.id]})
            job = owner_env_setup['alter3d.print.job'].with_company(co.id).create({
                'company_id': co.id,
                'job_type': 'internal',
                'required_material': 'PLA',
                'part_ids': [Command.create({'name': f'RC18 Race Part {tag}', 'estimated_grams': 45.0, 'estimated_hours': 1.0})],
            })
            job.action_approve_design()
            job.action_queue()
            co_id, actor_id, owner_id = co.id, actor.id, owner_actor.id
            prod_id, lot1_id, lot2_id = prod.id, lot1.id, lot2.id
            spool1_id, spool2_id, job_id = spool1.id, spool2.id, job.id
            setup_cr.commit()

        try:
            def _open_s1(cr, barrier):
                c_env = api.Environment(cr, actor_id, {'allowed_company_ids': [co_id]})
                if barrier is not None:
                    barrier.wait()
                c_env['alter3d.filament.spool'].browse(spool1_id).with_company(co_id).action_open_spool(job_id=job_id)
                return spool1_id

            def _open_s2(cr, barrier):
                c_env = api.Environment(cr, actor_id, {'allowed_company_ids': [co_id]})
                if barrier is not None:
                    barrier.wait()
                c_env['alter3d.filament.spool'].browse(spool2_id).with_company(co_id).action_open_spool(job_id=job_id)
                return spool2_id

            from odoo.tools import mute_logger
            with mute_logger('odoo.sql_db'):
                results, errors = run_two_cursor_race(
                    dbname,
                    _open_s1,
                    _open_s2,
                    retry_serialization=True,
                    registry=self.env.registry,
                )
            winners = [r for r in results if r is not None]
            losers = [e for e in errors if e is not None]
            self.assertEqual(len(winners), 1, f'Expected exactly 1 opened spool, got {results} / {errors}')
            self.assertEqual(len(losers), 1, f'Expected 1 ValidationError refusal, got {results} / {errors}')
            self.assertIsInstance(losers[0], ValidationError)
            self.assertRegex(str(losers[0]), r'already authorized spool')

            with pool.cursor() as check_cr:
                v_env = api.Environment(check_cr, SUPERUSER_ID, {})
                sp_states = sorted(v_env['alter3d.filament.spool'].browse([spool1_id, spool2_id]).mapped('state'))
                self.assertEqual(sp_states, ['active', 'sealed'])
                opened_cnt = v_env['alter3d.filament.spool'].search_count([
                    ('company_id', '=', co_id),
                    ('opened_for_job_id', '=', job_id),
                    ('state', '=', 'active'),
                ])
                self.assertEqual(opened_cnt, 1)
        finally:
            with pool.cursor() as clean_cr:
                c_env = api.Environment(clean_cr, SUPERUSER_ID, {})
                clean_cr.execute('DELETE FROM alter3d_filament_spool WHERE id IN %s', ((spool1_id, spool2_id),))
                clean_cr.execute('DELETE FROM alter3d_print_attempt WHERE job_id = %s', (job_id,))
                clean_cr.execute('DELETE FROM alter3d_print_job_part WHERE job_id = %s', (job_id,))
                clean_cr.execute('DELETE FROM alter3d_print_job WHERE id = %s', (job_id,))
                clean_cr.execute('DELETE FROM alter3d_audit_log WHERE company_id = %s', (co_id,))
                clean_cr.execute("SELECT to_regclass('public.stock_valuation_layer')")
                if clean_cr.fetchone()[0]:
                    clean_cr.execute('DELETE FROM stock_valuation_layer WHERE product_id = %s', (prod_id,))
                clean_cr.execute('DELETE FROM stock_move_line WHERE product_id = %s', (prod_id,))
                clean_cr.execute('DELETE FROM stock_move WHERE product_id = %s', (prod_id,))
                clean_cr.execute('DELETE FROM stock_picking WHERE company_id = %s', (co_id,))
                clean_cr.execute('DELETE FROM stock_quant WHERE product_id = %s', (prod_id,))
                clean_cr.execute('DELETE FROM stock_lot WHERE id IN %s', ((lot1_id, lot2_id),))
                c_env['product.product'].browse(prod_id).product_tmpl_id.write({'active': False})
                c_env['res.users'].browse([actor_id, owner_id]).write({'active': False})
                clean_cr.commit()
