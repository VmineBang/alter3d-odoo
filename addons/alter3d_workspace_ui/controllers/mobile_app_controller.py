import base64
import hashlib
import hmac
import json
import logging
import mimetypes
import os
import secrets
import time
from pathlib import Path
from urllib.parse import urlparse

from odoo import http
from odoo.exceptions import AccessDenied, AccessError, UserError, ValidationError
from odoo.http import Response, request

_logger = logging.getLogger(__name__)


_LOOPBACK_ORIGINS = frozenset({
    'http://127.0.0.1:18993',
    'http://localhost:18993',
    'http://127.0.0.1:28069',
    'http://localhost:28069',
})

_CAPACITOR_ORIGINS = frozenset({
    'https://localhost',
    'capacitor://localhost',
})

_MOBILE_TOKEN_TTL_SEC = 1800
_REVOKED_TOKENS_PARAM = 'alter3d.mobile_revoked_tokens'

_MOBILE_CSP_PROD_CONNECT = (
    "https://erp.alter3dprint.com https://alter3dprint.com "
    "https://*.alter3dprint.com https://*.alter3d.local"
)
_MOBILE_CSP_DEV_CONNECT = (
    "http://127.0.0.1:* https://127.0.0.1:* http://localhost:* https://localhost:* http://10.0.2.2:*"
)


def _is_loopback_hostname(host_header):
    hostname = (host_header or '').strip().lower().split(':', 1)[0]
    return hostname in ('127.0.0.1', 'localhost')


def _build_mobile_csp(host_header=''):
    """SEC-07: Production HTTPS hosts receive strictly HTTPS connect-src; loopback dev hosts allow local testing."""
    connect_extra = (
        f"{_MOBILE_CSP_PROD_CONNECT} {_MOBILE_CSP_DEV_CONNECT}"
        if _is_loopback_hostname(host_header)
        else _MOBILE_CSP_PROD_CONNECT
    )
    return (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; "
        "media-src 'self' data: blob:; "
        "font-src 'self' data:; "
        f"connect-src 'self' {connect_extra}; "
        "frame-ancestors 'self'"
    )


def _b64u_encode(raw_bytes):
    return base64.urlsafe_b64encode(raw_bytes).rstrip(b'=').decode('ascii')


def _b64u_decode(text):
    pad = '=' * (-len(text) % 4)
    return base64.urlsafe_b64decode((text + pad).encode('ascii'))


def _resolve_mobile_www_root():
    mnt_root = Path('/mnt/mobile-app-www')
    if mnt_root.is_dir():
        return mnt_root.resolve()
    repo_root = Path(__file__).resolve().parents[3] / 'mobile_app' / 'www'
    if repo_root.is_dir():
        return repo_root.resolve()
    alt_root = Path('/mnt/extra-addons').parent / 'mobile_app' / 'www'
    return alt_root.resolve()


class Alter3dMobileAppController(http.Controller):
    """Same-origin static server (/alter-mobile) & token/session JSON bridge for mobile_app/www."""

    @staticmethod
    def _is_origin_allowed(origin, host):
        if not origin:
            return True
        if origin in _CAPACITOR_ORIGINS:
            return True
        is_loopback_host = _is_loopback_hostname(host)
        if origin in _LOOPBACK_ORIGINS:
            return is_loopback_host
        parsed = urlparse(origin)
        origin_netloc = (parsed.netloc or '').lower()
        origin_scheme = (parsed.scheme or '').lower()
        if not origin_netloc or origin_netloc != (host or '').strip().lower():
            return False
        if origin_scheme == 'https':
            return True
        return origin_scheme == 'http' and is_loopback_host

    @staticmethod
    def _cors_headers(origin_allowed=True):
        origin = (request.httprequest.headers.get('Origin') or '').strip()
        host = (request.httprequest.host or '').strip().lower()
        is_loopback_host = _is_loopback_hostname(host)
        headers = [
            ('Cache-Control', 'no-store'),
            ('X-Content-Type-Options', 'nosniff'),
            ('Referrer-Policy', 'same-origin'),
        ]
        if origin_allowed and origin and (
            origin in _CAPACITOR_ORIGINS
            or (is_loopback_host and origin in _LOOPBACK_ORIGINS)
        ):
            headers.extend([
                ('Access-Control-Allow-Origin', origin),
                ('Access-Control-Allow-Credentials', 'true'),
                ('Access-Control-Allow-Methods', 'POST, OPTIONS'),
                ('Access-Control-Allow-Headers', 'Content-Type, X-Alter-Mobile, X-Alter-Mobile-Token'),
                ('Access-Control-Expose-Headers', 'X-Alter-Mobile-Token'),
                ('Vary', 'Origin'),
            ])
        return headers

    @staticmethod
    def _get_mobile_token_signing_key():
        secret = (request.env['ir.config_parameter'].sudo().get_param('database.secret') or '').strip()
        if not secret:
            raise RuntimeError('database.secret is required to sign mobile tokens')
        return hmac.new(secret.encode('utf-8'), b'alter3d.mobile.token.v1', hashlib.sha256).digest()

    @classmethod
    def _load_user_logout_gens(cls):
        raw = request.env['ir.config_parameter'].sudo().get_param('alter3d_workspace_ui.mobile_user_logout_gen') or '{}'
        try:
            data = json.loads(raw)
        except Exception:
            data = {}
        if not isinstance(data, dict):
            return {}
        out = {}
        for k, v in data.items():
            try:
                out[str(int(k))] = int(v)
            except (TypeError, ValueError):
                continue
        return out

    @classmethod
    def _bump_user_logout_gen(cls, uid):
        if not uid:
            return
        gens = cls._load_user_logout_gens()
        key = str(int(uid))
        gens[key] = int(gens.get(key, 0)) + 1
        request.env['ir.config_parameter'].sudo().set_param(
            'alter3d_workspace_ui.mobile_user_logout_gen',
            json.dumps(gens, separators=(',', ':'), sort_keys=True),
        )

    @classmethod
    def _user_pwd_fingerprint(cls, uid, signing_key):
        request.env.cr.execute(
            "SELECT COALESCE(password, '') FROM res_users WHERE id = %s AND active IS TRUE",
            (int(uid),),
        )
        row = request.env.cr.fetchone()
        if not row:
            return ''
        # SEC-R10 N2: Fold per-user logout generation counter into psig so revocation is eviction-proof
        logout_gen = cls._load_user_logout_gens().get(str(int(uid)), 0)
        return hmac.new(
            signing_key,
            f'pwd:{int(uid)}:g{logout_gen}:{row[0]}'.encode('utf-8'),
            hashlib.sha256,
        ).hexdigest()[:16]

    @classmethod
    def _mint_mobile_token(cls, uid, ttl_sec=_MOBILE_TOKEN_TTL_SEC, now_ts=None):
        signing_key = cls._get_mobile_token_signing_key()
        psig = cls._user_pwd_fingerprint(uid, signing_key)
        if not psig:
            raise AccessDenied('User inactive or missing')
        now = int(time.time() if now_ts is None else now_ts)
        payload = {
            'uid': int(uid),
            'db': request.env.cr.dbname,
            'iat': now,
            'exp': now + int(ttl_sec),
            'jti': secrets.token_hex(12),
            'psig': psig,
        }
        payload_raw = json.dumps(payload, separators=(',', ':'), sort_keys=True).encode('utf-8')
        payload_b64 = _b64u_encode(payload_raw)
        sig_b64 = _b64u_encode(hmac.new(signing_key, payload_b64.encode('ascii'), hashlib.sha256).digest())
        return f'v1.{payload_b64}.{sig_b64}'

    @classmethod
    def _load_revoked_tokens(cls, now_ts=None):
        now = int(time.time() if now_ts is None else now_ts)
        raw = request.env['ir.config_parameter'].sudo().get_param(_REVOKED_TOKENS_PARAM) or '{}'
        try:
            data = json.loads(raw)
        except Exception:
            data = {}
        if not isinstance(data, dict):
            return {}
        return {
            str(k): int(v)
            for k, v in data.items()
            if isinstance(k, str) and isinstance(v, (int, float)) and int(v) > now
        }

    @classmethod
    def _revoke_mobile_token(cls, jti, exp, uid=0):
        if uid:
            cls._bump_user_logout_gen(uid)
        if not jti:
            return
        now = int(time.time())
        if int(exp or 0) <= now:
            return
        revoked = cls._load_revoked_tokens(now_ts=now)
        revoked[str(jti)] = int(exp)
        if len(revoked) > 10000:
            newest = sorted(revoked.items(), key=lambda kv: kv[1], reverse=True)[:10000]
            revoked = dict(newest)
        request.env['ir.config_parameter'].sudo().set_param(
            _REVOKED_TOKENS_PARAM,
            json.dumps(revoked, separators=(',', ':'), sort_keys=True),
        )

    @classmethod
    def _verify_mobile_token(cls, token_str, now_ts=None):
        if not token_str or not isinstance(token_str, str):
            return (0, '', 0)
        parts = token_str.strip().split('.')
        if len(parts) != 3 or parts[0] != 'v1':
            return (0, '', 0)
        _, payload_b64, sig_b64 = parts
        try:
            signing_key = cls._get_mobile_token_signing_key()
            expected_sig = _b64u_encode(
                hmac.new(signing_key, payload_b64.encode('ascii'), hashlib.sha256).digest()
            )
            if not hmac.compare_digest(expected_sig, sig_b64):
                return (0, '', 0)
            payload = json.loads(_b64u_decode(payload_b64).decode('utf-8'))
        except Exception:
            return (0, '', 0)
        if not isinstance(payload, dict):
            return (0, '', 0)
        if payload.get('db') != request.env.cr.dbname:
            return (0, '', 0)
        now = int(time.time() if now_ts is None else now_ts)
        try:
            exp = int(payload.get('exp') or 0)
            uid = int(payload.get('uid') or 0)
        except (TypeError, ValueError):
            return (0, '', 0)
        if uid <= 0 or exp <= now:
            return (0, '', 0)
        jti = str(payload.get('jti') or '').strip()
        if not jti or jti in cls._load_revoked_tokens(now_ts=now):
            return (0, '', 0)
        user = request.env['res.users'].sudo().browse(uid)
        if not user.exists() or not user.active or user.share:
            return (0, '', 0)
        expected_psig = cls._user_pwd_fingerprint(uid, signing_key)
        if not expected_psig or not hmac.compare_digest(str(payload.get('psig') or ''), expected_psig):
            return (0, '', 0)
        return (uid, jti, exp)

    @http.route(
        '/alter-mobile',
        type='http',
        auth='public',
        website=False,
        methods=['GET', 'HEAD'],
        csrf=False,
    )
    def mobile_app_redirect_slash(self, **kwargs):
        qs = request.httprequest.query_string.decode('utf-8', errors='ignore')
        target = f'/alter-mobile/?{qs}' if qs else '/alter-mobile/'
        return request.redirect(target, code=302)

    @http.route(
        ['/alter-mobile/', '/alter-mobile/<path:subpath>'],
        type='http',
        auth='public',
        website=False,
        methods=['GET', 'HEAD'],
        csrf=False,
    )
    def serve_mobile_app_static(self, subpath='', **kwargs):
        root = _resolve_mobile_www_root()
        if not root.is_dir():
            return Response('Mobile app bundle not mounted.', status=404)

        rel = (subpath or 'index.html').lstrip('/')
        if not rel or rel.endswith('/'):
            rel = 'index.html'

        candidate = (root / rel).resolve()
        try:
            common = os.path.commonpath([str(root), str(candidate)])
        except ValueError:
            return Response('Not found', status=404)
        if common != str(root) or not candidate.is_file():
            return Response('Not found', status=404)

        mime, _enc = mimetypes.guess_type(str(candidate))
        if candidate.suffix == '.js':
            mime = 'application/javascript; charset=utf-8'
        elif candidate.suffix == '.css':
            mime = 'text/css; charset=utf-8'
        elif candidate.suffix == '.svg':
            mime = 'image/svg+xml'
        elif candidate.suffix == '.woff2':
            mime = 'font/woff2'
        elif candidate.suffix == '.html':
            mime = 'text/html; charset=utf-8'
        elif not mime:
            mime = 'application/octet-stream'

        headers = [
            ('Content-Type', mime),
            ('X-Content-Type-Options', 'nosniff'),
            ('Referrer-Policy', 'same-origin'),
            ('Cache-Control', 'no-cache'),
        ]
        data = candidate.read_bytes()
        if candidate.suffix == '.html':
            csp_val = _build_mobile_csp(request.httprequest.host)
            headers.append(('Content-Security-Policy', csp_val))
            # SEC-07: Keep static mobile_app/www/index.html strictly HTTPS-only for Capacitor builds;
            # allow loopback meta CSP injection only when served live over HTTP on localhost/127.0.0.1.
            if candidate.name == 'index.html' and _is_loopback_hostname(request.httprequest.host):
                import re
                meta_csp = csp_val.replace("; frame-ancestors 'self'", "")
                html_text = data.decode('utf-8', errors='replace')
                html_text = re.sub(
                    r'(<meta\s+http-equiv="Content-Security-Policy"\s+content=")[^"]*(")',
                    lambda m: f'{m.group(1)}{meta_csp}{m.group(2)}',
                    html_text,
                    count=1,
                )
                data = html_text.encode('utf-8')
        return Response(data, status=200, headers=headers)

    @http.route(
        '/alter-mobile/api/session',
        type='http',
        auth='public',
        website=False,
        methods=['POST', 'OPTIONS'],
        csrf=False,
    )
    def mobile_session_bridge(self, **kwargs):
        origin = (request.httprequest.headers.get('Origin') or '').strip()
        host = (request.httprequest.host or '').strip().lower()
        origin_allowed = self._is_origin_allowed(origin, host)
        headers = self._cors_headers(origin_allowed=origin_allowed)
        if not origin_allowed:
            return request.make_json_response(
                {'ok': False, 'error': 'forbidden_origin'},
                headers=headers,
                status=403,
            )
        if request.httprequest.method == 'OPTIONS':
            return Response('', status=204, headers=headers)

        if (request.httprequest.headers.get('X-Alter-Mobile') or '').strip() != '1':
            return request.make_json_response({'ok': False, 'error': 'missing_mobile_header'}, headers=headers, status=403)

        try:
            payload = request.get_json_data() or {}
        except Exception:
            payload = {}

        action = str(payload.get('action') or 'bundle').strip()
        raw_token = (request.httprequest.headers.get('X-Alter-Mobile-Token') or '').strip()
        issued_mobile_token = ''
        try:
            if action == 'login':
                login = str(payload.get('login') or '').strip()
                password = str(payload.get('password') or '')
                if not login or not password:
                    return request.make_json_response(
                        {'ok': False, 'error': 'missing_credentials'},
                        headers=headers,
                        status=400,
                    )
                auth_info = request.session.authenticate(
                    request.env,
                    {'login': login, 'password': password, 'type': 'password'},
                )
                uid = auth_info.get('uid') if isinstance(auth_info, dict) else int(auth_info or 0)
                if not uid or request.env.user.share:
                    request.session.logout(keep_db=True)
                    return request.make_json_response(
                        {'ok': False, 'error': 'invalid_credentials'},
                        headers=headers,
                        status=401,
                    )
                issued_mobile_token = self._mint_mobile_token(uid)
                headers.append(('X-Alter-Mobile-Token', issued_mobile_token))
            elif action == 'logout':
                if raw_token:
                    tok_uid, tok_jti, tok_exp = self._verify_mobile_token(raw_token)
                    if tok_uid and tok_jti:
                        self._revoke_mobile_token(tok_jti, tok_exp, uid=tok_uid)
                elif request.session.uid:
                    self._bump_user_logout_gen(request.session.uid)
                request.session.logout(keep_db=True)
                return request.make_json_response({'ok': True, 'authenticated': False}, headers=headers, status=200)
            else:
                if raw_token:
                    tok_uid, _tok_jti, _tok_exp = self._verify_mobile_token(raw_token)
                    if not tok_uid:
                        return request.make_json_response(
                            {'ok': False, 'authenticated': False, 'error': 'invalid_mobile_token'},
                            headers=headers,
                            status=401,
                        )
                    request.update_env(user=tok_uid)
                else:
                    uid = request.session.uid
                    if not uid or request.env.user.share:
                        return request.make_json_response(
                            {'ok': False, 'authenticated': False, 'error': 'unauthenticated'},
                            headers=headers,
                            status=401,
                        )

            uid = request.env.user.id
            if not uid or request.env.user.share:
                return request.make_json_response(
                    {'ok': False, 'authenticated': False, 'error': 'unauthenticated'},
                    headers=headers,
                    status=401,
                )

            if action == 'save_layout':
                Dash = request.env['alter3d.user.dashboard']
                dash = Dash.action_get_or_bootstrap_my_dashboard()
                specs = payload.get('widget_specs') or []
                ws = dash.action_save_layout_snapshot(
                    specs,
                    density=payload.get('density'),
                    animation_level=payload.get('animation_level'),
                    spiritual_display_mode=payload.get('spiritual_display_mode'),
                    spiritual_interval_min=payload.get('spiritual_interval_min'),
                )
                return request.make_json_response(
                    {'ok': True, 'authenticated': True, 'workspace': ws},
                    headers=headers,
                    status=200,
                )

            if action == 'accept_qc':
                job_id = int(payload.get('job_id') or 0)
                res = request.env['alter3d.user.dashboard'].rpc_accept_print_job_qc(
                    job_id,
                    dimensional_ok=bool(payload.get('dimensional_ok')),
                    surface_ok=bool(payload.get('surface_ok')),
                )
                return request.make_json_response(
                    {'ok': True, 'authenticated': True, 'workspace': res},
                    headers=headers,
                    status=200,
                )

            if action == 'send_wa':
                res = request.env['alter3d.user.dashboard'].rpc_send_whatsapp_manual_reply(
                    payload.get('thread_key'),
                    payload.get('text'),
                    template_family=payload.get('template_family') or 'order_ready',
                    session_id=payload.get('session_id') or False,
                )
                return request.make_json_response(
                    {'ok': True, 'authenticated': True, 'workspace': res},
                    headers=headers,
                    status=200,
                )

            if action == 'send_devis_wa':
                res = request.env['alter3d.user.dashboard'].rpc_send_devis_whatsapp_dashboard(
                    payload.get('sale_order_id'),
                    session_id=payload.get('session_id') or False,
                )
                return request.make_json_response(
                    {'ok': True, 'authenticated': True, 'workspace': res},
                    headers=headers,
                    status=200,
                )

            if action == 'send_wa_media':
                res = request.env['alter3d.user.dashboard'].rpc_send_whatsapp_media(
                    thread_key=payload.get('thread_key'),
                    filename=payload.get('filename') or '',
                    mimetype=payload.get('mimetype') or '',
                    data_base64=payload.get('data_base64') or '',
                    caption=payload.get('caption') or '',
                    template_family=payload.get('template_family') or 'order_ready',
                    session_id=payload.get('session_id') or False,
                )
                return request.make_json_response(
                    {
                        'ok': True,
                        'authenticated': True,
                        'workspace': res,
                        'whatsapp_media_result': res.get('whatsapp_media_result') if isinstance(res, dict) else None,
                    },
                    headers=headers,
                    status=200,
                )

            if action == 'send_memo':
                raw_text = payload.get('text', '')
                raw_recip = payload.get('recipient_key', 'general')
                raw_preset = payload.get('preset_key', '')
                if (
                    not isinstance(raw_text, str)
                    or (raw_recip is not None and not isinstance(raw_recip, str))
                    or (raw_preset is not None and not isinstance(raw_preset, str))
                ):
                    return request.make_json_response(
                        {'ok': False, 'error': 'Invalid memo payload'},
                        headers=headers,
                        status=400,
                    )
                raw_dur = payload.get('duration_sec', 0)
                if isinstance(raw_dur, bool):
                    return request.make_json_response(
                        {'ok': False, 'error': 'Invalid duration_sec'},
                        headers=headers,
                        status=400,
                    )
                try:
                    dur_int = max(0, int(raw_dur or 0))
                except (TypeError, ValueError, OverflowError):
                    return request.make_json_response(
                        {'ok': False, 'error': 'Invalid duration_sec'},
                        headers=headers,
                        status=400,
                    )
                res = request.env['alter3d.user.dashboard'].rpc_send_team_voice_memo(
                    recipient_key=raw_recip or 'general',
                    preset_key=raw_preset or '',
                    text=raw_text,
                    duration_sec=dur_int,
                )
                return request.make_json_response(
                    {'ok': True, 'authenticated': True, 'memo_result': res},
                    headers=headers,
                    status=200,
                )

            if action == 'ask_ai':
                raw_prompt = payload.get('prompt')
                if not isinstance(raw_prompt, str) or not raw_prompt.strip():
                    return request.make_json_response(
                        {'ok': False, 'error': 'Prompt is required'},
                        headers=headers,
                        status=400,
                    )
                if len(raw_prompt.strip()) > 2000:
                    return request.make_json_response(
                        {'ok': False, 'error': 'Prompt exceeds 2000 characters'},
                        headers=headers,
                        status=400,
                    )
                res = request.env['alter3d.user.dashboard'].rpc_ask_dashboard_ai(
                    raw_prompt.strip(),
                )
                return request.make_json_response(
                    {
                        'ok': True,
                        'authenticated': True,
                        'workspace': res,
                        'ai_result': res.get('ai_result') if isinstance(res, dict) else None,
                    },
                    headers=headers,
                    status=200,
                )

            if action == 'link_wa_lid_contact':
                raw_mid = payload.get('message_id')
                raw_cid = payload.get('contact_id')
                if isinstance(raw_mid, bool) or isinstance(raw_cid, bool):
                    return request.make_json_response(
                        {'ok': False, 'error': 'Invalid message_id or contact_id'},
                        headers=headers,
                        status=400,
                    )
                try:
                    mid_int = int(raw_mid or 0)
                    cid_int = int(raw_cid or 0)
                except (TypeError, ValueError):
                    return request.make_json_response(
                        {'ok': False, 'error': 'Invalid message_id or contact_id'},
                        headers=headers,
                        status=400,
                    )
                link_res = request.env['alter3d.whatsapp.session'].rpc_link_wa_lid_to_phone_contact(
                    mid_int,
                    cid_int,
                )
                bundle = request.env['alter3d.user.dashboard'].rpc_load_mobile_bundle()
                return request.make_json_response(
                    {
                        'ok': True,
                        'authenticated': True,
                        'link_result': link_res,
                        'bundle': bundle,
                    },
                    headers=headers,
                    status=200,
                )

            if action == 'retry_wa_media':
                raw_mid = payload.get('message_id')
                if isinstance(raw_mid, bool):
                    return request.make_json_response(
                        {'ok': False, 'error': 'Invalid message_id'},
                        headers=headers,
                        status=400,
                    )
                try:
                    mid_int = int(raw_mid or 0)
                except (TypeError, ValueError):
                    return request.make_json_response(
                        {'ok': False, 'error': 'Invalid message_id'},
                        headers=headers,
                        status=400,
                    )
                if mid_int <= 0:
                    return request.make_json_response(
                        {'ok': False, 'error': 'Invalid message_id'},
                        headers=headers,
                        status=400,
                    )
                media_res = request.env['alter3d.user.dashboard'].rpc_retry_whatsapp_media_download(mid_int)
                bundle = request.env['alter3d.user.dashboard'].rpc_load_mobile_bundle()
                return request.make_json_response(
                    {
                        'ok': True,
                        'authenticated': True,
                        'media_result': media_res,
                        'bundle': bundle,
                    },
                    headers=headers,
                    status=200,
                )

            if action == 'decide_ai_proposal':
                raw_prop = payload.get('proposal_id')
                if isinstance(raw_prop, bool):
                    return request.make_json_response(
                        {'ok': False, 'error': 'Invalid proposal_id'},
                        headers=headers,
                        status=400,
                    )
                try:
                    prop_id = int(raw_prop or 0)
                except (TypeError, ValueError):
                    return request.make_json_response(
                        {'ok': False, 'error': 'Invalid proposal_id'},
                        headers=headers,
                        status=400,
                    )
                res = request.env['alter3d.user.dashboard'].rpc_decide_ai_proposal(
                    prop_id,
                    payload.get('decision') or '',
                )
                return request.make_json_response(
                    {
                        'ok': True,
                        'authenticated': True,
                        'workspace': res,
                        'decision_result': res.get('decision_result') if isinstance(res, dict) else None,
                    },
                    headers=headers,
                    status=200,
                )

            if action == 'update_profile':
                prof = request.env['res.users'].alter3d_update_my_profile(
                    display_name=payload.get('display_name'),
                    image_base64=payload.get('image_base64'),
                )
                return request.make_json_response(
                    {'ok': True, 'authenticated': True, 'profile': prof},
                    headers=headers,
                    status=200,
                )

            if action == 'update_wa_settings':
                sess_id = request.env['alter3d.user.dashboard']._parse_wa_session_id(payload.get('session_id'))
                if sess_id:
                    res = request.env['alter3d.whatsapp.session'].rpc_update_wa_instance_settings(
                        sess_id,
                        payload.get('settings') or {},
                    )
                    return request.make_json_response(
                        {'ok': True, 'authenticated': True, 'wa_settings': res},
                        headers=headers,
                        status=200,
                    )

            if action == 'sync_printers':
                raw_pid = payload.get('printer_id')
                if isinstance(raw_pid, bool):
                    return request.make_json_response(
                        {'ok': False, 'error': 'Invalid printer_id'},
                        headers=headers,
                        status=400,
                    )
                pid_int = 0
                if raw_pid not in (None, False, '', 0):
                    try:
                        pid_int = int(raw_pid)
                    except (TypeError, ValueError):
                        return request.make_json_response(
                            {'ok': False, 'error': 'Invalid printer_id'},
                            headers=headers,
                            status=400,
                        )
                    if pid_int < 0:
                        return request.make_json_response(
                            {'ok': False, 'error': 'Invalid printer_id'},
                            headers=headers,
                            status=400,
                        )
                ws = request.env['alter3d.user.dashboard'].rpc_sync_watchtower_printer(pid_int or None)
                bundle = request.env['alter3d.user.dashboard'].rpc_load_mobile_bundle()
                return request.make_json_response(
                    {'ok': True, 'authenticated': True, 'workspace': ws, 'bundle': bundle},
                    headers=headers,
                    status=200,
                )

            if action == 'sync_wa':
                sess_id = request.env['alter3d.user.dashboard']._parse_wa_session_id(payload.get('session_id'))
                wa_res = request.env['alter3d.whatsapp.session'].rpc_sync_all_company_sessions(session_id=sess_id)
                bundle = request.env['alter3d.user.dashboard'].rpc_load_mobile_bundle()
                return request.make_json_response(
                    {'ok': True, 'authenticated': True, 'wa_sync': wa_res, 'bundle': bundle},
                    headers=headers,
                    status=200,
                )

            if action in ('approve_wa_outbound', 'cancel_wa_outbound'):
                raw_mid = payload.get('message_id')
                if isinstance(raw_mid, bool):
                    return request.make_json_response(
                        {'ok': False, 'error': 'Invalid message_id'},
                        headers=headers,
                        status=400,
                    )
                try:
                    mid_int = int(raw_mid or 0)
                except (TypeError, ValueError):
                    return request.make_json_response(
                        {'ok': False, 'error': 'Invalid message_id'},
                        headers=headers,
                        status=400,
                    )
                if mid_int <= 0:
                    return request.make_json_response(
                        {'ok': False, 'error': 'Invalid message_id'},
                        headers=headers,
                        status=400,
                    )
                Dash = request.env['alter3d.user.dashboard']
                if action == 'approve_wa_outbound':
                    ws = Dash.rpc_approve_wa_outbound(mid_int)
                else:
                    ws = Dash.rpc_cancel_wa_outbound(mid_int)
                bundle = Dash.rpc_load_mobile_bundle()
                return request.make_json_response(
                    {
                        'ok': True,
                        'authenticated': True,
                        'workspace': ws,
                        'whatsapp_approval_result': ws.get('whatsapp_approval_result') if isinstance(ws, dict) else None,
                        'bundle': bundle,
                    },
                    headers=headers,
                    status=200,
                )

            if action == 'create_expense':
                Dash = request.env['alter3d.user.dashboard']
                dash = Dash.action_get_or_bootstrap_my_dashboard()
                if not dash._can_user_access_financial_widgets():
                    return request.make_json_response(
                        {'ok': False, 'error': 'Financial expense recording is restricted to Owners and Finance.'},
                        headers=headers,
                        status=403,
                    )
                if 'alter3d.petty.cash.expense' not in request.env:
                    return request.make_json_response(
                        {'ok': False, 'error': 'Expense module not installed.'},
                        headers=headers,
                        status=400,
                    )
                cid = dash.company_id.id
                raw_cat = payload.get('category_id')
                raw_jrn = payload.get('journal_id')
                raw_amt = payload.get('amount')
                if isinstance(raw_cat, bool) or isinstance(raw_jrn, bool) or isinstance(raw_amt, bool):
                    return request.make_json_response(
                        {'ok': False, 'error': 'Invalid expense payload'},
                        headers=headers,
                        status=400,
                    )
                try:
                    cat_id = int(raw_cat or 0)
                    jrn_id = int(raw_jrn or 0)
                    amt_val = round(float(raw_amt or 0.0), 2)
                except (TypeError, ValueError):
                    return request.make_json_response(
                        {'ok': False, 'error': 'Invalid expense numeric values'},
                        headers=headers,
                        status=400,
                    )
                if amt_val <= 0.0:
                    return request.make_json_response(
                        {'ok': False, 'error': 'Amount must be strictly positive'},
                        headers=headers,
                        status=400,
                    )
                Journal = request.env['account.journal'].sudo().with_company(cid)
                jrn = Journal.browse(jrn_id) if jrn_id > 0 else Journal.browse()
                if not jrn.exists() or jrn.company_id.id != cid:
                    jrn = Journal.search([
                        ('company_id', '=', cid),
                        ('alter3d_custody_type', 'in', ('petty_cash', 'cash_main', 'ccp', 'baridimob', 'bank')),
                    ], order='id asc', limit=1)
                if not jrn and hasattr(dash.company_id, '_alter3d_ensure_custody_journals'):
                    dash.company_id.sudo()._alter3d_ensure_custody_journals()
                    jrn = Journal.search([
                        ('company_id', '=', cid),
                        ('alter3d_custody_type', 'in', ('petty_cash', 'cash_main', 'ccp', 'baridimob', 'bank')),
                    ], order='id asc', limit=1)
                if not jrn:
                    raise ValidationError('Aucun journal de trésorerie actif trouvé pour la société.')
                cat = request.env['alter3d.expense.category'].browse(cat_id) if (
                    cat_id > 0 and 'alter3d.expense.category' in request.env
                ) else False
                if cat and not cat.exists():
                    cat = False
                spread_str = str(payload.get('spread_months') or (cat.default_spread_months if cat else '1') or '1').strip()
                if spread_str not in ('1', '3', '12'):
                    spread_str = '1'
                desc_str = str(payload.get('description') or '').strip()[:240]
                if not desc_str:
                    desc_str = (cat.default_description or cat.name) if cat else 'Charge société'
                exp_vals = {
                    'company_id': cid,
                    'journal_id': jrn.id,
                    'amount': amt_val,
                    'description': desc_str,
                    'spread_months': spread_str,
                }
                if cat:
                    exp_vals['category_id'] = cat.id
                    acc = cat._resolve_default_expense_account(dash.company_id)
                    if acc:
                        exp_vals['expense_account_id'] = acc.id
                if 'expense_account_id' not in exp_vals:
                    Acc = request.env['account.account'].sudo().with_company(dash.company_id)
                    fallback_acc = Acc.search([
                        ('company_ids', 'in', [cid]),
                        ('account_type', 'in', ('expense', 'expense_direct_cost', 'expense_depreciation')),
                    ], order='code asc, id asc', limit=1)
                    if not fallback_acc:
                        fallback_acc = Acc.create({
                            'code': '613000',
                            'name': 'Charges locatives et d’exploitation',
                            'account_type': 'expense',
                            'company_ids': [(6, 0, [cid])],
                        })
                    if fallback_acc:
                        exp_vals['expense_account_id'] = fallback_acc.id
                receipt_b64 = str(payload.get('receipt_base64') or '').strip()
                receipt_fname = str(payload.get('receipt_filename') or '').strip()[:120]
                if receipt_b64:
                    exp_vals['receipt_photo'] = receipt_b64
                    if receipt_fname:
                        exp_vals['receipt_photo_filename'] = receipt_fname
                exp_rec = request.env['alter3d.petty.cash.expense'].with_company(cid).create(exp_vals)
                if bool(payload.get('auto_post')) and hasattr(exp_rec, 'action_post'):
                    exp_rec.action_post()
                bundle = Dash.rpc_load_mobile_bundle()
                return request.make_json_response(
                    {
                        'ok': True,
                        'authenticated': True,
                        'expense_result': {
                            'id': exp_rec.id,
                            'name': exp_rec.name,
                            'state': exp_rec.state,
                            'has_receipt': bool(getattr(exp_rec, 'receipt_attachment_id', False)),
                        },
                        'bundle': bundle,
                    },
                    headers=headers,
                    status=200,
                )

            if action == 'bl_gate_action':
                if 'alter3d.bon.livraison' not in request.env:
                    return request.make_json_response(
                        {'ok': False, 'error': 'Bon de Livraison module not installed.'},
                        headers=headers,
                        status=400,
                    )
                raw_bl = payload.get('bl_id')
                gate_op = str(payload.get('operation') or '').strip()
                if isinstance(raw_bl, bool) or gate_op not in ('approve_payment', 'validate_handover', 'confirm_bl'):
                    return request.make_json_response(
                        {'ok': False, 'error': 'Invalid BL gate operation'},
                        headers=headers,
                        status=400,
                    )
                try:
                    bl_id = int(raw_bl or 0)
                except (TypeError, ValueError):
                    return request.make_json_response(
                        {'ok': False, 'error': 'Invalid bl_id'},
                        headers=headers,
                        status=400,
                    )
                Dash = request.env['alter3d.user.dashboard']
                dash = Dash.action_get_or_bootstrap_my_dashboard()
                cid = dash.company_id.id
                bl = request.env['alter3d.bon.livraison'].with_company(cid).browse(bl_id)
                if not bl.exists() or bl.sudo().company_id.id != cid:
                    raise AccessError('Bon de Livraison introuvable dans la société active.')
                if gate_op == 'approve_payment':
                    pay_mode = str(payload.get('mode') or 'auto').strip()
                    bl.action_approve_payment_gate(mode=pay_mode)
                elif gate_op == 'validate_handover':
                    bl.action_validate_handover_and_destock()
                elif gate_op == 'confirm_bl':
                    bl.action_confirm_bl()
                bundle = Dash.rpc_load_mobile_bundle()
                return request.make_json_response(
                    {
                        'ok': True,
                        'authenticated': True,
                        'bl_result': {
                            'id': bl.id,
                            'name': bl.name,
                            'state': bl.state,
                            'payment_gate_state': getattr(bl, 'payment_gate_state', 'pending'),
                            'handover_gate_state': getattr(bl, 'handover_gate_state', 'pending'),
                        },
                        'bundle': bundle,
                    },
                    headers=headers,
                    status=200,
                )

            bundle = request.env['alter3d.user.dashboard'].rpc_load_mobile_bundle()
            resp_payload = {'ok': True, 'authenticated': True, 'bundle': bundle}
            if issued_mobile_token:
                resp_payload['mobile_token'] = issued_mobile_token
            return request.make_json_response(
                resp_payload,
                headers=headers,
                status=200,
            )
        except AccessDenied:
            return request.make_json_response(
                {'ok': False, 'error': 'invalid_credentials'},
                headers=headers,
                status=401,
            )
        except (AccessError, ValidationError, UserError) as exc:
            return request.make_json_response(
                {'ok': False, 'error': str(exc)},
                headers=headers,
                status=400,
            )
        except Exception:
            _logger.exception('Unexpected error in /alter-mobile/api/session')
            return request.make_json_response(
                {'ok': False, 'error': 'internal_error'},
                headers=headers,
                status=500,
            )
