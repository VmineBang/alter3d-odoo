from odoo import Command, api
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged

from odoo.addons.alter3d_security.tests.common_rc import (
    assert_all_write_routes_refused,
    assert_company_validator_reflection,
    assert_refused,
    assert_two_company_isolation,
)


@tagged('post_install', '-at_install')
class TestPhase24Export(TransactionCase):
    """Phase 24 (EXPORT-01): Worldwide Export Dossiers, Mandatory Doc Compliance Gate, Privacy & Isolation."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.company_b = cls.env.ref('alter3d_core.company_alter_candle_synthetic')
        if not cls.company_b.active:
            cls.company_b.sudo().write({'active': True})
        cls.company_c = cls.env['res.company'].create({'name': 'Isolated Third Co P24 (Synthetic)'})

        cls.country_fr = cls.env.ref('base.fr')
        cls.country_ca = cls.env.ref('base.ca')
        cls.country_dz = cls.env.ref('base.dz')
        cls.eur = cls.env.ref('base.EUR')

        Users = cls.env['res.users'].with_context(no_reset_password=True)
        grp_export = cls.env.ref('base.group_allow_export')
        grp_owner = cls.env.ref('alter3d_security.group_alter3d_owner')
        grp_finance = cls.env.ref('alter3d_security.group_alter3d_finance')
        grp_manager = cls.env.ref('alter3d_security.group_alter3d_manager')
        grp_sales = cls.env.ref('alter3d_security.group_alter3d_sales')
        grp_operator = cls.env.ref('alter3d_security.group_alter3d_printer_operator')
        grp_tech = cls.env.ref('alter3d_security.group_alter3d_technician')

        cls.owner_dual = Users.create({
            'name': 'P24 Owner Dual',
            'login': 'p24.owner.dual@synthetic.alter3d.local',
            'email': 'p24.owner.dual@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id, cls.company_b.id])],
            'group_ids': [Command.set([grp_owner.id, grp_export.id])],
        })
        cls.finance_a = Users.create({
            'name': 'P24 Finance A',
            'login': 'p24.finance.a@synthetic.alter3d.local',
            'email': 'p24.finance.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([grp_finance.id, grp_export.id])],
        })
        cls.manager_a = Users.create({
            'name': 'P24 Manager A',
            'login': 'p24.manager.a@synthetic.alter3d.local',
            'email': 'p24.manager.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([grp_manager.id, grp_export.id])],
        })
        cls.manager_b = Users.create({
            'name': 'P24 Manager B',
            'login': 'p24.manager.b@synthetic.alter3d.local',
            'email': 'p24.manager.b@synthetic.alter3d.local',
            'company_id': cls.company_b.id,
            'company_ids': [Command.set([cls.company_b.id])],
            'group_ids': [Command.set([grp_manager.id])],
        })
        cls.manager_c = Users.create({
            'name': 'P24 Manager C',
            'login': 'p24.manager.c@synthetic.alter3d.local',
            'email': 'p24.manager.c@synthetic.alter3d.local',
            'company_id': cls.company_c.id,
            'company_ids': [Command.set([cls.company_c.id])],
            'group_ids': [Command.set([grp_manager.id])],
        })
        cls.sales_a = Users.create({
            'name': 'P24 Sales A',
            'login': 'p24.sales.a@synthetic.alter3d.local',
            'email': 'p24.sales.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([grp_sales.id, grp_export.id])],
        })
        cls.operator_a = Users.create({
            'name': 'P24 Operator A',
            'login': 'p24.operator.a@synthetic.alter3d.local',
            'email': 'p24.operator.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([grp_operator.id, grp_export.id])],
        })
        cls.tech_a = Users.create({
            'name': 'P24 Tech A',
            'login': 'p24.tech.a@synthetic.alter3d.local',
            'email': 'p24.tech.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([grp_tech.id, grp_export.id])],
        })

    def _as(self, user, company):
        return api.Environment(self.env.cr, user.id, {'allowed_company_ids': [company.id]})

    def test_01_export_compliance_gate_and_state_progression(self):
        """EXPORT-01: Refuse DZ destination & refuse customs_cleared until all mandatory docs are ready."""
        assert_company_validator_reflection(self, self.env)
        owner_a = self._as(self.owner_dual, self.company_a)

        # Domestic DZ destination must be refused on export dossier
        with self.assertRaises(ValidationError):
            owner_a['alter3d.export.dossier'].with_company(self.company_a.id).create({
                'company_id': self.company_a.id,
                'destination_country_id': self.country_dz.id,
                'incoterm': 'FOB',
                'export_currency_id': self.eur.id,
            })

        dossier = owner_a['alter3d.export.dossier'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'destination_country_id': self.country_fr.id,
            'incoterm': 'CIF',
            'export_currency_id': self.eur.id,
            'declared_export_amount': 2400.0,
            'hs_code': '3926.90',
            'net_weight_kg': 8.5,
            'gross_weight_kg': 10.0,
            'packages_count': 3,
            'certificate_of_origin_ready': True,
            'commercial_invoice_ready': True,
            'packing_list_ready': True,
            'cacqe_or_msds_ready': False,
            'freight_broker_cost_dzd': 42000.0,
            'estimated_export_margin_dzd': 185000.0,
        })
        self.assertEqual(dossier.state, 'draft')
        self.assertFalse(dossier.all_mandatory_docs_ready)

        # Forged direct state write must fail
        assert_refused(self, dossier.write, {'state': 'customs_cleared'})

        # Missing cacqe_or_msds_ready + bank domiciliation + transitaire MUST refuse verify & customs_cleared
        with self.assertRaises(ValidationError):
            dossier.action_verify_docs()
        with self.assertRaises(ValidationError):
            dossier.action_clear_customs()
        self.assertEqual(dossier.state, 'draft')

        # Complete all 4 mandatory docs -> docs_verified succeeds, but customs_cleared still requires bank/transitaire
        dossier.write({'cacqe_or_msds_ready': True})
        self.assertTrue(dossier.all_mandatory_docs_ready)
        dossier.action_verify_docs()
        self.assertEqual(dossier.state, 'docs_verified')

        with self.assertRaises(ValidationError):
            dossier.action_clear_customs()
        self.assertEqual(dossier.state, 'docs_verified')

        # Add bank domiciliation & transitaire -> customs_cleared -> shipped_abroad
        dossier.write({
            'bank_domiciliation_ref': 'DOM-BNA-2026-088',
            'customs_transitaire_name': 'Transit Alger Port Agréé',
            'awb_or_bl_number': 'DHL-AWB-99201122',
        })
        dossier.action_clear_customs()
        self.assertEqual(dossier.state, 'customs_cleared')
        with self.assertRaises(ValidationError):
            dossier.write({'packing_list_ready': False})

        dossier.action_mark_shipped_abroad()
        self.assertEqual(dossier.state, 'shipped_abroad')

    def test_02_role_privacy_all_entrypoints_and_two_company_isolation(self):
        """M2: Positive Owner/Finance access & Sales/Manager/Operator/Technician refusals across all read/export/search/group routes."""
        owner_a = self._as(self.owner_dual, self.company_a)
        fin_a = self._as(self.finance_a, self.company_a)
        mgr_a = self._as(self.manager_a, self.company_a)
        mgr_b = self._as(self.manager_b, self.company_b)
        sales_a = self._as(self.sales_a, self.company_a)

        dos_a = owner_a['alter3d.export.dossier'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'destination_country_id': self.country_fr.id,
            'incoterm': 'FOB',
            'export_currency_id': self.eur.id,
            'hs_code': '8485.20',
            'net_weight_kg': 12.0,
            'gross_weight_kg': 14.5,
            'packages_count': 1,
            'freight_broker_cost_dzd': 35000.0,
            'estimated_export_margin_dzd': 150000.0,
        })
        dos_b = mgr_b['alter3d.export.dossier'].with_company(self.company_b.id).create({
            'company_id': self.company_b.id,
            'destination_country_id': self.country_ca.id,
            'incoterm': 'DAP',
            'export_currency_id': self.eur.id,
            'hs_code': '3406.00',
            'net_weight_kg': 5.0,
            'gross_weight_kg': 6.0,
            'packages_count': 2,
        })

        # Positive checks: Owner and Finance can read, _read_format, export_data, search, and group cost/margin fields
        for auth_env in (owner_a, fin_a):
            Dossier = auth_env['alter3d.export.dossier']
            fmeta = Dossier.fields_get()
            self.assertIn('freight_broker_cost_dzd', fmeta)
            self.assertIn('estimated_export_margin_dzd', fmeta)

            row = Dossier.browse(dos_a.id).read(['freight_broker_cost_dzd', 'estimated_export_margin_dzd'])[0]
            self.assertAlmostEqual(row['freight_broker_cost_dzd'], 35000.0, places=2)
            self.assertAlmostEqual(row['estimated_export_margin_dzd'], 150000.0, places=2)

            rf_row = Dossier.browse(dos_a.id)._read_format(['freight_broker_cost_dzd', 'estimated_export_margin_dzd'])[0]
            self.assertAlmostEqual(rf_row['estimated_export_margin_dzd'], 150000.0, places=2)

            exp_rows = Dossier.browse(dos_a.id).export_data(['name', 'freight_broker_cost_dzd', 'estimated_export_margin_dzd'])
            self.assertEqual(len(exp_rows['datas']), 1)

            found = Dossier.search([('id', '=', dos_a.id), ('estimated_export_margin_dzd', '>=', 100000.0)])
            self.assertEqual(found.ids, [dos_a.id])

            grp = Dossier.formatted_read_group(
                domain=[('id', '=', dos_a.id)],
                groupby=['incoterm'],
                aggregates=['freight_broker_cost_dzd:sum', 'estimated_export_margin_dzd:sum'],
            )
            self.assertEqual(len(grp), 1)
            self.assertAlmostEqual(grp[0]['estimated_export_margin_dzd:sum'], 150000.0, places=2)

        # Sales & Manager have operational read on dossier header, but MUST be refused across all 6 cost/margin entrypoints
        for non_fin_env in (sales_a, mgr_a):
            Dossier = non_fin_env['alter3d.export.dossier']
            fmeta = Dossier.fields_get()
            self.assertNotIn('freight_broker_cost_dzd', fmeta)
            self.assertNotIn('estimated_export_margin_dzd', fmeta)

            # Plain read(None) strips protected fields cleanly without leaking them
            default_row = Dossier.browse(dos_a.id).read()[0]
            self.assertNotIn('freight_broker_cost_dzd', default_row)
            self.assertNotIn('estimated_export_margin_dzd', default_row)

            for protected_field in ('freight_broker_cost_dzd', 'estimated_export_margin_dzd'):
                with self.assertRaises(AccessError):
                    Dossier.browse(dos_a.id).read([protected_field])
                with self.assertRaises(AccessError):
                    Dossier.browse(dos_a.id)._read_format(['name', protected_field])
                with self.assertRaises(AccessError):
                    Dossier.browse(dos_a.id).export_data(['name', protected_field])
                with self.assertRaises(AccessError):
                    Dossier.search([(protected_field, '>', 0)])
                with self.assertRaises(AccessError):
                    Dossier.search([], order=f'{protected_field} desc')
                with self.assertRaises(AccessError):
                    Dossier._read_group([], groupby=['incoterm'], aggregates=[f'{protected_field}:sum'])
                with self.assertRaises(AccessError):
                    Dossier.formatted_read_group(
                        domain=[], groupby=['incoterm'], aggregates=[f'{protected_field}:sum']
                    )
                with self.assertRaises(AccessError):
                    Dossier.formatted_read_grouping_sets(
                        domain=[], grouping_sets=[['incoterm']], aggregates=[f'{protected_field}:sum']
                    )

        # Sales is strictly read-only on export dossiers
        assert_all_write_routes_refused(
            self,
            sales_a,
            'alter3d.export.dossier',
            create_vals={
                'company_id': self.company_a.id,
                'destination_country_id': self.country_fr.id,
                'incoterm': 'EXW',
                'export_currency_id': self.eur.id,
            },
            target_rec=dos_a,
            write_vals={'notes': 'Sales unauthorized edit'},
        )

        # Operator & Technician are refused across read, _read_format, export_data, search, group, and writes
        for shop_user in (self.operator_a, self.tech_a):
            shop_env = self._as(shop_user, self.company_a)
            ShopDossier = shop_env['alter3d.export.dossier']
            with self.assertRaises(AccessError):
                ShopDossier.browse(dos_a.id).read(['name'])
            with self.assertRaises(AccessError):
                ShopDossier.browse(dos_a.id).read(['estimated_export_margin_dzd'])
            with self.assertRaises(AccessError):
                ShopDossier.browse(dos_a.id)._read_format(['freight_broker_cost_dzd'])
            with self.assertRaises(AccessError):
                ShopDossier.browse(dos_a.id).export_data(['name', 'estimated_export_margin_dzd'])
            with self.assertRaises(AccessError):
                ShopDossier.search([('freight_broker_cost_dzd', '>', 0)])
            with self.assertRaises(AccessError):
                ShopDossier.formatted_read_group(
                    domain=[], groupby=['incoterm'], aggregates=['estimated_export_margin_dzd:sum']
                )
            assert_all_write_routes_refused(
                self,
                shop_env,
                'alter3d.export.dossier',
                create_vals={
                    'company_id': self.company_a.id,
                    'destination_country_id': self.country_fr.id,
                    'incoterm': 'FOB',
                    'export_currency_id': self.eur.id,
                },
                target_rec=dos_a,
                write_vals={'notes': 'Shop unauthorized edit'},
            )

        assert_two_company_isolation(
            self,
            'alter3d.export.dossier',
            dos_a,
            dos_b,
            users_by_grant={
                'only_a': self.manager_a,
                'only_b': self.manager_b,
                'dual': self.owner_dual,
                'no_grant': self.manager_c,
            },
            company_a=self.company_a,
            company_b=self.company_b,
            read_fields=['id', 'name', 'incoterm', 'hs_code', 'state'],
        )
