from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from odoo.addons.alter3d_print_engine.models.print_cost_profile import COST_GROUPS_CSV
from odoo.addons.alter3d_print_engine.models.print_job import COMMERCIAL_GROUPS_CSV
from .mold_master import IP_OWNERSHIP_SELECTION, MOLD_FAMILY_SELECTION, _MASTER_TOKEN


_MOLD_TOKEN = object()

_MOLD_GUARDED_FIELDS = frozenset({
    'state',
    'approved_by',
    'approved_at',
    'deposit_override_by',
    'deposit_override_at',
    'completed_at',
    'molds_produced_qty',
    'molds_scrapped_qty',
    'actual_primary_grams',
    'waste_scrap_grams',
    'actual_secondary_grams',
    'tooling_id',
})

_CHATTER_FIELDS = frozenset({
    'message_follower_ids',
    'message_ids',
    'activity_ids',
    'message_main_attachment_id',
})

_DRAFT_ONLY_MOLD_FIELDS = frozenset({
    'company_id',
    'currency_id',
    'mold_family',
    'is_commercial',
    'internal_purpose',
    'partner_id',
    'sale_order_id',
    'sale_line_id',
    'selling_price_dzd',
    'deposit_required_pct',
    'deposit_override_reason',
    'master_id',
    'print_job_id',
    'ip_ownership',
    'master_cost_policy',
    'amortize_over_molds',
    'thermo_sheet_polymer',
    'thermo_sheet_thickness_mm',
    'thermo_temp_c',
    'silicone_shore_hardness_a',
    'frp_shell_layers',
    'pc_tooling_alloy',
    'clamshell_halves',
    'is_food_contact',
    'warehouse_id',
    'primary_material_product_id',
    'primary_material_lot_id',
    'planned_primary_grams',
    'secondary_material_product_id',
    'secondary_material_lot_id',
    'planned_secondary_grams',
    'finished_mold_product_id',
    'molds_planned_qty',
    'create_reusable_tooling',
})


class Alter3dMoldJob(models.Model):
    """P9-01..P9-05, R-17, MOLDS-01, LEGAL-01, PRO-03 & PRO-06 Mold Engineering & Casting Job."""

    _name = 'alter3d.mold.job'
    _description = 'ALTER3D Mold Engineering & Casting Job'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'alter3d.cost.privacy.mixin',
        'mail.thread',
        'mail.activity.mixin',
    ]
    _check_company_auto = True
    _order = 'id desc'

    _alter3d_cost_fields = frozenset({
        'master_cost_absorbed_dzd',
        'material_cost_dzd',
        'waste_scrap_cost_dzd',
        'frp_shell_cost_dzd',
        'labor_rate_per_hr',
        'labor_cost_dzd',
        'postproc_cost_dzd',
        'packaging_cost_dzd',
        'other_costs_dzd',
        'total_production_cost_dzd',
        'incremental_unit_cost_dzd',
        'margin_dzd',
        'margin_pct',
    })

    name = fields.Char(string='Mold Job Ref', required=True, copy=False, default='New', tracking=True)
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
        required=True,
        default=lambda self: self.env.company.currency_id or self.env.ref('base.DZD'),
    )
    mold_family = fields.Selection(
        selection=MOLD_FAMILY_SELECTION,
        string='Mold Family',
        required=True,
        default='thermoformed_plastic',
        tracking=True,
    )
    is_commercial = fields.Boolean(
        string='Commercial Customer Job',
        default=True,
        required=True,
        tracking=True,
    )
    internal_purpose = fields.Char(string='Internal / Catalog Purpose')

    # Commercial linkage (hidden from Printer Operators / Warehouse)
    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        check_company=True,
        ondelete='restrict',
        groups=COMMERCIAL_GROUPS_CSV,
    )
    sale_order_id = fields.Many2one(
        'sale.order',
        string='Sales Order',
        check_company=True,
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
    selling_price_dzd = fields.Monetary(
        string='Customer Selling Price (DA)',
        currency_field='currency_id',
        default=0.0,
        groups=COMMERCIAL_GROUPS_CSV,
    )

    # Master Buck & IP Linkage (P9-01 & PRO-06)
    master_id = fields.Many2one(
        'alter3d.mold.master',
        string='Master Positive Buck',
        check_company=True,
        ondelete='restrict',
    )
    print_job_id = fields.Many2one(
        'alter3d.print.job',
        string='Master 3D Print Job',
        check_company=True,
        ondelete='restrict',
    )
    ip_ownership = fields.Selection(
        selection=IP_OWNERSHIP_SELECTION,
        string='IP Ownership',
        required=True,
        default='alter3d_catalog',
        tracking=True,
    )
    image_1920 = fields.Image(string='Photo', max_width=1920, max_height=1920)
    image_128 = fields.Image(string='Thumbnail', related='image_1920', max_width=128, max_height=128, store=True)

    # R-17 Master Cost Policy (Upfront vs Amortized over N molds)
    master_cost_policy = fields.Selection(
        selection=[
            ('upfront', 'Charge Master Upfront (100% on This Job)'),
            ('amortized_n', 'Amortize Master Over N Molds'),
        ],
        string='Master Cost Allocation',
        required=True,
        default='upfront',
        tracking=True,
    )
    amortize_over_molds = fields.Integer(string='Amortize Over N Molds', default=1, required=True)

    # Family-specific engineering specs (MOLDS-01)
    thermo_sheet_polymer = fields.Selection(
        selection=[
            ('petg', 'Clear PETG'),
            ('apet', 'Clear APET'),
            ('hips', 'HIPS'),
            ('abs', 'ABS'),
        ],
        string='Thermoform Sheet Polymer',
        default='petg',
    )
    thermo_sheet_thickness_mm = fields.Float(string='Sheet Thickness (mm)', digits=(5, 2), default=0.8)
    thermo_temp_c = fields.Integer(string='Heater Temp (C)', default=145)
    silicone_shore_hardness_a = fields.Integer(
        string='Silicone Shore A Hardness',
        default=35,
        help='Composite Lave-Main sink liner requires 30-40 Shore A.',
    )
    frp_shell_layers = fields.Integer(string='Fiberglass (FRP) Shell Plies', default=3)
    pc_tooling_alloy = fields.Selection(
        selection=[
            ('7075_t6_aluminum', '7075-T6 Aluminum CNC Mold'),
            ('h13_steel', 'Hardened H13 Steel Mirror Mold'),
            ('thermo_pc_bootstrap', 'Thermoformed / PC Clamshell Bootstrap'),
        ],
        string='PC Clamshell Tooling',
        default='7075_t6_aluminum',
    )
    clamshell_halves = fields.Integer(string='Clamshell Halves', default=2)

    # LEGAL-01 Food-Contact Traceability
    is_food_contact = fields.Boolean(string='Food-Contact (Alimentaire)', default=False, tracking=True)

    # Stock & Polymer Consumption (P9-02 & R-17)
    warehouse_id = fields.Many2one(
        'stock.warehouse',
        string='Warehouse',
        required=True,
        check_company=True,
        ondelete='restrict',
        default=lambda self: self.env['stock.warehouse'].search(
            [('company_id', '=', self.env.company.id)],
            order='is_alter3d_main_warehouse desc, id asc',
            limit=1,
        ),
    )
    primary_material_product_id = fields.Many2one(
        'product.product',
        string='Primary Polymer / Sheet',
        check_company=True,
        ondelete='restrict',
    )
    primary_material_lot_id = fields.Many2one(
        'stock.lot',
        string='Primary Batch / Lot',
        check_company=True,
        ondelete='restrict',
    )
    planned_primary_grams = fields.Float(string='Planned Primary Qty (g/sheets)', digits=(12, 3), default=500.0)
    actual_primary_grams = fields.Float(string='Actual Good Consumed (g)', digits=(12, 3), default=0.0, readonly=True)
    waste_scrap_grams = fields.Float(string='Real-Time Waste Scrap (g)', digits=(12, 3), default=0.0, readonly=True)

    secondary_material_product_id = fields.Many2one(
        'product.product',
        string='Secondary FRP Resin / Shell Material',
        check_company=True,
        ondelete='restrict',
    )
    secondary_material_lot_id = fields.Many2one(
        'stock.lot',
        string='Secondary Batch / Lot',
        check_company=True,
        ondelete='restrict',
    )
    planned_secondary_grams = fields.Float(string='Planned FRP Shell (g)', digits=(12, 3), default=0.0)
    actual_secondary_grams = fields.Float(string='Actual FRP Shell (g)', digits=(12, 3), default=0.0, readonly=True)

    finished_mold_product_id = fields.Many2one(
        'product.product',
        string='Finished Mold Product',
        check_company=True,
        ondelete='restrict',
    )
    molds_planned_qty = fields.Integer(string='Planned Molds Qty', default=1, required=True)
    molds_produced_qty = fields.Integer(string='Good Molds Produced', default=0, readonly=True)
    molds_scrapped_qty = fields.Integer(string='Scrapped Molds', default=0, readonly=True)
    create_reusable_tooling = fields.Boolean(string='Register as Reusable Tooling Unit', default=False)
    tooling_id = fields.Many2one('alter3d.mold.tooling', string='Created Tooling Unit', readonly=True, check_company=True)
    consumption_ids = fields.One2many('alter3d.mold.consumption', 'mold_job_id', string='Consumption & Scrap Log', readonly=True)

    # PRO-03 Mandatory 50% Verified Deposit Check
    deposit_required_pct = fields.Float(string='Required Deposit (%)', digits=(5, 2), default=50.0, required=True)
    verified_deposit_amount_dzd = fields.Monetary(
        string='Verified Deposit Paid (DA)',
        currency_field='currency_id',
        compute='_compute_deposit_status',
        groups=COMMERCIAL_GROUPS_CSV,
    )
    deposit_pct_paid = fields.Float(
        string='Verified Deposit (%)',
        digits=(6, 2),
        compute='_compute_deposit_status',
        groups=COMMERCIAL_GROUPS_CSV,
    )
    deposit_gate_satisfied = fields.Boolean(
        string='PRO-03 50% Deposit Satisfied',
        compute='_compute_deposit_status',
    )
    deposit_override_by = fields.Many2one('res.users', string='Deposit Override Owner', readonly=True, check_company=True)
    deposit_override_at = fields.Datetime(string='Deposit Override At', readonly=True)
    deposit_override_reason = fields.Char(string='Deposit Override Reason')

    # Protected internal labor & costing fields (hidden from Sales & Operator)
    labor_hours = fields.Float(string='Casting / Forming Labor (hrs)', digits=(10, 2), default=1.0)
    labor_rate_per_hr = fields.Float(string='Labor Rate (DA/hr)', digits=(12, 2), default=450.0, groups=COST_GROUPS_CSV)
    postproc_cost_dzd = fields.Monetary(string='Trimming / Post-Proc Cost (DA)', currency_field='currency_id', default=0.0, groups=COST_GROUPS_CSV)
    packaging_cost_dzd = fields.Monetary(string='Packaging Cost (DA)', currency_field='currency_id', default=0.0, groups=COST_GROUPS_CSV)
    other_costs_dzd = fields.Monetary(string='Release Agent / Frame / Other (DA)', currency_field='currency_id', default=0.0, groups=COST_GROUPS_CSV)

    master_cost_absorbed_dzd = fields.Monetary(
        string='Master Cost Absorbed (DA)',
        currency_field='currency_id',
        compute='_compute_mold_costing',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    material_cost_dzd = fields.Monetary(
        string='Good Polymer Cost (DA)',
        currency_field='currency_id',
        compute='_compute_mold_costing',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    waste_scrap_cost_dzd = fields.Monetary(
        string='Waste Scrap Cost (DA)',
        currency_field='currency_id',
        compute='_compute_mold_costing',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    frp_shell_cost_dzd = fields.Monetary(
        string='FRP Shell Cost (DA)',
        currency_field='currency_id',
        compute='_compute_mold_costing',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    labor_cost_dzd = fields.Monetary(
        string='Labor Cost (DA)',
        currency_field='currency_id',
        compute='_compute_mold_costing',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    total_production_cost_dzd = fields.Monetary(
        string='Total Mold Production Cost (DA)',
        currency_field='currency_id',
        compute='_compute_mold_costing',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    incremental_unit_cost_dzd = fields.Monetary(
        string='Unit Cost per Good Mold (DA)',
        currency_field='currency_id',
        compute='_compute_mold_costing',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    margin_dzd = fields.Monetary(
        string='Mold Gross Margin (DA)',
        currency_field='currency_id',
        compute='_compute_mold_costing',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    margin_pct = fields.Float(
        string='Mold Margin (%)',
        digits=(6, 2),
        compute='_compute_mold_costing',
        store=True,
        groups=COST_GROUPS_CSV,
    )

    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('master_ready', 'Master & Deposit Ready'),
            ('in_production', 'Pouring / Forming'),
            ('curing', 'Curing / Cooling'),
            ('qc_pending', 'Demolded & QC'),
            ('completed', 'Completed'),
            ('cancelled', 'Cancelled'),
        ],
        string='State',
        required=True,
        default='draft',
        readonly=True,
        index=True,
        tracking=True,
    )
    approved_by = fields.Many2one('res.users', string='Approved By', readonly=True, check_company=True)
    approved_at = fields.Datetime(string='Approved At', readonly=True)
    completed_at = fields.Datetime(string='Completed At', readonly=True)
    notes = fields.Text(string='Workshop Notes')

    _qty_checks = models.Constraint(
        'CHECK (molds_planned_qty > 0 AND amortize_over_molds > 0 AND actual_primary_grams >= 0 AND waste_scrap_grams >= 0)',
        'Mold planned quantity and amortization count must be positive and consumed grams non-negative.',
    )

    @api.onchange('master_id')
    def _onchange_master_id(self):
        if self.master_id:
            if not self.print_job_id and self.master_id.print_job_id:
                self.print_job_id = self.master_id.print_job_id
            self.mold_family = self.master_id.mold_family
            self.ip_ownership = self.master_id.ip_ownership
            if self.master_id.is_food_contact:
                self.is_food_contact = True
            if self.master_id.ip_ownership == 'client_exclusive' and self.master_id.exclusive_partner_id:
                self.partner_id = self.master_id.exclusive_partner_id

    @api.depends(
        'is_commercial',
        'sale_order_id',
        'sale_order_id.amount_total',
        'sale_order_id.alter3d_payment_ids.state',
        'sale_order_id.alter3d_payment_ids.amount',
        'selling_price_dzd',
        'deposit_required_pct',
        'deposit_override_by',
    )
    def _compute_deposit_status(self):
        for rec in self:
            rec_sudo = rec.sudo()
            if not rec_sudo.is_commercial:
                rec_sudo.verified_deposit_amount_dzd = 0.0
                rec_sudo.deposit_pct_paid = 100.0
                rec_sudo.deposit_gate_satisfied = True
                continue
            so = rec_sudo.sale_order_id
            paid = 0.0
            base_total = float(rec_sudo.selling_price_dzd or 0.0)
            if so:
                base_total = float(so.amount_total or base_total or 0.0)
                paid = sum(
                    float(p.amount or 0.0)
                    for p in so.alter3d_payment_ids.filtered(lambda p: p.state == 'verified')
                )
            pct = round((paid / base_total) * 100.0, 2) if base_total > 0.0 else 0.0
            req_pct = float(rec_sudo.deposit_required_pct or 50.0)
            rec_sudo.verified_deposit_amount_dzd = round(paid, 2)
            rec_sudo.deposit_pct_paid = pct
            rec_sudo.deposit_gate_satisfied = bool(
                rec_sudo.deposit_override_by
                or (so and base_total > 0.0 and (pct + 0.01 >= req_pct))
            )

    @api.depends(
        'master_id.master_creation_cost_dzd',
        'print_job_id.expected_internal_cost_dzd',
        'print_job_id.actual_total_cost_dzd',
        'master_cost_policy',
        'amortize_over_molds',
        'molds_planned_qty',
        'molds_produced_qty',
        'primary_material_product_id.standard_price',
        'primary_material_product_id.alter3d_effective_landed_cost',
        'planned_primary_grams',
        'actual_primary_grams',
        'waste_scrap_grams',
        'secondary_material_product_id.standard_price',
        'secondary_material_product_id.alter3d_effective_landed_cost',
        'planned_secondary_grams',
        'actual_secondary_grams',
        'consumption_ids.cost_snapshot_dzd',
        'consumption_ids.material_role',
        'labor_hours',
        'labor_rate_per_hr',
        'postproc_cost_dzd',
        'packaging_cost_dzd',
        'other_costs_dzd',
        'selling_price_dzd',
        'sale_order_id.amount_untaxed',
    )
    def _compute_mold_costing(self):
        for rec in self:
            rec_sudo = rec.sudo()
            master_total = 0.0
            if rec_sudo.master_id:
                master_total = float(rec_sudo.master_id.master_creation_cost_dzd or 0.0)
            elif rec_sudo.print_job_id:
                pj = rec_sudo.print_job_id
                master_total = float(pj.actual_total_cost_dzd or pj.expected_internal_cost_dzd or 0.0)

            qty_for_run = max(1, int(rec_sudo.molds_produced_qty or rec_sudo.molds_planned_qty or 1))
            if rec_sudo.master_cost_policy == 'amortized_n':
                denom = max(1, int(rec_sudo.amortize_over_molds or 1))
                master_absorbed = round((master_total / denom) * qty_for_run, 2)
            else:
                master_absorbed = round(master_total, 2)

            cons = rec_sudo.consumption_ids
            good_cons = cons.filtered(lambda c: c.material_role == 'primary_polymer')
            waste_cons = cons.filtered(lambda c: c.material_role == 'waste_scrap')
            frp_cons = cons.filtered(lambda c: c.material_role == 'secondary_frp')

            if good_cons:
                mat_cost = round(sum(c.cost_snapshot_dzd for c in good_cons), 2)
            else:
                mat_rate = rec_sudo._product_gram_cost(rec_sudo.primary_material_product_id)
                qty_g = float(rec_sudo.actual_primary_grams or rec_sudo.planned_primary_grams or 0.0)
                mat_cost = round(qty_g * mat_rate, 2)

            waste_cost = round(sum(c.cost_snapshot_dzd for c in waste_cons), 2)

            if frp_cons:
                frp_cost = round(sum(c.cost_snapshot_dzd for c in frp_cons), 2)
            else:
                frp_rate = rec_sudo._product_gram_cost(rec_sudo.secondary_material_product_id)
                frp_g = float(rec_sudo.actual_secondary_grams or rec_sudo.planned_secondary_grams or 0.0)
                frp_cost = round(frp_g * frp_rate, 2)

            lab_cost = round(max(0.0, float(rec_sudo.labor_hours or 0.0)) * max(0.0, float(rec_sudo.labor_rate_per_hr or 0.0)), 2)
            total_cost = round(
                master_absorbed
                + mat_cost
                + waste_cost
                + frp_cost
                + lab_cost
                + max(0.0, float(rec_sudo.postproc_cost_dzd or 0.0))
                + max(0.0, float(rec_sudo.packaging_cost_dzd or 0.0))
                + max(0.0, float(rec_sudo.other_costs_dzd or 0.0)),
                2,
            )
            unit_cost = round(total_cost / qty_for_run, 2)
            rev = float(rec_sudo.selling_price_dzd or (rec_sudo.sale_order_id.amount_untaxed if rec_sudo.sale_order_id else 0.0) or 0.0)
            margin = round(rev - total_cost, 2)
            margin_pct = round((margin / rev) * 100.0, 2) if rev > 0.0 else 0.0

            rec_sudo.master_cost_absorbed_dzd = master_absorbed
            rec_sudo.material_cost_dzd = mat_cost
            rec_sudo.waste_scrap_cost_dzd = waste_cost
            rec_sudo.frp_shell_cost_dzd = frp_cost
            rec_sudo.labor_cost_dzd = lab_cost
            rec_sudo.total_production_cost_dzd = total_cost
            rec_sudo.incremental_unit_cost_dzd = unit_cost
            rec_sudo.margin_dzd = margin
            rec_sudo.margin_pct = margin_pct

    @api.model
    @api.private
    def _product_gram_cost(self, product):
        if not product:
            return 0.0
        p = product.sudo()
        unit_cost = float(getattr(p, 'alter3d_effective_landed_cost', 0.0) or p.standard_price or 0.0)
        uom_gram = self.env.ref('uom.product_uom_gram', raise_if_not_found=False)
        uom_kg = self.env.ref('uom.product_uom_kgm', raise_if_not_found=False)
        if uom_gram and p.uom_id == uom_gram:
            return unit_cost
        if uom_kg and p.uom_id == uom_kg:
            return unit_cost / 1000.0
        net_g = float(p.product_tmpl_id.alter3d_spool_net_grams or 0.0)
        if net_g > 0.0:
            return unit_cost / net_g
        return unit_cost

    @api.private
    def _grams_to_product_uom_qty(self, product, grams):
        p = product.sudo()
        uom_gram = self.env.ref('uom.product_uom_gram', raise_if_not_found=False)
        uom_kg = self.env.ref('uom.product_uom_kgm', raise_if_not_found=False)
        if uom_gram and p.uom_id == uom_gram:
            return round(float(grams), 4)
        if uom_kg and p.uom_id == uom_kg:
            return round(float(grams) / 1000.0, 6)
        net_g = float(p.product_tmpl_id.alter3d_spool_net_grams or 0.0)
        if net_g > 0.0:
            return round(float(grams) / net_g, 6)
        return round(float(grams), 4)

    @api.private
    def _get_or_create_production_sink(self):
        self.ensure_one()
        wh = self.sudo().warehouse_id
        wh.alter3d_ensure_zones()
        Location = self.env['stock.location'].sudo()
        loc = Location.search([
            ('company_id', '=', self.company_id.id),
            ('location_id', '=', wh.view_location_id.id),
            ('usage', '=', 'production'),
        ], limit=1)
        if not loc:
            loc = Location.create({
                'name': 'Mold & Workshop Production',
                'usage': 'production',
                'company_id': self.company_id.id,
                'location_id': wh.view_location_id.id,
            })
        return loc

    @api.constrains(
        'mold_family',
        'is_food_contact',
        'primary_material_product_id',
        'primary_material_lot_id',
        'master_id',
        'partner_id',
        'is_commercial',
        'silicone_shore_hardness_a',
        'clamshell_halves',
        'amortize_over_molds',
    )
    def _check_legal_and_engineering_constraints(self):
        for rec in self.sudo():
            rec._validate_legal_food_contact()
            rec._validate_master_ip_and_specs()
            if rec.mold_family == 'composite_mother_mold':
                shore = int(rec.silicone_shore_hardness_a or 0)
                if shore < 30 or shore > 40:
                    raise ValidationError(_(
                        'MOLDS-01: Composite Sink (Lave-Main) silicone liner must be 30-40 Shore A (got %s Shore A).'
                    ) % shore)
            if rec.mold_family == 'rigid_clamshell_pc' and int(rec.clamshell_halves or 0) < 2:
                raise ValidationError(_('MOLDS-01: Rigid Polycarbonate pillar candle clamshell requires at least 2 halves.'))
            if int(rec.amortize_over_molds or 0) < 1:
                raise ValidationError(_('Amortization mold count N must be at least 1.'))

    @api.private
    def _validate_legal_food_contact(self, require_material=False):
        """LEGAL-01: Hard refusal blocking Food-Contact molds from tin_silicone or uncertified raw materials."""
        self.ensure_one()
        rec = self.sudo()
        if not rec.is_food_contact:
            return
        if rec.mold_family == 'tin_silicone':
            raise ValidationError(_(
                'LEGAL-01 HARD REFUSAL: Food-Contact (Alimentaire) molds CANNOT use Tin-Cure Silicone '
                '(organotin toxicity). Use Platinum-Cure RTV-2 Silicone or certified PETG/APET.'
            ))
        if rec.mold_family == 'composite_mother_mold':
            raise ValidationError(_(
                'LEGAL-01 HARD REFUSAL: Fiberglass/FRP composite mother molds are not permitted for Food-Contact jobs.'
            ))
        prod = rec.primary_material_product_id
        lot = rec.primary_material_lot_id
        if require_material and not prod:
            raise ValidationError(_('LEGAL-01: Select a certified Food-Contact primary material before fabrication.'))
        if prod:
            if not prod.is_food_contact:
                raise ValidationError(_(
                    'LEGAL-01 HARD REFUSAL: Material "%s" is not marked Food-Contact (Alimentaire).'
                ) % prod.display_name)
            cert_ok = bool(
                (lot and lot.is_food_contact and lot.food_grade_cert_ref and lot.food_grade_cert_ref.strip())
                or (prod.food_grade_cert_ref and prod.food_grade_cert_ref.strip())
            )
            if not cert_ok:
                raise ValidationError(_(
                    "LEGAL-01 HARD REFUSAL: Food-Contact material/sheet '%s' lacks a valid Certificat d'Alimentarite / CACQE reference."
                ) % prod.display_name)
        if lot and not lot.is_food_contact:
            raise ValidationError(_('LEGAL-01 HARD REFUSAL: Selected lot %s is not Food-Contact certified.') % lot.name)
        if rec.master_id and not rec.master_id.is_food_contact:
            raise ValidationError(_(
                'LEGAL-01: Food-Contact mold job requires a Food-Contact approved Master Buck (%s).'
            ) % rec.master_id.name)

    @api.private
    def _validate_master_ip_and_specs(self):
        """PRO-06 & MOLDS-01: Enforce master IP exclusivity and draft-angle/vent rules."""
        self.ensure_one()
        rec = self.sudo()
        master = rec.master_id
        if not master:
            return
        if master.draft_angle_deg < 2.0:
            raise ValidationError(_('MOLDS-01: Linked Master Buck draft angle must be >= 2.0 deg.'))
        if rec.mold_family == 'thermoformed_plastic' and master.vent_holes_count < 1:
            raise ValidationError(_('MOLDS-01: Thermoforming requires Master Buck vacuum vent holes (>= 1).'))
        if master.ip_ownership == 'client_exclusive':
            if not rec.is_commercial or not rec.partner_id or rec.partner_id != master.exclusive_partner_id:
                raise ValidationError(_(
                    'PRO-06 IP REFUSAL: Master Buck "%s" is Client-Exclusive IP locked to another customer.'
                ) % master.name)

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if not self.env.su:
                if vals.get('state', 'draft') != 'draft':
                    raise AccessError(_('RC-2: Mold jobs must be created in Draft state.'))
                if _MOLD_GUARDED_FIELDS & set(vals):
                    raise AccessError(_('RC-2: Direct assignment of mold job workflow/consumption metadata is forbidden.'))
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = seq.next_by_code('alter3d.mold.job') or 'MOLD/NEW'
            if vals.get('master_id') and not vals.get('print_job_id'):
                master = self.env['alter3d.mold.master'].sudo().browse(vals['master_id'])
                if master.print_job_id:
                    vals['print_job_id'] = master.print_job_id.id
        return super().create(vals_list)

    @api.private
    def _write_mold_guarded(self, vals, _token=None):
        if _token is not _MOLD_TOKEN:
            raise AccessError(_('RC-2: Unauthorized mold job workflow transition refused.'))
        return super(Alter3dMoldJob, self.sudo()).write(vals)

    def write(self, vals):
        if _MOLD_GUARDED_FIELDS & set(vals):
            raise AccessError(_(
                'RC-2: Direct modification of mold job state, approvals, or quantities is forbidden; use workflow buttons.'
            ))
        business_keys = set(vals.keys()) - _CHATTER_FIELDS
        if business_keys and not self.env.su:
            if 'company_id' in business_keys:
                raise AccessError(_('Mold job company cannot be changed once created.'))
            for rec in self:
                cur_state = rec.sudo().state
                if cur_state in ('completed', 'cancelled'):
                    raise AccessError(_('Completed or cancelled mold jobs are immutable.'))
                if cur_state != 'draft':
                    rec._assert_mold_staff()
                    locked_hit = sorted(business_keys & _DRAFT_ONLY_MOLD_FIELDS)
                    if locked_hit:
                        raise AccessError(_(
                            'PRO-03 / LEGAL-01: Mold recipe, material, master, food-contact, and commercial/pricing fields '
                            'are locked after Draft (%s): %s.'
                        ) % (cur_state, ', '.join(locked_hit)))
        elif business_keys and any(rec.state in ('completed', 'cancelled') for rec in self.sudo()):
            raise AccessError(_('Completed or cancelled mold jobs are immutable.'))
        return super().write(vals)

    def unlink(self):
        self.check_access('unlink')
        for rec in self:
            rec_sudo = rec.sudo()
            if (
                rec_sudo.state not in ('draft', 'cancelled')
                or rec_sudo.consumption_ids
                or float(rec_sudo.actual_primary_grams or 0.0) > 0.0
                or float(rec_sudo.actual_secondary_grams or 0.0) > 0.0
                or float(rec_sudo.waste_scrap_grams or 0.0) > 0.0
                or int(rec_sudo.molds_produced_qty or 0) > 0
                or rec_sudo.tooling_id
            ):
                raise UserError(_(
                    'Suppression refusée : ce dossier a déjà engagé du stock, un paiement ou une écriture. '
                    'Utilisez Annuler ou Archiver.'
                ))
        return super().unlink()

    @api.private
    def _assert_mold_staff(self):
        self.ensure_one()
        user = self.env.user
        if not user or not user.active:
            raise AccessError(_('Active user required.'))
        if self.company_id.id not in user.company_ids.ids or self.company_id.id not in self.env.companies.ids:
            raise AccessError(_('Cross-company mold job access is forbidden.'))
        ok = (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
            or user.has_group('alter3d_security.group_alter3d_production')
            or user.has_group('alter3d_security.group_alter3d_printer_operator')
        )
        if not ok:
            raise AccessError(_('Your role is not authorized to operate mold production jobs.'))

    @api.private
    def _assert_deposit_gate(self):
        """PRO-03: Block commercial custom mold fabrication until >= 50% verified deposit is recorded."""
        self.ensure_one()
        rec = self.sudo()
        if not rec.is_commercial:
            return True
        if not rec.sale_order_id:
            raise ValidationError(_('PRO-03: Commercial mold jobs require a linked Sales Order.'))
        if rec.deposit_gate_satisfied:
            return True
        raise ValidationError(_(
            'PRO-03 HARD GATE: Commercial mold job %(job)s requires >= %(req).0f%% verified deposit on %(so)s '
            '(currently verified: %(pct).1f%%) or an Operational Owner deposit waiver.'
        ) % {
            'job': rec.name,
            'req': rec.deposit_required_pct,
            'so': rec.sale_order_id.name,
            'pct': rec.deposit_pct_paid,
        })

    def action_owner_override_deposit(self, reason='Owner authorized custom mold start without 50% deposit'):
        """PRO-03: Operational Owner explicit logged waiver of the 50% deposit gate."""
        settings = self.env['alter3d.security.settings']
        for rec in self:
            settings._assert_operational_owner(rec.company_id)
            clean_reason = (reason or '').strip()
            if not clean_reason:
                raise ValidationError(_('A written reason is required for Owner deposit override.'))
            rec._write_mold_guarded(
                {
                    'deposit_override_by': self.env.uid,
                    'deposit_override_at': fields.Datetime.now(),
                    'deposit_override_reason': clean_reason,
                },
                _token=_MOLD_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='MOLD_DEPOSIT_GATE_OVERRIDDEN',
                summary=f'Owner waived 50% deposit gate on {rec.name}',
                res_model=rec._name,
                res_id=rec.id,
                details={'mold_job': rec.name, 'reason': clean_reason},
            )
        return True

    def action_lock_master_and_deposit(self):
        """Draft -> Master Ready: validates PRO-03 deposit, LEGAL-01 food-contact, PRO-06 IP & Master engineering."""
        for rec in self:
            rec._assert_mold_staff()
            if rec.state != 'draft':
                raise ValidationError(_('Only Draft mold jobs can be locked to Master Ready.'))
            rec._validate_legal_food_contact(require_material=True)
            rec._validate_master_ip_and_specs()
            if rec.mold_family == 'composite_mother_mold' and not rec.sudo().secondary_material_product_id:
                raise ValidationError(_('MOLDS-01: Composite Sink (Lave-Main) requires Fiberglass (FRP) shell material.'))
            if rec.master_id and rec.master_id.state == 'draft':
                rec.master_id.action_mark_ready()
            rec._assert_deposit_gate()
            rec._write_mold_guarded(
                {
                    'state': 'master_ready',
                    'approved_by': self.env.uid,
                    'approved_at': fields.Datetime.now(),
                },
                _token=_MOLD_TOKEN,
            )
        return True

    @api.private
    def _post_material_consumption(self, product, lot, grams, material_role, is_waste=False, reason=False):
        """Consume stock atomically from Warehouse Stock zone and append immutable ledger entry."""
        self.ensure_one()
        qty_g = round(float(grams or 0.0), 3)
        if qty_g <= 0.0:
            raise ValidationError(_('Material consumption quantity must be strictly positive.'))
        if not product:
            raise ValidationError(_('Material product is required for stock deduction.'))

        wh = self.sudo().warehouse_id
        wh.alter3d_ensure_zones()
        src_loc = wh.lot_stock_id
        if is_waste:
            dest_loc = wh.alter3d_scrap_loc_id or self.env['stock.location'].sudo().search([
                ('company_id', '=', self.company_id.id),
                ('usage', '=', 'inventory'),
            ], limit=1) or self._get_or_create_production_sink()
        else:
            dest_loc = self._get_or_create_production_sink()

        uom_qty = self._grams_to_product_uom_qty(product, qty_g)
        picking = self.env['alter3d.stock.request']._post_authorized_production_move(
            company=self.company_id,
            product=product.sudo(),
            qty=uom_qty,
            location_src=src_loc,
            location_dest=dest_loc,
            lot=lot.sudo() if lot else False,
            job_ref=f'{self.name}-{"SCRAP" if is_waste else "PROD"}',
        )
        rate = self._product_gram_cost(product)
        cost_snap = round(qty_g * rate, 2)
        cons = self.env['alter3d.mold.consumption'].sudo().create({
            'company_id': self.company_id.id,
            'mold_job_id': self.id,
            'material_role': material_role,
            'product_id': product.id,
            'lot_id': lot.id if lot else False,
            'quantity_grams': qty_g,
            'is_waste': bool(is_waste),
            'reason': reason or '',
            'unit_cost_per_g_snapshot': rate,
            'cost_snapshot_dzd': cost_snap,
            'stock_picking_id': picking.id,
            'recorded_by': self.env.uid,
        })
        return cons

    def action_pour_or_form(self, primary_grams=None, secondary_grams=None):
        """Master Ready -> In Production: re-verify deposit & food-contact, deduct primary & FRP materials."""
        for rec in self:
            rec._assert_mold_staff()
            if rec.state != 'master_ready':
                raise ValidationError(_('Mold job %s must be in Master & Deposit Ready state before pouring/forming.') % rec.name)
            rec._validate_legal_food_contact(require_material=True)
            rec._assert_deposit_gate()

            p_grams = float(rec.planned_primary_grams if primary_grams is None else primary_grams)
            rec._post_material_consumption(
                rec.primary_material_product_id,
                rec.primary_material_lot_id,
                p_grams,
                material_role='primary_polymer',
                is_waste=False,
                reason=f'{rec.mold_family} batch pour/form',
            )
            updates = {
                'state': 'in_production',
                'actual_primary_grams': round(float(rec.sudo().actual_primary_grams or 0.0) + p_grams, 3),
            }

            if rec.mold_family == 'composite_mother_mold' or (secondary_grams is not None and float(secondary_grams) > 0.0):
                s_grams = float(rec.planned_secondary_grams if secondary_grams is None else secondary_grams)
                if s_grams > 0.0:
                    rec._post_material_consumption(
                        rec.secondary_material_product_id,
                        rec.secondary_material_lot_id,
                        s_grams,
                        material_role='secondary_frp',
                        is_waste=False,
                        reason='Lave-Main Fiberglass FRP outer shell',
                    )
                    updates['actual_secondary_grams'] = round(float(rec.sudo().actual_secondary_grams or 0.0) + s_grams, 3)

            rec._write_mold_guarded(updates, _token=_MOLD_TOKEN)
        return True

    def action_record_waste_scrap(self, grams, reason='Spilled silicone / failed pour', lot=False):
        """R-17: Real-time spilled silicone/resin waste scrap deduction so stock stays true."""
        for rec in self:
            rec._assert_mold_staff()
            if rec.state in ('draft', 'cancelled'):
                raise ValidationError(_('Record waste scrap only on active or completed mold production runs.'))
            clean_reason = (reason or '').strip()
            if not clean_reason:
                raise ValidationError(_('Provide a waste/scrap reason.'))
            target_lot = lot or rec.primary_material_lot_id
            rec._post_material_consumption(
                rec.primary_material_product_id,
                target_lot,
                grams,
                material_role='waste_scrap',
                is_waste=True,
                reason=clean_reason,
            )
            new_waste = round(float(rec.sudo().waste_scrap_grams or 0.0) + float(grams), 3)
            rec._write_mold_guarded({'waste_scrap_grams': new_waste}, _token=_MOLD_TOKEN)
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='MOLD_WASTE_SCRAP_RECORDED',
                summary=f'Real-time mold scrap {float(grams):.2f}g deducted on {rec.name}',
                res_model=rec._name,
                res_id=rec.id,
                details={'mold_job': rec.name, 'waste_grams': float(grams), 'reason': clean_reason},
            )
        return True

    def action_mark_curing(self):
        for rec in self:
            rec._assert_mold_staff()
            if rec.state != 'in_production':
                raise ValidationError(_('Only Pouring/Forming jobs can enter Curing.'))
            rec._write_mold_guarded({'state': 'curing'}, _token=_MOLD_TOKEN)
        return True

    def action_demold_qc(self):
        for rec in self:
            rec._assert_mold_staff()
            if rec.state not in ('in_production', 'curing'):
                raise ValidationError(_('Only active or curing mold jobs can move to Demolded & QC.'))
            rec._write_mold_guarded({'state': 'qc_pending'}, _token=_MOLD_TOKEN)
        return True

    def action_complete_mold_job(self, produced_qty=None, scrapped_qty=0):
        """Demolded & QC -> Completed: post finished mold stock receipt, update master pulls & register tooling."""
        Tooling = self.env['alter3d.mold.tooling']
        for rec in self:
            rec._assert_mold_staff()
            if rec.state != 'qc_pending':
                raise ValidationError(_('Mold job %s must be in Demolded & QC before completion.') % rec.name)
            good_qty = int(rec.molds_planned_qty if produced_qty is None else produced_qty)
            bad_qty = int(scrapped_qty or 0)
            if good_qty <= 0 or bad_qty < 0:
                raise ValidationError(_('Good produced mold count must be positive and scrapped count non-negative.'))

            wh = rec.sudo().warehouse_id
            wh.alter3d_ensure_zones()
            if rec.finished_mold_product_id:
                sink_loc = rec._get_or_create_production_sink()
                picking = self.env['alter3d.stock.request']._post_authorized_production_move(
                    company=rec.company_id,
                    product=rec.finished_mold_product_id.sudo(),
                    qty=float(good_qty),
                    location_src=sink_loc,
                    location_dest=wh.lot_stock_id,
                    job_ref=f'{rec.name}-FG',
                )
                unit_cost = float(rec.sudo().incremental_unit_cost_dzd or 0.0)
                self.env['alter3d.mold.consumption'].sudo().create({
                    'company_id': rec.company_id.id,
                    'mold_job_id': rec.id,
                    'material_role': 'finished_receipt',
                    'product_id': rec.finished_mold_product_id.id,
                    'quantity_grams': float(good_qty),
                    'is_waste': False,
                    'reason': f'Completed {good_qty} finished mold(s)',
                    'unit_cost_per_g_snapshot': unit_cost,
                    'cost_snapshot_dzd': round(unit_cost * good_qty, 2),
                    'stock_picking_id': picking.id,
                    'recorded_by': self.env.uid,
                })

            if rec.master_id:
                new_pulls = int(rec.master_id.sudo().actual_pulls_count or 0) + good_qty
                rec.master_id._write_master_guarded({'actual_pulls_count': new_pulls}, _token=_MASTER_TOKEN)

            created_tooling = rec.tooling_id
            if rec.create_reusable_tooling and not created_tooling:
                created_tooling = Tooling.create({
                    'name': f'{rec.name} Tooling',
                    'company_id': rec.company_id.id,
                    'mold_family': rec.mold_family,
                    'master_id': rec.master_id.id or False,
                    'source_mold_job_id': rec.id,
                    'product_id': rec.finished_mold_product_id.id or False,
                    'is_food_contact': rec.is_food_contact,
                    'food_grade_cert_ref': rec.master_id.food_grade_cert_ref or '' if rec.master_id else '',
                    'shore_hardness_a': rec.silicone_shore_hardness_a,
                    'ip_ownership': rec.ip_ownership,
                    'exclusive_partner_id': rec.partner_id.id if rec.ip_ownership == 'client_exclusive' else False,
                })

            rec._write_mold_guarded(
                {
                    'state': 'completed',
                    'molds_produced_qty': good_qty,
                    'molds_scrapped_qty': bad_qty,
                    'completed_at': fields.Datetime.now(),
                    'tooling_id': created_tooling.id if created_tooling else False,
                },
                _token=_MOLD_TOKEN,
            )
        return True

    def action_cancel(self):
        for rec in self:
            rec._assert_mold_staff()
            if rec.state == 'completed':
                raise ValidationError(_('Completed mold jobs cannot be cancelled.'))
            rec._write_mold_guarded({'state': 'cancelled'}, _token=_MOLD_TOKEN)
        return True
