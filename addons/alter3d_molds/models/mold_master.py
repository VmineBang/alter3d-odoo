from odoo import Command, SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from odoo.addons.alter3d_print_engine.models.print_cost_profile import COST_GROUPS_CSV


MOLD_FAMILY_SELECTION = [
    ('thermoformed_plastic', 'Thermoformed Clear Plastic (PETG / APET / HIPS)'),
    ('platinum_silicone', 'Platinum-Cure RTV-2 Silicone'),
    ('tin_silicone', 'Tin-Cure RTV-2 Silicone (Non-Food Only)'),
    ('composite_mother_mold', 'Composite Sink Lave-Main (30-40 Shore A Silicone + FRP Shell)'),
    ('rigid_clamshell_pc', 'Rigid 2-Piece Polycarbonate (PC) Candle Clamshell'),
]

MASTER_METHOD_SELECTION = [
    ('sla_resin', 'MSLA / SLA High-Detail Resin'),
    ('fdm_smoothed', 'FDM Print + Epoxy / PU Seal'),
    ('cnc_aluminum', 'CNC Aluminum (7075-T6 / P20)'),
    ('cnc_mdf_wax', 'CNC MDF / Melamine / Machinable Wax'),
    ('subcontracted_steel', 'Hardened Steel (H13 SPI-A1 Mirror)'),
]

IP_OWNERSHIP_SELECTION = [
    ('alter3d_catalog', 'ALTER3D Catalog IP (Reusable House Asset)'),
    ('client_exclusive', 'Client Exclusive IP (Locked to Customer)'),
]

_MASTER_TOKEN = object()
_MASTER_GUARDED_FIELDS = frozenset({'state', 'actual_pulls_count'})
_MASTER_READY_LOCKED_FIELDS = frozenset({
    'company_id',
    'mold_family',
    'draft_angle_deg',
    'vent_holes_count',
    'is_food_contact',
    'food_grade_cert_ref',
    'ip_ownership',
    'exclusive_partner_id',
})

_TOOLING_TOKEN = object()
_TOOLING_GUARDED_FIELDS = frozenset({'state', 'cycle_count'})


class Alter3dMoldMaster(models.Model):
    """P9-01, MOLDS-01 & PRO-06: Positive Master Buck tooling linked to 3D Print Jobs."""

    _name = 'alter3d.mold.master'
    _description = 'ALTER3D Mold Positive Master Buck'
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
        'manual_tooling_cost_dzd',
        'master_creation_cost_dzd',
        'amortized_cost_per_pull_dzd',
    })

    name = fields.Char(string='Master Buck Name', required=True, tracking=True)
    code = fields.Char(string='Master Code', required=True, copy=False, default='New', index=True)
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
        string='Target Mold Family',
        required=True,
        default='thermoformed_plastic',
        tracking=True,
    )
    master_method = fields.Selection(
        selection=MASTER_METHOD_SELECTION,
        string='Master Fabrication Method',
        required=True,
        default='sla_resin',
        tracking=True,
    )
    image_1920 = fields.Image(string='Photo', max_width=1920, max_height=1920)
    image_128 = fields.Image(string='Thumbnail', related='image_1920', max_width=128, max_height=128, store=True)

    # 3 Golden Engineering Rules (MOLD_MACHINES_AND_EXPORT_GUIDE §2.C)
    draft_angle_deg = fields.Float(
        string='Draft Angle (deg)',
        digits=(5, 2),
        required=True,
        default=2.5,
        help='Minimum 2.0 deg taper required for clean mold release.',
    )
    vent_holes_count = fields.Integer(
        string='Micro Vent Holes Count',
        required=True,
        default=4,
        help='0.3-0.5mm air vents preventing trapped pockets during vacuum forming.',
    )
    vent_diameter_mm = fields.Float(string='Vent Diameter (mm)', digits=(4, 2), default=0.4)
    cavity_count = fields.Integer(string='Cavity Count', required=True, default=1)
    cavity_spacing_mm = fields.Float(string='Cavity Spacing (mm)', digits=(6, 2), default=10.0)
    shrinkage_pct = fields.Float(string='Shrinkage Allowance (%)', digits=(5, 2), default=0.5)

    # LEGAL-01 & PRO-06 IP Ownership
    is_food_contact = fields.Boolean(string='Food-Contact Approved Master', default=False, tracking=True)
    food_grade_cert_ref = fields.Char(string='Master Coating / Resin Cert Ref')
    ip_ownership = fields.Selection(
        selection=IP_OWNERSHIP_SELECTION,
        string='Master IP Ownership (PRO-06)',
        required=True,
        default='alter3d_catalog',
        tracking=True,
    )
    exclusive_partner_id = fields.Many2one(
        'res.partner',
        string='Exclusive IP Customer',
        check_company=True,
        ondelete='restrict',
    )

    # Reusability & Print Job Linkage
    is_reusable = fields.Boolean(string='Reusable Master', default=True)
    estimated_life_pulls = fields.Integer(string='Rated Life Pulls', default=50)
    actual_pulls_count = fields.Integer(string='Actual Pulls Recorded', default=0, readonly=True)
    design_asset_id = fields.Many2one(
        'alter3d.file.asset',
        string='CAD / STL Master File',
        check_company=True,
        ondelete='restrict',
    )
    design_version_id = fields.Many2one(
        'alter3d.file.version',
        string='Locked Design Version',
        check_company=True,
        ondelete='restrict',
    )
    design_sha256 = fields.Char(string='Design SHA-256', related='design_version_id.sha256_hash', readonly=True)
    print_job_id = fields.Many2one(
        'alter3d.print.job',
        string='Master Print Job',
        check_company=True,
        ondelete='restrict',
    )

    # Protected internal tooling cost fields
    manual_tooling_cost_dzd = fields.Monetary(
        string='CNC / Resin / Sealing Cost (DA)',
        currency_field='currency_id',
        default=0.0,
        groups=COST_GROUPS_CSV,
    )
    master_creation_cost_dzd = fields.Monetary(
        string='Total Master Cost (DA)',
        currency_field='currency_id',
        compute='_compute_master_costs',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    amortized_cost_per_pull_dzd = fields.Monetary(
        string='Amortized Cost / Pull (DA)',
        currency_field='currency_id',
        compute='_compute_master_costs',
        store=True,
        groups=COST_GROUPS_CSV,
    )
    state = fields.Selection(
        selection=[('draft', 'Draft'), ('ready', 'Ready / Verified'), ('retired', 'Retired')],
        string='State',
        required=True,
        default='draft',
        readonly=True,
        tracking=True,
    )

    _company_code_uniq = models.Constraint(
        'UNIQUE (company_id, code)',
        'Master buck code must be unique per owning company.',
    )

    @api.depends(
        'manual_tooling_cost_dzd',
        'print_job_id.expected_internal_cost_dzd',
        'print_job_id.actual_total_cost_dzd',
        'estimated_life_pulls',
    )
    def _compute_master_costs(self):
        for rec in self:
            rec_sudo = rec.sudo()
            pj = rec_sudo.print_job_id
            print_cost = 0.0
            if pj:
                print_cost = float(pj.actual_total_cost_dzd or pj.expected_internal_cost_dzd or 0.0)
            total = round(print_cost + float(rec_sudo.manual_tooling_cost_dzd or 0.0), 2)
            rec_sudo.master_creation_cost_dzd = total
            pulls = max(1, int(rec_sudo.estimated_life_pulls or 1))
            rec_sudo.amortized_cost_per_pull_dzd = round(total / pulls, 2)

    @api.constrains(
        'draft_angle_deg',
        'vent_holes_count',
        'cavity_count',
        'mold_family',
        'is_food_contact',
        'ip_ownership',
        'exclusive_partner_id',
    )
    def _check_master_engineering_and_legal_rules(self):
        for rec in self.sudo():
            if float(rec.draft_angle_deg or 0.0) < 2.0:
                raise ValidationError(_(
                    'MOLDS-01: Master Positive Buck draft_angle_deg must be >= 2.0 degrees (got %.2f deg).'
                ) % float(rec.draft_angle_deg or 0.0))
            if int(rec.vent_holes_count or 0) < 0:
                raise ValidationError(_('Vent holes count cannot be negative.'))
            if rec.mold_family == 'thermoformed_plastic' and int(rec.vent_holes_count or 0) < 1:
                raise ValidationError(_(
                    'MOLDS-01: Thermoformed PETG/APET/HIPS masters require at least 1 vacuum vent hole (0.3-0.5mm).'
                ))
            if int(rec.cavity_count or 0) < 1:
                raise ValidationError(_('Master cavity count must be at least 1.'))
            if rec.is_food_contact and rec.mold_family == 'tin_silicone':
                raise ValidationError(_(
                    'LEGAL-01: Food-contact master tooling cannot be assigned to Tin-Cure Silicone.'
                ))
            if rec.ip_ownership == 'client_exclusive':
                if not rec.exclusive_partner_id:
                    raise ValidationError(_('PRO-06: Client-Exclusive IP master requires selecting the Exclusive Customer.'))
                if rec.exclusive_partner_id.company_id != rec.company_id:
                    raise ValidationError(_('PRO-06: Exclusive customer must belong to the same owning company.'))

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if not self.env.su and vals.get('state', 'draft') != 'draft':
                raise AccessError(_('RC-2: Master bucks must be created in Draft state.'))
            if not self.env.su and vals.get('actual_pulls_count'):
                raise AccessError(_('RC-2: Direct assignment of master pull count is forbidden.'))
            if not vals.get('code') or vals['code'] == 'New':
                vals['code'] = seq.next_by_code('alter3d.mold.master') or 'MST/NEW'
            if vals.get('design_asset_id') and not vals.get('design_version_id'):
                asset = self.env['alter3d.file.asset'].sudo().browse(vals['design_asset_id'])
                if asset.current_version_id:
                    vals['design_version_id'] = asset.current_version_id.id
        return super().create(vals_list)

    @api.private
    def _write_master_guarded(self, vals, _token=None):
        if _token is not _MASTER_TOKEN:
            raise AccessError(_('RC-2: Unauthorized master buck state transition refused.'))
        return super(Alter3dMoldMaster, self.sudo()).write(vals)

    def write(self, vals):
        if _MASTER_GUARDED_FIELDS & set(vals):
            raise AccessError(_('RC-2: Direct modification of master state or pull count is forbidden.'))
        if not self.env.su:
            if 'company_id' in vals:
                raise AccessError(_('Master buck company cannot be changed once created.'))
            locked = sorted(set(vals.keys()) & _MASTER_READY_LOCKED_FIELDS)
            if locked and any(rec.state != 'draft' for rec in self.sudo()):
                raise AccessError(_(
                    'LEGAL-01 / PRO-06: Verified or retired master buck engineering/compliance/IP fields are locked (%s).'
                ) % ', '.join(locked))
        return super().write(vals)

    def unlink(self):
        self.check_access('unlink')
        MoldJob = self.env['alter3d.mold.job'].sudo()
        Tooling = self.env['alter3d.mold.tooling'].sudo()
        for rec in self:
            rec_sudo = rec.sudo()
            has_print_engagement = bool(
                rec_sudo.print_job_id
                and (
                    rec_sudo.print_job_id.state not in ('draft', 'cancelled')
                    or float(rec_sudo.print_job_id.actual_consumed_grams or 0.0) > 0.0
                )
            )
            if (
                rec_sudo.state not in ('draft', 'cancelled')
                or int(rec_sudo.actual_pulls_count or 0) > 0
                or has_print_engagement
                or MoldJob.search_count([('master_id', '=', rec_sudo.id)])
                or Tooling.search_count([('master_id', '=', rec_sudo.id)])
            ):
                raise UserError(_(
                    'Suppression refusée : ce dossier a déjà engagé du stock, un paiement ou une écriture. '
                    'Utilisez Annuler ou Archiver.'
                ))
        return super().unlink()

    @api.private
    def _assert_master_staff(self):
        self.ensure_one()
        user = self.env.user
        if not user or not user.active:
            raise AccessError(_('Active user required.'))
        if self.company_id.id not in user.company_ids.ids or self.company_id.id not in self.env.companies.ids:
            raise AccessError(_('Cross-company mold master operation is forbidden.'))
        ok = (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
            or user.has_group('alter3d_security.group_alter3d_production')
            or user.has_group('alter3d_security.group_alter3d_printer_operator')
            or user.has_group('alter3d_security.group_alter3d_technician')
        )
        if not ok:
            raise AccessError(_('Your role is not authorized to operate mold masters.'))

    def action_create_master_print_job(self):
        """P9-01: Spawn a linked Print Job (job_type='mold_master') for this positive buck."""
        PrintJob = self.env['alter3d.print.job']
        created = PrintJob.browse()
        for rec in self:
            rec._assert_master_staff()
            if rec.print_job_id:
                created |= rec.print_job_id
                continue
            part_vals = {
                'name': f'{rec.name} Master Buck',
                'estimated_grams': (rec.design_asset_id.estimated_grams if rec.design_asset_id else 0.0) or 120.0,
                'estimated_hours': (rec.design_asset_id.estimated_hours if rec.design_asset_id else 0.0) or 4.0,
                'material_type': 'PETG' if rec.is_food_contact else 'PLA+',
            }
            if rec.design_asset_id:
                part_vals['design_asset_id'] = rec.design_asset_id.id
                if rec.design_version_id:
                    part_vals['design_version_id'] = rec.design_version_id.id
            job = PrintJob.create({
                'company_id': rec.company_id.id,
                'job_type': 'mold_master',
                'order_ref_code': rec.code,
                'is_food_contact': rec.is_food_contact,
                'required_material': 'PETG' if rec.is_food_contact else 'PLA+',
                'part_ids': [Command.create(part_vals)],
            })
            rec.sudo().write({'print_job_id': job.id})
            created |= job
        return created

    def action_mark_ready(self):
        for rec in self:
            rec._assert_master_staff()
            rec._check_master_engineering_and_legal_rules()
            rec._write_master_guarded({'state': 'ready'}, _token=_MASTER_TOKEN)
        return True

    def action_retire(self):
        for rec in self:
            rec._assert_master_staff()
            rec._write_master_guarded({'state': 'retired'}, _token=_MASTER_TOKEN)
        return True


class Alter3dMoldTooling(models.Model):
    """P9-04 & Phase 11 Candle Contract: Reusable finished mold tooling unit with guarded cycle counter."""

    _name = 'alter3d.mold.tooling'
    _description = 'ALTER3D Reusable Mold Tooling Unit'
    _inherit = ['alter3d.workshop.company.guard.mixin', 'alter3d.company.validator.mixin', 'mail.thread']
    _check_company_auto = True
    _order = 'id desc'

    name = fields.Char(string='Mold Tooling Name', required=True, tracking=True)
    code = fields.Char(string='Tooling Code', required=True, copy=False, default='New', index=True)
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    mold_family = fields.Selection(
        selection=MOLD_FAMILY_SELECTION,
        string='Mold Family',
        required=True,
        default='platinum_silicone',
        tracking=True,
    )
    master_id = fields.Many2one('alter3d.mold.master', string='Source Master Buck', check_company=True, ondelete='restrict')
    source_mold_job_id = fields.Many2one('alter3d.mold.job', string='Source Mold Job', check_company=True, ondelete='set null')
    product_id = fields.Many2one('product.product', string='Catalog Mold / Target Item', check_company=True, ondelete='restrict')
    is_food_contact = fields.Boolean(string='Food-Contact Certified', default=False)
    food_grade_cert_ref = fields.Char(string='Food-Grade Cert Ref')
    shore_hardness_a = fields.Integer(string='Shore A Hardness', default=35)
    ip_ownership = fields.Selection(selection=IP_OWNERSHIP_SELECTION, default='alter3d_catalog', required=True)
    exclusive_partner_id = fields.Many2one('res.partner', string='Exclusive Customer', check_company=True, ondelete='restrict')
    image_1920 = fields.Image(string='Photo', max_width=1920, max_height=1920)
    image_128 = fields.Image(string='Thumbnail', related='image_1920', max_width=128, max_height=128, store=True)

    cycle_count = fields.Integer(string='Pour / Pull Cycles', default=0, readonly=True, tracking=True)
    max_cycles = fields.Integer(
        string='Max Rated Cycles',
        default=100,
        required=True,
        help='0 = unlimited; when > 0, use beyond max_cycles or in retired state is refused.',
    )
    state = fields.Selection(
        selection=[
            ('ready', 'Ready'),
            ('in_use', 'In Use'),
            ('maintenance', 'Maintenance'),
            ('retired', 'Retired'),
        ],
        string='State',
        required=True,
        default='ready',
        readonly=True,
        tracking=True,
    )

    _company_code_uniq = models.Constraint(
        'UNIQUE (company_id, code)',
        'Mold tooling code must be unique per owning company.',
    )
    _cycle_bounds = models.Constraint(
        'CHECK (cycle_count >= 0 AND max_cycles >= 0)',
        'Mold cycle count and max cycles cannot be negative.',
    )

    @api.constrains('is_food_contact', 'mold_family', 'ip_ownership', 'exclusive_partner_id')
    def _check_tooling_rules(self):
        for rec in self.sudo():
            if rec.is_food_contact and rec.mold_family == 'tin_silicone':
                raise ValidationError(_('LEGAL-01: Food-contact tooling cannot use Tin-Cure Silicone.'))
            if rec.ip_ownership == 'client_exclusive' and not rec.exclusive_partner_id:
                raise ValidationError(_('PRO-06: Client-Exclusive tooling requires Exclusive Customer.'))

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if not self.env.su:
                if vals.get('state', 'ready') != 'ready':
                    raise AccessError(_('RC-2: Mold tooling must be created in Ready state.'))
                if vals.get('cycle_count'):
                    raise AccessError(_('RC-2: Direct assignment of mold tooling cycle count is forbidden.'))
            if not vals.get('code') or vals['code'] == 'New':
                vals['code'] = seq.next_by_code('alter3d.mold.tooling') or 'MTOL/NEW'
        return super().create(vals_list)

    @api.private
    def _write_tooling_guarded(self, vals, _token=None):
        if _token is not _TOOLING_TOKEN:
            raise AccessError(_('RC-2: Unauthorized mold tooling state/cycle mutation refused.'))
        return super(Alter3dMoldTooling, self.sudo()).write(vals)

    def write(self, vals):
        if _TOOLING_GUARDED_FIELDS & set(vals):
            raise AccessError(_(
                'RC-2: Direct modification of mold tooling state or cycle_count is forbidden.'
            ))
        return super().write(vals)

    def unlink(self):
        self.check_access('unlink')
        MoldJob = self.env['alter3d.mold.job'].sudo()
        CandleBatch = self.env['alter3d.candle.batch'].sudo() if 'alter3d.candle.batch' in self.env else False
        for rec in self:
            rec_sudo = rec.sudo()
            used_in_candles = bool(
                CandleBatch and CandleBatch.search_count([('mold_id', '=', rec_sudo.id)])
            )
            if (
                rec_sudo.state not in ('draft', 'ready', 'cancelled')
                or int(rec_sudo.cycle_count or 0) > 0
                or rec_sudo.source_mold_job_id
                or MoldJob.search_count([('tooling_id', '=', rec_sudo.id)])
                or used_in_candles
            ):
                raise UserError(_(
                    'Suppression refusée : ce dossier a déjà engagé du stock, un paiement ou une écriture. '
                    'Utilisez Annuler ou Archiver.'
                ))
        return super().unlink()

    @api.private
    def _record_pour_cycles(self, cycles=1, source_ref=False):
        """Sanctioned cycle incrementer for mold pulls & Phase 11 Candle batches (row-locked, token-guarded)."""
        self.ensure_one()
        if not self.env.su and self.company_id.id not in self.env.companies.ids:
            raise AccessError(_('Cross-company mold tooling cycle update is forbidden.'))
        add_cycles = int(cycles or 0)
        if add_cycles <= 0:
            raise ValidationError(_('Recorded pour cycles must be strictly positive.'))

        self.env.cr.execute(
            'SELECT state, cycle_count, max_cycles FROM alter3d_mold_tooling WHERE id = %s FOR UPDATE',
            (self.id,),
            log_exceptions=False,
        )
        row = self.env.cr.fetchone()
        if not row:
            raise ValidationError(_('Mold tooling record not found.'))
        cur_state, cur_cycles, max_cyc = row[0], int(row[1] or 0), int(row[2] or 0)
        if cur_state in ('retired', 'maintenance'):
            raise ValidationError(_(
                'Mold tooling %(mold)s is %(state)s and cannot be used for production.'
            ) % {'mold': self.name, 'state': cur_state})
        new_cycles = cur_cycles + add_cycles
        if max_cyc > 0 and new_cycles > max_cyc:
            raise ValidationError(_(
                'Mold tooling %(mold)s exceeds max rated cycles (%(cur)d + %(add)d > %(max)d); retire or replace mold.'
            ) % {'mold': self.name, 'cur': cur_cycles, 'add': add_cycles, 'max': max_cyc})

        vals = {'cycle_count': new_cycles}
        if max_cyc > 0 and new_cycles >= max_cyc:
            vals['state'] = 'retired'
        self._write_tooling_guarded(vals, _token=_TOOLING_TOKEN)
        self.env['alter3d.audit.log'].log_event(
            company=self.company_id,
            event_code='MOLD_TOOLING_CYCLE_RECORDED',
            summary=f'Mold tooling {self.name} cycles updated to {new_cycles}',
            res_model=self._name,
            res_id=self.id,
            details={
                'tooling_code': self.code,
                'added_cycles': add_cycles,
                'cycle_count': new_cycles,
                'max_cycles': max_cyc,
                'source_ref': source_ref or '',
                'auto_retired': vals.get('state') == 'retired',
            },
        )
        return new_cycles

    @api.private
    def _assert_tooling_staff(self):
        self.ensure_one()
        user = self.env.user
        if not user or not user.active:
            raise AccessError(_('Active user required.'))
        if self.company_id.id not in user.company_ids.ids or self.company_id.id not in self.env.companies.ids:
            raise AccessError(_('Cross-company mold tooling access refused.'))
        ok = (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
            or user.has_group('alter3d_security.group_alter3d_production')
            or user.has_group('alter3d_security.group_alter3d_technician')
        )
        if not ok:
            raise AccessError(_('Your role is not authorized to change mold tooling status.'))

    def action_retire(self):
        for rec in self:
            rec._assert_tooling_staff()
            rec._write_tooling_guarded({'state': 'retired'}, _token=_TOOLING_TOKEN)
        return True

    def action_set_maintenance(self):
        for rec in self:
            rec._assert_tooling_staff()
            if rec.state == 'retired':
                raise ValidationError(_('Retired mold tooling cannot be placed into maintenance.'))
            rec._write_tooling_guarded({'state': 'maintenance'}, _token=_TOOLING_TOKEN)
        return True

    def action_restore_ready(self):
        for rec in self:
            rec._assert_tooling_staff()
            if rec.max_cycles > 0 and rec.cycle_count >= rec.max_cycles:
                raise ValidationError(_('Cannot restore tooling that reached its maximum cycle limit (%s).') % rec.max_cycles)
            rec._write_tooling_guarded({'state': 'ready'}, _token=_TOOLING_TOKEN)
        return True
