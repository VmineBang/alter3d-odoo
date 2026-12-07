from odoo import Command, api
from odoo.exceptions import AccessError, ValidationError
from odoo.service.model import call_kw
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.alter3d_security.tests.common_rc import (
    assert_all_write_routes_refused,
    assert_no_sentinel_leak,
    assert_state_unchanged,
    assert_two_company_isolation,
)


@tagged('post_install', '-at_install')
class TestPhase2Contacts(TransactionCase):
    """P2-01..P2-03, OD-02, R-03..R-05, R-14 tests."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.company_b = cls.env.ref('alter3d_core.company_alter_candle_synthetic')
        cls.company_c = cls.env['res.company'].create({
            'name': 'Contacts Third Synthetic Co',
            'currency_id': cls.env.ref('base.DZD').id,
            'country_id': cls.env.ref('base.dz').id,
        })

        cls.group_owner = cls.env.ref('alter3d_security.group_alter3d_owner')
        cls.group_manager = cls.env.ref('alter3d_security.group_alter3d_manager')
        cls.group_sales = cls.env.ref('alter3d_security.group_alter3d_sales')
        cls.group_purchasing = cls.env.ref('alter3d_security.group_alter3d_purchasing')
        cls.group_finance = cls.env.ref('alter3d_security.group_alter3d_finance')
        cls.group_warehouse = cls.env.ref('alter3d_security.group_alter3d_warehouse')
        cls.group_shipping = cls.env.ref('alter3d_security.group_alter3d_shipping')
        cls.group_operator = cls.env.ref('alter3d_security.group_alter3d_printer_operator')

        Users = cls.env['res.users']
        cls.owner_a = Users.create({
            'name': 'Contacts Owner A',
            'login': 'p2_ct_owner_a',
            'email': 'p2.ct.owner.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id, cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.sales_a = Users.create({
            'name': 'Contacts Sales A',
            'login': 'p2_ct_sales_a',
            'email': 'p2.ct.sales.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_sales.id])],
        })
        cls.sales_b = Users.create({
            'name': 'Contacts Sales B',
            'login': 'p2_ct_sales_b',
            'email': 'p2.ct.sales.b@synthetic.alter3d.local',
            'company_id': cls.company_b.id,
            'company_ids': [Command.set([cls.company_b.id])],
            'group_ids': [Command.set([cls.group_sales.id])],
        })
        cls.sales_dual = Users.create({
            'name': 'Contacts Sales Dual',
            'login': 'p2_ct_sales_dual',
            'email': 'p2.ct.sales.dual@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id, cls.company_b.id])],
            'group_ids': [Command.set([cls.group_sales.id])],
        })
        cls.sales_c = Users.create({
            'name': 'Contacts Sales C',
            'login': 'p2_ct_sales_c',
            'email': 'p2.ct.sales.c@synthetic.alter3d.local',
            'company_id': cls.company_c.id,
            'company_ids': [Command.set([cls.company_c.id])],
            'group_ids': [Command.set([cls.group_sales.id])],
        })
        cls.purchasing_a = Users.create({
            'name': 'Contacts Purchasing A',
            'login': 'p2_ct_purch_a',
            'email': 'p2.ct.purch.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_purchasing.id])],
        })
        cls.purchasing_b = Users.create({
            'name': 'Contacts Purchasing B',
            'login': 'p2_ct_purch_b',
            'email': 'p2.ct.purch.b@synthetic.alter3d.local',
            'company_id': cls.company_b.id,
            'company_ids': [Command.set([cls.company_b.id])],
            'group_ids': [Command.set([cls.group_purchasing.id])],
        })
        cls.purchasing_dual = Users.create({
            'name': 'Contacts Purchasing Dual',
            'login': 'p2_ct_purch_dual',
            'email': 'p2.ct.purch.dual@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id, cls.company_b.id])],
            'group_ids': [Command.set([cls.group_purchasing.id])],
        })
        cls.purchasing_c = Users.create({
            'name': 'Contacts Purchasing C',
            'login': 'p2_ct_purch_c',
            'email': 'p2.ct.purch.c@synthetic.alter3d.local',
            'company_id': cls.company_c.id,
            'company_ids': [Command.set([cls.company_c.id])],
            'group_ids': [Command.set([cls.group_purchasing.id])],
        })
        cls.finance_a = Users.create({
            'name': 'Contacts Finance A',
            'login': 'p2_ct_fin_a',
            'email': 'p2.ct.fin.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_finance.id])],
        })
        cls.operator_a = Users.create({
            'name': 'Contacts Operator A',
            'login': 'p2_ct_op_a',
            'email': 'p2.ct.op.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_operator.id])],
        })

    def _env_as(self, user, company):
        return api.Environment(self.env.cr, user.id, {'allowed_company_ids': [company.id]})

    def test_01_od02_strict_customer_supplier_separation_and_isolation(self):
        """OD-02 / RC-3: Sales blocked from Suppliers; Purchasing blocked from Customers; 2-company isolation."""
        sales_a_env = self._env_as(self.sales_a, self.company_a)
        sales_b_env = self._env_as(self.sales_b, self.company_b)
        purch_a_env = self._env_as(self.purchasing_a, self.company_a)
        purch_b_env = self._env_as(self.purchasing_b, self.company_b)

        cust_a = sales_a_env['res.partner'].create({
            'name': 'Customer Co A',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'phone': '0555 11 22 33',
            'alter3d_first_source': 'whatsapp',
        })
        cust_b = sales_b_env['res.partner'].create({
            'name': 'Customer Co B',
            'company_id': self.company_b.id,
            'alter3d_partner_role': 'customer',
            'phone': '0555 11 22 33',
            'alter3d_first_source': 'instagram',
        })
        sup_a = purch_a_env['res.partner'].create({
            'name': 'Supplier Co A',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'supplier',
            'alter3d_nif': 'NIF-SUP-001',
        })
        sup_b = purch_b_env['res.partner'].create({
            'name': 'Supplier Co B',
            'company_id': self.company_b.id,
            'alter3d_partner_role': 'supplier',
            'alter3d_nif': 'NIF-SUP-001',  # Same NIF allowed across DIFFERENT companies
        })

        # Multi-company isolation (RC-3)
        self.assertEqual(cust_a.alter3d_avatar_initials, 'CC')
        cust_act = self.env.ref('alter3d_contacts.action_alter3d_customers')
        self.assertTrue(cust_act.view_mode.startswith('kanban'))
        base_cust_act = self.env.ref('base.action_partner_customer_form')
        self.assertTrue(base_cust_act.view_mode.startswith('kanban'))
        partner_views = sales_a_env['res.partner'].get_views([(False, 'kanban'), (False, 'list'), (False, 'form')])
        self.assertIn('alter3d_avatar_initials', partner_views['views']['kanban']['arch'])
        self.assertIn('alter3d_partner_role', partner_views['views']['kanban']['arch'])
        assert_two_company_isolation(
            self,
            'res.partner',
            cust_a,
            cust_b,
            {
                'only_a': self.sales_a,
                'only_b': self.sales_b,
                'dual': self.sales_dual,
                'no_grant': self.sales_c,
            },
            self.company_a,
            self.company_b,
            read_fields=['id', 'name', 'ref'],
        )
        assert_two_company_isolation(
            self,
            'res.partner',
            sup_a,
            sup_b,
            {
                'only_a': self.purchasing_a,
                'only_b': self.purchasing_b,
                'dual': self.purchasing_dual,
                'no_grant': self.purchasing_c,
            },
            self.company_a,
            self.company_b,
            read_fields=['id', 'name', 'ref'],
        )

        # OD-02: Sales blocked from Suppliers; Purchasing blocked from Customers
        assert_all_write_routes_refused(
            self,
            sales_a_env,
            'res.partner',
            create_vals={
                'name': 'Illegal Supplier by Sales',
                'company_id': self.company_a.id,
                'alter3d_partner_role': 'supplier',
            },
            target_rec=sup_a,
            write_vals={'name': 'Tampered Supplier'},
            watch_models=['res.partner'],
        )
        with self.assertRaises(AccessError):
            sales_a_env['res.partner'].browse(sup_a.id).read(['name'])
        self.assertFalse(sales_a_env['res.partner'].search([('id', '=', sup_a.id)]))

        assert_all_write_routes_refused(
            self,
            purch_a_env,
            'res.partner',
            create_vals={
                'name': 'Illegal Customer by Purchasing',
                'company_id': self.company_a.id,
                'alter3d_partner_role': 'customer',
            },
            target_rec=cust_a,
            write_vals={'name': 'Tampered Customer'},
            watch_models=['res.partner'],
        )
        with self.assertRaises(AccessError):
            purch_a_env['res.partner'].browse(cust_a.id).read(['name'])
        self.assertFalse(purch_a_env['res.partner'].search([('id', '=', cust_a.id)]))

        # Operator has no access to commercial Customers or Suppliers
        op_env = self._env_as(self.operator_a, self.company_a)
        with self.assertRaises(AccessError):
            op_env['res.partner'].browse(cust_a.id).read(['name'])
        with self.assertRaises(AccessError):
            op_env['res.partner'].browse(sup_a.id).read(['name'])

        # Single partner cannot have both customer and supplier rank
        with self.assertRaises(ValidationError):
            cust_a.write({'supplier_rank': 1})

    def test_02_r03_duplicate_phone_yellow_warning_and_1click_tag(self):
        """R-03 / V-D8: Non-blocking yellow phone warning + 1-click tag logged cleanly without phone leak."""
        sales_a_env = self._env_as(self.sales_a, self.company_a)
        first = sales_a_env['res.partner'].create({
            'name': 'Original Phone Owner',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'phone': '+213 555 44 55 66',
        })
        second = sales_a_env['res.partner'].create({
            'name': 'Family Member Customer',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'phone': '0555445566',  # Matches normalized Algerian format without blocking save!
        })
        self.assertTrue(second.alter3d_has_phone_duplicate)
        self.assertEqual(second.alter3d_duplicate_phone_partner_id, first)
        self.assertIn('Phone number already used by', second.alter3d_phone_warning)
        self.assertIn('Original Phone Owner', second.alter3d_phone_warning)

        # 1-click tag logs to alter3d.audit.log (with raw phone redacted per RC-4)
        second.action_tag_phone_family()
        self.assertEqual(second.alter3d_phone_dup_tag, 'family')
        self.assertEqual(second.alter3d_phone_dup_tagged_by, self.sales_a)
        audit_entry = self.env['alter3d.audit.log'].sudo().search([
            ('company_id', '=', self.company_a.id),
            ('event_code', '=', 'CUSTOMER_PHONE_DUP_TAGGED'),
            ('res_id', '=', second.id),
        ], order='id desc', limit=1)
        self.assertTrue(audit_entry)
        self.assertNotIn('0555445566', audit_entry.summary)
        self.assertNotIn('0555445566', audit_entry.details_json)

    def test_03_r04_r05_contacts_addresses_and_zero_tx_edit_vs_lock(self):
        """R-04 / R-05 / PD-3: Clean company contacts, 0-tx editable/deletable, locked on first transaction."""
        sales_dual_env = self._env_as(self.sales_dual, self.company_a)
        purch_a_env = self._env_as(self.purchasing_a, self.company_a)

        # Companyless commercial partner refused
        with self.assertRaises(ValidationError):
            sales_dual_env['res.partner'].create({
                'name': 'Companyless Customer',
                'company_id': False,
                'alter3d_partner_role': 'customer',
            })

        # PD-3: Duplicate normalized Supplier Tax ID refused in same company
        purch_a_env['res.partner'].create({
            'name': 'Tax Sup 1',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'supplier',
            'alter3d_nif': '123-456-789',
        })
        with self.assertRaises(ValidationError):
            purch_a_env['res.partner'].create({
                'name': 'Tax Sup 2',
                'company_id': self.company_a.id,
                'alter3d_partner_role': 'supplier',
                'alter3d_nif': '123456789',
            })

        # R-04: Child contact inherits/requires parent company equality
        cust = sales_dual_env['res.partner'].create({
            'name': 'Parent B2B Client',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'is_company': True,
        })
        contact = sales_dual_env['res.partner'].create({
            'name': 'Delivery Contact A',
            'parent_id': cust.id,
            'type': 'delivery',
        })
        self.assertEqual(contact.company_id, self.company_a)

        # Cross-company child contact refused
        with self.assertRaises(ValidationError):
            sales_dual_env['res.partner'].with_context(
                allowed_company_ids=[self.company_a.id, self.company_b.id]
            ).create({
                'name': 'Bad Cross Contact',
                'parent_id': cust.id,
                'company_id': self.company_b.id,
            })

        # R-05: While 0 transactions exist, typo partner company & ref are editable and deletable
        typo = sales_dual_env['res.partner'].create({
            'name': 'Typo Customer',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'ref': 'TYPO-01',
        })
        typo.with_context(allowed_company_ids=[self.company_a.id, self.company_b.id]).write({
            'company_id': self.company_b.id,
            'ref': 'CUST-B-FIXED',
        })
        self.assertEqual(typo.company_id, self.company_b)
        self.assertEqual(typo.ref, 'CUST-B-FIXED')
        self._env_as(self.sales_dual, self.company_b)['res.partner'].browse(typo.id).unlink()
        self.assertFalse(typo.exists())

        # Create a transaction (Sales Order) -> company_id, ref, role, and unlink become permanently locked
        prod = self.env['product.product'].sudo().create({
            'name': 'Test Print Item',
            'type': 'service',
            'company_id': self.company_a.id,
            'list_price': 1000.0,
        })
        self.env['sale.order'].sudo().create({
            'partner_id': cust.id,
            'company_id': self.company_a.id,
            'order_line': [Command.create({'product_id': prod.id, 'product_uom_qty': 1.0, 'price_unit': 1000.0})],
        })
        self.assertTrue(cust.alter3d_has_transactions)
        cust_dual_env = self._env_as(self.sales_dual, self.company_a)['res.partner'].browse(cust.id).with_context(
            allowed_company_ids=[self.company_a.id, self.company_b.id]
        )
        with self.assertRaises(ValidationError):
            cust_dual_env.write({'company_id': self.company_b.id})
        with self.assertRaises(ValidationError):
            cust.write({'ref': 'LOCKED-REF'})
        with self.assertRaises(ValidationError):
            cust.unlink()

    def test_04_r14_b2b_credit_fields_and_private_helpers(self):
        """R-14 & @api.private: B2B credit hold release requires Operational Owner; @api.private RPC blocked."""
        owner_env = self._env_as(self.owner_a, self.company_a)
        sales_env = self._env_as(self.sales_a, self.company_a)
        fin_env = self._env_as(self.finance_a, self.company_a)

        b2b = owner_env['res.partner'].create({
            'name': 'Trusted B2B Partner',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'alter3d_is_trusted_b2b': True,
            'alter3d_credit_limit_dzd': 30000.0,
            'alter3d_credit_hold': True,
        })
        # Sales cannot alter credit limit or release hold
        with self.assertRaises(AccessError):
            sales_env['res.partner'].browse(b2b.id).write({'alter3d_credit_limit_dzd': 999999.0})
        with self.assertRaises(AccessError):
            sales_env['res.partner'].browse(b2b.id).action_release_credit_hold()
        with self.assertRaises(AccessError):
            fin_env['res.partner'].browse(b2b.id).action_release_credit_hold()

        # Operational Owner releases hold in 1 click
        owner_env['res.partner'].browse(b2b.id).action_release_credit_hold()
        self.assertFalse(b2b.alter3d_credit_hold)

        # @api.private helpers blocked over call_kw
        with self.assertRaises(AccessError):
            call_kw(sales_env['res.partner'], '_normalize_dz_phone', ['0555123456'], {})
        with self.assertRaises(AccessError):
            call_kw(sales_env['res.partner'].browse(b2b.id), '_has_business_transactions', [], {})
        # F1: Forged install_mode=True in RPC call_kw context cannot bypass OD-02 or company isolation
        with self.assertRaises(AccessError):
            call_kw(
                sales_env['res.partner'],
                'create',
                [[{'name': 'Forged Install Supplier', 'company_id': self.company_a.id, 'alter3d_partner_role': 'supplier'}]],
                {'context': {'install_mode': True}},
            )
        with self.assertRaises(AccessError):
            call_kw(
                sales_env['res.partner'],
                'write',
                [[b2b.id], {'alter3d_credit_limit_dzd': 999999.0}],
                {'context': {'install_mode': True}},
            )
        # Forged partner creation context keys cannot create internal partners or infer internal role
        for actor_env in (sales_env, owner_env):
            with self.assertRaises(AccessError):
                call_kw(
                    actor_env['res.partner'],
                    'create',
                    [[{'name': 'Forged Internal Co Partner', 'alter3d_partner_role': 'internal'}]],
                    {'context': {'_alter3d_creating_company_partner': True, '_alter3d_creating_user_partner': True}},
                )
        non_internal = call_kw(
            sales_env['res.partner'],
            'create',
            [[{'name': 'Sneaky Context Partner', 'company_id': self.company_a.id}]],
            {'context': {'_alter3d_creating_company_partner': True, '_alter3d_creating_user_partner': True}},
        )
        self.assertEqual(self.env['res.partner'].sudo().browse(non_internal).alter3d_partner_role, 'customer')

        # Sentinel leak check on cross-company partner read
        secret_b = self._env_as(self.sales_b, self.company_b)['res.partner'].create({
            'name': 'SECRET_CUST_B_8811',
            'company_id': self.company_b.id,
            'alter3d_partner_role': 'customer',
        })
        assert_no_sentinel_leak(
            self,
            self.env,
            ['SECRET_CUST_B_8811'],
            lambda: sales_env['res.partner'].browse(secret_b.id).read(['name']),
        )

    def test_05_wave6_algerian_arabic_to_french_title_transliteration_and_client_profile(self):
        """Wave 6: Algerian Arabic -> Capitalized French Title Case dictionary + digraph fallback + client profile."""
        from odoo.addons.alter3d_contacts.models.res_partner import transliterate_dz_name_to_french_title

        cases = [
            ('محمد أمين شروات', 'Mohamed Amine Cherouat'),
            ('عبد الرحمان بن علي', 'Abderrahmane Benali'),
            ('فاطمة الزهراء منصوري', 'Fatima Zohra Mansouri'),
            ('ياسين بوضياف', 'Yacine Boudiaf'),
            ('يوسف بلقاسم', 'Youcef Belkacem'),
            ('سفيان عيساوي', 'Sofiane Aissaoui'),
            ('خالد حداد', 'Khaled Haddad'),
            ('مُحَمَّدْ كَرِيمْ بُوزِيدْ', 'Mohamed Karim Bouzid'),
            ('sarl méca oran', 'SARL Méca Oran'),
            ('eurl alter impression', 'EURL Alter Impression'),
            ('spa industrie dz', 'SPA Industrie Dz'),
            ('mohamed-amine benali', 'Mohamed-Amine Benali'),
        ]
        for raw_in, expected_fr in cases:
            self.assertEqual(transliterate_dz_name_to_french_title(raw_in), expected_fr)

        # Phonetic digraph fallback for unseen Arabic script tokens (ش->ch, خ->kh, غ->gh, ق->k, ع->a)
        digraph_res = transliterate_dz_name_to_french_title('شخبوط غانم قندوز')
        self.assertTrue(digraph_res[0].isupper())
        self.assertIn('Ch', digraph_res)
        self.assertIn('Gh', digraph_res)
        self.assertIn('K', digraph_res)

        # res.partner helper + alter3d_name_ar & alter3d_client_profile fields
        sales_env = self._env_as(self.sales_a, self.company_a)
        self.assertEqual(
            sales_env['res.partner'].transliterate_dz_name('أيوب سعيدي'),
            'Ayoub Saidi',
        )
        shop_partner = sales_env['res.partner'].create({
            'name': transliterate_dz_name_to_french_title('ياسمين شريف'),
            'alter3d_name_ar': 'ياسمين شريف',
            'alter3d_client_profile': 'online_shop',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
        })
        self.assertEqual(shop_partner.name, 'Yasmine Cherif')
        self.assertEqual(shop_partner.alter3d_name_ar, 'ياسمين شريف')
        self.assertEqual(shop_partner.alter3d_client_profile, 'online_shop')

