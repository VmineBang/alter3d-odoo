from datetime import timedelta
import uuid

import odoo
from odoo import SUPERUSER_ID, Command, api, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.service.model import call_kw
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.alter3d_candles.models.candle_batch import BATCH_TOKEN
from odoo.addons.alter3d_security.tests.common_rc import (
    assert_all_write_routes_refused,
    assert_company_validator_reflection,
    assert_refused,
    assert_state_unchanged,
    assert_two_company_isolation,
    run_two_cursor_race,
)


@tagged('post_install', '-at_install')
class TestPhase11Candles(TransactionCase):
    """Phase 11: Alter Candle Make-to-Stock batches (P11-01..P11-05, R-18)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.company_b = cls.env.ref('alter3d_core.company_alter_candle_synthetic')

        Users = cls.env['res.users']

        def _user(login, group_xmlid, company, extra=()):
            return Users.create({
                'name': 'P11 ' + login,
                'login': 'p11_' + login,
                'email': 'p11.%s@synthetic.alter3d.local' % login,
                'company_id': company.id,
                'company_ids': [Command.set([company.id] + [c.id for c in extra])],
                'group_ids': [Command.set([cls.env.ref('alter3d_security.' + group_xmlid).id])],
            })

        cls.owner_a = _user('owner_a', 'group_alter3d_owner', cls.company_a)
        cls.owner_b = _user('owner_b', 'group_alter3d_owner', cls.company_b)
        cls.manager_b = _user('manager_b', 'group_alter3d_manager', cls.company_b)
        cls.prod_b = _user('prod_b', 'group_alter3d_production', cls.company_b)
        cls.finance_b = _user('finance_b', 'group_alter3d_finance', cls.company_b)
        cls.operator_b = _user('operator_b', 'group_alter3d_printer_operator', cls.company_b)
        cls.sales_b = _user('sales_b', 'group_alter3d_sales', cls.company_b)
        cls.wh_user_b = _user('wh_b', 'group_alter3d_warehouse', cls.company_b)
        cls.operator_a = _user('operator_a', 'group_alter3d_printer_operator', cls.company_a)

        cls.wh_b = cls.env['stock.warehouse'].search([('company_id', '=', cls.company_b.id)], limit=1)
        if not cls.wh_b:
            cls.wh_b = cls.env['stock.warehouse'].create({
                'name': 'P11 WH B', 'code': 'P11B', 'company_id': cls.company_b.id,
                'is_alter3d_main_warehouse': True,
            })
        cls.wh_b.alter3d_ensure_zones()

        kg = cls.env.ref('uom.product_uom_kgm')

        def _prod(name, cost, tracking='none', uom=None, catalog='candle'):
            vals = {
                'name': name, 'type': 'consu', 'is_storable': True, 'tracking': tracking,
                'company_id': cls.company_b.id, 'standard_price': cost, 'alter3d_catalog_type': catalog,
            }
            if uom:
                vals['uom_id'] = uom.id
            return cls.env['product.product'].with_company(cls.company_b.id).create(vals)

        cls.wax = _prod('P11 Soy Wax (kg)', 600.0, tracking='lot', uom=kg)
        cls.fragrance = _prod('P11 Fragrance Oil (kg)', 4000.0, uom=kg)
        cls.wick = _prod('P11 Wick CD-8', 10.0)
        cls.wick_other = _prod('P11 Wick ECO-6', 12.0)
        cls.jar = _prod('P11 Glass Jar 200ml', 80.0)
        cls.candle = _prod('P11 Amber Candle 200ml', 0.0, tracking='lot')

        cls.bom = cls.env['mrp.bom'].sudo().create({
            'product_tmpl_id': cls.candle.product_tmpl_id.id,
            'product_qty': 50.0,
            'company_id': cls.company_b.id,
            'bom_line_ids': [
                Command.create({'product_id': cls.wax.id, 'product_qty': 4.0}),
                Command.create({'product_id': cls.fragrance.id, 'product_qty': 0.4}),
                Command.create({'product_id': cls.wick.id, 'product_qty': 50.0}),
                Command.create({'product_id': cls.jar.id, 'product_qty': 50.0}),
            ],
        })

    # ------------------------------------------------------------------ helpers
    def _env(self, user, company=None):
        co = company or user.company_id
        return api.Environment(self.env.cr, user.id, {'allowed_company_ids': [co.id]})

    def _seed(self, product, qty, lot=None):
        line = {'product_id': product.id, 'counted_qty': qty}
        if lot:
            line['lot_id'] = lot.id
        req = self._env(self.wh_user_b)['alter3d.stock.request'].with_company(self.company_b.id).create({
            'company_id': self.company_b.id,
            'warehouse_id': self.wh_b.id,
            'location_id': self.wh_b.lot_stock_id.id,
            'request_type': 'adjustment',
            'reason': 'P11 count',
            'line_ids': [Command.create(line)],
        })
        req.action_submit()
        self._env(self.owner_b)['alter3d.stock.request'].browse(req.id).action_approve_and_post()

    def _stock(self, product, lot=None):
        Quant = self.env['stock.quant'].sudo()
        return Quant._get_available_quantity(product, self.wh_b.lot_stock_id, lot_id=lot) if lot \
            else Quant._get_available_quantity(product, self.wh_b.lot_stock_id)

    def _stock_all(self, wax_qty=20.0):
        lot = self._env(self.owner_b)['stock.lot'].with_company(self.company_b.id).create({
            'product_id': self.wax.id, 'company_id': self.company_b.id,
            'alter3d_supplier_lot_ref': 'WAX-SUP-001',
        })
        self._seed(self.wax, wax_qty, lot)
        self._seed(self.fragrance, 5.0)
        self._seed(self.wick, 200.0)
        self._seed(self.jar, 200.0)
        return lot

    def _enable(self):
        self._env(self.owner_b)['res.company'].browse(self.company_b.id).action_alter3d_enable_candles()

    def _batch_vals(self, **extra):
        vals = {
            'company_id': self.company_b.id,
            'product_id': self.candle.id,
            'bom_id': self.bom.id,
            'qty': 50.0,
            'wax_product_id': self.wax.id,
            'fragrance_product_id': self.fragrance.id,
            'wick_product_id': self.wick.id,
            'jar_product_id': self.jar.id,
            'wax_qty': 4.0,
            'fragrance_qty': 0.4,
            'wick_size': 'cd_8',
            'cure_hours': 48.0,
            'unit_sale_price_dzd': 1500.0,
        }
        vals.update(extra)
        return vals

    def _batch(self, user=None, **extra):
        return self._env(user or self.prod_b)['alter3d.candle.batch'].create(self._batch_vals(**extra))

    # ------------------------------------------------------------------ R-18 gate
    def test_01_owner_activation_gate(self):
        company_env = lambda user, co: self._env(user, co)['res.company'].browse(co.id)  # noqa: E731
        with self.assertRaises(ValidationError):
            self._batch()
        self.assertFalse(self.company_b.alter3d_candles_enabled)
        for user in (self.manager_b, self.prod_b, self.sales_b, self.operator_b):
            assert_refused(self, company_env(user, self.company_b).action_alter3d_enable_candles)
        assert_refused(self, self.company_b.action_alter3d_enable_candles)  # sudo/bootstrap
        assert_refused(self, company_env(self.owner_a, self.company_a).action_alter3d_enable_candles)
        assert_refused(self, self.company_b.sudo().write, {'alter3d_candles_enabled': True})
        assert_refused(self, company_env(self.owner_b, self.company_b).with_context(install_mode=True).write,
                       {'alter3d_candles_enabled': True})
        assert_refused(self, self.company_b._write_candle_flags, {'alter3d_candles_enabled': True}, _token='forged')
        self.assertFalse(self.company_b.alter3d_candles_enabled)

        self._enable()
        self.assertTrue(self.company_b.alter3d_candles_enabled)
        self.assertEqual(self.company_b.alter3d_candles_enabled_by, self.owner_b)
        with self.assertRaises(ValidationError):
            self._enable()
        batch = self._batch()
        self.assertEqual(batch.state, 'draft')
        self.assertTrue(batch.name.startswith('CND/B/'))
        assert_refused(self, batch.unlink)
        self._env(self.owner_b)['alter3d.candle.batch'].browse(batch.id).unlink()
        assert_refused(self, company_env(self.manager_b, self.company_b).action_alter3d_disable_candles)

    def test_02_fragrance_cap_recipe_and_role_validation(self):
        self._enable()
        ok = self._batch(wax_qty=88.0, fragrance_qty=12.0)
        self.assertEqual(ok.fragrance_pct, 12.0)
        with self.assertRaises(ValidationError):
            self._batch(wax_qty=87.99, fragrance_qty=12.01)
        with self.assertRaises(ValidationError):
            self._batch(wax_qty=0.0, fragrance_qty=1.0)
        with self.assertRaises(ValidationError):
            self._batch(wick_product_id=self.wick_other.id)
        with self.assertRaises(ValidationError):
            self._batch(cure_hours=0.0)
        with self.assertRaises(ValidationError):
            self._batch(qty=0.0)
        with self.assertRaises(ValidationError):
            self._batch(jar_product_id=self.wick.id)
        # Editing loads in draft re-validates the cap.
        draft = self._batch()
        with self.assertRaises(ValidationError):
            draft.write({'fragrance_qty': 2.0})
        # Roles: Owner/Manager/Production only; Operator, Sales and company A staff are refused.
        for user in (self.operator_b, self.sales_b, self.finance_b):
            assert_refused(self, self._env(user)['alter3d.candle.batch'].create, self._batch_vals())
        assert_refused(self, self._env(self.operator_a, self.company_a)['alter3d.candle.batch'].create,
                       self._batch_vals())
        assert_refused(self, self._env(self.owner_a, self.company_a)['alter3d.candle.batch'].create,
                       self._batch_vals())

    # ------------------------------------------------------------------ P11-03 / P11-04 flow
    def test_03_full_batch_flow_stock_waste_cure_cost_trace(self):
        self._enable()
        wax_lot = self._stock_all(20.0)
        batch = self._batch(waste_wax_qty=0.5, waste_fragrance_qty=0.05)
        batch.sudo().invalidate_recordset()
        self.assertEqual(batch.state, 'draft')

        self._env(self.prod_b)['alter3d.candle.batch'].browse(batch.id).action_confirm()
        self.assertEqual(batch.state, 'confirmed')
        mo = batch.mo_id
        self.assertEqual(mo.product_qty, 50.0)
        self.assertEqual(mo.company_id, self.company_b)
        self.assertEqual(sum(mo.move_raw_ids.filtered(lambda m: m.product_id == self.wax).mapped('product_uom_qty')), 4.0)
        assert_refused(self, self._env(self.prod_b)['alter3d.candle.batch'].browse(batch.id).action_confirm)

        self._env(self.manager_b)['alter3d.candle.batch'].browse(batch.id).action_produce()
        self.assertEqual(batch.state, 'curing')
        self.assertEqual(mo.state, 'done')
        self.assertEqual(batch.lot_id.name, batch.name)
        self.assertEqual(self._stock(self.candle), 50.0)
        self.assertEqual(self._stock(self.wax), 20.0 - 4.0 - 0.5)
        self.assertAlmostEqual(self._stock(self.fragrance), 5.0 - 0.4 - 0.05, places=4)
        self.assertEqual(self._stock(self.wick), 150.0)
        self.assertEqual(self._stock(self.jar), 150.0)
        trace = batch.trace_ids
        self.assertIn(wax_lot, trace.filtered(lambda t: t.role == 'component').mapped('lot_id'))
        self.assertEqual(trace.filtered(lambda t: t.role == 'finished').lot_id, batch.lot_id)
        self.assertEqual(batch.cure_ready_at - batch.produced_at, timedelta(hours=48))
        with self.assertRaises(ValidationError):
            self._env(self.owner_b)['alter3d.candle.batch'].browse(batch.id).action_mark_ready()
        self.assertEqual(batch.state, 'curing')
        assert_refused(self, self._env(self.prod_b)['alter3d.candle.batch'].browse(batch.id).write,
                       {'waste_wax_qty': 9.0})

        batch._write_batch_guarded(
            {'cure_ready_at': fields.Datetime.now() - timedelta(minutes=1)}, _token=BATCH_TOKEN)
        self._env(self.prod_b)['alter3d.candle.batch'].browse(batch.id).write({'cure_scrap_qty': 2.0})
        self._env(self.owner_b)['alter3d.candle.batch'].browse(batch.id).action_mark_ready()
        self.assertEqual(batch.state, 'ready')
        self.assertEqual(self._stock(self.candle), 48.0)
        self.assertEqual(batch.good_qty, 48.0)

        owner_batch = self._env(self.owner_b)['alter3d.candle.batch'].browse(batch.id)
        self.assertEqual(owner_batch.component_cost_dzd, 8500.0)
        self.assertEqual(owner_batch.waste_cost_dzd, 500.0)
        self.assertEqual(owner_batch.total_cost_dzd, 9000.0)
        self.assertEqual(owner_batch.unit_cost_dzd, 187.5)
        self.assertEqual(owner_batch.revenue_dzd, 72000.0)
        self.assertEqual(owner_batch.margin_dzd, 63000.0)
        self.assertEqual(owner_batch.margin_pct, 87.5)
        fin_batch = self._env(self.finance_b)['alter3d.candle.batch'].browse(batch.id)
        self.assertEqual(fin_batch.read(['margin_dzd'])[0]['margin_dzd'], 63000.0)

        # Margin and cost are hidden from Production (and from Sales/Operator who have no access at all).
        prod_env = self._env(self.prod_b)
        prod_batch = prod_env['alter3d.candle.batch'].browse(batch.id)
        for fname in ('margin_dzd', 'total_cost_dzd', 'component_cost_dzd', 'unit_cost_dzd', 'margin_pct'):
            assert_refused(self, prod_batch.read, [fname])
            self.assertNotIn(fname, prod_env['alter3d.candle.batch'].fields_get())
        assert_refused(self, prod_env['alter3d.candle.batch'].search, [('margin_dzd', '>', 0)])
        assert_refused(self, prod_env['alter3d.candle.batch']._read_group, [], aggregates=['total_cost_dzd:sum'])
        assert_refused(self, prod_env['alter3d.candle.batch'].formatted_read_group, [], [], ['total_cost_dzd:sum'])
        assert_refused(self, call_kw, prod_env['alter3d.candle.batch'], 'formatted_read_group',
                       [[], [], ['margin_dzd:sum']], {'context': {'install_mode': True}})
        for user in (self.sales_b, self.operator_b):
            assert_refused(self, self._env(user)['alter3d.candle.batch'].search, [])
        # Closed batch is immutable; ready batch cannot be re-run.
        assert_refused(self, owner_batch.write, {'cure_scrap_qty': 1.0})
        assert_refused(self, owner_batch.action_produce)
        assert_refused(self, owner_batch.action_cancel)
        assert_refused(self, owner_batch.unlink)

    def test_04_shortage_fails_closed_and_cancel_releases(self):
        self._enable()
        self._seed(self.fragrance, 5.0)
        self._seed(self.wick, 200.0)
        self._seed(self.jar, 200.0)
        lot = self._env(self.owner_b)['stock.lot'].with_company(self.company_b.id).create({
            'product_id': self.wax.id, 'company_id': self.company_b.id, 'alter3d_supplier_lot_ref': 'WAX-SHORT',
        })
        self._seed(self.wax, 1.0, lot)
        batch = self._batch()
        env_batch = self._env(self.prod_b)['alter3d.candle.batch'].browse(batch.id)
        assert_state_unchanged(self, self.env, ['mrp.production'], env_batch.action_confirm)
        self.assertEqual(batch.state, 'draft')
        self.assertFalse(batch.mo_id)
        # Cancel a draft, then a confirmed batch (MO cancelled, no stock moved).
        env_batch.action_cancel()
        self.assertEqual(batch.state, 'cancelled')
        more = self._seed(self.wax, 10.0, lot) or self._batch()
        more_env = self._env(self.prod_b)['alter3d.candle.batch'].browse(more.id)
        more_env.action_confirm()
        self.assertEqual(more.state, 'confirmed')
        more_env.action_cancel()
        self.assertEqual(more.state, 'cancelled')
        self.assertEqual(more.mo_id.state, 'cancel')
        self.assertEqual(self._stock(self.candle), 0.0)

    def test_05_forged_writes_locks_and_company_isolation(self):
        self._enable()
        self._stock_all(20.0)
        batch = self._batch()
        prod_batch = self._env(self.prod_b)['alter3d.candle.batch'].browse(batch.id)
        for vals in ({'state': 'ready'}, {'component_cost_dzd': 1.0}, {'mo_id': 1}, {'margin_dzd': 99999.0},
                     {'cure_ready_at': fields.Datetime.now()}):
            assert_refused(self, prod_batch.write, vals)
            assert_refused(self, prod_batch.with_context(install_mode=True, alter3d_batch_token=True).write, vals)
        assert_refused(self, prod_batch._write_batch_guarded, {'state': 'ready'}, _token='forged')
        assert_refused(self, self._env(self.prod_b)['alter3d.candle.batch'].create, self._batch_vals(state='ready'))
        assert_refused(self, prod_batch.write, {'cure_scrap_qty': 1.0})  # only while curing
        assert_refused(self, prod_batch.action_produce)  # not confirmed
        assert_refused(self, prod_batch.action_mark_ready)
        prod_batch.action_confirm()
        assert_refused(self, prod_batch.write, {'qty': 10.0})
        assert_refused(self, prod_batch.write, {'wax_qty': 1.0})
        assert_refused(self, prod_batch.unlink)

        Trace = self._env(self.owner_b)['alter3d.candle.batch.trace']
        assert_refused(self, Trace.create, {'batch_id': batch.id, 'role': 'component', 'product_id': self.wax.id})
        assert_refused(self, Trace._alter3d_create_trace, [{'batch_id': batch.id}], _token='forged')
        prod_batch.action_produce()
        trace = self._env(self.owner_b)['alter3d.candle.batch.trace'].search([('batch_id', '=', batch.id)])
        self.assertTrue(trace)
        assert_refused(self, trace[0].write, {'qty': 0.0})
        assert_refused(self, trace[0].unlink)

        # Company A owner and operator cannot see or touch Alter Candle batches or traces.
        env_a = self._env(self.owner_a, self.company_a)
        self.assertFalse(env_a['alter3d.candle.batch'].search([('id', '=', batch.id)]))
        assert_refused(self, env_a['alter3d.candle.batch'].browse(batch.id).read, ['name'])
        assert_refused(self, env_a['alter3d.candle.batch'].browse(batch.id).action_mark_ready)
        assert_refused(self, self._env(self.operator_a, self.company_a)['alter3d.candle.batch'].search, [])
        self.assertFalse(env_a['alter3d.candle.batch.trace'].search([('batch_id', '=', batch.id)]))
        assert_company_validator_reflection(self, self.env)

    def test_06_disable_blocked_while_batches_open(self):
        self._enable()
        batch = self._batch()
        owner_company = self._env(self.owner_b)['res.company'].browse(self.company_b.id)
        with self.assertRaises(ValidationError):
            owner_company.action_alter3d_disable_candles()
        self.assertTrue(self.company_b.alter3d_candles_enabled)
        self._env(self.prod_b)['alter3d.candle.batch'].browse(batch.id).action_cancel()
        owner_company.action_alter3d_disable_candles()
        self.assertFalse(self.company_b.alter3d_candles_enabled)
        with self.assertRaises(ValidationError):
            self._batch()

    def test_07_mold_tooling_lifecycle_and_rc_matrix(self):
        """Phase 9 mold tooling cycle increment, family guard, auto-retire, RC-1 and RC-3 5-grant isolation."""
        self._enable()
        self._stock_all(60.0)
        Tooling = self._env(self.owner_b)['alter3d.mold.tooling']
        bad_mold = Tooling.create({
            'name': 'Thermoform Tray Mold', 'company_id': self.company_b.id,
            'mold_family': 'thermoformed_plastic', 'max_cycles': 10,
        })
        with self.assertRaises(ValidationError):
            self._batch(mold_id=bad_mold.id)
        silicone = Tooling.create({
            'name': 'Pillar Silicone Mold', 'company_id': self.company_b.id,
            'mold_family': 'platinum_silicone', 'max_cycles': 2,
        })
        b1 = self._batch(mold_id=silicone.id, mold_pours=1)
        b1_env = self._env(self.prod_b)['alter3d.candle.batch'].browse(b1.id)
        b1_env.action_confirm()
        b1_env.action_produce()
        silicone.invalidate_recordset()
        self.assertEqual(silicone.cycle_count, 1)
        self.assertEqual(silicone.state, 'ready')

        # 2 pours exceeds remaining 1 cycle -> confirm refuses cleanly
        b_too_many = self._batch(mold_id=silicone.id, mold_pours=2)
        with self.assertRaises(ValidationError):
            self._env(self.prod_b)['alter3d.candle.batch'].browse(b_too_many.id).action_confirm()
        b_too_many.action_cancel()

        b2 = self._batch(mold_id=silicone.id, mold_pours=1)
        b2_env = self._env(self.prod_b)['alter3d.candle.batch'].browse(b2.id)
        b2_env.action_confirm()
        b2_env.action_produce()
        silicone.invalidate_recordset()
        self.assertEqual(silicone.cycle_count, 2)
        self.assertEqual(silicone.state, 'retired')

        b3 = self._batch(mold_id=silicone.id, mold_pours=1)
        with self.assertRaises(ValidationError):
            self._env(self.prod_b)['alter3d.candle.batch'].browse(b3.id).action_confirm()
        b3.action_cancel()

        # RC-1 all write routes refused for Operator/Sales on candle batch
        assert_all_write_routes_refused(
            self, self._env(self.operator_b), 'alter3d.candle.batch',
            create_vals=self._batch_vals(), target_rec=b1, write_vals={'note': 'forged'},
        )
        assert_all_write_routes_refused(
            self, self._env(self.sales_b), 'alter3d.candle.batch',
            create_vals=self._batch_vals(), target_rec=b1, write_vals={'note': 'forged'},
        )

        # RC-3 5-grant isolation across two activated Candle companies
        co_c = self.env['res.company'].create({
            'name': 'Alter Candle East (Synthetic)',
            'alter3d_is_candle_company': True,
            'currency_id': self.env.ref('base.DZD').id,
            'country_id': self.env.ref('base.dz').id,
        })
        self.env.ref('base.user_root').write({'company_ids': [Command.link(co_c.id)]})
        grp_owner = self.env.ref('alter3d_security.group_alter3d_owner')
        owner_c = self.env['res.users'].create({
            'name': 'P11 Owner C', 'login': 'p11_owner_c', 'email': 'p11.owner.c@synthetic.alter3d.local',
            'company_id': co_c.id, 'company_ids': [Command.set([co_c.id])],
            'group_ids': [Command.set([grp_owner.id])],
        })
        owner_dual_bc = self.env['res.users'].create({
            'name': 'P11 Owner Dual BC', 'login': 'p11_owner_dual_bc',
            'email': 'p11.owner.bc@synthetic.alter3d.local',
            'company_id': self.company_b.id, 'company_ids': [Command.set([self.company_b.id, co_c.id])],
            'group_ids': [Command.set([grp_owner.id])],
        })
        self._env(owner_c, co_c)['res.company'].browse(co_c.id).action_alter3d_enable_candles()
        kg = self.env.ref('uom.product_uom_kgm')

        def _p_c(name, uom=None):
            v = {'name': name, 'type': 'consu', 'is_storable': True, 'company_id': co_c.id,
                 'alter3d_catalog_type': 'candle'}
            if uom:
                v['uom_id'] = uom.id
            return self.env['product.product'].with_company(co_c.id).create(v)

        wax_c, frag_c, wick_c, jar_c, candle_c = (
            _p_c('C Wax', kg), _p_c('C Frag', kg), _p_c('C Wick'), _p_c('C Jar'), _p_c('C Candle'),
        )
        bom_c = self.env['mrp.bom'].sudo().create({
            'product_tmpl_id': candle_c.product_tmpl_id.id, 'product_qty': 50.0, 'company_id': co_c.id,
            'bom_line_ids': [
                Command.create({'product_id': wax_c.id, 'product_qty': 4.0}),
                Command.create({'product_id': frag_c.id, 'product_qty': 0.4}),
                Command.create({'product_id': wick_c.id, 'product_qty': 50.0}),
                Command.create({'product_id': jar_c.id, 'product_qty': 50.0}),
            ],
        })
        batch_c = self._env(owner_c, co_c)['alter3d.candle.batch'].create({
            'company_id': co_c.id, 'product_id': candle_c.id, 'bom_id': bom_c.id, 'qty': 50.0,
            'wax_product_id': wax_c.id, 'fragrance_product_id': frag_c.id,
            'wick_product_id': wick_c.id, 'jar_product_id': jar_c.id,
            'wax_qty': 4.0, 'fragrance_qty': 0.4, 'wick_size': 'cd_8', 'cure_hours': 24.0,
        })
        assert_two_company_isolation(
            self, 'alter3d.candle.batch', b1, batch_c,
            {'only_a': self.owner_b, 'only_b': owner_c, 'dual': owner_dual_bc, 'no_grant': self.owner_a},
            self.company_b, co_c, read_fields=['id', 'name', 'state'],
        )
        assert_company_validator_reflection(self, self.env)


@tagged('post_install', '-at_install')
class TestPhase11CandlesConcurrency(TransactionCase):
    """RC-7 isolated 2-cursor PostgreSQL race on mold cycle cap (max_cycles=1 -> 1 pours, 1 refused)."""

    def test_01_rc7_two_cursor_concurrent_candle_pour_on_1_cycle_mold(self):
        dbname = self.env.cr.dbname
        pool = odoo.sql_db.db_connect(dbname)
        tag = uuid.uuid4().hex[:8]

        with pool.cursor() as setup_cr:
            s_env = api.Environment(setup_cr, SUPERUSER_ID, {})
            co = s_env['res.company'].create({
                'name': f'RC7 Candle Co {tag}',
                'alter3d_is_candle_company': True,
                'currency_id': s_env.ref('base.DZD').id,
                'country_id': s_env.ref('base.dz').id,
            })
            s_env.ref('base.user_root').write({'company_ids': [Command.link(co.id)]})
            grp_owner = s_env.ref('alter3d_security.group_alter3d_owner')
            grp_wh = s_env.ref('alter3d_security.group_alter3d_warehouse')
            grp_prod = s_env.ref('alter3d_security.group_alter3d_production')
            owner = s_env['res.users'].create({
                'name': f'RC7 C Owner {tag}', 'login': f'rc7_c_owner_{tag}',
                'email': f'rc7.c.owner.{tag}@synthetic.alter3d.local',
                'company_id': co.id, 'company_ids': [Command.set([co.id])],
                'group_ids': [Command.set([grp_owner.id])],
            })
            wh_u = s_env['res.users'].create({
                'name': f'RC7 C WH {tag}', 'login': f'rc7_c_wh_{tag}',
                'email': f'rc7.c.wh.{tag}@synthetic.alter3d.local',
                'company_id': co.id, 'company_ids': [Command.set([co.id])],
                'group_ids': [Command.set([grp_wh.id])],
            })
            prod_u = s_env['res.users'].create({
                'name': f'RC7 C Prod {tag}', 'login': f'rc7_c_prod_{tag}',
                'email': f'rc7.c.prod.{tag}@synthetic.alter3d.local',
                'company_id': co.id, 'company_ids': [Command.set([co.id])],
                'group_ids': [Command.set([grp_prod.id])],
            })
            s_env['res.company'].with_user(owner).with_company(co.id).browse(co.id).action_alter3d_enable_candles()
            wh = s_env['stock.warehouse'].search([('company_id', '=', co.id)], limit=1)
            if not wh:
                wh = s_env['stock.warehouse'].create({
                    'name': f'RC7 CWH {tag}', 'code': f'C{tag[:4]}',
                    'company_id': co.id, 'is_alter3d_main_warehouse': True,
                })
            wh.alter3d_ensure_zones()
            kg = s_env.ref('uom.product_uom_kgm')

            def _p(name, uom=None):
                v = {'name': name, 'type': 'consu', 'is_storable': True, 'company_id': co.id,
                     'alter3d_catalog_type': 'candle'}
                if uom:
                    v['uom_id'] = uom.id
                return s_env['product.product'].with_company(co.id).create(v)

            wax, frag, wick, jar, candle = (
                _p(f'RC7 Wax {tag}', kg), _p(f'RC7 Frag {tag}', kg),
                _p(f'RC7 Wick {tag}'), _p(f'RC7 Jar {tag}'), _p(f'RC7 Candle {tag}'),
            )
            s_req = s_env['alter3d.stock.request'].with_user(wh_u).with_company(co.id).create({
                'company_id': co.id, 'warehouse_id': wh.id, 'location_id': wh.lot_stock_id.id,
                'request_type': 'adjustment', 'reason': 'RC7 candle components',
                'line_ids': [
                    Command.create({'product_id': wax.id, 'counted_qty': 20.0}),
                    Command.create({'product_id': frag.id, 'counted_qty': 5.0}),
                    Command.create({'product_id': wick.id, 'counted_qty': 200.0}),
                    Command.create({'product_id': jar.id, 'counted_qty': 200.0}),
                ],
            })
            s_req.with_user(wh_u).action_submit()
            s_req.with_user(owner).action_approve_and_post()
            bom = s_env['mrp.bom'].create({
                'product_tmpl_id': candle.product_tmpl_id.id, 'product_qty': 50.0, 'company_id': co.id,
                'bom_line_ids': [
                    Command.create({'product_id': wax.id, 'product_qty': 4.0}),
                    Command.create({'product_id': frag.id, 'product_qty': 0.4}),
                    Command.create({'product_id': wick.id, 'product_qty': 50.0}),
                    Command.create({'product_id': jar.id, 'product_qty': 50.0}),
                ],
            })
            mold = s_env['alter3d.mold.tooling'].with_user(owner).with_company(co.id).create({
                'name': f'RC7 Mold {tag}', 'company_id': co.id,
                'mold_family': 'rigid_clamshell_pc', 'max_cycles': 1,
            })
            b_vals = {
                'company_id': co.id, 'product_id': candle.id, 'bom_id': bom.id, 'qty': 50.0,
                'wax_product_id': wax.id, 'fragrance_product_id': frag.id,
                'wick_product_id': wick.id, 'jar_product_id': jar.id,
                'wax_qty': 4.0, 'fragrance_qty': 0.4, 'wick_size': 'cd_8', 'cure_hours': 12.0,
                'mold_id': mold.id, 'mold_pours': 1,
            }
            b1 = s_env['alter3d.candle.batch'].with_user(prod_u).with_company(co.id).create(b_vals)
            b2 = s_env['alter3d.candle.batch'].with_user(prod_u).with_company(co.id).create(b_vals)
            b1.with_user(prod_u).action_confirm()
            b2.with_user(prod_u).action_confirm()
            co_id, prod_id_u, b1_id, b2_id, mold_id = co.id, prod_u.id, b1.id, b2.id, mold.id
            prod_ids = [wax.id, frag.id, wick.id, jar.id, candle.id]
            user_ids = [owner.id, wh_u.id, prod_u.id]
            setup_cr.commit()

        try:
            def _pour_1(cr, barrier):
                c_env = api.Environment(cr, prod_id_u, {'allowed_company_ids': [co_id]})
                if barrier is not None:
                    barrier.wait()
                c_env['alter3d.candle.batch'].browse(b1_id).action_produce()
                return b1_id

            def _pour_2(cr, barrier):
                c_env = api.Environment(cr, prod_id_u, {'allowed_company_ids': [co_id]})
                if barrier is not None:
                    barrier.wait()
                c_env['alter3d.candle.batch'].browse(b2_id).action_produce()
                return b2_id

            results, errors = run_two_cursor_race(
                dbname, _pour_1, _pour_2, retry_serialization=True, registry=self.env.registry,
            )
            winners = [r for r in results if r is not None]
            losers = [e for e in errors if e is not None]
            self.assertEqual(len(winners), 1, f'Expected 1 winning pour, got {results} / {errors}')
            self.assertEqual(len(losers), 1, f'Expected 1 ValidationError, got {results} / {errors}')
            self.assertIsInstance(losers[0], ValidationError)

            with pool.cursor() as check_cr:
                v_env = api.Environment(check_cr, SUPERUSER_ID, {})
                m = v_env['alter3d.mold.tooling'].browse(mold_id)
                self.assertEqual(m.cycle_count, 1)
                self.assertEqual(m.state, 'retired')
        finally:
            with pool.cursor() as clean_cr:
                c_env = api.Environment(clean_cr, SUPERUSER_ID, {})
                for pid in prod_ids:
                    c_env['product.product'].browse(pid).product_tmpl_id.write({'active': False})
                for uid in user_ids:
                    c_env['res.users'].browse(uid).write({'active': False})
                clean_cr.commit()
