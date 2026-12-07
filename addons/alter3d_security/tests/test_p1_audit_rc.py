import json
import uuid

import odoo
from odoo import Command, SUPERUSER_ID, api
from odoo.exceptions import AccessError, ValidationError
from odoo.service.model import call_kw
from odoo.tests.common import TransactionCase, tagged

from .common_rc import (
    assert_company_validator_reflection,
    assert_no_sentinel_leak,
    assert_state_unchanged,
    assert_two_company_isolation,
    run_two_cursor_race,
)


@tagged('post_install', '-at_install')
class TestPhase1AuditAndRC(TransactionCase):
    """P1-04 & RC-1..RC-9: Hash-chained audit log, user lifecycle guard, leaks, and reflection."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.company_b = cls.env.ref('alter3d_core.company_alter_candle_synthetic')
        cls.admin_user = cls.env.ref('base.user_admin')
        cls.settings = cls.env['alter3d.security.settings'].get_settings()

        cls.group_owner = cls.env.ref('alter3d_security.group_alter3d_owner')
        cls.group_manager = cls.env.ref('alter3d_security.group_alter3d_manager')
        cls.group_partner = cls.env.ref('alter3d_security.group_alter3d_partner')
        cls.group_finance = cls.env.ref('alter3d_security.group_alter3d_finance')
        cls.group_sales = cls.env.ref('alter3d_security.group_alter3d_sales')
        cls.group_reporting = cls.env.ref('alter3d_security.group_alter3d_reporting')

        Users = cls.env['res.users']
        cls.owner1 = Users.create({
            'name': 'Audit Owner 1 Co A',
            'login': 'p1_aud_owner1',
            'email': 'p1.aud.owner1@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_b = Users.create({
            'name': 'Audit Owner Co B',
            'login': 'p1_aud_owner_b',
            'email': 'p1.aud.owner.b@synthetic.alter3d.local',
            'company_id': cls.company_b.id,
            'company_ids': [Command.set([cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_dual = Users.create({
            'name': 'Audit Owner Dual',
            'login': 'p1_aud_owner_dual',
            'email': 'p1.aud.owner.dual@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id, cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.manager_a = Users.create({
            'name': 'Audit Manager Co A',
            'login': 'p1_aud_manager_a',
            'email': 'p1.aud.mgr.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_manager.id])],
        })
        cls.partner_a = Users.create({
            'name': 'Audit Partner Co A',
            'login': 'p1_aud_partner_a',
            'email': 'p1.aud.partner.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_partner.id])],
        })
        cls.finance_a = Users.create({
            'name': 'Audit Finance Co A',
            'login': 'p1_aud_finance_a',
            'email': 'p1.aud.fin.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_finance.id])],
        })
        cls.sales_a = Users.create({
            'name': 'Audit Sales Co A',
            'login': 'p1_aud_sales_a',
            'email': 'p1.aud.sales.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_sales.id])],
        })
        cls.reporting_a = Users.create({
            'name': 'Audit Reporting Co A',
            'login': 'p1_aud_reporting_a',
            'email': 'p1.aud.rep.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_reporting.id])],
        })

        cls.settings.with_user(cls.admin_user).write({
            'primary_security_admin_user_id': cls.owner1.id,
        })

    def test_01_audit_immutability_chain_redaction_and_owner_only_read(self):
        """P1-04 / RC-3 / RC-4: Audit log append-only (even sudo), SHA-256 chain, redaction, Owner-only read."""
        AuditLog = self.env['alter3d.audit.log']
        phone_sentinel = '0555998877'
        token_sentinel = 'TOK_SYNTHETIC_9911'

        e1 = AuditLog.log_event(
            company=self.company_a,
            event_code='AUDIT_PROBE_1',
            summary=f'Probe phone {phone_sentinel} and token={token_sentinel}',
            res_model='alter3d.security.settings',
            res_id=self.settings.id,
            details={
                'password': 'dummy_secret_password',
                'api_token': token_sentinel,
                'secret_key': 'super_secret',
                'customer_phone': phone_sentinel,
                'safe_note': 'OK',
            },
            actor_user=self.owner1,
        )
        e2 = AuditLog.log_event(
            company=self.company_a,
            event_code='AUDIT_PROBE_2',
            summary='Second event in chain',
            actor_user=self.owner1,
        )
        eb = AuditLog.log_event(
            company=self.company_b,
            event_code='AUDIT_PROBE_B',
            summary='Company B event',
            actor_user=self.owner_b,
        )

        # Verify chain link & redaction
        self.assertEqual(e2.prev_hash, e1.entry_hash)
        self.assertEqual(e2.seq_num, e1.seq_num + 1)
        self.assertNotIn(phone_sentinel, e1.summary)
        self.assertNotIn(token_sentinel, e1.summary)
        self.assertNotIn(phone_sentinel, e1.details_json)
        self.assertNotIn(token_sentinel, e1.details_json)
        parsed = json.loads(e1.details_json)
        self.assertEqual(parsed['password'], '[REDACTED]')
        self.assertEqual(parsed['api_token'], '[REDACTED]')
        self.assertEqual(parsed['secret_key'], '[REDACTED]')
        self.assertEqual(parsed['customer_phone'], '[REDACTED]')
        self.assertEqual(parsed['safe_note'], 'OK')
        self.assertGreaterEqual(AuditLog.verify_company_chain(self.company_a), 2)

        # Tamper detection on SQL level (inside savepoint so it rolls back cleanly)
        self.env.flush_all()
        with self.env.cr.savepoint():
            self.env.cr.execute(
                "UPDATE alter3d_audit_log SET summary = 'TAMPERED' WHERE id = %s",
                (e1.id,),
            )
            e1.invalidate_recordset()
            with self.assertRaises(ValidationError):
                AuditLog.verify_company_chain(self.company_a)
        e1.invalidate_recordset()

        # Append-only immutability even under sudo() and SUPERUSER_ID
        for rec in (e1, e2):
            with self.assertRaises(AccessError):
                rec.with_user(self.owner1).write({'summary': 'hacked'})
            with self.assertRaises(AccessError):
                rec.sudo().write({'summary': 'hacked'})
            with self.assertRaises(AccessError):
                rec.with_user(SUPERUSER_ID).write({'summary': 'hacked'})
            with self.assertRaises(AccessError):
                rec.with_user(self.owner1).unlink()
            with self.assertRaises(AccessError):
                rec.sudo().unlink()
            with self.assertRaises(AccessError):
                rec.with_user(SUPERUSER_ID).unlink()

        # Ordinary users cannot create audit logs via RPC/ORM
        for actor in (self.owner1, self.manager_a, self.partner_a, self.finance_a, self.sales_a, self.reporting_a):
            with self.assertRaises(AccessError):
                AuditLog.with_user(actor).create({
                    'company_id': self.company_a.id,
                    'event_code': 'FORGED',
                    'summary': 'Forged',
                })

        # Non-owner roles denied read on alter3d.audit.log
        for non_owner in (self.manager_a, self.partner_a, self.finance_a, self.sales_a, self.reporting_a):
            with self.assertRaises(AccessError):
                AuditLog.with_user(non_owner).search([])

        # RC-3 cross-company visibility for Owners
        assert_two_company_isolation(
            self,
            'alter3d.audit.log',
            e1,
            eb,
            {'only_a': self.owner1, 'only_b': self.owner_b, 'dual': self.owner_dual},
            self.company_a,
            self.company_b,
            read_fields=['id', 'event_code', 'summary'],
        )

    def test_02_user_lifecycle_unlink_blocked_and_self_service_preserved(self):
        """P1-04: Block res.users.unlink for everyone including admin; allow disable/enable & self-service."""
        target = self.env['res.users'].create({
            'name': 'Lifecycle Target User',
            'login': 'p1_lifecycle_target',
            'email': 'p1.lifecycle@synthetic.alter3d.local',
            'company_id': self.company_a.id,
            'company_ids': [Command.set([self.company_a.id])],
            'group_ids': [Command.set([self.group_sales.id])],
        })

        # Unlink blocked for everyone including Primary Security Admin, bootstrap admin, and SUPERUSER_ID
        for actor in (self.owner1, self.manager_a, self.admin_user, self.env.user):
            with self.assertRaises(AccessError):
                target.with_user(actor).unlink()
        with self.assertRaises(AccessError):
            target.sudo().unlink()
        with self.assertRaises(AccessError):
            self.env['res.users.deletion'].sudo().create({'user_id': target.id})

        # Disable / re-enable allowed ONLY for Primary Security Admin or bootstrap admin
        for bad_actor in (self.manager_a, self.finance_a, self.sales_a):
            with self.assertRaises(AccessError):
                target.with_user(bad_actor).write({'active': False})

        target.with_user(self.owner1).write({'active': False})
        self.assertFalse(target.active)
        target.with_user(self.admin_user).write({'active': True})
        self.assertTrue(target.active)

        # Permitted self-service profile edit (tz) succeeds; unauthorized self-switch to Company B refused
        self.sales_a.with_user(self.sales_a).write({'tz': 'Africa/Algiers'})
        self.assertEqual(self.sales_a.tz, 'Africa/Algiers')
        with self.assertRaises(AccessError):
            self.sales_a.with_user(self.sales_a).write({'company_id': self.company_b.id})

    def test_03_rc4_refusal_and_log_leak_scan_and_rc9_reflection(self):
        """RC-4 & RC-9: Refusals do not leak foreign data/sentinels, and RC-9 reflection passes."""
        assert_company_validator_reflection(self, self.env, ('alter3d.',))

        foreign_sentinel = 'SECRET_CO_B_WH_9921'
        wh_b = self.env['stock.warehouse'].sudo().create({
            'name': foreign_sentinel,
            'code': 'SCB9',
            'company_id': self.company_b.id,
        })
        assert_no_sentinel_leak(
            self,
            self.env,
            [foreign_sentinel],
            lambda: self.env['stock.warehouse'].with_user(self.sales_a).browse(wh_b.id).read(['name']),
        )

    def test_04_private_rpc_helpers_blocked_for_call_kw(self):
        """Finding 2 regression: log_event, verify_company_chain, and get_settings are @api.private over RPC."""
        for actor in (self.sales_a, self.owner1, self.admin_user):
            audit_model = self.env['alter3d.audit.log'].with_user(actor)
            settings_model = self.env['alter3d.security.settings'].with_user(actor)

            exc = assert_state_unchanged(
                self,
                self.env,
                ['alter3d.audit.log'],
                lambda m=audit_model: call_kw(
                    m,
                    'log_event',
                    [self.company_b.id, 'FORGED_RPC', 'Forged via RPC'],
                    {},
                ),
            )
            self.assertIsInstance(exc, AccessError)
            with self.assertRaises(AccessError):
                call_kw(audit_model, 'verify_company_chain', [self.company_b.id], {})
            with self.assertRaises(AccessError):
                call_kw(settings_model, 'get_settings', [], {})

    def test_05_forged_install_mode_cannot_bypass_or_silence_security_audit(self):
        """Carry-forward F1 regression: client install_mode=True neither bypasses guards nor suppresses audit logs."""
        forged_ctx = {'context': {'install_mode': True}}
        sales_env = self.env(user=self.sales_a.id)
        mgr_env = self.env(user=self.manager_a.id)
        owner1_env = api.Environment(self.env.cr, self.owner1.id, {'allowed_company_ids': [self.company_a.id]})
        admin_env = api.Environment(self.env.cr, self.admin_user.id, {'allowed_company_ids': [self.company_a.id]})

        # Create a shareholding row via Ownership Event so we can test shareholding designation write too
        ev = owner1_env['alter3d.ownership.event'].create({
            'company_id': self.company_a.id,
            'reason': 'Carry-forward regression setup',
            'line_ids': [Command.create({
                'founder_name': 'Owner 1 Share',
                'partner_user_id': self.owner1.id,
                'target_share_pct': 100.0,
                'is_designated_approver': True,
            })],
        })
        ev.with_company(self.company_a).action_approve()
        share_rec = self.env['alter3d.company.shareholding'].sudo().search([
            ('company_id', '=', self.company_a.id),
            ('partner_user_id', '=', self.owner1.id),
        ], limit=1)

        # Unauthorized actors cannot bypass Phase 1 guards using install_mode=True
        for bad_env in (sales_env, mgr_env):
            with self.assertRaises(AccessError):
                call_kw(
                    bad_env['res.users'],
                    'create',
                    [[{
                        'name': 'Forged Install User',
                        'login': f'forged_{bad_env.user.login}',
                        'company_id': self.company_a.id,
                        'company_ids': [[6, 0, [self.company_a.id]]],
                    }]],
                    forged_ctx,
                )
            with self.assertRaises(AccessError):
                call_kw(bad_env['res.users'], 'write', [[self.sales_a.id], {'active': False}], forged_ctx)
            with self.assertRaises(AccessError):
                call_kw(
                    bad_env['alter3d.security.settings'],
                    'write',
                    [[self.settings.id], {'primary_security_admin_user_id': self.sales_a.id}],
                    forged_ctx,
                )
            with self.assertRaises(AccessError):
                call_kw(
                    bad_env['res.company'],
                    'write',
                    [[self.company_a.id], {'user_ids': [[4, self.sales_a.id]]}],
                    forged_ctx,
                )
            with self.assertRaises(AccessError):
                call_kw(
                    bad_env['alter3d.company.shareholding'],
                    'write',
                    [[share_rec.id], {'is_designated_approver': False}],
                    forged_ctx,
                )

        # Authorized actors still emit audit log entries even when client passes install_mode=True
        AuditLog = self.env['alter3d.audit.log'].sudo()
        created_uid = call_kw(
            owner1_env['res.users'],
            'create',
            [[{
                'name': 'Audited Under Install Mode',
                'login': 'p1_audited_install_mode_user',
                'email': 'p1.audited.install@synthetic.alter3d.local',
                'company_id': self.company_a.id,
                'company_ids': [[6, 0, [self.company_a.id]]],
                'group_ids': [[6, 0, [self.group_sales.id]]],
            }]],
            forged_ctx,
        )[0]
        self.assertTrue(AuditLog.search([
            ('event_code', '=', 'USER_CREATED'),
            ('res_model', '=', 'res.users'),
            ('res_id', '=', created_uid),
        ], limit=1))

        call_kw(owner1_env['res.users'], 'write', [[created_uid], {'active': False}], forged_ctx)
        self.assertTrue(AuditLog.search([
            ('event_code', '=', 'USER_DISABLED'),
            ('res_model', '=', 'res.users'),
            ('res_id', '=', created_uid),
        ], limit=1))

        call_kw(
            owner1_env['res.company'],
            'write',
            [[self.company_a.id], {'user_ids': [[4, created_uid]]}],
            forged_ctx,
        )
        self.assertTrue(AuditLog.search([
            ('event_code', '=', 'COMPANY_USER_GRANTS_CHANGED'),
            ('res_model', '=', 'res.company'),
            ('res_id', '=', self.company_a.id),
        ], limit=1))

        call_kw(
            owner1_env['alter3d.company.shareholding'],
            'write',
            [[share_rec.id], {'is_designated_approver': False}],
            forged_ctx,
        )
        self.assertTrue(AuditLog.search([
            ('event_code', '=', 'FOUNDER_DESIGNATION_CHANGED'),
            ('res_model', '=', 'alter3d.company.shareholding'),
            ('res_id', '=', share_rec.id),
        ], limit=1))

        call_kw(
            admin_env['alter3d.security.settings'],
            'write',
            [[self.settings.id], {'primary_security_admin_user_id': False}],
            forged_ctx,
        )
        self.assertTrue(AuditLog.search([
            ('event_code', '=', 'SECURITY_ADMIN_CHANGED'),
            ('res_model', '=', 'alter3d.security.settings'),
            ('res_id', '=', self.settings.id),
        ], limit=1))
        admin_env['alter3d.security.settings'].browse(self.settings.id).write({
            'primary_security_admin_user_id': self.owner1.id,
        })


@tagged('post_install', '-at_install')
class TestPhase1ConcurrencyRC7(TransactionCase):
    """RC-7: Real 2-cursor PostgreSQL concurrency verification without shared TransactionCase locks."""

    def test_01_rc7_two_cursor_postgresql_concurrency_audit_and_ownership(self):
        """RC-7: Real 2-cursor concurrent PostgreSQL transactions serialize audit seq_num & ownership events."""
        dbname = self.env.cr.dbname
        pool = odoo.sql_db.db_connect(dbname)
        tag = uuid.uuid4().hex[:8]

        with pool.cursor() as setup_cr:
            setup_env = api.Environment(setup_cr, SUPERUSER_ID, {})
            settings = setup_env['alter3d.security.settings'].get_settings()
            orig_admin_id = settings.primary_security_admin_user_id.id
            co = setup_env['res.company'].create({
                'name': f'RC7 Concurrent Co {tag}',
                'currency_id': setup_env.ref('base.DZD').id,
                'country_id': setup_env.ref('base.dz').id,
            })
            grp_owner = setup_env.ref('alter3d_security.group_alter3d_owner')
            actor = setup_env['res.users'].create({
                'name': f'RC7 Founder {tag}',
                'login': f'rc7_founder_{tag}',
                'email': f'rc7.{tag}@synthetic.alter3d.local',
                'company_id': co.id,
                'company_ids': [Command.set([co.id])],
                'group_ids': [Command.set([grp_owner.id])],
            })
            setup_env.ref('base.user_root').write({'company_ids': [Command.link(co.id)]})
            settings.write({'primary_security_admin_user_id': actor.id})
            init_ev = setup_env['alter3d.ownership.event'].create({
                'company_id': co.id,
                'reason': 'RC7 initial split',
                'line_ids': [Command.create({
                    'founder_name': f'RC7 Founder {tag}',
                    'partner_user_id': actor.id,
                    'target_share_pct': 100.0,
                    'is_designated_approver': True,
                })],
            })
            actor_env = api.Environment(setup_cr, actor.id, {'allowed_company_ids': [co.id]})
            actor_env['alter3d.ownership.event'].browse(init_ev.id).with_company(co.id).action_approve()

            ev1 = setup_env['alter3d.ownership.event'].create({
                'company_id': co.id,
                'reason': 'RC7 concurrent event 1',
                'line_ids': [Command.create({
                    'founder_name': f'RC7 Founder {tag}',
                    'partner_user_id': actor.id,
                    'target_share_pct': 70.0,
                    'is_designated_approver': True,
                })],
            })
            co_id, actor_id, ev1_id = co.id, actor.id, ev1.id
            setup_cr.commit()

        try:
            # Race 1: Two concurrent real cursors append to alter3d.audit.log for the same company
            def _append_audit_1(cr, barrier):
                c_env = api.Environment(cr, SUPERUSER_ID, {})
                if barrier is not None:
                    barrier.wait()
                return c_env['alter3d.audit.log'].log_event(
                    company=co_id,
                    event_code='RC7_RACE_1',
                    summary='Concurrent audit entry 1',
                    actor_user=c_env['res.users'].browse(actor_id),
                ).seq_num

            def _append_audit_2(cr, barrier):
                c_env = api.Environment(cr, SUPERUSER_ID, {})
                if barrier is not None:
                    barrier.wait()
                return c_env['alter3d.audit.log'].log_event(
                    company=co_id,
                    event_code='RC7_RACE_2',
                    summary='Concurrent audit entry 2',
                    actor_user=c_env['res.users'].browse(actor_id),
                ).seq_num

            res_audit, err_audit = run_two_cursor_race(
                dbname,
                _append_audit_1,
                _append_audit_2,
                retry_serialization=True,
                registry=self.env.registry,
            )
            self.assertEqual(err_audit, [None, None], f'RC-7 audit race errors: {err_audit}')
            self.assertEqual(len(set(res_audit)), 2)

            # Race 2: Two concurrent real cursors race to approve the SAME draft ownership event ev1
            def _approve_same_1(cr, barrier):
                c_env = api.Environment(cr, actor_id, {'allowed_company_ids': [co_id]})
                if barrier is not None:
                    barrier.wait()
                return c_env['alter3d.ownership.event'].browse(ev1_id).with_company(co_id).action_approve()

            def _approve_same_2(cr, barrier):
                c_env = api.Environment(cr, actor_id, {'allowed_company_ids': [co_id]})
                if barrier is not None:
                    barrier.wait()
                return c_env['alter3d.ownership.event'].browse(ev1_id).with_company(co_id).action_approve()

            res_ev, err_ev = run_two_cursor_race(
                dbname,
                _approve_same_1,
                _approve_same_2,
                retry_serialization=True,
                registry=self.env.registry,
            )
            winners = [r for r in res_ev if r is True]
            losers = [e for e in err_ev if e is not None]
            self.assertEqual(len(winners), 1, f'RC-7 expected 1 winner, got {res_ev} / {err_ev}')
            self.assertEqual(len(losers), 1, f'RC-7 expected 1 clean refusal, got {res_ev} / {err_ev}')

            with pool.cursor() as verify_cr:
                v_env = api.Environment(verify_cr, SUPERUSER_ID, {})
                chain_len = v_env['alter3d.audit.log'].verify_company_chain(co_id)
                self.assertGreaterEqual(chain_len, 4)
        finally:
            with pool.cursor() as restore_cr:
                r_env = api.Environment(restore_cr, SUPERUSER_ID, {})
                r_env['alter3d.security.settings'].get_settings().write({
                    'primary_security_admin_user_id': orig_admin_id or False,
                })
                restore_cr.commit()
