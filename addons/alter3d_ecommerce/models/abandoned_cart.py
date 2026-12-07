from datetime import timedelta

from odoo import Command, SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from odoo.addons.alter3d_whatsapp.models.whatsapp_session import (
    STOP_KEYWORDS,
    mask_wa_phone,
    normalize_wa_phone,
)


_CART_STATE_TOKEN = object()


class Alter3dAbandonedCart(models.Model):
    """P20-05 / PRO-12 / R-21: Abandoned checkout recovery tracker, consent-gated Darja WA queue & 1-click SO conversion."""

    _name = 'alter3d.abandoned.cart'
    _description = 'ALTER3D Abandoned Cart & Checkout Recovery'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'abandoned_at desc, id desc'

    _alter3d_company_excluded_fields = frozenset({
        'company_id',
        'create_uid',
        'write_uid',
        'recovered_by',
        'message_ids',
        'message_follower_ids',
        'message_partner_ids',
        'message_main_attachment_id',
        'activity_ids',
        'website_message_ids',
        'rating_ids',
    })

    _GUARDED_CART_FIELDS = frozenset({
        'state',
        'recovery_sent_at',
        'recovery_wa_message_id',
        'converted_order_id',
        'converted_at',
        'recovered_by',
    })

    name = fields.Char(string='Cart Reference', required=True, copy=False, default='New', readonly=True)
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
        string='Storefront',
        check_company=True,
        index=True,
        ondelete='set null',
    )
    cart_token = fields.Char(string='Cart Session Token', required=True, index=True, copy=False)
    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    customer_name = fields.Char(string='Checkout Name')
    # RC-4: Never track raw customer phone in mail.message chatter
    customer_phone = fields.Char(string='Checkout Phone', tracking=False, copy=False)
    customer_phone_masked = fields.Char(string='Phone (Masked)', compute='_compute_phone_masked')

    wilaya_id = fields.Many2one('alter3d.dz.wilaya', string='Wilaya (01-58)', ondelete='restrict')
    commune_id = fields.Many2one(
        'alter3d.dz.commune',
        string='Commune',
        domain="[('wilaya_id', '=', wilaya_id)]",
        ondelete='restrict',
    )
    delivery_type = fields.Selection(
        selection=[
            ('home', 'Home Delivery (À Domicile)'),
            ('stop_desk', 'Stop-Desk Pickup (Bureau)'),
        ],
        string='Delivery Mode',
        required=True,
        default='home',
    )
    street_address = fields.Char(string='Delivery Address')
    coupon_code = fields.Char(string='Coupon Code')
    abandoned_at = fields.Datetime(
        string='Abandoned At',
        required=True,
        default=fields.Datetime.now,
        index=True,
    )

    line_ids = fields.One2many('alter3d.abandoned.cart.line', 'cart_id', string='Abandoned Cart Lines')
    cart_subtotal_dzd = fields.Monetary(
        string='Cart Subtotal (DA)',
        currency_field='currency_id',
        compute='_compute_cart_totals',
        store=True,
    )
    estimated_shipping_dzd = fields.Monetary(
        string='Est. Shipping Fee (DA)',
        currency_field='currency_id',
        compute='_compute_cart_totals',
        store=True,
    )
    estimated_total_dzd = fields.Monetary(
        string='Est. Total COD (DA)',
        currency_field='currency_id',
        compute='_compute_cart_totals',
        store=True,
    )

    state = fields.Selection(
        selection=[
            ('open', 'Abandoned / Open'),
            ('recovery_sent', '30-Min WhatsApp Queued'),
            ('converted', 'Converted to Order'),
            ('expired', 'Expired / Closed'),
        ],
        string='Recovery State',
        required=True,
        default='open',
        readonly=True,
        index=True,
        tracking=True,
    )
    recovery_sent_at = fields.Datetime(string='Recovery Queued At', readonly=True, copy=False)
    recovery_wa_message_id = fields.Many2one(
        'alter3d.whatsapp.message',
        string='Recovery WhatsApp Message',
        check_company=True,
        readonly=True,
        copy=False,
        ondelete='set null',
    )
    converted_order_id = fields.Many2one(
        'sale.order',
        string='Recovered Sales Order',
        check_company=True,
        readonly=True,
        copy=False,
        ondelete='set null',
    )
    converted_at = fields.Datetime(string='Converted At', readonly=True, copy=False)
    recovered_by = fields.Many2one('res.users', string='Recovered By', readonly=True, copy=False)

    _company_cart_token_uniq = models.Constraint(
        'unique(company_id, cart_token)',
        'Abandoned cart token must be unique per company.',
    )

    def _compute_phone_masked(self):
        for rec in self:
            raw = rec.sudo().customer_phone or (rec.partner_id.sudo().phone if rec.partner_id else '')
            rec.customer_phone_masked = mask_wa_phone(raw)

    @api.depends('line_ids.subtotal_dzd', 'wilaya_id', 'delivery_type')
    def _compute_cart_totals(self):
        for rec in self:
            sub = round(sum(float(l.subtotal_dzd or 0.0) for l in rec.line_ids), 2)
            ship = 0.0
            if rec.wilaya_id:
                ship = float(
                    rec.wilaya_id.default_stop_desk_fee_dzd
                    if rec.delivery_type == 'stop_desk'
                    else rec.wilaya_id.default_home_fee_dzd
                )
            rec.cart_subtotal_dzd = sub
            rec.estimated_shipping_dzd = round(ship, 2)
            rec.estimated_total_dzd = round(sub + ship, 2)

    @api.model
    @api.private
    def _assert_cart_actor(self, company_id):
        if not self.env.registry.ready or self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if not user or not user.active or company_id not in user.company_ids.ids or company_id not in self.env.companies.ids:
            raise AccessError(_('Cross-company abandoned cart access is forbidden.'))
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
            or user.has_group('alter3d_security.group_alter3d_sales')
        ):
            raise AccessError(_('Only Owner, Manager, or Sales may manage abandoned carts and recovery actions.'))
        return True

    @api.private
    def _write_cart_guarded(self, vals, _token=None):
        if _token is not _CART_STATE_TOKEN:
            raise AccessError(_('RC-2: Direct mutation of abandoned cart recovery state is forbidden.'))
        return super(Alter3dAbandonedCart, self.sudo()).write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        prepared = []
        for vals in vals_list:
            v = dict(vals)
            cid = int(v.get('company_id') or self.env.company.id)
            self._assert_cart_actor(cid)
            if not self.env.su and (self._GUARDED_CART_FIELDS & set(v)):
                if set(v.keys()) & (self._GUARDED_CART_FIELDS - {'state'}) or v.get('state', 'open') != 'open':
                    raise AccessError(_('RC-2: Abandoned carts must be created in Open state without forged recovery metadata.'))
            if not v.get('name') or v['name'] == 'New':
                v['name'] = seq.next_by_code('alter3d.abandoned.cart') or 'CART/NEW'
            if not v.get('cart_token'):
                v['cart_token'] = f"CTK-{cid}-{v['name']}"
            prepared.append(v)
        return super().create(prepared)

    def write(self, vals):
        if self._GUARDED_CART_FIELDS & set(vals):
            raise AccessError(_('RC-2: Direct modification of abandoned cart recovery state is forbidden.'))
        for rec in self:
            cid = int(vals.get('company_id') or rec.company_id.id)
            self._assert_cart_actor(cid)
        return super().write(vals)

    def unlink(self):
        for rec in self:
            self._assert_cart_actor(rec.company_id.id)
            if rec.state in ('recovery_sent', 'converted'):
                raise ValidationError(_('Recovered or converted abandoned carts cannot be deleted.'))
        return super().unlink()

    def action_queue_darja_whatsapp_recovery(self, min_age_minutes=None):
        """PRO-12 / R-21: Queue idempotent 30-min Darja WhatsApp recovery strictly gated on customer consent."""
        WaMsg = self.env['alter3d.whatsapp.message']
        results = WaMsg
        now_dt = fields.Datetime.now()

        for rec in self:
            self._assert_cart_actor(rec.company_id.id)
            if rec.state == 'recovery_sent' and rec.recovery_wa_message_id:
                results |= rec.recovery_wa_message_id
                continue
            if rec.state in ('converted', 'expired'):
                raise ValidationError(_('Cart %s is already converted or expired.') % rec.name)

            delay_min = (
                int(min_age_minutes)
                if min_age_minutes is not None
                else int(rec.storefront_id.abandoned_cart_delay_minutes or 30)
            )
            cutoff = now_dt - timedelta(minutes=max(1, delay_min))
            if rec.abandoned_at and rec.abandoned_at > cutoff:
                raise ValidationError(_(
                    'PRO-12: Cart %(cart)s was abandoned less than %(mins)s minutes ago; wait before queuing recovery.'
                ) % {'cart': rec.name, 'mins': delay_min})

            partner = rec.partner_id
            if not partner or partner.company_id.id != rec.company_id.id or partner.alter3d_partner_role != 'customer':
                raise ValidationError(_(
                    'R-21 / PRO-12: Abandoned cart recovery requires a linked same-company Customer record.'
                ))

            # STRICT R-21 consent & STOP opt-out verification BEFORE any DB mutation (RC-5)
            if (
                partner.alter3d_wa_opt_out
                or partner.alter3d_wa_transactional_consent == 'refused'
                or (partner.alter3d_wa_opt_out_keyword or '').upper() in STOP_KEYWORDS
            ):
                raise ValidationError(_(
                    'R-21 / PRO-12: Customer has opted out (STOP / Refused); WhatsApp recovery is blocked.'
                ))
            if partner.alter3d_wa_transactional_consent != 'granted':
                raise ValidationError(_(
                    'R-21 / PRO-12: Customer transactional WhatsApp consent must be Granted before cart recovery.'
                ))

            idem_key = f'PRO12-CART-{rec.company_id.id}-{rec.id}'
            existing = WaMsg.sudo().search([
                ('company_id', '=', rec.company_id.id),
                ('idempotency_key', '=', idem_key),
            ], limit=1)
            if existing:
                if rec.state != 'recovery_sent':
                    rec._write_cart_guarded(
                        {
                            'state': 'recovery_sent',
                            'recovery_sent_at': existing.create_date or now_dt,
                            'recovery_wa_message_id': existing.id,
                        },
                        _token=_CART_STATE_TOKEN,
                    )
                results |= existing
                continue

            with self.env.cr.savepoint():
                session = self.env['alter3d.whatsapp.session']._get_or_create_company_session(rec.company_id)
                lang = partner.alter3d_wa_language or 'fr'
                wilaya_label = rec.wilaya_id.name if rec.wilaya_id else 'votre wilaya'
                total_str = f'{float(rec.estimated_total_dzd or rec.cart_subtotal_dzd or 0.0):.0f}'
                if lang == 'ar':
                    body = (
                        f'سلام {partner.name}، لاحظنا بلي خليت سلة الشراء {rec.name} ({total_str} دج - {wilaya_label}) '
                        f'قبل ما تكمل الطلب. رد علينا بـ "نعم" باش نأكدوهلك ونبعثوهلك في أقرب وقت!'
                    )
                else:
                    body = (
                        f'Salam {partner.name}, votre panier {rec.name} ({total_str} DA — {wilaya_label}) '
                        f'vous attend toujours ! Répondez "OUI" si vous souhaitez confirmer votre commande COD.'
                    )

                phone = partner.sudo().alter3d_wa_phone or partner.sudo().phone or rec.sudo().customer_phone or ''
                wa_msg = WaMsg.with_company(rec.company_id.id).create({
                    'company_id': rec.company_id.id,
                    'session_id': session.id,
                    'template_family': 'order_received',
                    'message_category': 'transactional',
                    'is_promotional': False,
                    'is_broadcast': False,
                    'partner_id': partner.id,
                    'recipient_phone': phone,
                    'language': lang,
                    'rendered_body': body,
                    'typing_delay_sec': 7,
                    'idempotency_key': idem_key,
                })
                rec._write_cart_guarded(
                    {
                        'state': 'recovery_sent',
                        'recovery_sent_at': now_dt,
                        'recovery_wa_message_id': wa_msg.id,
                    },
                    _token=_CART_STATE_TOKEN,
                )
                self.env['alter3d.audit.log'].log_event(
                    company=rec.company_id,
                    event_code='ECOMMERCE_CART_RECOVERY_QUEUED',
                    summary=f'PRO-12 Darja WhatsApp recovery queued for abandoned cart {rec.name}',
                    res_model=rec._name,
                    res_id=rec.id,
                    details={
                        'cart_ref': rec.name,
                        'whatsapp_message_id': wa_msg.id,
                        'partner_id': partner.id,
                    },
                )
                results |= wa_msg

        return results

    def action_ui_queue_recovery(self):
        self.action_queue_darja_whatsapp_recovery()
        return True

    @api.model
    def action_scan_due_abandoned_carts(self, company=None, min_age_minutes=30):
        """Batch PRO-12 scanner queueing Darja WhatsApp recoveries only for consented >=30m carts."""
        co = company if isinstance(company, models.BaseModel) else (
            self.env['res.company'].browse(int(company)) if company else self.env.company
        )
        self._assert_cart_actor(co.id)
        now_dt = fields.Datetime.now()
        cutoff = now_dt - timedelta(minutes=max(1, int(min_age_minutes or 30)))

        candidates = self.with_company(co.id).search([
            ('company_id', '=', co.id),
            ('state', '=', 'open'),
        ], order='id asc')

        queued_cart_ids = []
        queued_msg_ids = []
        skipped_unconsented_ids = []
        skipped_recent_ids = []

        for cart in candidates:
            if cart.abandoned_at and cart.abandoned_at > cutoff:
                skipped_recent_ids.append(cart.id)
                continue
            partner = cart.partner_id
            consented = bool(
                partner
                and partner.company_id.id == co.id
                and partner.alter3d_partner_role == 'customer'
                and not partner.alter3d_wa_opt_out
                and partner.alter3d_wa_transactional_consent == 'granted'
                and (partner.alter3d_wa_opt_out_keyword or '').upper() not in STOP_KEYWORDS
            )
            if not consented:
                skipped_unconsented_ids.append(cart.id)
                continue
            wa_msg = cart.action_queue_darja_whatsapp_recovery(min_age_minutes=min_age_minutes)
            queued_cart_ids.append(cart.id)
            queued_msg_ids.extend(wa_msg.ids)

        return {
            'queued_cart_ids': queued_cart_ids,
            'queued_message_ids': queued_msg_ids,
            'skipped_unconsented_cart_ids': skipped_unconsented_ids,
            'skipped_too_recent_cart_ids': skipped_recent_ids,
        }

    def action_convert_to_sale_order(self):
        """1-click idempotent conversion of an abandoned cart into a draft website COD sale.order."""
        self.ensure_one()
        self._assert_cart_actor(self.company_id.id)

        if self.state == 'converted' and self.converted_order_id:
            return self.converted_order_id
        if self.state == 'expired':
            raise ValidationError(_('Expired abandoned carts cannot be converted into orders.'))
        if not self.line_ids:
            raise ValidationError(_('Abandoned cart %s has no lines to convert.') % self.name)

        with self.env.cr.savepoint():
            partner = self.partner_id
            if not partner:
                norm_phone = normalize_wa_phone(self.sudo().customer_phone or '')
                if not norm_phone:
                    raise ValidationError(_('Link a Customer or provide a valid phone number before converting this cart.'))
                Partner = self.env['res.partner'].with_company(self.company_id.id)
                partner = Partner.sudo().search([
                    ('company_id', '=', self.company_id.id),
                    ('alter3d_partner_role', '=', 'customer'),
                    ('active', '=', True),
                    '|',
                    ('alter3d_phone_normalized', '=', norm_phone),
                    ('alter3d_wa_phone_normalized', '=', norm_phone),
                ], order='id asc', limit=1)
                if not partner:
                    partner = Partner.create({
                        'name': (self.customer_name or f'Client Web {norm_phone[-4:]}').strip(),
                        'company_id': self.company_id.id,
                        'alter3d_partner_role': 'customer',
                        'customer_rank': 1,
                        'phone': norm_phone,
                        'street': self.street_address or '',
                        'alter3d_first_source': 'website',
                    })

            order_line_cmds = []
            for line in self.line_ids:
                if line.bundle_id:
                    for bvals in line.bundle_id.prepare_sale_order_line_vals(bundle_qty=line.quantity):
                        order_line_cmds.append(Command.create(bvals))
                elif line.product_id:
                    order_line_cmds.append(Command.create({
                        'product_id': line.product_id.id,
                        'name': line.product_id.display_name,
                        'product_uom_qty': line.quantity,
                        'price_unit': line.unit_price_dzd,
                    }))

            shipping_fee = self.estimated_shipping_dzd
            if self.storefront_id and self.wilaya_id:
                acc = self.storefront_id._resolve_courier_account()
                if acc:
                    quote = acc._quote_tariff_for_destination(
                        wilaya=self.wilaya_id,
                        delivery_type=self.delivery_type,
                        commune=self.commune_id,
                        cod_amount_dzd=self.cart_subtotal_dzd,
                    )
                    shipping_fee = quote['shipping_fee_dzd']

            so_vals = {
                'company_id': self.company_id.id,
                'partner_id': partner.id,
                'alter3d_order_channel': 'website',
                'is_cod': True,
                'alter3d_storefront_id': self.storefront_id.id if self.storefront_id else False,
                'alter3d_wilaya_id': self.wilaya_id.id if self.wilaya_id else False,
                'alter3d_commune_id': self.commune_id.id if self.commune_id else False,
                'alter3d_delivery_type': self.delivery_type,
                'alter3d_shipping_fee_dzd': shipping_fee,
                'client_order_ref': self.name,
                'order_line': order_line_cmds,
            }
            if 'alter3d_is_cod_order' in self.env['sale.order']._fields:
                so_vals['alter3d_is_cod_order'] = True

            order = self.env['sale.order'].with_company(self.company_id.id).create(so_vals)

            if self.coupon_code and self.coupon_code.strip():
                coupon = self.env['alter3d.promo.coupon'].sudo().search([
                    ('company_id', '=', self.company_id.id),
                    ('code', '=', self.coupon_code.strip().upper()),
                ], limit=1)
                if coupon:
                    self.env['alter3d.promo.coupon'].with_company(self.company_id.id).browse(coupon.id).action_apply_to_sale_order(order)

            self._write_cart_guarded(
                {
                    'partner_id': partner.id,
                    'state': 'converted',
                    'converted_order_id': order.id,
                    'converted_at': fields.Datetime.now(),
                    'recovered_by': self.env.user.id,
                },
                _token=_CART_STATE_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=self.company_id,
                event_code='ECOMMERCE_CART_CONVERTED',
                summary=f'Abandoned cart {self.name} converted to order {order.name}',
                res_model=self._name,
                res_id=self.id,
                details={'cart_ref': self.name, 'order_id': order.id, 'order_ref': order.name},
            )
            return order

    def action_ui_convert_to_sale_order(self):
        self.ensure_one()
        order = self.action_convert_to_sale_order()
        return {
            'name': _('Recovered Sales Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'sale.order',
            'res_id': order.id,
            'view_mode': 'form',
        }

    def action_mark_expired(self):
        for rec in self:
            self._assert_cart_actor(rec.company_id.id)
            if rec.state == 'converted':
                raise ValidationError(_('Converted carts cannot be marked expired.'))
            rec._write_cart_guarded({'state': 'expired'}, _token=_CART_STATE_TOKEN)
        return True


class Alter3dAbandonedCartLine(models.Model):
    """P20-05: Product or bundle item inside an abandoned storefront cart."""

    _name = 'alter3d.abandoned.cart.line'
    _description = 'ALTER3D Abandoned Cart Line'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
    ]
    _check_company_auto = True
    _order = 'id asc'

    cart_id = fields.Many2one(
        'alter3d.abandoned.cart',
        string='Abandoned Cart',
        required=True,
        index=True,
        ondelete='cascade',
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        related='cart_id.company_id',
        store=True,
        readonly=True,
        index=True,
    )
    currency_id = fields.Many2one(
        'res.currency',
        related='cart_id.currency_id',
        store=True,
        readonly=True,
    )
    product_id = fields.Many2one(
        'product.product',
        string='Product',
        check_company=True,
        ondelete='restrict',
    )
    bundle_id = fields.Many2one(
        'alter3d.product.bundle',
        string='Product Bundle',
        check_company=True,
        ondelete='restrict',
    )
    quantity = fields.Float(string='Quantity', required=True, default=1.0)
    unit_price_dzd = fields.Monetary(
        string='Unit Price (DA)',
        currency_field='currency_id',
        compute='_compute_unit_price_dzd',
        store=True,
        readonly=False,
    )
    subtotal_dzd = fields.Monetary(
        string='Line Subtotal (DA)',
        currency_field='currency_id',
        compute='_compute_subtotal_dzd',
        store=True,
    )

    @api.depends('product_id', 'product_id.lst_price', 'bundle_id', 'bundle_id.bundle_price_dzd')
    def _compute_unit_price_dzd(self):
        for line in self:
            if not line.unit_price_dzd:
                if line.bundle_id:
                    line.unit_price_dzd = round(float(line.bundle_id.bundle_price_dzd or 0.0), 2)
                elif line.product_id:
                    line.unit_price_dzd = round(float(line.product_id.lst_price or 0.0), 2)

    @api.depends('quantity', 'unit_price_dzd')
    def _compute_subtotal_dzd(self):
        for line in self:
            line.subtotal_dzd = round(float(line.quantity or 0.0) * float(line.unit_price_dzd or 0.0), 2)

    @api.constrains('product_id', 'bundle_id', 'quantity')
    def _check_cart_line(self):
        for line in self:
            if not line.product_id and not line.bundle_id:
                raise ValidationError(_('Abandoned cart line must reference either a Product or a Bundle.'))
            if line.quantity <= 0.0:
                raise ValidationError(_('Abandoned cart line quantity must be strictly positive.'))
