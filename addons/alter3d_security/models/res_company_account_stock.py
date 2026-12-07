from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class AccountAccount(models.Model):
    """P1-01 / B-02a: Enforce strictly one owning company per GL account."""

    _inherit = 'account.account'

    @api.constrains('company_ids')
    def _check_alter3d_single_company(self):
        for account in self.sudo():
            if len(account.company_ids) != 1:
                raise ValidationError(_(
                    'ALTER3D isolation (B-02a): every GL account must belong to exactly one owning company.'
                ))


class StockWarehouse(models.Model):
    """P1-01 / R2-A-003: Enforce owning company consistency across warehouse locations."""

    _inherit = 'stock.warehouse'

    @api.constrains(
        'company_id',
        'view_location_id',
        'lot_stock_id',
        'wh_input_stock_loc_id',
        'wh_qc_stock_loc_id',
        'wh_output_stock_loc_id',
        'wh_pack_stock_loc_id',
    )
    def _check_alter3d_warehouse_isolation(self):
        loc_fields = (
            'view_location_id',
            'lot_stock_id',
            'wh_input_stock_loc_id',
            'wh_qc_stock_loc_id',
            'wh_output_stock_loc_id',
            'wh_pack_stock_loc_id',
        )
        for warehouse in self.sudo():
            if not warehouse.company_id:
                raise ValidationError(_(
                    'ALTER3D isolation: every warehouse must belong to an owning company.'
                ))
            for fname in loc_fields:
                loc = warehouse[fname]
                if not loc:
                    continue
                if not loc.company_id or loc.company_id.id != warehouse.company_id.id:
                    raise ValidationError(_(
                        'ALTER3D isolation (R2-A-003): warehouse location %(field)s must belong to the same owning company.'
                    ) % {'field': fname})


class StockLocation(models.Model):
    """P1-01 / R2-A-003: Require company_id on internal/company locations and guard parent links."""

    _inherit = 'stock.location'

    @api.constrains('company_id', 'usage', 'location_id')
    def _check_alter3d_location_isolation(self):
        company_required_usages = {'internal', 'view', 'inventory', 'production'}
        for location in self.sudo():
            if location.usage in company_required_usages and not location.company_id:
                raise ValidationError(_(
                    'ALTER3D isolation (R2-A-003): internal and company-owned stock locations require an owning company.'
                ))
            parent = location.location_id
            if parent:
                if location.company_id:
                    if not parent.company_id or parent.company_id.id != location.company_id.id:
                        raise ValidationError(_(
                            'ALTER3D isolation (R2-A-003): parent location must belong to the same owning company.'
                        ))
                elif parent.company_id:
                    raise ValidationError(_(
                        'ALTER3D isolation (R2-A-003): shared location cannot have a company-owned parent location.'
                    ))


class ResCompany(models.Model):
    """P1-02: Guard company user_ids assignment to Primary Security Admin / bootstrap admin."""

    _inherit = 'res.company'

    alter3d_audit_seq = fields.Integer(
        string='ALTER3D Audit Sequence Counter',
        default=0,
        readonly=True,
        copy=False,
    )

    def write(self, vals):
        if 'user_ids' in vals:
            self.env['alter3d.security.settings']._assert_security_admin(
                'modifying company user grants'
            )
        res = super().write(vals)
        if 'user_ids' in vals and self.ids:
            self.env['ir.model.access'].call_cache_clearing_methods()
            self.env.registry.clear_cache()
            if self.env.registry.ready:
                audit_model = self.env['alter3d.audit.log']
                for company in self.sudo():
                    audit_model.log_event(
                        company=company,
                        event_code='COMPANY_USER_GRANTS_CHANGED',
                        summary='Company user membership updated',
                        res_model='res.company',
                        res_id=company.id,
                        details={'company_id': company.id},
                    )
        return res
