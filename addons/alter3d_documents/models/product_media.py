import re

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


_SAFE_VIDEO_URL_RE = re.compile(r'^https?://[^\s<>"\']+$', re.IGNORECASE)
_PUBLISH_TOKEN = object()


class Alter3dProductMedia(models.Model):
    """PRODUCT-MEDIA-01: 1 cover + unlimited ordered product gallery images & videos."""

    _name = 'alter3d.product.media'
    _description = 'ALTER3D Product Gallery Photo & Video'
    _inherit = ['alter3d.workshop.company.guard.mixin', 'alter3d.company.validator.mixin', 'mail.thread']
    _check_company_auto = True
    _order = 'product_tmpl_id asc, is_cover desc, sequence asc, id asc'

    name = fields.Char(string='Media Title / Caption', required=True)
    sequence = fields.Integer(string='Order', default=10, required=True)
    product_tmpl_id = fields.Many2one(
        'product.template',
        string='Product Template',
        required=True,
        index=True,
        check_company=True,
        ondelete='cascade',
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        related='product_tmpl_id.company_id',
        store=True,
        readonly=True,
        index=True,
    )
    product_variant_id = fields.Many2one(
        'product.product',
        string='Specific Variant (Optional)',
        check_company=True,
        domain="[('product_tmpl_id', '=', product_tmpl_id)]",
        ondelete='cascade',
    )
    media_type = fields.Selection(
        selection=[
            ('image', 'Photo / Image'),
            ('video', 'Video Link (URL)'),
        ],
        string='Media Type',
        required=True,
        default='image',
    )
    is_cover = fields.Boolean(string='Main Cover Photo', default=False, tracking=True)
    image_1920 = fields.Image(string='Image (1920px)', max_width=1920, max_height=1920)
    video_url = fields.Char(string='Video URL (HTTPS)')
    alt_text = fields.Char(string='Alt / SEO Description')
    file_asset_id = fields.Many2one(
        'alter3d.file.asset',
        string='Linked Vault Asset',
        check_company=True,
        ondelete='set null',
    )
    active = fields.Boolean(default=True)

    @api.constrains('product_tmpl_id', 'product_variant_id', 'media_type', 'image_1920', 'video_url', 'file_asset_id')
    def _check_media_rules(self):
        for rec in self:
            if rec.product_variant_id and rec.product_variant_id.product_tmpl_id != rec.product_tmpl_id:
                raise ValidationError(_('PRODUCT-MEDIA-01: Selected variant must belong to the same product template.'))
            if rec.media_type == 'image' and not (rec.image_1920 or rec.file_asset_id):
                raise ValidationError(_('PRODUCT-MEDIA-01: Image gallery items require an uploaded image or Vault asset.'))
            if rec.media_type == 'video':
                url = (rec.video_url or '').strip()
                if not url or not _SAFE_VIDEO_URL_RE.match(url):
                    raise ValidationError(_('PRODUCT-MEDIA-01: Video items require a valid http(s):// video URL.'))
                if rec.is_cover:
                    raise ValidationError(_('PRODUCT-MEDIA-01: Only an image item may be set as the main product cover.'))

    @api.private
    def _enforce_single_cover_and_sync(self):
        """Ensure at most 1 cover per template/variant target and sync to product_tmpl_id.image_1920."""
        for rec in self.sudo().filtered('is_cover'):
            others = self.sudo().search([
                ('product_tmpl_id', '=', rec.product_tmpl_id.id),
                ('product_variant_id', '=', rec.product_variant_id.id if rec.product_variant_id else False),
                ('is_cover', '=', True),
                ('id', '!=', rec.id),
            ])
            if others:
                others.write({'is_cover': False})
            if rec.image_1920:
                if rec.product_variant_id:
                    rec.product_variant_id.sudo().write({'image_variant_1920': rec.image_1920})
                else:
                    rec.product_tmpl_id.sudo().write({'image_1920': rec.image_1920})

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._enforce_single_cover_and_sync()
        return records

    def write(self, vals):
        res = super().write(vals)
        if any(k in vals for k in ('is_cover', 'image_1920', 'product_variant_id')):
            self._enforce_single_cover_and_sync()
        return res


class ProductTemplateMedia(models.Model):
    """PRODUCT-MEDIA-01: Ordered multi-photo/video gallery and Wave 4 web-publish readiness flag."""

    _inherit = 'product.template'

    alter3d_media_ids = fields.One2many(
        'alter3d.product.media',
        'product_tmpl_id',
        string='Product Media Gallery (Photos & Videos)',
        copy=False,
    )
    alter3d_media_count = fields.Integer(string='Gallery Media Count', compute='_compute_alter3d_media_counts')
    alter3d_video_count = fields.Integer(string='Gallery Videos', compute='_compute_alter3d_media_counts')
    alter3d_web_publish_ready = fields.Boolean(
        string='Ready for 1-Click Web Publish',
        default=False,
        readonly=True,
        copy=False,
        tracking=True,
    )
    alter3d_web_published_at = fields.Datetime(string='Marked Web-Ready At', readonly=True, copy=False)

    @api.depends('alter3d_media_ids', 'alter3d_media_ids.media_type', 'alter3d_media_ids.active')
    def _compute_alter3d_media_counts(self):
        for tmpl in self:
            items = tmpl.sudo().alter3d_media_ids.filtered('active')
            tmpl.alter3d_media_count = len(items)
            tmpl.alter3d_video_count = len(items.filtered(lambda m: m.media_type == 'video'))

    @api.private
    def _write_publish_flag_guarded(self, vals, _token=None):
        if _token is not _PUBLISH_TOKEN:
            raise AccessError(_('RC-2: Direct modification of web publish readiness is forbidden.'))
        return super(ProductTemplateMedia, self.sudo()).write(vals)

    def write(self, vals):
        if {'alter3d_web_publish_ready', 'alter3d_web_published_at'} & set(vals) and not self.env.su:
            raise AccessError(_('Use the Toggle Web Publish Ready action (Owner/Manager) instead of direct write.'))
        return super().write(vals)

    def action_toggle_web_publish_ready(self):
        """PRODUCT-MEDIA-01: Toggle 1-click Wave 4 storefront publish readiness (Owner/Manager)."""
        user = self.env.user
        if not self.env.su and not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        ):
            raise AccessError(_('Only Operational Owners or Managers may mark products Web Publish Ready.'))
        for tmpl in self:
            if not self.env.su and tmpl.company_id.id not in self.env.companies.ids:
                raise AccessError(_('Cross-company product publish update is forbidden.'))
            new_ready = not tmpl.alter3d_web_publish_ready
            if new_ready and not (tmpl.image_1920 or tmpl.sudo().alter3d_media_ids.filtered('active')):
                raise ValidationError(_(
                    'PRODUCT-MEDIA-01: Add a cover photo or at least one gallery media item before marking Web Publish Ready.'
                ))
            tmpl._write_publish_flag_guarded(
                {
                    'alter3d_web_publish_ready': new_ready,
                    'alter3d_web_published_at': fields.Datetime.now() if new_ready else False,
                },
                _token=_PUBLISH_TOKEN,
            )
        return True
