from odoo import Command, SUPERUSER_ID
from odoo.exceptions import AccessError, ValidationError
from odoo.service.model import call_kw
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.alter3d_core.models.alter3d_job_runner import (
    Alter3dRetryableJobError,
    run_with_explicit_actor,
)


@tagged('post_install', '-at_install')
class TestPhase1Core(TransactionCase):
    """Phase 1 tests for FIN-02 fiscal mode, PA-01 validator mixin, and VR-10/RC-8 job runner."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.company_b = cls.env.ref('alter3d_core.company_alter_candle_synthetic')
        cls.core_user_group = cls.env.ref('alter3d_core.group_alter3d_core_user')
        cls.admin_user = cls.env.ref('base.user_admin')

        Users = cls.env['res.users']
        cls.user_a = Users.create({
            'name': 'Phase 1 Synthetic User A',
            'login': 'p1_synth_user_a',
            'email': 'p1.synth.user.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.core_user_group.id])],
        })
        cls.dispatcher_a = Users.create({
            'name': 'Phase 1 Synthetic Dispatcher A',
            'login': 'p1_synth_dispatcher_a',
            'email': 'p1.synth.disp.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.core_user_group.id])],
        })
        cls.user_b = Users.create({
            'name': 'Phase 1 Synthetic User B',
            'login': 'p1_synth_user_b',
            'email': 'p1.synth.user.b@synthetic.alter3d.local',
            'company_id': cls.company_b.id,
            'company_ids': [Command.set([cls.company_b.id])],
            'group_ids': [Command.set([cls.core_user_group.id])],
        })

    def test_01_res_company_fiscal_mode_defaults_and_view(self):
        """FIN-02: res.company.alter3d_fiscal_mode defaults to standard_private and switches cleanly."""
        self.assertEqual(self.company_a.alter3d_fiscal_mode, 'standard_private')
        self.assertEqual(self.company_b.alter3d_fiscal_mode, 'standard_private')

        company_c = self.env['res.company'].create({
            'name': 'Alter Synthetic Temp Company',
            'currency_id': self.env.ref('base.DZD').id,
            'country_id': self.env.ref('base.dz').id,
        })
        self.assertEqual(company_c.alter3d_fiscal_mode, 'standard_private')

        company_c.write({'alter3d_fiscal_mode': 'official_ifu'})
        self.env.flush_all()
        self.env.cr.execute(
            "SELECT alter3d_fiscal_mode FROM res_company WHERE id = %s",
            (company_c.id,),
        )
        self.assertEqual(self.env.cr.fetchone()[0], 'official_ifu')

        company_c.write({'alter3d_fiscal_mode': 'official_reel'})
        self.assertEqual(company_c.alter3d_fiscal_mode, 'official_reel')

        form_view = self.env['res.company'].get_view(view_type='form')
        self.assertIn('alter3d_fiscal_mode', form_view['arch'])
        for brand_field, expected_default in (
            ('alter3d_brand_slogan', 'A different way to make it.'),
            ('alter3d_brand_slogan_fr', 'Vous l’imaginez. On le fabrique.'),
            ('alter3d_brand_tagline_fr', 'Impression 3D · Pièces mécaniques sur mesure'),
            ('alter3d_contact_phone_1', '07 70 00 00 01'),
            ('alter3d_contact_email_1', 'contact@alter3dprint.com'),
            ('alter3d_contact_phone_2', '05 40 00 00 02'),
            ('alter3d_contact_email_2', 'atelier@alter3dprint.com'),
            ('alter3d_cofounder_1_name', 'Chamil AMINE'),
            ('alter3d_cofounder_2_name', 'Cherouat Chahine'),
        ):
            self.assertEqual(company_c[brand_field], expected_default)
            self.assertIn(brand_field, form_view['arch'])

    def test_02_company_validator_mixin_pa01_same_cross_and_null_links(self):
        """PA-01 / RC-9: Allow same-company link; refuse cross-company and null-company links."""
        Probe = self.env['alter3d.phase.probe']
        self.assertTrue(Probe._check_company_auto)

        Partner = self.env['res.partner'].sudo()
        partner_a = Partner.create({
            'name': 'Synthetic Partner Co A',
            'company_id': self.company_a.id,
        })
        partner_b = Partner.create({
            'name': 'SECRET_FOREIGN_PARTNER_B',
            'company_id': self.company_b.id,
        })
        partner_null = Partner.create({
            'name': 'Null Company Partner',
            'company_id': False,
        })

        probe_sudo = Probe.sudo()
        probe_a1 = probe_sudo.with_company(self.company_a).create({
            'name': 'Parent Probe A',
            'probe_code': 'P1-VAL-A1',
            'company_id': self.company_a.id,
        })
        probe_b1 = probe_sudo.with_company(self.company_b).create({
            'name': 'Foreign Probe B',
            'probe_code': 'P1-VAL-B1',
            'company_id': self.company_b.id,
        })

        # Allowed same-company links
        probe_as_a = Probe.with_user(self.user_a).with_company(self.company_a)
        probe_a2 = probe_as_a.create({
            'name': 'Child Probe A',
            'probe_code': 'P1-VAL-A2',
            'company_id': self.company_a.id,
            'parent_id': probe_a1.id,
            'partner_id': partner_a.id,
        })
        self.assertEqual(probe_a2.parent_id.id, probe_a1.id)
        self.assertEqual(probe_a2.partner_id.id, partner_a.id)

        initial_count = probe_sudo.search_count([])

        # Refused cross-company parent link on create
        with self.assertRaises(ValidationError):
            probe_as_a.create({
                'name': 'Bad Cross Parent',
                'probe_code': 'P1-VAL-BAD1',
                'company_id': self.company_a.id,
                'parent_id': probe_b1.id,
            })

        # Refused cross-company partner link on create (and no foreign name leak)
        with self.assertRaises(ValidationError) as ctx_cross:
            probe_as_a.create({
                'name': 'Bad Cross Partner',
                'probe_code': 'P1-VAL-BAD2',
                'company_id': self.company_a.id,
                'partner_id': partner_b.id,
            })
        self.assertNotIn('SECRET_FOREIGN_PARTNER_B', str(ctx_cross.exception))

        # Refused null-company partner link on create and write
        with self.assertRaises(ValidationError):
            probe_as_a.create({
                'name': 'Bad Null Partner',
                'probe_code': 'P1-VAL-BAD3',
                'company_id': self.company_a.id,
                'partner_id': partner_null.id,
            })
        with self.assertRaises(ValidationError):
            probe_a2.write({'partner_id': partner_null.id})
        with self.assertRaises(ValidationError):
            probe_a2.write({'partner_id': partner_b.id})

        # Refused moving parent company while linked to Company A records
        with self.assertRaises(ValidationError):
            probe_a2.sudo().write({'company_id': self.company_b.id})

        self.env.flush_all()
        self.assertEqual(probe_sudo.search_count([]), initial_count)
        self.assertEqual(probe_a2.company_id.id, self.company_a.id)
        self.assertEqual(probe_a2.partner_id.id, partner_a.id)
        self.assertEqual(probe_a2.parent_id.id, probe_a1.id)

    def test_03_job_queue_refusals_and_company_isolation(self):
        """VR-10: Refuse SUPERUSER_ID, admin, env.su, empty actor, and ungranted company."""
        JobQueue = self.env['alter3d.job.queue']
        job_sudo = JobQueue.sudo()

        # Enqueue refusals for forbidden actors / ungranted company
        for bad_actor_id in (SUPERUSER_ID, self.admin_user.id, False, self.user_b.id):
            with self.assertRaises(AccessError):
                job_sudo.with_company(self.company_a).create({
                    'name': 'Forbidden Actor Job',
                    'company_id': self.company_a.id,
                    'acting_user_id': bad_actor_id,
                })

        # Valid enqueue in Company A and Company B
        job_a = JobQueue.with_user(self.user_a).with_company(self.company_a).create({
            'name': 'Valid Job Co A',
            'company_id': self.company_a.id,
            'acting_user_id': self.user_a.id,
            'payload_json': '{"op": "check"}',
        })
        job_b = JobQueue.with_user(self.user_b).with_company(self.company_b).create({
            'name': 'Valid Job Co B',
            'company_id': self.company_b.id,
            'acting_user_id': self.user_b.id,
        })

        # Strict ir.rule cross-company isolation
        self.assertFalse(JobQueue.with_user(self.user_a).search([('id', '=', job_b.id)]))
        with self.assertRaises(AccessError):
            job_b.with_user(self.user_a).read(['name'])
        with self.assertRaises(AccessError):
            job_a.with_user(self.user_b).run_with_explicit_actor(lambda env: 'BAD')

        # Caller env.su, SUPERUSER_ID, and bootstrap admin are refused at execution
        with self.assertRaises(AccessError):
            job_a.with_user(self.user_a).sudo().run_with_explicit_actor(lambda env: 'BAD')
        with self.assertRaises(AccessError):
            job_a.with_user(SUPERUSER_ID).run_with_explicit_actor(lambda env: 'BAD')
        with self.assertRaises(AccessError):
            job_a.with_user(self.admin_user).run_with_explicit_actor(lambda env: 'BAD')

        # SQL tampering to SUPERUSER_ID is still caught at execution time
        self.env.flush_all()
        with self.env.cr.savepoint():
            self.env.cr.execute(
                "UPDATE alter3d_job_queue SET acting_user_id = %s WHERE id = %s",
                (SUPERUSER_ID, job_a.id),
            )
            with self.assertRaises(AccessError):
                job_a.with_user(self.user_a).with_company(self.company_a).run_with_explicit_actor(
                    lambda env: 'BAD'
                )

        # Revoking company grant after enqueue is caught before execution
        temp_user = self.env['res.users'].create({
            'name': 'Revocable Actor A',
            'login': 'p1_revocable_actor_a',
            'email': 'p1.revocable@synthetic.alter3d.local',
            'company_id': self.company_a.id,
            'company_ids': [Command.set([self.company_a.id])],
            'group_ids': [Command.set([self.core_user_group.id])],
        })
        job_rev = JobQueue.with_user(self.user_a).with_company(self.company_a).create({
            'name': 'Revoked Actor Job',
            'company_id': self.company_a.id,
            'acting_user_id': temp_user.id,
        })
        temp_user.sudo().write({
            'company_id': self.company_b.id,
            'company_ids': [Command.set([self.company_b.id])],
        })
        with self.assertRaises(AccessError):
            job_rev.with_user(self.user_a).with_company(self.company_a).run_with_explicit_actor(
                lambda env: 'BAD'
            )

    def test_04_job_queue_forced_retry_preserves_explicit_actor_rc8(self):
        """RC-8: Forced retry re-reads row and preserves non-superuser acting_user_id & company_id."""
        JobQueue = self.env['alter3d.job.queue']
        Probe = self.env['alter3d.phase.probe']
        probe_b = Probe.sudo().with_company(self.company_b).create({
            'name': 'Isolated Co B Probe',
            'probe_code': 'P1-RC8-B',
            'company_id': self.company_b.id,
        })

        job = JobQueue.with_user(self.user_a).with_company(self.company_a).create({
            'name': 'Retryable Job Co A',
            'company_id': self.company_a.id,
            'acting_user_id': self.user_a.id,
            'payload_json': '{"batch": "rc8"}',
        })

        observed_runs = []

        def retry_callback(actor_env, job_rec):
            observed_runs.append({
                'uid': actor_env.uid,
                'su': actor_env.su,
                'company_id': actor_env.company.id,
                'allowed': list(actor_env.context.get('allowed_company_ids', [])),
                'attempt': job_rec.attempts,
            })
            if len(observed_runs) == 1:
                raise Alter3dRetryableJobError('Simulated transient deadlock on attempt 1')

            # Attempt 2 must enforce user_a's company isolation (refusing Company B)
            with self.assertRaises(AccessError):
                probe_b.with_env(actor_env).read(['name'])

            created_probe = actor_env['alter3d.phase.probe'].create({
                'name': 'RC8 Retry Created Probe',
                'probe_code': 'P1-RC8-A-OK',
                'company_id': self.company_a.id,
            })
            return created_probe.id

        # Dispatched by a different non-superuser (dispatcher_a); callback must still run as user_a!
        job_as_dispatcher = job.with_user(self.dispatcher_a).with_company(self.company_a)
        created_id = run_with_explicit_actor(job_as_dispatcher, retry_callback, max_retries=1)

        self.assertEqual(len(observed_runs), 2)
        for run in observed_runs:
            self.assertEqual(run['uid'], self.user_a.id)
            self.assertFalse(run['su'])
            self.assertEqual(run['company_id'], self.company_a.id)
            self.assertEqual(run['allowed'], [self.company_a.id])
        self.assertEqual(observed_runs[0]['attempt'], 1)
        self.assertEqual(observed_runs[1]['attempt'], 2)

        job.invalidate_recordset()
        self.assertEqual(job.state, 'done')
        self.assertEqual(job.attempts, 2)
        self.assertFalse(job.last_error)
        self.assertEqual(job.executed_uid, self.user_a.id)
        self.assertEqual(job.executed_company_id.id, self.company_a.id)

        self.env.flush_all()
        self.env.cr.execute(
            "SELECT create_uid, company_id FROM alter3d_phase_probe WHERE id = %s",
            (created_id,),
        )
        self.assertEqual(self.env.cr.fetchone(), (self.user_a.id, self.company_a.id))

    def test_05_job_queue_call_kw_rpc_refused(self):
        """Finding 1 regression: RPC call_kw cannot invoke run_with_explicit_actor."""
        JobQueue = self.env['alter3d.job.queue']
        job_a = JobQueue.with_user(self.user_a).with_company(self.company_a).create({
            'name': 'RPC Protected Job Co A',
            'company_id': self.company_a.id,
            'acting_user_id': self.user_a.id,
        })

        with self.assertRaises(AccessError):
            call_kw(
                JobQueue.with_user(self.user_a).with_company(self.company_a),
                'run_with_explicit_actor',
                [[job_a.id]],
                {},
            )

        self.assertEqual(job_a.state, 'pending')
        self.assertEqual(job_a.attempts, 0)
        self.assertFalse(job_a.executed_uid)

    def test_06_brand_defaults_preserve_owner_custom_identity_on_upgrade(self):
        """SEC13-R16-M1: _apply_alter3d_brand_defaults preserves owner-entered legal name, logo, domain, email & slogan."""
        import base64
        # Minimal valid 1x1 transparent PNG
        custom_logo = base64.b64encode(
            b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89'
            b'\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82'
        ).decode('ascii')
        main_co = self.env.ref('base.main_company').sudo()
        main_co.write({
            'name': 'SARL ALTER 3D PRINT',
            'logo': custom_logo,
            'email': 'direction@sarl-custom-mail.dz',
            'website': 'https://sarl-custom.dz',
            'alter3d_contact_email_1': 'factures@sarl-custom-mail.dz',
            'alter3d_contact_email_2': 'atelier@sarl-custom-mail.dz',
            'alter3d_brand_slogan': 'Precision industrielle Algerie.',
            'alter3d_brand_slogan_fr': 'Fabrication additive sur mesure.',
        })
        legacy_co = self.env['res.company'].sudo().create({
            'name': 'Alter Studio',
            'email': 'contact@alterstudio.com',
            'website': 'https://alterstudio.com',
            'alter3d_contact_email_1': 'amine@alterstudio.com',
            'alter3d_brand_slogan': 'Layer by layer.',
            'alter3d_brand_slogan_fr': 'Couche par couche.',
        })

        # Simulate routine upgrade invoking _apply_alter3d_brand_defaults()
        self.env['res.company'].sudo()._apply_alter3d_brand_defaults()
        main_co.invalidate_recordset()
        legacy_co.invalidate_recordset()

        # Owner-entered legal identity on main_co MUST survive untouched!
        self.assertEqual(main_co.name, 'SARL ALTER 3D PRINT')
        self.assertEqual(main_co.email, 'direction@sarl-custom-mail.dz')
        self.assertEqual(main_co.website, 'https://sarl-custom.dz')
        self.assertEqual(main_co.alter3d_contact_email_1, 'factures@sarl-custom-mail.dz')
        self.assertEqual(main_co.alter3d_contact_email_2, 'atelier@sarl-custom-mail.dz')
        self.assertEqual(main_co.alter3d_brand_slogan, 'Precision industrielle Algerie.')
        self.assertEqual(main_co.alter3d_brand_slogan_fr, 'Fabrication additive sur mesure.')
        self.assertEqual(
            main_co.logo.decode('ascii') if isinstance(main_co.logo, bytes) else main_co.logo,
            custom_logo,
        )

        # Legacy Alter Studio placeholders still migrate cleanly
        self.assertEqual(legacy_co.name, 'Alter 3D Print')
        self.assertEqual(legacy_co.email, 'contact@alter3dprint.com')
        self.assertEqual(legacy_co.website, 'https://alter3dprint.com')
        self.assertEqual(legacy_co.alter3d_contact_email_1, 'amine@alter3dprint.com')
        self.assertEqual(legacy_co.alter3d_brand_slogan, 'A different way to make it.')
        self.assertEqual(legacy_co.alter3d_brand_slogan_fr, 'Vous l’imaginez. On le fabrique.')
