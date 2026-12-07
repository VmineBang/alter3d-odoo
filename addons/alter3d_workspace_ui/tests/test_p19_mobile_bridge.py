import json
import types
from pathlib import Path
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import HttpCase, tagged

from odoo.addons.alter3d_workspace_ui.controllers.mobile_app_controller import (
    Alter3dMobileAppController,
    _REVOKED_TOKENS_PARAM,
    _b64u_decode,
)


@tagged('post_install', '-at_install')
class TestPhase19MobileBridge(HttpCase):
    """SEC-07 & SEC-M5: Capacitor origins, HMAC mobile tokens, CSP, allowlist & MASVS-STORAGE."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.grp_owner = cls.env.ref('alter3d_security.group_alter3d_owner')
        cls.grp_sales = cls.env.ref('alter3d_security.group_alter3d_sales')
        cls.grp_portal = cls.env.ref('base.group_portal')
        cls.owner_pw = 'p19-bridge-owner-synth-pw'
        cls.portal_pw = 'p19-bridge-portal-synth-pw'

        Users = cls.env['res.users'].with_context(no_reset_password=True)
        cls.owner_user = Users.create({
            'name': 'P19 Bridge Owner',
            'login': 'p19.bridge.owner@synthetic.alter3d.local',
            'email': 'p19.bridge.owner@synthetic.alter3d.local',
            'password': cls.owner_pw,
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.grp_owner.id])],
        })
        cls.sales_user = Users.create({
            'name': 'P19 Bridge Sales',
            'login': 'p19.bridge.sales@synthetic.alter3d.local',
            'email': 'p19.bridge.sales@synthetic.alter3d.local',
            'password': cls.owner_pw,
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.grp_sales.id])],
        })
        cls.portal_user = Users.create({
            'name': 'P19 Bridge Portal',
            'login': 'p19.bridge.portal@synthetic.alter3d.local',
            'email': 'p19.bridge.portal@synthetic.alter3d.local',
            'password': cls.portal_pw,
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.grp_portal.id])],
        })

    def test_01_csp_and_masvs_storage_bundle_checks(self):
        """Static HTML/JS and HTTP CSP must ban wildcard https:, align appId/allowlist, and avoid PII localStorage."""
        resp_html = self.url_open('/alter-mobile/')
        self.assertEqual(resp_html.status_code, 200)
        csp_hdr = resp_html.headers.get('Content-Security-Policy', '')
        self.assertIn("connect-src 'self' https://erp.alter3dprint.com", csp_hdr)
        self.assertNotIn('connect-src \'self\' https: ', csp_hdr)
        self.assertNotRegex(csp_hdr, r"connect-src[^;]*\bhttps:\s")
        self.assertIn('https://*.alter3dprint.com', csp_hdr)
        self.assertIn('http://127.0.0.1:*', csp_hdr)
        from odoo.addons.alter3d_workspace_ui.controllers.mobile_app_controller import (
            _build_mobile_csp,
            _resolve_mobile_www_root,
        )
        prod_csp = _build_mobile_csp('erp.alter3dprint.com')
        self.assertIn('https://erp.alter3dprint.com', prod_csp)
        self.assertNotIn('alter3dprint.dz', prod_csp)
        self.assertNotIn('http://127.0.0.1', prod_csp)
        self.assertNotIn('http://localhost', prod_csp)
        self.assertNotIn('http://10.0.2.2', prod_csp)

        # SEC-07: Static Capacitor mobile_app/www/index.html on disk must NEVER include loopback/emulator hosts
        static_index_html = (_resolve_mobile_www_root() / 'index.html').read_text(encoding='utf-8')
        self.assertIn('https://erp.alter3dprint.com', static_index_html)
        self.assertNotIn('alter3dprint.dz', static_index_html)
        self.assertIn('Alter 3D Print', static_index_html)
        self.assertNotIn('alterstudio', static_index_html.lower())
        self.assertNotIn('127.0.0.1', static_index_html)
        self.assertNotIn('localhost', static_index_html)
        self.assertNotIn('10.0.2.2', static_index_html)

        self.assertIn('https://erp.alter3dprint.com', resp_html.text)
        self.assertNotRegex(resp_html.text, r"connect-src[^;]*\bhttps:\s")

        resp_js = self.url_open('/alter-mobile/app.js')
        self.assertEqual(resp_js.status_code, 200)
        js_text = resp_js.text
        # MASVS-STORAGE: sensitive keys must not exist in STORAGE_KEYS or be persisted via saveKey
        self.assertNotRegex(js_text, r'\bwaThreadsCache\b\s*:')
        self.assertNotRegex(js_text, r'\bclientsCache\b\s*:')
        self.assertNotRegex(js_text, r'\bticketsCache\b\s*:')
        self.assertNotRegex(js_text, r'\bprofileEmail\b\s*:')
        self.assertNotIn('saveKey(STORAGE_KEYS.profileEmail', js_text)
        self.assertIn('purgeLegacySensitiveCache()', js_text)
        self.assertIn('X-Alter-Mobile-Token', js_text)
        self.assertIn('erp.alter3dprint.com', js_text)
        self.assertNotIn('alter3dprint.dz', js_text)
        self.assertIn('erpUnreachableDataState', js_text)
        self.assertIn('erpSyncingDataState', js_text)
        self.assertIn('erpSyncErrorDataState', js_text)
        self.assertIn('erpDisconnectedDataState', js_text)
        self.assertIn('demoModeChip', js_text)
        self.assertIn('syncErrorChip', js_text)
        self.assertIn('net-chip is-demo', js_text)
        self.assertIn('isFullBundle', js_text)
        self.assertIn('hasKey("quotes")', js_text)
        self.assertIn('getActiveTeamRecipients', js_text)
        self.assertIn('submitTeamMemo', js_text)
        self.assertIn('liveTeamRecipients', js_text)
        self.assertIn('deferredValue', js_text)
        self.assertIn('if (state.memoSending) return false;', js_text)
        self.assertIn('memo-send-btn', js_text)
        self.assertNotIn('submitTeamMemo(voiceText', js_text)
        self.assertNotIn('state.liveConnected', js_text)
        self.assertIn('Alter 3D Print', js_text)
        self.assertNotIn('alterstudio', js_text.lower())
        # Bug 6: Connected ERP empty arrays must render empty states instead of demo fallbacks or fake YAL-xx01 rows
        self.assertIn('quotes-empty-state', js_text)
        self.assertIn('spools-empty-state', js_text)
        self.assertIn('shipments-empty-state', js_text)
        self.assertIn('molds-empty-state', js_text)
        self.assertNotIn('Yalidine Hub', js_text)

        repo_mobile = Path(__file__).resolve().parents[3] / 'mobile_app'
        if repo_mobile.is_dir():
            cap_cfg = json.loads((repo_mobile / 'capacitor.config.json').read_text(encoding='utf-8'))
            self.assertEqual(cap_cfg.get('appId'), 'dz.alter3d.erp')
            self.assertEqual(cap_cfg.get('appName'), 'Alter 3D Print')
            self.assertFalse(cap_cfg['server']['cleartext'])
            self.assertNotIn('*.alter3dprint.dz', cap_cfg['server']['allowNavigation'])
            readme_text = (repo_mobile / 'README.md').read_text(encoding='utf-8')
            self.assertIn('dz.alter3d.erp', readme_text)
            self.assertNotIn('alter3dprint.dz', readme_text)
            self.assertIn('Alter 3D Print', readme_text)
            for host_pat in cap_cfg['server']['allowNavigation']:
                suffix = host_pat.lstrip('*')
                self.assertIn(suffix, js_text)

    def test_02_cors_capacitor_origins_and_forbidden_origin_rejection(self):
        """Allow https://localhost and capacitor://localhost CORS; reject evil origins and cross-host loopback."""
        for cap_origin in ('https://localhost', 'capacitor://localhost'):
            preflight = self.opener.options(
                f'{self.base_url()}/alter-mobile/api/session',
                headers={
                    'Origin': cap_origin,
                    'Access-Control-Request-Method': 'POST',
                    'Access-Control-Request-Headers': 'Content-Type, X-Alter-Mobile, X-Alter-Mobile-Token',
                },
                timeout=10,
            )
            self.assertEqual(preflight.status_code, 204)
            self.assertEqual(preflight.headers.get('Access-Control-Allow-Origin'), cap_origin)
            self.assertEqual(preflight.headers.get('Access-Control-Allow-Credentials'), 'true')
            allow_hdrs = preflight.headers.get('Access-Control-Allow-Headers', '')
            self.assertIn('X-Alter-Mobile-Token', allow_hdrs)
            self.assertIn('X-Alter-Mobile-Token', preflight.headers.get('Access-Control-Expose-Headers', ''))

        evil_post = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'bundle'}),
            headers={
                'Content-Type': 'application/json',
                'Origin': 'https://evil.example',
                'X-Alter-Mobile': '1',
            },
        )
        self.assertEqual(evil_post.status_code, 403)
        self.assertNotIn('Access-Control-Allow-Origin', evil_post.headers)
        self.assertEqual(json.loads(evil_post.text).get('error'), 'forbidden_origin')

        evil_options = self.opener.options(
            f'{self.base_url()}/alter-mobile/api/session',
            headers={'Origin': 'https://evil.example'},
            timeout=10,
        )
        self.assertEqual(evil_options.status_code, 403)
        self.assertNotIn('Access-Control-Allow-Origin', evil_options.headers)

        # Loopback origin must be rejected if server Host header is non-loopback
        from odoo.addons.alter3d_workspace_ui.controllers.mobile_app_controller import Alter3dMobileAppController
        self.assertTrue(Alter3dMobileAppController._is_origin_allowed('https://localhost', 'erp.alter3dprint.com'))
        self.assertTrue(Alter3dMobileAppController._is_origin_allowed('capacitor://localhost', 'erp.alter3dprint.com'))
        self.assertFalse(Alter3dMobileAppController._is_origin_allowed('http://127.0.0.1:18993', 'erp.alter3dprint.com'))
        self.assertTrue(Alter3dMobileAppController._is_origin_allowed('http://127.0.0.1:18993', '127.0.0.1:28069'))
        self.assertFalse(Alter3dMobileAppController._is_origin_allowed('https://evil.example', 'erp.alter3dprint.com'))

    def test_03_hmac_mobile_token_cookie_free_auth_tamper_expiry_and_logout(self):
        """Capacitor login mints HMAC X-Alter-Mobile-Token usable without cookies; tamper/expiry/logout revoke it."""
        # 1. Portal/share user cannot log in or receive a mobile token
        portal_login = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({
                'action': 'login',
                'login': self.portal_user.login,
                'password': self.portal_pw,
            }),
            headers={
                'Content-Type': 'application/json',
                'Origin': 'https://localhost',
                'X-Alter-Mobile': '1',
            },
        )
        self.assertEqual(portal_login.status_code, 401)
        self.assertNotIn('X-Alter-Mobile-Token', portal_login.headers)

        # 2. Internal user logs in from Capacitor origin
        login_resp = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({
                'action': 'login',
                'login': self.owner_user.login,
                'password': self.owner_pw,
            }),
            headers={
                'Content-Type': 'application/json',
                'Origin': 'capacitor://localhost',
                'X-Alter-Mobile': '1',
            },
        )
        self.assertEqual(login_resp.status_code, 200)
        self.assertEqual(login_resp.headers.get('Access-Control-Allow-Origin'), 'capacitor://localhost')
        login_json = json.loads(login_resp.text)
        token = login_resp.headers.get('X-Alter-Mobile-Token') or login_json.get('mobile_token')
        self.assertTrue(token and token.startswith('v1.'))

        # 3. Clear ALL session cookies to simulate cross-site WebView where SameSite=Lax cookie is omitted
        self.opener.cookies.clear()
        bundle_resp = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'bundle'}),
            headers={
                'Content-Type': 'application/json',
                'Origin': 'https://localhost',
                'X-Alter-Mobile': '1',
                'X-Alter-Mobile-Token': token,
            },
        )
        self.assertEqual(bundle_resp.status_code, 200)
        bundle_json = json.loads(bundle_resp.text)
        self.assertTrue(bundle_json.get('ok'))
        self.assertEqual(bundle_json['bundle']['profile']['user_id'], self.owner_user.id)

        # 3b. Mobile ask_ai action executes role-scoped Co-Pilot under authenticated HMAC token
        ai_resp = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'ask_ai', 'prompt': 'ventes'}),
            headers={
                'Content-Type': 'application/json',
                'Origin': 'https://localhost',
                'X-Alter-Mobile': '1',
                'X-Alter-Mobile-Token': token,
            },
        )
        self.assertEqual(ai_resp.status_code, 200)
        ai_json = json.loads(ai_resp.text)
        self.assertTrue(ai_json.get('ok'))
        self.assertEqual(ai_json['ai_result']['status'], 'ok')
        self.assertEqual(ai_json['ai_result']['tool_used'], 'sales_orders')
        self.assertNotIn('Read tool (', ai_json['ai_result']['reply'])

        # 4. Tampered token MUST fail with 401 even if session cookie were present
        parts = token.split('.')
        flipped_char = 'A' if parts[2][0] != 'A' else 'B'
        tampered = f'{parts[0]}.{parts[1]}.{flipped_char}{parts[2][1:]}'
        tamper_resp = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'bundle'}),
            headers={
                'Content-Type': 'application/json',
                'Origin': 'https://localhost',
                'X-Alter-Mobile': '1',
                'X-Alter-Mobile-Token': tampered,
            },
        )
        self.assertEqual(tamper_resp.status_code, 401)
        self.assertEqual(json.loads(tamper_resp.text).get('error'), 'invalid_mobile_token')

        # 5. Logout revokes the active HMAC token
        self.opener.cookies.clear()
        logout_resp = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'logout'}),
            headers={
                'Content-Type': 'application/json',
                'Origin': 'https://localhost',
                'X-Alter-Mobile': '1',
                'X-Alter-Mobile-Token': token,
            },
        )
        self.assertEqual(logout_resp.status_code, 200)

        after_logout = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'bundle'}),
            headers={
                'Content-Type': 'application/json',
                'Origin': 'https://localhost',
                'X-Alter-Mobile': '1',
                'X-Alter-Mobile-Token': token,
            },
        )
        self.assertEqual(after_logout.status_code, 401)
        self.assertEqual(json.loads(after_logout.text).get('error'), 'invalid_mobile_token')

        # 6. SEC-R10 N2 / SEC-R11 NEW-L1: Evicting the real _REVOKED_TOKENS_PARAM JTI cache MUST NOT resurrect the logged-out token
        tok_jti = json.loads(_b64u_decode(token.split('.')[1]).decode('utf-8'))['jti']
        self.env['ir.config_parameter'].sudo().set_param(
            _REVOKED_TOKENS_PARAM,
            json.dumps({f'other_jti_{i}': 9999999999 for i in range(550)}),
        )
        self.env.flush_all()
        self.env.registry.clear_cache()
        with patch(
            'odoo.addons.alter3d_workspace_ui.controllers.mobile_app_controller.request',
            types.SimpleNamespace(env=self.env),
        ):
            self.assertNotIn(tok_jti, Alter3dMobileAppController._load_revoked_tokens())
        after_eviction = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'bundle'}),
            headers={
                'Content-Type': 'application/json',
                'Origin': 'https://localhost',
                'X-Alter-Mobile': '1',
                'X-Alter-Mobile-Token': token,
            },
        )
        self.assertEqual(after_eviction.status_code, 401)
        self.assertEqual(json.loads(after_eviction.text).get('error'), 'invalid_mobile_token')

        # 6b. Red/green differential proof: resetting logout_gen to pre-fix baseline ('{}') lets the JTI-evicted token pass (200),
        # proving step 6's 401 came strictly from logout_gen in psig rather than the JTI blocklist
        saved_gens = self.env['ir.config_parameter'].sudo().get_param('alter3d_workspace_ui.mobile_user_logout_gen') or '{}'
        self.env['ir.config_parameter'].sudo().set_param('alter3d_workspace_ui.mobile_user_logout_gen', '{}')
        self.env.flush_all()
        self.env.registry.clear_cache()
        try:
            without_gen_resp = self.url_open(
                '/alter-mobile/api/session',
                data=json.dumps({'action': 'bundle'}),
                headers={
                    'Content-Type': 'application/json',
                    'Origin': 'https://localhost',
                    'X-Alter-Mobile': '1',
                    'X-Alter-Mobile-Token': token,
                },
            )
            self.assertEqual(without_gen_resp.status_code, 200)
        finally:
            self.env['ir.config_parameter'].sudo().set_param('alter3d_workspace_ui.mobile_user_logout_gen', saved_gens)
            self.env.flush_all()
            self.env.registry.clear_cache()

        # 7. SEC-R11 NEW-L1: Cookie-session logout branch (elif request.session.uid, NO X-Alter-Mobile-Token header) bumps logout_gen
        # and invalidates active mobile tokens for that user without touching _REVOKED_TOKENS_PARAM
        self.opener.cookies.clear()
        login_resp2 = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({
                'action': 'login',
                'login': self.owner_user.login,
                'password': self.owner_pw,
            }),
            headers={
                'Content-Type': 'application/json',
                'Origin': 'capacitor://localhost',
                'X-Alter-Mobile': '1',
            },
        )
        self.assertEqual(login_resp2.status_code, 200)
        token2 = login_resp2.headers.get('X-Alter-Mobile-Token') or json.loads(login_resp2.text).get('mobile_token')
        self.assertTrue(token2 and token2.startswith('v1.'))
        tok2_jti = json.loads(_b64u_decode(token2.split('.')[1]).decode('utf-8'))['jti']

        # Optional hardening (Sec RC12 NEW-L1): prove token2 works cookie-free (200) BEFORE cookie-only logout
        saved_session_cookies = dict(self.opener.cookies.get_dict())
        self.opener.cookies.clear()
        before_cookie_logout = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'bundle'}),
            headers={
                'Content-Type': 'application/json',
                'Origin': 'https://localhost',
                'X-Alter-Mobile': '1',
                'X-Alter-Mobile-Token': token2,
            },
        )
        self.assertEqual(before_cookie_logout.status_code, 200)
        self.assertTrue(json.loads(before_cookie_logout.text).get('ok'))
        for ck_name, ck_val in saved_session_cookies.items():
            self.opener.cookies.set(ck_name, ck_val)

        # Cookie-authenticated logout WITHOUT X-Alter-Mobile-Token header
        cookie_logout = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'logout'}),
            headers={
                'Content-Type': 'application/json',
                'Origin': 'https://localhost',
                'X-Alter-Mobile': '1',
            },
        )
        self.assertEqual(cookie_logout.status_code, 200)
        with patch(
            'odoo.addons.alter3d_workspace_ui.controllers.mobile_app_controller.request',
            types.SimpleNamespace(env=self.env),
        ):
            self.assertNotIn(tok2_jti, Alter3dMobileAppController._load_revoked_tokens())

        self.opener.cookies.clear()
        after_cookie_logout = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'bundle'}),
            headers={
                'Content-Type': 'application/json',
                'Origin': 'https://localhost',
                'X-Alter-Mobile': '1',
                'X-Alter-Mobile-Token': token2,
            },
        )
        self.assertEqual(after_cookie_logout.status_code, 401)
        self.assertEqual(json.loads(after_cookie_logout.text).get('error'), 'invalid_mobile_token')

    def test_04_ai_voice_idor_and_invalid_proposal_guard(self):
        """Non-owner must get AccessError playing an Owner AI reply, and invalid proposal_id returns HTTP 400."""
        owner_env = self.env(user=self.owner_user, context={'allowed_company_ids': [self.company_a.id]})
        sales_env = self.env(user=self.sales_user, context={'allowed_company_ids': [self.company_a.id]})

        owner_res = owner_env['alter3d.user.dashboard'].rpc_ask_dashboard_ai('Solde trésorerie')
        owner_msg_id = (owner_res.get('ai_result') or {}).get('message_id')
        self.assertTrue(owner_msg_id)

        voice_res = owner_env['alter3d.user.dashboard'].rpc_synthesize_ai_reply_voice(owner_msg_id)
        self.assertEqual(voice_res.get('mode'), 'browser_speech')

        with self.assertRaises(AccessError):
            sales_env['alter3d.user.dashboard'].rpc_synthesize_ai_reply_voice(owner_msg_id)

        with self.assertRaises(ValidationError):
            owner_env['alter3d.user.dashboard'].rpc_synthesize_ai_reply_voice('not-an-int')

        # Invalid proposal_id via mobile API returns clean HTTP 400 (never unhandled 500)
        login_resp = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'login', 'login': self.owner_user.login, 'password': self.owner_pw}),
            headers={'Content-Type': 'application/json', 'Origin': 'https://localhost', 'X-Alter-Mobile': '1'},
        )
        token = json.loads(login_resp.text).get('mobile_token')
        self.assertTrue(token)
        bad_prop = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'decide_ai_proposal', 'proposal_id': 'bad-id', 'decision': 'approve'}),
            headers={
                'Content-Type': 'application/json',
                'Origin': 'https://localhost',
                'X-Alter-Mobile': '1',
                'X-Alter-Mobile-Token': token,
            },
        )
        self.assertEqual(bad_prop.status_code, 400)
        self.assertFalse(json.loads(bad_prop.text).get('ok'))
        bool_prop = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'decide_ai_proposal', 'proposal_id': True, 'decision': 'approve'}),
            headers={
                'Content-Type': 'application/json',
                'Origin': 'https://localhost',
                'X-Alter-Mobile': '1',
                'X-Alter-Mobile-Token': token,
            },
        )
        self.assertEqual(bool_prop.status_code, 400)
        self.assertFalse(json.loads(bool_prop.text).get('ok'))

        # SEC5-L2: Mobile ask_ai rejects prompts > 2000 characters with HTTP 400
        long_ai = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'ask_ai', 'prompt': 'X' * 2500}),
            headers={
                'Content-Type': 'application/json',
                'Origin': 'https://localhost',
                'X-Alter-Mobile': '1',
                'X-Alter-Mobile-Token': token,
            },
        )
        self.assertEqual(long_ai.status_code, 400)
        self.assertFalse(json.loads(long_ai.text).get('ok'))

    def test_05_sec4_l1_two_click_lid_relabel_never_auto_grants_consent(self):
        """SEC4-L1 & RC6-F1: Mobile bundle exposes phone_contacts + is_unlinked_lid, links @lid via HTTP bridge,
        and linking to a new customer with grant_consent=True leaves consent='unknown' and consent_granted=False."""
        owner_env = self.env(user=self.owner_user, context={'allowed_company_ids': [self.company_a.id]})
        sess = owner_env['alter3d.whatsapp.session'].with_company(self.company_a.id).create({
            'name': 'SEC4 L1 Bridge Session',
            'company_id': self.company_a.id,
            'instance_name': 'alter3d_p19_l1_sess',
            'transport_mode': 'simulation',
        })
        in_lid = self.env['alter3d.whatsapp.message']._create_inbound_message_internal({
            'company_id': self.company_a.id,
            'session_id': sess.id,
            'direction': 'inbound',
            'template_family': 'inbound_reply',
            'recipient_phone': 'lid:778899001122',
            'sender_display_name': 'Unverified LID Sender',
            'rendered_body': 'Salam khoya',
            'state': 'received',
            'idempotency_key': 'SEC4-L1-P19-LID-01',
        })
        contact = owner_env['alter3d.whatsapp.contact'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'session_id': sess.id,
            'remote_jid': '213550000166@s.whatsapp.net',
            'normalized_phone': '213550000166',
            'push_name': 'Address Book Contact',
        })
        self.env.flush_all()

        # RC6-F1: Verify Mobile HTTP bundle exposes phone_contacts + is_unlinked_lid on the @lid thread
        login_resp = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'login', 'login': self.owner_user.login, 'password': self.owner_pw}),
            headers={'Content-Type': 'application/json', 'Origin': 'https://localhost', 'X-Alter-Mobile': '1'},
        )
        self.assertEqual(login_resp.status_code, 200)
        login_data = json.loads(login_resp.text)
        token = login_data.get('mobile_token')
        self.assertTrue(token)
        wa_data_before = ((login_data.get('bundle') or {}).get('whatsapp') or {}).get('whatsapp_data') or {}
        phone_contact_ids = [int(c.get('id') or 0) for c in (wa_data_before.get('phone_contacts') or [])]
        self.assertIn(contact.id, phone_contact_ids)
        lid_threads = [
            th for th in (wa_data_before.get('threads') or [])
            if th.get('is_unlinked_lid') and int(th.get('unlinked_lid_message_id') or 0) == in_lid.id
        ]
        self.assertTrue(lid_threads, 'Expected unlinked @lid thread to carry is_unlinked_lid=True in mobile bundle')

        # Click 1 via Mobile HTTP bridge: link @lid thread to address-book contact (no Evolution-verified LID)
        link_resp = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({
                'action': 'link_wa_lid_contact',
                'message_id': in_lid.id,
                'contact_id': contact.id,
            }),
            headers={
                'Content-Type': 'application/json',
                'Origin': 'https://localhost',
                'X-Alter-Mobile': '1',
                'X-Alter-Mobile-Token': token,
            },
        )
        self.assertEqual(link_resp.status_code, 200)
        link_data = json.loads(link_resp.text)
        self.assertTrue(link_data.get('ok'))
        wa_data_after = ((link_data.get('bundle') or {}).get('whatsapp') or {}).get('whatsapp_data') or {}
        remaining_lid = [
            th for th in (wa_data_after.get('threads') or [])
            if th.get('is_unlinked_lid') and int(th.get('unlinked_lid_message_id') or 0) == in_lid.id
        ]
        self.assertFalse(remaining_lid)

        # SEC5-L1: Running an empty live sync (or @lid-only sync) after manual relabel MUST keep lid_verified_by_sync=False!
        sess.sudo()._upsert_evolution_contacts_and_heal_messages({}, {}, [])
        contact.invalidate_recordset(['lid_verified_by_sync'])
        self.assertFalse(contact.lid_verified_by_sync)

        # Click 2: Staff links relabelled thread to a brand-new customer with no phone and grant_consent=True
        new_cust = owner_env['res.partner'].with_company(self.company_a.id).create({
            'name': 'SEC4 L1 New Customer No Phone',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
        })
        res = owner_env['alter3d.user.dashboard'].with_company(self.company_a.id).rpc_link_whatsapp_thread_to_customer(
            in_lid.id, new_cust.id, grant_consent=True,
        )
        self.assertFalse(res.get('consent_granted'))
        new_cust.invalidate_recordset(['alter3d_wa_transactional_consent'])
        self.assertEqual(new_cust.alter3d_wa_transactional_consent, 'unknown')

        # RC7: Verify on-demand media download RPC + Mobile HTTP bridge enforce bool/RBAC/company guards
        bool_media = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'retry_wa_media', 'message_id': True}),
            headers={
                'Content-Type': 'application/json',
                'Origin': 'https://localhost',
                'X-Alter-Mobile': '1',
                'X-Alter-Mobile-Token': token,
            },
        )
        self.assertEqual(bool_media.status_code, 400)
        self.assertFalse(json.loads(bool_media.text).get('ok'))

        retry_ok = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'retry_wa_media', 'message_id': in_lid.id}),
            headers={
                'Content-Type': 'application/json',
                'Origin': 'https://localhost',
                'X-Alter-Mobile': '1',
                'X-Alter-Mobile-Token': token,
            },
        )
        self.assertEqual(retry_ok.status_code, 200)
        retry_json = json.loads(retry_ok.text)
        self.assertTrue(retry_json.get('ok'))
        self.assertTrue((retry_json.get('media_result') or {}).get('expired_or_unavailable'))

        # SEC16-R19-M1: Mobile bridge send_memo fails closed on demo keys ('chahine') & bool duration, and delivers user:<id> DM without posting to #general
        gen_chan = self.env['discuss.channel'].sudo().search(
            [('channel_type', '=', 'channel'), ('name', '=', 'general')], limit=1
        )
        gen_before = len(gen_chan.message_ids) if gen_chan else 0
        bad_memo = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'send_memo', 'recipient_key': 'chahine', 'text': 'Private memo leak check'}),
            headers={
                'Content-Type': 'application/json',
                'Origin': 'https://localhost',
                'X-Alter-Mobile': '1',
                'X-Alter-Mobile-Token': token,
            },
        )
        self.assertEqual(bad_memo.status_code, 400)
        self.assertFalse(json.loads(bad_memo.text).get('ok'))
        bad_dur = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'send_memo', 'recipient_key': 'general', 'text': 'Bool dur check', 'duration_sec': True}),
            headers={
                'Content-Type': 'application/json',
                'Origin': 'https://localhost',
                'X-Alter-Mobile': '1',
                'X-Alter-Mobile-Token': token,
            },
        )
        self.assertEqual(bad_dur.status_code, 400)
        self.assertFalse(json.loads(bad_dur.text).get('ok'))
        for malformed_payload in (
            {'action': 'send_memo', 'recipient_key': 'user:\u00b2', 'text': 'Unicode digit check'},
            {'action': 'send_memo', 'recipient_key': 'user:' + ('9' * 5000), 'text': 'Huge uid check'},
            {'action': 'send_memo', 'recipient_key': 'general', 'text': 123},
        ):
            bad_req = self.url_open(
                '/alter-mobile/api/session',
                data=json.dumps(malformed_payload),
                headers={
                    'Content-Type': 'application/json',
                    'Origin': 'https://localhost',
                    'X-Alter-Mobile': '1',
                    'X-Alter-Mobile-Token': token,
                },
            )
            self.assertEqual(bad_req.status_code, 400)
            self.assertFalse(json.loads(bad_req.text).get('ok'))
        dm_memo = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({
                'action': 'send_memo',
                'recipient_key': f'user:{self.sales_user.id}',
                'text': 'Direct mobile DM to sales',
                'duration_sec': 0,
            }),
            headers={
                'Content-Type': 'application/json',
                'Origin': 'https://localhost',
                'X-Alter-Mobile': '1',
                'X-Alter-Mobile-Token': token,
            },
        )
        self.assertEqual(dm_memo.status_code, 200)
        dm_json = json.loads(dm_memo.text)
        self.assertTrue(dm_json.get('ok'))
        self.assertEqual((dm_json.get('memo_result') or {}).get('delivered_to'), self.sales_user.name)
        gen_chan_after = self.env['discuss.channel'].sudo().search(
            [('channel_type', '=', 'channel'), ('name', '=', 'general')], limit=1
        )
        self.assertEqual(len(gen_chan_after.message_ids) if gen_chan_after else 0, gen_before)

    def test_08_sync_printers_and_sync_wa_mobile_bridge(self):
        """WEB-APP-SYNC-01: Mobile bridge sync_printers and sync_wa actions enforce auth, validate input, and return fresh bundles."""
        # Unauthenticated calls must return 401
        for act in ('sync_printers', 'sync_wa'):
            r_unauth = self.url_open(
                '/alter-mobile/api/session',
                data=json.dumps({'action': act}),
                headers={
                    'Content-Type': 'application/json',
                    'Origin': 'https://localhost',
                    'X-Alter-Mobile': '1',
                },
            )
            self.assertEqual(r_unauth.status_code, 401)

        # Login as Owner to get mobile bearer token
        r_login = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'login', 'login': self.owner_user.login, 'password': self.owner_pw}),
            headers={
                'Content-Type': 'application/json',
                'Origin': 'https://localhost',
                'X-Alter-Mobile': '1',
            },
        )
        self.assertEqual(r_login.status_code, 200)
        token = json.loads(r_login.text).get('mobile_token')
        self.assertTrue(token)
        auth_headers = {
            'Content-Type': 'application/json',
            'Origin': 'https://localhost',
            'X-Alter-Mobile': '1',
            'X-Alter-Mobile-Token': token,
        }

        # Malformed printer_id returns 400
        for bad_pid in (True, -1, 'invalid'):
            r_bad = self.url_open(
                '/alter-mobile/api/session',
                data=json.dumps({'action': 'sync_printers', 'printer_id': bad_pid}),
                headers=auth_headers,
            )
            self.assertEqual(r_bad.status_code, 400)

        # Authenticated Owner sync_printers & sync_wa return 200 with fresh bundle
        r_prt = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'sync_printers'}),
            headers=auth_headers,
        )
        self.assertEqual(r_prt.status_code, 200)
        prt_data = json.loads(r_prt.text)
        self.assertTrue(prt_data.get('ok'))
        self.assertIsInstance(prt_data.get('bundle'), dict)
        self.assertIn('synced_at_display', prt_data.get('workspace') or {})

        r_wa = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'sync_wa'}),
            headers=auth_headers,
        )
        self.assertEqual(r_wa.status_code, 200)
        wa_data = json.loads(r_wa.text)
        self.assertTrue(wa_data.get('ok'))
        self.assertIsInstance(wa_data.get('bundle'), dict)
        self.assertEqual((wa_data.get('wa_sync') or {}).get('executed_action'), 'sync_all')

        # Static bundle verification for mobile sync UI parity
        js_text = self.url_open('/alter-mobile/app.js').text
        self.assertIn('mobile-printers-sync-btn', js_text)
        self.assertIn('wa-sync-btn', js_text)
        self.assertIn('syncMobilePrintersNow', js_text)
        self.assertIn('syncMobileWhatsappNow', js_text)

    def test_09_wave6_mobile_sync_expenses_purchases_3_caisses_and_wa_approval(self):
        """Wave 6 WEB-APP-SYNC-01: Mobile bundle & actions sync 3 Caisses (Owner only), Expenses + photo, Purchases, BL & WA PDF approval."""
        import base64 as _b64

        # 1. Login as Sales -> three_caisses & expenses MUST be empty/None, create_expense returns 403
        r_sales_login = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'login', 'login': self.sales_user.login, 'password': self.owner_pw}),
            headers={'Content-Type': 'application/json', 'Origin': 'https://localhost', 'X-Alter-Mobile': '1'},
        )
        self.assertEqual(r_sales_login.status_code, 200)
        sales_json = json.loads(r_sales_login.text)
        sales_tok = sales_json.get('mobile_token')
        sales_bundle = sales_json.get('bundle') or {}
        self.assertIsNone(sales_bundle.get('three_caisses'))
        self.assertEqual(sales_bundle.get('expenses'), [])
        self.assertEqual(sales_bundle.get('expense_categories'), [])

        sales_hdrs = {
            'Content-Type': 'application/json',
            'Origin': 'https://localhost',
            'X-Alter-Mobile': '1',
            'X-Alter-Mobile-Token': sales_tok,
        }
        r_sales_exp = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'create_expense', 'amount': 5000, 'description': 'Unauthorized'}),
            headers=sales_hdrs,
        )
        self.assertEqual(r_sales_exp.status_code, 403)

        # 2. Login as Owner -> sees 12 expense_categories & three_caisses, can create expense with PNG receipt & approve WA PDF
        r_owner_login = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'login', 'login': self.owner_user.login, 'password': self.owner_pw}),
            headers={'Content-Type': 'application/json', 'Origin': 'https://localhost', 'X-Alter-Mobile': '1'},
        )
        self.assertEqual(r_owner_login.status_code, 200)
        owner_json = json.loads(r_owner_login.text)
        owner_tok = owner_json.get('mobile_token')
        owner_bundle = owner_json.get('bundle') or {}
        self.assertIn('purchases', owner_bundle)
        self.assertIn('bons_livraison', owner_bundle)
        if 'alter3d.kpi.snapshot' in self.env:
            self.assertIsInstance(owner_bundle.get('three_caisses'), dict)
            self.assertIn('fayda_safya_net_profit_dzd', owner_bundle['three_caisses'])

        owner_hdrs = {
            'Content-Type': 'application/json',
            'Origin': 'https://localhost',
            'X-Alter-Mobile': '1',
            'X-Alter-Mobile-Token': owner_tok,
        }
        if 'alter3d.petty.cash.expense' in self.env and owner_bundle.get('expense_categories'):
            self.assertGreaterEqual(len(owner_bundle['expense_categories']), 12)
            sample_png_b64 = _b64.b64encode(
                b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde'
                b'\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82'
            ).decode('ascii')
            r_exp = self.url_open(
                '/alter-mobile/api/session',
                data=json.dumps({
                    'action': 'create_expense',
                    'category_id': owner_bundle['expense_categories'][0]['id'],
                    'amount': 120000,
                    'spread_months': '12',
                    'description': 'Kra atelier annuel mobile test',
                    'receipt_base64': sample_png_b64,
                    'receipt_filename': 'recu_kra.png',
                    'auto_post': True,
                }),
                headers=owner_hdrs,
            )
            self.assertEqual(r_exp.status_code, 200)
            exp_data = json.loads(r_exp.text)
            self.assertTrue(exp_data.get('ok'))
            self.assertTrue((exp_data.get('expense_result') or {}).get('has_receipt'))
            self.assertEqual((exp_data.get('expense_result') or {}).get('state'), 'posted')
            created_exp = self.env['alter3d.petty.cash.expense'].sudo().browse(exp_data['expense_result']['id'])
            self.assertEqual(created_exp.state, 'posted')

        # 3. Mobile WA outbound PDF approval gate (Sales 400/AccessError vs Owner 200 sent)
        shared_sess = self.env['alter3d.whatsapp.session'].sudo().create({
            'name': 'Mobile Bridge Shared WA',
            'company_id': self.company_a.id,
            'line_slot': 'line_2_partner',
            'visibility_mode': 'shared_company',
            'instance_name': 'mobile_bridge_w6_shared',
        })
        cust = self.env['res.partner'].sudo().create({
            'name': 'Mobile Bridge PDF Client',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'phone': '0772334455',
            'alter3d_wa_transactional_consent': 'granted',
        })
        pending_pdf = self.env['alter3d.whatsapp.message'].with_user(self.sales_user).with_company(
            self.company_a.id
        ).queue_pdf_for_owner_approval(
            company=self.company_a,
            partner=cust,
            pdf_bytes=b'%PDF-1.4\n%Mobile bridge PDF\n%%EOF',
            filename='BL_Mobile.pdf',
            session_id=shared_sess.id,
        )
        r_sales_app = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'approve_wa_outbound', 'message_id': pending_pdf.id}),
            headers=sales_hdrs,
        )
        self.assertEqual(r_sales_app.status_code, 400)

        r_owner_app = self.url_open(
            '/alter-mobile/api/session',
            data=json.dumps({'action': 'approve_wa_outbound', 'message_id': pending_pdf.id}),
            headers=owner_hdrs,
        )
        self.assertEqual(r_owner_app.status_code, 200)
        self.assertEqual(json.loads(r_owner_app.text)['whatsapp_approval_result']['state'], 'sent')

        js_text = self.url_open('/alter-mobile/app.js').text
        for marker in (
            'mobile-three-caisses-card',
            'mobile-expenses-card',
            'mobile-purchases-card',
            'mobile-bl-card',
            'mobile-wa-pending-approvals',
            'mobile-wa-funnel-pills',
            'Nouveau client WhatsApp (Fiche en attente)',
        ):
            self.assertIn(marker, js_text)
        self.assertNotIn('WhatsApp #${tail}', js_text)


    def test_10_sec_n1_three_caisses_percentages_honor_zero_and_one_hundred(self):
        """SEC-N1: a 0% or 100% reinvestment rate must reach Mobile exactly, never replaced by a fallback."""
        if 'alter3d.kpi.snapshot' not in self.env:
            self.skipTest('Analytics module not installed')
        for reinvest, dividends in ((0.0, 100.0), (100.0, 0.0), (35.0, 65.0)):
            self.company_a.sudo().write({'alter3d_caisse2_reinvest_pct': reinvest})
            login = self.url_open(
                '/alter-mobile/api/session',
                data=json.dumps({'action': 'login', 'login': self.owner_user.login, 'password': self.owner_pw}),
                headers={'Content-Type': 'application/json', 'Origin': 'https://localhost', 'X-Alter-Mobile': '1'},
            )
            self.assertEqual(login.status_code, 200)
            three = (json.loads(login.text).get('bundle') or {}).get('three_caisses') or {}
            self.assertEqual(three.get('reinvest_pct'), reinvest)
            self.assertEqual(three.get('dividends_pct'), dividends)
