from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


_REVIEW_MOD_TOKEN = object()


class Alter3dProductReview(models.Model):
    """P20-06: Moderated storefront customer reviews (1..5 stars, verified-buyer sale.order link)."""

    _name = 'alter3d.product.review'
    _description = 'ALTER3D Moderated Product Review'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'create_date desc, id desc'

    _alter3d_company_excluded_fields = frozenset({
        'company_id',
        'create_uid',
        'write_uid',
        'moderated_by',
        'message_ids',
        'message_follower_ids',
        'message_partner_ids',
        'message_main_attachment_id',
        'activity_ids',
        'website_message_ids',
        'rating_ids',
    })

    _GUARDED_REVIEW_FIELDS = frozenset({
        'state',
        'moderated_by',
        'moderated_at',
        'moderation_note',
    })

    name = fields.Char(string='Review Ref', required=True, copy=False, default='New', readonly=True)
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
    product_tmpl_id = fields.Many2one(
        'product.template',
        string='Product',
        required=True,
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    reviewer_name = fields.Char(string='Reviewer Display Name', required=True)
    sale_order_id = fields.Many2one(
        'sale.order',
        string='Verified Purchase Order',
        check_company=True,
        index=True,
        ondelete='set null',
    )
    is_verified_buyer = fields.Boolean(
        string='Verified Buyer',
        compute='_compute_is_verified_buyer',
        store=True,
        readonly=True,
    )
    rating = fields.Integer(string='Rating (1–5)', required=True, default=5, tracking=True)
    title = fields.Char(string='Review Title')
    comment = fields.Text(string='Customer Review', required=True)

    state = fields.Selection(
        selection=[
            ('pending', 'Pending Moderation'),
            ('approved', 'Approved (Published)'),
            ('rejected', 'Rejected (Hidden)'),
        ],
        string='Moderation State',
        required=True,
        default='pending',
        readonly=True,
        index=True,
        tracking=True,
    )
    moderated_by = fields.Many2one('res.users', string='Moderated By', readonly=True, copy=False)
    moderated_at = fields.Datetime(string='Moderated At', readonly=True, copy=False)
    moderation_note = fields.Char(string='Moderation Note', readonly=True, copy=False)

    _rating_bounds = models.Constraint(
        'CHECK (rating >= 1 AND rating <= 5)',
        'Customer review rating must be between 1 and 5 stars.',
    )

    @api.depends('sale_order_id', 'sale_order_id.state', 'sale_order_id.partner_id', 'sale_order_id.order_line.product_id', 'partner_id', 'product_tmpl_id')
    def _compute_is_verified_buyer(self):
        for rec in self:
            verified = False
            so = rec.sale_order_id.sudo() if rec.sale_order_id else False
            if so and so.company_id.id == rec.company_id.id and so.state == 'sale':
                partner_ok = (not rec.partner_id) or (so.partner_id.id == rec.partner_id.id)
                product_ok = any(
                    l.product_id and l.product_id.product_tmpl_id.id == rec.product_tmpl_id.id
                    for l in so.order_line
                )
                verified = bool(partner_ok and product_ok)
            rec.is_verified_buyer = verified

    @api.model
    @api.private
    def _assert_review_moderator(self, company_id):
        if not self.env.registry.ready or self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if not user or not user.active or company_id not in user.company_ids.ids or company_id not in self.env.companies.ids:
            raise AccessError(_('Cross-company review moderation is forbidden.'))
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
            or user.has_group('alter3d_security.group_alter3d_sales')
        ):
            raise AccessError(_('Only Owner, Manager, or Sales may create or moderate customer reviews.'))
        return True

    @api.private
    def _write_review_guarded(self, vals, _token=None):
        if _token is not _REVIEW_MOD_TOKEN:
            raise AccessError(_('RC-2: Direct mutation of review moderation state is forbidden.'))
        return super(Alter3dProductReview, self.sudo()).write(vals)

    @api.constrains('rating', 'sale_order_id', 'partner_id', 'company_id')
    def _check_review_rules(self):
        for rec in self.sudo():
            if rec.rating < 1 or rec.rating > 5:
                raise ValidationError(_('Product review rating must be between 1 and 5.'))
            if rec.sale_order_id:
                if rec.sale_order_id.company_id.id != rec.company_id.id:
                    raise ValidationError(_('Verified purchase order must belong to the same company.'))
                if rec.partner_id and rec.sale_order_id.partner_id.id != rec.partner_id.id:
                    raise ValidationError(_('Linked verified purchase order does not belong to the reviewer customer.'))

    @api.model
    @api.private
    def _validate_rating_value(self, raw_rating):
        """Pre-SQL validation raising ValidationError before PostgreSQL CHECK constraint fires."""
        if raw_rating is False or raw_rating is None or isinstance(raw_rating, bool):
            raise ValidationError(_('Product review rating must be between 1 and 5.'))
        try:
            rating_int = int(raw_rating)
        except (TypeError, ValueError):
            raise ValidationError(_('Product review rating must be between 1 and 5.')) from None
        if rating_int < 1 or rating_int > 5:
            raise ValidationError(_('Product review rating must be between 1 and 5.'))
        return rating_int

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        prepared = []
        for vals in vals_list:
            v = dict(vals)
            cid = int(v.get('company_id') or self.env.company.id)
            self._assert_review_moderator(cid)
            if not self.env.su:
                if v.get('state', 'pending') != 'pending' or (set(v.keys()) & (self._GUARDED_REVIEW_FIELDS - {'state'})):
                    raise AccessError(_('RC-2: Product reviews must be created in Pending Moderation state.'))
            v['rating'] = self._validate_rating_value(v.get('rating', 5))
            if not v.get('name') or v['name'] == 'New':
                v['name'] = seq.next_by_code('alter3d.product.review') or 'REV/NEW'
            if not v.get('reviewer_name') and v.get('partner_id'):
                partner = self.env['res.partner'].sudo().browse(v['partner_id'])
                if partner.exists():
                    v['reviewer_name'] = partner.name
            prepared.append(v)
        with self.env.cr.savepoint():
            return super().create(prepared)

    def write(self, vals):
        if self._GUARDED_REVIEW_FIELDS & set(vals):
            raise AccessError(_('RC-2: Use Approve / Reject moderation buttons instead of directly modifying review state.'))
        wvals = dict(vals)
        if 'rating' in wvals:
            wvals['rating'] = self._validate_rating_value(wvals['rating'])
        for rec in self:
            cid = int(wvals.get('company_id') or rec.company_id.id)
            self._assert_review_moderator(cid)
        with self.env.cr.savepoint():
            return super().write(wvals)

    def unlink(self):
        for rec in self:
            if not self.env.su:
                user = self.env.user
                if rec.company_id.id not in user.company_ids.ids or rec.company_id.id not in self.env.companies.ids:
                    raise AccessError(_('Cross-company review deletion is forbidden.'))
                if not (
                    user.has_group('alter3d_security.group_alter3d_owner')
                    or user.has_group('alter3d_security.group_alter3d_manager')
                ):
                    raise AccessError(_('Only Operational Owners or Managers may delete product reviews.'))
        return super().unlink()

    def action_approve_review(self, note=False):
        """Approve a pending customer review for storefront publication (Owner/Manager/Sales)."""
        for rec in self:
            self._assert_review_moderator(rec.company_id.id)
            rec._write_review_guarded(
                {
                    'state': 'approved',
                    'moderated_by': self.env.user.id,
                    'moderated_at': fields.Datetime.now(),
                    'moderation_note': (note or 'Approved by staff moderation').strip(),
                },
                _token=_REVIEW_MOD_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='PRODUCT_REVIEW_APPROVED',
                summary=f'Product review {rec.name} approved ({rec.rating}/5)',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'review_ref': rec.name,
                    'product_tmpl_id': rec.product_tmpl_id.id,
                    'rating': rec.rating,
                    'is_verified_buyer': bool(rec.is_verified_buyer),
                },
            )
        return True

    def action_reject_review(self, note=False):
        """Reject a customer review so it remains hidden from public storefronts (Owner/Manager/Sales)."""
        for rec in self:
            self._assert_review_moderator(rec.company_id.id)
            rec._write_review_guarded(
                {
                    'state': 'rejected',
                    'moderated_by': self.env.user.id,
                    'moderated_at': fields.Datetime.now(),
                    'moderation_note': (note or 'Rejected by staff moderation').strip(),
                },
                _token=_REVIEW_MOD_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='PRODUCT_REVIEW_REJECTED',
                summary=f'Product review {rec.name} rejected',
                res_model=rec._name,
                res_id=rec.id,
                details={'review_ref': rec.name, 'product_tmpl_id': rec.product_tmpl_id.id},
            )
        return True

    def action_reset_pending(self):
        for rec in self:
            if not self.env.su:
                user = self.env.user
                if rec.company_id.id not in self.env.companies.ids or not (
                    user.has_group('alter3d_security.group_alter3d_owner')
                    or user.has_group('alter3d_security.group_alter3d_manager')
                ):
                    raise AccessError(_('Only Owner or Manager may reset a moderated review to Pending.'))
            rec._write_review_guarded(
                {
                    'state': 'pending',
                    'moderated_by': False,
                    'moderated_at': False,
                    'moderation_note': False,
                },
                _token=_REVIEW_MOD_TOKEN,
            )
        return True
