import json

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


_COUPON_REDEMPTION_TOKEN = object()
_LAUNCH_LOCKED_FIELDS = frozenset({
    'code',
    'company_id',
    'storefront_id',
    'discount_type',
    'discount_value',
    'min_order_dzd',
    'max_discount_dzd',
    'date_start',
    'date_end',
    'max_uses',
    'eligible_partner_id',
})


class Alter3dPromoCoupon(models.Model):
    """P20-04: Discount & promo coupon engine with atomic FOR UPDATE redemption and floor compliance."""

    _name = 'alter3d.promo.coupon'
    _description = 'ALTER3D Promo & Discount Coupon'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'active desc, date_end desc, id desc'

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

    name = fields.Char(string='Promotion Name', required=True, tracking=True)
    code = fields.Char(string='Promo Code', required=True, index=True, tracking=True)
    active = fields.Boolean(string='Active', default=True, tracking=True)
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
        string='Restricted Storefront (Optional)',
        check_company=True,
        ondelete='set null',
    )
    discount_type = fields.Selection(
        selection=[
            ('percentage', 'Percentage Discount (%)'),
            ('fixed_dzd', 'Fixed Discount (DZD)'),
            ('free_shipping', 'Free Shipping (Livraison Gratuite)'),
        ],
        string='Discount Type',
        required=True,
        default='percentage',
        tracking=True,
    )
    discount_value = fields.Float(
        string='Discount Value (% or DA)',
        digits=(12, 2),
        default=10.0,
        tracking=True,
    )
    min_order_dzd = fields.Monetary(
        string='Minimum Order Subtotal (DA)',
        currency_field='currency_id',
        default=0.0,
        tracking=True,
    )
    max_discount_dzd = fields.Monetary(
        string='Max Discount Cap (DA, 0=Unlimited)',
        currency_field='currency_id',
        default=0.0,
    )
    date_start = fields.Datetime(string='Valid From', tracking=True)
    date_end = fields.Datetime(string='Valid Until', tracking=True)
    max_uses = fields.Integer(string='Max Redemptions (0=Unlimited)', default=0, tracking=True)
    usage_count = fields.Integer(string='Redemptions Used', default=0, readonly=True, copy=False)
    remaining_uses = fields.Integer(string='Remaining Uses', compute='_compute_remaining_uses')
    redemption_order_ids = fields.One2many(
        'sale.order',
        'alter3d_promo_coupon_id',
        string='Redeemed Orders',
        readonly=True,
    )
    eligible_partner_id = fields.Many2one(
        'res.partner',
        string='Eligible Customer (Optional)',
        check_company=True,
        index=True,
        ondelete='restrict',
        tracking=True,
        help='When set, only this customer (or its contacts) can use the coupon at quote preview and redemption.',
    )
    launch_entry_id = fields.Many2one(
        'alter3d.launch.entry',
        string='Launch Ticket Entry',
        readonly=True,
        copy=False,
        index=True,
        ondelete='restrict',
        groups='alter3d_security.group_alter3d_owner,alter3d_security.group_alter3d_manager',
    )
    redeemed_at = fields.Datetime(string='Redeemed At (Confirmed Order)', readonly=True, copy=False)
    redemption_state = fields.Selection(
        selection=[
            ('available', 'Available'),
            ('reserved', 'Reserved on Quotation'),
            ('redeemed', 'Redeemed'),
            ('expired', 'Expired'),
            ('inactive', 'Inactive'),
        ],
        string='Redemption Status',
        compute='_compute_redemption_state',
    )

    _company_coupon_code_uniq = models.Constraint(
        'unique(company_id, code)',
        'Promo coupon code must be unique per company.',
    )

    @api.depends('max_uses', 'usage_count')
    def _compute_remaining_uses(self):
        for rec in self:
            if rec.max_uses and rec.max_uses > 0:
                rec.remaining_uses = max(0, rec.max_uses - rec.usage_count)
            else:
                rec.remaining_uses = -1

    @api.depends('active', 'date_end', 'usage_count', 'max_uses', 'redeemed_at', 'redemption_order_ids.state')
    def _compute_redemption_state(self):
        now = fields.Datetime.now()
        for rec in self:
            sudo_rec = rec.sudo()
            orders = sudo_rec.redemption_order_ids
            if sudo_rec.redeemed_at or orders.filtered(lambda o: o.state == 'sale'):
                rec.redemption_state = 'redeemed'
            elif orders.filtered(lambda o: o.state in ('draft', 'sent')):
                rec.redemption_state = 'reserved'
            elif not sudo_rec.active:
                rec.redemption_state = 'inactive'
            elif sudo_rec.date_end and now > sudo_rec.date_end:
                rec.redemption_state = 'expired'
            elif sudo_rec.max_uses and sudo_rec.usage_count >= sudo_rec.max_uses:
                rec.redemption_state = 'redeemed'
            else:
                rec.redemption_state = 'available'

    @api.model
    @api.private
    def _assert_coupon_editor(self, company_id):
        if not self.env.registry.ready or self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if not user or not user.active or company_id not in user.company_ids.ids or company_id not in self.env.companies.ids:
            raise AccessError(_('Cross-company promo coupon modification is forbidden.'))
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        ):
            raise AccessError(_('Only Operational Owners or Managers may create or modify promo coupons.'))
        return True

    @api.model
    @api.private
    def _assert_coupon_redeemer(self, company_id):
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if not user or not user.active or company_id not in user.company_ids.ids or company_id not in self.env.companies.ids:
            raise AccessError(_('Cross-company promo coupon redemption is forbidden.'))
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
            or user.has_group('alter3d_security.group_alter3d_sales')
        ):
            raise AccessError(_('Only Owner, Manager, or Sales may redeem promo coupons on orders.'))
        return True

    @api.constrains(
        'code', 'discount_type', 'discount_value', 'min_order_dzd', 'max_discount_dzd', 'max_uses',
        'date_start', 'date_end', 'launch_entry_id', 'eligible_partner_id',
    )
    def _check_coupon_rules(self):
        for rec in self.sudo():
            code = (rec.code or '').strip().upper()
            if len(code) < 3 or ' ' in code:
                raise ValidationError(_('Promo coupon code must be at least 3 characters with no spaces.'))
            if rec.discount_type == 'percentage':
                if rec.discount_value <= 0.0 or rec.discount_value > 90.0:
                    raise ValidationError(_('Percentage coupon discount must be > 0% and <= 90%.'))
            elif rec.discount_type == 'fixed_dzd':
                if rec.discount_value <= 0.0:
                    raise ValidationError(_('Fixed DZD coupon discount must be strictly positive.'))
            elif rec.discount_value < 0.0:
                raise ValidationError(_('Coupon discount value cannot be negative.'))
            if rec.min_order_dzd < 0.0 or rec.max_discount_dzd < 0.0 or rec.max_uses < 0:
                raise ValidationError(_('Minimum order, max discount cap, and max uses cannot be negative.'))
            if rec.date_start and rec.date_end and rec.date_end < rec.date_start:
                raise ValidationError(_('Coupon Valid Until date must be >= Valid From date.'))
            if rec.launch_entry_id and (
                rec.discount_type != 'percentage'
                or rec.max_uses != 1
                or not rec.eligible_partner_id
                or not rec.date_end
            ):
                raise ValidationError(_('Launch tickets must be one-use percentage coupons bound to one customer with an expiry.'))

    @api.private
    def _write_usage_guarded(self, new_count, _token=None):
        if _token is not _COUPON_REDEMPTION_TOKEN:
            raise AccessError(_('RC-2: Direct mutation of coupon usage_count is forbidden.'))
        return super(Alter3dPromoCoupon, self.sudo()).write({'usage_count': int(new_count)})

    @api.model_create_multi
    def create(self, vals_list):
        prepared = []
        for vals in vals_list:
            v = dict(vals)
            cid = int(v.get('company_id') or self.env.company.id)
            self._assert_coupon_editor(cid)
            if not self.env.su and v.get('usage_count'):
                raise AccessError(_('RC-2: usage_count cannot be pre-set on coupon creation.'))
            if not self.env.su and (v.get('launch_entry_id') or v.get('redeemed_at')):
                raise AccessError(_('Launch tickets are issued by the verified campaign service only.'))
            if v.get('code'):
                v['code'] = str(v['code']).strip().upper()
            prepared.append(v)
        with self.env.cr.savepoint():
            return super().create(prepared)

    def write(self, vals):
        if 'usage_count' in vals:
            raise AccessError(_('RC-2: Direct modification of coupon usage_count is forbidden; redeem via order action.'))
        if not self.env.su:
            if {'launch_entry_id', 'redeemed_at'} & set(vals):
                raise AccessError(_('Launch ticket links and redemption dates are set by the server only.'))
            locked = _LAUNCH_LOCKED_FIELDS & set(vals)
            if locked and any(rec.sudo().launch_entry_id for rec in self):
                raise AccessError(_('Launch ticket terms are fixed at issue; only archiving is allowed.'))
        wvals = dict(vals)
        if wvals.get('code'):
            wvals['code'] = str(wvals['code']).strip().upper()
        for rec in self:
            cid = int(wvals.get('company_id') or rec.company_id.id)
            self._assert_coupon_editor(cid)
        with self.env.cr.savepoint():
            return super().write(wvals)

    def unlink(self):
        for rec in self:
            self._assert_coupon_editor(rec.company_id.id)
            if rec.sudo().usage_count > 0:
                raise ValidationError(_('Cannot delete promo coupon "%s" once redeemed; archive it instead.') % rec.code)
        return super().unlink()

    @api.private
    def _assert_partner_eligible(self, partner_id):
        """Customer-bound coupons accept only that customer or its own contacts/addresses."""
        self.ensure_one()
        rec = self.sudo()
        if not rec.eligible_partner_id:
            return True
        partner = (
            partner_id
            if isinstance(partner_id, models.BaseModel)
            else self.env['res.partner'].sudo().browse(int(partner_id or 0))
        )
        partner = partner.sudo()
        if (
            not partner
            or not partner.exists()
            or partner.commercial_partner_id != rec.eligible_partner_id.commercial_partner_id
        ):
            raise ValidationError(_('Promo coupon "%s" is reserved for another customer.') % rec.code)
        return True

    @api.private
    def _evaluate_for_subtotal(
        self,
        subtotal_dzd,
        shipping_fee_dzd=0.0,
        storefront_id=False,
        min_floor_total_dzd=0.0,
        check_date=None,
        partner_id=False,
    ):
        """Validate coupon eligibility and compute exact promo and shipping discounts (never consumes a use)."""
        self.ensure_one()
        rec = self.sudo()
        now_dt = check_date or fields.Datetime.now()
        subtotal = round(float(subtotal_dzd or 0.0), 2)
        ship_fee = round(max(0.0, float(shipping_fee_dzd or 0.0)), 2)

        if not rec.active:
            raise ValidationError(_('Promo coupon "%s" is inactive.') % rec.code)
        if rec.storefront_id and storefront_id and rec.storefront_id.id != int(storefront_id):
            raise ValidationError(_('Promo coupon "%s" is not valid on this storefront.') % rec.code)
        if rec.date_start and now_dt < rec.date_start:
            raise ValidationError(_('Promo coupon "%s" is not active yet.') % rec.code)
        if rec.date_end and now_dt > rec.date_end:
            raise ValidationError(_('Promo coupon "%s" has expired.') % rec.code)
        if rec.max_uses and rec.max_uses > 0 and rec.usage_count >= rec.max_uses:
            raise ValidationError(_('Promo coupon "%s" has reached its maximum redemption limit.') % rec.code)
        rec._assert_partner_eligible(partner_id)
        if rec.min_order_dzd and subtotal + 0.005 < float(rec.min_order_dzd):
            raise ValidationError(_(
                'Promo coupon "%(code)s" requires a minimum order subtotal of %(min).2f DA.'
            ) % {'code': rec.code, 'min': rec.min_order_dzd})

        promo_discount = 0.0
        shipping_discount = 0.0
        effective_shipping = ship_fee

        if rec.discount_type == 'percentage':
            promo_discount = round(subtotal * (float(rec.discount_value) / 100.0), 2)
            if rec.max_discount_dzd and rec.max_discount_dzd > 0.0:
                promo_discount = min(promo_discount, round(float(rec.max_discount_dzd), 2))
            promo_discount = min(subtotal, promo_discount)
        elif rec.discount_type == 'fixed_dzd':
            promo_discount = round(min(subtotal, float(rec.discount_value)), 2)
            if rec.max_discount_dzd and rec.max_discount_dzd > 0.0:
                promo_discount = min(promo_discount, round(float(rec.max_discount_dzd), 2))
        elif rec.discount_type == 'free_shipping':
            shipping_discount = ship_fee
            effective_shipping = 0.0

        floor_sum = round(float(min_floor_total_dzd or 0.0), 2)
        if floor_sum > 0.0 and (subtotal - promo_discount) + 0.005 < floor_sum:
            raise ValidationError(_(
                'Promo coupon "%(code)s" cannot be applied because the discounted order total '
                '(%(net).2f DA) would drop below the product price floor (%(floor).2f DA).'
            ) % {'code': rec.code, 'net': subtotal - promo_discount, 'floor': floor_sum})

        return {
            'promo_discount_dzd': promo_discount,
            'shipping_discount_dzd': shipping_discount,
            'effective_shipping_fee_dzd': effective_shipping,
        }

    def action_apply_to_sale_order(self, order):
        """Reserve the coupon on a draft/sent sale.order under a PostgreSQL row lock (FOR UPDATE).

        Reservation policy: applying increments usage at once; cancelling or deleting the draft/sent
        order releases the use and restores line discounts; confirming the order consumes it for good.
        """
        self.ensure_one()
        so = order if isinstance(order, models.BaseModel) else self.env['sale.order'].browse(int(order))
        so.ensure_one()
        self._assert_coupon_redeemer(self.company_id.id)

        if so.company_id.id != self.company_id.id:
            raise AccessError(_('Cross-company promo coupon redemption is forbidden.'))
        if so.state not in ('draft', 'sent'):
            raise ValidationError(_('Promo coupons can only be applied to Draft or Sent orders.'))
        if so.sudo().alter3d_promo_coupon_id:
            raise ValidationError(_('Order %s already has promo coupon "%s" redeemed.') % (
                so.name, so.sudo().alter3d_promo_coupon_id.code
            ))

        product_lines = so.order_line.filtered(lambda l: not l.display_type and l.product_id and l.product_uom_qty > 0.0)
        if not product_lines:
            raise ValidationError(_('Add at least one product line before applying a promo coupon.'))

        with self.env.cr.savepoint():
            self.env.cr.execute(
                'SELECT usage_count, max_uses, active FROM alter3d_promo_coupon WHERE id = %s FOR UPDATE',
                (self.id,),
            )
            row = self.env.cr.fetchone()
            if not row:
                raise ValidationError(_('Promo coupon no longer exists.'))
            cur_used, max_uses, is_active = int(row[0] or 0), int(row[1] or 0), bool(row[2])
            self.invalidate_recordset(['usage_count', 'max_uses', 'active'])

            if not is_active:
                raise ValidationError(_('Promo coupon "%s" is inactive.') % self.code)
            if max_uses > 0 and cur_used >= max_uses:
                raise ValidationError(_('Promo coupon "%s" has reached its maximum redemption limit.') % self.code)

            subtotal = round(sum(float(l.price_subtotal or 0.0) for l in product_lines), 2)
            floor_sum = round(
                sum(
                    float(l.product_uom_qty or 0.0)
                    * float(l.product_id.product_tmpl_id.sudo().alter3d_min_sale_price_dzd or 0.0)
                    for l in product_lines
                ),
                2,
            )
            ship_fee = float(so.alter3d_shipping_fee_dzd or 0.0)
            eval_res = self._evaluate_for_subtotal(
                subtotal_dzd=subtotal,
                shipping_fee_dzd=ship_fee,
                storefront_id=so.alter3d_storefront_id.id if so.alter3d_storefront_id else False,
                min_floor_total_dzd=floor_sum,
                partner_id=so.partner_id,
            )

            promo_disc = eval_res['promo_discount_dzd']
            ship_disc = eval_res['shipping_discount_dzd']
            snapshot = {
                'lines': {str(line.id): float(line.discount or 0.0) for line in product_lines},
                'shipping_fee_dzd': ship_fee,
            }

            if self.discount_type in ('percentage', 'fixed_dzd') and promo_disc > 0.0 and subtotal > 0.0:
                extra_ratio = promo_disc / subtotal
                # Pre-check every single line against its individual price floor before mutating (RC-5)
                new_line_discounts = []
                for line in product_lines:
                    cur_disc = float(line.discount or 0.0)
                    combined_factor = (1.0 - cur_disc / 100.0) * (1.0 - extra_ratio)
                    new_disc_pct = round((1.0 - combined_factor) * 100.0, 4)
                    net_unit = round(float(line.price_unit or 0.0) * combined_factor, 2)
                    floor_u = float(line.product_id.product_tmpl_id.sudo().alter3d_min_sale_price_dzd or 0.0)
                    if floor_u > 0.0 and net_unit + 0.005 < floor_u:
                        raise ValidationError(_(
                            'Promo coupon "%(code)s" would drop "%(prod)s" below its minimum floor price (%(floor).2f DA).'
                        ) % {'code': self.code, 'prod': line.product_id.display_name, 'floor': floor_u})
                    new_line_discounts.append((line, new_disc_pct))
                for line, new_disc_pct in new_line_discounts:
                    line.write({'discount': new_disc_pct})

            order_updates = {
                'alter3d_promo_coupon_id': self.id,
                'alter3d_promo_discount_dzd': round(promo_disc + ship_disc, 2),
                'alter3d_free_shipping_applied': bool(self.discount_type == 'free_shipping'),
                'alter3d_promo_restore_json': json.dumps(snapshot, sort_keys=True),
            }
            if self.discount_type == 'free_shipping':
                order_updates['alter3d_shipping_fee_dzd'] = 0.0

            so._alter3d_write_protected(order_updates)
            self._write_usage_guarded(cur_used + 1, _token=_COUPON_REDEMPTION_TOKEN)

            self.env['alter3d.audit.log'].log_event(
                company=self.company_id,
                event_code='PROMO_COUPON_REDEEMED',
                summary=f'Promo coupon {self.code} redeemed on order {so.name}',
                res_model=self._name,
                res_id=self.id,
                details={
                    'coupon_code': self.code,
                    'discount_type': self.discount_type,
                    'order_id': so.id,
                    'order_ref': so.name,
                    'discount_applied_dzd': round(promo_disc + ship_disc, 2),
                    'usage_count': cur_used + 1,
                },
            )
            return {
                'coupon_id': self.id,
                'coupon_code': self.code,
                'order_id': so.id,
                'promo_discount_dzd': promo_disc,
                'shipping_discount_dzd': ship_disc,
                'usage_count': cur_used + 1,
            }

    @api.private
    def _release_from_order(self, order, reason='cancel'):
        """Give back the reserved use of a draft/sent order and restore its pre-coupon pricing."""
        self.ensure_one()
        so = order.sudo()
        if so.alter3d_promo_coupon_id.id != self.id or so.state == 'sale':
            return False
        with self.env.cr.savepoint():
            self.env.cr.execute('SELECT usage_count FROM alter3d_promo_coupon WHERE id = %s FOR UPDATE', (self.id,))
            row = self.env.cr.fetchone()
            cur_used = int(row[0] or 0) if row else 0
            self.invalidate_recordset(['usage_count'])
            try:
                snapshot = json.loads(so.alter3d_promo_restore_json or '{}')
            except ValueError:
                snapshot = {}
            line_discounts = snapshot.get('lines') or {}
            for line in so.order_line:
                key = str(line.id)
                if key in line_discounts:
                    line.write({'discount': float(line_discounts[key])})
            updates = {
                'alter3d_promo_coupon_id': False,
                'alter3d_promo_discount_dzd': 0.0,
                'alter3d_free_shipping_applied': False,
                'alter3d_promo_restore_json': False,
            }
            if so.alter3d_free_shipping_applied and 'shipping_fee_dzd' in snapshot:
                updates['alter3d_shipping_fee_dzd'] = float(snapshot['shipping_fee_dzd'] or 0.0)
            so._alter3d_write_protected(updates)
            self.sudo()._write_usage_guarded(max(0, cur_used - 1), _token=_COUPON_REDEMPTION_TOKEN)
            self.env['alter3d.audit.log'].sudo().log_event(
                company=self.company_id,
                event_code='PROMO_COUPON_RELEASED',
                summary=f'Promo coupon reservation released from order {so.name}',
                res_model=self._name,
                res_id=self.id,
                details={'order_id': so.id, 'order_ref': so.name, 'reason': reason, 'usage_count': max(0, cur_used - 1)},
            )
        return True

    @api.private
    def _revalidate_on_order_confirm(self, order):
        """Re-check eligibility, company, active, expiry, minimum order, and floor before confirming."""
        self.ensure_one()
        rec = self.sudo()
        so = order.sudo()
        if rec.company_id.id != order.company_id.id:
            raise AccessError(_('Cross-company promo coupon redemption is forbidden.'))
        if not rec.active:
            raise ValidationError(_('Promo coupon "%s" is inactive.') % rec.code)
        if rec.storefront_id and order.alter3d_storefront_id and rec.storefront_id.id != order.alter3d_storefront_id.id:
            raise ValidationError(_('Promo coupon "%s" is not valid on this storefront.') % rec.code)
        now_dt = fields.Datetime.now()
        if rec.date_start and now_dt < rec.date_start:
            raise ValidationError(_('Promo coupon "%s" is not active yet.') % rec.code)
        if rec.date_end and now_dt > rec.date_end:
            raise ValidationError(_('Promo coupon "%s" has expired.') % rec.code)
        rec._assert_partner_eligible(order.partner_id.id)

        product_lines = order.order_line.filtered(lambda l: not l.display_type and l.product_id and l.product_uom_qty > 0.0)
        if not product_lines:
            raise ValidationError(_('Add at least one product line before applying a promo coupon.'))

        try:
            snapshot = json.loads(so.alter3d_promo_restore_json or '{}')
        except ValueError:
            snapshot = {}
        line_discounts = snapshot.get('lines') or {}

        pre_subtotal = 0.0
        current_subtotal = 0.0
        floor_sum = 0.0
        line_discount_sum = 0.0
        for line in product_lines:
            qty = float(line.product_uom_qty or 0.0)
            pu = float(line.price_unit or 0.0)
            cur_disc = float(line.discount or 0.0)
            cur_sub = float(line.price_subtotal or 0.0)
            current_subtotal += cur_sub

            floor_u = float(line.product_id.product_tmpl_id.sudo().alter3d_min_sale_price_dzd or 0.0)
            net_unit = round(pu * (1.0 - cur_disc / 100.0), 2)
            if floor_u > 0.0 and net_unit + 0.005 < floor_u:
                raise ValidationError(_(
                    'Promo coupon "%(code)s" would drop "%(prod)s" below its minimum floor price (%(floor).2f DA).'
                ) % {'code': rec.code, 'prod': line.product_id.display_name, 'floor': floor_u})
            floor_sum += qty * floor_u

            key = str(line.id)
            if key in line_discounts:
                pre_disc = float(line_discounts[key])
                pre_sub = round(pu * qty * (1.0 - pre_disc / 100.0), 2)
            else:
                pre_sub = cur_sub
            pre_subtotal += pre_sub
            line_discount_sum += max(0.0, pre_sub - cur_sub)

        pre_subtotal = round(pre_subtotal, 2)
        current_subtotal = round(current_subtotal, 2)
        floor_sum = round(floor_sum, 2)

        if rec.min_order_dzd and pre_subtotal + 0.005 < float(rec.min_order_dzd):
            raise ValidationError(_(
                'Promo coupon "%(code)s" requires a minimum order subtotal of %(min).2f DA.'
            ) % {'code': rec.code, 'min': rec.min_order_dzd})
        if floor_sum > 0.0 and current_subtotal + 0.005 < floor_sum:
            raise ValidationError(_(
                'Promo coupon "%(code)s" cannot be applied because the discounted order total '
                '(%(net).2f DA) would drop below the product price floor (%(floor).2f DA).'
            ) % {'code': rec.code, 'net': current_subtotal, 'floor': floor_sum})

        if rec.discount_type == 'free_shipping':
            orig_ship = float(snapshot.get('shipping_fee_dzd') or 0.0)
            refreshed = round(max(0.0, orig_ship - float(order.alter3d_shipping_fee_dzd or 0.0)), 2)
        else:
            refreshed = round(line_discount_sum, 2)
        if abs(float(so.alter3d_promo_discount_dzd or 0.0) - refreshed) >= 0.005:
            order._alter3d_write_protected({'alter3d_promo_discount_dzd': refreshed})
        return True

    @api.private
    def _mark_redeemed(self, order):
        """Confirmed order consumes the reserved use permanently."""
        self.ensure_one()
        if not self.sudo().redeemed_at:
            super(Alter3dPromoCoupon, self.sudo()).write({'redeemed_at': fields.Datetime.now()})
            self.env['alter3d.audit.log'].sudo().log_event(
                company=self.company_id,
                event_code='PROMO_COUPON_CONSUMED',
                summary=f'Promo coupon consumed by confirmed order {order.name}',
                res_model=self._name,
                res_id=self.id,
                details={'order_id': order.id, 'order_ref': order.name},
            )
        return True
