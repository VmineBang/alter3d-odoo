from datetime import timedelta
import uuid

import odoo
from odoo import SUPERUSER_ID, Command, api, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.service.model import call_kw
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.alter3d_maintenance.models.maint_tokens import PM_RULE_TOKEN
from odoo.addons.alter3d_security.tests.common_rc import (
    assert_all_write_routes_refused,
    assert_company_validator_reflection,
    assert_refused,
    assert_state_unchanged,
    assert_two_company_isolation,
    run_two_cursor_race,
)


@tagged('post_install', '-at_install')
class TestPhase10Maintenance(TransactionCase):
    """Phase 10: internal machine maintenance and customer printer repairs (P10-01..P10-04)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.company_b = cls.env.ref('alter3d_core.company_alter_candle_synthetic')
        cls.company_c = cls.env['res.company'].create({
            'name': 'P10 Isolated C (Synthetic)',
            'currency_id': cls.env.ref('base.DZD').id,
            'country_id': cls.env.ref('base.dz').id,
        })
        cls.env.ref('base.user_root').write({'company_ids': [Command.link(cls.company_c.id)]})

        def _group(xmlid):
            return cls.env.ref('alter3d_security.' + xmlid)

        Users = cls.env['res.users']

        def _user(login, group_xmlid, company, extra_companies=()):
            return Users.create({
                'name': 'P10 ' + login,
                'login': 'p10_' + login,
                'email': 'p10.%s@synthetic.alter3d.local' % login,
                'company_id': company.id,
                'company_ids': [Command.set([company.id] + [c.id for c in extra_companies])],
                'group_ids': [Command.set([_group(group_xmlid).id])],
            })

        cls.owner_a = _user('owner_a', 'group_alter3d_owner', cls.company_a)
        cls.owner_b = _user('owner_b', 'group_alter3d_owner', cls.company_b)
        cls.owner_c = _user('owner_c', 'group_alter3d_owner', cls.company_c)
        cls.owner_dual = _user('owner_dual', 'group_alter3d_owner', cls.company_a, (cls.company_b,))
        cls.manager_a = _user('manager_a', 'group_alter3d_manager', cls.company_a)
        cls.tech_a = _user('tech_a', 'group_alter3d_technician', cls.company_a)
        cls.prod_a = _user('prod_a', 'group_alter3d_production', cls.company_a)
        cls.operator_a = _user('operator_a', 'group_alter3d_printer_operator', cls.company_a)
        cls.sales_a = _user('sales_a', 'group_alter3d_sales', cls.company_a)
        cls.finance_a = _user('finance_a', 'group_alter3d_finance', cls.company_a)
        cls.wh_user_a = _user('wh_a', 'group_alter3d_warehouse', cls.company_a)

        cls.wh_a = cls.env['stock.warehouse'].search([('company_id', '=', cls.company_a.id)], limit=1)
        if not cls.wh_a:
            cls.wh_a = cls.env['stock.warehouse'].create({
                'name': 'P10 WH A', 'code': 'P10A', 'company_id': cls.company_a.id,
                'is_alter3d_main_warehouse': True,
            })
        cls.wh_a.alter3d_ensure_zones()
        cls.team_a = cls.env['alter3d.maint.stock.mixin']._alter3d_default_team(cls.company_a)

        def _part(name, cost, company=cls.company_a):
            return cls.env['product.product'].with_company(company.id).create({
                'name': name, 'type': 'consu', 'is_storable': True, 'company_id': company.id,
                'alter3d_catalog_type': 'spare_part', 'standard_price': cost,
            })

        cls.part_a = _part('P10 Heater Block', 1500.0)
        cls.resale_part_a = _part('P10 Resale Hotend', 9000.0)
        cls.consumable_a = _part('P10 Thermal Paste', 200.0)
        cls.part_b = _part('P10 Candle Co Part', 100.0, cls.company_b)

        cls.customer_a = cls.env['res.partner'].with_company(cls.company_a.id).create({
            'name': 'P10 Repair Customer (Synthetic)', 'company_id': cls.company_a.id,
        })

    # ------------------------------------------------------------------ helpers
    def _env(self, user, company=None):
        co = company or user.company_id
        return api.Environment(self.env.cr, user.id, {'allowed_company_ids': [co.id]})

    def _seed_stock(self, product, qty):
        wh_env = self._env(self.wh_user_a)
        req = wh_env['alter3d.stock.request'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'warehouse_id': self.wh_a.id,
            'location_id': self.wh_a.lot_stock_id.id,
            'request_type': 'adjustment',
            'reason': 'P10 spare part count',
            'line_ids': [Command.create({'product_id': product.id, 'counted_qty': qty})],
        })
        req.action_submit()
        self._env(self.owner_a)['alter3d.stock.request'].browse(req.id).action_approve_and_post()

    def _stock(self, product):
        return self.env['stock.quant'].sudo()._get_available_quantity(product, self.wh_a.lot_stock_id)

    def _equipment(self, machine_class='extruder', name='P10 Extruder #1'):
        return self._env(self.owner_a)['maintenance.equipment'].create({
            'name': name, 'company_id': self.company_a.id, 'alter3d_machine_class': machine_class,
        })

    def _request(self, eq, user=None):
        return self._env(user or self.tech_a)['maintenance.request'].create({
            'name': 'P10 request', 'equipment_id': eq.id, 'company_id': self.company_a.id,
            'maintenance_team_id': self.team_a.id,
        })

    def _ticket(self, user=None, **extra):
        vals = {
            'company_id': self.company_a.id,
            'partner_id': self.customer_a.id,
            'customer_device': 'Creality Ender 3 V2',
            'serial_no': 'SYN-0001',
            'intake_notes': 'Nozzle clogged, bed not heating',
        }
        vals.update(extra)
        return self._env(user or self.tech_a)['alter3d.repair.ticket'].create(vals)

    # ------------------------------------------------------------------ P10-01 / P10-02
    def test_01_default_pm_rules_hours_and_days_idempotent_generation(self):
        eq = self._equipment('extruder')
        eq.action_alter3d_apply_default_pm_rules()
        eq.action_alter3d_apply_default_pm_rules()
        rules = eq.sudo().alter3d_pm_rule_ids
        self.assertEqual(set(rules.mapped('task_type')), {'heater_check', 'nozzle_swap', 'lubrication'})
        self.assertFalse(any(rules.mapped('is_due')))

        tech_env = self._env(self.tech_a)
        Log = tech_env['alter3d.equipment.hour.log']
        Log.create({'equipment_id': eq.id, 'hours': 150.0, 'note': 'shift 1'})
        self.assertEqual(eq.sudo().alter3d_manual_run_hours, 150.0)
        heater = rules.filtered(lambda r: r.task_type == 'heater_check')
        self.assertFalse(heater.is_due)
        entry = Log.create({'equipment_id': eq.id, 'hours': 60.0})
        self.assertEqual(entry.counter_after, 210.0)
        heater.invalidate_recordset()
        self.assertTrue(heater.is_due)

        tech_rule = tech_env['alter3d.equipment.pm.rule'].browse(heater.id)
        tech_rule.action_generate_request()
        req = heater.open_request_id
        self.assertTrue(req)
        self.assertEqual(req.maintenance_type, 'preventive')
        self.assertEqual(req.alter3d_pm_rule_id, heater)
        again = heater._alter3d_generate_request()
        self.assertFalse(again)
        self.assertEqual(self.env['maintenance.request'].sudo().search_count([('alter3d_pm_rule_id', '=', heater.id)]), 1)

        lube = rules.filtered(lambda r: r.task_type == 'lubrication')
        lube._write_pm_guarded({'last_done_date': fields.Date.today() - timedelta(days=45)}, _token=PM_RULE_TOKEN)
        lube.invalidate_recordset()
        self.assertTrue(lube.is_due)
        self.assertIn('days', lube.due_reason)
        self.env['alter3d.equipment.pm.rule']._alter3d_cron_generate_pm_requests()
        self.assertTrue(lube.open_request_id)

        # Completion resets the PM baseline and closes the open request.
        tech_req = self._env(self.tech_a)['maintenance.request'].browse(req.id)
        tech_req.action_alter3d_complete('Replaced heater cartridge')
        heater.invalidate_recordset()
        self.assertTrue(req.stage_id.done)
        self.assertEqual(heater.last_done_hours, 210.0)
        self.assertFalse(heater.open_request_id)
        self.assertFalse(heater.is_due)
        self.assertEqual(req.alter3d_completed_by, self.tech_a)

    def test_02_hour_log_and_baseline_refusals(self):
        eq = self._equipment('thermoformer', 'P10 Thermoformer')
        op_env = self._env(self.operator_a)
        op_env['alter3d.equipment.hour.log'].create({'equipment_id': eq.id, 'hours': 8.0})
        sales_env = self._env(self.sales_a)
        assert_refused(self, sales_env['alter3d.equipment.hour.log'].create, {'equipment_id': eq.id, 'hours': 1.0})
        for bad in (0.0, -2.0, 500.0):
            assert_refused(self, op_env['alter3d.equipment.hour.log'].create, {'equipment_id': eq.id, 'hours': bad})
        entry = op_env['alter3d.equipment.hour.log'].search([('equipment_id', '=', eq.id)], limit=1)
        assert_refused(self, entry.write, {'hours': 1.0})
        assert_refused(self, entry.unlink)
        tech_eq = self._env(self.tech_a)['maintenance.equipment'].browse(eq.id)
        assert_refused(self, tech_eq.write, {'alter3d_manual_run_hours': 9999.0})
        assert_refused(self, tech_eq.with_context(install_mode=True).write, {'alter3d_manual_run_hours': 9999.0})
        self.assertEqual(eq.sudo().alter3d_manual_run_hours, 8.0)

        eq.action_alter3d_apply_default_pm_rules()
        rule = eq.sudo().alter3d_pm_rule_ids[0]
        tech_rule = self._env(self.tech_a)['alter3d.equipment.pm.rule'].browse(rule.id)
        assert_refused(self, tech_rule.write, {'last_done_hours': 1000.0})
        assert_refused(self, tech_rule._write_pm_guarded, {'last_done_hours': 1000.0}, _token='forged')
        assert_refused(self, tech_rule.action_generate_request)
        assert_refused(self, self._env(self.tech_a)['alter3d.equipment.pm.rule'].create, {
            'equipment_id': eq.id, 'task_type': 'belt_tension', 'interval_hours': 0.0, 'interval_days': 0,
        })

    # ------------------------------------------------------------------ P10-04 gate
    def test_03_completion_gate_and_forged_stage_write(self):
        eq = self._equipment('cnc_router', 'P10 CNC')
        req = self._request(eq)
        done_stage = self.env['maintenance.stage'].sudo().search([('done', '=', True)], limit=1)
        tech_req = self._env(self.tech_a)['maintenance.request'].browse(req.id)
        assert_refused(self, tech_req.write, {'stage_id': done_stage.id})
        assert_refused(self, tech_req.with_context(install_mode=True, alter3d_maint_auth=True).write,
                       {'stage_id': done_stage.id})
        assert_refused(self, tech_req.write, {'alter3d_completed_by': self.tech_a.id})
        assert_refused(self, self._env(self.sales_a)['maintenance.request'].browse(req.id).action_alter3d_complete, 'x')
        op_req = self._env(self.operator_a)['maintenance.request'].browse(req.id)
        assert_refused(self, op_req.action_alter3d_complete, 'x')
        assert_refused(self, tech_req.action_alter3d_complete, '   ')
        self.assertFalse(req.stage_id.done)
        tech_req.action_alter3d_complete('Belt re-tensioned')
        self.assertTrue(req.stage_id.done)
        assert_refused(self, tech_req.action_alter3d_complete, 'again')
        assert_refused(self, tech_req.write, {'alter3d_labor_hours': 3.0})
        new_stage = self.env['maintenance.stage'].sudo().search([('done', '=', False)], limit=1)
        assert_refused(self, tech_req.write, {'stage_id': new_stage.id})

    # ------------------------------------------------------------------ P10-03 parts + cost privacy
    def test_04_spare_part_issue_stock_cost_rollup_and_privacy(self):
        eq = self._equipment('degassing_chamber', 'P10 Degasser')
        self._seed_stock(self.part_a, 5.0)
        req = self._request(eq)
        tech_env = self._env(self.tech_a)
        tech_req = tech_env['maintenance.request'].browse(req.id)
        line = tech_env['alter3d.maintenance.part.line'].create({
            'request_id': req.id, 'product_id': self.part_a.id, 'qty': 2.0,
        })
        self.assertEqual(line.sudo().state, 'draft')
        tech_req.write({'alter3d_labor_hours': 1.5})
        tech_req.action_alter3d_issue_parts()
        self.assertEqual(line.sudo().state, 'issued')
        self.assertEqual(self._stock(self.part_a), 3.0)
        picking = line.sudo().picking_id
        self.assertEqual(picking.state, 'done')
        self.assertEqual(picking.alter3d_print_job_ref, 'MNT/%s' % req.id)

        owner_env = self._env(self.owner_a)
        owner_req = owner_env['maintenance.request'].browse(req.id)
        owner_req.write({'alter3d_labor_rate_dzd': 800.0})
        owner_line = owner_env['alter3d.maintenance.part.line'].browse(line.id)
        self.assertEqual(owner_line.unit_cost_dzd, 1500.0)
        self.assertEqual(owner_line.line_cost_dzd, 3000.0)
        self.assertEqual(owner_req.alter3d_part_cost_dzd, 3000.0)
        self.assertEqual(owner_req.alter3d_labor_cost_dzd, 1200.0)
        self.assertEqual(owner_req.alter3d_total_cost_dzd, 4200.0)
        fin_req = self._env(self.finance_a)['maintenance.request'].browse(req.id)
        self.assertEqual(fin_req.read(['alter3d_total_cost_dzd'])[0]['alter3d_total_cost_dzd'], 4200.0)

        # Technician, Operator and Sales cannot read, filter, group or order by internal cost (including call_kw + install_mode).
        for user in (self.tech_a, self.operator_a, self.sales_a):
            env = self._env(user)
            req.sudo().message_subscribe(partner_ids=[user.partner_id.id])
            rec = env['maintenance.request'].browse(req.id)
            assert_refused(self, rec.read, ['alter3d_total_cost_dzd'])
            self.assertNotIn('alter3d_total_cost_dzd', env['maintenance.request'].fields_get())
            assert_refused(self, env['maintenance.request'].search, [('alter3d_total_cost_dzd', '>', 0)])
            assert_refused(self, env['maintenance.request']._read_group, [], aggregates=['alter3d_total_cost_dzd:sum'])
            assert_refused(self, env['maintenance.request'].formatted_read_group, [], [], ['alter3d_total_cost_dzd:sum'])
            assert_refused(self, call_kw, env['maintenance.request'], 'formatted_read_group',
                           [[], [], ['alter3d_total_cost_dzd:sum']], {'context': {'install_mode': True}})
            assert_refused(self, env['maintenance.request'].search, [], order='alter3d_total_cost_dzd desc')
            assert_refused(self, env['maintenance.equipment'].formatted_read_group, [], [], ['cost:sum'])
        assert_refused(self, tech_env['alter3d.maintenance.part.line'].browse(line.id).read, ['unit_cost_dzd'])
        assert_refused(self, self._env(self.operator_a)['alter3d.maintenance.part.line'].search, [])

        # Issued lines are immutable and forged ledger writes are refused.
        tech_line = tech_env['alter3d.maintenance.part.line'].browse(line.id)
        assert_refused(self, tech_line.write, {'qty': 1.0})
        assert_refused(self, tech_line.unlink)
        assert_refused(self, tech_line.write, {'state': 'draft'})
        assert_refused(self, tech_line._write_line_guarded, {'state': 'draft'}, _token='forged')
        assert_refused(self, tech_env['alter3d.maintenance.part.line'].create, {
            'request_id': req.id, 'product_id': self.part_a.id, 'qty': 1.0, 'state': 'issued', 'unit_cost_dzd': 0.0,
        })

    def test_05_over_issue_and_cross_company_part_refused_without_residue(self):
        eq = self._equipment('printer_3d', 'P10 Printer Asset')
        self._seed_stock(self.part_a, 1.0)
        req = self._request(eq)
        tech_env = self._env(self.tech_a)
        big = tech_env['alter3d.maintenance.part.line'].create({
            'request_id': req.id, 'product_id': self.part_a.id, 'qty': 4.0,
        })
        tech_req = tech_env['maintenance.request'].browse(req.id)
        self.env.flush_all()
        before = self.env['stock.picking'].sudo().search_count([])
        with self.assertRaises(ValidationError):
            tech_req.action_alter3d_issue_parts()
        self.env.flush_all()
        self.assertEqual(self.env['stock.picking'].sudo().search_count([]), before)
        self.assertEqual(self._stock(self.part_a), 1.0)
        self.assertEqual(big.sudo().state, 'draft')
        assert_refused(self, tech_req.action_alter3d_complete, 'with draft lines')
        assert_refused(self, tech_env['alter3d.maintenance.part.line'].create, {
            'request_id': req.id, 'product_id': self.part_b.id, 'qty': 1.0,
        })
        assert_refused(self, tech_env['alter3d.maintenance.part.line'].create, {
            'request_id': req.id, 'product_id': self.part_a.id, 'qty': 0.0,
        })

    def test_06_printer_asset_link_hours_and_hold_release(self):
        owner_env = self._env(self.owner_a)
        printer = owner_env['alter3d.printer'].with_company(self.company_a.id).create({
            'name': 'P10 Bambu P1S', 'company_id': self.company_a.id, 'ownership_type': 'owned_fleet',
            'printer_model': 'bambu_p1s_ams', 'ams_slot_count': '4',
        })
        eq = printer.sudo().equipment_id
        self.assertEqual(eq.alter3d_machine_class, 'printer_3d')
        printer.sudo().write({'cumulative_print_hours': 320.0, 'hours_since_maintenance': 320.0})
        eq.invalidate_recordset()
        self.assertEqual(eq.alter3d_run_hours, 320.0)
        self._env(self.tech_a)['maintenance.equipment'].browse(eq.id).action_alter3d_apply_default_pm_rules()
        belt = eq.sudo().alter3d_pm_rule_ids.filtered(lambda r: r.task_type == 'belt_tension')
        # baseline is taken at rule creation: not due until another 300h are printed.
        self.assertFalse(belt.is_due)
        printer.sudo().write({'cumulative_print_hours': 640.0})
        belt.invalidate_recordset()
        eq.invalidate_recordset()
        self.assertTrue(belt.is_due)
        self._env(self.tech_a)['alter3d.printer'].browse(printer.id).action_place_maintenance_hold('Belt service')
        belt._alter3d_generate_request()
        self._env(self.tech_a)['maintenance.request'].browse(belt.open_request_id.id).action_alter3d_complete('Belts tensioned')
        printer.invalidate_recordset()
        self.assertFalse(printer.maintenance_hold)
        self.assertEqual(printer.hours_since_maintenance, 0.0)
        self.assertEqual(belt.last_done_hours, 640.0)

    # ------------------------------------------------------------------ Customer repair tickets
    def _quote_ticket(self, ticket, hours=2.0, resale=True):
        tech_ticket = self._env(self.tech_a)['alter3d.repair.ticket'].browse(ticket.id)
        tech_ticket.write({'diagnosis': 'Hotend failed; replace and re-paste', 'diagnostic_fee_dzd': 2000.0,
                           'labor_hours': hours, 'labor_price_per_hour_dzd': 3000.0})
        tech_ticket.action_diagnose()
        Line = self._env(self.tech_a)['alter3d.repair.part.line']
        if resale:
            Line.create({'ticket_id': ticket.id, 'product_id': self.resale_part_a.id, 'qty': 1.0,
                         'part_class': 'resale', 'unit_price_dzd': 12000.0})
        Line.create({'ticket_id': ticket.id, 'product_id': self.consumable_a.id, 'qty': 1.0,
                     'part_class': 'internal_consumable'})
        tech_ticket.action_send_quote()
        return tech_ticket

    def test_07_repair_ticket_full_lifecycle_cost_and_qc_separation(self):
        self._seed_stock(self.resale_part_a, 2.0)
        self._seed_stock(self.consumable_a, 3.0)
        ticket = self._ticket()
        self.assertEqual(ticket.state, 'draft')
        self.assertTrue(ticket.name.startswith('REP/'))
        self._env(self.owner_a)['alter3d.repair.ticket'].browse(ticket.id).write({'labor_cost_per_hour_dzd': 1000.0})
        tech_ticket = self._env(self.tech_a)['alter3d.repair.ticket'].browse(ticket.id)
        assert_refused(self, tech_ticket.action_diagnose)
        tech_ticket = self._quote_ticket(ticket)
        self.assertEqual(ticket.state, 'quoted')
        self.assertEqual(ticket.quote_total_dzd, 20000.0)
        self.assertFalse(ticket.requires_owner_approval)
        assert_refused(self, tech_ticket.action_start_repair)

        sales_ticket = self._env(self.sales_a)['alter3d.repair.ticket'].browse(ticket.id)
        assert_refused(self, sales_ticket.action_customer_approve)
        sales_ticket.write({'approval_input': 'WhatsApp OK 24/11 10:30'})
        sales_ticket.action_customer_approve()
        self.assertEqual(ticket.state, 'approved')
        self.assertTrue(ticket.customer_approved)

        tech_ticket.action_start_repair()
        self.assertEqual(ticket.repaired_by, self.tech_a)
        # Billed resale parts must be on the approved quote; consumables may be added.
        Line = self._env(self.tech_a)['alter3d.repair.part.line']
        assert_refused(self, Line.create, {
            'ticket_id': ticket.id, 'product_id': self.resale_part_a.id, 'qty': 1.0,
            'part_class': 'resale', 'unit_price_dzd': 100.0,
        })
        assert_refused(self, tech_ticket.write, {'diagnosis': 'rewrite history'})
        assert_refused(self, tech_ticket.action_submit_qc)
        tech_ticket.action_issue_parts()
        self.assertEqual(self._stock(self.resale_part_a), 1.0)
        self.assertEqual(self._stock(self.consumable_a), 2.0)
        assert_refused(self, tech_ticket.action_issue_parts)
        tech_ticket.action_submit_qc()
        assert_refused(self, tech_ticket.action_qc_pass)
        assert_refused(self, self._env(self.sales_a)['alter3d.repair.ticket'].browse(ticket.id).action_qc_pass)
        # QC Fail sends ticket back to in_repair; then second QC Pass succeeds.
        prod_ticket = self._env(self.prod_a)['alter3d.repair.ticket'].browse(ticket.id)
        assert_refused(self, prod_ticket.action_qc_fail)
        prod_ticket.action_qc_fail('Thermistor wire loose')
        self.assertEqual(ticket.state, 'in_repair')
        tech_ticket.action_submit_qc()
        prod_ticket.action_qc_pass('Heats to 220C in 40s')
        self.assertEqual(ticket.state, 'ready')
        self.assertEqual(ticket.qc_by, self.prod_a)
        sales_ticket.action_deliver()
        self.assertEqual(ticket.state, 'delivered')
        assert_refused(self, sales_ticket.action_deliver)
        assert_refused(self, tech_ticket.write, {'internal_note': 'x'})
        assert_refused(self, tech_ticket.write, {'internal_note': 'x', 'customer_device': 'swap'})
        assert_refused(self, tech_ticket.action_cancel, 'late')

        owner_ticket = self._env(self.owner_a)['alter3d.repair.ticket'].browse(ticket.id)
        self.assertEqual(owner_ticket.parts_cost_dzd, 9200.0)
        self.assertEqual(owner_ticket.labor_cost_dzd, 2000.0)
        self.assertEqual(owner_ticket.internal_cost_dzd, 11200.0)
        self.assertEqual(owner_ticket.margin_dzd, 20000.0 - 11200.0)
        for user in (self.sales_a, self.operator_a, self.tech_a):
            rec = self._env(user)['alter3d.repair.ticket'].browse(ticket.id)
            assert_refused(self, rec.read, ['margin_dzd'])
            assert_refused(self, rec.read, ['internal_cost_dzd'])
            self.assertNotIn('margin_dzd', self._env(user)['alter3d.repair.ticket'].fields_get())
            assert_refused(self, self._env(user)['alter3d.repair.ticket'].search, [('margin_dzd', '>', 0)])
            assert_refused(self, self._env(user)['alter3d.repair.ticket']._read_group, [],
                           aggregates=['internal_cost_dzd:sum'])
            assert_refused(self, self._env(user)['alter3d.repair.ticket'].formatted_read_group, [], [],
                           ['margin_dzd:sum'])
        line = self._env(self.sales_a)['alter3d.repair.part.line'].search([('ticket_id', '=', ticket.id)])
        self.assertEqual(len(line), 2)
        assert_refused(self, line[0].read, ['unit_cost_dzd'])
        self.assertEqual(
            sorted(self._env(self.finance_a)['alter3d.repair.part.line'].search(
                [('ticket_id', '=', ticket.id)]).mapped('unit_cost_dzd')), [200.0, 9000.0])

    def test_08_owner_threshold_branch_decline_and_cancel(self):
        ticket = self._ticket()
        tech_ticket = self._quote_ticket(ticket, hours=20.0, resale=False)
        self.assertEqual(ticket.quote_total_dzd, 62000.0)
        self.assertTrue(ticket.requires_owner_approval)
        sales_ticket = self._env(self.sales_a)['alter3d.repair.ticket'].browse(ticket.id)
        sales_ticket.write({'approval_input': 'phone call 24/11'})
        sales_ticket.action_customer_approve()
        self.assertEqual(ticket.state, 'quoted')
        assert_refused(self, tech_ticket.action_start_repair)
        manager_ticket = self._env(self.manager_a)['alter3d.repair.ticket'].browse(ticket.id)
        assert_refused(self, manager_ticket.action_owner_approve)
        assert_refused(self, tech_ticket.action_revise_quote)
        self._env(self.owner_a)['alter3d.repair.ticket'].browse(ticket.id).action_owner_approve()
        self.assertEqual(ticket.state, 'approved')
        self.assertEqual(ticket.owner_approved_by, self.owner_a)
        self._env(self.owner_a)['alter3d.repair.ticket'].browse(ticket.id).action_cancel('customer moved abroad')
        self.assertEqual(ticket.state, 'cancelled')
        self.assertEqual(ticket.billable_total_dzd, 0.0)

        declined = self._ticket()
        t2 = self._quote_ticket(declined)
        assert_refused(self, t2.action_customer_reject)
        sales2 = self._env(self.sales_a)['alter3d.repair.ticket'].browse(declined.id)
        sales2.write({'approval_input': 'too expensive'})
        sales2.action_customer_reject()
        self.assertEqual(declined.state, 'rejected')
        self.assertEqual(declined.billable_total_dzd, 2000.0)

        # Revise before approval returns to diagnosed and unlocks the quote.
        third = self._ticket()
        t3 = self._quote_ticket(third)
        t3.action_revise_quote()
        self.assertEqual(third.state, 'diagnosed')

    def test_09_repair_forged_writes_and_consumable_price(self):
        ticket = self._ticket()
        tech_ticket = self._env(self.tech_a)['alter3d.repair.ticket'].browse(ticket.id)
        for vals in ({'state': 'approved'}, {'customer_approved': True}, {'owner_approved_by': self.owner_a.id},
                     {'repaired_by': self.tech_a.id}, {'qc_by': self.prod_a.id}):
            assert_refused(self, tech_ticket.write, vals)
            assert_refused(self, tech_ticket.with_context(install_mode=True, alter3d_repair_token=True).write, vals)
        assert_refused(self, tech_ticket._write_ticket_guarded, {'state': 'ready'}, _token='forged')
        assert_refused(self, self._env(self.tech_a)['alter3d.repair.ticket'].create, {
            'company_id': self.company_a.id, 'partner_id': self.customer_a.id, 'customer_device': 'x',
            'intake_notes': 'y', 'state': 'approved',
        })
        assert_refused(self, self._env(self.operator_a)['alter3d.repair.ticket'].create, {
            'company_id': self.company_a.id, 'partner_id': self.customer_a.id, 'customer_device': 'x',
            'intake_notes': 'y',
        })
        Line = self._env(self.tech_a)['alter3d.repair.part.line']
        with self.assertRaises(ValidationError):
            Line.create({'ticket_id': ticket.id, 'product_id': self.consumable_a.id, 'qty': 1.0,
                         'part_class': 'internal_consumable', 'unit_price_dzd': 50.0})
        assert_refused(self, tech_ticket.action_send_quote)
        self.assertEqual(ticket.state, 'draft')

    # ------------------------------------------------------------------ RC-3 isolation
    def test_10_company_isolation_and_validator_reflection(self):
        eq = self._equipment('thermoformer', 'P10 Iso Machine')
        eq.action_alter3d_apply_default_pm_rules()
        ticket = self._ticket()
        req = self._request(eq)
        env_b = self._env(self.owner_b)
        for model, rec in (
            ('alter3d.repair.ticket', ticket),
            ('alter3d.equipment.pm.rule', eq.sudo().alter3d_pm_rule_ids[0]),
            ('maintenance.request', req),
            ('maintenance.equipment', eq),
        ):
            self.assertFalse(env_b[model].search([('id', '=', rec.id)]), model)
            assert_refused(self, env_b[model].browse(rec.id).read, ['display_name'])
        assert_refused(self, env_b['alter3d.repair.ticket'].create, {
            'company_id': self.company_a.id, 'partner_id': self.customer_a.id, 'customer_device': 'x',
            'intake_notes': 'y',
        })
        dual_env = api.Environment(self.env.cr, self.owner_dual.id, {'allowed_company_ids': [self.company_b.id]})
        self.assertFalse(dual_env['alter3d.repair.ticket'].search([('id', '=', ticket.id)]))
        assert_state_unchanged(
            self, self.env, ['alter3d.repair.ticket', 'alter3d.maintenance.part.line'],
            lambda: self._env(self.owner_b)['alter3d.repair.ticket'].create({
                'company_id': self.company_b.id, 'partner_id': self.customer_a.id, 'customer_device': 'x',
                'intake_notes': 'y',
            }),
        )

        # RC-3 2-company x 5 grant shapes across alter3d.repair.ticket and alter3d.equipment.pm.rule
        partner_b = self.env['res.partner'].with_company(self.company_b.id).create({
            'name': 'P10 Customer B', 'company_id': self.company_b.id,
        })
        ticket_b = self._env(self.owner_b)['alter3d.repair.ticket'].create({
            'company_id': self.company_b.id, 'partner_id': partner_b.id,
            'customer_device': 'Bambu A1', 'intake_notes': 'Z-axis noise',
        })
        eq_b = self._env(self.owner_b)['maintenance.equipment'].create({
            'name': 'P10 Eq B', 'company_id': self.company_b.id, 'alter3d_machine_class': 'extruder',
        })
        eq_b.action_alter3d_apply_default_pm_rules()
        users_by_grant = {
            'only_a': self.owner_a,
            'only_b': self.owner_b,
            'dual': self.owner_dual,
            'no_grant': self.owner_c,
        }
        assert_two_company_isolation(
            self, 'alter3d.repair.ticket', ticket, ticket_b, users_by_grant,
            self.company_a, self.company_b, read_fields=['id', 'name', 'customer_device'],
        )
        assert_two_company_isolation(
            self, 'alter3d.equipment.pm.rule',
            eq.sudo().alter3d_pm_rule_ids[0], eq_b.sudo().alter3d_pm_rule_ids[0],
            users_by_grant, self.company_a, self.company_b, read_fields=['id', 'name', 'task_type'],
        )

        # RC-1 all write routes refused for Operator on repair ticket & PM rule
        assert_all_write_routes_refused(
            self, self._env(self.operator_a), 'alter3d.repair.ticket',
            create_vals={
                'company_id': self.company_a.id, 'partner_id': self.customer_a.id,
                'customer_device': 'Op', 'intake_notes': 'blocked',
            },
            target_rec=ticket,
            write_vals={'customer_device': 'hijack'},
            import_fields=['partner_id/id', 'customer_device', 'intake_notes'],
            import_rows=[[str(self.customer_a.id), 'Op', 'blocked']],
        )
        assert_all_write_routes_refused(
            self, self._env(self.operator_a), 'alter3d.equipment.pm.rule',
            create_vals={
                'equipment_id': eq.id, 'task_type': 'seal_inspection', 'interval_days': 30,
            },
            target_rec=eq.sudo().alter3d_pm_rule_ids[0],
            write_vals={'interval_hours': 999.0},
        )
        assert_company_validator_reflection(self, self.env)


@tagged('post_install', '-at_install')
class TestPhase10MaintenanceConcurrency(TransactionCase):
    """RC-7 isolated 2-cursor PostgreSQL race proving concurrent spare-part issues cannot oversell 1 unit."""

    def test_01_rc7_two_cursor_concurrent_spare_part_issue(self):
        dbname = self.env.cr.dbname
        pool = odoo.sql_db.db_connect(dbname)
        tag = uuid.uuid4().hex[:8]

        with pool.cursor() as setup_cr:
            s_env = api.Environment(setup_cr, SUPERUSER_ID, {})
            co = s_env['res.company'].create({
                'name': f'RC7 Maint Co {tag}',
                'currency_id': s_env.ref('base.DZD').id,
                'country_id': s_env.ref('base.dz').id,
            })
            s_env.ref('base.user_root').write({'company_ids': [Command.link(co.id)]})
            grp_tech = s_env.ref('alter3d_security.group_alter3d_technician')
            grp_owner = s_env.ref('alter3d_security.group_alter3d_owner')
            grp_wh = s_env.ref('alter3d_security.group_alter3d_warehouse')
            tech = s_env['res.users'].create({
                'name': f'RC7 Tech {tag}', 'login': f'rc7_tech_{tag}',
                'email': f'rc7.tech.{tag}@synthetic.alter3d.local',
                'company_id': co.id, 'company_ids': [Command.set([co.id])],
                'group_ids': [Command.set([grp_tech.id])],
            })
            owner = s_env['res.users'].create({
                'name': f'RC7 Owner {tag}', 'login': f'rc7_owner_{tag}',
                'email': f'rc7.owner.{tag}@synthetic.alter3d.local',
                'company_id': co.id, 'company_ids': [Command.set([co.id])],
                'group_ids': [Command.set([grp_owner.id])],
            })
            wh_u = s_env['res.users'].create({
                'name': f'RC7 WH {tag}', 'login': f'rc7_wh_{tag}',
                'email': f'rc7.wh.{tag}@synthetic.alter3d.local',
                'company_id': co.id, 'company_ids': [Command.set([co.id])],
                'group_ids': [Command.set([grp_wh.id])],
            })
            wh = s_env['stock.warehouse'].search([('company_id', '=', co.id)], limit=1)
            if not wh:
                wh = s_env['stock.warehouse'].create({
                    'name': f'RC7 MWH {tag}', 'code': f'M{tag[:4]}',
                    'company_id': co.id, 'is_alter3d_main_warehouse': True,
                })
            wh.alter3d_ensure_zones()
            part = s_env['product.product'].with_company(co.id).create({
                'name': f'RC7 Nozzle {tag}', 'type': 'consu', 'is_storable': True,
                'company_id': co.id, 'alter3d_catalog_type': 'spare_part', 'standard_price': 1000.0,
            })
            s_req = s_env['alter3d.stock.request'].with_user(wh_u).with_company(co.id).create({
                'company_id': co.id, 'warehouse_id': wh.id, 'location_id': wh.lot_stock_id.id,
                'request_type': 'adjustment', 'reason': 'RC7 seed 1 unit',
                'line_ids': [Command.create({'product_id': part.id, 'counted_qty': 1.0})],
            })
            s_req.with_user(wh_u).action_submit()
            s_req.with_user(owner).action_approve_and_post()
            team = s_env['alter3d.maint.stock.mixin']._alter3d_default_team(co)
            eq = s_env['maintenance.equipment'].create({
                'name': f'RC7 Printer {tag}', 'company_id': co.id, 'alter3d_machine_class': 'printer_3d',
            })
            r1 = s_env['maintenance.request'].create({
                'name': f'RC7 Req1 {tag}', 'equipment_id': eq.id, 'company_id': co.id, 'maintenance_team_id': team.id,
            })
            r2 = s_env['maintenance.request'].create({
                'name': f'RC7 Req2 {tag}', 'equipment_id': eq.id, 'company_id': co.id, 'maintenance_team_id': team.id,
            })
            s_env['alter3d.maintenance.part.line'].with_user(tech).create({'request_id': r1.id, 'product_id': part.id, 'qty': 1.0})
            s_env['alter3d.maintenance.part.line'].with_user(tech).create({'request_id': r2.id, 'product_id': part.id, 'qty': 1.0})
            co_id, tech_id, r1_id, r2_id, part_id, loc_id, eq_id, wh_id = (
                co.id, tech.id, r1.id, r2.id, part.id, wh.lot_stock_id.id, eq.id, wh.id,
            )
            setup_cr.commit()

        try:
            def _issue_r1(cr, barrier):
                c_env = api.Environment(cr, tech_id, {'allowed_company_ids': [co_id]})
                if barrier is not None:
                    barrier.wait()
                c_env['maintenance.request'].browse(r1_id).action_alter3d_issue_parts()
                return r1_id

            def _issue_r2(cr, barrier):
                c_env = api.Environment(cr, tech_id, {'allowed_company_ids': [co_id]})
                if barrier is not None:
                    barrier.wait()
                c_env['maintenance.request'].browse(r2_id).action_alter3d_issue_parts()
                return r2_id

            results, errors = run_two_cursor_race(
                dbname, _issue_r1, _issue_r2, retry_serialization=True, registry=self.env.registry,
            )
            winners = [r for r in results if r is not None]
            losers = [e for e in errors if e is not None]
            self.assertEqual(len(winners), 1, f'Expected 1 winner, got {results} / {errors}')
            self.assertEqual(len(losers), 1, f'Expected 1 ValidationError, got {results} / {errors}')
            self.assertIsInstance(losers[0], ValidationError)

            with pool.cursor() as check_cr:
                v_env = api.Environment(check_cr, SUPERUSER_ID, {})
                avail = v_env['stock.quant']._get_available_quantity(
                    v_env['product.product'].browse(part_id), v_env['stock.location'].browse(loc_id),
                )
                self.assertEqual(avail, 0.0)
                issued = v_env['alter3d.maintenance.part.line'].search_count([
                    ('request_id', 'in', [r1_id, r2_id]), ('state', '=', 'issued'),
                ])
                self.assertEqual(issued, 1)
        finally:
            with pool.cursor() as clean_cr:
                c_env = api.Environment(clean_cr, SUPERUSER_ID, {})
                clean_cr.execute('DELETE FROM alter3d_maintenance_part_line WHERE request_id IN %s', ((r1_id, r2_id),))
                clean_cr.execute('DELETE FROM maintenance_request WHERE id IN %s', ((r1_id, r2_id),))
                clean_cr.execute('DELETE FROM maintenance_equipment WHERE id = %s', (eq_id,))
                c_env['product.product'].browse(part_id).product_tmpl_id.write({'active': False})
                c_env['res.users'].browse(tech_id).write({'active': False})
                clean_cr.commit()
