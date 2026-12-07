from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


COST_GROUPS_CSV = 'alter3d_security.group_alter3d_owner,alter3d_security.group_alter3d_finance,alter3d_security.group_alter3d_manager'


class Alter3dPrintCostProfile(models.Model):
    """P5-04 company-scoped 3D printing costing & quoting parameter profile."""

    _name = 'alter3d.print.cost.profile'
    _description = 'ALTER3D 3D Print Costing Profile'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'alter3d.cost.privacy.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'is_default desc, name asc, id asc'

    _alter3d_cost_fields = frozenset({
        'default_filament_cost_per_g',
        'machine_depreciation_per_hr',
        'machine_power_kw',
        'kwh_rate_dzd',
        'labor_rate_per_hr',
        'postproc_rate_per_hr',
        'nozzle_plate_wear_per_hr',
        'failure_risk_pct',
        'internal_setup_cost_dzd',
        'target_margin_pct',
    })

    name = fields.Char(string='Profile Name', required=True, tracking=True)
    active = fields.Boolean(default=True)
    is_default = fields.Boolean(string='Company Default Profile', default=False, tracking=True)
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

    # Commercial visible fee default
    default_commercial_setup_fee_dzd = fields.Monetary(
        string='Default Commercial Setup Fee (DA)',
        currency_field='currency_id',
        default=200.0,
    )

    # Protected internal cost & margin parameters (hidden from Sales & Printer Operators)
    default_filament_cost_per_g = fields.Float(
        string='Default Filament Cost (DA/g)',
        digits=(12, 6),
        default=3.5,
        groups=COST_GROUPS_CSV,
    )
    machine_depreciation_per_hr = fields.Float(
        string='Machine Depreciation (DA/hr)',
        digits=(12, 2),
        default=150.0,
        groups=COST_GROUPS_CSV,
    )
    machine_power_kw = fields.Float(
        string='Average Machine Power (kW)',
        digits=(8, 3),
        default=0.15,
        groups=COST_GROUPS_CSV,
    )
    kwh_rate_dzd = fields.Float(
        string='Electricity Rate (DA/kWh)',
        digits=(12, 4),
        default=0.0,
        groups=COST_GROUPS_CSV,
        help='Defaults to 0.0 per Master §16.4 (excluded initially, configurable when enabled).',
    )
    labor_rate_per_hr = fields.Float(
        string='Operator / Setup Labor Rate (DA/hr)',
        digits=(12, 2),
        default=400.0,
        groups=COST_GROUPS_CSV,
    )
    postproc_rate_per_hr = fields.Float(
        string='Post-Processing Rate (DA/hr)',
        digits=(12, 2),
        default=350.0,
        groups=COST_GROUPS_CSV,
    )
    nozzle_plate_wear_per_hr = fields.Float(
        string='Nozzle & Build-Plate Wear (DA/hr)',
        digits=(12, 2),
        default=25.0,
        groups=COST_GROUPS_CSV,
    )
    failure_risk_pct = fields.Float(
        string='Failure Risk Buffer (%)',
        digits=(6, 2),
        default=8.0,
        groups=COST_GROUPS_CSV,
    )
    internal_setup_cost_dzd = fields.Monetary(
        string='Internal Setup Cost (DA)',
        currency_field='currency_id',
        default=100.0,
        groups=COST_GROUPS_CSV,
    )
    target_margin_pct = fields.Float(
        string='Target Markup (%)',
        digits=(6, 2),
        default=45.0,
        groups=COST_GROUPS_CSV,
    )

    @api.constrains(
        'default_filament_cost_per_g',
        'machine_depreciation_per_hr',
        'machine_power_kw',
        'kwh_rate_dzd',
        'labor_rate_per_hr',
        'postproc_rate_per_hr',
        'nozzle_plate_wear_per_hr',
        'failure_risk_pct',
        'internal_setup_cost_dzd',
        'target_margin_pct',
        'default_commercial_setup_fee_dzd',
    )
    def _check_non_negative_rates(self):
        for rec in self.sudo():
            for fname in (
                'default_filament_cost_per_g',
                'machine_depreciation_per_hr',
                'machine_power_kw',
                'kwh_rate_dzd',
                'labor_rate_per_hr',
                'postproc_rate_per_hr',
                'nozzle_plate_wear_per_hr',
                'failure_risk_pct',
                'internal_setup_cost_dzd',
                'target_margin_pct',
                'default_commercial_setup_fee_dzd',
            ):
                if (rec[fname] or 0.0) < 0.0:
                    raise ValidationError(_('Costing profile rates and percentages cannot be negative (%s).') % fname)

    @api.model
    @api.private
    def _get_or_create_company_default(self, company):
        company_rec = company if isinstance(company, models.BaseModel) else self.env['res.company'].sudo().browse(int(company))
        prof = self.sudo().search(
            [('company_id', '=', company_rec.id), ('active', '=', True)],
            order='is_default desc, id asc',
            limit=1,
        )
        if not prof:
            prof = self.sudo().create({
                'name': f'{company_rec.name} Standard FDM Profile',
                'company_id': company_rec.id,
                'currency_id': (company_rec.currency_id or self.env.ref('base.DZD')).id,
                'is_default': True,
            })
        return prof

    @api.private
    def _compute_quote_breakdown(
        self,
        filament_grams=0.0,
        purge_grams=0.0,
        print_hours=0.0,
        labor_hours=0.0,
        postproc_hours=0.0,
        commercial_setup_fee_dzd=None,
        design_fee_dzd=0.0,
        internal_design_cost_dzd=0.0,
        packaging_cost_dzd=0.0,
        other_cost_dzd=0.0,
        override_cost_per_g=None,
    ):
        """Compute 0.01 DA rounded internal cost breakdown & commercial price floor."""
        self.ensure_one()
        prof = self.sudo()
        f_grams = max(0.0, float(filament_grams or 0.0))
        p_grams = max(0.0, float(purge_grams or 0.0))
        total_grams = round(f_grams + p_grams, 4)
        p_hours = max(0.0, float(print_hours or 0.0))
        l_hours = max(0.0, float(labor_hours or 0.0))
        pp_hours = max(0.0, float(postproc_hours or 0.0))

        cost_per_g = (
            float(override_cost_per_g)
            if override_cost_per_g is not None and override_cost_per_g >= 0.0
            else float(prof.default_filament_cost_per_g or 0.0)
        )
        setup_comm = (
            float(prof.default_commercial_setup_fee_dzd or 0.0)
            if commercial_setup_fee_dzd is None
            else max(0.0, float(commercial_setup_fee_dzd or 0.0))
        )

        material_cost = round(total_grams * cost_per_g, 2)
        machine_cost = round(p_hours * float(prof.machine_depreciation_per_hr or 0.0), 2)
        energy_cost = round(
            p_hours * float(prof.machine_power_kw or 0.0) * float(prof.kwh_rate_dzd or 0.0),
            2,
        )
        labor_cost = round(l_hours * float(prof.labor_rate_per_hr or 0.0), 2)
        postproc_cost = round(pp_hours * float(prof.postproc_rate_per_hr or 0.0), 2)
        wear_cost = round(p_hours * float(prof.nozzle_plate_wear_per_hr or 0.0), 2)
        setup_internal = round(float(prof.internal_setup_cost_dzd or 0.0), 2)
        design_internal = round(max(0.0, float(internal_design_cost_dzd or 0.0)), 2)
        pack_internal = round(max(0.0, float(packaging_cost_dzd or 0.0)), 2)
        other_internal = round(max(0.0, float(other_cost_dzd or 0.0)), 2)

        subtotal_before_risk = round(
            material_cost
            + machine_cost
            + energy_cost
            + labor_cost
            + postproc_cost
            + wear_cost
            + setup_internal
            + design_internal
            + pack_internal
            + other_internal,
            2,
        )
        risk_cost = round(subtotal_before_risk * (float(prof.failure_risk_pct or 0.0) / 100.0), 2)
        internal_total = round(subtotal_before_risk + risk_cost, 2)

        markup_multiplier = 1.0 + (float(prof.target_margin_pct or 0.0) / 100.0)
        suggested_price = round(
            internal_total * markup_multiplier + setup_comm + max(0.0, float(design_fee_dzd or 0.0)),
            2,
        )
        return {
            'total_grams': total_grams,
            'material_cost_dzd': material_cost,
            'machine_cost_dzd': machine_cost,
            'energy_cost_dzd': energy_cost,
            'labor_cost_dzd': labor_cost,
            'postproc_cost_dzd': postproc_cost,
            'wear_cost_dzd': wear_cost,
            'risk_cost_dzd': risk_cost,
            'internal_setup_cost_dzd': setup_internal,
            'internal_design_cost_dzd': design_internal,
            'packaging_cost_dzd': pack_internal,
            'other_cost_dzd': other_internal,
            'internal_total_cost_dzd': internal_total,
            'suggested_unit_price_dzd': suggested_price,
        }
