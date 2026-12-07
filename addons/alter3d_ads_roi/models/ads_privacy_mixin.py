from odoo import SUPERUSER_ID, _, api, models
from odoo.exceptions import AccessError
from odoo.fields import Domain


ADS_FINANCE_GROUPS = (
    'alter3d_security.group_alter3d_owner',
    'alter3d_security.group_alter3d_finance',
)

ADS_FINANCE_GROUPS_CSV = ','.join(ADS_FINANCE_GROUPS)


class Alter3dAdsFinancialPrivacyMixin(models.AbstractModel):
    """PRO-09 / ADS-FX-01: Restrict ad-spend, parallel FX, CPA, ROAS & profit strictly to Owner & Finance."""

    _name = 'alter3d.ads.financial.privacy.mixin'
    _description = 'ALTER3D Ads Financial & Parallel-FX Server-Side Privacy Mixin'
    _inherit = ['alter3d.cost.privacy.mixin']

    _alter3d_cost_fields = frozenset()

    @api.model
    @api.private
    def _alter3d_can_read_costs(self):
        """Override cost privacy to exclude Manager/Sales/Operator/Technician — strictly Owner & Finance only."""
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if not user or not user.active:
            return False
        return any(user.has_group(grp) for grp in ADS_FINANCE_GROUPS)

    @api.model
    @api.private
    def _assert_ads_finance_editor(self, company_id=None):
        """Enforce Owner or Finance company-scoped write authority before any DB mutation."""
        if not self.env.registry.ready or self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if not user or not user.active:
            raise AccessError(_('ADS-FX-01: Active authenticated Owner or Finance user required.'))
        if not any(user.has_group(grp) for grp in ADS_FINANCE_GROUPS):
            raise AccessError(_(
                'ADS-FX-01: Parallel-market FX rates, ad spend, and ROAS records are restricted strictly to Operational Owners and Finance.'
            ))
        target_cid = int(company_id) if company_id else self.env.company.id
        if target_cid not in user.sudo().company_ids.ids or target_cid not in self.env.companies.ids:
            raise AccessError(_('ADS-FX-01: User is not granted access to the owning company.'))
        return True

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
                        'ADS-FX-01: Filtering or searching on protected ad-spend and ROAS fields is forbidden.'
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
                    'ADS-FX-01: Ad-spend, parallel FX, and margin fields are restricted strictly to Owner and Finance.'
                ))
        return super()._read_format(fnames, load=load)

    def export_data(self, fields_to_export):
        if self._alter3d_cost_fields and not self._alter3d_can_read_costs():
            for spec in (fields_to_export or ()):
                root = self._alter3d_extract_field_root(str(spec).split('/', 1)[0])
                if root in self._alter3d_cost_fields:
                    raise AccessError(_('ADS-FX-01: Exporting protected ad-spend or margin fields is forbidden.'))
        return super().export_data(fields_to_export)

    @api.model
    def formatted_read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        if self._alter3d_cost_fields and not self._alter3d_can_read_costs():
            self._alter3d_check_domain_no_cost_fields(domain)
            for spec in tuple(groupby or ()) + tuple(aggregates or ()):
                if self._alter3d_extract_field_root(spec) in self._alter3d_cost_fields:
                    raise AccessError(_('ADS-FX-01: Grouping or aggregating ad-spend/margin fields is forbidden.'))
        return super().formatted_read_group(
            domain, groupby=groupby, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.model
    def formatted_read_grouping_sets(
        self, domain, grouping_sets=(), aggregates=(), *, having=(), offset=0, limit=None, order=None
    ):
        if self._alter3d_cost_fields and not self._alter3d_can_read_costs():
            flat_gb = [spec for gs in (grouping_sets or ()) for spec in gs]
            self._alter3d_check_domain_no_cost_fields(domain)
            for spec in tuple(flat_gb) + tuple(aggregates or ()):
                if self._alter3d_extract_field_root(spec) in self._alter3d_cost_fields:
                    raise AccessError(_('ADS-FX-01: Grouping or aggregating ad-spend/margin fields is forbidden.'))
        return super().formatted_read_grouping_sets(
            domain, grouping_sets=grouping_sets, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            cid = vals.get('company_id') or self.env.company.id
            self._assert_ads_finance_editor(cid)
        return super().create(vals_list)

    def write(self, vals):
        for rec in self.sudo():
            cid = vals.get('company_id') or rec.company_id.id
            self._assert_ads_finance_editor(cid)
        return super().write(vals)

    def copy(self, default=None):
        for rec in self.sudo():
            cid = (default or {}).get('company_id') or rec.company_id.id
            self._assert_ads_finance_editor(cid)
        return super().copy(default=default)

    def unlink(self):
        for rec in self.sudo():
            self._assert_ads_finance_editor(rec.company_id.id)
        return super().unlink()
