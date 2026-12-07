from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .ads_privacy_mixin import ADS_FINANCE_GROUPS_CSV


MIN_PARALLEL_RATE_BY_CURRENCY = {
    'EUR': 160.0,
    'USD': 150.0,
}

DEFAULT_PARALLEL_RATE_BY_CURRENCY = {
    'EUR': 248.0,
    'USD': 232.0,
}


class Alter3dParallelFxRate(models.Model):
    """PRO-09 / ADS-FX-01: Company-scoped parallel/square market EUR & USD exchange rate log."""

    _name = 'alter3d.parallel.fx.rate'
    _description = 'ALTER3D Parallel-Market Foreign Exchange Rate (ADS-FX-01)'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'alter3d.ads.financial.privacy.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'rate_date desc, id desc'

    _alter3d_cost_fields = frozenset({
        'parallel_rate_dzd',
        'card_topup_fee_pct',
        'effective_rate_dzd',
    })

    name = fields.Char(string='Rate Reference', compute='_compute_name', store=True)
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
    currency_code = fields.Selection(
        selection=[
            ('EUR', 'EUR (€ — Parallel / Square Rate)'),
            ('USD', 'USD ($ — Parallel / Square Rate)'),
        ],
        string='Foreign Currency',
        required=True,
        default='EUR',
        index=True,
        tracking=True,
    )
    rate_date = fields.Date(
        string='Rate Date',
        required=True,
        default=fields.Date.context_today,
        index=True,
        tracking=True,
    )
    rate_source = fields.Selection(
        selection=[
            ('parallel_square', 'Parallel / Square Market Purchase (ADS-FX-01)'),
            ('prepaid_card_parallel', 'Prepaid EUR/USD Ad Card Parallel Top-Up'),
            ('official_bank', 'Official Bank Rate (FORBIDDEN — ADS-FX-01)'),
        ],
        string='FX Rate Source',
        required=True,
        default='parallel_square',
        tracking=True,
    )
    is_bank_rate = fields.Boolean(
        string='Official Bank Rate Source Flag',
        default=False,
        help='ADS-FX-01 hard guardrail: Official bank exchange rates are strictly refused for paid ads.',
    )
    parallel_rate_dzd = fields.Float(
        string='Parallel Market Rate (DZD per 1 Unit)',
        digits=(12, 2),
        required=True,
        default=248.0,
        tracking=True,
        groups=ADS_FINANCE_GROUPS_CSV,
    )
    card_topup_fee_pct = fields.Float(
        string='Card / Broker Fee (%)',
        digits=(6, 2),
        default=0.0,
        groups=ADS_FINANCE_GROUPS_CSV,
    )
    effective_rate_dzd = fields.Float(
        string='Effective Ad Card Rate (DZD)',
        digits=(12, 2),
        compute='_compute_effective_rate_dzd',
        store=True,
        groups=ADS_FINANCE_GROUPS_CSV,
    )
    notes = fields.Char(string='Purchase / Card Batch Note')
    active = fields.Boolean(default=True)

    _company_currency_date_uniq = models.Constraint(
        'unique(company_id, currency_code, rate_date)',
        'Only one parallel FX rate log may exist per Company, Currency, and Date.',
    )

    @api.depends('currency_code', 'parallel_rate_dzd', 'rate_date')
    def _compute_name(self):
        for rec in self.sudo():
            code = rec.currency_code or 'EUR'
            rate = float(rec.parallel_rate_dzd or 0.0)
            dt = rec.rate_date or ''
            rec.name = f'1 {code} = {rate:.2f} DZD ({dt})'

    @api.depends('parallel_rate_dzd', 'card_topup_fee_pct')
    def _compute_effective_rate_dzd(self):
        for rec in self.sudo():
            base = float(rec.parallel_rate_dzd or 0.0)
            fee_pct = float(rec.card_topup_fee_pct or 0.0)
            rec.effective_rate_dzd = round(base * (1.0 + fee_pct / 100.0), 2)

    @api.onchange('currency_code')
    def _onchange_currency_code(self):
        if self.currency_code in DEFAULT_PARALLEL_RATE_BY_CURRENCY and not self.parallel_rate_dzd:
            self.parallel_rate_dzd = DEFAULT_PARALLEL_RATE_BY_CURRENCY[self.currency_code]

    @api.constrains('is_bank_rate', 'rate_source', 'parallel_rate_dzd', 'card_topup_fee_pct', 'currency_code')
    def _check_ads_fx01_parallel_only(self):
        for rec in self.sudo():
            if rec.is_bank_rate or rec.rate_source == 'official_bank':
                raise ValidationError(_(
                    'ADS-FX-01 Violation: Official bank exchange rates are strictly forbidden for paid ads. '
                    'Enter the real parallel / square market EUR or USD purchase rate in DZD.'
                ))
            if (rec.card_topup_fee_pct or 0.0) < 0.0 or (rec.card_topup_fee_pct or 0.0) > 30.0:
                raise ValidationError(_('Card / broker top-up fee percentage must be between 0% and 30%.'))
            min_rate = MIN_PARALLEL_RATE_BY_CURRENCY.get(rec.currency_code or 'EUR', 150.0)
            if (rec.parallel_rate_dzd or 0.0) < min_rate:
                raise ValidationError(_(
                    'ADS-FX-01 Violation: %(cur)s rate %(rate).2f DZD is below minimum parallel-market floor (%(min).2f DZD). '
                    'Bank exchange rates (~134-148 DZD) must never be used to value paid ad spend.'
                ) % {
                    'cur': rec.currency_code,
                    'rate': float(rec.parallel_rate_dzd or 0.0),
                    'min': min_rate,
                })

    @api.model
    def get_latest_parallel_rate(self, company=None, currency_code='EUR', as_of_date=None):
        """Return latest parallel-market DZD rate for company and currency_code."""
        co = company or self.env.company
        cid = co.id if isinstance(co, models.BaseModel) else int(co)
        self._assert_ads_finance_editor(cid)
        target_date = as_of_date or fields.Date.context_today(self)
        rec = self.sudo().search([
            ('company_id', '=', cid),
            ('currency_code', '=', currency_code),
            ('rate_date', '<=', target_date),
            ('active', '=', True),
        ], order='rate_date desc, id desc', limit=1)
        if not rec:
            rec = self.sudo().search([
                ('company_id', '=', cid),
                ('currency_code', '=', currency_code),
                ('active', '=', True),
            ], order='rate_date desc, id desc', limit=1)
        if rec:
            return float(rec.effective_rate_dzd or rec.parallel_rate_dzd)
        return DEFAULT_PARALLEL_RATE_BY_CURRENCY.get(currency_code, 248.0)
