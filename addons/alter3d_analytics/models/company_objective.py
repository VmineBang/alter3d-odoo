from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .bi_privacy_mixin import FINANCIAL_BI_GROUPS_CSV


_OBJECTIVE_TOKEN = object()

_OBJECTIVE_FINANCIAL_FIELDS = frozenset({
    'target_revenue_dzd',
    'target_profit_dzd',
    'actual_revenue_dzd',
    'actual_profit_dzd',
    'revenue_attainment_pct',
    'profit_attainment_pct',
})

_OBJECTIVE_GUARDED_FIELDS = frozenset({
    'state',
    'actual_print_hours',
    'actual_completed_jobs',
    'actual_failure_rate_pct',
    'print_hours_attainment_pct',
    'actual_revenue_dzd',
    'actual_profit_dzd',
    'revenue_attainment_pct',
    'profit_attainment_pct',
})


class Alter3dCompanyObjective(models.Model):
    """P15-06: Company operational & financial objectives with real-table attainment tracking."""

    _name = 'alter3d.company.objective'
    _description = 'ALTER3D Company Operational & Financial Objectives'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'alter3d.bi.financial.privacy.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'fiscal_year desc, date_from desc, id desc'

    _alter3d_financial_fields = _OBJECTIVE_FINANCIAL_FIELDS

    name = fields.Char(string='Objective Name', required=True, tracking=True)
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one(related='company_id.currency_id', store=True, readonly=True)
    fiscal_year = fields.Integer(string='Year', required=True, default=lambda self: fields.Date.context_today(self).year)
    period_type = fields.Selection(
        selection=[('annual', 'Annual'), ('quarterly', 'Quarterly'), ('monthly', 'Monthly')],
        string='Horizon',
        required=True,
        default='annual',
    )
    date_from = fields.Date(
        string='Start Date',
        required=True,
        default=lambda self: fields.Date.context_today(self).replace(month=1, day=1),
    )
    date_to = fields.Date(
        string='End Date',
        required=True,
        default=lambda self: fields.Date.context_today(self).replace(month=12, day=31),
    )

    # Operational Targets & Actuals
    target_print_hours = fields.Float(string='Target Print Hours', digits=(12, 2), default=1000.0)
    target_completed_jobs = fields.Integer(string='Target Completed Jobs', default=200)
    target_max_failure_rate_pct = fields.Float(string='Max Failure Rate Target (%)', digits=(5, 2), default=5.0)
    actual_print_hours = fields.Float(string='Actual Print Hours', digits=(12, 2), readonly=True, default=0.0)
    actual_completed_jobs = fields.Integer(string='Actual Completed Jobs', readonly=True, default=0)
    actual_failure_rate_pct = fields.Float(string='Actual Failure Rate (%)', digits=(6, 2), readonly=True, default=0.0)
    print_hours_attainment_pct = fields.Float(string='Print Hours Attainment (%)', digits=(6, 2), readonly=True, default=0.0)

    # Financial Targets & Actuals (STRICTLY Owner & Finance ONLY)
    target_revenue_dzd = fields.Monetary(
        string='Target Net Sales HT (DA)', currency_field='currency_id', default=0.0, groups=FINANCIAL_BI_GROUPS_CSV,
    )
    target_profit_dzd = fields.Monetary(
        string='Target Accounting Profit (DA)', currency_field='currency_id', default=0.0, groups=FINANCIAL_BI_GROUPS_CSV,
    )
    actual_revenue_dzd = fields.Monetary(
        string='Actual Net Sales HT (DA)', currency_field='currency_id', readonly=True, default=0.0, groups=FINANCIAL_BI_GROUPS_CSV,
    )
    actual_profit_dzd = fields.Monetary(
        string='Actual Accounting Profit (DA)', currency_field='currency_id', readonly=True, default=0.0, groups=FINANCIAL_BI_GROUPS_CSV,
    )
    revenue_attainment_pct = fields.Float(
        string='Revenue Attainment (%)', digits=(6, 2), readonly=True, default=0.0, groups=FINANCIAL_BI_GROUPS_CSV,
    )
    profit_attainment_pct = fields.Float(
        string='Profit Attainment (%)', digits=(6, 2), readonly=True, default=0.0, groups=FINANCIAL_BI_GROUPS_CSV,
    )

    state = fields.Selection(
        selection=[('draft', 'Draft'), ('active', 'Active'), ('closed', 'Closed')],
        string='State',
        required=True,
        default='draft',
        readonly=True,
        tracking=True,
    )

    @api.constrains('date_from', 'date_to', 'target_print_hours', 'target_completed_jobs', 'target_max_failure_rate_pct')
    def _check_objective_bounds(self):
        for rec in self:
            if rec.date_to < rec.date_from:
                raise ValidationError(_('Objective End Date must be on or after Start Date.'))
            if rec.target_print_hours < 0.0 or rec.target_completed_jobs < 0 or rec.target_max_failure_rate_pct < 0.0:
                raise ValidationError(_('Objective target values cannot be negative.'))

    @api.model
    @api.private
    def _assert_objective_editor(self, company):
        if self.env.su:
            return True
        user = self.env.user
        if not user or not user.active:
            raise AccessError(_('Active user required.'))
        if company.id not in user.company_ids.ids or company.id not in self.env.companies.ids:
            raise AccessError(_('Cross-company objective operation is forbidden.'))
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_finance')
        ):
            raise AccessError(_('Only Operational Owners or Finance may create or manage company objectives.'))
        return True

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not self.env.su and (_OBJECTIVE_GUARDED_FIELDS & set(vals)):
                raise AccessError(_('RC-2: Direct assignment of objective state or actuals is forbidden.'))
            cid = vals.get('company_id') or self.env.company.id
            self._assert_objective_editor(self.env['res.company'].browse(cid))
        return super().create(vals_list)

    @api.private
    def _write_objective_guarded(self, vals, _token=None):
        if _token is not _OBJECTIVE_TOKEN:
            raise AccessError(_('RC-2: Unauthorized company objective state/actual mutation refused.'))
        return super(Alter3dCompanyObjective, self.sudo()).write(vals)

    def write(self, vals):
        if _OBJECTIVE_GUARDED_FIELDS & set(vals):
            raise AccessError(_('RC-2: Direct write to objective state or actuals is forbidden.'))
        if not self.env.su:
            for rec in self:
                rec._assert_objective_editor(rec.company_id)
                if rec.state == 'closed':
                    raise AccessError(_('Closed company objectives are immutable.'))
        return super().write(vals)

    def action_activate(self):
        for rec in self:
            rec._assert_objective_editor(rec.company_id)
            if rec.state != 'draft':
                raise ValidationError(_('Only Draft objectives can be activated.'))
            rec._write_objective_guarded({'state': 'active'}, _token=_OBJECTIVE_TOKEN)
            rec.action_refresh_actuals()
        return True

    def action_close(self):
        for rec in self:
            rec._assert_objective_editor(rec.company_id)
            if rec.state != 'active':
                raise ValidationError(_('Only Active objectives can be closed.'))
            rec.action_refresh_actuals()
            rec._write_objective_guarded({'state': 'closed'}, _token=_OBJECTIVE_TOKEN)
        return True

    def action_refresh_actuals(self):
        Snapshot = self.env['alter3d.kpi.snapshot']
        for rec in self:
            if not self.env.su and rec.company_id.id not in self.env.companies.ids:
                raise AccessError(_('Cross-company objective refresh is forbidden.'))
            as_of = min(fields.Date.context_today(self), rec.date_to)
            op = Snapshot._compute_operational_metrics([rec.company_id.id], rec.date_from, rec.date_to, as_of)
            vals = {
                'actual_print_hours': op['actual_print_hours'],
                'actual_completed_jobs': op['jobs_completed_count'],
                'actual_failure_rate_pct': op['attempt_failure_rate_pct'],
                'print_hours_attainment_pct': (
                    round((op['actual_print_hours'] / rec.target_print_hours) * 100.0, 2)
                    if rec.target_print_hours > 0.0
                    else 0.0
                ),
            }
            if self._alter3d_can_read_financial_bi():
                fin = Snapshot._compute_financial_bi_payload([rec.company_id.id], rec.date_from, rec.date_to, as_of)
                vals.update({
                    'actual_revenue_dzd': fin['invoiced_sales_untaxed_dzd'],
                    'actual_profit_dzd': fin['accounting_profit_dzd'],
                    'revenue_attainment_pct': (
                        round((fin['invoiced_sales_untaxed_dzd'] / rec.target_revenue_dzd) * 100.0, 2)
                        if rec.target_revenue_dzd > 0.0
                        else 0.0
                    ),
                    'profit_attainment_pct': (
                        round((fin['accounting_profit_dzd'] / rec.target_profit_dzd) * 100.0, 2)
                        if rec.target_profit_dzd > 0.0
                        else 0.0
                    ),
                })
            rec._write_objective_guarded(vals, _token=_OBJECTIVE_TOKEN)
        return True
