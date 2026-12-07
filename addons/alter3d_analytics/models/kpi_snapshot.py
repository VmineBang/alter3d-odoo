from datetime import datetime, time, timedelta
import json

from odoo import Command, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.fields import Domain

from .bi_privacy_mixin import FINANCIAL_BI_GROUPS_CSV


_SNAPSHOT_TOKEN = object()

DASHBOARD_SCOPE_SELECTION = [
    ('operational', 'Workshop Operational BI'),
    ('financial', 'Financial & Profitability BI (Owner / Finance Only)'),
    ('consolidated', 'Multi-Company Consolidated BI (Owner / Finance Only)'),
]

_FINANCIAL_SNAPSHOT_FIELDS = frozenset({
    'custody_cash_main_dzd',
    'custody_petty_cash_dzd',
    'custody_ccp_dzd',
    'custody_baridimob_dzd',
    'custody_bank_dzd',
    'custody_total_liquid_dzd',
    'yesterday_sales_dzd',
    'today_sales_dzd',
    'invoiced_sales_untaxed_dzd',
    'invoiced_sales_total_dzd',
    'yesterday_expenses_dzd',
    'today_expenses_dzd',
    'posted_expenses_dzd',
    'accounting_profit_dzd',
    'receivables_unpaid_dzd',
    'payables_unpaid_dzd',
    'verified_payments_collected_dzd',
    'inventory_valuation_dzd',
    'intercompany_exposure_dzd',
    'orders_confirmed_count',
    'quotations_total_count',
    'quote_to_order_conversion_pct',
    'orders_confirmed_value_dzd',
    'average_order_value_dzd',
    'pro05_margin_offbooks_dzd',
    'pro05_margin_official_tva_dzd',
    'caisse1_filament_cost_dzd',
    'caisse1_electricity_sonelgaz_dzd',
    'caisse1_wear_and_scrap_dzd',
    'caisse1_total_untouchable_dzd',
    'smoothed_fixed_expenses_dzd',
    'fayda_safya_net_profit_dzd',
    'caisse2_reinvestment_dzd',
    'caisse3_dividends_total_dzd',
    'caisse3_amine_share_dzd',
    'caisse3_chahine_share_dzd',
    'reconciliation_audit_json',
    'consolidation_label',
    'consolidated_company_ids',
    'breakdown_line_ids',
})

_OPERATIONAL_SNAPSHOT_FIELDS = frozenset({
    'total_fleet_printers',
    'active_printing_printers',
    'maintenance_hold_printers',
    'scheduled_print_hours',
    'actual_print_hours',
    'printer_utilization_pct',
    'attempts_total_count',
    'attempts_succeeded_count',
    'attempts_failed_count',
    'attempt_failure_rate_pct',
    'jobs_completed_count',
    'jobs_open_count',
    'filament_consumed_grams',
    'filament_waste_grams',
    'active_spool_remaining_grams',
    'spools_low_or_drying_count',
    'mold_tooling_warn_count',
    'mold_jobs_active_count',
    'open_pm_requests_count',
    'pm_rules_due_count',
    'open_repair_tickets_count',
    'open_client_pieces_count',
    'overdue_client_pieces_count',
    'candle_batches_active_count',
    'candle_units_good_qty',
    'shipments_active_count',
    'shipments_delivered_count',
    'shipments_returned_count',
    'cod_retour_rate_pct',
    'low_stock_products_count',
    'wa_new_leads_count',
    'wa_validated_leads_count',
    'wa_validation_rate_pct',
    'wa_lead_quotes_count',
    'wa_lead_confirmed_sales_count',
    'wa_lead_conversion_pct',
    'reconciled_at',
})

_SNAPSHOT_GUARDED_FIELDS = _FINANCIAL_SNAPSHOT_FIELDS | _OPERATIONAL_SNAPSHOT_FIELDS


class Alter3dKpiSnapshot(models.Model):
    """P15-01..P15-06: Real-table reconciled Workshop Operational vs Financial/Consolidated BI."""

    _name = 'alter3d.kpi.snapshot'
    _description = 'ALTER3D Reconciled BI KPI Snapshot'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'alter3d.bi.financial.privacy.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'as_of_date desc, id desc'

    _alter3d_financial_fields = _FINANCIAL_SNAPSHOT_FIELDS

    name = fields.Char(string='Snapshot Reference', required=True, copy=False, default='New', readonly=True)
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one(
        'res.currency',
        related='company_id.currency_id',
        store=True,
        readonly=True,
    )
    dashboard_scope = fields.Selection(
        selection=DASHBOARD_SCOPE_SELECTION,
        string='Dashboard Scope',
        required=True,
        default='operational',
        index=True,
        tracking=True,
    )
    date_from = fields.Date(
        string='Period Start',
        required=True,
        default=lambda self: fields.Date.context_today(self).replace(day=1),
    )
    date_to = fields.Date(
        string='Period End',
        required=True,
        default=fields.Date.context_today,
    )
    as_of_date = fields.Date(
        string='As-Of Date',
        required=True,
        default=fields.Date.context_today,
    )
    capacity_hours_per_day = fields.Float(
        string='Printer Capacity (h/day)',
        digits=(6, 2),
        default=16.0,
        required=True,
    )
    reconciled_at = fields.Datetime(string='Reconciled Timestamp', readonly=True, copy=False)

    # ------------------------------------------------------------------
    # Workshop Operational Metrics (ZERO money / cost / margin data)
    # ------------------------------------------------------------------
    total_fleet_printers = fields.Integer(string='Owned Fleet Printers', readonly=True, default=0)
    active_printing_printers = fields.Integer(string='Printing Now', readonly=True, default=0)
    maintenance_hold_printers = fields.Integer(string='Printers on Maintenance Hold', readonly=True, default=0)
    scheduled_print_hours = fields.Float(string='Scheduled Print Hours', digits=(12, 2), readonly=True, default=0.0)
    actual_print_hours = fields.Float(string='Actual Print Hours', digits=(12, 2), readonly=True, default=0.0)
    printer_utilization_pct = fields.Float(string='Printer Utilization (%)', digits=(6, 2), readonly=True, default=0.0)

    attempts_total_count = fields.Integer(string='Print Attempts', readonly=True, default=0)
    attempts_succeeded_count = fields.Integer(string='Succeeded Attempts', readonly=True, default=0)
    attempts_failed_count = fields.Integer(string='Failed Attempts', readonly=True, default=0)
    attempt_failure_rate_pct = fields.Float(string='Attempt Failure Rate (%)', digits=(6, 2), readonly=True, default=0.0)
    jobs_completed_count = fields.Integer(string='Jobs Completed / Delivered', readonly=True, default=0)
    jobs_open_count = fields.Integer(string='Jobs Open in Workshop', readonly=True, default=0)

    filament_consumed_grams = fields.Float(string='Filament Consumed (g)', digits=(14, 2), readonly=True, default=0.0)
    filament_waste_grams = fields.Float(string='Filament Waste (g)', digits=(14, 2), readonly=True, default=0.0)
    active_spool_remaining_grams = fields.Float(string='Active Spools Remaining (g)', digits=(14, 2), readonly=True, default=0.0)
    spools_low_or_drying_count = fields.Integer(string='Spools Low / Needs Drying', readonly=True, default=0)

    mold_tooling_warn_count = fields.Integer(string='Mold Shot Warnings (>=80% / Retired)', readonly=True, default=0)
    mold_jobs_active_count = fields.Integer(string='Active Mold Jobs', readonly=True, default=0)

    open_pm_requests_count = fields.Integer(string='Open PM Requests', readonly=True, default=0)
    pm_rules_due_count = fields.Integer(string='PM Rules Due', readonly=True, default=0)
    open_repair_tickets_count = fields.Integer(string='Open Customer Repairs', readonly=True, default=0)
    open_client_pieces_count = fields.Integer(string='Open Client Pieces (INTAKE-01)', readonly=True, default=0)
    overdue_client_pieces_count = fields.Integer(string='Overdue Client Pieces', readonly=True, default=0)

    candle_batches_active_count = fields.Integer(string='Active Candle Batches', readonly=True, default=0)
    candle_units_good_qty = fields.Float(string='Good Candles Produced', digits=(12, 2), readonly=True, default=0.0)

    shipments_active_count = fields.Integer(string='Active Shipments', readonly=True, default=0)
    shipments_delivered_count = fields.Integer(string='Delivered Shipments', readonly=True, default=0)
    shipments_returned_count = fields.Integer(string='Returned (Retour) Shipments', readonly=True, default=0)
    cod_retour_rate_pct = fields.Float(string='COD Retour Rate (%)', digits=(6, 2), readonly=True, default=0.0)
    low_stock_products_count = fields.Integer(string='Low-Stock Rules Triggered', readonly=True, default=0)

    # WhatsApp Auto-Onboarding Lead Funnel Metrics (Operational — Zero Financial Data)
    wa_new_leads_count = fields.Integer(string='Nouveaux Leads WhatsApp', readonly=True, default=0)
    wa_validated_leads_count = fields.Integer(string='Fiches Clients Validées (WA)', readonly=True, default=0)
    wa_validation_rate_pct = fields.Float(string='Taux Validation Fiche WA (%)', digits=(6, 2), readonly=True, default=0.0)
    wa_lead_quotes_count = fields.Integer(string='Devis Générés (Leads WA)', readonly=True, default=0)
    wa_lead_confirmed_sales_count = fields.Integer(string='Commandes Confirmées (Leads WA)', readonly=True, default=0)
    wa_lead_conversion_pct = fields.Float(string='Conversion Lead WA -> Vente (%)', digits=(6, 2), readonly=True, default=0.0)

    # ------------------------------------------------------------------
    # Financial & Consolidated Metrics (STRICTLY Owner & Finance ONLY)
    # ------------------------------------------------------------------
    custody_cash_main_dzd = fields.Monetary(string='Main Cash Balance (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    custody_petty_cash_dzd = fields.Monetary(string='Petty Cash Balance (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    custody_ccp_dzd = fields.Monetary(string='CCP Balance (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    custody_baridimob_dzd = fields.Monetary(string='BaridiMob Balance (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    custody_bank_dzd = fields.Monetary(string='Bank Balance (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    custody_total_liquid_dzd = fields.Monetary(string='Total Liquid Custody (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)

    yesterday_sales_dzd = fields.Monetary(string='Yesterday Invoiced Sales (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    today_sales_dzd = fields.Monetary(string='Today Invoiced Sales (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    invoiced_sales_untaxed_dzd = fields.Monetary(string='Period Net Sales HT (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    invoiced_sales_total_dzd = fields.Monetary(string='Period Gross Invoiced (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)

    yesterday_expenses_dzd = fields.Monetary(string='Yesterday Posted Expenses (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    today_expenses_dzd = fields.Monetary(string='Today Posted Expenses (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    posted_expenses_dzd = fields.Monetary(string='Period Posted Expenses (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    accounting_profit_dzd = fields.Monetary(string='Period Accounting Profit (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)

    receivables_unpaid_dzd = fields.Monetary(string='Unpaid Customer Receivables (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    payables_unpaid_dzd = fields.Monetary(string='Unpaid Supplier Payables (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    verified_payments_collected_dzd = fields.Monetary(string='Verified Payments Collected (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    inventory_valuation_dzd = fields.Monetary(string='Inventory Stock Valuation (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    intercompany_exposure_dzd = fields.Monetary(string='Inter-Company Balance Exposure (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)

    orders_confirmed_count = fields.Integer(string='Confirmed Orders', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    quotations_total_count = fields.Integer(string='Total Quotations', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    quote_to_order_conversion_pct = fields.Float(string='Quote->Order Conversion (%)', digits=(6, 2), readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    orders_confirmed_value_dzd = fields.Monetary(string='Confirmed Orders Value HT (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    average_order_value_dzd = fields.Monetary(string='Average Order Value (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    pro05_margin_offbooks_dzd = fields.Monetary(string='PRO-05 Margin Off-Books (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    pro05_margin_official_tva_dzd = fields.Monetary(string='PRO-05 Margin Official 19% TVA + Timbre (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)

    # La Règle des 3 Caisses (Fayda Safya) — Strictly Owner & Finance ONLY
    caisse1_filament_cost_dzd = fields.Monetary(
        string='Caisse 1 — Coût Filament Réel (DA)',
        currency_field='currency_id',
        readonly=True,
        groups=FINANCIAL_BI_GROUPS_CSV,
    )
    caisse1_electricity_sonelgaz_dzd = fields.Monetary(
        string='Caisse 1 — Électricité Sonelgaz (DA)',
        currency_field='currency_id',
        readonly=True,
        groups=FINANCIAL_BI_GROUPS_CSV,
    )
    caisse1_wear_and_scrap_dzd = fields.Monetary(
        string='Caisse 1 — Usure Machines & Chutes (DA)',
        currency_field='currency_id',
        readonly=True,
        groups=FINANCIAL_BI_GROUPS_CSV,
    )
    caisse1_total_untouchable_dzd = fields.Monetary(
        string='Caisse 1 — Total Production Intouchable (DA)',
        currency_field='currency_id',
        readonly=True,
        groups=FINANCIAL_BI_GROUPS_CSV,
    )
    smoothed_fixed_expenses_dzd = fields.Monetary(
        string='Charges Fixes Lissées (Kra & Reçus, DA)',
        currency_field='currency_id',
        readonly=True,
        groups=FINANCIAL_BI_GROUPS_CSV,
    )
    fayda_safya_net_profit_dzd = fields.Monetary(
        string='Fayda Safya — Bénéfice Net Réel (DA)',
        currency_field='currency_id',
        readonly=True,
        groups=FINANCIAL_BI_GROUPS_CSV,
    )
    caisse2_reinvestment_dzd = fields.Monetary(
        string='Caisse 2 — Réinvestissement & Croissance (DA)',
        currency_field='currency_id',
        readonly=True,
        groups=FINANCIAL_BI_GROUPS_CSV,
    )
    caisse3_dividends_total_dzd = fields.Monetary(
        string='Caisse 3 — Dividendes Associés Total (DA)',
        currency_field='currency_id',
        readonly=True,
        groups=FINANCIAL_BI_GROUPS_CSV,
    )
    caisse3_amine_share_dzd = fields.Monetary(
        string='Caisse 3 — Part Amine (DA)',
        currency_field='currency_id',
        readonly=True,
        groups=FINANCIAL_BI_GROUPS_CSV,
    )
    caisse3_chahine_share_dzd = fields.Monetary(
        string='Caisse 3 — Part Chahine (DA)',
        currency_field='currency_id',
        readonly=True,
        groups=FINANCIAL_BI_GROUPS_CSV,
    )
    reconciliation_audit_json = fields.Text(
        string='Audit Réconciliation 3 Caisses (JSON — 0.00 DA Drift)',
        readonly=True,
        groups=FINANCIAL_BI_GROUPS_CSV,
    )

    consolidation_label = fields.Char(string='Consolidation Scope Label', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    consolidated_company_ids = fields.Many2many(
        'res.company',
        'alter3d_kpi_snapshot_company_rel',
        'snapshot_id',
        'company_id',
        string='Consolidated Companies',
        readonly=True,
        groups=FINANCIAL_BI_GROUPS_CSV,
    )
    breakdown_line_ids = fields.One2many(
        'alter3d.kpi.breakdown.line',
        'snapshot_id',
        string='Channel, Source, Customer & Company Breakdowns',
        readonly=True,
        groups=FINANCIAL_BI_GROUPS_CSV,
    )

    @api.constrains('date_from', 'date_to', 'capacity_hours_per_day')
    def _check_snapshot_params(self):
        for rec in self:
            if rec.date_to < rec.date_from:
                raise ValidationError(_('Period End must be on or after Period Start.'))
            if rec.capacity_hours_per_day <= 0.0 or rec.capacity_hours_per_day > 24.0:
                raise ValidationError(_('Printer daily capacity must be between 0.1 and 24 hours.'))

    @api.model
    @api.private
    def _assert_scope_allowed(self, scope):
        if scope in ('financial', 'consolidated') and not self._alter3d_can_read_financial_bi():
            raise AccessError(_(
                'P15-03 Access Denied: Financial and Consolidated BI dashboards are restricted strictly to Owner and Finance.'
            ))

    @api.model
    @api.private
    def _check_domain_no_non_op_scope(self, domain):
        if not domain or self._alter3d_can_read_financial_bi():
            return
        try:
            for cond in Domain(domain).iter_conditions():
                if cond.field_expr == 'dashboard_scope':
                    val = cond.value
                    vals = val if isinstance(val, (list, tuple, set)) else [val]
                    if any(v in ('financial', 'consolidated') for v in vals) or cond.operator in ('!=', 'not in'):
                        raise AccessError(_('P15-03 Access Denied: Querying financial or consolidated snapshots is forbidden.'))
        except AccessError:
            raise
        except Exception:
            pass

    @api.model_create_multi
    def create(self, vals_list):
        seq_sudo = self.env['ir.sequence'].sudo()
        prepared = []
        for vals in vals_list:
            v = dict(vals)
            scope = v.get('dashboard_scope', 'operational')
            self._assert_scope_allowed(scope)
            if not self.env.su and (_SNAPSHOT_GUARDED_FIELDS & set(v)):
                raise AccessError(_('RC-2: KPI values cannot be hand-written; use Compute / Reconcile Snapshot.'))
            if not v.get('name') or v['name'] == 'New':
                v['name'] = seq_sudo.next_by_code('alter3d.kpi.snapshot') or 'KPI-00001'
            prepared.append(v)
        return super().create(prepared)

    @api.private
    def _write_snapshot_guarded(self, vals, _token=None):
        if _token is not _SNAPSHOT_TOKEN:
            raise AccessError(_('RC-2: Unauthorized KPI snapshot mutation refused.'))
        return super(Alter3dKpiSnapshot, self.sudo()).write(vals)

    def read(self, fields=None, load='_classic_read'):
        if not self._alter3d_can_read_financial_bi():
            for rec in self.sudo():
                if rec.dashboard_scope != 'operational':
                    raise AccessError(_(
                        'P15-03 Access Denied: Financial and Consolidated BI snapshots are forbidden for your role.'
                    ))
        return super().read(fields=fields, load=load)

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None, *, active_test=True, bypass_access=False):
        if not bypass_access:
            self._check_domain_no_non_op_scope(domain)
        return super()._search(
            domain, offset=offset, limit=limit, order=order, active_test=active_test, bypass_access=bypass_access
        )

    @api.model
    def _read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        self._check_domain_no_non_op_scope(domain)
        return super()._read_group(
            domain, groupby=groupby, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    def write(self, vals):
        if _SNAPSHOT_GUARDED_FIELDS & set(vals):
            raise AccessError(_('RC-2: Reconciled KPI metrics are read-only and cannot be edited manually.'))
        if 'dashboard_scope' in vals:
            self._assert_scope_allowed(vals['dashboard_scope'])
        if not self.env.su and not self._alter3d_can_read_financial_bi():
            for rec in self.sudo():
                if rec.dashboard_scope != 'operational':
                    raise AccessError(_('P15-03 Access Denied: Cannot modify financial BI snapshots.'))
        return super().write(vals)

    def unlink(self):
        if not self.env.su and not self._alter3d_can_read_financial_bi():
            for rec in self.sudo():
                if rec.dashboard_scope != 'operational':
                    raise AccessError(_('P15-03 Access Denied: Cannot delete financial BI snapshots.'))
        return super().unlink()

    @api.model
    @api.private
    def _compute_operational_metrics(self, company_ids, date_from, date_to, as_of_date, capacity_hours_per_day=16.0):
        """Reconcile workshop operational KPIs directly against real Odoo models (zero money/cost)."""
        dt_from = datetime.combine(date_from, time.min)
        dt_to = datetime.combine(date_to, time.max)
        days = max(1, (date_to - date_from).days + 1)

        Printer = self.env['alter3d.printer'].sudo()
        printers = Printer.search([
            ('company_id', 'in', company_ids),
            ('ownership_type', '=', 'owned_fleet'),
            ('operational_state', '!=', 'retired'),
        ])
        total_printers = len(printers)
        active_printing = len(printers.filtered(lambda p: p.operational_state == 'printing'))
        maint_hold = len(printers.filtered(lambda p: p.maintenance_hold or p.operational_state == 'maintenance_hold'))

        Slot = self.env['alter3d.printer.queue.slot'].sudo()
        slots = Slot.search([
            ('company_id', 'in', company_ids),
            ('state', 'in', ('active', 'completed')),
            ('scheduled_start', '<=', dt_to),
            ('scheduled_end', '>=', dt_from),
        ])
        sched_hours = sum(
            max(0.0, (s.scheduled_end - s.scheduled_start).total_seconds() / 3600.0)
            for s in slots
            if s.scheduled_start and s.scheduled_end
        )

        Attempt = self.env['alter3d.print.attempt'].sudo()
        all_attempts = Attempt.search([
            ('company_id', 'in', company_ids),
            ('state', '!=', 'cancelled'),
        ])
        period_attempts = all_attempts.filtered(
            lambda a: dt_from <= (a.finished_at or a.started_at or a.create_date) <= dt_to
        )
        att_total = len(period_attempts)
        att_ok = len(period_attempts.filtered(lambda a: a.state == 'succeeded'))
        att_fail = len(period_attempts.filtered(lambda a: a.state == 'failed'))
        actual_hrs = sum(float(a.actual_hours or 0.0) for a in period_attempts)
        fail_rate = round((att_fail / float(att_total)) * 100.0, 2) if att_total else 0.0

        denom_hours = total_printers * days * float(capacity_hours_per_day or 16.0)
        used_hours = actual_hrs if actual_hrs > 0.0 else sched_hours
        util_pct = min(100.0, round((used_hours / denom_hours) * 100.0, 2)) if denom_hours > 0.0 else 0.0

        Job = self.env['alter3d.print.job'].sudo()
        jobs_done = Job.search_count([('company_id', 'in', company_ids), ('state', 'in', ('ready', 'delivered'))])
        jobs_open = Job.search_count([
            ('company_id', 'in', company_ids),
            ('state', 'in', ('approved', 'queued', 'printing', 'postproc', 'qc_pending')),
        ])

        Cons = self.env['alter3d.filament.consumption'].sudo()
        cons_recs = Cons.search([
            ('company_id', 'in', company_ids),
            ('create_date', '>=', dt_from),
            ('create_date', '<=', dt_to),
        ])
        fil_grams = sum(float(c.consumed_grams or 0.0) for c in cons_recs)
        waste_grams = sum(float(c.consumed_grams or 0.0) for c in cons_recs.filtered('is_waste'))

        Spool = self.env['alter3d.filament.spool'].sudo()
        active_spools = Spool.search([('company_id', 'in', company_ids), ('state', '=', 'active')])
        rem_grams = sum(float(s.remaining_grams or 0.0) for s in active_spools)
        all_spools = Spool.search([('company_id', 'in', company_ids), ('state', 'in', ('active', 'depleted'))])
        low_dry_spools = len(all_spools.filtered(lambda s: s.needs_drying or s.state == 'depleted' or float(s.remaining_grams or 0.0) <= 150.0))

        Tooling = self.env['alter3d.mold.tooling'].sudo()
        mold_warns = Tooling.search_count([
            ('company_id', 'in', company_ids),
            ('shot_life_alert', 'in', ('warn_80', 'retired_limit')),
        ])
        mold_active = self.env['alter3d.mold.job'].sudo().search_count([
            ('company_id', 'in', company_ids),
            ('state', 'in', ('master_ready', 'in_production', 'curing', 'qc_pending')),
        ])

        open_pm = self.env['maintenance.request'].sudo().search_count([
            ('company_id', 'in', company_ids),
            ('archive', '=', False),
            ('stage_id.done', '=', False),
        ])
        pm_rules_due = len(
            self.env['alter3d.equipment.pm.rule'].sudo().search([
                ('company_id', 'in', company_ids),
                ('active', '=', True),
            ]).filtered('is_due')
        )
        open_repairs = self.env['alter3d.repair.ticket'].sudo().search_count([
            ('company_id', 'in', company_ids),
            ('state', 'not in', ('delivered', 'rejected', 'cancelled')),
        ])

        Piece = self.env['alter3d.client.piece'].sudo()
        open_pieces = Piece.search_count([
            ('company_id', 'in', company_ids),
            ('state', 'in', ('draft', 'received', 'in_work', 'ready_for_return')),
        ])
        overdue_pieces = Piece.search_count([
            ('company_id', 'in', company_ids),
            ('state', 'in', ('received', 'in_work', 'ready_for_return')),
            ('expected_return_date', '<', as_of_date),
        ])

        Batch = self.env['alter3d.candle.batch'].sudo()
        batches_active = Batch.search_count([
            ('company_id', 'in', company_ids),
            ('state', 'in', ('confirmed', 'curing')),
        ])
        candle_good = sum(
            float(b.good_qty or 0.0)
            for b in Batch.search([('company_id', 'in', company_ids), ('state', 'in', ('curing', 'ready'))]).filtered(
                lambda b: dt_from <= (b.produced_at or b.create_date) <= dt_to
            )
        )

        Ship = self.env['alter3d.shipment'].sudo()
        ships_active = Ship.search_count([
            ('company_id', 'in', company_ids),
            ('state', 'in', ('booked', 'in_transit', 'at_stop_desk')),
        ])
        ships_deliv = Ship.search_count([('company_id', 'in', company_ids), ('state', '=', 'delivered')])
        ships_ret = Ship.search_count([('company_id', 'in', company_ids), ('state', '=', 'returned')])
        cod_deliv = Ship.search_count([('company_id', 'in', company_ids), ('is_cod', '=', True), ('state', '=', 'delivered')])
        cod_ret = Ship.search_count([('company_id', 'in', company_ids), ('is_cod', '=', True), ('state', '=', 'returned')])
        ret_rate = round((cod_ret / float(cod_deliv + cod_ret)) * 100.0, 2) if (cod_deliv + cod_ret) else 0.0

        Orderpoint = self.env['stock.warehouse.orderpoint'].sudo()
        low_stock_cnt = 0
        for op in Orderpoint.search([('company_id', 'in', company_ids), ('active', '=', True)]):
            if float(op.qty_on_hand or 0.0) <= float(op.product_min_qty or 0.0):
                low_stock_cnt += 1

        wa_new = 0
        wa_validated = 0
        wa_val_rate = 0.0
        wa_quotes = 0
        wa_conf_sales = 0
        wa_conv_pct = 0.0
        if 'alter3d.whatsapp.onboarding' in self.env:
            Onb = self.env['alter3d.whatsapp.onboarding'].sudo()
            onb_recs = Onb.search([
                ('company_id', 'in', company_ids),
                ('create_date', '>=', dt_from),
                ('create_date', '<=', dt_to),
            ])
            wa_new = len(onb_recs)
            val_recs = onb_recs.filtered(lambda r: r.state == 'validated')
            wa_validated = len(val_recs)
            wa_val_rate = round((wa_validated / float(wa_new)) * 100.0, 2) if wa_new else 0.0
            wa_partner_ids = sorted({r.partner_id.id for r in onb_recs if r.partner_id})
            if wa_partner_ids:
                wa_orders = self.env['sale.order'].sudo().search([
                    ('company_id', 'in', company_ids),
                    ('partner_id', 'in', wa_partner_ids),
                    ('date_order', '>=', dt_from),
                    ('date_order', '<=', dt_to),
                    ('state', '!=', 'cancel'),
                ])
                wa_quotes = len(wa_orders)
                wa_conf_sales = len(wa_orders.filtered(lambda o: o.state in ('sale', 'done')))
                wa_conv_pct = min(100.0, round((wa_conf_sales / float(wa_new)) * 100.0, 2)) if wa_new else 0.0

        return {
            'total_fleet_printers': total_printers,
            'active_printing_printers': active_printing,
            'maintenance_hold_printers': maint_hold,
            'scheduled_print_hours': round(sched_hours, 2),
            'actual_print_hours': round(actual_hrs, 2),
            'printer_utilization_pct': util_pct,
            'attempts_total_count': att_total,
            'attempts_succeeded_count': att_ok,
            'attempts_failed_count': att_fail,
            'attempt_failure_rate_pct': fail_rate,
            'jobs_completed_count': jobs_done,
            'jobs_open_count': jobs_open,
            'filament_consumed_grams': round(fil_grams, 2),
            'filament_waste_grams': round(waste_grams, 2),
            'active_spool_remaining_grams': round(rem_grams, 2),
            'spools_low_or_drying_count': low_dry_spools,
            'mold_tooling_warn_count': mold_warns,
            'mold_jobs_active_count': mold_active,
            'open_pm_requests_count': open_pm,
            'pm_rules_due_count': pm_rules_due,
            'open_repair_tickets_count': open_repairs,
            'open_client_pieces_count': open_pieces,
            'overdue_client_pieces_count': overdue_pieces,
            'candle_batches_active_count': batches_active,
            'candle_units_good_qty': round(candle_good, 2),
            'shipments_active_count': ships_active,
            'shipments_delivered_count': ships_deliv,
            'shipments_returned_count': ships_ret,
            'cod_retour_rate_pct': ret_rate,
            'low_stock_products_count': low_stock_cnt,
            'wa_new_leads_count': wa_new,
            'wa_validated_leads_count': wa_validated,
            'wa_validation_rate_pct': wa_val_rate,
            'wa_lead_quotes_count': wa_quotes,
            'wa_lead_confirmed_sales_count': wa_conf_sales,
            'wa_lead_conversion_pct': wa_conv_pct,
            'reconciled_at': fields.Datetime.now(),
        }

    @api.model
    @api.private
    def _compute_financial_bi_payload(self, company_ids, date_from, date_to, as_of_date):
        """P15-03/05/06: Strictly Owner/Finance-gated computation against real GL, Custody, Sales, & Stock tables."""
        if not self._alter3d_can_read_financial_bi():
            raise AccessError(_('P15-03 Access Denied: Financial BI computation requires Owner or Finance role.'))

        dt_from = datetime.combine(date_from, time.min)
        dt_to = datetime.combine(date_to, time.max)
        yesterday = as_of_date - timedelta(days=1)

        # 1. Custody Cash / Petty Cash / CCP / BaridiMob / Bank balances (real posted move lines)
        Journal = self.env['account.journal'].sudo()
        MoveLine = self.env['account.move.line'].sudo()
        custody_totals = {
            'cash_main': 0.0,
            'petty_cash': 0.0,
            'ccp': 0.0,
            'baridimob': 0.0,
            'bank': 0.0,
        }
        journals = Journal.search([
            ('company_id', 'in', company_ids),
            ('alter3d_custody_type', 'in', tuple(custody_totals.keys())),
        ])
        for jrn in journals:
            acc = jrn.default_account_id
            if not acc:
                continue
            lines = MoveLine.search([
                ('company_id', '=', jrn.company_id.id),
                ('account_id', '=', acc.id),
                ('parent_state', '=', 'posted'),
                ('date', '<=', as_of_date),
            ])
            bal = sum(float(l.debit or 0.0) - float(l.credit or 0.0) for l in lines)
            custody_totals[jrn.alter3d_custody_type] += bal

        total_liquid = sum(custody_totals.values())

        # 2. Invoiced Sales (posted out_invoice / out_refund), Receivables & Payables
        Move = self.env['account.move'].sudo()
        posted_sales = Move.search([
            ('company_id', 'in', company_ids),
            ('state', '=', 'posted'),
            ('move_type', 'in', ('out_invoice', 'out_refund')),
            ('invoice_date', '>=', date_from),
            ('invoice_date', '<=', date_to),
        ])
        period_sales_ht = sum(float(m.amount_untaxed_signed or 0.0) for m in posted_sales)
        period_sales_ttc = sum(float(m.amount_total_signed or 0.0) for m in posted_sales)
        yest_sales = sum(float(m.amount_untaxed_signed or 0.0) for m in posted_sales.filtered(lambda m: m.invoice_date == yesterday))
        today_sales = sum(float(m.amount_untaxed_signed or 0.0) for m in posted_sales.filtered(lambda m: m.invoice_date == as_of_date))

        unpaid_ar = sum(
            max(0.0, float(m.amount_residual_signed or 0.0))
            for m in Move.search([
                ('company_id', 'in', company_ids),
                ('state', '=', 'posted'),
                ('move_type', '=', 'out_invoice'),
                ('payment_state', 'in', ('not_paid', 'partial')),
            ])
        )
        unpaid_ap = sum(
            abs(float(m.amount_residual_signed or 0.0))
            for m in Move.search([
                ('company_id', 'in', company_ids),
                ('state', '=', 'posted'),
                ('move_type', '=', 'in_invoice'),
                ('payment_state', 'in', ('not_paid', 'partial')),
            ])
        )

        # 3. Posted GL Expenses (posted expense accounts: bills + petty cash)
        exp_lines = MoveLine.search([
            ('company_id', 'in', company_ids),
            ('parent_state', '=', 'posted'),
            ('account_id.account_type', 'in', ('expense', 'expense_direct_cost', 'expense_depreciation')),
            ('date', '>=', date_from),
            ('date', '<=', date_to),
        ])
        period_exp = sum(float(l.debit or 0.0) - float(l.credit or 0.0) for l in exp_lines)
        yest_exp = sum(float(l.debit or 0.0) - float(l.credit or 0.0) for l in exp_lines.filtered(lambda l: l.date == yesterday))
        today_exp = sum(float(l.debit or 0.0) - float(l.credit or 0.0) for l in exp_lines.filtered(lambda l: l.date == as_of_date))

        # 4. Verified customer payments (distinct from invoiced sales per Package K §6)
        verified_payment_recs = self.env['alter3d.sale.payment'].sudo().search([
            ('company_id', 'in', company_ids),
            ('state', '=', 'verified'),
            ('date', '>=', date_from),
            ('date', '<=', date_to),
        ])
        verified_payments = sum(float(p.amount or 0.0) for p in verified_payment_recs)

        # 5. Inventory Valuation (internal locations only)
        Quant = self.env['stock.quant'].sudo()
        inv_val = sum(
            float(q.quantity or 0.0) * float(q.product_id.standard_price or 0.0)
            for q in Quant.search([
                ('company_id', 'in', company_ids),
                ('location_id.usage', '=', 'internal'),
                ('quantity', '>', 0.0),
            ])
        )

        # 6. Inter-company posted gross exposure
        ico_exposure = sum(
            float(e.amount or 0.0)
            for e in self.env['alter3d.intercompany.entry'].sudo().search([
                ('state', '=', 'posted'),
                '|', ('company_id', 'in', company_ids), ('counterparty_company_id', 'in', company_ids),
                ('date', '<=', as_of_date),
            ])
        )

        # 7. Commercial Orders, Conversion, AOV & PRO-05 Dual Margins
        Order = self.env['sale.order'].sudo()
        all_quotes = Order.search([
            ('company_id', 'in', company_ids),
            ('date_order', '>=', dt_from),
            ('date_order', '<=', dt_to),
            ('state', '!=', 'cancel'),
        ])
        confirmed_orders = all_quotes.filtered(lambda o: o.state in ('sale', 'done'))
        quotes_cnt = len(all_quotes)
        conf_cnt = len(confirmed_orders)
        conv_pct = round((conf_cnt / float(quotes_cnt)) * 100.0, 2) if quotes_cnt else 0.0
        conf_val = sum(float(o.amount_untaxed or 0.0) for o in confirmed_orders)
        aov = round(conf_val / float(conf_cnt), 2) if conf_cnt else 0.0
        pro05_off = sum(float(o.alter3d_margin_preview_offbooks or 0.0) for o in confirmed_orders)
        pro05_tva = sum(float(o.alter3d_margin_preview_official_tva or 0.0) for o in confirmed_orders)

        # 8. La Règle des 3 Caisses (Fayda Safya) — Reconciled to 0.00 DA
        Attempt = self.env['alter3d.print.attempt'].sudo()
        Slot = self.env['alter3d.printer.queue.slot'].sudo()
        Cons = self.env['alter3d.filament.consumption'].sudo()
        uom_gram = self.env.ref('uom.product_uom_gram', raise_if_not_found=False)
        uom_kg = self.env.ref('uom.product_uom_kgm', raise_if_not_found=False)

        c1_fil_sum = 0.0
        c1_elec_sum = 0.0
        c1_wear_sum = 0.0
        total_used_print_hours = 0.0

        for co in self.env['res.company'].sudo().browse(company_ids):
            co_attempts = Attempt.search([
                ('company_id', '=', co.id),
                ('state', '!=', 'cancelled'),
            ]).filtered(lambda a: dt_from <= (a.finished_at or a.started_at or a.create_date) <= dt_to)
            co_actual_hrs = sum(float(a.actual_hours or 0.0) for a in co_attempts)
            if co_actual_hrs > 0.0:
                co_hours = co_actual_hrs
            else:
                co_slots = Slot.search([
                    ('company_id', '=', co.id),
                    ('state', 'in', ('active', 'completed')),
                    ('scheduled_start', '<=', dt_to),
                    ('scheduled_end', '>=', dt_from),
                ])
                co_hours = sum(
                    max(0.0, (s.scheduled_end - s.scheduled_start).total_seconds() / 3600.0)
                    for s in co_slots
                    if s.scheduled_start and s.scheduled_end
                )
            total_used_print_hours += co_hours

            co_cons = Cons.search([
                ('company_id', '=', co.id),
                ('create_date', '>=', dt_from),
                ('create_date', '<=', dt_to),
            ])
            co_fil_raw = 0.0
            for c in co_cons:
                grams = max(0.0, float(c.consumed_grams or 0.0))
                if grams <= 0.0:
                    continue
                spool = c.spool_id
                if spool and float(spool.spool_purchase_cost_dzd or 0.0) > 0.0:
                    init_g = max(1.0, float(spool.initial_net_grams or 1000.0))
                    co_fil_raw += grams * (float(spool.spool_purchase_cost_dzd) / init_g)
                elif spool and spool.product_id and float(spool.product_id.with_company(co).standard_price or 0.0) > 0.0:
                    prod = spool.product_id.with_company(co)
                    std_price = float(prod.standard_price)
                    if uom_gram and prod.uom_id == uom_gram:
                        co_fil_raw += grams * (std_price if std_price <= 100.0 else (std_price / 1000.0))
                    elif uom_kg and prod.uom_id == uom_kg:
                        co_fil_raw += grams * (std_price / 1000.0)
                    else:
                        init_g = max(1.0, float(spool.initial_net_grams or 1000.0))
                        co_fil_raw += grams * (std_price / init_g)
                elif float(c.cost_snapshot_dzd or 0.0) > 0.0:
                    co_fil_raw += float(c.cost_snapshot_dzd)
                elif spool and float(spool.unit_cost_per_g or 0.0) > 0.0:
                    co_fil_raw += grams * float(spool.unit_cost_per_g)

            avg_kw = float(co.alter3d_bambu_avg_kw if 'alter3d_bambu_avg_kw' in co._fields and co.alter3d_bambu_avg_kw is not None else 0.11)
            kwh_ttc = float(co.alter3d_sonelgaz_kwh_ttc_dzd if 'alter3d_sonelgaz_kwh_ttc_dzd' in co._fields and co.alter3d_sonelgaz_kwh_ttc_dzd is not None else 6.52)
            wear_hr = float(co.alter3d_wear_reserve_per_hr_dzd if 'alter3d_wear_reserve_per_hr_dzd' in co._fields and co.alter3d_wear_reserve_per_hr_dzd is not None else 35.0)
            scrap_pct = float(co.alter3d_scrap_reserve_pct if 'alter3d_scrap_reserve_pct' in co._fields and co.alter3d_scrap_reserve_pct is not None else 8.0)

            co_fil = round(co_fil_raw, 2)
            co_elec = round(co_hours * avg_kw * kwh_ttc, 2)
            co_wear = round(co_hours * wear_hr + co_fil * (scrap_pct / 100.0), 2)
            c1_fil_sum += co_fil
            c1_elec_sum += co_elec
            c1_wear_sum += co_wear

        caisse1_fil = round(c1_fil_sum, 2)
        caisse1_elec = round(c1_elec_sum, 2)
        caisse1_wear = round(c1_wear_sum, 2)
        caisse1_total = round(caisse1_fil + caisse1_elec + caisse1_wear, 2)

        # Smoothed Fixed Expenses: pro-rated posted alter3d.petty.cash.expense + non-COGS GL expenses not duplicated by petty cash
        PettyCash = self.env['alter3d.petty.cash.expense'].sudo()
        all_pce_with_moves = PettyCash.search([
            ('company_id', 'in', company_ids),
            ('move_id', '!=', False),
        ])
        pce_move_ids = set(all_pce_with_moves.mapped('move_id').ids)

        posted_pce = PettyCash.search([
            ('company_id', 'in', company_ids),
            ('state', '=', 'posted'),
            ('date', '<=', date_to),
        ])
        ym_from = date_from.year * 12 + (date_from.month - 1)
        ym_to = date_to.year * 12 + (date_to.month - 1)
        pce_smoothed_sum = 0.0
        for pce in posted_pce:
            spread_n = max(1, int(pce.spread_months or '1')) if 'spread_months' in pce._fields else 1
            if spread_n == 1:
                if date_from <= pce.date <= date_to:
                    pce_smoothed_sum += round(float(pce.amount or 0.0), 2)
            else:
                ym_exp = pce.date.year * 12 + (pce.date.month - 1)
                last_ym = ym_exp + spread_n - 1
                ov_start = max(ym_exp, ym_from)
                ov_end = min(last_ym, ym_to)
                covered_months = max(0, ov_end - ov_start + 1)
                if covered_months > 0:
                    # Penny-exact: the final month absorbs the rounding remainder so every spread sums to the total.
                    total_amt = round(float(pce.amount or 0.0), 2)
                    base_m = round(total_amt / spread_n, 2)
                    last_m = round(total_amt - base_m * (spread_n - 1), 2)
                    covers_last = ov_end == last_ym
                    pce_smoothed_sum += round(
                        base_m * (covered_months - (1 if covers_last else 0)) + (last_m if covers_last else 0.0), 2,
                    )

        non_cogs_gl_lines = exp_lines.filtered(
            lambda l: l.account_id.account_type in ('expense', 'expense_depreciation')
            and l.move_id.id not in pce_move_ids
        )
        gl_non_cogs_other = round(
            sum(float(l.debit or 0.0) - float(l.credit or 0.0) for l in non_cogs_gl_lines),
            2,
        )
        pce_smoothed_total = round(pce_smoothed_sum, 2)
        smoothed_fixed_dzd = round(pce_smoothed_total + gl_non_cogs_other, 2)

        verified_collected_dzd = round(verified_payments, 2)
        fayda_safya_dzd = round(verified_collected_dzd - caisse1_total - smoothed_fixed_dzd, 2)

        # Independent GL cross-checks: figures re-derived from posted journal items, never from the numbers they verify.
        gl_expense_types = ('expense', 'expense_depreciation')
        gl_verified_payment_cash = round(sum(
            float(l.debit or 0.0) - float(l.credit or 0.0)
            for l in MoveLine.search([
                ('move_id', 'in', verified_payment_recs.mapped('move_id').ids),
                ('parent_state', '=', 'posted'),
                ('account_id', 'in', journals.mapped('default_account_id').ids),
            ])
        ), 2)
        payment_gl_drift = round(verified_collected_dzd - gl_verified_payment_cash, 2)

        pce_in_period = posted_pce.filtered(lambda p: p.date >= date_from)
        pce_in_period_move_ids = set(pce_in_period.mapped('move_id').ids)
        gl_petty_cash_posted = round(sum(
            float(l.debit or 0.0) - float(l.credit or 0.0)
            for l in MoveLine.search([
                ('move_id', 'in', list(pce_in_period_move_ids)),
                ('parent_state', '=', 'posted'),
                ('account_id.account_type', 'in', gl_expense_types),
            ])
        ), 2)
        pce_in_period_total = round(sum(float(p.amount or 0.0) for p in pce_in_period), 2)
        pce_gl_drift = round(pce_in_period_total - gl_petty_cash_posted, 2)

        all_non_cogs_lines = exp_lines.filtered(lambda l: l.account_id.account_type in gl_expense_types)
        total_all_non_cogs_gl_expense = round(
            sum(float(l.debit or 0.0) - float(l.credit or 0.0) for l in all_non_cogs_lines), 2,
        )
        pce_in_period_gl_expense = round(sum(
            float(l.debit or 0.0) - float(l.credit or 0.0)
            for l in all_non_cogs_lines if l.move_id.id in pce_in_period_move_ids
        ), 2)
        expense_split_drift = round((pce_in_period_gl_expense + gl_non_cogs_other) - total_all_non_cogs_gl_expense, 2)

        ref_co = (
            self.company_id.sudo()
            if self and len(self) == 1 and self.company_id
            else self.env['res.company'].sudo().browse(company_ids[0])
        )
        reinvest_pct = float(
            ref_co.alter3d_caisse2_reinvest_pct
            if 'alter3d_caisse2_reinvest_pct' in ref_co._fields and ref_co.alter3d_caisse2_reinvest_pct is not None
            else 35.0
        )
        distributable_dzd = round(max(0.0, fayda_safya_dzd), 2)
        caisse2_reinvest_dzd = round(distributable_dzd * (reinvest_pct / 100.0), 2)
        caisse3_dividends_dzd = round(distributable_dzd - caisse2_reinvest_dzd, 2)

        amine_pct, chahine_pct = self._resolve_founder_share_pcts(ref_co)
        caisse3_amine_dzd = round(caisse3_dividends_dzd * (amine_pct / 100.0), 2)
        caisse3_chahine_dzd = round(caisse3_dividends_dzd - caisse3_amine_dzd, 2)

        c1_drift = round(caisse1_total - (caisse1_fil + caisse1_elec + caisse1_wear), 2)
        fayda_drift = round(fayda_safya_dzd - (verified_collected_dzd - caisse1_total - smoothed_fixed_dzd), 2)
        c23_drift = round((caisse2_reinvest_dzd + caisse3_dividends_dzd) - distributable_dzd, 2)
        share_drift = round((caisse3_amine_dzd + caisse3_chahine_dzd) - caisse3_dividends_dzd, 2)
        total_drift = round(
            abs(c1_drift) + abs(fayda_drift) + abs(c23_drift) + abs(share_drift)
            + abs(payment_gl_drift) + abs(pce_gl_drift) + abs(expense_split_drift),
            2,
        )

        audit_payload = {
            'period': {
                'date_from': str(date_from),
                'date_to': str(date_to),
                'as_of_date': str(as_of_date),
            },
            'print_hours_used': round(total_used_print_hours, 2),
            'verified_payments_collected_dzd': verified_collected_dzd,
            'caisse1_untouchable': {
                'filament_cost_dzd': caisse1_fil,
                'electricity_sonelgaz_dzd': caisse1_elec,
                'wear_and_scrap_dzd': caisse1_wear,
                'total_untouchable_dzd': caisse1_total,
                'drift_dzd': c1_drift,
            },
            'smoothed_fixed_expenses': {
                'petty_cash_smoothed_dzd': pce_smoothed_total,
                'gl_non_cogs_other_dzd': gl_non_cogs_other,
                'total_smoothed_dzd': smoothed_fixed_dzd,
            },
            'fayda_safya_net_profit_dzd': fayda_safya_dzd,
            'caisse2_reinvestment': {
                'reinvest_pct': round(reinvest_pct, 2),
                'reinvestment_dzd': caisse2_reinvest_dzd,
            },
            'caisse3_dividends': {
                'dividends_pct': round(100.0 - reinvest_pct, 2),
                'dividends_total_dzd': caisse3_dividends_dzd,
                'amine_pct': round(amine_pct, 2),
                'amine_share_dzd': caisse3_amine_dzd,
                'chahine_pct': round(chahine_pct, 2),
                'chahine_share_dzd': caisse3_chahine_dzd,
                'share_drift_dzd': share_drift,
            },
            'gl_cross_checks': {
                'gl_verified_payment_cash_dzd': gl_verified_payment_cash,
                'payment_gl_drift_dzd': payment_gl_drift,
                'pce_in_period_dzd': pce_in_period_total,
                'gl_petty_cash_posted_dzd': gl_petty_cash_posted,
                'pce_gl_drift_dzd': pce_gl_drift,
                'pce_in_period_gl_expense_dzd': pce_in_period_gl_expense,
                'gl_non_cogs_other_dzd': gl_non_cogs_other,
                'total_all_non_cogs_gl_expense_dzd': total_all_non_cogs_gl_expense,
                'expense_split_drift_dzd': expense_split_drift,
            },
            'caisse2_plus_caisse3_drift_dzd': c23_drift,
            'fayda_drift_dzd': fayda_drift,
            'total_drift_dzd': total_drift,
        }

        return {
            'custody_cash_main_dzd': round(custody_totals['cash_main'], 2),
            'custody_petty_cash_dzd': round(custody_totals['petty_cash'], 2),
            'custody_ccp_dzd': round(custody_totals['ccp'], 2),
            'custody_baridimob_dzd': round(custody_totals['baridimob'], 2),
            'custody_bank_dzd': round(custody_totals['bank'], 2),
            'custody_total_liquid_dzd': round(total_liquid, 2),
            'yesterday_sales_dzd': round(yest_sales, 2),
            'today_sales_dzd': round(today_sales, 2),
            'invoiced_sales_untaxed_dzd': round(period_sales_ht, 2),
            'invoiced_sales_total_dzd': round(period_sales_ttc, 2),
            'yesterday_expenses_dzd': round(yest_exp, 2),
            'today_expenses_dzd': round(today_exp, 2),
            'posted_expenses_dzd': round(period_exp, 2),
            'accounting_profit_dzd': round(period_sales_ht - period_exp, 2),
            'receivables_unpaid_dzd': round(unpaid_ar, 2),
            'payables_unpaid_dzd': round(unpaid_ap, 2),
            'verified_payments_collected_dzd': verified_collected_dzd,
            'inventory_valuation_dzd': round(inv_val, 2),
            'intercompany_exposure_dzd': round(ico_exposure, 2),
            'orders_confirmed_count': conf_cnt,
            'quotations_total_count': quotes_cnt,
            'quote_to_order_conversion_pct': conv_pct,
            'orders_confirmed_value_dzd': round(conf_val, 2),
            'average_order_value_dzd': aov,
            'pro05_margin_offbooks_dzd': round(pro05_off, 2),
            'pro05_margin_official_tva_dzd': round(pro05_tva, 2),
            'caisse1_filament_cost_dzd': caisse1_fil,
            'caisse1_electricity_sonelgaz_dzd': caisse1_elec,
            'caisse1_wear_and_scrap_dzd': caisse1_wear,
            'caisse1_total_untouchable_dzd': caisse1_total,
            'smoothed_fixed_expenses_dzd': smoothed_fixed_dzd,
            'fayda_safya_net_profit_dzd': fayda_safya_dzd,
            'caisse2_reinvestment_dzd': caisse2_reinvest_dzd,
            'caisse3_dividends_total_dzd': caisse3_dividends_dzd,
            'caisse3_amine_share_dzd': caisse3_amine_dzd,
            'caisse3_chahine_share_dzd': caisse3_chahine_dzd,
            'reconciliation_audit_json': json.dumps(audit_payload, ensure_ascii=False, indent=2),
        }

    @api.model
    @api.private
    def _resolve_founder_share_pcts(self, company):
        """Return (amine_pct, chahine_pct) from alter3d.company.shareholding, defaulting to 50.0 / 50.0."""
        if not company or 'alter3d.company.shareholding' not in self.env:
            return 50.0, 50.0
        rows = self.env['alter3d.company.shareholding'].sudo().search(
            [('company_id', '=', company.id)],
            order='share_pct desc, id asc',
        )
        if not rows:
            return 50.0, 50.0

        amine_val = None
        chahine_val = None
        for row in rows:
            tokens = ' '.join([
                row.founder_name or '',
                row.partner_user_id.name if row.partner_user_id else '',
                row.partner_user_id.login if row.partner_user_id else '',
            ]).lower()
            pct = max(0.0, float(row.share_pct or 0.0))
            if amine_val is None and 'amine' in tokens:
                amine_val = pct
            elif chahine_val is None and 'chahine' in tokens:
                chahine_val = pct

        if amine_val is not None and chahine_val is not None and (amine_val + chahine_val) > 0.0:
            amine_pct = round((amine_val * 100.0) / (amine_val + chahine_val), 4)
        elif amine_val is not None:
            amine_pct = min(100.0, max(0.0, amine_val))
        elif chahine_val is not None:
            amine_pct = min(100.0, max(0.0, 100.0 - chahine_val))
        else:
            amine_pct = min(100.0, max(0.0, float(rows[0].share_pct or 50.0)))
        return amine_pct, round(100.0 - amine_pct, 4)

    @api.private
    def _rebuild_breakdown_lines(self, target_company_ids, date_from, date_to, as_of_date):
        """Build channel, separate first-source, customer profitability & company subtotal breakdown lines."""
        self.ensure_one()
        if not self._alter3d_can_read_financial_bi():
            raise AccessError(_('P15-03 Access Denied: Breakdown metrics are restricted to Owner and Finance.'))

        dt_from = datetime.combine(date_from, time.min)
        dt_to = datetime.combine(date_to, time.max)
        Order = self.env['sale.order'].sudo()
        Ship = self.env['alter3d.shipment'].sudo()
        orders = Order.search([
            ('company_id', 'in', target_company_ids),
            ('state', 'in', ('sale', 'done')),
            ('date_order', '>=', dt_from),
            ('date_order', '<=', dt_to),
        ])

        lines_vals = []

        # 1. Order Channel Breakdown (Master §38)
        channel_labels = dict(Order._fields['alter3d_order_channel'].selection)
        by_channel = {}
        for o in orders:
            ch = o.alter3d_order_channel or 'unknown'
            by_channel.setdefault(ch, self.env['sale.order'].sudo())
            by_channel[ch] |= o
        for ch, grp in by_channel.items():
            rev = sum(float(o.amount_untaxed or 0.0) for o in grp)
            cost = sum(
                float(l.alter3d_unit_cost or 0.0) * float(l.product_uom_qty or 0.0)
                for o in grp for l in o.order_line.filtered(lambda ln: not ln.display_type)
            )
            lines_vals.append({
                'snapshot_id': self.id,
                'company_id': self.company_id.id,
                'dimension_type': 'order_channel',
                'dimension_key': ch,
                'label': channel_labels.get(ch, 'Unknown'),
                'order_count': len(grp),
                'revenue_dzd': round(rev, 2),
                'estimated_cost_dzd': round(cost, 2),
                'margin_offbooks_dzd': round(sum(float(o.alter3d_margin_preview_offbooks or 0.0) for o in grp), 2),
                'margin_official_tva_dzd': round(sum(float(o.alter3d_margin_preview_official_tva or 0.0) for o in grp), 2),
                'avg_order_value_dzd': round(rev / float(len(grp)), 2) if grp else 0.0,
            })

        # 2. Customer First Acquisition Source (STRICTLY separate from order channel per Package K §5.1)
        src_labels = dict(self.env['res.partner']._fields['alter3d_first_source'].selection)
        by_source = {}
        for o in orders:
            src = o.partner_id.alter3d_first_source or 'unknown'
            by_source.setdefault(src, self.env['sale.order'].sudo())
            by_source[src] |= o
        for src, grp in by_source.items():
            rev = sum(float(o.amount_untaxed or 0.0) for o in grp)
            lines_vals.append({
                'snapshot_id': self.id,
                'company_id': self.company_id.id,
                'dimension_type': 'first_source',
                'dimension_key': src,
                'label': src_labels.get(src, 'Unknown / Inconnue'),
                'order_count': len(grp),
                'revenue_dzd': round(rev, 2),
                'margin_offbooks_dzd': round(sum(float(o.alter3d_margin_preview_offbooks or 0.0) for o in grp), 2),
                'margin_official_tva_dzd': round(sum(float(o.alter3d_margin_preview_official_tva or 0.0) for o in grp), 2),
                'avg_order_value_dzd': round(rev / float(len(grp)), 2) if grp else 0.0,
            })

        # 3. Customer Profitability (orders + shipping separate + retour losses)
        by_partner = {}
        for o in orders:
            if o.partner_id:
                by_partner.setdefault(o.partner_id, self.env['sale.order'].sudo())
                by_partner[o.partner_id] |= o
        for partner, grp in by_partner.items():
            rev = sum(float(o.amount_untaxed or 0.0) for o in grp)
            prod_cost = sum(
                float(l.alter3d_unit_cost or 0.0) * float(l.product_uom_qty or 0.0)
                for o in grp for l in o.order_line.filtered(lambda ln: not ln.display_type)
            )
            ship_fees = sum(float(o.alter3d_shipping_fee_dzd or 0.0) for o in grp)
            ret_ships = Ship.search([
                ('company_id', '=', partner.company_id.id),
                ('partner_id', '=', partner.id),
                ('state', '=', 'returned'),
            ])
            ret_loss = sum(
                float(s.retour_fee_applied_dzd or s.estimated_retour_fee_dzd or 0.0)
                for s in ret_ships
            )
            tot_cost = prod_cost + ret_loss
            off_m = sum(float(o.alter3d_margin_preview_offbooks or 0.0) for o in grp) - ret_loss
            tva_m = sum(float(o.alter3d_margin_preview_official_tva or 0.0) for o in grp) - ret_loss
            lines_vals.append({
                'snapshot_id': self.id,
                'company_id': self.company_id.id,
                'dimension_type': 'customer_profitability',
                'dimension_key': f'PARTNER-{partner.id}',
                'label': partner.name,
                'partner_id': partner.id if partner.company_id.id == self.company_id.id else False,
                'order_count': len(grp),
                'returned_shipment_count': len(ret_ships),
                'revenue_dzd': round(rev, 2),
                'estimated_cost_dzd': round(tot_cost, 2),
                'shipping_fees_dzd': round(ship_fees, 2),
                'retour_losses_dzd': round(ret_loss, 2),
                'margin_offbooks_dzd': round(off_m, 2),
                'margin_official_tva_dzd': round(tva_m, 2),
                'avg_order_value_dzd': round(rev / float(len(grp)), 2) if grp else 0.0,
            })

        # 4. Per-Company Independent Subtotals when Consolidated (Scenario K: books never merged)
        if self.dashboard_scope == 'consolidated':
            for co in self.env['res.company'].sudo().browse(target_company_ids):
                fin_co = self._compute_financial_bi_payload([co.id], date_from, date_to, as_of_date)
                lines_vals.append({
                    'snapshot_id': self.id,
                    'company_id': self.company_id.id,
                    'dimension_type': 'company_subtotal',
                    'dimension_key': f'CO-{co.id}',
                    'label': co.name,
                    'target_company_id': co.id,
                    'order_count': fin_co['orders_confirmed_count'],
                    'revenue_dzd': fin_co['invoiced_sales_untaxed_dzd'],
                    'estimated_cost_dzd': fin_co['posted_expenses_dzd'],
                    'margin_offbooks_dzd': fin_co['pro05_margin_offbooks_dzd'],
                    'margin_official_tva_dzd': fin_co['pro05_margin_official_tva_dzd'],
                    'avg_order_value_dzd': fin_co['average_order_value_dzd'],
                })

        Line = self.env['alter3d.kpi.breakdown.line']
        self.sudo().breakdown_line_ids._unlink_internal(_token=_SNAPSHOT_TOKEN)
        if lines_vals:
            Line._create_internal(lines_vals, _token=_SNAPSHOT_TOKEN)

    def action_refresh_snapshot(self):
        """Reconcile this KPI snapshot against live Odoo tables."""
        for rec in self:
            rec._assert_scope_allowed(rec.dashboard_scope)
            if not self.env.su and rec.company_id.id not in self.env.companies.ids:
                raise AccessError(_('Cross-company KPI reconciliation is forbidden.'))

            if rec.dashboard_scope == 'consolidated':
                if self.env.su:
                    target_ids = rec.consolidated_company_ids.ids or [rec.company_id.id]
                else:
                    target_ids = sorted(set(self.env.companies.ids) & set(self.env.user.company_ids.ids))
                    if not target_ids:
                        target_ids = [rec.company_id.id]
            else:
                target_ids = [rec.company_id.id]

            vals = rec._compute_operational_metrics(
                target_ids, rec.date_from, rec.date_to, rec.as_of_date, rec.capacity_hours_per_day
            )
            if rec.dashboard_scope in ('financial', 'consolidated'):
                fin_vals = rec._compute_financial_bi_payload(
                    target_ids, rec.date_from, rec.date_to, rec.as_of_date
                )
                vals.update(fin_vals)
                if rec.dashboard_scope == 'consolidated':
                    cos = self.env['res.company'].sudo().browse(target_ids)
                    vals['consolidated_company_ids'] = [Command.set(target_ids)]
                    vals['consolidation_label'] = 'Total brut — non éliminé (' + ' + '.join(cos.mapped('name')) + ')'
                else:
                    vals['consolidated_company_ids'] = [Command.set([rec.company_id.id])]
                    vals['consolidation_label'] = rec.company_id.name

            rec._write_snapshot_guarded(vals, _token=_SNAPSHOT_TOKEN)
            if rec.dashboard_scope in ('financial', 'consolidated'):
                rec._rebuild_breakdown_lines(target_ids, rec.date_from, rec.date_to, rec.as_of_date)
        return True

    @api.model
    def action_generate_snapshot(self, dashboard_scope='operational', company_id=False, date_from=False, date_to=False, as_of_date=False):
        """One-click helper to create and reconcile a live BI snapshot."""
        self._assert_scope_allowed(dashboard_scope)
        cid = int(company_id or self.env.company.id)
        if not self.env.su and cid not in (set(self.env.companies.ids) & set(self.env.user.company_ids.ids)):
            raise AccessError(_('Cross-company KPI snapshot creation is forbidden.'))
        today = fields.Date.context_today(self)
        snap = self.with_company(cid).create({
            'company_id': cid,
            'dashboard_scope': dashboard_scope,
            'date_from': date_from or today.replace(day=1),
            'date_to': date_to or today,
            'as_of_date': as_of_date or today,
        })
        snap.action_refresh_snapshot()
        return snap


class Alter3dKpiBreakdownLine(models.Model):
    """P15-05 / P15-06: Financial breakdown rows (Channels, First Source, Customer Profit, Company Subtotals)."""

    _name = 'alter3d.kpi.breakdown.line'
    _description = 'ALTER3D BI Financial Breakdown Line'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'alter3d.bi.financial.privacy.mixin',
    ]
    _check_company_auto = True
    _order = 'dimension_type asc, revenue_dzd desc, id asc'

    _alter3d_financial_fields = frozenset({
        'revenue_dzd',
        'estimated_cost_dzd',
        'margin_offbooks_dzd',
        'margin_official_tva_dzd',
        'avg_order_value_dzd',
        'shipping_fees_dzd',
        'retour_losses_dzd',
    })

    snapshot_id = fields.Many2one(
        'alter3d.kpi.snapshot',
        string='KPI Snapshot',
        required=True,
        index=True,
        check_company=True,
        ondelete='cascade',
    )
    company_id = fields.Many2one(
        'res.company',
        related='snapshot_id.company_id',
        store=True,
        readonly=True,
        index=True,
    )
    currency_id = fields.Many2one(related='snapshot_id.currency_id', store=True, readonly=True)
    dimension_type = fields.Selection(
        selection=[
            ('order_channel', 'Order Channel (Master §38)'),
            ('first_source', 'Customer First Acquisition Source'),
            ('customer_profitability', 'Customer Profitability'),
            ('company_subtotal', 'Independent Company Subtotal'),
        ],
        string='Breakdown Dimension',
        required=True,
        index=True,
    )
    dimension_key = fields.Char(string='Key', required=True)
    label = fields.Char(string='Label', required=True)
    partner_id = fields.Many2one('res.partner', string='Customer', check_company=True, ondelete='set null')
    target_company_id = fields.Many2one('res.company', string='Subtotal Company', ondelete='set null')
    order_count = fields.Integer(string='Orders', default=0, readonly=True)
    returned_shipment_count = fields.Integer(string='COD Retours', default=0, readonly=True)

    revenue_dzd = fields.Monetary(string='Net Revenue HT (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    estimated_cost_dzd = fields.Monetary(string='Allocated / Expense Cost (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    shipping_fees_dzd = fields.Monetary(string='Shipping Fees Separate (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    retour_losses_dzd = fields.Monetary(string='Retour Fee Losses (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    margin_offbooks_dzd = fields.Monetary(string='Margin Off-Books (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    margin_official_tva_dzd = fields.Monetary(string='Margin Official 19% TVA (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)
    avg_order_value_dzd = fields.Monetary(string='AOV (DA)', currency_field='currency_id', readonly=True, groups=FINANCIAL_BI_GROUPS_CSV)

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(_('RC-2: Breakdown lines are generated exclusively by KPI snapshot reconciliation.'))

    def write(self, vals):
        raise AccessError(_('RC-2: Breakdown lines are immutable reconciled BI records.'))

    def unlink(self):
        raise AccessError(_('RC-2: Breakdown lines cannot be deleted directly.'))

    @api.model
    @api.private
    def _create_internal(self, vals_list, _token=None):
        if _token is not _SNAPSHOT_TOKEN:
            raise AccessError(_('RC-2: Unauthorized breakdown line creation refused.'))
        return super(Alter3dKpiBreakdownLine, self.sudo()).create(vals_list)

    @api.private
    def _unlink_internal(self, _token=None):
        if _token is not _SNAPSHOT_TOKEN:
            raise AccessError(_('RC-2: Unauthorized breakdown line purge refused.'))
        if not self:
            return True
        return super(Alter3dKpiBreakdownLine, self.sudo()).unlink()
