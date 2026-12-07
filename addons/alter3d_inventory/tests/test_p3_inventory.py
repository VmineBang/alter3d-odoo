from odoo import Command, api
from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestPhase3InventorySpoolAuthority(TransactionCase):
    """Verify R-08 2-step open_spool stock request authority, > 0g check, and native lot quant check."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.env['stock.warehouse']._bootstrap_company_warehouses_and_zones()
        cls.wh_a = cls.env['stock.warehouse'].sudo().search([
            ('company_id', '=', cls.company_a.id),
            ('is_alter3d_main_warehouse', '=', True),
        ], limit=1)
        cls.wh_a.alter3d_ensure_zones()

        Users = cls.env['res.users']
        cls.owner_a = Users.create({
            'name': 'P3 Inv Spool Owner',
            'login': 'p3_inv_spool_owner',
            'email': 'p3.inv.spool.owner@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.env.ref('alter3d_security.group_alter3d_owner').id])],
        })
        cls.warehouse_a = Users.create({
            'name': 'P3 Inv Spool Warehouse',
            'login': 'p3_inv_spool_wh',
            'email': 'p3.inv.spool.wh@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.env.ref('alter3d_security.group_alter3d_warehouse').id])],
        })
        cls.operator_a = Users.create({
            'name': 'P3 Inv Spool Operator',
            'login': 'p3_inv_spool_op',
            'email': 'p3.inv.spool.op@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.env.ref('alter3d_security.group_alter3d_printer_operator').id])],
        })

    def _as_user(self, user):
        return api.Environment(self.env.cr, user.id, {'allowed_company_ids': [self.company_a.id]})

    def test_01_open_spool_stock_request_authority_0g_and_native_quant(self):
        sel_keys = dict(self.env['alter3d.stock.request']._fields['request_type'].selection)
        self.assertIn('open_spool', sel_keys)
        if 'alter3d.filament.spool' not in self.env:
            return

        owner_env = self._as_user(self.owner_a)
        wh_env = self._as_user(self.warehouse_a)
        op_env = self._as_user(self.operator_a)
        Quant = self.env['stock.quant'].sudo()
        uom_gram = self.env.ref('uom.product_uom_gram')

        prod = owner_env['product.product'].with_company(self.company_a.id).create({
            'name': 'P3 Open Spool PLA (g)',
            'type': 'consu',
            'is_storable': True,
            'tracking': 'lot',
            'uom_id': uom_gram.id,
            'company_id': self.company_a.id,
        })
        lot = owner_env['stock.lot'].with_company(self.company_a.id).create({
            'product_id': prod.id,
            'company_id': self.company_a.id,
        })
        spool = owner_env['alter3d.filament.spool'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'product_id': prod.id,
            'lot_id': lot.id,
            'warehouse_id': self.wh_a.id,
            'material_type': 'PLA',
            'initial_net_grams': 1000.0,
        })

        # Unseeded native lot quant must refuse open_spool approval
        req_missing = wh_env['alter3d.stock.request'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'warehouse_id': self.wh_a.id,
            'request_type': 'open_spool',
            'spool_id': spool.id,
            'reason': 'Attempt opening spool before stock receipt',
        })
        req_missing.action_submit()
        with self.assertRaises(ValidationError):
            owner_env['alter3d.stock.request'].browse(req_missing.id).action_approve_and_post()
        self.assertEqual(spool.state, 'sealed')

        # Seed 1000g in Stock zone
        seed_req = wh_env['alter3d.stock.request'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'warehouse_id': self.wh_a.id,
            'location_id': self.wh_a.lot_stock_id.id,
            'request_type': 'adjustment',
            'reason': 'Seed 1000g PLA lot',
            'line_ids': [Command.create({
                'product_id': prod.id,
                'lot_id': lot.id,
                'counted_qty': 1000.0,
            })],
        })
        seed_req.action_submit()
        owner_env['alter3d.stock.request'].browse(seed_req.id).action_approve_and_post()

        # Operator without approved request or active job cannot open sealed spool from Stock
        with self.assertRaises(AccessError):
            op_env['alter3d.filament.spool'].browse(spool.id).action_open_spool()
        self.assertEqual(spool.state, 'sealed')

        # 0g spool is refused by open_spool request
        self.env.cr.execute('UPDATE alter3d_filament_spool SET initial_net_grams = 0 WHERE id = %s', (spool.id,))
        spool.invalidate_recordset()
        with self.assertRaises(ValidationError):
            owner_env['alter3d.stock.request'].browse(req_missing.id).action_approve_and_post()
        self.env.cr.execute('UPDATE alter3d_filament_spool SET initial_net_grams = 1000 WHERE id = %s', (spool.id,))
        spool.invalidate_recordset()

        # Owner approval of open_spool request transfers 1000g Stock -> Open Spools and activates spool
        owner_env['alter3d.stock.request'].browse(req_missing.id).action_approve_and_post()
        spool.invalidate_recordset()
        self.assertEqual(req_missing.state, 'approved_posted')
        self.assertEqual(spool.state, 'active')
        self.assertAlmostEqual(
            Quant._get_available_quantity(prod, self.wh_a.alter3d_open_spools_loc_id, lot_id=lot, strict=True),
            1000.0,
            places=2,
        )
