import hashlib
import re

from odoo import Command, SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from odoo.addons.alter3d_analytics.models.cod_risk_scorer import COD_RISK_SELECTION
from odoo.addons.alter3d_whatsapp.models.whatsapp_session import mask_wa_phone

from .pixel_event_outbox import _PIXEL_OUTBOX_TOKEN


_SUBMISSION_TOKEN = object()
_DZ_MOBILE_CANONICAL_RE = re.compile(r'^0[567]\d{8}$')


def normalize_and_validate_dz_mobile(phone_str):
    """Validate Algerian mobile phone (05/06/07 + 8 digits) and return canonical 10-digit string."""
    if not phone_str or not isinstance(phone_str, str):
        raise ValidationError(_('A valid Algerian mobile number (05 / 06 / 07 + 8 digits) is required.'))
    digits = re.sub(r'\D', '', phone_str.strip())
    if digits.startswith('00213') and len(digits) == 14:
        digits = '0' + digits[5:]
    elif digits.startswith('213') and len(digits) == 12:
        digits = '0' + digits[3:]
    elif len(digits) == 9 and digits[0] in ('5', '6', '7'):
        digits = '0' + digits
    if not _DZ_MOBILE_CANONICAL_RE.match(digits):
        raise ValidationError(_(
            'Invalid Algerian mobile phone number. Expected 05, 06, or 07 followed by 8 digits.'
        ))
    return digits


class Alter3dCodSubmission(models.Model):
    """P21-02: 1-step Algerian COD funnel order submission with PRO-08 risk scoring & CAPI/TikTok pixel queueing."""

    _name = 'alter3d.cod.submission'
    _description = 'ALTER3D 1-Step COD Funnel Order Submission'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'id desc'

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

    _GUARDED_SUBMISSION_FIELDS = frozenset({
        'state',
        'partner_id',
        'sale_order_id',
        'product_subtotal_dzd',
        'shipping_fee_dzd',
        'total_cod_dzd',
        'cod_risk_level',
        'cod_risk_reason',
        'deposit_required',
        'deposit_required_dzd',
        'processed_at',
    })

    name = fields.Char(string='Submission Ref', required=True, copy=False, default='New', readonly=True)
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
    funnel_id = fields.Many2one(
        'alter3d.cod.funnel',
        string='COD Funnel',
        required=True,
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    idempotency_key = fields.Char(
        string='Submission Idempotency Key',
        required=True,
        index=True,
        copy=False,
    )

    # 1-Step Algerian COD Form Fields (RC-4: tracking=False on raw phone/email!)
    customer_name = fields.Char(string='Customer Full Name', required=True)
    customer_phone = fields.Char(string='Algerian Phone (05/06/07...)', required=True, tracking=False, copy=False)
    customer_phone_normalized = fields.Char(
        string='Normalized Phone',
        compute='_compute_customer_phone_normalized',
        store=True,
        index=True,
    )
    customer_phone_masked = fields.Char(
        string='Phone (Masked)',
        compute='_compute_customer_phone_masked',
    )
    customer_email = fields.Char(string='Email (Optional)', tracking=False, copy=False)

    wilaya_id = fields.Many2one(
        'alter3d.dz.wilaya',
        string='Destination Wilaya (01-58)',
        required=True,
        index=True,
        ondelete='restrict',
    )
    commune_id = fields.Many2one(
        'alter3d.dz.commune',
        string='Commune / Stop-Desk Hub',
        domain="[('wilaya_id', '=', wilaya_id)]",
        ondelete='restrict',
    )
    delivery_type = fields.Selection(
        selection=[
            ('home', 'Home Delivery (À Domicile)'),
            ('stop_desk', 'Stop-Desk Pickup (Bureau Courier)'),
        ],
        string='Delivery Mode',
        required=True,
        default='home',
        tracking=True,
    )
    street_address = fields.Char(string='Delivery Address')
    quantity_offer_code = fields.Char(string='Quantity Offer Code', default='qty_1')
    quantity = fields.Float(string='Quantity', required=True, default=1.0)
    coupon_code = fields.Char(string='Promo Coupon Code')
    wa_consent_granted = fields.Boolean(
        string='Granted Transactional WhatsApp Updates (R-21)',
        default=False,
    )

    # Attribution Metadata (Optional browser cookies for CAPI/TikTok match quality)
    source_url = fields.Char(string='Landing Page URL')
    fbp_cookie = fields.Char(string='Meta _fbp', copy=False)
    fbc_cookie = fields.Char(string='Meta _fbc', copy=False)
    ttclid = fields.Char(string='TikTok ttclid', copy=False)

    # Server-Computed Outcome & PRO-08 Risk Fields (Guarded RC-2)
    partner_id = fields.Many2one(
        'res.partner',
        string='Customer Record',
        check_company=True,
        readonly=True,
        copy=False,
        ondelete='restrict',
    )
    sale_order_id = fields.Many2one(
        'sale.order',
        string='Draft Sales Order',
        check_company=True,
        readonly=True,
        copy=False,
        ondelete='restrict',
    )
    product_subtotal_dzd = fields.Monetary(string='Product Subtotal (DA)', currency_field='currency_id', readonly=True, copy=False)
    shipping_fee_dzd = fields.Monetary(string='Shipping Fee (DA)', currency_field='currency_id', readonly=True, copy=False)
    total_cod_dzd = fields.Monetary(string='Total COD (DA)', currency_field='currency_id', readonly=True, copy=False)

    cod_risk_level = fields.Selection(
        selection=COD_RISK_SELECTION,
        string='PRO-08 Fake-COD Risk',
        readonly=True,
        copy=False,
        index=True,
    )
    cod_risk_reason = fields.Char(string='PRO-08 Risk Rationale', readonly=True, copy=False)
    deposit_required = fields.Boolean(string='PRO-08 Deposit Required', readonly=True, copy=False, default=False)
    deposit_required_dzd = fields.Monetary(string='PRO-08 Deposit Amount (DA)', currency_field='currency_id', readonly=True, copy=False)

    state = fields.Selection(
        selection=[
            ('received', 'Received'),
            ('order_created', 'Draft COD Order Created'),
            ('high_risk_hold', 'High-Risk COD Hold (PRO-08)'),
            ('rejected', 'Rejected'),
        ],
        string='Submission State',
        required=True,
        default='received',
        readonly=True,
        index=True,
        tracking=True,
    )
    processed_at = fields.Datetime(string='Processed At', readonly=True, copy=False)
    pixel_event_ids = fields.One2many(
        'alter3d.pixel.event.outbox',
        'submission_id',
        string='Queued Pixel Events',
        readonly=True,
    )

    _company_submission_idem_uniq = models.Constraint(
        'unique(company_id, idempotency_key)',
        'COD funnel submission idempotency key must be unique per company.',
    )

    @api.depends('customer_phone')
    def _compute_customer_phone_normalized(self):
        for rec in self:
            raw = rec.sudo().customer_phone or ''
            digits = re.sub(r'\D', '', raw.strip())
            if digits.startswith('00213') and len(digits) == 14:
                digits = '0' + digits[5:]
            elif digits.startswith('213') and len(digits) == 12:
                digits = '0' + digits[3:]
            elif len(digits) == 9 and digits[0] in ('5', '6', '7'):
                digits = '0' + digits
            rec.customer_phone_normalized = digits or False

    @api.depends('customer_phone')
    def _compute_customer_phone_masked(self):
        for rec in self:
            rec.customer_phone_masked = mask_wa_phone(rec.sudo().customer_phone or '')

    @api.model
    @api.private
    def _assert_submission_actor(self, company_id):
        if not self.env.registry.ready or self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if not user or not user.active or company_id not in user.company_ids.ids or company_id not in self.env.companies.ids:
            raise AccessError(_('Cross-company COD submission access is forbidden.'))
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
            or user.has_group('alter3d_security.group_alter3d_sales')
        ):
            raise AccessError(_('Only Owner, Manager, or Sales may create or process COD funnel submissions.'))
        return True

    @api.private
    def _write_submission_guarded(self, vals, _token=None):
        if _token is not _SUBMISSION_TOKEN:
            raise AccessError(_('RC-2: Direct mutation of COD submission state or risk results is forbidden.'))
        return super(Alter3dCodSubmission, self.sudo()).write(vals)

    @api.constrains('customer_phone', 'wilaya_id', 'commune_id', 'delivery_type', 'quantity')
    def _check_submission_fields(self):
        for rec in self.sudo():
            normalize_and_validate_dz_mobile(rec.customer_phone)
            if rec.quantity <= 0.0:
                raise ValidationError(_('COD submission quantity must be strictly positive.'))
            if rec.commune_id and rec.wilaya_id and rec.commune_id.wilaya_id != rec.wilaya_id:
                raise ValidationError(_('Selected Commune must belong to the selected destination Wilaya.'))
            if rec.delivery_type == 'stop_desk' and rec.wilaya_id and not rec.wilaya_id.has_stop_desk:
                raise ValidationError(_(
                    'Stop-Desk delivery is not available for Wilaya %s.'
                ) % rec.wilaya_id.display_name)

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        prepared = []
        for vals in vals_list:
            v = dict(vals)
            cid = int(v.get('company_id') or self.env.company.id)
            self._assert_submission_actor(cid)
            if not self.env.su and (self._GUARDED_SUBMISSION_FIELDS & set(v)):
                if set(v.keys()) & (self._GUARDED_SUBMISSION_FIELDS - {'state'}) or v.get('state', 'received') != 'received':
                    raise AccessError(_('RC-2: COD submissions must start in Received state without forged risk/order values.'))
            norm_phone = normalize_and_validate_dz_mobile(v.get('customer_phone'))
            v['customer_phone'] = norm_phone
            if not v.get('name') or v['name'] == 'New':
                v['name'] = seq.next_by_code('alter3d.cod.submission') or 'COD/NEW'
            if not v.get('idempotency_key'):
                v['idempotency_key'] = self._compute_deterministic_idem_key(
                    company_id=cid,
                    funnel_id=v.get('funnel_id'),
                    norm_phone=norm_phone,
                    wilaya_id=v.get('wilaya_id'),
                    commune_id=v.get('commune_id'),
                    delivery_type=v.get('delivery_type') or 'home',
                    offer_code=v.get('quantity_offer_code') or 'qty_1',
                    qty=v.get('quantity') or 1.0,
                )
            prepared.append(v)
        return super().create(prepared)

    def write(self, vals):
        if self._GUARDED_SUBMISSION_FIELDS & set(vals):
            raise AccessError(_('RC-2: Direct modification of COD submission outcome or risk fields is forbidden.'))
        if any(rec.state in ('order_created', 'high_risk_hold') for rec in self.sudo()):
            raise AccessError(_('Processed COD submissions are immutable commercial records.'))
        for rec in self:
            cid = int(vals.get('company_id') or rec.company_id.id)
            self._assert_submission_actor(cid)
        return super().write(vals)

    def unlink(self):
        for rec in self:
            self._assert_submission_actor(rec.company_id.id)
            if rec.sudo().sale_order_id or rec.state in ('order_created', 'high_risk_hold'):
                raise ValidationError(_('Processed COD submissions linked to orders cannot be deleted.'))
        return super().unlink()

    @api.model
    @api.private
    def _compute_deterministic_idem_key(
        self,
        company_id,
        funnel_id,
        norm_phone,
        wilaya_id,
        commune_id,
        delivery_type,
        offer_code,
        qty,
    ):
        today_str = str(fields.Date.context_today(self))
        raw = f'{company_id}|{funnel_id}|{norm_phone}|{wilaya_id}|{commune_id or 0}|{delivery_type}|{offer_code}|{float(qty or 1.0):.2f}|{today_str}'
        digest = hashlib.sha256(raw.encode('utf-8')).hexdigest()[:20].upper()
        return f'COD-{company_id}-{funnel_id}-{digest}'

    @api.model
    def submit_cod_order(self, funnel, vals):
        """Atomic idempotent 1-step COD submission entry point: deduplicates retries cleanly."""
        funnel_rec = funnel if isinstance(funnel, models.BaseModel) else self.env['alter3d.cod.funnel'].browse(int(funnel))
        funnel_rec.ensure_one()
        cid = funnel_rec.company_id.id
        self._assert_submission_actor(cid)
        funnel_rec.check_access('read')

        payload = dict(vals or {})
        norm_phone = normalize_and_validate_dz_mobile(payload.get('customer_phone'))
        wilaya_id = payload.get('wilaya_id')
        if isinstance(wilaya_id, models.BaseModel):
            wilaya_id = wilaya_id.id
        commune_id = payload.get('commune_id') or False
        if isinstance(commune_id, models.BaseModel):
            commune_id = commune_id.id
        delivery_type = payload.get('delivery_type') or 'home'
        raw_offer_code = (payload.get('quantity_offer_code') or '').strip() or False
        raw_qty = payload.get('quantity')
        resolved_offer = funnel_rec._resolve_quantity_offer(
            offer_code=raw_offer_code,
            qty=float(raw_qty) if raw_qty is not None else None,
        )
        offer_code = resolved_offer['code']
        qty = float(resolved_offer['qty'])

        idem_key = (payload.get('idempotency_key') or '').strip() or self._compute_deterministic_idem_key(
            company_id=cid,
            funnel_id=funnel_rec.id,
            norm_phone=norm_phone,
            wilaya_id=wilaya_id,
            commune_id=commune_id,
            delivery_type=delivery_type,
            offer_code=offer_code,
            qty=qty,
        )

        # Idempotent retry guard: return existing processed submission without duplicating partner/order/pixels!
        existing = self.sudo().search([
            ('company_id', '=', cid),
            ('idempotency_key', '=', idem_key),
        ], limit=1)
        if existing:
            if existing.state == 'received':
                existing.with_company(cid).action_process_submission()
            return self.with_company(cid).browse(existing.id)

        create_vals = {
            'company_id': cid,
            'currency_id': funnel_rec.currency_id.id,
            'funnel_id': funnel_rec.id,
            'idempotency_key': idem_key,
            'customer_name': (payload.get('customer_name') or '').strip(),
            'customer_phone': norm_phone,
            'customer_email': (payload.get('customer_email') or '').strip() or False,
            'wilaya_id': int(wilaya_id or 0),
            'commune_id': int(commune_id) if commune_id else False,
            'delivery_type': delivery_type,
            'street_address': (payload.get('street_address') or '').strip() or False,
            'quantity_offer_code': offer_code,
            'quantity': qty,
            'coupon_code': (payload.get('coupon_code') or '').strip() or False,
            'wa_consent_granted': bool(payload.get('wa_consent_granted', False)),
            'source_url': (payload.get('source_url') or '').strip() or False,
            'fbp_cookie': (payload.get('fbp_cookie') or '').strip() or False,
            'fbc_cookie': (payload.get('fbc_cookie') or '').strip() or False,
            'ttclid': (payload.get('ttclid') or '').strip() or False,
        }
        with self.env.cr.savepoint():
            sub = self.with_company(cid).create(create_vals)
            sub.action_process_submission()
            return sub

    @api.private
    def _quote_submission_shipping(self, subtotal_dzd):
        self.ensure_one()
        funnel = self.funnel_id.sudo()
        storefront = funnel.storefront_id
        acc = storefront._resolve_courier_account() if storefront else False
        if not acc:
            acc = self.env['alter3d.courier.account'].sudo().search([
                ('company_id', '=', self.company_id.id),
                ('courier_code', '=', 'yalidine'),
                ('active', '=', True),
            ], order='is_default desc, id asc', limit=1)
        if acc:
            quote = acc._quote_tariff_for_destination(
                wilaya=self.wilaya_id,
                delivery_type=self.delivery_type,
                commune=self.commune_id,
                cod_amount_dzd=subtotal_dzd,
            )
        else:
            fee = float(
                self.wilaya_id.default_stop_desk_fee_dzd
                if self.delivery_type == 'stop_desk'
                else self.wilaya_id.default_home_fee_dzd
            )
            quote = {
                'shipping_fee_dzd': round(fee, 2),
                'stop_desk_supported': bool(self.wilaya_id.has_stop_desk),
            }
        if self.delivery_type == 'stop_desk' and (not quote['stop_desk_supported'] or not self.wilaya_id.has_stop_desk):
            raise ValidationError(_(
                'Stop-Desk pickup is not supported for Wilaya %s.'
            ) % self.wilaya_id.display_name)
        return round(float(quote['shipping_fee_dzd'] or 0.0), 2)

    def action_process_submission(self):
        """Process COD submission: partner upsert, PRO-08 risk check, draft website COD order & CAPI/TikTok outbox."""
        Outbox = self.env['alter3d.pixel.event.outbox']
        for rec in self:
            self._assert_submission_actor(rec.company_id.id)
            if rec.state in ('order_created', 'high_risk_hold') and rec.sale_order_id:
                continue

            cid = rec.company_id.id
            funnel = rec.funnel_id
            norm_phone = normalize_and_validate_dz_mobile(rec.sudo().customer_phone)
            offer = funnel._resolve_quantity_offer(
                offer_code=rec.quantity_offer_code,
                qty=rec.quantity if not rec.quantity_offer_code else None,
            )

            with self.env.cr.savepoint():
                # 1. Create or reuse strictly company-scoped customer res.partner
                Partner = self.env['res.partner'].with_company(cid)
                partner = Partner.sudo().search([
                    ('company_id', '=', cid),
                    ('alter3d_partner_role', '=', 'customer'),
                    ('active', '=', True),
                    '|',
                    ('alter3d_phone_normalized', '=', norm_phone),
                    ('alter3d_wa_phone_normalized', '=', norm_phone),
                ], order='id asc', limit=1)
                if not partner:
                    street_val = (rec.street_address or '').strip()
                    if not street_val:
                        street_val = rec.commune_id.name if rec.commune_id else rec.wilaya_id.name
                    p_vals = {
                        'name': rec.customer_name.strip(),
                        'company_id': cid,
                        'alter3d_partner_role': 'customer',
                        'customer_rank': 1,
                        'supplier_rank': 0,
                        'phone': norm_phone,
                        'email': rec.sudo().customer_email or False,
                        'street': street_val,
                        'city': rec.wilaya_id.name,
                        'alter3d_first_source': 'website',
                    }
                    if rec.wa_consent_granted:
                        p_vals.update({
                            'alter3d_wa_phone': norm_phone,
                            'alter3d_wa_link_state': 'linked',
                            'alter3d_wa_transactional_consent': 'granted',
                            'alter3d_wa_opt_out': False,
                        })
                    partner = Partner.create(p_vals)
                else:
                    partner = Partner.browse(partner.id)

                # 2. Compute shipping fee & subtotal
                product_sub = offer['line_subtotal_dzd']
                ship_fee = rec._quote_submission_shipping(product_sub)
                total_cod = round(product_sub + ship_fee, 2)

                # 3. Create draft website COD sale.order
                so_vals = {
                    'company_id': cid,
                    'partner_id': partner.id,
                    'alter3d_order_channel': 'website',
                    'is_cod': True,
                    'alter3d_storefront_id': funnel.storefront_id.id if funnel.storefront_id else False,
                    'alter3d_wilaya_id': rec.wilaya_id.id,
                    'alter3d_commune_id': rec.commune_id.id if rec.commune_id else False,
                    'alter3d_delivery_type': rec.delivery_type,
                    'alter3d_shipping_fee_dzd': ship_fee,
                    'client_order_ref': rec.name,
                    'order_line': [
                        Command.create({
                            'product_id': funnel.hero_product_id.id,
                            'name': f'{funnel.hero_product_id.display_name} — {offer["label"]}',
                            'product_uom_qty': offer['qty'],
                            'price_unit': offer['unit_price_dzd'],
                            'discount': offer['discount_pct'],
                        }),
                    ],
                }
                if 'alter3d_is_cod_order' in self.env['sale.order']._fields:
                    so_vals['alter3d_is_cod_order'] = True

                order = self.env['sale.order'].with_company(cid).create(so_vals)

                if rec.coupon_code and rec.coupon_code.strip():
                    coupon = self.env['alter3d.promo.coupon'].sudo().search([
                        ('company_id', '=', cid),
                        ('code', '=', rec.coupon_code.strip().upper()),
                    ], limit=1)
                    if not coupon:
                        raise ValidationError(_('Promo coupon "%s" does not exist for this company.') % rec.coupon_code.strip().upper())
                    self.env['alter3d.promo.coupon'].with_company(cid).browse(coupon.id).action_apply_to_sale_order(order)
                    product_sub = round(float(order.amount_total or 0.0), 2)
                    ship_fee = round(float(order.alter3d_shipping_fee_dzd or 0.0), 2)
                    total_cod = round(product_sub + ship_fee, 2)

                # 4. Run PRO-08 Fake-COD & Retour Risk Scorer
                risk_res = self.env['alter3d.cod.risk.scorer'].score_cod_risk(
                    company_id=cid,
                    partner_id=partner.id,
                    wilaya_id=rec.wilaya_id.id,
                    commune_id=rec.commune_id.id if rec.commune_id else False,
                    amount_total=total_cod,
                    paid_amount=0.0,
                )
                deposit_req = bool(risk_res['risk_level'] == 'high_deposit_required')
                deposit_amt = 0.0
                if deposit_req and total_cod > 0.0:
                    sf = funnel.storefront_id
                    dep_pct = float(sf.high_risk_cod_deposit_pct if sf else 20.0)
                    min_dep = float(sf.high_risk_cod_min_deposit_dzd if sf else 1000.0)
                    deposit_amt = round(min(total_cod, max(round(total_cod * (dep_pct / 100.0), 2), min_dep)), 2)

                new_state = 'high_risk_hold' if deposit_req else 'order_created'
                rec._write_submission_guarded(
                    {
                        'partner_id': partner.id,
                        'sale_order_id': order.id,
                        'product_subtotal_dzd': product_sub,
                        'shipping_fee_dzd': ship_fee,
                        'total_cod_dzd': total_cod,
                        'cod_risk_level': risk_res['risk_level'],
                        'cod_risk_reason': risk_res['reason'],
                        'deposit_required': deposit_req,
                        'deposit_required_dzd': deposit_amt,
                        'state': new_state,
                        'processed_at': fields.Datetime.now(),
                    },
                    _token=_SUBMISSION_TOKEN,
                )

                # 5. Queue deduplicated server-side Meta CAPI & TikTok Events API outbox rows
                # High-risk COD submissions queue Lead ONLY (avoid training ad algorithms on fake COD);
                # Normal low/medium risk COD submissions queue Purchase (and Lead if track_lead_event).
                event_names = ['Lead'] if deposit_req else (['Purchase', 'Lead'] if funnel.track_lead_event else ['Purchase'])
                platforms_to_queue = []
                if (funnel.meta_pixel_id or '').strip():
                    platforms_to_queue.append(('meta_capi', funnel.meta_pixel_id.strip()))
                if (funnel.tiktok_pixel_id or '').strip():
                    platforms_to_queue.append(('tiktok_events', funnel.tiktok_pixel_id.strip()))

                prod_ref = funnel.hero_product_id.default_code or f'PROD-{funnel.hero_product_id.id}'
                for platform, px_id in platforms_to_queue:
                    for ev_name in event_names:
                        ev_id = f'EVT-{platform[:4].upper()}-{ev_name.upper()}-{cid}-{rec.idempotency_key}'
                        Outbox._queue_deduplicated_event(
                            funnel=funnel,
                            platform=platform,
                            event_name=ev_name,
                            event_id=ev_id,
                            pixel_id=px_id,
                            event_value_dzd=total_cod,
                            raw_phone=norm_phone,
                            raw_email=rec.sudo().customer_email or '',
                            submission=rec,
                            sale_order=order,
                            product_ref=prod_ref,
                            quantity=offer['qty'],
                            source_url=rec.source_url or '',
                            fbp=rec.fbp_cookie or '',
                            fbc=rec.fbc_cookie or '',
                            ttclid=rec.ttclid or '',
                            _token=_PIXEL_OUTBOX_TOKEN,
                        )

                # Recompute funnel conversion stats
                funnel.sudo()._compute_funnel_conversion_stats()

                # RC-4 audit log: ZERO raw phone or email in details
                self.env['alter3d.audit.log'].log_event(
                    company=rec.company_id,
                    event_code='COD_FUNNEL_SUBMISSION_PROCESSED',
                    summary=f'COD submission {rec.name} -> {order.name} ({new_state})',
                    res_model=rec._name,
                    res_id=rec.id,
                    details={
                        'submission_ref': rec.name,
                        'funnel_slug': funnel.slug,
                        'order_id': order.id,
                        'order_ref': order.name,
                        'wilaya_code': rec.wilaya_id.code,
                        'delivery_type': rec.delivery_type,
                        'cod_risk_level': risk_res['risk_level'],
                        'deposit_required': deposit_req,
                        'total_cod_dzd': total_cod,
                    },
                )
        return True
