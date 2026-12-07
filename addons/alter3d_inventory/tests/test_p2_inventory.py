from odoo import Command, SUPERUSER_ID, api, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.service.model import call_kw
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.alter3d_security.tests.common_rc import (
    assert_company_validator_reflection,
    assert_no_sentinel_leak,
    assert_state_forge_refused,
    assert_state_unchanged,
    assert_two_company_isolation,
)


@tagged('post_install', '-at_install')
class TestPhase2Inventory(TransactionCase):
    """P2-04..P2-12, R-05..R-09, B-01/B-04, LEGAL-01 tests."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.company_b = cls.env.ref('alter3d_core.company_alter_candle_synthetic')
        cls.company_c = cls.env['res.company'].create({
            'name': 'Inventory Third Synthetic Co',
            'currency_id': cls.env.ref('base.DZD').id,
            'country_id': cls.env.ref('base.dz').id,
        })
        cls.env['stock.warehouse']._bootstrap_company_warehouses_and_zones()

        cls.admin_user = cls.env.ref('base.user_admin')
        cls.group_owner = cls.env.ref('alter3d_security.group_alter3d_owner')
        cls.group_manager = cls.env.ref('alter3d_security.group_alter3d_manager')
        cls.group_sales = cls.env.ref('alter3d_security.group_alter3d_sales')
        cls.group_warehouse = cls.env.ref('alter3d_security.group_alter3d_warehouse')
        cls.group_operator = cls.env.ref('alter3d_security.group_alter3d_printer_operator')
        cls.group_purchasing = cls.env.ref('alter3d_security.group_alter3d_purchasing')

        Users = cls.env['res.users']
        cls.owner_a = Users.create({
            'name': 'Inventory Owner A',
            'login': 'p2_inv_owner_a',
            'email': 'p2.inv.owner.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_b = Users.create({
            'name': 'Inventory Owner B',
            'login': 'p2_inv_owner_b',
            'email': 'p2.inv.owner.b@synthetic.alter3d.local',
            'company_id': cls.company_b.id,
            'company_ids': [Command.set([cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_dual = Users.create({
            'name': 'Inventory Owner Dual',
            'login': 'p2_inv_owner_dual',
            'email': 'p2.inv.owner.dual@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id, cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_c = Users.create({
            'name': 'Inventory Owner C',
            'login': 'p2_inv_owner_c',
            'email': 'p2.inv.owner.c@synthetic.alter3d.local',
            'company_id': cls.company_c.id,
            'company_ids': [Command.set([cls.company_c.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.manager_a = Users.create({
            'name': 'Inventory Manager A',
            'login': 'p2_inv_mgr_a',
            'email': 'p2.inv.mgr.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_manager.id])],
        })
        cls.sales_a = Users.create({
            'name': 'Inventory Sales A',
            'login': 'p2_inv_sales_a',
            'email': 'p2.inv.sales.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_sales.id])],
        })
        cls.wh_user_a = Users.create({
            'name': 'Inventory Warehouse A',
            'login': 'p2_inv_wh_a',
            'email': 'p2.inv.wh.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_warehouse.id])],
        })
        cls.operator_a = Users.create({
            'name': 'Inventory Operator A',
            'login': 'p2_inv_op_a',
            'email': 'p2.inv.op.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_operator.id])],
        })

        cls.wh_a = cls.env['stock.warehouse'].sudo().search([
            ('company_id', '=', cls.company_a.id),
            ('is_alter3d_main_warehouse', '=', True),
        ], limit=1)
        cls.wh_b = cls.env['stock.warehouse'].sudo().search([
            ('company_id', '=', cls.company_b.id),
            ('is_alter3d_main_warehouse', '=', True),
        ], limit=1)

    def _env_as(self, user, company):
        return api.Environment(self.env.cr, user.id, {'allowed_company_ids': [company.id]})

    def test_01_company_isolation_catalog_categories_lots_and_rc9(self):
        """P2-04..P2-07 / RC-3 / RC-9 / R-05: Strict isolation on products, categories, lots, barcodes, and 0-tx lock."""
        assert_company_validator_reflection(self, self.env, ('alter3d.',))

        owner_a_env = self._env_as(self.owner_a, self.company_a)
        owner_b_env = self._env_as(self.owner_b, self.company_b)
        owner_dual_env = self._env_as(self.owner_dual, self.company_a)

        cat_a = owner_a_env['product.category'].create({'name': 'Filaments A', 'company_id': self.company_a.id})
        cat_b = owner_b_env['product.category'].create({'name': 'Waxes B', 'company_id': self.company_b.id})

        # Companyless product or category refused
        with self.assertRaises(ValidationError):
            owner_a_env['product.template'].create({'name': 'Orphan Prod', 'company_id': False})
        with self.assertRaises(ValidationError):
            owner_a_env['product.category'].create({'name': 'Orphan Cat', 'company_id': False})

        prod_a = owner_a_env['product.template'].create({
            'name': 'PETG Clear Spool 1kg',
            'company_id': self.company_a.id,
            'categ_id': cat_a.id,
            'type': 'consu',
            'is_storable': True,
            'tracking': 'lot',
            'alter3d_catalog_type': 'filament',
            'alter3d_material_type': 'petg',
            'alter3d_spool_net_grams': 1000.0,
            'alter3d_min_sale_price_dzd': 3500.0,
            'list_price': 4200.0,
            'standard_price': 2150.0,
            'is_food_contact': True,
            'food_grade_cert_ref': 'CACQE-PETG-2026-01',
        })
        self.assertTrue(prod_a.default_code.startswith('A3D-'))
        self.assertEqual(prod_a.food_grade_status, 'certified')

        prod_b = owner_b_env['product.template'].create({
            'name': 'Soy Wax Flakes 5kg',
            'company_id': self.company_b.id,
            'categ_id': cat_b.id,
            'type': 'consu',
            'is_storable': True,
            'tracking': 'lot',
            'alter3d_catalog_type': 'candle',
            'alter3d_material_type': 'wax',
            'list_price': 6000.0,
            'standard_price': 3100.0,
        })
        self.assertTrue(prod_b.default_code.startswith('CND-'))

        users_by_grant = {
            'only_a': self.owner_a,
            'only_b': self.owner_b,
            'dual': self.owner_dual,
            'no_grant': self.owner_c,
        }
        assert_two_company_isolation(
            self, 'product.template', prod_a, prod_b, users_by_grant, self.company_a, self.company_b,
            read_fields=['id', 'name', 'default_code'],
        )

        # RB-2 Option B: Stock lot must match product company
        lot_a = owner_a_env['stock.lot'].create({
            'product_id': prod_a.product_variant_id.id,
            'alter3d_supplier_lot_ref': 'SUP-BATCH-77',
        })
        self.assertEqual(lot_a.company_id, self.company_a)
        self.assertTrue(lot_a.name.startswith(f'LOT-{self.company_a.id}-'))
        self.assertTrue(lot_a.is_food_contact)
        self.assertEqual(lot_a.food_grade_cert_ref, 'CACQE-PETG-2026-01')
        self.assertTrue(lot_a.action_verify_food_contact())

        with self.assertRaises(ValidationError):
            owner_dual_env['stock.lot'].create({
                'product_id': prod_a.product_variant_id.id,
                'company_id': self.company_b.id,
            })

        # F6 / LEGAL-01: Lot created with explicit batch cert_ref on food-contact product keeps is_food_contact=True
        lot_batch = owner_a_env['stock.lot'].create({
            'product_id': prod_a.product_variant_id.id,
            'company_id': self.company_a.id,
            'food_grade_cert_ref': 'CACQE-SYN-LOT-01',
        })
        self.assertTrue(lot_batch.is_food_contact)
        self.assertEqual(lot_batch.food_grade_cert_ref, 'CACQE-SYN-LOT-01')
        self.assertEqual(lot_batch.food_grade_status, 'certified')
        self.assertTrue(lot_batch.action_verify_food_contact())

        # R-05: Product locked after lot/tx exists, whereas 0-tx typo product is editable & deletable
        with self.assertRaises(ValidationError):
            prod_a.write({'default_code': 'A3D-TAMPER'})
        with self.assertRaises(ValidationError):
            prod_a.unlink()

        typo_prod = owner_a_env['product.template'].create({
            'name': 'Typo Draft Item',
            'company_id': self.company_a.id,
            'default_code': 'TYPO-1',
        })
        typo_prod.write({'default_code': 'A3D-FIXED-1'})
        self.assertEqual(typo_prod.default_code, 'A3D-FIXED-1')
        typo_prod.unlink()
        self.assertFalse(typo_prod.exists())

    def test_02_cost_hiding_across_fields_get_read_and_read_group(self):
        """B-01 / B-04 / FD-5: Block Sales, Printer Operator, and Warehouse from cost/valuation across all ORM routes."""
        owner_env = self._env_as(self.owner_a, self.company_a)
        prod_tmpl = owner_env['product.template'].create({
            'name': 'Hidden Cost PLA',
            'company_id': self.company_a.id,
            'type': 'consu',
            'is_storable': True,
            'list_price': 3200.0,
            'standard_price': 1650.0,
            'alter3d_min_sale_price_dzd': 2800.0,
        })
        prod_var = prod_tmpl.product_variant_id
        lot = owner_env['stock.lot'].create({'product_id': prod_var.id})

        sup = owner_env['res.partner'].create({
            'name': 'Hidden Vendor',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'supplier',
        })
        owner_env['product.supplierinfo'].create({
            'partner_id': sup.id,
            'product_tmpl_id': prod_tmpl.id,
            'company_id': self.company_a.id,
            'price': 1550.0,
        })

        # Privileged Owner CAN read costs
        self.assertIn('standard_price', owner_env['product.template'].fields_get(['standard_price']))
        self.assertEqual(prod_tmpl.read(['standard_price'])[0]['standard_price'], 1650.0)

        # Sales, Printer Operator, and Warehouse MUST be blocked across fields_get, read, _read_group, formatted_read_group, search
        for restricted_user in (self.sales_a, self.operator_a, self.wh_user_a):
            r_env = self._env_as(restricted_user, self.company_a)

            # Sales can read non-cost catalog fields and floor price
            row = r_env['product.template'].browse(prod_tmpl.id).read(['name', 'list_price', 'alter3d_min_sale_price_dzd'])[0]
            self.assertEqual(row['list_price'], 3200.0)

            # fields_get omits cost fields
            self.assertNotIn('standard_price', r_env['product.template'].fields_get())
            self.assertNotIn('standard_price', r_env['product.product'].fields_get())
            self.assertNotIn('avg_cost', r_env['product.product'].fields_get())
            self.assertNotIn('total_value', r_env['product.product'].fields_get())
            self.assertNotIn('value', r_env['stock.quant'].fields_get())
            self.assertNotIn('standard_price', r_env['stock.lot'].fields_get())

            # read() raises AccessError on cost/valuation fields
            with self.assertRaises(AccessError):
                r_env['product.template'].browse(prod_tmpl.id).read(['standard_price'])
            with self.assertRaises(AccessError):
                r_env['product.product'].browse(prod_var.id).read(['standard_price'])
            with self.assertRaises(AccessError):
                r_env['product.product'].browse(prod_var.id).read(['avg_cost'])
            with self.assertRaises(AccessError):
                r_env['stock.lot'].browse(lot.id).read(['standard_price'])
            with self.assertRaises(AccessError):
                r_env['stock.quant'].search([], limit=1).read(['value']) if r_env['stock.quant'].search([], limit=1) else r_env['stock.quant']._read_group([], [], ['value:sum'])

            # _read_group() and formatted_read_group() raise AccessError on cost/valuation aggregates & groupby
            with self.assertRaises(AccessError):
                r_env['product.product']._read_group([], ['categ_id'], ['standard_price:sum'])
            with self.assertRaises(AccessError):
                r_env['product.product'].formatted_read_group([], ['categ_id'], ['standard_price:avg'])
            with self.assertRaises(AccessError):
                r_env['product.template'].formatted_read_group([], ['standard_price'], ['__count'])
            with self.assertRaises(AccessError):
                r_env['stock.quant']._read_group([], [], ['value:sum'])
            with self.assertRaises(AccessError):
                r_env['stock.quant'].formatted_read_group([], [], ['value:sum'])

            # search() cost oracle blocked & supplierinfo blocked
            with self.assertRaises(AccessError):
                r_env['product.template'].search([('standard_price', '>', 100)])
            with self.assertRaises(AccessError):
                r_env['product.supplierinfo'].search([])

            # F1: Client-forged context={'install_mode': True} over call_kw MUST NOT bypass cost hiding or supplierinfo
            forged_kw = {'context': {'install_mode': True}}
            with self.assertRaises(AccessError):
                call_kw(r_env['product.product'], 'read', [[prod_var.id], ['standard_price']], forged_kw)
            fg_forged = call_kw(r_env['product.product'], 'fields_get', [['standard_price', 'name']], forged_kw)
            self.assertNotIn('standard_price', fg_forged)
            with self.assertRaises(AccessError):
                call_kw(r_env['product.product'], 'formatted_read_group', [[], [], ['standard_price:sum']], forged_kw)
            with self.assertRaises(AccessError):
                call_kw(r_env['product.supplierinfo'], 'search_read', [[], ['price']], forged_kw)
            with self.assertRaises(AccessError):
                call_kw(r_env['stock.quant'], 'formatted_read_group', [[], [], ['value:sum']], forged_kw)

    def test_03_r08_r09_warehouse_zones_2step_stock_and_no_negative(self):
        """R-08 / R-09 / FD-3 / F-04a: 1 WH + 4 zones, 2-step stock count->Owner Approve&Post, and negative stock block."""
        # Verify 4 internal zones exist automatically on both Company A and Company B
        for wh in (self.wh_a, self.wh_b):
            self.assertTrue(wh.is_alter3d_main_warehouse)
            self.assertEqual(wh.lot_stock_id.name, 'Stock')
            self.assertEqual(wh.alter3d_open_spools_loc_id.name, 'Open Spools')
            self.assertEqual(wh.alter3d_scrap_loc_id.name, 'Scrap')
            self.assertEqual(wh.alter3d_quarantine_loc_id.name, 'Quarantine')
            for loc in (wh.lot_stock_id, wh.alter3d_open_spools_loc_id, wh.alter3d_scrap_loc_id, wh.alter3d_quarantine_loc_id):
                self.assertEqual(loc.usage, 'internal')
                self.assertEqual(loc.company_id, wh.company_id)

        owner_a_env = self._env_as(self.owner_a, self.company_a)
        mgr_a_env = self._env_as(self.manager_a, self.company_a)
        wh_a_env = self._env_as(self.wh_user_a, self.company_a)

        spool_tmpl = owner_a_env['product.template'].create({
            'name': 'Bambu PLA Basic Black',
            'company_id': self.company_a.id,
            'type': 'consu',
            'is_storable': True,
            'tracking': 'lot',
            'alter3d_catalog_type': 'filament',
        })
        spool_prod = spool_tmpl.product_variant_id
        lot1 = owner_a_env['stock.lot'].create({'product_id': spool_prod.id})

        # Direct manual quant apply & direct manual internal picking blocked for Warehouse & Manager & Owner
        with self.assertRaises(AccessError):
            wh_a_env['stock.quant'].with_context(inventory_mode=True).create({
                'product_id': spool_prod.id,
                'location_id': self.wh_a.lot_stock_id.id,
                'lot_id': lot1.id,
                'inventory_quantity': 10.0,
            }).action_apply_inventory()

        # Step 1: Warehouse counts & submits adjustment request (stock stays 0 before Owner Approve & Post!)
        req = wh_a_env['alter3d.stock.request'].create({
            'company_id': self.company_a.id,
            'warehouse_id': self.wh_a.id,
            'request_type': 'adjustment',
            'location_id': self.wh_a.lot_stock_id.id,
            'reason': 'Initial shelf count for PLA Black',
            'line_ids': [Command.create({
                'product_id': spool_prod.id,
                'lot_id': lot1.id,
                'counted_qty': 5.0,
            })],
        })
        # RC-2: Forged state write refused
        assert_state_forge_refused(self, wh_a_env, 'alter3d.stock.request', req, action_method='action_approve_and_post')

        req.action_submit()
        self.assertEqual(req.state, 'submitted')
        self.assertEqual(
            self.env['stock.quant'].sudo()._get_available_quantity(spool_prod, self.wh_a.lot_stock_id, lot_id=lot1),
            0.0,
        )

        # Manager, Warehouse, and bootstrap admin CANNOT Approve & Post
        with self.assertRaises(AccessError):
            mgr_a_env['alter3d.stock.request'].browse(req.id).action_approve_and_post()
        with self.assertRaises(AccessError):
            self._env_as(self.admin_user, self.company_a)['alter3d.stock.request'].browse(req.id).action_approve_and_post()

        # Step 2: Operational Owner 1-click Approve & Post updates native stock
        owner_a_env['alter3d.stock.request'].browse(req.id).action_approve_and_post()
        self.assertEqual(req.state, 'approved_posted')
        self.assertEqual(
            self.env['stock.quant'].sudo()._get_available_quantity(spool_prod, self.wh_a.lot_stock_id, lot_id=lot1),
            5.0,
        )

        # Transfer 2 spools from Stock -> Open Spools via 2-step Stock Request
        xfer = wh_a_env['alter3d.stock.request'].create({
            'company_id': self.company_a.id,
            'warehouse_id': self.wh_a.id,
            'request_type': 'transfer',
            'location_id': self.wh_a.lot_stock_id.id,
            'location_dest_id': self.wh_a.alter3d_open_spools_loc_id.id,
            'reason': 'Move 2 spools to Open Spools zone',
            'line_ids': [Command.create({
                'product_id': spool_prod.id,
                'lot_id': lot1.id,
                'counted_qty': 2.0,
            })],
        })
        xfer.action_submit()
        owner_a_env['alter3d.stock.request'].browse(xfer.id).action_approve_and_post()
        self.assertEqual(
            self.env['stock.quant'].sudo()._get_available_quantity(spool_prod, self.wh_a.lot_stock_id, lot_id=lot1),
            3.0,
        )
        self.assertEqual(
            self.env['stock.quant'].sudo()._get_available_quantity(spool_prod, self.wh_a.alter3d_open_spools_loc_id, lot_id=lot1),
            2.0,
        )

        # F-04a: Attempting to move more than available (negative stock) fails atomically
        bad_xfer = wh_a_env['alter3d.stock.request'].create({
            'company_id': self.company_a.id,
            'warehouse_id': self.wh_a.id,
            'request_type': 'transfer',
            'location_id': self.wh_a.alter3d_open_spools_loc_id.id,
            'location_dest_id': self.wh_a.alter3d_quarantine_loc_id.id,
            'reason': 'Overdraw test',
            'line_ids': [Command.create({
                'product_id': spool_prod.id,
                'lot_id': lot1.id,
                'counted_qty': 99.0,
            })],
        })
        bad_xfer.action_submit()
        with self.assertRaises(ValidationError):
            owner_a_env['alter3d.stock.request'].browse(bad_xfer.id).action_approve_and_post()

        # F7: Forged context flags (_alter3d_stock_authorized, alter3d_print_job_id, install_mode) via call_kw refused
        forged_stock_ctx = {
            'context': {
                '_alter3d_stock_authorized': True,
                'alter3d_print_job_id': 99,
                'inventory_mode': True,
                'install_mode': True,
            }
        }
        existing_quant = self.env['stock.quant'].sudo()._gather(
            spool_prod, self.wh_a.lot_stock_id, lot_id=lot1, strict=True
        )[:1]
        manual_pick = owner_a_env['stock.picking'].create({
            'company_id': self.company_a.id,
            'picking_type_id': self.wh_a.int_type_id.id,
            'location_id': self.wh_a.lot_stock_id.id,
            'location_dest_id': self.wh_a.alter3d_quarantine_loc_id.id,
            'move_ids': [Command.create({
                'product_id': spool_prod.id,
                'product_uom_qty': 1.0,
                'product_uom': spool_prod.uom_id.id,
                'location_id': self.wh_a.lot_stock_id.id,
                'location_dest_id': self.wh_a.alter3d_quarantine_loc_id.id,
                'company_id': self.company_a.id,
            })],
        })
        manual_scrap = owner_a_env['stock.scrap'].create({
            'company_id': self.company_a.id,
            'product_id': spool_prod.id,
            'lot_id': lot1.id,
            'location_id': self.wh_a.lot_stock_id.id,
            'scrap_qty': 1.0,
            'alter3d_scrap_reason': 'Forged bypass probe',
        })
        for bypass_env in (mgr_a_env, wh_a_env):
            with self.assertRaises(AccessError):
                call_kw(
                    bypass_env['stock.quant'],
                    'create',
                    [[{'product_id': spool_prod.id, 'location_id': self.wh_a.lot_stock_id.id, 'lot_id': lot1.id, 'quantity': 99.0}]],
                    forged_stock_ctx,
                )
            if existing_quant:
                with self.assertRaises(AccessError):
                    call_kw(bypass_env['stock.quant'], 'write', [[existing_quant.id], {'quantity': 99.0}], forged_stock_ctx)
                with self.assertRaises(AccessError):
                    call_kw(bypass_env['stock.quant'], 'action_apply_inventory', [[existing_quant.id]], forged_stock_ctx)
            with self.assertRaises(AccessError):
                call_kw(bypass_env['stock.picking'], 'button_validate', [[manual_pick.id]], forged_stock_ctx)
            with self.assertRaises(AccessError):
                call_kw(bypass_env['stock.scrap'], 'action_validate', [[manual_scrap.id]], forged_stock_ctx)
        with self.assertRaises(AccessError):
            wh_a_env['stock.picking'].create({
                'company_id': self.company_a.id,
                'picking_type_id': self.wh_a.int_type_id.id,
                'location_id': self.wh_a.lot_stock_id.id,
                'location_dest_id': self.wh_a.alter3d_quarantine_loc_id.id,
                'alter3d_print_job_ref': 'FORGED-REF',
            })

        # Legitimate D-4 Option A server move works via private cursor guard
        d4_pick = owner_a_env['alter3d.stock.request']._post_authorized_production_move(
            self.company_a,
            spool_prod,
            1.0,
            self.wh_a.lot_stock_id,
            self.wh_a.alter3d_open_spools_loc_id,
            lot=lot1,
            job_ref='SYN-JOB-1',
            job_id=1,
        )
        self.assertEqual(d4_pick.state, 'done')
        self.assertEqual(
            self.env['stock.quant'].sudo()._get_available_quantity(spool_prod, self.wh_a.lot_stock_id, lot_id=lot1),
            2.0,
        )

    def test_04_r06_r07_barcodes_override_and_import_guardrails(self):
        """R-06 / R-07: ALTER-000001 company barcodes, scanner lookup, logged override, and load() guardrails."""
        owner_a_env = self._env_as(self.owner_a, self.company_a)
        owner_b_env = self._env_as(self.owner_b, self.company_b)
        sales_a_env = self._env_as(self.sales_a, self.company_a)
        mgr_a_env = self._env_as(self.manager_a, self.company_a)

        prod_a = owner_a_env['product.template'].create({
            'name': 'Nozzle 0.4mm Hardened',
            'company_id': self.company_a.id,
            'alter3d_catalog_type': 'spare_part',
        }).product_variant_id
        prod_b = owner_b_env['product.template'].create({
            'name': 'Candle Jar Glass',
            'company_id': self.company_b.id,
            'alter3d_catalog_type': 'candle',
        }).product_variant_id

        bc_a = prod_a.action_generate_alter3d_barcode()
        self.assertTrue(bc_a.barcode.startswith('ALTER-'))

        # Identical manufacturer barcode allowed in different companies, forbidden twice in same company
        owner_a_env['alter3d.barcode'].create({
            'company_id': self.company_a.id,
            'product_id': prod_a.id,
            'barcode': 'MFG-SHARED-999',
        })
        owner_b_env['alter3d.barcode'].create({
            'company_id': self.company_b.id,
            'product_id': prod_b.id,
            'barcode': 'MFG-SHARED-999',
        })
        with self.assertRaises(ValidationError):
            owner_a_env['alter3d.barcode'].create({
                'company_id': self.company_a.id,
                'product_id': prod_a.id,
                'barcode': 'MFG-SHARED-999',
            })

        # Company-scoped lookup finds Company A barcode and returns zero cost fields
        found = sales_a_env['alter3d.barcode'].lookup_barcode(bc_a.barcode)
        self.assertEqual(found['product_id'], prod_a.id)
        self.assertNotIn('standard_price', found)

        # Foreign barcode on another Company B product returns False (no cross-company leak!)
        prod_b_only = owner_b_env['product.template'].create({
            'name': 'Candle Wax Mold B',
            'company_id': self.company_b.id,
            'alter3d_catalog_type': 'candle',
        }).product_variant_id
        bc_b = prod_b_only.action_generate_alter3d_barcode()
        self.assertFalse(sales_a_env['alter3d.barcode'].lookup_barcode(bc_b.barcode))

        # 1-click manual override: Sales refused, Manager/Owner allowed & logged
        with self.assertRaises(AccessError):
            sales_a_env['alter3d.barcode'].action_manual_barcode_override(prod_a.id)
        ov = mgr_a_env['alter3d.barcode'].action_manual_barcode_override(prod_a.id, reason='Torn label')
        self.assertTrue(ov['override'])
        self.assertTrue(self.env['alter3d.audit.log'].sudo().search([
            ('company_id', '=', self.company_a.id),
            ('event_code', '=', 'BARCODE_MANUAL_OVERRIDE'),
            ('res_id', '=', prod_a.id),
        ], limit=1))

        # R-07: Non-owner/non-manager import refused; private helper call_kw refused
        with self.assertRaises(AccessError):
            sales_a_env['product.template'].load(['name', 'company_id'], [['Blocked Import', self.company_a.name]])
        with self.assertRaises(AccessError):
            call_kw(sales_a_env['alter3d.stock.request'], '_post_authorized_production_move', [], {})
        assert_no_sentinel_leak(
            self,
            self.env,
            ['Candle Jar Glass'],
            lambda: sales_a_env['product.product'].browse(prod_b.id).read(['name']),
        )

    def test_05_pro01_landed_shipping_and_effective_cost_hidden(self):
        """PRO-01: Landed shipping & effective landed cost compute accurately and hide behind group_alter3d_cost_viewer."""
        owner_a_env = self._env_as(self.owner_a, self.company_a)
        tmpl = owner_a_env['product.template'].create({
            'name': 'PRO-01 PETG Food Sheet',
            'company_id': self.company_a.id,
            'type': 'consu',
            'is_storable': True,
            'list_price': 4800.0,
            'standard_price': 2000.0,
            'alter3d_landed_shipping_dzd': 350.0,
        })
        var = tmpl.product_variant_id
        self.assertAlmostEqual(tmpl.alter3d_effective_landed_cost, 2350.0, places=2)
        self.assertAlmostEqual(var.alter3d_effective_landed_cost, 2350.0, places=2)

        with self.assertRaises(ValidationError):
            tmpl.write({'alter3d_landed_shipping_dzd': -10.0})

        for restricted_user in (self.sales_a, self.operator_a, self.wh_user_a):
            r_env = self._env_as(restricted_user, self.company_a)
            for model_name, rec_id in (('product.template', tmpl.id), ('product.product', var.id)):
                fg = r_env[model_name].fields_get()
                self.assertNotIn('alter3d_landed_shipping_dzd', fg)
                self.assertNotIn('alter3d_effective_landed_cost', fg)
                with self.assertRaises(AccessError):
                    r_env[model_name].browse(rec_id).read(['alter3d_landed_shipping_dzd'])
                with self.assertRaises(AccessError):
                    r_env[model_name].browse(rec_id).read(['alter3d_effective_landed_cost'])
                with self.assertRaises(AccessError):
                    r_env[model_name]._read_group([], [], ['alter3d_effective_landed_cost:sum'])
                with self.assertRaises(AccessError):
                    r_env[model_name].formatted_read_group([], [], ['alter3d_landed_shipping_dzd:sum'])
                with self.assertRaises(AccessError):
                    r_env[model_name].search([('alter3d_effective_landed_cost', '>', 0)])
                with self.assertRaises(AccessError):
                    call_kw(
                        r_env[model_name],
                        'read',
                        [[rec_id], ['alter3d_effective_landed_cost']],
                        {'context': {'install_mode': True}},
                    )

    def test_06_sn_strictly_printer_only_and_po_receipt_weighted_cost_hook(self):
        """Wave 6D: SN tracking defaults on printers, forbidden on filaments/parts, and PO receipt updates weighted standard_price."""
        owner_a_env = self._env_as(self.owner_a, self.company_a)

        printer_tmpl = owner_a_env['product.template'].create({
            'name': 'Bambu Lab P1S Combo (SN Default)',
            'company_id': self.company_a.id,
            'alter3d_catalog_type': 'printer',
            'list_price': 195000.0,
        })
        self.assertTrue(printer_tmpl.is_storable)
        self.assertEqual(printer_tmpl.tracking, 'serial')

        # Filament spool allows 'lot' but strictly forbids 'serial'
        filament_tmpl = owner_a_env['product.template'].create({
            'name': 'Bambu PLA Matte 1kg (Lot OK)',
            'company_id': self.company_a.id,
            'type': 'consu',
            'is_storable': True,
            'alter3d_catalog_type': 'filament',
            'tracking': 'lot',
            'standard_price': 2500.0,
        })
        self.assertEqual(filament_tmpl.tracking, 'lot')
        with self.assertRaises(ValidationError):
            filament_tmpl.write({'tracking': 'serial'})
        with self.assertRaises(ValidationError):
            owner_a_env['product.template'].create({
                'name': 'Invalid Serial Spare Part',
                'company_id': self.company_a.id,
                'type': 'consu',
                'is_storable': True,
                'alter3d_catalog_type': 'spare_part',
                'tracking': 'serial',
            })

        # Purchase reception stock hook: non-superuser Owner validates PO incoming picking & updates weighted standard_price
        if 'purchase.order' in self.env:
            supplier = owner_a_env['res.partner'].create({
                'name': 'Fournisseur Filament Alger',
                'company_id': self.company_a.id,
                'supplier_rank': 1,
            })
            resale_filament = owner_a_env['product.template'].create({
                'name': 'PLA Basic Weighted Cost Probe',
                'company_id': self.company_a.id,
                'type': 'consu',
                'is_storable': True,
                'alter3d_catalog_type': 'filament',
                'tracking': 'none',
                'standard_price': 2500.0,
            }).product_variant_id

            # Seed 2 units at 2500 DA via Stock Request
            sr = owner_a_env['alter3d.stock.request'].create({
                'company_id': self.company_a.id,
                'warehouse_id': self.wh_a.id,
                'request_type': 'receipt',
                'location_dest_id': self.wh_a.lot_stock_id.id,
                'reason': 'Stock initial 2 bobines à 2500 DA',
                'line_ids': [Command.create({'product_id': resale_filament.id, 'counted_qty': 2.0})],
            })
            sr.action_submit()
            sr.action_approve_and_post()

            # Receive 2 more units at 3100 DA via Purchase Order -> weighted avg = (2*2500 + 2*3100)/4 = 2800 DA
            po = owner_a_env['purchase.order'].with_company(self.company_a.id).create({
                'company_id': self.company_a.id,
                'partner_id': supplier.id,
                'order_line': [Command.create({
                    'product_id': resale_filament.id,
                    'name': resale_filament.name,
                    'product_qty': 2.0,
                    'price_unit': 3100.0,
                    'date_planned': fields.Datetime.now(),
                })],
            })
            po.button_confirm()
            in_picking = po.picking_ids.filtered(lambda p: p.state not in ('done', 'cancel'))[:1]
            self.assertTrue(in_picking)
            for mv in in_picking.move_ids:
                mv.quantity = mv.product_uom_qty
                mv.picked = True
            owner_a_env['stock.picking'].browse(in_picking.id).button_validate()
            self.assertEqual(in_picking.state, 'done')
            self.assertAlmostEqual(
                resale_filament.with_company(self.company_a).standard_price,
                2800.0,
                places=2,
            )
