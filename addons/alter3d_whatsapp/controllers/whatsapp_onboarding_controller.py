from collections import OrderedDict, deque
import html
import json
import re
import secrets
import threading
import time

from odoo import fields, http
from odoo.exceptions import ValidationError
from odoo.http import Response, request

from odoo.addons.alter3d_contacts.models.res_partner import (
    transliterate_dz_name_to_french_title,
)

_TOKEN_RE = re.compile(r'^[A-Za-z0-9_-]{24,80}$')
_AR_SCRIPT_RE = re.compile(r'[\u0600-\u06FF]')

_RATE_LOCK = threading.Lock()
_RATE_BUCKETS = OrderedDict()
_RATE_MAX_BUCKETS = 4096
_RATE_WINDOW_SEC = 60.0
_RATE_MAX_GET = 60
_RATE_MAX_POST = 30

_FALLBACK_58_WILAYAS = [
    ('01', 'Adrar'), ('02', 'Chlef'), ('03', 'Laghouat'), ('04', 'Oum El Bouaghi'),
    ('05', 'Batna'), ('06', 'Béjaïa'), ('07', 'Biskra'), ('08', 'Béchar'),
    ('09', 'Blida'), ('10', 'Bouira'), ('11', 'Tamanrasset'), ('12', 'Tébessa'),
    ('13', 'Tlemcen'), ('14', 'Tiaret'), ('15', 'Tizi Ouzou'), ('16', 'Alger'),
    ('17', 'Djelfa'), ('18', 'Jijel'), ('19', 'Sétif'), ('20', 'Saïda'),
    ('21', 'Skikda'), ('22', 'Sidi Bel Abbès'), ('23', 'Annaba'), ('24', 'Guelma'),
    ('25', 'Constantine'), ('26', 'Médéa'), ('27', 'Mostaganem'), ('28', "M'Sila"),
    ('29', 'Mascara'), ('30', 'Ouargla'), ('31', 'Oran'), ('32', 'El Bayadh'),
    ('33', 'Illizi'), ('34', 'Bordj Bou Arréridj'), ('35', 'Boumerdès'), ('36', 'El Tarf'),
    ('37', 'Tindouf'), ('38', 'Tissemsilt'), ('39', 'El Oued'), ('40', 'Khenchela'),
    ('41', 'Souk Ahras'), ('42', 'Tipaza'), ('43', 'Mila'), ('44', 'Aïn Defla'),
    ('45', 'Naâma'), ('46', 'Aïn Témouchent'), ('47', 'Ghardaïa'), ('48', 'Relizane'),
    ('49', 'Timimoun'), ('50', 'Bordj Badji Mokhtar'), ('51', 'Ouled Djellal'), ('52', 'Béni Abbès'),
    ('53', 'In Salah'), ('54', 'In Guezzam'), ('55', 'Touggourt'), ('56', 'Djanet'),
    ('57', "El M'Ghair"), ('58', 'El Meniaa'),
]


def _client_ip():
    return str(request.httprequest.remote_addr or '127.0.0.1')[:64]


def _check_rate_limit(bucket_kind='get'):
    ip = _client_ip()
    key = (bucket_kind, ip)
    limit = _RATE_MAX_POST if bucket_kind == 'post' else _RATE_MAX_GET
    now = time.monotonic()
    cutoff = now - _RATE_WINDOW_SEC
    with _RATE_LOCK:
        dq = _RATE_BUCKETS.get(key)
        if dq is None:
            if len(_RATE_BUCKETS) >= _RATE_MAX_BUCKETS:
                for stale_key in [k for k, v in _RATE_BUCKETS.items() if not v or v[-1] < cutoff]:
                    del _RATE_BUCKETS[stale_key]
                while len(_RATE_BUCKETS) >= _RATE_MAX_BUCKETS:
                    _RATE_BUCKETS.popitem(last=False)
            dq = _RATE_BUCKETS[key] = deque()
        else:
            _RATE_BUCKETS.move_to_end(key)
        while dq and dq[0] < cutoff:
            dq.popleft()
        if len(dq) >= limit:
            return False
        dq.append(now)
        return True


def _security_headers(content_type='text/html; charset=utf-8', nonce=''):
    csp = (
        f"default-src 'none'; script-src 'self' 'nonce-{nonce}'; style-src 'self' 'nonce-{nonce}'; "
        "connect-src 'self'; img-src 'self' data:; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
        if nonce
        else "default-src 'none'; frame-ancestors 'none'"
    )
    return [
        ('Content-Type', content_type),
        ('Content-Security-Policy', csp),
        ('X-Content-Type-Options', 'nosniff'),
        ('X-Frame-Options', 'DENY'),
        ('Referrer-Policy', 'no-referrer'),
        ('Cache-Control', 'no-store, private'),
    ]


def _json_response(payload, status=200):
    body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    return Response(
        body,
        status=status,
        headers=_security_headers(content_type='application/json; charset=utf-8'),
    )


def _ensure_wilayas_and_communes(env):
    Wilaya = env['alter3d.dz.wilaya'].sudo()
    Commune = env['alter3d.dz.commune'].sudo()
    if Wilaya.search_count([]) < 58:
        existing_codes = set(Wilaya.search([]).mapped('code'))
        to_create = [
            {'code': code, 'name': name}
            for code, name in _FALLBACK_58_WILAYAS
            if code not in existing_codes
        ]
        if to_create:
            Wilaya.create(to_create)
    if Commune.search_count([]) == 0:
        Commune._seed_1541_algerian_communes()
    return Wilaya.search([], order='code_num asc, code asc')


class Alter3dWhatsappOnboardingController(http.Controller):
    """Public branded mobile-first Cobalt/Carbon 4-step tap-to-select client sheet (/bienvenue/<token>)."""

    def _lookup_onboarding(self, token):
        clean_tok = str(token or '').strip()
        if not _TOKEN_RE.match(clean_tok):
            return None
        rec = request.env['alter3d.whatsapp.onboarding'].sudo().search([('token', '=', clean_tok)], limit=1)
        return rec if rec.exists() else None

    @staticmethod
    def _is_expired(onb):
        return onb.state == 'expired' or bool(onb.expires_at and onb.expires_at < fields.Datetime.now())

    def _json_gate(self, token):
        """Shared token and expiry checks for the JSON helper routes. Returns (onb, error_response)."""
        onb = self._lookup_onboarding(token)
        if not onb:
            return None, _json_response({'ok': False, 'error': 'invalid_or_expired_token'}, status=404)
        if self._is_expired(onb):
            return None, _json_response({'ok': False, 'error': 'invalid_or_expired_token'}, status=410)
        return onb, None

    @http.route(
        '/bienvenue/<string:token>',
        type='http',
        auth='public',
        methods=['GET'],
        csrf=False,
    )
    def render_bienvenue_sheet(self, token, **kwargs):
        if not _check_rate_limit('get'):
            return Response(
                'Trop de requêtes. Veuillez patienter une minute.',
                status=429,
                headers=_security_headers('text/plain; charset=utf-8'),
            )
        onb = self._lookup_onboarding(token)
        nonce = secrets.token_urlsafe(18)
        if not onb:
            return Response(
                self._render_status_html(
                    nonce=nonce,
                    title='Lien introuvable',
                    body='Ce lien Alter 3D Print est invalide ou introuvable. Envoyez un message sur notre WhatsApp pour recevoir votre fiche.',
                    is_success=False,
                ),
                status=404,
                headers=_security_headers(nonce=nonce),
            )

        now_dt = fields.Datetime.now()
        if onb.state == 'validated' and onb.partner_id:
            return Response(
                self._render_status_html(
                    nonce=nonce,
                    title='Fiche client confirmée',
                    body=(
                        f"Baraka Allahou fikoum {onb.partner_id.name} ! "
                        "Votre fiche client est bien enregistrée chez Alter 3D Print. "
                        "Un ingénieur de notre équipe prend le relais sur WhatsApp."
                    ),
                    is_success=True,
                ),
                status=200,
                headers=_security_headers(nonce=nonce),
            )

        if onb.state == 'expired' or (onb.expires_at and onb.expires_at < now_dt):
            if onb.state != 'expired':
                onb.write({'state': 'expired'})
            return Response(
                self._render_status_html(
                    nonce=nonce,
                    title='Lien expiré',
                    body='Ce lien a expiré. Envoyez simplement un message sur WhatsApp à Alter 3D Print pour recevoir un nouveau lien.',
                    is_success=False,
                ),
                status=410,
                headers=_security_headers(nonce=nonce),
            )

        if onb.state == 'invited':
            onb.write({'state': 'in_progress'})

        wilayas = _ensure_wilayas_and_communes(request.env)
        csrf_tok = request.csrf_token()
        html_doc = self._render_wizard_html(onb=onb, wilayas=wilayas, csrf_tok=csrf_tok, nonce=nonce)
        return Response(html_doc, status=200, headers=_security_headers(nonce=nonce))

    @http.route(
        '/bienvenue/<string:token>/communes/<int:wilaya_id>',
        type='http',
        auth='public',
        methods=['GET'],
        csrf=False,
    )
    def list_wilaya_communes(self, token, wilaya_id, **kwargs):
        if not _check_rate_limit('get'):
            return _json_response({'ok': False, 'error': 'rate_limited'}, status=429)
        onb, err = self._json_gate(token)
        if err:
            return err
        _ensure_wilayas_and_communes(request.env)
        Wilaya = request.env['alter3d.dz.wilaya'].sudo()
        Commune = request.env['alter3d.dz.commune'].sudo()
        wilaya = Wilaya.browse(int(wilaya_id or 0))
        if not wilaya.exists():
            return _json_response({'ok': False, 'error': 'wilaya_not_found'}, status=404)
        communes = Commune.search([('wilaya_id', '=', wilaya.id)], order='name asc, id asc')
        items = [
            {
                'id': c.id,
                'name': c.name,
                'name_ar': getattr(c, 'name_ar', '') or '',
                'has_stop_desk': bool(getattr(c, 'has_stop_desk', False)),
            }
            for c in communes
        ]
        return _json_response({
            'ok': True,
            'wilaya_id': wilaya.id,
            'wilaya_code': wilaya.code,
            'wilaya_name': wilaya.name,
            'count': len(items),
            'communes': items,
        })

    @http.route(
        '/bienvenue/<string:token>/transliterate',
        type='http',
        auth='public',
        methods=['POST'],
        csrf=False,
    )
    def transliterate_client_name(self, token, **post):
        if not _check_rate_limit('post'):
            return _json_response({'ok': False, 'error': 'rate_limited'}, status=429)
        onb, err = self._json_gate(token)
        if err:
            return err
        if onb._consume_post_quota() != onb._POST_QUOTA_OK:
            return _json_response({'ok': False, 'error': 'rate_limited'}, status=429)

        raw_name = post.get('raw_name') or post.get('name') or ''
        if not raw_name:
            raw_bytes = request.httprequest.get_data() or b''
            if raw_bytes:
                try:
                    parsed = json.loads(raw_bytes.decode('utf-8'))
                    if isinstance(parsed, dict):
                        raw_name = parsed.get('raw_name') or parsed.get('name') or ''
                except Exception:
                    raw_name = ''
        raw_str = str(raw_name or '').strip()[:120]
        french_title = transliterate_dz_name_to_french_title(raw_str)
        return _json_response({
            'ok': True,
            'french_title': french_title,
            'has_arabic': bool(_AR_SCRIPT_RE.search(raw_str)),
        })

    @http.route(
        '/bienvenue/<string:token>/submit',
        type='http',
        auth='public',
        methods=['POST'],
        csrf=True,
    )
    def submit_bienvenue_sheet(self, token, **post):
        if not _check_rate_limit('post'):
            return _json_response({'ok': False, 'error': 'Trop de tentatives. Réessayez dans une minute.'}, status=429)
        onb = self._lookup_onboarding(token)
        wants_json = (
            'application/json' in (request.httprequest.headers.get('Accept') or '').lower()
            or (request.httprequest.headers.get('X-Requested-With') or '').lower() == 'xmlhttprequest'
            or str(post.get('response_format') or '').lower() == 'json'
        )
        if not onb:
            if wants_json:
                return _json_response({'ok': False, 'error': 'Lien invalide ou introuvable.'}, status=404)
            nonce = secrets.token_urlsafe(18)
            return Response(
                self._render_status_html(nonce, 'Lien introuvable', 'Ce lien est invalide.', False),
                status=404,
                headers=_security_headers(nonce=nonce),
            )

        quota = onb._consume_post_quota(count_lifetime=True)
        if quota != onb._POST_QUOTA_OK:
            return self._quota_refusal_response(quota == onb._POST_QUOTA_LIFETIME_LIMIT, wants_json)

        try:
            res = onb._complete_onboarding_submission(
                raw_name_input=post.get('raw_name_input') or post.get('name') or '',
                french_name_override=post.get('french_name_title') or '',
                client_profile=post.get('client_profile') or 'private',
                organization_name=post.get('organization_name') or '',
                wilaya_id=post.get('wilaya_id') or 0,
                commune_id=post.get('commune_id') or 0,
                street_address=post.get('street_address') or '',
            )
        except ValidationError as exc:
            err_msg = exc.args[0] if exc.args else str(exc)
            if wants_json:
                return _json_response({'ok': False, 'error': err_msg}, status=400)
            nonce = secrets.token_urlsafe(18)
            return Response(
                self._render_status_html(nonce, 'Vérification requise', err_msg, False),
                status=400,
                headers=_security_headers(nonce=nonce),
            )

        if wants_json:
            return _json_response(res, status=200)

        nonce = secrets.token_urlsafe(18)
        return Response(
            self._render_status_html(
                nonce=nonce,
                title='Fiche client enregistrée',
                body=res.get('message') or 'Votre fiche client est bien enregistrée chez Alter 3D Print.',
                is_success=True,
            ),
            status=200,
            headers=_security_headers(nonce=nonce),
        )

    def _quota_refusal_response(self, sheet_locked, wants_json):
        """429 for a refused submit: 'retry in a minute' for the window, a permanent lock for the lifetime cap."""
        if sheet_locked:
            title = 'Lien verrouillé'
            body = 'Ce lien a atteint le nombre maximal d’envois. Demandez un nouveau lien sur WhatsApp.'
        else:
            title = 'Trop de tentatives'
            body = 'Réessayez dans une minute.'
        if wants_json:
            error = body if sheet_locked else 'Trop de tentatives. Réessayez dans une minute.'
            return _json_response({'ok': False, 'error': error}, status=429)
        nonce = secrets.token_urlsafe(18)
        return Response(
            self._render_status_html(nonce, title, body, False),
            status=429,
            headers=_security_headers(nonce=nonce),
        )

    def _render_status_html(self, nonce, title, body, is_success=True):
        esc_title = html.escape(str(title or ''))
        esc_body = html.escape(str(body or ''))
        badge_bg = 'rgba(16,185,129,0.16)' if is_success else 'rgba(245,158,11,0.16)'
        badge_fg = '#34d399' if is_success else '#fbbf24'
        badge_txt = '✓ Alter 3D Print · Confirmé' if is_success else 'Alter 3D Print · Information'
        return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{esc_title} — Alter 3D Print</title>
<style nonce="{nonce}">
body{{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:20px;background:#111318;color:#f4f6fb;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;}}
.card{{max-width:440px;width:100%;background:#181c24;border:1px solid rgba(255,255,255,0.09);border-radius:20px;padding:28px 24px;box-shadow:0 20px 50px rgba(0,0,0,0.45);}}
.pill{{display:inline-block;padding:5px 12px;border-radius:999px;font-size:12px;font-weight:700;background:{badge_bg};color:{badge_fg};margin-bottom:14px;}}
h1{{margin:0 0 10px;font-size:22px;letter-spacing:-0.02em;}}
p{{margin:0;color:#b8c1d4;line-height:1.55;font-size:15px;}}
</style>
</head>
<body>
<main class="card">
<span class="pill">{badge_txt}</span>
<h1>{esc_title}</h1>
<p>{esc_body}</p>
</main>
</body>
</html>"""

    def _render_wizard_html(self, onb, wilayas, csrf_tok, nonce):
        esc_token = html.escape(onb.sudo().token)
        esc_csrf = html.escape(csrf_tok)
        esc_raw_name = html.escape(onb.raw_name_input or '')
        esc_fr_name = html.escape(onb.french_name_title or '')
        wilaya_options = ['<option value="">Sélectionner votre Wilaya (01 – 58)…</option>']
        for w in wilayas:
            w_lbl = html.escape(f'{w.code} - {w.name}')
            sel = ' selected="selected"' if onb.wilaya_id and onb.wilaya_id.id == w.id else ''
            wilaya_options.append(f'<option value="{w.id}" data-label="{w_lbl}"{sel}>{w_lbl}</option>')
        wilayas_html = '\n'.join(wilaya_options)

        return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1"/>
<title>Fiche Client — Alter 3D Print</title>
<style nonce="{nonce}">
:root{{--cobalt:#166FFF;--cobalt-hover:#2d7dff;--carbon:#111318;--surface:#181c24;--surface-2:#202632;--line:rgba(255,255,255,0.1);--txt:#f4f6fb;--muted:#9aa5bc;--ok:#10b981;--err:#f87171;}}
*{{box-sizing:border-box;}}
body{{margin:0;min-height:100vh;background:radial-gradient(circle at 50% 0%,rgba(22,111,255,0.18),transparent 55%),var(--carbon);color:var(--txt);font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;padding:16px 14px 36px;}}
.shell{{max-width:460px;margin:0 auto;}}
.brand-bar{{display:flex;align-items:center;justify-content:space-between;margin-bottom:14px;}}
.brand-name{{font-weight:800;font-size:17px;letter-spacing:-0.02em;display:flex;align-items:center;gap:8px;}}
.brand-dot{{width:10px;height:10px;border-radius:50%;background:var(--cobalt);box-shadow:0 0 12px var(--cobalt);}}
.step-tag{{font-size:12px;font-weight:700;color:#9cc0ff;background:rgba(22,111,255,0.16);padding:4px 10px;border-radius:999px;}}
.progress{{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;margin-bottom:16px;}}
.prog-seg{{height:5px;border-radius:999px;background:rgba(255,255,255,0.1);transition:background .2s;}}
.prog-seg.is-on{{background:var(--cobalt);}}
.card{{background:var(--surface);border:1px solid var(--line);border-radius:20px;padding:22px 18px;box-shadow:0 18px 44px rgba(0,0,0,0.42);}}
h1{{margin:0 0 6px;font-size:20px;letter-spacing:-0.02em;}}
.sub{{margin:0 0 18px;font-size:13.5px;color:var(--muted);line-height:1.45;}}
.step-pane{{display:none;}}
.step-pane.is-active{{display:block;}}
label.field-lbl{{display:block;font-size:12.5px;font-weight:700;margin:12px 0 6px;color:#dce3f2;}}
input.inp,select.inp{{width:100%;padding:12px 13px;border-radius:12px;border:1px solid var(--line);background:var(--surface-2);color:var(--txt);font-size:15px;outline:none;}}
input.inp:focus,select.inp:focus{{border-color:var(--cobalt);box-shadow:0 0 0 3px rgba(22,111,255,0.22);}}
.preview-box{{margin-top:12px;padding:11px 13px;border-radius:12px;background:rgba(22,111,255,0.1);border:1px solid rgba(22,111,255,0.28);font-size:13.5px;}}
.preview-box strong{{color:#fff;display:block;font-size:15.5px;margin-top:2px;}}
.prof-grid{{display:grid;gap:10px;margin:10px 0 14px;}}
.prof-card{{width:100%;text-align:left;padding:14px;border-radius:14px;border:1.5px solid var(--line);background:var(--surface-2);color:var(--txt);cursor:pointer;display:flex;align-items:center;justify-content:space-between;transition:border-color .15s,background .15s;}}
.prof-card.is-selected{{border-color:var(--cobalt);background:rgba(22,111,255,0.15);}}
.prof-card strong{{display:block;font-size:15px;}}
.prof-card small{{color:var(--muted);font-size:12.5px;}}
.prof-radio{{width:20px;height:20px;border-radius:50%;border:2px solid var(--muted);display:inline-flex;align-items:center;justify-content:center;flex-shrink:0;}}
.prof-card.is-selected .prof-radio{{border-color:var(--cobalt);background:var(--cobalt);color:#fff;font-size:12px;}}
.summary-list{{background:var(--surface-2);border:1px solid var(--line);border-radius:14px;padding:12px 14px;margin:12px 0;display:grid;gap:8px;font-size:13.5px;}}
.summary-row{{display:flex;justify-content:space-between;gap:10px;}}
.summary-row span{{color:var(--muted);}}
.btn-row{{display:flex;gap:10px;margin-top:18px;}}
button.btn{{flex:1;padding:13px 16px;border-radius:12px;border:1px solid var(--line);font-weight:700;font-size:15px;cursor:pointer;background:var(--surface-2);color:var(--txt);}}
button.btn-primary{{background:var(--cobalt);border-color:var(--cobalt);color:#fff;}}
button.btn-primary:hover{{background:var(--cobalt-hover);}}
button.btn:disabled{{opacity:0.55;cursor:not-allowed;}}
.err-banner{{display:none;margin-bottom:12px;padding:10px 12px;border-radius:11px;background:rgba(248,113,113,0.14);border:1px solid rgba(248,113,113,0.35);color:#fecaca;font-size:13px;}}
.err-banner.is-visible{{display:block;}}
.d-none{{display:none !important;}}
</style>
</head>
<body>
<div class="shell" data-token="{esc_token}">
  <header class="brand-bar">
    <div class="brand-name"><span class="brand-dot"></span><span>Alter 3D Print</span></div>
    <span class="step-tag" id="step-badge">Étape 1 / 4</span>
  </header>
  <div class="progress" aria-hidden="true">
    <div class="prog-seg is-on" data-seg="1"></div>
    <div class="prog-seg" data-seg="2"></div>
    <div class="prog-seg" data-seg="3"></div>
    <div class="prog-seg" data-seg="4"></div>
  </div>

  <form id="bienvenue-form" class="card" method="POST" action="/bienvenue/{esc_token}/submit" novalidate="novalidate">
    <input type="hidden" name="csrf_token" value="{esc_csrf}"/>
    <input type="hidden" name="client_profile" id="client_profile_input" value="private"/>
    <div id="err-box" class="err-banner" role="alert"></div>

    <!-- STEP 1: Nom & Prénom + Live Arabic -> French Title Case -->
    <section class="step-pane is-active" data-step="1">
      <h1>Marhba bikoum chez Alter 3D Print</h1>
      <p class="sub">Complétez votre fiche client en quelques secondes pour préparer votre devis ou expédition dans les meilleures conditions.</p>
      <label class="field-lbl" for="raw_name_input">Nom &amp; Prénom (en français ou بالعربية)</label>
      <input class="inp" type="text" id="raw_name_input" name="raw_name_input" value="{esc_raw_name}" placeholder="Ex : Mohamed Amine Cherouat ou محمد أمين شروات" autocomplete="name" required="required"/>
      <div class="preview-box" id="fr-preview-box">
        <span>Aperçu fiche client (Français) :</span>
        <strong id="fr-preview-text">{esc_fr_name or '—'}</strong>
      </div>
      <div class="btn-row">
        <button type="button" class="btn btn-primary" id="btn-step1-next">Continuer →</button>
      </div>
    </section>

    <!-- STEP 2: Tappable Profile Cards -->
    <section class="step-pane" data-step="2">
      <h1>Votre profil</h1>
      <p class="sub">Touchez la carte correspondant à votre activité.</p>
      <div class="prof-grid" role="radiogroup" aria-label="Profil client">
        <button type="button" class="prof-card is-selected" data-profile="private">
          <div><strong>Particulier</strong><small>Projet personnel, pièce sur mesure ou réparation</small></div>
          <span class="prof-radio">✓</span>
        </button>
        <button type="button" class="prof-card" data-profile="company">
          <div><strong>Société / Entreprise</strong><small>Série B2B, prototypage industriel, outillage ou moules</small></div>
          <span class="prof-radio"></span>
        </button>
        <button type="button" class="prof-card" data-profile="online_shop">
          <div><strong>Boutique en ligne</strong><small>E-commerce, accessoires personnalisés ou petites séries</small></div>
          <span class="prof-radio"></span>
        </button>
      </div>
      <div id="org-field-wrap" class="d-none">
        <label class="field-lbl" id="org-field-lbl" for="organization_name">Raison sociale</label>
        <input class="inp" type="text" id="organization_name" name="organization_name" placeholder="Nom de la société ou boutique"/>
      </div>
      <div class="btn-row">
        <button type="button" class="btn" id="btn-step2-back">← Retour</button>
        <button type="button" class="btn btn-primary" id="btn-step2-next">Continuer →</button>
      </div>
    </section>

    <!-- STEP 3: All 58 Wilayas + All 1,541 Communes -->
    <section class="step-pane" data-step="3">
      <h1>Wilaya &amp; Commune</h1>
      <p class="sub">Sélectionnez votre Wilaya (01 à 58) puis votre Commune de livraison ou retrait.</p>
      <label class="field-lbl" for="wilaya_search">Filtrer les 58 Wilayas</label>
      <input class="inp" type="search" id="wilaya_search" placeholder="Rechercher ex : 16, Alger, Sétif, Oran…"/>
      <label class="field-lbl" for="wilaya_id">Wilaya (01 – 58)</label>
      <select class="inp" id="wilaya_id" name="wilaya_id" required="required">
        {wilayas_html}
      </select>

      <label class="field-lbl" for="commune_search">Filtrer les Communes (Baladiyat)</label>
      <input class="inp" type="search" id="commune_search" placeholder="Rechercher votre commune…"/>
      <label class="field-lbl" for="commune_id">Commune</label>
      <select class="inp" id="commune_id" name="commune_id" required="required">
        <option value="">Choisissez d'abord votre Wilaya…</option>
      </select>

      <label class="field-lbl" for="street_address">Adresse / Quartier (optionnel)</label>
      <input class="inp" type="text" id="street_address" name="street_address" placeholder="Cité, rue ou bureau Stop-Desk souhaité"/>

      <div class="btn-row">
        <button type="button" class="btn" id="btn-step3-back">← Retour</button>
        <button type="button" class="btn btn-primary" id="btn-step3-next">Vérifier →</button>
      </div>
    </section>

    <!-- STEP 4: Verification & Inline Spelling Confirmation -->
    <section class="step-pane" data-step="4">
      <h1>Vérification finale</h1>
      <p class="sub">Vérifiez l'orthographe exacte de votre nom en français avant validation.</p>
      <label class="field-lbl" for="french_name_title">Nom &amp; Prénom (modifiable si besoin)</label>
      <input class="inp" type="text" id="french_name_title" name="french_name_title" value="{esc_fr_name}" required="required"/>

      <div class="summary-list">
        <div class="summary-row"><span>Profil</span><strong id="sum-profile">Particulier</strong></div>
        <div class="summary-row d-none" id="sum-org-row"><span>Structure</span><strong id="sum-org">—</strong></div>
        <div class="summary-row"><span>Wilaya</span><strong id="sum-wilaya">—</strong></div>
        <div class="summary-row"><span>Commune</span><strong id="sum-commune">—</strong></div>
        <div class="summary-row"><span>Adresse</span><strong id="sum-street">—</strong></div>
      </div>

      <div class="btn-row">
        <button type="button" class="btn" id="btn-step4-back">← Retour (Modifier)</button>
        <button type="submit" class="btn btn-primary" id="btn-submit-final">✓ Confirmer ma fiche</button>
      </div>
    </section>

    <section class="step-pane" data-step="done" id="done-pane">
      <h1>✓ Fiche enregistrée</h1>
      <p class="sub" id="done-message">Baraka Allahou fikoum ! Votre fiche client est bien enregistrée chez Alter 3D Print.</p>
    </section>
  </form>
</div>

<script nonce="{nonce}">
(function () {{
  const shell = document.querySelector(".shell");
  const token = shell ? shell.getAttribute("data-token") : "";
  const form = document.getElementById("bienvenue-form");
  const errBox = document.getElementById("err-box");
  const stepBadge = document.getElementById("step-badge");
  const rawNameEl = document.getElementById("raw_name_input");
  const frPreviewEl = document.getElementById("fr-preview-text");
  const frFinalEl = document.getElementById("french_name_title");
  const profileInput = document.getElementById("client_profile_input");
  const orgWrap = document.getElementById("org-field-wrap");
  const orgLbl = document.getElementById("org-field-lbl");
  const orgInput = document.getElementById("organization_name");
  const wilayaSearch = document.getElementById("wilaya_search");
  const wilayaSelect = document.getElementById("wilaya_id");
  const communeSearch = document.getElementById("commune_search");
  const communeSelect = document.getElementById("commune_id");
  const streetInput = document.getElementById("street_address");

  const allWilayaOpts = Array.from(wilayaSelect.options).map((o) => ({{ val: o.value, text: o.textContent }}));
  let loadedCommunes = [];
  let translitTimer = 0;

  function showError(msg) {{
    if (!msg) {{
      errBox.textContent = "";
      errBox.classList.remove("is-visible");
      return;
    }}
    errBox.textContent = msg;
    errBox.classList.add("is-visible");
  }}

  function goToStep(stepNum) {{
    showError("");
    document.querySelectorAll(".step-pane").forEach((el) => {{
      el.classList.toggle("is-active", el.getAttribute("data-step") === String(stepNum));
    }});
    if (typeof stepNum === "number") {{
      stepBadge.textContent = "Étape " + stepNum + " / 4";
      document.querySelectorAll(".prog-seg").forEach((seg) => {{
        seg.classList.toggle("is-on", Number(seg.getAttribute("data-seg")) <= stepNum);
      }});
    }} else {{
      stepBadge.textContent = "Confirmé";
      document.querySelectorAll(".prog-seg").forEach((seg) => seg.classList.add("is-on"));
    }}
  }}

  async function refreshTranslit() {{
    const raw = (rawNameEl.value || "").trim();
    if (!raw) {{
      frPreviewEl.textContent = "—";
      return "";
    }}
    try {{
      const fd = new FormData();
      fd.append("raw_name", raw);
      const r = await fetch("/bienvenue/" + encodeURIComponent(token) + "/transliterate", {{
        method: "POST",
        body: fd,
      }});
      const data = await r.json();
      if (data && data.french_title) {{
        frPreviewEl.textContent = data.french_title;
        if (!frFinalEl.dataset.userEdited) {{
          frFinalEl.value = data.french_title;
        }}
        return data.french_title;
      }}
    }} catch (_e) {{}}
    return raw;
  }}

  rawNameEl.addEventListener("input", () => {{
    window.clearTimeout(translitTimer);
    translitTimer = window.setTimeout(refreshTranslit, 400);
  }});
  frFinalEl.addEventListener("input", () => {{
    frFinalEl.dataset.userEdited = "1";
  }});

  document.querySelectorAll(".prof-card").forEach((btn) => {{
    btn.addEventListener("click", () => {{
      const p = btn.getAttribute("data-profile") || "private";
      profileInput.value = p;
      document.querySelectorAll(".prof-card").forEach((b) => {{
        const sel = b === btn;
        b.classList.toggle("is-selected", sel);
        const rad = b.querySelector(".prof-radio");
        if (rad) rad.textContent = sel ? "✓" : "";
      }});
      if (p === "company") {{
        orgWrap.classList.remove("d-none");
        orgLbl.textContent = "Raison sociale";
      }} else if (p === "online_shop") {{
        orgWrap.classList.remove("d-none");
        orgLbl.textContent = "Nom de la boutique";
      }} else {{
        orgWrap.classList.add("d-none");
      }}
    }});
  }});

  wilayaSearch.addEventListener("input", () => {{
    const q = (wilayaSearch.value || "").trim().toLowerCase();
    const curVal = wilayaSelect.value;
    wilayaSelect.replaceChildren();
    allWilayaOpts.forEach((item) => {{
      if (!item.val || !q || item.text.toLowerCase().includes(q)) {{
        const opt = document.createElement("option");
        opt.value = item.val;
        opt.textContent = item.text;
        if (item.val === curVal) opt.selected = true;
        wilayaSelect.appendChild(opt);
      }}
    }});
  }});

  function renderCommuneOptions() {{
    const q = (communeSearch.value || "").trim().toLowerCase();
    const curVal = communeSelect.value;
    communeSelect.replaceChildren();
    const first = document.createElement("option");
    first.value = "";
    first.textContent = loadedCommunes.length ? "Sélectionner votre Commune…" : "Choisissez d'abord votre Wilaya…";
    communeSelect.appendChild(first);
    loadedCommunes.forEach((c) => {{
      const lbl = c.name + (c.name_ar ? " (" + c.name_ar + ")" : "");
      if (!q || lbl.toLowerCase().includes(q)) {{
        const opt = document.createElement("option");
        opt.value = String(c.id);
        opt.textContent = c.name;
        if (String(c.id) === curVal) opt.selected = true;
        communeSelect.appendChild(opt);
      }}
    }});
  }}

  async function loadCommunesForWilaya(wid) {{
    loadedCommunes = [];
    renderCommuneOptions();
    if (!wid) return;
    try {{
      const r = await fetch("/bienvenue/" + encodeURIComponent(token) + "/communes/" + encodeURIComponent(wid));
      const data = await r.json();
      if (data && Array.isArray(data.communes)) {{
        loadedCommunes = data.communes;
        renderCommuneOptions();
      }}
    }} catch (_e) {{}}
  }}

  wilayaSelect.addEventListener("change", () => {{
    communeSearch.value = "";
    loadCommunesForWilaya(wilayaSelect.value);
  }});
  communeSearch.addEventListener("input", renderCommuneOptions);

  document.getElementById("btn-step1-next").addEventListener("click", async () => {{
    if (!(rawNameEl.value || "").trim()) {{
      showError("Veuillez saisir votre Nom et Prénom.");
      rawNameEl.focus();
      return;
    }}
    await refreshTranslit();
    goToStep(2);
  }});
  document.getElementById("btn-step2-back").addEventListener("click", () => goToStep(1));
  document.getElementById("btn-step2-next").addEventListener("click", () => goToStep(3));
  document.getElementById("btn-step3-back").addEventListener("click", () => goToStep(2));
  document.getElementById("btn-step3-next").addEventListener("click", () => {{
    if (!wilayaSelect.value) {{
      showError("Veuillez sélectionner votre Wilaya.");
      wilayaSelect.focus();
      return;
    }}
    if (!communeSelect.value) {{
      showError("Veuillez sélectionner votre Commune.");
      communeSelect.focus();
      return;
    }}
    if (!(frFinalEl.value || "").trim()) {{
      frFinalEl.value = frPreviewEl.textContent !== "—" ? frPreviewEl.textContent : rawNameEl.value.trim();
    }}
    const profLabels = {{ private: "Particulier", company: "Société / Entreprise", online_shop: "Boutique en ligne" }};
    const pVal = profileInput.value || "private";
    document.getElementById("sum-profile").textContent = profLabels[pVal] || "Particulier";
    const orgRow = document.getElementById("sum-org-row");
    if (pVal !== "private" && (orgInput.value || "").trim()) {{
      orgRow.classList.remove("d-none");
      document.getElementById("sum-org").textContent = orgInput.value.trim();
    }} else {{
      orgRow.classList.add("d-none");
    }}
    const wOpt = wilayaSelect.options[wilayaSelect.selectedIndex];
    const cOpt = communeSelect.options[communeSelect.selectedIndex];
    document.getElementById("sum-wilaya").textContent = wOpt ? wOpt.textContent : "—";
    document.getElementById("sum-commune").textContent = cOpt ? cOpt.textContent : "—";
    document.getElementById("sum-street").textContent = (streetInput.value || "").trim() || "—";
    goToStep(4);
  }});
  document.getElementById("btn-step4-back").addEventListener("click", () => goToStep(3));

  form.addEventListener("submit", async (ev) => {{
    ev.preventDefault();
    const submitBtn = document.getElementById("btn-submit-final");
    submitBtn.disabled = true;
    showError("");
    try {{
      const fd = new FormData(form);
      fd.append("response_format", "json");
      const r = await fetch(form.action, {{
        method: "POST",
        headers: {{ "Accept": "application/json" }},
        body: fd,
      }});
      const data = await r.json();
      if (!r.ok || !data.ok) {{
        showError((data && data.error) || "Une vérification est requise.");
        submitBtn.disabled = false;
        return;
      }}
      document.getElementById("done-message").textContent = data.message || "Votre fiche client est bien enregistrée.";
      goToStep("done");
    }} catch (_err) {{
      form.submit();
    }}
  }});

  if (wilayaSelect.value) {{
    loadCommunesForWilaya(wilayaSelect.value);
  }}
}})();
</script>
</body>
</html>"""
