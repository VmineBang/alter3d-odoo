from datetime import timedelta

from odoo import Command, api, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged

from odoo.addons.alter3d_security.tests.common_rc import (
    assert_company_validator_reflection,
    assert_no_sentinel_leak,
    assert_refused,
    assert_two_company_isolation,
)


@tagged('post_install', '-at_install')
class TestPhase23SocialHub(TransactionCase):
    """Phase 23 (SOCIAL-01): Connected Social Accounts, Subscribers, Hybrid Publishing, Comments & RC-4 Masking."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.company_b = cls.env.ref('alter3d_core.company_alter_candle_synthetic')
        if not cls.company_b.active:
            cls.company_b.sudo().write({'active': True})
        cls.company_c = cls.env['res.company'].create({'name': 'Isolated Third Co P23 (Synthetic)'})

        Users = cls.env['res.users'].with_context(no_reset_password=True)
        grp_owner = cls.env.ref('alter3d_security.group_alter3d_owner')
        grp_manager = cls.env.ref('alter3d_security.group_alter3d_manager')
        grp_sales = cls.env.ref('alter3d_security.group_alter3d_sales')
        grp_operator = cls.env.ref('alter3d_security.group_alter3d_printer_operator')

        cls.owner_dual = Users.create({
            'name': 'P23 Owner Dual',
            'login': 'p23.owner.dual@synthetic.alter3d.local',
            'email': 'p23.owner.dual@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id, cls.company_b.id])],
            'group_ids': [Command.set([grp_owner.id])],
        })
        cls.manager_a = Users.create({
            'name': 'P23 Manager A',
            'login': 'p23.manager.a@synthetic.alter3d.local',
            'email': 'p23.manager.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([grp_manager.id])],
        })
        cls.manager_b = Users.create({
            'name': 'P23 Manager B',
            'login': 'p23.manager.b@synthetic.alter3d.local',
            'email': 'p23.manager.b@synthetic.alter3d.local',
            'company_id': cls.company_b.id,
            'company_ids': [Command.set([cls.company_b.id])],
            'group_ids': [Command.set([grp_manager.id])],
        })
        cls.manager_c = Users.create({
            'name': 'P23 Manager C',
            'login': 'p23.manager.c@synthetic.alter3d.local',
            'email': 'p23.manager.c@synthetic.alter3d.local',
            'company_id': cls.company_c.id,
            'company_ids': [Command.set([cls.company_c.id])],
            'group_ids': [Command.set([grp_manager.id])],
        })
        cls.sales_a = Users.create({
            'name': 'P23 Sales A',
            'login': 'p23.sales.a@synthetic.alter3d.local',
            'email': 'p23.sales.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([grp_sales.id])],
        })
        cls.operator_a = Users.create({
            'name': 'P23 Operator A',
            'login': 'p23.operator.a@synthetic.alter3d.local',
            'email': 'p23.operator.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([grp_operator.id])],
        })

    def _as(self, user, company):
        return api.Environment(self.env.cr, user.id, {'allowed_company_ids': [company.id]})

    def test_01_social_accounts_subscribers_snapshots_and_rc4_token_masking(self):
        """Verify CoreUI subscriber fields, metric snapshot sync, and full RC-4 access_token_secret masking."""
        assert_company_validator_reflection(self, self.env)
        owner_a = self._as(self.owner_dual, self.company_a)
        sentinel_tok = 'IG_OAUTH_SECRET_TOKEN_P23_987654XZ'

        ig_acc = owner_a['alter3d.social.account'].with_company(self.company_a.id).create({
            'name': 'Instagram Alter 3D Print P23',
            'company_id': self.company_a.id,
            'platform': 'instagram',
            'handle': '@alter3dprint.p23',
            'profile_url': 'https://instagram.com/alter3dprint.p23',
            'subscribers_count': 14800,
            'subscribers_growth_30d': 1240,
            'posts_count': 86,
            'total_views_30d': 194000,
            'engagement_rate_pct': 6.4,
            'access_token_secret': sentinel_tok,
        })
        ig_acc.action_sync_metrics()
        self.assertTrue(ig_acc.last_synced_at)
        self.assertEqual(len(ig_acc.snapshot_ids), 1)
        self.assertEqual(ig_acc.snapshot_ids[0].subscribers_count, 14800)
        self.assertEqual(ig_acc.snapshot_ids[0].views_count, 194000)

        # Even Owner RPC read masks the token and never echoes raw secret bytes
        owner_row = ig_acc.read(['platform', 'handle', 'subscribers_count', 'access_token_secret'])[0]
        self.assertNotIn(sentinel_tok, str(owner_row))
        self.assertTrue(owner_row['access_token_secret'].startswith('••••'))

        # Non-Owners cannot see, read, search, group, or export access_token_secret
        for non_owner in (self.manager_a, self.sales_a, self.operator_a):
            u_env = self._as(non_owner, self.company_a)
            self.assertNotIn('access_token_secret', u_env['alter3d.social.account'].fields_get())
            assert_no_sentinel_leak(
                self,
                u_env,
                [sentinel_tok],
                lambda env=u_env: env['alter3d.social.account'].browse(ig_acc.id).read(['access_token_secret']),
            )
            with self.assertRaises(AccessError):
                u_env['alter3d.social.account'].browse(ig_acc.id).read(['access_token_secret'])
            with self.assertRaises(AccessError):
                u_env['alter3d.social.account'].search([('access_token_secret', 'ilike', 'IG_OAUTH')])
            with self.assertRaises(AccessError):
                u_env['alter3d.social.account'].formatted_read_group(
                    domain=[], groupby=['access_token_secret'], aggregates=['__count']
                )
            with self.assertRaises(AccessError):
                u_env['alter3d.social.account'].browse(ig_acc.id).export_data(['handle', 'access_token_secret'])

    def test_02_social01_hybrid_posts_and_comments_triage(self):
        """SOCIAL-01: Block unapproved calendar auto-post; test FAQ auto-reply+DM vs 1-tap human approval."""
        owner_a = self._as(self.owner_dual, self.company_a)
        sales_a = self._as(self.sales_a, self.company_a)
        op_a = self._as(self.operator_a, self.company_a)

        tt_acc = owner_a['alter3d.social.account'].with_company(self.company_a.id).create({
            'name': 'TikTok Alter 3D Print P23',
            'company_id': self.company_a.id,
            'platform': 'tiktok',
            'handle': '@alter3dprint.tiktok.p23',
            'subscribers_count': 28400,
            'posts_count': 10,
        })

        tiny_png = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=='
        tmpl = owner_a['product.template'].with_company(self.company_a.id).create({
            'name': 'P23 Featured Bracket',
            'type': 'consu',
            'company_id': self.company_a.id,
        })
        media = owner_a['alter3d.product.media'].with_company(self.company_a.id).create({
            'name': 'P23 Cover Photo',
            'product_tmpl_id': tmpl.id,
            'media_type': 'image',
            'is_cover': True,
            'image_1920': tiny_png,
        })

        # Mode 1: Approve & Publish Immediately
        post_now = sales_a['alter3d.social.post'].with_company(self.company_a.id).create({
            'name': 'P23 Bambu P1S Timelapse Reel',
            'company_id': self.company_a.id,
            'account_id': tt_acc.id,
            'product_tmpl_id': tmpl.id,
            'caption_body': 'Impression 3D haute précision chez Alter 3D Print !',
            'publish_mode': 'manual_approve_now',
        })
        post_now.action_load_product_media()
        self.assertIn(media, post_now.product_media_ids)
        # Sales can draft, but only Owner/Manager may approve & publish
        assert_refused(self, post_now.action_approve_and_publish_now)
        post_now.with_env(owner_a).action_approve_and_publish_now()
        self.assertEqual(post_now.state, 'published')
        self.assertEqual(tt_acc.posts_count, 11)

        # Mode 2: Scheduled Calendar Auto-Publish MUST block until is_calendar_approved=True
        due_time = fields.Datetime.now() - timedelta(minutes=5)
        post_cal = owner_a['alter3d.social.post'].with_company(self.company_a.id).create({
            'name': 'P23 Scheduled Mold Showcase',
            'company_id': self.company_a.id,
            'account_id': tt_acc.id,
            'caption_body': 'Nouveaux moules silicone sur mesure disponibles.',
            'publish_mode': 'approved_calendar_auto',
            'scheduled_at': due_time,
        })
        self.assertFalse(post_cal.is_calendar_approved)
        with self.assertRaises(ValidationError):
            post_cal.action_run_scheduled_autopublish()
        self.assertEqual(post_cal.state, 'draft')

        post_cal.action_approve_calendar_slot()
        self.assertTrue(post_cal.is_calendar_approved)
        self.assertEqual(post_cal.state, 'scheduled_approved')
        post_cal.action_run_scheduled_autopublish()
        self.assertEqual(post_cal.state, 'published')

        # Hybrid Comments: FAQ auto-replies + DMs, while custom/sensitive waits in pending_human_approval
        cmt_faq = sales_a['alter3d.social.comment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'account_id': tt_acc.id,
            'post_id': post_now.id,
            'author_handle': '@client.oran',
            'comment_text': 'Salam bchhal prix w livraison wilaya Oran svp ?',
            'classification': 'faq_price_wilaya',
        })
        cmt_faq.action_triage_comment()
        self.assertEqual(cmt_faq.state, 'auto_replied')
        self.assertTrue(cmt_faq.public_reply_sent)
        self.assertTrue(cmt_faq.dm_followup_sent)

        cmt_custom = sales_a['alter3d.social.comment'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'account_id': tt_acc.id,
            'post_id': post_now.id,
            'author_handle': '@usine.blida',
            'comment_text': 'Bonjour, nous avons un problème de tolérance sur une pièce sur mesure scan 3D.',
            'classification': 'custom_or_sensitive',
        })
        cmt_custom.action_triage_comment()
        self.assertEqual(cmt_custom.state, 'pending_human_approval')
        self.assertFalse(cmt_custom.public_reply_sent)
        self.assertFalse(cmt_custom.dm_followup_sent)

        # Operator refused on social post/comment moderation
        with self.assertRaises(AccessError):
            op_a['alter3d.social.comment'].browse(cmt_custom.id).read(['comment_text'])

        cmt_custom.action_approve_and_send_reply()
        self.assertEqual(cmt_custom.state, 'human_approved_sent')
        self.assertTrue(cmt_custom.public_reply_sent)

    def test_03_two_company_isolation(self):
        """RC-3: Strict 2-company isolation on connected social media accounts."""
        mgr_a = self._as(self.manager_a, self.company_a)
        mgr_b = self._as(self.manager_b, self.company_b)

        acc_a = mgr_a['alter3d.social.account'].with_company(self.company_a.id).create({
            'name': 'P23 Co A Facebook',
            'company_id': self.company_a.id,
            'platform': 'facebook',
            'handle': '@alter3dprint.coA',
            'subscribers_count': 4120,
        })
        acc_b = mgr_b['alter3d.social.account'].with_company(self.company_b.id).create({
            'name': 'P23 Co B Instagram',
            'company_id': self.company_b.id,
            'platform': 'instagram',
            'handle': '@layl.coB',
            'subscribers_count': 6300,
        })

        assert_two_company_isolation(
            self,
            'alter3d.social.account',
            acc_a,
            acc_b,
            users_by_grant={
                'only_a': self.manager_a,
                'only_b': self.manager_b,
                'dual': self.owner_dual,
                'no_grant': self.manager_c,
            },
            company_a=self.company_a,
            company_b=self.company_b,
            read_fields=['id', 'name', 'platform', 'handle', 'subscribers_count'],
        )

    def test_04_youtube_removed_meta_telegram_config_and_connection_state(self):
        """Verify YouTube removal from UI, Meta (FB/IG/Messenger) & Telegram RC-4 config, and connection_state checks."""
        from odoo.addons.alter3d_social_hub.models.social_account import SOCIAL_PLATFORM_SELECTION

        platform_keys = [k for k, _lbl in SOCIAL_PLATFORM_SELECTION]
        self.assertNotIn('youtube', platform_keys)
        for req_plat in ('facebook', 'instagram', 'messenger', 'telegram', 'tiktok'):
            self.assertIn(req_plat, platform_keys)

        owner_a = self._as(self.owner_dual, self.company_a)
        ui_plat_keys = [k for k, _lbl in owner_a['alter3d.social.account'].fields_get(['platform'])['platform']['selection']]
        self.assertNotIn('youtube', ui_plat_keys)
        with self.assertRaises(ValidationError):
            owner_a['alter3d.social.account'].with_company(self.company_a.id).create({
                'name': 'Retired YouTube Channel',
                'company_id': self.company_a.id,
                'platform': 'youtube',
                'handle': '@retired.yt',
            })

        meta_sentinel = 'META_GRAPH_SECRET_TOKEN_P23_112233CD'
        tg_sentinel = 'TG_BOT_SECRET_TOKEN_P23_778899AB'

        # Seeded default channels start explicitly in on_hold ('En pause') state
        seeded_hold = owner_a['alter3d.social.account'].search([
            ('company_id', '=', self.company_a.id),
            ('handle', 'like', '%.hold'),
        ])
        self.assertGreaterEqual(len(seeded_hold), 4)
        self.assertTrue(all(acc.connection_state == 'on_hold' and acc.is_on_hold for acc in seeded_hold))
        seeded_hold[0].action_check_connection()
        self.assertEqual(seeded_hold[0].connection_state, 'on_hold')

        messenger_acc = owner_a['alter3d.social.account'].with_company(self.company_a.id).create({
            'name': 'Messenger Alter 3D Print P23',
            'company_id': self.company_a.id,
            'platform': 'messenger',
            'handle': '@alter3dprint.msg',
            'meta_app_id': 'META-APP-1001',
            'meta_page_or_ig_id': 'PAGE-IG-2002',
        })
        self.assertEqual(messenger_acc.connection_state, 'on_hold')
        # Partial Meta configuration without a token transitions to not_connected on check
        messenger_acc.action_check_connection()
        self.assertEqual(messenger_acc.connection_state, 'not_connected')
        self.assertFalse(messenger_acc.is_on_hold)
        self.assertTrue(messenger_acc.connection_error_message)

        messenger_acc.write({'access_token_secret': meta_sentinel})
        messenger_acc.action_check_connection()
        self.assertEqual(messenger_acc.connection_state, 'connected')

        # Owner/Manager can explicitly return a channel to On Hold ('En pause')
        messenger_acc.action_put_on_hold()
        self.assertEqual(messenger_acc.connection_state, 'on_hold')
        self.assertTrue(messenger_acc.is_on_hold)

        messenger_acc.write({'meta_page_or_ig_id': 'ERROR-PAGE-ID'})
        messenger_acc.action_check_connection()
        self.assertEqual(messenger_acc.connection_state, 'error')
        self.assertTrue(messenger_acc.connection_error_message)

        tg_acc = owner_a['alter3d.social.account'].with_company(self.company_a.id).create({
            'name': 'Telegram Alter 3D Print P23',
            'company_id': self.company_a.id,
            'platform': 'telegram',
            'handle': '@alter3dprint_dz_bot',
            'telegram_bot_username': '@alter3dprint_dz_bot',
            'telegram_chat_id': '-100192837465',
            'telegram_bot_token_secret': tg_sentinel,
        })
        tg_acc.action_check_connection()
        self.assertEqual(tg_acc.connection_state, 'connected')
        self.assertTrue(tg_acc.has_telegram_credentials)
        self.assertTrue(tg_acc.telegram_bot_token_masked.startswith('••••'))

        # RC-4 check on telegram_bot_token_secret for Owner and non-Owner
        owner_tg_row = tg_acc.read(['platform', 'telegram_bot_username', 'telegram_bot_token_secret'])[0]
        self.assertNotIn(tg_sentinel, str(owner_tg_row))
        self.assertTrue(owner_tg_row['telegram_bot_token_secret'].startswith('••••'))

        for non_owner in (self.manager_a, self.sales_a, self.operator_a):
            u_env = self._as(non_owner, self.company_a)
            self.assertNotIn('telegram_bot_token_secret', u_env['alter3d.social.account'].fields_get())
            with self.assertRaises(AccessError):
                u_env['alter3d.social.account'].browse(tg_acc.id).read(['telegram_bot_token_secret'])
            with self.assertRaises(AccessError):
                u_env['alter3d.social.account'].search([('telegram_bot_token_secret', 'ilike', 'TG_BOT')])
