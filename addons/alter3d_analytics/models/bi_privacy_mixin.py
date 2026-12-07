from odoo import _, api, models
from odoo.exceptions import AccessError
from odoo.fields import Domain


FINANCIAL_BI_GROUPS = (
    'alter3d_security.group_alter3d_owner',
    'alter3d_security.group_alter3d_finance',
)

FINANCIAL_BI_GROUPS_CSV = ','.join(FINANCIAL_BI_GROUPS) + ',alter3d_analytics.group_alter3d_bi_financial'


class Alter3dBiFinancialPrivacyMixin(models.AbstractModel):
    """P15-03: Strict server-side hiding of Financial / Margin / Cash BI across all ORM & RPC paths."""

    _name = 'alter3d.bi.financial.privacy.mixin'
    _description = 'ALTER3D Financial BI Server-Side Privacy Mixin'

    _alter3d_financial_fields = frozenset()

    @api.model
    @api.private
    def _alter3d_can_read_financial_bi(self):
        """Allow Financial & Consolidated BI strictly to env.su, Operational Owners, or Finance."""
        if self.env.su:
            return True
        user = self.env.user
        if not user or not user.active:
            return False
        return any(user.has_group(grp) for grp in FINANCIAL_BI_GROUPS)

    @api.model
    @api.private
    def _alter3d_bi_extract_roots(self, expr):
        if not isinstance(expr, str):
            return []
        clean = expr.strip()
        if not clean or clean == '__count':
            return []
        return [part.split(':')[0].strip() for part in clean.split('.') if part.split(':')[0].strip()]

    @api.model
    @api.private
    def _alter3d_check_no_financial_specs(self, domain=(), groupby=(), aggregates=(), having=(), order=None):
        if not self._alter3d_financial_fields or self._alter3d_can_read_financial_bi():
            return
        protected = self._alter3d_financial_fields
        tokens = []

        for spec in (groupby or ()):
            tokens.extend(self._alter3d_bi_extract_roots(spec))
        for spec in (aggregates or ()):
            tokens.extend(self._alter3d_bi_extract_roots(spec))
        if order:
            for part in str(order).split(','):
                col = part.strip().split()[0] if part.strip() else ''
                tokens.extend(self._alter3d_bi_extract_roots(col))

        for dom in (domain, having):
            if not dom:
                continue
            try:
                for cond in Domain(dom).iter_conditions():
                    tokens.extend(self._alter3d_bi_extract_roots(cond.field_expr))
            except Exception:
                stack = list(dom) if isinstance(dom, (list, tuple)) else []
                while stack:
                    item = stack.pop()
                    if isinstance(item, (list, tuple)):
                        if len(item) >= 3 and isinstance(item[0], str):
                            tokens.extend(self._alter3d_bi_extract_roots(item[0]))
                        else:
                            stack.extend(item)

        for tok in tokens:
            if tok in protected:
                raise AccessError(_(
                    'P15-03 Access Denied: Your role cannot query, filter, or group financial BI metric "%s".'
                ) % tok)

    @api.model
    def _has_field_access(self, field, operation):
        if field.name in self._alter3d_financial_fields and not self._alter3d_can_read_financial_bi():
            return False
        return super()._has_field_access(field, operation)

    @api.model
    def fields_get(self, allfields=None, attributes=None):
        res = super().fields_get(allfields=allfields, attributes=attributes)
        if self._alter3d_financial_fields and not self._alter3d_can_read_financial_bi():
            for fname in self._alter3d_financial_fields:
                res.pop(fname, None)
        return res

    def _read_format(self, fnames, load='_classic_read'):
        fin_set = self._alter3d_financial_fields
        if fin_set and not self._alter3d_can_read_financial_bi():
            bad = [f for f in (fnames or ()) if f in fin_set]
            if bad:
                raise AccessError(_(
                    'P15-03 Access Denied: Financial, custody cash, and margin KPIs are restricted to Owner and Finance.'
                ))
        return super()._read_format(fnames, load=load)

    def read(self, fields=None, load='_classic_read'):
        fin_set = self._alter3d_financial_fields
        if fin_set and not self._alter3d_can_read_financial_bi():
            if fields is not None:
                bad = [f for f in fields if f in fin_set]
                if bad:
                    raise AccessError(_(
                        'P15-03 Access Denied: Financial, custody cash, and margin KPIs are restricted to Owner and Finance.'
                    ))
            else:
                fields = [
                    fname for fname, fld in self._fields.items()
                    if fname not in fin_set and self._has_field_access(fld, 'read')
                ]
        return super().read(fields=fields, load=load)

    def export_data(self, fields_to_export):
        fin_set = self._alter3d_financial_fields
        if fin_set and not self._alter3d_can_read_financial_bi():
            for spec in (fields_to_export or ()):
                base = str(spec).split('/', 1)[0]
                for tok in self._alter3d_bi_extract_roots(base):
                    if tok in fin_set:
                        raise AccessError(_(
                            'P15-03 Access Denied: Exporting financial BI metric "%s" is forbidden.'
                        ) % tok)
        return super().export_data(fields_to_export)

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None, *, active_test=True, bypass_access=False):
        if not bypass_access:
            self._alter3d_check_no_financial_specs(domain=domain, order=order)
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
        self._alter3d_check_no_financial_specs(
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
        self._alter3d_check_no_financial_specs(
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
        self._alter3d_check_no_financial_specs(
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
