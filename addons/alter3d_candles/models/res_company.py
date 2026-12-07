from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


CANDLE_FLAG_TOKEN = object()
_CANDLE_FLAG_FIELDS = frozenset({
    'alter3d_candles_enabled', 'alter3d_candles_enabled_by', 'alter3d_candles_enabled_at',
})


class ResCompany(models.Model):
    """R-18 / P11-05: explicit Owner-only Make-to-Stock candle activation per company."""

    _inherit = 'res.company'

    alter3d_candles_enabled = fields.Boolean(
        string='Candle MTS Batches Enabled', default=False, readonly=True, copy=False, tracking=True,
        help='R-18: only an Operational Owner can activate Make-to-Stock candle batches, in the Candle company.',
    )
    alter3d_candles_enabled_by = fields.Many2one('res.users', string='Activated By', readonly=True, copy=False)
    alter3d_candles_enabled_at = fields.Datetime(string='Activated At', readonly=True, copy=False)
    layl_brand_slogan = fields.Char(string='Layl Brand Slogan', default='Night and wax.')
    layl_brand_arabic_name = fields.Char(string='Layl Arabic Brand Name', default='ليل')
    layl_primary_night_hex = fields.Char(string='Layl Primary Night Hex', default='#221E1B')
    layl_wax_surface_hex = fields.Char(string='Layl Wax Surface Hex', default='#F6F0E6')
    layl_silver_accent_hex = fields.Char(string='Layl Silver Accent Hex', default='#C8C2B8')
    layl_brand_ready = fields.Boolean(string='Layl Brand Pack Applied', default=False)

    def write(self, vals):
        if _CANDLE_FLAG_FIELDS & set(vals) and self.env.registry.ready:
            raise AccessError(_('Candle activation changes only through the Owner activation action.'))
        return super().write(vals)

    @api.private
    def _write_candle_flags(self, vals, _token=None):
        if _token is not CANDLE_FLAG_TOKEN:
            raise AccessError(_('Unauthorized candle activation mutation refused.'))
        return super(ResCompany, self.sudo()).write(vals)

    @api.private
    def _alter3d_is_candle_company(self):
        self.ensure_one()
        return bool(self.alter3d_is_candle_company)

    def action_alter3d_enable_candles(self):
        """1-click Operational Owner gate that unlocks Make-to-Stock candle batches (R-18)."""
        settings = self.env['alter3d.security.settings']
        for company in self:
            settings._assert_operational_owner(company)
            if not company._alter3d_is_candle_company():
                raise ValidationError(_('Candle batches are limited to the Alter Candle company books.'))
            if company.alter3d_candles_enabled:
                raise ValidationError(_('Candle batches are already enabled for %s.') % company.name)
            company._write_candle_flags({
                'alter3d_candles_enabled': True,
                'alter3d_candles_enabled_by': self.env.uid,
                'alter3d_candles_enabled_at': fields.Datetime.now(),
            }, _token=CANDLE_FLAG_TOKEN)
            self.env['alter3d.audit.log'].log_event(
                company=company,
                event_code='CANDLES_MTS_ENABLED',
                summary='Candle Make-to-Stock batches enabled by Operational Owner',
                res_model=company._name,
                res_id=company.id,
            )
        return True

    def action_alter3d_disable_candles(self):
        settings = self.env['alter3d.security.settings']
        for company in self:
            settings._assert_operational_owner(company)
            if not company.alter3d_candles_enabled:
                raise ValidationError(_('Candle batches are not enabled for %s.') % company.name)
            open_batches = self.env['alter3d.candle.batch'].sudo().search_count([
                ('company_id', '=', company.id),
                ('state', 'in', ('draft', 'confirmed', 'curing')),
            ])
            if open_batches:
                raise ValidationError(_('Finish or cancel the %s open candle batches first.') % open_batches)
            company._write_candle_flags({
                'alter3d_candles_enabled': False,
                'alter3d_candles_enabled_by': False,
                'alter3d_candles_enabled_at': False,
            }, _token=CANDLE_FLAG_TOKEN)
            self.env['alter3d.audit.log'].log_event(
                company=company,
                event_code='CANDLES_MTS_DISABLED',
                summary='Candle Make-to-Stock batches disabled by Operational Owner',
                res_model=company._name,
                res_id=company.id,
            )
        return True
