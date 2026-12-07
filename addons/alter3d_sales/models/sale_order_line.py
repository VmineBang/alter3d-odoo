from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import ValidationError

COST_GROUPS = (
    'alter3d_security.group_alter3d_owner,'
    'alter3d_security.group_alter3d_manager,'
    'alter3d_security.group_alter3d_finance'
)


class SaleOrderLine(models.Model):
    """Pricing floor and hidden cost guard (cost/margin never visible to Sales)."""

    _inherit = 'sale.order.line'

    alter3d_unit_cost = fields.Float(
        string='Unit Cost (restricted)',
        digits='Product Price',
        compute='_compute_alter3d_unit_cost',
        store=True,
        compute_sudo=True,
        groups=COST_GROUPS,
    )
    alter3d_margin_dzd = fields.Monetary(
        string='Margin (restricted)',
        currency_field='currency_id',
        compute='_compute_alter3d_margin',
        store=True,
        compute_sudo=True,
        groups=COST_GROUPS,
    )

    @api.depends('product_id', 'company_id')
    def _compute_tax_ids(self):
        """FIN-02: strip default l10n_dz sale taxes the company regime cannot charge (private / IFU = 0 % TVA)."""
        super()._compute_tax_ids()
        for line in self:
            if line.display_type or not line.tax_ids or not line.company_id:
                continue
            allowed = line.company_id._alter3d_allowed_vat_rates()
            kept = line.tax_ids.filtered(
                lambda tax: not (tax.amount_type == 'percent' and tax.amount not in allowed)
            )
            if kept != line.tax_ids:
                line.tax_ids = kept

    @api.constrains('tax_ids', 'company_id', 'display_type')
    def _check_alter3d_vat_mode(self):
        for line in self:
            if line.display_type or not line.company_id:
                continue
            allowed = line.company_id._alter3d_allowed_vat_rates()
            for tax in line.tax_ids:
                if tax.amount_type == 'percent' and tax.amount not in allowed:
                    raise ValidationError(_(
                        'Fiscal mode %(mode)s forbids charging TVA at %(rate)s%% on sales documents.'
                    ) % {'mode': line.company_id.alter3d_fiscal_mode, 'rate': tax.amount})

    @api.private
    def _alter3d_get_unit_cost(self):
        """Extension point: Phase 5 overrides this with BOM / spool costing."""
        self.ensure_one()
        product = self.product_id.sudo().with_company(self.company_id)
        if not product:
            return 0.0
        base_cost = product.alter3d_effective_landed_cost or product.standard_price
        return product.uom_id._compute_price(base_cost, self.product_uom_id or product.uom_id)

    @api.depends('product_id', 'product_id.standard_price', 'product_id.alter3d_effective_landed_cost', 'product_uom_id', 'company_id')
    def _compute_alter3d_unit_cost(self):
        for line in self:
            line.alter3d_unit_cost = line._alter3d_get_unit_cost() if line.product_id else 0.0

    @api.depends('alter3d_unit_cost', 'price_subtotal', 'product_uom_qty')
    def _compute_alter3d_margin(self):
        for line in self:
            line.alter3d_margin_dzd = line.price_subtotal - line.alter3d_unit_cost * line.product_uom_qty

    @api.private
    def _alter3d_assert_price_floor(self):
        """Sales cannot price below the product floor; Owner/Manager may (audited)."""
        if self.env.uid == SUPERUSER_ID:
            return
        user = self.env.user
        privileged = (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        )
        for line in self:
            if line.display_type or line.is_downpayment or not line.product_id:
                continue
            floor = line.product_id.product_tmpl_id.sudo().alter3d_min_sale_price_dzd
            if not floor:
                continue
            company = line.company_id
            net_price = line.price_unit * (1.0 - (line.discount or 0.0) / 100.0)
            net_cc = line.currency_id._convert(
                net_price, company.currency_id, company,
                line.order_id.date_order or fields.Date.context_today(line),
            )
            if company.currency_id.compare_amounts(net_cc, floor) >= 0:
                continue
            if not privileged:
                raise ValidationError(_(
                    'The unit price of "%(product)s" is below the minimum allowed price.'
                ) % {'product': line.product_id.display_name})
            self.env['alter3d.audit.log'].log_event(
                company=company,
                event_code='PRICE_BELOW_FLOOR_OVERRIDE',
                summary='Price below floor set by Owner/Manager',
                res_model=line._name,
                res_id=line.id,
                details={'order': line.order_id.name, 'product': line.product_id.id},
            )

    @api.constrains('price_unit', 'discount', 'product_id', 'order_id')
    def _check_alter3d_price_floor(self):
        self._alter3d_assert_price_floor()
