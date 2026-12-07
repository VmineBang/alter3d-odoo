import base64
import zlib

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.service.model import call_kw
from odoo.tests.common import tagged

from odoo.addons.alter3d_security.tests.common_rc import (
    assert_company_validator_reflection,
    assert_refused,
    assert_state_forge_refused,
    assert_state_unchanged,
    assert_two_company_isolation,
)

from ..models.petty_cash import MAX_PDF_SCAN_BYTES, _validate_receipt_photo_bytes
from ..models.timbre import compute_timbre
from .common import Alter3dFinanceCommon


@tagged('post_install', '-at_install')
class TestPhase3Fiscal(Alter3dFinanceCommon):
    """PA-04 / FIN-02: fiscal modes, TVA gate, Timbre, TAP, SCF fix-ups, custody journals, immutability."""

    def _invoice(self, company, tax=None, amount=1000.0, **extra):
        customer = self._customer(company, name='P34 Invoice Customer %s' % company.id)
        vals = {
            'move_type': 'out_invoice',
            'partner_id': customer.id,
            'invoice_date': fields.Date.today(),
            'invoice_line_ids': [Command.create({
                'name': 'Synthetic service',
                'quantity': 1.0,
                'price_unit': amount,
                'tax_ids': [Command.set(tax.ids)] if tax else [Command.clear()],
            })],
        }
        vals.update(extra)
        return self.env['account.move'].with_company(company).create(vals)

    def test_01_fiscal_mode_default_and_vat_gate(self):
        company = self.company_a
        self.assertEqual(company.alter3d_fiscal_mode, 'standard_private')
        self.assertEqual(company._alter3d_default_vat_rate(), 0.0)
        self.assertEqual(company._alter3d_allowed_vat_rates(), (0.0,))
        self.assertEqual(company.account_sale_tax_id.amount, 0.0)
        tax19 = self.env['account.chart.template'].with_company(company).ref('l10n_dz_vat_sale_19_prod')
        self.assertEqual(tax19.amount, 19.0)

        taxed = self._invoice(company, tax=tax19)
        with self.assertRaises(ValidationError):
            taxed.action_post()
        self.assertEqual(taxed.state, 'draft')

        zero = self._invoice(company)
        zero.action_post()
        self.assertEqual(zero.state, 'posted')
        self.assertEqual(zero.amount_tax, 0.0)

        # Only an Operational Owner may switch the regime; Finance may not.
        with self.assertRaises(AccessError):
            company.with_user(self.finance_a).write({'alter3d_fiscal_mode': 'official_reel'})
        company.with_user(self.owner_a).write({'alter3d_fiscal_mode': 'official_reel'})
        self.assertEqual(company._alter3d_default_vat_rate(), 19.0)
        self.assertEqual(company._alter3d_allowed_vat_rates(), (0.0, 9.0, 19.0))
        taxed.action_post()
        self.assertEqual(taxed.state, 'posted')
        self.assertAlmostEqual(taxed.amount_tax, 190.0)
        events = self.env['alter3d.audit.log'].sudo().search([
            ('company_id', '=', company.id), ('event_code', '=', 'FISCAL_MODE_CHANGED'),
        ])
        self.assertTrue(events)

    def test_02_official_document_requires_fiscal_ids(self):
        company = self.company_a
        invoice = self._invoice(company)
        with self.assertRaises(ValidationError):
            invoice.write({'alter3d_doc_mode': 'facture_officielle'})
        company.sudo().write({
            'alter3d_fiscal_mode': 'official_ifu',
            'alter3d_company_rc': '16/00-0000000B00',
            'alter3d_company_nif': '000000000000000',
            'alter3d_company_nis': '000000000000000',
            'alter3d_company_ai': '00000000000',
        })
        self.assertTrue(company._alter3d_official_ready())
        invoice.write({'alter3d_doc_mode': 'facture_officielle'})
        self.assertEqual(invoice.alter3d_doc_mode, 'facture_officielle')
        company.sudo().alter3d_company_ai = False
        self.assertFalse(company._alter3d_official_ready())

    def test_03_timbre_brackets_and_tap(self):
        self.assertEqual(compute_timbre(0), 0.0)
        self.assertEqual(compute_timbre(300), 0.0)
        self.assertEqual(compute_timbre(300.01), 5.0)
        self.assertEqual(compute_timbre(1000), 10.0)
        self.assertEqual(compute_timbre(30000), 300.0)
        self.assertEqual(compute_timbre(30000.01), 452.0)
        self.assertEqual(compute_timbre(100000), 1500.0)
        self.assertEqual(compute_timbre(100000.01), 2002.0)

        company = self.company_a
        self.assertEqual(company._alter3d_tap_amount(10000.0), 0.0)
        company.sudo().write({'alter3d_tap_enabled': True, 'alter3d_tap_rate': 1.5})
        self.assertEqual(company._alter3d_tap_amount(10000.0), 150.0)
        with self.assertRaises(ValidationError):
            company.sudo().write({'alter3d_tap_rate': 150.0})

        # Timbre stays 0 in standard_private even when enabled; official modes use the scale.
        company.sudo().write({'alter3d_timbre_enabled': True})
        self.assertEqual(company._alter3d_timbre_amount(1000.0), 0.0)
        company.sudo().write({
            'alter3d_fiscal_mode': 'official_ifu',
            'alter3d_company_rc': 'RC', 'alter3d_company_nif': 'NIF',
            'alter3d_company_nis': 'NIS', 'alter3d_company_ai': 'AI',
        })
        self.assertEqual(company._alter3d_timbre_amount(1000.0), 10.0)
        invoice = self._invoice(company, amount=1000.0)
        invoice.write({'alter3d_doc_mode': 'facture_officielle', 'alter3d_cash_settled': True})
        self.assertEqual(invoice.alter3d_timbre_due, 10.0)
        invoice.alter3d_cash_settled = False
        self.assertEqual(invoice.alter3d_timbre_due, 0.0)

    def test_04_scf_fixups_idempotent(self):
        company = self.company_a
        acc411 = company._alter3d_chart_ref('l10n_dz_411')
        acc401 = company._alter3d_chart_ref('l10n_dz_401')
        self.assertTrue(acc411 and acc401)
        advance = company._alter3d_advance_account(create=False)
        self.assertTrue(advance)
        self.assertEqual(advance.account_type, 'liability_current')
        self.assertTrue(company.alter3d_scf_fixups_applied)
        company._alter3d_apply_scf_fixups()
        count = self.env['account.account'].sudo().with_company(company).search_count([
            ('company_ids', 'in', company.id), ('code', '=', '419100'),
        ])
        self.assertEqual(count, 1)
        default = self.env['ir.default'].sudo().search([
            ('field_id.name', '=', 'property_account_receivable_id'),
            ('field_id.model', '=', 'res.partner'),
            ('company_id', '=', company.id),
        ])
        self.assertEqual(len(default), 1)
        self.assertEqual(default.json_value, str(acc411.id))
        # Button is Owner/Finance only.
        with self.assertRaises(AccessError):
            company.with_user(self.sales_a).action_alter3d_apply_scf_fixups()

    def test_05_custody_journals_and_role_scoped_hiding(self):
        for company in (self.company_a, self.company_b):
            types = self.env['account.journal'].sudo().search([
                ('company_id', '=', company.id), ('alter3d_custody_type', '!=', False),
            ]).mapped('alter3d_custody_type')
            self.assertEqual(sorted(types), ['bank', 'baridimob', 'cash_main', 'ccp', 'petty_cash'])
        before = self.env['account.journal'].sudo().search_count([])
        self.company_a._alter3d_ensure_custody_journals()
        self.assertEqual(self.env['account.journal'].sudo().search_count([]), before)

        finance_env = self._env_for(self.finance_a)
        sales_env = self._env_for(self.sales_a)
        liquidity = [('type', 'in', ('bank', 'cash'))]
        self.assertGreaterEqual(finance_env['account.journal'].search_count(liquidity), 5)
        self.assertEqual(sales_env['account.journal'].search_count(liquidity), 0)

    def test_06_posted_entries_are_immutable_but_reversible(self):
        company = self.company_a
        journal = self.env['account.journal'].sudo().search([
            ('company_id', '=', company.id), ('type', '=', 'general'),
        ], limit=1)
        expense = self._account(company, 'l10n_dz_600')
        income = self._account(company, 'l10n_dz_700')
        Move = self.env['account.move'].with_company(company)

        def _entry():
            return Move.create({
                'move_type': 'entry', 'journal_id': journal.id, 'date': fields.Date.today(),
                'line_ids': [
                    Command.create({'name': 'D', 'account_id': expense.id, 'debit': 100.0, 'credit': 0.0}),
                    Command.create({'name': 'C', 'account_id': income.id, 'debit': 0.0, 'credit': 100.0}),
                ],
            })

        draft = _entry()
        draft.unlink()  # drafts stay deletable
        move = _entry()
        move.action_post()
        with self.assertRaises(UserError):
            move.button_draft()
        with self.assertRaises(AccessError):
            move.write({'state': 'draft'})
        with self.assertRaises(AccessError):
            move.unlink()
        with self.assertRaises(AccessError):
            move.sudo().unlink()
        self.assertEqual(move.state, 'posted')
        reversal = move._reverse_moves([{'date': fields.Date.today(), 'ref': 'reversal'}])
        reversal.action_post()
        self.assertEqual(reversal.state, 'posted')
        self.assertEqual(sum(reversal.line_ids.mapped('debit')), 100.0)

    def test_07_rc9_validator_reflection(self):
        assert_company_validator_reflection(
            self, self.env,
            model_prefixes=('alter3d.petty', 'alter3d.intercompany', 'alter3d.halal'),
        )

    def test_08_views_render_for_each_role(self):
        """All Phase 3 views compile and post-process for the roles that open them."""
        cases = [
            (self.owner_a, 'alter3d.petty.cash.expense', ['list', 'form']),
            (self.finance_a, 'alter3d.petty.cash.expense', ['list', 'form']),
            (self.manager_a, 'alter3d.petty.cash.expense', ['list', 'form']),
            (self.owner_dual, 'alter3d.intercompany.entry', ['list', 'form']),
            (self.owner_a, 'alter3d.halal.contract', ['list', 'form']),
            (self.finance_a, 'alter3d.halal.contract', ['list', 'form']),
            (self.owner_a, 'purchase.order', ['form']),
            (self.purchasing_a, 'purchase.order', ['form']),
            (self.finance_a, 'account.move', ['form']),
            (self.owner_a, 'res.company', ['form']),
        ]
        for user, model, view_types in cases:
            views = self._env_for(user)[model].get_views([(False, vt) for vt in view_types])
            self.assertEqual(set(views['views']), set(view_types), '%s / %s' % (user.login, model))


@tagged('post_install', '-at_install')
class TestPhase3PettyCashAndGates(Alter3dFinanceCommon):
    """R-11: petty cash limit, 100,000 DA purchase-order gate and large payout gate."""

    def _expense(self, company, amount, user=None, **extra):
        journal = self.env['account.journal'].sudo().search([
            ('company_id', '=', company.id), ('alter3d_custody_type', '=', 'petty_cash'),
        ], limit=1)
        env = self._env_for(user, company) if user else self.env
        vals = {
            'company_id': company.id,
            'journal_id': journal.id,
            'expense_account_id': self._account(company, 'l10n_dz_600').id,
            'description': 'Packing tape',
            'amount': amount,
        }
        vals.update(extra)
        return env['alter3d.petty.cash.expense'].with_company(company).create(vals)

    def test_01_petty_cash_one_step_below_limit(self):
        company = self.company_a
        self.assertEqual(company.alter3d_petty_cash_limit, 20000.0)
        rec = self._expense(company, 19999.0, user=self.finance_a)
        rec.action_post()
        self.assertEqual(rec.state, 'posted')
        self.assertEqual(rec.move_id.state, 'posted')
        self.assertEqual(sum(rec.move_id.line_ids.mapped('debit')), 19999.0)
        self.assertEqual(sum(rec.move_id.line_ids.mapped('credit')), 19999.0)
        self.assertEqual(rec.move_id.journal_id.alter3d_custody_type, 'petty_cash')
        with self.assertRaises(ValidationError):
            rec.action_post()
        # Posted records are immutable and cannot be forged.
        assert_refused(self, rec.write, {'description': 'edited'})
        assert_refused(self, rec.write, {'move_id': rec.move_id.id})
        manager_rec = self._expense(company, 500.0, user=self.manager_a)
        manager_rec.action_post()
        self.assertEqual(manager_rec.state, 'posted')
        audit = self.env['alter3d.audit.log'].sudo().search([
            ('company_id', '=', company.id), ('event_code', '=', 'PETTY_CASH_POSTED'),
        ])
        self.assertGreaterEqual(len(audit), 2)

    def test_02_petty_cash_at_limit_needs_owner(self):
        company = self.company_a
        rec = self._expense(company, 20000.0, user=self.finance_a)
        self.assertTrue(rec.requires_owner)
        assert_state_unchanged(
            self, self.env, ['alter3d.petty.cash.expense', 'account.move'], rec.action_post,
        )
        self.assertEqual(rec.sudo().state, 'draft')
        owner_rec = self._env_for(self.owner_a)['alter3d.petty.cash.expense'].browse(rec.id)
        owner_rec.action_post()
        self.assertEqual(rec.sudo().state, 'posted')
        with self.assertRaises(ValidationError):
            owner_rec.action_post()
        # Sales cannot even create an expense; draft forgery is refused.
        with self.assertRaises(AccessError):
            self._expense(company, 100.0, user=self.sales_a)
        draft = self._expense(company, 100.0, user=self.finance_a)
        assert_state_forge_refused(self, self._env_for(self.finance_a), 'alter3d.petty.cash.expense', draft)

    def test_03_petty_cash_company_isolation(self):
        rec_a = self._expense(self.company_a, 100.0)
        rec_b = self._expense(self.company_b, 100.0)
        users = {
            'only_a': self.finance_a, 'only_b': self.finance_b,
            'dual': self.finance_dual, 'no_grant': self.finance_c,
        }
        assert_two_company_isolation(
            self, 'alter3d.petty.cash.expense', rec_a, rec_b, users, self.company_a, self.company_b,
        )

    def _po(self, user, total, supplier=None):
        company = self.company_a
        product = self._service(company, name='P34 PO Service %s' % total)
        supplier = supplier or self._supplier(company, name='P34 PO Supplier %s' % total)
        env = self._env_for(user, company)
        return env['purchase.order'].with_company(company).create({
            'partner_id': supplier.id,
            'company_id': company.id,
            'order_line': [Command.create({
                'product_id': product.id,
                'name': 'Service',
                'product_qty': 1.0,
                'price_unit': total,
                'tax_ids': [Command.clear()],
            })],
        })

    def test_04_purchase_order_gate_at_100000(self):
        below = self._po(self.purchasing_a, 99999.99)
        self.assertFalse(below.alter3d_requires_owner_approval)
        below.button_confirm()
        self.assertEqual(below.state, 'purchase')

        big = self._po(self.purchasing_a, 100000.0)
        self.assertTrue(big.alter3d_requires_owner_approval)
        self.assertEqual(big.amount_total, 100000.0)
        watched = ['purchase.order', 'account.move', 'stock.picking', 'stock.move']
        assert_state_unchanged(self, self.env, watched, big.button_confirm)
        assert_state_unchanged(self, self.env, watched, lambda: big.write({'state': 'purchase'}))
        self.assertEqual(big.sudo().state, 'draft')

        # Purchasing cannot approve or forge the approval; superuser/sudo cannot approve either.
        with self.assertRaises(AccessError):
            big.action_alter3d_owner_approve()
        with self.assertRaises(AccessError):
            big.write({'alter3d_owner_approved_by': self.purchasing_a.id})
        with self.assertRaises(AccessError):
            big.sudo().action_alter3d_owner_approve()

        owner_po = self._env_for(self.owner_a)['purchase.order'].browse(big.id)
        owner_po.action_alter3d_owner_approve()
        self.assertEqual(big.sudo().alter3d_owner_approved_amount, 100000.0)

        # Raising the total after approval needs a fresh approval.
        big.sudo().order_line.write({'price_unit': 120000.0})
        with self.assertRaises(ValidationError):
            big.button_confirm()
        owner_po.action_alter3d_owner_approve()
        big.button_confirm()
        self.assertEqual(big.state, 'purchase')
        audit = self.env['alter3d.audit.log'].sudo().search([
            ('company_id', '=', self.company_a.id), ('event_code', '=', 'PO_OWNER_APPROVED'),
        ])
        self.assertGreaterEqual(len(audit), 2)

    def test_05_large_supplier_payout_needs_owner(self):
        company = self.company_a
        supplier = self._supplier(company, name='P34 Payout Supplier')
        journal = company._alter3d_custody_journal('bank')

        def _payment(amount):
            return self.env['account.payment'].with_company(company).create({
                'payment_type': 'outbound',
                'partner_type': 'supplier',
                'partner_id': supplier.id,
                'amount': amount,
                'journal_id': journal.id,
            })

        small = _payment(99999.0)
        small.with_user(self.finance_a).action_post()
        self.assertNotEqual(small.state, 'draft')
        big = _payment(100000.0)
        finance_big = self._env_for(self.finance_a)['account.payment'].browse(big.id)
        assert_state_unchanged(self, self.env, ['account.payment', 'account.move'], finance_big.action_post)
        self.assertEqual(big.state, 'draft')
        self._env_for(self.owner_a)['account.payment'].browse(big.id).action_post()
        self.assertNotEqual(big.state, 'draft')

    def test_06_bill_without_order_above_threshold_needs_owner(self):
        company = self.company_a
        supplier = self._supplier(company, name='P34 Bill Supplier')
        bill = self.env['account.move'].with_company(company).create({
            'move_type': 'in_invoice',
            'partner_id': supplier.id,
            'invoice_date': fields.Date.today(),
            'invoice_line_ids': [Command.create({
                'name': 'Printer', 'quantity': 1.0, 'price_unit': 450000.0, 'tax_ids': [Command.clear()],
            })],
        })
        finance_bill = self._env_for(self.finance_a)['account.move'].browse(bill.id)
        assert_state_unchanged(self, self.env, ['account.move'], finance_bill.action_post)
        self._env_for(self.owner_a)['account.move'].browse(bill.id).action_post()
        self.assertEqual(bill.state, 'posted')
        small = self.env['account.move'].with_company(company).create({
            'move_type': 'in_invoice',
            'partner_id': supplier.id,
            'invoice_date': fields.Date.today(),
            'invoice_line_ids': [Command.create({
                'name': 'Electricity', 'quantity': 1.0, 'price_unit': 9000.0, 'tax_ids': [Command.clear()],
            })],
        })
        self._env_for(self.finance_a)['account.move'].browse(small.id).action_post()
        self.assertEqual(small.state, 'posted')

    def test_07_policy_is_owner_only_and_consistent(self):
        company = self.company_a
        with self.assertRaises(AccessError):
            company.with_user(self.finance_a).write({'alter3d_petty_cash_limit': 50000.0})
        company.with_user(self.owner_a).write({'alter3d_petty_cash_limit': 30000.0})
        self.assertEqual(company.alter3d_petty_cash_limit, 30000.0)
        with self.assertRaises(ValidationError):
            company.with_user(self.owner_a).write({'alter3d_petty_cash_limit': 200000.0})

    def test_08_forged_install_mode_context_does_not_unlock_policy(self):
        company = self.company_a
        finance_company = self._env_for(self.finance_a)['res.company'].with_context(install_mode=True)
        with self.assertRaises(AccessError):
            call_kw(finance_company, 'write', [company.ids, {'alter3d_fiscal_mode': 'official_reel'}], {})
        with self.assertRaises(AccessError):
            call_kw(finance_company, 'write', [company.ids, {'alter3d_po_owner_threshold': 1.0}], {})
        self.assertEqual(company.alter3d_fiscal_mode, 'standard_private')
        self.assertEqual(company.alter3d_po_owner_threshold, 100000.0)

    def test_09_wave6_12_categories_kra_smoothing_receipt_magic_bytes_and_po_buttons(self):
        """Wave 6: 12 Algerian categories, 12-month Kra smoothing, receipt photo magic-byte guard, 3-Caisse policy & PO buttons."""
        company = self.company_a
        owner_env = self._env_for(self.owner_a, company)
        finance_env = self._env_for(self.finance_a, company)
        sales_env = self._env_for(self.sales_a, company)

        # 1. Verify all 12 pre-seeded Algerian Expense Categories
        Category = finance_env['alter3d.expense.category']
        self.assertGreaterEqual(Category.search_count([]), 12)
        cat_kra = self.env.ref('alter3d_finance.expense_cat_01_loyer_kra')
        cat_sonelgaz = self.env.ref('alter3d_finance.expense_cat_02_sonelgaz')
        cat_eau = self.env.ref('alter3d_finance.expense_cat_03_eau')
        cat_vps = self.env.ref('alter3d_finance.expense_cat_12_logiciels_vps')
        self.assertEqual(cat_kra.default_spread_months, '12')
        self.assertEqual(cat_sonelgaz.default_spread_months, '3')
        self.assertEqual(cat_eau.default_spread_months, '3')
        self.assertEqual(cat_vps.default_spread_months, '1')

        with self.assertRaises(AccessError):
            sales_env['alter3d.expense.category'].browse(cat_kra.id).write({'name': 'Tampered'})

        # 2. Onchange & 12-month Kra smoothing + custody journal flexibility ONLY when category_id is set
        draft_onchange = finance_env['alter3d.petty.cash.expense'].with_company(company).new({
            'company_id': company.id,
            'category_id': cat_kra.id,
            'amount': 360000.0,
        })
        draft_onchange._onchange_category_id()
        self.assertEqual(draft_onchange.spread_months, '12')
        self.assertTrue(draft_onchange.description)
        self.assertTrue(draft_onchange.expense_account_id)

        bank_journal = company._alter3d_custody_journal('bank')
        # Uncategorized petty cash STILL strictly rejects non-petty_cash custody journals!
        uncat_bank = self._expense(company, 1000.0, user=self.finance_a, journal_id=bank_journal.id)
        with self.assertRaises(ValidationError):
            uncat_bank.action_post()

        # Categorized annual Kra (360,000 DA / 12 = 30,000.00 DA/month) posts cleanly from Bank via Owner
        valid_png_b64 = base64.b64encode(
            b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde'
        ).decode('ascii')
        kra_exp = owner_env['alter3d.petty.cash.expense'].with_company(company).create({
            'company_id': company.id,
            'category_id': cat_kra.id,
            'journal_id': bank_journal.id,
            'amount': 360000.0,
            'receipt_photo': valid_png_b64,
            'receipt_photo_filename': 'quittance_loyer_annuel.png',
        })
        self.assertEqual(kra_exp.spread_months, '12')
        self.assertAlmostEqual(kra_exp.monthly_smoothed_amount_dzd, 30000.0, places=2)
        self.assertTrue(kra_exp.receipt_attachment_id)
        att_sudo = kra_exp.receipt_attachment_id.sudo()
        self.assertFalse(att_sudo.public)
        self.assertFalse(att_sudo.access_token)
        self.assertEqual(att_sudo.company_id.id, company.id)
        self.assertEqual(att_sudo.mimetype, 'image/png')

        kra_exp.action_post()
        self.assertEqual(kra_exp.state, 'posted')
        self.assertEqual(kra_exp.move_id.journal_id.id, bank_journal.id)

        # 3. Receipt magic-byte validation strictly rejects SVG, HTML/JS, PDF /JavaScript, and attachment forgery
        bad_payloads = [
            (base64.b64encode(b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>').decode('ascii'), 'scan.png'),
            (valid_png_b64, 'evil.svg'),
            (base64.b64encode(b'<!DOCTYPE html><html><body><script>evil()</script></body></html>').decode('ascii'), 'recu.jpg'),
            (base64.b64encode(b'%PDF-1.4\n1 0 obj << /S /JavaScript /JS (app.alert(1)) >> endobj\n').decode('ascii'), 'facture.pdf'),
            (base64.b64encode(b'plain text not an image').decode('ascii'), 'note.jpg'),
        ]
        for bad_b64, bad_name in bad_payloads:
            with self.assertRaises(ValidationError):
                finance_env['alter3d.petty.cash.expense'].with_company(company).create({
                    'company_id': company.id,
                    'category_id': cat_vps.id,
                    'amount': 2500.0,
                    'receipt_photo': bad_b64,
                    'receipt_photo_filename': bad_name,
                })

        with self.assertRaises(AccessError):
            finance_env['alter3d.petty.cash.expense'].with_company(company).create({
                'company_id': company.id,
                'category_id': cat_vps.id,
                'amount': 2500.0,
                'receipt_attachment_id': att_sudo.id,
            })

        # 4. 3-Caisse policy defaults, Owner-only guard, and range constraints on res.company
        self.assertAlmostEqual(company.alter3d_caisse2_reinvest_pct, 35.0, places=2)
        self.assertAlmostEqual(company.alter3d_caisse3_dividends_pct, 65.0, places=2)
        with self.assertRaises(AccessError):
            company.with_user(self.finance_a).write({'alter3d_caisse2_reinvest_pct': 20.0})
        with self.assertRaises(ValidationError):
            company.with_user(self.owner_a).write({'alter3d_caisse2_reinvest_pct': 120.0})
        company.with_user(self.owner_a).write({'alter3d_caisse2_reinvest_pct': 40.0})
        self.assertAlmostEqual(company.alter3d_caisse3_dividends_pct, 60.0, places=2)

        # 5. Purchase Order Bon de Réception & PDF download actions
        storable = owner_env['product.product'].with_company(company).create({
            'name': 'P34 Storable Resin Bottle',
            'type': 'consu',
            'is_storable': True,
            'alter3d_catalog_type': 'spare_part',
            'company_id': company.id,
            'list_price': 8000.0,
            'standard_price': 4500.0,
            'taxes_id': [Command.clear()],
            'supplier_taxes_id': [Command.clear()],
        })
        supplier = self._supplier(company, name='P34 Storable Supplier')
        po = self._env_for(self.purchasing_a, company)['purchase.order'].with_company(company).create({
            'partner_id': supplier.id,
            'company_id': company.id,
            'order_line': [Command.create({
                'product_id': storable.id,
                'name': 'Resin Bottle',
                'product_qty': 2.0,
                'price_unit': 4500.0,
                'tax_ids': [Command.clear()],
            })],
        })
        pdf_act_draft = po.action_download_po_pdf()
        self.assertEqual(pdf_act_draft.get('type'), 'ir.actions.report')
        po.button_confirm()
        self.assertGreaterEqual(po.alter3d_reception_count, 1)
        rec_act = po.action_view_bon_reception()
        self.assertEqual(rec_act.get('res_model'), 'stock.picking')
        pdf_act_conf = po.action_download_po_pdf()
        self.assertEqual(pdf_act_conf.get('type'), 'ir.actions.report')


@tagged('post_install', '-at_install')
class TestSecAuditTimbreAndReceipts(Alter3dFinanceCommon):
    """SEC-M3 statutory timbre cap and SEC-N2 active-content scan of PDF receipt streams."""

    def test_m3_timbre_is_capped_at_the_statutory_maximum(self):
        self.assertEqual(compute_timbre(100000.01), 2002.0)
        self.assertEqual(compute_timbre(500000), 10000.0)
        self.assertEqual(compute_timbre(600000), 10000.0)
        self.assertEqual(compute_timbre(1_000_000), 10000.0)
        self.assertEqual(compute_timbre(600000, maximum=None), 12000.0)
        self.company_a.sudo().write({'alter3d_fiscal_mode': 'official_reel', 'alter3d_timbre_enabled': True})
        self.assertEqual(self.company_a._alter3d_timbre_amount(1_000_000), 10000.0)

    @staticmethod
    def _pdf(body, stream=None, filters='/FlateDecode', subtype=''):
        parts = [b'%PDF-1.4\n']
        if body:
            parts.append(body + b'\n')
        if stream is not None:
            parts.append(
                b'2 0 obj\n<< /Length %d /Filter %s %s >>\nstream\n' % (len(stream), filters.encode(), subtype.encode())
                + stream + b'\nendstream\nendobj\n'
            )
        parts.append(b'%%EOF')
        return b''.join(parts)

    def _check(self, pdf):
        return _validate_receipt_photo_bytes(self.env, base64.b64encode(pdf), 'recu.pdf')

    def test_n2_pdf_receipts_refuse_active_content_even_inside_flate_streams(self):
        clean = self._pdf(b'1 0 obj\n<< /Type /Catalog >>\nendobj', zlib.compress(b'BT /F1 12 Tf (Facture 0042) Tj ET'))
        self.assertEqual(self._check(clean)[1], 'application/pdf')

        hidden_js = self._pdf(b'1 0 obj\n<< /Type /Catalog >>\nendobj', zlib.compress(b'<< /S /JavaScript /JS (app.alert(1)) >>'))
        hidden_open_action = self._pdf(b'1 0 obj\n<< /Type /Catalog >>\nendobj', zlib.compress(b'<< /OpenAction 3 0 R >>'))
        raw_open_action = self._pdf(b'1 0 obj\n<< /Type /Catalog /OpenAction << /S /Launch /F (cmd.exe) >> >>\nendobj')
        escaped_js = self._pdf(b'1 0 obj\n<< /S /Java#53cript /J#53 (x) >>\nendobj')
        embedded = self._pdf(b'1 0 obj\n<< /Names << /EmbeddedFiles 4 0 R >> >>\nendobj')
        for label, pdf in (
            ('flate /JavaScript', hidden_js),
            ('flate /OpenAction', hidden_open_action),
            ('raw /OpenAction + /Launch', raw_open_action),
            ('#xx-escaped /JavaScript', escaped_js),
            ('/EmbeddedFiles', embedded),
        ):
            with self.assertRaises(ValidationError, msg=label):
                self._check(pdf)

    def test_n2_pdf_receipts_refuse_bombs_corrupt_and_unscannable_streams(self):
        bomb = self._pdf(b'', zlib.compress(b'\x00' * (MAX_PDF_SCAN_BYTES + 1024 * 1024)))
        self.assertLess(len(bomb), 200 * 1024)
        corrupt = self._pdf(b'', b'this is not a zlib stream at all')
        crypt = self._pdf(b'', b'secret', filters='[/Crypt /FlateDecode]')
        for label, pdf in (('zip bomb', bomb), ('corrupt flate', corrupt), ('/Crypt filter', crypt)):
            with self.assertRaises(ValidationError, msg=label):
                self._check(pdf)

    def test_n2_flate_image_streams_are_not_scanned_as_pdf_syntax(self):
        scanned_image = self._pdf(b'', zlib.compress(b'\x01' * 4096), subtype='/Subtype /Image')
        self.assertEqual(self._check(scanned_image)[1], 'application/pdf')
