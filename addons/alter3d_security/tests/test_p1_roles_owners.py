from odoo import Command, SUPERUSER_ID, api
from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestPhase1RolesAndOwners(TransactionCase):
    """P1-02 / R-01: 12 work roles, Primary Security Admin vs bootstrap admin vs 2 Owners, and revocation."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.company_b = cls.env.ref('alter3d_core.company_alter_candle_synthetic')
        cls.admin_user = cls.env.ref('base.user_admin')
        cls.settings = cls.env['alter3d.security.settings'].get_settings()

        cls.group_owner = cls.env.ref('alter3d_security.group_alter3d_owner')
        cls.group_manager = cls.env.ref('alter3d_security.group_alter3d_manager')
        cls.group_finance = cls.env.ref('alter3d_security.group_alter3d_finance')
        cls.group_sales = cls.env.ref('alter3d_security.group_alter3d_sales')
        cls.group_warehouse = cls.env.ref('alter3d_security.group_alter3d_warehouse')

        Users = cls.env['res.users']
        cls.owner1 = Users.create({
            'name': 'Owner 1 Primary Security Admin (Synthetic)',
            'login': 'p1_owner1_secadmin',
            'email': 'p1.owner1@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id, cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner2 = Users.create({
            'name': 'Owner 2 Operational (Synthetic)',
            'login': 'p1_owner2_op',
            'email': 'p1.owner2@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.manager_a = Users.create({
            'name': 'Manager Co A',
            'login': 'p1_manager_a',
            'email': 'p1.manager.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_manager.id])],
        })
        cls.finance_a = Users.create({
            'name': 'Finance Co A',
            'login': 'p1_finance_a',
            'email': 'p1.finance.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_finance.id])],
        })
        cls.sales_a = Users.create({
            'name': 'Sales Co A',
            'login': 'p1_sales_a',
            'email': 'p1.sales.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_sales.id])],
        })
        cls.staff_target = Users.create({
            'name': 'Target Staff Co A',
            'login': 'p1_staff_target',
            'email': 'p1.target@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_sales.id])],
        })

        # Bind Primary Security Admin as bootstrap recovery admin
        cls.settings.with_user(cls.admin_user).write({
            'primary_security_admin_user_id': cls.owner1.id,
        })

    def test_01_all_12_work_roles_present(self):
        """P1-02: Verify all 12 ALTER3D work-role res.groups exist cleanly."""
        expected_xmlids = [
            'alter3d_security.group_alter3d_owner',
            'alter3d_security.group_alter3d_partner',
            'alter3d_security.group_alter3d_manager',
            'alter3d_security.group_alter3d_sales',
            'alter3d_security.group_alter3d_finance',
            'alter3d_security.group_alter3d_warehouse',
            'alter3d_security.group_alter3d_purchasing',
            'alter3d_security.group_alter3d_shipping',
            'alter3d_security.group_alter3d_production',
            'alter3d_security.group_alter3d_printer_operator',
            'alter3d_security.group_alter3d_technician',
            'alter3d_security.group_alter3d_reporting',
        ]
        core_user_group = self.env.ref('alter3d_core.group_alter3d_core_user')
        for xmlid in expected_xmlids:
            group = self.env.ref(xmlid)
            self.assertTrue(group.exists())
            self.assertIn(core_user_group, group.implied_ids)

    def test_02_security_administration_restricted_to_primary_admin_and_bootstrap(self):
        """P1-02: Only Primary Security Admin and bootstrap admin can edit roles/company grants."""
        # Cannot bind bootstrap admin or SUPERUSER_ID as Primary Security Admin
        with self.assertRaises(ValidationError):
            self.settings.with_user(self.admin_user).write({
                'primary_security_admin_user_id': self.admin_user.id,
            })
        with self.assertRaises(ValidationError):
            self.settings.with_user(self.admin_user).write({
                'primary_security_admin_user_id': SUPERUSER_ID,
            })

        # Owner #2, Manager, Finance, Sales cannot edit security settings or user roles/company grants
        for actor in (self.owner2, self.manager_a, self.finance_a, self.sales_a):
            with self.assertRaises(AccessError):
                self.settings.with_user(actor).write({'primary_security_admin_user_id': actor.id})
            with self.assertRaises(AccessError):
                self.staff_target.with_user(actor).write({'group_ids': [Command.link(self.group_warehouse.id)]})
            with self.assertRaises(AccessError):
                self.staff_target.with_user(actor).write({'company_ids': [Command.link(self.company_b.id)]})
            with self.assertRaises(AccessError):
                self.group_warehouse.with_user(actor).write({'user_ids': [Command.link(self.staff_target.id)]})
            with self.assertRaises(AccessError):
                self.company_b.with_user(actor).write({'user_ids': [Command.link(self.staff_target.id)]})
            with self.assertRaises(AccessError):
                self.env['res.users'].with_user(actor).create({
                    'name': 'Unauthorized Create',
                    'login': f'unauth_{actor.login}',
                    'company_id': self.company_a.id,
                    'company_ids': [Command.set([self.company_a.id])],
                })

        # Even Owner #2 using .sudo() is refused on security administration
        with self.assertRaises(AccessError):
            self.staff_target.with_user(self.owner2).sudo().write({
                'group_ids': [Command.link(self.group_warehouse.id)],
            })

        # Primary Security Admin (owner1) CAN create users and grant roles & company_ids cleanly (without base.group_system!)
        created_by_owner1 = self.env['res.users'].with_user(self.owner1).with_company(self.company_a).create({
            'name': 'Owner1 Created Staff (Synthetic)',
            'login': 'p1_owner1_created_staff',
            'email': 'p1.owner1.created@synthetic.alter3d.local',
            'company_id': self.company_a.id,
            'company_ids': [Command.set([self.company_a.id])],
            'group_ids': [Command.set([self.group_sales.id])],
        })
        self.assertIn(self.group_sales, created_by_owner1.group_ids)

        self.staff_target.with_user(self.owner1).with_company(self.company_a).write({
            'group_ids': [Command.link(self.group_warehouse.id)],
            'company_ids': [Command.set([self.company_a.id, self.company_b.id])],
        })
        self.assertIn(self.group_warehouse, self.staff_target.group_ids)
        self.assertEqual(set(self.staff_target.company_ids.ids), {self.company_a.id, self.company_b.id})

        # Primary Security Admin CANNOT escalate anyone to base.group_system
        system_group = self.env.ref('base.group_system')
        with self.assertRaises(AccessError):
            self.staff_target.with_user(self.owner1).write({'group_ids': [Command.link(system_group.id)]})

        # Bootstrap recovery admin CAN still grant/recover roles and bind Primary Security Admin
        self.staff_target.with_user(self.admin_user).write({
            'group_ids': [Command.unlink(self.group_warehouse.id)],
        })
        self.assertNotIn(self.group_warehouse, self.staff_target.group_ids)

    def test_03_operational_owner_both_owners_pass_admin_and_su_refused(self):
        """R-01 / P1-02 / P1-03 R1: Both Owner 1 and Owner 2 pass in granted company; su/SUPERUSER/admin refused."""
        settings_model = self.env['alter3d.security.settings']

        # Both Owner 1 and Owner 2 pass in granted Company A
        self.assertTrue(settings_model.with_user(self.owner1).with_company(self.company_a)._assert_operational_owner(self.company_a))
        self.assertTrue(settings_model.with_user(self.owner2).with_company(self.company_a)._assert_operational_owner(self.company_a))

        # Owner 1 granted Company B passes on Company B; Owner 2 (only Company A) is REFUSED on Company B
        self.assertTrue(
            settings_model.with_user(self.owner1)
            .with_company(self.company_b)
            .with_context(allowed_company_ids=[self.company_b.id])
            ._assert_operational_owner(self.company_b)
        )
        with self.assertRaises(AccessError):
            settings_model.with_user(self.owner2)._assert_operational_owner(self.company_b)

        # Explicitly REFUSED: env.su, SUPERUSER_ID, bootstrap admin (even if given group_alter3d_owner!), and non-owners
        self.admin_user.with_user(self.admin_user).write({'group_ids': [Command.link(self.group_owner.id)]})
        with self.assertRaises(AccessError):
            settings_model.with_user(self.owner1).sudo()._assert_operational_owner(self.company_a)
        with self.assertRaises(AccessError):
            settings_model.with_user(SUPERUSER_ID)._assert_operational_owner(self.company_a)
        with self.assertRaises(AccessError):
            settings_model.with_user(self.admin_user).with_company(self.company_a)._assert_operational_owner(self.company_a)
        for non_owner in (self.manager_a, self.finance_a, self.sales_a):
            with self.assertRaises(AccessError):
                settings_model.with_user(non_owner).with_company(self.company_a)._assert_operational_owner(self.company_a)

    def test_04_finance_permissions_and_immediate_revocation(self):
        """P1-02: Finance company read-only, account R/C/W, warehouse read-only, and immediate revocation."""
        fin_env = api.Environment(
            self.env.cr,
            self.finance_a.id,
            {'allowed_company_ids': [self.company_a.id]},
        )
        # Finance reads Company A (and not Company B), cannot write res.company
        self.assertEqual(fin_env['res.company'].browse(self.company_a.id).read(['name'])[0]['name'], self.company_a.name)
        with self.assertRaises(AccessError):
            fin_env['res.company'].browse(self.company_a.id).write({'phone': '+213555000000'})

        # Finance can create & edit account.account in granted Company A, cannot unlink
        acc = fin_env['account.account'].create({
            'name': 'Finance Created Expense',
            'code': '609881',
            'account_type': 'expense',
            'company_ids': [Command.set([self.company_a.id])],
        })
        acc.write({'name': 'Finance Updated Expense'})
        self.assertEqual(acc.name, 'Finance Updated Expense')
        with self.assertRaises(AccessError):
            acc.unlink()

        # Finance is read-only on stock.warehouse
        wh = self.env['stock.warehouse'].sudo().create({
            'name': 'Finance Read WH',
            'code': 'FRWH',
            'company_id': self.company_a.id,
        })
        self.assertEqual(fin_env['stock.warehouse'].browse(wh.id).read(['code'])[0]['code'], 'FRWH')
        with self.assertRaises(AccessError):
            fin_env['stock.warehouse'].browse(wh.id).write({'name': 'Tampered'})

        # Grant Company B then revoke Company B -> immediate cache clear & refusal
        self.staff_target.with_user(self.owner1).write({
            'company_ids': [Command.set([self.company_a.id, self.company_b.id])],
            'group_ids': [Command.set([self.group_owner.id])],
        })
        self.assertTrue(
            self.env['alter3d.security.settings']
            .with_user(self.staff_target)
            .with_company(self.company_b)
            .with_context(allowed_company_ids=[self.company_b.id])
            ._assert_operational_owner(self.company_b)
        )
        # Revoke Company B and Owner role
        self.staff_target.with_user(self.owner1).write({
            'company_ids': [Command.set([self.company_a.id])],
            'group_ids': [Command.set([self.group_sales.id])],
        })
        with self.assertRaises(AccessError):
            self.env['alter3d.security.settings'].with_user(self.staff_target)._assert_operational_owner(self.company_b)
        with self.assertRaises(AccessError):
            self.env['alter3d.security.settings'].with_user(self.staff_target)._assert_operational_owner(self.company_a)
        with self.assertRaises(AccessError):
            self.env['stock.warehouse'].with_user(self.staff_target).with_company(self.company_b).search([])
