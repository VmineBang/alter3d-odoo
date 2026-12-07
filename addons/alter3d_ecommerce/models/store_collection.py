import re

from odoo import Command, SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


_SLUG_RE = re.compile(r'^[a-z0-9]+(?:-[a-z0-9]+)*$')

SMART_CATALOG_TYPE_SELECTION = [
    ('print_service', '3D Printed Part / Custom Print'),
    ('mold_silicone', 'Silicone / Mold & Tooling'),
    ('filament', 'Filament Spool / Pellet'),
    ('printer', '3D Printer / Machine'),
    ('spare_part', 'Spare Part / Nozzle / Build Plate'),
    ('candle', 'Candle / Wax & Fragrance'),
    ('resale', 'General Resale Item'),
    ('service', 'Service'),
]


class Alter3dStoreCollection(models.Model):
    """P20-02: Smart & manual company-scoped storefront product collections with SEO metadata."""

    _name = 'alter3d.store.collection'
    _description = 'ALTER3D Storefront Product Collection'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'sequence asc, name asc, id asc'

    _alter3d_company_excluded_fields = frozenset({
        'company_id',
        'create_uid',
        'write_uid',
        'message_ids',
        'message_follower_ids',
        'message_partner_ids',
        'message_main_attachment_id',
        'activity_ids',
        'website_message_ids',
        'rating_ids',
    })

    sequence = fields.Integer(string='Order', default=10)
    name = fields.Char(string='Collection Name', required=True, tracking=True)
    slug = fields.Char(string='URL Slug', required=True, index=True, tracking=True)
    active = fields.Boolean(string='Active', default=True)
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    storefront_id = fields.Many2one(
        'alter3d.storefront',
        string='Storefront',
        check_company=True,
        index=True,
        ondelete='set null',
    )
    collection_type = fields.Selection(
        selection=[
            ('manual', 'Manual Curated'),
            ('smart', 'Smart Rule-Based'),
        ],
        string='Collection Mode',
        required=True,
        default='manual',
        tracking=True,
    )
    smart_catalog_type = fields.Selection(
        selection=SMART_CATALOG_TYPE_SELECTION,
        string='Smart Filter: Item Type',
    )
    smart_only_web_ready = fields.Boolean(
        string='Smart Filter: Only Web-Publish Ready',
        default=True,
    )
    smart_min_price_dzd = fields.Float(string='Smart Min Price (DA)', digits=(12, 2), default=0.0)
    smart_max_price_dzd = fields.Float(string='Smart Max Price (DA, 0=No Cap)', digits=(12, 2), default=0.0)

    is_published = fields.Boolean(string='Published on Storefront', default=False, index=True, tracking=True)
    product_tmpl_ids = fields.Many2many(
        'product.template',
        relation='alter3d_store_collection_product_rel',
        column1='collection_id',
        column2='product_tmpl_id',
        string='Products in Collection',
        check_company=True,
    )
    product_count = fields.Integer(string='Products', compute='_compute_product_count')

    seo_title = fields.Char(string='SEO Meta Title')
    seo_description = fields.Text(string='SEO Meta Description')

    _company_slug_uniq = models.Constraint(
        'unique(company_id, slug)',
        'Collection slug must be unique per company.',
    )

    @api.depends('product_tmpl_ids')
    def _compute_product_count(self):
        for rec in self:
            rec.product_count = len(rec.product_tmpl_ids)

    @api.model
    @api.private
    def _assert_collection_editor(self, company_id):
        if not self.env.registry.ready or self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if not user or not user.active or company_id not in user.company_ids.ids or company_id not in self.env.companies.ids:
            raise AccessError(_('Cross-company store collection modification is forbidden.'))
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
            or user.has_group('alter3d_security.group_alter3d_sales')
        ):
            raise AccessError(_('Only Owner, Manager, or Sales may manage storefront collections.'))
        return True

    @api.constrains('slug', 'smart_min_price_dzd', 'smart_max_price_dzd')
    def _check_collection_rules(self):
        for rec in self.sudo():
            slug = (rec.slug or '').strip().lower()
            if not _SLUG_RE.match(slug):
                raise ValidationError(_('Collection slug must use lowercase letters, digits, and hyphens only.'))
            if rec.smart_min_price_dzd < 0.0 or rec.smart_max_price_dzd < 0.0:
                raise ValidationError(_('Smart collection price bounds cannot be negative.'))
            if rec.smart_max_price_dzd > 0.0 and rec.smart_max_price_dzd < rec.smart_min_price_dzd:
                raise ValidationError(_('Smart collection Max Price must be >= Min Price.'))

    @api.model_create_multi
    def create(self, vals_list):
        prepared = []
        for vals in vals_list:
            v = dict(vals)
            cid = int(v.get('company_id') or self.env.company.id)
            self._assert_collection_editor(cid)
            if v.get('slug'):
                v['slug'] = str(v['slug']).strip().lower()
            prepared.append(v)
        with self.env.cr.savepoint():
            return super().create(prepared)

    def write(self, vals):
        wvals = dict(vals)
        if wvals.get('slug'):
            wvals['slug'] = str(wvals['slug']).strip().lower()
        for rec in self:
            cid = int(wvals.get('company_id') or rec.company_id.id)
            self._assert_collection_editor(cid)
        with self.env.cr.savepoint():
            return super().write(wvals)

    def unlink(self):
        for rec in self:
            self._assert_collection_editor(rec.company_id.id)
        return super().unlink()

    def action_refresh_smart_products(self):
        """Evaluate smart collection rules strictly within the owning company."""
        Template = self.env['product.template'].sudo()
        for rec in self:
            self._assert_collection_editor(rec.company_id.id)
            if rec.collection_type != 'smart':
                raise ValidationError(_('Collection "%s" is Manual; switch to Smart mode to auto-refresh products.') % rec.name)
            domain = [
                ('company_id', '=', rec.company_id.id),
                ('active', '=', True),
                ('sale_ok', '=', True),
            ]
            if rec.smart_only_web_ready:
                domain.append(('alter3d_web_publish_ready', '=', True))
            if rec.smart_catalog_type:
                domain.append(('alter3d_catalog_type', '=', rec.smart_catalog_type))
            if rec.smart_min_price_dzd > 0.0:
                domain.append(('list_price', '>=', rec.smart_min_price_dzd))
            if rec.smart_max_price_dzd > 0.0:
                domain.append(('list_price', '<=', rec.smart_max_price_dzd))
            matched = Template.search(domain, order='id asc')
            rec.write({'product_tmpl_ids': [Command.set(matched.ids)]})
        return True

    def action_toggle_publish(self):
        for rec in self:
            self._assert_collection_editor(rec.company_id.id)
            rec.write({'is_published': not rec.is_published})
        return True
