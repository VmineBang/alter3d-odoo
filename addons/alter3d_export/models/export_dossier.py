from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.fields import Domain


_EXPORT_GUARD_TOKEN = object()

EXPORT_FINANCE_GROUPS = (
    'alter3d_security.group_alter3d_owner',
    'alter3d_security.group_alter3d_finance',
)
EXPORT_FINANCE_GROUPS_CSV = ','.join(EXPORT_FINANCE_GROUPS)

EXPORT_ACTOR_GROUPS = (
    'alter3d_security.group_alter3d_owner',
    'alter3d_security.group_alter3d_finance',
    'alter3d_security.group_alter3d_manager',
    'alter3d_security.group_alter3d_shipping',
)

_EXPORT_GUARDED_FIELDS = frozenset({
    'state',
    'docs_verified_by',
    'docs_verified_at',
    'customs_cleared_by',
    'customs_cleared_at',
    'shipped_by',
    'shipped_at',
})

INCOTERM_SELECTION = [
    ('EXW', 'EXW — Ex Works'),
    ('FOB', 'FOB — Free On Board'),
    ('CPT', 'CPT — Carriage Paid To'),
    ('CIF', 'CIF — Cost, Insurance & Freight'),
    ('DAP', 'DAP — Delivered At Place'),
    ('DDP', 'DDP — Delivered Duty Paid'),
]

HS_CODE_SELECTION = [
    ('8485.20', '8485.20 — Additive Manufacturing / 3D Machines & Parts'),
    ('3916.90', '3916.90 — Thermoplastic Filament / Monofilament (PLA / PETG)'),
    ('3926.90', '3926.90 — Technical Plastic Parts, Bucks & Polymer Molds'),
    ('3406.00', '3406.00 — Artisan Candles & Natural Wax Creations'),
]


class Alter3dExportDossier(models.Model):
    """EXPORT-01: Worldwide Export Shipment & Algerian Customs Compliance Dossier."""

    _name = 'alter3d.export.dossier'
    _description = 'ALTER3D Worldwide Export & Customs Dossier'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'alter3d.cost.privacy.mixin',
        'mail.thread',
        'mail.activity.mixin',
    ]
    _check_company_auto = True
    _order = 'id desc'

    _alter3d_company_excluded_fields = (
        models.BaseModel._alter3d_company_excluded_fields
        if hasattr(models.BaseModel, '_alter3d_company_excluded_fields')
        else frozenset()
    ) | frozenset({
        'company_id',
        'create_uid',
        'write_uid',
        'docs_verified_by',
        'customs_cleared_by',
        'shipped_by',
        'message_ids',
        'message_follower_ids',
        'message_partner_ids',
        'message_main_attachment_id',
        'activity_ids',
        'website_message_ids',
        'rating_ids',
    })

    _alter3d_cost_fields = frozenset({
        'freight_broker_cost_dzd',
        'estimated_export_margin_dzd',
    })

    name = fields.Char(
        string='Export Dossier Ref',
        required=True,
        copy=False,
        default='New',
        readonly=True,
        tracking=True,
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    dzd_currency_id = fields.Many2one(
        'res.currency',
        string='Local Currency (DZD)',
        required=True,
        default=lambda self: self.env.company.currency_id or self.env.ref('base.DZD'),
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Foreign Buyer / Consignee',
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    destination_country_id = fields.Many2one(
        'res.country',
        string='Destination Country',
        required=True,
        index=True,
        ondelete='restrict',
        tracking=True,
    )
    destination_city_port = fields.Char(string='Destination Port / Airport')
    incoterm = fields.Selection(
        selection=INCOTERM_SELECTION,
        string='Incoterm (ICC 2020)',
        required=True,
        default='FOB',
        tracking=True,
    )
    export_currency_id = fields.Many2one(
        'res.currency',
        string='Export Billing Currency',
        required=True,
        default=lambda self: self.env.ref('base.EUR', raise_if_not_found=False) or self.env.company.currency_id,
    )
    declared_export_amount = fields.Monetary(
        string='Declared Customs Value',
        currency_field='export_currency_id',
        default=0.0,
        tracking=True,
    )

    sale_order_id = fields.Many2one(
        'sale.order',
        string='Sales Order',
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    invoice_id = fields.Many2one(
        'account.move',
        string='Commercial Export Invoice',
        check_company=True,
        domain="[('move_type', '=', 'out_invoice'), ('company_id', '=', company_id)]",
        ondelete='restrict',
    )

    hs_code = fields.Selection(
        selection=HS_CODE_SELECTION,
        string='Harmonized System (HS / SH) Code',
        required=True,
        default='8485.20',
        tracking=True,
    )
    net_weight_kg = fields.Float(string='Net Weight (kg)', digits=(10, 3), required=True, default=1.0)
    gross_weight_kg = fields.Float(string='Gross Weight (kg)', digits=(10, 3), required=True, default=1.2)
    packages_count = fields.Integer(string='Packages / Boxes Count', required=True, default=1)

    bank_domiciliation_ref = fields.Char(
        string='Bank Domiciliation Ref',
        tracking=True,
        help='Algerian commercial bank export domiciliation & repatriation reference.',
    )
    customs_transitaire_name = fields.Char(
        string='Customs Broker (Transitaire Agréé)',
        tracking=True,
    )
    customs_declaration_ref = fields.Char(string='Customs EX1 / D10 Declaration Ref')
    international_carrier = fields.Char(
        string='International Carrier',
        default='DHL Express / Air Algérie Cargo',
    )
    awb_or_bl_number = fields.Char(string='AWB / Bill of Lading Ref', tracking=True)

    # Mandatory EXPORT-01 Compliance Checklist
    certificate_of_origin_ready = fields.Boolean(
        string='Certificate of Origin (CACI / EUR.1) Ready',
        default=False,
        tracking=True,
    )
    commercial_invoice_ready = fields.Boolean(
        string='Commercial Export Invoice Ready (0% TVA Export)',
        default=False,
        tracking=True,
    )
    packing_list_ready = fields.Boolean(
        string='Detailed Packing List Ready',
        default=False,
        tracking=True,
    )
    cacqe_or_msds_ready = fields.Boolean(
        string='CACQE / MSDS / Material Compliance Ready',
        default=False,
        tracking=True,
    )
    all_mandatory_docs_ready = fields.Boolean(
        string='All Mandatory Docs Verified',
        compute='_compute_all_mandatory_docs_ready',
        store=True,
    )

    # Strictly Owner & Finance restricted DZD cost & margin fields
    freight_broker_cost_dzd = fields.Monetary(
        string='Internal Freight & Transitaire Cost (DA)',
        currency_field='dzd_currency_id',
        default=0.0,
        groups=EXPORT_FINANCE_GROUPS_CSV,
    )
    estimated_export_margin_dzd = fields.Monetary(
        string='Estimated Net Export Margin (DA)',
        currency_field='dzd_currency_id',
        default=0.0,
        groups=EXPORT_FINANCE_GROUPS_CSV,
    )

    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('docs_verified', 'Export Docs Verified'),
            ('customs_cleared', 'Customs Cleared'),
            ('shipped_abroad', 'Shipped Abroad'),
            ('cancelled', 'Cancelled'),
        ],
        string='Export State',
        required=True,
        default='draft',
        readonly=True,
        index=True,
        tracking=True,
    )
    docs_verified_by = fields.Many2one('res.users', string='Docs Verified By', readonly=True, copy=False)
    docs_verified_at = fields.Datetime(string='Docs Verified At', readonly=True, copy=False)
    customs_cleared_by = fields.Many2one('res.users', string='Customs Cleared By', readonly=True, copy=False)
    customs_cleared_at = fields.Datetime(string='Customs Cleared At', readonly=True, copy=False)
    shipped_by = fields.Many2one('res.users', string='Shipped By', readonly=True, copy=False)
    shipped_at = fields.Datetime(string='Shipped At', readonly=True, copy=False)
    notes = fields.Text(string='Customs & Consignee Instructions')

    @api.model
    @api.private
    def _alter3d_can_read_costs(self):
        """Restrict internal export freight cost & DZD margin strictly to Owner and Finance."""
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if not user or not user.active:
            return False
        return any(user.has_group(grp) for grp in EXPORT_FINANCE_GROUPS)

    @api.model
    @api.private
    def _alter3d_check_domain_no_cost_fields(self, domain):
        if not domain or not self._alter3d_cost_fields or self._alter3d_can_read_costs():
            return
        cost_set = self._alter3d_cost_fields
        try:
            for cond in Domain(domain).iter_conditions():
                root = self._alter3d_extract_field_root(getattr(cond, 'field_expr', ''))
                if root in cost_set:
                    raise AccessError(_(
                        'EXPORT-01: Filtering or searching on internal export freight cost and margin fields is forbidden.'
                    ))
            return
        except AccessError:
            raise
        except Exception:
            super()._alter3d_check_domain_no_cost_fields(domain)

    def _read_format(self, fnames, load='_classic_read'):
        if self._alter3d_cost_fields and not self._alter3d_can_read_costs():
            if any(f in self._alter3d_cost_fields for f in (fnames or ())):
                raise AccessError(_(
                    'EXPORT-01: Internal export freight cost and DZD margin fields are restricted strictly to Owner and Finance.'
                ))
        return super()._read_format(fnames, load=load)

    def export_data(self, fields_to_export):
        if self._alter3d_cost_fields and not self._alter3d_can_read_costs():
            for spec in (fields_to_export or ()):
                root = self._alter3d_extract_field_root(str(spec).split('/', 1)[0])
                if root in self._alter3d_cost_fields:
                    raise AccessError(_('EXPORT-01: Exporting protected export freight cost or margin fields is forbidden.'))
        return super().export_data(fields_to_export)

    @api.model
    @api.private
    def _check_export_group_specs_no_costs(self, domain=(), groupby=(), aggregates=(), having=(), order=None):
        if not self._alter3d_cost_fields or self._alter3d_can_read_costs():
            return
        self._alter3d_check_domain_no_cost_fields(domain)
        if order and isinstance(order, str):
            for part in order.split(','):
                col = self._alter3d_extract_field_root(part.strip().split(' ', 1)[0])
                if col in self._alter3d_cost_fields:
                    raise AccessError(_('EXPORT-01: Ordering by internal export cost/margin fields is forbidden.'))
        for spec in tuple(groupby or ()) + tuple(aggregates or ()):
            if self._alter3d_extract_field_root(spec) in self._alter3d_cost_fields:
                raise AccessError(_('EXPORT-01: Grouping or aggregating internal export cost/margin fields is forbidden.'))
        if having:
            if hasattr(having, 'iter_conditions'):
                for cond in having.iter_conditions():
                    if self._alter3d_extract_field_root(getattr(cond, 'field_expr', '')) in self._alter3d_cost_fields:
                        raise AccessError(_('EXPORT-01: Filtering aggregates on internal export cost/margin fields is forbidden.'))
            else:
                for hv in (having if isinstance(having, (list, tuple)) else [having]):
                    if isinstance(hv, (list, tuple)) and len(hv) >= 1 and isinstance(hv[0], str):
                        if self._alter3d_extract_field_root(hv[0]) in self._alter3d_cost_fields:
                            raise AccessError(_('EXPORT-01: Filtering aggregates on internal export cost/margin fields is forbidden.'))

    @api.model
    def formatted_read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        self._check_export_group_specs_no_costs(
            domain=domain, groupby=groupby, aggregates=aggregates, having=having, order=order
        )
        return super().formatted_read_group(
            domain, groupby=groupby, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.model
    def formatted_read_grouping_sets(
        self, domain, grouping_sets=(), aggregates=(), *, having=(), offset=0, limit=None, order=None
    ):
        flat_gb = [spec for gs in (grouping_sets or ()) for spec in gs]
        self._check_export_group_specs_no_costs(
            domain=domain, groupby=flat_gb, aggregates=aggregates, having=having, order=order
        )
        return super().formatted_read_grouping_sets(
            domain, grouping_sets=grouping_sets, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.depends(
        'certificate_of_origin_ready',
        'commercial_invoice_ready',
        'packing_list_ready',
        'cacqe_or_msds_ready',
    )
    def _compute_all_mandatory_docs_ready(self):
        for rec in self:
            rec.all_mandatory_docs_ready = bool(
                rec.certificate_of_origin_ready
                and rec.commercial_invoice_ready
                and rec.packing_list_ready
                and rec.cacqe_or_msds_ready
            )

    @api.constrains(
        'destination_country_id',
        'net_weight_kg',
        'gross_weight_kg',
        'packages_count',
        'declared_export_amount',
        'freight_broker_cost_dzd',
    )
    def _check_export_dossier_constraints(self):
        for rec in self.sudo():
            if rec.destination_country_id and rec.destination_country_id.code == 'DZ':
                raise ValidationError(_(
                    'EXPORT-01: Destination Country cannot be Algeria (DZ) on an international export dossier; '
                    'use domestic 58-wilaya Shipping instead.'
                ))
            if rec.net_weight_kg <= 0.0:
                raise ValidationError(_('Net weight (kg) must be strictly positive.'))
            if rec.gross_weight_kg < rec.net_weight_kg:
                raise ValidationError(_('Gross weight (kg) must be greater than or equal to Net weight (kg).'))
            if rec.packages_count < 1:
                raise ValidationError(_('Packages count must be at least 1.'))
            if (rec.declared_export_amount or 0.0) < 0.0 or (rec.freight_broker_cost_dzd or 0.0) < 0.0:
                raise ValidationError(_('Declared export value and freight costs cannot be negative.'))

    @api.private
    def _write_export_guarded(self, vals, _token=None):
        if _token is not _EXPORT_GUARD_TOKEN:
            raise AccessError(_('RC-2: Direct mutation of export compliance state is forbidden.'))
        return super(Alter3dExportDossier, self.sudo()).write(vals)

    @api.private
    def _assert_export_actor(self):
        self.ensure_one()
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if not user or not user.active:
            raise AccessError(_('Active user required for export compliance operations.'))
        if self.company_id.id not in user.company_ids.ids or self.company_id.id not in self.env.companies.ids:
            raise AccessError(_('Cross-company export dossier operation is forbidden.'))
        if not any(user.has_group(g) for g in EXPORT_ACTOR_GROUPS):
            raise AccessError(_('EXPORT-01: Only Owner, Finance, Manager, or Shipping may advance export dossiers.'))
        return True

    @api.private
    def _assert_mandatory_export_docs(self, require_customs_refs=False):
        self.ensure_one()
        missing = []
        if not self.certificate_of_origin_ready:
            missing.append('Certificate of Origin')
        if not self.commercial_invoice_ready:
            missing.append('Commercial Export Invoice')
        if not self.packing_list_ready:
            missing.append('Packing List')
        if not self.cacqe_or_msds_ready:
            missing.append('CACQE / MSDS Sheet')
        if require_customs_refs:
            if not (self.bank_domiciliation_ref or '').strip():
                missing.append('Bank Domiciliation Ref')
            if not (self.customs_transitaire_name or '').strip():
                missing.append('Customs Transitaire Name')
        if missing:
            raise ValidationError(_(
                'EXPORT-01 Compliance Gate: Cannot advance export dossier %(ref)s — missing mandatory items: %(items)s.'
            ) % {
                'ref': self.name,
                'items': ', '.join(missing),
            })

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        prepared = []
        for vals in vals_list:
            if not self.env.su and self.env.uid != SUPERUSER_ID:
                if _EXPORT_GUARDED_FIELDS & set(vals):
                    raise AccessError(_('RC-2: Export dossiers must start in Draft without forged clearance flags.'))
            v = dict(vals)
            if not v.get('name') or v['name'] == 'New':
                v['name'] = seq.next_by_code('alter3d.export.dossier') or 'EXP-NEW'
            prepared.append(v)
        return super().create(prepared)

    def write(self, vals):
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            if _EXPORT_GUARDED_FIELDS & set(vals):
                raise AccessError(_('RC-2: Use the Export Compliance workflow buttons instead of direct state writes.'))
            doc_flags = {
                'certificate_of_origin_ready',
                'commercial_invoice_ready',
                'packing_list_ready',
                'cacqe_or_msds_ready',
            }
            if (doc_flags & set(vals)) and any(rec.state in ('customs_cleared', 'shipped_abroad') for rec in self.sudo()):
                raise ValidationError(_('Cannot uncheck mandatory compliance documents after Customs Clearance.'))
        return super().write(vals)

    def action_verify_docs(self):
        """Step 1: Verify mandatory export document pack (draft -> docs_verified)."""
        now_dt = fields.Datetime.now()
        for rec in self:
            rec._assert_export_actor()
            if rec.state != 'draft':
                raise ValidationError(_('Only Draft export dossiers can transition to Export Docs Verified.'))
            rec._assert_mandatory_export_docs(require_customs_refs=False)
            rec._write_export_guarded(
                {
                    'state': 'docs_verified',
                    'docs_verified_by': self.env.user.id,
                    'docs_verified_at': now_dt,
                },
                _token=_EXPORT_GUARD_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='EXPORT_DOCS_VERIFIED',
                summary=f'Export dossier {rec.name} documents verified ({rec.destination_country_id.code}, {rec.incoterm})',
                res_model=rec._name,
                res_id=rec.id,
                details={'hs_code': rec.hs_code, 'incoterm': rec.incoterm},
            )
        return True

    def action_clear_customs(self):
        """Step 2: Record Algerian customs clearance; strictly refuses if mandatory docs are unchecked."""
        now_dt = fields.Datetime.now()
        for rec in self:
            rec._assert_export_actor()
            rec._assert_mandatory_export_docs(require_customs_refs=True)
            if rec.state not in ('draft', 'docs_verified'):
                raise ValidationError(_('Only Draft or Docs-Verified dossiers can be marked Customs Cleared.'))
            vals = {
                'state': 'customs_cleared',
                'customs_cleared_by': self.env.user.id,
                'customs_cleared_at': now_dt,
            }
            if not rec.docs_verified_at:
                vals['docs_verified_by'] = self.env.user.id
                vals['docs_verified_at'] = now_dt
            rec._write_export_guarded(vals, _token=_EXPORT_GUARD_TOKEN)
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='EXPORT_CUSTOMS_CLEARED',
                summary=f'Export dossier {rec.name} cleared customs via {rec.customs_transitaire_name}',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'destination': rec.destination_country_id.code,
                    'bank_domiciliation_ref': rec.bank_domiciliation_ref,
                    'transitaire': rec.customs_transitaire_name,
                },
            )
        return True

    def action_mark_shipped_abroad(self):
        """Step 3: Dispatch international shipment after customs clearance."""
        now_dt = fields.Datetime.now()
        for rec in self:
            rec._assert_export_actor()
            if rec.state != 'customs_cleared':
                raise ValidationError(_('EXPORT-01: Dossier must reach Customs Cleared before marking Shipped Abroad.'))
            rec._assert_mandatory_export_docs(require_customs_refs=True)
            rec._write_export_guarded(
                {
                    'state': 'shipped_abroad',
                    'shipped_by': self.env.user.id,
                    'shipped_at': now_dt,
                },
                _token=_EXPORT_GUARD_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='EXPORT_SHIPPED_ABROAD',
                summary=f'Export dossier {rec.name} shipped abroad to {rec.destination_country_id.name}',
                res_model=rec._name,
                res_id=rec.id,
                details={'awb_or_bl': rec.awb_or_bl_number or ''},
            )
        return True

    def action_cancel_dossier(self):
        for rec in self:
            rec._assert_export_actor()
            if rec.state == 'shipped_abroad':
                raise ValidationError(_('Shipped export dossiers cannot be cancelled directly.'))
            rec._write_export_guarded({'state': 'cancelled'}, _token=_EXPORT_GUARD_TOKEN)
        return True
