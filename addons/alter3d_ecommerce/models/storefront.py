from datetime import timedelta, timezone
import re

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from odoo.addons.alter3d_shipping.models.courier_account import COURIER_CODE_SELECTION


_HEX_COLOR_RE = re.compile(r'^#[0-9A-Fa-f]{6}$')
_SLUG_RE = re.compile(r'^[a-z0-9]+(?:-[a-z0-9]+)*$')
_DOMAIN_RE = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9.-]{1,252}[a-zA-Z0-9]$')

BRAND_PROFILE_SELECTION = [
    ('alter_studio', 'Alter 3D Print (01-Cobalt Active)'),
    ('layl', 'Layl — ليل (Night & Wax On Hold)'),
]

BRAND_DEFAULTS = {
    'alter_studio': {
        'brand_theme_code': '01-cobalt',
        'primary_color_hex': '#166FFF',
        'secondary_color_hex': '#111318',
        'storefront_state': 'active',
        'domain_name': 'alter3dprint.com',
    },
    'layl': {
        'brand_theme_code': 'layl-night-wax',
        'primary_color_hex': '#221E1B',
        'secondary_color_hex': '#F6F0E6',
        'storefront_state': 'on_hold',
        'domain_name': 'layl.dz',
    },
}


class Alter3dStorefront(models.Model):
    """P20-01 / SHOPIFY-12-CONFIRMED: Dual-brand storefront config & 58-wilaya COD checkout preview."""

    _name = 'alter3d.storefront'
    _description = 'ALTER3D E-Commerce Storefront'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'is_default desc, sequence asc, id asc'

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

    sequence = fields.Integer(string='Sequence', default=10)
    name = fields.Char(string='Storefront Name', required=True, tracking=True)
    code = fields.Char(string='Storefront Code / Slug', required=True, index=True, tracking=True)
    active = fields.Boolean(string='Active', default=True, tracking=True)
    is_default = fields.Boolean(string='Default Company Storefront', default=False, tracking=True)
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

    # Dual-Brand Architecture: Alter 3D Print (01-cobalt #166FFF active) vs Layl (#221E1B on hold)
    brand_profile = fields.Selection(
        selection=BRAND_PROFILE_SELECTION,
        string='Brand Profile',
        required=True,
        default='alter_studio',
        index=True,
        tracking=True,
    )
    brand_theme_code = fields.Char(
        string='Brand Theme Token',
        required=True,
        default='01-cobalt',
        tracking=True,
    )
    primary_color_hex = fields.Char(
        string='Primary Brand Color (Hex)',
        required=True,
        default='#166FFF',
        tracking=True,
    )
    secondary_color_hex = fields.Char(
        string='Secondary / Accent Color (Hex)',
        required=True,
        default='#111318',
        tracking=True,
    )
    storefront_state = fields.Selection(
        selection=[
            ('active', 'Active (Live)'),
            ('on_hold', 'On Hold (Hidden / Staged)'),
            ('maintenance', 'Maintenance Mode'),
        ],
        string='Storefront Status',
        required=True,
        default='active',
        index=True,
        tracking=True,
    )
    domain_name = fields.Char(string='Storefront Domain', default='alter3dprint.com', tracking=True)
    default_lang = fields.Selection(
        selection=[
            ('fr', 'Français'),
            ('ar', 'العربية / Darja'),
            ('en', 'English'),
        ],
        string='Default Store Language',
        required=True,
        default='fr',
    )
    countdown_target_at = fields.Datetime(
        string='Launch Countdown Target (UTC)',
        default=lambda self: self._default_countdown_target_at(),
        tracking=True,
        help='Public pre-launch countdown target timestamp (defaults to one calendar month in Africa/Algiers).',
    )

    # SEO & OpenGraph Defaults
    seo_default_title = fields.Char(
        string='Default SEO Title',
        default='Alter 3D Print — Impression 3D & Pièces Sur Mesure en Algérie',
    )
    seo_default_description = fields.Text(
        string='Default SEO / OpenGraph Description',
        default='Impression 3D de précision, moules sur mesure et pièces techniques livrées vers les 58 wilayas.',
    )
    og_image_url = fields.Char(string='Default OpenGraph Image URL')

    # SHOPIFY-12-CONFIRMED Feature Toggles
    enable_drawer_cart = fields.Boolean(
        string='Fast Mobile Slide-Out Drawer Cart',
        default=True,
        tracking=True,
    )
    drawer_cart_show_upsells = fields.Boolean(
        string='Show Quantity-Break Upsells in Drawer Cart',
        default=True,
    )
    drawer_cart_free_shipping_bar_dzd = fields.Monetary(
        string='Free-Shipping Progress Bar Threshold (DA)',
        currency_field='currency_id',
        default=0.0,
    )
    enable_dynamic_wilaya_cod = fields.Boolean(
        string='Dynamic 58-Wilaya Home / Stop-Desk COD Checkout',
        default=True,
        tracking=True,
    )
    enable_order_tracking_portal = fields.Boolean(
        string='Customer Order-Tracking Portal',
        default=True,
        tracking=True,
    )
    enable_3d_glb_showcase = fields.Boolean(
        string='Interactive 3D (.glb) Product View',
        default=True,
    )
    enable_reviews = fields.Boolean(string='Enable Customer Reviews', default=True)
    require_review_moderation = fields.Boolean(
        string='Mandatory Staff Moderation Before Publish',
        default=True,
    )
    abandoned_cart_delay_minutes = fields.Integer(
        string='PRO-12 Abandoned-Cart Recovery Delay (Min)',
        required=True,
        default=30,
    )

    # Courier & PRO-08 Fake-COD Deposit Policy
    default_courier_code = fields.Selection(
        selection=COURIER_CODE_SELECTION,
        string='Default COD Courier',
        required=True,
        default='yalidine',
    )
    default_courier_account_id = fields.Many2one(
        'alter3d.courier.account',
        string='Default Courier Account',
        check_company=True,
        ondelete='set null',
    )
    high_risk_cod_deposit_pct = fields.Float(
        string='PRO-08 High-Risk COD Deposit (%)',
        digits=(5, 2),
        default=20.0,
    )
    high_risk_cod_min_deposit_dzd = fields.Monetary(
        string='PRO-08 High-Risk Minimum Deposit (DA)',
        currency_field='currency_id',
        default=1000.0,
    )

    collection_ids = fields.One2many('alter3d.store.collection', 'storefront_id', string='Collections')
    collection_count = fields.Integer(string='Collections', compute='_compute_collection_count')

    _company_code_uniq = models.Constraint(
        'unique(company_id, code)',
        'Storefront code/slug must be unique per company.',
    )

    @api.depends('collection_ids')
    def _compute_collection_count(self):
        for rec in self:
            rec.collection_count = len(rec.collection_ids)

    @api.onchange('brand_profile')
    def _onchange_brand_profile(self):
        defaults = BRAND_DEFAULTS.get(self.brand_profile)
        if defaults:
            self.brand_theme_code = defaults['brand_theme_code']
            self.primary_color_hex = defaults['primary_color_hex']
            self.secondary_color_hex = defaults['secondary_color_hex']
            self.storefront_state = defaults['storefront_state']
            if not self.domain_name or self.domain_name in ('alter3dprint.com', 'layl.dz'):
                self.domain_name = defaults['domain_name']

    @api.model
    @api.private
    def _assert_storefront_editor(self, company_id):
        if not self.env.registry.ready or self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if not user or not user.active or company_id not in user.company_ids.ids or company_id not in self.env.companies.ids:
            raise AccessError(_('Cross-company storefront modification is forbidden.'))
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        ):
            raise AccessError(_('Only Operational Owners or Managers may create or modify storefront configuration.'))
        return True

    @api.model
    @api.private
    def _assert_commerce_reader(self, company_id):
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if not user or not user.active or company_id not in user.company_ids.ids or company_id not in self.env.companies.ids:
            raise AccessError(_('Cross-company storefront checkout preview is forbidden.'))
        allowed = (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
            or user.has_group('alter3d_security.group_alter3d_sales')
            or user.has_group('alter3d_security.group_alter3d_finance')
            or user.has_group('alter3d_security.group_alter3d_shipping')
            or user.has_group('alter3d_security.group_alter3d_reporting')
        )
        if not allowed:
            raise AccessError(_('Your role is not authorized to compute storefront COD checkout previews.'))
        return True

    @api.constrains(
        'code',
        'primary_color_hex',
        'secondary_color_hex',
        'domain_name',
        'abandoned_cart_delay_minutes',
        'high_risk_cod_deposit_pct',
        'high_risk_cod_min_deposit_dzd',
        'drawer_cart_free_shipping_bar_dzd',
    )
    def _check_storefront_configuration(self):
        for rec in self.sudo():
            slug = (rec.code or '').strip().lower()
            if not _SLUG_RE.match(slug):
                raise ValidationError(_('Storefront code must use lowercase letters, digits, and hyphens only.'))
            if not _HEX_COLOR_RE.match((rec.primary_color_hex or '').strip()):
                raise ValidationError(_('Primary Brand Color must be a valid 6-digit hex code (e.g. #166FFF).'))
            if not _HEX_COLOR_RE.match((rec.secondary_color_hex or '').strip()):
                raise ValidationError(_('Secondary Color must be a valid 6-digit hex code (e.g. #111318).'))
            if rec.domain_name and not _DOMAIN_RE.match(rec.domain_name.strip()):
                raise ValidationError(_('Storefront domain must be a valid hostname (e.g. alter3dprint.com).'))
            if rec.abandoned_cart_delay_minutes < 5:
                raise ValidationError(_('Abandoned-cart recovery delay must be at least 5 minutes.'))
            if rec.high_risk_cod_deposit_pct < 0.0 or rec.high_risk_cod_deposit_pct > 100.0:
                raise ValidationError(_('High-risk COD deposit percentage must be between 0% and 100%.'))
            if rec.high_risk_cod_min_deposit_dzd < 0.0 or rec.drawer_cart_free_shipping_bar_dzd < 0.0:
                raise ValidationError(_('Deposit and free-shipping thresholds cannot be negative.'))

    @api.model_create_multi
    def create(self, vals_list):
        prepared = []
        for vals in vals_list:
            v = dict(vals)
            cid = int(v.get('company_id') or self.env.company.id)
            self._assert_storefront_editor(cid)
            if v.get('code'):
                v['code'] = str(v['code']).strip().lower()
            profile = v.get('brand_profile') or 'alter_studio'
            defaults = BRAND_DEFAULTS.get(profile, BRAND_DEFAULTS['alter_studio'])
            v.setdefault('brand_theme_code', defaults['brand_theme_code'])
            v.setdefault('primary_color_hex', defaults['primary_color_hex'])
            v.setdefault('secondary_color_hex', defaults['secondary_color_hex'])
            v.setdefault('storefront_state', defaults['storefront_state'])
            v.setdefault('domain_name', defaults['domain_name'])
            if not v.get('countdown_target_at'):
                v['countdown_target_at'] = self._default_countdown_target_at()
            prepared.append(v)
        with self.env.cr.savepoint():
            return super().create(prepared)

    def write(self, vals):
        wvals = dict(vals)
        if wvals.get('code'):
            wvals['code'] = str(wvals['code']).strip().lower()
        for rec in self:
            cid = int(wvals.get('company_id') or rec.company_id.id)
            self._assert_storefront_editor(cid)
        with self.env.cr.savepoint():
            return super().write(wvals)

    def unlink(self):
        for rec in self:
            self._assert_storefront_editor(rec.company_id.id)
        return super().unlink()

    @api.model
    @api.private
    def _default_countdown_target_at(self):
        from .launch_campaign import add_one_calendar_month_algiers

        return add_one_calendar_month_algiers(fields.Datetime.now())

    @api.model
    @api.private
    def _resolve_public_storefront(self, host=None):
        """Resolve the public storefront from the request host, else the default active Alter 3D Print storefront."""
        Storefront = self.env['alter3d.storefront'].sudo()
        hostname = (host or '').split(':', 1)[0].strip().lower().rstrip('.')
        if hostname.startswith('www.'):
            hostname = hostname[4:]
        if hostname and _DOMAIN_RE.match(hostname):
            sf = Storefront.search([
                ('active', '=', True),
                ('domain_name', '=ilike', hostname),
            ], order='is_default desc, id asc', limit=1)
            if sf:
                return sf
        sf = Storefront.search(
            [('active', '=', True), ('brand_profile', '=', 'alter_studio')],
            order='is_default desc, id asc',
            limit=1,
        )
        if not sf:
            sf = Storefront.search([('active', '=', True)], order='is_default desc, id asc', limit=1)
        return sf

    @api.model
    @api.private
    def _get_public_countdown_target_iso(self, storefront=None):
        """Return the persisted UTC launch instant as ISO-8601, or '' when no date is configured.

        Never fabricates a relative target per request: the page shows a neutral opening message instead.
        """
        sf = storefront if storefront is not None else self._resolve_public_storefront()
        target_dt = sf.countdown_target_at if sf else False
        if not target_dt:
            return ''
        if target_dt.tzinfo is None:
            target_dt = target_dt.replace(tzinfo=timezone.utc)
        else:
            target_dt = target_dt.astimezone(timezone.utc)
        return target_dt.strftime('%Y-%m-%dT%H:%M:%SZ')

    @api.private
    def _get_public_live_url(self):
        """Live storefront link revealed at zero, only for an active storefront with a valid domain."""
        self.ensure_one()
        domain = (self.domain_name or '').strip().lower()
        if self.storefront_state != 'active' or not domain or not _DOMAIN_RE.match(domain):
            return ''
        return f'https://{domain}'

    @api.private
    def _resolve_courier_account(self):
        self.ensure_one()
        if self.default_courier_account_id and self.default_courier_account_id.active:
            return self.default_courier_account_id
        Account = self.env['alter3d.courier.account'].sudo()
        account = Account.search([
            ('company_id', '=', self.company_id.id),
            ('courier_code', '=', self.default_courier_code or 'yalidine'),
            ('active', '=', True),
        ], order='is_default desc, id asc', limit=1)
        if not account:
            account = Account.search([
                ('company_id', '=', self.company_id.id),
                ('active', '=', True),
            ], order='is_default desc, id asc', limit=1)
        return account

    def compute_cod_checkout_preview(
        self,
        wilaya_id,
        delivery_type,
        lines,
        coupon_code=None,
        commune_id=False,
        partner_id=False,
    ):
        """Compute exact 58-wilaya COD checkout preview: subtotal + Yalidine tariff - promo + PRO-08 deposit."""
        self.ensure_one()
        self._assert_commerce_reader(self.company_id.id)

        if not self.enable_dynamic_wilaya_cod:
            raise ValidationError(_('Dynamic 58-wilaya COD checkout is disabled on storefront "%s".') % self.name)
        if delivery_type not in ('home', 'stop_desk'):
            raise ValidationError(_('Delivery type must be either "home" or "stop_desk".'))
        if not lines or not isinstance(lines, (list, tuple)):
            raise ValidationError(_('At least one product or bundle line is required for COD checkout preview.'))

        wilaya = (
            wilaya_id
            if isinstance(wilaya_id, models.BaseModel)
            else self.env['alter3d.dz.wilaya'].sudo().browse(int(wilaya_id or 0))
        )
        if not wilaya.exists():
            raise ValidationError(_('Valid destination Algerian Wilaya (01-58) is required.'))

        commune = False
        if commune_id:
            commune = (
                commune_id
                if isinstance(commune_id, models.BaseModel)
                else self.env['alter3d.dz.commune'].sudo().browse(int(commune_id))
            )
            if not commune.exists() or commune.wilaya_id != wilaya:
                raise ValidationError(_('Selected Commune must belong to the selected destination Wilaya.'))

        partner = False
        if partner_id:
            partner = (
                partner_id
                if isinstance(partner_id, models.BaseModel)
                else self.env['res.partner'].sudo().browse(int(partner_id))
            )
            if not partner.exists() or not partner.company_id or partner.company_id.id != self.company_id.id:
                raise AccessError(_('Cross-company or invalid customer reference is forbidden in checkout preview.'))

        Product = self.env['product.product'].sudo()
        Template = self.env['product.template'].sudo()
        Bundle = self.env['alter3d.product.bundle'].sudo()

        resolved_lines = []
        product_subtotal = 0.0
        min_floor_total = 0.0

        for idx, item in enumerate(lines, start=1):
            if not isinstance(item, dict):
                raise ValidationError(_('Checkout line #%s must be a dictionary.') % idx)
            qty = float(item.get('qty', item.get('quantity', item.get('product_uom_qty', 1.0))))
            if qty <= 0.0:
                raise ValidationError(_('Checkout line #%s quantity must be strictly positive.') % idx)

            if item.get('bundle_id'):
                bundle_ref = item['bundle_id']
                bundle = (
                    bundle_ref
                    if isinstance(bundle_ref, models.BaseModel)
                    else Bundle.browse(int(bundle_ref))
                )
                if not bundle.exists() or bundle.company_id.id != self.company_id.id:
                    raise AccessError(_('Bundle on line #%s does not belong to this storefront company.') % idx)
                bundle._assert_price_floor_compliant()
                expanded = bundle.prepare_sale_order_line_vals(bundle_qty=qty)
                for exp in expanded:
                    prod = Product.browse(exp['product_id'])
                    eqty = float(exp['product_uom_qty'])
                    epu = float(exp['price_unit'])
                    edisc = float(exp.get('discount') or 0.0)
                    net_pu = round(epu * (1.0 - edisc / 100.0), 2)
                    line_sub = round(net_pu * eqty, 2)
                    floor_u = float(prod.product_tmpl_id.alter3d_min_sale_price_dzd or 0.0)
                    resolved_lines.append({
                        'product_id': prod.id,
                        'product_name': prod.display_name,
                        'bundle_id': bundle.id,
                        'qty': eqty,
                        'price_unit': epu,
                        'discount_pct': edisc,
                        'net_unit_price_dzd': net_pu,
                        'subtotal_dzd': line_sub,
                    })
                    product_subtotal = round(product_subtotal + line_sub, 2)
                    min_floor_total = round(min_floor_total + floor_u * eqty, 2)
                continue

            prod = False
            if item.get('product_id'):
                p_ref = item['product_id']
                prod = p_ref if isinstance(p_ref, models.BaseModel) else Product.browse(int(p_ref))
            elif item.get('product_tmpl_id'):
                t_ref = item['product_tmpl_id']
                tmpl = t_ref if isinstance(t_ref, models.BaseModel) else Template.browse(int(t_ref))
                if tmpl.exists():
                    prod = tmpl.product_variant_id
            if not prod or not prod.exists():
                raise ValidationError(_('Checkout line #%s requires a valid product_id, product_tmpl_id, or bundle_id.') % idx)
            if prod.company_id and prod.company_id.id != self.company_id.id:
                raise AccessError(_('Product on line #%s belongs to another company.') % idx)
            if prod.product_tmpl_id.company_id.id != self.company_id.id:
                raise AccessError(_('Product template on line #%s belongs to another company.') % idx)

            price_unit = float(item['price_unit']) if item.get('price_unit') is not None else float(prod.lst_price or 0.0)
            discount_pct = float(item.get('discount_pct', item.get('discount', 0.0)) or 0.0)
            if price_unit < 0.0 or discount_pct < 0.0 or discount_pct > 100.0:
                raise ValidationError(_('Invalid price or discount on checkout line #%s.') % idx)
            net_pu = round(price_unit * (1.0 - discount_pct / 100.0), 2)
            floor_u = float(prod.product_tmpl_id.alter3d_min_sale_price_dzd or 0.0)
            if floor_u > 0.0 and net_pu + 0.005 < floor_u:
                raise ValidationError(_(
                    'Line price for "%(prod)s" (%(net).2f DA) is below its floor sale price (%(floor).2f DA).'
                ) % {'prod': prod.display_name, 'net': net_pu, 'floor': floor_u})
            line_sub = round(net_pu * qty, 2)
            resolved_lines.append({
                'product_id': prod.id,
                'product_name': prod.display_name,
                'bundle_id': False,
                'qty': qty,
                'price_unit': price_unit,
                'discount_pct': discount_pct,
                'net_unit_price_dzd': net_pu,
                'subtotal_dzd': line_sub,
            })
            product_subtotal = round(product_subtotal + line_sub, 2)
            min_floor_total = round(min_floor_total + floor_u * qty, 2)

        # Quote shipping tariff via Yalidine / active company courier account
        courier_acc = self._resolve_courier_account()
        if courier_acc:
            tariff = courier_acc._quote_tariff_for_destination(
                wilaya=wilaya,
                delivery_type=delivery_type,
                commune=commune,
                cod_amount_dzd=product_subtotal,
            )
            courier_code = courier_acc.courier_code
        else:
            stop_ok = bool(wilaya.has_stop_desk)
            ship_fee = float(wilaya.default_stop_desk_fee_dzd if delivery_type == 'stop_desk' else wilaya.default_home_fee_dzd)
            tariff = {
                'shipping_fee_dzd': round(ship_fee, 2),
                'cod_fee_dzd': 0.0,
                'retour_fee_dzd': round(float(wilaya.default_retour_fee_dzd or 250.0), 2),
                'stop_desk_supported': stop_ok,
            }
            courier_code = self.default_courier_code or 'yalidine'

        if delivery_type == 'stop_desk' and (not tariff['stop_desk_supported'] or not wilaya.has_stop_desk):
            raise ValidationError(_(
                'Stop-Desk pickup is not supported for Wilaya %s.'
            ) % wilaya.display_name)

        base_shipping = round(float(tariff['shipping_fee_dzd'] or 0.0), 2)
        effective_shipping = base_shipping
        shipping_discount = 0.0
        promo_discount = 0.0
        applied_coupon = False

        if coupon_code and str(coupon_code).strip():
            norm_code = str(coupon_code).strip().upper()
            coupon = self.env['alter3d.promo.coupon'].sudo().search([
                ('company_id', '=', self.company_id.id),
                ('code', '=', norm_code),
            ], limit=1)
            if not coupon:
                raise ValidationError(_('Promo coupon "%s" does not exist for this store.') % norm_code)
            eval_res = coupon._evaluate_for_subtotal(
                subtotal_dzd=product_subtotal,
                shipping_fee_dzd=base_shipping,
                storefront_id=self.id,
                min_floor_total_dzd=min_floor_total,
                partner_id=partner.id if partner else False,
            )
            applied_coupon = coupon
            promo_discount = eval_res['promo_discount_dzd']
            shipping_discount = eval_res['shipping_discount_dzd']
            effective_shipping = eval_res['effective_shipping_fee_dzd']

        product_after_promo = round(max(0.0, product_subtotal - promo_discount), 2)
        grand_total = round(product_after_promo + effective_shipping, 2)

        # Evaluate PRO-08 Fake-COD & Retour Risk Scorer
        risk_res = self.env['alter3d.cod.risk.scorer'].score_cod_risk(
            company_id=self.company_id.id,
            partner_id=partner.id if partner else False,
            wilaya_id=wilaya.id,
            commune_id=commune.id if commune else False,
            amount_total=grand_total,
            paid_amount=0.0,
        )
        deposit_required = bool(risk_res['risk_level'] == 'high_deposit_required')
        deposit_required_dzd = 0.0
        if deposit_required and grand_total > 0.0:
            pct_dep = round(grand_total * (float(self.high_risk_cod_deposit_pct or 20.0) / 100.0), 2)
            min_dep = round(float(self.high_risk_cod_min_deposit_dzd or 0.0), 2)
            deposit_required_dzd = round(min(grand_total, max(pct_dep, min_dep)), 2)

        cod_payable = round(max(0.0, grand_total - deposit_required_dzd), 2)

        return {
            'storefront_id': self.id,
            'company_id': self.company_id.id,
            'courier_code': courier_code,
            'wilaya_id': wilaya.id,
            'wilaya_code': wilaya.code,
            'wilaya_name': wilaya.name,
            'commune_id': commune.id if commune else False,
            'delivery_type': delivery_type,
            'stop_desk_supported': bool(tariff['stop_desk_supported']),
            'lines': resolved_lines,
            'product_subtotal_dzd': product_subtotal,
            'base_shipping_fee_dzd': base_shipping,
            'shipping_discount_dzd': shipping_discount,
            'shipping_fee_dzd': effective_shipping,
            'promo_code': applied_coupon.code if applied_coupon else False,
            'promo_discount_dzd': promo_discount,
            'total_discount_dzd': round(promo_discount + shipping_discount, 2),
            'product_total_after_discount_dzd': product_after_promo,
            'grand_total_dzd': grand_total,
            'cod_risk_level': risk_res['risk_level'],
            'cod_risk_reason': risk_res['reason'],
            'deposit_required': deposit_required,
            'deposit_required_dzd': deposit_required_dzd,
            'cod_payable_on_delivery_dzd': cod_payable,
        }
