from odoo import Command, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from odoo.addons.alter3d_security.models.alter3d_security_settings import _WORKFLOW_TOKEN

_SETTLEMENT_TO_CUSTODY = (
    ('bank', 'Bank'),
    ('ccp', 'CCP'),
    ('baridimob', 'BaridiMob'),
    ('cash_main', 'Cash'),
)


class Alter3dIntercompanyEntry(models.Model):
    """R-12: two clean buttons (loan, matching bill/invoice) with balanced books on both companies."""

    _name = 'alter3d.intercompany.entry'
    _description = 'ALTER3D Inter-Company Entry'
    _inherit = ['alter3d.guarded.workflow.mixin', 'alter3d.company.validator.mixin', 'mail.thread']
    _check_company_auto = True
    _order = 'date desc, id desc'

    _alter3d_company_excluded_fields = frozenset({
        'company_id',
        'counterparty_company_id',
        'counter_move_id',
        'create_uid',
        'write_uid',
        'message_ids',
        'message_follower_ids',
        'message_partner_ids',
        'message_main_attachment_id',
        'activity_ids',
        'website_message_ids',
        'rating_ids',
        'approved_by',
    })

    name = fields.Char(string='Reference', required=True, copy=False, default='New', readonly=True)
    company_id = fields.Many2one(
        'res.company', string='Lender / Seller Company', required=True, index=True, ondelete='restrict',
        default=lambda self: self.env.company,
    )
    counterparty_company_id = fields.Many2one(
        'res.company', string='Borrower / Buyer Company', required=True, index=True, ondelete='restrict',
    )
    currency_id = fields.Many2one(related='company_id.currency_id', store=True, string='Currency')
    kind = fields.Selection(
        selection=[('loan', 'Loan'), ('service', 'Service'), ('goods', 'Goods')],
        string='Classification', required=True, default='loan',
    )
    settlement_method = fields.Selection(
        selection=_SETTLEMENT_TO_CUSTODY, string='Settlement Journal', required=True, default='bank',
    )
    amount = fields.Monetary(string='Amount', currency_field='currency_id', required=True)
    date = fields.Date(string='Date', required=True, default=fields.Date.context_today)
    description = fields.Char(string='Description', required=True)
    state = fields.Selection(
        selection=[('draft', 'Draft'), ('posted', 'Posted'), ('cancelled', 'Cancelled')],
        string='State', required=True, default='draft', readonly=True, tracking=True,
    )
    approved_by = fields.Many2one('res.users', string='Posted By', readonly=True, copy=False, ondelete='restrict')
    approved_at = fields.Datetime(string='Posted At', readonly=True, copy=False)
    move_id = fields.Many2one(
        'account.move', string='Lender / Seller Entry', readonly=True, copy=False, ondelete='restrict',
    )
    counter_move_id = fields.Many2one(
        'account.move', string='Borrower / Buyer Entry', readonly=True, copy=False, ondelete='restrict',
    )

    _amount_positive = models.Constraint('CHECK (amount > 0)', 'Inter-company amount must be strictly positive.')
    _distinct_companies = models.Constraint(
        'CHECK (company_id <> counterparty_company_id)', 'Inter-company parties must be two different companies.',
    )

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = seq.next_by_code('alter3d.intercompany.entry') or 'ICO/NEW'
            if {'move_id', 'counter_move_id'} & set(vals):
                raise AccessError(_('Linked entries are set only by the inter-company buttons.'))
            company_id = vals.get('company_id') or self.env.company.id
            if company_id == vals.get('counterparty_company_id'):
                raise ValidationError(_('Inter-company parties must be two different companies.'))
        return super().create(vals_list)

    def write(self, vals):
        if {'move_id', 'counter_move_id'} & set(vals):
            raise AccessError(_('Linked entries are set only by the inter-company buttons.'))
        return super().write(vals)

    # ------------------------------------------------------------------
    # Shared guards
    # ------------------------------------------------------------------
    @api.private
    def _alter3d_prepare_both_sides(self):
        """Lock the row, re-read its state and verify the Owner controls both companies."""
        self.ensure_one()
        self.env.cr.execute(
            'SELECT state FROM alter3d_intercompany_entry WHERE id = %s FOR UPDATE', (self.id,),
        )
        self.invalidate_recordset(['state'])
        if self.state != 'draft':
            raise ValidationError(_('This inter-company entry has already been processed.'))
        settings = self.env['alter3d.security.settings']
        settings._assert_operational_owner(self.company_id)
        settings._assert_operational_owner(self.counterparty_company_id)
        for company in (self.company_id, self.counterparty_company_id):
            if not company.sudo().currency_id == self.currency_id:
                raise ValidationError(_('Both companies must use the same currency.'))

    @api.private
    def _alter3d_account(self, company, xmlid):
        account = company._alter3d_chart_ref(xmlid)
        if not account:
            raise ValidationError(_('Chart account %(xmlid)s is missing for %(company)s.') % {
                'xmlid': xmlid, 'company': company.name,
            })
        return account

    @api.private
    def _alter3d_create_move(self, company, vals):
        move = self.env['account.move'].with_company(company).create(vals)
        move.action_post()
        return move

    @api.private
    def _alter3d_finish(self, move, counter_move, event_code, summary):
        self._write_guarded({
            'state': 'posted',
            'approved_by': self.env.user.id,
            'approved_at': fields.Datetime.now(),
            'move_id': move.id,
            'counter_move_id': counter_move.id,
        }, _token=_WORKFLOW_TOKEN)
        for company in (self.company_id, self.counterparty_company_id):
            self.env['alter3d.audit.log'].log_event(
                company=company,
                event_code=event_code,
                summary=summary,
                res_model=self._name,
                res_id=self.id,
                details={
                    'reference': self.name,
                    'kind': self.kind,
                    'amount': float(self.amount),
                    'lender_seller_company': self.company_id.id,
                    'borrower_buyer_company': self.counterparty_company_id.id,
                    'move_id': move.id,
                    'counter_move_id': counter_move.id,
                },
            )

    # ------------------------------------------------------------------
    # Button 1: Record Inter-Company Loan
    # ------------------------------------------------------------------
    def action_record_loan(self):
        for rec in self:
            if rec.kind != 'loan':
                raise ValidationError(_('Use the matching bill/invoice button for services and goods.'))
            rec._alter3d_prepare_both_sides()
            lender, borrower = rec.company_id, rec.counterparty_company_id
            lender_journal = lender._alter3d_custody_journal(rec.settlement_method)
            borrower_journal = borrower._alter3d_custody_journal(rec.settlement_method)
            receivable = rec._alter3d_account(lender, 'l10n_dz_451')
            payable = rec._alter3d_account(borrower, 'l10n_dz_467')
            lender_partner = lender.partner_id.id
            borrower_partner = borrower.partner_id.id
            move = rec._alter3d_create_move(lender, {
                'move_type': 'entry',
                'journal_id': lender_journal.id,
                'date': rec.date,
                'ref': rec.name,
                'line_ids': [
                    Command.create({
                        'name': rec.description, 'account_id': receivable.id,
                        'partner_id': borrower_partner, 'debit': rec.amount, 'credit': 0.0,
                    }),
                    Command.create({
                        'name': rec.description, 'account_id': lender_journal.default_account_id.id,
                        'partner_id': borrower_partner, 'debit': 0.0, 'credit': rec.amount,
                    }),
                ],
            })
            counter_move = rec._alter3d_create_move(borrower, {
                'move_type': 'entry',
                'journal_id': borrower_journal.id,
                'date': rec.date,
                'ref': rec.name,
                'line_ids': [
                    Command.create({
                        'name': rec.description, 'account_id': borrower_journal.default_account_id.id,
                        'partner_id': lender_partner, 'debit': rec.amount, 'credit': 0.0,
                    }),
                    Command.create({
                        'name': rec.description, 'account_id': payable.id,
                        'partner_id': lender_partner, 'debit': 0.0, 'credit': rec.amount,
                    }),
                ],
            })
            rec._alter3d_finish(move, counter_move, 'INTERCOMPANY_LOAN_RECORDED', 'Inter-company loan recorded')
        return True

    # ------------------------------------------------------------------
    # Button 2: Auto-Generate Matching Bill/Invoice
    # ------------------------------------------------------------------
    def action_generate_matching_bill(self):
        for rec in self:
            if rec.kind not in ('service', 'goods'):
                raise ValidationError(_('Use the loan button for inter-company loans.'))
            rec._alter3d_prepare_both_sides()
            seller, buyer = rec.company_id, rec.counterparty_company_id
            income = seller.sudo().income_account_id or rec._alter3d_account(seller, 'l10n_dz_700')
            expense = buyer.sudo().expense_account_id or rec._alter3d_account(buyer, 'l10n_dz_600')
            invoice_vals = {
                'move_type': 'out_invoice',
                'partner_id': buyer.partner_id.id,
                'invoice_date': rec.date,
                'ref': rec.name,
                'invoice_origin': rec.name,
                'alter3d_doc_mode': 'bon_simplifie',
                'invoice_line_ids': [Command.create({
                    'name': rec.description, 'quantity': 1.0, 'price_unit': rec.amount,
                    'account_id': income.id, 'tax_ids': [Command.clear()],
                })],
            }
            bill_vals = {
                'move_type': 'in_invoice',
                'partner_id': seller.partner_id.id,
                'invoice_date': rec.date,
                'date': rec.date,
                'ref': rec.name,
                'invoice_origin': rec.name,
                'invoice_line_ids': [Command.create({
                    'name': rec.description, 'quantity': 1.0, 'price_unit': rec.amount,
                    'account_id': expense.id, 'tax_ids': [Command.clear()],
                })],
            }
            invoice = rec._alter3d_create_move(seller, invoice_vals)
            bill = rec._alter3d_create_move(buyer, bill_vals)
            rec._alter3d_finish(invoice, bill, 'INTERCOMPANY_BILL_GENERATED', 'Inter-company matching bill/invoice generated')
        return True

    def action_cancel(self):
        settings = self.env['alter3d.security.settings']
        for rec in self:
            if rec.state != 'draft':
                raise ValidationError(_('Posted inter-company entries are reversed in accounting, never cancelled.'))
            settings._assert_operational_owner(rec.company_id)
            rec._write_guarded({'state': 'cancelled'}, _token=_WORKFLOW_TOKEN)
        return True
