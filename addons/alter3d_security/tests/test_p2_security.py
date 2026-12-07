from odoo.tests import HttpCase, TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestPhase2SecuritySignupPolicy(TransactionCase):
    """F2: Verify invitation-only signup policy (auth_signup.invitation_scope = 'b2b')."""

    def test_01_invitation_only_signup_scope_enforced(self):
        param_val = self.env['ir.config_parameter'].sudo().get_param('auth_signup.invitation_scope')
        self.assertEqual(param_val, 'b2b')
        Users = self.env['res.users'].sudo()
        if hasattr(Users, '_get_signup_invitation_scope'):
            self.assertEqual(Users._get_signup_invitation_scope(), 'b2b')


@tagged('post_install', '-at_install')
class TestPhase2SecuritySignupHttp(HttpCase):
    """F2: Verify unauthenticated /web/signup never exposes an open self-registration form."""

    def test_01_public_web_signup_without_token_refused(self):
        self.assertEqual(
            self.env['ir.config_parameter'].sudo().get_param('auth_signup.invitation_scope'),
            'b2b',
        )
        if getattr(self, 'session', None):
            self.logout()
        self.opener.cookies.clear()
        resp = self.url_open('/web/signup', allow_redirects=False)
        self.assertIn(resp.status_code, (302, 303, 404))
        body = resp.content.decode('utf-8', errors='ignore')
        self.assertNotIn('oe_signup_form', body)
