import hashlib
import json
import logging

from odoo import Command, SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

_logger = logging.getLogger(__name__)

from odoo.addons.alter3d_security.models.alter3d_security_settings import (
    Alter3dGuardedWorkflowMixin,
    _WORKFLOW_TOKEN,
)

_UNLINK_REFUSED_MSG = (
    'Suppression refusée : ce dossier a déjà engagé du stock, un paiement ou une écriture. '
    'Utilisez Annuler ou Archiver.'
)
from .print_cost_profile import COST_GROUPS_CSV


COMMERCIAL_GROUPS_CSV = (
    'alter3d_security.group_alter3d_owner,'
    'alter3d_security.group_alter3d_manager,'
    'alter3d_security.group_alter3d_sales,'
    'alter3d_security.group_alter3d_finance,'
    'alter3d_security.group_alter3d_shipping,'
    'alter3d_security.group_alter3d_partner,'
    'alter3d_security.group_alter3d_reporting'
)

WORKSHOP_EXEC_GROUPS = (
    'alter3d_security.group_alter3d_owner',
    'alter3d_security.group_alter3d_manager',
    'alter3d_security.group_alter3d_production',
    'alter3d_security.group_alter3d_printer_operator',
)


class Alter3dPrintJob(models.Model):
    """P5-01..P5-08 & R-15 central 3D Print Job engine."""

    _name = 'alter3d.print.job'
    _description = 'ALTER3D 3D Print Job'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.guarded.workflow.mixin',
        'alter3d.company.validator.mixin',
        'alter3d.cost.privacy.mixin',
        'mail.thread',
        'mail.activity.mixin',
    ]
    _check_company_auto = True
    _order = 'priority desc, id desc'

    _alter3d_guarded_fields = (
        'state',
        'approved_by',
        'approved_at',
        'approved_design_hash',
        'handed_over_qty',
    )

    _alter3d_cost_fields = frozenset({
        'expected_material_cost_dzd',
        'expected_machine_cost_dzd',
        'expected_energy_cost_dzd',
        'expected_labor_cost_dzd',
        'expected_postproc_cost_dzd',
        'expected_wear_cost_dzd',
        'expected_risk_cost_dzd',
        'expected_internal_cost_dzd',
        'actual_material_cost_dzd',
        'waste_material_cost_dzd',
        'actual_machine_cost_dzd',
        'actual_labor_cost_dzd',
        'actual_postproc_cost_dzd',
        'actual_total_cost_dzd',
        'expected_margin_dzd',
        'actual_margin_dzd',
    })

    name = fields.Char(string='Job Reference', required=True, copy=False, default='New', tracking=True)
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
        string='Currency',
        required=True,
        default=lambda self: self.env.company.currency_id or self.env.ref('base.DZD'),
    )
    priority = fields.Selection(
        selection=[('0', 'Normal'), ('1', 'High'), ('2', 'Urgent')],
        string='Priority',
        default='0',
        required=True,
    )

    # R-15: Simple Job Type Dropdown without special exemption ceremonies
    job_type = fields.Selection(
        selection=[
            ('customer', 'Customer'),
            ('internal', 'Internal'),
            ('mold_master', 'Mold Master'),
            ('prototype', 'Prototype'),
        ],
        string='Job Type',
        required=True,
        default='customer',
        tracking=True,
    )
    order_ref_code = fields.Char(
        string='Order / Internal Ref',
        default='INTERNAL',
        help='Safe non-PII reference visible to Printer Operators (BD-10b).',
    )

    # Commercial fields restricted from Printer Operator / Production (BD-10b)
    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        check_company=True,
        index=True,
        ondelete='restrict',
        groups=COMMERCIAL_GROUPS_CSV,
    )
    sale_order_id = fields.Many2one(
        'sale.order',
        string='Sales Order',
        check_company=True,
        index=True,
        ondelete='restrict',
        groups=COMMERCIAL_GROUPS_CSV,
    )
    sale_line_id = fields.Many2one(
        'sale.order.line',
        string='Sales Order Line',
        check_company=True,
        ondelete='restrict',
        groups=COMMERCIAL_GROUPS_CSV,
    )
    commercial_setup_fee_dzd = fields.Monetary(
        string='Commercial Setup Fee (DA)',
        currency_field='currency_id',
        default=0.0,
        groups=COMMERCIAL_GROUPS_CSV,
    )
    commercial_design_fee_dzd = fields.Monetary(
        string='Commercial Design Fee (DA)',
        currency_field='currency_id',
        default=0.0,
        groups=COMMERCIAL_GROUPS_CSV,
    )
    selling_price_dzd = fields.Monetary(
        string='Customer Selling Total (DA)',
        currency_field='currency_id',
        default=0.0,
        groups=COMMERCIAL_GROUPS_CSV,
    )

    # Repeat print lineage & Bambu Cloud task correlation (R-15 / Pic 6)
    bambu_task_id = fields.Char(string='Bambu Cloud Task ID', index=True, copy=False)
    is_repeat_order = fields.Boolean(string='Repeat Order', default=False, readonly=True, copy=False)

    def _auto_init(self):
        res = super()._auto_init()
        self.env.cr.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS alter3d_print_job_company_bambu_task_uniq
            ON alter3d_print_job (company_id, bambu_task_id)
            WHERE bambu_task_id IS NOT NULL AND bambu_task_id <> ''
            """
        )
        return res
    source_repeat_job_id = fields.Many2one(
        'alter3d.print.job',
        string='Repeated From Job',
        check_company=True,
        readonly=True,
        copy=False,
        ondelete='restrict',
    )

    # Food-contact requirement (LEGAL-01)
    is_food_contact = fields.Boolean(string='Food-Contact Requirement (Alimentaire)', default=False)
    required_material = fields.Selection(
        selection=[
            ('PLA', 'PLA'),
            ('PLA+', 'PLA+'),
            ('PETG', 'PETG'),
            ('ABS', 'ABS'),
            ('ASA', 'ASA'),
            ('TPU', 'TPU'),
            ('PA-CF', 'PA-CF'),
            ('PVA', 'PVA / Support'),
            ('OTHER', 'Other'),
        ],
        string='Primary Material',
        default='PLA',
        required=True,
    )
    required_color = fields.Char(string='Required Color')
    image_1920 = fields.Image(string='Photo', max_width=1920, max_height=1920)
    image_128 = fields.Image(string='Thumbnail', related='image_1920', max_width=128, max_height=128, store=True)
    required_nozzle_mm = fields.Selection(
        selection=[('0.2', '0.2 mm'), ('0.4', '0.4 mm'), ('0.6', '0.6 mm'), ('0.8', '0.8 mm')],
        string='Required Nozzle',
        default='0.4',
        required=True,
    )

    requested_qty = fields.Float(string='Requested Units', digits=(12, 2), required=True, default=1.0)
    handed_over_qty = fields.Float(string='Handed Over Units', digits=(12, 2), readonly=True, default=0.0, copy=False)
    remaining_handover_qty = fields.Float(
        string='Remaining to Hand Over',
        digits=(12, 2),
        compute='_compute_remaining_handover_qty',
        store=True,
    )

    assigned_operator_id = fields.Many2one(
        'res.users',
        string='Assigned Operator',
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    cost_profile_id = fields.Many2one(
        'alter3d.print.cost.profile',
        string='Cost Profile',
        check_company=True,
        ondelete='restrict',
    )

    # Assembly parts, physical attempts, post-processing & QC
    part_ids = fields.One2many('alter3d.print.job.part', 'job_id', string='Assembly Parts', copy=False)
    attempt_ids = fields.One2many('alter3d.print.attempt', 'job_id', string='Print Attempts', copy=False)
    postproc_ids = fields.One2many('alter3d.print.postproc', 'job_id', string='Post-Processing Steps', copy=False)
    qc_check_ids = fields.One2many('alter3d.print.quality.check', 'job_id', string='Quality Checks', copy=False)
    piece_check_ids = fields.One2many(
        'alter3d.print.job.piece.check',
        'job_id',
        string='Checklist Pièces & QC',
        copy=False,
    )

    # Aggregated public technical estimates & actuals
    estimated_filament_grams = fields.Float(
        string='Est. Model Filament (g)',
        digits=(12, 2),
        compute='_compute_estimates_and_costs',
        store=True,
    )
    estimated_purge_grams = fields.Float(
        string='Est. Purge/Support (g)',
        digits=(12, 2),
        compute='_compute_estimates_and_costs',
        store=True,
    )
    estimated_total_grams = fields.Float(
        string='Est. Total Filament (g)',
        digits=(12, 2),
        compute='_compute_estimates_and_costs',
        store=True,
    )
    estimated_print_hours = fields.Float(
        string='Est. Print Hours',
        digits=(10, 2),
        compute='_compute_estimates_and_costs',
        store=True,
    )
    estimated_labor_hours = fields.Float(string='Est. Operator Hours', digits=(10, 2), default=0.0)
    estimated_postproc_hours = fields.Float(string='Est. Post-Proc Hours', digits=(10, 2), default=0.0)

    actual_print_hours = fields.Float(
        string='Actual Print Hours (All Attempts)',
        digits=(10, 2),
        compute='_compute_actuals_and_profitability',
        store=True,
    )
    actual_consumed_grams = fields.Float(
        string='Actual Consumed (g)',
        digits=(12, 2),
        compute='_compute_actuals_and_profitability',
        store=True,
    )
    actual_waste_grams = fields.Float(
        string='Failed / Waste (g)',
        digits=(12, 2),
        compute='_compute_actuals_and_profitability',
        store=True,
    )
    attempt_count = fields.Integer(
        string='Attempts',
        compute='_compute_actuals_and_profitability',
        store=True,
    )
    failed_attempt_count = fields.Integer(
        string='Failed Attempts',
        compute='_compute_actuals_and_profitability',
        store=True,
    )

    # Protected internal cost & margin fields (Owner / Finance / Manager only)
    expected_material_cost_dzd = fields.Monetary(
        string='Expected Material Cost (DA)',
        currency_field='currency_id',
        compute='_compute_estimates_and_costs',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    expected_machine_cost_dzd = fields.Monetary(
        string='Expected Machine Cost (DA)',
        currency_field='currency_id',
        compute='_compute_estimates_and_costs',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    expected_energy_cost_dzd = fields.Monetary(
        string='Expected Energy Cost (DA)',
        currency_field='currency_id',
        compute='_compute_estimates_and_costs',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    expected_labor_cost_dzd = fields.Monetary(
        string='Expected Labor Cost (DA)',
        currency_field='currency_id',
        compute='_compute_estimates_and_costs',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    expected_postproc_cost_dzd = fields.Monetary(
        string='Expected Post-Proc Cost (DA)',
        currency_field='currency_id',
        compute='_compute_estimates_and_costs',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    expected_wear_cost_dzd = fields.Monetary(
        string='Expected Wear Cost (DA)',
        currency_field='currency_id',
        compute='_compute_estimates_and_costs',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    expected_risk_cost_dzd = fields.Monetary(
        string='Expected Risk Buffer (DA)',
        currency_field='currency_id',
        compute='_compute_estimates_and_costs',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    expected_internal_cost_dzd = fields.Monetary(
        string='Expected Internal Cost (DA)',
        currency_field='currency_id',
        compute='_compute_estimates_and_costs',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    expected_margin_dzd = fields.Monetary(
        string='Expected Margin (DA)',
        currency_field='currency_id',
        compute='_compute_estimates_and_costs',
        store=True,
        groups=COST_GROUPS_CSV,
    )

    actual_material_cost_dzd = fields.Monetary(
        string='Actual Material Cost (DA)',
        currency_field='currency_id',
        compute='_compute_actuals_and_profitability',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    waste_material_cost_dzd = fields.Monetary(
        string='Failed/Waste Material Cost (DA)',
        currency_field='currency_id',
        compute='_compute_actuals_and_profitability',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    actual_machine_cost_dzd = fields.Monetary(
        string='Actual Machine Cost (DA)',
        currency_field='currency_id',
        compute='_compute_actuals_and_profitability',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    actual_labor_cost_dzd = fields.Monetary(
        string='Actual Labor Cost (DA)',
        currency_field='currency_id',
        compute='_compute_actuals_and_profitability',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    actual_postproc_cost_dzd = fields.Monetary(
        string='Actual Post-Proc Cost (DA)',
        currency_field='currency_id',
        compute='_compute_actuals_and_profitability',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    actual_total_cost_dzd = fields.Monetary(
        string='Actual Total Internal Cost (DA)',
        currency_field='currency_id',
        compute='_compute_actuals_and_profitability',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    actual_margin_dzd = fields.Monetary(
        string='Actual Fulfillment Margin (DA)',
        currency_field='currency_id',
        compute='_compute_actuals_and_profitability',
        store=True,
        groups=COST_GROUPS_CSV,
    )

    # Workflow & design approval fields
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('design_approved', 'Design Approved'),
            ('queued', 'Queued'),
            ('printing', 'Printing'),
            ('post_processing', 'Post-Processing'),
            ('qc_pending', 'QC Pending'),
            ('ready', 'Ready for Pickup'),
            ('delivered', 'Handed Over'),
            ('failed', 'Terminal Failed'),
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
        string='Design Approved By',
        readonly=True,
        copy=False,
        check_company=True,
        ondelete='restrict',
    )
    approved_at = fields.Datetime(string='Design Approved At', readonly=True, copy=False)
    approved_design_hash = fields.Char(string='Approved Assembly SHA-256', size=64, readonly=True, copy=False)
    notes = fields.Text(string='Workshop Notes')

    _qty_positive = models.Constraint(
        'CHECK (requested_qty > 0 AND handed_over_qty >= 0)',
        'Requested quantity must be positive and handed over quantity cannot be negative.',
    )
    _handed_over_within_requested = models.Constraint(
        'CHECK (handed_over_qty <= requested_qty AND handed_over_qty >= 0)',
        'Handed over quantity must be between 0 and requested quantity.',
    )

    @api.depends('requested_qty', 'handed_over_qty')
    def _compute_remaining_handover_qty(self):
        for rec in self:
            rec.remaining_handover_qty = max(0.0, round(float(rec.requested_qty or 0.0) - float(rec.handed_over_qty or 0.0), 4))

    @api.depends(
        'part_ids.quantity',
        'part_ids.estimated_grams',
        'part_ids.estimated_purge_grams',
        'part_ids.estimated_hours',
        'cost_profile_id',
        'estimated_labor_hours',
        'estimated_postproc_hours',
        'commercial_setup_fee_dzd',
        'commercial_design_fee_dzd',
        'selling_price_dzd',
        'company_id',
    )
    def _compute_estimates_and_costs(self):
        Profile = self.env['alter3d.print.cost.profile'].sudo()
        for rec in self:
            rec_sudo = rec.sudo()
            f_grams = sum(float(p.estimated_grams or 0.0) * float(p.quantity or 1.0) for p in rec_sudo.part_ids)
            p_grams = sum(float(p.estimated_purge_grams or 0.0) * float(p.quantity or 1.0) for p in rec_sudo.part_ids)
            p_hours = sum(float(p.estimated_hours or 0.0) * float(p.quantity or 1.0) for p in rec_sudo.part_ids)

            company = rec_sudo.company_id or self.env.company
            prof = rec_sudo.cost_profile_id or Profile._get_or_create_company_default(company)
            breakdown = prof._compute_quote_breakdown(
                filament_grams=f_grams,
                purge_grams=p_grams,
                print_hours=p_hours,
                labor_hours=rec_sudo.estimated_labor_hours,
                postproc_hours=rec_sudo.estimated_postproc_hours,
                commercial_setup_fee_dzd=rec_sudo.commercial_setup_fee_dzd,
                design_fee_dzd=rec_sudo.commercial_design_fee_dzd,
            )

            rec_sudo.estimated_filament_grams = round(f_grams, 2)
            rec_sudo.estimated_purge_grams = round(p_grams, 2)
            rec_sudo.estimated_total_grams = breakdown['total_grams']
            rec_sudo.estimated_print_hours = round(p_hours, 2)
            rec_sudo.expected_material_cost_dzd = breakdown['material_cost_dzd']
            rec_sudo.expected_machine_cost_dzd = breakdown['machine_cost_dzd']
            rec_sudo.expected_energy_cost_dzd = breakdown['energy_cost_dzd']
            rec_sudo.expected_labor_cost_dzd = breakdown['labor_cost_dzd']
            rec_sudo.expected_postproc_cost_dzd = breakdown['postproc_cost_dzd']
            rec_sudo.expected_wear_cost_dzd = breakdown['wear_cost_dzd']
            rec_sudo.expected_risk_cost_dzd = breakdown['risk_cost_dzd']
            rec_sudo.expected_internal_cost_dzd = breakdown['internal_total_cost_dzd']
            rec_sudo.expected_margin_dzd = round(
                float(rec_sudo.selling_price_dzd or 0.0) - breakdown['internal_total_cost_dzd'],
                2,
            )

    @api.depends(
        'attempt_ids.state',
        'attempt_ids.actual_hours',
        'attempt_ids.actual_grams',
        'attempt_ids.waste_grams',
        'attempt_ids.material_cost_snapshot_dzd',
        'postproc_ids.state',
        'postproc_ids.duration_hours',
        'cost_profile_id',
        'estimated_labor_hours',
        'selling_price_dzd',
    )
    def _compute_actuals_and_profitability(self):
        Profile = self.env['alter3d.print.cost.profile'].sudo()
        for rec in self:
            rec_sudo = rec.sudo()
            attempts = rec_sudo.attempt_ids
            rec_sudo.attempt_count = len(attempts)
            rec_sudo.failed_attempt_count = len(attempts.filtered(lambda a: a.state == 'failed'))

            act_hours = sum(float(a.actual_hours or 0.0) for a in attempts.filtered(lambda a: a.state in ('succeeded', 'failed')))
            act_grams = sum(float(a.actual_grams or 0.0) for a in attempts.filtered(lambda a: a.state in ('succeeded', 'failed')))
            wst_grams = sum(float(a.waste_grams or 0.0) for a in attempts.filtered(lambda a: a.state == 'failed'))
            pp_hours = sum(float(p.duration_hours or 0.0) for p in rec_sudo.postproc_ids.filtered(lambda p: p.state == 'done'))

            company = rec_sudo.company_id or self.env.company
            prof = rec_sudo.cost_profile_id or Profile._get_or_create_company_default(company)

            # Use recorded attempt material cost snapshots when available (P6-06 / P6-07), fallback to profile rate
            mat_cost = 0.0
            waste_mat_cost = 0.0
            for att in attempts.filtered(lambda a: a.state in ('succeeded', 'failed')):
                snap = float(att.material_cost_snapshot_dzd or 0.0)
                if snap <= 0.0 and float(att.actual_grams or 0.0) > 0.0:
                    snap = round(float(att.actual_grams) * float(prof.default_filament_cost_per_g or 0.0), 2)
                mat_cost += snap
                if att.state == 'failed':
                    waste_mat_cost += snap

            mach_rate = (
                float(prof.machine_depreciation_per_hr or 0.0)
                + float(prof.nozzle_plate_wear_per_hr or 0.0)
                + float(prof.machine_power_kw or 0.0) * float(prof.kwh_rate_dzd or 0.0)
            )
            mach_cost = round(act_hours * mach_rate, 2)
            lab_cost = round(float(rec_sudo.estimated_labor_hours or 0.0) * float(prof.labor_rate_per_hr or 0.0), 2)
            pp_cost = round(pp_hours * float(prof.postproc_rate_per_hr or 0.0), 2)
            total_act = round(mat_cost + mach_cost + lab_cost + pp_cost, 2)

            rec_sudo.actual_print_hours = round(act_hours, 2)
            rec_sudo.actual_consumed_grams = round(act_grams, 2)
            rec_sudo.actual_waste_grams = round(wst_grams, 2)
            rec_sudo.actual_material_cost_dzd = round(mat_cost, 2)
            rec_sudo.waste_material_cost_dzd = round(waste_mat_cost, 2)
            rec_sudo.actual_machine_cost_dzd = mach_cost
            rec_sudo.actual_labor_cost_dzd = lab_cost
            rec_sudo.actual_postproc_cost_dzd = pp_cost
            rec_sudo.actual_total_cost_dzd = total_act
            rec_sudo.actual_margin_dzd = round(float(rec_sudo.selling_price_dzd or 0.0) - total_act, 2)

    @api.constrains('job_type', 'partner_id', 'requested_qty', 'handed_over_qty')
    def _check_job_type_requirements(self):
        for rec in self.sudo():
            if rec.requested_qty <= 0:
                raise ValidationError(_('Requested quantity must be strictly positive.'))
            if rec.handed_over_qty < 0 or rec.handed_over_qty > rec.requested_qty + 1e-6:
                raise ValidationError(_('Handed over quantity cannot be negative or exceed requested quantity.'))
            if rec.job_type == 'customer' and not rec.partner_id:
                raise ValidationError(_('Customer Print Jobs require a Customer record.'))

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = seq.next_by_code('alter3d.print.job') or 'PJ/NEW'
            if vals.get('job_type', 'customer') != 'customer' and not vals.get('order_ref_code'):
                vals['order_ref_code'] = vals['job_type'].upper()
            elif vals.get('sale_order_id') and not vals.get('order_ref_code'):
                so = self.env['sale.order'].sudo().browse(vals['sale_order_id'])
                vals['order_ref_code'] = so.name or 'CUSTOMER'
        return super().create(vals_list)

    def unlink(self):
        self._alter3d_assert_unlink_company()
        self.check_access('unlink')
        FilCons = self.env['alter3d.filament.consumption'].sudo() if 'alter3d.filament.consumption' in self.env else False
        HandoverLine = self.env['alter3d.print.handover.line'].sudo()
        MoldMaster = self.env['alter3d.mold.master'].sudo() if 'alter3d.mold.master' in self.env else False
        MoldJob = self.env['alter3d.mold.job'].sudo() if 'alter3d.mold.job' in self.env else False
        ClientPiece = self.env['alter3d.client.piece'].sudo() if 'alter3d.client.piece' in self.env else False
        for rec in self:
            rec_sudo = rec.sudo()
            has_fil_cons = bool(FilCons and FilCons.search_count([('job_id', '=', rec_sudo.id)]))
            has_links = bool(
                HandoverLine.search_count([('job_id', '=', rec_sudo.id)])
                or (MoldMaster and MoldMaster.search_count([('print_job_id', '=', rec_sudo.id)]))
                or (MoldJob and MoldJob.search_count([('print_job_id', '=', rec_sudo.id)]))
                or (ClientPiece and ClientPiece.search_count([('print_job_id', '=', rec_sudo.id)]))
            )
            if (
                rec_sudo.state not in ('draft', 'cancelled')
                or float(rec_sudo.handed_over_qty or 0.0) > 0.0
                or float(rec_sudo.actual_consumed_grams or 0.0) > 0.0
                or float(rec_sudo.actual_waste_grams or 0.0) > 0.0
                or rec_sudo.qc_check_ids
                or has_fil_cons
                or rec_sudo.attempt_ids
                or has_links
            ):
                raise UserError(_(_UNLINK_REFUSED_MSG))
        return super(Alter3dGuardedWorkflowMixin, self).unlink()

    @api.private
    def _assert_workshop_or_commercial_actor(self, company, allow_sales=False):
        user = self.env.user
        if not user or not user.active:
            raise AccessError(_('Active authenticated user required.'))
        cid = company.id if isinstance(company, models.BaseModel) else int(company)
        if not cid or cid not in user.company_ids.ids or cid not in self.env.companies.ids:
            raise AccessError(_('User is not granted access to the Print Job owning company.'))
        allowed_groups = list(WORKSHOP_EXEC_GROUPS)
        if allow_sales:
            allowed_groups.append('alter3d_security.group_alter3d_sales')
        if not any(user.has_group(g) for g in allowed_groups):
            raise AccessError(_('Your role is not authorized to perform this Print Job action.'))

    @api.private
    def _compute_assembly_sha256(self):
        self.ensure_one()
        rec_sudo = self.sudo()
        parts_payload = []
        for idx, part in enumerate(rec_sudo.part_ids.sorted(key=lambda p: (p.sequence, p.id))):
            parts_payload.append({
                'idx': idx,
                'name': part.name,
                'qty': float(part.quantity),
                'asset_id': part.design_asset_id.id or 0,
                'version_id': part.design_version_id.id or 0,
                'sha256': part.sha256_snapshot or '',
                'nozzle': part.nozzle_mm,
                'grams': float(part.estimated_grams),
            })
        blob = json.dumps(parts_payload, sort_keys=True, separators=(',', ':'))
        return hashlib.sha256(blob.encode('utf-8')).hexdigest()

    @api.private
    def _assert_commercial_release_eligible(self):
        """PC-R1-001 & Unpaid Pay-Later Hold check before queueing or starting new attempts."""
        self.ensure_one()
        rec_sudo = self.sudo()
        if rec_sudo.job_type != 'customer':
            return True
        partner = rec_sudo.partner_id
        if partner and getattr(partner, 'alter3d_credit_hold', False):
            # Allow only if an explicit Owner release disposition exists on the linked SO
            so = rec_sudo.sale_order_id
            latest_disp = (
                self.env['alter3d.print.unpaid.disposition'].sudo().search(
                    [('sale_order_id', '=', so.id)], order='id desc', limit=1
                )
                if so
                else False
            )
            if not (latest_disp and latest_disp.decision == 'release_handover'):
                raise ValidationError(_(
                    'Customer account has an active credit hold; Print Job cannot be queued or started.'
                ))
        if rec_sudo.sale_order_id and rec_sudo.sale_order_id._alter3d_pe_has_unpaid_printed_hold():
            raise ValidationError(_(
                'Order %s has unpaid completed print work under hold; no new attempt may be queued or started '
                'until settled or released by an Operational Owner.'
            ) % rec_sudo.sale_order_id.name)
        return True

    def action_approve_design(self):
        """P5-03: Bind exact assembly & design file SHA-256 versions before queueing."""
        for rec in self:
            rec._assert_workshop_or_commercial_actor(rec.company_id, allow_sales=True)
            if rec.state != 'draft':
                raise ValidationError(_('Only Draft Print Jobs can be design-approved.'))
            if not rec.part_ids:
                raise ValidationError(_('Print Job %s requires at least one assembly part before approval.') % rec.name)

            for part in rec.sudo().part_ids:
                part._lock_version_snapshot()
                if part.design_asset_id and part.design_asset_id.state == 'draft':
                    # Lock/approve linked file asset if caller has permission, or verify non-trashed
                    if getattr(part.design_asset_id, 'in_trash', False):
                        raise ValidationError(_('Cannot approve a Print Job referencing a trashed design file.'))

            assembly_hash = rec._compute_assembly_sha256()
            rec._write_guarded(
                {
                    'state': 'design_approved',
                    'approved_by': self.env.user.id,
                    'approved_at': fields.Datetime.now(),
                    'approved_design_hash': assembly_hash,
                },
                _token=_WORKFLOW_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='PRINT_DESIGN_APPROVED',
                summary=f'Print Job {rec.name} design approved',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'job_ref': rec.name,
                    'job_type': rec.job_type,
                    'approved_design_hash': assembly_hash,
                    'part_count': len(rec.part_ids),
                },
            )
        return True

    def action_assign_operator(self, operator_id=False):
        """P5-05: Controlled operator assignment preserving guarded workflow state."""
        for rec in self:
            rec._assert_workshop_or_commercial_actor(rec.company_id, allow_sales=False)
            op_id = operator_id or self.env.user.id
            op_user = self.env['res.users'].sudo().browse(int(op_id))
            if not op_user.exists() or rec.company_id.id not in op_user.company_ids.ids:
                raise ValidationError(_('Assigned operator must belong to the Print Job owning company.'))
            rec._write_guarded({'assigned_operator_id': op_user.id}, _token=_WORKFLOW_TOKEN)
        return True

    def action_queue(self):
        """P5-05: Release approved Print Job into the workshop queue and create initial physical attempt."""
        Attempt = self.env['alter3d.print.attempt']
        for rec in self:
            rec._assert_workshop_or_commercial_actor(rec.company_id, allow_sales=True)
            if rec.state != 'design_approved':
                raise ValidationError(_('Print Job %s must be Design Approved before queueing.') % rec.name)
            rec._assert_commercial_release_eligible()

            rec._write_guarded({'state': 'queued'}, _token=_WORKFLOW_TOKEN)
            if not rec.attempt_ids:
                Attempt.sudo().create({
                    'job_id': rec.id,
                    'company_id': rec.company_id.id,
                    'attempt_no': 1,
                    'operator_id': rec.assigned_operator_id.id or False,
                    'estimated_grams': rec.sudo().estimated_total_grams,
                    'estimated_hours': rec.sudo().estimated_print_hours,
                })
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='PRINT_JOB_QUEUED',
                summary=f'Print Job {rec.name} queued',
                res_model=rec._name,
                res_id=rec.id,
                details={'job_ref': rec.name, 'job_type': rec.job_type},
            )
        return True

    def action_complete_postproc(self):
        """P5-07: Complete all pending post-processing steps and move job to QC Pending."""
        for rec in self:
            rec._assert_workshop_or_commercial_actor(rec.company_id, allow_sales=False)
            if rec.state not in ('post_processing', 'printing'):
                raise ValidationError(_('Print Job %s is not in Post-Processing state.') % rec.name)
            if not any(a.state == 'succeeded' for a in rec.attempt_ids):
                raise ValidationError(_('Cannot complete post-processing without a succeeded print attempt.'))
            for step in rec.postproc_ids.filtered(lambda s: s.state == 'pending'):
                step.action_mark_done()
            rec._write_guarded({'state': 'qc_pending'}, _token=_WORKFLOW_TOKEN)
        return True

    def action_mark_ready(self):
        """P5-07: Gate Ready state strictly behind succeeded attempt + completed post-proc + QC Pass."""
        for rec in self:
            rec._assert_workshop_or_commercial_actor(rec.company_id, allow_sales=False)
            if not any(a.state == 'succeeded' for a in rec.attempt_ids):
                raise ValidationError(_('Print Job %s cannot be marked Ready without a succeeded physical attempt.') % rec.name)
            if any(p.state != 'done' for p in rec.postproc_ids):
                raise ValidationError(_('All post-processing steps on %s must be completed before Ready.') % rec.name)
            latest_qc = rec.qc_check_ids.sorted(key=lambda q: q.id, reverse=True)[:1]
            if not latest_qc or latest_qc.result != 'pass':
                raise ValidationError(_(
                    'Mandatory Quality Control Pass is required before marking Print Job %s Ready.'
                ) % rec.name)
            rec._write_guarded({'state': 'ready'}, _token=_WORKFLOW_TOKEN)
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='PRINT_JOB_READY',
                summary=f'Print Job {rec.name} passed QC and is Ready',
                res_model=rec._name,
                res_id=rec.id,
                details={'job_ref': rec.name, 'qc_id': latest_qc.id},
            )
        return True

    def action_repeat_approved_print(self):
        """R-15: 1-Click Repeat Approved Print preserving verified file lineage with fresh job approval."""
        self.ensure_one()
        self._assert_workshop_or_commercial_actor(self.company_id, allow_sales=True)
        src = self.sudo()
        if not src.approved_design_hash or src.state == 'draft':
            raise ValidationError(_('Only a previously approved Print Job can be repeated with 1-click Repeat Print.'))

        new_parts = []
        for part in src.part_ids.sorted(key=lambda p: (p.sequence, p.id)):
            if part.design_asset_id and getattr(part.design_asset_id, 'in_trash', False):
                raise ValidationError(_('Cannot repeat Print Job: linked file asset %s is in Trash.') % part.design_asset_id.name)
            new_parts.append(Command.create({
                'sequence': part.sequence,
                'name': part.name,
                'design_asset_id': part.design_asset_id.id or False,
                'design_version_id': part.design_version_id.id or False,
                'sha256_snapshot': part.sha256_snapshot,
                'quantity': part.quantity,
                'material_type': part.material_type,
                'color_name': part.color_name,
                'nozzle_mm': part.nozzle_mm,
                'estimated_grams': part.estimated_grams,
                'estimated_purge_grams': part.estimated_purge_grams,
                'estimated_hours': part.estimated_hours,
                'image_1920': part.image_1920,
            }))

        new_postproc = [
            Command.create({
                'operation_type': pp.operation_type,
                'description': pp.description,
                'duration_hours': pp.duration_hours,
            })
            for pp in src.postproc_ids
        ]

        new_job = self.create({
            'company_id': src.company_id.id,
            'job_type': src.job_type,
            'partner_id': src.partner_id.id or False,
            'order_ref_code': src.order_ref_code,
            'is_repeat_order': True,
            'source_repeat_job_id': src.id,
            'is_food_contact': src.is_food_contact,
            'required_material': src.required_material,
            'required_color': src.required_color,
            'required_nozzle_mm': src.required_nozzle_mm,
            'requested_qty': src.requested_qty,
            'cost_profile_id': src.cost_profile_id.id or False,
            'estimated_labor_hours': src.estimated_labor_hours,
            'estimated_postproc_hours': src.estimated_postproc_hours,
            'commercial_setup_fee_dzd': src.commercial_setup_fee_dzd,
            'commercial_design_fee_dzd': 0.0,  # Design already completed on original job
            'selling_price_dzd': src.selling_price_dzd,
            'image_1920': src.image_1920,
            'part_ids': new_parts,
            'postproc_ids': new_postproc,
        })
        self.env['alter3d.audit.log'].log_event(
            company=src.company_id,
            event_code='PRINT_JOB_REPEAT_CREATED',
            summary=f'Repeat Print Job {new_job.name} created from {src.name}',
            res_model=self._name,
            res_id=new_job.id,
            details={'source_job_id': src.id, 'source_job_ref': src.name, 'new_job_ref': new_job.name},
        )
        return new_job

    def action_cancel(self):
        for rec in self:
            rec._assert_workshop_or_commercial_actor(rec.company_id, allow_sales=True)
            if rec.state in ('ready', 'delivered'):
                raise ValidationError(_('Ready or Handed-Over Print Jobs cannot be cancelled.'))
            if any(a.state == 'printing' for a in rec.attempt_ids):
                raise ValidationError(_('Stop or fail the active printing attempt before cancelling the Print Job.'))
            for att in rec.attempt_ids.filtered(lambda a: a.state == 'queued'):
                att.sudo().write({'state': 'cancelled'})
            rec._write_guarded({'state': 'cancelled'}, _token=_WORKFLOW_TOKEN)
        return True

    def action_extract_3mf_piece_previews(self):
        """Extract .3mf plate cover and fixed-angle per-piece isometric PNGs (pieces only, never molds)."""
        if 'alter3d.bambu.file.parser' not in self.env:
            return False
        parser = self.env['alter3d.bambu.file.parser'].sudo()
        for rec in self:
            rec._assert_workshop_or_commercial_actor(rec.company_id, allow_sales=True)
            if rec.sudo().job_type == 'mold_master':
                continue
            is_draft = rec.sudo().state == 'draft'
            parser._extract_3mf_piece_previews_for_job(
                rec,
                create_missing_parts=is_draft and not self.env.context.get('no_expand_3mf_parts'),
                only_missing=not is_draft,
            )
        return True

    def action_generate_piece_checklist(self):
        """Generate per-piece impression & QC checklist rows from assembly parts or requested units."""
        PieceCheck = self.env['alter3d.print.job.piece.check']
        for rec in self:
            rec._assert_workshop_or_commercial_actor(rec.company_id, allow_sales=True)
            rec_sudo = rec.sudo()
            if rec_sudo.state in ('delivered', 'cancelled'):
                raise ValidationError(_('La checklist pièces ne peut plus être modifiée sur un travail livré ou annulé.'))
            existing_labels = set(rec_sudo.piece_check_ids.mapped('piece_label'))
            seq = (max(rec_sudo.piece_check_ids.mapped('sequence') or [0]) // 10) * 10
            to_create = []
            parts = rec_sudo.part_ids.sorted(key=lambda p: (p.sequence, p.id))
            req_units = max(1, int(round(float(rec_sudo.requested_qty or 1.0))))
            if parts:
                for part in parts:
                    part_qty = max(1, int(round(float(part.quantity or 1.0))))
                    if len(parts) == 1 and part_qty == 1 and req_units > 1:
                        part_qty = req_units
                    part_qty = min(part_qty, 500)
                    for idx in range(1, part_qty + 1):
                        if len(to_create) + len(existing_labels) >= 500:
                            break
                        label = f'{part.name} #{idx}/{part_qty}' if part_qty > 1 else part.name
                        if label in existing_labels:
                            continue
                        seq += 10
                        existing_labels.add(label)
                        to_create.append({
                            'job_id': rec.id,
                            'sequence': seq,
                            'piece_label': label,
                        })
            else:
                unit_count = min(req_units, 500)
                for idx in range(1, unit_count + 1):
                    label = f'{rec_sudo.name} — Pièce #{idx}/{unit_count}' if unit_count > 1 else f'{rec_sudo.name} — Pièce #1'
                    if label in existing_labels:
                        continue
                    seq += 10
                    existing_labels.add(label)
                    to_create.append({
                        'job_id': rec.id,
                        'sequence': seq,
                        'piece_label': label,
                    })
            if to_create:
                PieceCheck.create(to_create)
        return True


class Alter3dPrintJobPart(models.Model):
    """P5-02 & R-15 multi-part assembly breakdown linked to alter3d_files versions."""

    _name = 'alter3d.print.job.part'
    _description = 'ALTER3D Print Job Assembly Part'
    _inherit = ['alter3d.company.validator.mixin']
    _check_company_auto = True
    _order = 'sequence asc, id asc'

    sequence = fields.Integer(default=10)
    job_id = fields.Many2one(
        'alter3d.print.job',
        string='Print Job',
        required=True,
        index=True,
        ondelete='cascade',
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        related='job_id.company_id',
        store=True,
        readonly=True,
        index=True,
    )
    name = fields.Char(string='Part Name', required=True)
    design_asset_id = fields.Many2one(
        'alter3d.file.asset',
        string='Design / Slice File Asset',
        check_company=True,
        ondelete='restrict',
    )
    design_version_id = fields.Many2one(
        'alter3d.file.version',
        string='Locked File Version',
        check_company=True,
        ondelete='restrict',
    )
    sha256_snapshot = fields.Char(string='File SHA-256 Snapshot', size=64, readonly=True)
    quantity = fields.Float(string='Qty per Set', digits=(10, 2), required=True, default=1.0)
    material_type = fields.Selection(
        selection=[
            ('PLA', 'PLA'),
            ('PLA+', 'PLA+'),
            ('PETG', 'PETG'),
            ('ABS', 'ABS'),
            ('ASA', 'ASA'),
            ('TPU', 'TPU'),
            ('PA-CF', 'PA-CF'),
            ('PVA', 'PVA / Support'),
            ('OTHER', 'Other'),
        ],
        string='Material',
        default='PLA',
        required=True,
    )
    color_name = fields.Char(string='Color')
    nozzle_mm = fields.Selection(
        selection=[('0.2', '0.2 mm'), ('0.4', '0.4 mm'), ('0.6', '0.6 mm'), ('0.8', '0.8 mm')],
        string='Nozzle',
        default='0.4',
        required=True,
    )
    estimated_grams = fields.Float(string='Model Filament (g)', digits=(12, 2), required=True, default=0.0)
    estimated_purge_grams = fields.Float(string='Purge / Support (g)', digits=(12, 2), default=0.0)
    estimated_hours = fields.Float(string='Print Hours', digits=(10, 2), required=True, default=0.0)
    image_1920 = fields.Image(string='Piece Preview', max_width=1024, max_height=1024)
    image_128 = fields.Image(
        string='Piece Thumbnail',
        related='image_1920',
        max_width=128,
        max_height=128,
        store=True,
    )

    @api.onchange('design_asset_id')
    def _onchange_design_asset_id(self):
        if self.design_asset_id:
            asset = self.design_asset_id
            if asset.current_version_id:
                self.design_version_id = asset.current_version_id
            if asset.estimated_grams and not self.estimated_grams:
                self.estimated_grams = asset.estimated_grams
            if asset.estimated_hours and not self.estimated_hours:
                self.estimated_hours = asset.estimated_hours
            if asset.nozzle_hint in ('0.2', '0.4', '0.6', '0.8'):
                self.nozzle_mm = asset.nozzle_hint

    @api.private
    def _lock_version_snapshot(self):
        for rec in self:
            rec_sudo = rec.sudo()
            ver = rec_sudo.design_version_id or (rec_sudo.design_asset_id.current_version_id if rec_sudo.design_asset_id else False)
            if ver:
                super(Alter3dPrintJobPart, rec_sudo).write({
                    'design_version_id': ver.id,
                    'sha256_snapshot': ver.sha256_hash or '',
                })

    @api.private
    def _set_preview_image(self, image_b64):
        for rec in self:
            rec_sudo = rec.sudo()
            if rec_sudo.job_id.sudo().state != 'draft':
                if rec_sudo.image_1920 or not image_b64:
                    raise AccessError(_('Approved assembly part previews are locked and cannot be overwritten.'))
            super(Alter3dPrintJobPart, rec_sudo).write({'image_1920': image_b64 or False})

    @api.private
    def _auto_extract_3mf_previews(self):
        if self.env.context.get('skip_3mf_auto_extract') or 'alter3d.bambu.file.parser' not in self.env:
            return
        jobs = self.sudo().mapped('job_id').filtered(
            lambda j: j.job_type != 'mold_master'
            and any(
                p.design_asset_id and (
                    (p.design_asset_id.file_format or '') == '3mf'
                    or (p.design_asset_id.draft_filename or '').lower().endswith('.3mf')
                    or (p.design_version_id.filename or '').lower().endswith('.3mf')
                )
                for p in j.part_ids
            )
        )
        if jobs:
            try:
                with self.env.cr.savepoint():
                    self.env['alter3d.bambu.file.parser'].sudo()._extract_3mf_piece_previews_for_job(
                        jobs,
                        create_missing_parts=False,
                        only_missing=True,
                    )
            except Exception as exc:
                _logger.warning('Best-effort 3MF preview auto-extract deferred for job(s) %s: %s', jobs.ids, exc)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            job_id = vals.get('job_id')
            if job_id:
                job = self.env['alter3d.print.job'].sudo().browse(job_id)
                if job.state != 'draft':
                    raise AccessError(_('Cannot add assembly parts after Print Job design approval.'))
            if vals.get('design_asset_id') and not vals.get('design_version_id'):
                asset = self.env['alter3d.file.asset'].sudo().browse(vals['design_asset_id'])
                if asset.current_version_id:
                    vals['design_version_id'] = asset.current_version_id.id
                    vals.setdefault('sha256_snapshot', asset.current_version_id.sha256_hash or '')
        parts = super().create(vals_list)
        if any(v.get('design_asset_id') or v.get('design_version_id') for v in vals_list):
            parts._auto_extract_3mf_previews()
        return parts

    def write(self, vals):
        for rec in self:
            if rec.job_id.sudo().state != 'draft':
                raise AccessError(_('Approved assembly parts are locked and cannot be overwritten (§17.3).'))
        res = super().write(vals)
        if 'design_asset_id' in vals or 'design_version_id' in vals:
            self._auto_extract_3mf_previews()
        return res

    def unlink(self):
        for rec in self:
            if rec.job_id.sudo().state != 'draft':
                raise AccessError(_('Approved assembly parts cannot be deleted.'))
        return super().unlink()


class Alter3dPrintAttempt(models.Model):
    """P5-01 & P5-06 physical print attempt with reprint lineage & R-16 1-click failure tags."""

    _name = 'alter3d.print.attempt'
    _description = 'ALTER3D Physical Print Attempt'
    _inherit = ['alter3d.company.validator.mixin', 'alter3d.cost.privacy.mixin', 'mail.thread']
    _check_company_auto = True
    _order = 'job_id desc, attempt_no asc, id asc'

    _alter3d_cost_fields = frozenset({
        'material_cost_snapshot_dzd',
    })

    name = fields.Char(string='Attempt Ref', required=True, copy=False, default='New')
    job_id = fields.Many2one(
        'alter3d.print.job',
        string='Print Job',
        required=True,
        index=True,
        ondelete='restrict',
    )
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
        related='job_id.currency_id',
        store=True,
        readonly=True,
    )
    attempt_no = fields.Integer(string='Attempt #', required=True, default=1, readonly=True)
    parent_attempt_id = fields.Many2one(
        'alter3d.print.attempt',
        string='Reprint Of Attempt',
        check_company=True,
        readonly=True,
        ondelete='restrict',
    )
    operator_id = fields.Many2one(
        'res.users',
        string='Operator',
        check_company=True,
        ondelete='restrict',
    )
    state = fields.Selection(
        selection=[
            ('queued', 'Queued'),
            ('printing', 'Printing'),
            ('succeeded', 'Succeeded'),
            ('failed', 'Failed'),
            ('cancelled', 'Cancelled'),
        ],
        string='Attempt State',
        required=True,
        default='queued',
        readonly=True,
        tracking=True,
    )
    started_at = fields.Datetime(string='Started At', readonly=True)
    finished_at = fields.Datetime(string='Finished At', readonly=True)
    estimated_hours = fields.Float(string='Estimated Hours', digits=(10, 2), default=0.0)
    actual_hours = fields.Float(string='Actual Hours', digits=(10, 2), default=0.0)
    estimated_grams = fields.Float(string='Estimated Filament (g)', digits=(12, 2), default=0.0)
    actual_grams = fields.Float(string='Actual Filament (g)', digits=(12, 2), default=0.0)
    waste_grams = fields.Float(string='Waste Filament (g)', digits=(12, 2), default=0.0, readonly=True)

    # Protected snapshot cost populated by filament consumption or cost profile
    material_cost_snapshot_dzd = fields.Monetary(
        string='Material Cost Snapshot (DA)',
        currency_field='currency_id',
        default=0.0,
        readonly=True,
        groups=COST_GROUPS_CSV,
    )

    # R-16: 1-Click Failure Tags (Adhesion / Nozzle / Power + standard workshop tags)
    failure_tag = fields.Selection(
        selection=[
            ('adhesion', 'Adhesion'),
            ('nozzle', 'Nozzle'),
            ('power', 'Power'),
            ('filament_jam', 'Filament / AMS'),
            ('model_slice', 'Model / Slice'),
            ('operator', 'Operator'),
            ('other', 'Other'),
        ],
        string='Failure Tag',
        tracking=True,
    )
    failure_notes = fields.Text(string='Failure Notes')

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = seq.next_by_code('alter3d.print.attempt') or 'ATT/NEW'
            if vals.get('job_id') and not vals.get('company_id'):
                job = self.env['alter3d.print.job'].sudo().browse(vals['job_id'])
                vals['company_id'] = job.company_id.id
        return super().create(vals_list)

    def unlink(self):
        raise UserError(_(
            'Suppression interdite (§19) : les tentatives d\'impression sont des journaux de production '
            'permanents. Utilisez Annuler.'
        ))

    _FINISHED_STATES = ('succeeded', 'failed', 'cancelled')
    _CHATTER_FIELDS = frozenset({
        'message_follower_ids',
        'message_ids',
        'activity_ids',
        'message_main_attachment_id',
    })

    def write(self, vals):
        if not self.env.su:
            if set(vals) - self._CHATTER_FIELDS and any(att.state in self._FINISHED_STATES for att in self.sudo()):
                raise AccessError(_(
                    'Une tentative terminée est un journal de production permanent : '
                    'elle ne peut plus être modifiée.'
                ))
            if any(
                f in vals
                for f in (
                    'state',
                    'started_at',
                    'finished_at',
                    'waste_grams',
                    'material_cost_snapshot_dzd',
                    'attempt_no',
                    'parent_attempt_id',
                    'job_id',
                    'company_id',
                )
            ):
                raise AccessError(_(
                    'Direct modification of physical attempt state, timestamps, waste, or cost snapshots is forbidden; '
                    'use authorized workshop attempt actions.'
                ))
        return super().write(vals)

    def action_start_printing(self):
        for att in self:
            att.job_id._assert_workshop_or_commercial_actor(att.company_id, allow_sales=False)
            if att.state != 'queued':
                raise ValidationError(_('Only Queued attempts can be started.'))
            att.job_id._assert_commercial_release_eligible()
            now_dt = fields.Datetime.now()
            super(Alter3dPrintAttempt, att.sudo()).write({
                'state': 'printing',
                'started_at': now_dt,
                'operator_id': att.operator_id.id or self.env.user.id,
            })
            att.job_id._write_guarded({'state': 'printing'}, _token=_WORKFLOW_TOKEN)
            so = att.job_id.sudo().sale_order_id
            if so and hasattr(so, '_alter3d_mark_work_started'):
                so._alter3d_mark_work_started()
        return True

    def action_mark_succeeded(self, actual_grams=None, actual_hours=None):
        for att in self:
            att.job_id._assert_workshop_or_commercial_actor(att.company_id, allow_sales=False)
            if att.state != 'printing':
                raise ValidationError(_('Only Printing attempts can be marked Succeeded.'))

            has_prior_consumption = False
            logged_grams = 0.0
            if 'alter3d.filament.consumption' in self.env:
                prior_cons = self.env['alter3d.filament.consumption'].sudo().search([
                    ('attempt_id', '=', att.id),
                ])
                if prior_cons:
                    has_prior_consumption = True
                    logged_grams = round(sum(float(c.consumed_grams or 0.0) for c in prior_cons), 4)

            assigned_spool = getattr(att, 'spool_id', False) or getattr(att.job_id, 'allocated_spool_id', False)
            est_grams = float(att.estimated_grams or att.job_id.sudo().estimated_total_grams or 0.0)
            expects_filament = bool(assigned_spool or est_grams > 0.0)

            grams = float(att.actual_grams if actual_grams is None else actual_grams)
            if grams < 0.0:
                raise ValidationError(_('Measured filament consumption cannot be negative on %s.') % att.name)
            if not has_prior_consumption and expects_filament and grams <= 0.0:
                raise ValidationError(_(
                    'Measured filament consumption (actual_grams > 0g) is required before completing attempt %s.'
                ) % att.name)
            if has_prior_consumption and grams <= 0.0:
                grams = logged_grams

            hours = float(att.actual_hours if actual_hours is None else actual_hours)
            if hours <= 0.0 and att.estimated_hours > 0.0:
                hours = float(att.estimated_hours)

            super(Alter3dPrintAttempt, att.sudo()).write({
                'state': 'succeeded',
                'finished_at': fields.Datetime.now(),
                'actual_grams': round(max(0.0, grams), 4),
                'actual_hours': round(max(0.0, hours), 4),
            })
            next_job_state = 'post_processing' if att.job_id.postproc_ids else 'qc_pending'
            att.job_id._write_guarded({'state': next_job_state}, _token=_WORKFLOW_TOKEN)
        return True

    @api.private
    def _record_failure_with_tag(self, tag, notes=False, actual_grams=None, actual_hours=None):
        for att in self:
            att.job_id._assert_workshop_or_commercial_actor(att.company_id, allow_sales=False)
            if att.state not in ('printing', 'queued'):
                raise ValidationError(_('Only active or queued attempts can be marked Failed.'))
            grams = float(att.actual_grams if actual_grams is None else actual_grams)
            hours = float(att.actual_hours if actual_hours is None else actual_hours)
            super(Alter3dPrintAttempt, att.sudo()).write({
                'state': 'failed',
                'finished_at': fields.Datetime.now(),
                'failure_tag': tag,
                'failure_notes': notes or att.failure_notes or False,
                'actual_grams': round(max(0.0, grams), 4),
                'waste_grams': round(max(0.0, grams), 4),
                'actual_hours': round(max(0.0, hours), 4),
            })
            att.job_id._write_guarded({'state': 'failed'}, _token=_WORKFLOW_TOKEN)
            self.env['alter3d.audit.log'].log_event(
                company=att.company_id,
                event_code='PRINT_ATTEMPT_FAILED',
                summary=f'Print Attempt {att.name} failed ({tag})',
                res_model=att._name,
                res_id=att.id,
                details={
                    'attempt_ref': att.name,
                    'job_ref': att.job_id.name,
                    'failure_tag': tag,
                    'waste_grams': round(max(0.0, grams), 4),
                },
            )
        return True

    # R-16: 1-Click Failure Tag Buttons
    def action_fail_adhesion(self):
        return self._record_failure_with_tag('adhesion')

    def action_fail_nozzle(self):
        return self._record_failure_with_tag('nozzle')

    def action_fail_power(self):
        return self._record_failure_with_tag('power')

    def action_mark_failed(self):
        for att in self:
            tag = att.failure_tag or 'other'
            att._record_failure_with_tag(tag, notes=att.failure_notes)
        return True

    def action_create_reprint_attempt(self):
        """P5-06: Spawn linked Reprint Attempt preserving failed attempt history & checking unpaid holds."""
        self.ensure_one()
        self.job_id._assert_workshop_or_commercial_actor(self.company_id, allow_sales=False)
        if self.state != 'failed':
            raise ValidationError(_('Reprint can only be spawned from a Failed attempt.'))
        self.job_id._assert_commercial_release_eligible()

        next_no = max(self.job_id.sudo().attempt_ids.mapped('attempt_no') or [0]) + 1
        reprint = self.sudo().create({
            'job_id': self.job_id.id,
            'company_id': self.company_id.id,
            'attempt_no': next_no,
            'parent_attempt_id': self.id,
            'operator_id': self.operator_id.id or self.env.user.id,
            'estimated_grams': self.estimated_grams,
            'estimated_hours': self.estimated_hours,
        })
        self.job_id._write_guarded({'state': 'queued'}, _token=_WORKFLOW_TOKEN)
        self.env['alter3d.audit.log'].log_event(
            company=self.company_id,
            event_code='PRINT_REPRINT_CREATED',
            summary=f'Reprint Attempt #{next_no} created for {self.job_id.name}',
            res_model=self._name,
            res_id=reprint.id,
            details={'job_ref': self.job_id.name, 'parent_attempt_id': self.id, 'attempt_no': next_no},
        )
        return reprint


class Alter3dPrintPostproc(models.Model):
    """P5-07 configurable post-processing operation per Print Job."""

    _name = 'alter3d.print.postproc'
    _description = 'ALTER3D Print Post-Processing Operation'
    _inherit = ['alter3d.company.validator.mixin']
    _check_company_auto = True
    _order = 'id asc'

    job_id = fields.Many2one('alter3d.print.job', required=True, index=True, ondelete='cascade')
    company_id = fields.Many2one(
        'res.company',
        related='job_id.company_id',
        store=True,
        readonly=True,
        index=True,
    )
    operation_type = fields.Selection(
        selection=[
            ('support_removal', 'Support Removal'),
            ('sanding', 'Sanding & Surface Finish'),
            ('heat_insert_assembly', 'Heat-Insert & Multi-Part Assembly'),
            ('priming_painting', 'Priming / Painting'),
            ('cleaning_curing', 'Washing / Post-Curing'),
            ('other', 'Other Finishing'),
        ],
        string='Operation',
        required=True,
        default='support_removal',
    )
    description = fields.Char(string='Instructions')
    duration_hours = fields.Float(string='Duration (hrs)', digits=(10, 2), default=0.25)
    operator_id = fields.Many2one('res.users', string='Completed By', check_company=True, readonly=True)
    completed_at = fields.Datetime(string='Completed At', readonly=True)
    state = fields.Selection(
        selection=[('pending', 'Pending'), ('done', 'Done')],
        default='pending',
        required=True,
        readonly=True,
    )

    def action_mark_done(self):
        for rec in self:
            rec.job_id._assert_workshop_or_commercial_actor(rec.company_id, allow_sales=False)
            super(Alter3dPrintPostproc, rec.sudo()).write({
                'state': 'done',
                'operator_id': self.env.user.id,
                'completed_at': fields.Datetime.now(),
            })
        return True


class Alter3dPrintQualityCheck(models.Model):
    """P5-07 mandatory quality-control inspection gating Ready status."""

    _name = 'alter3d.print.quality.check'
    _description = 'ALTER3D Print Quality Check'
    _inherit = ['alter3d.company.validator.mixin']
    _check_company_auto = True
    _order = 'id desc'

    job_id = fields.Many2one('alter3d.print.job', required=True, index=True, ondelete='restrict')
    company_id = fields.Many2one(
        'res.company',
        related='job_id.company_id',
        store=True,
        readonly=True,
        index=True,
    )
    attempt_id = fields.Many2one('alter3d.print.attempt', string='Inspected Attempt', check_company=True)
    inspector_id = fields.Many2one(
        'res.users',
        string='Inspector',
        required=True,
        default=lambda self: self.env.user,
        check_company=True,
        readonly=True,
    )
    checked_at = fields.Datetime(string='Checked At', required=True, default=fields.Datetime.now, readonly=True)
    dimensional_ok = fields.Boolean(string='Dimensions OK', default=True)
    surface_ok = fields.Boolean(string='Surface & Layer Adhesion OK', default=True)
    result = fields.Selection(
        selection=[('pass', 'Pass'), ('fail', 'Fail')],
        string='QC Result',
        required=True,
        default='pass',
    )
    notes = fields.Text(string='Inspection Notes')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            job = self.env['alter3d.print.job'].sudo().browse(vals.get('job_id'))
            if job.exists():
                job._assert_workshop_or_commercial_actor(job.company_id, allow_sales=False)
        return super().create(vals_list)

    def unlink(self):
        raise AccessError(_('Quality Control records are auditable and cannot be deleted.'))


class Alter3dPrintUnpaidDisposition(models.Model):
    """Owner-only append-only unpaid pay-later hold disposition (P4-P5-approved-excerpts.md)."""

    _name = 'alter3d.print.unpaid.disposition'
    _description = 'ALTER3D Unpaid Printed Work Disposition'
    _inherit = ['alter3d.company.validator.mixin']
    _check_company_auto = True
    _order = 'id desc'

    name = fields.Char(string='Reference', required=True, readonly=True, default='New')
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        readonly=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one(
        'res.currency',
        required=True,
        readonly=True,
        default=lambda self: self.env.company.currency_id or self.env.ref('base.DZD'),
    )
    sale_order_id = fields.Many2one(
        'sale.order',
        string='Sales Order',
        required=True,
        readonly=True,
        check_company=True,
        ondelete='restrict',
    )
    decision = fields.Selection(
        selection=[
            ('release_handover', 'Libérer la remise (Release Hold)'),
            ('maintain_hold', 'Maintenir la retenue (Keep Hold)'),
        ],
        string='Owner Decision',
        required=True,
        readonly=True,
    )
    reason = fields.Text(string='Written Reason', required=True, readonly=True)
    outstanding_snapshot_dzd = fields.Monetary(
        string='Outstanding Balance Snapshot (DA)',
        currency_field='currency_id',
        required=True,
        readonly=True,
    )
    actor_user_id = fields.Many2one(
        'res.users',
        string='Decided By (Owner)',
        required=True,
        readonly=True,
        check_company=True,
        ondelete='restrict',
    )
    decided_at = fields.Datetime(string='Server Timestamp', required=True, readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        settings = self.env['alter3d.security.settings']
        seq = self.env['ir.sequence'].sudo()
        now_dt = fields.Datetime.now()
        prepared = []
        for vals in vals_list:
            so = self.env['sale.order'].sudo().browse(vals.get('sale_order_id'))
            if not so.exists():
                raise ValidationError(_('Valid Sales Order is required for Unpaid Disposition.'))
            company = so.company_id
            settings._assert_operational_owner(company)
            reason = (vals.get('reason') or '').strip()
            if not reason:
                raise ValidationError(_('A written reason is mandatory for unpaid hold disposition.'))

            verified_paid = 0.0
            if 'alter3d.sale.payment' in self.env:
                pay_model = self.env['alter3d.sale.payment'].sudo()
                so_field = 'sale_order_id' if 'sale_order_id' in pay_model._fields else 'order_id'
                payments = pay_model.search([(so_field, '=', so.id), ('state', '=', 'verified')])
                verified_paid = sum(float(p.amount or 0.0) for p in payments)
            outstanding = max(0.0, round(float(so.amount_total or 0.0) - verified_paid, 2))

            row = dict(vals)
            row['name'] = seq.next_by_code('alter3d.print.unpaid.disposition') or 'UPD/NEW'
            row['company_id'] = company.id
            row['currency_id'] = (company.currency_id or self.env.ref('base.DZD')).id
            row['reason'] = reason
            row['outstanding_snapshot_dzd'] = outstanding
            row['actor_user_id'] = self.env.user.id
            row['decided_at'] = now_dt
            prepared.append(row)

        records = super().create(prepared)
        for rec in records:
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='UNPAID_HOLD_DISPOSITION',
                summary=f'Unpaid hold decision ({rec.decision}) on {rec.sale_order_id.name}',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'decision': rec.decision,
                    'outstanding_snapshot_dzd': float(rec.outstanding_snapshot_dzd),
                    'sale_order': rec.sale_order_id.name,
                },
            )
        return records

    def write(self, vals):
        raise AccessError(_('Unpaid hold disposition records are append-only and cannot be modified.'))

    def unlink(self):
        raise AccessError(_('Unpaid hold disposition records are append-only and cannot be deleted.'))


class Alter3dPrintHandover(models.Model):
    """PA-04 / D-6 auditable partial, full & multi-order pickup record (zero extra stock/GL moves)."""

    _name = 'alter3d.print.handover'
    _description = 'ALTER3D Print Pickup & Handover Record'
    _inherit = ['alter3d.workshop.company.guard.mixin', 'alter3d.guarded.workflow.mixin', 'alter3d.company.validator.mixin', 'mail.thread']
    _check_company_auto = True
    _order = 'id desc'

    _alter3d_guarded_fields = ('state', 'confirmed_by', 'confirmed_at')

    name = fields.Char(string='Handover Ref', required=True, copy=False, default='New')
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        required=True,
        check_company=True,
        ondelete='restrict',
    )
    recipient_name = fields.Char(string='Recipient Full Name', required=True)
    scanned_barcode = fields.Char(string='Scanned Order / Job Barcode')
    manual_scan_override = fields.Boolean(string='Damaged Sticker Override (R-06)', default=False)
    override_reason = fields.Char(string='Override Note')
    line_ids = fields.One2many('alter3d.print.handover.line', 'handover_id', string='Handover Lines')
    state = fields.Selection(
        selection=[('draft', 'Draft'), ('confirmed', 'Handed Over'), ('cancelled', 'Cancelled')],
        default='draft',
        required=True,
        readonly=True,
        tracking=True,
    )
    confirmed_by = fields.Many2one('res.users', string='Staff Member', readonly=True, check_company=True)
    confirmed_at = fields.Datetime(string='Handover Timestamp', readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = seq.next_by_code('alter3d.print.handover') or 'PKP/NEW'
            if vals.get('confirmed_by') or vals.get('confirmed_at'):
                raise AccessError(_('Direct assignment of handover confirmation metadata is forbidden (RC-2).'))
        return super().create(vals_list)

    def unlink(self):
        self._alter3d_assert_unlink_company()
        self.check_access('unlink')
        for rec in self:
            rec_sudo = rec.sudo()
            if (
                rec_sudo.state not in ('draft', 'cancelled')
                or rec_sudo.confirmed_by
                or rec_sudo.confirmed_at
            ):
                raise UserError(_(_UNLINK_REFUSED_MSG))
        return super(Alter3dGuardedWorkflowMixin, self).unlink()

    def action_confirm_handover(self):
        """Confirm partial/full/multi-order pickup enforcing Ready state, payment/hold gates & remaining qty."""
        user = self.env.user
        allowed_pickup_groups = (
            'alter3d_security.group_alter3d_owner',
            'alter3d_security.group_alter3d_manager',
            'alter3d_security.group_alter3d_sales',
            'alter3d_security.group_alter3d_shipping',
        )
        for rec in self:
            if rec.company_id.id not in user.company_ids.ids or rec.company_id.id not in self.env.companies.ids:
                raise AccessError(_('User is not granted access to the handover owning company.'))
            if not any(user.has_group(g) for g in allowed_pickup_groups):
                raise AccessError(_('Your role is not authorized to confirm customer pickups.'))
            if rec.state != 'draft':
                raise ValidationError(_('Only Draft handovers can be confirmed.'))
            if not rec.line_ids:
                raise ValidationError(_('Handover %s must contain at least one line.') % rec.name)

            scan = (rec.scanned_barcode or '').strip()
            allowed_codes = set()
            if rec.name and rec.name != 'New':
                allowed_codes.add(rec.name.strip().lower())
            if 'pickup_token' in rec._fields and rec.pickup_token:
                allowed_codes.add(str(rec.pickup_token).strip().lower())
            for line in rec.line_ids:
                job_sudo = line.job_id.sudo()
                if job_sudo.name and job_sudo.name != 'New':
                    allowed_codes.add(job_sudo.name.strip().lower())
                if job_sudo.sale_order_id and job_sudo.sale_order_id.name:
                    allowed_codes.add(job_sudo.sale_order_id.name.strip().lower())

            if rec.manual_scan_override:
                if not (
                    self.env.uid == SUPERUSER_ID
                    or user.has_group('alter3d_security.group_alter3d_owner')
                ):
                    raise AccessError(_('Only an Operational Owner may authorize a damaged-sticker pickup override (R-06).'))
            else:
                if not scan:
                    raise ValidationError(_(
                        'Scan barcode identity is required at pickup, or use Operational Owner 1-click override (R-06).'
                    ))
                if scan.lower() not in allowed_codes:
                    raise ValidationError(_(
                        'Scanned barcode "%(scan)s" does not match handover %(ho)s, any print job, or linked sales order.'
                    ) % {'scan': scan, 'ho': rec.name})

            # Lock Print Jobs in deterministic ID order to prevent concurrent duplicate pickup
            job_ids = sorted(set(rec.line_ids.mapped('job_id').ids))
            self.env.cr.execute(
                'SELECT id FROM alter3d_print_job WHERE id = ANY(%s) ORDER BY id FOR UPDATE',
                (job_ids,),
            )
            self.env['alter3d.print.job'].invalidate_model(['state', 'handed_over_qty', 'remaining_handover_qty'])

            checked_orders = set()
            aggregated_by_job = {}
            for line in rec.line_ids:
                job = line.job_id.sudo()
                if job.company_id.id != rec.company_id.id:
                    raise ValidationError(_('Cross-company handover is strictly forbidden.'))
                if job.partner_id and job.partner_id.id != rec.partner_id.id:
                    raise ValidationError(_('All jobs in a handover must belong to the same Customer.'))
                if job.state != 'ready':
                    raise ValidationError(_('Print Job %s must be in Ready state before pickup.') % job.name)
                if line.qty_handed_over <= 0.0:
                    raise ValidationError(_('Handover quantity must be strictly positive on %s.') % job.name)
                aggregated_by_job[job.id] = round(aggregated_by_job.get(job.id, 0.0) + float(line.qty_handed_over), 4)

                so = job.sale_order_id
                if so and so.id not in checked_orders:
                    checked_orders.add(so.id)
                    if so._alter3d_pe_has_unpaid_printed_hold():
                        raise ValidationError(_(
                            'Pickup refused: Order %s has unpaid balance under hold without Owner release.'
                        ) % so.name)
                    if hasattr(so, '_alter3d_assert_pickup_allowed'):
                        # If Owner explicitly released hold via alter3d.print.unpaid.disposition, honor it; else check SO gate
                        latest_disp = self.env['alter3d.print.unpaid.disposition'].sudo().search(
                            [('sale_order_id', '=', so.id)], order='id desc', limit=1
                        )
                        if not (latest_disp and latest_disp.decision == 'release_handover'):
                            so._alter3d_assert_pickup_allowed()

            for jid, total_for_job in aggregated_by_job.items():
                job = self.env['alter3d.print.job'].sudo().browse(jid)
                remaining = max(0.0, round(float(job.requested_qty) - float(job.handed_over_qty), 4))
                if total_for_job > remaining + 1e-6:
                    raise ValidationError(_(
                        'Over-delivery / duplicate pickup refused on %(job)s: requested %(qty)s exceeds remaining %(rem)s.'
                    ) % {'job': job.name, 'qty': total_for_job, 'rem': remaining})

            running_handed = {}
            for line in rec.line_ids:
                job = line.job_id
                base_handed = running_handed.get(job.id, float(job.sudo().handed_over_qty))
                new_handed = round(base_handed + float(line.qty_handed_over), 4)
                running_handed[job.id] = new_handed
                new_rem = max(0.0, round(float(job.sudo().requested_qty) - new_handed, 4))
                super(Alter3dPrintHandoverLine, line.sudo()).write({'remaining_qty_after': new_rem})

            for jid, final_handed in running_handed.items():
                job = self.env['alter3d.print.job'].browse(jid)
                final_rem = max(0.0, round(float(job.sudo().requested_qty) - final_handed, 4))
                job_vals = {'handed_over_qty': final_handed}
                if final_rem <= 1e-6:
                    job_vals['state'] = 'delivered'
                job._write_guarded(job_vals, _token=_WORKFLOW_TOKEN)

            now_dt = fields.Datetime.now()
            rec._write_guarded(
                {
                    'state': 'confirmed',
                    'confirmed_by': user.id,
                    'confirmed_at': now_dt,
                },
                _token=_WORKFLOW_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='PRINT_HANDOVER_CONFIRMED',
                summary=f'Handover {rec.name} confirmed',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'handover_ref': rec.name,
                    'job_ids': job_ids,
                    'manual_scan_override': bool(rec.manual_scan_override),
                },
            )
        return True


class Alter3dPrintHandoverLine(models.Model):
    _name = 'alter3d.print.handover.line'
    _description = 'ALTER3D Print Handover Line'
    _inherit = ['alter3d.company.validator.mixin']
    _check_company_auto = True

    handover_id = fields.Many2one('alter3d.print.handover', required=True, index=True, ondelete='cascade')
    company_id = fields.Many2one(
        'res.company',
        related='handover_id.company_id',
        store=True,
        readonly=True,
        index=True,
    )
    job_id = fields.Many2one(
        'alter3d.print.job',
        string='Print Job',
        required=True,
        check_company=True,
        ondelete='restrict',
    )
    lot_id = fields.Many2one('stock.lot', string='Filament / Batch Trace', check_company=True)
    qty_handed_over = fields.Float(string='Handed Over Qty', digits=(12, 2), required=True, default=1.0)
    remaining_qty_after = fields.Float(string='Authoritative Remaining Qty', digits=(12, 2), readonly=True)


class Alter3dPrintJobPieceCheck(models.Model):
    """Per-piece workshop impression & QC checklist item on a 3D Print Job."""

    _name = 'alter3d.print.job.piece.check'
    _description = 'ALTER3D Print Job Piece QC Checklist'
    _inherit = ['alter3d.company.validator.mixin']
    _check_company_auto = True
    _alter3d_company_excluded_fields = frozenset({'checked_by'})
    _order = 'sequence asc, id asc'

    job_id = fields.Many2one(
        'alter3d.print.job',
        string='Print Job',
        required=True,
        index=True,
        ondelete='cascade',
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        related='job_id.company_id',
        store=True,
        readonly=True,
        index=True,
    )
    sequence = fields.Integer(string='Séquence', default=10)
    piece_label = fields.Char(string='Pièce / Repère', required=True)
    is_printed = fields.Boolean(string='Imprimée', default=False)
    is_qc_ok = fields.Boolean(string='Contrôle QC OK', default=False)
    checked_by = fields.Many2one(
        'res.users',
        string='Vérifié par',
        readonly=True,
        check_company=True,
        ondelete='restrict',
    )
    checked_at = fields.Datetime(string='Vérifié le', readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        now_dt = fields.Datetime.now()
        prepared = []
        for vals in vals_list:
            row = dict(vals)
            job = self.env['alter3d.print.job'].sudo().browse(row.get('job_id'))
            if job.exists() and not self.env.su:
                job._assert_workshop_or_commercial_actor(job.company_id, allow_sales=True)
            if not self.env.su and row.get('checked_by') and row['checked_by'] != self.env.user.id:
                raise AccessError(_('Impossible de falsifier le contrôleur pièce.'))
            if row.get('is_printed') or row.get('is_qc_ok'):
                row['checked_by'] = self.env.user.id
                row['checked_at'] = now_dt
            else:
                row.pop('checked_by', None)
                row.pop('checked_at', None)
            prepared.append(row)
        return super().create(prepared)

    def write(self, vals):
        if not self.env.su and vals.get('checked_by') and vals['checked_by'] != self.env.user.id:
            raise AccessError(_('Impossible de falsifier le contrôleur pièce.'))
        for rec in self:
            if not self.env.su:
                rec.job_id._assert_workshop_or_commercial_actor(rec.company_id, allow_sales=True)
        update_vals = dict(vals)
        if 'is_printed' in update_vals or 'is_qc_ok' in update_vals:
            res = super().write(update_vals)
            now_dt = fields.Datetime.now()
            for rec in self:
                rec_sudo = rec.sudo()
                if rec_sudo.is_printed or rec_sudo.is_qc_ok:
                    super(Alter3dPrintJobPieceCheck, rec_sudo).write({
                        'checked_by': self.env.user.id,
                        'checked_at': now_dt,
                    })
                else:
                    super(Alter3dPrintJobPieceCheck, rec_sudo).write({
                        'checked_by': False,
                        'checked_at': False,
                    })
            return res
        return super().write(update_vals)
