import json
import logging

from odoo import Command, fields
from odoo.exceptions import ValidationError
from odoo.tests.common import tagged

from odoo.addons.alter3d_finance.models.timbre import compute_timbre
from odoo.addons.alter3d_sales.tests.test_p4_sales import Alter3dSalesCommon

_logger = logging.getLogger(__name__)
_SCENARIO_COUNT = 12


@tagged('post_install', '-at_install')
class TestWave6ReconciliationAudit(Alter3dSalesCommon):
    """12 Algerian workshop-day scenarios; every figure is cross-checked against a second, independent source.

    Each scenario returns its drift in DA (0.00 = the two sources agree to the centime). Part B proves a failed
    transaction leaves no partial payments, stock moves or documents behind. Run it with
    scripts/run-wave6-audit.ps1 to get the evidence log.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.item = cls._service(cls, cls.company_a, name='Audit Pièce Impression 3D', price=4000.0, floor=0.0, cost=900.0)
        cls.stocked = cls.env['product.product'].with_company(cls.company_a).create({
            'name': 'Audit Pièce Stockée',
            'type': 'consu',
            'is_storable': True,
            'company_id': cls.company_a.id,
            'list_price': 1500.0,
            'standard_price': 600.0,
            'alter3d_min_sale_price_dzd': 0.0,
            'taxes_id': [Command.clear()],
            'supplier_taxes_id': [Command.clear()],
        })
        cls.warehouse = cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.company_a.id)], order='is_alter3d_main_warehouse desc, id asc', limit=1,
        )

    # ---- helpers -------------------------------------------------------------------------------
    def _verify(self, order, amount, kind, method):
        pay = self._payment(self.sales_a, order, amount, kind=kind, method=method)
        self._owner(pay).action_owner_verify()
        return pay

    def _release(self, bl):
        owner_bl = self._owner(bl)
        if owner_bl.payment_gate_state == 'pending':
            owner_bl.action_approve_payment_gate(mode='b2b')
        owner_bl.action_validate_handover_and_destock()
        owner_bl.action_confirm_bl()
        return owner_bl

    def _official_company(self):
        self.company_a.sudo().write({
            'alter3d_fiscal_mode': 'official_reel',
            'alter3d_company_rc': 'RC-SYNTH-AUDIT',
            'alter3d_company_nif': 'NIF-SYNTH-AUDIT',
            'alter3d_company_nis': 'NIS-SYNTH-AUDIT',
            'alter3d_company_ai': 'AI-SYNTH-AUDIT',
            'alter3d_timbre_enabled': True,
        })

    def _vat_discount_bl(self, client):
        tax19 = self.env['account.chart.template'].with_company(self.company_a).ref('l10n_dz_vat_sale_19_prod')
        taxed = self.env['product.product'].with_company(self.company_a).create({
            'name': 'Audit Pièce TVA', 'type': 'service', 'company_id': self.company_a.id,
            'list_price': 1000.0, 'taxes_id': [Command.set(tax19.ids)],
        })
        order = self._env_for(self.sales_a, self.company_a)['sale.order'].with_company(self.company_a).create({
            'partner_id': client.id,
            'company_id': self.company_a.id,
            'order_line': [Command.create({
                'product_id': taxed.id, 'product_uom_qty': 10.0, 'price_unit': 1000.0, 'discount': 10.0,
            })],
        })
        order.action_confirm()
        return order, self._release(order.alter3d_bl_ids[0])

    def _on_hand(self, product):
        return self.env['stock.quant'].sudo()._get_available_quantity(product.sudo(), self.warehouse.lot_stock_id)

    def _snapshot_audit(self, date_from, date_to):
        fin_env = self._env_for(self.finance_a, self.company_a)
        snap = fin_env['alter3d.kpi.snapshot'].action_generate_snapshot(
            dashboard_scope='financial', company_id=self.company_a.id,
            date_from=date_from, date_to=date_to, as_of_date=date_to,
        )
        return json.loads(snap.reconciliation_audit_json)

    # ---- the 12 scenarios (each returns its drift in DA) ---------------------------------------
    def s01_prepaid_cash_devis(self):
        so = self._order(self.sales_a, [(self.item, 2, 4000.0)])
        self._verify(so, 8000.0, 'balance', 'cash')
        so.action_confirm()
        bl = so.alter3d_bl_ids[0]
        self.assertEqual(bl.payment_gate_state, 'paid_full')
        return abs(bl.paid_amount - 8000.0) + abs(bl.balance_due) + abs(so.alter3d_balance_due)

    def s02_deposit_then_balance_ccp(self):
        so = self._order(self.sales_a, [(self.item, 1, 10000.0)])
        so.action_confirm()
        bl = so.alter3d_bl_ids[0]
        self._verify(so, 3000.0, 'deposit', 'ccp')
        bl.invalidate_recordset()
        self.assertEqual(bl.alter3d_payment_status_badge, 'partial')
        self._verify(so, 7000.0, 'balance', 'ccp')
        bl.invalidate_recordset()
        self.assertEqual(bl.alter3d_payment_status_badge, 'paid')
        return abs(bl.paid_amount - 10000.0) + abs(so.alter3d_paid_amount - 10000.0) + abs(bl.balance_due)

    def s03_discounted_private_quote(self):
        so = self._order(self.sales_a, [(self.item, 10, 1000.0, 10.0)])
        so.action_confirm()
        return abs(so.alter3d_bl_ids[0].amount_total - so.amount_total) + abs(so.amount_total - 9000.0)

    def s04_official_tva_discount_facture(self):
        self._official_company()
        client = self._customer(self.company_a, name='Audit Client TVA')
        so, bl = self._vat_discount_bl(client)
        inv = bl.action_create_facture_from_bl('bank')
        return abs(inv.amount_total - 10710.0) + abs(inv.amount_total - so.amount_total)

    def s05_cash_facture_timbre(self):
        client = self._customer(self.company_a, name='Audit Client Espèces')
        _so, bl = self._vat_discount_bl(client)
        inv = bl.action_create_facture_from_bl('cash')
        return abs(inv.alter3d_timbre_due - compute_timbre(10710.0)) + abs(inv.amount_total - 10710.0)

    def s06_timbre_statutory_cap(self):
        return abs(self.company_a._alter3d_timbre_amount(600000.0) - 10000.0)

    def s07_recapitulative_facture(self):
        client = self._customer(self.company_a, name='Audit Client Récap')
        _o1, bl1 = self._vat_discount_bl(client)
        _o2, bl2 = self._vat_discount_bl(client)
        recap = self._env_for(self.owner_a)['alter3d.bon.livraison'].browse((bl1 | bl2).ids).action_create_facture_from_bl('bank')
        return abs(recap.amount_total - (bl1.amount_total + bl2.amount_total))

    def s08_destock_and_cancel_zero_stock_drift(self):
        self.env['stock.quant'].sudo()._update_available_quantity(self.stocked.sudo(), self.warehouse.lot_stock_id, 5.0)
        so = self._order(self.owner_a, [(self.stocked, 3, 1500.0)])
        so.action_confirm()
        bl = so.alter3d_bl_ids[0]
        self._owner(bl).action_approve_payment_gate(mode='b2b')
        self._owner(bl).action_validate_handover_and_destock()
        after_handover = self._on_hand(self.stocked)
        self._owner(bl).action_cancel_bl('Audit annulation')
        after_cancel = self._on_hand(self.stocked)
        self.assertEqual(bl.state, 'cancelled')
        return abs(after_handover - 2.0) + abs(after_cancel - 5.0)

    def s09_cod_gate_only_with_a_cod_order(self):
        so = self._order(self.sales_a, [(self.item, 1, 4000.0)])
        so.action_confirm()
        bl = so.alter3d_bl_ids[0]
        fin_bl = self._as(self.finance_a, bl)
        refused = False
        try:
            with self.env.cr.savepoint():
                fin_bl.action_approve_payment_gate(mode='cod')
        except ValidationError:
            refused = True
        self._env_for(self.sales_a, self.company_a)['alter3d.sale.payment'].with_company(self.company_a).create({
            'order_id': so.id, 'kind': 'balance', 'method': 'courier_cod', 'amount': 1.0,
            'reference': 'YAL-COD-AUDIT',
        })
        bl.invalidate_recordset()
        typed_refused = False
        try:
            with self.env.cr.savepoint():
                fin_bl.action_approve_payment_gate(mode='cod')
        except ValidationError:
            typed_refused = True
        owner_env = self._env_for(self.owner_a, self.company_a)
        account = owner_env['alter3d.courier.account'].with_company(self.company_a).create({
            'name': 'Audit Yalidine (Sim)', 'company_id': self.company_a.id, 'courier_code': 'yalidine',
            'is_default': True,
        })
        account.action_seed_58_wilaya_tariffs()
        shp = owner_env['alter3d.shipment'].with_company(self.company_a).create({
            'company_id': self.company_a.id,
            'courier_account_id': account.id,
            'sale_order_id': so.id,
            'partner_id': so.partner_id.id,
            'recipient_name': so.partner_id.name,
            'recipient_phone': '0550112233',
            'delivery_type': 'home',
            'wilaya_id': self.env.ref('alter3d_shipping.dz_wilaya_16').id,
            'street_address': 'Hydra, Alger',
            'order_product_amount_dzd': 4000.0,
            'is_cod': True,
        })
        bl.invalidate_recordset()
        draft_refused = False
        try:
            with self.env.cr.savepoint():
                fin_bl.action_approve_payment_gate(mode='cod')
        except ValidationError:
            draft_refused = True
        shp.action_book_shipment()
        bl.invalidate_recordset()
        fin_bl.action_approve_payment_gate(mode='cod')
        return 0.0 if (refused and typed_refused and draft_refused and bl.payment_gate_state == 'cod_authorized') else 1.0

    def s10_kra_hundred_thousand_over_twelve_months(self):
        owner_env = self._env_for(self.owner_a, self.company_a)
        first_month = fields.Date.subtract(fields.Date.today().replace(day=1), months=12)
        kra = owner_env['alter3d.petty.cash.expense'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'category_id': self.env.ref('alter3d_finance.expense_cat_01_loyer_kra').id,
            'journal_id': self.company_a._alter3d_custody_journal('bank').id,
            'date': first_month,
            'amount': 100000.0,
        })
        kra.action_post()
        total = 0.0
        for n in range(12):
            month_start = fields.Date.add(first_month, months=n)
            month_end = fields.Date.subtract(fields.Date.add(month_start, months=1), days=1)
            total += self._snapshot_audit(month_start, month_end)['smoothed_fixed_expenses']['petty_cash_smoothed_dzd']
        return abs(round(total, 2) - 100000.0)

    def s11_three_caisses_with_independent_gl_checks(self):
        today = fields.Date.today()
        owner_env = self._env_for(self.owner_a, self.company_a)
        so = self._order(self.owner_a, [(self.item, 1, 100000.01)])
        so.action_confirm()
        self._verify(so, 100000.01, 'balance', 'bank')
        owner_env['alter3d.petty.cash.expense'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'category_id': self.env.ref('alter3d_finance.expense_cat_01_loyer_kra').id,
            'journal_id': self.company_a._alter3d_custody_journal('bank').id,
            'date': today.replace(day=1),
            'amount': 360000.0,
        }).action_post()
        audit = self._snapshot_audit(today.replace(day=1), today)
        gl = audit['gl_cross_checks']
        return (
            abs(audit['total_drift_dzd']) + abs(gl['payment_gl_drift_dzd'])
            + abs(gl['pce_gl_drift_dzd']) + abs(gl['expense_split_drift_dzd'])
        )

    def s12_custody_gl_matches_verified_payments_by_method(self):
        today = fields.Date.today()
        so = self._order(self.owner_a, [(self.item, 1, 6000.0)])
        so.action_confirm()
        before = self._snapshot_audit(today.replace(day=1), today)['gl_cross_checks']['gl_verified_payment_cash_dzd']
        for amount, kind, method in ((1000.0, 'deposit', 'cash'), (2000.0, 'deposit', 'ccp'), (3000.0, 'balance', 'bank')):
            self._verify(so, amount, kind, method)
        gl = self._snapshot_audit(today.replace(day=1), today)['gl_cross_checks']
        return abs(gl['payment_gl_drift_dzd']) + abs(round(gl['gl_verified_payment_cash_dzd'] - before, 2) - 6000.0)

    # ---- Part B: a failed transaction leaves nothing behind ------------------------------------
    def _part_b_rollback_is_clean(self):
        Payment = self.env['alter3d.sale.payment'].sudo()
        Order = self.env['sale.order'].sudo()
        Move = self.env['account.move'].sudo()
        before = (Payment.search_count([]), Order.search_count([]), Move.search_count([]), self._on_hand(self.stocked))
        try:
            with self.env.cr.savepoint():
                so = self._order(self.owner_a, [(self.stocked, before[3] + 10.0, 1500.0)])
                self._verify(so, 1500.0, 'deposit', 'cash')
                so.action_confirm()
                self._owner(so.alter3d_bl_ids[0]).action_approve_payment_gate(mode='b2b')
                self._owner(so.alter3d_bl_ids[0]).action_validate_handover_and_destock()
        except ValidationError as exc:
            if 'Verrou 1' in str(exc):
                _logger.error('WAVE6-AUDIT part B: Lock 1 stopped the run before the stock shortage did')
                return False
        else:
            _logger.error('WAVE6-AUDIT part B: the forced Lock 2 shortage did not raise')
            return False
        after = (Payment.search_count([]), Order.search_count([]), Move.search_count([]), self._on_hand(self.stocked))
        _logger.info('WAVE6-AUDIT part B counts (payments, orders, moves, on_hand) before=%s after=%s', before, after)
        return before == after

    def test_wave6_twelve_scenario_reconciliation_audit(self):
        passed = 0
        total_drift = 0.0
        for number in range(1, _SCENARIO_COUNT + 1):
            scenario = next(
                getattr(self, name) for name in dir(self) if name.startswith(f's{number:02d}_')
            )
            label = scenario.__name__[4:].replace('_', ' ')
            try:
                with self.env.cr.savepoint():
                    drift = round(float(scenario()), 2)
            except Exception as exc:  # report every scenario before failing the run
                _logger.error('WAVE6-AUDIT scenario %02d/%d FAIL | %s | %s', number, _SCENARIO_COUNT, label, exc)
                continue
            ok = drift == 0.0
            _logger.info(
                'WAVE6-AUDIT scenario %02d/%d %s drift=%.2f DA | %s',
                number, _SCENARIO_COUNT, 'PASS' if ok else 'FAIL', drift, label,
            )
            passed += 1 if ok else 0
            total_drift += drift
        part_b = self._part_b_rollback_is_clean()
        _logger.info(
            'WAVE6-AUDIT SUMMARY %d/%d PASS | DRIFT=%.2f DA | PART_B_ROLLBACK=%s',
            passed, _SCENARIO_COUNT, total_drift, 'CLEAN' if part_b else 'DIRTY',
        )
        self.assertEqual(passed, _SCENARIO_COUNT)
        self.assertEqual(round(total_drift, 2), 0.0)
        self.assertTrue(part_b)
