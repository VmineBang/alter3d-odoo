from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


XPRINTER_PRESET_SELECTION = [
    ('xprinter_90x50', 'Xprinter — Part Label 90 × 50 mm (Brand Default)'),
    ('xprinter_60x40', 'Xprinter — Standard Sticker 60 × 40 mm'),
    ('xprinter_50x30', 'Xprinter — Compact Barcode 50 × 30 mm'),
    ('xprinter_80x50', 'Xprinter — Wide Workshop Label 80 × 50 mm'),
    ('xprinter_100x150', 'Xprinter — Shipping Bordereau 100 × 150 mm'),
    ('custom', 'Xprinter — Custom Roll Dimensions (mm)'),
]

XPRINTER_PRESET_DIMS = {
    'xprinter_90x50': (90.0, 50.0),
    'xprinter_60x40': (60.0, 40.0),
    'xprinter_50x30': (50.0, 30.0),
    'xprinter_80x50': (80.0, 50.0),
    'xprinter_100x150': (100.0, 150.0),
}


class Alter3dPrinterCalibration(models.Model):
    """Adjustable Xprinter Thermal Label & Brother/Epson A4/A6 Sheet Calibration per Company."""

    _name = 'alter3d.printer.calibration'
    _description = 'ALTER3D Printer & Label Size Calibration (Xprinter / Brother / Epson)'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'company_id asc, id desc'

    name = fields.Char(
        string='Calibration Profile',
        required=True,
        default='Workshop Xprinter & Brother/Epson Calibration',
        tracking=True,
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    is_active_default = fields.Boolean(string='Active Company Profile', default=True, tracking=True)

    # Xprinter Thermal Roll Calibration
    thermal_printer_model = fields.Char(
        string='Thermal Printer Model',
        default='Xprinter Series (USB / LAN)',
        tracking=True,
    )
    thermal_preset = fields.Selection(
        selection=XPRINTER_PRESET_SELECTION,
        string='Xprinter Roll Size Preset',
        required=True,
        default='xprinter_90x50',
        tracking=True,
    )
    thermal_width_mm = fields.Float(string='Label Width (mm)', default=90.0, required=True, tracking=True)
    thermal_height_mm = fields.Float(string='Label Height (mm)', default=50.0, required=True, tracking=True)
    thermal_margin_top_mm = fields.Float(string='Thermal Top Offset (mm)', default=0.0, tracking=True)
    thermal_margin_left_mm = fields.Float(string='Thermal Left Offset (mm)', default=0.0, tracking=True)
    thermal_dpi = fields.Selection(
        selection=[
            ('203', '203 DPI (8 dots/mm — Standard Xprinter)'),
            ('300', '300 DPI (12 dots/mm — High-Res Xprinter)'),
        ],
        string='Thermal Head Resolution',
        required=True,
        default='203',
    )
    thermal_scale_pct = fields.Float(string='Label Scale (%)', default=100.0)

    # Brother / Epson A4 & A6 Sheet Printer Calibration
    sheet_printer_brand = fields.Selection(
        selection=[
            ('brother', 'Brother (Laser / Inkjet A4 & A6)'),
            ('epson', 'Epson (EcoTank / WorkForce A4 & A6)'),
            ('other', 'Other Standard A4 / A6 Printer'),
        ],
        string='A4 / A6 Sheet Printer Brand',
        required=True,
        default='brother',
        tracking=True,
    )
    sheet_printer_model = fields.Char(string='A4 / A6 Printer Model (Optional)', default='Brother / Epson Atelier')
    a4_borderless = fields.Boolean(
        string='Full-Bleed Zero Margin (0 mm)',
        default=True,
        help='Uncheck if your Brother/Epson printer clips outer 3-5mm borders so safe margins are applied.',
    )
    a4_margin_top_mm = fields.Float(string='A4 Top Margin (mm)', default=0.0)
    a4_margin_bottom_mm = fields.Float(string='A4 Bottom Margin (mm)', default=0.0)
    a4_margin_left_mm = fields.Float(string='A4 Left Margin (mm)', default=0.0)
    a4_margin_right_mm = fields.Float(string='A4 Right Margin (mm)', default=0.0)
    a4_scale_pct = fields.Float(string='A4 Scale (%)', default=100.0)

    a6_margin_top_mm = fields.Float(string='A6 Top Margin (mm)', default=0.0)
    a6_margin_bottom_mm = fields.Float(string='A6 Bottom Margin (mm)', default=0.0)
    a6_margin_left_mm = fields.Float(string='A6 Left Margin (mm)', default=0.0)
    a6_margin_right_mm = fields.Float(string='A6 Right Margin (mm)', default=0.0)
    a6_scale_pct = fields.Float(string='A6 Scale (%)', default=100.0)
    last_applied_at = fields.Datetime(string='Last Applied to Paper Formats', readonly=True, copy=False)

    @api.onchange('thermal_preset')
    def _onchange_thermal_preset(self):
        for rec in self:
            dims = XPRINTER_PRESET_DIMS.get(rec.thermal_preset)
            if dims:
                rec.thermal_width_mm, rec.thermal_height_mm = dims

    @api.onchange('a4_borderless')
    def _onchange_a4_borderless(self):
        for rec in self:
            if rec.a4_borderless:
                rec.a4_margin_top_mm = 0.0
                rec.a4_margin_bottom_mm = 0.0
                rec.a4_margin_left_mm = 0.0
                rec.a4_margin_right_mm = 0.0
            elif not any((rec.a4_margin_top_mm, rec.a4_margin_bottom_mm, rec.a4_margin_left_mm, rec.a4_margin_right_mm)):
                rec.a4_margin_top_mm = 4.0
                rec.a4_margin_bottom_mm = 4.0
                rec.a4_margin_left_mm = 4.0
                rec.a4_margin_right_mm = 4.0

    @api.constrains('thermal_width_mm', 'thermal_height_mm', 'thermal_scale_pct', 'a4_scale_pct', 'a6_scale_pct')
    def _check_dimensions_bounds(self):
        for rec in self:
            if not (20.0 <= rec.thermal_width_mm <= 220.0) or not (15.0 <= rec.thermal_height_mm <= 300.0):
                raise ValidationError(_('Xprinter label dimensions must be between 20x15 mm and 220x300 mm.'))
            for scale_val in (rec.thermal_scale_pct, rec.a4_scale_pct, rec.a6_scale_pct):
                if not (50.0 <= scale_val <= 150.0):
                    raise ValidationError(_('Printer scale percentage must be between 50% and 150%.'))
            for margin_val in (
                rec.thermal_margin_top_mm,
                rec.thermal_margin_left_mm,
                rec.a4_margin_top_mm,
                rec.a4_margin_bottom_mm,
                rec.a4_margin_left_mm,
                rec.a4_margin_right_mm,
                rec.a6_margin_top_mm,
                rec.a6_margin_bottom_mm,
                rec.a6_margin_left_mm,
                rec.a6_margin_right_mm,
            ):
                if margin_val < 0.0 or margin_val > 30.0:
                    raise ValidationError(_('Printer margin offsets must be between 0 mm and 30 mm.'))

    @api.model
    @api.private
    def _assert_calibration_editor(self, company):
        if self.env.su:
            return True
        user = self.env.user
        if not user or not user.active:
            raise AccessError(_('Active user session required.'))
        if company.id not in user.company_ids.ids or company.id not in self.env.companies.ids:
            raise AccessError(_('Cross-company printer calibration modification is forbidden.'))
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        ):
            raise AccessError(_('Only Operational Owners or Managers may modify printer calibration profiles.'))
        return True

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.registry.ready and not self.env.su:
            for vals in vals_list:
                cid = vals.get('company_id') or self.env.company.id
                self._assert_calibration_editor(self.env['res.company'].browse(cid))
        return super().create(vals_list)

    def write(self, vals):
        if self.env.registry.ready and not self.env.su:
            for rec in self:
                self._assert_calibration_editor(rec.company_id)
        return super().write(vals)

    def unlink(self):
        if self.env.registry.ready and not self.env.su:
            for rec in self:
                self._assert_calibration_editor(rec.company_id)
        return super().unlink()

    def action_apply_calibration(self):
        """Apply Xprinter label dimensions & Brother/Epson A4/A6 margins directly to Odoo paperformats."""
        for rec in self:
            self._assert_calibration_editor(rec.company_id)
            if rec.company_id.active:
                lbl_pf = self.env.ref('alter3d_documents.paperformat_alter3d_part_label_90x50', raise_if_not_found=False)
                if lbl_pf:
                    lbl_pf.sudo().write({
                        'page_width': rec.thermal_width_mm,
                        'page_height': rec.thermal_height_mm,
                        'margin_top': rec.thermal_margin_top_mm,
                        'margin_left': rec.thermal_margin_left_mm,
                        'margin_bottom': 0.0,
                        'margin_right': 0.0,
                        'disable_shrinking': True,
                    })

                for a4_xmlid in (
                    'alter3d_documents.paperformat_alter3d_brand_a4_svg',
                    'alter3d_sales.paperformat_alter3d_sales_brand_a4_svg',
                ):
                    pf = self.env.ref(a4_xmlid, raise_if_not_found=False)
                    if pf:
                        pf.sudo().write({
                            'margin_top': 0.0 if rec.a4_borderless else rec.a4_margin_top_mm,
                            'margin_bottom': 0.0 if rec.a4_borderless else rec.a4_margin_bottom_mm,
                            'margin_left': 0.0 if rec.a4_borderless else rec.a4_margin_left_mm,
                            'margin_right': 0.0 if rec.a4_borderless else rec.a4_margin_right_mm,
                            'disable_shrinking': True,
                        })

                a6_pf = self.env.ref('alter3d_sales.paperformat_alter3d_a6', raise_if_not_found=False)
                if a6_pf:
                    a6_pf.sudo().write({
                        'margin_top': rec.a6_margin_top_mm,
                        'margin_bottom': rec.a6_margin_bottom_mm,
                        'margin_left': rec.a6_margin_left_mm,
                        'margin_right': rec.a6_margin_right_mm,
                        'disable_shrinking': True,
                    })

            super(Alter3dPrinterCalibration, rec.sudo()).write({'last_applied_at': fields.Datetime.now()})
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='PRINTER_CALIBRATION_APPLIED',
                summary=(
                    f'Applied printer calibration ({rec.thermal_width_mm}x{rec.thermal_height_mm}mm Xprinter '
                    f'@{rec.thermal_scale_pct:.0f}%, {rec.sheet_printer_brand} A4 @{rec.a4_scale_pct:.0f}% / A6 @{rec.a6_scale_pct:.0f}%)'
                ),
                res_model=rec._name,
                res_id=rec.id,
            )
        return True

    @api.model
    @api.private
    def _get_company_scale_pct(self, company, target='a4'):
        if not company:
            return 100.0
        prof = self.sudo().search([
            ('company_id', '=', company.id),
            ('is_active_default', '=', True),
        ], order='id desc', limit=1)
        if not prof:
            return 100.0
        if target == 'thermal':
            return float(prof.thermal_scale_pct or 100.0)
        if target == 'a6':
            return float(prof.a6_scale_pct or 100.0)
        return float(prof.a4_scale_pct or 100.0)

    @api.model
    @api.private
    def _get_company_label_size_mm(self, company, fallback=(90.0, 50.0)):
        if not company:
            return fallback
        prof = self.sudo().search([
            ('company_id', '=', company.id),
            ('is_active_default', '=', True),
        ], order='id desc', limit=1)
        if prof:
            return (float(prof.thermal_width_mm or fallback[0]), float(prof.thermal_height_mm or fallback[1]))
        return fallback

    @api.model
    @api.private
    def _get_or_create_company_calibration(self, company):
        existing = self.sudo().search([('company_id', '=', company.id)], order='id asc', limit=1)
        if existing:
            return existing
        return self.sudo().create({
            'name': f'{company.name} — Xprinter & Brother/Epson Calibration',
            'company_id': company.id,
            'is_active_default': True,
            'thermal_preset': 'xprinter_90x50',
            'thermal_width_mm': 90.0,
            'thermal_height_mm': 50.0,
            'sheet_printer_brand': 'brother',
            'a4_borderless': True,
        })

    @api.model
    def _bootstrap_default_calibrations(self):
        companies = self.env['res.company'].sudo().with_context(active_test=False).search([])
        for co in companies:
            self._get_or_create_company_calibration(co)
        return True
