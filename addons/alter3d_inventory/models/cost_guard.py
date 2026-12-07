from odoo import SUPERUSER_ID, _, api, models
from odoo.exceptions import AccessError
from odoo.fields import Domain


_PROCUREMENT_INTERNAL_TOKEN = object()

_GLOBAL_COST_FIELD_NAMES = frozenset({
    'standard_price',
    'avg_cost',
    'total_value',
    'cost_method',
    'valuation',
    'cost_currency_id',
    'seller_ids',
    'value',
    'price_unit',
    'price',
    'price_discounted',
    'value_justification',
})


class Alter3dCostGuardMixin(models.AbstractModel):
    """B-01 / B-04 / FD-5: Hide costs, supplier prices, and stock values across all ORM/RPC paths."""

    _name = 'alter3d.cost.guard.mixin'
    _description = 'ALTER3D Cost & Valuation Access Guard Mixin'

    _alter3d_cost_fields = frozenset()

    @api.model
    @api.private
    def _alter3d_can_view_costs(self):
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        if not self.env.registry.ready:
            return True
        if self.env.context.get('_alter3d_procurement_token') is _PROCUREMENT_INTERNAL_TOKEN:
            return True
        return self.env.user.has_group('alter3d_inventory.group_alter3d_cost_viewer')

    @api.model
    @api.private
    def _alter3d_extract_expr_parts(self, expr):
        if not isinstance(expr, str):
            return []
        clean = expr.strip()
        if not clean or clean == '__count':
            return []
        return [part.split(':')[0].strip() for part in clean.split('.') if part.split(':')[0].strip()]

    @api.model
    @api.private
    def _alter3d_check_cost_specs(self, domain=(), groupby=(), aggregates=(), having=(), order=None):
        if self._alter3d_can_view_costs():
            return
        protected = self._alter3d_cost_fields
        tokens = []

        for spec in (groupby or ()):
            tokens.extend(self._alter3d_extract_expr_parts(spec))
        for spec in (aggregates or ()):
            tokens.extend(self._alter3d_extract_expr_parts(spec))
        if order:
            for item in str(order).split(','):
                field_part = item.strip().split()[0] if item.strip() else ''
                tokens.extend(self._alter3d_extract_expr_parts(field_part))

        for dom in (domain, having):
            if not dom:
                continue
            try:
                for cond in Domain(dom).iter_conditions():
                    tokens.extend(self._alter3d_extract_expr_parts(cond.field_expr))
            except Exception:
                # Fallback recursive scan for raw domain tuples/lists
                stack = list(dom) if isinstance(dom, (list, tuple)) else []
                while stack:
                    item = stack.pop()
                    if isinstance(item, (list, tuple)):
                        if len(item) == 3 and isinstance(item[0], str):
                            tokens.extend(self._alter3d_extract_expr_parts(item[0]))
                        else:
                            stack.extend(item)

        for tok in tokens:
            if tok in protected or tok in _GLOBAL_COST_FIELD_NAMES:
                raise AccessError(_(
                    'B-01 / FD-5: Your role is not permitted to query cost, valuation, or margin field "%(field)s".'
                ) % {'field': tok})

    @api.model
    def _has_field_access(self, field, operation):
        if field.name in self._alter3d_cost_fields and not self._alter3d_can_view_costs():
            return False
        return super()._has_field_access(field, operation)

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None, *, active_test=True, bypass_access=False):
        if not bypass_access:
            self._alter3d_check_cost_specs(domain=domain, order=order)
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
        self._alter3d_check_cost_specs(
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
        self._alter3d_check_cost_specs(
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
        flat_groupby = [spec for gs in (grouping_sets or ()) for spec in gs]
        self._alter3d_check_cost_specs(
            domain=domain,
            groupby=flat_groupby,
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
