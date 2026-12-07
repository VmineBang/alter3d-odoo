import odoo.release
from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestPhase0Foundation(TransactionCase):
    """Phase 0 verification of Odoo 19.0 release, l10n_dz, synthetic companies, and strict company isolation."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.company_b = cls.env.ref('alter3d_core.company_alter_candle_synthetic')
        cls.core_user_group = cls.env.ref('alter3d_core.group_alter3d_core_user')

        cls.user_a = cls.env['res.users'].create({
            'name': 'Synthetic User A',
            'login': 'p0_synth_user_a',
            'email': 'p0.synth.user.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.core_user_group.id])],
        })

    def test_01_odoo_release_and_l10n_dz_available(self):
        """Verify Odoo 19.0 release series and Algerian fiscal localization availability."""
        self.assertEqual(odoo.release.serie, '19.0')
        self.assertEqual(odoo.release.version_info[:2], (19, 0))

        l10n_dz = self.env['ir.module.module'].search([('name', '=', 'l10n_dz')], limit=1)
        self.assertTrue(l10n_dz, "Module l10n_dz must exist in addons registry.")
        self.assertEqual(l10n_dz.state, 'installed', "Module l10n_dz must be installed.")

        dz_templates = self.env['account.chart.template']._get_chart_template_mapping()
        self.assertIn('dz', dz_templates, "Algerian chart template 'dz' must be registered.")

    def test_02_synthetic_companies_and_dzd_currency(self):
        """Verify isolated synthetic companies exist in DZD without touching real fiscal data."""
        self.assertNotEqual(self.company_a.id, self.company_b.id)
        self.assertEqual(self.company_a.name, 'Alter 3D Print (Synthetic)')
        self.assertEqual(self.company_b.name, 'Alter Candle (Synthetic)')
        self.assertEqual(self.company_a.currency_id.name, 'DZD')
        self.assertEqual(self.company_b.currency_id.name, 'DZD')
        self.assertTrue(self.company_a.currency_id.active)
        self.assertEqual(self.company_a.country_id.code, 'DZ')
        self.assertEqual(self.company_b.country_id.code, 'DZ')

        rule = self.env.ref('alter3d_core.alter3d_phase_probe_company_rule')
        self.assertNotIn('False', rule.domain_force)

    def test_03_allowed_company_a_flow_and_stored_readback(self):
        """Company A user creates & reads Company A probe record, verified via ORM and SQL read-back."""
        probe_model_a = self.env['alter3d.phase.probe'].with_user(self.user_a).with_company(self.company_a)
        created = probe_model_a.create({
            'name': 'Synthetic Print Probe A',
            'probe_code': 'P0-SYNTH-A-001',
            'notes': 'Allowed Phase 0 company A flow',
        })
        self.assertTrue(created.id)
        self.assertEqual(created.company_id.id, self.company_a.id)

        # ORM read-back as User A
        found = probe_model_a.search([('id', '=', created.id)])
        self.assertEqual(found.ids, [created.id])
        read_vals = found.read(['name', 'probe_code', 'company_id'])
        self.assertEqual(read_vals[0]['name'], 'Synthetic Print Probe A')
        self.assertEqual(read_vals[0]['probe_code'], 'P0-SYNTH-A-001')
        self.assertEqual(read_vals[0]['company_id'][0], self.company_a.id)

        # Flush and perform direct PostgreSQL read-back to confirm persisted DB row
        self.env.flush_all()
        self.env.cr.execute(
            "SELECT name, probe_code, company_id FROM alter3d_phase_probe WHERE id = %s",
            (created.id,),
        )
        row = self.env.cr.fetchone()
        self.assertEqual(row, ('Synthetic Print Probe A', 'P0-SYNTH-A-001', self.company_a.id))

    def test_04_refused_cross_company_and_null_company_flows(self):
        """Company A user is refused reading, writing, or creating Company B or company_id=False rows."""
        probe_sudo = self.env['alter3d.phase.probe'].sudo()
        probe_b = probe_sudo.with_company(self.company_b).create({
            'name': 'Original Company B Probe',
            'probe_code': 'P0-SYNTH-B-001',
            'company_id': self.company_b.id,
        })
        self.env.flush_all()
        initial_total_count = probe_sudo.search_count([])
        initial_b_count = probe_sudo.search_count([('company_id', '=', self.company_b.id)])

        probe_as_a = self.env['alter3d.phase.probe'].with_user(self.user_a).with_company(self.company_a)

        # 1. Search by Company A user must not surface Company B row
        self.assertFalse(probe_as_a.search([('id', '=', probe_b.id)]))

        # 2. Direct read on Company B row by Company A user is refused
        with self.assertRaises(AccessError):
            probe_b.with_user(self.user_a).read(['name', 'probe_code'])

        # 3. Direct write on Company B row by Company A user is refused and stored state stays intact
        with self.assertRaises(AccessError):
            probe_b.with_user(self.user_a).write({'name': 'Tampered Company B Probe'})
        self.env.flush_all()
        self.env.cr.execute("SELECT name, company_id FROM alter3d_phase_probe WHERE id = %s", (probe_b.id,))
        self.assertEqual(self.env.cr.fetchone(), ('Original Company B Probe', self.company_b.id))

        # 4. Creating a Company B row as Company A user is refused (even if allowed_company_ids is spoofed)
        with self.assertRaises(AccessError):
            probe_as_a.create({
                'name': 'Unauthorized Company B Probe',
                'probe_code': 'P0-SYNTH-B-BAD1',
                'company_id': self.company_b.id,
            })
        with self.assertRaises(AccessError):
            self.env['alter3d.phase.probe'].with_user(self.user_a).with_context(
                allowed_company_ids=[self.company_b.id]
            ).create({
                'name': 'Spoofed Context Company B Probe',
                'probe_code': 'P0-SYNTH-B-BAD2',
                'company_id': self.company_b.id,
            })
        self.assertEqual(probe_sudo.search_count([('company_id', '=', self.company_b.id)]), initial_b_count)

        # 5. Creating with company_id=False is strictly refused and leaves no NULL-company row
        with self.assertRaises(ValidationError):
            probe_as_a.create({
                'name': 'Null Company Probe',
                'probe_code': 'P0-SYNTH-NULL-001',
                'company_id': False,
            })
        with self.assertRaises(ValidationError):
            probe_sudo.create({
                'name': 'Null Company Probe Sudo',
                'probe_code': 'P0-SYNTH-NULL-002',
                'company_id': False,
            })
        self.env.flush_all()
        self.assertEqual(probe_sudo.search_count([]), initial_total_count)
        self.env.cr.execute("SELECT COUNT(*) FROM alter3d_phase_probe WHERE company_id IS NULL")
        self.assertEqual(self.env.cr.fetchone()[0], 0)
