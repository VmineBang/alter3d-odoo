from odoo import Command, SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


class Alter3dProductBundle(models.Model):
    """P20-03: Shopify-parity product bundles, starter kits & quantity-break upsells with strict price-floor guard."""

    _name = 'alter3d.product.bundle'
    _description = 'ALTER3D Product Bundle & Quantity-Break Upsell'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'sequence asc, id desc'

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
    name = fields.Char(string='Bundle / Upsell Name', required=True, tracking=True)
    code = fields.Char(string='Bundle Code', required=True, index=True, tracking=True)
    active = fields.Boolean(string='Active', default=True, tracking=True)
    is_published = fields.Boolean(string='Published on Storefront', default=True, tracking=True)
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
        ondelete='set null',
    )
    bundle_type = fields.Selection(
        selection=[
            ('starter_kit', 'Starter Kit / Multi-Product Bundle'),
            ('qty_break', 'Quantity-Break Upsell (Buy N Save %)'),
        ],
        string='Bundle Type',
        required=True,
        default='starter_kit',
        tracking=True,
    )
    discount_mode = fields.Selection(
        selection=[
            ('percentage', 'Percentage Off (%)'),
            ('fixed_price', 'Fixed Bundle Price (DZD)'),
        ],
        string='Pricing Mode',
        required=True,
        default='percentage',
        tracking=True,
    )
    discount_pct = fields.Float(
        string='Bundle Discount (%)',
        digits=(5, 2),
        default=10.0,
        tracking=True,
    )
    fixed_bundle_price_dzd = fields.Monetary(
        string='Fixed Bundle Price (DA)',
        currency_field='currency_id',
        default=0.0,
        tracking=True,
    )
    min_trigger_qty = fields.Float(
        string='Min Qty Trigger (e.g. 2 for Buy 2 Save 10%)',
        default=1.0,
    )
    promo_badge_label = fields.Char(
        string='Storefront Badge Label',
        default='Buy 2 Save 10%',
    )
    line_ids = fields.One2many(
        'alter3d.product.bundle.line',
        'bundle_id',
        string='Bundle Component Lines',
    )

    regular_total_dzd = fields.Monetary(
        string='Regular Catalog Total (DA)',
        currency_field='currency_id',
        compute='_compute_bundle_pricing',
        store=True,
    )
    bundle_price_dzd = fields.Monetary(
        string='Effective Bundle Price (DA)',
        currency_field='currency_id',
        compute='_compute_bundle_pricing',
        store=True,
    )
    savings_dzd = fields.Monetary(
        string='Customer Savings (DA)',
        currency_field='currency_id',
        compute='_compute_bundle_pricing',
        store=True,
    )
    floor_total_dzd = fields.Monetary(
        string='Minimum Price-Floor Total (DA)',
        currency_field='currency_id',
        compute='_compute_bundle_pricing',
        store=True,
    )
    price_floor_compliant = fields.Boolean(
        string='Price-Floor Compliant',
        compute='_compute_bundle_pricing',
        store=True,
    )

    _company_bundle_code_uniq = models.Constraint(
        'unique(company_id, code)',
        'Bundle code must be unique per company.',
    )

    @api.depends(
        'line_ids.quantity',
        'line_ids.unit_price_dzd',
        'line_ids.product_id',
        'line_ids.product_id.product_tmpl_id.alter3d_min_sale_price_dzd',
        'discount_mode',
        'discount_pct',
        'fixed_bundle_price_dzd',
    )
    def _compute_bundle_pricing(self):
        for rec in self:
            regular = round(sum(float(l.quantity or 0.0) * float(l.unit_price_dzd or 0.0) for l in rec.line_ids), 2)
            floor_sum = round(
                sum(
                    float(l.quantity or 0.0) * float(l.product_id.product_tmpl_id.sudo().alter3d_min_sale_price_dzd or 0.0)
                    for l in rec.line_ids
                ),
                2,
            )
            if rec.discount_mode == 'fixed_price' and rec.fixed_bundle_price_dzd > 0.0:
                eff_price = round(float(rec.fixed_bundle_price_dzd), 2)
            else:
                pct = max(0.0, min(100.0, float(rec.discount_pct or 0.0)))
                eff_price = round(regular * (1.0 - pct / 100.0), 2)

            compliant = True
            if rec.line_ids:
                if floor_sum > 0.0 and eff_price + 0.005 < floor_sum:
                    compliant = False
                elif rec.discount_mode == 'percentage':
                    pct = max(0.0, min(100.0, float(rec.discount_pct or 0.0)))
                    for line in rec.line_ids:
                        floor_u = float(line.product_id.product_tmpl_id.sudo().alter3d_min_sale_price_dzd or 0.0)
                        net_u = round(float(line.unit_price_dzd or 0.0) * (1.0 - pct / 100.0), 2)
                        if floor_u > 0.0 and net_u + 0.005 < floor_u:
                            compliant = False
                            break

            rec.regular_total_dzd = regular
            rec.bundle_price_dzd = eff_price
            rec.savings_dzd = round(max(0.0, regular - eff_price), 2)
            rec.floor_total_dzd = floor_sum
            rec.price_floor_compliant = compliant

    @api.model
    @api.private
    def _assert_bundle_editor(self, company_id):
        if not self.env.registry.ready or self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if not user or not user.active or company_id not in user.company_ids.ids or company_id not in self.env.companies.ids:
            raise AccessError(_('Cross-company bundle modification is forbidden.'))
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        ):
            raise AccessError(_('Only Operational Owners or Managers may create or modify product bundles.'))
        return True

    @api.model
    @api.private
    def _assert_bundle_seller(self, company_id):
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if not user or not user.active or company_id not in user.company_ids.ids or company_id not in self.env.companies.ids:
            raise AccessError(_('Cross-company bundle expansion is forbidden.'))
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
            or user.has_group('alter3d_security.group_alter3d_sales')
        ):
            raise AccessError(_('Only Owner, Manager, or Sales may expand product bundles onto sales orders.'))
        return True

    @api.private
    def _assert_price_floor_compliant(self):
        """Strict price-floor compliance check on every component line and bundle total."""
        for rec in self.sudo():
            if not rec.line_ids:
                continue
            if rec.discount_mode == 'fixed_price':
                if rec.fixed_bundle_price_dzd <= 0.0:
                    raise ValidationError(_('Fixed bundle price must be strictly positive.'))
                if rec.floor_total_dzd > 0.0 and rec.fixed_bundle_price_dzd + 0.005 < rec.floor_total_dzd:
                    raise ValidationError(_(
                        'Price-floor violation on bundle "%(name)s": fixed price %(price).2f DA is below minimum floor %(floor).2f DA.'
                    ) % {'name': rec.name, 'price': rec.fixed_bundle_price_dzd, 'floor': rec.floor_total_dzd})
                # Verify proportional allocation also satisfies every component line floor
                total_reg = rec.regular_total_dzd
                if total_reg > 0.0:
                    ratio = rec.fixed_bundle_price_dzd / total_reg
                    for line in rec.line_ids:
                        floor_u = float(line.product_id.product_tmpl_id.sudo().alter3d_min_sale_price_dzd or 0.0)
                        alloc_u = round(float(line.unit_price_dzd or 0.0) * ratio, 2)
                        if floor_u > 0.0 and alloc_u + 0.005 < floor_u:
                            raise ValidationError(_(
                                'Price-floor violation on bundle "%(bundle)s" component "%(prod)s": '
                                'allocated unit price %(alloc).2f DA is below product floor %(floor).2f DA.'
                            ) % {'bundle': rec.name, 'prod': line.product_id.display_name, 'alloc': alloc_u, 'floor': floor_u})
            else:
                pct = float(rec.discount_pct or 0.0)
                for line in rec.line_ids:
                    floor_u = float(line.product_id.product_tmpl_id.sudo().alter3d_min_sale_price_dzd or 0.0)
                    net_u = round(float(line.unit_price_dzd or 0.0) * (1.0 - pct / 100.0), 2)
                    if floor_u > 0.0 and net_u + 0.005 < floor_u:
                        raise ValidationError(_(
                            'Price-floor violation on bundle "%(bundle)s" component "%(prod)s": '
                            'discounted unit price %(net).2f DA is below product floor %(floor).2f DA.'
                        ) % {'bundle': rec.name, 'prod': line.product_id.display_name, 'net': net_u, 'floor': floor_u})

    @api.constrains('discount_mode', 'discount_pct', 'fixed_bundle_price_dzd', 'min_trigger_qty', 'line_ids')
    def _check_bundle_constraints(self):
        for rec in self.sudo():
            if rec.discount_pct < 0.0 or rec.discount_pct > 90.0:
                raise ValidationError(_('Bundle percentage discount must be between 0% and 90%.'))
            if rec.fixed_bundle_price_dzd < 0.0:
                raise ValidationError(_('Fixed bundle price cannot be negative.'))
            if rec.min_trigger_qty <= 0.0:
                raise ValidationError(_('Minimum trigger quantity must be strictly positive.'))
            rec._assert_price_floor_compliant()

    @api.model_create_multi
    def create(self, vals_list):
        prepared = []
        for vals in vals_list:
            v = dict(vals)
            cid = int(v.get('company_id') or self.env.company.id)
            self._assert_bundle_editor(cid)
            if v.get('code'):
                v['code'] = str(v['code']).strip().upper()
            prepared.append(v)
        with self.env.cr.savepoint():
            records = super().create(prepared)
            records._assert_price_floor_compliant()
        return records

    def write(self, vals):
        wvals = dict(vals)
        if wvals.get('code'):
            wvals['code'] = str(wvals['code']).strip().upper()
        for rec in self:
            cid = int(wvals.get('company_id') or rec.company_id.id)
            self._assert_bundle_editor(cid)
        with self.env.cr.savepoint():
            res = super().write(wvals)
            self._assert_price_floor_compliant()
        return res

    def unlink(self):
        for rec in self:
            self._assert_bundle_editor(rec.company_id.id)
        return super().unlink()

    def prepare_sale_order_line_vals(self, bundle_qty=1.0):
        """Return sale.order.line expansion dicts for this bundle, strictly respecting price floors."""
        self.ensure_one()
        b_qty = float(bundle_qty or 1.0)
        if b_qty <= 0.0:
            raise ValidationError(_('Bundle quantity must be strictly positive.'))
        if not self.line_ids:
            raise ValidationError(_('Bundle "%s" has no component lines to expand.') % self.name)
        self._assert_price_floor_compliant()

        lines_out = []
        if self.discount_mode == 'percentage':
            pct = round(float(self.discount_pct or 0.0), 2)
            for bl in self.line_ids.sorted('sequence'):
                lines_out.append({
                    'product_id': bl.product_id.id,
                    'name': f'[{self.code}] {bl.product_id.display_name} ({self.name})',
                    'product_uom_qty': round(float(bl.quantity) * b_qty, 4),
                    'price_unit': round(float(bl.unit_price_dzd), 2),
                    'discount': pct,
                })
        else:
            # Distribute fixed bundle price proportionally across components without rounding drift
            reg_total = float(self.regular_total_dzd or 0.0)
            target_total = round(float(self.fixed_bundle_price_dzd) * b_qty, 2)
            sorted_lines = self.line_ids.sorted('sequence')
            allocated_sum = 0.0
            for idx, bl in enumerate(sorted_lines):
                line_qty = round(float(bl.quantity) * b_qty, 4)
                is_last = (idx == len(sorted_lines) - 1)
                if is_last:
                    line_target = round(max(0.0, target_total - allocated_sum), 2)
                elif reg_total > 0.0:
                    weight = (float(bl.quantity) * float(bl.unit_price_dzd)) / reg_total
                    line_target = round(target_total * weight, 2)
                else:
                    line_target = round(target_total / len(sorted_lines), 2)
                allocated_sum = round(allocated_sum + line_target, 2)
                unit_price = round(line_target / line_qty, 2) if line_qty > 0.0 else 0.0
                floor_u = float(bl.product_id.product_tmpl_id.sudo().alter3d_min_sale_price_dzd or 0.0)
                if floor_u > 0.0 and unit_price + 0.005 < floor_u:
                    raise ValidationError(_(
                        'Bundle "%(bundle)s" expansion price for "%(prod)s" (%(pu).2f DA) violates floor %(floor).2f DA.'
                    ) % {'bundle': self.name, 'prod': bl.product_id.display_name, 'pu': unit_price, 'floor': floor_u})
                lines_out.append({
                    'product_id': bl.product_id.id,
                    'name': f'[{self.code}] {bl.product_id.display_name} ({self.name})',
                    'product_uom_qty': line_qty,
                    'price_unit': unit_price,
                    'discount': 0.0,
                })
        return lines_out

    def action_expand_to_sale_order(self, order, bundle_qty=1.0):
        """Expand bundle component lines onto a draft/sent company-matching sale.order."""
        self.ensure_one()
        so = order if isinstance(order, models.BaseModel) else self.env['sale.order'].browse(int(order))
        so.ensure_one()
        self._assert_bundle_seller(self.company_id.id)
        if so.company_id.id != self.company_id.id:
            raise AccessError(_('Cross-company bundle expansion onto a Sales Order is forbidden.'))
        if so.state not in ('draft', 'sent'):
            raise ValidationError(_('Bundles can only be expanded onto Draft or Sent quotations.'))

        line_vals_list = self.prepare_sale_order_line_vals(bundle_qty=bundle_qty)
        created_lines = self.env['sale.order.line']
        with self.env.cr.savepoint():
            for lvals in line_vals_list:
                lvals_full = dict(lvals, order_id=so.id)
                created_lines |= self.env['sale.order.line'].with_company(so.company_id.id).create(lvals_full)
        return created_lines


class Alter3dProductBundleLine(models.Model):
    """P20-03: Component line inside an ALTER3D Product Bundle / Quantity-Break Upsell."""

    _name = 'alter3d.product.bundle.line'
    _description = 'ALTER3D Product Bundle Component Line'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
    ]
    _check_company_auto = True
    _order = 'sequence asc, id asc'

    sequence = fields.Integer(string='Order', default=10)
    bundle_id = fields.Many2one(
        'alter3d.product.bundle',
        string='Bundle',
        required=True,
        index=True,
        ondelete='cascade',
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        related='bundle_id.company_id',
        store=True,
        readonly=True,
        index=True,
    )
    currency_id = fields.Many2one(
        'res.currency',
        related='bundle_id.currency_id',
        store=True,
        readonly=True,
    )
    product_id = fields.Many2one(
        'product.product',
        string='Product Variant',
        required=True,
        check_company=True,
        ondelete='restrict',
    )
    quantity = fields.Float(string='Quantity', required=True, default=1.0)
    unit_price_dzd = fields.Monetary(
        string='Catalog Unit Price (DA)',
        currency_field='currency_id',
        compute='_compute_unit_price_dzd',
        store=True,
        readonly=False,
    )
    subtotal_dzd = fields.Monetary(
        string='Regular Subtotal (DA)',
        currency_field='currency_id',
        compute='_compute_subtotal_dzd',
        store=True,
    )

    @api.depends('product_id', 'product_id.lst_price')
    def _compute_unit_price_dzd(self):
        for line in self:
            if line.product_id and not line.unit_price_dzd:
                line.unit_price_dzd = round(float(line.product_id.lst_price or 0.0), 2)

    @api.depends('quantity', 'unit_price_dzd')
    def _compute_subtotal_dzd(self):
        for line in self:
            line.subtotal_dzd = round(float(line.quantity or 0.0) * float(line.unit_price_dzd or 0.0), 2)

    @api.constrains('quantity', 'unit_price_dzd')
    def _check_bundle_line_values(self):
        for line in self:
            if line.quantity <= 0.0:
                raise ValidationError(_('Bundle component quantity must be strictly positive.'))
            if line.unit_price_dzd < 0.0:
                raise ValidationError(_('Bundle component unit price cannot be negative.'))

    @api.model_create_multi
    def create(self, vals_list):
        with self.env.cr.savepoint():
            records = super().create(vals_list)
            records.mapped('bundle_id')._assert_price_floor_compliant()
        return records

    def write(self, vals):
        with self.env.cr.savepoint():
            res = super().write(vals)
            self.mapped('bundle_id')._assert_price_floor_compliant()
        return res
