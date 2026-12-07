from odoo import Command, SUPERUSER_ID, api
from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase, tagged

from .common_rc import (
    assert_all_write_routes_refused,
    assert_state_forge_refused,
    assert_state_unchanged,
)


@tagged('post_install', '-at_install')
class TestPhase1FoundersAndPartnerOps(TransactionCase):
    """P1-03 / R-02: Locked 60%/40% shareholding via Ownership Events vs 1-click Partner Operations."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.company_b = cls.env.ref('alter3d_core.company_alter_candle_synthetic')
        cls.admin_user = cls.env.ref('base.user_admin')
        cls.settings = cls.env['alter3d.security.settings'].get_settings()

        cls.group_owner = cls.env.ref('alter3d_security.group_alter3d_owner')
        cls.group_partner = cls.env.ref('alter3d_security.group_alter3d_partner')
        cls.group_finance = cls.env.ref('alter3d_security.group_alter3d_finance')
        cls.group_sales = cls.env.ref('alter3d_security.group_alter3d_sales')

        Users = cls.env['res.users']
        cls.owner1 = Users.create({
            'name': 'Founder Owner 1 (Synthetic)',
            'login': 'p1_fp_owner1',
            'email': 'p1.fp.owner1@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner2 = Users.create({
            'name': 'Founder Owner 2 (Synthetic)',
            'login': 'p1_fp_owner2',
            'email': 'p1.fp.owner2@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_b = Users.create({
            'name': 'Owner Co B Only',
            'login': 'p1_fp_owner_b',
            'email': 'p1.fp.owner.b@synthetic.alter3d.local',
            'company_id': cls.company_b.id,
            'company_ids': [Command.set([cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.finance_a = Users.create({
            'name': 'Finance Co A',
            'login': 'p1_fp_finance_a',
            'email': 'p1.fp.fin.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_finance.id])],
        })
        cls.partner_a = Users.create({
            'name': 'Partner Viewer A',
            'login': 'p1_fp_partner_a',
            'email': 'p1.fp.partner.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_partner.id])],
        })
        cls.sales_a = Users.create({
            'name': 'Sales Co A',
            'login': 'p1_fp_sales_a',
            'email': 'p1.fp.sales.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_sales.id])],
        })

        cls.settings.with_user(cls.admin_user).write({
            'primary_security_admin_user_id': cls.owner1.id,
        })

    def _create_60_40_draft_event(self, creator):
        return self.env['alter3d.ownership.event'].with_user(creator).with_company(self.company_a).create({
            'company_id': self.company_a.id,
            'reason': 'Initial synthetic equity split 60% / 40%',
            'line_ids': [
                Command.create({
                    'founder_name': 'Founder 1 (Synthetic)',
                    'partner_user_id': self.owner1.id,
                    'target_share_pct': 60.0,
                    'is_designated_approver': True,
                }),
                Command.create({
                    'founder_name': 'Founder 2 (Synthetic)',
                    'partner_user_id': self.owner2.id,
                    'target_share_pct': 40.0,
                    'is_designated_approver': False,
                }),
            ],
        })

    def test_01_shareholding_direct_writes_refused_and_event_updates_60_40(self):
        """P1-03: Direct shareholding edits refused; reasoned Ownership Event updates 60%/40% atomically."""
        Shareholding = self.env['alter3d.company.shareholding']

        # Direct create/write/unlink refused for everyone including owners and admin
        for actor in (self.sales_a, self.finance_a, self.owner2, self.owner1, self.admin_user):
            with self.assertRaises(AccessError):
                Shareholding.with_user(actor).create({
                    'company_id': self.company_a.id,
                    'founder_name': 'Illicit Founder',
                    'share_pct': 50.0,
                })

        # Create reasoned 60/40 draft Ownership Event
        event = self._create_60_40_draft_event(self.owner1)

        # RC-2: Forged state write refused; admin / SUPERUSER_ID / owner2 (not designated yet) refused
        assert_state_forge_refused(self, self.env(user=self.owner2.id), 'alter3d.ownership.event', event, 'action_approve')
        with self.assertRaises(AccessError):
            event.with_user(self.admin_user).with_company(self.company_a).action_approve()
        with self.assertRaises(AccessError):
            event.with_user(SUPERUSER_ID).action_approve()
        with self.assertRaises(AccessError):
            event.with_user(self.owner1).sudo().action_approve()

        # Primary Security Admin (owner1) approves reasoned event -> shareholding updated to 60/40
        event.with_user(self.owner1).with_company(self.company_a).action_approve()
        self.assertEqual(event.state, 'approved')
        self.assertEqual(event.approved_by.id, self.owner1.id)

        shares = Shareholding.sudo().search([('company_id', '=', self.company_a.id)], order='share_pct desc')
        self.assertEqual([(s.founder_name, s.share_pct) for s in shares], [
            ('Founder 1 (Synthetic)', 60.0),
            ('Founder 2 (Synthetic)', 40.0),
        ])

        # Direct share_pct write / unlink on created shareholding rows still refused for everyone
        share_row = shares[0]
        for actor in (self.owner1, self.owner2, self.finance_a, self.admin_user):
            actor_env = api.Environment(
                self.env.cr,
                actor.id,
                {'allowed_company_ids': [self.company_a.id]},
            )
            assert_all_write_routes_refused(
                self,
                actor_env,
                'alter3d.company.shareholding',
                create_vals={'company_id': self.company_a.id, 'founder_name': 'X', 'share_pct': 10.0},
                target_rec=share_row,
                write_vals={'share_pct': 75.0},
                import_fields=['company_id/id', 'founder_name', 'share_pct'],
                import_rows=[[self.company_a.get_external_id()[self.company_a.id], 'X', '10']],
            )

        # RC-1: Child allocation line tampering on approved event is refused
        owner1_env = api.Environment(
            self.env.cr,
            self.owner1.id,
            {'allowed_company_ids': [self.company_a.id]},
        )
        assert_all_write_routes_refused(
            self,
            owner1_env,
            'alter3d.ownership.event',
            target_rec=event,
            write_vals={'reason': 'Tampered'},
            test_copy=False,
            child_write_fn=lambda e_env: e_env['alter3d.ownership.event.line'].create({
                'event_id': event.id,
                'founder_name': 'Sneaky',
                'target_share_pct': 5.0,
            }),
        )
        with self.assertRaises(AccessError):
            event.line_ids[0].with_user(self.owner1).write({'target_share_pct': 99.0})
        with self.assertRaises(AccessError):
            event.line_ids[0].with_user(self.owner1).unlink()

    def test_02_designated_founder_self_approval_and_admin_exclusion(self):
        """P1-03 D2/D3/R1: Designated Founder can approve change; non-admin designation only by Primary Admin."""
        event1 = self._create_60_40_draft_event(self.owner1)
        event1.with_user(self.owner1).with_company(self.company_a).action_approve()

        share_f2 = self.env['alter3d.company.shareholding'].sudo().search([
            ('company_id', '=', self.company_a.id),
            ('partner_user_id', '=', self.owner2.id),
        ])
        # Owner #2 cannot self-designate; only Primary Security Admin or bootstrap admin can designate
        with self.assertRaises(AccessError):
            share_f2.with_user(self.owner2).write({'is_designated_approver': True})

        share_f2.with_user(self.owner1).write({'is_designated_approver': True})
        self.assertTrue(share_f2.is_designated_approver)

        # Now designated Founder 2 CAN approve a reasoned ownership adjustment (55/45, self-approval D2)
        event2 = self.env['alter3d.ownership.event'].with_user(self.owner1).with_company(self.company_a).create({
            'company_id': self.company_a.id,
            'reason': 'Rebalance approved by designated founder 2',
            'line_ids': [
                Command.create({
                    'founder_name': 'Founder 1 (Synthetic)',
                    'partner_user_id': self.owner1.id,
                    'target_share_pct': 55.0,
                    'is_designated_approver': True,
                }),
                Command.create({
                    'founder_name': 'Founder 2 (Synthetic)',
                    'partner_user_id': self.owner2.id,
                    'target_share_pct': 45.0,
                    'is_designated_approver': True,
                }),
            ],
        })
        event2.with_user(self.owner2).with_company(self.company_a).action_approve()
        self.assertEqual(event2.state, 'approved')
        self.assertEqual(event2.approved_by.id, self.owner2.id)

        shares = self.env['alter3d.company.shareholding'].sudo().search([('company_id', '=', self.company_a.id)])
        pct_map = {s.partner_user_id.id: s.share_pct for s in shares}
        self.assertEqual(pct_map, {self.owner1.id: 55.0, self.owner2.id: 45.0})

        # Finding 3 / P1-03 D3 regression: Designated founder (non-Primary-Admin) cannot alter
        # is_designated_approver flags via Ownership Event approval (strip owner1 / grant sales_a).
        ev_d3 = self.env['alter3d.ownership.event'].with_user(self.owner2).with_company(self.company_a).create({
            'company_id': self.company_a.id,
            'reason': 'Attempted designation hijack by non-admin designated founder',
            'line_ids': [
                Command.create({
                    'founder_name': 'Founder 1 (Synthetic)',
                    'partner_user_id': self.owner1.id,
                    'target_share_pct': 50.0,
                    'is_designated_approver': False,
                }),
                Command.create({
                    'founder_name': 'Founder 2 (Synthetic)',
                    'partner_user_id': self.owner2.id,
                    'target_share_pct': 40.0,
                    'is_designated_approver': True,
                }),
                Command.create({
                    'founder_name': 'Sales Hijack Approver',
                    'partner_user_id': self.sales_a.id,
                    'target_share_pct': 10.0,
                    'is_designated_approver': True,
                }),
            ],
        })
        exc = assert_state_unchanged(
            self,
            self.env,
            ['alter3d.company.shareholding'],
            lambda: ev_d3.with_user(self.owner2).with_company(self.company_a).action_approve(),
        )
        self.assertIsInstance(exc, AccessError)
        self.assertEqual(ev_d3.state, 'draft')

        # Removing owner1's designation without granting anyone new is also refused for owner2.
        ev_d3_strip = self.env['alter3d.ownership.event'].with_user(self.owner2).with_company(self.company_a).create({
            'company_id': self.company_a.id,
            'reason': 'Attempted designation removal without Primary Admin',
            'line_ids': [
                Command.create({
                    'founder_name': 'Founder 1 (Synthetic)',
                    'partner_user_id': self.owner1.id,
                    'target_share_pct': 55.0,
                    'is_designated_approver': False,
                }),
                Command.create({
                    'founder_name': 'Founder 2 (Synthetic)',
                    'partner_user_id': self.owner2.id,
                    'target_share_pct': 45.0,
                    'is_designated_approver': False,
                }),
            ],
        })
        exc2 = assert_state_unchanged(
            self,
            self.env,
            ['alter3d.company.shareholding'],
            lambda: ev_d3_strip.with_user(self.owner2).with_company(self.company_a).action_approve(),
        )
        self.assertIsInstance(exc2, AccessError)
        self.assertEqual(ev_d3_strip.state, 'draft')

        # Primary Security Admin (owner1) CAN approve legitimate designation change via Ownership Event.
        ev_d3_strip.with_user(self.owner1).with_company(self.company_a).action_approve()
        self.assertEqual(ev_d3_strip.state, 'approved')
        desig_map = {
            s.partner_user_id.id: s.is_designated_approver
            for s in self.env['alter3d.company.shareholding'].sudo().search([('company_id', '=', self.company_a.id)])
        }
        self.assertEqual(desig_map, {self.owner1.id: False, self.owner2.id: False})

    def test_03_partner_operation_one_click_both_owners_and_shareholding_untouched(self):
        """R-01 / R-02 / RC-2: Either Operational Owner approves Partner Operations in 1 click; 60/40 unchanged."""
        event = self._create_60_40_draft_event(self.owner1)
        event.with_user(self.owner1).with_company(self.company_a).action_approve()

        PartnerOp = self.env['alter3d.partner.operation']
        Shareholding = self.env['alter3d.company.shareholding']

        # Amount <= 0 rejected
        with self.assertRaises(ValidationError):
            PartnerOp.with_user(self.finance_a).with_company(self.company_a).create({
                'company_id': self.company_a.id,
                'partner_label': 'Founder 2 (Synthetic)',
                'operation_type': 'partner_loan',
                'amount': 0.0,
            })

        # Finance prepares a partner loan in draft
        op_loan = PartnerOp.with_user(self.finance_a).with_company(self.company_a).create({
            'company_id': self.company_a.id,
            'partner_user_id': self.owner2.id,
            'partner_label': 'Founder 2 (Synthetic)',
            'operation_type': 'partner_loan',
            'amount': 250000.0,
            'notes': 'Workshop equipment advance (synthetic)',
        })
        self.assertEqual(op_loan.state, 'draft')

        # RC-2: Forged direct state write & unauthorized action_approve refused (Finance, Partner, Sales, admin, su, Co B owner)
        for bad_actor in (self.finance_a, self.partner_a, self.sales_a, self.admin_user):
            bad_env = api.Environment(
                self.env.cr,
                bad_actor.id,
                {'allowed_company_ids': [self.company_a.id]},
            )
            assert_state_forge_refused(
                self,
                bad_env,
                'alter3d.partner.operation',
                op_loan,
                'action_approve',
            )
        with self.assertRaises(AccessError):
            op_loan.with_user(self.owner_b).with_company(self.company_b).action_approve()
        with self.assertRaises(AccessError):
            op_loan.with_user(SUPERUSER_ID).action_approve()
        with self.assertRaises(AccessError):
            op_loan.with_user(self.owner2).sudo().action_approve()

        # Owner #2 approves partner_loan in 1 click!
        op_loan.with_user(self.owner2).with_company(self.company_a).action_approve()
        self.assertEqual(op_loan.state, 'approved')
        self.assertEqual(op_loan.approved_by.id, self.owner2.id)
        self.assertTrue(op_loan.approved_at)

        # Owner #1 also approves a capital_contribution in 1 click!
        op_cap = PartnerOp.with_user(self.owner1).with_company(self.company_a).create({
            'company_id': self.company_a.id,
            'partner_user_id': self.owner1.id,
            'partner_label': 'Founder 1 (Synthetic)',
            'operation_type': 'capital_contribution',
            'amount': 150000.0,
        })
        op_cap.with_user(self.owner1).with_company(self.company_a).action_approve()
        self.assertEqual(op_cap.state, 'approved')
        self.assertEqual(op_cap.approved_by.id, self.owner1.id)

        # Approved partner operations are immutable (RC-1)
        owner1_env = api.Environment(
            self.env.cr,
            self.owner1.id,
            {'allowed_company_ids': [self.company_a.id]},
        )
        assert_all_write_routes_refused(
            self,
            owner1_env,
            'alter3d.partner.operation',
            create_vals={
                'company_id': self.company_a.id,
                'partner_label': 'Forged',
                'operation_type': 'other',
                'amount': 100.0,
                'state': 'approved',
            },
            target_rec=op_loan,
            write_vals={'amount': 999999.0},
            test_copy=False,
        )
        sales_env = api.Environment(
            self.env.cr,
            self.sales_a.id,
            {'allowed_company_ids': [self.company_a.id]},
        )
        assert_all_write_routes_refused(
            self,
            sales_env,
            'alter3d.partner.operation',
            create_vals={
                'company_id': self.company_a.id,
                'partner_label': 'Sales Forged',
                'operation_type': 'other',
                'amount': 100.0,
            },
            target_rec=op_loan,
            write_vals={'notes': 'Tampered'},
        )

        # Shareholding 60% / 40% remains completely untouched!
        shares = Shareholding.sudo().search([('company_id', '=', self.company_a.id)], order='share_pct desc')
        self.assertEqual([(s.founder_name, s.share_pct) for s in shares], [
            ('Founder 1 (Synthetic)', 60.0),
            ('Founder 2 (Synthetic)', 40.0),
        ])

    def test_06_owner_allow_export_and_50_50_shareholding_helper_test_guard(self):
        """Wave 6E: Operational Owner holds base.group_allow_export; 50/50 shareholding helper skips test_enable."""
        export_grp = self.env.ref('base.group_allow_export')
        self.assertIn(export_grp, self.group_owner.implied_ids)
        self.assertTrue(self.owner1.has_group('base.group_allow_export'))
        self.assertFalse(self.sales_a.has_group('base.group_allow_export'))

        Shareholding = self.env['alter3d.company.shareholding']
        # Unprivileged Sales user cannot invoke helper
        sales_env = api.Environment(self.env.cr, self.sales_a.id, {'allowed_company_ids': [self.company_b.id]})
        with self.assertRaises(AccessError):
            sales_env['alter3d.company.shareholding'].ensure_default_50_50_founder_shareholding(self.company_b)

        # Under test_enable (default in unit tests), helper strictly skips seeding
        skipped = Shareholding.with_user(self.admin_user).ensure_default_50_50_founder_shareholding(self.company_b)
        self.assertFalse(skipped)
        self.assertEqual(Shareholding.sudo().search_count([('company_id', '=', self.company_b.id)]), 0)

        # Explicit opt-in by Security Admin on an empty company seeds 50% Chamil AMINE / 50% Cherouat Chahine
        seeded = (
            Shareholding.with_user(self.admin_user)
            .with_context(_force_seed_50_50_in_test=True)
            .ensure_default_50_50_founder_shareholding(self.company_b)
        )
        self.assertEqual(len(seeded), 2)
        self.assertEqual(
            sorted((r.founder_name, r.share_pct) for r in seeded),
            [('Chamil AMINE', 50.0), ('Cherouat Chahine', 50.0)],
        )

    def test_07_bootstrap_admin_cannot_grant_or_remove_primary_owner(self):
        """MED-1: only the server console or the bound Primary Security Admin changes who is Primary Owner."""
        group = self.env.ref('alter3d_security.group_alter3d_primary_owner')
        admin_env = api.Environment(self.env.cr, self.admin_user.id, {'allowed_company_ids': [self.company_a.id]})

        with self.assertRaises(AccessError):
            admin_env['res.users'].create({
                'name': 'Faux Propriétaire',
                'login': 'p1_fp_fake_primary',
                'email': 'p1.fp.fake.primary@synthetic.alter3d.local',
                'company_id': self.company_a.id,
                'company_ids': [Command.set([self.company_a.id])],
                'group_ids': [Command.set([self.group_owner.id, group.id])],
            })
        self.assertFalse(self.env['res.users'].sudo().search_count([('login', '=', 'p1_fp_fake_primary')]))

        with self.assertRaises(AccessError):
            admin_env['res.users'].browse(self.finance_a.id).write({'group_ids': [Command.link(group.id)]})
        with self.assertRaises(AccessError):
            admin_env['res.groups'].browse(group.id).write({'user_ids': [Command.link(self.finance_a.id)]})
        with self.assertRaises(AccessError):
            admin_env['res.groups'].browse(self.group_finance.id).write({'implied_ids': [Command.link(group.id)]})
        self.assertFalse(self.finance_a.has_group('alter3d_security.group_alter3d_primary_owner'))

        # The seeding helper never hands the group to the bound admin on behalf of the bootstrap account
        self.settings.write({'primary_security_admin_user_id': self.owner_b.id})
        with self.assertRaises(AccessError):
            admin_env['alter3d.company.shareholding'].with_context(
                _force_seed_50_50_in_test=True,
            ).ensure_default_50_50_founder_shareholding(self.company_b)
        self.assertFalse(self.owner_b.has_group('alter3d_security.group_alter3d_primary_owner'))

        # The bound Primary Security Admin may grant it; the bootstrap account still may not remove it
        owner_b_env = api.Environment(self.env.cr, self.owner_b.id, {'allowed_company_ids': [self.company_b.id]})
        owner_b_env['res.users'].browse(self.owner_b.id).write({'group_ids': [Command.link(group.id)]})
        self.assertTrue(self.owner_b.has_group('alter3d_security.group_alter3d_primary_owner'))
        with self.assertRaises(AccessError):
            admin_env['res.users'].browse(self.owner_b.id).write({'group_ids': [Command.unlink(group.id)]})
        self.assertTrue(self.owner_b.has_group('alter3d_security.group_alter3d_primary_owner'))

        if 'alter3d.whatsapp.session' in self.env:
            self.assertFalse(self.env['alter3d.whatsapp.session']._is_primary_owner_user(None, user=self.admin_user))
