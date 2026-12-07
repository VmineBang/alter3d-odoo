from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from odoo.addons.alter3d_print_engine.models.print_cost_profile import COST_GROUPS_CSV

from .maint_tokens import (
    MAINT_STAFF_GROUPS,
    OWNER_GROUP,
    MANAGER_GROUP,
    PRODUCTION_GROUP,
    REPAIR_LINE_TOKEN,
    REPAIR_TOKEN,
    SALES_GROUP,
    TECHNICIAN_GROUP,
)


REPAIR_STATE_SELECTION = [
    ('draft', 'Intake'),
    ('diagnosed', 'Diagnosed'),
    ('quoted', 'Quote Issued'),
    ('approved', 'Approved'),
    ('in_repair', 'In Repair'),
    ('qc', 'QC Pending'),
    ('ready', 'Ready for Handover'),
    ('delivered', 'Delivered'),
    ('rejected', 'Declined by Customer'),
    ('cancelled', 'Cancelled'),
]

_TICKET_GUARDED_FIELDS = frozenset({
    'state', 'diagnosed_by', 'diagnosed_at',
    'customer_approved', 'customer_approval_ref', 'customer_approved_at',
    'owner_approved_by', 'owner_approved_at',
    'repaired_by', 'qc_by', 'qc_at', 'qc_note',
    'delivered_by', 'delivered_at', 'rejection_reason', 'cancel_reason',
    'parts_cost_dzd', 'labor_cost_dzd', 'internal_cost_dzd', 'margin_dzd',
})
_TICKET_ALWAYS_EDITABLE = frozenset({
    'internal_note', 'approval_input',
})
_CHATTER_FIELDS = frozenset({
    'message_follower_ids', 'message_ids', 'activity_ids', 'message_main_attachment_id',
})
_TERMINAL_STATES = ('delivered', 'rejected', 'cancelled')
_EDITABLE_STATES = ('draft', 'diagnosed')
_LINE_GUARDED_FIELDS = frozenset({
    'state', 'picking_id', 'issued_by', 'issued_at', 'unit_cost_dzd', 'line_cost_dzd', 'subtotal_dzd',
})
_QC_ROLES = (OWNER_GROUP, MANAGER_GROUP, TECHNICIAN_GROUP, PRODUCTION_GROUP)
_FRONT_DESK_ROLES = MAINT_STAFF_GROUPS + (SALES_GROUP,)


class Alter3dRepairTicket(models.Model):
    """Customer printer repair ticket. Never linked to the owned maintenance fleet."""

    _name = 'alter3d.repair.ticket'
    _description = 'ALTER3D Customer Printer Repair Ticket'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'alter3d.cost.privacy.mixin',
        'alter3d.maint.stock.mixin',
        'mail.thread',
        'mail.activity.mixin',
    ]
    _check_company_auto = True
    _order = 'id desc'

    _alter3d_cost_fields = frozenset({
        'labor_cost_per_hour_dzd', 'parts_cost_dzd', 'labor_cost_dzd', 'internal_cost_dzd', 'margin_dzd',
    })

    name = fields.Char(string='Ticket', required=True, copy=False, default='New', index=True)
    company_id = fields.Many2one(
        'res.company', string='Company', required=True, index=True, ondelete='restrict',
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one('res.currency', related='company_id.currency_id')
    state = fields.Selection(
        selection=REPAIR_STATE_SELECTION, string='Status', default='draft', required=True,
        readonly=True, copy=False, index=True, tracking=True,
    )
    partner_id = fields.Many2one(
        'res.partner', string='Customer', required=True, check_company=True, ondelete='restrict', tracking=True,
    )
    customer_device = fields.Char(string='Customer Printer (brand / model)', required=True)
    serial_no = fields.Char(string='Printer Serial No.')
    intake_notes = fields.Text(string='Symptoms Reported at Intake', required=True)
    received_at = fields.Datetime(string='Received At', default=fields.Datetime.now, readonly=True, copy=False)
    technician_id = fields.Many2one('res.users', string='Assigned Technician', check_company=True)
    internal_note = fields.Text(string='Internal Note')
    approval_input = fields.Char(string='Approval / Decline Note (channel, date)')

    diagnosis = fields.Text(string='Technician Diagnosis')
    diagnosed_by = fields.Many2one('res.users', string='Diagnosed By', readonly=True, copy=False)
    diagnosed_at = fields.Datetime(string='Diagnosed At', readonly=True, copy=False)

    diagnostic_fee_dzd = fields.Monetary(string='Diagnostic Fee', currency_field='currency_id', default=0.0)
    labor_hours = fields.Float(string='Labor Hours', digits=(8, 2), default=0.0)
    labor_price_per_hour_dzd = fields.Monetary(string='Labor Price / hour', currency_field='currency_id', default=0.0)
    part_line_ids = fields.One2many('alter3d.repair.part.line', 'ticket_id', string='Parts', copy=False)
    quote_total_dzd = fields.Monetary(
        string='Quote Total', currency_field='currency_id', compute='_compute_quote', store=True,
    )
    billable_total_dzd = fields.Monetary(
        string='Billable Total', currency_field='currency_id', compute='_compute_quote', store=True,
    )
    requires_owner_approval = fields.Boolean(
        string='Owner Approval Required', compute='_compute_quote', store=True,
    )

    customer_approved = fields.Boolean(string='Customer Approved', readonly=True, copy=False, tracking=True)
    customer_approval_ref = fields.Char(string='Customer Approval Reference', readonly=True, copy=False)
    customer_approved_at = fields.Datetime(string='Customer Approved At', readonly=True, copy=False)
    owner_approved_by = fields.Many2one('res.users', string='Owner Approved By', readonly=True, copy=False)
    owner_approved_at = fields.Datetime(string='Owner Approved At', readonly=True, copy=False)
    rejection_reason = fields.Char(string='Decline Reason', readonly=True, copy=False)
    cancel_reason = fields.Char(string='Cancel Reason', readonly=True, copy=False)

    repaired_by = fields.Many2one('res.users', string='Repair Technician', readonly=True, copy=False)
    qc_by = fields.Many2one('res.users', string='QC By', readonly=True, copy=False)
    qc_at = fields.Datetime(string='QC At', readonly=True, copy=False)
    qc_note = fields.Char(string='QC Note', readonly=True, copy=False)
    delivered_by = fields.Many2one('res.users', string='Handed Over By', readonly=True, copy=False)
    delivered_at = fields.Datetime(string='Handed Over At', readonly=True, copy=False)

    # Internal cost: Owner, Manager and Finance only (B-01 / B-04).
    labor_cost_per_hour_dzd = fields.Monetary(
        string='Internal Labor Cost / hour', currency_field='currency_id', default=0.0, groups=COST_GROUPS_CSV,
    )
    parts_cost_dzd = fields.Monetary(
        string='Parts Cost', currency_field='currency_id', compute='_compute_costs', store=True,
        groups=COST_GROUPS_CSV,
    )
    labor_cost_dzd = fields.Monetary(
        string='Labor Cost', currency_field='currency_id', compute='_compute_costs', store=True,
        groups=COST_GROUPS_CSV,
    )
    internal_cost_dzd = fields.Monetary(
        string='Internal Cost', currency_field='currency_id', compute='_compute_costs', store=True,
        groups=COST_GROUPS_CSV,
    )
    margin_dzd = fields.Monetary(
        string='Margin', currency_field='currency_id', compute='_compute_costs', store=True,
        groups=COST_GROUPS_CSV,
    )

    @api.depends(
        'diagnostic_fee_dzd', 'labor_hours', 'labor_price_per_hour_dzd', 'state',
        'part_line_ids.subtotal_dzd', 'company_id.alter3d_repair_owner_threshold',
    )
    def _compute_quote(self):
        for t in self:
            r = t.sudo()
            parts = sum(line.subtotal_dzd for line in r.part_line_ids)
            total = round(
                float(r.diagnostic_fee_dzd or 0.0)
                + float(r.labor_hours or 0.0) * float(r.labor_price_per_hour_dzd or 0.0)
                + parts, 2,
            )
            r.quote_total_dzd = total
            if r.state == 'rejected':
                r.billable_total_dzd = round(float(r.diagnostic_fee_dzd or 0.0), 2)
            elif r.state == 'cancelled':
                r.billable_total_dzd = 0.0
            else:
                r.billable_total_dzd = total
            threshold = float(r.company_id.alter3d_repair_owner_threshold or 0.0)
            r.requires_owner_approval = bool(threshold > 0.0 and total >= threshold)

    @api.depends(
        'labor_hours', 'labor_cost_per_hour_dzd', 'billable_total_dzd',
        'part_line_ids.line_cost_dzd', 'part_line_ids.state',
    )
    def _compute_costs(self):
        for t in self:
            r = t.sudo()
            parts = sum(line.line_cost_dzd for line in r.part_line_ids if line.state == 'issued')
            labor = round(float(r.labor_hours or 0.0) * float(r.labor_cost_per_hour_dzd or 0.0), 2)
            r.parts_cost_dzd = round(parts, 2)
            r.labor_cost_dzd = labor
            r.internal_cost_dzd = round(parts + labor, 2)
            r.margin_dzd = round(float(r.billable_total_dzd or 0.0) - r.internal_cost_dzd, 2)

    @api.constrains('diagnostic_fee_dzd', 'labor_hours', 'labor_price_per_hour_dzd', 'labor_cost_per_hour_dzd')
    def _check_non_negative_amounts(self):
        for t in self.sudo():
            if min(t.diagnostic_fee_dzd, t.labor_hours, t.labor_price_per_hour_dzd, t.labor_cost_per_hour_dzd) < 0.0:
                raise ValidationError(_('Repair fees, hours and rates cannot be negative.'))

    # ------------------------------------------------------------------
    # Server-side write boundary
    # ------------------------------------------------------------------
    @api.private
    def _write_ticket_guarded(self, vals, _token=None):
        if _token is not REPAIR_TOKEN:
            raise AccessError(_('Unauthorized repair workflow mutation refused.'))
        return super(Alter3dRepairTicket, self.sudo()).write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        helper = self.env['alter3d.maint.stock.mixin']
        for vals in vals_list:
            if _TICKET_GUARDED_FIELDS & set(vals) or vals.get('state', 'draft') != 'draft':
                raise AccessError(_('Repair workflow state, approvals and cost are set by the workflow only.'))
            cid = vals.get('company_id') or self.env.company.id
            helper._alter3d_assert_staff(self.env['res.company'].browse(cid), groups=_FRONT_DESK_ROLES,
                                         label='registering repair tickets')
        seq = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = seq.next_by_code('alter3d.repair.ticket') or 'REP/NEW'
        return super().create(vals_list)

    def write(self, vals):
        keys = set(vals)
        if _TICKET_GUARDED_FIELDS & keys:
            raise AccessError(_('Repair workflow state, approvals and cost are set by the workflow only.'))
        non_chatter = keys - _CHATTER_FIELDS
        if non_chatter:
            for ticket in self:
                if ticket.sudo().state in _TERMINAL_STATES:
                    raise AccessError(_('Closed repair ticket %s is immutable.') % ticket.name)
                if non_chatter <= _TICKET_ALWAYS_EDITABLE:
                    self._alter3d_assert_staff(
                        ticket.company_id, groups=_FRONT_DESK_ROLES, label='updating repair ticket notes',
                    )
                else:
                    self._alter3d_assert_staff(ticket.company_id, label='editing repair tickets')
                    if ticket.sudo().state not in _EDITABLE_STATES:
                        raise AccessError(_('Repair ticket %s is locked after the quote is issued.') % ticket.name)
        return super().write(vals)

    def unlink(self):
        for ticket in self:
            if ticket.sudo().state != 'draft' or ticket.sudo().part_line_ids:
                raise AccessError(_('Only empty draft repair tickets can be deleted.'))
        return super().unlink()

    # ------------------------------------------------------------------
    # Workflow helpers
    # ------------------------------------------------------------------
    @api.private
    def _alter3d_audit(self, code, summary, details=None):
        self.ensure_one()
        self.env['alter3d.audit.log'].log_event(
            company=self.company_id,
            event_code=code,
            summary=summary,
            res_model=self._name,
            res_id=self.id,
            details=dict(details or {}, ticket=self.name),
        )

    @api.private
    def _alter3d_lock_state(self, expected_states):
        """Row-lock the ticket and require one of the states (RC-7 double-click safety)."""
        self.ensure_one()
        self.env.cr.execute('SELECT id FROM alter3d_repair_ticket WHERE id = %s FOR UPDATE', (self.id,))
        self.invalidate_recordset()
        if self.sudo().state not in expected_states:
            raise ValidationError(_('Ticket %(name)s is in state "%(state)s"; this action is not available.') % {
                'name': self.name, 'state': dict(REPAIR_STATE_SELECTION).get(self.sudo().state),
            })
        return self.sudo()

    def _alter3d_input_text(self, explicit):
        return (explicit or self.sudo().approval_input or '').strip()

    # ------------------------------------------------------------------
    # Workflow actions
    # ------------------------------------------------------------------
    def action_diagnose(self):
        for ticket in self:
            self._alter3d_assert_staff(ticket.company_id, label='diagnosing repairs')
            t = ticket._alter3d_lock_state(('draft',))
            if not (t.diagnosis or '').strip():
                raise ValidationError(_('A technician diagnosis is required.'))
            t._write_ticket_guarded({
                'state': 'diagnosed',
                'diagnosed_by': self.env.uid,
                'diagnosed_at': fields.Datetime.now(),
            }, _token=REPAIR_TOKEN)
            ticket._alter3d_audit('REPAIR_DIAGNOSED', 'Repair ticket %s diagnosed' % ticket.name)
        return True

    def action_send_quote(self):
        for ticket in self:
            self._alter3d_assert_staff(ticket.company_id, label='issuing repair quotes')
            t = ticket._alter3d_lock_state(('diagnosed',))
            if t.quote_total_dzd <= 0.0:
                raise ValidationError(_('The quote total must be greater than zero before issuing.'))
            t._write_ticket_guarded({'state': 'quoted'}, _token=REPAIR_TOKEN)
            ticket._alter3d_audit('REPAIR_QUOTED', 'Repair quote issued', {'total': t.quote_total_dzd})
        return True

    def action_revise_quote(self):
        for ticket in self:
            self._alter3d_assert_staff(ticket.company_id, label='revising repair quotes')
            t = ticket._alter3d_lock_state(('quoted',))
            if t.customer_approved or t.owner_approved_by:
                raise ValidationError(_('An approved quote cannot be revised.'))
            t._write_ticket_guarded({'state': 'diagnosed'}, _token=REPAIR_TOKEN)
        return True

    def _alter3d_advance_approval(self):
        self.ensure_one()
        t = self.sudo()
        if t.state == 'quoted' and t.customer_approved and (not t.requires_owner_approval or t.owner_approved_by):
            t._write_ticket_guarded({'state': 'approved'}, _token=REPAIR_TOKEN)
            self._alter3d_audit('REPAIR_APPROVED', 'Repair ticket %s approved' % self.name)

    def action_customer_approve(self, ref=None):
        for ticket in self:
            self._alter3d_assert_staff(ticket.company_id, groups=_FRONT_DESK_ROLES, label='recording customer approval')
            t = ticket._alter3d_lock_state(('quoted',))
            text = ticket._alter3d_input_text(ref)
            if not text:
                raise ValidationError(_('Record how and when the customer approved the quote.'))
            if t.customer_approved:
                raise ValidationError(_('The customer approval is already recorded.'))
            t._write_ticket_guarded({
                'customer_approved': True,
                'customer_approval_ref': text,
                'customer_approved_at': fields.Datetime.now(),
                'approval_input': False,
            }, _token=REPAIR_TOKEN)
            ticket._alter3d_audit('REPAIR_CUSTOMER_APPROVED', 'Customer approval recorded')
            ticket._alter3d_advance_approval()
        return True

    def action_owner_approve(self):
        settings = self.env['alter3d.security.settings']
        for ticket in self:
            settings._assert_operational_owner(ticket.company_id)
            t = ticket._alter3d_lock_state(('quoted',))
            if not t.requires_owner_approval:
                raise ValidationError(_('This quote is below the Owner approval threshold.'))
            if t.owner_approved_by:
                raise ValidationError(_('The Owner approval is already recorded.'))
            t._write_ticket_guarded({
                'owner_approved_by': self.env.uid,
                'owner_approved_at': fields.Datetime.now(),
            }, _token=REPAIR_TOKEN)
            ticket._alter3d_audit('REPAIR_OWNER_APPROVED', 'Owner approved repair quote', {'total': t.quote_total_dzd})
            ticket._alter3d_advance_approval()
        return True

    def action_customer_reject(self, reason=None):
        for ticket in self:
            self._alter3d_assert_staff(ticket.company_id, groups=_FRONT_DESK_ROLES, label='recording a declined quote')
            t = ticket._alter3d_lock_state(('quoted',))
            text = ticket._alter3d_input_text(reason)
            if not text:
                raise ValidationError(_('A decline reason is required.'))
            t._write_ticket_guarded({'state': 'rejected', 'rejection_reason': text, 'approval_input': False},
                                    _token=REPAIR_TOKEN)
            ticket._alter3d_audit('REPAIR_DECLINED', 'Customer declined repair quote')
        return True

    def action_start_repair(self):
        for ticket in self:
            self._alter3d_assert_staff(ticket.company_id, label='starting repairs')
            t = ticket._alter3d_lock_state(('approved',))
            t._write_ticket_guarded({'state': 'in_repair', 'repaired_by': self.env.uid}, _token=REPAIR_TOKEN)
            ticket._alter3d_audit('REPAIR_STARTED', 'Repair started')
        return True

    def action_issue_parts(self):
        for ticket in self:
            self._alter3d_assert_staff(ticket.company_id, label='issuing repair parts')
            t = ticket._alter3d_lock_state(('in_repair',))
            lines = t.part_line_ids.filtered(lambda l: l.state == 'draft')
            if not lines:
                raise ValidationError(_('No draft part lines to issue.'))
            for line in lines:
                line._alter3d_issue()
            ticket._alter3d_audit('REPAIR_PARTS_ISSUED', 'Repair parts issued', {'lines': len(lines)})
        return True

    def action_submit_qc(self):
        for ticket in self:
            self._alter3d_assert_staff(ticket.company_id, label='submitting repairs to QC')
            t = ticket._alter3d_lock_state(('in_repair',))
            if any(line.state == 'draft' for line in t.part_line_ids):
                raise ValidationError(_('Issue or remove every draft part line before QC.'))
            t._write_ticket_guarded({'state': 'qc'}, _token=REPAIR_TOKEN)
        return True

    def action_qc_pass(self, note=None):
        for ticket in self:
            self._alter3d_assert_staff(ticket.company_id, groups=_QC_ROLES, label='repair QC')
            t = ticket._alter3d_lock_state(('qc',))
            if t.repaired_by.id == self.env.uid:
                raise AccessError(_('QC must be performed by someone other than the repairing technician.'))
            t._write_ticket_guarded({
                'state': 'ready',
                'qc_by': self.env.uid,
                'qc_at': fields.Datetime.now(),
                'qc_note': (note or 'QC passed')[:200],
            }, _token=REPAIR_TOKEN)
            ticket._alter3d_audit('REPAIR_QC_PASSED', 'Repair QC passed')
        return True

    def action_qc_fail(self, reason=None):
        for ticket in self:
            self._alter3d_assert_staff(ticket.company_id, groups=_QC_ROLES, label='repair QC')
            t = ticket._alter3d_lock_state(('qc',))
            text = ticket._alter3d_input_text(reason)
            if not text:
                raise ValidationError(_('A QC failure reason is required.'))
            if t.repaired_by.id == self.env.uid:
                raise AccessError(_('QC must be performed by someone other than the repairing technician.'))
            t._write_ticket_guarded({
                'state': 'in_repair',
                'qc_by': self.env.uid,
                'qc_at': fields.Datetime.now(),
                'qc_note': text[:200],
                'approval_input': False,
            }, _token=REPAIR_TOKEN)
            ticket._alter3d_audit('REPAIR_QC_FAILED', 'Repair QC failed', {'reason': text[:200]})
        return True

    def action_deliver(self):
        for ticket in self:
            self._alter3d_assert_staff(ticket.company_id, groups=_FRONT_DESK_ROLES, label='repair handover')
            t = ticket._alter3d_lock_state(('ready',))
            t._write_ticket_guarded({
                'state': 'delivered',
                'delivered_by': self.env.uid,
                'delivered_at': fields.Datetime.now(),
            }, _token=REPAIR_TOKEN)
            ticket._alter3d_audit('REPAIR_DELIVERED', 'Repaired printer handed over')
        return True

    def action_cancel(self, reason=None):
        for ticket in self:
            self._alter3d_assert_staff(ticket.company_id, label='cancelling repairs')
            t = ticket._alter3d_lock_state(('draft', 'diagnosed', 'quoted', 'approved'))
            text = ticket._alter3d_input_text(reason)
            if not text:
                raise ValidationError(_('A cancellation reason is required.'))
            if any(line.state == 'issued' for line in t.part_line_ids):
                raise ValidationError(_('A ticket with issued parts cannot be cancelled.'))
            t._write_ticket_guarded({'state': 'cancelled', 'cancel_reason': text, 'approval_input': False},
                                    _token=REPAIR_TOKEN)
            ticket._alter3d_audit('REPAIR_CANCELLED', 'Repair ticket cancelled')
        return True


class Alter3dRepairPartLine(models.Model):
    """Repair part: resale (billed) or internal consumable (not billed). Stock issue uses the authorized hook."""

    _name = 'alter3d.repair.part.line'
    _description = 'ALTER3D Repair Part Line'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'alter3d.cost.privacy.mixin',
        'alter3d.maint.stock.mixin',
    ]
    _check_company_auto = True
    _order = 'ticket_id asc, id asc'

    _alter3d_cost_fields = frozenset({'unit_cost_dzd', 'line_cost_dzd'})

    ticket_id = fields.Many2one(
        'alter3d.repair.ticket', string='Repair Ticket', required=True, index=True,
        check_company=True, ondelete='cascade',
    )
    company_id = fields.Many2one(
        'res.company', string='Company', related='ticket_id.company_id', store=True, readonly=True, index=True,
    )
    currency_id = fields.Many2one('res.currency', related='company_id.currency_id')
    product_id = fields.Many2one(
        'product.product', string='Part', required=True, check_company=True, ondelete='restrict',
    )
    lot_id = fields.Many2one('stock.lot', string='Lot / Serial', check_company=True, ondelete='restrict')
    part_class = fields.Selection(
        selection=[('resale', 'Resale Part (billed)'), ('internal_consumable', 'Internal Consumable (not billed)')],
        string='Part Class', required=True, default='resale',
    )
    qty = fields.Float(string='Quantity', digits='Product Unit', required=True, default=1.0)
    unit_price_dzd = fields.Monetary(string='Unit Price', currency_field='currency_id', default=0.0)
    subtotal_dzd = fields.Monetary(
        string='Billed Subtotal', currency_field='currency_id', compute='_compute_subtotal', store=True,
    )
    state = fields.Selection(
        selection=[('draft', 'To Issue'), ('issued', 'Issued')],
        string='Status', default='draft', required=True, readonly=True, copy=False,
    )
    picking_id = fields.Many2one('stock.picking', string='Stock Transfer', readonly=True, copy=False,
                                 check_company=True)
    issued_by = fields.Many2one('res.users', string='Issued By', readonly=True, copy=False)
    issued_at = fields.Datetime(string='Issued At', readonly=True, copy=False)
    unit_cost_dzd = fields.Monetary(
        string='Unit Cost Snapshot', currency_field='currency_id', readonly=True, copy=False,
        groups=COST_GROUPS_CSV,
    )
    line_cost_dzd = fields.Monetary(
        string='Line Cost', currency_field='currency_id', compute='_compute_line_cost', store=True,
        groups=COST_GROUPS_CSV,
    )

    @api.depends('qty', 'unit_price_dzd', 'part_class')
    def _compute_subtotal(self):
        for line in self:
            l = line.sudo()
            l.subtotal_dzd = round(float(l.qty or 0.0) * float(l.unit_price_dzd or 0.0), 2) \
                if l.part_class == 'resale' else 0.0

    @api.depends('qty', 'unit_cost_dzd', 'state')
    def _compute_line_cost(self):
        for line in self:
            l = line.sudo()
            l.line_cost_dzd = round(float(l.qty or 0.0) * float(l.unit_cost_dzd or 0.0), 2) \
                if l.state == 'issued' else 0.0

    @api.constrains('qty', 'unit_price_dzd', 'part_class')
    def _check_line_values(self):
        for line in self.sudo():
            if line.qty <= 0.0:
                raise ValidationError(_('Part quantity must be strictly positive.'))
            if line.unit_price_dzd < 0.0:
                raise ValidationError(_('Part price cannot be negative.'))
            if line.part_class == 'internal_consumable' and line.unit_price_dzd:
                raise ValidationError(_('Internal consumables are never billed to the customer.'))

    @api.constrains('product_id', 'lot_id')
    def _check_lot_product(self):
        for line in self.sudo():
            if line.lot_id and line.lot_id.product_id != line.product_id:
                raise ValidationError(_('Selected lot/serial does not belong to the chosen repair part.'))

    @api.private
    def _write_line_guarded(self, vals, _token=None):
        if _token is not REPAIR_LINE_TOKEN:
            raise AccessError(_('Unauthorized repair-part ledger mutation refused.'))
        return super(Alter3dRepairPartLine, self.sudo()).write(vals)

    @api.private
    def _alter3d_assert_line_editable(self, ticket, part_class):
        self._alter3d_assert_staff(ticket.company_id, label='editing repair parts')
        t_state = ticket.sudo().state
        if t_state in _EDITABLE_STATES:
            return
        if t_state == 'in_repair' and part_class == 'internal_consumable':
            return
        raise AccessError(_('Parts of ticket %s are locked; resale parts must be on the approved quote.') % ticket.name)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if _LINE_GUARDED_FIELDS & set(vals):
                raise AccessError(_('Part status, transfer and cost are set by the issue action only.'))
            ticket = self.env['alter3d.repair.ticket'].sudo().browse(vals.get('ticket_id')).exists()
            if not ticket:
                raise ValidationError(_('A repair ticket is required.'))
            part_class = vals.get('part_class', 'resale')
            self._alter3d_assert_line_editable(ticket, part_class)
            if float(vals.get('qty') if 'qty' in vals else 1.0) <= 0.0:
                raise ValidationError(_('Part quantity must be strictly positive.'))
            price = float(vals.get('unit_price_dzd') or 0.0)
            if price < 0.0:
                raise ValidationError(_('Part price cannot be negative.'))
            if part_class == 'internal_consumable' and price:
                raise ValidationError(_('Internal consumables are never billed to the customer.'))
        return super().create(vals_list)

    def write(self, vals):
        if _LINE_GUARDED_FIELDS & set(vals):
            raise AccessError(_('Part status, transfer and cost are set by the issue action only.'))
        for line in self:
            if line.sudo().state != 'draft':
                raise AccessError(_('Issued repair part lines are immutable.'))
            line._alter3d_assert_line_editable(line.ticket_id, line.sudo().part_class)
            if vals.get('part_class') and vals['part_class'] != line.sudo().part_class:
                line._alter3d_assert_line_editable(line.ticket_id, vals['part_class'])
        return super().write(vals)

    def unlink(self):
        for line in self:
            if line.sudo().state != 'draft':
                raise AccessError(_('Issued repair part lines cannot be deleted.'))
            line._alter3d_assert_line_editable(line.ticket_id, line.sudo().part_class)
        return super().unlink()

    @api.private
    def _alter3d_issue(self):
        self.ensure_one()
        self.env.cr.execute('SELECT id FROM alter3d_repair_part_line WHERE id = %s FOR UPDATE', (self.id,))
        line = self.sudo()
        line.invalidate_recordset()
        if line.state != 'draft':
            raise ValidationError(_('This repair part line was already issued.'))
        ticket = line.ticket_id
        picking, unit_cost = self._alter3d_issue_stock(
            ticket.company_id, line.product_id, line.qty, line.lot_id, 'repair', ticket.name,
        )
        line._write_line_guarded({
            'state': 'issued',
            'picking_id': picking.id,
            'issued_by': self.env.uid,
            'issued_at': fields.Datetime.now(),
            'unit_cost_dzd': unit_cost,
        }, _token=REPAIR_LINE_TOKEN)
        return picking
