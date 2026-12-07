from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


_COD_RISK_TOKEN = object()

COD_RISK_SELECTION = [
    ('low', 'Low Risk'),
    ('medium', 'Medium Risk (Confirm Call First)'),
    ('high_deposit_required', 'High Risk — Deposit Required (PRO-08)'),
]

_ORDER_COD_GUARDED_FIELDS = frozenset({
    'alter3d_cod_risk_override_by',
    'alter3d_cod_risk_override_at',
    'alter3d_cod_risk_override_reason',
})


class Alter3dCodRiskScorer(models.AbstractModel):
    """PRO-08: Fake-COD & Retour Risk Scorer across customer history + company-scoped wilaya/commune ratios."""

    _name = 'alter3d.cod.risk.scorer'
    _description = 'ALTER3D PRO-08 Fake-COD & Retour Risk Scorer'

    @api.model
    @api.private
    def _compute_partner_cod_stats(self, company_id, partner_id):
        if not company_id or not partner_id:
            return {'total': 0, 'delivered': 0, 'retours': 0, 'rate_pct': 0.0}
        Ship = self.env['alter3d.shipment'].sudo()
        base = [
            ('company_id', '=', int(company_id)),
            ('partner_id', '=', int(partner_id)),
            ('is_cod', '=', True),
        ]
        delivered = Ship.search_count(base + [('state', '=', 'delivered')])
        retours = Ship.search_count(base + [('state', '=', 'returned')])
        total = delivered + retours
        rate = round((retours / float(total)) * 100.0, 2) if total else 0.0
        return {'total': total, 'delivered': delivered, 'retours': retours, 'rate_pct': rate}

    @api.model
    @api.private
    def _compute_zone_cod_stats(self, company_id, wilaya_id=False, commune_id=False):
        """Strictly company-scoped Wilaya & Commune COD retour ratios (no cross-company leaks)."""
        Ship = self.env['alter3d.shipment'].sudo()
        w_tot = w_ret = 0
        c_tot = c_ret = 0
        if company_id and wilaya_id:
            w_base = [('company_id', '=', int(company_id)), ('wilaya_id', '=', int(wilaya_id)), ('is_cod', '=', True)]
            w_del = Ship.search_count(w_base + [('state', '=', 'delivered')])
            w_ret = Ship.search_count(w_base + [('state', '=', 'returned')])
            w_tot = w_del + w_ret
        if company_id and commune_id:
            c_base = [('company_id', '=', int(company_id)), ('commune_id', '=', int(commune_id)), ('is_cod', '=', True)]
            c_del = Ship.search_count(c_base + [('state', '=', 'delivered')])
            c_ret = Ship.search_count(c_base + [('state', '=', 'returned')])
            c_tot = c_del + c_ret
        w_rate = round((w_ret / float(w_tot)) * 100.0, 2) if w_tot else 0.0
        c_rate = round((c_ret / float(c_tot)) * 100.0, 2) if c_tot else 0.0
        return {
            'wilaya_total': w_tot,
            'wilaya_retours': w_ret,
            'wilaya_rate_pct': w_rate,
            'commune_total': c_tot,
            'commune_retours': c_ret,
            'commune_rate_pct': c_rate,
        }

    @api.model
    @api.private
    def score_cod_risk(self, company_id, partner_id, wilaya_id=False, commune_id=False, amount_total=0.0, paid_amount=0.0):
        """Evaluate deterministic Fake-COD / Retour risk level and human-readable explanation."""
        if not self.env.su:
            user = self.env.user
            allowed_roles = (
                user.has_group('alter3d_security.group_alter3d_owner')
                or user.has_group('alter3d_security.group_alter3d_manager')
                or user.has_group('alter3d_security.group_alter3d_sales')
                or user.has_group('alter3d_security.group_alter3d_shipping')
                or user.has_group('alter3d_security.group_alter3d_finance')
                or user.has_group('alter3d_security.group_alter3d_reporting')
            )
            if not allowed_roles:
                raise AccessError(_('PRO-08: Your role is not authorized to query customer COD risk scores.'))
            cid = int(company_id or 0)
            allowed_cids = set(self.env.companies.ids) & set(user.company_ids.ids)
            if not cid or cid not in allowed_cids:
                raise AccessError(_('Cross-company COD risk scoring is forbidden.'))
            if partner_id:
                partner = self.env['res.partner'].sudo().browse(int(partner_id))
                if not partner.exists() or (partner.company_id and partner.company_id.id != cid):
                    raise AccessError(_('Cross-company or invalid partner COD risk scoring is forbidden.'))
        p_stats = self._compute_partner_cod_stats(company_id, partner_id)
        z_stats = self._compute_zone_cod_stats(company_id, wilaya_id=wilaya_id, commune_id=commune_id)

        p_ret = p_stats['retours']
        p_tot = p_stats['total']
        p_rate = p_stats['rate_pct']
        zone_rate = max(z_stats['wilaya_rate_pct'], z_stats['commune_rate_pct'])
        zone_sample_ok = (z_stats['wilaya_total'] >= 3) or (z_stats['commune_total'] >= 3)

        reasons = []
        risk = 'low'

        if p_ret >= 2 or (p_tot >= 2 and p_rate >= 50.0):
            risk = 'high_deposit_required'
            reasons.append(f'Customer has {p_ret} COD retour(s) ({p_rate:.1f}% return rate)')
        elif p_ret == 1 and zone_sample_ok and zone_rate >= 40.0:
            risk = 'high_deposit_required'
            reasons.append(f'Customer has {p_ret} COD retour + high-retour zone ({zone_rate:.1f}%)')
        elif p_ret == 1 or (p_tot >= 3 and p_rate >= 25.0):
            risk = 'medium'
            reasons.append(f'Customer history: {p_ret} COD retour(s) ({p_rate:.1f}%)')

        if zone_sample_ok and zone_rate >= 40.0:
            if risk == 'low':
                risk = 'medium'
                if float(amount_total or 0.0) >= 10000.0 and float(paid_amount or 0.0) <= 0.0:
                    risk = 'high_deposit_required'
            reasons.append(f'Zone COD retour ratio {zone_rate:.1f}%')
        elif zone_sample_ok and zone_rate >= 25.0:
            reasons.append(f'Zone retour watch ({zone_rate:.1f}%)')

        if not reasons:
            reasons.append('Clean COD delivery history')

        return {
            'customer_total': p_tot,
            'customer_delivered': p_stats['delivered'],
            'customer_retours': p_ret,
            'customer_rate_pct': p_rate,
            'zone_retour_rate_pct': zone_rate,
            'risk_level': risk,
            'reason': '; '.join(reasons),
        }


class ResPartnerCodRisk(models.Model):
    """PRO-08 customer COD retour count & risk level strictly within partner owning company."""

    _inherit = 'res.partner'

    alter3d_cod_total_count = fields.Integer(string='COD Completed/Returned', compute='_compute_cod_risk')
    alter3d_cod_delivered_count = fields.Integer(string='COD Delivered', compute='_compute_cod_risk')
    alter3d_cod_retour_count = fields.Integer(string='COD Retours Count', compute='_compute_cod_risk')
    alter3d_cod_retour_rate_pct = fields.Float(string='COD Retour Rate (%)', digits=(5, 2), compute='_compute_cod_risk')
    alter3d_cod_risk_level = fields.Selection(
        selection=COD_RISK_SELECTION,
        string='Fake-COD Risk Level (PRO-08)',
        compute='_compute_cod_risk',
    )

    def _compute_cod_risk(self):
        scorer = self.env['alter3d.cod.risk.scorer']
        for partner in self:
            if not partner.company_id or partner.alter3d_partner_role != 'customer':
                partner.alter3d_cod_total_count = 0
                partner.alter3d_cod_delivered_count = 0
                partner.alter3d_cod_retour_count = 0
                partner.alter3d_cod_retour_rate_pct = 0.0
                partner.alter3d_cod_risk_level = 'low'
                continue
            res = scorer.score_cod_risk(partner.company_id.id, partner.id)
            partner.alter3d_cod_total_count = res['customer_total']
            partner.alter3d_cod_delivered_count = res['customer_delivered']
            partner.alter3d_cod_retour_count = res['customer_retours']
            partner.alter3d_cod_retour_rate_pct = res['customer_rate_pct']
            partner.alter3d_cod_risk_level = res['risk_level']


class SaleOrderCodRisk(models.Model):
    """PRO-08 order Fake-COD / Retour risk scoring and Owner/Manager verification release."""

    _inherit = 'sale.order'

    alter3d_cod_retour_count = fields.Integer(string='Customer COD Retours', compute='_compute_order_cod_risk')
    alter3d_zone_cod_retour_rate_pct = fields.Float(
        string='Wilaya/Commune COD Retour Rate (%)', digits=(5, 2), compute='_compute_order_cod_risk',
    )
    alter3d_cod_risk_level = fields.Selection(
        selection=COD_RISK_SELECTION,
        string='Fake-COD Risk Level (PRO-08)',
        compute='_compute_order_cod_risk',
    )
    alter3d_cod_risk_reason = fields.Char(string='COD Risk Rationale', compute='_compute_order_cod_risk')
    alter3d_cod_risk_override_by = fields.Many2one(
        'res.users', string='COD Risk Released By', readonly=True, copy=False, ondelete='restrict',
    )
    alter3d_cod_risk_override_at = fields.Datetime(string='COD Risk Released At', readonly=True, copy=False)
    alter3d_cod_risk_override_reason = fields.Char(string='COD Risk Release Reason', readonly=True, copy=False)

    @api.depends(
        'partner_id',
        'company_id',
        'alter3d_wilaya_id',
        'alter3d_commune_id',
        'amount_total',
        'alter3d_paid_amount',
    )
    def _compute_order_cod_risk(self):
        scorer = self.env['alter3d.cod.risk.scorer']
        for order in self:
            if not order.company_id or not order.partner_id:
                order.alter3d_cod_retour_count = 0
                order.alter3d_zone_cod_retour_rate_pct = 0.0
                order.alter3d_cod_risk_level = 'low'
                order.alter3d_cod_risk_reason = ''
                continue
            res = scorer.score_cod_risk(
                order.company_id.id,
                order.partner_id.id,
                wilaya_id=order.alter3d_wilaya_id.id if order.alter3d_wilaya_id else False,
                commune_id=order.alter3d_commune_id.id if order.alter3d_commune_id else False,
                amount_total=order.amount_total,
                paid_amount=order.alter3d_paid_amount,
            )
            order.alter3d_cod_retour_count = res['customer_retours']
            order.alter3d_zone_cod_retour_rate_pct = res['zone_retour_rate_pct']
            order.alter3d_cod_risk_level = res['risk_level']
            order.alter3d_cod_risk_reason = res['reason']

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            for vals in vals_list:
                if _ORDER_COD_GUARDED_FIELDS & set(vals):
                    raise AccessError(_('RC-2: COD risk release metadata cannot be forged on order creation.'))
        return super().create(vals_list)

    @api.private
    def _write_cod_risk_override(self, vals, _token=None):
        if _token is not _COD_RISK_TOKEN:
            raise AccessError(_('RC-2: Unauthorized COD risk release mutation refused.'))
        return super(SaleOrderCodRisk, self.sudo()).write(vals)

    def write(self, vals):
        if _ORDER_COD_GUARDED_FIELDS & set(vals):
            raise AccessError(_('RC-2: Direct modification of COD risk release metadata is forbidden.'))
        return super().write(vals)

    def action_score_cod_risk(self):
        """Re-evaluate PRO-08 COD risk for the order."""
        if not self.env.su:
            allowed_cids = set(self.env.companies.ids) & set(self.env.user.company_ids.ids)
            if any(o.company_id.id not in allowed_cids for o in self):
                raise AccessError(_('Cross-company COD risk scoring is forbidden.'))
        self.invalidate_recordset([
            'alter3d_cod_retour_count',
            'alter3d_zone_cod_retour_rate_pct',
            'alter3d_cod_risk_level',
            'alter3d_cod_risk_reason',
        ])
        self._compute_order_cod_risk()
        return {
            'order_id': self.id,
            'risk_level': self.alter3d_cod_risk_level,
            'retour_count': self.alter3d_cod_retour_count,
            'zone_rate_pct': self.alter3d_zone_cod_retour_rate_pct,
            'reason': self.alter3d_cod_risk_reason,
        } if len(self) == 1 else True

    def action_release_cod_risk_hold(self, reason=None):
        """PRO-08: Owner/Manager 1-click phone-confirmed release for a high-risk COD order."""
        user = self.env.user
        if not self.env.su and not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        ):
            raise AccessError(_('PRO-08: Only Operational Owners or Managers can release a high-risk COD hold.'))
        for order in self:
            if not self.env.su and order.company_id.id not in self.env.companies.ids:
                raise AccessError(_('Cross-company COD risk release is forbidden.'))
            clean_reason = (reason or 'Customer phone-confirmed by Owner/Manager (PRO-08)').strip()
            order._write_cod_risk_override(
                {
                    'alter3d_cod_risk_override_by': self.env.uid,
                    'alter3d_cod_risk_override_at': fields.Datetime.now(),
                    'alter3d_cod_risk_override_reason': clean_reason,
                },
                _token=_COD_RISK_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=order.company_id,
                event_code='PRO08_COD_RISK_RELEASED',
                summary=f'PRO-08 COD hold released on order {order.name}',
                res_model=order._name,
                res_id=order.id,
                details={'order': order.name, 'reason': clean_reason},
            )
        return True


class Alter3dShipmentCodRiskGuard(models.Model):
    """PRO-08: Block booking unverified high-risk COD shipments lacking deposit or Owner/Manager release."""

    _inherit = 'alter3d.shipment'

    alter3d_cod_risk_level = fields.Selection(
        selection=COD_RISK_SELECTION,
        string='Fake-COD Risk (PRO-08)',
        compute='_compute_shipment_cod_risk',
    )
    alter3d_cod_risk_reason = fields.Char(string='COD Risk Note', compute='_compute_shipment_cod_risk')

    @api.depends('company_id', 'partner_id', 'wilaya_id', 'commune_id', 'cod_expected_dzd', 'sale_order_id')
    def _compute_shipment_cod_risk(self):
        scorer = self.env['alter3d.cod.risk.scorer']
        for shp in self:
            if not shp.company_id or not shp.partner_id:
                shp.alter3d_cod_risk_level = 'low'
                shp.alter3d_cod_risk_reason = ''
                continue
            paid = float(shp.sale_order_id.sudo().alter3d_paid_amount or 0.0) if shp.sale_order_id else 0.0
            res = scorer.score_cod_risk(
                shp.company_id.id,
                shp.partner_id.id,
                wilaya_id=shp.wilaya_id.id if shp.wilaya_id else False,
                commune_id=shp.commune_id.id if shp.commune_id else False,
                amount_total=shp.cod_expected_dzd,
                paid_amount=paid,
            )
            shp.alter3d_cod_risk_level = res['risk_level']
            shp.alter3d_cod_risk_reason = res['reason']

    @api.private
    def _validate_ready_for_booking(self):
        super()._validate_ready_for_booking()
        scorer = self.env['alter3d.cod.risk.scorer']
        for rec in self:
            if not rec.is_cod:
                continue
            so = rec.sale_order_id.sudo() if rec.sale_order_id else False
            paid = float(so.alter3d_paid_amount or 0.0) if so else 0.0
            res = scorer.score_cod_risk(
                rec.company_id.id,
                rec.partner_id.id,
                wilaya_id=rec.wilaya_id.id if rec.wilaya_id else False,
                commune_id=rec.commune_id.id if rec.commune_id else False,
                amount_total=rec.cod_expected_dzd,
                paid_amount=paid,
            )
            if res['risk_level'] == 'high_deposit_required':
                has_deposit = bool(so and so.alter3d_paid_amount > 0.0)
                has_override = bool(so and so.alter3d_cod_risk_override_by)
                if not has_deposit and not has_override:
                    raise ValidationError(_(
                        'PRO-08 Fake-COD Hold: %(reason)s. Collect a verified deposit or '
                        'request Owner/Manager COD risk release before booking COD shipment.'
                    ) % {'reason': res['reason']})
