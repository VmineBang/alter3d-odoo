import base64
import io
import re

from PIL import Image, UnidentifiedImageError

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


MAX_PROFILE_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_PROFILE_IMAGE_PIXELS = 36_000_000
MAX_DISPLAY_NAME_LEN = 80

_DATA_URI_RE = re.compile(r'^data:([^;,]+);base64,(.*)$', re.IGNORECASE | re.DOTALL)
_ALLOWED_IMAGE_MIMES = frozenset({'image/png', 'image/jpeg', 'image/webp'})
_ALLOWED_PIL_FORMATS = {
    'PNG': 'image/png',
    'JPEG': 'image/jpeg',
    'WEBP': 'image/webp',
}


def _detect_magic_mime(raw_bytes):
    """Detect PNG, JPEG, or WebP strictly from leading magic bytes (blocks SVG/HTML polyglots)."""
    if not raw_bytes:
        return None
    if raw_bytes.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if raw_bytes.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if len(raw_bytes) >= 12 and raw_bytes[:4] == b'RIFF' and raw_bytes[8:12] == b'WEBP':
        return 'image/webp'
    return None


class ResUsersAlter3dProfile(models.Model):
    """Self-only user profile & shell notifications endpoints (zero admin escalation)."""

    _inherit = 'res.users'

    @api.model
    @api.private
    def _alter3d_assert_self_internal_user(self):
        """Return self.env.user strictly as an active internal user; refuse public/portal/unauthenticated."""
        user = self.env.user
        if not user or not user.exists() or not user.active or user._is_public():
            raise AccessError(_('Active user session required.'))
        if user.share:
            raise AccessError(_('Portal or shared accounts cannot modify internal ERP profiles.'))
        return self.env['res.users'].sudo().browse(int(self.env.uid))

    @api.model
    @api.private
    def _alter3d_validate_profile_image(self, image_base64):
        """Validate base64 profile photo: PNG/JPEG/WebP magic bytes + PIL decode check + <= 5 MB."""
        if not isinstance(image_base64, str):
            raise ValidationError(_('Invalid image payload.'))
        raw_str = image_base64.strip()
        if not raw_str:
            return False

        declared_mime = None
        match = _DATA_URI_RE.match(raw_str)
        if match:
            declared_mime = match.group(1).strip().lower()
            if declared_mime not in _ALLOWED_IMAGE_MIMES:
                raise ValidationError(_('Use a PNG, JPEG, or WebP image under 5 MB.'))
            raw_str = match.group(2).strip()

        max_b64_chars = ((MAX_PROFILE_IMAGE_BYTES * 4) // 3) + 128
        compact_b64 = re.sub(r'\s+', '', raw_str)
        if len(compact_b64) > max_b64_chars:
            raise ValidationError(_('Profile photo must be 5 MB or smaller.'))

        try:
            raw_bytes = base64.b64decode(compact_b64, validate=True)
        except Exception:
            raise ValidationError(_('Invalid base64 image data.')) from None

        if not raw_bytes or len(raw_bytes) > MAX_PROFILE_IMAGE_BYTES:
            raise ValidationError(_('Profile photo must be 5 MB or smaller.'))

        magic_mime = _detect_magic_mime(raw_bytes)
        if magic_mime not in _ALLOWED_IMAGE_MIMES:
            raise ValidationError(_('Use a PNG, JPEG, or WebP image under 5 MB.'))
        if declared_mime and declared_mime != magic_mime:
            raise ValidationError(_('Image header does not match file format.'))

        try:
            with Image.open(io.BytesIO(raw_bytes)) as img:
                fmt = (img.format or '').upper()
                width, height = img.size
                if fmt not in _ALLOWED_PIL_FORMATS or _ALLOWED_PIL_FORMATS[fmt] != magic_mime:
                    raise ValidationError(_('Use a PNG, JPEG, or WebP image under 5 MB.'))
                if width <= 0 or height <= 0 or (width * height) > MAX_PROFILE_IMAGE_PIXELS:
                    raise ValidationError(_('Image dimensions exceed safe limits.'))
                img.verify()
        except ValidationError:
            raise
        except (UnidentifiedImageError, OSError, ValueError):
            raise ValidationError(_('Corrupted or unsupported image file.')) from None

        return base64.b64encode(raw_bytes)

    @api.model
    @api.private
    def _alter3d_serialize_self_profile(self, self_user):
        write_dt = self_user.write_date or self_user.partner_id.write_date or fields.Datetime.now()
        stamp = write_dt.strftime('%Y%m%d%H%M%S%f') if hasattr(write_dt, 'strftime') else '1'
        img_128 = self_user.image_128
        img_data_url = ''
        if img_128:
            b64_txt = img_128.decode('ascii') if isinstance(img_128, bytes) else str(img_128)
            try:
                head_bytes = base64.b64decode(b64_txt[:64] + '===')
            except Exception:
                head_bytes = b''
            mime = _detect_magic_mime(head_bytes)
            if mime:
                img_data_url = f'data:{mime};base64,{b64_txt}'

        company = self.env.company
        allowed_companies = [
            {'id': co.id, 'name': co.name}
            for co in self_user.company_ids
            if co.active
        ]
        if not allowed_companies and company:
            allowed_companies = [{'id': company.id, 'name': company.name}]

        return {
            'user_id': self_user.id,
            'partner_id': self_user.partner_id.id,
            'display_name': self_user.name or '',
            'login': self_user.login or '',
            'email': self_user.email or '',
            'company_id': company.id if company else 0,
            'company_name': company.name if company else '',
            'allowed_companies': allowed_companies,
            'has_custom_image': bool(img_data_url),
            'image_data_url': img_data_url,
            'avatar_url': f'/web/image/res.users/{self_user.id}/avatar_128?unique={stamp}',
        }

    @api.model
    def alter3d_get_my_profile(self):
        """Return the logged-in user's display name, avatar URL, and allowed companies."""
        self_user = self._alter3d_assert_self_internal_user()
        return self._alter3d_serialize_self_profile(self_user)

    @api.model
    def alter3d_update_my_profile(self, display_name=None, image_base64=None):
        """Update ONLY self.env.user's display name and/or avatar photo (PNG/JPEG/WebP <= 5 MB)."""
        self_user = self._alter3d_assert_self_internal_user()
        if self_user.id != self.env.uid:
            raise AccessError(_('Cannot modify another user profile.'))

        updates = {}
        if display_name is not None and display_name is not False:
            clean_name = re.sub(r'[\r\n\t]+', ' ', str(display_name)).strip()
            clean_name = re.sub(r'\s{2,}', ' ', clean_name)
            if not clean_name:
                raise ValidationError(_('Display name cannot be empty.'))
            if len(clean_name) > MAX_DISPLAY_NAME_LEN:
                raise ValidationError(_('Display name must be 80 characters or fewer.'))
            updates['name'] = clean_name

        if image_base64 is False or image_base64 == '':
            updates['image_1920'] = False
        elif image_base64 is not None:
            validated_b64 = self._alter3d_validate_profile_image(image_base64)
            updates['image_1920'] = validated_b64

        if set(updates.keys()) - {'name', 'image_1920'}:
            raise AccessError(_('Only display name and profile photo can be updated here.'))

        if updates:
            with self.env.cr.savepoint():
                self_user.write(updates)
                self_user.flush_recordset(['name', 'image_1920', 'image_128'])

        return self._alter3d_serialize_self_profile(self_user)

    @api.model
    def alter3d_get_my_notifications(self):
        """Return real pending activities and ERP alerts strictly visible to self.env.user."""
        self._alter3d_assert_self_internal_user()
        user = self.env.user
        cid = self.env.company.id
        today = fields.Date.context_today(self)
        items = []
        unread_count = 0

        if 'alter3d.owner.alert' in self.env and user.has_group('alter3d_security.group_alter3d_owner'):
            try:
                alerts = self.env['alter3d.owner.alert'].with_company(cid).search([
                    ('company_id', '=', cid),
                    ('state', '=', 'draft'),
                ], order='id desc', limit=8)
                for al in alerts:
                    try:
                        ts_dt = al.create_date
                        time_lbl = fields.Datetime.context_timestamp(self, ts_dt).strftime('%H:%M') if ts_dt else ''
                        items.append({
                            'uid': f'alert:{al.id}',
                            'kind': 'owner_alert',
                            'title': al.record_ref or al.name,
                            'summary': al.summary or '',
                            'time_label': time_lbl,
                            'tone': 'danger' if al.severity == 'critical' else 'warning',
                            'res_model': 'alter3d.owner.alert',
                            'res_id': al.id,
                        })
                        unread_count += 1
                    except AccessError:
                        continue
            except AccessError:
                pass

        if 'mail.activity' in self.env:
            try:
                acts = self.env['mail.activity'].search([
                    ('user_id', '=', self.env.uid),
                ], order='date_deadline asc, id desc', limit=12)
                for act in acts:
                    try:
                        is_due = bool(act.date_deadline and act.date_deadline <= today)
                        deadline_str = str(act.date_deadline or '')
                        type_name = act.activity_type_id.name if act.activity_type_id else _('Activity')
                        items.append({
                            'uid': f'act:{act.id}',
                            'kind': 'activity',
                            'title': act.res_name or type_name,
                            'summary': act.summary or type_name,
                            'time_label': deadline_str,
                            'tone': 'danger' if (act.date_deadline and act.date_deadline < today) else (
                                'warning' if is_due else 'neutral'
                            ),
                            'res_model': act.res_model or '',
                            'res_id': act.res_id or 0,
                        })
                        if is_due:
                            unread_count += 1
                    except AccessError:
                        continue
            except AccessError:
                pass

        if 'mail.notification' in self.env and user.partner_id:
            try:
                notifs = self.env['mail.notification'].search([
                    ('res_partner_id', '=', user.partner_id.id),
                    ('is_read', '=', False),
                ], order='id desc', limit=10)
                for nf in notifs:
                    try:
                        msg = nf.mail_message_id
                        if not msg or msg.model == 'discuss.channel':
                            continue
                        ts_dt = msg.date or msg.create_date
                        time_lbl = fields.Datetime.context_timestamp(self, ts_dt).strftime('%H:%M') if ts_dt else ''
                        raw_preview = re.sub(r'<[^>]+>', ' ', msg.body or '').strip()
                        raw_preview = re.sub(r'\s+', ' ', raw_preview)[:100]
                        items.append({
                            'uid': f'notif:{nf.id}',
                            'kind': 'notification',
                            'notification_id': nf.id,
                            'title': msg.record_name or msg.subject or _('Notification'),
                            'summary': raw_preview,
                            'time_label': time_lbl,
                            'tone': 'info',
                            'res_model': msg.model or '',
                            'res_id': msg.res_id or 0,
                        })
                        unread_count += 1
                    except AccessError:
                        continue
            except AccessError:
                pass

        return {
            'unread_count': unread_count,
            'items': items[:16],
        }

    @api.model
    def alter3d_mark_notifications_read(self):
        """Mark unread non-channel mail.notification rows for self.env.user.partner_id as read."""
        self._alter3d_assert_self_internal_user()
        partner = self.env.user.partner_id
        marked = 0
        if 'mail.notification' in self.env and partner:
            try:
                notifs = self.env['mail.notification'].search([
                    ('res_partner_id', '=', partner.id),
                    ('is_read', '=', False),
                ], limit=50)
                if notifs:
                    notifs.write({'is_read': True})
                    marked = len(notifs)
            except AccessError:
                marked = 0
        res = self.alter3d_get_my_notifications()
        res['marked_count'] = marked
        return res
