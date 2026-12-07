import json
import re

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


_PIXEL_SECRET_TOKEN = object()

_SLUG_RE = re.compile(r'^[a-z0-9]+(?:-[a-z0-9]+)*$')
_INLINE_PIXEL_SECRET_RE = re.compile(
    r'(?i)(?:access[_-]?token|capi[_-]?token|events[_-]?token|api[_-]?token|authorization|bearer|secret|token)'
    r'(\s*[:=]\s*|\s+)([^\s,;\"\']+)'
)
_DZ_PHONE_RE = re.compile(r'(?<!\d)(?:\+?213|00213|0)[567]\d{8}(?!\d)')
_EMAIL_RE = re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}')

DEFAULT_QUANTITY_OFFERS_JSON = json.dumps(
    [
        {'code': 'qty_1', 'label': '1 Pièce — Prix Standard', 'qty': 1, 'discount_pct': 0.0},
        {'code': 'qty_2', 'label': 'Pack 2 Pièces (-10%)', 'qty': 2, 'discount_pct': 10.0},
        {'code': 'qty_3', 'label': 'Pack 3 Pièces (-15%)', 'qty': 3, 'discount_pct': 15.0},
    ],
    ensure_ascii=False,
)


def mask_pixel_secret(raw_val):
    """Return non-reversible UI mask never exposing raw Meta CAPI / TikTok pixel token bytes (RC-4)."""
    if not raw_val or not isinstance(raw_val, str) or not raw_val.strip():
        return '[NOT CONFIGURED]'
    cleaned = raw_val.strip()
    if len(cleaned) <= 8:
        return '••••••••'
    return f'••••••••{cleaned[-2:]}'


def sanitize_pixel_text(text, extra_sentinels=()):
    """RC-4: Scrub pixel tokens, raw Algerian phones, and raw emails from logs/errors."""
    if not text or not isinstance(text, str):
        return text or ''
    cleaned = text
    for secret in (extra_sentinels or ()):
        if secret and isinstance(secret, str) and len(secret.strip()) >= 4:
            cleaned = cleaned.replace(secret.strip(), '[REDACTED]')
    cleaned = _INLINE_PIXEL_SECRET_RE.sub(r'\1[REDACTED_SECRET]', cleaned)
    cleaned = _DZ_PHONE_RE.sub('[REDACTED_PHONE]', cleaned)
    cleaned = _EMAIL_RE.sub('[REDACTED_EMAIL]', cleaned)
    return cleaned


class Alter3dCodFunnel(models.Model):
    """P21-01: 1-page Algerian COD landing funnel with FR/Darja copy, quantity offers & RC-4 masked pixel tokens."""

    _name = 'alter3d.cod.funnel'
    _description = 'ALTER3D 1-Page Algerian COD Funnel'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'is_published desc, id desc'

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

    _SECRET_FIELDS = frozenset({
        'meta_capi_token_secret',
        'tiktok_events_token_secret',
    })

    name = fields.Char(string='Funnel Name', required=True, tracking=True)
    slug = fields.Char(string='Landing Page Slug', required=True, index=True, tracking=True)
    active = fields.Boolean(string='Active', default=True, tracking=True)
    is_published = fields.Boolean(string='Published', default=False, index=True, tracking=True)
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
    storefront_id = fields.Many2one(
        'alter3d.storefront',
        string='Parent Storefront',
        check_company=True,
        index=True,
        ondelete='set null',
    )

    # Bilingual FR + Algerian AR/Darja Landing Copy
    headline_fr = fields.Char(
        string='Headline (FR)',
        required=True,
        tracking=True,
    )
    headline_ar_darja = fields.Char(
        string='Headline (AR / Darja)',
        required=True,
        tracking=True,
    )
    subheadline_fr = fields.Text(string='Subheadline / Benefits (FR)')
    subheadline_ar_darja = fields.Text(string='Subheadline / Benefits (AR / Darja)')

    hero_product_id = fields.Many2one(
        'product.product',
        string='Hero Product Variant',
        required=True,
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    quantity_offers_json = fields.Text(
        string='Quantity Offers (JSON)',
        required=True,
        default=DEFAULT_QUANTITY_OFFERS_JSON,
        help='JSON array of quantity-break offers: [{"code": "qty_1", "label": "...", "qty": 1, "discount_pct": 0.0}, ...]',
    )
    whatsapp_click_to_chat_line = fields.Selection(
        selection=[
            ('line_1_owner', 'Line 1 — Co-Founder 1 (Primary)'),
            ('line_2_partner', 'Line 2 — Co-Founder 2 (Partner)'),
            ('custom', 'Custom Store WhatsApp Line'),
        ],
        string='WhatsApp Click-to-Chat Line',
        required=True,
        default='line_1_owner',
        tracking=True,
    )
    whatsapp_click_to_chat_phone = fields.Char(string='Click-to-Chat Phone Override')

    # Server-Side Pixel Transport & RC-4 Masked Secrets
    pixel_transport_mode = fields.Selection(
        selection=[
            ('simulation', 'Dry-Run / Simulation (Zero Outbound HTTP)'),
            ('live', 'Live Meta CAPI / TikTok Events API'),
        ],
        string='Pixel Transport Mode',
        required=True,
        default='simulation',
        tracking=True,
        help='Defaults strictly to Simulation so zero outbound HTTP calls run unless Owner-authorized.',
    )
    live_pixel_authorized = fields.Boolean(
        string='Owner Authorized Live Pixel Dispatch',
        default=False,
        copy=False,
        tracking=True,
        groups='alter3d_security.group_alter3d_owner',
    )
    track_lead_event = fields.Boolean(
        string='Also Queue Lead Event on Standard COD',
        default=True,
    )
    meta_pixel_id = fields.Char(string='Meta Pixel ID', tracking=True)
    meta_capi_token_secret = fields.Char(
        string='Meta CAPI Access Token',
        copy=False,
        tracking=False,
        groups='alter3d_security.group_alter3d_owner',
    )
    meta_capi_token_masked = fields.Char(
        string='Meta CAPI Token Status',
        compute='_compute_masked_pixel_tokens',
    )
    has_meta_capi_token = fields.Boolean(
        string='Meta CAPI Token Configured',
        compute='_compute_masked_pixel_tokens',
    )

    tiktok_pixel_id = fields.Char(string='TikTok Pixel ID', tracking=True)
    tiktok_events_token_secret = fields.Char(
        string='TikTok Events API Token',
        copy=False,
        tracking=False,
        groups='alter3d_security.group_alter3d_owner',
    )
    tiktok_events_token_masked = fields.Char(
        string='TikTok Token Status',
        compute='_compute_masked_pixel_tokens',
    )
    has_tiktok_token = fields.Boolean(
        string='TikTok Token Configured',
        compute='_compute_masked_pixel_tokens',
    )

    # Conversion Metrics
    views_count = fields.Integer(string='Landing Page Views', default=0, copy=False)
    orders_count = fields.Integer(
        string='Submitted COD Orders',
        compute='_compute_funnel_conversion_stats',
        store=True,
    )
    conversion_rate_pct = fields.Float(
        string='Conversion Rate (%)',
        digits=(6, 2),
        compute='_compute_funnel_conversion_stats',
        store=True,
    )

    submission_ids = fields.One2many(
        'alter3d.cod.submission',
        'funnel_id',
        string='COD Submissions',
        readonly=True,
    )
    pixel_event_ids = fields.One2many(
        'alter3d.pixel.event.outbox',
        'funnel_id',
        string='Server-Side Pixel Events',
        readonly=True,
    )

    _company_slug_uniq = models.Constraint(
        'unique(company_id, slug)',
        'COD funnel slug must be unique per company.',
    )

    @api.model
    @api.private
    def _can_manage_pixel_secrets(self):
        """Strict RC-4 check: never trust client context flags; allow su or Operational Owner only."""
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        return bool(user and user.active and user.has_group('alter3d_security.group_alter3d_owner'))

    def _compute_masked_pixel_tokens(self):
        for rec in self:
            rec_sudo = rec.sudo()
            rec.meta_capi_token_masked = mask_pixel_secret(rec_sudo.meta_capi_token_secret)
            rec.tiktok_events_token_masked = mask_pixel_secret(rec_sudo.tiktok_events_token_secret)
            rec.has_meta_capi_token = bool((rec_sudo.meta_capi_token_secret or '').strip())
            rec.has_tiktok_token = bool((rec_sudo.tiktok_events_token_secret or '').strip())

    @api.depends('views_count', 'submission_ids', 'submission_ids.state')
    def _compute_funnel_conversion_stats(self):
        for rec in self:
            valid_subs = rec.sudo().submission_ids.filtered(lambda s: s.state in ('order_created', 'high_risk_hold'))
            orders = len(valid_subs)
            views = max(0, int(rec.views_count or 0))
            rec.orders_count = orders
            rec.conversion_rate_pct = round((orders / float(views)) * 100.0, 2) if views > 0 else 0.0

    # ==================================================================
    # RC-4 Secret Masking & Blocking Across ALL Read/Search/Group/Export
    # ==================================================================
    @api.model
    def _has_field_access(self, field, operation):
        if field.name in self._SECRET_FIELDS and not self._can_manage_pixel_secrets():
            return False
        return super()._has_field_access(field, operation)

    @api.model
    def fields_get(self, allfields=None, attributes=None):
        res = super().fields_get(allfields=allfields, attributes=attributes)
        if not self._can_manage_pixel_secrets():
            for sfield in self._SECRET_FIELDS:
                res.pop(sfield, None)
        return res

    def _read_format(self, fnames, load='_classic_read'):
        if not self._can_manage_pixel_secrets():
            if any(f in self._SECRET_FIELDS for f in (fnames or ())):
                raise AccessError(_('RC-4: Meta CAPI and TikTok pixel tokens are restricted strictly to Operational Owners.'))
        rows = super()._read_format(fnames, load=load)
        for row in rows:
            for sfield in self._SECRET_FIELDS:
                if sfield in row and row[sfield]:
                    row[sfield] = mask_pixel_secret(row[sfield])
        return rows

    def read(self, fields=None, load='_classic_read'):
        if not self._can_manage_pixel_secrets():
            if fields is not None and any(f in self._SECRET_FIELDS for f in fields):
                raise AccessError(_('RC-4: Meta CAPI and TikTok pixel tokens are restricted strictly to Operational Owners.'))
            if fields is None:
                fields = [
                    fname for fname, fld in self._fields.items()
                    if fname not in self._SECRET_FIELDS and self._has_field_access(fld, 'read')
                ]
        rows = super().read(fields=fields, load=load)
        # Even for Operational Owner reads, mask persisted token values so raw secrets never echo over RPC!
        for row in rows:
            for sfield in self._SECRET_FIELDS:
                if sfield in row and row[sfield]:
                    row[sfield] = mask_pixel_secret(row[sfield])
        return rows

    def export_data(self, fields_to_export):
        if not self.env.su:
            for spec in (fields_to_export or ()):
                root = self._extract_pixel_secret_root(str(spec).split('/', 1)[0])
                if root in self._SECRET_FIELDS:
                    raise AccessError(_('RC-4: Exporting pixel API secret tokens is forbidden.'))
        return super().export_data(fields_to_export)

    @api.model
    @api.private
    def _extract_pixel_secret_root(self, spec):
        if not spec or not isinstance(spec, str):
            return ''
        return spec.split(':', 1)[0].split('.', 1)[0].strip()

    @api.model
    @api.private
    def _check_pixel_domain_no_secrets(self, domain):
        if not domain or self.env.su:
            return
        if hasattr(domain, 'iter_conditions'):
            for cond in domain.iter_conditions():
                if self._extract_pixel_secret_root(getattr(cond, 'field_expr', '')) in self._SECRET_FIELDS:
                    raise AccessError(_('RC-4: Searching or filtering on pixel secret token fields is forbidden.'))
            return
        stack = list(domain) if isinstance(domain, (list, tuple)) else [domain]
        while stack:
            item = stack.pop()
            if hasattr(item, 'iter_conditions'):
                for cond in item.iter_conditions():
                    if self._extract_pixel_secret_root(getattr(cond, 'field_expr', '')) in self._SECRET_FIELDS:
                        raise AccessError(_('RC-4: Searching or filtering on pixel secret token fields is forbidden.'))
            elif isinstance(item, (list, tuple)):
                if len(item) >= 3 and isinstance(item[0], str):
                    if self._extract_pixel_secret_root(item[0]) in self._SECRET_FIELDS:
                        raise AccessError(_('RC-4: Searching or filtering on pixel secret token fields is forbidden.'))
                else:
                    stack.extend(item)

    @api.model
    @api.private
    def _check_pixel_order_no_secrets(self, order):
        if not order or self.env.su or not isinstance(order, str):
            return
        for part in order.split(','):
            col = self._extract_pixel_secret_root(part.strip().split(' ', 1)[0])
            if col in self._SECRET_FIELDS:
                raise AccessError(_('RC-4: Ordering by pixel secret token fields is forbidden.'))

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None, *, active_test=True, bypass_access=False):
        if not bypass_access and not self.env.su:
            self._check_pixel_domain_no_secrets(domain)
            self._check_pixel_order_no_secrets(order)
        return super()._search(
            domain, offset=offset, limit=limit, order=order, active_test=active_test, bypass_access=bypass_access
        )

    @api.model
    @api.private
    def _check_pixel_group_specs_no_secrets(self, domain=(), groupby=(), aggregates=(), having=(), order=None):
        if self.env.su:
            return
        self._check_pixel_domain_no_secrets(domain)
        self._check_pixel_order_no_secrets(order)
        for spec in tuple(groupby or ()) + tuple(aggregates or ()):
            if self._extract_pixel_secret_root(spec) in self._SECRET_FIELDS:
                raise AccessError(_('RC-4: Grouping or aggregating pixel secret token fields is forbidden.'))
        if having:
            if hasattr(having, 'iter_conditions'):
                for cond in having.iter_conditions():
                    if self._extract_pixel_secret_root(getattr(cond, 'field_expr', '')) in self._SECRET_FIELDS:
                        raise AccessError(_('RC-4: Filtering aggregates on pixel secret token fields is forbidden.'))
            else:
                for hv in (having if isinstance(having, (list, tuple)) else [having]):
                    if isinstance(hv, (list, tuple)) and len(hv) >= 1 and isinstance(hv[0], str):
                        if self._extract_pixel_secret_root(hv[0]) in self._SECRET_FIELDS:
                            raise AccessError(_('RC-4: Filtering aggregates on pixel secret token fields is forbidden.'))

    @api.model
    def _read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        self._check_pixel_group_specs_no_secrets(
            domain=domain, groupby=groupby, aggregates=aggregates, having=having, order=order
        )
        return super()._read_group(
            domain, groupby=groupby, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.model
    def formatted_read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        self._check_pixel_group_specs_no_secrets(
            domain=domain, groupby=groupby, aggregates=aggregates, having=having, order=order
        )
        return super().formatted_read_group(
            domain, groupby=groupby, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.model
    def formatted_read_grouping_sets(
        self, domain, grouping_sets=(), aggregates=(), *, having=(), offset=0, limit=None, order=None
    ):
        flat_groupby = [spec for gs in (grouping_sets or ()) for spec in gs]
        self._check_pixel_group_specs_no_secrets(
            domain=domain, groupby=flat_groupby, aggregates=aggregates, having=having, order=order
        )
        return super().formatted_read_grouping_sets(
            domain, grouping_sets=grouping_sets, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.private
    def _get_raw_pixel_tokens(self, _token=None):
        """Internal-only token accessor guarded by module-private _PIXEL_SECRET_TOKEN."""
        self.ensure_one()
        if _token is not _PIXEL_SECRET_TOKEN:
            raise AccessError(_('Unauthorized pixel secret token access refused.'))
        self.env.cr.execute(
            'SELECT meta_capi_token_secret, tiktok_events_token_secret FROM alter3d_cod_funnel WHERE id = %s',
            (self.id,),
        )
        row = self.env.cr.fetchone() or (None, None)
        return {
            'meta_capi_token': row[0] or '',
            'tiktok_events_token': row[1] or '',
        }

    # ==================================================================
    # Offer Parsing, Constraints & Access Controls
    # ==================================================================
    @api.private
    def _parse_quantity_offers(self):
        self.ensure_one()
        try:
            parsed = json.loads(self.quantity_offers_json or '[]')
        except Exception:
            raise ValidationError(_('quantity_offers_json must be a valid JSON list of quantity offers.')) from None
        if not isinstance(parsed, list) or not parsed:
            raise ValidationError(_('quantity_offers_json must define at least one quantity offer.'))
        normalized = []
        seen_codes = set()
        for idx, item in enumerate(parsed, start=1):
            if not isinstance(item, dict):
                raise ValidationError(_('Quantity offer #%s must be a JSON object.') % idx)
            code = str(item.get('code') or f'qty_{idx}').strip()
            qty = float(item.get('qty') or 0.0)
            disc = float(item.get('discount_pct') or 0.0)
            label = str(item.get('label') or f'{int(qty)}x').strip()
            if not code or code in seen_codes:
                raise ValidationError(_('Each quantity offer must have a unique non-empty code.'))
            if qty <= 0.0:
                raise ValidationError(_('Quantity offer "%s" qty must be strictly positive.') % code)
            if disc < 0.0 or disc > 90.0:
                raise ValidationError(_('Quantity offer "%s" discount_pct must be between 0 and 90.') % code)
            seen_codes.add(code)
            normalized.append({
                'code': code,
                'label': label,
                'qty': qty,
                'discount_pct': round(disc, 2),
            })
        return normalized

    @api.private
    def _resolve_quantity_offer(self, offer_code=None, qty=None):
        """Resolve matching quantity offer and verify strict product price-floor compliance."""
        self.ensure_one()
        offers = self._parse_quantity_offers()
        chosen = None
        if offer_code:
            code_clean = str(offer_code).strip()
            for item in offers:
                if item['code'] == code_clean:
                    chosen = item
                    break
        if chosen is None and qty:
            q_num = float(qty)
            for item in offers:
                if abs(item['qty'] - q_num) < 1e-6:
                    chosen = item
                    break
        if chosen is None:
            chosen = offers[0]

        prod = self.hero_product_id.sudo()
        unit_price = round(float(prod.lst_price or 0.0), 2)
        final_qty = float(qty) if (qty and float(qty) > 0.0 and not offer_code) else float(chosen['qty'])
        disc_pct = float(chosen['discount_pct'])
        net_unit = round(unit_price * (1.0 - disc_pct / 100.0), 2)
        floor_u = float(prod.product_tmpl_id.alter3d_min_sale_price_dzd or 0.0)
        if floor_u > 0.0 and net_unit + 0.005 < floor_u:
            raise ValidationError(_(
                'Offer "%(offer)s" discounted unit price (%(net).2f DA) is below product floor price (%(floor).2f DA).'
            ) % {'offer': chosen['code'], 'net': net_unit, 'floor': floor_u})

        return {
            'code': chosen['code'],
            'label': chosen['label'],
            'qty': final_qty,
            'unit_price_dzd': unit_price,
            'discount_pct': disc_pct,
            'net_unit_price_dzd': net_unit,
            'line_subtotal_dzd': round(net_unit * final_qty, 2),
        }

    @api.constrains('slug', 'views_count', 'quantity_offers_json', 'hero_product_id', 'pixel_transport_mode', 'live_pixel_authorized')
    def _check_funnel_rules(self):
        for rec in self.sudo():
            slug = (rec.slug or '').strip().lower()
            if not _SLUG_RE.match(slug):
                raise ValidationError(_('COD funnel slug must use lowercase letters, digits, and hyphens only.'))
            if rec.views_count < 0:
                raise ValidationError(_('Landing page views count cannot be negative.'))
            offers = rec._parse_quantity_offers()
            # Validate every configured quantity offer respects hero product price floor
            prod = rec.hero_product_id.sudo()
            unit_price = round(float(prod.lst_price or 0.0), 2)
            floor_u = float(prod.product_tmpl_id.alter3d_min_sale_price_dzd or 0.0)
            if floor_u > 0.0:
                for off in offers:
                    net_u = round(unit_price * (1.0 - float(off['discount_pct']) / 100.0), 2)
                    if net_u + 0.005 < floor_u:
                        raise ValidationError(_(
                            'Quantity offer "%(code)s" on funnel "%(funnel)s" violates product floor price %(floor).2f DA.'
                        ) % {'code': off['code'], 'funnel': rec.name, 'floor': floor_u})
            if rec.pixel_transport_mode == 'live':
                tokens = rec._get_raw_pixel_tokens(_token=_PIXEL_SECRET_TOKEN)
                has_meta = bool((rec.meta_pixel_id or '').strip() and tokens['meta_capi_token'].strip())
                has_tt = bool((rec.tiktok_pixel_id or '').strip() and tokens['tiktok_events_token'].strip())
                if not rec.live_pixel_authorized or not (has_meta or has_tt):
                    raise ValidationError(_(
                        'Live pixel transport requires Operational Owner authorization and at least one configured Pixel ID + Token.'
                    ))

    @api.model
    @api.private
    def _assert_funnel_editor(self, company_id, touching_secrets_or_live=False):
        if not self.env.registry.ready or self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        if touching_secrets_or_live:
            self.env['alter3d.security.settings']._assert_operational_owner(company_id)
            return True
        user = self.env.user
        if not user or not user.active or company_id not in user.company_ids.ids or company_id not in self.env.companies.ids:
            raise AccessError(_('Cross-company COD funnel modification is forbidden.'))
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        ):
            raise AccessError(_('Only Operational Owners or Managers may create or modify COD landing funnels.'))
        return True

    @api.model_create_multi
    def create(self, vals_list):
        prepared = []
        for vals in vals_list:
            v = dict(vals)
            cid = int(v.get('company_id') or self.env.company.id)
            touching_sec = bool(
                (self._SECRET_FIELDS & set(v))
                or v.get('pixel_transport_mode') == 'live'
                or v.get('live_pixel_authorized')
            )
            self._assert_funnel_editor(cid, touching_secrets_or_live=touching_sec)
            if v.get('slug'):
                v['slug'] = str(v['slug']).strip().lower()
            prepared.append(v)
        records = super().create(prepared)
        if self.env.registry.ready:
            for rec, vals in zip(records, prepared):
                if self._SECRET_FIELDS & set(vals):
                    self.env['alter3d.audit.log'].log_event(
                        company=rec.company_id,
                        event_code='PIXEL_TOKENS_CONFIGURED',
                        summary=f'Server-side pixel tokens configured on funnel {rec.name}',
                        res_model=rec._name,
                        res_id=rec.id,
                        details={
                            'funnel_slug': rec.slug,
                            'has_meta_capi_token': bool(rec.has_meta_capi_token),
                            'has_tiktok_token': bool(rec.has_tiktok_token),
                            'pixel_transport_mode': rec.pixel_transport_mode,
                        },
                    )
        return records

    def write(self, vals):
        wvals = dict(vals)
        # Preserve stored secrets when UI submits masked placeholder strings
        for sfield in self._SECRET_FIELDS:
            if sfield in wvals and isinstance(wvals[sfield], str) and wvals[sfield].startswith('••••'):
                wvals.pop(sfield)
        if wvals.get('slug'):
            wvals['slug'] = str(wvals['slug']).strip().lower()
        touching_sec = bool(
            (self._SECRET_FIELDS & set(wvals))
            or 'pixel_transport_mode' in wvals
            or 'live_pixel_authorized' in wvals
        )
        for rec in self:
            cid = int(wvals.get('company_id') or rec.company_id.id)
            self._assert_funnel_editor(cid, touching_secrets_or_live=touching_sec)
        res = super().write(wvals)
        if self.env.registry.ready and (self._SECRET_FIELDS & set(wvals)):
            for rec in self:
                self.env['alter3d.audit.log'].log_event(
                    company=rec.company_id,
                    event_code='PIXEL_TOKENS_UPDATED',
                    summary=f'Server-side pixel tokens rotated on funnel {rec.name}',
                    res_model=rec._name,
                    res_id=rec.id,
                    details={
                        'funnel_slug': rec.slug,
                        'has_meta_capi_token': bool(rec.has_meta_capi_token),
                        'has_tiktok_token': bool(rec.has_tiktok_token),
                        'pixel_transport_mode': rec.pixel_transport_mode,
                    },
                )
        return res

    def unlink(self):
        for rec in self:
            self._assert_funnel_editor(rec.company_id.id, touching_secrets_or_live=False)
            if rec.sudo().submission_ids:
                raise ValidationError(_('Cannot delete COD funnel "%s" with recorded submissions; archive it instead.') % rec.name)
        return super().unlink()

    def action_record_view(self, count=1):
        """Increment landing page view count cleanly for conversion rate analytics."""
        inc = int(count or 1)
        if inc <= 0:
            raise ValidationError(_('View count increment must be strictly positive.'))
        for rec in self:
            if not self.env.su:
                user = self.env.user
                if rec.company_id.id not in user.company_ids.ids or rec.company_id.id not in self.env.companies.ids:
                    raise AccessError(_('Cross-company funnel view update is forbidden.'))
                if not (
                    user.has_group('alter3d_security.group_alter3d_owner')
                    or user.has_group('alter3d_security.group_alter3d_manager')
                    or user.has_group('alter3d_security.group_alter3d_sales')
                ):
                    raise AccessError(_('Your role cannot update COD funnel analytics counters.'))
            super(Alter3dCodFunnel, rec.sudo()).write({'views_count': int(rec.sudo().views_count or 0) + inc})
        return True
