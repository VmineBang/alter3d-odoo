import logging

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .maint_tokens import (
    HOUR_LOG_TOKEN,
    MAINT_STAFF_GROUPS,
    MANAGER_GROUP,
    OPERATOR_GROUP,
    OWNER_GROUP,
    PM_RULE_TOKEN,
    PRODUCTION_GROUP,
    authorized_maintenance_cursor,
    is_maintenance_authorized,
)


_logger = logging.getLogger(__name__)

MACHINE_CLASS_SELECTION = [
    ('printer_3d', '3D Printer'),
    ('thermoformer', 'Vacuum Thermoformer'),
    ('cnc_router', 'CNC Router'),
    ('degassing_chamber', 'Vacuum Degassing Chamber'),
    ('extruder', 'Filament / Pellet Extruder'),
    ('other', 'Other Equipment'),
]

PM_TASK_SELECTION = [
    ('belt_tension', 'Belt Tension Check'),
    ('nozzle_swap', 'Nozzle Swap'),
    ('pei_wash', 'PEI Plate Wash'),
    ('heater_check', 'Heater Check'),
    ('pump_oil_change', 'Vacuum Pump Oil Change'),
    ('lubrication', 'Rail / Screw Lubrication'),
    ('seal_inspection', 'Chamber Seal Inspection'),
]
PM_TASK_LABELS = dict(PM_TASK_SELECTION)

# class -> [(task, interval_hours, interval_days)]; 0 disables that axis.
DEFAULT_PM_RULES = {
    'printer_3d': [
        ('belt_tension', 300.0, 0),
        ('nozzle_swap', 500.0, 0),
        ('pei_wash', 50.0, 14),
        ('heater_check', 400.0, 0),
    ],
    'thermoformer': [
        ('heater_check', 300.0, 0),
        ('pump_oil_change', 250.0, 0),
        ('seal_inspection', 0.0, 90),
    ],
    'cnc_router': [
        ('belt_tension', 250.0, 0),
        ('lubrication', 100.0, 30),
    ],
    'degassing_chamber': [
        ('pump_oil_change', 150.0, 0),
        ('seal_inspection', 0.0, 60),
    ],
    'extruder': [
        ('heater_check', 200.0, 0),
        ('nozzle_swap', 400.0, 0),
        ('lubrication', 0.0, 30),
    ],
}

_RULE_GUARDED_FIELDS = frozenset({'last_done_hours', 'last_done_date', 'open_request_id'})
_HOUR_LOG_ROLES = MAINT_STAFF_GROUPS + (PRODUCTION_GROUP, OPERATOR_GROUP)
_MAX_HOURS_PER_ENTRY = 168.0


class MaintenanceEquipment(models.Model):
    """P10-01 machine class and run-hour counter on the native owned-asset record."""

    _name = 'maintenance.equipment'
    _inherit = [
        'maintenance.equipment',
        'alter3d.workshop.company.guard.mixin',
        'alter3d.cost.privacy.mixin',
    ]

    _alter3d_cost_fields = frozenset({'cost'})

    alter3d_machine_class = fields.Selection(
        selection=MACHINE_CLASS_SELECTION,
        string='Machine Class',
        default='other',
        required=True,
        tracking=True,
    )
    alter3d_manual_run_hours = fields.Float(
        string='Logged Run Hours',
        digits=(12, 2),
        default=0.0,
        readonly=True,
        copy=False,
        help='Hour-meter entries logged through Hour Log lines. Printers also add Phase 7 print hours.',
    )
    alter3d_printer_ids = fields.One2many('alter3d.printer', 'equipment_id', string='Linked Fleet Printers')
    alter3d_run_hours = fields.Float(
        string='Total Run Hours',
        digits=(12, 2),
        compute='_compute_alter3d_run_hours',
    )
    alter3d_pm_rule_ids = fields.One2many('alter3d.equipment.pm.rule', 'equipment_id', string='PM Rules')
    alter3d_pm_due_count = fields.Integer(string='PM Due', compute='_compute_alter3d_pm_due_count')
    alter3d_hour_log_ids = fields.One2many('alter3d.equipment.hour.log', 'equipment_id', string='Hour Log')

    @api.depends('alter3d_manual_run_hours', 'alter3d_printer_ids.cumulative_print_hours')
    def _compute_alter3d_run_hours(self):
        for eq in self:
            eq_s = eq.sudo()
            eq.alter3d_run_hours = round(
                float(eq_s.alter3d_manual_run_hours or 0.0)
                + sum(float(p.cumulative_print_hours or 0.0) for p in eq_s.alter3d_printer_ids),
                2,
            )

    def _compute_alter3d_pm_due_count(self):
        for eq in self:
            eq.alter3d_pm_due_count = len(eq.sudo().alter3d_pm_rule_ids.filtered('is_due'))

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.registry.ready and not self.env.su and not is_maintenance_authorized(self.env):
            helper = self.env['alter3d.maint.stock.mixin']
            for vals in vals_list:
                if 'company_id' in vals and not vals['company_id']:
                    raise ValidationError(_('Owning company is mandatory for equipment records.'))
                if vals.get('alter3d_manual_run_hours'):
                    raise AccessError(_('Run hours can only be added through Hour Log entries.'))
                cid = vals.get('company_id') or self.env.company.id
                if self.env.uid != SUPERUSER_ID:
                    helper._alter3d_assert_staff(
                        self.env['res.company'].browse(cid),
                        groups=(OWNER_GROUP, MANAGER_GROUP),
                        label='creating equipment',
                    )
        return super().create(vals_list)

    def write(self, vals):
        if 'company_id' in vals and not vals['company_id']:
            raise ValidationError(_('Owning company cannot be cleared on equipment records.'))
        if 'alter3d_manual_run_hours' in vals:
            if self.env.registry.ready and not is_maintenance_authorized(self.env):
                raise AccessError(_('Run hours can only be added through Hour Log entries.'))
        return super().write(vals)

    @api.model
    @api.private
    def _alter3d_sync_printer_classes(self):
        """Tag existing Phase 7 fleet printer assets as printer_3d on module install/upgrade."""
        printers = self.env['alter3d.printer'].sudo().search([('equipment_id', '!=', False)])
        equipments = printers.mapped('equipment_id').filtered(lambda e: e.alter3d_machine_class == 'other')
        if equipments:
            equipments.write({'alter3d_machine_class': 'printer_3d'})
        return True

    def action_alter3d_apply_default_pm_rules(self):
        """Create the missing default PM rules for the machine class (idempotent)."""
        Rule = self.env['alter3d.equipment.pm.rule']
        helper = self.env['alter3d.maint.stock.mixin']
        for eq in self:
            helper._alter3d_assert_staff(eq.company_id, label='applying PM rule templates')
            existing = set(eq.sudo().alter3d_pm_rule_ids.with_context(active_test=False).mapped('task_type'))
            for task, hours, days in DEFAULT_PM_RULES.get(eq.alter3d_machine_class, []):
                if task in existing:
                    continue
                Rule.create({
                    'equipment_id': eq.id,
                    'task_type': task,
                    'interval_hours': hours,
                    'interval_days': days,
                })
        return True


class Alter3dPrinterMaintenanceLink(models.Model):
    """Tag the Phase 7 maintenance asset of a printer as a 3D printer machine class."""

    _inherit = 'alter3d.printer'

    @api.model_create_multi
    def create(self, vals_list):
        printers = super().create(vals_list)
        for prt in printers.sudo():
            eq = prt.equipment_id
            if eq and eq.alter3d_machine_class == 'other':
                eq.write({'alter3d_machine_class': 'printer_3d'})
        return printers


class Alter3dEquipmentHourLog(models.Model):
    """Append-only hour-meter entries feeding the PM hour counters."""

    _name = 'alter3d.equipment.hour.log'
    _description = 'ALTER3D Equipment Run-Hour Log Entry'
    _inherit = ['alter3d.workshop.company.guard.mixin', 'alter3d.company.validator.mixin']
    _check_company_auto = True
    _order = 'logged_at desc, id desc'

    equipment_id = fields.Many2one(
        'maintenance.equipment', string='Equipment', required=True, index=True,
        check_company=True, ondelete='restrict',
    )
    company_id = fields.Many2one(
        'res.company', string='Company', related='equipment_id.company_id',
        store=True, readonly=True, index=True,
    )
    hours = fields.Float(string='Hours Added', digits=(10, 2), required=True)
    note = fields.Char(string='Note')
    logged_by = fields.Many2one('res.users', string='Logged By', readonly=True, copy=False)
    logged_at = fields.Datetime(string='Logged At', readonly=True, copy=False)
    counter_after = fields.Float(string='Counter After Entry', digits=(12, 2), readonly=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        helper = self.env['alter3d.maint.stock.mixin']
        Equipment = self.env['maintenance.equipment']
        for vals in vals_list:
            eq = Equipment.sudo().browse(vals.get('equipment_id')).exists()
            if not eq:
                raise ValidationError(_('An equipment record is required.'))
            helper._alter3d_assert_staff(eq.company_id, groups=_HOUR_LOG_ROLES, label='logging run hours')
            hours = float(vals.get('hours') or 0.0)
            if hours <= 0.0 or hours > _MAX_HOURS_PER_ENTRY:
                raise ValidationError(_('Hours per entry must be between 0 and %s.') % int(_MAX_HOURS_PER_ENTRY))
        with self.env.cr.savepoint():
            for vals in vals_list:
                eq = Equipment.sudo().browse(vals['equipment_id'])
                hours = float(vals['hours'])
                self.env.cr.execute('SELECT id FROM maintenance_equipment WHERE id = %s FOR UPDATE', (eq.id,))
                eq.invalidate_recordset(['alter3d_manual_run_hours'])
                with authorized_maintenance_cursor(self.env.cr):
                    eq.write({'alter3d_manual_run_hours': float(eq.alter3d_manual_run_hours) + hours})
                eq.invalidate_recordset(['alter3d_run_hours'])
                vals['logged_by'] = self.env.uid
                vals['logged_at'] = fields.Datetime.now()
                vals['counter_after'] = eq.alter3d_run_hours
            return super().create(vals_list)

    def write(self, vals):
        raise AccessError(_('Run-hour log entries are append-only.'))

    def unlink(self):
        raise AccessError(_('Run-hour log entries are append-only.'))


class Alter3dEquipmentPmRule(models.Model):
    """P10-02 hour-or-day preventive maintenance rule per equipment and task."""

    _name = 'alter3d.equipment.pm.rule'
    _description = 'ALTER3D Equipment Preventive Maintenance Rule'
    _inherit = ['alter3d.workshop.company.guard.mixin', 'alter3d.company.validator.mixin', 'mail.thread']
    _check_company_auto = True
    _order = 'equipment_id asc, task_type asc, id asc'

    name = fields.Char(string='Rule', compute='_compute_name', store=True)
    equipment_id = fields.Many2one(
        'maintenance.equipment', string='Equipment', required=True, index=True,
        check_company=True, ondelete='cascade',
    )
    company_id = fields.Many2one(
        'res.company', string='Company', related='equipment_id.company_id',
        store=True, readonly=True, index=True,
    )
    machine_class = fields.Selection(related='equipment_id.alter3d_machine_class', store=True, readonly=True)
    task_type = fields.Selection(selection=PM_TASK_SELECTION, string='PM Task', required=True, tracking=True)
    interval_hours = fields.Float(string='Every (run hours)', digits=(10, 2), default=0.0, tracking=True)
    interval_days = fields.Integer(string='Every (days)', default=0, tracking=True)
    active = fields.Boolean(default=True)
    last_done_hours = fields.Float(string='Hours At Last Service', digits=(12, 2), readonly=True, copy=False)
    last_done_date = fields.Date(string='Last Service Date', readonly=True, copy=False)
    open_request_id = fields.Many2one(
        'maintenance.request', string='Open PM Request', readonly=True, copy=False,
        check_company=True, ondelete='set null',
    )
    hours_since_done = fields.Float(string='Hours Since Service', digits=(12, 2), compute='_compute_due')
    days_since_done = fields.Integer(string='Days Since Service', compute='_compute_due')
    is_due = fields.Boolean(string='PM Due', compute='_compute_due')
    due_reason = fields.Char(string='Due Reason', compute='_compute_due')

    _equipment_task_uniq = models.Constraint(
        'UNIQUE (equipment_id, task_type)',
        'Only one PM rule per equipment and task.',
    )

    @api.depends('equipment_id', 'equipment_id.name', 'task_type')
    def _compute_name(self):
        for rule in self:
            rule.name = '%s - %s' % (PM_TASK_LABELS.get(rule.task_type, ''), rule.equipment_id.name or '')

    @api.depends(
        'equipment_id.alter3d_run_hours', 'last_done_hours', 'last_done_date',
        'interval_hours', 'interval_days',
    )
    def _compute_due(self):
        today = fields.Date.context_today(self)
        for rule in self:
            rule_s = rule.sudo()
            run_hours = float(rule_s.equipment_id.alter3d_run_hours or 0.0)
            hrs = max(0.0, run_hours - float(rule_s.last_done_hours or 0.0))
            days = (today - rule_s.last_done_date).days if rule_s.last_done_date else 0
            reasons = []
            if rule_s.interval_hours > 0.0 and hrs >= rule_s.interval_hours:
                reasons.append(_('%(h).1f / %(i).1f run hours') % {'h': hrs, 'i': rule_s.interval_hours})
            if rule_s.interval_days > 0 and days >= rule_s.interval_days:
                reasons.append(_('%(d)s / %(i)s days') % {'d': days, 'i': rule_s.interval_days})
            rule.hours_since_done = round(hrs, 2)
            rule.days_since_done = days
            rule.is_due = bool(reasons)
            rule.due_reason = ', '.join(reasons)

    @api.constrains('interval_hours', 'interval_days')
    def _check_intervals(self):
        for rule in self:
            if rule.interval_hours < 0.0 or rule.interval_days < 0:
                raise ValidationError(_('PM intervals cannot be negative.'))
            if rule.interval_hours <= 0.0 and rule.interval_days <= 0:
                raise ValidationError(_('Set a run-hour interval, a day interval, or both.'))

    @api.private
    def _write_pm_guarded(self, vals, _token=None):
        if _token is not PM_RULE_TOKEN:
            raise AccessError(_('Unauthorized PM baseline mutation refused.'))
        return super(Alter3dEquipmentPmRule, self.sudo()).write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        helper = self.env['alter3d.maint.stock.mixin']
        for vals in vals_list:
            if _RULE_GUARDED_FIELDS & set(vals):
                raise AccessError(_('PM baselines are set by the system only.'))
            eq = self.env['maintenance.equipment'].sudo().browse(vals.get('equipment_id')).exists()
            if not eq:
                raise ValidationError(_('An equipment record is required.'))
            helper._alter3d_assert_staff(eq.company_id, label='creating PM rules')
            ih = float(vals.get('interval_hours') or 0.0)
            id_ = int(vals.get('interval_days') or 0)
            if ih < 0.0 or id_ < 0:
                raise ValidationError(_('PM intervals cannot be negative.'))
            if ih <= 0.0 and id_ <= 0:
                raise ValidationError(_('Set a run-hour interval, a day interval, or both.'))
        rules = super().create(vals_list)
        today = fields.Date.context_today(rules)
        for rule in rules:
            rule._write_pm_guarded({
                'last_done_hours': rule.sudo().equipment_id.alter3d_run_hours,
                'last_done_date': today,
            }, _token=PM_RULE_TOKEN)
        return rules

    def unlink(self):
        helper = self.env['alter3d.maint.stock.mixin']
        for rule in self:
            helper._alter3d_assert_staff(
                rule.company_id, groups=(OWNER_GROUP, MANAGER_GROUP), label='deleting PM rules',
            )
            if rule.sudo().open_request_id:
                raise AccessError(_('Close or complete the open PM request before deleting this PM rule.'))
        return super().unlink()

    def write(self, vals):
        if _RULE_GUARDED_FIELDS & set(vals):
            raise AccessError(_('PM baselines can only change through completed maintenance.'))
        if {'equipment_id', 'task_type'} & set(vals):
            if any(rule.sudo().open_request_id for rule in self):
                raise AccessError(_('A PM rule with an open request cannot change equipment or task.'))
        return super().write(vals)

    @api.private
    def _alter3d_generate_request(self):
        """Create one native preventive request when due; idempotent against an open request."""
        self.ensure_one()
        self.env.cr.execute(
            'SELECT id FROM alter3d_equipment_pm_rule WHERE id = %s FOR UPDATE', (self.id,),
        )
        rule = self.sudo()
        rule.invalidate_recordset()
        if not rule.active or not rule.is_due:
            return self.env['maintenance.request']
        open_req = rule.open_request_id
        if open_req and not open_req.stage_id.done and not open_req.archive:
            return self.env['maintenance.request']
        eq = rule.equipment_id
        team = self.env['alter3d.maint.stock.mixin']._alter3d_default_team(rule.company_id)
        with authorized_maintenance_cursor(self.env.cr):
            req = self.env['maintenance.request'].sudo().with_company(rule.company_id).create({
                'name': 'PM: %s' % rule.name,
                'equipment_id': eq.id,
                'company_id': rule.company_id.id,
                'maintenance_type': 'preventive',
                'maintenance_team_id': team.id,
                'schedule_date': fields.Datetime.now(),
                'user_id': eq.technician_user_id.id or False,
                'description': rule.due_reason,
                'alter3d_pm_rule_id': rule.id,
            })
            rule._write_pm_guarded({'open_request_id': req.id}, _token=PM_RULE_TOKEN)
        self.env['alter3d.audit.log'].log_event(
            company=rule.company_id,
            event_code='PM_REQUEST_GENERATED',
            summary='Preventive maintenance request generated: %s' % rule.name,
            res_model=self._name,
            res_id=rule.id,
            details={'due_reason': rule.due_reason, 'request_id': req.id},
        )
        return req

    def action_generate_request(self):
        helper = self.env['alter3d.maint.stock.mixin']
        for rule in self:
            helper._alter3d_assert_staff(rule.company_id, label='generating PM requests')
            if not rule.is_due:
                raise ValidationError(_('PM rule "%s" is not due yet.') % rule.name)
            rule._alter3d_generate_request()
        return True

    @api.model
    @api.private
    def _alter3d_cron_generate_pm_requests(self):
        count = 0
        for rule in self.sudo().search([('active', '=', True)]):
            if not rule.is_due:
                continue
            try:
                with self.env.cr.savepoint():
                    if rule._alter3d_generate_request():
                        count += 1
            except Exception:
                _logger.exception('PM request generation failed for rule id=%s', rule.id)
        return count
