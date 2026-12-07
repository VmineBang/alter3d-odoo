from odoo import Command, SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from odoo.addons.alter3d_inventory.models.stock_warehouse_request import _is_stock_cursor_authorized
from odoo.addons.alter3d_print_engine.models.print_cost_profile import COST_GROUPS_CSV
from .filament_brand_catalog import (
    FILAMENT_BRAND_SELECTION,
    normalize_filament_hex,
    render_filament_spool_png_b64,
)


_SPOOL_TOKEN = object()

_SPOOL_GUARDED_WRITE_FIELDS = frozenset({
    'state',
    'remaining_grams',
    'consumed_grams',
    'gross_weight_grams',
    'remaining_value_dzd',
    'location_id',
    'opened_at',
    'activation_picking_id',
    'in_drybox',
    'ambient_exposed_since',
    'last_dried_at',
})

_SPOOL_SEALED_ONLY_FIELDS = frozenset({
    'company_id',
    'product_id',
    'lot_id',
    'warehouse_id',
    'initial_net_grams',
    'tare_weight_grams',
    'material_type',
    'diameter_mm',
    'opened_for_job_id',
})


FILAMENT_MATERIAL_SELECTION = [
    ('PLA', 'PLA'),
    ('PLA+', 'PLA+'),
    ('PETG', 'PETG'),
    ('ABS', 'ABS'),
    ('ASA', 'ASA'),
    ('TPU', 'TPU'),
    ('PA-CF', 'PA-CF'),
    ('PVA', 'PVA / Support'),
    ('OTHER', 'Other'),
]

FILAMENT_FINISH_SELECTION = [
    ('matte', 'Matte'),
    ('brillant', 'Brillant'),
]


class Alter3dFilamentSpool(models.Model):
    """P6-01..P6-06 & R-16 physical serialized filament spool with atomic gram ledger."""

    _name = 'alter3d.filament.spool'
    _description = 'ALTER3D Physical Filament Spool'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'alter3d.cost.privacy.mixin',
        'mail.thread',
        'mail.activity.mixin',
    ]
    _check_company_auto = True
    _order = 'state asc, remaining_grams asc, id desc'

    _alter3d_cost_fields = frozenset({
        'spool_purchase_cost_dzd',
        'unit_cost_per_g',
        'remaining_value_dzd',
    })

    name = fields.Char(string='Spool Serial', required=True, copy=False, default='New', tracking=True)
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
    product_id = fields.Many2one(
        'product.product',
        string='Filament Product',
        required=True,
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    lot_id = fields.Many2one(
        'stock.lot',
        string='Stock Lot / Batch',
        required=True,
        check_company=True,
        index=True,
        ondelete='restrict',
    )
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
    location_id = fields.Many2one(
        'stock.location',
        string='Current Zone',
        check_company=True,
        ondelete='restrict',
    )

    material_type = fields.Selection(
        selection=FILAMENT_MATERIAL_SELECTION,
        string='Material',
        required=True,
        default='PLA',
        index=True,
        tracking=True,
    )
    filament_brand = fields.Selection(
        selection=FILAMENT_BRAND_SELECTION,
        string='Brand',
        default=False,
        index=True,
        tracking=True,
    )
    color_name = fields.Char(string='Color', default='Black')
    color_hex = fields.Char(string='Color Hex', default='#222222', help='Canonical hex color e.g. #1f1c24')
    image_1920 = fields.Image(string='Photo', max_width=1920, max_height=1920)
    image_128 = fields.Image(string='Thumbnail', related='image_1920', max_width=128, max_height=128, store=True)
    image_auto_generated = fields.Boolean(string='Auto Spool Photo', default=True)
    finish = fields.Selection(
        selection=FILAMENT_FINISH_SELECTION,
        string='Surface Finish',
        default=False,
        index=True,
        tracking=True,
        help='Explicit recorded surface finish (Matte or Brillant). Leave empty for unrecorded/unassigned spools.',
    )
    diameter_mm = fields.Float(string='Diameter (mm)', digits=(4, 2), required=True, default=1.75)

    # LEGAL-01 food-contact traceability synced with stock.lot
    is_food_contact = fields.Boolean(
        string='Food-Contact (Alimentaire)',
        related='lot_id.is_food_contact',
        store=True,
        readonly=True,
    )
    food_grade_cert_ref = fields.Char(
        string="Certificat d'Alimentarite / CACQE",
        related='lot_id.food_grade_cert_ref',
        store=True,
        readonly=True,
    )

    # Physical weights (gross = tare + remaining net)
    initial_net_grams = fields.Float(string='Initial Net Weight (g)', digits=(12, 0), required=True, default=1000.0)
    tare_weight_grams = fields.Float(string='Empty Spool Tare (g)', digits=(12, 0), required=True, default=200.0)
    remaining_grams = fields.Float(
        string='Remaining Net Filament (g)',
        digits=(12, 0),
        required=True,
        default=1000.0,
        tracking=True,
    )
    consumed_grams = fields.Float(
        string='Cumulative Consumed (g)',
        digits=(12, 0),
        required=True,
        default=0.0,
        readonly=True,
    )
    gross_weight_grams = fields.Float(
        string='Current Gross Weight (g)',
        digits=(12, 0),
        compute='_compute_gross_and_value',
        store=True,
    )

    # Dry-box & ambient humidity exposure timer
    drybox_code = fields.Char(string='Dry-Box / Storage Slot', default='DRYBOX-01')
    in_drybox = fields.Boolean(string='Stored in Dry-Box / Sealed AMS', default=True, tracking=True)
    relative_humidity_pct = fields.Float(string='Relative Humidity (%)', digits=(5, 1), default=18.0)
    max_ambient_hours = fields.Float(string='Max Ambient Exposure (hrs)', digits=(8, 2), default=24.0)
    ambient_exposed_since = fields.Datetime(string='Exposed to Ambient Since', readonly=True)
    last_dried_at = fields.Datetime(string='Last Dried At')
    ambient_exposed_hours = fields.Float(
        string='Current Ambient Exposure (hrs)',
        digits=(8, 2),
        compute='_compute_humidity_status',
    )
    needs_drying = fields.Boolean(
        string='Needs Filament Drying',
        compute='_compute_humidity_status',
        search='_search_needs_drying',
    )

    # Protected internal costing fields (B-01 / B-04 / D-1 / R-16)
    spool_purchase_cost_dzd = fields.Monetary(
        string='Spool Purchase Cost (DA)',
        currency_field='currency_id',
        default=0.0,
        groups=COST_GROUPS_CSV,
    )
    unit_cost_per_g = fields.Float(
        string='Unit Cost (DA/g)',
        digits=(12, 4),
        default=3.5,
        groups=COST_GROUPS_CSV,
    )
    remaining_value_dzd = fields.Monetary(
        string='Remaining Value (DA)',
        currency_field='currency_id',
        compute='_compute_gross_and_value',
        store=True,
        groups=COST_GROUPS_CSV,
    )

    state = fields.Selection(
        selection=[
            ('sealed', 'Sealed (Stock)'),
            ('active', 'Active (Open Spool)'),
            ('depleted', 'Depleted (0g)'),
            ('quarantined', 'Quarantined'),
            ('scrapped', 'Scrapped'),
        ],
        string='Spool State',
        required=True,
        default='sealed',
        index=True,
        tracking=True,
    )
    opened_at = fields.Datetime(string='Activated / Opened At', readonly=True, copy=False)
    opened_for_job_id = fields.Many2one(
        'alter3d.print.job',
        string='Opened for Print Job',
        copy=False,
        check_company=True,
        ondelete='set null',
    )
    activation_picking_id = fields.Many2one(
        'stock.picking',
        string='Zone Transfer (D-4)',
        readonly=True,
        copy=False,
        check_company=True,
    )
    consumption_ids = fields.One2many(
        'alter3d.filament.consumption',
        'spool_id',
        string='Consumption History',
        readonly=True,
    )

    _weights_non_negative = models.Constraint(
        'CHECK (remaining_grams >= 0 AND tare_weight_grams >= 0 AND consumed_grams >= 0 AND initial_net_grams >= 0)',
        'Spool filament weights cannot be negative.',
    )

    @api.depends('tare_weight_grams', 'remaining_grams', 'unit_cost_per_g')
    def _compute_gross_and_value(self):
        for spool in self:
            spool_sudo = spool.sudo()
            rem = max(0.0, float(spool_sudo.remaining_grams or 0.0))
            tare = max(0.0, float(spool_sudo.tare_weight_grams or 0.0))
            spool_sudo.gross_weight_grams = round(tare + rem, 0)
            spool_sudo.remaining_value_dzd = round(rem * float(spool_sudo.unit_cost_per_g or 0.0), 2)

    @api.depends('in_drybox', 'ambient_exposed_since', 'relative_humidity_pct', 'max_ambient_hours')
    def _compute_humidity_status(self):
        now_dt = fields.Datetime.now()
        for spool in self:
            if spool.in_drybox or not spool.ambient_exposed_since:
                exposed_hrs = 0.0
            else:
                delta = now_dt - spool.ambient_exposed_since
                exposed_hrs = max(0.0, round(delta.total_seconds() / 3600.0, 2))
            spool.ambient_exposed_hours = exposed_hrs
            spool.needs_drying = bool(
                float(spool.relative_humidity_pct or 0.0) > 35.0
                or (float(spool.max_ambient_hours or 0.0) > 0.0 and exposed_hrs > float(spool.max_ambient_hours))
            )

    def _search_needs_drying(self, operator, value):
        if operator not in ('=', '!='):
            return [('id', '=', 0)]
        want_true = (operator == '=' and bool(value)) or (operator == '!=' and not bool(value))
        matching_ids = [rec.id for rec in self.search([]) if bool(rec.needs_drying) == want_true]
        return [('id', 'in', matching_ids)]

    @api.constrains('product_id', 'lot_id', 'initial_net_grams', 'remaining_grams', 'tare_weight_grams', 'diameter_mm')
    def _check_spool_integrity(self):
        for spool in self.sudo():
            if spool.lot_id and spool.product_id and spool.lot_id.product_id != spool.product_id:
                raise ValidationError(_('Spool lot must belong to the selected filament product.'))
            if spool.diameter_mm <= 0.0:
                raise ValidationError(_('Filament diameter must be strictly positive.'))
            if spool.initial_net_grams < 0.0 or spool.remaining_grams < 0.0 or spool.tare_weight_grams < 0.0:
                raise ValidationError(_('Spool weights cannot be negative.'))

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if self.env.uid != SUPERUSER_ID:
                if vals.get('state', 'sealed') != 'sealed':
                    raise AccessError(_('New filament spools must be created in Sealed state; use Open / Activate Spool (0g).'))
                if any(vals.get(k) for k in ('consumed_grams', 'opened_at', 'activation_picking_id')):
                    raise AccessError(_('Direct assignment of spool consumption or activation metadata is forbidden.'))
            if 'initial_net_grams' in vals and float(vals['initial_net_grams'] or 0.0) <= 0.0:
                raise ValidationError(_('Initial net spool weight must be strictly greater than 0g.'))
            if 'remaining_grams' in vals and float(vals['remaining_grams'] or 0.0) <= 0.0:
                raise ValidationError(_('Cannot create a new physical spool with <= 0g remaining filament.'))
            if 'initial_net_grams' in vals and 'remaining_grams' not in vals:
                vals['remaining_grams'] = vals['initial_net_grams']
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = seq.next_by_code('alter3d.filament.spool') or 'SPL/NEW'
            if vals.get('spool_purchase_cost_dzd') and not vals.get('unit_cost_per_g'):
                init_g = float(vals.get('initial_net_grams') or 1000.0)
                if init_g > 0.0:
                    vals['unit_cost_per_g'] = round(float(vals['spool_purchase_cost_dzd']) / init_g, 4)
            if vals.get('warehouse_id') and not vals.get('location_id'):
                wh = self.env['stock.warehouse'].sudo().browse(vals['warehouse_id'])
                vals['location_id'] = wh.lot_stock_id.id if wh.lot_stock_id else False
            if not vals.get('filament_brand'):
                brand = 'generic_local'
                if vals.get('product_id'):
                    prod = self.env['product.product'].sudo().browse(vals['product_id'])
                    tmpl_brand = prod.product_tmpl_id.filament_brand if prod.exists() else False
                    if tmpl_brand:
                        brand = tmpl_brand
                vals['filament_brand'] = brand
            if vals.get('image_1920') and 'image_auto_generated' not in vals:
                vals['image_auto_generated'] = False
            if not vals.get('image_1920') and vals.get('image_auto_generated', True):
                hex_col = normalize_filament_hex(vals.get('color_hex') or '#222222')
                if not vals.get('color_hex'):
                    vals['color_hex'] = hex_col
                vals['image_1920'] = render_filament_spool_png_b64(
                    vals.get('filament_brand') or 'generic_local',
                    hex_col,
                    finish=vals.get('finish') or 'matte',
                    material=vals.get('material_type') or 'PLA',
                )
        return super().create(vals_list)

    @api.private
    def _write_spool_guarded(self, vals, _token=None):
        """Internal transition writer gated by module-private _SPOOL_TOKEN (F4 / RC-2)."""
        if _token is not _SPOOL_TOKEN:
            raise AccessError(_('Unauthorized spool gram ledger or state mutation refused (F4 / RC-2).'))
        return super(Alter3dFilamentSpool, self.sudo()).write(vals)

    def write(self, vals):
        if _SPOOL_GUARDED_WRITE_FIELDS & set(vals):
            raise AccessError(_(
                'Direct modification of spool state, remaining/consumed grams, or zone is forbidden (F4 / RC-2). '
                'Use Activate Spool, Consume Filament, or Update Spool Weight.'
            ))
        if _SPOOL_SEALED_ONLY_FIELDS & set(vals):
            if any(rec.state != 'sealed' for rec in self.sudo()):
                raise AccessError(_(
                    'Spool product, lot, initial weight, tare, and material are locked once activated.'
                ))
        if self.env.context.get('skip_spool_photo_sync'):
            return super().write(vals)
        vals_copy = dict(vals)
        if 'image_1920' in vals_copy and vals_copy.get('image_1920') and 'image_auto_generated' not in vals_copy:
            vals_copy['image_auto_generated'] = False
        res = super().write(vals_copy)
        photo_triggers = ('filament_brand', 'color_hex', 'finish', 'material_type', 'image_auto_generated')
        if any(k in vals_copy for k in photo_triggers) and 'image_1920' not in vals_copy:
            for rec in self.filtered('image_auto_generated'):
                hex_col = normalize_filament_hex(rec.color_hex or '#222222')
                img_b64 = render_filament_spool_png_b64(
                    rec.filament_brand or 'generic_local',
                    hex_col,
                    finish=rec.finish or 'matte',
                    material=rec.material_type or 'PLA',
                )
                super(Alter3dFilamentSpool, rec.with_context(skip_spool_photo_sync=True)).write({
                    'image_1920': img_b64,
                })
        return res

    def unlink(self):
        self.check_access('unlink')
        StockReq = self.env['alter3d.stock.request'].sudo() if 'alter3d.stock.request' in self.env else False
        Attempt = self.env['alter3d.print.attempt'].sudo() if 'alter3d.print.attempt' in self.env else False
        AmsSlot = self.env['alter3d.printer.ams.slot'].sudo() if 'alter3d.printer.ams.slot' in self.env else False
        Quant = self.env['stock.quant'].sudo()
        MoveLine = self.env['stock.move.line'].sudo()
        for rec in self:
            rec_sudo = rec.sudo()
            has_done_activation = bool(
                rec_sudo.activation_picking_id
                and (
                    rec_sudo.activation_picking_id.state == 'done'
                    or any(m.state == 'done' for m in rec_sudo.activation_picking_id.move_ids)
                )
            )
            has_stock_req = bool(
                StockReq
                and 'spool_id' in StockReq._fields
                and StockReq.search_count([('spool_id', '=', rec_sudo.id)])
            )
            has_attempt = bool(
                Attempt
                and 'spool_id' in Attempt._fields
                and Attempt.search_count([('spool_id', '=', rec_sudo.id)])
            )
            has_ams = bool(
                AmsSlot
                and 'spool_id' in AmsSlot._fields
                and AmsSlot.search_count([('spool_id', '=', rec_sudo.id)])
            )
            lot = rec_sudo.lot_id
            has_lot_stock = bool(lot and (
                Quant.search_count([('lot_id', '=', lot.id), ('quantity', '!=', 0)])
                or MoveLine.search_count([('lot_id', '=', lot.id)])
            ))
            has_purchase = 'purchase_line_id' in rec_sudo._fields and bool(rec_sudo.purchase_line_id)
            if (
                rec_sudo.state != 'sealed'
                or float(rec_sudo.consumed_grams or 0.0) > 0.0
                or rec_sudo.opened_at
                or rec_sudo.consumption_ids
                or has_done_activation
                or has_stock_req
                or has_attempt
                or has_ams
                or has_lot_stock
                or has_purchase
            ):
                raise UserError(_(
                    'Suppression refusée : cette bobine a déjà du stock, des mouvements, une consommation ou '
                    'un achat lié. Utilisez Archiver ou Mise au rebut.'
                ))
        return super().unlink()

    def action_regenerate_spool_photo(self):
        """Regenerate studio 3D spool photo from brand, color, finish & material."""
        for rec in self:
            rec._assert_workshop_spool_actor()
            hex_col = normalize_filament_hex(rec.color_hex or '#222222')
            img_b64 = render_filament_spool_png_b64(
                rec.filament_brand or 'generic_local',
                hex_col,
                finish=rec.finish or 'matte',
                material=rec.material_type or 'PLA',
            )
            super(Alter3dFilamentSpool, rec.with_context(skip_spool_photo_sync=True)).write({
                'image_auto_generated': True,
                'image_1920': img_b64,
                'color_hex': hex_col,
            })
        return True

    @api.private
    def _assert_workshop_spool_actor(self):
        self.ensure_one()
        user = self.env.user
        if not user or not user.active:
            raise AccessError(_('Active user required for spool operations.'))
        if self.company_id.id not in user.company_ids.ids or self.company_id.id not in self.env.companies.ids:
            raise AccessError(_('User is not granted access to the spool owning company.'))
        allowed = (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
            or user.has_group('alter3d_security.group_alter3d_warehouse')
            or user.has_group('alter3d_security.group_alter3d_production')
            or user.has_group('alter3d_security.group_alter3d_printer_operator')
        )
        if not allowed:
            raise AccessError(_('Your role is not authorized to operate physical filament spools.'))

    @api.private
    def _get_or_create_production_sink_location(self):
        """Return company-owned virtual production consumption location under warehouse view_location_id."""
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
                'name': '3D Print Production Consumption',
                'usage': 'production',
                'company_id': self.company_id.id,
                'location_id': wh.view_location_id.id,
            })
        return loc

    @api.private
    def _grams_to_product_uom_qty(self, grams):
        """Convert filament grams cleanly to product_id.uom_id quantity."""
        self.ensure_one()
        prod = self.sudo().product_id
        uom_gram = self.env.ref('uom.product_uom_gram', raise_if_not_found=False)
        uom_kg = self.env.ref('uom.product_uom_kgm', raise_if_not_found=False)
        if uom_gram and prod.uom_id == uom_gram:
            return round(float(grams), 4)
        if uom_kg and prod.uom_id == uom_kg:
            return round(float(grams) / 1000.0, 6)
        # If product UoM is Unit (1 spool = initial_net_grams), convert proportionally
        init_g = float(self.sudo().initial_net_grams or 1000.0)
        if init_g > 0.0 and prod.uom_id != uom_gram:
            try:
                if uom_gram:
                    return uom_gram._compute_quantity(float(grams), prod.uom_id)
            except Exception:
                return round(float(grams) / init_g, 6)
        return round(float(grams), 4)

    def action_open_spool(self, job_id=False):
        """Alias for action_activate enforcing stock authority, native lot stock, and > 0g weight."""
        return self.action_activate(job_id=job_id)

    def action_activate(self, job_id=False):
        """P6-01: Open/activate sealed spool consuming 0g; enforce >0g, native lot stock, and D-4/R-08 authority."""
        StockReq = self.env['alter3d.stock.request']
        Quant = self.env['stock.quant'].sudo()
        for spool in self:
            spool._assert_workshop_spool_actor()
            self.env.cr.execute(
                'SELECT state, remaining_grams, initial_net_grams FROM alter3d_filament_spool WHERE id = %s FOR UPDATE',
                (spool.id,),
            )
            row = self.env.cr.fetchone()
            if not row:
                raise ValidationError(_('Spool record not found.'))
            cur_state, rem_g, init_g = row[0], float(row[1] or 0.0), float(row[2] or 0.0)
            if cur_state in ('depleted', 'quarantined', 'scrapped') or rem_g <= 0.0 or init_g <= 0.0:
                raise ValidationError(_(
                    'Cannot activate spool %s: initial and remaining filament weights must be strictly greater than 0g '
                    'and spool must not be depleted, quarantined, or scrapped.'
                ) % spool.name)
            if cur_state == 'active':
                continue

            wh = spool.sudo().warehouse_id
            wh.alter3d_ensure_zones()
            open_loc = wh.alter3d_open_spools_loc_id or wh.lot_stock_id
            new_loc = wh.lot_stock_id
            needed_uom = spool._grams_to_product_uom_qty(rem_g)
            if needed_uom <= 0.0:
                raise ValidationError(_('Spool %s requires a positive stock quantity in product UoM.') % spool.name)

            avail_open = (
                float(Quant._get_available_quantity(spool.product_id.sudo(), open_loc, lot_id=spool.lot_id.sudo(), strict=True))
                if open_loc
                else 0.0
            )
            already_in_open = bool(
                open_loc
                and (
                    spool.sudo().location_id == open_loc
                    or (open_loc != new_loc and avail_open >= needed_uom - 1e-6)
                )
            )
            check_loc = open_loc if already_in_open else new_loc
            if not check_loc:
                raise ValidationError(_('Warehouse stock zone is missing on spool %s.') % spool.name)

            is_owner_actor = (
                self.env.uid == SUPERUSER_ID
                or self.env.user.has_group('alter3d_security.group_alter3d_owner')
            )
            raw_job = (
                job_id
                or spool.sudo().opened_for_job_id
                or self.env.context.get('job_id')
                or self.env.context.get('opened_for_job_id')
            )
            job_rec = False
            if raw_job:
                job_rec = (
                    raw_job.sudo()
                    if isinstance(raw_job, models.BaseModel)
                    else self.env['alter3d.print.job'].sudo().browse(int(raw_job))
                )
                if not job_rec.exists() or job_rec.company_id.id != spool.company_id.id:
                    raise AccessError(_('Print Job for opening spool %s must exist in the same company.') % spool.name)
                # RC17-M1: Row-lock the authorizing print job so concurrent spool-open calls serialize cleanly
                self.env.cr.execute(
                    'SELECT id FROM alter3d_print_job WHERE id = %s FOR UPDATE',
                    (job_rec.id,),
                )
                job_rec.invalidate_recordset()
                if job_rec.state not in ('design_approved', 'queued', 'printing'):
                    raise ValidationError(_(
                        'Print Job %(job)s is in state "%(state)s" and cannot authorize opening spool %(spool)s '
                        '(only design_approved, queued, or printing jobs are eligible).'
                    ) % {'job': job_rec.name, 'state': job_rec.state, 'spool': spool.name})
                job_mat = (job_rec.required_material or '').strip().upper()
                spool_mat = (spool.material_type or '').strip().upper()
                if not job_mat or not spool_mat or job_mat != spool_mat:
                    raise ValidationError(_(
                        'Material mismatch: Print Job %(job)s requires %(req_mat)s, but spool %(spool)s is %(sp_mat)s.'
                    ) % {'job': job_rec.name, 'req_mat': job_mat or 'UNSET', 'spool': spool.name, 'sp_mat': spool_mat or 'UNSET'})
                # SEC-R17 Nit 2: Operational Owners may open an extra sealed spool for a multi-spool job;
                # non-Owner staff are strictly limited to one unbound spool per active job.
                if not is_owner_actor:
                    if (
                        'allocated_spool_id' in job_rec._fields
                        and job_rec.allocated_spool_id
                        and job_rec.allocated_spool_id.id != spool.id
                    ):
                        raise ValidationError(_(
                            'Print Job %(job)s already has primary spool %(other)s allocated; opening an additional '
                            'sealed spool requires Operational Owner authority or an Owner-approved Stock Request.'
                        ) % {'job': job_rec.name, 'other': job_rec.allocated_spool_id.name})
                    existing_opened = self.sudo().search([
                        ('id', '!=', spool.id),
                        ('company_id', '=', spool.company_id.id),
                        ('opened_for_job_id', '=', job_rec.id),
                        ('state', 'not in', ('scrapped', 'quarantined')),
                    ], limit=1)
                    if existing_opened:
                        raise ValidationError(_(
                            'Print Job %(job)s already authorized spool %(other)s; opening an additional sealed spool '
                            'requires Operational Owner authority or an Owner-approved Stock Request.'
                        ) % {'job': job_rec.name, 'other': existing_opened.name})
                    existing_consumed = self.env['alter3d.filament.consumption'].sudo().search([
                        ('company_id', '=', spool.company_id.id),
                        ('job_id', '=', job_rec.id),
                        ('spool_id', '!=', spool.id),
                    ], limit=1)
                    if existing_consumed:
                        raise ValidationError(_(
                            'Print Job %(job)s already has allocated consumption on spool %(other)s; opening another '
                            'sealed spool requires Operational Owner authority or an Owner-approved Stock Request.'
                        ) % {'job': job_rec.name, 'other': existing_consumed.spool_id.name})
                    existing_attempt = self.env['alter3d.print.attempt'].sudo().search([
                        ('company_id', '=', spool.company_id.id),
                        ('job_id', '=', job_rec.id),
                        ('spool_id', '!=', False),
                        ('spool_id', '!=', spool.id),
                    ], limit=1)
                    if existing_attempt:
                        raise ValidationError(_(
                            'Print Job %(job)s already has spool %(other)s assigned on print attempt %(att)s; '
                            'opening an additional sealed spool requires Operational Owner authority or an Owner-approved Stock Request.'
                        ) % {'job': job_rec.name, 'other': existing_attempt.spool_id.name, 'att': existing_attempt.name})
                    if 'alter3d.printer.queue.slot' in self.env:
                        slot_model = self.env['alter3d.printer.queue.slot'].sudo()
                        if 'ams_slot_id' in slot_model._fields and 'job_id' in slot_model._fields:
                            existing_slot = slot_model.search([
                                ('company_id', '=', spool.company_id.id),
                                ('job_id', '=', job_rec.id),
                                ('state', '!=', 'cancelled'),
                                ('ams_slot_id.spool_id', '!=', False),
                                ('ams_slot_id.spool_id', '!=', spool.id),
                            ], limit=1)
                            if existing_slot:
                                raise ValidationError(_(
                                    'Print Job %(job)s already has spool %(other)s assigned via printer queue slot %(slot)s; '
                                    'opening an additional sealed spool requires Operational Owner authority or an Owner-approved Stock Request.'
                                ) % {
                                    'job': job_rec.name,
                                    'other': existing_slot.ams_slot_id.spool_id.name,
                                    'slot': existing_slot.name,
                                })
                if job_rec.is_food_contact and not spool.is_food_contact:
                    raise ValidationError(_(
                        'LEGAL-01: Food-contact Print Job %s cannot open non-food-certified spool %s.'
                    ) % (job_rec.name, spool.name))

            if not already_in_open:
                is_owner = is_owner_actor
                is_approved_request = bool(
                    self.env.context.get('alter3d_approved_stock_request')
                    and _is_stock_cursor_authorized(self.env)
                )
                if not (is_owner or is_approved_request or job_rec):
                    raise AccessError(_(
                        'R-08 / D-4: Opening sealed spool %s from Stock requires Operational Owner authority, '
                        'an Owner-approved Stock Request, or an approved/queued Print Job.'
                    ) % spool.name)

            avail = float(
                Quant._get_available_quantity(
                    spool.product_id.sudo(), check_loc, lot_id=spool.lot_id.sudo(), strict=True
                )
            )
            if avail < needed_uom - 1e-6:
                raise ValidationError(_(
                    'Insufficient native stock on lot %(lot)s in "%(loc)s" to activate spool %(spool)s '
                    '(available: %(avail).4f, required: %(req).4f %(uom)s).'
                ) % {
                    'lot': spool.lot_id.display_name,
                    'loc': check_loc.display_name,
                    'spool': spool.name,
                    'avail': avail,
                    'req': needed_uom,
                    'uom': spool.product_id.sudo().uom_id.display_name,
                })

            picking_id = False
            if not already_in_open and new_loc and open_loc and new_loc != open_loc:
                move_qty = min(avail, needed_uom) if avail < needed_uom else needed_uom
                job_ref_str = f'OPEN-{spool.name}-{job_rec.name}' if job_rec else f'OPEN-{spool.name}'
                picking = StockReq._post_authorized_production_move(
                    company=spool.company_id,
                    product=spool.product_id.sudo(),
                    qty=move_qty,
                    location_src=new_loc,
                    location_dest=open_loc,
                    lot=spool.lot_id.sudo(),
                    job_ref=job_ref_str,
                    job_id=job_rec.id if job_rec else 0,
                )
                picking_id = picking.id

            guarded_vals = {
                'state': 'active',
                'opened_at': spool.opened_at or fields.Datetime.now(),
                'location_id': open_loc.id if open_loc else spool.location_id.id,
                'activation_picking_id': picking_id or spool.activation_picking_id.id,
            }
            if job_rec and spool.sudo().opened_for_job_id != job_rec:
                guarded_vals['opened_for_job_id'] = job_rec.id
            spool._write_spool_guarded(guarded_vals, _token=_SPOOL_TOKEN)
            if job_rec:
                # Touch the locked job row so concurrent REPEATABLE READ callers waiting on FOR UPDATE serialize
                self.env.cr.execute(
                    "UPDATE alter3d_print_job SET write_date = NOW() AT TIME ZONE 'UTC' WHERE id = %s",
                    (job_rec.id,),
                )
            self.env['alter3d.audit.log'].log_event(
                company=spool.company_id,
                event_code='SPOOL_ACTIVATED',
                summary=f'Spool {spool.name} activated (0g consumed)',
                res_model=spool._name,
                res_id=spool.id,
                details={
                    'spool_ref': spool.name,
                    'remaining_grams': rem_g,
                    'lot_id': spool.lot_id.id,
                    'opened_for_job_id': job_rec.id if job_rec else False,
                    'activation_picking_id': picking_id,
                },
            )
        return True

    def action_remove_from_drybox(self):
        for spool in self:
            spool._assert_workshop_spool_actor()
            spool._write_spool_guarded(
                {
                    'in_drybox': False,
                    'ambient_exposed_since': fields.Datetime.now(),
                },
                _token=_SPOOL_TOKEN,
            )
        return True

    def action_return_to_drybox(self):
        for spool in self:
            spool._assert_workshop_spool_actor()
            spool._write_spool_guarded(
                {
                    'in_drybox': True,
                    'ambient_exposed_since': False,
                    'last_dried_at': fields.Datetime.now(),
                    'relative_humidity_pct': min(float(spool.relative_humidity_pct or 18.0), 20.0),
                },
                _token=_SPOOL_TOKEN,
            )
        return True

    def action_open_update_weight_wizard(self):
        """R-16: 1-Click Update Spool Weight button action."""
        self.ensure_one()
        self._assert_workshop_spool_actor()
        return {
            'name': _('Update Spool Weight'),
            'type': 'ir.actions.act_window',
            'res_model': 'alter3d.spool.weight.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_spool_id': self.id,
                'default_measured_weight_grams': self.gross_weight_grams,
            },
        }

    def action_consume_grams(
        self,
        grams,
        job=False,
        attempt=False,
        estimated_grams=None,
        is_waste=False,
        failure_tag=False,
        variance_reason=False,
        idempotency_key=False,
        slot_number=0,
    ):
        """Public permission-checked entry point delegating to atomic row-locked deduction."""
        self.ensure_one()
        self._assert_workshop_spool_actor()
        return self._consume_grams_atomic(
            grams=grams,
            job=job,
            attempt=attempt,
            estimated_grams=estimated_grams,
            is_waste=is_waste,
            failure_tag=failure_tag,
            variance_reason=variance_reason,
            idempotency_key=idempotency_key,
            slot_number=slot_number,
        )

    @api.private
    def _consume_grams_atomic(
        self,
        grams,
        job=False,
        attempt=False,
        estimated_grams=None,
        is_waste=False,
        failure_tag=False,
        variance_reason=False,
        idempotency_key=False,
        slot_number=0,
    ):
        """P6-03 & P6-05: Row-locked SELECT ... FOR UPDATE atomic deduction + R-16 tolerance + D-4 move."""
        self.ensure_one()
        deduct_g = round(float(grams or 0.0), 0)
        if deduct_g <= 0.0:
            raise ValidationError(_('Filament consumption must be strictly greater than 0g.'))

        Consumption = self.env['alter3d.filament.consumption'].sudo()
        if idempotency_key:
            existing = Consumption.search([
                ('company_id', '=', self.company_id.id),
                ('idempotency_key', '=', idempotency_key),
            ], limit=1)
            if existing:
                return existing

        # Acquire PostgreSQL row lock on the spool BEFORE checking balance (RC-7 concurrency safety)
        self.invalidate_recordset(['state', 'remaining_grams', 'consumed_grams', 'gross_weight_grams'])
        self.env.cr.execute(
            'SELECT state, remaining_grams, consumed_grams, tare_weight_grams, unit_cost_per_g '
            'FROM alter3d_filament_spool WHERE id = %s FOR UPDATE',
            (self.id,),
            log_exceptions=False,
        )
        row = self.env.cr.fetchone()
        if not row:
            raise ValidationError(_('Spool no longer exists.'))

        cur_state = row[0]
        cur_rem = round(float(row[1] or 0.0), 0)
        cur_tare = round(float(row[3] or 0.0), 0)
        cost_per_g = float(row[4] or 0.0)

        if cur_state != 'active' or cur_rem <= 0.0:
            raise ValidationError(_(
                'Spool %(spool)s cannot be consumed (state=%(state)s, remaining=%(rem).2fg). '
                'Activate an open spool with > 0g first.'
            ) % {'spool': self.name, 'state': cur_state, 'rem': cur_rem})

        # R-16: Auto-Purge Tolerance check (±15g or ±10%)
        within_tolerance = True
        est_g = float(estimated_grams) if estimated_grams is not None else 0.0
        if est_g > 0.0:
            allowed_delta = max(15.0, round(est_g * 0.10, 4))
            actual_delta = abs(deduct_g - est_g)
            within_tolerance = actual_delta <= (allowed_delta + 1e-6)
            if not within_tolerance and not (variance_reason and str(variance_reason).strip()):
                user = self.env.user
                is_privileged = (
                    self.env.su
                    or user.has_group('alter3d_security.group_alter3d_owner')
                    or user.has_group('alter3d_security.group_alter3d_manager')
                )
                if not is_privileged:
                    raise ValidationError(_(
                        'R-16: Measured consumption (%(act).2fg) differs from estimate (%(est).2fg) '
                        'by more than auto-purge tolerance (±15g or ±10%%). Provide a variance reason or Owner/Manager approval.'
                    ) % {'act': deduct_g, 'est': est_g})

        if deduct_g > cur_rem + 1e-6:
            raise ValidationError(_(
                'Insufficient filament on spool %(spool)s: requested %(req).2fg exceeds remaining %(rem).2fg.'
            ) % {'spool': self.name, 'req': deduct_g, 'rem': cur_rem})

        job_rec = job if isinstance(job, models.BaseModel) else (self.env['alter3d.print.job'].sudo().browse(int(job)) if job else False)
        att_rec = attempt if isinstance(attempt, models.BaseModel) else (self.env['alter3d.print.attempt'].sudo().browse(int(attempt)) if attempt else False)
        if att_rec and not job_rec:
            job_rec = att_rec.job_id

        if job_rec and job_rec.company_id.id != self.company_id.id:
            raise ValidationError(_('Cross-company filament consumption is forbidden.'))
        if job_rec and job_rec.is_food_contact and not self.is_food_contact:
            raise ValidationError(_(
                'LEGAL-01: Food-contact Print Job %s cannot consume non-food-certified filament spool %s.'
            ) % (job_rec.name, self.name))

        # Clamp floating-point epsilon when consuming exact remaining balance
        effective_deduct = min(deduct_g, cur_rem)
        new_rem = round(cur_rem - effective_deduct, 0)
        new_state = 'depleted' if new_rem <= 1e-6 else 'active'
        if new_state == 'depleted':
            new_rem = 0.0

        # Verify authoritative native lot stock in Open Spools BEFORE mutating remaining_grams
        wh = self.sudo().warehouse_id
        wh.alter3d_ensure_zones()
        open_loc = wh.alter3d_open_spools_loc_id or wh.lot_stock_id
        Quant = self.env['stock.quant'].sudo()
        StockReq = self.env['alter3d.stock.request']
        needed_uom = self._grams_to_product_uom_qty(effective_deduct)
        if needed_uom <= 0.0:
            raise ValidationError(_('Computed product stock quantity for filament consumption must be positive.'))

        avail_uom = float(
            Quant._get_available_quantity(
                self.product_id.sudo(), open_loc, lot_id=self.lot_id.sudo(), strict=True
            )
        )
        if avail_uom < needed_uom - 1e-6:
            raise ValidationError(_(
                'Insufficient native stock on lot %(lot)s in "%(loc)s" for spool %(spool)s '
                '(available: %(avail).4f, required: %(req).4f %(uom)s).'
            ) % {
                'lot': self.lot_id.display_name,
                'loc': open_loc.display_name,
                'spool': self.name,
                'avail': avail_uom,
                'req': needed_uom,
                'uom': self.product_id.sudo().uom_id.display_name,
            })

        self.env.cr.execute(
            'UPDATE alter3d_filament_spool '
            'SET remaining_grams = %s, '
            '    consumed_grams = ROUND((consumed_grams + %s)::numeric, 0), '
            '    gross_weight_grams = %s, '
            '    remaining_value_dzd = %s, '
            '    state = %s, '
            '    write_date = NOW(), '
            '    write_uid = %s '
            'WHERE id = %s AND remaining_grams >= %s '
            'RETURNING remaining_grams',
            (
                new_rem,
                effective_deduct,
                round(cur_tare + new_rem, 0),
                round(new_rem * cost_per_g, 2),
                new_state,
                self.env.uid,
                self.id,
                effective_deduct,
            ),
            log_exceptions=False,
        )
        updated = self.env.cr.fetchone()
        if not updated:
            raise ValidationError(_('Concurrent spool deduction conflict: insufficient remaining filament on %s.') % self.name)

        self.invalidate_recordset([
            'remaining_grams',
            'consumed_grams',
            'gross_weight_grams',
            'remaining_value_dzd',
            'state',
        ])

        if is_waste:
            sink_loc = self.env['stock.location'].sudo().search([
                ('company_id', '=', self.company_id.id),
                ('usage', '=', 'inventory'),
            ], limit=1) or self._get_or_create_production_sink_location()
        else:
            sink_loc = self._get_or_create_production_sink_location()
        move_qty = min(avail_uom, needed_uom) if avail_uom < needed_uom else needed_uom
        job_ref_str = job_rec.name if job_rec else f'SPOOL-USE-{self.name}'
        picking = StockReq._post_authorized_production_move(
            company=self.company_id,
            product=self.product_id.sudo(),
            qty=move_qty,
            location_src=open_loc,
            location_dest=sink_loc,
            lot=self.lot_id.sudo(),
            job_ref=job_ref_str,
            job_id=job_rec.id if job_rec else 0,
        )
        picking_id = picking.id

        # P6-06 & R-16: Immutable 0.01 DA rounded cost snapshot
        cost_snapshot = round(effective_deduct * cost_per_g, 2)
        cons = Consumption.create({
            'company_id': self.company_id.id,
            'spool_id': self.id,
            'lot_id': self.lot_id.id,
            'job_id': job_rec.id if job_rec else False,
            'attempt_id': att_rec.id if att_rec else False,
            'slot_number': int(slot_number or 0),
            'estimated_grams': round(est_g, 0),
            'consumed_grams': effective_deduct,
            'remaining_after_grams': new_rem,
            'within_purge_tolerance': within_tolerance,
            'is_waste': bool(is_waste),
            'failure_tag': failure_tag or (att_rec.failure_tag if att_rec and is_waste else False),
            'variance_reason': variance_reason or False,
            'idempotency_key': idempotency_key or False,
            'unit_cost_per_g_snapshot': cost_per_g,
            'cost_snapshot_dzd': cost_snapshot,
            'stock_picking_id': picking_id,
            'recorded_by': self.env.user.id,
        })

        # Roll up onto physical print attempt & print job profitability (P6-07)
        if att_rec:
            all_att_cons = Consumption.search([('attempt_id', '=', att_rec.id)])
            tot_g = round(sum(c.consumed_grams for c in all_att_cons), 0)
            wst_g = round(sum(c.consumed_grams for c in all_att_cons if c.is_waste), 0)
            tot_cost = round(sum(c.cost_snapshot_dzd for c in all_att_cons), 2)
            att_vals = {
                'actual_grams': tot_g,
                'waste_grams': wst_g,
                'material_cost_snapshot_dzd': tot_cost,
            }
            if is_waste and failure_tag and not att_rec.failure_tag:
                att_vals['failure_tag'] = failure_tag
            att_rec.sudo().write(att_vals)

        self.env['alter3d.audit.log'].log_event(
            company=self.company_id,
            event_code='FILAMENT_CONSUMED',
            summary=f'Consumed {effective_deduct:.2f}g from spool {self.name}',
            res_model=self._name,
            res_id=self.id,
            details={
                'spool_ref': self.name,
                'consumed_grams': effective_deduct,
                'remaining_grams': new_rem,
                'within_purge_tolerance': within_tolerance,
                'is_waste': bool(is_waste),
                'failure_tag': failure_tag or False,
                'stock_picking_id': picking_id,
            },
        )
        return cons

    @api.model
    @api.private
    def _find_compatible_spools(
        self,
        company,
        material_type,
        color_name=False,
        diameter_mm=1.75,
        required_grams=0.0,
        require_food_contact=False,
    ):
        """P6-02: Return compatible active open spools ordered lowest sufficient remaining grams first."""
        cid = company.id if isinstance(company, models.BaseModel) else int(company)
        domain = [
            ('company_id', '=', cid),
            ('state', '=', 'active'),
            ('material_type', '=', material_type),
            ('remaining_grams', '>', 0.0),
        ]
        if diameter_mm:
            domain.extend([
                ('diameter_mm', '>=', float(diameter_mm) - 0.05),
                ('diameter_mm', '<=', float(diameter_mm) + 0.05),
            ])
        if color_name:
            domain.append(('color_name', '=ilike', color_name.strip()))
        if require_food_contact:
            domain.append(('is_food_contact', '=', True))
        if required_grams and float(required_grams) > 0.0:
            domain.append(('remaining_grams', '>=', float(required_grams)))
        return self.search(domain, order='remaining_grams asc, opened_at asc, id asc')


class Alter3dFilamentConsumption(models.Model):
    """P6-03, P6-05, P6-06 append-only filament deduction & batch-cost snapshot ledger."""

    _name = 'alter3d.filament.consumption'
    _description = 'ALTER3D Filament Consumption Event'
    _inherit = ['alter3d.company.validator.mixin', 'alter3d.cost.privacy.mixin']
    _check_company_auto = True
    _order = 'id desc'

    _alter3d_cost_fields = frozenset({
        'unit_cost_per_g_snapshot',
        'cost_snapshot_dzd',
    })

    name = fields.Char(string='Event Ref', required=True, readonly=True, default='New')
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        readonly=True,
        index=True,
        ondelete='restrict',
    )
    currency_id = fields.Many2one(
        'res.currency',
        required=True,
        readonly=True,
        default=lambda self: self.env.company.currency_id or self.env.ref('base.DZD'),
    )
    spool_id = fields.Many2one(
        'alter3d.filament.spool',
        string='Filament Spool',
        required=True,
        readonly=True,
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    lot_id = fields.Many2one(
        'stock.lot',
        string='Lot / Batch',
        required=True,
        readonly=True,
        check_company=True,
        ondelete='restrict',
    )
    job_id = fields.Many2one(
        'alter3d.print.job',
        string='Print Job',
        readonly=True,
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    attempt_id = fields.Many2one(
        'alter3d.print.attempt',
        string='Print Attempt',
        readonly=True,
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    slot_number = fields.Integer(string='AMS Slot #', default=0, readonly=True)
    estimated_grams = fields.Float(string='Estimated (g)', digits=(12, 0), readonly=True)
    consumed_grams = fields.Float(string='Consumed (g)', digits=(12, 0), required=True, readonly=True)
    remaining_after_grams = fields.Float(string='Remaining After (g)', digits=(12, 0), readonly=True)
    within_purge_tolerance = fields.Boolean(string='Within R-16 Purge Tolerance', default=True, readonly=True)
    is_waste = fields.Boolean(string='Failed / Waste Print', default=False, readonly=True)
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
        readonly=True,
    )
    variance_reason = fields.Char(string='Variance / Waste Note', readonly=True)
    idempotency_key = fields.Char(string='Idempotency Key', readonly=True, index=True, copy=False)

    # P6-06: Historical batch cost snapshot (immutable even if product standard_price changes later!)
    unit_cost_per_g_snapshot = fields.Float(
        string='Snapshot Unit Cost (DA/g)',
        digits=(12, 4),
        readonly=True,
        groups=COST_GROUPS_CSV,
    )
    cost_snapshot_dzd = fields.Monetary(
        string='Snapshot Material Cost (DA)',
        currency_field='currency_id',
        readonly=True,
        groups=COST_GROUPS_CSV,
    )
    stock_picking_id = fields.Many2one(
        'stock.picking',
        string='D-4 Stock Move',
        readonly=True,
        check_company=True,
    )
    recorded_by = fields.Many2one('res.users', string='Recorded By', readonly=True, check_company=True)
    recorded_at = fields.Datetime(string='Recorded At', required=True, default=fields.Datetime.now, readonly=True)

    _consumed_positive = models.Constraint(
        'CHECK (consumed_grams > 0)',
        'Consumed filament grams must be strictly positive.',
    )
    _company_idem_uniq = models.Constraint(
        'UNIQUE (company_id, idempotency_key)',
        'Filament consumption idempotency key must be unique per company.',
    )

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            raise AccessError(_('Filament consumption records can only be created through spool consumption actions.'))
        seq = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = seq.next_by_code('alter3d.filament.consumption') or 'FCON/NEW'
        return super().create(vals_list)

    def write(self, vals):
        raise AccessError(_('Filament consumption ledger entries and cost snapshots are strictly immutable (P6-06).'))

    def unlink(self):
        raise AccessError(_('Filament consumption ledger entries are append-only and cannot be deleted.'))


class Alter3dStockRequestFilament(models.Model):
    """Link 2-Step Stock Requests (request_type='open_spool') directly to physical filament spools."""

    _inherit = 'alter3d.stock.request'

    spool_id = fields.Many2one(
        'alter3d.filament.spool',
        string='Filament Spool',
        check_company=True,
        ondelete='restrict',
    )

    @api.model_create_multi
    def create(self, vals_list):
        prepared = []
        for vals in vals_list:
            v = dict(vals)
            if v.get('request_type') == 'open_spool' and v.get('spool_id') and not v.get('line_ids'):
                spool = self.env['alter3d.filament.spool'].sudo().browse(int(v['spool_id']))
                if spool.exists():
                    v.setdefault('company_id', spool.company_id.id)
                    v.setdefault('warehouse_id', spool.warehouse_id.id)
                    qty = spool._grams_to_product_uom_qty(max(0.0, float(spool.remaining_grams or 0.0)))
                    if qty > 0.0:
                        v['line_ids'] = [Command.create({
                            'product_id': spool.product_id.id,
                            'lot_id': spool.lot_id.id,
                            'counted_qty': qty,
                        })]
            prepared.append(v)
        return super().create(prepared)

    def action_submit(self):
        for rec in self:
            if rec.request_type == 'open_spool' and rec.spool_id and not rec.line_ids and rec.state == 'draft':
                spool = rec.spool_id.sudo()
                qty = spool._grams_to_product_uom_qty(max(0.0, float(spool.remaining_grams or 0.0)))
                if qty <= 0.0 or float(spool.initial_net_grams or 0.0) <= 0.0:
                    raise ValidationError(_('Spool %s must have initial and remaining weight strictly greater than 0g.') % spool.name)
                rec.write({
                    'line_ids': [Command.create({
                        'product_id': spool.product_id.id,
                        'lot_id': spool.lot_id.id,
                        'counted_qty': qty,
                    })],
                })
        return super().action_submit()
