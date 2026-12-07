from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


class StockLot(models.Model):
    """P2-06 / RB-2 Option B / PD-8 / LEGAL-01 / B-01: Company-owned lots with food-contact certs & cost hiding."""

    _name = 'stock.lot'
    _inherit = ['stock.lot', 'alter3d.cost.guard.mixin']
    _check_company_auto = True

    _alter3d_cost_fields = frozenset({
        'standard_price',
        'avg_cost',
        'total_value',
        'company_currency_id',
    })

    name = fields.Char(default='New')
    alter3d_supplier_lot_ref = fields.Char(
        string='Supplier Lot / Batch Ref',
        index=True,
        copy=False,
        help='PD-8: Original manufacturer/supplier batch label, distinct from internal series.',
    )
    alter3d_supplier_lot_warning = fields.Char(
        string='Supplier Lot Repeat Warning',
        compute='_compute_supplier_lot_warning',
    )
    is_food_contact = fields.Boolean(
        string='Food-Contact (Alimentaire)',
        compute='_compute_is_food_contact',
        store=True,
        readonly=False,
        tracking=True,
    )
    food_grade_cert_ref = fields.Char(
        string="Certificat d'Alimentarite / CACQE Ref",
        compute='_compute_food_grade_cert_ref',
        store=True,
        readonly=False,
        tracking=True,
    )
    food_grade_compliance_note = fields.Text(
        string='Material Compliance Note',
        compute='_compute_food_grade_compliance_note',
        store=True,
        readonly=False,
    )
    food_grade_status = fields.Selection(
        selection=[
            ('non_food', 'Non-Food'),
            ('pending_cert', 'Food-Contact (Certificate Pending)'),
            ('certified', 'Food-Contact Certified'),
        ],
        string='Food-Contact Status',
        compute='_compute_food_grade_status',
    )

    @api.depends('product_id', 'product_id.is_food_contact')
    def _compute_is_food_contact(self):
        for lot in self:
            lot.is_food_contact = bool(lot.is_food_contact or (lot.product_id and lot.product_id.is_food_contact))

    @api.depends('product_id', 'product_id.food_grade_cert_ref')
    def _compute_food_grade_cert_ref(self):
        for lot in self:
            if not lot.food_grade_cert_ref and lot.product_id and lot.product_id.food_grade_cert_ref:
                lot.food_grade_cert_ref = lot.product_id.food_grade_cert_ref
            else:
                lot.food_grade_cert_ref = lot.food_grade_cert_ref or False

    @api.depends('product_id', 'product_id.food_grade_compliance_note')
    def _compute_food_grade_compliance_note(self):
        for lot in self:
            if not lot.food_grade_compliance_note and lot.product_id and lot.product_id.food_grade_compliance_note:
                lot.food_grade_compliance_note = lot.product_id.food_grade_compliance_note
            else:
                lot.food_grade_compliance_note = lot.food_grade_compliance_note or False

    @api.depends('is_food_contact', 'food_grade_cert_ref')
    def _compute_food_grade_status(self):
        for lot in self:
            if not lot.is_food_contact:
                lot.food_grade_status = 'non_food'
            elif lot.food_grade_cert_ref and lot.food_grade_cert_ref.strip():
                lot.food_grade_status = 'certified'
            else:
                lot.food_grade_status = 'pending_cert'

    @api.depends('alter3d_supplier_lot_ref', 'product_id', 'company_id')
    def _compute_supplier_lot_warning(self):
        for lot in self:
            lot.alter3d_supplier_lot_warning = False
            if not lot.alter3d_supplier_lot_ref or not lot.product_id or not lot.company_id:
                continue
            domain = [
                ('company_id', '=', lot.company_id.id),
                ('product_id', '=', lot.product_id.id),
                ('alter3d_supplier_lot_ref', '=', lot.alter3d_supplier_lot_ref.strip()),
            ]
            origin_id = lot._origin.id if lot._origin else lot.id
            if isinstance(origin_id, int):
                domain.append(('id', '!=', origin_id))
            if self.env['stock.lot'].search_count(domain):
                lot.alter3d_supplier_lot_warning = _(
                    '⚠️ Supplier lot "%(ref)s" was already recorded for this item in this company.'
                ) % {'ref': lot.alter3d_supplier_lot_ref}

    @api.depends('product_id.company_id')
    def _compute_company_id(self):
        for lot in self:
            if lot.product_id and lot.product_id.company_id:
                lot.company_id = lot.product_id.company_id
            elif not lot.company_id:
                lot.company_id = self.env.company

    @api.constrains('company_id', 'product_id')
    def _check_rb2_lot_company(self):
        if not self.env.registry.ready:
            return
        for lot in self.sudo():
            if not lot.company_id:
                raise ValidationError(_('Owning company is mandatory for stock.lot (RB-2).'))
            if lot.product_id and lot.product_id.company_id and lot.product_id.company_id.id != lot.company_id.id:
                raise ValidationError(_(
                    'RB-2 Option B: Lot owning company must match product owning company.'
                ))

    @api.model_create_multi
    def create(self, vals_list):
        seq_sudo = self.env['ir.sequence'].sudo()
        prepared = []
        for vals in vals_list:
            v = dict(vals)
            product_id = v.get('product_id') or self.env.context.get('default_product_id')
            product = self.env['product.product'].sudo().browse(product_id) if product_id else False
            if product and product.company_id:
                if 'company_id' in v and v['company_id'] and v['company_id'] != product.company_id.id:
                    raise ValidationError(_(
                        'RB-2 Option B: Lot company_id must match product company_id.'
                    ))
                if 'company_id' in v and not v['company_id']:
                    raise ValidationError(_('Owning company is mandatory for stock.lot.'))
                v['company_id'] = product.company_id.id
            elif 'company_id' in v and not v['company_id']:
                raise ValidationError(_('Owning company is mandatory for stock.lot.'))
            elif not v.get('company_id'):
                v['company_id'] = self.env.company.id

            if product and product.is_food_contact:
                if not v.get('is_food_contact'):
                    v['is_food_contact'] = True
                if not v.get('food_grade_cert_ref') and product.food_grade_cert_ref:
                    v['food_grade_cert_ref'] = product.food_grade_cert_ref
                if not v.get('food_grade_compliance_note') and product.food_grade_compliance_note:
                    v['food_grade_compliance_note'] = product.food_grade_compliance_note

            if not v.get('name') or v['name'] == 'New':
                seq_num = seq_sudo.next_by_code('alter3d.stock.lot') or '00001'
                v['name'] = f"LOT-{v['company_id']}-{seq_num}"
            prepared.append(v)
        return super().create(prepared)

    def write(self, vals):
        if 'company_id' in vals and not vals['company_id']:
            raise ValidationError(_('Owning company cannot be cleared on stock.lot.'))
        if 'company_id' in vals:
            for lot in self.sudo():
                prod_id = vals.get('product_id') or lot.product_id.id
                prod = self.env['product.product'].sudo().browse(prod_id)
                if prod and prod.company_id and vals['company_id'] != prod.company_id.id:
                    raise ValidationError(_('RB-2 Option B: Lot company_id must match product company_id.'))
        return super().write(vals)

    def action_verify_food_contact(self):
        """LEGAL-01: Assert food-contact lot carries a non-empty certificate reference."""
        for lot in self:
            if not lot.is_food_contact:
                raise ValidationError(_('Lot is not marked as Food-Contact (Alimentaire).'))
            if not lot.food_grade_cert_ref or not lot.food_grade_cert_ref.strip():
                raise ValidationError(_(
                    "LEGAL-01: Food-Contact lots require a valid Certificat d'Alimentarite / CACQE reference."
                ))
        return True

    @api.model
    def load(self, fields_list, data):
        if not (self.env.su or self.env.uid == SUPERUSER_ID or self.env.user.has_group('base.group_system')):
            if not self.env.user.has_group('alter3d_security.group_alter3d_owner'):
                raise AccessError(_('FD-6 / R-07: Only Operational Owners may run bulk lot imports.'))
        return super().load(fields_list, data)


class Alter3dBarcode(models.Model):
    """R-06 / FX-07: Company-scoped barcode registry (`ALTER-000001`), lookup, and logged override."""

    _name = 'alter3d.barcode'
    _description = 'ALTER3D Company-Scoped Barcode Registry'
    _inherit = ['alter3d.company.validator.mixin', 'mail.thread']
    _check_company_auto = True
    _order = 'company_id asc, id desc'

    name = fields.Char(string='Label', compute='_compute_name', store=True)
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        default=lambda self: self.env.company,
        ondelete='restrict',
    )
    barcode = fields.Char(
        string='Barcode',
        required=True,
        index=True,
        copy=False,
        default='New',
        tracking=True,
    )
    barcode_type = fields.Selection(
        selection=[
            ('product', 'Product / Variant'),
            ('spool_lot', 'Filament Spool / Lot'),
            ('location', 'Warehouse Zone'),
            ('override', 'Manual Override Reference'),
        ],
        string='Barcode Type',
        required=True,
        default='product',
    )
    product_id = fields.Many2one(
        'product.product',
        string='Product',
        required=True,
        check_company=True,
        index=True,
        ondelete='cascade',
    )
    lot_id = fields.Many2one(
        'stock.lot',
        string='Lot / Serial',
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    active = fields.Boolean(default=True)
    notes = fields.Char(string='Notes')

    _company_barcode_uniq = models.Constraint(
        'UNIQUE (company_id, barcode)',
        'Barcode must be unique per owning company (FX-07 / R-06).',
    )

    @api.depends('barcode', 'product_id')
    def _compute_name(self):
        for rec in self:
            if rec.barcode and rec.product_id:
                rec.name = f'{rec.barcode} — {rec.product_id.display_name}'
            else:
                rec.name = rec.barcode or 'New'

    @api.constrains('company_id', 'barcode')
    def _check_unique_company_barcode(self):
        for rec in self.sudo():
            if not rec.company_id or not rec.barcode:
                continue
            dup = self.sudo().search_count([
                ('company_id', '=', rec.company_id.id),
                ('barcode', '=', rec.barcode),
                ('id', '!=', rec.id),
            ])
            if dup:
                raise ValidationError(_(
                    'Barcode "%(barcode)s" already exists in this company.'
                ) % {'barcode': rec.barcode})

    @api.constrains('lot_id', 'product_id')
    def _check_lot_matches_product(self):
        for rec in self:
            if rec.lot_id and rec.lot_id.product_id != rec.product_id:
                raise ValidationError(_('Barcode lot must belong to the selected product.'))

    @api.model_create_multi
    def create(self, vals_list):
        seq_sudo = self.env['ir.sequence'].sudo()
        prepared = []
        seen_pairs = set()
        for vals in vals_list:
            v = dict(vals)
            if v.get('product_id') and not v.get('company_id'):
                prod = self.env['product.product'].sudo().browse(v['product_id'])
                if prod.company_id:
                    v['company_id'] = prod.company_id.id
            if not v.get('barcode') or v['barcode'] == 'New':
                seq_num = seq_sudo.next_by_code('alter3d.barcode') or '000001'
                v['barcode'] = f'ALTER-{seq_num}'
            else:
                v['barcode'] = (v['barcode'] or '').strip()
            cid = v.get('company_id') or self.env.company.id
            code = v.get('barcode')
            if cid and code:
                pair = (cid, code)
                if pair in seen_pairs or self.sudo().search_count([
                    ('company_id', '=', cid),
                    ('barcode', '=', code),
                ]):
                    raise ValidationError(_(
                        'Barcode "%(barcode)s" already exists in this company.'
                    ) % {'barcode': code})
                seen_pairs.add(pair)
            prepared.append(v)
        return super().create(prepared)

    def write(self, vals):
        if 'barcode' in vals or 'company_id' in vals:
            vals = dict(vals)
            if 'barcode' in vals and vals['barcode']:
                vals['barcode'] = vals['barcode'].strip()
            for rec in self:
                cid = vals.get('company_id') or rec.company_id.id
                code = vals.get('barcode') if 'barcode' in vals else rec.barcode
                if cid and code and self.sudo().search_count([
                    ('company_id', '=', cid),
                    ('barcode', '=', code),
                    ('id', '!=', rec.id),
                ]):
                    raise ValidationError(_(
                        'Barcode "%(barcode)s" already exists in this company.'
                    ) % {'barcode': code})
        return super().write(vals)

    @api.model
    def lookup_barcode(self, barcode_value):
        """R-06: Strictly company-scoped barcode lookup (returns zero cost fields)."""
        code = (barcode_value or '').strip()
        if not code:
            return False
        rec = self.search([
            ('barcode', '=', code),
            ('company_id', 'in', self.env.companies.ids),
            ('active', '=', True),
        ], limit=1)
        if rec:
            return {
                'barcode_id': rec.id,
                'barcode': rec.barcode,
                'barcode_type': rec.barcode_type,
                'company_id': rec.company_id.id,
                'product_id': rec.product_id.id,
                'product_name': rec.product_id.display_name,
                'default_code': rec.product_id.default_code,
                'lot_id': rec.lot_id.id or False,
                'lot_name': rec.lot_id.name if rec.lot_id else False,
                'is_food_contact': bool(rec.lot_id.is_food_contact if rec.lot_id else rec.product_id.is_food_contact),
            }
        # Fallback to native product.product.barcode strictly within allowed companies
        prod = self.env['product.product'].search([
            ('barcode', '=', code),
            ('company_id', 'in', self.env.companies.ids),
        ], limit=1)
        if prod:
            return {
                'barcode_id': False,
                'barcode': prod.barcode,
                'barcode_type': 'product',
                'company_id': prod.company_id.id,
                'product_id': prod.id,
                'product_name': prod.display_name,
                'default_code': prod.default_code,
                'lot_id': False,
                'lot_name': False,
                'is_food_contact': bool(prod.is_food_contact),
            }
        return False

    @api.model
    def action_manual_barcode_override(self, product_id, lot_id=False, reason='Damaged physical sticker override'):
        """R-06: 1-click Owner/Manager manual barcode override logged in alter3d.audit.log."""
        user = self.env.user
        if self.env.su or self.env.uid == SUPERUSER_ID:
            raise AccessError(_('R-06: Manual barcode override must run as a named Owner or Manager.'))
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        ):
            raise AccessError(_('R-06: Only Operational Owners or Managers can perform manual barcode overrides.'))

        product = self.env['product.product'].browse(int(product_id))
        if not product.exists():
            raise ValidationError(_('Selected product does not exist.'))
        product.check_access('read')
        if product.company_id.id not in self.env.companies.ids:
            raise AccessError(_('Cross-company manual barcode override is forbidden.'))

        lot = False
        if lot_id:
            lot = self.env['stock.lot'].browse(int(lot_id))
            if not lot.exists():
                raise ValidationError(_('Selected lot does not exist.'))
            lot.check_access('read')
            if lot.company_id.id != product.company_id.id or lot.product_id.id != product.id:
                raise ValidationError(_('Override lot must match the selected product and company.'))

        clean_reason = (reason or '').strip() or 'Damaged physical sticker override'
        self.env['alter3d.audit.log'].log_event(
            company=product.company_id,
            event_code='BARCODE_MANUAL_OVERRIDE',
            summary=f'Manual barcode override for product {product.default_code or product.id}',
            res_model='product.product',
            res_id=product.id,
            details={
                'product_id': product.id,
                'lot_id': lot.id if lot else False,
                'reason': clean_reason,
            },
        )
        return {
            'override': True,
            'company_id': product.company_id.id,
            'product_id': product.id,
            'product_name': product.display_name,
            'default_code': product.default_code,
            'lot_id': lot.id if lot else False,
            'lot_name': lot.name if lot else False,
            'reason': clean_reason,
        }


class ProductProductBarcodeAction(models.Model):
    _inherit = 'product.product'

    alter3d_barcode_ids = fields.One2many('alter3d.barcode', 'product_id', string='ALTER3D Barcodes')

    def action_generate_alter3d_barcode(self):
        """Generate an ALTER-000001 company-scoped barcode entry for this variant."""
        Barcode = self.env['alter3d.barcode']
        created = Barcode
        for prod in self:
            existing = Barcode.search([
                ('company_id', '=', prod.company_id.id),
                ('product_id', '=', prod.id),
                ('lot_id', '=', False),
            ], limit=1)
            if existing:
                rec = existing
            else:
                rec = Barcode.create({
                    'company_id': prod.company_id.id,
                    'product_id': prod.id,
                    'barcode_type': 'product',
                })
            if not prod.barcode:
                prod.barcode = rec.barcode
            created |= rec
        return created


class ProductTemplateBarcodeAction(models.Model):
    _inherit = 'product.template'

    def action_generate_alter3d_barcode(self):
        return self.mapped('product_variant_ids').action_generate_alter3d_barcode()
