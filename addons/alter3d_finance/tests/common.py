from odoo import Command
from odoo.tests.common import TransactionCase

ALTER3D_GROUPS = (
    'owner', 'manager', 'sales', 'finance', 'warehouse', 'purchasing', 'reporting', 'production',
)


class Alter3dFinanceCommon(TransactionCase):
    """Shared fixtures: two synthetic companies with the Algerian chart, role users, partners and products."""

    @classmethod
    def _make_user(cls, key, login, companies, group_keys):
        groups = [cls.env.ref('alter3d_security.group_alter3d_%s' % g).id for g in group_keys]
        user = cls.env['res.users'].create({
            'name': 'P34 %s' % key,
            'login': login,
            'email': '%s@synthetic.alter3d.local' % login,
            'company_id': companies[0].id,
            'company_ids': [Command.set([c.id for c in companies])],
            'group_ids': [Command.set(groups)],
        })
        return user

    @classmethod
    def _prepare_company(cls, company):
        chart = cls.env['account.chart.template'].with_company(company)
        if not company.chart_template:
            chart.try_loading('dz', company=company, install_demo=False)
        company._alter3d_apply_scf_fixups()
        company._alter3d_ensure_custody_journals()
        company._alter3d_apply_fiscal_defaults()
        # Deterministic outstanding accounts so native payments can post in every custody journal.
        outstanding = cls.env['account.account'].with_company(company).create({
            'name': 'Synthetic Outstanding',
            'code': '519%s' % company.id,
            'account_type': 'asset_current',
            'company_ids': [Command.set([company.id])],
        })
        journals = cls.env['account.journal'].search([
            ('company_id', '=', company.id), ('type', 'in', ('bank', 'cash')),
        ])
        for line in journals.inbound_payment_method_line_ids | journals.outbound_payment_method_line_ids:
            line.payment_account_id = outstanding

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.company_b = cls.env.ref('alter3d_core.company_alter_candle_synthetic')
        cls.company_c = cls.env['res.company'].create({
            'name': 'P34 Third Synthetic Co',
            'currency_id': cls.env.ref('base.DZD').id,
            'country_id': cls.env.ref('base.dz').id,
        })
        for company in (cls.company_a, cls.company_b):
            cls._prepare_company(company)

        cls.owner_dual = cls._make_user('owner dual', 'p34_owner_dual', cls.company_a | cls.company_b, ['owner'])
        cls.owner_a = cls._make_user('owner a', 'p34_owner_a', cls.company_a, ['owner'])
        cls.finance_a = cls._make_user('finance a', 'p34_finance_a', cls.company_a, ['finance'])
        cls.finance_b = cls._make_user('finance b', 'p34_finance_b', cls.company_b, ['finance'])
        cls.finance_dual = cls._make_user('finance dual', 'p34_finance_dual', cls.company_a | cls.company_b, ['finance'])
        cls.finance_c = cls._make_user('finance c', 'p34_finance_c', cls.company_c, ['finance'])
        cls.manager_a = cls._make_user('manager a', 'p34_manager_a', cls.company_a, ['manager'])
        cls.sales_a = cls._make_user('sales a', 'p34_sales_a', cls.company_a, ['sales'])
        cls.sales_b = cls._make_user('sales b', 'p34_sales_b', cls.company_b, ['sales'])
        cls.sales_dual = cls._make_user('sales dual', 'p34_sales_dual', cls.company_a | cls.company_b, ['sales'])
        cls.sales_c = cls._make_user('sales c', 'p34_sales_c', cls.company_c, ['sales'])
        cls.purchasing_a = cls._make_user('purchasing a', 'p34_purchasing_a', cls.company_a, ['purchasing'])
        cls.warehouse_a = cls._make_user('warehouse a', 'p34_warehouse_a', cls.company_a, ['warehouse'])

    # ------------------------------------------------------------------
    # Fixture helpers
    # ------------------------------------------------------------------
    def _customer(self, company, name='P34 Customer', **extra):
        vals = {
            'name': name,
            'company_id': company.id,
            'alter3d_partner_role': 'customer',
        }
        vals.update(extra)
        return self.env['res.partner'].with_company(company).create(vals)

    def _supplier(self, company, name='P34 Supplier'):
        return self.env['res.partner'].with_company(company).create({
            'name': name,
            'company_id': company.id,
            'alter3d_partner_role': 'supplier',
        })

    def _service(self, company, name='P34 Service', price=5000.0, floor=0.0, cost=0.0):
        return self.env['product.product'].with_company(company).create({
            'name': name,
            'type': 'service',
            'company_id': company.id,
            'list_price': price,
            'standard_price': cost,
            'alter3d_min_sale_price_dzd': floor,
            'taxes_id': [Command.clear()],
            'supplier_taxes_id': [Command.clear()],
        })

    def _env_for(self, user, *companies):
        companies = companies or user.company_ids
        return self.env(user=user.id, context=dict(self.env.context, allowed_company_ids=[c.id for c in companies]))

    def _account(self, company, xmlid):
        return company._alter3d_chart_ref(xmlid)
