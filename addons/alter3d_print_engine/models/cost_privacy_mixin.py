from odoo import SUPERUSER_ID, _, api, models
from odoo.exceptions import AccessError


class Alter3dWorkshopCompanyGuardMixin(models.AbstractModel):
    """RC-1 / RC-5 pre-mutation company grant guard so refused writes never touch PostgreSQL."""

    _name = 'alter3d.workshop.company.guard.mixin'
    _description = 'ALTER3D Pre-Mutation Company Access Guard Mixin'

    @api.model
    @api.private
    def _alter3d_allowed_company_ids_set(self):
        return set(self.env.companies.ids) & set(self.env.user.sudo().company_ids.ids)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and self.env.uid != SUPERUSER_ID and 'company_id' in self._fields:
            allowed = self._alter3d_allowed_company_ids_set()
            cfield = self._fields['company_id']
            for vals in vals_list:
                cid = vals.get('company_id')
                if not cid and not cfield.related and not cfield.compute:
                    cid = self.env.company.id
                if cid and int(cid) not in allowed:
                    raise AccessError(_('Cross-company record creation is forbidden.'))
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su and self.env.uid != SUPERUSER_ID and 'company_id' in self._fields:
            allowed = self._alter3d_allowed_company_ids_set()
            if 'company_id' in vals and vals['company_id'] and int(vals['company_id']) not in allowed:
                raise AccessError(_('Cross-company company_id reassignment is forbidden.'))
            for rec in self.sudo():
                if rec.company_id and rec.company_id.id not in allowed:
                    raise AccessError(_('Cross-company record modification is forbidden.'))
        return super().write(vals)

    def copy(self, default=None):
        if not self.env.su and self.env.uid != SUPERUSER_ID and 'company_id' in self._fields:
            allowed = self._alter3d_allowed_company_ids_set()
            for rec in self.sudo():
                if rec.company_id and rec.company_id.id not in allowed:
                    raise AccessError(_('Cross-company record duplication is forbidden.'))
            if default and default.get('company_id') and int(default['company_id']) not in allowed:
                raise AccessError(_('Cross-company record duplication is forbidden.'))
        return super().copy(default=default)

    @api.private
    def _alter3d_assert_unlink_company(self):
        if not self.env.su and self.env.uid != SUPERUSER_ID and 'company_id' in self._fields:
            allowed = self._alter3d_allowed_company_ids_set()
            for rec in self.sudo():
                if rec.company_id and rec.company_id.id not in allowed:
                    raise AccessError(_('Cross-company record deletion is forbidden.'))

    def unlink(self):
        self._alter3d_assert_unlink_company()
        return super().unlink()


COST_VIEWER_GROUPS = (
    'alter3d_security.group_alter3d_owner',
    'alter3d_security.group_alter3d_finance',
    'alter3d_security.group_alter3d_manager',
)


class Alter3dCostPrivacyMixin(models.AbstractModel):
    """B-01 / B-04 / BD-10a / PK-EG-03 server-side cost & margin hiding mixin."""

    _name = 'alter3d.cost.privacy.mixin'
    _description = 'ALTER3D Server-Side Cost and Margin Privacy Mixin'

    _alter3d_cost_fields = frozenset()

    @api.model
    @api.private
    def _alter3d_can_read_costs(self):
        """Allow internal cost/margin visibility strictly to su, Owner, Finance, or Manager."""
        if self.env.su:
            return True
        user = self.env.user
        if not user or not user.active:
            return False
        return any(user.has_group(grp) for grp in COST_VIEWER_GROUPS)

    @api.model
    @api.private
    def _alter3d_extract_field_root(self, spec):
        if not spec or not isinstance(spec, str):
            return ''
        return spec.split(':', 1)[0].split('.', 1)[0].strip()

    @api.model
    @api.private
    def _alter3d_check_domain_no_cost_fields(self, domain):
        if not domain or not self._alter3d_cost_fields or self._alter3d_can_read_costs():
            return
        cost_set = self._alter3d_cost_fields
        if hasattr(domain, 'iter_conditions'):
            for cond in domain.iter_conditions():
                if self._alter3d_extract_field_root(getattr(cond, 'field_expr', '')) in cost_set:
                    raise AccessError(_(
                        'Access denied: filtering or searching by internal cost/margin fields is forbidden.'
                    ))
            return
        stack = list(domain) if isinstance(domain, (list, tuple)) else [domain]
        while stack:
            item = stack.pop()
            if hasattr(item, 'iter_conditions'):
                for cond in item.iter_conditions():
                    if self._alter3d_extract_field_root(getattr(cond, 'field_expr', '')) in cost_set:
                        raise AccessError(_(
                            'Access denied: filtering or searching by internal cost/margin fields is forbidden.'
                        ))
            elif isinstance(item, (list, tuple)):
                if len(item) >= 3 and isinstance(item[0], str):
                    root = self._alter3d_extract_field_root(item[0])
                    if root in cost_set:
                        raise AccessError(_(
                            'Access denied: filtering or searching by internal cost/margin fields is forbidden.'
                        ))
                else:
                    stack.extend(item)

    @api.model
    @api.private
    def _alter3d_check_group_specs_no_costs(self, domain=(), groupby=(), aggregates=(), having=(), order=None):
        cost_set = self._alter3d_cost_fields
        if not cost_set or self._alter3d_can_read_costs():
            return
        self._alter3d_check_domain_no_cost_fields(domain)
        if order and isinstance(order, str):
            for part in order.split(','):
                col = self._alter3d_extract_field_root(part.strip().split(' ', 1)[0])
                if col in cost_set:
                    raise AccessError(_(
                        'Access denied: ordering by internal cost/margin fields is forbidden.'
                    ))
        for gb in (groupby or ()):
            if self._alter3d_extract_field_root(gb) in cost_set:
                raise AccessError(_(
                    'Access denied: grouping by internal cost/margin fields is forbidden.'
                ))
        for agg in (aggregates or ()):
            if self._alter3d_extract_field_root(agg) in cost_set:
                raise AccessError(_(
                    'Access denied: aggregating internal cost/margin fields is forbidden.'
                ))
        if having:
            if hasattr(having, 'iter_conditions'):
                for cond in having.iter_conditions():
                    if self._alter3d_extract_field_root(getattr(cond, 'field_expr', '')) in cost_set:
                        raise AccessError(_(
                            'Access denied: filtering aggregates on internal cost/margin fields is forbidden.'
                        ))
            else:
                for hv in (having if isinstance(having, (list, tuple)) else [having]):
                    if isinstance(hv, (list, tuple)) and len(hv) >= 1 and isinstance(hv[0], str):
                        if self._alter3d_extract_field_root(hv[0]) in cost_set:
                            raise AccessError(_(
                                'Access denied: filtering aggregates on internal cost/margin fields is forbidden.'
                            ))

    @api.model
    def _has_field_access(self, field, operation):
        if field.name in self._alter3d_cost_fields and not self._alter3d_can_read_costs():
            return False
        return super()._has_field_access(field, operation)

    @api.model
    def fields_get(self, allfields=None, attributes=None):
        res = super().fields_get(allfields=allfields, attributes=attributes)
        if self._alter3d_cost_fields and not self._alter3d_can_read_costs():
            for fname in self._alter3d_cost_fields:
                res.pop(fname, None)
        return res

    def _read_format(self, fnames, load='_classic_read'):
        cost_set = self._alter3d_cost_fields
        if cost_set and not self._alter3d_can_read_costs():
            if any(f in cost_set for f in (fnames or ())):
                raise AccessError(_(
                    'Access denied: internal cost and margin fields are restricted for your role.'
                ))
        return super()._read_format(fnames, load=load)

    def read(self, fields=None, load='_classic_read'):
        cost_set = self._alter3d_cost_fields
        if cost_set and not self._alter3d_can_read_costs():
            if fields is not None:
                requested_costs = [f for f in fields if f in cost_set]
                if requested_costs:
                    raise AccessError(_(
                        'Access denied: internal cost and margin fields are restricted for your role.'
                    ))
            else:
                fields = [
                    fname for fname, fld in self._fields.items()
                    if fname not in cost_set and self._has_field_access(fld, 'read')
                ]
        return super().read(fields=fields, load=load)

    def export_data(self, fields_to_export):
        cost_set = self._alter3d_cost_fields
        if cost_set and not self._alter3d_can_read_costs():
            for spec in (fields_to_export or ()):
                root = self._alter3d_extract_field_root(str(spec).split('/', 1)[0])
                if root in cost_set:
                    raise AccessError(_(
                        'Access denied: exporting internal cost/margin fields is forbidden.'
                    ))
        return super().export_data(fields_to_export)

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None, *, active_test=True, bypass_access=False):
        if not bypass_access and self._alter3d_cost_fields and not self._alter3d_can_read_costs():
            self._alter3d_check_domain_no_cost_fields(domain)
            if order and isinstance(order, str):
                for part in order.split(','):
                    col = self._alter3d_extract_field_root(part.strip().split(' ', 1)[0])
                    if col in self._alter3d_cost_fields:
                        raise AccessError(_(
                            'Access denied: ordering by internal cost/margin fields is forbidden.'
                        ))
        return super()._search(
            domain,
            offset=offset,
            limit=limit,
            order=order,
            active_test=active_test,
            bypass_access=bypass_access,
        )

    @api.model
    def _read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        self._alter3d_check_group_specs_no_costs(
            domain=domain,
            groupby=groupby,
            aggregates=aggregates,
            having=having,
            order=order,
        )
        return super()._read_group(
            domain,
            groupby=groupby,
            aggregates=aggregates,
            having=having,
            offset=offset,
            limit=limit,
            order=order,
        )

    @api.model
    def formatted_read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        self._alter3d_check_group_specs_no_costs(
            domain=domain,
            groupby=groupby,
            aggregates=aggregates,
            having=having,
            order=order,
        )
        return super().formatted_read_group(
            domain,
            groupby=groupby,
            aggregates=aggregates,
            having=having,
            offset=offset,
            limit=limit,
            order=order,
        )

    @api.model
    def formatted_read_grouping_sets(
        self, domain, grouping_sets=(), aggregates=(), *, having=(), offset=0, limit=None, order=None
    ):
        flat_gb = [spec for gs in (grouping_sets or ()) for spec in gs]
        self._alter3d_check_group_specs_no_costs(
            domain=domain,
            groupby=flat_gb,
            aggregates=aggregates,
            having=having,
            order=order,
        )
        return super().formatted_read_grouping_sets(
            domain,
            grouping_sets=grouping_sets,
            aggregates=aggregates,
            having=having,
            offset=offset,
            limit=limit,
            order=order,
        )
