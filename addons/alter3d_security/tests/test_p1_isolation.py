from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase, tagged

from .common_rc import assert_two_company_isolation


@tagged('post_install', '-at_install')
class TestPhase1Isolation(TransactionCase):
    """P1-01: Strict single-company GL accounts, warehouses/locations, and global ir.rules."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.company_b = cls.env.ref('alter3d_core.company_alter_candle_synthetic')
        cls.company_c = cls.env['res.company'].create({
            'name': 'Isolation Third Synthetic Co',
            'currency_id': cls.env.ref('base.DZD').id,
            'country_id': cls.env.ref('base.dz').id,
        })

        cls.group_finance = cls.env.ref('alter3d_security.group_alter3d_finance')
        cls.group_warehouse = cls.env.ref('alter3d_security.group_alter3d_warehouse')

        Users = cls.env['res.users']
        cls.fin_a = Users.create({
            'name': 'Finance Co A',
            'login': 'p1_iso_fin_a',
            'email': 'p1.iso.fin.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_finance.id])],
        })
        cls.fin_b = Users.create({
            'name': 'Finance Co B',
            'login': 'p1_iso_fin_b',
            'email': 'p1.iso.fin.b@synthetic.alter3d.local',
            'company_id': cls.company_b.id,
            'company_ids': [Command.set([cls.company_b.id])],
            'group_ids': [Command.set([cls.group_finance.id])],
        })
        cls.fin_dual = Users.create({
            'name': 'Finance Dual',
            'login': 'p1_iso_fin_dual',
            'email': 'p1.iso.fin.dual@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id, cls.company_b.id])],
            'group_ids': [Command.set([cls.group_finance.id])],
        })
        cls.fin_c = Users.create({
            'name': 'Finance Co C',
            'login': 'p1_iso_fin_c',
            'email': 'p1.iso.fin.c@synthetic.alter3d.local',
            'company_id': cls.company_c.id,
            'company_ids': [Command.set([cls.company_c.id])],
            'group_ids': [Command.set([cls.group_finance.id])],
        })

        cls.wh_a = cls.env['stock.warehouse'].sudo().create({
            'name': 'WH Synthetic A',
            'code': 'WHA1',
            'company_id': cls.company_a.id,
        })
        cls.wh_b = cls.env['stock.warehouse'].sudo().create({
            'name': 'WH Synthetic B',
            'code': 'WHB1',
            'company_id': cls.company_b.id,
        })

        Account = cls.env['account.account'].sudo()
        Journal = cls.env['account.journal'].sudo()
        cls.acc_a = Account.with_company(cls.company_a).create({
            'name': 'Synthetic Bank Co A',
            'code': '512901',
            'account_type': 'asset_cash',
            'company_ids': [Command.set([cls.company_a.id])],
        })
        cls.acc_b = Account.with_company(cls.company_b).create({
            'name': 'Synthetic Bank Co B',
            'code': '512902',
            'account_type': 'asset_cash',
            'company_ids': [Command.set([cls.company_b.id])],
        })
        cls.jrn_a = Journal.with_company(cls.company_a).create({
            'name': 'Synthetic Misc Journal A',
            'code': 'SMJA',
            'type': 'general',
            'company_id': cls.company_a.id,
        })
        cls.jrn_b = Journal.with_company(cls.company_b).create({
            'name': 'Synthetic Misc Journal B',
            'code': 'SMJB',
            'type': 'general',
            'company_id': cls.company_b.id,
        })

    def test_01_account_single_company_and_l10n_dz_creation(self):
        """P1-01 / B-02a: Forbid 0 or 2+ companies on account.account while l10n_dz loads cleanly."""
        Account = self.env['account.account'].sudo()

        # Refuse companyless account
        with self.assertRaises(ValidationError):
            Account.create({
                'name': 'Orphan Account',
                'code': '609991',
                'account_type': 'expense',
                'company_ids': [Command.clear()],
            })

        # Refuse shared multi-company account on create (even non-cash expense account)
        with self.assertRaises(ValidationError):
            Account.create({
                'name': 'Shared Expense Account',
                'code': '609992',
                'account_type': 'expense',
                'company_ids': [Command.set([self.company_a.id, self.company_b.id])],
            })

        # Refuse adding a second company onto an existing single-company account
        acc_single = Account.with_company(self.company_a).create({
            'name': 'Single Co Expense',
            'code': '609993',
            'account_type': 'expense',
            'company_ids': [Command.set([self.company_a.id])],
        })
        with self.assertRaises(ValidationError):
            acc_single.write({'company_ids': [Command.link(self.company_b.id)]})
        self.assertEqual(acc_single.company_ids.ids, [self.company_a.id])

        # Verify Odoo 19 l10n_dz template loading on a brand-new Algerian company still succeeds cleanly
        dz_company = self.env['res.company'].create({
            'name': 'Fresh DZ Localization Test Co',
            'currency_id': self.env.ref('base.DZD').id,
            'country_id': self.env.ref('base.dz').id,
        })
        self.env['account.chart.template'].try_loading('dz', dz_company, force_create=True)
        dz_accounts = Account.search([('company_ids', 'in', [dz_company.id])])
        self.assertGreater(len(dz_accounts), 200)
        self.assertTrue(all(len(a.company_ids) == 1 for a in dz_accounts))

    def test_02_warehouse_and_location_isolation_r2_a_003(self):
        """P1-01 / R2-A-003: Enforce owning company and forbid cross-company parent/view links."""
        Location = self.env['stock.location'].sudo()
        Warehouse = self.env['stock.warehouse'].sudo()

        # Allowed same-company internal sub-location
        loc_a_sub = Location.create({
            'name': 'Open Spools A',
            'usage': 'internal',
            'company_id': self.company_a.id,
            'location_id': self.wh_a.view_location_id.id,
        })
        self.assertEqual(loc_a_sub.company_id.id, self.company_a.id)
        self.assertEqual(loc_a_sub.location_id.id, self.wh_a.view_location_id.id)

        # Refused companyless internal/view/inventory/production location
        for usage in ('internal', 'view', 'inventory', 'production'):
            with self.assertRaises(ValidationError):
                Location.create({
                    'name': f'Orphan {usage}',
                    'usage': usage,
                    'company_id': False,
                })

        # Refused cross-company parent location (Company A child under Company B view)
        with self.assertRaises(ValidationError):
            Location.create({
                'name': 'Cross Parent Loc',
                'usage': 'internal',
                'company_id': self.company_a.id,
                'location_id': self.wh_b.view_location_id.id,
            })

        # Refused relinking existing location onto foreign company parent
        with self.assertRaises(ValidationError):
            loc_a_sub.write({'location_id': self.wh_b.view_location_id.id})

        # Refused cross-company warehouse view_location_id / lot_stock_id
        with self.assertRaises(ValidationError):
            self.wh_a.write({'lot_stock_id': self.wh_b.lot_stock_id.id})
        with self.assertRaises(ValidationError):
            self.wh_a.write({'view_location_id': self.wh_b.view_location_id.id})

    def test_03_global_ir_rules_accounts_journals_warehouses_locations(self):
        """P1-01 / RC-3: Verify global ir.rules block cross-company reads across accounts, journals, warehouses, locations."""
        users_by_grant = {
            'only_a': self.fin_a,
            'only_b': self.fin_b,
            'dual': self.fin_dual,
            'no_grant': self.fin_c,
        }
        assert_two_company_isolation(
            self,
            'account.account',
            self.acc_a,
            self.acc_b,
            users_by_grant,
            self.company_a,
            self.company_b,
            read_fields=['id', 'name', 'code'],
            groupby_field='company_ids',
        )
        assert_two_company_isolation(
            self,
            'account.journal',
            self.jrn_a,
            self.jrn_b,
            users_by_grant,
            self.company_a,
            self.company_b,
            read_fields=['id', 'name', 'code'],
        )
        assert_two_company_isolation(
            self,
            'stock.warehouse',
            self.wh_a,
            self.wh_b,
            users_by_grant,
            self.company_a,
            self.company_b,
            read_fields=['id', 'name', 'code'],
        )
        assert_two_company_isolation(
            self,
            'stock.location',
            self.wh_a.lot_stock_id,
            self.wh_b.lot_stock_id,
            users_by_grant,
            self.company_a,
            self.company_b,
            read_fields=['id', 'name', 'usage'],
        )

        # Shared partner virtual locations (Vendors / Customers) remain readable while Company B internals stay hidden
        loc_as_a = self.env['stock.location'].with_user(self.fin_a).with_company(self.company_a)
        suppliers_loc = self.env.ref('stock.stock_location_suppliers')
        self.assertEqual(loc_as_a.browse(suppliers_loc.id).read(['usage'])[0]['usage'], 'supplier')
        with self.assertRaises(AccessError):
            loc_as_a.browse(self.wh_b.lot_stock_id.id).read(['name'])
