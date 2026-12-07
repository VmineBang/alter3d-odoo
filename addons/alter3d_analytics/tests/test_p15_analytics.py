from datetime import timedelta
import json

from odoo import Command, api, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.service.model import call_kw
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.alter3d_security.tests.common_rc import (
    assert_company_validator_reflection,
    assert_refused,
    assert_two_company_isolation,
)


@tagged('post_install', '-at_install')
class TestPhase15Analytics(TransactionCase):
    """Phase 15 (P15-01..06, Operational vs Financial BI, Strict Role Privacy & PRO-08 Fake-COD Scorer)."""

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
        cls.group_finance = cls.env.ref('alter3d_security.group_alter3d_finance')
        cls.group_manager = cls.env.ref('alter3d_security.group_alter3d_manager')
        cls.group_sales = cls.env.ref('alter3d_security.group_alter3d_sales')
        cls.group_operator = cls.env.ref('alter3d_security.group_alter3d_printer_operator')
        cls.group_warehouse = cls.env.ref('alter3d_security.group_alter3d_warehouse')
        cls.group_shipping = cls.env.ref('alter3d_security.group_alter3d_shipping')
        cls.group_technician = cls.env.ref('alter3d_security.group_alter3d_technician')

        Users = cls.env['res.users']
        cls.owner_a = Users.create({
            'name': 'P15 Owner A',
            'login': 'p15_owner_a',
            'email': 'p15.owner.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_b = Users.create({
            'name': 'P15 Owner B',
            'login': 'p15_owner_b',
            'email': 'p15.owner.b@synthetic.alter3d.local',
            'company_id': cls.company_b.id,
            'company_ids': [Command.set([cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_dual = Users.create({
            'name': 'P15 Owner Dual',
            'login': 'p15_owner_dual',
            'email': 'p15.owner.dual@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id, cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.finance_a = Users.create({
            'name': 'P15 Finance A',
            'login': 'p15_finance_a',
            'email': 'p15.fin.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_finance.id])],
        })
        cls.manager_a = Users.create({
            'name': 'P15 Manager A',
            'login': 'p15_manager_a',
            'email': 'p15.mgr.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_manager.id])],
        })
        cls.sales_a = Users.create({
            'name': 'P15 Sales A',
            'login': 'p15_sales_a',
            'email': 'p15.sales.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_sales.id])],
        })
        cls.operator_a = Users.create({
            'name': 'P15 Operator A',
            'login': 'p15_operator_a',
            'email': 'p15.op.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_operator.id])],
        })
        cls.warehouse_a = Users.create({
            'name': 'P15 Warehouse A',
            'login': 'p15_warehouse_a',
            'email': 'p15.wh.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_warehouse.id])],
        })
        cls.shipping_a = Users.create({
            'name': 'P15 Shipping A',
            'login': 'p15_shipping_a',
            'email': 'p15.ship.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_shipping.id])],
        })
        cls.technician_a = Users.create({
            'name': 'P15 Technician A',
            'login': 'p15_technician_a',
            'email': 'p15.tech.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_technician.id])],
        })

        cls.settings.with_user(cls.admin_user).write({
            'primary_security_admin_user_id': cls.owner_a.id,
        })

        cls.customer_a1 = cls.env['res.partner'].with_company(cls.company_a.id).create({
            'name': 'P15 Client Instagram',
            'company_id': cls.company_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'alter3d_first_source': 'instagram',
            'phone': '0552000101',
            'street': '1 Rue Hydra, Alger',
        })
        cls.customer_a2 = cls.env['res.partner'].with_company(cls.company_a.id).create({
            'name': 'P15 Client Unknown Source',
            'company_id': cls.company_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0552000102',
            'street': '2 Rue Oran, Oran',
        })
        cls.customer_b1 = cls.env['res.partner'].with_company(cls.company_b.id).create({
            'name': 'P15 Candle Client B',
            'company_id': cls.company_b.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0662000201',
            'street': '5 Rue Didouche, Alger',
        })

        cls.wh_a = cls.env['stock.warehouse'].search([('company_id', '=', cls.company_a.id)], limit=1)
        if not cls.wh_a:
            cls.wh_a = cls.env['stock.warehouse'].create({
                'name': 'P15 Main WH A',
                'code': 'P15A',
                'company_id': cls.company_a.id,
                'is_alter3d_main_warehouse': True,
            })
        cls.wh_a.alter3d_ensure_zones()

    def _as_user(self, user, *companies):
        cos = companies or (user.company_id,)
        return api.Environment(self.env.cr, user.id, {'allowed_company_ids': [c.id for c in cos]})

    def test_01_operational_dashboard_reconciled_with_zero_money(self):
        """P15-01, P15-02 & P15-04: Workshop operational dashboard reconciles directly against real tables."""
        owner_env = self._as_user(self.owner_a, self.company_a)
        mgr_env = self._as_user(self.manager_a, self.company_a)

        # 1. Real owned printer
        printer = owner_env['alter3d.printer'].with_company(self.company_a.id).create({
            'name': 'P15 Bambu P1S',
            'company_id': self.company_a.id,
            'ownership_type': 'owned_fleet',
            'printer_model': 'bambu_p1s_ams',
        })
        self.assertTrue(printer)

        # 2. Real Print Job + 2 attempts (1 succeeded 2.5h, 1 failed 0.5h -> 50% failure)
        job = owner_env['alter3d.print.job'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'job_type': 'internal',
            'order_ref_code': 'P15-INT-01',
            'required_material': 'PLA',
            'part_ids': [Command.create({
                'name': 'Bracket',
                'estimated_grams': 50.0,
                'estimated_hours': 2.0,
                'material_type': 'PLA',
            })],
        })
        Attempt = self.env['alter3d.print.attempt'].sudo()
        att1 = Attempt.create({
            'company_id': self.company_a.id,
            'job_id': job.id,
            'attempt_no': 1,
            'state': 'succeeded',
            'actual_hours': 2.5,
            'actual_grams': 120.0,
            'finished_at': fields.Datetime.now(),
        })
        att2 = Attempt.create({
            'company_id': self.company_a.id,
            'job_id': job.id,
            'attempt_no': 2,
            'state': 'failed',
            'actual_hours': 0.5,
            'actual_grams': 30.0,
            'waste_grams': 30.0,
            'failure_tag': 'adhesion',
            'finished_at': fields.Datetime.now(),
        })

        # 3. Real Filament Spool + Consumption events (120g normal + 30g waste = 150g)
        uom_gram = self.env.ref('uom.product_uom_gram')
        fil_prod = owner_env['product.product'].with_company(self.company_a.id).create({
            'name': 'P15 PLA Black',
            'type': 'consu',
            'is_storable': True,
            'tracking': 'lot',
            'uom_id': uom_gram.id,
            'company_id': self.company_a.id,
            'alter3d_catalog_type': 'filament',
            'alter3d_material_type': 'pla',
            'standard_price': 3.5,
        })
        lot = self.env['stock.lot'].sudo().create({'product_id': fil_prod.id, 'company_id': self.company_a.id})
        spool = self.env['alter3d.filament.spool'].with_company(self.company_a.id).sudo().create({
            'company_id': self.company_a.id,
            'warehouse_id': self.wh_a.id,
            'product_id': fil_prod.id,
            'lot_id': lot.id,
            'material_type': 'PLA',
            'state': 'active',
            'initial_net_grams': 1000.0,
            'remaining_grams': 850.0,
            'consumed_grams': 150.0,
        })
        Cons = self.env['alter3d.filament.consumption'].sudo()
        Cons.create({
            'company_id': self.company_a.id,
            'spool_id': spool.id,
            'lot_id': lot.id,
            'job_id': job.id,
            'attempt_id': att1.id,
            'consumed_grams': 120.0,
            'remaining_after_grams': 880.0,
            'is_waste': False,
        })
        Cons.create({
            'company_id': self.company_a.id,
            'spool_id': spool.id,
            'lot_id': lot.id,
            'job_id': job.id,
            'attempt_id': att2.id,
            'consumed_grams': 30.0,
            'remaining_after_grams': 850.0,
            'is_waste': True,
            'failure_tag': 'adhesion',
        })

        # 4. Mold Tooling at 80% shot life (warn_80) + Open Repair + Overdue Client Piece
        tooling = owner_env['alter3d.mold.tooling'].with_company(self.company_a.id).create({
            'name': 'P15 Mold Tooling',
            'company_id': self.company_a.id,
            'mold_family': 'platinum_silicone',
            'max_cycles': 10,
            'shot_life_warn_pct': 80.0,
        })
        tooling.sudo()._record_pour_cycles(8, source_ref='P15-TEST')
        self.assertEqual(tooling.shot_life_alert, 'warn_80')

        owner_env['alter3d.repair.ticket'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'partner_id': self.customer_a1.id,
            'customer_device': 'Bambu A1 Mini',
            'intake_notes': 'Extruder jam',
        })
        piece = owner_env['alter3d.client.piece'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'partner_id': self.customer_a1.id,
            'piece_name': 'Overdue Client Valve',
            'intake_purpose': 'scan_3d',
            'intake_condition_notes': 'Clean',
            'expected_return_date': fields.Date.today() - timedelta(days=2),
        })
        piece.action_mark_received()

        snap = mgr_env['alter3d.kpi.snapshot'].action_generate_snapshot(
            dashboard_scope='operational',
            company_id=self.company_a.id,
        )
        self.assertEqual(snap.dashboard_scope, 'operational')
        self.assertGreaterEqual(snap.total_fleet_printers, 1)
        self.assertGreaterEqual(snap.attempts_total_count, 2)
        self.assertGreaterEqual(snap.attempts_failed_count, 1)
        self.assertGreater(snap.actual_print_hours, 0.0)
        self.assertGreaterEqual(snap.filament_consumed_grams, 150.0)
        self.assertGreaterEqual(snap.filament_waste_grams, 30.0)
        self.assertGreaterEqual(snap.mold_tooling_warn_count, 1)
        self.assertGreaterEqual(snap.open_repair_tickets_count, 1)
        self.assertGreaterEqual(snap.open_client_pieces_count, 1)
        self.assertGreaterEqual(snap.overdue_client_pieces_count, 1)

        # Operator reads operational fields with ZERO financial fields
        op_env = self._as_user(self.operator_a, self.company_a)
        op_row = op_env['alter3d.kpi.snapshot'].browse(snap.id).read([
            'name', 'printer_utilization_pct', 'attempt_failure_rate_pct',
            'filament_consumed_grams', 'mold_tooling_warn_count', 'open_client_pieces_count',
        ])[0]
        self.assertEqual(op_row['name'], snap.name)

    def test_02_financial_and_consolidated_bi_reconciled(self):
        """P15-03, P15-05 & P15-06: Custody cash/bank, sales/expenses, PRO-05, channels vs first source, consolidated."""
        fin_env = self._as_user(self.finance_a, self.company_a)
        owner_a_env = self._as_user(self.owner_a, self.company_a)
        owner_dual_env = self._as_user(self.owner_dual, self.company_a, self.company_b)

        # Service product with cost=3000, price=10000
        svc = owner_a_env['product.product'].with_company(self.company_a.id).create({
            'name': 'P15 CAD & Print Package',
            'type': 'service',
            'company_id': self.company_a.id,
            'list_price': 10000.0,
            'standard_price': 3000.0,
            'taxes_id': [Command.clear()],
        })

        # Confirmed Order via WhatsApp (customer first source = instagram; second customer has unknown first source)
        so1 = owner_a_env['sale.order'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'partner_id': self.customer_a1.id,
            'alter3d_order_channel': 'whatsapp',
            'alter3d_shipping_fee_dzd': 600.0,
            'order_line': [Command.create({
                'product_id': svc.id,
                'product_uom_qty': 1.0,
                'price_unit': 10000.0,
                'tax_ids': [Command.clear()],
            })],
        })
        so1.action_confirm()

        so2 = owner_a_env['sale.order'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'partner_id': self.customer_a2.id,
            'alter3d_order_channel': 'counter',
            'order_line': [Command.create({
                'product_id': svc.id,
                'product_uom_qty': 1.0,
                'price_unit': 6000.0,
                'tax_ids': [Command.clear()],
            })],
        })
        so2.action_confirm()

        # Verified Deposit Payment (4000 DA)
        pay = owner_a_env['alter3d.sale.payment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'order_id': so1.id,
            'amount': 4000.0,
            'kind': 'deposit',
            'method': 'ccp',
            'reference': 'CCP-P15-01',
        })
        pay.action_owner_verify()

        # Posted Customer Invoice (10,000 DA unpaid receivable)
        inv = self.env['account.move'].sudo().with_company(self.company_a.id).create({
            'move_type': 'out_invoice',
            'partner_id': self.customer_a1.id,
            'invoice_date': fields.Date.today(),
            'invoice_line_ids': [Command.create({
                'name': 'P15 Print Order',
                'quantity': 1.0,
                'price_unit': 10000.0,
                'tax_ids': [Command.clear()],
            })],
        })
        inv.action_post()

        # Posted Petty Cash Expense (1,500 DA) -> credits petty cash liquidity & debits expense
        exp_acc = self.env['account.account'].sudo().search([
            ('company_ids', 'in', [self.company_a.id]),
            ('account_type', 'in', ('expense', 'expense_direct_cost')),
        ], limit=1)
        pce = fin_env['alter3d.petty.cash.expense'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'expense_account_id': exp_acc.id,
            'description': 'Shop glue and IPA',
            'amount': 1500.0,
        })
        pce.action_post()

        # Company B posted invoice (4,000 DA) for consolidation test
        inv_b = self.env['account.move'].sudo().with_company(self.company_b.id).create({
            'move_type': 'out_invoice',
            'partner_id': self.customer_b1.id,
            'invoice_date': fields.Date.today(),
            'invoice_line_ids': [Command.create({
                'name': 'Candle Batch Order',
                'quantity': 1.0,
                'price_unit': 4000.0,
                'tax_ids': [Command.clear()],
            })],
        })
        inv_b.action_post()

        # Generate Financial Snapshot for Company A
        fin_snap = fin_env['alter3d.kpi.snapshot'].action_generate_snapshot(
            dashboard_scope='financial',
            company_id=self.company_a.id,
        )
        self.assertGreaterEqual(fin_snap.invoiced_sales_untaxed_dzd, 10000.0)
        self.assertGreaterEqual(fin_snap.posted_expenses_dzd, 1500.0)
        self.assertGreaterEqual(fin_snap.receivables_unpaid_dzd, 10000.0)
        self.assertGreaterEqual(fin_snap.verified_payments_collected_dzd, 4000.0)
        self.assertAlmostEqual(fin_snap.custody_petty_cash_dzd, -1500.0, places=2)
        self.assertAlmostEqual(fin_snap.orders_confirmed_value_dzd, 16000.0, places=2)
        self.assertAlmostEqual(fin_snap.average_order_value_dzd, 8000.0, places=2)
        self.assertAlmostEqual(fin_snap.pro05_margin_offbooks_dzd, 10000.0, places=2)
        self.assertLess(fin_snap.pro05_margin_official_tva_dzd, fin_snap.pro05_margin_offbooks_dzd)

        # Verify Channel vs Separate Customer First Source (unknown never guessed!)
        lines = fin_snap.breakdown_line_ids
        ch_wa = lines.filtered(lambda l: l.dimension_type == 'order_channel' and l.dimension_key == 'whatsapp')
        self.assertEqual(len(ch_wa), 1)
        self.assertAlmostEqual(ch_wa.revenue_dzd, 10000.0, places=2)

        src_unk = lines.filtered(lambda l: l.dimension_type == 'first_source' and l.dimension_key == 'unknown')
        self.assertEqual(len(src_unk), 1)
        self.assertAlmostEqual(src_unk.revenue_dzd, 6000.0, places=2)

        cust_line = lines.filtered(lambda l: l.dimension_type == 'customer_profitability' and l.partner_id == self.customer_a1)
        self.assertEqual(len(cust_line), 1)
        self.assertAlmostEqual(cust_line.shipping_fees_dzd, 600.0, places=2)

        # Consolidated view as dual owner shows independent company subtotals (A and B)
        cons_snap = owner_dual_env['alter3d.kpi.snapshot'].action_generate_snapshot(
            dashboard_scope='consolidated',
            company_id=self.company_a.id,
        )
        self.assertIn('Total brut — non éliminé', cons_snap.consolidation_label)
        self.assertEqual(set(cons_snap.consolidated_company_ids.ids), {self.company_a.id, self.company_b.id})
        sub_cos = cons_snap.breakdown_line_ids.filtered(lambda l: l.dimension_type == 'company_subtotal')
        self.assertEqual(set(sub_cos.mapped('target_company_id').ids), {self.company_a.id, self.company_b.id})

        # Single-company Owner A cannot pull Company B into consolidated snapshot
        cons_a_only = owner_a_env['alter3d.kpi.snapshot'].action_generate_snapshot(
            dashboard_scope='consolidated',
            company_id=self.company_a.id,
        )
        self.assertEqual(cons_a_only.consolidated_company_ids.ids, [self.company_a.id])

    def test_03_strict_role_refusals_across_orm_rpc_and_private_helpers(self):
        """P15-03: Sales, Operator, Warehouse, Shipping, Technician, Manager strictly blocked from Financial BI."""
        fin_env = self._as_user(self.finance_a, self.company_a)
        op_snap = fin_env['alter3d.kpi.snapshot'].action_generate_snapshot(
            dashboard_scope='operational', company_id=self.company_a.id
        )
        fin_snap = fin_env['alter3d.kpi.snapshot'].action_generate_snapshot(
            dashboard_scope='financial', company_id=self.company_a.id
        )
        obj = fin_env['alter3d.company.objective'].with_company(self.company_a.id).create({
            'name': '2026 Restricted Objective',
            'company_id': self.company_a.id,
            'target_revenue_dzd': 500000.0,
            'target_profit_dzd': 150000.0,
        })

        restricted_users = (
            self.sales_a,
            self.operator_a,
            self.warehouse_a,
            self.shipping_a,
            self.technician_a,
            self.manager_a,
        )
        for user in restricted_users:
            u_env = self._as_user(user, self.company_a)
            Snap = u_env['alter3d.kpi.snapshot']
            Obj = u_env['alter3d.company.objective']

            # 1. fields_get omits all financial BI fields (even with forged install_mode=True context!)
            fg_snap = call_kw(Snap, 'fields_get', [[]], {'context': {'install_mode': True}})
            for fin_f in ('custody_total_liquid_dzd', 'invoiced_sales_untaxed_dzd', 'accounting_profit_dzd', 'pro05_margin_offbooks_dzd', 'receivables_unpaid_dzd'):
                self.assertNotIn(fin_f, fg_snap)
            fg_obj = call_kw(Obj, 'fields_get', [[]], {'context': {'install_mode': True}})
            self.assertNotIn('target_revenue_dzd', fg_obj)
            self.assertNotIn('actual_profit_dzd', fg_obj)

            # 2. read() on financial snapshot OR financial fields on operational snapshot raises AccessError
            with self.assertRaises(AccessError):
                call_kw(Snap, 'read', [[fin_snap.id], ['name']], {'context': {'install_mode': True}})
            with self.assertRaises(AccessError):
                call_kw(Snap, 'read', [[op_snap.id], ['custody_total_liquid_dzd']], {'context': {'install_mode': True}})
            with self.assertRaises(AccessError):
                call_kw(Obj, 'read', [[obj.id], ['target_revenue_dzd']], {'context': {'install_mode': True}})

            # 3. _search & formatted_read_group on financial fields or scope raises AccessError
            with self.assertRaises(AccessError):
                call_kw(Snap, 'search', [[('accounting_profit_dzd', '>=', 0.0)]], {})
            with self.assertRaises(AccessError):
                call_kw(Snap, 'search', [[('dashboard_scope', '=', 'financial')]], {})
            with self.assertRaises(AccessError):
                call_kw(Snap, 'formatted_read_group', [[]], {'groupby': ['company_id'], 'aggregates': ['invoiced_sales_untaxed_dzd:sum']})
            with self.assertRaises(AccessError):
                call_kw(Obj, 'formatted_read_group', [[]], {'groupby': ['company_id'], 'aggregates': ['target_revenue_dzd:sum']})
            with self.assertRaises(AccessError):
                call_kw(Snap, 'formatted_read_grouping_sets', [[]], {'grouping_sets': [('company_id',)], 'aggregates': ['invoiced_sales_untaxed_dzd:sum']})
            with self.assertRaises(AccessError):
                Snap.browse(op_snap.id)._read_format(['name', 'custody_total_liquid_dzd'])
            with self.assertRaises(AccessError):
                Snap.browse(op_snap.id).export_data(['name', 'custody_total_liquid_dzd'])

            # 4. Breakdown lines, generating/creating financial snapshots & private compute helper all refuse
            with self.assertRaises(AccessError):
                u_env['alter3d.kpi.breakdown.line'].search([])
            with self.assertRaises(AccessError):
                call_kw(Snap, 'action_generate_snapshot', [], {'dashboard_scope': 'financial', 'company_id': self.company_a.id})
            with self.assertRaises(AccessError):
                call_kw(Snap, '_compute_financial_bi_payload', [[self.company_a.id], fields.Date.today(), fields.Date.today(), fields.Date.today()], {})

    def test_04_company_objectives_lifecycle(self):
        """P15-06: Company objectives activate, compute real attainment, and lock on close."""
        owner_env = self._as_user(self.owner_a, self.company_a)
        sales_env = self._as_user(self.sales_a, self.company_a)

        with self.assertRaises(AccessError):
            sales_env['alter3d.company.objective'].with_company(self.company_a.id).create({
                'name': 'Sales Unauthorized Obj',
                'company_id': self.company_a.id,
            })

        obj = owner_env['alter3d.company.objective'].with_company(self.company_a.id).create({
            'name': '2026 Print & Revenue Objective',
            'company_id': self.company_a.id,
            'target_print_hours': 100.0,
            'target_completed_jobs': 10,
            'target_revenue_dzd': 100000.0,
            'target_profit_dzd': 50000.0,
        })
        with self.assertRaises(AccessError):
            call_kw(owner_env['alter3d.company.objective'], 'write', [[obj.id], {'state': 'closed'}], {})

        obj.action_activate()
        self.assertEqual(obj.state, 'active')
        obj.action_close()
        self.assertEqual(obj.state, 'closed')
        with self.assertRaises(AccessError):
            obj.write({'name': 'Tampered After Close'})

    def test_05_pro08_fake_cod_retour_risk_scorer_and_shipment_gate(self):
        """PRO-08: Customer + Wilaya/Commune COD retour scoring, cross-company zone isolation, and deposit/Owner release."""
        owner_a_env = self._as_user(self.owner_a, self.company_a)
        owner_b_env = self._as_user(self.owner_b, self.company_b)
        sales_a_env = self._as_user(self.sales_a, self.company_a)
        ship_a_env = self._as_user(self.shipping_a, self.company_a)

        yal_a = owner_a_env['alter3d.courier.account'].with_company(self.company_a.id).create({
            'name': 'P15 Yalidine A',
            'company_id': self.company_a.id,
            'courier_code': 'yalidine',
            'is_default': True,
        })
        yal_b = owner_b_env['alter3d.courier.account'].with_company(self.company_b.id).create({
            'name': 'P15 Yalidine B',
            'company_id': self.company_b.id,
            'courier_code': 'yalidine',
            'is_default': True,
        })
        w31 = self.env.ref('alter3d_shipping.dz_wilaya_31')
        c_oran = self.env.ref('alter3d_shipping.dz_commune_31_oran')
        w16 = self.env.ref('alter3d_shipping.dz_wilaya_16')

        # Company B has 3 returned shipments in Wilaya 31 -> must NOT affect Company A zone ratio (RC-3)
        for i in range(3):
            cust_b = self.env['res.partner'].with_company(self.company_b.id).create({
                'name': f'P15 Candle Client B {i}',
                'company_id': self.company_b.id,
                'alter3d_partner_role': 'customer',
                'customer_rank': 1,
                'phone': f'066200021{i}',
                'street': f'{10 + i} Rue Didouche, Alger',
            })
            sb = owner_b_env['alter3d.shipment'].with_company(self.company_b.id).create({
                'company_id': self.company_b.id,
                'courier_account_id': yal_b.id,
                'partner_id': cust_b.id,
                'recipient_name': f'B Retour {i}',
                'recipient_phone': f'066200021{i}',
                'delivery_type': 'home',
                'wilaya_id': w31.id,
                'street_address': 'Oran B',
                'order_product_amount_dzd': 2000.0,
                'is_cod': True,
            })
            sb.action_book_shipment()
            sb.action_set_simulated_tracking_stage('returned')
            sb.action_sync_tracking()

        # Customer A1 starts Clean -> low
        self.customer_a1.invalidate_recordset(['alter3d_cod_retour_count', 'alter3d_cod_risk_level'])
        self.assertEqual(self.customer_a1.alter3d_cod_retour_count, 0)
        self.assertEqual(self.customer_a1.alter3d_cod_risk_level, 'low')

        # 1st COD retour on Customer A1 -> medium
        s1 = ship_a_env['alter3d.shipment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'courier_account_id': yal_a.id,
            'partner_id': self.customer_a1.id,
            'recipient_name': 'Client Alpha',
            'recipient_phone': '0552000101',
            'delivery_type': 'stop_desk',
            'wilaya_id': w31.id,
            'commune_id': c_oran.id,
            'order_product_amount_dzd': 3000.0,
            'is_cod': True,
        })
        s1.action_book_shipment()
        s1.action_set_simulated_tracking_stage('returned')
        s1.action_sync_tracking()
        self.customer_a1.invalidate_recordset(['alter3d_cod_retour_count', 'alter3d_cod_risk_level'])
        self.assertEqual(self.customer_a1.alter3d_cod_retour_count, 1)
        self.assertEqual(self.customer_a1.alter3d_cod_risk_level, 'medium')

        # 2nd COD retour on Customer A1 -> high_deposit_required
        s2 = ship_a_env['alter3d.shipment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'courier_account_id': yal_a.id,
            'partner_id': self.customer_a1.id,
            'recipient_name': 'Client Alpha',
            'recipient_phone': '0552000101',
            'delivery_type': 'home',
            'wilaya_id': w16.id,
            'street_address': 'Alger',
            'order_product_amount_dzd': 3500.0,
            'is_cod': True,
        })
        s2.action_book_shipment()
        s2.action_set_simulated_tracking_stage('returned')
        s2.action_sync_tracking()
        self.customer_a1.invalidate_recordset(['alter3d_cod_retour_count', 'alter3d_cod_risk_level'])
        self.assertEqual(self.customer_a1.alter3d_cod_retour_count, 2)
        self.assertEqual(self.customer_a1.alter3d_cod_risk_level, 'high_deposit_required')

        # Order for Customer A1 is flagged high_deposit_required; COD booking without deposit or Owner release refuses!
        svc = owner_a_env['product.product'].with_company(self.company_a.id).create({
            'name': 'P15 Flagged Print',
            'type': 'service',
            'company_id': self.company_a.id,
            'list_price': 4500.0,
            'taxes_id': [Command.clear()],
        })
        risky_order = sales_a_env['sale.order'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'partner_id': self.customer_a1.id,
            'alter3d_wilaya_id': w31.id,
            'alter3d_commune_id': c_oran.id,
            'order_line': [Command.create({
                'product_id': svc.id,
                'product_uom_qty': 1.0,
                'price_unit': 4500.0,
                'tax_ids': [Command.clear()],
            })],
        })
        risky_order.action_confirm()
        self.assertEqual(risky_order.alter3d_cod_retour_count, 2)
        self.assertEqual(risky_order.alter3d_cod_risk_level, 'high_deposit_required')

        blocked_shp = ship_a_env['alter3d.shipment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'courier_account_id': yal_a.id,
            'sale_order_id': risky_order.id,
            'partner_id': self.customer_a1.id,
            'recipient_name': 'Client Alpha',
            'recipient_phone': '0552000101',
            'delivery_type': 'home',
            'wilaya_id': w31.id,
            'street_address': 'Oran',
            'order_product_amount_dzd': 4500.0,
            'is_cod': True,
        })
        with self.assertRaises(ValidationError):
            blocked_shp.action_book_shipment()

        # Sales cannot release COD risk hold or forge override fields
        with self.assertRaises(AccessError):
            sales_a_env['sale.order'].browse(risky_order.id).action_release_cod_risk_hold('Sales spoof')
        with self.assertRaises(AccessError):
            call_kw(sales_a_env['sale.order'], 'write', [[risky_order.id], {'alter3d_cod_risk_override_by': self.sales_a.id}], {})

        # Owner phone-verified release unblocks shipment booking cleanly
        owner_a_env['sale.order'].browse(risky_order.id).action_release_cod_risk_hold('Phone confirmed with client')
        blocked_shp.action_book_shipment()
        self.assertEqual(blocked_shp.state, 'booked')

        # F1: Cross-company & RPC score_cod_risk access must be strictly blocked across call_kw and ORM
        op_a_env = self._as_user(self.operator_a, self.company_a)
        tech_a_env = self._as_user(self.technician_a, self.company_a)
        sales_b_env = owner_b_env  # Company B only user
        for caller_env in (sales_a_env, ship_a_env, op_a_env, tech_a_env, owner_a_env):
            with self.assertRaises(AccessError):
                call_kw(
                    caller_env['alter3d.cod.risk.scorer'],
                    'score_cod_risk',
                    [self.company_b.id, self.customer_b1.id],
                    {},
                )
            with self.assertRaises(AccessError):
                call_kw(
                    caller_env['alter3d.cod.risk.scorer'],
                    'score_cod_risk',
                    [self.company_a.id, self.customer_a1.id],
                    {},
                )
        for unauth_env, target_co, target_cust in (
            (sales_a_env, self.company_b, self.customer_b1),
            (ship_a_env, self.company_b, self.customer_b1),
            (op_a_env, self.company_b, self.customer_b1),
            (op_a_env, self.company_a, self.customer_a1),
            (tech_a_env, self.company_a, self.customer_a1),
            (sales_a_env, self.company_a, self.customer_b1),
            (sales_b_env, self.company_a, self.customer_a1),
        ):
            with self.assertRaises(AccessError):
                unauth_env['alter3d.cod.risk.scorer'].score_cod_risk(target_co.id, target_cust.id)

    def test_06_two_company_isolation_and_rc9_reflection(self):
        """RC-3 & RC-9: Company isolation and validator reflection on Phase 15 models."""
        owner_a_env = self._as_user(self.owner_a, self.company_a)
        owner_b_env = self._as_user(self.owner_b, self.company_b)

        s_a = owner_a_env['alter3d.kpi.snapshot'].action_generate_snapshot('operational', company_id=self.company_a.id)
        s_b = owner_b_env['alter3d.kpi.snapshot'].action_generate_snapshot('operational', company_id=self.company_b.id)
        assert_two_company_isolation(
            self,
            'alter3d.kpi.snapshot',
            s_a,
            s_b,
            {'only_a': self.owner_a, 'only_b': self.owner_b, 'dual': self.owner_dual},
            self.company_a,
            self.company_b,
        )

        o_a = owner_a_env['alter3d.company.objective'].with_company(self.company_a.id).create({
            'name': 'Obj A', 'company_id': self.company_a.id,
        })
        o_b = owner_b_env['alter3d.company.objective'].with_company(self.company_b.id).create({
            'name': 'Obj B', 'company_id': self.company_b.id,
        })
        assert_two_company_isolation(
            self,
            'alter3d.company.objective',
            o_a,
            o_b,
            {'only_a': self.owner_a, 'only_b': self.owner_b, 'dual': self.owner_dual},
            self.company_a,
            self.company_b,
        )

        assert_company_validator_reflection(
            self,
            self.env,
            model_prefixes=('alter3d.kpi', 'alter3d.company.objective'),
        )

    def test_07_wave6_3_caisses_fayda_safya_zero_drift_smoothing_and_privacy(self):
        """Wave 6: La Règle des 3 Caisses (Fayda Safya) 0.00 DA reconciliation, 12-month Kra smoothing & strict role refusal."""
        owner_env = self._as_user(self.owner_a, self.company_a)
        fin_env = self._as_user(self.finance_a, self.company_a)
        today = fields.Date.today()
        month_start = today.replace(day=1)

        # 1. Configure deterministic 3-Caisse policy on company_a
        self.company_a.with_user(self.owner_a).write({
            'alter3d_bambu_avg_kw': 0.11,
            'alter3d_sonelgaz_kwh_ttc_dzd': 6.52,
            'alter3d_wear_reserve_per_hr_dzd': 35.0,
            'alter3d_scrap_reserve_pct': 8.0,
            'alter3d_caisse2_reinvest_pct': 35.0,
        })
        self.assertAlmostEqual(self.company_a.alter3d_caisse3_dividends_pct, 65.0, places=2)

        # 2. Real print job (10h actual) + 500g filament consumed at 4,000 DA / 1000g spool (= 2,000.00 DA)
        job = owner_env['alter3d.print.job'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'job_type': 'internal',
            'order_ref_code': 'P15-W6-3CAISSES',
            'required_material': 'PLA',
            'part_ids': [Command.create({
                'name': 'Industrial Gear',
                'estimated_grams': 500.0,
                'estimated_hours': 10.0,
                'material_type': 'PLA',
            })],
        })
        att = self.env['alter3d.print.attempt'].sudo().create({
            'company_id': self.company_a.id,
            'job_id': job.id,
            'attempt_no': 1,
            'state': 'succeeded',
            'actual_hours': 10.0,
            'actual_grams': 500.0,
            'finished_at': fields.Datetime.now(),
        })
        fil_prod = owner_env['product.product'].with_company(self.company_a.id).create({
            'name': 'P15 W6 PLA+ Carbon 1kg',
            'type': 'consu',
            'is_storable': True,
            'tracking': 'lot',
            'company_id': self.company_a.id,
            'alter3d_catalog_type': 'filament',
            'alter3d_material_type': 'pla',
            'standard_price': 4000.0,
        })
        lot = self.env['stock.lot'].sudo().create({'product_id': fil_prod.id, 'company_id': self.company_a.id})
        spool = self.env['alter3d.filament.spool'].with_company(self.company_a.id).sudo().create({
            'company_id': self.company_a.id,
            'warehouse_id': self.wh_a.id,
            'product_id': fil_prod.id,
            'lot_id': lot.id,
            'material_type': 'PLA',
            'state': 'active',
            'initial_net_grams': 1000.0,
            'remaining_grams': 500.0,
            'consumed_grams': 500.0,
        })
        self.env['alter3d.filament.consumption'].sudo().create({
            'company_id': self.company_a.id,
            'spool_id': spool.id,
            'lot_id': lot.id,
            'job_id': job.id,
            'attempt_id': att.id,
            'consumed_grams': 500.0,
            'remaining_after_grams': 500.0,
            'is_waste': False,
        })

        # 3. Annual Kra of 360,000 DA (12 months) -> contributes exact 30,000.00 DA in current month (no GL double-count!)
        cat_kra = self.env.ref('alter3d_finance.expense_cat_01_loyer_kra')
        bank_jrn = self.company_a._alter3d_custody_journal('bank')
        kra_pce = owner_env['alter3d.petty.cash.expense'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'category_id': cat_kra.id,
            'journal_id': bank_jrn.id,
            'date': month_start,
            'amount': 360000.0,
        })
        kra_pce.action_post()
        self.assertAlmostEqual(kra_pce.monthly_smoothed_amount_dzd, 30000.0, places=2)

        # 4. Verified customer payment with odd centime (100,000.01 DA) to prove 0.00 DA penny drift
        svc = owner_env['product.product'].with_company(self.company_a.id).create({
            'name': 'P15 W6 Production Lot',
            'type': 'service',
            'company_id': self.company_a.id,
            'list_price': 100000.01,
            'taxes_id': [Command.clear()],
        })
        so = owner_env['sale.order'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'partner_id': self.customer_a1.id,
            'order_line': [Command.create({
                'product_id': svc.id,
                'product_uom_qty': 1.0,
                'price_unit': 100000.01,
                'tax_ids': [Command.clear()],
            })],
        })
        so.action_confirm()
        pay = owner_env['alter3d.sale.payment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'order_id': so.id,
            'amount': 100000.01,
            'kind': 'balance',
            'method': 'bank',
            'date': today,
            'reference': 'BNK-W6-3CAISSES',
        })
        pay.action_owner_verify()

        snap = fin_env['alter3d.kpi.snapshot'].action_generate_snapshot(
            dashboard_scope='financial',
            company_id=self.company_a.id,
            date_from=month_start,
            date_to=today,
            as_of_date=today,
        )

        # Caisse 1 exact checks: 2,000.00 filament + 7.17 Sonelgaz (10 * 0.11 * 6.52) + 510.00 wear/scrap (350 + 160)
        self.assertAlmostEqual(snap.caisse1_filament_cost_dzd, 2000.0, places=2)
        self.assertAlmostEqual(snap.caisse1_electricity_sonelgaz_dzd, 7.17, places=2)
        self.assertAlmostEqual(snap.caisse1_wear_and_scrap_dzd, 510.0, places=2)
        self.assertAlmostEqual(snap.caisse1_total_untouchable_dzd, 2517.17, places=2)

        # Annual Kra contributes exact 30,000.00 DA (smoothed) even though raw GL posted_expenses_dzd is 360,000.00 DA
        self.assertAlmostEqual(snap.posted_expenses_dzd, 360000.0, places=2)
        self.assertAlmostEqual(snap.smoothed_fixed_expenses_dzd, 30000.0, places=2)

        # Exact 0.00 DA reconciliation across Fayda Safya, Caisse 2, Caisse 3, and Amine + Chahine shares
        expected_fayda = round(snap.verified_payments_collected_dzd - snap.caisse1_total_untouchable_dzd - snap.smoothed_fixed_expenses_dzd, 2)
        self.assertAlmostEqual(snap.fayda_safya_net_profit_dzd, expected_fayda, places=2)
        self.assertAlmostEqual(snap.fayda_safya_net_profit_dzd, 67482.84, places=2)
        self.assertAlmostEqual(
            round(snap.caisse2_reinvestment_dzd + snap.caisse3_dividends_total_dzd, 2),
            snap.fayda_safya_net_profit_dzd,
            places=2,
        )
        self.assertAlmostEqual(
            round(snap.caisse3_amine_share_dzd + snap.caisse3_chahine_share_dzd, 2),
            snap.caisse3_dividends_total_dzd,
            places=2,
        )
        audit = json.loads(snap.reconciliation_audit_json)
        self.assertEqual(audit['total_drift_dzd'], 0.0)
        gl_checks = audit['gl_cross_checks']
        self.assertAlmostEqual(gl_checks['gl_verified_payment_cash_dzd'], 100000.01, places=2)
        self.assertEqual(gl_checks['payment_gl_drift_dzd'], 0.0)
        self.assertAlmostEqual(gl_checks['gl_petty_cash_posted_dzd'], 360000.0, places=2)
        self.assertEqual(gl_checks['pce_gl_drift_dzd'], 0.0)
        self.assertEqual(gl_checks['expense_split_drift_dzd'], 0.0)

        # 5. Strict non-Owner/non-Finance refusal on ALL new 3-Caisse fields across ORM & RPC
        op_snap = fin_env['alter3d.kpi.snapshot'].action_generate_snapshot(
            dashboard_scope='operational',
            company_id=self.company_a.id,
        )
        protected_3c = (
            'caisse1_filament_cost_dzd',
            'caisse1_electricity_sonelgaz_dzd',
            'caisse1_wear_and_scrap_dzd',
            'caisse1_total_untouchable_dzd',
            'smoothed_fixed_expenses_dzd',
            'fayda_safya_net_profit_dzd',
            'caisse2_reinvestment_dzd',
            'caisse3_dividends_total_dzd',
            'caisse3_amine_share_dzd',
            'caisse3_chahine_share_dzd',
            'reconciliation_audit_json',
        )
        for user in (self.sales_a, self.operator_a, self.warehouse_a, self.shipping_a, self.technician_a, self.manager_a):
            u_env = self._as_user(user, self.company_a)
            Snap = u_env['alter3d.kpi.snapshot']
            fg = call_kw(Snap, 'fields_get', [[]], {'context': {'install_mode': True}})
            for fname in protected_3c:
                self.assertNotIn(fname, fg)
            with self.assertRaises(AccessError):
                call_kw(Snap, 'read', [[op_snap.id], ['fayda_safya_net_profit_dzd']], {})
            with self.assertRaises(AccessError):
                call_kw(Snap, 'search', [[('fayda_safya_net_profit_dzd', '>=', 0.0)]], {})
            with self.assertRaises(AccessError):
                call_kw(Snap, 'formatted_read_group', [[]], {'groupby': ['company_id'], 'aggregates': ['caisse3_amine_share_dzd:sum']})
            op_vals = Snap.browse(op_snap.id).read(['wa_new_leads_count', 'wa_validation_rate_pct'])[0]
            self.assertIn('wa_new_leads_count', op_vals)

    def test_08_sec_kra_spread_is_penny_exact_and_gl_cross_checks_are_independent(self):
        """SEC-L4 / SEC-M6: 12 monthly snapshots of a 100,000 DA Kra sum to the cent; GL drifts are really independent."""
        owner_env = self._as_user(self.owner_a, self.company_a)
        fin_env = self._as_user(self.finance_a, self.company_a)
        today = fields.Date.today()
        first_month = fields.Date.subtract(today.replace(day=1), months=12)
        cat_kra = self.env.ref('alter3d_finance.expense_cat_01_loyer_kra')
        bank_jrn = self.company_a._alter3d_custody_journal('bank')
        kra = owner_env['alter3d.petty.cash.expense'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'category_id': cat_kra.id,
            'journal_id': bank_jrn.id,
            'date': first_month,
            'amount': 100000.0,
        })
        kra.action_post()

        def _snapshot(month_start):
            month_end = fields.Date.subtract(fields.Date.add(month_start, months=1), days=1)
            snap = fin_env['alter3d.kpi.snapshot'].action_generate_snapshot(
                dashboard_scope='financial',
                company_id=self.company_a.id,
                date_from=month_start,
                date_to=month_end,
                as_of_date=month_end,
            )
            return json.loads(snap.reconciliation_audit_json)

        monthly = []
        for n in range(12):
            audit = _snapshot(fields.Date.add(first_month, months=n))
            monthly.append(audit['smoothed_fixed_expenses']['petty_cash_smoothed_dzd'])
        self.assertEqual(monthly[0], 8333.33)
        self.assertEqual(monthly[11], 8333.37)
        self.assertEqual(round(sum(monthly), 2), 100000.0)
        self.assertEqual(_snapshot(fields.Date.add(first_month, months=12))['smoothed_fixed_expenses']['petty_cash_smoothed_dzd'], 0.0)

        # The posting month: petty-cash rows and GL journal items agree; tampering one side shows up as drift.
        first_audit = _snapshot(first_month)
        self.assertEqual(first_audit['gl_cross_checks']['pce_gl_drift_dzd'], 0.0)
        self.assertEqual(first_audit['gl_cross_checks']['gl_petty_cash_posted_dzd'], 100000.0)
        self.assertEqual(first_audit['total_drift_dzd'], 0.0)
        self.env.cr.execute('UPDATE alter3d_petty_cash_expense SET amount = amount + 25 WHERE id = %s', (kra.id,))
        self.env.invalidate_all()
        tampered = _snapshot(first_month)
        self.assertEqual(tampered['gl_cross_checks']['pce_gl_drift_dzd'], 25.0)
        self.assertGreaterEqual(tampered['total_drift_dzd'], 25.0)

        # Verified customer payments are cross-checked against the custody journal items they actually posted.
        svc = owner_env['product.product'].with_company(self.company_a.id).create({
            'name': 'P15 SEC Lot', 'type': 'service', 'company_id': self.company_a.id,
            'list_price': 5000.0, 'taxes_id': [Command.clear()],
        })
        so = owner_env['sale.order'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'partner_id': self.customer_a1.id,
            'order_line': [Command.create({
                'product_id': svc.id, 'product_uom_qty': 1.0, 'price_unit': 5000.0, 'tax_ids': [Command.clear()],
            })],
        })
        so.action_confirm()
        pay = owner_env['alter3d.sale.payment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id, 'order_id': so.id, 'amount': 5000.0, 'kind': 'balance',
            'method': 'bank', 'date': today, 'reference': 'BNK-SEC-M6',
        })
        pay.action_owner_verify()

        def _today_audit():
            return json.loads(fin_env['alter3d.kpi.snapshot'].action_generate_snapshot(
                dashboard_scope='financial', company_id=self.company_a.id,
                date_from=today.replace(day=1), date_to=today, as_of_date=today,
            ).reconciliation_audit_json)['gl_cross_checks']

        clean = _today_audit()
        self.assertEqual(clean['gl_verified_payment_cash_dzd'], 5000.0)
        self.assertEqual(clean['payment_gl_drift_dzd'], 0.0)
        self.env.cr.execute('UPDATE alter3d_sale_payment SET amount = amount + 10 WHERE id = %s', (pay.id,))
        self.env.invalidate_all()
        self.assertEqual(_today_audit()['payment_gl_drift_dzd'], 10.0)
