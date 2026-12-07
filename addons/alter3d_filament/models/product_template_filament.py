from odoo import api, fields, models

from .filament_brand_catalog import (
    FILAMENT_BRAND_SELECTION,
    FILAMENT_BRAND_URLS,
    normalize_filament_hex,
    render_filament_spool_png_b64,
)
from .filament_spool import FILAMENT_FINISH_SELECTION, FILAMENT_MATERIAL_SELECTION


_PHOTO_TRIGGER_FIELDS = (
    'is_alter3d_filament',
    'filament_brand',
    'filament_material',
    'filament_color_hex',
    'filament_finish',
    'filament_image_auto',
)


class ProductTemplateFilament(models.Model):
    _inherit = 'product.template'

    is_alter3d_filament = fields.Boolean(
        string='Is 3D Filament',
        default=False,
        index=True,
        tracking=True,
    )
    filament_brand = fields.Selection(
        selection=FILAMENT_BRAND_SELECTION,
        string='Brand',
        default='generic_local',
        index=True,
        tracking=True,
    )
    filament_material = fields.Selection(
        selection=FILAMENT_MATERIAL_SELECTION,
        string='Filament Material',
        default='PLA',
    )
    filament_color_name = fields.Char(string='Filament Color', default='Black')
    filament_color_hex = fields.Char(string='Filament Color Hex', default='#222222')
    filament_finish = fields.Selection(
        selection=FILAMENT_FINISH_SELECTION,
        string='Filament Finish',
        default='matte',
    )
    filament_official_url = fields.Char(
        string='Official Brand Page',
        compute='_compute_filament_official_url',
    )
    filament_image_auto = fields.Boolean(
        string='Auto Spool Photo',
        default=True,
    )

    @api.depends('filament_brand')
    def _compute_filament_official_url(self):
        for rec in self:
            rec.filament_official_url = FILAMENT_BRAND_URLS.get(rec.filament_brand or '', '')

    @api.onchange('alter3d_catalog_type')
    def _onchange_alter3d_catalog_type_filament(self):
        for rec in self:
            if getattr(rec, 'alter3d_catalog_type', False) == 'filament':
                rec.is_alter3d_filament = True

    @api.private
    def _regenerate_filament_template_photo(self):
        for rec in self:
            if not rec.is_alter3d_filament or not rec.filament_image_auto:
                continue
            hex_col = normalize_filament_hex(rec.filament_color_hex or '#222222')
            img_b64 = render_filament_spool_png_b64(
                rec.filament_brand or 'generic_local',
                hex_col,
                finish=rec.filament_finish or 'matte',
                material=rec.filament_material or 'PLA',
            )
            super(ProductTemplateFilament, rec.with_context(skip_filament_photo_sync=True)).write({
                'image_1920': img_b64,
                'filament_color_hex': hex_col,
            })

    def action_regenerate_filament_photo(self):
        """Force-regenerate studio 3D spool photo from brand + color + finish."""
        for rec in self:
            rec.with_context(skip_filament_photo_sync=True).write({
                'is_alter3d_filament': True,
                'filament_image_auto': True,
            })
            rec._regenerate_filament_template_photo()
        return True

    @api.model_create_multi
    def create(self, vals_list):
        prepared = []
        for vals in vals_list:
            v = dict(vals)
            if v.get('alter3d_catalog_type') == 'filament' and 'is_alter3d_filament' not in v:
                v['is_alter3d_filament'] = True
            if v.get('image_1920') and 'filament_image_auto' not in v:
                v['filament_image_auto'] = False
            if v.get('is_alter3d_filament') and not v.get('image_1920') and v.get('filament_image_auto', True):
                hex_col = normalize_filament_hex(v.get('filament_color_hex') or '#222222')
                v['filament_color_hex'] = hex_col
                v['image_1920'] = render_filament_spool_png_b64(
                    v.get('filament_brand') or 'generic_local',
                    hex_col,
                    finish=v.get('filament_finish') or 'matte',
                    material=v.get('filament_material') or 'PLA',
                )
            prepared.append(v)
        return super().create(prepared)

    def write(self, vals):
        if self.env.context.get('skip_filament_photo_sync'):
            return super().write(vals)
        vals_copy = dict(vals)
        if 'image_1920' in vals_copy and vals_copy.get('image_1920') and 'filament_image_auto' not in vals_copy:
            vals_copy['filament_image_auto'] = False
        res = super().write(vals_copy)
        if any(k in vals_copy for k in _PHOTO_TRIGGER_FIELDS) and 'image_1920' not in vals_copy:
            self.filtered(lambda r: r.is_alter3d_filament and r.filament_image_auto)._regenerate_filament_template_photo()
        return res
