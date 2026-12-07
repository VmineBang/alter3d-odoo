from unittest.mock import patch

from odoo import SUPERUSER_ID, Command, api
from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase, tagged


_TECHNICAL_REFUSAL = 'peut modifier les actions planifiées'
_PRIMARY_REFUSAL = 'Propriétaire Principal'
_SYSTEM_GRANT_REFUSAL = 'peut accorder les rôles système'
_SUPERUSER_REFUSAL = 'compte technique SUPERUSER_ID'


class _PrimaryOwnerCase(TransactionCase):
    """Shared fixtures: a named owner, a system user, an ERP manager and a plain internal user."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.admin_user = cls.env.ref('base.user_admin')
        cls.settings_model = cls.env['alter3d.security.settings']
        cls.primary_group = cls.env.ref('alter3d_security.group_alter3d_primary_owner')
        cls.group_owner = cls.env.ref('alter3d_security.group_alter3d_owner')
        cls.group_system = cls.env.ref('base.group_system')
        cls.group_erp_manager = cls.env.ref('base.group_erp_manager')
        cls.group_partner_manager = cls.env.ref('base.group_partner_manager')
        cls.owner = cls._make_user('m1_owner', cls.group_owner)
        cls.sysop = cls._make_user('m1_sysop', cls.group_owner, cls.group_system)
        cls.erp_manager = cls._make_user('m1_erp_manager', cls.group_owner, cls.group_erp_manager)
        cls.plain = cls._make_user('m1_plain', cls.group_owner)
        cls.partner_model = cls.env.ref('base.model_res_partner')

    @classmethod
    def _make_user(cls, login, *groups):
        return cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'M1 %s (Synthetic)' % login,
            'login': login,
            'email': '%s@synthetic.alter3d.local' % login,
            'company_id': cls.company.id,
            'company_ids': [Command.set([cls.company.id])],
            'group_ids': [Command.set([g.id for g in groups] + [cls.group_partner_manager.id])],
        })

    @classmethod
    def _bind_owner(cls):
        return cls.settings_model.bind_primary_owner_and_demote_bootstrap(
            cls.owner.login, bootstrap_login=cls.admin_user.login,
        )

    @classmethod
    def _cron_vals(cls, name='M1 test cron'):
        return {
            'name': name,
            'model_id': cls.partner_model.id,
            'state': 'code',
            'code': 'pass',
            'interval_number': 1,
            'interval_type': 'days',
            'active': False,
        }

    def _env_as(self, user):
        return api.Environment(self.env.cr, user.id, {'allowed_company_ids': [self.company.id]})


@tagged('post_install', '-at_install')
class TestBindPrimaryOwnerAndDemoteBootstrap(_PrimaryOwnerCase):
    """M-1 / N-2: one bind step leaves one Primary Owner and a bootstrap admin with no system rights."""

    def test_bind_demotes_bootstrap_and_is_idempotent(self):
        self.assertIn(self.group_system, self.admin_user.all_group_ids)

        user = self._bind_owner()

        self.assertEqual(user, self.owner)
        self.admin_user.invalidate_recordset()
        self.assertNotIn(self.group_system, self.admin_user.all_group_ids)
        self.assertNotIn(self.group_erp_manager, self.admin_user.all_group_ids)
        self.assertIn(self.env.ref('base.group_user'), self.admin_user.all_group_ids)
        self.assertFalse(self.admin_user.share)
        self.assertEqual(self.settings_model._active_primary_owner_holders(), self.owner)
        settings = self.settings_model.get_settings()
        self.assertEqual(settings.primary_security_admin_user_id, self.owner)
        self.assertEqual(settings.bootstrap_admin_login, self.admin_user.login)
        self.assertIn(self.group_system, self.env.ref('base.user_root').all_group_ids)

        self._bind_owner()
        self.assertEqual(self.settings_model._active_primary_owner_holders(), self.owner)

    def test_n2_indirect_and_inactive_holders_lose_the_primary_group(self):
        carrier = self.env['res.groups'].create({
            'name': 'M1 Carrier of Primary Owner',
            'implied_ids': [Command.link(self.primary_group.id)],
        })
        ghost = self._make_user('m1_ghost', self.group_owner, carrier)
        dormant = self._make_user('m1_dormant', self.group_owner, self.primary_group)
        dormant.write({'active': False})
        self.assertIn(self.primary_group, ghost.all_group_ids)
        self.assertEqual(self.settings_model._active_primary_owner_holders(), ghost)

        self._bind_owner()

        for other in (ghost, dormant):
            other.invalidate_recordset()
            self.assertNotIn(self.primary_group, other.all_group_ids)
            self.assertIn(self.group_owner, other.group_ids)
        self.assertNotIn(carrier, ghost.group_ids)
        self.assertEqual(self.settings_model._active_primary_owner_holders(), self.owner)

    def test_bind_strips_every_route_to_system_and_erp_manager_rights_from_the_bootstrap_admin(self):
        """LOW-2: base.group_erp_manager edits res.groups and ACLs, so it goes too, however `admin` holds it."""
        Groups = self.env['res.groups']
        system_carrier = Groups.create({
            'name': 'M1 Strip Carrier of System', 'implied_ids': [Command.link(self.group_system.id)],
        })
        erp_carrier = Groups.create({
            'name': 'M1 Strip Carrier of ERP Manager', 'implied_ids': [Command.link(self.group_erp_manager.id)],
        })
        deep_carrier = Groups.create({
            'name': 'M1 Strip Two-hop Carrier', 'implied_ids': [Command.link(erp_carrier.id)],
        })
        harmless = Groups.create({'name': 'M1 Strip Harmless Role'})
        carriers = system_carrier | erp_carrier | deep_carrier
        self.admin_user.write({'group_ids': [
            Command.link(grp.id) for grp in (self.group_erp_manager, self.group_system, *carriers, harmless)
        ]})
        self.assertIn(self.group_erp_manager, self.admin_user.group_ids, 'fixture: held directly before the bind')

        self._bind_owner()

        self.admin_user.invalidate_recordset()
        for protected in (self.group_system, self.group_erp_manager):
            self.assertNotIn(protected, self.admin_user.all_group_ids)
        self.assertFalse(carriers & self.admin_user.group_ids)
        self.assertNotIn(self.group_erp_manager, self.admin_user.group_ids)
        self.assertIn(harmless, self.admin_user.group_ids, 'a role that opens no system door is left alone')
        self.assertIn(self.env.ref('base.group_user'), self.admin_user.all_group_ids)
        self.assertFalse(self.admin_user.share)

    def test_bind_refuses_unauthorised_callers_and_bad_logins(self):
        for actor in (self.plain, self.admin_user):
            with self.assertRaises(AccessError):
                self.settings_model.with_user(actor).bind_primary_owner_and_demote_bootstrap(self.owner.login)
        self.assertFalse(self.settings_model._active_primary_owner_holders())
        self.assertIn(self.group_system, self.admin_user.all_group_ids)

        with self.assertRaises(ValidationError):
            self.settings_model.bind_primary_owner_and_demote_bootstrap(self.admin_user.login)
        with self.assertRaises(ValidationError):
            self.settings_model.bind_primary_owner_and_demote_bootstrap('m1_no_such_login')

    def test_current_holder_may_rebind_to_a_successor(self):
        self._bind_owner()
        successor = self._make_user('m1_successor', self.group_owner)

        self.settings_model.with_user(self.owner).bind_primary_owner_and_demote_bootstrap(
            successor.login, bootstrap_login=self.admin_user.login,
        )

        self.owner.invalidate_recordset()
        self.assertNotIn(self.primary_group, self.owner.all_group_ids)
        self.assertEqual(self.settings_model._active_primary_owner_holders(), successor)

    def test_bind_hands_scheduled_jobs_of_demoted_accounts_to_the_new_owner(self):
        """LOW: a job owned by a demoted account would fail on every tick, so the new Primary Owner takes it over."""
        Cron = self.env['ir.cron']
        console_cron = Cron.create(self._cron_vals('M1 console job'))
        admin_cron = Cron.create(dict(self._cron_vals('M1 admin job'), user_id=self.admin_user.id))
        plain_cron = Cron.create(dict(self._cron_vals('M1 plain job'), user_id=self.plain.id))
        self.assertEqual(console_cron.user_id.id, SUPERUSER_ID)

        self._bind_owner()

        for cron in (console_cron, admin_cron, plain_cron):
            cron.invalidate_recordset()
        self.assertEqual(console_cron.user_id.id, SUPERUSER_ID, 'uid 1 keeps its own jobs')
        self.assertEqual(admin_cron.user_id, self.owner, 'the demoted bootstrap admin loses its job')
        self.assertEqual(plain_cron.user_id, self.plain, 'an ordinary user keeps the job it was given')
        self.assertFalse(admin_cron.active, 'reassigning never switches a job on')

        owner_cron = Cron.create(dict(self._cron_vals('M1 owner job'), user_id=self.owner.id))
        successor = self._make_user('m1_successor_cron', self.group_owner)
        self.settings_model.with_user(self.owner).bind_primary_owner_and_demote_bootstrap(
            successor.login, bootstrap_login=self.admin_user.login,
        )

        for cron in (console_cron, admin_cron, owner_cron, plain_cron):
            cron.invalidate_recordset()
        self.assertEqual(owner_cron.user_id, successor)
        self.assertEqual(admin_cron.user_id, successor, 'jobs the former owner inherited move on with the role')
        self.assertEqual(console_cron.user_id.id, SUPERUSER_ID)
        self.assertEqual(plain_cron.user_id, self.plain)


@tagged('post_install', '-at_install')
class TestDemotedBootstrapCannotRegrantSystemRights(_PrimaryOwnerCase):
    """MEDIUM (M-1 reopened): after the bind, `admin` must not hand base.group_system / erp_manager back to itself."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.system_carrier = cls.env['res.groups'].create({
            'name': 'M1 Carrier of System Administrator',
            'implied_ids': [Command.link(cls.group_system.id)],
        })
        cls.erp_carrier = cls.env['res.groups'].create({
            'name': 'M1 Carrier of ERP Manager',
            'implied_ids': [Command.link(cls.group_erp_manager.id)],
        })
        # `admin` holds every route to system rights BEFORE the bind. The bind alone must strip them all:
        # no manual cleanup afterwards, and deliberately no group_system handed back.
        cls.admin_user.write({'group_ids': [
            Command.link(cls.group_erp_manager.id),
            Command.link(cls.erp_carrier.id),
            Command.link(cls.system_carrier.id),
        ]})
        cls._bind_owner()
        cls.admin_user.invalidate_recordset()

    def _assert_admin_still_demoted(self):
        self.admin_user.invalidate_recordset()
        self.assertNotIn(self.group_system, self.admin_user.all_group_ids)
        self.assertNotIn(self.group_erp_manager, self.admin_user.all_group_ids)

    def test_admin_starts_demoted(self):
        self._assert_admin_still_demoted()
        self.assertEqual(self.settings_model._active_primary_owner_holders(), self.owner)

    def test_admin_cannot_regrant_system_rights_to_itself_on_the_user_side(self):
        admin_users = self._env_as(self.admin_user)['res.users'].browse(self.admin_user.id)
        group_user = self.env.ref('base.group_user')
        attempts = (
            {'group_ids': [Command.link(self.group_system.id)]},
            {'group_ids': [Command.set([group_user.id, self.group_system.id])]},
            {'group_ids': [Command.link(self.system_carrier.id)]},
            {'group_ids': [Command.link(self.group_erp_manager.id)]},
            {'group_ids': [Command.link(self.erp_carrier.id)]},
            {'role': 'group_system'},
        )
        for vals in attempts:
            with self.subTest(vals=vals), self.assertRaisesRegex(AccessError, _PRIMARY_REFUSAL):
                admin_users.write(vals)
        self._assert_admin_still_demoted()

    def test_admin_cannot_create_a_user_holding_system_rights(self):
        admin_users = self._env_as(self.admin_user)['res.users'].with_context(no_reset_password=True)
        for index, groups in enumerate((
            [self.group_system], [self.system_carrier], [self.group_erp_manager], [self.erp_carrier],
        )):
            login = 'm1_admin_made_root_%d' % index
            with self.subTest(login=login), self.assertRaisesRegex(AccessError, _PRIMARY_REFUSAL):
                admin_users.create({
                    'name': 'M1 Root Made By Admin %d' % index,
                    'login': login,
                    'company_id': self.company.id,
                    'company_ids': [Command.set([self.company.id])],
                    'group_ids': [Command.set([g.id for g in groups])],
                })
            self.assertFalse(self.env['res.users'].sudo().search_count([('login', '=', login)]))

    def test_admin_cannot_add_itself_from_the_group_side(self):
        admin_groups = self._env_as(self.admin_user)['res.groups']
        for group in (self.group_system, self.group_erp_manager, self.system_carrier, self.erp_carrier):
            with self.subTest(group=group.display_name), self.assertRaisesRegex(AccessError, _PRIMARY_REFUSAL):
                admin_groups.browse(group.id).write({'user_ids': [Command.link(self.admin_user.id)]})
        # Making a harmless group imply a system group is the same door and stays shut too.
        harmless = self.env['res.groups'].create({'name': 'M1 Harmless Group'})
        for system_group in (self.group_system, self.group_erp_manager):
            with self.subTest(implied=system_group.display_name), self.assertRaisesRegex(AccessError, _PRIMARY_REFUSAL):
                admin_groups.browse(harmless.id).write({'implied_ids': [Command.link(system_group.id)]})
        with self.assertRaisesRegex(AccessError, _PRIMARY_REFUSAL):
            admin_groups.create({
                'name': 'M1 New Carrier By Admin',
                'implied_ids': [Command.link(self.group_system.id)],
            })
        self.assertNotIn(self.group_system, harmless.all_implied_ids)
        self._assert_admin_still_demoted()

    def test_a_non_holder_system_user_cannot_hand_out_system_rights_either(self):
        """sysop already has base.group_system but is not the Primary Owner."""
        sysop_users = self._env_as(self.sysop)['res.users']
        for command in (Command.link(self.group_system.id), Command.link(self.system_carrier.id)):
            with self.assertRaises(AccessError):
                sysop_users.browse(self.plain.id).write({'group_ids': [command]})
        self.plain.invalidate_recordset()
        self.assertNotIn(self.group_system, self.plain.all_group_ids)

    def test_primary_owner_keeps_authority_over_system_rights_and_the_bootstrap_account(self):
        self.owner.write({'group_ids': [Command.link(self.group_system.id)]})  # console grants the owner base rights
        env_owner = self._env_as(self.owner)
        env_owner['res.users'].browse(self.plain.id).write({'group_ids': [Command.link(self.system_carrier.id)]})
        self.plain.invalidate_recordset()
        self.assertIn(self.group_system, self.plain.all_group_ids)
        env_owner['res.groups'].browse(self.system_carrier.id).write({'name': 'M1 Carrier renamed'})
        # Once bound, the Primary Owner may manage the recovery account, including switching it off.
        env_owner['res.users'].browse(self.admin_user.id).write({'active': False})
        self.admin_user.invalidate_recordset()
        self.assertFalse(self.admin_user.active)

    def test_superuser_id_is_immutable_for_everyone_but_the_server_console(self):
        """LOW-1: uid 1 is the console identity. Even the Primary Owner may not edit it; `admin` stays manageable."""
        root = self.env.ref('base.user_root')
        root_was_active = root.active  # Odoo ships uid 1 inactive; it must stay exactly as it is
        self.owner.write({'group_ids': [Command.link(self.group_system.id)]})
        env_owner = self._env_as(self.owner)
        group_sales = self.env.ref('alter3d_security.group_alter3d_sales')
        for vals in (
            {'group_ids': [Command.clear()]},
            {'group_ids': [Command.unlink(self.group_system.id)]},
            {'group_ids': [Command.link(group_sales.id)]},
            {'active': not root_was_active},
        ):
            with self.subTest(vals=vals), self.assertRaisesRegex(AccessError, _SUPERUSER_REFUSAL):
                env_owner['res.users'].browse(SUPERUSER_ID).write(vals)
        # A mixed batch is refused as a whole: the ordinary user in it is left untouched.
        with self.assertRaisesRegex(AccessError, _SUPERUSER_REFUSAL):
            env_owner['res.users'].browse([SUPERUSER_ID, self.plain.id]).write(
                {'group_ids': [Command.link(group_sales.id)]}
            )
        root.invalidate_recordset()
        self.plain.invalidate_recordset()
        self.assertIn(self.group_system, root.all_group_ids)
        self.assertEqual(root.active, root_was_active)
        self.assertNotIn(group_sales, self.plain.group_ids)

        # The server console may still maintain uid 1, and the owner may still manage the recovery account.
        root.write({'group_ids': [Command.link(group_sales.id)]})
        self.assertIn(group_sales, root.group_ids)
        env_owner['res.users'].browse(self.admin_user.id).write({'active': False})
        self.admin_user.invalidate_recordset()
        self.assertFalse(self.admin_user.active)

    def test_refusals_do_not_flush_the_registry_caches(self):
        """NIT-1: a refusal happens before any write, so repeating it must not drop worker caches."""
        env_sysop = self._env_as(self.sysop)
        with patch.object(type(self.env.registry), 'clear_cache') as clear_cache:
            with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
                env_sysop['ir.cron'].create(self._cron_vals('M1 cache flush probe'))
            with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
                self._env_as(self.admin_user)['ir.cron'].create(self._cron_vals('M1 cache flush probe admin'))
            for actor in (self.plain, self.admin_user, self.sysop):
                with self.assertRaisesRegex(AccessError, _PRIMARY_REFUSAL):
                    self.env['res.users'].with_user(actor)._alter3d_assert_primary_owner_mutation_allowed()
        clear_cache.assert_not_called()


@tagged('post_install', '-at_install')
class TestTechnicalModelsGuardedAfterBinding(_PrimaryOwnerCase):
    """M-1: with a Primary Owner bound, only that owner changes crons, server actions, rules and ACLs."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._bind_owner()
        # Even with system rights handed back, the bootstrap account must stay refused.
        cls.admin_user.write({'group_ids': [Command.link(cls.group_system.id)]})
        cls.owner.write({'group_ids': [Command.link(cls.group_system.id)]})
        cls.cron = cls.env['ir.cron'].create(cls._cron_vals())
        cls.code_action = cls.env['ir.actions.server'].create({
            'name': 'M1 code action', 'model_id': cls.partner_model.id, 'state': 'code', 'code': 'pass',
        })
        cls.rule = cls.env['ir.rule'].create({
            'name': 'M1 inert rule', 'model_id': cls.partner_model.id, 'domain_force': '[(1, "=", 1)]', 'active': False,
        })
        cls.acl = cls.env['ir.model.access'].create({
            'name': 'm1 inert acl', 'model_id': cls.partner_model.id, 'group_id': cls.group_owner.id, 'perm_read': True,
        })

    def test_non_holders_cannot_create_edit_or_delete_scheduled_and_server_actions(self):
        for actor in (self.sysop, self.admin_user):
            env_a = self._env_as(actor)
            with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
                env_a['ir.cron'].create(self._cron_vals('M1 intruder cron'))
            with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
                env_a['ir.cron'].browse(self.cron.id).write({'code': 'env.user.write({})', 'user_id': SUPERUSER_ID})
            with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
                env_a['ir.cron'].browse(self.cron.id).unlink()
            with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
                env_a['ir.actions.server'].create({
                    'name': 'M1 intruder action', 'model_id': self.partner_model.id, 'state': 'code', 'code': 'pass',
                })
            with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
                env_a['ir.actions.server'].browse(self.code_action.id).write({'code': 'raise Exception()'})
            with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
                env_a['ir.actions.server'].browse(self.code_action.id).unlink()
        self.cron.invalidate_recordset()
        self.assertEqual(self.cron.code, 'pass')
        self.assertEqual(self.code_action.code, 'pass')

    def test_non_holders_cannot_widen_record_rules_or_access_rights(self):
        for actor in (self.erp_manager, self.sysop, self.admin_user):
            env_a = self._env_as(actor)
            with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
                env_a['ir.rule'].browse(self.rule.id).write({'domain_force': '[]'})
            with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
                env_a['ir.rule'].create({
                    'name': 'M1 intruder rule', 'model_id': self.partner_model.id, 'domain_force': '[]', 'active': False,
                })
            with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
                env_a['ir.rule'].browse(self.rule.id).unlink()
            with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
                env_a['ir.model.access'].browse(self.acl.id).write({'perm_unlink': True})
            with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
                env_a['ir.model.access'].create({
                    'name': 'm1 intruder acl', 'model_id': self.partner_model.id, 'perm_read': True,
                })
            with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
                env_a['ir.model.access'].browse(self.acl.id).unlink()
        self.rule.invalidate_recordset()
        self.acl.invalidate_recordset()
        self.assertEqual(self.rule.domain_force, '[(1, "=", 1)]')
        self.assertFalse(self.acl.perm_unlink)

    def test_manual_trigger_and_code_run_need_the_primary_owner(self):
        env_sysop = self._env_as(self.sysop)
        with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
            env_sysop['ir.cron'].browse(self.cron.id).method_direct_trigger()
        with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
            env_sysop['ir.actions.server'].browse(self.cron.ir_actions_server_id.id).run()
        with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
            env_sysop['ir.actions.server'].browse(self.code_action.id).run()
        # Multi server action wrapping an unshipped code child cannot bypass IrActionsServer.run().
        multi_action = self.env['ir.actions.server'].create({
            'name': 'M1 multi wrapper',
            'model_id': self.partner_model.id,
            'state': 'multi',
            'child_ids': [Command.link(self.code_action.id)],
        })
        with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
            env_sysop['ir.actions.server'].browse(multi_action.id).run()
        with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
            self._env_as(self.admin_user)['ir.actions.server'].browse(multi_action.id).run()
        self._env_as(self.owner)['ir.actions.server'].browse(multi_action.id).run()
        # Forged install_mode=True RPC context must never bypass the technical guard (F1).
        with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
            env_sysop['ir.cron'].with_context(install_mode=True).create(self._cron_vals('M1 forged install_mode'))
        # Forging an ir.model.data XMLID to disguise an unshipped server action is also refused.
        with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
            env_sysop['ir.model.data'].create({
                'module': 'base',
                'name': 'm1_forged_server_action',
                'model': 'ir.actions.server',
                'res_id': self.code_action.id,
            })
        # Genuine module-shipped Odoo code actions (e.g. Receipts menu) stay usable for non-Primary-Owner staff.
        shipped_receipts = self.env.ref('stock.method_action_picking_tree_incoming')
        env_plain = self._env_as(self.plain)
        res = env_plain['ir.actions.server'].browse(shipped_receipts.id).run()
        self.assertIsInstance(res, dict)
        # Bootstrap admin cannot run even shipped code actions.
        with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
            self._env_as(self.admin_user)['ir.actions.server'].browse(shipped_receipts.id).run()
        self._env_as(self.owner)['ir.actions.server'].browse(self.code_action.id).run()

    def test_manual_trigger_of_another_users_active_job_needs_the_primary_owner(self):
        """MED-1: "Run Manually" runs the job as cron.user_id, so a job owned by a plain user is no exception.

        Odoo's scheduler tick goes through _process_jobs/_process_job/_run_job and never calls
        method_direct_trigger, so refusing every non-holder here cannot stop a scheduled run.
        """
        job = self.env['ir.cron'].create(
            dict(self._cron_vals('M1 plain-user manual trigger'), active=True, user_id=self.plain.id)
        )
        # Odoo's runner executes a job on its own committed cursor, which cannot see a job created inside this
        # test. Only that runner entry is replaced: the guard under test runs before it, on the real code path.
        with patch.object(type(self.env['ir.cron']), '_process_job') as process_job:
            for actor in (self.sysop, self.admin_user):
                with self.subTest(actor=actor.login), self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
                    self._env_as(actor)['ir.cron'].browse(job.id).method_direct_trigger()
            process_job.assert_not_called()

            # The Primary Owner still runs any job by hand, and it reaches the runner exactly once.
            self.assertIs(self._env_as(self.owner)['ir.cron'].browse(job.id).method_direct_trigger(), True)
            process_job.assert_called_once()

    def test_primary_owner_and_server_console_keep_their_authority(self):
        env_owner = self._env_as(self.owner)
        created = env_owner['ir.cron'].create(self._cron_vals('M1 owner cron'))
        created.write({'name': 'M1 owner cron renamed'})
        env_owner['ir.rule'].browse(self.rule.id).write({'name': 'M1 inert rule renamed'})
        env_owner['ir.model.access'].browse(self.acl.id).write({'name': 'm1 inert acl renamed'})
        created.unlink()
        self.assertEqual(self.rule.name, 'M1 inert rule renamed')
        self.cron.write({'name': 'M1 console rename'})
        self.assertEqual(self.cron.name, 'M1 console rename')

    def test_a_job_runs_under_its_own_user_but_nobody_else_may_run_its_action(self):
        """LOW: Odoo's cron runner executes a job's action as cron.user_id; that must keep working once bound."""
        Cron = self.env['ir.cron']
        job = Cron.create(dict(self._cron_vals('M1 plain-user job'), active=True, user_id=self.plain.id))
        action_id = job.ir_actions_server_id.id
        env_plain = self._env_as(self.plain)

        # What the cron runner does on a tick: run the job's action under the job's own user.
        env_plain['ir.actions.server'].browse(action_id).run()

        # Any other non-holder, and the bootstrap admin, stay refused; so does the owner's own job for plain.
        for actor in (self.sysop, self.erp_manager, self.admin_user):
            with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
                self._env_as(actor)['ir.actions.server'].browse(action_id).run()
        with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
            env_plain['ir.actions.server'].browse(self.cron.ir_actions_server_id.id).run()
        with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
            env_plain['ir.actions.server'].browse(self.code_action.id).run()
        # The Primary Owner can still run it, and the job's user cannot edit it.
        self._env_as(self.owner)['ir.actions.server'].browse(action_id).run()
        with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
            env_plain['ir.cron'].browse(job.id).write({'code': 'env.user.write({})'})

    def test_job_exemption_needs_an_active_job_of_a_non_bootstrap_user(self):
        Cron = self.env['ir.cron']
        idle = Cron.create(dict(self._cron_vals('M1 idle job'), user_id=self.plain.id))  # active=False
        with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
            self._env_as(self.plain)['ir.actions.server'].browse(idle.ir_actions_server_id.id).run()
        admin_job = Cron.create(dict(self._cron_vals('M1 admin job'), active=True, user_id=self.admin_user.id))
        with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
            self._env_as(self.admin_user)['ir.actions.server'].browse(admin_job.ir_actions_server_id.id).run()

    def test_job_exemption_covers_the_child_actions_of_its_own_job_only(self):
        child = self.env['ir.actions.server'].create({
            'name': 'M1 job child', 'model_id': self.partner_model.id, 'state': 'code', 'code': 'pass',
        })
        job = self.env['ir.cron'].create(dict(
            self._cron_vals('M1 multi job'),
            active=True, user_id=self.plain.id, state='multi', child_ids=[Command.link(child.id)],
        ))
        env_plain = self._env_as(self.plain)
        env_plain['ir.actions.server'].browse(job.ir_actions_server_id.id).run()
        env_plain['ir.actions.server'].browse(child.id).run()  # the runner calls each child's run() in turn
        with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
            env_plain['ir.actions.server'].browse(self.code_action.id).run()
        with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
            self._env_as(self.sysop)['ir.actions.server'].browse(child.id).run()


@tagged('post_install', '-at_install')
class TestTechnicalModelsGuardBeforeBinding(_PrimaryOwnerCase):
    """Before any Primary Owner exists the fixtures of earlier suites keep working; the bootstrap admin never does."""

    def setUp(self):
        super().setUp()
        self.settings_model.get_settings().write({'primary_security_admin_user_id': False})
        self.admin_user.write({'group_ids': [Command.link(self.group_system.id)]})

    def test_system_user_works_but_bootstrap_admin_is_refused(self):
        created = self._env_as(self.sysop)['ir.cron'].create(self._cron_vals('M1 legacy cron'))
        created.write({'name': 'M1 legacy cron renamed'})
        created.unlink()
        with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
            self._env_as(self.admin_user)['ir.cron'].create(self._cron_vals('M1 bootstrap cron'))

    def test_bound_admin_without_the_group_is_the_only_one_allowed(self):
        self.settings_model.get_settings().write({'primary_security_admin_user_id': self.owner.id})
        unshipped = self.env['ir.actions.server'].create({
            'name': 'M1 bound-only code action', 'model_id': self.partner_model.id, 'state': 'code', 'code': 'pass',
        })
        with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
            self._env_as(self.sysop)['ir.cron'].create(self._cron_vals('M1 other cron'))
        with self.assertRaisesRegex(AccessError, _TECHNICAL_REFUSAL):
            self._env_as(self.sysop)['ir.actions.server'].browse(unshipped.id).run()
        self.owner.write({'group_ids': [Command.link(self.group_system.id)]})
        self._env_as(self.owner)['ir.cron'].create(self._cron_vals('M1 bound cron'))
        self._env_as(self.owner)['ir.actions.server'].browse(unshipped.id).run()


@tagged('post_install', '-at_install')
class TestSystemGrantGuardBeforeBinding(_PrimaryOwnerCase):
    """Before a Primary Owner holds the group, only the bootstrap admin hands out system rights, never a bound admin."""

    def setUp(self):
        super().setUp()
        self.assertFalse(self.settings_model._active_primary_owner_holders())
        self.settings_model.get_settings().write({'primary_security_admin_user_id': self.owner.id})
        self.admin_user.write({'group_ids': [Command.link(self.group_system.id)]})
        self.carrier = self.env['res.groups'].create({
            'name': 'M1 Pre-bind Carrier of System Administrator',
            'implied_ids': [Command.link(self.group_system.id)],
        })
        self.group_sales = self.env.ref('alter3d_security.group_alter3d_sales')

    def test_bound_admin_cannot_grant_system_rights_directly_or_through_a_carrier(self):
        owner_users = self._env_as(self.owner)['res.users']
        for vals in (
            {'group_ids': [Command.link(self.group_system.id)]},
            {'group_ids': [Command.set([self.group_system.id])]},
            {'group_ids': [Command.link(self.carrier.id)]},
            {'group_ids': [Command.link(self.group_erp_manager.id)]},
            {'role': 'group_system'},
            {'sel_groups_1_2': 1},
            {'in_group_5': True},
        ):
            with self.subTest(vals=vals), self.assertRaises(AccessError):
                owner_users.browse(self.plain.id).write(vals)
        with self.assertRaises(AccessError):
            owner_users.with_context(no_reset_password=True).create({
                'name': 'M1 Carrier Holder',
                'login': 'm1_carrier_holder',
                'company_id': self.company.id,
                'company_ids': [Command.set([self.company.id])],
                'group_ids': [Command.set([self.carrier.id])],
            })
        self.assertFalse(self.env['res.users'].sudo().search_count([('login', '=', 'm1_carrier_holder')]))
        self.plain.invalidate_recordset()
        self.assertNotIn(self.group_system, self.plain.all_group_ids)

        # Control: the same actor still hands out ordinary roles.
        owner_users.browse(self.plain.id).write({'group_ids': [Command.link(self.group_sales.id)]})
        self.assertIn(self.group_sales, self.plain.group_ids)

    def test_bound_admin_and_erp_manager_cannot_widen_system_groups_from_the_group_side(self):
        """MED-2: res.groups create/write must follow the same rule as res.users before a holder exists."""
        harmless = self.env['res.groups'].create({'name': 'M1 Pre-bind Harmless Group'})
        # The bound security admin edits groups only through the Access Rights ACL, so it holds that group here.
        self.owner.write({'group_ids': [Command.link(self.group_erp_manager.id)]})
        # Membership writes on the system groups themselves are first stopped by `_assert_security_admin`
        # for anyone who is neither the bootstrap admin nor the bound admin.
        membership_refusal = '%s|only Primary Security Admin' % _SYSTEM_GRANT_REFUSAL
        for actor in (self.owner, self.erp_manager):
            groups = self._env_as(actor)['res.groups']
            with self.subTest(actor=actor.login):
                for system_group in (self.group_system, self.group_erp_manager):
                    with self.subTest(implied=system_group.display_name), \
                            self.assertRaisesRegex(AccessError, _SYSTEM_GRANT_REFUSAL):
                        groups.browse(harmless.id).write({'implied_ids': [Command.link(system_group.id)]})
                with self.assertRaisesRegex(AccessError, _SYSTEM_GRANT_REFUSAL):
                    groups.create({
                        'name': 'M1 Pre-bind New Carrier %s' % actor.login,
                        'implied_ids': [Command.link(self.group_system.id)],
                    })
                with self.assertRaisesRegex(AccessError, _SYSTEM_GRANT_REFUSAL):
                    groups.browse(self.carrier.id).write({'user_ids': [Command.link(self.plain.id)]})
                for target in (self.group_system, self.group_erp_manager):
                    with self.subTest(members_of=target.display_name), \
                            self.assertRaisesRegex(AccessError, membership_refusal):
                        groups.browse(target.id).write({'user_ids': [Command.link(self.plain.id)]})
        harmless.invalidate_recordset()
        self.plain.invalidate_recordset()
        self.assertNotIn(self.group_system, harmless.all_implied_ids)
        self.assertNotIn(self.group_system, self.plain.all_group_ids)
        self.assertNotIn(self.group_erp_manager, self.plain.all_group_ids)
        self.assertFalse(self.env['res.groups'].search_count([('name', 'like', 'M1 Pre-bind New Carrier')]))

        # Control: the same actors still edit groups that touch no system door.
        self._env_as(self.owner)['res.groups'].browse(harmless.id).write({'name': 'M1 Pre-bind Harmless Renamed'})
        self.assertEqual(harmless.name, 'M1 Pre-bind Harmless Renamed')

    def test_bootstrap_admin_keeps_its_authority_until_a_primary_owner_is_bound(self):
        admin_users = self._env_as(self.admin_user)['res.users']
        admin_users.browse(self.plain.id).write({'group_ids': [Command.link(self.carrier.id)]})
        self.plain.invalidate_recordset()
        self.assertIn(self.group_system, self.plain.all_group_ids)
        # The group-side door follows the user-side one: the bootstrap admin may still use it before the bind.
        admin_groups = self._env_as(self.admin_user)['res.groups']
        created = admin_groups.create({
            'name': 'M1 Pre-bind Carrier By Bootstrap', 'implied_ids': [Command.link(self.group_system.id)],
        })
        self.assertIn(self.group_system, created.all_implied_ids)
        spare = self.env['res.groups'].create({'name': 'M1 Pre-bind Spare Group'})
        admin_groups.browse(spare.id).write({'implied_ids': [Command.link(self.group_erp_manager.id)]})
        self.assertIn(self.group_erp_manager, spare.all_implied_ids)

    def test_bootstrap_admin_cannot_modify_superuser_id_even_before_the_bind(self):
        """LOW-1: no non-console caller edits uid 1, whoever they are and whatever else the batch holds."""
        root = self.env.ref('base.user_root')
        admin_users = self._env_as(self.admin_user)['res.users']
        with self.assertRaisesRegex(AccessError, _SUPERUSER_REFUSAL):
            admin_users.browse(SUPERUSER_ID).write({'group_ids': [Command.clear()]})
        with self.assertRaisesRegex(AccessError, _SUPERUSER_REFUSAL):
            admin_users.browse([SUPERUSER_ID, self.plain.id]).write({'group_ids': [Command.link(self.group_sales.id)]})
        root.invalidate_recordset()
        self.plain.invalidate_recordset()
        self.assertIn(self.group_system, root.all_group_ids)
        self.assertNotIn(self.group_sales, self.plain.group_ids)


@tagged('post_install', '-at_install')
class TestPrimaryOwnerEmailPartnerAndResetRoutes(_PrimaryOwnerCase):
    """M-1 second route: email, contact card and reset links are part of the Primary Owner account."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._bind_owner()
        cls.customer = cls.env['res.partner'].create({
            'name': 'M1 Client Synthetic',
            'email': 'client@synthetic.alter3d.local',
            'company_id': cls.company.id,
        })

    def test_bootstrap_admin_cannot_redirect_the_owner_email_or_2fa(self):
        admin_env = self._env_as(self.admin_user)
        email_before = self.owner.email
        for vals in (
            {'email': 'attacker@evil.test'},
            {'notification_type': 'inbox'},
            {'totp_secret': 'JBSWY3DPEHPK3PXP'},
            {'signup_type': 'reset'},
        ):
            with self.assertRaisesRegex(AccessError, _PRIMARY_REFUSAL):
                admin_env['res.users'].browse(self.owner.id).write(vals)
        self.owner.invalidate_recordset()
        self.assertEqual(self.owner.email, email_before)

    def test_non_holders_cannot_edit_or_delete_the_owner_contact_card(self):
        """A system administrator who is not the Primary Owner passes the older contact rule, so only this guard stops them."""
        partner = self.owner.partner_id
        env_sysop = self._env_as(self.sysop)
        email_before = partner.email
        for vals in (
            {'email': 'attacker@evil.test'},
            {'phone': '0550000000'},
            {'mobile': '0660000000'},
            {'active': False},
            {'parent_id': self.customer.id},
            {'signup_type': 'reset'},
        ):
            with self.assertRaisesRegex(AccessError, _PRIMARY_REFUSAL):
                env_sysop['res.partner'].browse(partner.id).write(vals)
        with self.assertRaisesRegex(AccessError, _PRIMARY_REFUSAL):
            env_sysop['res.partner'].browse(partner.id).signup_prepare()
        with self.assertRaisesRegex(AccessError, _PRIMARY_REFUSAL):
            env_sysop['res.partner'].browse(partner.id).unlink()
        partner.invalidate_recordset()
        self.assertEqual(partner.email, email_before)
        self.assertTrue(partner.active)

        env_sysop['res.partner'].browse(self.customer.id).write({'email': 'client.new@synthetic.alter3d.local'})
        self.assertEqual(self.customer.email, 'client.new@synthetic.alter3d.local')

    def test_owner_and_server_console_can_still_edit_the_owner_contact_card(self):
        partner = self.owner.partner_id
        self._env_as(self.owner)['res.partner'].browse(partner.id).write({'phone': '0550000001'})
        self.assertEqual(partner.phone, '0550000001')
        self.owner.write({'email': 'm1.owner.new@synthetic.alter3d.local'})
        self.assertEqual(self.owner.email, 'm1.owner.new@synthetic.alter3d.local')

    def test_reset_routes_refuse_non_holders_and_keep_the_public_flow(self):
        for actor in (self.plain, self.admin_user):
            users = self._env_as(actor)['res.users']
            with self.assertRaisesRegex(AccessError, _PRIMARY_REFUSAL):
                users.browse(self.owner.id).action_reset_password()
            with self.assertRaisesRegex(AccessError, _PRIMARY_REFUSAL):
                users.browse(self.owner.id)._action_reset_password(signup_type='reset')
            with self.assertRaisesRegex(AccessError, _PRIMARY_REFUSAL):
                users.reset_password(self.owner.login)

        public_users = self.env['res.users'].with_user(self.env.ref('base.public_user')).sudo()
        self.assertTrue(public_users.reset_password(self.owner.login))

        # Even while signup_type is active ('reset'), non-holders cannot read or mint the Primary Owner's token.
        self.assertEqual(self.owner.partner_id.sudo().signup_type, 'reset')
        for actor in (self.plain, self.sysop, self.admin_user):
            partner_env = self._env_as(actor)['res.partner'].browse(self.owner.partner_id.id)
            with self.assertRaisesRegex(AccessError, _PRIMARY_REFUSAL):
                partner_env._get_signup_url()
            with self.assertRaisesRegex(AccessError, _PRIMARY_REFUSAL):
                partner_env._get_signup_url_for_action()
            with self.assertRaisesRegex(AccessError, _PRIMARY_REFUSAL):
                partner_env._generate_signup_token()
            with self.assertRaisesRegex(AccessError, _PRIMARY_REFUSAL):
                self._env_as(actor)['res.users'].browse(self.owner.id)._revoke_all_devices()
            with self.assertRaisesRegex(AccessError, _PRIMARY_REFUSAL):
                self._env_as(actor)['res.users'].browse(self.owner.id)._action_revoke_all_devices()
            with self.assertRaisesRegex(AccessError, _PRIMARY_REFUSAL):
                self._env_as(actor)['res.users'].browse(self.owner.id).action_totp_disable()
        # Non-holders cannot attach a shadow user to the Primary Owner's partner_id. Once the owner is bound the
        # bootstrap admin is refused earlier, by _assert_security_admin, even when the console hands it system rights back.
        self.admin_user.write({'group_ids': [Command.link(self.group_system.id)]})
        admin_users = self._env_as(self.admin_user)['res.users']
        with self.assertRaisesRegex(AccessError, _PRIMARY_REFUSAL):
            admin_users.with_context(no_reset_password=True).create({
                'name': 'Shadow Pwn',
                'login': 'shadow_pwn_admin',
                'partner_id': self.owner.partner_id.id,
                'company_id': self.company.id,
                'company_ids': [Command.set([self.company.id])],
            })
        with self.assertRaisesRegex(AccessError, _PRIMARY_REFUSAL):
            admin_users.browse(self.plain.id).write({'partner_id': self.owner.partner_id.id})
        sysop_users = self._env_as(self.sysop)['res.users']
        with self.assertRaises(AccessError):
            sysop_users.with_context(no_reset_password=True).create({
                'name': 'Shadow Pwn Sysop',
                'login': 'shadow_pwn_sysop',
                'partner_id': self.owner.partner_id.id,
                'company_id': self.company.id,
                'company_ids': [Command.set([self.company.id])],
            })
        with self.assertRaises(AccessError):
            sysop_users.browse(self.plain.id).write({'partner_id': self.owner.partner_id.id})

        # Stock Odoo needs erp_manager to read signup_type; with it the Primary Owner passes the guard.
        self.owner.write({'group_ids': [Command.link(self.group_erp_manager.id)]})
        self.assertTrue(self._env_as(self.owner)['res.users'].browse(self.owner.id).action_reset_password())
        self.assertIn('/web/reset_password', self._env_as(self.owner)['res.partner'].browse(self.owner.partner_id.id)._get_signup_url())
