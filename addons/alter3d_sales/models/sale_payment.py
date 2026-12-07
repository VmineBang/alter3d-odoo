from odoo import Command, _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from odoo.addons.alter3d_security.models.alter3d_security_settings import (
    Alter3dGuardedWorkflowMixin,
    _WORKFLOW_TOKEN,
)

_VOID_REASON_MIN_CHARS = 5
_METHOD_TO_CUSTODY = {
    'cash': 'cash_main',
    'ccp': 'ccp',
    'baridimob': 'baridimob',
    'bank': 'bank',
    'courier_cod': 'bank',
}


class Alter3dSalePayment(models.Model):
    """R-14: payments, deposits and advances recorded as pending and verified by an Operational Owner in 1 click."""

    _name = 'alter3d.sale.payment'
    _description = 'ALTER3D Sale Payment / Deposit Receipt'
    _inherit = ['alter3d.guarded.workflow.mixin', 'alter3d.company.validator.mixin', 'mail.thread']
    _check_company_auto = True
    _order = 'date desc, id desc'
    _alter3d_guarded_fields = ('state', 'approved_by', 'approved_at', 'void_reason', 'voided_by', 'voided_at')

    name = fields.Char(string='Receipt No.', required=True, copy=False, default='New', readonly=True)
    order_id = fields.Many2one(
        'sale.order', string='Sales Order / Quote', required=True, index=True, ondelete='restrict', check_company=True,
    )
    company_id = fields.Many2one(related='order_id.company_id', store=True, index=True)
    partner_id = fields.Many2one(related='order_id.partner_id', store=True, string='Customer')
    currency_id = fields.Many2one(related='order_id.currency_id', store=True)
    kind = fields.Selection(
        selection=[('deposit', 'Deposit'), ('advance', 'Advance'), ('balance', 'Balance / Full Payment')],
        string='Kind', required=True, default='deposit',
    )
    method = fields.Selection(
        selection=[
            ('cash', 'Cash'),
            ('ccp', 'CCP'),
            ('baridimob', 'BaridiMob'),
            ('bank', 'Bank Transfer'),
            ('courier_cod', 'Yalidine / Livraison COD'),
        ],
        string='Method', required=True, default='cash',
    )
    amount = fields.Monetary(string='Amount', currency_field='currency_id', required=True)
    courier_expected_dzd = fields.Monetary(
        string='Expected Courier COD (DA)', currency_field='currency_id', readonly=True, copy=False,
    )
    courier_collected_dzd = fields.Monetary(
        string='Collected by Courier (DA)', currency_field='currency_id', readonly=True, copy=False,
    )
    reference = fields.Char(string='Slip / Transfer Reference')
    date = fields.Date(string='Date', required=True, default=fields.Date.context_today)
    notes = fields.Text(string='Notes')
    state = fields.Selection(
        selection=[
            ('draft', 'Pending Verification'),
            ('verified', 'Verified'),
            ('rejected', 'Rejected'),
            ('cancelled', 'Annulé'),
        ],
        string='State', required=True, default='draft', readonly=True, tracking=True,
    )
    approved_by = fields.Many2one('res.users', string='Verified By', readonly=True, copy=False, ondelete='restrict')
    approved_at = fields.Datetime(string='Verified At', readonly=True, copy=False)
    move_id = fields.Many2one('account.move', string='Journal Entry', readonly=True, copy=False, ondelete='restrict')
    void_reason = fields.Char(string='Motif d’annulation', readonly=True, copy=False)
    voided_by = fields.Many2one('res.users', string='Annulé par', readonly=True, copy=False, ondelete='restrict')
    voided_at = fields.Datetime(string='Annulé le', readonly=True, copy=False)

    _amount_positive = models.Constraint('CHECK (amount > 0)', 'The payment amount must be strictly positive.')

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if {'void_reason', 'voided_by', 'voided_at'} & set(vals):
                raise AccessError(_('Le motif d’annulation est posé uniquement par l’annulation du reçu.'))
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = seq.next_by_code('alter3d.sale.payment') or 'PAY/NEW'
            if 'move_id' in vals:
                raise AccessError(_('The journal entry is set only when the Owner verifies the payment.'))
            order = self.env['sale.order'].browse(vals.get('order_id'))
            if order and order.state == 'cancel':
                raise ValidationError(_('Payments cannot be recorded on a cancelled quotation.'))
        return super().create(vals_list)

    def write(self, vals):
        if 'move_id' in vals:
            raise AccessError(_('The journal entry is set only when the Owner verifies the payment.'))
        return super().write(vals)

    def unlink(self):
        self.check_access('unlink')
        for rec in self:
            if rec.sudo().name and rec.sudo().name != 'New':
                raise UserError(_(
                    'Suppression interdite : un reçu de paiement numéroté (%s) ne peut jamais être supprimé. '
                    'Utilisez « Annuler le reçu » (Propriétaire) pour conserver la trace d’audit.'
                ) % rec.sudo().name)
        return super(Alter3dGuardedWorkflowMixin, self).unlink()

    @api.private
    def _alter3d_receivable_account(self):
        self.ensure_one()
        company = self.company_id
        if self.kind in ('deposit', 'advance'):
            return company._alter3d_advance_account(create=True)
        partner = self.partner_id.commercial_partner_id.sudo().with_company(company)
        return partner.property_account_receivable_id

    def action_owner_verify(self):
        """1-click Owner verification: posts Dr custody liquidity / Cr customer account, never twice."""
        settings = self.env['alter3d.security.settings']
        for pay in self:
            settings._assert_operational_owner(pay.company_id)
            self.env.cr.execute('SELECT state FROM alter3d_sale_payment WHERE id = %s FOR UPDATE', (pay.id,))
            pay.invalidate_recordset(['state'])
            if pay.state != 'draft':
                raise ValidationError(_('Only pending payments can be verified.'))
            order = pay.order_id
            if order.state == 'cancel':
                raise ValidationError(_('The quotation is cancelled.'))
            already = sum(order.sudo().alter3d_payment_ids.filtered(lambda p: p.state == 'verified').mapped('amount'))
            if pay.currency_id.compare_amounts(already + pay.amount, order.amount_total) > 0:
                raise ValidationError(_('Verified payments cannot exceed the order total.'))
            journal = pay.company_id._alter3d_custody_journal(_METHOD_TO_CUSTODY[pay.method])
            receivable = pay._alter3d_receivable_account()
            if not receivable:
                raise ValidationError(_('No customer receivable account is configured for this company.'))
            partner_id = pay.partner_id.commercial_partner_id.id
            comp_curr = pay.company_id.currency_id
            pay_curr = pay.currency_id or comp_curr
            pay_date = pay.date or fields.Date.context_today(pay)
            company_amount = pay_curr._convert(pay.amount, comp_curr, pay.company_id, pay_date)
            if comp_curr.compare_amounts(company_amount, 0.0) <= 0:
                raise ValidationError(_('Converted payment amount in company currency must be strictly positive.'))
            debit_line_vals = {
                'name': pay.name,
                'account_id': journal.default_account_id.id,
                'partner_id': partner_id,
                'debit': company_amount,
                'credit': 0.0,
            }
            credit_line_vals = {
                'name': pay.name,
                'account_id': receivable.id,
                'partner_id': partner_id,
                'debit': 0.0,
                'credit': company_amount,
            }
            if pay_curr != comp_curr:
                foreign_amt = pay_curr.round(pay.amount)
                debit_line_vals.update({
                    'currency_id': pay_curr.id,
                    'amount_currency': foreign_amt,
                })
                credit_line_vals.update({
                    'currency_id': pay_curr.id,
                    'amount_currency': -foreign_amt,
                })
            move = self.env['account.move'].with_company(pay.company_id).create({
                'move_type': 'entry',
                'journal_id': journal.id,
                'date': pay_date,
                'ref': '%s / %s' % (pay.name, order.name),
                'line_ids': [
                    Command.create(debit_line_vals),
                    Command.create(credit_line_vals),
                ],
            })
            move.action_post()
            pay._write_guarded({
                'state': 'verified',
                'approved_by': self.env.user.id,
                'approved_at': fields.Datetime.now(),
                'move_id': move.id,
            }, _token=_WORKFLOW_TOKEN)
            self.env['alter3d.audit.log'].log_event(
                company=pay.company_id,
                event_code='SALE_PAYMENT_VERIFIED',
                summary='Sale payment verified by Operational Owner',
                res_model=pay._name,
                res_id=pay.id,
                details={
                    'receipt': pay.name, 'order': order.name, 'method': pay.method,
                    'kind': pay.kind, 'amount': float(pay.amount), 'move_id': move.id,
                },
            )
            order.invalidate_recordset(['alter3d_paid_amount', 'alter3d_balance_due'])
            order.sudo()._compute_alter3d_payment_status_badge()
            if 'alter3d.bon.livraison' in self.env and float(order.sudo().alter3d_balance_due or 0.0) <= 0.009:
                bls = self.env['alter3d.bon.livraison'].sudo().search([
                    ('sale_order_id', '=', order.id),
                    ('state', '!=', 'cancelled'),
                ])
                if bls:
                    bls._mark_cod_remitted_paid()
        return True

    def action_owner_void(self, reason=None):
        """Owner voids a pending receipt: the numbered row stays, flagged Annulé, with a reason and an audit line."""
        settings = self.env['alter3d.security.settings']
        if reason is None:
            self.ensure_one()
            settings._assert_operational_owner(self.company_id)
            return {
                'type': 'ir.actions.act_window',
                'name': _('Annuler le reçu'),
                'res_model': 'alter3d.sale.payment.void.wizard',
                'view_mode': 'form',
                'target': 'new',
                'context': {'default_payment_id': self.id},
            }
        clean_reason = (reason or '').strip()
        if len(clean_reason) < _VOID_REASON_MIN_CHARS:
            raise ValidationError(_('Indiquez un motif d’annulation d’au moins %d caractères.') % _VOID_REASON_MIN_CHARS)
        for pay in self:
            settings._assert_operational_owner(pay.company_id)
            self.env.cr.execute('SELECT state FROM alter3d_sale_payment WHERE id = %s FOR UPDATE', (pay.id,))
            pay.invalidate_recordset(['state', 'move_id'])
            if pay.state != 'draft' or pay.move_id:
                raise ValidationError(_(
                    'Seul un reçu en attente et sans écriture comptable peut être annulé : '
                    'un paiement vérifié se corrige par une écriture d’annulation comptable.'
                ))
            pay._write_guarded({
                'state': 'cancelled',
                'void_reason': clean_reason,
                'voided_by': self.env.user.id,
                'voided_at': fields.Datetime.now(),
            }, _token=_WORKFLOW_TOKEN)
            self.env['alter3d.audit.log'].log_event(
                company=pay.company_id,
                event_code='SALE_PAYMENT_VOIDED',
                summary='Sale payment receipt voided by Operational Owner',
                res_model=pay._name,
                res_id=pay.id,
                details={'receipt': pay.name, 'order': pay.order_id.name, 'amount': float(pay.amount), 'reason': clean_reason},
            )
        return True

    def action_owner_reject(self):
        settings = self.env['alter3d.security.settings']
        for pay in self:
            settings._assert_operational_owner(pay.company_id)
            if isinstance(pay.id, int):
                self.env.cr.execute(
                    f'SELECT state FROM {pay._table} WHERE id = %s FOR UPDATE',
                    (pay.id,),
                )
                pay.invalidate_recordset(['state'])
            if pay.state != 'draft':
                raise ValidationError(_('Only pending payments can be rejected.'))
            pay._write_guarded({'state': 'rejected'}, _token=_WORKFLOW_TOKEN)
            self.env['alter3d.audit.log'].log_event(
                company=pay.company_id,
                event_code='SALE_PAYMENT_REJECTED',
                summary='Sale payment rejected by Operational Owner',
                res_model=pay._name,
                res_id=pay.id,
                details={'receipt': pay.name, 'amount': float(pay.amount)},
            )
        return True


class Alter3dSalePaymentVoidWizard(models.TransientModel):
    _name = 'alter3d.sale.payment.void.wizard'
    _description = 'ALTER3D Sale Payment Void Reason'

    payment_id = fields.Many2one('alter3d.sale.payment', string='Reçu', required=True, ondelete='cascade')
    reason = fields.Char(string='Motif d’annulation', required=True)

    def action_confirm_void(self):
        self.ensure_one()
        self.payment_id.action_owner_void(reason=self.reason)
        return {'type': 'ir.actions.act_window_close'}
