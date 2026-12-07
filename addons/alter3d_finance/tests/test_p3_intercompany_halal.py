from odoo import fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import tagged

from odoo.addons.alter3d_security.tests.common_rc import (
    assert_all_write_routes_refused,
    assert_refused,
    assert_state_forge_refused,
    assert_state_unchanged,
    assert_two_company_isolation,
)

from .common import Alter3dFinanceCommon


@tagged('post_install', '-at_install')
class TestPhase3InterCompany(Alter3dFinanceCommon):
    """R-12: Record Inter-Company Loan + Auto-Generate Matching Bill/Invoice with balanced books on both sides."""

    def _entry(self, kind='loan', amount=7500.0, user=None):
        env = self._env_for(user or self.owner_dual, self.company_a, self.company_b)
        return env['alter3d.intercompany.entry'].create({
            'company_id': self.company_a.id,
            'counterparty_company_id': self.company_b.id,
            'kind': kind,
            'amount': amount,
            'description': 'Synthetic inter-company %s' % kind,
        })

    def _balanced(self, move):
        self.assertEqual(move.state, 'posted')
        self.assertEqual(
            sum(move.line_ids.mapped('debit')), sum(move.line_ids.mapped('credit')),
        )

    def test_01_loan_is_balanced_on_both_companies(self):
        entry = self._entry('loan', 7500.0)
        entry.action_record_loan()
        self.assertEqual(entry.state, 'posted')
        move, counter = entry.move_id, entry.counter_move_id
        self.assertEqual(move.company_id, self.company_a)
        self.assertEqual(counter.company_id, self.company_b)
        self._balanced(move)
        self._balanced(counter)
        receivable = self._account(self.company_a, 'l10n_dz_451')
        payable = self._account(self.company_b, 'l10n_dz_467')
        self.assertEqual(sum(move.line_ids.filtered(lambda ln: ln.account_id == receivable).mapped('debit')), 7500.0)
        self.assertEqual(sum(counter.line_ids.filtered(lambda ln: ln.account_id == payable).mapped('credit')), 7500.0)
        self.assertEqual(move.line_ids.mapped('partner_id'), self.company_b.partner_id)
        self.assertEqual(counter.line_ids.mapped('partner_id'), self.company_a.partner_id)
        for company in (self.company_a, self.company_b):
            events = self.env['alter3d.audit.log'].sudo().search([
                ('company_id', '=', company.id), ('event_code', '=', 'INTERCOMPANY_LOAN_RECORDED'),
                ('res_id', '=', entry.id),
            ])
            self.assertEqual(len(events), 1)

    def test_02_duplicates_and_wrong_button_refused(self):
        entry = self._entry('loan', 3000.0)
        entry.action_record_loan()
        moves_before = self.env['account.move'].sudo().search_count([])
        assert_state_unchanged(self, self.env, ['account.move', 'alter3d.intercompany.entry'], entry.action_record_loan)
        self.assertEqual(self.env['account.move'].sudo().search_count([]), moves_before)
        service = self._entry('service', 2000.0)
        assert_state_unchanged(self, self.env, ['account.move'], service.action_record_loan)
        loan = self._entry('loan', 2000.0)
        assert_state_unchanged(self, self.env, ['account.move'], loan.action_generate_matching_bill)
        self.assertEqual(loan.sudo().state, 'draft')

    def test_03_matching_bill_and_invoice(self):
        entry = self._entry('service', 7500.0)
        entry.action_generate_matching_bill()
        self.assertEqual(entry.state, 'posted')
        invoice, bill = entry.move_id, entry.counter_move_id
        self.assertEqual((invoice.move_type, invoice.company_id), ('out_invoice', self.company_a))
        self.assertEqual((bill.move_type, bill.company_id), ('in_invoice', self.company_b))
        self.assertEqual(invoice.amount_total, 7500.0)
        self.assertEqual(bill.amount_total, 7500.0)
        self.assertEqual(invoice.partner_id, self.company_b.partner_id)
        self.assertEqual(bill.partner_id, self.company_a.partner_id)
        self._balanced(invoice)
        self._balanced(bill)
        events = self.env['alter3d.audit.log'].sudo().search([
            ('event_code', '=', 'INTERCOMPANY_BILL_GENERATED'), ('res_id', '=', entry.id),
        ])
        self.assertEqual(sorted(events.mapped('company_id').ids), sorted([self.company_a.id, self.company_b.id]))

    def test_04_owner_must_control_both_companies(self):
        entry_env = self._env_for(self.owner_a, self.company_a)
        with self.assertRaises(AccessError):
            entry_env['alter3d.intercompany.entry'].create({
                'company_id': self.company_a.id,
                'counterparty_company_id': self.company_b.id,
                'kind': 'loan', 'amount': 1000.0, 'description': 'x',
            }).action_record_loan()
        # Finance cannot create or post inter-company entries.
        with self.assertRaises(AccessError):
            self._entry('loan', 1000.0, user=self.finance_dual)
        draft = self._entry('loan', 1000.0)
        finance_rec = self._env_for(self.finance_dual, self.company_a, self.company_b)['alter3d.intercompany.entry'].browse(draft.id)
        assert_refused(self, finance_rec.action_record_loan)
        assert_state_forge_refused(
            self, self._env_for(self.finance_dual, self.company_a, self.company_b),
            'alter3d.intercompany.entry', draft,
        )
        with self.assertRaises(AccessError):
            draft.write({'move_id': 1})
        # Same company on both sides is refused by the constraint.
        with self.assertRaises(ValidationError):
            self._env_for(self.owner_dual, self.company_a, self.company_b)['alter3d.intercompany.entry'].create({
                'company_id': self.company_a.id,
                'counterparty_company_id': self.company_a.id,
                'kind': 'loan', 'amount': 10.0, 'description': 'self',
            })

    def test_05_write_routes_refused_for_sales(self):
        posted = self._entry('loan', 500.0)
        posted.action_record_loan()
        assert_all_write_routes_refused(
            self, self._env_for(self.sales_a), 'alter3d.intercompany.entry',
            create_vals={
                'company_id': self.company_a.id, 'counterparty_company_id': self.company_b.id,
                'kind': 'loan', 'amount': 1.0, 'description': 'x',
            },
            target_rec=posted, write_vals={'amount': 1.0}, test_copy=False,
            import_fields=['company_id/.id', 'counterparty_company_id/.id', 'kind', 'amount', 'description'],
            import_rows=[[str(self.company_a.id), str(self.company_b.id), 'loan', '1', 'x']],
        )


@tagged('post_install', '-at_install')
class TestPhase3Halal(Alter3dFinanceCommon):
    """LEGAL-01: Murabaha / Ijara Mountahiya Bittamlik with zero Riba and an exact, immutable schedule."""

    def _contract(self, kind='murabaha', cost=450000.0, markup=50000.0, count=10, transfer=0.0, user=None, company=None):
        company = company or self.company_a
        env = self._env_for(user or self.owner_a, company)
        return env['alter3d.halal.contract'].with_company(company).create({
            'company_id': company.id,
            'contract_type': kind,
            'asset_description': 'Synthetic filament extruder',
            'vendor_cost': cost,
            'markup_amount': markup,
            'transfer_price': transfer,
            'installment_count': count,
            'first_due_date': fields.Date.today(),
        })

    def test_01_murabaha_schedule_is_exact_and_riba_free(self):
        contract = self._contract()
        self.assertEqual(contract.total_payable, 500000.0)
        self.assertEqual(contract.riba_rate, 0.0)
        contract.action_generate_schedule()
        self.assertEqual(len(contract.line_ids), 10)
        self.assertEqual(sum(contract.line_ids.mapped('amount')), 500000.0)
        self.assertEqual(set(contract.line_ids.mapped('amount')), {50000.0})
        contract.action_activate()
        self.assertEqual(contract.state, 'active')
        self.assertTrue(contract.approved_by)

    def test_02_riba_and_interest_are_refused(self):
        with self.assertRaises(ValidationError):
            self.env['alter3d.halal.contract'].create({
                'company_id': self.company_a.id, 'asset_description': 'x', 'vendor_cost': 1000.0,
                'markup_amount': 0.0, 'riba_rate': 5.0, 'installment_count': 2,
                'first_due_date': fields.Date.today(),
            })
        contract = self._contract()
        with self.assertRaises(ValidationError):
            contract.write({'riba_rate': 3.0})
        with self.assertRaises(ValidationError):
            self._contract(kind='murabaha', transfer=100.0)
        self.assertNotIn('late_fee', contract._fields)
        self.assertNotIn('interest_rate', contract._fields)

    def test_03_uneven_division_still_sums_exactly(self):
        contract = self._contract(cost=100000.0, markup=0.0, count=3)
        contract.action_generate_schedule()
        amounts = contract.line_ids.sorted('sequence').mapped('amount')
        self.assertEqual(amounts, [33333.33, 33333.33, 33333.34])
        self.assertAlmostEqual(sum(amounts), 100000.0, places=2)

    def test_04_ijara_has_transfer_line_and_activation_is_owner_only(self):
        contract = self._contract(kind='ijara', cost=450000.0, markup=90000.0, count=6, transfer=10000.0)
        contract.action_generate_schedule()
        self.assertEqual(len(contract.line_ids), 7)
        self.assertEqual(contract.line_ids.filtered(lambda ln: ln.kind == 'transfer').amount, 10000.0)
        self.assertAlmostEqual(sum(contract.line_ids.mapped('amount')), 540000.0, places=2)
        finance_rec = self._env_for(self.finance_a)['alter3d.halal.contract'].browse(contract.id)
        assert_refused(self, finance_rec.action_activate)
        with self.assertRaises(ValidationError):
            self._contract().action_activate()  # no schedule yet
        contract.action_activate()
        self.assertEqual(contract.state, 'active')

    def test_05_active_contract_is_immutable_and_payments_close_it(self):
        contract = self._contract(cost=3000.0, markup=300.0, count=3)
        contract.action_generate_schedule()
        contract.action_activate()
        assert_refused(self, contract.write, {'markup_amount': 0.0})
        assert_refused(self, contract.write, {'vendor_cost': 1.0})
        line = contract.line_ids.sorted('sequence')[0]
        assert_refused(self, line.write, {'amount': 1.0})
        assert_refused(self, line.write, {'paid_amount': 1100.0})
        assert_refused(self, line.unlink)
        with self.assertRaises(AccessError):
            contract.write({'line_ids': [(0, 0, {'due_date': fields.Date.today(), 'amount': 5.0})]})

        finance_line = self._env_for(self.finance_a)['alter3d.halal.contract.line'].browse(line.id)
        with self.assertRaises(ValidationError):
            finance_line.action_register_payment(amount=line.amount + 1)
        with self.assertRaises(ValidationError):
            finance_line.action_register_payment(amount=0)
        finance_line.action_register_payment()
        self.assertEqual(line.state, 'paid')
        self.assertEqual(contract.paid_total, 1100.0)
        with self.assertRaises(ValidationError):
            contract.action_cancel()  # paid installments forbid cancelling
        sales_line = self._env_for(self.sales_a)['alter3d.halal.contract.line'].browse(contract.line_ids[1].id)
        with self.assertRaises(AccessError):
            sales_line.action_register_payment()
        for other in contract.line_ids.filtered(lambda ln: ln.state != 'paid'):
            finance_line = self._env_for(self.finance_a)['alter3d.halal.contract.line'].browse(other.id)
            finance_line.action_register_payment()
        self.assertEqual(contract.state, 'closed')

    def test_06_write_routes_and_isolation(self):
        contract = self._contract(cost=1000.0, markup=100.0, count=2)
        contract.action_generate_schedule()
        contract.action_activate()
        assert_all_write_routes_refused(
            self, self._env_for(self.sales_a), 'alter3d.halal.contract',
            create_vals={
                'company_id': self.company_a.id, 'asset_description': 'x', 'vendor_cost': 1.0,
                'markup_amount': 0.0, 'installment_count': 1, 'first_due_date': fields.Date.today(),
            },
            target_rec=contract, write_vals={'markup_amount': 0.0}, test_copy=False,
        )
        contract_b = self._contract(company=self.company_b, user=self.owner_dual)
        draft_a = self._contract(cost=2000.0, markup=0.0, count=1)
        users = {
            'only_a': self.finance_a, 'only_b': self.finance_b,
            'dual': self.finance_dual, 'no_grant': self.finance_c,
        }
        assert_two_company_isolation(
            self, 'alter3d.halal.contract', draft_a, contract_b, users, self.company_a, self.company_b,
        )
