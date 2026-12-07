import re

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


_HEX_COLOR_RE = re.compile(r'^#[0-9A-Fa-f]{6}$')
_TVA_WORD_RE = re.compile(r'(?:\bh?t[.\-/]?v[.\-/]?a(?![a-z])|\bt\s+v\s+a\b)', re.IGNORECASE)
_FACTURE_WORD_RE = re.compile(r'\bfacture\b', re.IGNORECASE)

_DOC_OVERRIDE_FIELDS = frozenset({
    'doc_custom_title',
    'doc_custom_subtitle',
    'doc_custom_payment_note',
    'doc_custom_bank_line',
    'doc_custom_obs_1',
    'doc_custom_obs_2',
    'doc_custom_left_sig',
    'doc_custom_right_sig',
})

_PRIVILEGED_DOC_OVERRIDE_FIELDS = frozenset({
    'doc_custom_title',
    'doc_custom_bank_line',
})

_CUSTOMIZER_TEXT_FIELDS = (
    'custom_doc_title',
    'custom_doc_category',
    'header_tagline_override',
    'header_phone_1_override',
    'header_email_1_override',
    'header_phone_2_override',
    'header_email_2_override',
    'header_website_override',
    'header_country_override',
    'seller_box_title',
    'buyer_box_title',
    'col_1_label',
    'col_2_label',
    'col_3_label',
    'col_4_label',
    'col_5_label',
    'col_6_label',
    'col_7_label',
    'default_payment_mode',
    'default_delivery_delay',
    'default_bank_ccp_info',
    'default_tax_exemption_note',
    'default_observation_1',
    'default_observation_2',
    'default_observation_3',
    'left_signature_title',
    'left_signature_hint',
    'right_signature_title',
    'right_signature_hint',
    'bottom_left_footer',
    'bottom_right_footer',
)

DOC_FAMILY_SELECTION = [
    ('devis', 'Devis / Quotation (A4 & A6)'),
    ('proforma', 'Facture Proforma (A4 & A6)'),
    ('facture', 'Facture Officielle (A4 & A6)'),
    ('bon_simplifie', 'Bon Simplifié — Non Fiscal (A4 & A6)'),
    ('payment_receipt', 'Reçu de Paiement / Acompte (A4 & A6)'),
    ('etat_sortie', 'État / Bon de Sortie (Stock & Pièce Client)'),
    ('bon_reception', 'Bon de Réception (Stock & Pièce Client)'),
    ('purchase_order', 'Bon de Commande Fournisseur (A4)'),
    ('rfq', 'Demande de Prix Fournisseur — RFQ (A4)'),
    ('fabrication_sheet', 'Fiche de Fabrication Atelier (A4)'),
    ('part_label', 'Étiquette Pièce Calibrée Xprinter (90 × 50 mm)'),
]

_BRAND_COBALT_DEFAULTS = {
    'devis': {
        'name': 'Devis / Quotation — Cobalt Standard',
        'custom_doc_title': 'DEVIS',
        'custom_doc_category': 'DOCUMENT COMMERCIAL',
        'seller_box_title': 'VENDEUR',
        'buyer_box_title': 'CLIENT',
        'col_1_label': 'RÉF.',
        'col_2_label': 'DÉSIGNATION',
        'col_3_label': 'UNITÉ',
        'col_4_label': 'QTÉ',
        'col_5_label': 'P.U. HT',
        'col_6_label': 'TAXE',
        'col_7_label': 'MONTANT HT',
        'left_signature_title': 'BON POUR ACCORD · CLIENT',
        'left_signature_hint': 'Nom · Date · Signature / cachet',
        'right_signature_title': 'VALIDATION · ALTER 3D PRINT',
        'right_signature_hint': 'Nom · Date · Signature / cachet',
        'accent_hex_override': '#166FFF',
    },
    'proforma': {
        'name': 'Facture Proforma — Cobalt Standard',
        'custom_doc_title': 'FACTURE PROFORMA',
        'custom_doc_category': 'DOCUMENT COMMERCIAL',
        'seller_box_title': 'VENDEUR',
        'buyer_box_title': 'CLIENT',
        'col_1_label': 'RÉF.',
        'col_2_label': 'DÉSIGNATION',
        'col_3_label': 'UNITÉ',
        'col_4_label': 'QTÉ',
        'col_5_label': 'P.U. HT',
        'col_6_label': 'TAXE',
        'col_7_label': 'MONTANT HT',
        'left_signature_title': 'BON POUR ACCORD · CLIENT',
        'left_signature_hint': 'Nom · Date · Signature / cachet',
        'right_signature_title': 'VALIDATION · ALTER 3D PRINT',
        'right_signature_hint': 'Nom · Date · Signature / cachet',
        'accent_hex_override': '#166FFF',
    },
    'facture': {
        'name': 'Facture Officielle — Cobalt Standard',
        'custom_doc_title': 'FACTURE',
        'custom_doc_category': 'DOCUMENT COMMERCIAL',
        'seller_box_title': 'VENDEUR',
        'buyer_box_title': 'CLIENT',
        'col_1_label': 'RÉF.',
        'col_2_label': 'DÉSIGNATION',
        'col_3_label': 'UNITÉ',
        'col_4_label': 'QTÉ',
        'col_5_label': 'P.U. HT',
        'col_6_label': 'TAXE',
        'col_7_label': 'MONTANT HT',
        'left_signature_title': 'NOTE',
        'left_signature_hint': '',
        'right_signature_title': 'SIGNATURE ET CACHET · VENDEUR',
        'right_signature_hint': 'Nom · Date · Signature / cachet',
        'accent_hex_override': '#166FFF',
    },
    'bon_simplifie': {
        'name': 'Bon Simplifié (Non Fiscal) — Cobalt Standard',
        'custom_doc_title': 'BON SIMPLIFIÉ',
        'custom_doc_category': 'DOCUMENT NON FISCAL',
        'seller_box_title': 'VENDEUR',
        'buyer_box_title': 'CLIENT',
        'col_1_label': 'RÉF.',
        'col_2_label': 'DÉSIGNATION',
        'col_3_label': 'UNITÉ',
        'col_4_label': 'QTÉ',
        'col_5_label': 'P.U. HT',
        'col_6_label': 'TAXE',
        'col_7_label': 'MONTANT HT',
        'left_signature_title': 'NOTE',
        'left_signature_hint': '',
        'right_signature_title': 'SIGNATURE ET CACHET · VENDEUR',
        'right_signature_hint': 'Nom · Date · Signature / cachet',
        'accent_hex_override': '#166FFF',
    },
    'payment_receipt': {
        'name': 'Reçu de Paiement / Acompte — Cobalt Standard',
        'custom_doc_title': 'REÇU DE PAIEMENT',
        'custom_doc_category': 'QUITTANCE RÈGLEMENT CLIENT',
        'seller_box_title': 'VENDEUR',
        'buyer_box_title': 'CLIENT',
        'col_1_label': 'RÉF.',
        'col_2_label': 'DÉSIGNATION',
        'col_3_label': 'UNITÉ',
        'col_4_label': 'QTÉ',
        'col_5_label': 'P.U. HT',
        'col_6_label': 'TAXE',
        'col_7_label': 'MONTANT HT',
        'left_signature_title': 'NOTE',
        'left_signature_hint': '',
        'right_signature_title': 'SIGNATURE ET CACHET · VENDEUR',
        'right_signature_hint': 'Nom · Date · Signature / cachet',
        'accent_hex_override': '#166FFF',
    },
    'etat_sortie': {
        'name': 'État / Bon de Sortie — Cobalt Standard',
        'custom_doc_title': 'ÉTAT DE SORTIE',
        'custom_doc_category': 'MOUVEMENT DE STOCK',
        'seller_box_title': 'ORIGINE / EXPÉDITEUR',
        'buyer_box_title': 'DESTINATION / BÉNÉFICIAIRE',
        'col_1_label': 'RÉF.',
        'col_2_label': 'DÉSIGNATION',
        'col_3_label': 'LOT / SÉRIE',
        'col_4_label': 'UNITÉ',
        'col_5_label': 'QTÉ SORTIE',
        'col_6_label': 'ÉTAT / USAGE',
        'col_7_label': '',
        'left_signature_title': 'PRÉPARÉ ET VALIDÉ PAR',
        'left_signature_hint': 'Nom · Date · Signature / cachet',
        'right_signature_title': 'REMIS À / RÉCEPTIONNAIRE',
        'right_signature_hint': 'Nom · Date · Signature / cachet',
        'accent_hex_override': '#166FFF',
    },
    'bon_reception': {
        'name': 'Bon de Réception — Cobalt Standard',
        'custom_doc_title': 'BON DE RÉCEPTION',
        'custom_doc_category': 'MOUVEMENT DE STOCK',
        'seller_box_title': 'FOURNISSEUR / EXPÉDITEUR',
        'buyer_box_title': 'LIEU DE RÉCEPTION',
        'col_1_label': 'RÉF.',
        'col_2_label': 'DÉSIGNATION',
        'col_3_label': 'LOT / SÉRIE',
        'col_4_label': 'UNITÉ',
        'col_5_label': 'ATTENDUE',
        'col_6_label': 'REÇUE',
        'col_7_label': 'ÉTAT / ÉCART',
        'left_signature_title': 'RÉCEPTIONNAIRE',
        'left_signature_hint': 'Nom · Date · Signature / cachet',
        'right_signature_title': 'FOURNISSEUR / LIVREUR',
        'right_signature_hint': 'Nom · Date · Signature / cachet',
        'accent_hex_override': '#166FFF',
    },
    'purchase_order': {
        'name': 'Bon de Commande Fournisseur — Cobalt Standard',
        'custom_doc_title': 'BON DE COMMANDE',
        'custom_doc_category': 'APPROVISIONNEMENT FOURNISSEUR',
        'seller_box_title': 'VENDEUR',
        'buyer_box_title': 'CLIENT',
        'col_1_label': 'RÉF.',
        'col_2_label': 'DÉSIGNATION',
        'col_3_label': 'UNITÉ',
        'col_4_label': 'QTÉ',
        'col_5_label': 'P.U. HT',
        'col_6_label': 'TAXE',
        'col_7_label': 'MONTANT HT',
        'left_signature_title': 'BON POUR ACCORD · CLIENT',
        'left_signature_hint': 'Nom · Date · Signature / cachet',
        'right_signature_title': 'VALIDATION · ALTER 3D PRINT',
        'right_signature_hint': 'Nom · Date · Signature / cachet',
        'accent_hex_override': '#166FFF',
    },
    'rfq': {
        'name': 'Demande de Prix Fournisseur (RFQ) — Cobalt Standard',
        'custom_doc_title': 'DEMANDE DE PRIX',
        'custom_doc_category': 'APPROVISIONNEMENT FOURNISSEUR',
        'seller_box_title': 'VENDEUR',
        'buyer_box_title': 'CLIENT',
        'col_1_label': 'RÉF.',
        'col_2_label': 'DÉSIGNATION',
        'col_3_label': 'UNITÉ',
        'col_4_label': 'QTÉ',
        'col_5_label': 'P.U. HT',
        'col_6_label': 'TAXE',
        'col_7_label': 'MONTANT HT',
        'left_signature_title': 'BON POUR ACCORD · CLIENT',
        'left_signature_hint': 'Nom · Date · Signature / cachet',
        'right_signature_title': 'VALIDATION · ALTER 3D PRINT',
        'right_signature_hint': 'Nom · Date · Signature / cachet',
        'accent_hex_override': '#166FFF',
    },
    'fabrication_sheet': {
        'name': 'Fiche de Fabrication Atelier — Cobalt Standard',
        'custom_doc_title': 'Fabrication sheet',
        'custom_doc_category': '',
        'seller_box_title': '',
        'buyer_box_title': '',
        'col_1_label': 'PART',
        'col_2_label': 'REFERENCE',
        'col_3_label': 'MATERIAL',
        'col_4_label': 'REVISION',
        'col_5_label': 'NOTES',
        'col_6_label': '',
        'col_7_label': '',
        'left_signature_title': '',
        'left_signature_hint': '',
        'right_signature_title': '',
        'right_signature_hint': '',
        'bottom_left_footer': 'ALTER 3D PRINT',
        'accent_hex_override': '#166FFF',
    },
    'part_label': {
        'name': 'Étiquette Pièce 90×50 mm — Cobalt Standard',
        'custom_doc_title': 'PART LABEL',
        'custom_doc_category': '',
        'seller_box_title': '',
        'buyer_box_title': '',
        'col_1_label': 'PART REF.',
        'col_2_label': 'MATERIAL',
        'col_3_label': 'REV.',
        'col_4_label': '',
        'col_5_label': '',
        'col_6_label': '',
        'col_7_label': '',
        'left_signature_title': '',
        'left_signature_hint': '',
        'right_signature_title': '',
        'right_signature_hint': '',
        'accent_hex_override': '#166FFF',
    },
}

_CLEARABLE_OVERRIDE_FIELDS = (
    'header_tagline_override',
    'header_phone_1_override',
    'header_email_1_override',
    'header_phone_2_override',
    'header_email_2_override',
    'header_website_override',
    'header_country_override',
    'default_payment_mode',
    'default_delivery_delay',
    'default_bank_ccp_info',
    'default_tax_exemption_note',
    'default_observation_1',
    'default_observation_2',
    'default_observation_3',
    'bottom_left_footer',
    'bottom_right_footer',
)


def _check_workshop_doc_override_permissions_and_fiscal(env, company, vals, is_locked_state=False):
    """M1 & FIN-02 guard for alter3d.client.piece and alter3d.print.job PDF overrides."""
    present = _DOC_OVERRIDE_FIELDS & set(vals)
    if not present:
        return
    non_empty = {k for k in present if vals.get(k) and str(vals[k]).strip()}

    if not env.su and not env.is_superuser():
        user = env.user
        is_owner = bool(user and user.has_group('alter3d_security.group_alter3d_owner'))
        is_manager = bool(user and user.has_group('alter3d_security.group_alter3d_manager'))
        if is_locked_state and not is_owner:
            raise AccessError(_(
                'PDF text overrides on finalized records are locked (Operational Owner only).'
            ))
        if (present & _PRIVILEGED_DOC_OVERRIDE_FIELDS) and not (is_owner or is_manager):
            raise AccessError(_(
                'Only Operational Owners or Managers may set or modify custom PDF titles or Bank/CCP lines.'
            ))

    if not non_empty:
        return

    fiscal_mode = getattr(company, 'alter3d_fiscal_mode', 'standard_private') if company else 'standard_private'
    for fname in non_empty:
        text_val = str(vals[fname] or '').strip()
        if fiscal_mode != 'official_reel' and _TVA_WORD_RE.search(text_val):
            raise ValidationError(_(
                'FIN-02: TVA wording is forbidden in PDF overrides unless the company is in Régime Réel.'
            ))
        if fname == 'doc_custom_title' and _FACTURE_WORD_RE.search(text_val):
            raise ValidationError(_(
                'FIN-02 / R-22: FACTURE title override is forbidden on custody or workshop slips.'
            ))


class Alter3dDocumentCustomizer(models.Model):
    """100% Adjustable / Editable Documents Studio per (company_id, doc_family)."""

    _name = 'alter3d.document.customizer'
    _description = 'ALTER3D Editable Document Customizer (All PDFs & Labels)'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'company_id asc, doc_family asc, id asc'

    name = fields.Char(string='Template Profile Name', required=True, tracking=True)
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    active = fields.Boolean(default=True, tracking=True)
    doc_family = fields.Selection(
        selection=DOC_FAMILY_SELECTION,
        string='Document Family',
        required=True,
        default='devis',
        index=True,
        tracking=True,
    )

    # Banner Title & Category
    custom_doc_title = fields.Char(string='Document Banner Title', tracking=True)
    custom_doc_category = fields.Char(string='Document Category / Subtitle', tracking=True)

    # Header Contact & Brand Overrides
    header_tagline_override = fields.Char(string='Header Tagline / Slogan Override', tracking=True)
    header_phone_1_override = fields.Char(string='Header Phone 1 Override', tracking=True)
    header_email_1_override = fields.Char(string='Header Email 1 Override', tracking=True)
    header_phone_2_override = fields.Char(string='Header Phone 2 Override', tracking=True)
    header_email_2_override = fields.Char(string='Header Email 2 Override', tracking=True)
    header_website_override = fields.Char(string='Header Website Override', tracking=True)
    header_country_override = fields.Char(string='Header Country Override', tracking=True)

    # Party Section & Table Column Label Overrides
    seller_box_title = fields.Char(string='Left Party Box Title (Vendeur / Origine)', tracking=True)
    buyer_box_title = fields.Char(string='Right Party Box Title (Client / Destination)', tracking=True)
    col_1_label = fields.Char(string='Column 1 Label', tracking=True)
    col_2_label = fields.Char(string='Column 2 Label', tracking=True)
    col_3_label = fields.Char(string='Column 3 Label', tracking=True)
    col_4_label = fields.Char(string='Column 4 Label', tracking=True)
    col_5_label = fields.Char(string='Column 5 Label', tracking=True)
    col_6_label = fields.Char(string='Column 6 Label', tracking=True)
    col_7_label = fields.Char(string='Column 7 Label', tracking=True)

    # Footer, Terms & Observations Overrides
    default_payment_mode = fields.Char(string='Default Payment Mode Override', tracking=True)
    default_delivery_delay = fields.Char(string='Default Delivery / Due Delay Override', tracking=True)
    default_bank_ccp_info = fields.Char(string='Default Bank / CCP / Payment Details Override', tracking=True)
    default_tax_exemption_note = fields.Char(string='Default Taxes / Fiscal Exemption Note Override', tracking=True)
    default_observation_1 = fields.Char(string='Default Observation / Note 1 Override', tracking=True)
    default_observation_2 = fields.Char(string='Default Observation / Note 2 Override', tracking=True)
    default_observation_3 = fields.Char(string='Default Observation / Note 3 Override', tracking=True)

    # Signature & Bottom Footer Overrides
    left_signature_title = fields.Char(string='Left Signature Box Title', tracking=True)
    left_signature_hint = fields.Char(string='Left Signature Sub-Hint', tracking=True)
    right_signature_title = fields.Char(string='Right Signature Box Title', tracking=True)
    right_signature_hint = fields.Char(string='Right Signature Sub-Hint', tracking=True)
    bottom_left_footer = fields.Char(string='Bottom Left Brand Footer Override', tracking=True)
    bottom_right_footer = fields.Char(string='Bottom Right Website Footer Override', tracking=True)

    # Visual Accent Override
    accent_hex_override = fields.Char(
        string='Accent Color Hex Override (#RRGGBB)',
        default='#166FFF',
        tracking=True,
        help='Optional 6-digit hex color (default #166FFF Cobalt).',
    )

    _company_doc_family_uniq = models.Constraint(
        'UNIQUE (company_id, doc_family)',
        'Only one document customizer profile may exist per company and document family.',
    )

    @api.constrains('accent_hex_override')
    def _check_accent_hex_override(self):
        for rec in self:
            if rec.accent_hex_override:
                val = rec.accent_hex_override.strip()
                if not _HEX_COLOR_RE.match(val):
                    raise ValidationError(_(
                        'Accent Color Hex Override must be a valid 6-digit hex code such as #166FFF.'
                    ))

    @api.constrains(*_CUSTOMIZER_TEXT_FIELDS, 'doc_family', 'company_id')
    def _check_fin02_fiscal_text_guards(self):
        for rec in self:
            co = rec.company_id
            fiscal_mode = getattr(co, 'alter3d_fiscal_mode', 'standard_private') if co else 'standard_private'
            for fname in _CUSTOMIZER_TEXT_FIELDS:
                val = (getattr(rec, fname, None) or '').strip()
                if not val:
                    continue
                if fiscal_mode != 'official_reel' and _TVA_WORD_RE.search(val):
                    raise ValidationError(_(
                        'FIN-02: TVA wording is forbidden in document templates unless the company is in Régime Réel.'
                    ))
                if fname == 'custom_doc_title' and rec.doc_family not in ('facture', 'proforma') and _FACTURE_WORD_RE.search(val):
                    raise ValidationError(_(
                        'FIN-02 / R-22: Non-invoice document family "%s" cannot use FACTURE as its banner title.'
                    ) % rec.doc_family)

    @api.model
    @api.private
    def _assert_customizer_editor(self, company):
        if self.env.su:
            return True
        user = self.env.user
        if not user or not user.active:
            raise AccessError(_('Active user session required.'))
        if company.id not in user.company_ids.ids or company.id not in self.env.companies.ids:
            raise AccessError(_('Cross-company document customizer modification is forbidden.'))
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        ):
            raise AccessError(_('Only Operational Owners or Managers may edit document customizer templates.'))
        return True

    @api.model
    @api.private
    def _default_values_for_family(self, doc_family, company=None):
        spec = dict(_BRAND_COBALT_DEFAULTS.get(doc_family, _BRAND_COBALT_DEFAULTS['devis']))
        for k in _CLEARABLE_OVERRIDE_FIELDS:
            spec.setdefault(k, False)
        if company and getattr(company, 'name', None):
            base_name = spec.get('name') or doc_family
            spec['name'] = f'{company.name} — {base_name}'
        return spec

    @api.model_create_multi
    def create(self, vals_list):
        is_install = not self.env.registry.ready
        prepared = []
        for vals in vals_list:
            v = dict(vals)
            cid = v.get('company_id') or self.env.company.id
            co = self.env['res.company'].browse(cid)
            if not is_install and not self.env.su:
                self._assert_customizer_editor(co)
            fam = v.get('doc_family') or 'devis'
            defaults = self._default_values_for_family(fam, company=co)
            for dk, dv in defaults.items():
                if dk not in v:
                    v[dk] = dv
            prepared.append(v)
        return super().create(prepared)

    def write(self, vals):
        if not self.env.su and self.env.registry.ready:
            for rec in self:
                self._assert_customizer_editor(rec.company_id)
        return super().write(vals)

    def unlink(self):
        if not self.env.su and self.env.registry.ready:
            for rec in self:
                self._assert_customizer_editor(rec.company_id)
        return super().unlink()

    def action_reset_to_brand_defaults(self):
        """Restore clean 01-cobalt brand defaults on this customizer profile."""
        for rec in self:
            self._assert_customizer_editor(rec.company_id)
            reset_vals = self._default_values_for_family(rec.doc_family, company=rec.company_id)
            super(Alter3dDocumentCustomizer, rec.sudo()).write(reset_vals)
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='DOCUMENT_CUSTOMIZER_RESET',
                summary=f'Reset document customizer {rec.doc_family} to 01-cobalt defaults',
                res_model=rec._name,
                res_id=rec.id,
                details={'doc_family': rec.doc_family},
            )
        return True

    @api.model
    @api.private
    def _get_company_customizer(self, company, doc_family):
        if not company or not doc_family:
            return self.browse()
        return self.sudo().search([
            ('company_id', '=', company.id),
            ('doc_family', '=', doc_family),
            ('active', '=', True),
        ], order='id desc', limit=1)

    @api.model
    @api.private
    def _get_customizer_dict(self, company, doc_family):
        rec = self._get_company_customizer(company, doc_family)
        if not rec:
            return {}
        return {
            'doc_family': rec.doc_family,
            'custom_doc_title': (rec.custom_doc_title or '').strip(),
            'custom_doc_category': (rec.custom_doc_category or '').strip(),
            'header_tagline_override': (rec.header_tagline_override or '').strip(),
            'header_phone_1_override': (rec.header_phone_1_override or '').strip(),
            'header_email_1_override': (rec.header_email_1_override or '').strip(),
            'header_phone_2_override': (rec.header_phone_2_override or '').strip(),
            'header_email_2_override': (rec.header_email_2_override or '').strip(),
            'header_website_override': (rec.header_website_override or '').strip(),
            'header_country_override': (rec.header_country_override or '').strip(),
            'seller_box_title': (rec.seller_box_title or '').strip(),
            'buyer_box_title': (rec.buyer_box_title or '').strip(),
            'col_1_label': (rec.col_1_label or '').strip(),
            'col_2_label': (rec.col_2_label or '').strip(),
            'col_3_label': (rec.col_3_label or '').strip(),
            'col_4_label': (rec.col_4_label or '').strip(),
            'col_5_label': (rec.col_5_label or '').strip(),
            'col_6_label': (rec.col_6_label or '').strip(),
            'col_7_label': (rec.col_7_label or '').strip(),
            'default_payment_mode': (rec.default_payment_mode or '').strip(),
            'default_delivery_delay': (rec.default_delivery_delay or '').strip(),
            'default_bank_ccp_info': (rec.default_bank_ccp_info or '').strip(),
            'default_tax_exemption_note': (rec.default_tax_exemption_note or '').strip(),
            'default_observation_1': (rec.default_observation_1 or '').strip(),
            'default_observation_2': (rec.default_observation_2 or '').strip(),
            'default_observation_3': (rec.default_observation_3 or '').strip(),
            'left_signature_title': (rec.left_signature_title or '').strip(),
            'left_signature_hint': (rec.left_signature_hint or '').strip(),
            'right_signature_title': (rec.right_signature_title or '').strip(),
            'right_signature_hint': (rec.right_signature_hint or '').strip(),
            'bottom_left_footer': (rec.bottom_left_footer or '').strip(),
            'bottom_right_footer': (rec.bottom_right_footer or '').strip(),
            'accent_hex_override': (rec.accent_hex_override or '').strip(),
        }

    @api.model
    def _bootstrap_default_customizers(self):
        companies = self.env['res.company'].sudo().with_context(active_test=False).search([])
        for co in companies:
            for fam, _label in DOC_FAMILY_SELECTION:
                exists = self.sudo().with_context(active_test=False).search([
                    ('company_id', '=', co.id),
                    ('doc_family', '=', fam),
                ], limit=1)
                if not exists:
                    vals = self._default_values_for_family(fam, company=co)
                    vals['company_id'] = co.id
                    vals['doc_family'] = fam
                    self.sudo().create(vals)
        return True


class Alter3dClientPieceDocOverride(models.Model):
    """Optional per-record document text overrides on Client Physical Piece Custody (M1 & FIN-02 guarded)."""

    _inherit = 'alter3d.client.piece'

    doc_custom_title = fields.Char(string='Custom PDF Title Override', copy=False, tracking=True)
    doc_custom_subtitle = fields.Char(string='Custom PDF Category / Subtitle Override', copy=False, tracking=True)
    doc_custom_payment_note = fields.Char(string='Custom Transport / Delivery Mode Override', copy=False, tracking=True)
    doc_custom_bank_line = fields.Char(string='Custom Reference / Project Line Override', copy=False, tracking=True)
    doc_custom_obs_1 = fields.Char(string='Custom Observation 1 Override', copy=False, tracking=True)
    doc_custom_obs_2 = fields.Char(string='Custom Observation 2 Override', copy=False, tracking=True)
    doc_custom_left_sig = fields.Char(string='Custom Left Signature Title Override', copy=False, tracking=True)
    doc_custom_right_sig = fields.Char(string='Custom Right Signature Title Override', copy=False, tracking=True)

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.registry.ready:
            for vals in vals_list:
                if _DOC_OVERRIDE_FIELDS & set(vals):
                    cid = vals.get('company_id') or self.env.company.id
                    co = self.env['res.company'].sudo().browse(cid)
                    _check_workshop_doc_override_permissions_and_fiscal(self.env, co, vals, is_locked_state=False)
        return super().create(vals_list)

    def write(self, vals):
        if self.env.registry.ready and (_DOC_OVERRIDE_FIELDS & set(vals)):
            for rec in self:
                locked = rec.state in ('returned', 'cancelled')
                _check_workshop_doc_override_permissions_and_fiscal(
                    self.env, rec.company_id, vals, is_locked_state=locked
                )
        return super().write(vals)


class Alter3dPrintJobDocOverride(models.Model):
    """Optional per-record document text overrides on 3D Print Jobs (M1 & FIN-02 guarded)."""

    _inherit = 'alter3d.print.job'

    doc_custom_title = fields.Char(string='Custom Sheet / Label Title Override', copy=False, tracking=True)
    doc_custom_subtitle = fields.Char(string='Custom Sheet Subtitle / Spec Override', copy=False, tracking=True)
    doc_custom_payment_note = fields.Char(string='Custom Workshop Note Override', copy=False, tracking=True)
    doc_custom_bank_line = fields.Char(string='Custom Reference Line Override', copy=False, tracking=True)
    doc_custom_obs_1 = fields.Char(string='Custom Note Line 1 Override', copy=False, tracking=True)
    doc_custom_obs_2 = fields.Char(string='Custom Note Line 2 Override', copy=False, tracking=True)
    doc_custom_left_sig = fields.Char(string='Custom Left Signature Override', copy=False, tracking=True)
    doc_custom_right_sig = fields.Char(string='Custom Right Signature Override', copy=False, tracking=True)

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.registry.ready:
            for vals in vals_list:
                if _DOC_OVERRIDE_FIELDS & set(vals):
                    cid = vals.get('company_id') or self.env.company.id
                    co = self.env['res.company'].sudo().browse(cid)
                    _check_workshop_doc_override_permissions_and_fiscal(self.env, co, vals, is_locked_state=False)
        return super().create(vals_list)

    def write(self, vals):
        if self.env.registry.ready and (_DOC_OVERRIDE_FIELDS & set(vals)):
            for rec in self:
                locked = rec.state in ('delivered', 'failed', 'cancelled')
                _check_workshop_doc_override_permissions_and_fiscal(
                    self.env, rec.company_id, vals, is_locked_state=locked
                )
        return super().write(vals)
