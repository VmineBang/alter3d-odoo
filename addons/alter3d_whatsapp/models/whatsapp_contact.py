import base64
import ipaddress
import logging
import re
import socket
import urllib.error
import urllib.request
from urllib.parse import urlparse

import odoo
from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

_logger = logging.getLogger(__name__)

from .whatsapp_session import (
    format_wa_phone_display,
    mask_wa_phone,
    normalize_wa_phone,
    sanitize_whatsapp_text,
)

ALLOWED_AVATAR_HOSTS = frozenset({
    'pps.whatsapp.net',
    'mmg.whatsapp.net',
})
MAX_AVATAR_BYTES = 2 * 1024 * 1024  # 2 MB cap for cached contact avatars
_WA_PLACEHOLDER_NAME_RE = re.compile(
    r'^(?:whatsapp\s*#?\d*|nouveau\s+client\s+whatsapp.*)$',
    re.IGNORECASE,
)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse all HTTP redirects (301/302/303/307/308) to prevent SSRF allowlist bypass."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(
            newurl or req.full_url,
            code,
            f'HTTP redirect refused ({code})',
            headers,
            fp,
        )


def detect_safe_wa_avatar_image(raw_bytes):
    """Verify positive magic bytes for safe avatar image types (JPEG, PNG, WebP)."""
    if not raw_bytes or not isinstance(raw_bytes, (bytes, bytearray)):
        return '', ''
    data = bytes(raw_bytes)
    if data.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg', '.jpg'
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png', '.png'
    if len(data) >= 12 and data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'image/webp', '.webp'
    return '', ''


def validate_wa_avatar_url(raw_url, env=None):
    """Validate WhatsApp avatar URL to strict https://, port 443/default, no userinfo, exact CDN host allowlist."""
    _tr = env._ if env is not None else (lambda msg: msg)
    pic = str(raw_url or '').strip()
    if not pic:
        raise ValidationError(_tr('WhatsApp contact profile picture URL is empty.'))
    if len(pic) > 1024 or any(ord(ch) < 32 or ch.isspace() for ch in pic):
        raise ValidationError(_tr('WhatsApp contact profile picture URL contains invalid characters or exceeds 1024 chars.'))
    parsed = urlparse(pic)
    if (parsed.scheme or '').lower() != 'https':
        raise ValidationError(_tr('WhatsApp contact profile picture URL must use https://.'))
    if parsed.username or parsed.password or '@' in (parsed.netloc or ''):
        raise ValidationError(_tr('WhatsApp contact profile picture URL cannot include user credentials.'))
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValidationError(_tr('Invalid port in WhatsApp contact profile picture URL.')) from exc
    if port not in (None, 443):
        raise ValidationError(_tr('WhatsApp contact profile picture URL port must be 443.'))
    host = (parsed.hostname or '').lower().rstrip('.')
    if not host or host not in ALLOWED_AVATAR_HOSTS:
        raise ValidationError(_tr('WhatsApp contact profile picture host is not on the exact WhatsApp CDN allowlist.'))
    return pic, host


def is_valid_wa_avatar_url(raw_url):
    """Return True if raw_url passes strict WhatsApp CDN avatar URL validation."""
    try:
        validate_wa_avatar_url(raw_url)
        return True
    except ValidationError:
        return False


def _assert_avatar_host_global_ips(host, env=None):
    """Resolve host via DNS and reject any private, loopback, link-local, multicast, reserved, or non-global IP."""
    _tr = env._ if env is not None else (lambda msg: msg)
    try:
        addr_info = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValidationError(_tr('Failed to resolve WhatsApp avatar host DNS.')) from exc
    if not addr_info:
        raise ValidationError(_tr('WhatsApp avatar host resolved to no addresses.'))
    for entry in addr_info:
        sockaddr = entry[4] if len(entry) > 4 else ()
        if not sockaddr:
            continue
        ip_raw = str(sockaddr[0]).split('%', 1)[0].strip()
        try:
            ip_obj = ipaddress.ip_address(ip_raw)
        except ValueError as exc:
            raise ValidationError(_tr('Invalid resolved IP address for WhatsApp avatar host.')) from exc
        if (
            not ip_obj.is_global
            or ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
        ):
            raise ValidationError(_tr('Refused non-global IP address during WhatsApp avatar fetch.'))
    return True


def download_safe_wa_avatar_bytes(pic_url, opener=None, check_test_enable=True, env=None):
    """Fetch WhatsApp avatar bytes with strict SSRF checks (https, allowlist, DNS global IP, no redirects, 2 MB cap)."""
    _tr = env._ if env is not None else (lambda msg: msg)
    if check_test_enable and odoo.tools.config.get('test_enable'):
        return b'', '', ''
    clean_url, host = validate_wa_avatar_url(pic_url, env=env)
    _assert_avatar_host_global_ips(host, env=env)
    http_opener = opener or urllib.request.build_opener(_NoRedirectHandler)
    req = urllib.request.Request(clean_url, headers={'User-Agent': 'alter3d-odoo/19.0'}, method='GET')
    with http_opener.open(req, timeout=5) as resp:
        final_url = getattr(resp, 'geturl', lambda: clean_url)()
        if final_url and final_url != clean_url:
            validate_wa_avatar_url(final_url, env=env)
        fetched = resp.read(MAX_AVATAR_BYTES + 1)
    if not fetched or len(fetched) > MAX_AVATAR_BYTES:
        raise ValidationError(_tr('WhatsApp avatar payload is empty or exceeds 2 MB cap.'))
    det_mime, ext = detect_safe_wa_avatar_image(fetched)
    if not det_mime:
        raise ValidationError(_tr('WhatsApp avatar payload is not a valid JPEG, PNG, or WebP image.'))
    return fetched, det_mime, ext


class Alter3dWhatsappContact(models.Model):
    """Company-scoped Evolution API synced WhatsApp contact directory (pushName, phone, LID, avatar)."""

    _name = 'alter3d.whatsapp.contact'
    _description = 'ALTER3D Synced WhatsApp Contact'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
    ]
    _check_company_auto = True
    _order = 'last_synced_at desc, id desc'

    name = fields.Char(
        string='Contact Label',
        compute='_compute_contact_label',
        store=True,
    )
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
        check_company=True,
        index=True,
        ondelete='set null',
    )
    remote_jid = fields.Char(
        string='WhatsApp Remote JID',
        required=True,
        index=True,
        copy=False,
    )
    normalized_phone = fields.Char(
        string='Normalized Phone',
        index=True,
        copy=False,
    )
    phone_masked = fields.Char(
        string='Phone (Masked)',
        compute='_compute_phone_masked',
    )
    lid_id = fields.Char(
        string='WhatsApp LID',
        index=True,
        copy=False,
    )
    lid_verified_by_sync = fields.Boolean(
        string='LID Confirmed by Evolution Sync',
        default=False,
        readonly=True,
        copy=False,
    )
    is_synthetic = fields.Boolean(
        string='Synthetic Demo Contact',
        default=False,
        readonly=True,
        copy=False,
    )
    push_name = fields.Char(
        string='WhatsApp Push Name',
        copy=False,
    )
    profile_pic_url = fields.Char(
        string='Profile Picture URL',
        copy=False,
    )
    avatar_attachment_id = fields.Many2one(
        'ir.attachment',
        string='Cached Private Avatar',
        check_company=True,
        ondelete='set null',
        readonly=True,
        copy=False,
    )
    last_synced_at = fields.Datetime(
        string='Last Synced At',
        readonly=True,
        copy=False,
    )

    _company_remote_jid_uniq = models.Constraint(
        'unique(company_id, remote_jid)',
        'WhatsApp remote_jid must be unique per company.',
    )

    def init(self):
        super().init()
        # N5: Enforce per-company unique non-empty lid_id (clean any legacy duplicates before indexing)
        self.env.cr.execute("""
            UPDATE alter3d_whatsapp_contact c
               SET lid_id = NULL, lid_verified_by_sync = FALSE
             WHERE c.lid_id IS NOT NULL
               AND c.lid_id != ''
               AND c.id NOT IN (
                   SELECT MAX(id)
                     FROM alter3d_whatsapp_contact
                    WHERE lid_id IS NOT NULL AND lid_id != ''
                    GROUP BY company_id, lid_id
               )
        """)
        if self.env.cr.rowcount:
            _logger.info(
                'Cleared %d duplicate WhatsApp contact LID(s) before unique index check.',
                self.env.cr.rowcount,
            )
        self.env.cr.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS alter3d_whatsapp_contact_company_lid_uniq
                ON alter3d_whatsapp_contact (company_id, lid_id)
             WHERE lid_id IS NOT NULL AND lid_id != ''
        """)

    @api.depends('push_name', 'normalized_phone', 'lid_id', 'remote_jid')
    def _compute_contact_label(self):
        for rec in self:
            pname = sanitize_whatsapp_text((rec.push_name or '').strip())
            if pname and not _WA_PLACEHOLDER_NAME_RE.match(pname):
                rec.name = pname
                continue
            pdisp = format_wa_phone_display(rec.normalized_phone or '')
            if pdisp and pdisp != 'Unknown number':
                rec.name = pdisp
                continue
            rec.name = 'Nouveau client WhatsApp (Fiche en attente)'

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None, *, active_test=True, bypass_access=False):
        if not bypass_access and not self.env.su:
            Sess = self.env['alter3d.whatsapp.session']
            if not Sess._is_primary_owner_user(None, user=self.env.user):
                domain = [
                    '|',
                    ('session_id', '=', False),
                    ('session_id.visibility_mode', '!=', 'private_primary_owner'),
                ] + list(domain or [])
        return super()._search(
            domain, offset=offset, limit=limit, order=order, active_test=active_test, bypass_access=bypass_access
        )

    def _check_access(self, operation):
        """SEC-H1: Line 1 privacy also covers contact avatars served through /web/image and ir.binary."""
        res = super()._check_access(operation)
        return self.env['alter3d.whatsapp.session']._wa_private_line_access(self, res)

    def _compute_phone_masked(self):
        for rec in self:
            raw = rec.sudo().normalized_phone or (f"lid:{rec.sudo().lid_id}" if rec.sudo().lid_id else '')
            rec.phone_masked = mask_wa_phone(raw)

    @api.model
    @api.private
    def _assert_contact_write_caller(self, company_id):
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        self.env['alter3d.whatsapp.message']._assert_wa_action_caller(
            company_id,
            (
                'alter3d_security.group_alter3d_owner',
                'alter3d_security.group_alter3d_manager',
                'alter3d_security.group_alter3d_sales',
            ),
        )
        return True

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not self.env.su and ('avatar_attachment_id' in vals or 'lid_verified_by_sync' in vals or 'is_synthetic' in vals):
                raise AccessError(_('Cached contact avatar and sync verification fields can only be assigned internally.'))
            cid = int(vals.get('company_id') or self.env.company.id)
            self._assert_contact_write_caller(cid)
            rjid = str(vals.get('remote_jid') or '').strip().lower()
            if not rjid:
                raise ValidationError(_('WhatsApp contact requires a non-empty remote_jid.'))
            vals['remote_jid'] = rjid
            if vals.get('normalized_phone'):
                vals['normalized_phone'] = normalize_wa_phone(vals['normalized_phone']) or False
            if vals.get('lid_id'):
                vals['lid_id'] = str(vals['lid_id']).split('@')[0].split(':')[0].strip() or False
            if vals.get('push_name'):
                vals['push_name'] = sanitize_whatsapp_text(str(vals['push_name']).strip())[:160] or False
            if vals.get('profile_pic_url'):
                clean_pic, _host = validate_wa_avatar_url(vals['profile_pic_url'])
                vals['profile_pic_url'] = clean_pic
            elif 'profile_pic_url' in vals:
                vals['profile_pic_url'] = False
        return super().create(vals_list)

    def write(self, vals):
        wvals = dict(vals)
        if not self.env.su and ('avatar_attachment_id' in wvals or 'lid_verified_by_sync' in wvals or 'is_synthetic' in wvals):
            raise AccessError(_('Cached contact avatar and sync verification fields can only be assigned internally.'))
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            if 'company_id' in wvals:
                raise AccessError(_('WhatsApp contact company cannot be reassigned.'))
            for rec in self:
                self._assert_contact_write_caller(rec.company_id.id)
        if 'remote_jid' in wvals:
            rjid = str(wvals['remote_jid'] or '').strip().lower()
            if not rjid:
                raise ValidationError(_('WhatsApp contact requires a non-empty remote_jid.'))
            wvals['remote_jid'] = rjid
        if 'normalized_phone' in wvals:
            wvals['normalized_phone'] = normalize_wa_phone(wvals['normalized_phone'] or '') or False
        if 'lid_id' in wvals:
            wvals['lid_id'] = str(wvals['lid_id'] or '').split('@')[0].split(':')[0].strip() or False
        # RC6-F2: Any non-su edit to identity fields invalidates Evolution sync verification
        if not self.env.su and any(k in wvals for k in ('remote_jid', 'normalized_phone', 'lid_id')):
            wvals['lid_verified_by_sync'] = False
        if 'push_name' in wvals:
            wvals['push_name'] = sanitize_whatsapp_text(str(wvals['push_name'] or '').strip())[:160] or False
        if 'profile_pic_url' in wvals:
            if wvals['profile_pic_url']:
                clean_pic, _host = validate_wa_avatar_url(wvals['profile_pic_url'])
                wvals['profile_pic_url'] = clean_pic
            else:
                wvals['profile_pic_url'] = False
        return super().write(wvals)

    @api.private
    def _fetch_and_cache_avatar_internal(self):
        """Server-only (@api.private) sync helper downloading & caching contact avatars with strict SSRF protection."""
        if odoo.tools.config.get('test_enable'):
            return 0
        cached_count = 0
        for rec in self.sudo():
            existing_att = rec.avatar_attachment_id
            if (
                existing_att
                and existing_att.exists()
                and not existing_att.public
                and existing_att.company_id.id == rec.company_id.id
                and existing_att.res_model == 'alter3d.whatsapp.contact'
                and existing_att.res_id == rec.id
            ):
                continue
            pic_url = (rec.profile_pic_url or '').strip()
            if not pic_url:
                continue
            try:
                fetched, det_mime, ext = download_safe_wa_avatar_bytes(pic_url, check_test_enable=True)
                if not fetched:
                    continue
                with self.env.cr.savepoint():
                    cached_att = self.env['ir.attachment'].sudo().create({
                        'name': f'wa_avatar_{rec.id}{ext}',
                        'type': 'binary',
                        'datas': base64.b64encode(fetched),
                        'mimetype': det_mime,
                        'res_model': 'alter3d.whatsapp.contact',
                        'res_id': rec.id,
                        'company_id': rec.company_id.id,
                        'public': False,
                        'access_token': False,
                    })
                    super(Alter3dWhatsappContact, rec).write({'avatar_attachment_id': cached_att.id})
                cached_count += 1
            except (urllib.error.URLError, TimeoutError, OSError, ValidationError, AccessError):
                continue
        return cached_count

    def unlink(self):
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            for rec in self:
                self.env['alter3d.security.settings']._assert_operational_owner(rec.company_id)
        return super().unlink()
