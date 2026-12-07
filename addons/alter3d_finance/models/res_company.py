from odoo import Command, SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from .timbre import compute_timbre

_POLICY_FIELDS = frozenset({
    'alter3d_petty_cash_limit',
    'alter3d_po_owner_threshold',
    'alter3d_tap_enabled',
    'alter3d_tap_rate',
    'alter3d_timbre_enabled',
    'alter3d_fiscal_mode',
    'alter3d_bambu_avg_kw',
    'alter3d_sonelgaz_kwh_ttc_dzd',
    'alter3d_wear_reserve_per_hr_dzd',
    'alter3d_scrap_reserve_pct',
    'alter3d_caisse2_reinvest_pct',
})

_VALID_FISCAL_MODES = ('standard_private', 'official_ifu', 'official_reel')

# (custody_type, journal name, journal type, journal code)
CUSTODY_SPECS = (
    ('cash_main', 'Caisse principale (Cash)', 'cash', 'CAIS'),
    ('petty_cash', 'Petite caisse (Petty Cash)', 'cash', 'PETT'),
    ('ccp', 'CCP Algérie Poste', 'bank', 'CCP'),
    ('baridimob', 'BaridiMob', 'bank', 'BARM'),
    ('bank', 'Banque (Bank)', 'bank', 'BANQ'),
)

SCF_ADVANCE_CODE = '419100'


class ResCompany(models.Model):
    """PA-04 / FIN-02 / R-11: fiscal identity, thresholds, SCF fix-ups and custody journals."""

    _inherit = 'res.company'

    alter3d_company_rc = fields.Char(string='RC (Registre du Commerce)', copy=False)
    alter3d_company_nif = fields.Char(string='NIF', copy=False)
    alter3d_company_nis = fields.Char(string='NIS', copy=False)
    alter3d_company_ai = fields.Char(string="Article d'Imposition (AI)", copy=False)
    alter3d_petty_cash_limit = fields.Monetary(
        string='Petty Cash Limit',
        currency_field='currency_id',
        default=20000.0,
        help='R-11: expenses strictly below this amount post in one step from Petty Cash.',
    )
    alter3d_po_owner_threshold = fields.Monetary(
        string='Owner Approval Threshold (TTC)',
        currency_field='currency_id',
        default=100000.0,
        help='R-11 / D-5: purchase orders and supplier payouts at or above this amount need an Operational Owner.',
    )
    alter3d_tap_enabled = fields.Boolean(string='Apply TAP', default=False)
    alter3d_tap_rate = fields.Float(
        string='TAP Rate (%)',
        default=0.0,
        help='Taxe sur l\'Activité Professionnelle. No statutory rate is assumed; the accountant sets it.',
    )
    alter3d_timbre_enabled = fields.Boolean(
        string='Compute Droit de Timbre on Cash Invoices',
        default=False,
        help='Informational only, official fiscal modes, pending accountant sign-off (FIN-01).',
    )
    alter3d_scf_fixups_applied = fields.Boolean(string='SCF Fix-ups Applied', readonly=True, copy=False)

    # La Règle des 3 Caisses (Fayda Safya) — configurable Caisse 1/2/3 parameters
    alter3d_bambu_avg_kw = fields.Float(
        string='Puissance moy. imprimante Bambu (kW)',
        default=0.11,
        digits=(6, 3),
    )
    alter3d_sonelgaz_kwh_ttc_dzd = fields.Float(
        string='Tarif Sonelgaz kWh TTC (DA)',
        default=6.52,
        digits=(8, 4),
    )
    alter3d_wear_reserve_per_hr_dzd = fields.Float(
        string='Provision usure & buses / heure (DA/h)',
        default=35.0,
        digits=(10, 2),
    )
    alter3d_scrap_reserve_pct = fields.Float(
        string='Provision chutes & échecs (%)',
        default=8.0,
        digits=(6, 2),
    )
    alter3d_caisse2_reinvest_pct = fields.Float(
        string='Caisse 2 — Réinvestissement (%)',
        default=35.0,
        digits=(6, 2),
    )
    alter3d_caisse3_dividends_pct = fields.Float(
        string='Caisse 3 — Dividendes Associés (%)',
        compute='_compute_alter3d_caisse3_dividends_pct',
        digits=(6, 2),
    )

    @api.depends('alter3d_caisse2_reinvest_pct')
    def _compute_alter3d_caisse3_dividends_pct(self):
        for company in self:
            company.alter3d_caisse3_dividends_pct = round(
                100.0 - float(company.alter3d_caisse2_reinvest_pct or 0.0),
                2,
            )

    @api.constrains(
        'alter3d_petty_cash_limit',
        'alter3d_po_owner_threshold',
        'alter3d_tap_rate',
        'alter3d_bambu_avg_kw',
        'alter3d_sonelgaz_kwh_ttc_dzd',
        'alter3d_wear_reserve_per_hr_dzd',
        'alter3d_scrap_reserve_pct',
        'alter3d_caisse2_reinvest_pct',
    )
    def _check_alter3d_finance_policy(self):
        for company in self:
            if company.alter3d_petty_cash_limit <= 0 or company.alter3d_po_owner_threshold <= 0:
                raise ValidationError(_('Petty cash limit and Owner approval threshold must be positive.'))
            if company.alter3d_petty_cash_limit > company.alter3d_po_owner_threshold:
                raise ValidationError(_('Petty cash limit cannot exceed the Owner approval threshold.'))
            if not 0.0 <= company.alter3d_tap_rate <= 100.0:
                raise ValidationError(_('TAP rate must be between 0 and 100 percent.'))
            if (
                company.alter3d_bambu_avg_kw < 0.0
                or company.alter3d_sonelgaz_kwh_ttc_dzd < 0.0
                or company.alter3d_wear_reserve_per_hr_dzd < 0.0
            ):
                raise ValidationError(_('Caisse 1 kW, Sonelgaz tariff, and hourly wear reserve cannot be negative.'))
            if not 0.0 <= company.alter3d_scrap_reserve_pct <= 100.0:
                raise ValidationError(_('Caisse 1 scrap reserve percentage must be between 0 and 100.'))
            if not 0.0 <= company.alter3d_caisse2_reinvest_pct <= 100.0:
                raise ValidationError(_('Caisse 2 reinvestment percentage must be between 0 and 100.'))

    @api.constrains('alter3d_fiscal_mode')
    def _check_alter3d_fiscal_mode_value(self):
        for company in self:
            if company.alter3d_fiscal_mode not in _VALID_FISCAL_MODES:
                raise ValidationError(_('Unknown fiscal mode.'))

    # ------------------------------------------------------------------
    # Policy write guard + fiscal mode side effects
    # ------------------------------------------------------------------
    def write(self, vals):
        guarded = _POLICY_FIELDS & set(vals)
        ready = self.env.registry.ready  # never trust client-supplied context flags
        if guarded and ready and not self.env.su and self.env.uid != SUPERUSER_ID:
            if not self.env.user.has_group('alter3d_security.group_alter3d_owner'):
                raise AccessError(_('Only an Operational Owner may change fiscal mode, thresholds, TAP or Timbre policy.'))
        old_modes = {c.id: c.alter3d_fiscal_mode for c in self} if 'alter3d_fiscal_mode' in vals else {}
        res = super().write(vals)
        if old_modes and ready:
            for company in self:
                if old_modes.get(company.id) != company.alter3d_fiscal_mode:
                    company._alter3d_apply_fiscal_defaults()
                    self.env['alter3d.audit.log'].log_event(
                        company=company,
                        event_code='FISCAL_MODE_CHANGED',
                        summary='Company fiscal mode changed',
                        res_model='res.company',
                        res_id=company.id,
                        details={'old': old_modes.get(company.id), 'new': company.alter3d_fiscal_mode},
                    )
        return res

    # ------------------------------------------------------------------
    # Fiscal helpers (all private)
    # ------------------------------------------------------------------
    @api.private
    def _alter3d_default_vat_rate(self):
        """FIN-02: standard_private / official_ifu default 0 %, official_reel default 19 %."""
        self.ensure_one()
        return 19.0 if self.alter3d_fiscal_mode == 'official_reel' else 0.0

    @api.private
    def _alter3d_allowed_vat_rates(self):
        self.ensure_one()
        return (0.0, 9.0, 19.0) if self.alter3d_fiscal_mode == 'official_reel' else (0.0,)

    @api.private
    def _alter3d_official_ready(self):
        """True when official output is permitted: official mode and RC/NIF/NIS/AI all filled."""
        self.ensure_one()
        if self.alter3d_fiscal_mode == 'standard_private':
            return False
        return all(
            (value or '').strip()
            for value in (
                self.alter3d_company_rc,
                self.alter3d_company_nif,
                self.alter3d_company_nis,
                self.alter3d_company_ai,
            )
        )

    @api.private
    def _alter3d_tap_amount(self, base_amount):
        self.ensure_one()
        if not self.alter3d_tap_enabled or not self.alter3d_tap_rate:
            return 0.0
        return self.currency_id.round(base_amount * self.alter3d_tap_rate / 100.0)

    @api.private
    def _alter3d_timbre_amount(self, cash_amount):
        self.ensure_one()
        if self.alter3d_fiscal_mode == 'standard_private' or not self.alter3d_timbre_enabled:
            return 0.0
        return compute_timbre(cash_amount)

    @api.private
    def _alter3d_chart_ref(self, xmlid):
        self.ensure_one()
        chart = self.env['account.chart.template'].sudo().with_company(self)
        return chart.ref(xmlid, raise_if_not_found=False) or self.env['account.account']

    @api.private
    def _alter3d_apply_fiscal_defaults(self):
        """Point the default sale tax at the 0 % tax when the company cannot charge TVA."""
        for company in self:
            if company.alter3d_fiscal_mode == 'official_reel':
                continue
            zero_tax = company._alter3d_chart_ref('l10n_dz_vat_sale_0_g')
            if zero_tax and company.sudo().account_sale_tax_id != zero_tax:
                company.sudo().account_sale_tax_id = zero_tax
        return True

    @api.private
    def _alter3d_advance_account(self, create=True):
        """Return the SCF 4191 customer-advance account of the company (created on demand)."""
        self.ensure_one()
        Account = self.env['account.account'].sudo().with_company(self)
        account = Account.search([('company_ids', 'in', self.id), ('code', '=', SCF_ADVANCE_CODE)], limit=1)
        if account or not create:
            return account
        return Account.create({
            'name': 'Clients - avances et acomptes reçus',
            'code': SCF_ADVANCE_CODE,
            'account_type': 'liability_current',
            'reconcile': True,
            'company_ids': [Command.set([self.id])],
        })

    @api.private
    def _alter3d_apply_scf_fixups(self):
        """FICHE section 2: customers on 411, advances on 4191, suppliers on 401 (idempotent)."""
        defaults = self.env['ir.default'].sudo()
        for company in self:
            acc411 = company._alter3d_chart_ref('l10n_dz_411')
            acc401 = company._alter3d_chart_ref('l10n_dz_401')
            if not acc411 or not acc401:
                raise UserError(_('Load the Algerian chart of accounts (l10n_dz) on %s before applying SCF fix-ups.') % company.name)
            defaults.set('res.partner', 'property_account_receivable_id', acc411.id, company_id=company.id)
            defaults.set('res.partner', 'property_account_payable_id', acc401.id, company_id=company.id)
            company._alter3d_advance_account(create=True)
            if not company.alter3d_scf_fixups_applied:
                company.sudo().write({'alter3d_scf_fixups_applied': True})
                self.env['alter3d.audit.log'].log_event(
                    company=company,
                    event_code='SCF_FIXUPS_APPLIED',
                    summary='SCF fix-ups applied (411 / 4191 / 401)',
                    res_model='res.company',
                    res_id=company.id,
                    details={'receivable': acc411.id, 'payable': acc401.id},
                )
        return True

    def action_alter3d_apply_scf_fixups(self):
        """Button: Owner or Finance applies the SCF fix-ups on their granted companies."""
        user = self.env.user
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_finance')
        ):
            raise AccessError(_('Only Owner or Finance can apply SCF fix-ups.'))
        for company in self:
            if company.id not in self.env.companies.ids:
                raise AccessError(_('Company is outside your active companies.'))
        return self._alter3d_apply_scf_fixups()

    # ------------------------------------------------------------------
    # Custody journals (cash / petty cash / CCP / BaridiMob / bank)
    # ------------------------------------------------------------------
    @api.private
    def _alter3d_ensure_custody_journals(self):
        Journal = self.env['account.journal'].sudo()
        for company in self:
            for custody_type, name, jtype, code in CUSTODY_SPECS:
                if Journal.search_count([('company_id', '=', company.id), ('alter3d_custody_type', '=', custody_type)]):
                    continue
                adoptable = False
                if custody_type == 'bank':
                    adoptable = Journal.search([
                        ('company_id', '=', company.id),
                        ('type', '=', 'bank'),
                        ('alter3d_custody_type', '=', False),
                    ], limit=1)
                if adoptable:
                    adoptable.alter3d_custody_type = custody_type
                    continue
                Journal.with_company(company).create({
                    'name': name,
                    'code': code,
                    'type': jtype,
                    'company_id': company.id,
                    'alter3d_custody_type': custody_type,
                })
        return True

    @api.private
    def _alter3d_custody_journal(self, custody_type):
        """Return (creating on demand) the custody journal of the given type for this company."""
        self.ensure_one()
        journal = self.env['account.journal'].sudo().search([
            ('company_id', '=', self.id),
            ('alter3d_custody_type', '=', custody_type),
        ], limit=1)
        if not journal:
            self._alter3d_ensure_custody_journals()
            journal = self.env['account.journal'].sudo().search([
                ('company_id', '=', self.id),
                ('alter3d_custody_type', '=', custody_type),
            ], limit=1)
        if not journal or not journal.default_account_id:
            raise UserError(_('Custody journal %(type)s is not configured with a liquidity account.') % {'type': custody_type})
        return journal
