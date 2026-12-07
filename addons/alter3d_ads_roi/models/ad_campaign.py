from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .ads_privacy_mixin import ADS_FINANCE_GROUPS_CSV
from .parallel_fx_rate import DEFAULT_PARALLEL_RATE_BY_CURRENCY, MIN_PARALLEL_RATE_BY_CURRENCY


AD_PLATFORM_SELECTION = [
    ('meta_ads', 'Meta Ads (Instagram & Facebook)'),
    ('tiktok_ads', 'TikTok Ads'),
    ('google_ads', 'Google / YouTube Ads'),
]


class Alter3dAdCampaign(models.Model):
    """PRO-09 / ADS-FX-01: Meta / TikTok / Google Ad Campaign Parallel-FX ROAS & Retour-Adjusted Profit Tracker."""

    _name = 'alter3d.ad.campaign'
    _description = 'ALTER3D Paid Ad Campaign & Parallel-FX ROAS Tracker'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'alter3d.ads.financial.privacy.mixin',
        'mail.thread',
        'mail.activity.mixin',
    ]
    _check_company_auto = True
    _order = 'date_start desc, id desc'

    _alter3d_cost_fields = frozenset({
        'fx_rate_id',
        'parallel_rate_dzd',
        'manual_spend_foreign',
        'spend_foreign',
        'true_spend_dzd',
        'gross_orders_dzd',
        'retour_shipping_loss_dzd',
        'delivered_net_revenue_dzd',
        'estimated_cogs_dzd',
        'true_cpa_dzd',
        'net_roas_ratio',
        'net_profit_after_ads_dzd',
    })

    name = fields.Char(string='Campaign Name', required=True, tracking=True)
    campaign_code = fields.Char(
        string='Campaign / UTM Code',
        required=True,
        copy=False,
        default='New',
        readonly=True,
        index=True,
    )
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
        string='Local Currency (DZD)',
        required=True,
        default=lambda self: self.env.company.currency_id or self.env.ref('base.DZD'),
    )
    platform = fields.Selection(
        selection=AD_PLATFORM_SELECTION,
        string='Ad Platform',
        required=True,
        default='meta_ads',
        index=True,
        tracking=True,
    )
    foreign_currency = fields.Selection(
        selection=[
            ('EUR', 'EUR (€)'),
            ('USD', 'USD ($)'),
        ],
        string='Foreign Ad Currency',
        required=True,
        default='EUR',
        tracking=True,
    )
    fx_rate_id = fields.Many2one(
        'alter3d.parallel.fx.rate',
        string='Parallel FX Rate Log',
        check_company=True,
        domain="[('company_id', '=', company_id), ('currency_code', '=', foreign_currency)]",
        ondelete='set null',
        groups=ADS_FINANCE_GROUPS_CSV,
    )
    parallel_rate_dzd = fields.Float(
        string='Parallel Market Rate (DZD)',
        digits=(12, 2),
        required=True,
        default=248.0,
        tracking=True,
        groups=ADS_FINANCE_GROUPS_CSV,
    )
    is_bank_rate_forbidden = fields.Boolean(
        string='Bank Rate Flag (Forbidden)',
        default=False,
    )
    date_start = fields.Date(string='Start Date', required=True, default=fields.Date.context_today)
    date_end = fields.Date(string='End Date')
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('running', 'Active / Running'),
            ('paused', 'Paused'),
            ('completed', 'Completed'),
        ],
        string='Campaign Status',
        required=True,
        default='running',
        tracking=True,
    )

    spend_log_ids = fields.One2many(
        'alter3d.ad.spend.log',
        'campaign_id',
        string='Daily Ad Spend Logs',
    )
    manual_spend_foreign = fields.Float(
        string='Direct Foreign Spend (EUR/USD)',
        digits=(12, 2),
        default=0.0,
        groups=ADS_FINANCE_GROUPS_CSV,
    )
    spend_foreign = fields.Float(
        string='Total Foreign Ad Spend (EUR/USD)',
        digits=(12, 2),
        compute='_compute_campaign_roas',
        inverse='_inverse_spend_foreign',
        store=True,
        groups=ADS_FINANCE_GROUPS_CSV,
    )
    true_spend_dzd = fields.Monetary(
        string='True Parallel-FX Ad Spend (DA)',
        currency_field='currency_id',
        compute='_compute_campaign_roas',
        store=True,
        groups=ADS_FINANCE_GROUPS_CSV,
    )

    sale_order_ids = fields.Many2many(
        'sale.order',
        'alter3d_ad_campaign_sale_order_rel',
        'campaign_id',
        'sale_order_id',
        string='Attributed Sales Orders',
        check_company=True,
        domain="[('company_id', '=', company_id)]",
    )
    orders_count = fields.Integer(
        string='Total Attributed Orders',
        compute='_compute_campaign_roas',
        store=True,
    )
    delivered_orders_count = fields.Integer(
        string='Net Non-Returned Orders',
        compute='_compute_campaign_roas',
        store=True,
    )
    returned_shipments_count = fields.Integer(
        string='Yalidine Retours Count',
        compute='_compute_campaign_roas',
        store=True,
    )

    gross_orders_dzd = fields.Monetary(
        string='Gross Confirmed Orders (DA)',
        currency_field='currency_id',
        compute='_compute_campaign_roas',
        store=True,
        groups=ADS_FINANCE_GROUPS_CSV,
    )
    retour_shipping_loss_dzd = fields.Monetary(
        string='Yalidine Retour Shipping Losses (DA)',
        currency_field='currency_id',
        compute='_compute_campaign_roas',
        store=True,
        groups=ADS_FINANCE_GROUPS_CSV,
    )
    delivered_net_revenue_dzd = fields.Monetary(
        string='Delivered Net Revenue After Retours (DA)',
        currency_field='currency_id',
        compute='_compute_campaign_roas',
        store=True,
        groups=ADS_FINANCE_GROUPS_CSV,
    )
    estimated_cogs_dzd = fields.Monetary(
        string='Delivered Product COGS (DA)',
        currency_field='currency_id',
        compute='_compute_campaign_roas',
        store=True,
        groups=ADS_FINANCE_GROUPS_CSV,
    )
    true_cpa_dzd = fields.Monetary(
        string='True Parallel-FX CPA (DA)',
        currency_field='currency_id',
        compute='_compute_campaign_roas',
        store=True,
        groups=ADS_FINANCE_GROUPS_CSV,
    )
    net_roas_ratio = fields.Float(
        string='Net ROAS (x)',
        digits=(12, 2),
        compute='_compute_campaign_roas',
        store=True,
        groups=ADS_FINANCE_GROUPS_CSV,
    )
    net_profit_after_ads_dzd = fields.Monetary(
        string='Net Profit After Ads & Retours (DA)',
        currency_field='currency_id',
        compute='_compute_campaign_roas',
        store=True,
        groups=ADS_FINANCE_GROUPS_CSV,
    )
    notes = fields.Text(string='Creative / Audience Notes')
    active = fields.Boolean(default=True)

    @api.onchange('foreign_currency', 'fx_rate_id')
    def _onchange_fx_rate(self):
        if self.fx_rate_id:
            self.parallel_rate_dzd = self.fx_rate_id.effective_rate_dzd or self.fx_rate_id.parallel_rate_dzd
        elif self.foreign_currency:
            self.parallel_rate_dzd = self.env['alter3d.parallel.fx.rate'].get_latest_parallel_rate(
                company=self.company_id or self.env.company,
                currency_code=self.foreign_currency,
            )

    def _inverse_spend_foreign(self):
        for rec in self.sudo():
            logged = sum(float(log.spend_foreign or 0.0) for log in rec.spend_log_ids)
            new_manual = max(0.0, round(float(rec.spend_foreign or 0.0) - logged, 2))
            if abs(float(rec.manual_spend_foreign or 0.0) - new_manual) > 1e-6:
                rec.manual_spend_foreign = new_manual

    @api.private
    def _calculate_campaign_roas_vals(self):
        """Calculate all 12 ROAS/CPA/Retour KPI values as a single dictionary for `self` (singleton)."""
        self.ensure_one()
        rec_sudo = self.sudo()
        Shipment = self.env['alter3d.shipment'].sudo()

        logged_foreign = sum(float(l.spend_foreign or 0.0) for l in rec_sudo.spend_log_ids)
        logged_dzd = sum(float(l.true_spend_dzd or 0.0) for l in rec_sudo.spend_log_ids)
        manual_for = float(rec_sudo.manual_spend_foreign or 0.0)
        rate = float(rec_sudo.parallel_rate_dzd or 0.0)

        total_foreign = round(logged_foreign + manual_for, 2)
        total_spend_dzd = round(logged_dzd + round(manual_for * rate, 2), 2)

        valid_orders = rec_sudo.sale_order_ids.filtered(lambda o: o.state != 'cancel')
        confirmed_orders = valid_orders.filtered(lambda o: o.state in ('sale', 'done'))
        gross_dzd = round(sum(float(o.amount_untaxed or 0.0) for o in confirmed_orders), 2)

        shipments = Shipment.search([
            ('company_id', '=', rec_sudo.company_id.id),
            ('sale_order_id', 'in', confirmed_orders.ids),
            ('state', '!=', 'cancelled'),
        ]) if confirmed_orders else Shipment.browse()

        returned_shps = shipments.filtered(lambda s: s.state == 'returned')
        delivered_order_ids_with_shp = set(
            shipments.filtered(lambda s: s.state == 'delivered').mapped('sale_order_id').ids
        )
        returned_only_order_ids = set(returned_shps.mapped('sale_order_id').ids) - delivered_order_ids_with_shp

        net_orders = confirmed_orders.filtered(lambda o: o.id not in returned_only_order_ids)
        delivered_gross_dzd = round(sum(float(o.amount_untaxed or 0.0) for o in net_orders), 2)

        retour_loss_dzd = round(
            sum(
                float(s.retour_fee_applied_dzd or s.estimated_retour_fee_dzd or 0.0)
                + float(s.courier_fee_deducted_dzd or 0.0)
                for s in returned_shps
            ),
            2,
        )
        net_rev_dzd = round(delivered_gross_dzd - retour_loss_dzd, 2)

        cogs_dzd = 0.0
        for order in net_orders:
            for line in order.order_line.filtered(lambda l: not l.display_type):
                qty = max(0.0, float(line.product_uom_qty or 0.0))
                unit_cost = float(line.product_id.standard_price or 0.0)
                cogs_dzd += round(qty * unit_cost, 2)
        cogs_dzd = round(cogs_dzd, 2)

        net_cnt = len(net_orders)
        cpa_dzd = round(total_spend_dzd / net_cnt, 2) if net_cnt > 0 else 0.0
        roas = round(net_rev_dzd / total_spend_dzd, 2) if total_spend_dzd > 0.0 else 0.0
        net_profit = round(net_rev_dzd - cogs_dzd - total_spend_dzd, 2)

        return {
            'spend_foreign': total_foreign,
            'true_spend_dzd': total_spend_dzd,
            'orders_count': len(valid_orders),
            'delivered_orders_count': net_cnt,
            'returned_shipments_count': len(returned_shps),
            'gross_orders_dzd': gross_dzd,
            'retour_shipping_loss_dzd': retour_loss_dzd,
            'delivered_net_revenue_dzd': net_rev_dzd,
            'estimated_cogs_dzd': cogs_dzd,
            'true_cpa_dzd': cpa_dzd,
            'net_roas_ratio': roas,
            'net_profit_after_ads_dzd': net_profit,
        }

    @api.depends(
        'manual_spend_foreign',
        'parallel_rate_dzd',
        'spend_log_ids.spend_foreign',
        'spend_log_ids.true_spend_dzd',
        'sale_order_ids',
        'sale_order_ids.state',
        'sale_order_ids.amount_untaxed',
        'sale_order_ids.order_line.product_uom_qty',
        'sale_order_ids.order_line.product_id.standard_price',
    )
    def _compute_campaign_roas(self):
        for rec in self:
            rec.sudo().update(rec._calculate_campaign_roas_vals())

    @api.private
    def _recompute_roas_batched(self):
        """Persist recomputed ROAS metrics in a single batched write() per campaign outside @api.depends."""
        for rec in self:
            vals = rec._calculate_campaign_roas_vals()
            super(Alter3dAdCampaign, rec.sudo()).write(vals)

    @api.constrains('parallel_rate_dzd', 'manual_spend_foreign', 'foreign_currency', 'is_bank_rate_forbidden')
    def _check_campaign_parallel_fx_rules(self):
        for rec in self.sudo():
            if rec.is_bank_rate_forbidden:
                raise ValidationError(_(
                    'ADS-FX-01 Violation: Paid ad campaigns cannot use official bank exchange rates.'
                ))
            if (rec.manual_spend_foreign or 0.0) < 0.0:
                raise ValidationError(_('Foreign ad spend cannot be negative.'))
            min_rate = MIN_PARALLEL_RATE_BY_CURRENCY.get(rec.foreign_currency or 'EUR', 150.0)
            if (rec.parallel_rate_dzd or 0.0) < min_rate:
                raise ValidationError(_(
                    'ADS-FX-01 Violation: Campaign %(cur)s rate %(rate).2f DZD is below parallel-market minimum (%(min).2f DZD). '
                    'Bank FX rates are strictly forbidden.'
                ) % {
                    'cur': rec.foreign_currency,
                    'rate': float(rec.parallel_rate_dzd or 0.0),
                    'min': min_rate,
                })

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        prepared = []
        for vals in vals_list:
            v = dict(vals)
            if not v.get('campaign_code') or v['campaign_code'] == 'New':
                v['campaign_code'] = seq.next_by_code('alter3d.ad.campaign') or 'ADS-NEW'
            if v.get('fx_rate_id') and 'parallel_rate_dzd' not in v:
                fx = self.env['alter3d.parallel.fx.rate'].sudo().browse(v['fx_rate_id'])
                if fx.exists():
                    v['parallel_rate_dzd'] = fx.effective_rate_dzd or fx.parallel_rate_dzd
            elif 'parallel_rate_dzd' not in v:
                cur = v.get('foreign_currency') or 'EUR'
                cid = v.get('company_id') or self.env.company.id
                v['parallel_rate_dzd'] = self.env['alter3d.parallel.fx.rate'].get_latest_parallel_rate(cid, cur)
            if 'spend_foreign' in v and 'manual_spend_foreign' not in v:
                v['manual_spend_foreign'] = float(v.pop('spend_foreign') or 0.0)
            prepared.append(v)
        return super().create(prepared)

    def write(self, vals):
        wvals = dict(vals)
        if 'spend_foreign' in wvals and 'manual_spend_foreign' not in wvals and len(self) == 1:
            logged = sum(float(l.spend_foreign or 0.0) for l in self.sudo().spend_log_ids)
            wvals['manual_spend_foreign'] = max(0.0, round(float(wvals.pop('spend_foreign') or 0.0) - logged, 2))
        return super().write(wvals)

    def action_recompute_roas(self):
        """Reconcile delivered revenue, Yalidine retour losses, CPA, and Net ROAS on demand."""
        for rec in self:
            self._assert_ads_finance_editor(rec.company_id.id)
        self._recompute_roas_batched()
        return True


class Alter3dAdSpendLog(models.Model):
    """PRO-09 / ADS-FX-01: Daily Foreign Ad Spend Line valued at Parallel-Market DZD."""

    _name = 'alter3d.ad.spend.log'
    _description = 'ALTER3D Daily Parallel-FX Ad Spend Log'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'alter3d.ads.financial.privacy.mixin',
    ]
    _check_company_auto = True
    _order = 'spend_date desc, id desc'

    _alter3d_cost_fields = frozenset({
        'fx_rate_id',
        'spend_foreign',
        'parallel_rate_dzd',
        'true_spend_dzd',
        'cpc_dzd',
    })

    name = fields.Char(string='Spend Entry', compute='_compute_name', store=True)
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    campaign_id = fields.Many2one(
        'alter3d.ad.campaign',
        string='Ad Campaign',
        required=True,
        index=True,
        check_company=True,
        ondelete='cascade',
    )
    currency_id = fields.Many2one(
        'res.currency',
        related='campaign_id.currency_id',
        store=True,
        readonly=True,
    )
    platform = fields.Selection(
        related='campaign_id.platform',
        store=True,
        readonly=True,
    )
    foreign_currency = fields.Selection(
        selection=[
            ('EUR', 'EUR (€)'),
            ('USD', 'USD ($)'),
        ],
        string='Foreign Currency',
        required=True,
        default='EUR',
    )
    spend_date = fields.Date(
        string='Spend Date',
        required=True,
        default=fields.Date.context_today,
        index=True,
    )
    fx_rate_id = fields.Many2one(
        'alter3d.parallel.fx.rate',
        string='Parallel FX Rate Log',
        check_company=True,
        ondelete='set null',
        groups=ADS_FINANCE_GROUPS_CSV,
    )
    spend_foreign = fields.Float(
        string='Spend (EUR/USD)',
        digits=(12, 2),
        required=True,
        default=0.0,
        groups=ADS_FINANCE_GROUPS_CSV,
    )
    parallel_rate_dzd = fields.Float(
        string='Parallel Market Rate (DZD)',
        digits=(12, 2),
        required=True,
        default=248.0,
        groups=ADS_FINANCE_GROUPS_CSV,
    )
    true_spend_dzd = fields.Monetary(
        string='True Parallel Spend (DA)',
        currency_field='currency_id',
        compute='_compute_true_spend_dzd',
        store=True,
        groups=ADS_FINANCE_GROUPS_CSV,
    )
    impressions = fields.Integer(string='Impressions', default=0)
    clicks = fields.Integer(string='Link Clicks', default=0)
    cpc_dzd = fields.Monetary(
        string='True CPC (DA)',
        currency_field='currency_id',
        compute='_compute_true_spend_dzd',
        store=True,
        groups=ADS_FINANCE_GROUPS_CSV,
    )
    notes = fields.Char(string='Ad Set / Creative Note')

    @api.depends('campaign_id.name', 'spend_date', 'spend_foreign', 'foreign_currency')
    def _compute_name(self):
        for rec in self.sudo():
            cname = rec.campaign_id.name or 'Campaign'
            rec.name = f'{cname} [{rec.spend_date}] ({rec.spend_foreign:.2f} {rec.foreign_currency or "EUR"})'

    @api.depends('spend_foreign', 'parallel_rate_dzd', 'clicks')
    def _compute_true_spend_dzd(self):
        for rec in self.sudo():
            spend_dzd = round(float(rec.spend_foreign or 0.0) * float(rec.parallel_rate_dzd or 0.0), 2)
            rec.true_spend_dzd = spend_dzd
            rec.cpc_dzd = round(spend_dzd / rec.clicks, 2) if (rec.clicks or 0) > 0 else 0.0

    @api.constrains('spend_foreign', 'parallel_rate_dzd', 'foreign_currency', 'impressions', 'clicks')
    def _check_spend_log_values(self):
        for rec in self.sudo():
            if (rec.spend_foreign or 0.0) < 0.0:
                raise ValidationError(_('Ad spend amount cannot be negative.'))
            if (rec.impressions or 0) < 0 or (rec.clicks or 0) < 0:
                raise ValidationError(_('Impressions and clicks cannot be negative.'))
            min_rate = MIN_PARALLEL_RATE_BY_CURRENCY.get(rec.foreign_currency or 'EUR', 150.0)
            if (rec.parallel_rate_dzd or 0.0) < min_rate:
                raise ValidationError(_(
                    'ADS-FX-01 Violation: Spend log %(cur)s rate %(rate).2f DZD is below parallel-market floor (%(min).2f DZD).'
                ) % {
                    'cur': rec.foreign_currency,
                    'rate': float(rec.parallel_rate_dzd or 0.0),
                    'min': min_rate,
                })

    @api.model_create_multi
    def create(self, vals_list):
        prepared = []
        for vals in vals_list:
            v = dict(vals)
            if v.get('campaign_id'):
                camp = self.env['alter3d.ad.campaign'].sudo().browse(v['campaign_id'])
                if camp.exists():
                    v.setdefault('company_id', camp.company_id.id)
                    v.setdefault('foreign_currency', camp.foreign_currency)
                    if 'parallel_rate_dzd' not in v:
                        v['parallel_rate_dzd'] = camp.parallel_rate_dzd or DEFAULT_PARALLEL_RATE_BY_CURRENCY.get(camp.foreign_currency, 248.0)
            prepared.append(v)
        return super().create(prepared)


class Alter3dShipmentAdsRoasSync(models.Model):
    """Automatically refresh linked Ad Campaign Net ROAS when courier shipments deliver or return."""

    _inherit = 'alter3d.shipment'

    def _sync_linked_ad_campaigns(self):
        order_ids = self.sudo().mapped('sale_order_id').ids
        if not order_ids:
            return
        campaigns = self.env['alter3d.ad.campaign'].sudo().search([
            ('sale_order_ids', 'in', order_ids),
        ])
        if campaigns:
            campaigns._recompute_roas_batched()

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._sync_linked_ad_campaigns()
        return records

    def write(self, vals):
        res = super().write(vals)
        if any(k in vals for k in ('state', 'sale_order_id', 'retour_fee_applied_dzd', 'estimated_retour_fee_dzd', 'courier_fee_deducted_dzd')):
            self._sync_linked_ad_campaigns()
        return res
