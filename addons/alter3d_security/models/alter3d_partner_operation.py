from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .alter3d_security_settings import _WORKFLOW_TOKEN


class Alter3dPartnerOperation(models.Model):
    """P1-03 / R-02: 1-click Partner Operations approved by either Operational Owner (R-01)."""

    _name = 'alter3d.partner.operation'
    _description = 'ALTER3D Partner Operation'
    _inherit = ['alter3d.guarded.workflow.mixin', 'alter3d.company.validator.mixin', 'mail.thread']
    _check_company_auto = True
    _order = 'date desc, id desc'

    name = fields.Char(string='Reference', required=True, copy=False, default='New')
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    partner_user_id = fields.Many2one(
        'res.users',
        string='Partner Login',
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    partner_label = fields.Char(string='Partner / Founder', required=True)
    operation_type = fields.Selection(
        selection=[
            ('capital_contribution', 'Capital Contribution'),
            ('partner_loan', 'Partner Loan'),
            ('loan_repayment', 'Loan Repayment'),
            ('expense_reimbursement', 'Expense Reimbursement'),
            ('salary', 'Salary'),
            ('drawings', 'Drawings'),
            ('profit_distribution', 'Profit Distribution'),
            ('capital_withdrawal', 'Capital Withdrawal'),
            ('other', 'Other'),
        ],
        string='Transaction Type',
        required=True,
        default='partner_loan',
    )
    amount = fields.Monetary(
        string='Amount',
        currency_field='currency_id',
        required=True,
    )
    currency_id = fields.Many2one(
        'res.currency',
        string='Currency',
        required=True,
        default=lambda self: self.env.company.currency_id or self.env.ref('base.DZD'),
    )
    date = fields.Date(string='Date', required=True, default=fields.Date.context_today)
    notes = fields.Text(string='Notes')
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('approved', 'Approved'),
            ('cancelled', 'Cancelled'),
        ],
        string='State',
        required=True,
        default='draft',
        readonly=True,
        tracking=True,
    )
    approved_by = fields.Many2one(
        'res.users',
        string='Approved By',
        readonly=True,
        copy=False,
        check_company=True,
        ondelete='restrict',
    )
    approved_at = fields.Datetime(string='Approved At', readonly=True, copy=False)

    _amount_positive = models.Constraint(
        'CHECK (amount > 0)',
        'Partner operation amount must be strictly positive.',
    )

    @api.constrains('amount', 'company_id', 'currency_id')
    def _check_amount_and_currency(self):
        dzd = self.env.ref('base.DZD', raise_if_not_found=False)
        for rec in self:
            if rec.amount <= 0:
                raise ValidationError(_('Partner operation amount must be strictly positive.'))
            expected_currency = rec.company_id.currency_id or dzd
            if expected_currency and rec.currency_id != expected_currency:
                raise ValidationError(_('Partner operation currency must match the company currency.'))

    @api.onchange('partner_user_id')
    def _onchange_partner_user_id(self):
        if self.partner_user_id and not self.partner_label:
            self.partner_label = self.partner_user_id.name

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if 'amount' in vals and (vals['amount'] is False or vals['amount'] <= 0):
                raise ValidationError(_('Partner operation amount must be strictly positive.'))
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = seq.next_by_code('alter3d.partner.operation') or 'POP/NEW'
            if not vals.get('partner_label') and vals.get('partner_user_id'):
                user = self.env['res.users'].sudo().browse(vals['partner_user_id'])
                vals['partner_label'] = user.name or 'Partner'
        return super().create(vals_list)

    def write(self, vals):
        if 'amount' in vals and (vals['amount'] is False or vals['amount'] <= 0):
            raise ValidationError(_('Partner operation amount must be strictly positive.'))
        return super().write(vals)

    def action_approve(self):
        """R-01 / R-02: 1-click approval by either Operational Owner; leaves shareholding unchanged."""
        settings_model = self.env['alter3d.security.settings']
        for rec in self:
            settings_model._assert_operational_owner(rec.company_id)
            if rec.state != 'draft':
                raise ValidationError(_('Only draft partner operations can be approved.'))
            approved_at = fields.Datetime.now()
            rec._write_guarded(
                {
                    'state': 'approved',
                    'approved_by': self.env.user.id,
                    'approved_at': approved_at,
                },
                _token=_WORKFLOW_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='PARTNER_OP_APPROVED',
                summary='Partner operation approved',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'operation_ref': rec.name,
                    'operation_type': rec.operation_type,
                    'amount': float(rec.amount),
                    'currency': rec.currency_id.name,
                    'partner_label': rec.partner_label,
                    'partner_user_id': rec.partner_user_id.id or False,
                },
            )
        return True

    def action_cancel(self):
        settings_model = self.env['alter3d.security.settings']
        for rec in self:
            if rec.state != 'draft':
                raise ValidationError(_('Only draft partner operations can be cancelled.'))
            try:
                settings_model._assert_operational_owner(rec.company_id)
            except AccessError:
                if rec.create_uid.id != self.env.uid or rec.company_id.id not in self.env.companies.ids:
                    raise
            rec._write_guarded({'state': 'cancelled'}, _token=_WORKFLOW_TOKEN)
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='PARTNER_OP_CANCELLED',
                summary='Draft partner operation cancelled',
                res_model=rec._name,
                res_id=rec.id,
                details={'operation_ref': rec.name, 'operation_type': rec.operation_type},
            )
        return True
