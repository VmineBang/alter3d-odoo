import base64
import re

from odoo import http
from odoo.exceptions import AccessError, ValidationError
from odoo.http import Response, request

from ..models.whatsapp_contact import detect_safe_wa_avatar_image
from ..models.whatsapp_template_message import (
    SAFE_WA_MEDIA_MIMES,
    normalize_wa_media_mime,
    sanitize_wa_media_filename,
    validate_wa_media_bytes,
)

ALLOWED_WA_MEDIA_GROUPS = (
    'alter3d_security.group_alter3d_owner',
    'alter3d_security.group_alter3d_manager',
    'alter3d_security.group_alter3d_sales',
    'alter3d_security.group_alter3d_shipping',
)

INLINE_SAFE_MIMES = frozenset({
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
})

_RANGE_RE = re.compile(r'^bytes=(\d*)-(\d*)$')


def _build_media_security_headers(content_type, disp_type, safe_filename, content_length, extra_headers=None):
    headers = [
        ('Content-Type', content_type),
        ('Content-Length', str(content_length)),
        ('Accept-Ranges', 'bytes'),
        ('X-Content-Type-Options', 'nosniff'),
        ('Content-Security-Policy', "default-src 'none'; media-src 'self'; img-src 'self'"),
        ('Cache-Control', 'private, max-age=3600'),
        ('Content-Disposition', f'{disp_type}; filename="{safe_filename}"'),
    ]
    if extra_headers:
        headers.extend(extra_headers)
    return headers


def _stream_bytes_with_range(raw_bytes, content_type, disp_type, safe_filename):
    total_len = len(raw_bytes)
    range_hdr = (request.httprequest.headers.get('Range') or '').strip()
    if range_hdr and total_len > 0:
        m = _RANGE_RE.match(range_hdr)
        if m:
            start_s, end_s = m.group(1), m.group(2)
            try:
                if start_s == '' and end_s != '':
                    suffix = int(end_s)
                    start = max(0, total_len - suffix)
                    end = total_len - 1
                else:
                    start = int(start_s or 0)
                    end = int(end_s) if end_s != '' else (total_len - 1)
                if 0 <= start <= end < total_len:
                    chunk = raw_bytes[start:end + 1]
                    headers = _build_media_security_headers(
                        content_type=content_type,
                        disp_type=disp_type,
                        safe_filename=safe_filename,
                        content_length=len(chunk),
                        extra_headers=[('Content-Range', f'bytes {start}-{end}/{total_len}')],
                    )
                    return Response(chunk, status=206, headers=headers, direct_passthrough=True)
                return Response(
                    b'',
                    status=416,
                    headers=[('Content-Range', f'bytes */{total_len}'), ('X-Content-Type-Options', 'nosniff')],
                )
            except ValueError:
                pass

    headers = _build_media_security_headers(
        content_type=content_type,
        disp_type=disp_type,
        safe_filename=safe_filename,
        content_length=total_len,
    )
    return Response(raw_bytes, status=200, headers=headers, direct_passthrough=True)


class Alter3dWhatsappMediaController(http.Controller):
    """Company-isolated, RBAC-guarded private media & contact-avatar streaming endpoints."""

    @http.route(
        '/alter3d/whatsapp/media/<int:message_id>',
        type='http',
        auth='user',
        methods=['GET'],
        readonly=True,
    )
    def stream_whatsapp_media(self, message_id, download=None, **kwargs):
        MsgModel = request.env['alter3d.whatsapp.message']
        msg_sudo = MsgModel.sudo().browse(int(message_id or 0))
        if not msg_sudo.exists():
            return Response('Not Found', status=404, content_type='text/plain')

        msg_co_id = msg_sudo.company_id.id
        try:
            MsgModel._assert_wa_action_caller(msg_co_id, ALLOWED_WA_MEDIA_GROUPS)
            if request.env.company.id != msg_co_id:
                raise AccessError('Active company mismatch.')
            request.env['alter3d.whatsapp.session']._assert_session_visible_to_user(msg_sudo.session_id)
            MsgModel.with_company(msg_co_id).browse(msg_sudo.id).check_access('read')
        except AccessError:
            return Response('Forbidden', status=403, content_type='text/plain')

        att = msg_sudo.document_attachment_id
        if not att or not att.exists():
            return Response('Not Found', status=404, content_type='text/plain')
        if att.public or att.access_token or not att.company_id or att.company_id.id != msg_co_id:
            return Response('Forbidden', status=403, content_type='text/plain')

        if not att.res_id:
            return Response('Forbidden', status=403, content_type='text/plain')
        if att.res_model == 'alter3d.whatsapp.message':
            if att.res_id != msg_sudo.id:
                return Response('Forbidden', status=403, content_type='text/plain')
        elif att.res_model == 'sale.order':
            so_rec = msg_sudo.sale_order_id
            if not so_rec or att.res_id != so_rec.id:
                return Response('Forbidden', status=403, content_type='text/plain')
            if msg_sudo.partner_id and so_rec.partner_id.commercial_partner_id.id != msg_sudo.partner_id.commercial_partner_id.id:
                return Response('Forbidden', status=403, content_type='text/plain')
            try:
                request.env['ir.attachment'].with_company(msg_co_id).browse(att.id).check_access('read')
            except AccessError:
                return Response('Forbidden', status=403, content_type='text/plain')
        elif att.res_model == 'alter3d.shipment':
            shp_rec = msg_sudo.shipment_id
            if not shp_rec or att.res_id != shp_rec.id:
                return Response('Forbidden', status=403, content_type='text/plain')
            if (
                msg_sudo.partner_id
                and shp_rec.partner_id
                and shp_rec.partner_id.commercial_partner_id.id != msg_sudo.partner_id.commercial_partner_id.id
            ):
                return Response('Forbidden', status=403, content_type='text/plain')
            try:
                request.env['ir.attachment'].with_company(msg_co_id).browse(att.id).check_access('read')
            except AccessError:
                return Response('Forbidden', status=403, content_type='text/plain')
        else:
            return Response('Forbidden', status=403, content_type='text/plain')

        raw_fname = msg_sudo.media_filename or att.name or f'whatsapp_media_{msg_sudo.id}'
        clean_mime = normalize_wa_media_mime(msg_sudo.media_mimetype or att.mimetype or '', filename=raw_fname)
        if clean_mime not in SAFE_WA_MEDIA_MIMES:
            clean_mime = 'application/octet-stream'

        safe_fname = sanitize_wa_media_filename(raw_fname, fallback_ext='.bin')
        try:
            att_b64 = re.sub(r'\s+', '', att.datas.decode('ascii', errors='strict') if isinstance(att.datas, bytes) else str(att.datas or ''))
            raw_bytes = base64.b64decode(att_b64, validate=True) if att_b64 else b''
        except Exception:
            return Response('Not Found', status=404, content_type='text/plain')
        if not raw_bytes:
            return Response('Not Found', status=404, content_type='text/plain')

        try:
            _bytes, validated_mime, safe_fname, _kind = validate_wa_media_bytes(
                request.env,
                raw_bytes,
                declared_mime=clean_mime,
                declared_filename=safe_fname,
            )
            clean_mime = validated_mime
        except ValidationError:
            return Response('Forbidden', status=403, content_type='text/plain')

        force_dl = str(download or '').strip().lower() in ('1', 'true', 'yes')
        disp_type = 'inline' if (not force_dl and clean_mime in INLINE_SAFE_MIMES) else 'attachment'
        return _stream_bytes_with_range(
            raw_bytes=raw_bytes,
            content_type=clean_mime,
            disp_type=disp_type,
            safe_filename=safe_fname,
        )

    @http.route(
        '/alter3d/whatsapp/contact-avatar/<int:contact_id>',
        type='http',
        auth='user',
        methods=['GET'],
        readonly=True,
    )
    def stream_whatsapp_contact_avatar(self, contact_id, **kwargs):
        if 'alter3d.whatsapp.contact' not in request.env:
            return Response('Not Found', status=404, content_type='text/plain')

        MsgModel = request.env['alter3d.whatsapp.message']
        ContactModel = request.env['alter3d.whatsapp.contact']
        ct_sudo = ContactModel.sudo().browse(int(contact_id or 0))
        if not ct_sudo.exists():
            return Response('Not Found', status=404, content_type='text/plain')

        ct_co_id = ct_sudo.company_id.id
        try:
            MsgModel._assert_wa_action_caller(ct_co_id, ALLOWED_WA_MEDIA_GROUPS)
            if request.env.company.id != ct_co_id:
                raise AccessError('Active company mismatch.')
            ContactModel.with_company(ct_co_id).browse(ct_sudo.id).check_access('read')
        except AccessError:
            return Response('Forbidden', status=403, content_type='text/plain')

        att = ct_sudo.avatar_attachment_id
        if not att or not att.exists():
            return Response('Not Found', status=404, content_type='text/plain')
        if (
            att.public
            or att.access_token
            or not att.company_id
            or att.company_id.id != ct_co_id
            or att.res_model != 'alter3d.whatsapp.contact'
            or att.res_id != ct_sudo.id
        ):
            return Response('Forbidden', status=403, content_type='text/plain')

        try:
            att_b64 = re.sub(r'\s+', '', att.datas.decode('ascii', errors='strict') if isinstance(att.datas, bytes) else str(att.datas or ''))
            img_bytes = base64.b64decode(att_b64, validate=True) if att_b64 else b''
        except Exception:
            img_bytes = b''
        if not img_bytes:
            return Response('Not Found', status=404, content_type='text/plain')

        det_mime, det_ext = detect_safe_wa_avatar_image(img_bytes)
        if not det_mime:
            return Response('Forbidden', status=403, content_type='text/plain')

        return _stream_bytes_with_range(
            raw_bytes=img_bytes,
            content_type=det_mime,
            disp_type='inline',
            safe_filename=f'wa_contact_{ct_sudo.id}{det_ext}',
        )
