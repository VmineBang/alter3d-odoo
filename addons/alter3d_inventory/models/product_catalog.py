from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


_CATALOG_TYPE_SELECTION = [
    ('filament', 'Filament Spool / Pellet'),
    ('print_service', '3D Printed Part / Custom Print'),
    ('printer', '3D Printer / Machine'),
    ('mold_silicone', 'Silicone / Mold & Tooling'),
    ('spare_part', 'Spare Part / Nozzle / Build Plate'),
    ('candle', 'Candle / Wax & Fragrance'),
    ('resale', 'General Resale Item'),
    ('service', 'Service'),
]

_MATERIAL_TYPE_SELECTION = [
    ('pla', 'PLA / PLA+'),
    ('petg', 'PETG (Food-Safe Candidate)'),
    ('abs', 'ABS'),
    ('asa', 'ASA'),
    ('tpu', 'TPU Flexible'),
    ('pa_cf', 'PA-CF / Nylon Carbon'),
    ('silicone_rtv2', 'Platinum RTV-2 Silicone'),
    ('wax', 'Candle Wax / Fragrance'),
    ('other', 'Other'),
]

_NOZZLE_SIZE_SELECTION = [
    ('0.2', '0.2 mm'),
    ('0.4', '0.4 mm'),
    ('0.6', '0.6 mm'),
    ('0.8', '0.8 mm'),
]


def _company_code_prefix(company):
    name = (company.name or 'CO').upper()
    if 'CANDLE' in name:
        return 'CND'
    if '3D' in name or 'ALTER' in name:
        return 'A3D'
    return f'CO{company.id}'


class ProductCategory(models.Model):
    """P2-05 / PD-7: Company-owned item categories while preserving native root categories."""

    _name = 'product.category'
    _inherit = ['product.category']
    _check_company_auto = True

    company_id = fields.Many2one(
        'res.company',
        string='Company',
        index=True,
        ondelete='restrict',
    )
    alter3d_is_system_category = fields.Boolean(
        string='System Root Category',
        default=False,
        readonly=True,
    )

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if 'company_id' in fields_list and not res.get('company_id') and not res.get('alter3d_is_system_category'):
            res['company_id'] = self.env.company.id
        return res

    @api.constrains('company_id', 'parent_id', 'alter3d_is_system_category')
    def _check_category_company_isolation(self):
        is_install = not self.env.registry.ready
        for cat in self.sudo():
            if cat.alter3d_is_system_category:
                continue
            if not is_install and not cat.company_id:
                raise ValidationError(_('Owning company is mandatory for product categories (P2-05).'))
            if cat.parent_id and not cat.parent_id.alter3d_is_system_category:
                if not cat.parent_id.company_id or cat.parent_id.company_id.id != cat.company_id.id:
                    raise ValidationError(_('Parent product category must belong to the same owning company.'))

    @api.model_create_multi
    def create(self, vals_list):
        is_install = not self.env.registry.ready
        prepared = []
        for vals in vals_list:
            v = dict(vals)
            if v.get('alter3d_is_system_category') and not self.env.su and self.env.registry.ready:
                raise AccessError(_('Only system bootstrap may create system product categories.'))
            if not v.get('alter3d_is_system_category') and not is_install:
                if 'company_id' in v and not v['company_id']:
                    raise ValidationError(_('Owning company is mandatory for product categories (P2-05).'))
                if not v.get('company_id'):
                    v['company_id'] = self.env.company.id
                if v.get('parent_id'):
                    parent = self.env['product.category'].sudo().browse(v['parent_id'])
                    if not parent.alter3d_is_system_category and parent.company_id.id != v['company_id']:
                        raise ValidationError(_('Parent product category must belong to the same owning company.'))
            prepared.append(v)
        return super().create(prepared)

    def write(self, vals):
        if 'alter3d_is_system_category' in vals and not self.env.su and self.env.registry.ready:
            raise AccessError(_('Only system bootstrap may modify system product category flags.'))
        if 'company_id' in vals and not vals['company_id'] and self.env.registry.ready:
            if any(not rec.alter3d_is_system_category for rec in self):
                raise ValidationError(_('Owning company cannot be cleared on product categories.'))
        return super().write(vals)

    @api.model
    @api.private
    def _bootstrap_company_categories(self):
        """Seed PD-7 native root flags and clean per-company categories."""
        goods_root = self.env.ref('product.product_category_goods', raise_if_not_found=False)
        services_root = self.env.ref('product.product_category_services', raise_if_not_found=False)
        expenses_root = self.env.ref('product.product_category_expenses', raise_if_not_found=False)
        system_cats = self.sudo().search([('company_id', '=', False)])
        for ref_cat in (goods_root, services_root, expenses_root):
            if ref_cat:
                system_cats |= ref_cat
        if system_cats:
            system_cats.write({'alter3d_is_system_category': True})
            system_cats.write({'company_id': False})
        specs = [
            ('Raw Materials & Filaments', goods_root),
            ('3D Printed & Finished Goods', goods_root),
            ('Printers, Molds & Spare Parts', goods_root),
            ('Resale Merchandise', goods_root),
            ('3D Design & Print Services', services_root),
        ]
        for company in self.env['res.company'].sudo().search([]):
            for name, parent in specs:
                existing = self.sudo().search([
                    ('company_id', '=', company.id),
                    ('name', '=', name),
                ], limit=1)
                if not existing:
                    self.sudo().create({
                        'name': name,
                        'company_id': company.id,
                        'parent_id': parent.id if parent else False,
                    })
        return True


class ProductTemplate(models.Model):
    """P2-04 / R-05 / B-01 / LEGAL-01: Company-owned catalog with 3D/mold/candle specs & cost hiding."""

    _name = 'product.template'
    _inherit = ['product.template', 'alter3d.cost.guard.mixin']
    _check_company_auto = True

    _alter3d_cost_fields = frozenset({
        'standard_price',
        'alter3d_landed_shipping_dzd',
        'alter3d_effective_landed_cost',
        'cost_method',
        'valuation',
        'seller_ids',
        'variant_seller_ids',
    })

    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        default=lambda self: self.env.company,
    )
    alter3d_catalog_type = fields.Selection(
        selection=_CATALOG_TYPE_SELECTION,
        string='ALTER3D Item Type',
        default='print_service',
        required=True,
        index=True,
    )
    alter3d_material_type = fields.Selection(
        selection=_MATERIAL_TYPE_SELECTION,
        string='Material / Polymer',
    )
    alter3d_color_name = fields.Char(string='Color / Finish')
    alter3d_diameter_mm = fields.Float(string='Filament Diameter (mm)', digits=(4, 2), default=1.75)
    alter3d_spool_net_grams = fields.Float(string='Spool Net Grams (g)', digits=(10, 2), default=1000.0)
    alter3d_spool_tare_grams = fields.Float(string='Empty Spool Tare (g)', digits=(10, 2), default=200.0)
    alter3d_density_g_cm3 = fields.Float(string='Density (g/cm3)', digits=(5, 3), default=1.24)
    alter3d_nozzle_temp_c = fields.Integer(string='Nozzle Temp (C)')
    alter3d_bed_temp_c = fields.Integer(string='Bed Temp (C)')
    alter3d_printer_brand = fields.Char(string='Printer Brand')
    alter3d_printer_model = fields.Char(string='Compatible Printer Model')
    alter3d_nozzle_size_mm = fields.Selection(selection=_NOZZLE_SIZE_SELECTION, string='Nozzle Size')
    alter3d_mold_shore_hardness = fields.Char(string='Shore Hardness')
    alter3d_scent_profile = fields.Char(string='Candle Scent Profile')
    alter3d_min_sale_price_dzd = fields.Float(
        string='Floor Sale Price (DZD)',
        digits='Product Price',
        default=0.0,
        help='Minimum allowed selling price per unit (accessible to Sales without exposing cost).',
    )
    alter3d_landed_shipping_dzd = fields.Float(
        string='Landed Shipping / Customs (DZD)',
        digits='Product Price',
        default=0.0,
        groups='alter3d_inventory.group_alter3d_cost_viewer',
        help='PRO-01: Per-unit freight, customs, or delivery allocation added to purchase cost.',
    )
    alter3d_effective_landed_cost = fields.Float(
        string='Effective Landed Cost (DZD)',
        digits='Product Price',
        compute='_compute_alter3d_effective_landed_cost',
        store=True,
        compute_sudo=True,
        groups='alter3d_inventory.group_alter3d_cost_viewer',
        help='PRO-01: Standard/purchase cost plus landed shipping/customs per unit.',
    )
    is_food_contact = fields.Boolean(
        string='Food-Contact (Alimentaire)',
        default=False,
        tracking=True,
    )
    food_grade_cert_ref = fields.Char(
        string="Certificat d'Alimentarite / CACQE Ref",
        tracking=True,
    )
    food_grade_compliance_note = fields.Text(string='Food-Grade Compliance Note')
    food_grade_status = fields.Selection(
        selection=[
            ('non_food', 'Non-Food'),
            ('pending_cert', 'Food-Contact (Certificate Pending)'),
            ('certified', 'Food-Contact Certified'),
        ],
        string='Food-Contact Status',
        compute='_compute_food_grade_status',
    )
    alter3d_has_transactions = fields.Boolean(
        string='Locked by Transactions',
        compute='_compute_alter3d_has_transactions',
    )

    @api.depends('standard_price', 'alter3d_landed_shipping_dzd')
    def _compute_alter3d_effective_landed_cost(self):
        for tmpl in self:
            tmpl_sudo = tmpl.sudo()
            tmpl_sudo.alter3d_effective_landed_cost = round(
                float(tmpl_sudo.standard_price or 0.0) + float(tmpl_sudo.alter3d_landed_shipping_dzd or 0.0),
                2,
            )

    @api.depends('is_food_contact', 'food_grade_cert_ref')
    def _compute_food_grade_status(self):
        for tmpl in self:
            if not tmpl.is_food_contact:
                tmpl.food_grade_status = 'non_food'
            elif tmpl.food_grade_cert_ref and tmpl.food_grade_cert_ref.strip():
                tmpl.food_grade_status = 'certified'
            else:
                tmpl.food_grade_status = 'pending_cert'

    @api.private
    def _has_business_transactions(self):
        self.ensure_one()
        variant_ids = self.sudo().product_variant_ids.ids
        if not variant_ids:
            return False
        checks = [
            ('sale.order.line', [('product_id', 'in', variant_ids)]),
            ('purchase.order.line', [('product_id', 'in', variant_ids)]),
            ('account.move.line', [('product_id', 'in', variant_ids)]),
            ('stock.move', [('product_id', 'in', variant_ids)]),
            ('stock.lot', [('product_id', 'in', variant_ids)]),
            ('alter3d.stock.request.line', [('product_id', 'in', variant_ids)]),
            ('stock.quant', [('product_id', 'in', variant_ids), ('quantity', '!=', 0)]),
        ]
        for model_name, dom in checks:
            if model_name in self.env and self.env[model_name].sudo().search_count(dom):
                return True
        return False

    def _compute_alter3d_has_transactions(self):
        for tmpl in self:
            if not isinstance(tmpl.id, int):
                tmpl.alter3d_has_transactions = False
            else:
                tmpl.alter3d_has_transactions = tmpl._has_business_transactions()

    @api.onchange('alter3d_catalog_type')
    def _onchange_alter3d_catalog_type_tracking(self):
        for tmpl in self:
            if tmpl.alter3d_catalog_type == 'printer':
                tmpl.type = 'consu'
                if 'is_storable' in tmpl._fields:
                    tmpl.is_storable = True
                if 'tracking' in tmpl._fields:
                    tmpl.tracking = 'serial'
            elif (
                'tracking' in tmpl._fields
                and tmpl.tracking == 'serial'
                and tmpl.alter3d_catalog_type not in ('printer', 'resale')
            ):
                tmpl.tracking = 'lot' if tmpl.alter3d_catalog_type == 'filament' else 'none'

    @api.constrains('tracking', 'alter3d_catalog_type')
    def _check_alter3d_serial_printer_only(self):
        if not self.env.registry.ready or 'tracking' not in self._fields:
            return
        for tmpl in self.sudo():
            if tmpl.tracking == 'serial' and tmpl.alter3d_catalog_type not in ('printer', 'resale'):
                raise ValidationError(_(
                    'Le suivi par Numéro de Série unique (SN) est strictement réservé aux Imprimantes 3D '
                    '(ou machines en revente). Pour les bobines de filament, utilisez le suivi par Lot ("lot").'
                ))

    @api.constrains('company_id', 'categ_id', 'alter3d_min_sale_price_dzd', 'alter3d_landed_shipping_dzd')
    def _check_alter3d_product_rules(self):
        if not self.env.registry.ready:
            return
        for tmpl in self.sudo():
            if not tmpl.company_id:
                raise ValidationError(_('Owning company is mandatory on Product Template (P2-04).'))
            if tmpl.categ_id and not tmpl.categ_id.alter3d_is_system_category:
                if not tmpl.categ_id.company_id or tmpl.categ_id.company_id.id != tmpl.company_id.id:
                    raise ValidationError(_('Product Category must belong to the same owning company.'))
            if tmpl.alter3d_min_sale_price_dzd < 0:
                raise ValidationError(_('Floor Sale Price cannot be negative.'))
            if (tmpl.alter3d_landed_shipping_dzd or 0.0) < 0:
                raise ValidationError(_('PRO-01: Landed Shipping / Customs cost cannot be negative.'))

    @api.model_create_multi
    def create(self, vals_list):
        seq_sudo = self.env['ir.sequence'].sudo()
        prepared = []
        for vals in vals_list:
            v = dict(vals)
            if 'company_id' in v and not v['company_id']:
                raise ValidationError(_('Owning company is mandatory on Product Template (P2-04).'))
            if not v.get('company_id'):
                v['company_id'] = self.env.company.id
            if v.get('alter3d_catalog_type') == 'printer':
                v.setdefault('type', 'consu')
                if 'is_storable' in self._fields:
                    v.setdefault('is_storable', True)
                if 'tracking' in self._fields:
                    v.setdefault('tracking', 'serial')
            company = self.env['res.company'].sudo().browse(v['company_id'])
            prefix = _company_code_prefix(company)
            raw_code = (v.get('default_code') or '').strip()
            if not raw_code:
                seq_num = seq_sudo.next_by_code('alter3d.product.code') or '00001'
                v['default_code'] = f'{prefix}-{seq_num}'
            elif not raw_code.upper().startswith(f'{prefix}-'):
                v['default_code'] = f'{prefix}-{raw_code}'
            prepared.append(v)
        records = super().create(prepared)
        records._check_unique_company_default_code()
        return records

    def write(self, vals):
        is_install = not self.env.registry.ready
        if 'company_id' in vals and not vals['company_id']:
            raise ValidationError(_('Owning company cannot be cleared on Product Template.'))
        if not is_install and not self.env.su:
            for rec in self:
                if rec._has_business_transactions():
                    if 'company_id' in vals and vals['company_id'] != rec.company_id.id:
                        raise ValidationError(_('R-05: Product company is locked after first transaction.'))
                    if 'default_code' in vals and (vals['default_code'] or '') != (rec.default_code or ''):
                        raise ValidationError(_('R-05: Product internal code is locked after first transaction.'))
        res = super().write(vals)
        self._check_unique_company_default_code()
        return res

    def unlink(self):
        for rec in self:
            if rec._has_business_transactions():
                raise ValidationError(_(
                    'R-05: Cannot delete product "%(name)s" because transactions or lots already exist.'
                ) % {'name': rec.display_name})
        return super().unlink()

    @api.private
    def _check_unique_company_default_code(self):
        for tmpl in self.sudo():
            if not tmpl.default_code or not tmpl.company_id:
                continue
            dup = self.env['product.template'].sudo().search_count([
                ('company_id', '=', tmpl.company_id.id),
                ('default_code', '=', tmpl.default_code),
                ('id', '!=', tmpl.id),
            ])
            if dup:
                raise ValidationError(_(
                    'Product internal code "%(code)s" must be unique per owning company.'
                ) % {'code': tmpl.default_code})

    @api.model
    def load(self, fields_list, data):
        if not (self.env.su or self.env.uid == SUPERUSER_ID or self.env.user.has_group('base.group_system')):
            user = self.env.user
            if not (
                user.has_group('alter3d_security.group_alter3d_owner')
                or user.has_group('alter3d_security.group_alter3d_manager')
            ):
                raise AccessError(_('R-07: Only Operational Owners or Managers may import products.'))
            base_fields = {f.split('/')[0].split(':')[0] for f in fields_list}
            if (
                {'standard_price', 'alter3d_landed_shipping_dzd', 'alter3d_effective_landed_cost'} & base_fields
                and not self._alter3d_can_view_costs()
            ):
                raise AccessError(_('B-01: Importing cost fields is forbidden for your role.'))
            if 'company_id' not in base_fields and len(self.env.companies) != 1:
                raise ValidationError(_('R-07: Product bulk import requires explicit company_id or single company.'))
        return super().load(fields_list, data)


class ProductProduct(models.Model):
    """P2-04 / B-01 / B-04 / R-05: Variant cost hiding, company prefixing, and transaction lock."""

    _name = 'product.product'
    _inherit = ['product.product', 'alter3d.cost.guard.mixin']
    _check_company_auto = True

    _alter3d_cost_fields = frozenset({
        'standard_price',
        'alter3d_landed_shipping_dzd',
        'alter3d_effective_landed_cost',
        'avg_cost',
        'total_value',
        'cost_currency_id',
        'seller_ids',
        'variant_seller_ids',
    })

    alter3d_effective_landed_cost = fields.Float(
        string='Effective Landed Cost (DZD)',
        digits='Product Price',
        compute='_compute_alter3d_variant_landed_cost',
        store=True,
        compute_sudo=True,
        groups='alter3d_inventory.group_alter3d_cost_viewer',
        help='PRO-01: Variant standard/purchase cost plus template landed shipping/customs per unit.',
    )

    @api.depends('standard_price', 'product_tmpl_id.alter3d_landed_shipping_dzd')
    def _compute_alter3d_variant_landed_cost(self):
        for prod in self:
            prod_sudo = prod.sudo()
            prod_sudo.alter3d_effective_landed_cost = round(
                float(prod_sudo.standard_price or 0.0)
                + float(prod_sudo.product_tmpl_id.alter3d_landed_shipping_dzd or 0.0),
                2,
            )

    @api.model_create_multi
    def create(self, vals_list):
        prepared = []
        for vals in vals_list:
            v = dict(vals)
            if v.get('product_tmpl_id') and v.get('default_code'):
                tmpl = self.env['product.template'].sudo().browse(v['product_tmpl_id'])
                if tmpl.company_id:
                    prefix = _company_code_prefix(tmpl.company_id)
                    code = v['default_code'].strip()
                    if code and not code.upper().startswith(f'{prefix}-'):
                        v['default_code'] = f'{prefix}-{code}'
            prepared.append(v)
        return super().create(prepared)

    def write(self, vals):
        is_install = not self.env.registry.ready
        if not is_install and not self.env.su and 'default_code' in vals:
            for rec in self:
                if rec.product_tmpl_id._has_business_transactions():
                    if (vals['default_code'] or '') != (rec.default_code or ''):
                        raise ValidationError(_('R-05: Variant internal code is locked after first transaction.'))
        return super().write(vals)

    @api.model
    def load(self, fields_list, data):
        if not (self.env.su or self.env.uid == SUPERUSER_ID or self.env.user.has_group('base.group_system')):
            user = self.env.user
            if not (
                user.has_group('alter3d_security.group_alter3d_owner')
                or user.has_group('alter3d_security.group_alter3d_manager')
            ):
                raise AccessError(_('R-07: Only Operational Owners or Managers may import product variants.'))
            base_fields = {f.split('/')[0].split(':')[0] for f in fields_list}
            if (
                {'standard_price', 'avg_cost', 'alter3d_landed_shipping_dzd', 'alter3d_effective_landed_cost'} & base_fields
                and not self._alter3d_can_view_costs()
            ):
                raise AccessError(_('B-01: Importing cost fields is forbidden for your role.'))
        return super().load(fields_list, data)


class ProductSupplierinfo(models.Model):
    """OD-02 / B-01 / PA-01: Enforce company consistency and block supplier prices from non-cost roles."""

    _name = 'product.supplierinfo'
    _inherit = ['product.supplierinfo', 'alter3d.cost.guard.mixin']
    _check_company_auto = True

    _alter3d_cost_fields = frozenset({'price', 'price_discounted', 'currency_id', 'partner_id'})

    @api.constrains('company_id', 'product_tmpl_id', 'partner_id')
    def _check_supplierinfo_company(self):
        for info in self.sudo():
            if not info.company_id:
                raise ValidationError(_('Supplier pricelist requires an owning company.'))
            if info.product_tmpl_id and info.product_tmpl_id.company_id.id != info.company_id.id:
                raise ValidationError(_('Supplier pricelist company must match product company.'))
            if info.partner_id and info.partner_id.company_id.id != info.company_id.id:
                raise ValidationError(_('Supplier pricelist company must match supplier company.'))

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None, *, active_test=True, bypass_access=False):
        if not bypass_access and not self._alter3d_can_view_costs():
            raise AccessError(_('B-01 / OD-02: Your role cannot access vendor purchase prices.'))
        return super()._search(
            domain, offset=offset, limit=limit, order=order, active_test=active_test, bypass_access=bypass_access
        )

    def read(self, fields=None, load='_classic_read'):
        if not self._alter3d_can_view_costs():
            raise AccessError(_('B-01 / OD-02: Your role cannot read vendor purchase prices.'))
        return super().read(fields=fields, load=load)
