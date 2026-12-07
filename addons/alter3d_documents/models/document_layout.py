import re

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


_LAYOUT_TOKEN = object()

DOC_TYPE_SELECTION = [
    ('quotation_devis', 'Quotation / Devis'),
    ('proforma', 'Proforma'),
    ('sale_order', 'Sales Order'),
    ('invoice_facture', 'Invoice / Facture'),
    ('delivery_note', 'Delivery Note / Bon de Livraison'),
    ('payment_receipt', 'Payment / Deposit Receipt'),
    ('purchase_order', 'Purchase Order'),
    ('print_job_ticket', 'Print-Job Ticket'),
    ('shipping_reference', 'Shipping / Bordereau Reference'),
    ('expense_document', 'Expense Document'),
    ('production_form', 'Internal Production Form'),
    ('client_piece_receipt', 'Client Piece Bon de Réception (INTAKE-01)'),
    ('client_piece_exit', 'Client Piece Bon / État de Sortie (INTAKE-01)'),
    ('food_grade_qr_label', 'CACQE Food-Grade QR Certificate Label (PRO-11)'),
]

PAPER_SIZE_SELECTION = [
    ('a4', 'A4 (210 × 297 mm)'),
    ('a6', 'A6 (105 × 148 mm)'),
    ('label_60x40', 'Thermal Label 60 × 40 mm'),
    ('label_50x30', 'Thermal Label 50 × 30 mm'),
]

PRESENTATION_MODE_SELECTION = [
    ('auto', 'Auto (Follow Document / Fiscal Mode)'),
    ('bon_simplifie', 'Private / Bon Simplifié (Non Fiscal)'),
    ('facture_officielle', 'Official Fiscal (RC / NIF / NIS / AI / TVA)'),
]

LANGUAGE_MODE_SELECTION = [
    ('fr_ar', 'Bilingual French / Arabic (FR + AR)'),
    ('fr', 'French Only (FR)'),
    ('ar', 'Arabic Only (AR)'),
]

_LAYOUT_GUARDED_FIELDS = frozenset({
    'state',
    'revision_no',
    'published_by',
    'published_at',
    'last_health_status',
    'last_health_at',
    'last_health_message',
})

_UNSAFE_HTML_PATTERNS = (
    (re.compile(r'<\s*script\b', re.IGNORECASE), '<script> tags are forbidden in document templates'),
    (re.compile(r'\bon[a-z]{2,32}\s*=', re.IGNORECASE), 'inline on* event attributes are forbidden'),
    (re.compile(r'javascript\s*:', re.IGNORECASE), 'javascript: URIs are forbidden'),
    (re.compile(r'<\s*(iframe|object|embed|base|form)\b', re.IGNORECASE), 'active HTML embed/form tags are forbidden'),
    (re.compile(r'<\s*meta\b[^>]*http-equiv', re.IGNORECASE), 'meta http-equiv redirects are forbidden'),
    (re.compile(r'@import\b', re.IGNORECASE), 'external CSS @import directives are forbidden'),
    (re.compile(r'data\s*:', re.IGNORECASE), 'embedded data: URIs are forbidden in authored templates (use private assets)'),
    (re.compile(r'(?:https?|ftp|file)\s*://', re.IGNORECASE), 'remote or file:// URLs are forbidden in document header/footer HTML'),
)

_HEX_COLOR_RE = re.compile(r'^#[0-9a-fA-F]{6}$')


class Alter3dDocumentLayoutConfig(models.Model):
    """P14-01..P14-04 & R-22: Company-scoped editable FR/AR document layout & render health config."""

    _name = 'alter3d.document.layout.config'
    _description = 'ALTER3D Document Layout & Paper Config'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'company_id asc, doc_type asc, paper_size asc, id desc'

    name = fields.Char(string='Layout Name', required=True, tracking=True)
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    active = fields.Boolean(default=True, tracking=True)
    doc_type = fields.Selection(
        selection=DOC_TYPE_SELECTION,
        string='Document Type',
        required=True,
        default='client_piece_receipt',
        index=True,
        tracking=True,
    )
    paper_size = fields.Selection(
        selection=PAPER_SIZE_SELECTION,
        string='Paper / Label Format',
        required=True,
        default='a4',
        tracking=True,
    )
    paperformat_id = fields.Many2one(
        'report.paperformat',
        string='QWeb Paper Format',
        ondelete='restrict',
    )
    presentation_mode = fields.Selection(
        selection=PRESENTATION_MODE_SELECTION,
        string='Presentation Mode',
        required=True,
        default='auto',
        tracking=True,
    )
    language_mode = fields.Selection(
        selection=LANGUAGE_MODE_SELECTION,
        string='Language Mode',
        required=True,
        default='fr_ar',
    )
    is_default = fields.Boolean(string='Company Default for Type & Size', default=True, tracking=True)
    accent_color = fields.Char(string='Brand Accent Color (Hex)', default='#166FFF', required=True)
    show_barcode = fields.Boolean(string='Show Code128 / QR Barcode', default=True)

    # Editable FR / AR Header & Footer
    header_title_fr = fields.Char(string='Header Title (FR)', default='ALTER 3D PRINT')
    header_title_ar = fields.Char(string='Header Title (AR)', default='ألتير 3D')
    header_subtitle_fr = fields.Char(string='Header Subtitle (FR)')
    header_subtitle_ar = fields.Char(string='Header Subtitle (AR)')
    footer_text_fr = fields.Char(
        string='Footer Note (FR)',
        default='Merci pour votre confiance — Conservez ce bon pour tout retrait.',
    )
    footer_text_ar = fields.Char(
        string='Footer Note (AR)',
        default='شكراً لثقتكم — يرجى الاحتفاظ بهذا الوصل عند الاستلام.',
    )
    header_html = fields.Text(string='Custom Header HTML Snippet (Sanitized)')
    footer_html = fields.Text(string='Custom Footer HTML Snippet (Sanitized)')
    header_logo_asset_id = fields.Many2one(
        'alter3d.file.asset',
        string='Private Header Graphic Asset',
        check_company=True,
        domain="[('asset_kind', '=', 'image')]",
        ondelete='set null',
    )
    header_logo_image = fields.Binary(string='Uploaded Header Logo (PNG/JPG)', attachment=False)
    report_name = fields.Char(
        string='Target QWeb Report Name',
        help='Optional QWeb report_name validated during render health check.',
    )

    # Lifecycle & Render Health Check (guarded by _LAYOUT_TOKEN)
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('published', 'Published'),
            ('archived', 'Archived'),
        ],
        string='Lifecycle State',
        required=True,
        default='draft',
        readonly=True,
        tracking=True,
        index=True,
    )
    revision_no = fields.Integer(string='Published Revision', default=0, readonly=True)
    published_by = fields.Many2one('res.users', string='Published By', readonly=True, copy=False)
    published_at = fields.Datetime(string='Published At', readonly=True, copy=False)
    last_health_status = fields.Selection(
        selection=[
            ('not_checked', 'Not Checked'),
            ('ok', 'Healthy (Render OK)'),
            ('failed', 'Failed'),
        ],
        string='Render Health Status',
        default='not_checked',
        readonly=True,
        copy=False,
    )
    last_health_at = fields.Datetime(string='Last Health Check At', readonly=True, copy=False)
    last_health_message = fields.Char(string='Health Check Message', readonly=True, copy=False)

    @api.model
    @api.private
    def _validate_safe_html_snippet(self, text, field_label):
        if not text:
            return
        for pattern, reason in _UNSAFE_HTML_PATTERNS:
            if pattern.search(text):
                raise ValidationError(_(
                    'Document layout %(label)s rejected: %(reason)s.'
                ) % {'label': field_label, 'reason': reason})

    @api.constrains('accent_color', 'header_html', 'footer_html')
    def _check_layout_safety_and_format(self):
        for rec in self:
            if rec.accent_color and not _HEX_COLOR_RE.match(rec.accent_color.strip()):
                raise ValidationError(_('Brand Accent Color must be a valid 6-digit hex code such as #166FFF.'))
            self._validate_safe_html_snippet(rec.header_html, 'Header HTML')
            self._validate_safe_html_snippet(rec.footer_html, 'Footer HTML')

    @api.model
    @api.private
    def _assert_layout_editor(self, company):
        if self.env.su:
            return True
        user = self.env.user
        if not user or not user.active:
            raise AccessError(_('Active user required.'))
        if company.id not in user.company_ids.ids or company.id not in self.env.companies.ids:
            raise AccessError(_('Cross-company document layout management is forbidden.'))
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        ):
            raise AccessError(_('Only Operational Owners or Managers may edit or publish document layouts.'))
        return True

    @api.model_create_multi
    def create(self, vals_list):
        is_install = not self.env.registry.ready
        for vals in vals_list:
            if not is_install and not self.env.su:
                if any(f in vals for f in _LAYOUT_GUARDED_FIELDS):
                    raise AccessError(_('RC-2: Direct assignment of layout lifecycle or health fields is forbidden.'))
                cid = vals.get('company_id') or self.env.company.id
                self._assert_layout_editor(self.env['res.company'].browse(cid))
        return super().create(vals_list)

    @api.private
    def _write_layout_guarded(self, vals, _token=None):
        if _token is not _LAYOUT_TOKEN:
            raise AccessError(_('RC-2: Unauthorized document layout state write refused.'))
        return super(Alter3dDocumentLayoutConfig, self.sudo()).write(vals)

    def write(self, vals):
        if _LAYOUT_GUARDED_FIELDS & set(vals):
            raise AccessError(_('RC-2: Direct write to layout state, revision, or health status is forbidden.'))
        if not self.env.su and self.env.registry.ready:
            for rec in self:
                self._assert_layout_editor(rec.company_id)
                if rec.state == 'published' and set(vals.keys()) - {'active', 'is_default'}:
                    raise AccessError(_('Published layout revisions are immutable; reset to Draft to create a new revision.'))
        return super().write(vals)

    @api.model
    @api.private
    def _default_paperformat_for_size(self, paper_size):
        mapping = {
            'a4': 'alter3d_documents.paperformat_alter3d_brand_a4_svg',
            'a6': 'alter3d_sales.paperformat_alter3d_a6',
            'label_60x40': 'alter3d_documents.paperformat_alter3d_label_60x40',
            'label_50x30': 'alter3d_documents.paperformat_alter3d_label_50x30',
        }
        xmlid = mapping.get(paper_size)
        return self.env.ref(xmlid, raise_if_not_found=False) if xmlid else False

    @api.model
    @api.private
    def _default_report_for_doc_type(self, doc_type, paper_size='a4'):
        if doc_type == 'client_piece_receipt':
            return 'alter3d_documents.report_client_piece_reception_a6' if paper_size == 'a6' else 'alter3d_documents.report_client_piece_reception_a4'
        if doc_type == 'client_piece_exit':
            return 'alter3d_documents.report_client_piece_exit_a6' if paper_size == 'a6' else 'alter3d_documents.report_client_piece_exit_a4'
        if doc_type == 'food_grade_qr_label':
            return 'alter3d_documents.report_food_grade_qr_label'
        if doc_type == 'quotation_devis':
            return 'alter3d_sales.report_quote_a6' if paper_size == 'a6' else 'alter3d_sales.report_quote_a4'
        if doc_type == 'invoice_facture':
            return 'alter3d_sales.report_invoice_a6' if paper_size == 'a6' else 'alter3d_sales.report_invoice_a4'
        if doc_type == 'payment_receipt':
            return 'alter3d_sales.report_payment_receipt_a6'
        return False

    @api.private
    def _evaluate_render_health(self):
        self.ensure_one()
        errors = []
        self._validate_safe_html_snippet(self.header_html, 'Header HTML')
        self._validate_safe_html_snippet(self.footer_html, 'Footer HTML')

        pf = self.paperformat_id or self._default_paperformat_for_size(self.paper_size)
        if not pf:
            errors.append('Missing QWeb paperformat for selected size.')

        if self.presentation_mode == 'facture_officielle' and not self.company_id._alter3d_official_ready():
            errors.append('Official presentation selected while company is not official-fiscal ready (FIN-02).')

        target_report = (self.report_name or '').strip() or self._default_report_for_doc_type(self.doc_type, self.paper_size)
        if target_report:
            rep = self.env['ir.actions.report'].sudo().search([('report_name', '=', target_report)], limit=1)
            if not rep:
                errors.append(f'Report "{target_report}" not registered in ir.actions.report.')
            else:
                # Verify QWeb view exists in ir.ui.view
                view_name = target_report.split('.', 1)[-1]
                view = self.env['ir.ui.view'].sudo().search([
                    ('type', '=', 'qweb'),
                    '|', ('key', '=', target_report), ('name', '=', view_name),
                ], limit=1)
                if not view:
                    errors.append(f'QWeb view for "{target_report}" not found.')
                else:
                    try:
                        # Compile QWeb arch syntax cleanly without requiring a DB document
                        self.env['ir.qweb']._compile(view.id)
                    except Exception as exc:
                        errors.append(f'QWeb compile failed: {exc}')

        return errors

    def action_run_render_health_check(self):
        """P14-03: Validate paper format, sanitized FR/AR snippets, fiscal gate, and QWeb template compilation."""
        for rec in self:
            rec._assert_layout_editor(rec.company_id)
            try:
                errors = rec._evaluate_render_health()
            except ValidationError as exc:
                errors = [str(exc)]
            status = 'ok' if not errors else 'failed'
            msg = 'Render check passed (QWeb & HTML safety verified).' if not errors else '; '.join(errors)[:240]
            rec._write_layout_guarded(
                {
                    'last_health_status': status,
                    'last_health_at': fields.Datetime.now(),
                    'last_health_message': msg,
                },
                _token=_LAYOUT_TOKEN,
            )
            if errors:
                raise ValidationError(_('Layout Render Health Check Failed: %s') % msg)
        return True

    def action_publish_layout(self):
        for rec in self:
            rec._assert_layout_editor(rec.company_id)
            rec.action_run_render_health_check()
            if rec.is_default:
                others = self.sudo().search([
                    ('company_id', '=', rec.company_id.id),
                    ('doc_type', '=', rec.doc_type),
                    ('paper_size', '=', rec.paper_size),
                    ('state', '=', 'published'),
                    ('is_default', '=', True),
                    ('id', '!=', rec.id),
                ])
                if others:
                    others._write_layout_guarded({'is_default': False}, _token=_LAYOUT_TOKEN)
            rec._write_layout_guarded(
                {
                    'state': 'published',
                    'revision_no': int(rec.revision_no or 0) + 1,
                    'published_by': self.env.uid,
                    'published_at': fields.Datetime.now(),
                },
                _token=_LAYOUT_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='DOCUMENT_LAYOUT_PUBLISHED',
                summary=f'Published document layout {rec.name} (rev {rec.revision_no})',
                res_model=rec._name,
                res_id=rec.id,
                details={'doc_type': rec.doc_type, 'paper_size': rec.paper_size, 'revision_no': rec.revision_no},
            )
        return True

    def action_reset_draft(self):
        for rec in self:
            rec._assert_layout_editor(rec.company_id)
            rec._write_layout_guarded({'state': 'draft'}, _token=_LAYOUT_TOKEN)
        return True

    def action_archive_layout(self):
        for rec in self:
            rec._assert_layout_editor(rec.company_id)
            rec._write_layout_guarded({'state': 'archived', 'is_default': False}, _token=_LAYOUT_TOKEN)
        return True

    @api.model
    @api.private
    def _get_active_layout(self, company, doc_type, paper_size=None):
        """R-22: Return active published layout config for company/doc_type, or safe in-memory defaults."""
        domain = [
            ('company_id', '=', company.id),
            ('doc_type', '=', doc_type),
            ('state', '=', 'published'),
            ('active', '=', True),
        ]
        if paper_size:
            exact = self.sudo().search(domain + [('paper_size', '=', paper_size)], order='is_default desc, revision_no desc, id desc', limit=1)
            if exact:
                return exact
        fallback = self.sudo().search(domain, order='is_default desc, revision_no desc, id desc', limit=1)
        return fallback

    @api.model
    @api.private
    def _bootstrap_default_layouts(self):
        """Seed Day-1 ready FR/AR A4/A6/Label layouts for synthetic companies if absent (R-22)."""
        specs = [
            ('Client Piece Bon de Réception A4', 'client_piece_receipt', 'a4', 'BON DE RÉCEPTION — PIÈCE CLIENT', 'وصل استلام قطعة العميل', 'alter3d_documents.report_client_piece_reception_a4'),
            ('Client Piece Bon de Réception A6', 'client_piece_receipt', 'a6', 'BON DE RÉCEPTION (A6)', 'وصل استلام (A6)', 'alter3d_documents.report_client_piece_reception_a6'),
            ('Client Piece État de Sortie A4', 'client_piece_exit', 'a4', 'BON / ÉTAT DE SORTIE — PIÈCE CLIENT', 'وصل / محضر إخراج قطعة العميل', 'alter3d_documents.report_client_piece_exit_a4'),
            ('CACQE Food-Grade QR Label (60x40)', 'food_grade_qr_label', 'label_60x40', "CERTIFICAT D'ALIMENTARITÉ / CACQE", 'شهادة المطابقة الغذائية', 'alter3d_documents.report_food_grade_qr_label'),
        ]
        for company in self.env['res.company'].sudo().search([]):
            for name, doc_type, psize, t_fr, t_ar, rname in specs:
                existing = self.sudo().search([
                    ('company_id', '=', company.id),
                    ('doc_type', '=', doc_type),
                    ('paper_size', '=', psize),
                ], limit=1)
                if existing:
                    continue
                pf = self._default_paperformat_for_size(psize)
                rec = self.sudo().create({
                    'name': name,
                    'company_id': company.id,
                    'doc_type': doc_type,
                    'paper_size': psize,
                    'paperformat_id': pf.id if pf else False,
                    'presentation_mode': 'auto',
                    'language_mode': 'fr_ar',
                    'is_default': True,
                    'header_title_fr': t_fr,
                    'header_title_ar': t_ar,
                    'report_name': rname,
                })
                rec._write_layout_guarded(
                    {
                        'state': 'published',
                        'revision_no': 1,
                        'published_at': fields.Datetime.now(),
                        'last_health_status': 'ok',
                        'last_health_at': fields.Datetime.now(),
                        'last_health_message': 'Seeded Day-1 default layout (R-22).',
                    },
                    _token=_LAYOUT_TOKEN,
                )
        return True
