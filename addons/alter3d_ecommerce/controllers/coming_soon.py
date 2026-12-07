import ipaddress
from urllib.parse import urlparse

from odoo import http
from odoo.http import Response, request

from ..models.launch_campaign import format_algiers_datetime


_ALLOWED_PUBLIC_LANGS = ('fr', 'en')
_SUPPORT_WHATSAPP_URL = 'https://wa.me/213770043133'
_PUBLIC_FORM_KEYS = (
    'full_name',
    'phone',
    'email',
    'street',
    'city',
    'wilaya_code',
    'company_name',
    'lang',
    'accept_terms',
    'marketing_opt_in',
    'idempotency_key',
)
_PAGE_CSP = (
    "default-src 'none'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "font-src 'self'; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "frame-ancestors 'self'; "
    "base-uri 'none'; "
    "form-action 'self'"
)
_API_HEADERS = [
    ('Cache-Control', 'no-store'),
    ('X-Content-Type-Options', 'nosniff'),
    ('Referrer-Policy', 'same-origin'),
]


class Alter3dComingSoonController(http.Controller):
    """Public launch page (/coming-soon, /alter-launch) and its same-origin launch ticket API."""

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _public_context():
        storefront = request.env['alter3d.storefront'].sudo()._resolve_public_storefront(request.httprequest.host)
        campaign = request.env['alter3d.launch.campaign'].sudo()._resolve_public_campaign(storefront)
        return storefront, campaign

    @staticmethod
    def _remote_is_private():
        try:
            addr = ipaddress.ip_address((request.httprequest.remote_addr or '').strip())
        except ValueError:
            return False
        if not addr.is_loopback:
            return False
        headers = request.httprequest.headers
        has_xff = bool((headers.get('X-Forwarded-For') or '').strip())
        has_xfh = bool((headers.get('X-Forwarded-Host') or '').strip())
        return (not has_xff) or has_xfh

    @staticmethod
    def _same_origin():
        headers = request.httprequest.headers
        origin = headers.get('Origin')
        if origin:
            return urlparse(origin).netloc.lower() == (request.httprequest.host or '').lower()
        return headers.get('Sec-Fetch-Site') in (None, 'same-origin')

    @staticmethod
    def _json(payload, status=200):
        return request.make_json_response(payload, headers=list(_API_HEADERS), status=status)

    def _api_campaign(self):
        if not self._same_origin():
            return None, self._json({'status': 'error'}, status=403)
        _storefront, campaign = self._public_context()
        if not campaign:
            return None, self._json({'status': 'closed'})
        return campaign, None

    # ------------------------------------------------------------------
    # Page
    # ------------------------------------------------------------------
    @http.route(
        ['/coming-soon', '/alter-launch'],
        type='http',
        auth='public',
        website=False,
        methods=['GET'],
    )
    def coming_soon_page(self, lang=None, **kwargs):
        safe_lang = lang if lang in _ALLOWED_PUBLIC_LANGS else 'fr'
        storefront, campaign = self._public_context()
        countdown_target_iso = request.env['alter3d.storefront'].sudo()._get_public_countdown_target_iso(storefront)
        target_dt = storefront.countdown_target_at if (storefront and countdown_target_iso) else False
        campaign_state = campaign._public_state() if campaign else 'none'
        is_preview = bool(
            campaign
            and campaign.verification_mode == 'sandbox_preview'
            and campaign._sandbox_preview_allowed(self._remote_is_private())
        )
        verification_mode = 'preview' if is_preview else 'whatsapp'
        wilayas = request.env['alter3d.dz.wilaya'].sudo().search([('active', '=', True)])
        html = request.env['ir.ui.view'].sudo()._render_template(
            'alter3d_ecommerce.coming_soon_page',
            {
                'countdown_target_iso': countdown_target_iso,
                'target_label_fr': format_algiers_datetime(target_dt, 'fr') if target_dt else '',
                'target_label_en': format_algiers_datetime(target_dt, 'en') if target_dt else '',
                'initial_lang': safe_lang,
                'live_url': storefront._get_public_live_url() if storefront else '',
                'campaign_state': campaign_state,
                'verification_mode': verification_mode,
                'csrf_token': request.csrf_token(),
                'terms_fr': campaign.terms_fr or '' if campaign else '',
                'terms_en': campaign.terms_en or '' if campaign else '',
                'privacy_fr': campaign.privacy_notice_fr or '' if campaign else '',
                'privacy_en': campaign.privacy_notice_en or '' if campaign else '',
                'wilayas': [{'code': w.code, 'name': w.name} for w in wilayas],
                'support_whatsapp_url': _SUPPORT_WHATSAPP_URL,
            },
        )
        if isinstance(html, bytes):
            html = html.decode('utf-8')
        else:
            html = str(html)
        if not html.lstrip().lower().startswith('<!doctype'):
            html = '<!DOCTYPE html>\n' + html
        return Response(
            html,
            status=200,
            content_type='text/html; charset=utf-8',
            headers=[
                ('X-Content-Type-Options', 'nosniff'),
                ('X-Frame-Options', 'SAMEORIGIN'),
                ('Referrer-Policy', 'strict-origin-when-cross-origin'),
                ('Cache-Control', 'no-store'),
                ('Permissions-Policy', 'camera=(), microphone=(), geolocation=(), payment=()'),
                ('Content-Security-Policy', _PAGE_CSP),
            ],
        )

    # ------------------------------------------------------------------
    # Launch ticket API (POST + Odoo CSRF + same-origin)
    # ------------------------------------------------------------------
    @http.route('/alter-launch/api/register', type='http', auth='public', methods=['POST'], csrf=True)
    def launch_register(self, **post):
        campaign, error = self._api_campaign()
        if error:
            return error
        data = {key: post.get(key) for key in _PUBLIC_FORM_KEYS}
        result = campaign._public_register(
            data,
            ip_address=request.httprequest.remote_addr or '',
            allow_preview=campaign._sandbox_preview_allowed(self._remote_is_private()),
        )
        return self._json(result)

    @http.route('/alter-launch/api/verify', type='http', auth='public', methods=['POST'], csrf=True)
    def launch_verify(self, token=None, code=None, idempotency_key=None, **post):
        campaign, error = self._api_campaign()
        if error:
            return error
        return self._json(campaign._public_verify(token or '', code or '', idempotency_key or ''))

    @http.route('/alter-launch/api/resend', type='http', auth='public', methods=['POST'], csrf=True)
    def launch_resend(self, token=None, **post):
        campaign, error = self._api_campaign()
        if error:
            return error
        return self._json(campaign._public_resend(token or ''))

    @http.route('/alter-launch/api/ticket', type='http', auth='public', methods=['POST'], csrf=True)
    def launch_ticket(self, token=None, idempotency_key=None, **post):
        campaign, error = self._api_campaign()
        if error:
            return error
        return self._json(campaign._public_ticket(token or '', idempotency_key or ''))
