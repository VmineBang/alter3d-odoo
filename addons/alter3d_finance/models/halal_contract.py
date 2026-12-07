from dateutil.relativedelta import relativedelta

from odoo import Command, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from odoo.addons.alter3d_security.models.alter3d_security_settings import _WORKFLOW_TOKEN

_PAYMENT_TOKEN = object()


class Alter3dHalalContract(models.Model):
    """LEGAL-01: Murabaha and Ijara Mountahiya Bittamlik schedules with zero Riba (no interest, no penalties)."""

    _name = 'alter3d.halal.contract'
    _description = 'ALTER3D Halal Financing Contract'
    _inherit = ['alter3d.guarded.workflow.mixin', 'alter3d.company.validator.mixin', 'mail.thread']
    _check_company_auto = True
    _order = 'id desc'

    name = fields.Char(string='Reference', required=True, copy=False, default='New', readonly=True)
    company_id = fields.Many2one(
        'res.company', string='Company', required=True, index=True, ondelete='restrict',
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one(related='company_id.currency_id', store=True, string='Currency')
    contract_type = fields.Selection(
        selection=[
            ('murabaha', 'Murabaha (cost + fixed disclosed markup)'),
            ('ijara', 'Ijara Mountahiya Bittamlik (lease-to-own)'),
        ],
        string='Contract Type', required=True, default='murabaha',
    )
    vendor_id = fields.Many2one('res.partner', string='Vendor / Financier', check_company=True, ondelete='restrict')
    asset_description = fields.Char(string='Asset', required=True)
    vendor_cost = fields.Monetary(string='Disclosed Vendor Cost', currency_field='currency_id', required=True)
    markup_amount = fields.Monetary(
        string='Fixed Markup / Margin', currency_field='currency_id', required=True, default=0.0,
        help='Fixed at signing and disclosed; it never changes with time or delay.',
    )
    transfer_price = fields.Monetary(
        string='Ownership Transfer Price (Ijara)', currency_field='currency_id', default=0.0,
    )
    riba_rate = fields.Float(
        string='Riba / Interest Rate (%)', default=0.0, readonly=True, copy=False,
        help='Always 0. Interest (Riba) is forbidden by LEGAL-01.',
    )
    total_payable = fields.Monetary(
        string='Total Payable', currency_field='currency_id', compute='_compute_total_payable', store=True,
    )
    installment_count = fields.Integer(string='Number of Installments', required=True, default=12)
    first_due_date = fields.Date(string='First Due Date', required=True, default=fields.Date.context_today)
    state = fields.Selection(
        selection=[('draft', 'Draft'), ('active', 'Active'), ('closed', 'Closed'), ('cancelled', 'Cancelled')],
        string='State', required=True, default='draft', readonly=True, tracking=True,
    )
    approved_by = fields.Many2one('res.users', string='Activated By', readonly=True, copy=False, ondelete='restrict')
    approved_at = fields.Datetime(string='Activated At', readonly=True, copy=False)
    line_ids = fields.One2many('alter3d.halal.contract.line', 'contract_id', string='Schedule', copy=False)
    paid_total = fields.Monetary(string='Paid', currency_field='currency_id', compute='_compute_paid_total')

    _vendor_cost_positive = models.Constraint('CHECK (vendor_cost > 0)', 'Disclosed vendor cost must be positive.')
    _markup_non_negative = models.Constraint('CHECK (markup_amount >= 0)', 'Markup cannot be negative.')
    _transfer_non_negative = models.Constraint('CHECK (transfer_price >= 0)', 'Transfer price cannot be negative.')
    _riba_zero = models.Constraint('CHECK (riba_rate = 0)', 'Riba (interest) is forbidden: the rate must be 0.')
    _installments_positive = models.Constraint('CHECK (installment_count > 0)', 'At least one installment is required.')

    @api.depends('vendor_cost', 'markup_amount')
    def _compute_total_payable(self):
        for rec in self:
            rec.total_payable = rec.vendor_cost + rec.markup_amount

    @api.depends('line_ids.paid_amount')
    def _compute_paid_total(self):
        for rec in self:
            rec.paid_total = sum(rec.line_ids.mapped('paid_amount'))

    @api.constrains('contract_type', 'transfer_price', 'vendor_cost', 'markup_amount')
    def _check_contract_rules(self):
        for rec in self:
            if rec.contract_type == 'murabaha' and rec.transfer_price:
                raise ValidationError(_('A Murabaha has no separate ownership transfer price.'))
            if rec.transfer_price > rec.total_payable:
                raise ValidationError(_('The transfer price cannot exceed the total payable.'))

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if vals.get('riba_rate'):
                raise ValidationError(_('Riba (interest) is forbidden: the rate must be 0.'))
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = seq.next_by_code('alter3d.halal.contract') or 'HAL/NEW'
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('riba_rate'):
            raise ValidationError(_('Riba (interest) is forbidden: the rate must be 0.'))
        return super().write(vals)

    # ------------------------------------------------------------------
    # Schedule
    # ------------------------------------------------------------------
    def action_generate_schedule(self):
        for rec in self:
            if rec.state != 'draft':
                raise ValidationError(_('The schedule can only be generated on a draft contract.'))
            rental_total = rec.total_payable - rec.transfer_price
            count = rec.installment_count
            base = rec.currency_id.round(rental_total / count) if count else 0.0
            commands = [Command.clear()]
            allocated = 0.0
            for idx in range(count):
                amount = base if idx < count - 1 else rec.currency_id.round(rental_total - allocated)
                allocated += amount
                commands.append(Command.create({
                    'sequence': idx + 1,
                    'kind': 'installment',
                    'due_date': rec.first_due_date + relativedelta(months=idx),
                    'amount': amount,
                }))
            if rec.contract_type == 'ijara' and rec.transfer_price:
                commands.append(Command.create({
                    'sequence': count + 1,
                    'kind': 'transfer',
                    'due_date': rec.first_due_date + relativedelta(months=count),
                    'amount': rec.transfer_price,
                }))
            rec.write({'line_ids': commands})
        return True

    @api.private
    def _alter3d_assert_schedule_exact(self):
        for rec in self:
            if not rec.line_ids:
                raise ValidationError(_('Generate the schedule before activating the contract.'))
            total = sum(rec.line_ids.mapped('amount'))
            if rec.currency_id.compare_amounts(total, rec.total_payable) != 0:
                raise ValidationError(_('The schedule must add up exactly to the total payable (no interest, no extras).'))

    def action_activate(self):
        settings = self.env['alter3d.security.settings']
        for rec in self:
            settings._assert_operational_owner(rec.company_id)
            if rec.state != 'draft':
                raise ValidationError(_('Only draft contracts can be activated.'))
            rec._alter3d_assert_schedule_exact()
            rec._write_guarded({
                'state': 'active',
                'approved_by': self.env.user.id,
                'approved_at': fields.Datetime.now(),
            }, _token=_WORKFLOW_TOKEN)
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='HALAL_CONTRACT_ACTIVATED',
                summary='Halal financing contract activated',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'reference': rec.name,
                    'type': rec.contract_type,
                    'vendor_cost': float(rec.vendor_cost),
                    'markup': float(rec.markup_amount),
                    'riba_rate': 0.0,
                },
            )
        return True

    def action_cancel(self):
        settings = self.env['alter3d.security.settings']
        for rec in self:
            settings._assert_operational_owner(rec.company_id)
            if rec.state not in ('draft', 'active') or rec.paid_total:
                raise ValidationError(_('Only draft or unpaid active contracts can be cancelled.'))
            rec._write_guarded({'state': 'cancelled'}, _token=_WORKFLOW_TOKEN)
        return True

    @api.private
    def _alter3d_close_if_paid(self):
        for rec in self:
            if rec.state == 'active' and all(line.state == 'paid' for line in rec.line_ids):
                rec._write_guarded({'state': 'closed'}, _token=_WORKFLOW_TOKEN)


class Alter3dHalalContractLine(models.Model):
    _name = 'alter3d.halal.contract.line'
    _description = 'ALTER3D Halal Contract Schedule Line'
    _inherit = ['alter3d.company.validator.mixin']
    _check_company_auto = True
    _order = 'contract_id, sequence'

    contract_id = fields.Many2one(
        'alter3d.halal.contract', string='Contract', required=True, ondelete='cascade', index=True,
    )
    company_id = fields.Many2one(related='contract_id.company_id', store=True, index=True)
    currency_id = fields.Many2one(related='contract_id.currency_id', store=True)
    sequence = fields.Integer(string='#', default=1)
    kind = fields.Selection(
        selection=[('installment', 'Installment / Rental'), ('transfer', 'Ownership Transfer')],
        required=True, default='installment',
    )
    due_date = fields.Date(string='Due Date', required=True)
    amount = fields.Monetary(string='Amount', currency_field='currency_id', required=True)
    paid_amount = fields.Monetary(string='Paid', currency_field='currency_id', default=0.0, readonly=True)
    paid_date = fields.Date(string='Last Payment Date', readonly=True)
    state = fields.Selection(
        selection=[('due', 'Due'), ('partial', 'Partially Paid'), ('paid', 'Paid')],
        compute='_compute_state', store=True,
    )

    _amount_positive = models.Constraint('CHECK (amount > 0)', 'Schedule amounts must be positive.')

    @api.depends('amount', 'paid_amount')
    def _compute_state(self):
        for line in self:
            if line.paid_amount <= 0:
                line.state = 'due'
            elif line.currency_id.compare_amounts(line.paid_amount, line.amount) >= 0:
                line.state = 'paid'
            else:
                line.state = 'partial'

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            contract = self.env['alter3d.halal.contract'].browse(vals.get('contract_id'))
            if contract and contract.state != 'draft':
                raise AccessError(_('The schedule of an activated contract is immutable.'))
            if vals.get('paid_amount'):
                raise AccessError(_('Payments are recorded only with the payment button.'))
        return super().create(vals_list)

    def write(self, vals):
        if self.env.context.get('alter3d_halal_pay') is not _PAYMENT_TOKEN:
            if any(line.contract_id.state != 'draft' for line in self):
                raise AccessError(_('The schedule of an activated contract is immutable.'))
            if {'paid_amount', 'paid_date'} & set(vals):
                raise AccessError(_('Payments are recorded only with the payment button.'))
        return super().write(vals)

    def unlink(self):
        if any(line.contract_id.state != 'draft' for line in self):
            raise AccessError(_('The schedule of an activated contract is immutable.'))
        return super().unlink()

    def action_register_payment(self, amount=None):
        """Record a payment against the line: no penalty, no interest, never above the remaining amount."""
        user = self.env.user
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_finance')
        ):
            raise AccessError(_('Only Owner or Finance can record Halal contract payments.'))
        for line in self:
            contract = line.contract_id
            if line.company_id.id not in self.env.companies.ids:
                raise AccessError(_('Company is outside your active companies.'))
            if contract.state != 'active':
                raise ValidationError(_('Payments are accepted only on active contracts.'))
            remaining = line.amount - line.paid_amount
            pay = remaining if amount is None else amount
            if pay <= 0 or line.currency_id.compare_amounts(pay, remaining) > 0:
                raise ValidationError(_('The payment must be positive and not exceed the remaining amount.'))
            line.with_context(alter3d_halal_pay=_PAYMENT_TOKEN).write({
                'paid_amount': line.paid_amount + pay,
                'paid_date': fields.Date.context_today(line),
            })
            self.env['alter3d.audit.log'].log_event(
                company=line.company_id,
                event_code='HALAL_PAYMENT_RECORDED',
                summary='Halal contract payment recorded',
                res_model=line._name,
                res_id=line.id,
                details={'contract': contract.name, 'amount': float(pay)},
            )
            contract._alter3d_close_if_paid()
        return True
