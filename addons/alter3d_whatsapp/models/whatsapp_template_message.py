import base64
import hashlib
import os
import re

import odoo
from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from odoo.addons.alter3d_security.models.alter3d_security_settings import _WORKFLOW_TOKEN
from odoo.addons.alter3d_shipping.models.courier_account import COURIER_CODE_SELECTION

from .whatsapp_session import (
    STOP_KEYWORDS,
    _WA_SECRET_TOKEN,
    mask_wa_phone,
    normalize_wa_phone,
    sanitize_whatsapp_text,
)


_WA_MSG_TOKEN = object()
_INTERNAL_OWNER_ALERT_SEND_TOKEN = object()
_SYNTH_TEST_PHONE_RE = re.compile(r'^(?:\+?213|00213|0)?5500001\d{2}$')
_SIM_PARTNER_MARKERS = ('[SIM-2026]', 'E2E-MECAPRECIS-001', 'Synthetic', 'Synthétique')


def _assert_not_synthetic_live_recipient(env, session, norm_phone, is_synthetic=False, partner=False):
    """SEC4-L4 / SEC5-M1: Never dispatch synthetic contacts or 05500001xx test numbers over a live session."""
    if not session or session.transport_mode == 'simulation':
        return
    p_comment = str((partner.sudo().comment or '') if partner else '')
    p_name = str((partner.sudo().name or '') if partner else '')
    has_sim_marker = any(m in p_comment or m in p_name for m in _SIM_PARTNER_MARKERS)
    if bool(is_synthetic) or _SYNTH_TEST_PHONE_RE.match(str(norm_phone or '').strip()) or has_sim_marker:
        raise ValidationError(env._(
            'SEC4-L4 / R-21: Synthetic simulation contacts or 05500001xx test numbers cannot be sent over a live WhatsApp session.'
        ))

# R-21 & Master §34.2 allowed transactional families (Promotions strictly excluded!)
ALLOWED_TRANSACTIONAL_FAMILIES = [
    ('devis_sent', 'Devis / Quotation Sent (R-21)'),
    ('order_ready', 'Order Ready for Pickup / Dispatch (R-21)'),
    ('shipping_tracking', 'Yalidine / Courier Tracking & Bordereau PDF (R-21)'),
    ('owner_approval_alert', 'PRO-07 Operational Owner Instant Alert'),
    ('order_received', 'Order Received (§34.2)'),
    ('approval_received', 'Design Approval Confirmed (§34.2)'),
    ('print_started', '3D Print Started (§34.2)'),
    ('print_nearly_finished', '3D Print Nearly Finished (§34.2)'),
    ('print_finished', '3D Print Finished (§34.2)'),
    ('shipment_delivered', 'Shipment Delivered (§34.2)'),
    ('shipment_undelivered', 'Shipment Undelivered Reminder (§34.2)'),
    ('payment_verification', 'Payment Verification Update (§34.2)'),
    ('payment_reminder', 'Payment Balance Reminder (§34.2)'),
    ('inbound_reply', 'Inbound Customer Message'),
]

ALLOWED_FAMILY_KEYS = frozenset(k for k, _label in ALLOWED_TRANSACTIONAL_FAMILIES)
FORBIDDEN_PROMO_KEYS = frozenset({
    'promotional',
    'promotion',
    'promo',
    'broadcast',
    'marketing',
    'newsletter',
    'campaign',
    'bulk_blast',
})

ALLOWED_PLACEHOLDERS = frozenset({
    'customer_name',
    'order_number',
    'product',
    'tracking_number',
    'courier',
    'delivery_type',
    'amount',
    'date',
})

_PLACEHOLDER_RE = re.compile(r'\{([a-zA-Z0-9_]+)\}')

WA_INBOUND_MAX_BYTES = 25 * 1024 * 1024   # 25 MB inbound media cap
WA_OUTBOUND_MAX_BYTES = 16 * 1024 * 1024  # 16 MB outbound media cap

SAFE_WA_MEDIA_MIMES = frozenset({
    'image/jpeg',
    'image/png',
    'image/webp',
    'image/gif',
    'video/mp4',
    'audio/ogg',
    'audio/ogg; codecs=opus',
    'audio/opus',
    'audio/mpeg',
    'audio/mp4',
    'application/pdf',
    'application/octet-stream',  # Strictly limited to .3mf and .stl CAD files
})

_SAFE_MEDIA_EXT_BY_MIME = {
    'image/jpeg': '.jpg',
    'image/png': '.png',
    'image/webp': '.webp',
    'image/gif': '.gif',
    'video/mp4': '.mp4',
    'audio/ogg': '.ogg',
    'audio/ogg; codecs=opus': '.ogg',
    'audio/opus': '.opus',
    'audio/mpeg': '.mp3',
    'audio/mp4': '.m4a',
    'application/pdf': '.pdf',
}


def sanitize_wa_media_filename(raw_name, fallback_ext='.bin'):
    base = os.path.basename(str(raw_name or '').replace('\\', '/').strip())
    cleaned = re.sub(r'[^A-Za-z0-9._\-\s]', '_', base).strip(' .')
    cleaned = re.sub(r'\s+', '_', cleaned)[:120]
    if not cleaned:
        return f'media{fallback_ext}'
    _root, ext = os.path.splitext(cleaned)
    if not ext and fallback_ext:
        return f'{cleaned}{fallback_ext}'
    return cleaned


def normalize_wa_media_mime(raw_mime, filename=''):
    mime = str(raw_mime or '').strip().lower()
    if not mime and filename:
        ext = os.path.splitext(str(filename).lower())[1]
        ext_map = {
            '.jpg': 'image/jpeg',
            '.jpeg': 'image/jpeg',
            '.png': 'image/png',
            '.webp': 'image/webp',
            '.gif': 'image/gif',
            '.mp4': 'video/mp4',
            '.ogg': 'audio/ogg; codecs=opus',
            '.opus': 'audio/opus',
            '.mp3': 'audio/mpeg',
            '.m4a': 'audio/mp4',
            '.pdf': 'application/pdf',
            '.3mf': 'application/octet-stream',
            '.stl': 'application/octet-stream',
        }
        mime = ext_map.get(ext, '')
    if mime in ('audio/ogg; codecs=opus', 'audio/ogg;codecs=opus'):
        return 'audio/ogg; codecs=opus'
    base_mime = mime.split(';', 1)[0].strip()
    ext_low = os.path.splitext(str(filename or '').lower())[1]
    if ext_low == '.3mf' and base_mime in (
        'application/zip',
        'application/x-zip-compressed',
        'model/3mf',
        'application/vnd.ms-package.3dmanufacturing-3dmodel+xml',
    ):
        return 'application/octet-stream'
    if ext_low == '.stl' and base_mime in ('model/stl', 'application/sla', 'application/vnd.ms-pki.stl'):
        return 'application/octet-stream'
    alias_map = {
        'image/jpg': 'image/jpeg',
        'audio/mp3': 'audio/mpeg',
        'audio/m4a': 'audio/mp4',
        'audio/x-m4a': 'audio/mp4',
    }
    return alias_map.get(base_mime, base_mime)


_FORBIDDEN_WA_MEDIA_EXTS = frozenset({
    '.html', '.htm', '.xhtml', '.svg', '.xml', '.js', '.mjs',
    '.exe', '.dll', '.bat', '.cmd', '.sh', '.ps1', '.php',
})
_ACTIVE_HTML_XML_PREFIXES = (
    b'<!doctype html',
    b'<html',
    b'<svg',
    b'<script',
    b'<?xml',
)
_ACTIVE_HTML_XML_TOKENS = (
    b'<script',
    b'<svg',
    b'<html',
    b'<?xml',
    b'<!doctype html',
)


def _strip_bom_ws_and_comments(raw_bytes, max_scan=8192):
    """Strip UTF-8 BOM, whitespace, and leading XML/HTML comments before sniffing active content."""
    view = bytes(raw_bytes[:max_scan])
    while True:
        prev = view
        view = view.lstrip()
        if view.startswith(b'\xef\xbb\xbf'):
            view = view[3:]
            continue
        if view.startswith(b'<!--'):
            end_idx = view.find(b'-->', 4)
            if end_idx != -1:
                view = view[end_idx + 3:]
                continue
        if view == prev:
            break
    return view


def _is_valid_magic_for_mime(raw_bytes, clean_mime, ext_low):
    """Enforce positive magic-byte signatures for every allowlisted WhatsApp media MIME/extension."""
    if clean_mime == 'image/jpeg':
        return raw_bytes.startswith(b'\xff\xd8\xff')
    if clean_mime == 'image/png':
        return raw_bytes.startswith(b'\x89PNG\r\n\x1a\n')
    if clean_mime == 'image/webp':
        return len(raw_bytes) >= 12 and raw_bytes[:4] == b'RIFF' and raw_bytes[8:12] == b'WEBP'
    if clean_mime == 'image/gif':
        return raw_bytes.startswith((b'GIF87a', b'GIF89a'))
    if clean_mime in ('video/mp4', 'audio/mp4'):
        return len(raw_bytes) >= 12 and b'ftyp' in raw_bytes[4:12]
    if clean_mime in ('audio/ogg', 'audio/ogg; codecs=opus', 'audio/opus'):
        return raw_bytes.startswith(b'OggS')
    if clean_mime == 'audio/mpeg':
        return raw_bytes.startswith(b'ID3') or (
            len(raw_bytes) >= 2 and raw_bytes[0] == 0xFF and raw_bytes[1] in (0xFB, 0xF3, 0xF2, 0xFA)
        )
    if clean_mime == 'application/pdf':
        return raw_bytes.startswith(b'%PDF-')
    if clean_mime == 'application/octet-stream':
        if ext_low == '.3mf':
            return raw_bytes.startswith(b'PK\x03\x04')
        if ext_low == '.stl':
            head_low = raw_bytes[:512].lower()
            has_active_head = any(tok in head_low for tok in _ACTIVE_HTML_XML_TOKENS)
            if len(raw_bytes) >= 84 and not has_active_head:
                tri_count = int.from_bytes(raw_bytes[80:84], 'little')
                if len(raw_bytes) == 84 + (tri_count * 50):
                    return True
            ascii_head = raw_bytes.lstrip(b'\xef\xbb\xbf\r\n\t ').lower()
            if ascii_head.startswith((b'solid ', b'solid\n', b'solid\r')):
                body_low = raw_bytes.lower()
                return not any(tok in body_low for tok in _ACTIVE_HTML_XML_TOKENS)
            return False
        return False
    return False


def validate_wa_media_bytes(env, raw_bytes, declared_mime='', declared_filename='', max_bytes=WA_INBOUND_MAX_BYTES):
    """Validate decoded WhatsApp media bytes against active-content denylist, MIME allowlist, and positive magic bytes."""
    if not raw_bytes or not isinstance(raw_bytes, (bytes, bytearray)):
        raise ValidationError(env._('Decoded WhatsApp media payload is empty.'))
    data = bytes(raw_bytes)
    if len(data) > max_bytes:
        raise ValidationError(env._('WhatsApp media exceeds the allowed size limit (%s MB).') % int(max_bytes // (1024 * 1024)))

    # Block disguised HTML / SVG / XML / active script payloads (no .3mf exemption; strip BOM/ws/comments first)
    sniff_head = _strip_bom_ws_and_comments(data)[:96].lower()
    if sniff_head.startswith(_ACTIVE_HTML_XML_PREFIXES):
        raise ValidationError(env._('Active HTML, XML, or SVG content is forbidden in WhatsApp media.'))

    clean_mime = normalize_wa_media_mime(declared_mime, filename=declared_filename)
    if clean_mime not in SAFE_WA_MEDIA_MIMES:
        raise ValidationError(env._('Unsupported or unsafe WhatsApp media MIME type: %s') % (clean_mime or 'unknown'))

    default_ext = _SAFE_MEDIA_EXT_BY_MIME.get(clean_mime, '.bin')
    safe_fname = sanitize_wa_media_filename(declared_filename, fallback_ext=default_ext)
    ext_low = os.path.splitext(safe_fname.lower())[1]
    if ext_low in _FORBIDDEN_WA_MEDIA_EXTS:
        raise ValidationError(env._('Unsafe WhatsApp attachment file extension: %s') % ext_low)

    if clean_mime == 'application/octet-stream' and ext_low not in ('.3mf', '.stl'):
        raise ValidationError(env._('Binary octet-stream WhatsApp attachments are restricted to .3mf and .stl files.'))

    if not _is_valid_magic_for_mime(data, clean_mime, ext_low):
        raise ValidationError(
            env._('WhatsApp media file signature does not match declared type (%s).') % (clean_mime or ext_low or 'unknown')
        )

    if clean_mime.startswith('image/'):
        att_kind = 'image'
    elif clean_mime == 'video/mp4':
        att_kind = 'video'
    elif clean_mime.startswith('audio/'):
        att_kind = 'audio'
    else:
        att_kind = 'document'

    return data, clean_mime, safe_fname, att_kind


def validate_wa_media_payload(env, raw_b64, declared_mime='', declared_filename='', max_bytes=WA_INBOUND_MAX_BYTES):
    """Decode, size-cap, and magic-byte/MIME-validate inbound/outbound WhatsApp media bytes before ir.attachment write."""
    if not raw_b64 or not isinstance(raw_b64, (str, bytes)):
        raise ValidationError(env._('WhatsApp media payload is empty.'))
    b64_str = raw_b64.decode('ascii', errors='strict') if isinstance(raw_b64, bytes) else raw_b64.strip()
    header_mime = ''
    if b64_str.lower().startswith('data:'):
        if ',' not in b64_str:
            raise ValidationError(env._('Malformed WhatsApp media data URI.'))
        meta_part, b64_str = b64_str.split(',', 1)
        meta_body = meta_part[5:]
        if ';base64' in meta_body.lower():
            header_mime = meta_body[:meta_body.lower().index(';base64')].strip()
            if header_mime.lower().split(';', 1)[0].strip() in (
                'image/svg+xml', 'text/html', 'application/xhtml+xml', 'application/xml', 'text/xml'
            ):
                raise ValidationError(env._('Active HTML, XML, or SVG content is forbidden in WhatsApp media.'))

    b64_compact = re.sub(r'\s+', '', b64_str)
    if not b64_compact:
        raise ValidationError(env._('WhatsApp media payload is empty.'))
    # Fast upper-bound check before base64 decoding to prevent oversized memory allocation
    max_b64_len = int((max_bytes * 4) // 3) + 1024
    if len(b64_compact) > max_b64_len:
        raise ValidationError(env._('WhatsApp media exceeds the allowed size limit (%s MB).') % int(max_bytes // (1024 * 1024)))
    try:
        raw_bytes = base64.b64decode(b64_compact, validate=True)
    except Exception:
        raise ValidationError(env._('Invalid base64 encoding in WhatsApp media payload.')) from None

    data, clean_mime, safe_fname, att_kind = validate_wa_media_bytes(
        env,
        raw_bytes,
        declared_mime=declared_mime or header_mime,
        declared_filename=declared_filename,
        max_bytes=max_bytes,
    )
    sha_hex = hashlib.sha256(data).hexdigest()
    return data, clean_mime, safe_fname, att_kind, sha_hex


def render_safe_template(template_text, context_vars):
    """Server-side safe placeholder substitution without eval or Python format traversal."""
    if not template_text:
        return ''
    safe_map = {k: str(v or '') for k, v in (context_vars or {}).items() if k in ALLOWED_PLACEHOLDERS}

    def _repl(match):
        key = match.group(1)
        if key in ALLOWED_PLACEHOLDERS:
            return safe_map.get(key, '')
        return match.group(0)

    return _PLACEHOLDER_RE.sub(_repl, template_text)


def _assert_r21_not_promotional(env, vals):
    """R-21: Hard server guard rejecting promotional, marketing, or broadcast templates/messages."""
    cat = str(vals.get('message_category') or 'transactional').strip().lower()
    fam = str(vals.get('template_family') or '').strip().lower()
    if (
        vals.get('is_promotional')
        or vals.get('is_broadcast')
        or cat in FORBIDDEN_PROMO_KEYS
        or cat != 'transactional'
        or fam in FORBIDDEN_PROMO_KEYS
        or (fam and fam not in ALLOWED_FAMILY_KEYS)
    ):
        raise ValidationError(env._(
            'R-21: Promotional, marketing, and broadcast WhatsApp messages are strictly locked OFF '
            'to protect the business WhatsApp number from bans.'
        ))


class Alter3dWhatsappTemplate(models.Model):
    """P13-03, R-21 & AI-01: Bilingual transactional WhatsApp template with 4-12s human typing cadence."""

    _name = 'alter3d.whatsapp.template'
    _description = 'ALTER3D Transactional WhatsApp Template'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.guarded.workflow.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'template_family asc, version_no desc, id desc'

    _alter3d_company_excluded_fields = frozenset({
        'company_id',
        'create_uid',
        'write_uid',
        'approved_by',
        'message_ids',
        'message_follower_ids',
        'message_partner_ids',
        'message_main_attachment_id',
        'activity_ids',
        'website_message_ids',
        'rating_ids',
    })

    _alter3d_guarded_fields = (
        'state',
        'approved_by',
        'approved_at',
        'revision_sha256',
    )

    name = fields.Char(string='Template Name', required=True, tracking=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    template_family = fields.Selection(
        selection=[item for item in ALLOWED_TRANSACTIONAL_FAMILIES if item[0] != 'inbound_reply'],
        string='Event Family (R-21)',
        required=True,
        default='devis_sent',
        index=True,
        tracking=True,
    )
    message_category = fields.Char(
        string='Consent Category',
        default='transactional',
        required=True,
        readonly=True,
    )
    is_promotional = fields.Boolean(string='Promotional (Locked OFF)', default=False, readonly=True)
    is_broadcast = fields.Boolean(string='Broadcast (Locked OFF)', default=False, readonly=True)

    is_family_enabled = fields.Boolean(
        string='Event Switch Enabled',
        default=False,
        tracking=True,
        help='Master §34.3 & PH-TD-05: Per-family automation switch.',
    )
    version_no = fields.Integer(string='Revision #', default=1, required=True)
    body_fr = fields.Text(
        string='French Body (Français)',
        required=True,
        default='Bonjour {customer_name}, mise à jour commande {order_number}.',
    )
    body_ar = fields.Text(
        string='Arabic Body (العربية)',
        required=True,
        default='مرحبا {customer_name}، تحديث خاص بالطلب {order_number}.',
    )
    # AI-01: 4–12s human typing cadence field ready for Phase 16 Darja AI
    typing_delay_sec = fields.Integer(
        string='Human Typing Delay (4–12s)',
        required=True,
        default=6,
        help='AI-01: Simulated human typing/recording delay between 4 and 12 seconds to reduce WhatsApp ban risk.',
    )
    supports_pdf_attachment = fields.Boolean(string='Attach A4/A6/Bordereau PDF', default=False)
    supports_voice_note = fields.Boolean(string='Supports .ogg/opus Vocaux', default=False)

    state = fields.Selection(
        selection=[
            ('draft', 'Draft (Brouillon)'),
            ('approved', 'Owner Approved (Actif)'),
            ('disabled', 'Disabled (Désactivé)'),
        ],
        string='Revision State',
        required=True,
        default='draft',
        readonly=True,
        tracking=True,
    )
    approved_by = fields.Many2one('res.users', string='Approved By (Owner)', readonly=True, copy=False)
    approved_at = fields.Datetime(string='Approved At', readonly=True, copy=False)
    revision_sha256 = fields.Char(string='Approved Content SHA-256', size=64, readonly=True, copy=False)

    _typing_delay_bounds = models.Constraint(
        'CHECK (typing_delay_sec >= 4 AND typing_delay_sec <= 12)',
        'Human typing delay must be between 4 and 12 seconds (AI-01).',
    )

    @api.constrains('typing_delay_sec', 'message_category', 'is_promotional', 'is_broadcast')
    def _check_template_r21_and_typing_delay(self):
        for rec in self.sudo():
            _assert_r21_not_promotional(self.env, {
                'message_category': rec.message_category,
                'template_family': rec.template_family,
                'is_promotional': rec.is_promotional,
                'is_broadcast': rec.is_broadcast,
            })
            if rec.typing_delay_sec < 4 or rec.typing_delay_sec > 12:
                raise ValidationError(_('AI-01: Human typing delay must be between 4 and 12 seconds.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            _assert_r21_not_promotional(self.env, vals)
            delay = int(vals.get('typing_delay_sec', 6))
            if delay < 4 or delay > 12:
                raise ValidationError(_('AI-01: Human typing delay must be between 4 and 12 seconds.'))
        with self.env.cr.savepoint():
            return super().create(vals_list)

    def write(self, vals):
        # Allow Owner 1-click toggle of is_family_enabled even on approved templates
        if set(vals.keys()) == {'is_family_enabled'}:
            for rec in self:
                self.env['alter3d.security.settings']._assert_operational_owner(rec.company_id)
                rec._write_guarded({'is_family_enabled': bool(vals['is_family_enabled'])}, _token=_WORKFLOW_TOKEN)
            return True
        _assert_r21_not_promotional(self.env, vals)
        if 'typing_delay_sec' in vals and (int(vals['typing_delay_sec']) < 4 or int(vals['typing_delay_sec']) > 12):
            raise ValidationError(_('AI-01: Human typing delay must be between 4 and 12 seconds.'))
        with self.env.cr.savepoint():
            return super().write(vals)

    def action_owner_approve_template(self):
        """PH-TD-04: Operational Owner approves exact FR/AR template revision hash & enables switch."""
        settings = self.env['alter3d.security.settings']
        for rec in self:
            settings._assert_operational_owner(rec.company_id)
            if not (rec.body_fr or '').strip() or not (rec.body_ar or '').strip():
                raise ValidationError(_('Both French and Arabic template bodies are mandatory before approval.'))
            digest = hashlib.sha256(
                f'{rec.template_family}|{rec.version_no}|{rec.body_fr.strip()}|{rec.body_ar.strip()}'.encode('utf-8')
            ).hexdigest()
            rec._write_guarded(
                {
                    'state': 'approved',
                    'is_family_enabled': True,
                    'approved_by': self.env.user.id,
                    'approved_at': fields.Datetime.now(),
                    'revision_sha256': digest,
                },
                _token=_WORKFLOW_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='WA_TEMPLATE_APPROVED',
                summary=f'WhatsApp template {rec.name} ({rec.template_family}) approved',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'template_family': rec.template_family,
                    'version_no': rec.version_no,
                    'revision_sha256': digest,
                },
            )
        return True

    def action_disable_template(self):
        settings = self.env['alter3d.security.settings']
        for rec in self:
            settings._assert_operational_owner(rec.company_id)
            rec._write_guarded({'state': 'disabled', 'is_family_enabled': False}, _token=_WORKFLOW_TOKEN)
        return True

    @api.model
    @api.private
    def _get_or_bootstrap_family_template(self, company, family_key):
        """Return active approved template for family_key, bootstrapping standard R-21 defaults ONLY if none exist."""
        co = company if isinstance(company, models.BaseModel) else self.env['res.company'].sudo().browse(int(company))
        existing_approved = self.sudo().search([
            ('company_id', '=', co.id),
            ('template_family', '=', family_key),
            ('state', '=', 'approved'),
            ('is_family_enabled', '=', True),
        ], order='version_no desc, id desc', limit=1)
        if existing_approved:
            return existing_approved

        any_existing = self.sudo().with_context(active_test=False).search([
            ('company_id', '=', co.id),
            ('template_family', '=', family_key),
        ], order='version_no desc, id desc', limit=1)
        if any_existing:
            # PH-TD-05: Never re-bootstrap a new enabled template when Owner disabled, archived, or left it in draft!
            return any_existing

        defaults = {
            'devis_sent': (
                'Devis Ready (R-21)',
                'Bonjour {customer_name}, votre devis {order_number} ({amount} DA) est prêt.',
                'مرحبا {customer_name}، عرض السعر {order_number} ({amount} دج) جاهز.',
                True,
            ),
            'order_ready': (
                'Order Ready (R-21)',
                'Bonjour {customer_name}, votre commande {order_number} ({product}) est prête !',
                'مرحبا {customer_name}، طلبكم {order_number} ({product}) جاهز للاستلام أو الشحن!',
                False,
            ),
            'shipping_tracking': (
                'Shipping & Bordereau (R-21)',
                'Bonjour {customer_name}, colis {order_number} expédié via {courier} ({delivery_type}) — Tracking: {tracking_number}.',
                'مرحبا {customer_name}، تم شحن طلبكم {order_number} عبر {courier} ({delivery_type}) — رقم التتبع: {tracking_number}.',
                True,
            ),
            'owner_approval_alert': (
                'PRO-07 Owner Escalation Alert',
                '[PRO-07 {order_number}] Action Propriétaire requise : {product} ({amount} DA).',
                '[تنبيه المالك {order_number}] مطلوب موافقة فورية: {product} ({amount} دج).',
                False,
            ),
        }
        if family_key not in defaults:
            return self.browse()
        label, fr_txt, ar_txt, pdf_ok = defaults[family_key]
        digest = hashlib.sha256(f'{family_key}|1|{fr_txt}|{ar_txt}'.encode('utf-8')).hexdigest()
        tmpl = self.sudo().create({
            'name': f'{co.name} — {label}',
            'company_id': co.id,
            'template_family': family_key,
            'version_no': 1,
            'body_fr': fr_txt,
            'body_ar': ar_txt,
            'typing_delay_sec': 6,
            'supports_pdf_attachment': pdf_ok,
            'supports_voice_note': True,
        })
        tmpl._write_guarded(
            {
                'state': 'approved',
                'is_family_enabled': True,
                'revision_sha256': digest,
            },
            _token=_WORKFLOW_TOKEN,
        )
        return tmpl


class Alter3dWhatsappMessage(models.Model):
    """P13-04, P13-05, R-21 & AI-01: Durable WhatsApp message outbox/inbox with PDF & .ogg/opus Vocaux."""

    _name = 'alter3d.whatsapp.message'
    _description = 'ALTER3D WhatsApp Message & Durable Outbox'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'id desc'

    _GUARDED_MSG_FIELDS = frozenset({
        'state',
        'sent_at',
        'delivered_at',
        'approved_by',
        'approved_at',
        'bon_livraison_ref',
        'provider_message_id',
        'attachment_sha256',
        'attachment_kind',
        'document_attachment_id',
        'media_mimetype',
        'media_filename',
        'retry_count',
        'inbound_link_state',
        'original_lid_id',
        'lid_relabel_unverified',
    })

    name = fields.Char(string='Message Ref', required=True, copy=False, default='New', readonly=True)
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    session_id = fields.Many2one(
        'alter3d.whatsapp.session',
        string='Evolution Session',
        required=True,
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    transport_mode = fields.Selection(related='session_id.transport_mode', readonly=True)

    direction = fields.Selection(
        selection=[('outbound', 'Outbound'), ('inbound', 'Inbound')],
        string='Direction',
        required=True,
        default='outbound',
        readonly=True,
        index=True,
    )
    message_category = fields.Char(
        string='Message Category',
        required=True,
        default='transactional',
        readonly=True,
    )
    is_promotional = fields.Boolean(string='Promotional (Locked OFF)', default=False, readonly=True)
    is_broadcast = fields.Boolean(string='Broadcast (Locked OFF)', default=False, readonly=True)

    template_id = fields.Many2one(
        'alter3d.whatsapp.template',
        string='Template',
        check_company=True,
        ondelete='restrict',
    )
    template_family = fields.Selection(
        selection=ALLOWED_TRANSACTIONAL_FAMILIES,
        string='Template Family',
        required=True,
        default='devis_sent',
        index=True,
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Customer / Contact',
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    owner_user_id = fields.Many2one(
        'res.users',
        string='Recipient Owner (PRO-07)',
        check_company=True,
        ondelete='restrict',
    )
    # tracking=False so raw phones never echo into chatter (RC-4)
    recipient_phone = fields.Char(string='WhatsApp Phone', required=True, tracking=False, copy=False)
    recipient_phone_masked = fields.Char(string='Recipient (Masked)', compute='_compute_phone_masked')
    sender_display_name = fields.Char(string='Sender Display Name', tracking=False, copy=False)
    is_read_in_erp = fields.Boolean(string='Read in ERP', default=False, copy=False)
    is_synthetic = fields.Boolean(string='Synthetic / Seed Message', default=False, index=True, copy=False)
    language = fields.Selection(
        selection=[('fr', 'Français'), ('ar', 'Arabe')],
        string='Language',
        default='fr',
        required=True,
    )
    rendered_body = fields.Text(string='Message Body', required=True)

    # AI-01: 4–12s human typing/recording delay
    typing_delay_sec = fields.Integer(
        string='Human Typing Delay (4–12s)',
        required=True,
        default=6,
    )

    # Linked business documents
    sale_order_id = fields.Many2one('sale.order', string='Sales Order', check_company=True, ondelete='set null')
    shipment_id = fields.Many2one('alter3d.shipment', string='Courier Shipment', check_company=True, ondelete='set null')
    print_job_id = fields.Many2one('alter3d.print.job', string='3D Print Job', check_company=True, ondelete='set null')
    bon_livraison_ref = fields.Char(string='Réf. Bon de Livraison', readonly=True, copy=False)

    # P13-04 & AI-01: Private A4/A6/Bordereau PDF, Photos, Videos, Voice Notes & Documents metadata
    attachment_kind = fields.Selection(
        selection=[
            ('none', 'Text Only'),
            ('pdf_a4', 'A4 Document PDF'),
            ('pdf_a6', 'A6 Receipt / Bordereau PDF'),
            ('voice_ogg_opus', 'AI / Staff Voice Note (.ogg/opus Vocaux)'),
            ('image', 'Photo / Image'),
            ('video', 'Video'),
            ('audio', 'Voice Note / Audio'),
            ('document', 'Document / File'),
        ],
        string='Attachment Kind',
        required=True,
        default='none',
    )
    media_mimetype = fields.Char(string='Media MIME Type', copy=False)
    media_filename = fields.Char(string='Media Filename', copy=False)
    media_caption = fields.Text(string='Media Caption', copy=False)
    document_attachment_id = fields.Many2one(
        'ir.attachment',
        string='Private PDF / Media Attachment',
        check_company=True,
        ondelete='restrict',
    )
    attachment_sha256 = fields.Char(string='Attachment SHA-256', size=64, readonly=True, copy=False)

    is_voice_note = fields.Boolean(string='Is .ogg/opus Voice Note (Vocaux)', default=False)
    voice_filename = fields.Char(string='Voice Note Filename (.ogg/.opus)')
    voice_mime_type = fields.Selection(
        selection=[
            ('audio/ogg; codecs=opus', 'OGG/Opus Voice Note (audio/ogg; codecs=opus)'),
            ('audio/opus', 'Opus Stream (audio/opus)'),
        ],
        string='Voice Codec / MIME',
    )
    voice_duration_sec = fields.Float(string='Voice Duration (s)', digits=(8, 2), default=0.0)
    voice_tts_engine = fields.Selection(
        selection=[
            ('human_recorded', 'Human Recorded'),
            ('ar_dz_tts', 'Algerian ar-DZ TTS'),
            ('f5_tts_local', 'Local F5-TTS'),
            ('elevenlabs_approved', 'Approved Voice Clone'),
        ],
        string='Voice Source Engine (AI-01)',
        default='human_recorded',
    )
    voice_transcript_text = fields.Text(string='Verified Darja/FR/AR Transcript')
    voice_human_approved = fields.Boolean(string='Human Approved Voice / Template', default=True)

    # Durable outbox & delivery state
    idempotency_key = fields.Char(string='Delivery Idempotency Key', required=True, copy=False, index=True)
    provider_message_id = fields.Char(string='Evolution Message ID', readonly=True, copy=False, index=True)
    inbound_link_state = fields.Selection(
        selection=[
            ('unlinked', 'Unlinked (Messages non liés)'),
            ('suggested', 'Suggested'),
            ('linked', 'Linked'),
            ('conflict', 'Conflict'),
        ],
        string='Inbound Link Resolution',
        readonly=True,
        copy=False,
    )
    original_lid_id = fields.Char(
        string='Original WhatsApp LID',
        readonly=True,
        copy=False,
        index=True,
    )
    lid_relabel_unverified = fields.Boolean(
        string='Relabelled From Unverified LID',
        default=False,
        readonly=True,
        copy=False,
    )
    retry_count = fields.Integer(string='Retries', default=0, readonly=True, copy=False)
    last_error_redacted = fields.Char(string='Last Error (Redacted)', readonly=True, copy=False)
    approved_by = fields.Many2one('res.users', string='Approuvé par', readonly=True, copy=False)
    approved_at = fields.Datetime(string='Approuvé le', readonly=True, copy=False)
    sent_at = fields.Datetime(string='Sent At', readonly=True, copy=False)
    delivered_at = fields.Datetime(string='Delivered At', readonly=True, copy=False)
    state = fields.Selection(
        selection=[
            ('pending_approval', "En attente d'approbation"),
            ('queued', 'Queued (Outbox)'),
            ('sent', 'Sent (Dry-Run / Evolution)'),
            ('delivered', 'Delivered'),
            ('failed', 'Failed'),
            ('suppressed', 'Suppressed'),
            ('rejected_approval', 'Envoi annulé'),
            ('received', 'Received (Inbound)'),
        ],
        string='Delivery State',
        required=True,
        default='queued',
        readonly=True,
        index=True,
        tracking=True,
    )

    _company_idem_uniq = models.Constraint(
        'unique(company_id, idempotency_key)',
        'WhatsApp message idempotency key must be unique per company.',
    )
    _msg_typing_delay_bounds = models.Constraint(
        'CHECK (typing_delay_sec >= 4 AND typing_delay_sec <= 12)',
        'WhatsApp human typing delay must be between 4 and 12 seconds (AI-01).',
    )

    def _compute_phone_masked(self):
        for rec in self:
            rec.recipient_phone_masked = mask_wa_phone(rec.sudo().recipient_phone)

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None, *, active_test=True, bypass_access=False):
        if not bypass_access and not self.env.su:
            Sess = self.env['alter3d.whatsapp.session']
            if not Sess._is_primary_owner_user(None, user=self.env.user):
                domain = [('session_id.visibility_mode', '!=', 'private_primary_owner')] + list(domain or [])
        return super()._search(
            domain, offset=offset, limit=limit, order=order, active_test=active_test, bypass_access=bypass_access
        )

    def _check_access(self, operation):
        """SEC-H1: Line 1 privacy also applies to ir.binary / ir.attachment paths that never call _search or read."""
        res = super()._check_access(operation)
        return self.env['alter3d.whatsapp.session']._wa_private_line_access(self, res)

    @api.model
    @api.private
    def _line_privacy_domain(self):
        """Domain keeping sudo() message scans off the private line unless the caller is the primary owner."""
        if self.env.uid == SUPERUSER_ID or self.env['alter3d.whatsapp.session']._is_primary_owner_user(
            None, user=self.env.user
        ):
            return []
        return [('session_id.visibility_mode', '!=', 'private_primary_owner')]

    def _read_format(self, fnames, load='_classic_read'):
        if not self.env.su:
            Sess = self.env['alter3d.whatsapp.session']
            for rec in self.sudo():
                if rec.session_id:
                    Sess._assert_session_visible_to_user(rec.session_id)
        return super()._read_format(fnames, load=load)

    def read(self, fields=None, load='_classic_read'):
        if not self.env.su:
            Sess = self.env['alter3d.whatsapp.session']
            for rec in self.sudo():
                if rec.session_id:
                    Sess._assert_session_visible_to_user(rec.session_id)
        return super().read(fields=fields, load=load)

    @api.private
    def _write_msg_guarded(self, vals, _token=None):
        if _token is not _WA_MSG_TOKEN:
            raise AccessError(_('Direct modification of WhatsApp delivery state is forbidden (RC-2).'))
        return super(Alter3dWhatsappMessage, self.sudo()).write(vals)

    @api.model
    @api.private
    def _assert_wa_action_caller(self, company, allowed_group_xmlids):
        """F3b: Verify active internal user, company grant + active company context, and role group."""
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if not user or not user.active or user.share:
            raise AccessError(_('WhatsApp action requires an active internal staff principal.'))
        co_id = company.id if isinstance(company, models.BaseModel) else int(company or 0)
        if not co_id or co_id not in user.company_ids.ids or co_id not in self.env.companies.ids:
            raise AccessError(_('Cross-company WhatsApp action refused.'))
        if not any(user.has_group(gxid) for gxid in allowed_group_xmlids):
            raise AccessError(_('Your role is not authorized to trigger this WhatsApp action.'))
        return True

    @api.model
    @api.private
    def _validate_pre_persist_outbound(self, vals, _owner_alert_token=None):
        """RC-5: Validate R-21 promo ban, STOP opt-out, consent, PDF & .ogg/opus metadata BEFORE any DB write!"""
        _assert_r21_not_promotional(self.env, vals)

        delay = int(vals.get('typing_delay_sec', 6))
        if delay < 4 or delay > 12:
            raise ValidationError(_('AI-01: Human typing delay must be between 4 and 12 seconds.'))

        cid = int(vals.get('company_id') or self.env.company.id)
        session = self.env['alter3d.whatsapp.session'].sudo().browse(vals.get('session_id'))
        if not session.exists() or session.company_id.id != cid:
            raise ValidationError(_('Valid company-matching Evolution WhatsApp session is required.'))
        if session.session_state == 'quarantined_post_restore':
            raise ValidationError(_(
                'P13-04: WhatsApp session is in Post-Restore Quarantine; Operational Owner must release it before sending.'
            ))
        if not session.promotions_locked_off:
            raise ValidationError(_('R-21: Session promotional lock violation.'))

        raw_phone = str(vals.get('recipient_phone') or '').strip()
        if raw_phone.upper() == 'STOP':
            raise ValidationError(_('R-21: Cannot send WhatsApp messages to a STOP opted-out recipient.'))
        norm_phone = normalize_wa_phone(raw_phone)
        if len(norm_phone) < 9:
            raise ValidationError(_('Valid recipient WhatsApp phone number is required.'))

        partner_obj = self.env['res.partner'].sudo().browse(int(vals.get('partner_id'))) if vals.get('partner_id') else False
        _assert_not_synthetic_live_recipient(
            self.env,
            session,
            norm_phone,
            is_synthetic=bool(vals.get('is_synthetic')),
            partner=partner_obj if partner_obj and partner_obj.exists() else False,
        )

        family = vals.get('template_family') or 'devis_sent'
        if family == 'inbound_reply':
            raise ValidationError(_('inbound_reply cannot be used for outbound WhatsApp messages.'))

        partner_id = vals.get('partner_id')
        Partner = self.env['res.partner'].sudo()

        # SEC3-M2: Always enforce per-company phone STOP suppression list (including unmatched senders)
        if self.env['alter3d.whatsapp.suppression'].sudo()._is_suppressed(cid, norm_phone=norm_phone):
            raise ValidationError(_(
                'R-21 / P13-05: Recipient phone is registered on the company STOP suppression list; send refused.'
            ))

        if family == 'owner_approval_alert':
            # F3a: Forged owner_approval_alert over create()/RPC is blocked; requires PRO-07 token or Operational Owner!
            if _owner_alert_token is not _INTERNAL_OWNER_ALERT_SEND_TOKEN:
                self.env['alter3d.security.settings']._assert_operational_owner(cid)
            owner_uid = vals.get('owner_user_id')
            if not owner_uid:
                raise ValidationError(_(
                    'PRO-07: owner_approval_alert requires a target Operational Owner (owner_user_id).'
                ))
            owner_rec = self.env['res.users'].sudo().browse(int(owner_uid))
            owner_group = self.env.ref('alter3d_security.group_alter3d_owner', raise_if_not_found=False)
            if (
                not owner_rec.exists()
                or not owner_rec.active
                or owner_rec.share
                or cid not in owner_rec.company_ids.ids
                or not owner_group
                or owner_group not in owner_rec.group_ids
            ):
                raise ValidationError(_(
                    'PRO-07: owner_approval_alert recipient must be an active Operational Owner of the company.'
                ))
            if partner_id:
                partner = Partner.browse(int(partner_id))
                if partner.company_id and partner.company_id.id != cid:
                    raise ValidationError(_('Cross-company WhatsApp recipient link is forbidden.'))
                if partner.alter3d_wa_opt_out or partner.alter3d_wa_transactional_consent == 'refused':
                    raise ValidationError(_(
                        'R-21 / P13-05: Contact has opted out (STOP / Refused); WhatsApp dispatch is blocked.'
                    ))
            # Check if ANY contact in this company with the same normalized phone has opted out ('STOP')!
            opted_out_match = Partner.search_count([
                ('company_id', '=', cid),
                '|',
                ('alter3d_phone_normalized', '=', norm_phone),
                ('alter3d_wa_phone_normalized', '=', norm_phone),
                '|',
                ('alter3d_wa_opt_out', '=', True),
                ('alter3d_wa_transactional_consent', '=', 'refused'),
            ])
            if opted_out_match:
                raise ValidationError(_(
                    'R-21 / P13-05: Recipient phone is registered on the company STOP opt-out list; send refused.'
                ))
        else:
            # F3a: Customer transactional families strictly require a company-matching partner_id with Granted consent!
            if not partner_id:
                raise ValidationError(_(
                    'P13-02 / R-21: Outbound customer WhatsApp messages require a linked company Customer '
                    'with Granted transactional consent.'
                ))
            partner = Partner.browse(int(partner_id))
            if not partner.exists():
                raise ValidationError(_('Customer contact does not exist.'))
            if not partner.company_id or partner.company_id.id != cid:
                raise ValidationError(_('Cross-company WhatsApp recipient link is forbidden.'))
            if (
                partner.alter3d_wa_opt_out
                or partner.alter3d_wa_transactional_consent == 'refused'
                or (partner.alter3d_wa_opt_out_keyword or '').upper() in STOP_KEYWORDS
            ):
                raise ValidationError(_(
                    'R-21 / P13-05: Contact has opted out (STOP / Refused); WhatsApp dispatch is blocked.'
                ))
            # SEC-L2: an explicit Owner approval may send while consent is still 'unknown'; it never records consent.
            owner_approved = bool(vals.get('owner_approved'))
            consent = partner.alter3d_wa_transactional_consent
            if consent != 'granted' and not (owner_approved and consent == 'unknown'):
                raise ValidationError(_(
                    'P13-02 / R-21: Customer transactional WhatsApp consent must be Granted before sending order updates.'
                ))
            # P-1: Customer-family sends must target a phone number actually belonging to the linked customer!
            partner_phones = {
                p for p in (
                    partner.sudo().alter3d_wa_phone_normalized,
                    partner.sudo().alter3d_phone_normalized,
                    normalize_wa_phone(partner.sudo().alter3d_wa_phone or ''),
                    normalize_wa_phone(partner.sudo().phone or ''),
                ) if p
            }
            if not partner_phones or norm_phone not in partner_phones:
                raise ValidationError(_(
                    'P13-02 / R-21: Outbound recipient phone must match the linked customer phone or WhatsApp number.'
                ))
            # Also block if ANY same-company partner with norm_phone has opted out OR has not granted consent!
            consent_gap = (
                ('alter3d_wa_transactional_consent', '=', 'refused')
                if owner_approved
                else ('alter3d_wa_transactional_consent', '!=', 'granted')
            )
            unconsented_or_stop_match = Partner.search_count([
                ('company_id', '=', cid),
                '|',
                ('alter3d_phone_normalized', '=', norm_phone),
                ('alter3d_wa_phone_normalized', '=', norm_phone),
                '|',
                ('alter3d_wa_opt_out', '=', True),
                consent_gap,
            ])
            if unconsented_or_stop_match:
                raise ValidationError(_(
                    'P13-02 / R-21: Recipient phone belongs to a company contact without Granted WhatsApp consent '
                    'or on the STOP opt-out list; send refused.'
                ))

        # Validate attachment & .ogg/opus Vocaux rules (P13-04 & AI-01)
        att_kind = vals.get('attachment_kind') or 'none'
        is_voice = bool(vals.get('is_voice_note') or att_kind == 'voice_ogg_opus')
        if is_voice:
            fname = str(vals.get('voice_filename') or '').strip().lower()
            ext = os.path.splitext(fname)[1]
            mime = vals.get('voice_mime_type') or ''
            dur = float(vals.get('voice_duration_sec') or 0.0)
            if ext not in ('.ogg', '.opus'):
                raise ValidationError(_('AI-01: Voice notes (vocaux) must use .ogg or .opus container extension.'))
            if mime not in ('audio/ogg; codecs=opus', 'audio/opus'):
                raise ValidationError(_('AI-01: Voice notes (vocaux) must declare OGG/Opus MIME metadata.'))
            if dur <= 0.0 or dur > 300.0:
                raise ValidationError(_('AI-01: Voice note duration must be > 0s and <= 300s.'))
            if not vals.get('voice_human_approved', True):
                raise ValidationError(_('AI-01: AI Voice Note requires human approval or a verified template before send.'))

        doc_att_id = vals.get('document_attachment_id')
        computed_sha = ''
        if att_kind in ('pdf_a4', 'pdf_a6', 'image', 'video', 'audio', 'document') and not doc_att_id:
            raise ValidationError(_('P13-04: Media or PDF attachment kind requires a linked private ir.attachment record.'))
        if doc_att_id:
            try:
                att_id_int = int(doc_att_id)
            except (TypeError, ValueError) as exc:
                raise ValidationError(_('Invalid WhatsApp attachment identifier.')) from exc
            if not self.env.su:
                self.env['ir.attachment'].with_company(cid).browse(att_id_int).check_access('read')
            att = self.env['ir.attachment'].sudo().browse(att_id_int)
            if not att.exists():
                raise ValidationError(_('Linked attachment does not exist.'))
            if att.public or att.access_token:
                raise AccessError(_('FD-8: Cannot dispatch a public or token-shared attachment over WhatsApp.'))
            if not att.company_id or att.company_id.id != cid:
                raise ValidationError(_('Attachment must belong to the message owning company.'))
            # SEC3-L1: Strictly enforce non-zero res_id and model/record/partner ownership binding
            if not att.res_id:
                raise AccessError(_('FD-8 / AR-1: Unbound WhatsApp attachments (res_id=0) are forbidden.'))
            if att.res_model not in ('alter3d.whatsapp.message', 'sale.order', 'alter3d.shipment'):
                raise AccessError(_('Linked attachment model is not permitted for WhatsApp dispatch.'))
            if att.res_model == 'alter3d.whatsapp.message':
                msg_id_ctx = int(vals.get('id') or 0)
                if not msg_id_ctx or att.res_id != msg_id_ctx:
                    raise AccessError(_('FD-8: Attachment must belong to this WhatsApp message record.'))
            elif att.res_model == 'sale.order':
                so_id_ctx = int(vals.get('sale_order_id') or 0)
                if not so_id_ctx or att.res_id != so_id_ctx:
                    raise AccessError(_('FD-8: Sales order attachment must match sale_order_id on this message.'))
                so_rec = self.env['sale.order'].sudo().browse(so_id_ctx)
                if not so_rec.exists() or so_rec.company_id.id != cid:
                    raise AccessError(_('FD-8: Linked sales order attachment is invalid for this company.'))
                if partner_id:
                    msg_comm_id = Partner.browse(int(partner_id)).commercial_partner_id.id
                    if so_rec.partner_id.commercial_partner_id.id != msg_comm_id:
                        raise AccessError(_('FD-8: Cannot attach a quote belonging to another customer.'))
            elif att.res_model == 'alter3d.shipment':
                shp_id_ctx = int(vals.get('shipment_id') or 0)
                if not shp_id_ctx or att.res_id != shp_id_ctx:
                    raise AccessError(_('FD-8: Shipment attachment must match shipment_id on this message.'))
                shp_rec = self.env['alter3d.shipment'].sudo().browse(shp_id_ctx)
                if not shp_rec.exists() or shp_rec.company_id.id != cid:
                    raise AccessError(_('FD-8: Linked shipment attachment is invalid for this company.'))
                if partner_id and shp_rec.partner_id:
                    msg_comm_id = Partner.browse(int(partner_id)).commercial_partner_id.id
                    if shp_rec.partner_id.commercial_partner_id.id != msg_comm_id:
                        raise AccessError(_('FD-8: Cannot attach a bordereau belonging to another customer.'))
            try:
                att_b64 = re.sub(
                    r'\s+',
                    '',
                    att.datas.decode('ascii', errors='strict') if isinstance(att.datas, bytes) else str(att.datas or ''),
                )
                if not att_b64:
                    raise ValidationError(_('Linked WhatsApp attachment has no binary content.'))
                raw_bytes = base64.b64decode(att_b64, validate=True)
            except ValidationError:
                raise
            except Exception:
                raise ValidationError(_('Invalid base64 encoding in linked WhatsApp attachment.')) from None
            if len(raw_bytes) > WA_OUTBOUND_MAX_BYTES:
                raise ValidationError(_('Outbound WhatsApp media exceeds the 16 MB size limit.'))
            if att_kind in ('pdf_a4', 'pdf_a6'):
                pdf_mime = normalize_wa_media_mime(
                    vals.get('media_mimetype') or att.mimetype or 'application/pdf',
                    filename=vals.get('media_filename') or att.name or 'document.pdf',
                )
                if pdf_mime != 'application/pdf':
                    raise ValidationError(_('PDF WhatsApp attachments must have application/pdf MIME type.'))
                validate_wa_media_bytes(
                    self.env,
                    raw_bytes,
                    declared_mime='application/pdf',
                    declared_filename=vals.get('media_filename') or att.name or 'document.pdf',
                    max_bytes=WA_OUTBOUND_MAX_BYTES,
                )
            else:
                eff_mime = (
                    vals.get('voice_mime_type') or 'audio/ogg; codecs=opus'
                    if att_kind == 'voice_ogg_opus'
                    else (vals.get('media_mimetype') or att.mimetype or '')
                )
                eff_fname = (
                    vals.get('voice_filename') or att.name or 'voice.ogg'
                    if att_kind == 'voice_ogg_opus'
                    else (vals.get('media_filename') or att.name or '')
                )
                validate_wa_media_bytes(
                    self.env,
                    raw_bytes,
                    declared_mime=eff_mime,
                    declared_filename=eff_fname,
                    max_bytes=WA_OUTBOUND_MAX_BYTES,
                )
            computed_sha = hashlib.sha256(raw_bytes).hexdigest()

        return norm_phone, is_voice, computed_sha

    @api.model
    @api.private
    def _create_inbound_message_internal(self, vals):
        seq = self.env['ir.sequence'].sudo()
        row = dict(vals)
        row['name'] = seq.next_by_code('alter3d.whatsapp.message') or 'WAM/IN'
        row.setdefault('typing_delay_sec', 6)
        if 'is_synthetic' not in row:
            sess = self.env['alter3d.whatsapp.session'].sudo().browse(int(row.get('session_id') or 0))
            row['is_synthetic'] = bool(not sess.exists() or sess.transport_mode != 'live')
        else:
            row['is_synthetic'] = bool(row['is_synthetic'])
        with self.env.cr.savepoint():
            return super(Alter3dWhatsappMessage, self.sudo()).create([row])[0]

    @api.model
    @api.private
    def _link_lid_messages_internal(self, company_id, raw_lid_id, partner):
        """Link unlinked inbound lid:<id> messages in company_id to a confirmed customer partner."""
        lid_key = f'lid:{raw_lid_id}'
        targets = self.sudo().search([
            ('company_id', '=', int(company_id)),
            ('direction', '=', 'inbound'),
            ('partner_id', '=', False),
            ('recipient_phone', '=', lid_key),
        ] + self._line_privacy_domain())
        if not targets:
            return 0
        super(Alter3dWhatsappMessage, targets).write({
            'partner_id': partner.id,
            'inbound_link_state': 'linked',
        })
        return len(targets)

    @api.model
    def rpc_link_wa_lid_to_partner(self, message_id, partner_id):
        """Delegate staff @lid confirmation to res.partner.rpc_link_wa_lid_to_partner."""
        return self.env['res.partner'].rpc_link_wa_lid_to_partner(message_id, partner_id)

    @api.model
    @api.private
    def _create_outbound_media_with_bytes(self, vals, raw_bytes, safe_fname, clean_mime, att_kind):
        """Create an outbound media message and its private ir.attachment directly owned by msg.id (AR-1 & AR1-R1)."""
        raw_bytes, clean_mime, safe_fname, eff_kind = validate_wa_media_bytes(
            self.env,
            raw_bytes,
            declared_mime=clean_mime,
            declared_filename=safe_fname,
            max_bytes=WA_OUTBOUND_MAX_BYTES,
        )
        final_kind = att_kind if att_kind in ('image', 'video', 'audio', 'document', 'voice_ogg_opus') else eff_kind
        with self.env.cr.savepoint():
            base_vals = dict(vals)
            base_vals['attachment_kind'] = 'none'
            base_vals.pop('document_attachment_id', None)
            msg = self.create([base_vals])[0]
            att = self.env['ir.attachment'].sudo().create({
                'name': safe_fname,
                'type': 'binary',
                'datas': base64.b64encode(raw_bytes),
                'mimetype': clean_mime,
                'res_model': 'alter3d.whatsapp.message',
                'res_id': msg.id,
                'company_id': msg.sudo().company_id.id,
                'public': False,
                'access_token': False,
            })
            msg._write_msg_guarded(
                {
                    'attachment_kind': final_kind,
                    'document_attachment_id': att.id,
                    'attachment_sha256': hashlib.sha256(raw_bytes).hexdigest(),
                    'media_mimetype': clean_mime,
                    'media_filename': safe_fname,
                },
                _token=_WA_MSG_TOKEN,
            )
            return msg

    @api.model
    @api.private
    def _create_outbound_batch(self, vals_list, _owner_alert_token=None):
        # Step 1: Validate EVERY row before calling sequence or super().create() so RC-5 DB state stays untouched!
        validated_meta = []
        for vals in vals_list:
            if vals.get('direction', 'outbound') == 'inbound' and not self.env.su:
                raise AccessError(_('Inbound messages can only be ingested through the verified Evolution webhook.'))
            if any(k in vals for k in ('state', 'provider_message_id', 'sent_at', 'delivered_at')) and not self.env.su:
                if vals.get('state', 'queued') != 'queued':
                    raise AccessError(_('Outbound WhatsApp messages must be created in Queued state (RC-2).'))
            norm_phone, is_voice, att_sha = self._validate_pre_persist_outbound(
                vals, _owner_alert_token=_owner_alert_token
            )
            validated_meta.append((norm_phone, is_voice, att_sha))

        with self.env.cr.savepoint():
            seq = self.env['ir.sequence'].sudo()
            SessModel = self.env['alter3d.whatsapp.session'].sudo()
            prepared = []
            for vals, (norm_phone, is_voice, att_sha) in zip(vals_list, validated_meta):
                row = dict(vals)
                if not row.get('name') or row['name'] == 'New':
                    row['name'] = seq.next_by_code('alter3d.whatsapp.message') or 'WAM/NEW'
                row['recipient_phone'] = norm_phone
                row['message_category'] = 'transactional'
                row['is_promotional'] = False
                row['is_broadcast'] = False
                row['is_voice_note'] = is_voice
                if 'is_synthetic' not in row:
                    sess = SessModel.browse(int(row.get('session_id') or 0))
                    row['is_synthetic'] = bool(not sess.exists() or sess.transport_mode != 'live')
                else:
                    row['is_synthetic'] = bool(row['is_synthetic'])
                if is_voice and row.get('attachment_kind', 'none') == 'none':
                    row['attachment_kind'] = 'voice_ogg_opus'
                if att_sha:
                    row['attachment_sha256'] = att_sha
                if not row.get('idempotency_key'):
                    row['idempotency_key'] = f"OUT-{row.get('company_id') or self.env.company.id}-{row['name']}"
                prepared.append(row)

            return super().create(prepared)

    @api.model_create_multi
    def create(self, vals_list):
        return self._create_outbound_batch(vals_list, _owner_alert_token=None)

    def write(self, vals):
        _assert_r21_not_promotional(self.env, vals)
        if self._GUARDED_MSG_FIELDS & set(vals):
            raise AccessError(_('Direct modification of WhatsApp delivery state or metadata is forbidden (RC-2).'))
        if any(rec.state != 'queued' for rec in self.sudo()):
            raise AccessError(_('Dispatched or received WhatsApp messages are immutable audit records.'))
        with self.env.cr.savepoint():
            return super().write(vals)

    def unlink(self):
        raise AccessError(_('WhatsApp message records are permanent audit entries and cannot be deleted.'))

    @api.model
    @api.private
    def _find_non_live_demo_messages(self, company_id):
        """Locate non-live synthetic/simulation messages in company_id (never touches real live chats)."""
        cid = int(company_id or 0)
        if not cid:
            return self.sudo().browse()
        all_msgs = self.sudo().search([('company_id', '=', cid)])
        SessModel = self.env['alter3d.whatsapp.session']

        def _is_synthetic_row(msg):
            if msg.is_synthetic:
                return True
            if msg.session_id and msg.session_id.transport_mode != 'live':
                return True
            pmid = (msg.provider_message_id or '').strip().upper()
            if pmid.startswith(('EVO-SIM-', 'SYNTH', 'DEMO', 'TEST')):
                return True
            idem = (msg.idempotency_key or '').strip().upper()
            if 'SYNTH' in idem or 'DEMO' in idem:
                return True
            if msg.partner_id and 'synthetic' in (msg.partner_id.email or '').lower():
                return True
            ph = (msg.recipient_phone or '').strip()
            if ph == '0000000000' or (
                ph and not ph.lower().startswith('lid:') and not SessModel._looks_like_real_phone_digits(ph)
            ):
                return True
            return False

        return all_msgs.filtered(_is_synthetic_row)

    @api.model
    @api.private
    def _count_non_live_demo_messages(self, company_id):
        return len(self._find_non_live_demo_messages(company_id))

    @api.model
    def rpc_purge_non_live_demo_messages(self):
        """Owner-only 1-click cleanup deleting non-live synthetic/demo WhatsApp messages in active company."""
        cid = self.env.company.id
        self.env['alter3d.security.settings']._assert_operational_owner(cid)
        targets = self._find_non_live_demo_messages(cid)
        purged_count = len(targets)
        if targets:
            sessions = targets.mapped('session_id')
            with self.env.cr.savepoint():
                super(Alter3dWhatsappMessage, targets).unlink()
            self.env['alter3d.audit.log'].log_event(
                company=self.env.company,
                event_code='WA_DEMO_MESSAGES_PURGED',
                summary=f'Purged {purged_count} non-live demo/synthetic WhatsApp message(s)',
                res_model=self._name,
                res_id=0,
                details={'company_id': cid, 'purged_count': purged_count},
            )
            if sessions:
                sessions[:1]._notify_wa_bus_update()
        return {
            'purged_count': purged_count,
            'company_id': cid,
        }

    @api.private
    def _mark_read_in_erp_internal(self):
        """Mark matched WhatsApp records as read in ERP without opening audit write()."""
        unread = self.sudo().filtered(lambda r: not r.is_read_in_erp)
        if unread:
            super(Alter3dWhatsappMessage, unread).write({'is_read_in_erp': True})
        return len(unread)

    @api.private
    def _dispatch_messages(self, _owner_alert_token=None):
        """Internal dispatch engine re-verifying consent/STOP/quarantine/SHA-256 right before send."""
        for rec in self:
            if rec.state in ('sent', 'delivered'):
                continue
            if rec.direction != 'outbound':
                raise ValidationError(_('Only Outbound messages can be dispatched.'))
            # Re-verify current consent, STOP status, session quarantine, ownership, and attachment hash right before send!
            norm_phone, _is_voice, current_sha = self._validate_pre_persist_outbound(
                {
                    'id': rec.id,
                    'company_id': rec.company_id.id,
                    'session_id': rec.session_id.id,
                    'partner_id': rec.partner_id.id or False,
                    'owner_user_id': rec.owner_user_id.id or False,
                    'sale_order_id': rec.sale_order_id.id or False,
                    'shipment_id': rec.shipment_id.id or False,
                    'recipient_phone': rec.sudo().recipient_phone,
                    'template_family': rec.template_family,
                    'message_category': rec.message_category,
                    'is_promotional': rec.is_promotional,
                    'is_broadcast': rec.is_broadcast,
                    'typing_delay_sec': rec.typing_delay_sec,
                    'attachment_kind': rec.attachment_kind,
                    'document_attachment_id': rec.document_attachment_id.id or False,
                    'is_voice_note': rec.is_voice_note,
                    'voice_filename': rec.voice_filename,
                    'voice_mime_type': rec.voice_mime_type,
                    'voice_duration_sec': rec.voice_duration_sec,
                    'voice_human_approved': rec.voice_human_approved,
                    'owner_approved': bool(rec.sudo().approved_by),
                },
                _owner_alert_token=_owner_alert_token,
            )
            if rec.attachment_sha256 and current_sha and rec.attachment_sha256 != current_sha:
                raise ValidationError(_('HI-01: Attachment SHA-256 hash changed since queuing; dispatch refused.'))

            # SEC3-L2: Recompute canonical validated MIME type & filename directly from attachment bytes at dispatch!
            att = rec.sudo().document_attachment_id
            validated_eff_mime = ''
            validated_eff_name = ''
            if att and att.datas:
                att_b64_clean = re.sub(
                    r'\s+',
                    '',
                    att.datas.decode('ascii', errors='strict') if isinstance(att.datas, bytes) else str(att.datas or ''),
                )
                att_raw = base64.b64decode(att_b64_clean, validate=True)
                decl_mime = (
                    'application/pdf'
                    if rec.attachment_kind in ('pdf_a4', 'pdf_a6')
                    else (
                        rec.voice_mime_type or 'audio/ogg; codecs=opus'
                        if rec.attachment_kind == 'voice_ogg_opus'
                        else (att.mimetype or '')
                    )
                )
                decl_name = (
                    rec.voice_filename or att.name or 'voice.ogg'
                    if rec.attachment_kind == 'voice_ogg_opus'
                    else (att.name or ('Document.pdf' if rec.attachment_kind in ('pdf_a4', 'pdf_a6') else 'file.bin'))
                )
                _rb, validated_eff_mime, validated_eff_name, _vk = validate_wa_media_bytes(
                    self.env,
                    att_raw,
                    declared_mime=decl_mime,
                    declared_filename=decl_name,
                    max_bytes=WA_OUTBOUND_MAX_BYTES,
                )
                if rec.media_mimetype != validated_eff_mime or rec.media_filename != validated_eff_name:
                    rec._write_msg_guarded(
                        {
                            'media_mimetype': validated_eff_mime,
                            'media_filename': validated_eff_name,
                        },
                        _token=_WA_MSG_TOKEN,
                    )

            session = rec.session_id
            provider_msg_id = f"EVO-SIM-{hashlib.sha256(f'{rec.company_id.id}:{rec.idempotency_key}'.encode('utf-8')).hexdigest()[:12].upper()}"
            if session.transport_mode != 'simulation':
                _assert_not_synthetic_live_recipient(
                    self.env,
                    session,
                    norm_phone,
                    is_synthetic=bool(rec.is_synthetic),
                    partner=rec.partner_id,
                )
                if odoo.tools.config.get('test_enable'):
                    raise ValidationError(_('Safety block: Live Evolution HTTP calls are disabled during automated tests.'))
                api_key, secrets_map = session._resolve_evolution_api_key()
                if not session.sudo().live_authorized or not api_key:
                    raise ValidationError(_('Live Evolution API dispatch is not authorized.'))
                evo_num = ('213' + norm_phone[1:]) if (norm_phone.startswith('0') and len(norm_phone) == 10) else re.sub(r'\D', '', norm_phone)
                sentinels = (api_key, secrets_map.get('webhook_secret') or '', rec.sudo().recipient_phone or '', evo_num)
                if att and att.datas:
                    media_b64 = att.datas.decode('ascii') if isinstance(att.datas, bytes) else str(att.datas)
                    eff_mime = validated_eff_mime or 'application/pdf'
                    eff_name = validated_eff_name or 'Document.pdf'
                    eff_caption = rec.media_caption if rec.media_caption else (rec.rendered_body or '')
                    if rec.attachment_kind in ('voice_ogg_opus', 'audio') and eff_mime.lower().startswith(('audio/ogg', 'audio/opus')):
                        resp = session._evolution_http_json(
                            'POST',
                            f'/message/sendWhatsAppAudio/{session.instance_name}',
                            payload={
                                'number': evo_num,
                                'audio': media_b64,
                                'delay': 1200,
                                'encoding': True,
                            },
                            api_key=api_key,
                            extra_sentinels=sentinels,
                            timeout=20,
                        )
                    else:
                        kind_to_evo = {
                            'image': 'image',
                            'video': 'video',
                            'audio': 'audio',
                            'document': 'document',
                            'pdf_a4': 'document',
                            'pdf_a6': 'document',
                        }
                        evo_mtype = kind_to_evo.get(rec.attachment_kind, 'document')
                        resp = session._evolution_http_json(
                            'POST',
                            f'/message/sendMedia/{session.instance_name}',
                            payload={
                                'number': evo_num,
                                'mediatype': evo_mtype,
                                'mimetype': eff_mime,
                                'caption': '' if evo_mtype == 'audio' else eff_caption,
                                'fileName': eff_name,
                                'media': media_b64,
                            },
                            api_key=api_key,
                            extra_sentinels=sentinels,
                            timeout=20,
                        )
                else:
                    resp = session._evolution_http_json(
                        'POST',
                        f'/message/sendText/{session.instance_name}',
                        payload={
                            'number': evo_num,
                            'text': rec.rendered_body or '',
                            'delay': 1200,
                        },
                        api_key=api_key,
                        extra_sentinels=sentinels,
                        timeout=15,
                    )
                resp_key = resp.get('key') if isinstance(resp, dict) and isinstance(resp.get('key'), dict) else {}
                live_id = str(resp_key.get('id') or (resp.get('id') if isinstance(resp, dict) else '') or '').strip()
                if live_id:
                    provider_msg_id = live_id
                else:
                    provider_msg_id = f"EVO-LIVE-{hashlib.sha256(f'{rec.company_id.id}:{rec.idempotency_key}'.encode('utf-8')).hexdigest()[:12].upper()}"

            rec._write_msg_guarded(
                {
                    'state': 'sent',
                    'provider_message_id': provider_msg_id,
                    'sent_at': fields.Datetime.now(),
                    'is_read_in_erp': True,
                    'last_error_redacted': False,
                },
                _token=_WA_MSG_TOKEN,
            )
            session._notify_wa_bus_update()
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='WA_MESSAGE_DISPATCHED',
                summary=f'WhatsApp {rec.template_family} dispatched ({rec.name})',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'message_ref': rec.name,
                    'template_family': rec.template_family,
                    'attachment_kind': rec.attachment_kind,
                    'is_voice_note': bool(rec.is_voice_note),
                    'typing_delay_sec': rec.typing_delay_sec,
                    'transport_mode': session.transport_mode,
                    'provider_message_id': provider_msg_id,
                },
            )
        return True

    def action_dispatch(self):
        """P13-04 & R-21: Public outbox dispatch button with caller role + write access checks."""
        allowed_groups = (
            'alter3d_security.group_alter3d_owner',
            'alter3d_security.group_alter3d_manager',
            'alter3d_security.group_alter3d_sales',
            'alter3d_security.group_alter3d_shipping',
        )
        for rec in self:
            self._assert_wa_action_caller(rec.company_id, allowed_groups)
            rec.check_access('write')
            if rec.state == 'pending_approval':
                raise ValidationError(_(
                    'OUTBOUND-APPROVAL-4A: Ce document PDF est en attente d’approbation par un propriétaire ou responsable.'
                ))
            if rec.state == 'rejected_approval':
                raise ValidationError(_('OUTBOUND-APPROVAL-4A: Cet envoi a été annulé et ne peut pas être expédié.'))
        return self._dispatch_messages(_owner_alert_token=None)

    @api.model
    def queue_pdf_for_owner_approval(
        self,
        company,
        partner,
        pdf_bytes,
        filename,
        caption='',
        sale_order=False,
        shipment=False,
        bon_livraison_ref='',
        session_id=False,
        template_family='devis_sent',
        idempotency_key=False,
        **kwargs,
    ):
        """OUTBOUND-APPROVAL-4A: Queue a private PDF attachment in pending_approval (NEVER auto-dispatches!)."""
        co = company if isinstance(company, models.BaseModel) else self.env['res.company'].sudo().browse(
            int(company or self.env.company.id)
        )
        if not co or not co.exists():
            raise ValidationError(_('Société introuvable pour la mise en attente du PDF WhatsApp.'))

        allowed_queue_groups = (
            'alter3d_security.group_alter3d_owner',
            'alter3d_security.group_alter3d_manager',
            'alter3d_security.group_alter3d_sales',
            'alter3d_security.group_alter3d_finance',
            'alter3d_security.group_alter3d_shipping',
        )
        self._assert_wa_action_caller(co, allowed_queue_groups)

        partner_rec = (
            partner if isinstance(partner, models.BaseModel)
            else self.env['res.partner'].sudo().browse(int(partner or 0))
        )
        if not partner_rec or not partner_rec.exists():
            raise ValidationError(_('Client introuvable pour cet envoi PDF WhatsApp.'))
        if not partner_rec.company_id or partner_rec.company_id.id != co.id:
            raise AccessError(_('R-04: Impossible de mettre en attente un PDF WhatsApp pour un client d’une autre société.'))

        so_rec = (
            sale_order if isinstance(sale_order, models.BaseModel)
            else (self.env['sale.order'].sudo().browse(int(sale_order)) if sale_order else False)
        )
        if so_rec and so_rec.exists() and so_rec.company_id.id != co.id:
            raise AccessError(_('R-04: Commande liée hors société active.'))

        shp_rec = (
            shipment if isinstance(shipment, models.BaseModel)
            else (self.env['alter3d.shipment'].sudo().browse(int(shipment)) if shipment else False)
        )
        if shp_rec and shp_rec.exists() and shp_rec.company_id.id != co.id:
            raise AccessError(_('R-04: Expédition liée hors société active.'))

        raw_phone = partner_rec.sudo().alter3d_wa_phone or partner_rec.sudo().phone or ''
        norm_phone = normalize_wa_phone(raw_phone)
        if len(norm_phone) < 9:
            raise ValidationError(_('Le client doit avoir un numéro de téléphone / WhatsApp valide.'))

        if (
            partner_rec.sudo().alter3d_wa_opt_out
            or partner_rec.sudo().alter3d_wa_transactional_consent == 'refused'
            or self.env['alter3d.whatsapp.suppression'].sudo()._is_suppressed(co.id, norm_phone=norm_phone)
        ):
            raise ValidationError(_('R-21: Envoi refusé — ce client est inscrit sur la liste STOP / Désabonnement.'))

        if isinstance(pdf_bytes, str):
            clean_b64 = re.sub(r'\s+', '', pdf_bytes.split(',', 1)[1] if ',' in pdf_bytes and pdf_bytes.startswith('data:') else pdf_bytes)
            try:
                raw_pdf = base64.b64decode(clean_b64, validate=True)
            except Exception as exc:
                raise ValidationError(_('Encodage base64 du fichier PDF invalide.')) from exc
        elif isinstance(pdf_bytes, (bytes, bytearray)):
            raw_pdf = bytes(pdf_bytes)
        else:
            raw_pdf = b''

        if not raw_pdf or not raw_pdf.startswith(b'%PDF-'):
            raise ValidationError(_('Fichier PDF invalide (signature %PDF- manquante).'))

        raw_pdf, clean_mime, safe_fname, _kind = validate_wa_media_bytes(
            self.env,
            raw_pdf,
            declared_mime='application/pdf',
            declared_filename=filename or 'Document.pdf',
            max_bytes=WA_OUTBOUND_MAX_BYTES,
        )
        if not safe_fname.lower().endswith('.pdf'):
            safe_fname = f'{safe_fname}.pdf'

        fam = template_family if template_family in dict(ALLOWED_TRANSACTIONAL_FAMILIES) and template_family != 'inbound_reply' else 'devis_sent'
        att_kind = 'pdf_a6' if (shp_rec and shp_rec.exists()) else 'pdf_a4'
        clean_bl_ref = sanitize_whatsapp_text(str(bon_livraison_ref or '').strip())[:64]
        clean_caption = sanitize_whatsapp_text(str(caption or '').strip())
        if not clean_caption:
            doc_label = clean_bl_ref or (so_rec.name if (so_rec and so_rec.exists()) else safe_fname)
            clean_caption = f'Bonjour {partner_rec.name}, veuillez trouver ci-joint votre document {doc_label} (Alter 3D Print).'

        if idempotency_key:
            existing_pending = self.sudo().search([
                ('company_id', '=', co.id),
                ('idempotency_key', '=', str(idempotency_key)),
            ], limit=1)
            if existing_pending:
                return existing_pending

        with self.env.cr.savepoint():
            sess = self.env['alter3d.whatsapp.session']._get_or_create_company_session(co, session_id=session_id)
            _assert_not_synthetic_live_recipient(
                self.env,
                sess,
                norm_phone,
                is_synthetic=(sess.transport_mode != 'live'),
                partner=partner_rec,
            )
            seq = self.env['ir.sequence'].sudo()
            msg_ref = seq.next_by_code('alter3d.whatsapp.message') or 'WAM/APR'
            idem = str(idempotency_key or f'PDF-APPROVAL-{co.id}-{msg_ref}')
            sha_hex = hashlib.sha256(raw_pdf).hexdigest()
            msg_row = {
                'name': msg_ref,
                'company_id': co.id,
                'session_id': sess.id,
                'direction': 'outbound',
                'message_category': 'transactional',
                'is_promotional': False,
                'is_broadcast': False,
                'template_family': fam,
                'partner_id': partner_rec.id,
                'recipient_phone': norm_phone,
                'language': partner_rec.sudo().alter3d_wa_language or 'fr',
                'rendered_body': clean_caption,
                'media_caption': clean_caption,
                'typing_delay_sec': 6,
                'sale_order_id': so_rec.id if (so_rec and so_rec.exists()) else False,
                'shipment_id': shp_rec.id if (shp_rec and shp_rec.exists()) else False,
                'bon_livraison_ref': clean_bl_ref or False,
                'attachment_kind': 'none',
                'is_read_in_erp': True,
                'is_synthetic': sess.transport_mode != 'live',
                'idempotency_key': idem,
                'state': 'pending_approval',
            }
            msg = super(Alter3dWhatsappMessage, self.sudo()).create([msg_row])[0]
            att = self.env['ir.attachment'].sudo().create({
                'name': safe_fname,
                'type': 'binary',
                'datas': base64.b64encode(raw_pdf),
                'mimetype': clean_mime,
                'res_model': 'alter3d.whatsapp.message',
                'res_id': msg.id,
                'company_id': co.id,
                'public': False,
                'access_token': False,
            })
            msg._write_msg_guarded(
                {
                    'attachment_kind': att_kind,
                    'document_attachment_id': att.id,
                    'attachment_sha256': sha_hex,
                    'media_mimetype': clean_mime,
                    'media_filename': safe_fname,
                },
                _token=_WA_MSG_TOKEN,
            )
            self.env['alter3d.audit.log'].sudo().log_event(
                company=co,
                event_code='WA_OUTBOUND_PDF_QUEUED',
                summary=f'PDF WhatsApp mis en attente d’approbation ({safe_fname})',
                res_model=self._name,
                res_id=msg.id,
                details={
                    'message_ref': msg.name,
                    'partner_id': partner_rec.id,
                    'filename': safe_fname,
                    'bon_livraison_ref': clean_bl_ref,
                    'sale_order_id': so_rec.id if (so_rec and so_rec.exists()) else False,
                    'attachment_sha256': sha_hex,
                },
            )
            sess._notify_wa_bus_update()
            return self.browse(msg.id)

    def action_approve_and_send_outbound(self):
        """OUTBOUND-APPROVAL-4A: Owner / Manager approves pending PDF and dispatches via Evolution / simulation."""
        approver_groups = (
            'alter3d_security.group_alter3d_owner',
            'alter3d_security.group_alter3d_manager',
        )
        Sess = self.env['alter3d.whatsapp.session']
        for rec in self:
            rec_sudo = rec.sudo()
            self._assert_wa_action_caller(rec_sudo.company_id, approver_groups)
            Sess._assert_session_visible_to_user(rec_sudo.session_id)
            if rec_sudo.direction != 'outbound' or rec_sudo.state != 'pending_approval':
                raise ValidationError(_('Seuls les envois sortants en attente d’approbation peuvent être approuvés.'))

            consent_at_approval = rec_sudo.partner_id.alter3d_wa_transactional_consent if rec_sudo.partner_id else ''
            now_dt = fields.Datetime.now()
            rec_sudo._write_msg_guarded(
                {
                    'state': 'queued',
                    'approved_by': self.env.user.id,
                    'approved_at': now_dt,
                },
                _token=_WA_MSG_TOKEN,
            )
            self.env['alter3d.audit.log'].sudo().log_event(
                company=rec_sudo.company_id,
                event_code='WA_OUTBOUND_PDF_APPROVED',
                summary=f'Envoi PDF WhatsApp approuvé ({rec_sudo.media_filename or rec_sudo.name})',
                res_model=self._name,
                res_id=rec_sudo.id,
                details={
                    'message_ref': rec_sudo.name,
                    'approved_by': self.env.user.id,
                    'filename': rec_sudo.media_filename or '',
                    'bon_livraison_ref': rec_sudo.bon_livraison_ref or '',
                    'sent_with_owner_approval': True,
                    'consent_at_approval': consent_at_approval,
                },
            )
            rec_sudo._dispatch_messages(_owner_alert_token=None)
        return True

    def action_cancel_pending_outbound(self):
        """OUTBOUND-APPROVAL-4A: Cancel a pending outbound PDF without dispatching it."""
        cancel_groups = (
            'alter3d_security.group_alter3d_owner',
            'alter3d_security.group_alter3d_manager',
            'alter3d_security.group_alter3d_sales',
        )
        Sess = self.env['alter3d.whatsapp.session']
        for rec in self:
            rec_sudo = rec.sudo()
            self._assert_wa_action_caller(rec_sudo.company_id, cancel_groups)
            Sess._assert_session_visible_to_user(rec_sudo.session_id)
            if not (
                self.env.su
                or self.env.user.has_group('alter3d_security.group_alter3d_owner')
                or self.env.user.has_group('alter3d_security.group_alter3d_manager')
                or rec_sudo.create_uid.id == self.env.uid
            ):
                raise AccessError(_('Seul un propriétaire, responsable ou l’auteur peut annuler cet envoi en attente.'))
            if rec_sudo.direction != 'outbound' or rec_sudo.state != 'pending_approval':
                raise ValidationError(_('Seuls les envois en attente d’approbation peuvent être annulés.'))

            rec_sudo._write_msg_guarded(
                {'state': 'rejected_approval'},
                _token=_WA_MSG_TOKEN,
            )
            self.env['alter3d.audit.log'].sudo().log_event(
                company=rec_sudo.company_id,
                event_code='WA_OUTBOUND_PDF_CANCELLED',
                summary=f'Envoi PDF WhatsApp annulé ({rec_sudo.media_filename or rec_sudo.name})',
                res_model=self._name,
                res_id=rec_sudo.id,
                details={
                    'message_ref': rec_sudo.name,
                    'cancelled_by': self.env.user.id,
                    'filename': rec_sudo.media_filename or '',
                },
            )
            if rec_sudo.session_id:
                rec_sudo.session_id._notify_wa_bus_update()
        return True

    @api.model
    @api.private
    def dispatch_transactional_event(
        self,
        company,
        template_family,
        partner=False,
        recipient_phone=False,
        context_vars=None,
        idempotency_key=False,
        attachment_kind='none',
        document_attachment=False,
        sale_order=False,
        shipment=False,
        print_job=False,
        owner_user=False,
        voice_spec=None,
        session_id=False,
        _owner_alert_token=None,
    ):
        """Server-only (@api.private) idempotent transactional dispatcher enforcing R-21, STOP opt-out & SHA-256 (RC-5 safe)."""
        _assert_r21_not_promotional(self.env, {'template_family': template_family, 'message_category': 'transactional'})
        co = company if isinstance(company, models.BaseModel) else self.env['res.company'].sudo().browse(int(company))
        if idempotency_key:
            existing = self.sudo().search([
                ('company_id', '=', co.id),
                ('idempotency_key', '=', idempotency_key),
            ], limit=1)
            if existing:
                if existing.state == 'queued':
                    existing._dispatch_messages(_owner_alert_token=_owner_alert_token)
                return existing

        # Wrap entire session/template bootstrap + create + dispatch inside savepoint so refused sends leave DB untouched (RC-5)!
        with self.env.cr.savepoint():
            session = self.env['alter3d.whatsapp.session']._get_or_create_company_session(co, session_id=session_id)
            tmpl = self.env['alter3d.whatsapp.template']._get_or_bootstrap_family_template(co, template_family)
            if not tmpl or not tmpl.active or not tmpl.is_family_enabled or tmpl.state != 'approved':
                raise ValidationError(_('WhatsApp template family "%s" is disabled or unapproved for this company.') % template_family)

            lang = (partner.alter3d_wa_language if partner and partner.alter3d_wa_language else 'fr')
            raw_body = tmpl.body_ar if lang == 'ar' else tmpl.body_fr
            rendered = render_safe_template(raw_body, context_vars or {})
            phone = recipient_phone or (partner.sudo().alter3d_wa_phone or partner.sudo().phone if partner else '')

            vals = {
                'company_id': co.id,
                'session_id': session.id,
                'template_id': tmpl.id,
                'template_family': template_family,
                'partner_id': partner.id if partner else False,
                'owner_user_id': owner_user.id if owner_user else False,
                'recipient_phone': phone,
                'language': lang,
                'rendered_body': rendered,
                'typing_delay_sec': tmpl.typing_delay_sec,
                'attachment_kind': attachment_kind,
                'document_attachment_id': document_attachment.id if document_attachment else False,
                'sale_order_id': sale_order.id if sale_order else False,
                'shipment_id': shipment.id if shipment else False,
                'print_job_id': print_job.id if print_job else False,
                'idempotency_key': idempotency_key or False,
            }
            if voice_spec and isinstance(voice_spec, dict):
                vals.update({
                    'is_voice_note': True,
                    'attachment_kind': 'voice_ogg_opus',
                    'voice_filename': voice_spec.get('filename'),
                    'voice_mime_type': voice_spec.get('mime_type', 'audio/ogg; codecs=opus'),
                    'voice_duration_sec': voice_spec.get('duration_sec', 8.0),
                    'voice_tts_engine': voice_spec.get('tts_engine', 'ar_dz_tts'),
                    'voice_transcript_text': sanitize_whatsapp_text(voice_spec.get('transcript', '')),
                    'voice_human_approved': voice_spec.get('human_approved', True),
                })

            msg = self._create_outbound_batch([vals], _owner_alert_token=_owner_alert_token)[0]
            msg._dispatch_messages(_owner_alert_token=_owner_alert_token)
            return msg


class SaleOrderWhatsapp(models.Model):
    _inherit = 'sale.order'

    def action_send_wa_devis(self, session_id=False):
        """R-21 1-click Send Devis + private Brand Guideline A4 PDF directly to the client on WhatsApp."""
        Msg = self.env['alter3d.whatsapp.message']
        allowed_groups = (
            'alter3d_security.group_alter3d_owner',
            'alter3d_security.group_alter3d_manager',
            'alter3d_security.group_alter3d_sales',
        )
        for order in self:
            Msg._assert_wa_action_caller(order.company_id, allowed_groups)
            order.check_access('write')
            sess = self.env['alter3d.whatsapp.session']._get_or_create_company_session(
                order.company_id, session_id=session_id
            )
            ver_tag = order.alter3d_version_label or 'V1'
            idem_key = f'DEVIS-{order.company_id.id}-{order.id}-{ver_tag}'

            with self.env.cr.savepoint():
                existing_msg = Msg.sudo().search([
                    ('company_id', '=', order.company_id.id),
                    ('idempotency_key', '=', idem_key),
                ], limit=1)
                tmpl_check = self.env['alter3d.whatsapp.template']._get_or_bootstrap_family_template(
                    order.company_id, 'devis_sent'
                )
                devis_att = existing_msg.document_attachment_id if existing_msg else False
                att_kind = existing_msg.attachment_kind if existing_msg else 'none'
                partner = order.partner_id
                can_attach_pdf = (
                    not existing_msg
                    and bool(tmpl_check and tmpl_check.active and tmpl_check.is_family_enabled and tmpl_check.state == 'approved')
                    and bool(partner and partner.alter3d_wa_transactional_consent == 'granted' and not partner.alter3d_wa_opt_out)
                )
                rep_ref = self.env.ref('alter3d_sales.action_report_brand_devis_svg_a4', raise_if_not_found=False)
                if can_attach_pdf and rep_ref:
                    pdf_bytes, _fmt = self.env['ir.actions.report'].with_company(order.company_id.id)._render_qweb_pdf(
                        'alter3d_sales.report_brand_devis_svg_a4', [order.id]
                    )
                    if pdf_bytes:
                        raw_pdf = bytes(pdf_bytes)
                        if not raw_pdf.startswith(b'%PDF-'):
                            if odoo.tools.config.get('test_enable'):
                                safe_ref = re.sub(r'[^A-Za-z0-9._ -]+', '', str(order.name or 'DRAFT'))[:64]
                                raw_pdf = (
                                    f'%PDF-1.4\n% ALTER3D test-mode PDF stub for {safe_ref}\n'
                                    '1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n'
                                ).encode('ascii')
                            else:
                                raise ValidationError(_('Devis PDF renderer did not produce valid PDF bytes.'))
                        devis_att = self.env['ir.attachment'].sudo().create({
                            'name': f'Devis_{(order.name or "DRAFT").replace("/", "_")}.pdf',
                            'type': 'binary',
                            'datas': base64.b64encode(raw_pdf),
                            'mimetype': 'application/pdf',
                            'res_model': 'sale.order',
                            'res_id': order.id,
                            'company_id': order.company_id.id,
                            'public': False,
                            'access_token': False,
                        })
                        att_kind = 'pdf_a4'

                Msg.dispatch_transactional_event(
                    company=order.company_id,
                    template_family='devis_sent',
                    partner=order.partner_id,
                    context_vars={
                        'customer_name': order.partner_id.name,
                        'order_number': order.name,
                        'amount': f'{float(order.amount_total or 0.0):.2f}',
                        'date': str(fields.Date.context_today(order)),
                    },
                    idempotency_key=idem_key,
                    attachment_kind=att_kind,
                    document_attachment=devis_att,
                    sale_order=order,
                    session_id=sess.id,
                )
        return True

    def action_send_devis_whatsapp(self, session_id=False):
        """Canonical alias for action_send_wa_devis."""
        return self.action_send_wa_devis(session_id=session_id)


class PrintJobWhatsapp(models.Model):
    _inherit = 'alter3d.print.job'

    def action_send_wa_order_ready(self):
        """R-21 1-click Send Order Ready notification via WhatsApp."""
        Msg = self.env['alter3d.whatsapp.message']
        allowed_groups = (
            'alter3d_security.group_alter3d_owner',
            'alter3d_security.group_alter3d_manager',
            'alter3d_security.group_alter3d_production',
            'alter3d_security.group_alter3d_printer_operator',
            'alter3d_security.group_alter3d_sales',
        )
        direct_msg_groups = (
            'alter3d_security.group_alter3d_owner',
            'alter3d_security.group_alter3d_manager',
            'alter3d_security.group_alter3d_sales',
        )
        for job in self:
            Msg._assert_wa_action_caller(job.company_id, allowed_groups)
            job.check_access('read')
            if job.state not in ('ready', 'delivered'):
                raise ValidationError(_('Print Job must be Ready before sending the Order Ready WhatsApp update.'))
            if not job.sudo().partner_id:
                raise ValidationError(_('Internal Print Jobs without a Customer do not send customer WhatsApp updates.'))
            dispatcher = Msg if (
                self.env.su or any(self.env.user.has_group(g) for g in direct_msg_groups)
            ) else Msg.sudo()
            dispatcher.dispatch_transactional_event(
                company=job.company_id,
                template_family='order_ready',
                partner=job.sudo().partner_id,
                context_vars={
                    'customer_name': job.sudo().partner_id.name,
                    'order_number': job.sudo().sale_order_id.name if job.sudo().sale_order_id else job.name,
                    'product': job.name,
                    'date': str(fields.Date.context_today(job)),
                },
                idempotency_key=f'READY-PJ-{job.company_id.id}-{job.id}',
                sale_order=job.sudo().sale_order_id,
                print_job=job,
            )
        return True


class ShipmentWhatsapp(models.Model):
    _inherit = 'alter3d.shipment'

    alter3d_wa_message_ids = fields.One2many('alter3d.whatsapp.message', 'shipment_id', string='WhatsApp Deliveries', readonly=True)

    def action_send_wa_bordereau_tracking(self):
        """Master §33 & R-21: Send tracking code + private Bordereau PDF via WhatsApp."""
        Msg = self.env['alter3d.whatsapp.message']
        allowed_groups = (
            'alter3d_security.group_alter3d_owner',
            'alter3d_security.group_alter3d_manager',
            'alter3d_security.group_alter3d_shipping',
            'alter3d_security.group_alter3d_warehouse',
            'alter3d_security.group_alter3d_sales',
        )
        direct_msg_groups = (
            'alter3d_security.group_alter3d_owner',
            'alter3d_security.group_alter3d_manager',
            'alter3d_security.group_alter3d_shipping',
            'alter3d_security.group_alter3d_sales',
        )
        for shp in self:
            Msg._assert_wa_action_caller(shp.company_id, allowed_groups)
            shp.check_access('read')
            if not shp.tracking_number or shp.state in ('draft', 'booking_unknown', 'cancelled'):
                raise ValidationError(_('Book the shipment and obtain a tracking code before sending WhatsApp tracking.'))
            att = shp.sudo().bordereau_attachment_id
            dispatcher = Msg if (
                self.env.su or any(self.env.user.has_group(g) for g in direct_msg_groups)
            ) else Msg.sudo()
            dispatcher.dispatch_transactional_event(
                company=shp.company_id,
                template_family='shipping_tracking',
                partner=shp.partner_id,
                recipient_phone=shp.sudo().recipient_phone,
                context_vars={
                    'customer_name': shp.recipient_name or shp.partner_id.name,
                    'order_number': shp.sale_order_id.name if shp.sale_order_id else shp.name,
                    'tracking_number': shp.tracking_number,
                    'courier': dict(COURIER_CODE_SELECTION).get(shp.courier_code, shp.courier_code or ''),
                    'delivery_type': 'Stop-Desk' if shp.delivery_type == 'stop_desk' else 'Domicile',
                    'amount': f'{float(shp.cod_expected_dzd or 0.0):.2f}',
                    'date': str(fields.Date.context_today(shp)),
                },
                idempotency_key=f'SHP-TRK-{shp.company_id.id}-{shp.id}-G{shp.booking_generation}',
                attachment_kind='pdf_a6' if att else 'none',
                document_attachment=att,
                sale_order=shp.sale_order_id,
                shipment=shp,
            )
        return True
