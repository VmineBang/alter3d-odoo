from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from odoo.addons.alter3d_print_engine.models.print_cost_profile import COST_GROUPS_CSV

from .maint_tokens import (
    MAINT_STAFF_GROUPS,
    MANAGER_GROUP,
    OPERATOR_GROUP,
    OWNER_GROUP,
    PART_LINE_TOKEN,
    PM_RULE_TOKEN,
    PRODUCTION_GROUP,
    authorized_maintenance_cursor,
    is_maintenance_authorized,
)


_REQUEST_GUARDED_FIELDS = frozenset({
    'alter3d_pm_rule_id',
    'alter3d_completed_by',
    'alter3d_completed_at',
})
_PART_GUARDED_FIELDS = frozenset({
    'state', 'picking_id', 'issued_by', 'issued_at', 'unit_cost_dzd', 'line_cost_dzd',
})
_CHATTER_FIELDS = frozenset({
    'message_follower_ids', 'message_ids', 'activity_ids', 'message_main_attachment_id',
})
_REQUEST_CREATE_ROLES = MAINT_STAFF_GROUPS + (PRODUCTION_GROUP, OPERATOR_GROUP)


class MaintenanceRequest(models.Model):
    """P10-03 / P10-04 native request extended with parts, completion gate and cost rollup."""

    _name = 'maintenance.request'
    _inherit = [
        'maintenance.request',
        'alter3d.workshop.company.guard.mixin',
        'alter3d.cost.privacy.mixin',
        'alter3d.maint.stock.mixin',
    ]

    _alter3d_cost_fields = frozenset({
        'alter3d_labor_rate_dzd',
        'alter3d_part_cost_dzd',
        'alter3d_labor_cost_dzd',
        'alter3d_total_cost_dzd',
    })

    alter3d_pm_rule_id = fields.Many2one(
        'alter3d.equipment.pm.rule', string='PM Rule', readonly=True, copy=False,
        ondelete='set null', index='btree_not_null',
    )
    alter3d_part_line_ids = fields.One2many('alter3d.maintenance.part.line', 'request_id', string='Spare Parts')
    alter3d_labor_hours = fields.Float(string='Labor Hours', digits=(8, 2), default=0.0)
    alter3d_completion_note = fields.Text(string='Completion Note')
    alter3d_completed_by = fields.Many2one('res.users', string='Completed By', readonly=True, copy=False)
    alter3d_completed_at = fields.Datetime(string='Completed At', readonly=True, copy=False)
    alter3d_currency_id = fields.Many2one('res.currency', related='company_id.currency_id', string='Currency')

    # Internal cost rollup: visible only to Owner, Manager and Finance (B-01 / B-04).
    alter3d_labor_rate_dzd = fields.Monetary(
        string='Internal Labor Rate / hour', currency_field='alter3d_currency_id',
        default=0.0, groups=COST_GROUPS_CSV,
    )
    alter3d_part_cost_dzd = fields.Monetary(
        string='Spare Part Cost', currency_field='alter3d_currency_id',
        compute='_compute_alter3d_costs', store=True, groups=COST_GROUPS_CSV,
    )
    alter3d_labor_cost_dzd = fields.Monetary(
        string='Labor Cost', currency_field='alter3d_currency_id',
        compute='_compute_alter3d_costs', store=True, groups=COST_GROUPS_CSV,
    )
    alter3d_total_cost_dzd = fields.Monetary(
        string='Total Maintenance Cost', currency_field='alter3d_currency_id',
        compute='_compute_alter3d_costs', store=True, groups=COST_GROUPS_CSV,
    )

    @api.depends(
        'alter3d_part_line_ids.line_cost_dzd',
        'alter3d_part_line_ids.state',
        'alter3d_labor_hours',
        'alter3d_labor_rate_dzd',
    )
    def _compute_alter3d_costs(self):
        for req in self:
            r = req.sudo()
            parts = sum(line.line_cost_dzd for line in r.alter3d_part_line_ids if line.state == 'issued')
            labor = round(float(r.alter3d_labor_hours or 0.0) * float(r.alter3d_labor_rate_dzd or 0.0), 2)
            r.alter3d_part_cost_dzd = round(parts, 2)
            r.alter3d_labor_cost_dzd = labor
            r.alter3d_total_cost_dzd = round(parts + labor, 2)

    @api.constrains('alter3d_labor_hours')
    def _check_alter3d_labor_hours(self):
        for req in self:
            if req.alter3d_labor_hours < 0.0:
                raise ValidationError(_('Labor hours cannot be negative.'))

    def _alter3d_guard_vals(self, vals, existing=None):
        if not self.env.registry.ready or self.env.su or is_maintenance_authorized(self.env):
            return
        if _REQUEST_GUARDED_FIELDS & set(vals):
            raise AccessError(_('Maintenance completion and PM link fields are set by the system only.'))
        if 'stage_id' in vals and vals['stage_id']:
            stage = self.env['maintenance.stage'].sudo().browse(vals['stage_id'])
            if stage.done:
                raise AccessError(_('Use the Complete Maintenance action (it records the completion note and cost).'))
        if existing is None:
            if self.env.uid != SUPERUSER_ID:
                cid = vals.get('company_id') or self.env.company.id
                self._alter3d_assert_staff(
                    self.env['res.company'].browse(cid),
                    groups=_REQUEST_CREATE_ROLES,
                    label='creating maintenance requests',
                )
        else:
            non_chatter = set(vals) - _CHATTER_FIELDS
            if non_chatter and self.env.uid != SUPERUSER_ID:
                for rec in existing:
                    rec_s = rec.sudo()
                    if rec_s.stage_id.done or rec_s.archive:
                        raise AccessError(_('Completed or cancelled maintenance history is immutable.'))
                    groups = _REQUEST_CREATE_ROLES if rec_s.owner_user_id.id == self.env.uid else MAINT_STAFF_GROUPS
                    self._alter3d_assert_staff(
                        rec_s.company_id, groups=groups, label='updating maintenance requests',
                    )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._alter3d_guard_vals(vals)
        return super().create(vals_list)

    def write(self, vals):
        self._alter3d_guard_vals(vals, existing=self)
        return super().write(vals)

    def unlink(self):
        if self.env.registry.ready and not self.env.su and self.env.uid != SUPERUSER_ID:
            for rec in self:
                rec_s = rec.sudo()
                if rec_s.stage_id.done or rec_s.alter3d_part_line_ids or rec_s.alter3d_pm_rule_id:
                    raise AccessError(_(
                        'Completed, PM-linked, or spare-part maintenance requests cannot be deleted.'
                    ))
                self._alter3d_assert_staff(
                    rec_s.company_id, groups=(OWNER_GROUP, MANAGER_GROUP),
                    label='deleting maintenance requests',
                )
        return super().unlink()

    def action_alter3d_issue_parts(self):
        """Technician / Manager / Owner issues all draft spare-part lines from stock."""
        for req in self:
            self._alter3d_assert_staff(req.company_id, label='issuing spare parts')
            if req.sudo().stage_id.done:
                raise ValidationError(_('Cannot issue parts on a completed maintenance request.'))
            lines = req.sudo().alter3d_part_line_ids.filtered(lambda l: l.state == 'draft')
            if not lines:
                raise ValidationError(_('No draft spare-part lines to issue.'))
            for line in lines:
                line._alter3d_issue()
            self.env['alter3d.audit.log'].log_event(
                company=req.company_id,
                event_code='MAINT_PARTS_ISSUED',
                summary='Spare parts issued on maintenance request %s' % req.id,
                res_model=req._name,
                res_id=req.id,
                details={'lines': len(lines)},
            )
        return True

    def action_alter3d_complete(self, note=None):
        """P10-04 completion gate: Technician / Manager / Owner only, note required, closes PM baseline."""
        for req in self:
            self._alter3d_assert_staff(req.company_id, label='completing maintenance')
            req_s = req.sudo()
            if req_s.stage_id.done:
                raise ValidationError(_('This maintenance request is already completed.'))
            if req_s.archive:
                raise ValidationError(_('Cannot complete a cancelled maintenance request.'))
            text = (note or req_s.alter3d_completion_note or '').strip()
            if not text:
                raise ValidationError(_('A completion note is required.'))
            if any(line.state == 'draft' for line in req_s.alter3d_part_line_ids):
                raise ValidationError(_('Issue or remove draft spare-part lines before completing.'))
            done_stage = self.env['maintenance.stage'].sudo().search(
                [('done', '=', True)], order='sequence asc, id asc', limit=1,
            )
            if not done_stage:
                raise ValidationError(_('No completed maintenance stage is configured.'))
            now = fields.Datetime.now()
            today = fields.Date.context_today(req)
            with authorized_maintenance_cursor(self.env.cr):
                req_s.write({
                    'stage_id': done_stage.id,
                    'alter3d_completion_note': text,
                    'alter3d_completed_by': self.env.uid,
                    'alter3d_completed_at': now,
                })
                rule = req_s.alter3d_pm_rule_id
                if rule:
                    rule._write_pm_guarded({
                        'last_done_hours': rule.equipment_id.alter3d_run_hours,
                        'last_done_date': today,
                        'open_request_id': False,
                    }, _token=PM_RULE_TOKEN)
                for printer in req_s.equipment_id.alter3d_printer_ids:
                    if printer.maintenance_hold:
                        printer.sudo(False).with_user(self.env.user).action_release_maintenance_hold()
                    elif rule:
                        printer.write({'hours_since_maintenance': 0.0})
            self.env['alter3d.audit.log'].log_event(
                company=req.company_id,
                event_code='MAINT_COMPLETED',
                summary='Maintenance request %s completed' % req.id,
                res_model=req._name,
                res_id=req.id,
                details={'type': req_s.maintenance_type, 'pm_rule': rule.id if rule else False},
            )
        return True


class Alter3dMaintenancePartLine(models.Model):
    """P10-03 spare-part line; stock leaves through the authorized hook, unit cost is snapshotted."""

    _name = 'alter3d.maintenance.part.line'
    _description = 'ALTER3D Maintenance Spare-Part Line'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'alter3d.cost.privacy.mixin',
        'alter3d.maint.stock.mixin',
    ]
    _check_company_auto = True
    _order = 'request_id asc, id asc'

    _alter3d_cost_fields = frozenset({'unit_cost_dzd', 'line_cost_dzd'})

    request_id = fields.Many2one(
        'maintenance.request', string='Maintenance Request', required=True, index=True,
        check_company=True, ondelete='cascade',
    )
    company_id = fields.Many2one(
        'res.company', string='Company', related='request_id.company_id',
        store=True, readonly=True, index=True,
    )
    product_id = fields.Many2one(
        'product.product', string='Spare Part', required=True, check_company=True, ondelete='restrict',
    )
    lot_id = fields.Many2one('stock.lot', string='Lot / Serial', check_company=True, ondelete='restrict')
    qty = fields.Float(string='Quantity', digits='Product Unit', required=True, default=1.0)
    state = fields.Selection(
        selection=[('draft', 'To Issue'), ('issued', 'Issued')],
        string='Status', default='draft', readonly=True, copy=False, required=True,
    )
    picking_id = fields.Many2one(
        'stock.picking', string='Stock Transfer', readonly=True, copy=False, check_company=True,
    )
    issued_by = fields.Many2one('res.users', string='Issued By', readonly=True, copy=False)
    issued_at = fields.Datetime(string='Issued At', readonly=True, copy=False)
    currency_id = fields.Many2one('res.currency', related='company_id.currency_id')
    unit_cost_dzd = fields.Monetary(
        string='Unit Cost Snapshot', currency_field='currency_id', readonly=True, copy=False,
        groups=COST_GROUPS_CSV,
    )
    line_cost_dzd = fields.Monetary(
        string='Line Cost', currency_field='currency_id', compute='_compute_line_cost', store=True,
        groups=COST_GROUPS_CSV,
    )

    @api.depends('qty', 'unit_cost_dzd', 'state')
    def _compute_line_cost(self):
        for line in self:
            l = line.sudo()
            l.line_cost_dzd = round(float(l.qty or 0.0) * float(l.unit_cost_dzd or 0.0), 2) if l.state == 'issued' else 0.0

    @api.constrains('qty')
    def _check_qty(self):
        for line in self:
            if line.qty <= 0.0:
                raise ValidationError(_('Spare part quantity must be strictly positive.'))

    @api.constrains('product_id', 'lot_id')
    def _check_lot_product(self):
        for line in self.sudo():
            if line.lot_id and line.lot_id.product_id != line.product_id:
                raise ValidationError(_('Selected lot/serial does not belong to the chosen spare part.'))

    @api.private
    def _write_line_guarded(self, vals, _token=None):
        if _token is not PART_LINE_TOKEN:
            raise AccessError(_('Unauthorized spare-part ledger mutation refused.'))
        return super(Alter3dMaintenancePartLine, self.sudo()).write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        helper = self.env['alter3d.maint.stock.mixin']
        for vals in vals_list:
            if _PART_GUARDED_FIELDS & set(vals):
                raise AccessError(_('Spare-part status, transfer and cost are set by the issue action only.'))
            req = self.env['maintenance.request'].sudo().browse(vals.get('request_id')).exists()
            if not req:
                raise ValidationError(_('A maintenance request is required.'))
            helper._alter3d_assert_staff(req.company_id, label='adding spare parts')
            if req.stage_id.done or req.archive:
                raise AccessError(_('Cannot add parts to a completed or cancelled maintenance request.'))
            if float(vals.get('qty') if 'qty' in vals else 1.0) <= 0.0:
                raise ValidationError(_('Spare part quantity must be strictly positive.'))
        return super().create(vals_list)

    def write(self, vals):
        if _PART_GUARDED_FIELDS & set(vals):
            raise AccessError(_('Spare-part status, transfer and cost are set by the issue action only.'))
        for line in self:
            self._alter3d_assert_staff(line.company_id, label='editing spare parts')
            if line.sudo().state != 'draft':
                raise AccessError(_('Issued spare-part lines are immutable.'))
        return super().write(vals)

    def unlink(self):
        for line in self:
            self._alter3d_assert_staff(line.company_id, label='removing spare parts')
            if line.sudo().state != 'draft':
                raise AccessError(_('Issued spare-part lines cannot be deleted.'))
        return super().unlink()

    @api.private
    def _alter3d_issue(self):
        self.ensure_one()
        self.env.cr.execute(
            'SELECT id FROM alter3d_maintenance_part_line WHERE id = %s FOR UPDATE', (self.id,),
        )
        line = self.sudo()
        line.invalidate_recordset()
        if line.state != 'draft':
            raise ValidationError(_('This spare-part line was already issued.'))
        req = line.request_id
        picking, unit_cost = self._alter3d_issue_stock(
            req.company_id, line.product_id, line.qty, line.lot_id, 'maintenance', 'MNT/%s' % req.id,
        )
        line._write_line_guarded({
            'state': 'issued',
            'picking_id': picking.id,
            'issued_by': self.env.uid,
            'issued_at': fields.Datetime.now(),
            'unit_cost_dzd': unit_cost,
        }, _token=PART_LINE_TOKEN)
        return picking
