from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


_PROMO_SERVER_FIELDS = frozenset({
    'alter3d_promo_coupon_id',
    'alter3d_promo_discount_dzd',
    'alter3d_free_shipping_applied',
    'alter3d_promo_restore_json',
})


class SaleOrderEcommerce(models.Model):
    """P20: Link storefront, COD flag, and redeemed promo coupons onto sale.order."""

    _inherit = 'sale.order'

    is_cod = fields.Boolean(
        string='Cash on Delivery (COD)',
        default=True,
        tracking=True,
        help='Marks e-commerce and 1-page funnel orders intended for Algerian Cash-on-Delivery.',
    )
    alter3d_storefront_id = fields.Many2one(
        'alter3d.storefront',
        string='Storefront',
        check_company=True,
        index=True,
        ondelete='set null',
    )
    alter3d_promo_coupon_id = fields.Many2one(
        'alter3d.promo.coupon',
        string='Redeemed Promo Coupon',
        check_company=True,
        readonly=True,
        copy=False,
        ondelete='set null',
    )
    alter3d_promo_discount_dzd = fields.Monetary(
        string='Promo Discount Applied (DA)',
        currency_field='currency_id',
        readonly=True,
        copy=False,
        default=0.0,
    )
    alter3d_free_shipping_applied = fields.Boolean(
        string='Free Shipping Promo Applied',
        readonly=True,
        copy=False,
        default=False,
    )
    alter3d_promo_restore_json = fields.Text(
        string='Pre-Coupon Pricing Snapshot',
        readonly=True,
        copy=False,
    )

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            for vals in vals_list:
                if _PROMO_SERVER_FIELDS & set(vals):
                    raise AccessError(_('Promo coupons are applied with the coupon button only.'))
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su and _PROMO_SERVER_FIELDS & set(vals):
            raise AccessError(_('Promo coupons are applied with the coupon button only.'))
        if 'partner_id' in vals or 'company_id' in vals:
            new_partner = (
                self.env['res.partner'].sudo().browse(int(vals['partner_id'] or 0))
                if 'partner_id' in vals
                else None
            )
            new_company_id = int(vals['company_id'] or 0) if 'company_id' in vals else None
            for order in self:
                coupon = order.sudo().alter3d_promo_coupon_id
                if not coupon:
                    continue
                if new_company_id is not None and new_company_id != order.company_id.id:
                    raise ValidationError(_(
                        'Remove or release promo coupon "%s" before changing the order company.'
                    ) % coupon.code)
                if new_partner is not None and (
                    not new_partner.exists()
                    or new_partner.commercial_partner_id != order.partner_id.commercial_partner_id
                ):
                    raise ValidationError(_(
                        'Remove or release promo coupon "%s" before changing the order customer.'
                    ) % coupon.code)
        return super().write(vals)

    def action_remove_promo_coupon(self):
        """Release a reserved promo coupon from a draft/sent order and restore pre-coupon pricing."""
        Coupon = self.env['alter3d.promo.coupon']
        for order in self:
            Coupon._assert_coupon_redeemer(order.company_id.id)
            coupon = order.sudo().alter3d_promo_coupon_id
            if not coupon:
                continue
            if order.state not in ('draft', 'sent'):
                raise ValidationError(_('Promo coupons can only be removed from Draft or Sent orders.'))
            coupon._release_from_order(order, reason='manual_remove')
        return True

    def _action_cancel(self):
        """Release coupon reservations held by draft/sent quotations before cancelling them."""
        for order in self:
            coupon = order.sudo().alter3d_promo_coupon_id
            if coupon and order.state in ('draft', 'sent'):
                coupon._release_from_order(order, reason='cancel')
        return super()._action_cancel()

    def action_confirm(self):
        for order in self:
            coupon = order.sudo().alter3d_promo_coupon_id
            if coupon:
                coupon._revalidate_on_order_confirm(order)
        res = super().action_confirm()
        for order in self:
            coupon = order.sudo().alter3d_promo_coupon_id
            if coupon and order.state == 'sale':
                coupon._mark_redeemed(order)
        return res

    def unlink(self):
        for order in self:
            coupon = order.sudo().alter3d_promo_coupon_id
            if coupon and order.state != 'sale':
                coupon._release_from_order(order, reason='unlink')
        return super().unlink()


class ProductTemplateEcommerceReviews(models.Model):
    """P20-06: Approved review counts and average star rating on product.template."""

    _inherit = 'product.template'

    alter3d_review_ids = fields.One2many(
        'alter3d.product.review',
        'product_tmpl_id',
        string='Customer Reviews',
        readonly=True,
    )
    alter3d_approved_review_count = fields.Integer(
        string='Approved Reviews',
        compute='_compute_alter3d_review_summary',
    )
    alter3d_average_rating = fields.Float(
        string='Average Star Rating',
        digits=(3, 2),
        compute='_compute_alter3d_review_summary',
    )

    @api.depends('alter3d_review_ids.state', 'alter3d_review_ids.rating')
    def _compute_alter3d_review_summary(self):
        for tmpl in self:
            approved = tmpl.sudo().alter3d_review_ids.filtered(lambda r: r.state == 'approved')
            tmpl.alter3d_approved_review_count = len(approved)
            tmpl.alter3d_average_rating = (
                round(sum(approved.mapped('rating')) / float(len(approved)), 2)
                if approved
                else 0.0
            )
