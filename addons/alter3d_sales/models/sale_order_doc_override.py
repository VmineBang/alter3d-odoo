import re

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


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

_TVA_WORD_RE = re.compile(r'(?:\bh?t[.\-/]?v[.\-/]?a(?![a-z])|\bt\s+v\s+a\b)', re.IGNORECASE)
_FACTURE_WORD_RE = re.compile(r'\bfacture\b', re.IGNORECASE)


def _check_doc_override_permissions_and_fiscal(env, company, vals, is_locked_state=False, doc_mode='bon_simplifie'):
    """M1 & FIN-02: Role gate on title/bank line, state lock after sale/posted, and TVA/Facture fiscal guard."""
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
                'PDF text overrides on confirmed sales orders or posted invoices are locked (Operational Owner only).'
            ))
        if (present & _PRIVILEGED_DOC_OVERRIDE_FIELDS) and not (is_owner or is_manager):
            raise AccessError(_(
                'Only Operational Owners or Managers may set or modify custom PDF titles or Bank/CCP payment lines.'
            ))

    if not non_empty:
        return

    fiscal_mode = getattr(company, 'alter3d_fiscal_mode', 'standard_private') if company else 'standard_private'
    official_ready = bool(company and hasattr(company, '_alter3d_official_ready') and company._alter3d_official_ready())

    for fname in non_empty:
        text_val = str(vals[fname] or '').strip()
        if fiscal_mode != 'official_reel' and _TVA_WORD_RE.search(text_val):
            raise ValidationError(_(
                'FIN-02: TVA wording is forbidden in PDF overrides unless the company is in Régime Réel.'
            ))
        if fname == 'doc_custom_title' and _FACTURE_WORD_RE.search(text_val):
            if doc_mode != 'facture_officielle' or fiscal_mode == 'standard_private' or not official_ready:
                raise ValidationError(_(
                    'FIN-02 / R-22: FACTURE title override is forbidden on Bon Simplifié or non-official fiscal documents.'
                ))


class SaleOrderDocOverride(models.Model):
    """Per-quotation / sales order adjustable PDF text overrides (M1 & FIN-02 guarded)."""

    _inherit = 'sale.order'

    doc_custom_title = fields.Char(
        string='Custom PDF Title Override',
        copy=False,
        tracking=True,
        help='Optional per-document banner title override (Owner/Manager only; e.g. DEVIS SPÉCIAL).',
    )
    doc_custom_subtitle = fields.Char(
        string='Custom PDF Category / Subtitle Override',
        copy=False,
        tracking=True,
        help='Optional per-document top-left category override (e.g. DOCUMENT COMMERCIAL).',
    )
    doc_custom_payment_note = fields.Char(
        string='Custom Payment Mode Override',
        copy=False,
        tracking=True,
        help='Optional per-document override for Mode / Conditions de règlement.',
    )
    doc_custom_bank_line = fields.Char(
        string='Custom Bank / CCP Line Override',
        copy=False,
        tracking=True,
        help='Optional per-document override for Banque / CCP / Coordonnées de paiement (Owner/Manager only).',
    )
    doc_custom_obs_1 = fields.Char(
        string='Custom Observation / Note 1 Override',
        copy=False,
        tracking=True,
        help='Optional per-document override for Observation line 1.',
    )
    doc_custom_obs_2 = fields.Char(
        string='Custom Observation / Note 2 Override',
        copy=False,
        tracking=True,
        help='Optional per-document override for Observation line 2.',
    )
    doc_custom_left_sig = fields.Char(
        string='Custom Left Signature Title Override',
        copy=False,
        tracking=True,
        help='Optional per-document override for left signature box header.',
    )
    doc_custom_right_sig = fields.Char(
        string='Custom Right Signature Title Override',
        copy=False,
        tracking=True,
        help='Optional per-document override for right signature box header.',
    )

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.registry.ready:
            for vals in vals_list:
                if _DOC_OVERRIDE_FIELDS & set(vals):
                    cid = vals.get('company_id') or self.env.company.id
                    co = self.env['res.company'].sudo().browse(cid)
                    mode = vals.get('alter3d_doc_mode') or 'bon_simplifie'
                    _check_doc_override_permissions_and_fiscal(
                        self.env, co, vals, is_locked_state=False, doc_mode=mode
                    )
        return super().create(vals_list)

    def write(self, vals):
        if self.env.registry.ready and (_DOC_OVERRIDE_FIELDS & set(vals)):
            for rec in self:
                locked = rec.state in ('sale', 'done')
                mode = vals.get('alter3d_doc_mode', rec.alter3d_doc_mode)
                _check_doc_override_permissions_and_fiscal(
                    self.env, rec.company_id, vals, is_locked_state=locked, doc_mode=mode
                )
        return super().write(vals)


class AccountMoveDocOverride(models.Model):
    """Per-invoice / Bon Simplifié adjustable PDF text overrides (M1 & FIN-02 guarded)."""

    _inherit = 'account.move'

    doc_custom_title = fields.Char(
        string='Custom PDF Title Override',
        copy=False,
        tracking=True,
        help='Optional per-invoice banner title override (Owner/Manager only; e.g. FACTURE, BON SIMPLIFIÉ).',
    )
    doc_custom_subtitle = fields.Char(
        string='Custom PDF Category / Subtitle Override',
        copy=False,
        tracking=True,
        help='Optional per-invoice top-left category override.',
    )
    doc_custom_payment_note = fields.Char(
        string='Custom Payment Mode Override',
        copy=False,
        tracking=True,
        help='Optional per-invoice override for Mode de règlement.',
    )
    doc_custom_bank_line = fields.Char(
        string='Custom Bank / CCP Line Override',
        copy=False,
        tracking=True,
        help='Optional per-invoice override for Banque / CCP / Coordonnées de paiement (Owner/Manager only).',
    )
    doc_custom_obs_1 = fields.Char(
        string='Custom Observation / Note 1 Override',
        copy=False,
        tracking=True,
        help='Optional per-invoice override for Observation line 1.',
    )
    doc_custom_obs_2 = fields.Char(
        string='Custom Observation / Note 2 Override',
        copy=False,
        tracking=True,
        help='Optional per-invoice override for Observation line 2.',
    )
    doc_custom_left_sig = fields.Char(
        string='Custom Left Signature Title Override',
        copy=False,
        tracking=True,
        help='Optional per-invoice override for left signature / note header.',
    )
    doc_custom_right_sig = fields.Char(
        string='Custom Right Signature Title Override',
        copy=False,
        tracking=True,
        help='Optional per-invoice override for right signature box header.',
    )

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.registry.ready:
            for vals in vals_list:
                if _DOC_OVERRIDE_FIELDS & set(vals):
                    cid = vals.get('company_id') or self.env.company.id
                    co = self.env['res.company'].sudo().browse(cid)
                    mode = vals.get('alter3d_doc_mode') or 'bon_simplifie'
                    _check_doc_override_permissions_and_fiscal(
                        self.env, co, vals, is_locked_state=(vals.get('state') == 'posted'), doc_mode=mode
                    )
        return super().create(vals_list)

    def write(self, vals):
        if self.env.registry.ready and (_DOC_OVERRIDE_FIELDS & set(vals)):
            for rec in self:
                locked = (rec.state == 'posted')
                mode = vals.get('alter3d_doc_mode', rec.alter3d_doc_mode)
                _check_doc_override_permissions_and_fiscal(
                    self.env, rec.company_id, vals, is_locked_state=locked, doc_mode=mode
                )
        return super().write(vals)
