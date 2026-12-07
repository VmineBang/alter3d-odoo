from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import base64
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

import psycopg2

import odoo
from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.service.model import PG_CONCURRENCY_ERRORS_TO_RETRY
from odoo.tools.sql import table_exists

from odoo.addons.alter3d_security.models.alter3d_security_settings import _WORKFLOW_TOKEN

_logger = logging.getLogger(__name__)


_WA_SECRET_TOKEN = object()
_WA_SESSION_TOKEN = object()
_WA_CONSENT_TOKEN = object()
_WA_SYNC_ADVISORY_LOCK_NS = 938471
_WA_MEDIA_COOLDOWN_LOCK = threading.Lock()
_WA_MEDIA_BACKFILL_COOLDOWN = {}
_WA_EVO_WEBHOOK_EVENTS = (
    'MESSAGES_UPSERT',
    'SEND_MESSAGE',
    'CONNECTION_UPDATE',
    'CONTACTS_UPSERT',
    'CONTACTS_UPDATE',
    'CHATS_UPSERT',
    'CHATS_UPDATE',
)


@contextmanager
def _wa_re_opt_in_scope(cr):
    """Server-only cursor scope permitting audited customer re-opt-in after STOP (P-1 / R-21)."""
    prev_depth = getattr(cr, '_alter3d_wa_reoptin_depth', 0)
    prev_token = getattr(cr, '_alter3d_wa_reoptin_token', None)
    cr._alter3d_wa_reoptin_depth = prev_depth + 1
    cr._alter3d_wa_reoptin_token = _WA_CONSENT_TOKEN
    try:
        yield
    finally:
        cr._alter3d_wa_reoptin_depth = prev_depth
        cr._alter3d_wa_reoptin_token = prev_token


def _in_wa_re_opt_in_scope(env):
    return (
        getattr(env.cr, '_alter3d_wa_reoptin_depth', 0) > 0
        and getattr(env.cr, '_alter3d_wa_reoptin_token', None) is _WA_CONSENT_TOKEN
    )

STOP_KEYWORDS = frozenset({
    'STOP',
    'ARRET',
    'ARRÊT',
    'UNSUBSCRIBE',
    'STOP PROMO',
    'حبس',
    'توقف',
})

_WA_INLINE_SECRET_RE = re.compile(
    r'(?i)(?:apikey|api[_-]?key|instance[_-]?token|webhook[_-]?secret|x-evolution-signature|bearer|secret|token|password)'
    r'(\s*[:=]\s*|\s+)([^\s,;\"\']+)'
)
_WA_PHONE_RE = re.compile(r'(?<!\d)(?:\+?213|00213|0)[567]\d{8}(?!\d)')


def mask_wa_secret(val):
    if not val or not isinstance(val, str) or not val.strip():
        return '[NOT CONFIGURED]'
    cleaned = val.strip()
    if len(cleaned) <= 8:
        return '••••••••'
    return f'••••••••{cleaned[-2:]}'


def mask_wa_phone(phone_str):
    if not phone_str or not isinstance(phone_str, str):
        return ''
    raw = phone_str.strip()
    if raw.lower().startswith('lid:'):
        lid_part = raw.split(':', 1)[1].strip()
        return f'lid:••••{lid_part[-4:]}' if len(lid_part) >= 4 else 'lid:••••'
    digits = re.sub(r'\D', '', raw)
    if len(digits) < 4:
        return '••••'
    return f'+213••••••{digits[-2:]}'


def format_wa_phone_display(phone_str):
    """Format WhatsApp phone cleanly for authorized staff (e.g. '07 70 04 31 33' or '+33612345678')."""
    if not phone_str or not isinstance(phone_str, str):
        return ''
    raw = phone_str.strip()
    if not raw or raw.lower().startswith('lid:'):
        return ''
    digits = re.sub(r'\D', '', raw)
    if not digits or set(digits) == {'0'}:
        return ''
    norm = normalize_wa_phone(raw)
    if not norm or set(norm) == {'0'}:
        return ''
    if len(norm) == 10 and norm.startswith('0'):
        return f'{norm[0:2]} {norm[2:4]} {norm[4:6]} {norm[6:8]} {norm[8:10]}'
    if digits.startswith('00') and len(digits) > 4:
        return f'+{digits[2:]}'
    if len(digits) >= 7:
        return f'+{digits}'
    return ''


def normalize_wa_phone(phone_str):
    """Normalize Algerian phone string into canonical 0XXXXXXXXX digits without echoing raw values."""
    if not phone_str or not isinstance(phone_str, str):
        return ''
    raw = phone_str.strip()
    if not raw or raw.lower().startswith('lid:'):
        return ''
    digits = re.sub(r'\D', '', raw)
    if not digits:
        return ''
    if digits.startswith('00213') and len(digits) >= 14:
        return '0' + digits[5:]
    if digits.startswith('213') and len(digits) == 12:
        return '0' + digits[3:]
    if len(digits) == 9 and digits[0] in ('5', '6', '7'):
        return '0' + digits
    return digits


def sanitize_whatsapp_text(text, extra_sentinels=()):
    """RC-4: Redact Evolution API keys, webhook secrets, and raw customer phones from errors & logs."""
    if not text or not isinstance(text, str):
        return text or ''
    cleaned = text
    for item in (extra_sentinels or ()):
        if item and isinstance(item, str) and len(item.strip()) >= 4:
            cleaned = cleaned.replace(item.strip(), '[REDACTED]')
    cleaned = _WA_INLINE_SECRET_RE.sub(r'\1[REDACTED_SECRET]', cleaned)
    cleaned = _WA_PHONE_RE.sub('[REDACTED_PHONE]', cleaned)
    return cleaned


class Alter3dWhatsappSession(models.Model):
    """P13-01 & R-21: Company-scoped Evolution API (Baileys) session & HMAC webhook guard."""

    _name = 'alter3d.whatsapp.session'
    _description = 'ALTER3D Evolution API WhatsApp Session'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'is_default desc, id asc'

    _SECRET_FIELDS = frozenset({
        'api_key_secret',
        'instance_token_secret',
        'webhook_hmac_secret',
    })
    _GUARDED_SESSION_FIELDS = frozenset({
        'session_state',
        'session_epoch',
        'quarantine_released_by',
        'quarantine_released_at',
    })

    name = fields.Char(string='Session Label', required=True, tracking=True)
    active = fields.Boolean(default=True, tracking=True)
    is_default = fields.Boolean(string='Default Company Session', default=True, tracking=True)
    line_slot = fields.Selection(
        selection=[
            ('line_1_owner', 'Line 1 — Co-Founder 1 (Primary)'),
            ('line_2_partner', 'Line 2 — Co-Founder 2 (Partner)'),
            ('extra', 'Additional Line'),
        ],
        string='Business Line Slot',
        required=True,
        default='line_1_owner',
        tracking=True,
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    provider_mode = fields.Selection(
        selection=[
            ('evolution_baileys', 'Evolution API (WhatsApp Web / Baileys)'),
        ],
        string='Provider Engine',
        required=True,
        default='evolution_baileys',
        readonly=True,
        help='OWNER-WHATSAPP-EVOLUTION: Meta Official Cloud API is explicitly rejected; Evolution Baileys is used.',
    )
    evolution_release_pin = fields.Char(string='Pinned Evolution Release', default='v2.3.7')
    instance_name = fields.Char(string='Evolution Instance Name', required=True, default='alter3d_sim_instance')
    api_base_url = fields.Char(string='Evolution Base URL', default='http://127.0.0.1:18089')
    visibility_mode = fields.Selection(
        selection=[
            ('shared_company', 'Partagée (Équipe / Associés)'),
            ('private_primary_owner', 'Privée (Amine uniquement)'),
        ],
        string='Visibilité de la ligne',
        required=True,
        default='shared_company',
        tracking=True,
    )
    auto_onboarding_enabled = fields.Boolean(
        string='Accueil client automatique (/bienvenue)',
        default=True,
        tracking=True,
    )

    transport_mode = fields.Selection(
        selection=[
            ('simulation', 'Dry-Run / Simulation (Zero Live Sends)'),
            ('live', 'Live Evolution API'),
        ],
        string='Transport Mode',
        required=True,
        default='simulation',
        tracking=True,
    )
    live_authorized = fields.Boolean(
        string='Owner Authorized Live Pairing',
        default=False,
        copy=False,
        groups='alter3d_security.group_alter3d_owner',
    )
    session_state = fields.Selection(
        selection=[
            ('disconnected', 'Disconnected'),
            ('qr_pending', 'QR Pairing Pending'),
            ('connected', 'Connected (Ready)'),
            ('quarantined_post_restore', 'Post-Restore Quarantine (Outbox Paused)'),
        ],
        string='Session State',
        required=True,
        default='connected',
        readonly=True,
        tracking=True,
    )
    session_epoch = fields.Integer(string='Session Epoch', default=1, readonly=True)
    quarantine_released_by = fields.Many2one('res.users', string='Quarantine Released By', readonly=True, copy=False)
    quarantine_released_at = fields.Datetime(string='Quarantine Released At', readonly=True, copy=False)

    # R-21 hard server lock: Promotions are strictly OFF!
    promotions_locked_off = fields.Boolean(
        string='Promotions Strictly OFF (R-21)',
        default=True,
        readonly=True,
        help='R-21: Promotional & broadcast messaging is permanently locked OFF to prevent WhatsApp bans.',
    )

    # Secrets: NEVER tracked in mail.message chatter, Owner-only, masked on RPC read!
    sender_phone = fields.Char(string='Sender Number', tracking=False, copy=False)
    sender_push_name = fields.Char(string='Connected WhatsApp Name', tracking=False, copy=False)
    sender_phone_masked = fields.Char(string='Sender Number (Masked)', compute='_compute_masked_fields')
    evo_read_receipts = fields.Boolean(string='Read Receipts', default=True)
    evo_always_online = fields.Boolean(string='Always Online', default=False)
    evo_reject_calls = fields.Boolean(string='Reject Incoming Calls', default=False)
    api_key_secret = fields.Char(
        string='Evolution Global/Instance API Key',
        tracking=False,
        copy=False,
        groups='alter3d_security.group_alter3d_owner',
    )
    instance_token_secret = fields.Char(
        string='Evolution Instance Token',
        tracking=False,
        copy=False,
        groups='alter3d_security.group_alter3d_owner',
    )
    webhook_hmac_secret = fields.Char(
        string='Webhook HMAC / Shared Secret',
        tracking=False,
        copy=False,
        groups='alter3d_security.group_alter3d_owner',
    )
    api_key_masked = fields.Char(string='API Key Status', compute='_compute_masked_fields')
    webhook_secret_masked = fields.Char(string='Webhook Secret Status', compute='_compute_masked_fields')

    _company_instance_uniq = models.Constraint(
        'unique(company_id, instance_name)',
        'Evolution instance name must be unique per company.',
    )

    @api.model
    @api.private
    def _can_manage_wa_secrets(self):
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        return bool(user and user.active and user.has_group('alter3d_security.group_alter3d_owner'))

    @api.model
    def _is_primary_owner_user(self, company_id=None, user=None):
        """True for superuser, the bound Primary Security Admin, or a Primary Owner group member.

        The bootstrap recovery admin never qualifies, even with base.group_system. Names and logins
        are never used to decide (SEC-L1).
        """
        target_user = user or self.env.user
        if (user is None and self.env.su) or not target_user or target_user.id == SUPERUSER_ID:
            return True
        target_sudo = target_user.sudo()
        if not target_sudo.active or target_sudo.share:
            return False
        settings_model = self.env['alter3d.security.settings'].sudo()
        settings = settings_model.get_settings()
        if settings._is_bootstrap_admin_record(target_sudo, bootstrap_login=settings.bootstrap_admin_login):
            return False
        holders = settings_model._active_primary_owner_holders()
        if holders:
            return target_sudo.id in holders.ids
        if settings.primary_security_admin_user_id:
            return target_sudo.id == settings.primary_security_admin_user_id.id
        cid = company_id.id if isinstance(company_id, models.BaseModel) else int(company_id or self.env.company.id)
        Users = self.env['res.users'].sudo()
        company_dom = [('active', '=', True), ('share', '=', False), ('company_ids', 'in', [cid])]
        # Legacy databases without a named holder yet: the single lowest-ID active Operational Owner.
        owner_grp = self.env.ref('alter3d_security.group_alter3d_owner')
        first_owner = Users.search(company_dom + [('group_ids', 'in', [owner_grp.id])], order='id asc', limit=1)
        return bool(first_owner) and target_sudo.id == first_owner.id

    @api.model
    @api.private
    def _wa_private_line_access(self, records, res):
        """Merge WA-LINE-PRIVACY-01 into an Odoo 19 `_check_access` result: None or (forbidden, error_fn)."""
        if not records or self.env.su or self.env.uid == SUPERUSER_ID:
            return res
        private = records.sudo().filtered(lambda r: r.session_id.visibility_mode == 'private_primary_owner')
        if not private or self._is_primary_owner_user(None, user=self.env.user):
            return res
        forbidden = records.browse(private.ids)
        if res:
            return res[0] | forbidden, res[1]
        return forbidden, lambda: AccessError(_('Accès refusé : cette ligne WhatsApp est privée (WA-LINE-PRIVACY-01).'))

    @api.model
    def _visible_session_ids_for_user(self, company_id, user=None):
        """Return active WhatsApp session IDs visible to `user` in `company_id` (WA-LINE-PRIVACY-01)."""
        cid = company_id.id if isinstance(company_id, models.BaseModel) else int(company_id or self.env.company.id)
        if not cid:
            return []
        dom = [('company_id', '=', cid), ('active', '=', True)]
        if not self._is_primary_owner_user(cid, user=user):
            dom.append(('visibility_mode', '=', 'shared_company'))
        return self.sudo().search(dom, order='is_default desc, id asc').ids

    @api.model
    @api.private
    def _assert_session_visible_to_user(self, session, user=None):
        if not session or (user is None and self.env.su):
            return True
        sess_sudo = session.sudo()
        if sess_sudo.visibility_mode == 'private_primary_owner':
            if not self._is_primary_owner_user(sess_sudo.company_id.id, user=user or self.env.user):
                raise AccessError(_('WA-LINE-PRIVACY-01: Cette ligne WhatsApp privée est réservée au propriétaire principal.'))
        return True

    def init(self):
        super().init()
        self._purge_empty_placeholder_photo_stubs()

    @api.model
    @api.private
    def _purge_empty_placeholder_photo_stubs(self, company_id=None):
        """Remove legacy Baileys placeholderMessage 'Photo' stubs that have zero attachment."""
        if 'alter3d.whatsapp.message' not in self.env or not table_exists(self.env.cr, 'alter3d_whatsapp_message'):
            return 0
        from .whatsapp_template_message import Alter3dWhatsappMessage
        dom = [
            ('document_attachment_id', '=', False),
            ('attachment_kind', '=', 'none'),
            ('rendered_body', 'in', ('Photo', '[Inbound Media/Event]')),
        ]
        if company_id:
            dom.append(('company_id', '=', int(company_id)))
        Message = self.env['alter3d.whatsapp.message'].sudo()
        stubs = Message.search(dom)
        cnt = len(stubs)
        if stubs:
            super(Alter3dWhatsappMessage, stubs).unlink()
        return cnt

    def _compute_masked_fields(self):
        for rec in self:
            rec_sudo = rec.sudo()
            rec.sender_phone_masked = mask_wa_phone(rec_sudo.sender_phone)
            rec.api_key_masked = mask_wa_secret(rec_sudo.api_key_secret)
            rec.webhook_secret_masked = mask_wa_secret(rec_sudo.webhook_hmac_secret)

    @api.model
    def _has_field_access(self, field, operation):
        if field.name in self._SECRET_FIELDS and not self._can_manage_wa_secrets():
            return False
        return super()._has_field_access(field, operation)

    @api.model
    def fields_get(self, allfields=None, attributes=None):
        res = super().fields_get(allfields=allfields, attributes=attributes)
        if not self._can_manage_wa_secrets():
            for sfield in self._SECRET_FIELDS:
                res.pop(sfield, None)
        return res

    def _read_format(self, fnames, load='_classic_read'):
        if not self.env.su:
            for rec in self.sudo():
                self._assert_session_visible_to_user(rec)
        if not self._can_manage_wa_secrets():
            if any(f in self._SECRET_FIELDS for f in (fnames or ())):
                raise AccessError(_('RC-4: Evolution API & webhook secrets are restricted strictly to Operational Owners.'))
        rows = super()._read_format(fnames, load=load)
        for row in rows:
            for sfield in self._SECRET_FIELDS:
                if sfield in row and row[sfield]:
                    row[sfield] = mask_wa_secret(row[sfield])
        return rows

    def read(self, fields=None, load='_classic_read'):
        if not self.env.su:
            for rec in self.sudo():
                self._assert_session_visible_to_user(rec)
        if not self._can_manage_wa_secrets():
            if fields is not None and any(f in self._SECRET_FIELDS for f in fields):
                raise AccessError(_('RC-4: Evolution API & webhook secrets are restricted strictly to Operational Owners.'))
            if fields is None:
                fields = [
                    fname for fname, fld in self._fields.items()
                    if fname not in self._SECRET_FIELDS and self._has_field_access(fld, 'read')
                ]
        rows = super().read(fields=fields, load=load)
        for row in rows:
            for sfield in self._SECRET_FIELDS:
                if sfield in row and row[sfield]:
                    row[sfield] = mask_wa_secret(row[sfield])
        return rows

    def export_data(self, fields_to_export):
        if not self.env.su:
            for spec in (fields_to_export or ()):
                root = self._extract_secret_root(str(spec).split('/', 1)[0])
                if root in self._SECRET_FIELDS:
                    raise AccessError(_('RC-4: Exporting Evolution API & webhook secret fields is forbidden.'))
        return super().export_data(fields_to_export)

    @api.model
    @api.private
    def _extract_secret_root(self, spec):
        if not spec or not isinstance(spec, str):
            return ''
        return spec.split(':', 1)[0].split('.', 1)[0].strip()

    @api.model
    @api.private
    def _check_domain_no_secrets(self, domain):
        if not domain or self.env.su:
            return
        if hasattr(domain, 'iter_conditions'):
            for cond in domain.iter_conditions():
                if self._extract_secret_root(getattr(cond, 'field_expr', '')) in self._SECRET_FIELDS:
                    raise AccessError(_('RC-4: Searching or filtering on Evolution secret fields is forbidden.'))
            return
        stack = list(domain) if isinstance(domain, (list, tuple)) else [domain]
        while stack:
            item = stack.pop()
            if hasattr(item, 'iter_conditions'):
                for cond in item.iter_conditions():
                    if self._extract_secret_root(getattr(cond, 'field_expr', '')) in self._SECRET_FIELDS:
                        raise AccessError(_('RC-4: Searching or filtering on Evolution secret fields is forbidden.'))
            elif isinstance(item, (list, tuple)):
                if len(item) >= 3 and isinstance(item[0], str):
                    if self._extract_secret_root(item[0]) in self._SECRET_FIELDS:
                        raise AccessError(_('RC-4: Searching or filtering on Evolution secret fields is forbidden.'))
                else:
                    stack.extend(item)

    @api.model
    @api.private
    def _check_order_no_secrets(self, order):
        if not order or self.env.su or not isinstance(order, str):
            return
        for part in order.split(','):
            col = self._extract_secret_root(part.strip().split(' ', 1)[0])
            if col in self._SECRET_FIELDS:
                raise AccessError(_('RC-4: Ordering by Evolution secret fields is forbidden.'))

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None, *, active_test=True, bypass_access=False):
        if not bypass_access and not self.env.su:
            self._check_domain_no_secrets(domain)
            self._check_order_no_secrets(order)
            if not self._is_primary_owner_user(None, user=self.env.user):
                domain = [('visibility_mode', '!=', 'private_primary_owner')] + list(domain or [])
        return super()._search(
            domain, offset=offset, limit=limit, order=order, active_test=active_test, bypass_access=bypass_access
        )

    @api.model
    @api.private
    def _check_group_specs_no_secrets(self, domain=(), groupby=(), aggregates=(), having=(), order=None):
        if self.env.su:
            return
        self._check_domain_no_secrets(domain)
        self._check_order_no_secrets(order)
        for spec in tuple(groupby or ()) + tuple(aggregates or ()):
            if self._extract_secret_root(spec) in self._SECRET_FIELDS:
                raise AccessError(_('RC-4: Grouping or aggregating Evolution secret fields is forbidden.'))
        if having:
            if hasattr(having, 'iter_conditions'):
                for cond in having.iter_conditions():
                    if self._extract_secret_root(getattr(cond, 'field_expr', '')) in self._SECRET_FIELDS:
                        raise AccessError(_('RC-4: Filtering aggregates on Evolution secret fields is forbidden.'))
            else:
                for hv in (having if isinstance(having, (list, tuple)) else [having]):
                    if isinstance(hv, (list, tuple)) and len(hv) >= 1 and isinstance(hv[0], str):
                        if self._extract_secret_root(hv[0]) in self._SECRET_FIELDS:
                            raise AccessError(_('RC-4: Filtering aggregates on Evolution secret fields is forbidden.'))

    @api.model
    def _read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        self._check_group_specs_no_secrets(
            domain=domain, groupby=groupby, aggregates=aggregates, having=having, order=order
        )
        return super()._read_group(
            domain, groupby=groupby, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.model
    def formatted_read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        self._check_group_specs_no_secrets(
            domain=domain, groupby=groupby, aggregates=aggregates, having=having, order=order
        )
        return super().formatted_read_group(
            domain, groupby=groupby, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.model
    def formatted_read_grouping_sets(
        self, domain, grouping_sets=(), aggregates=(), *, having=(), offset=0, limit=None, order=None
    ):
        flat_gb = [spec for gs in (grouping_sets or ()) for spec in gs]
        self._check_group_specs_no_secrets(
            domain=domain, groupby=flat_gb, aggregates=aggregates, having=having, order=order
        )
        return super().formatted_read_grouping_sets(
            domain, grouping_sets=grouping_sets, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.private
    def _get_raw_wa_secrets(self, _token=None):
        self.ensure_one()
        if _token is not _WA_SECRET_TOKEN:
            raise AccessError(_('Unauthorized WhatsApp secret read refused.'))
        self.sudo().flush_recordset(['api_key_secret', 'instance_token_secret', 'webhook_hmac_secret'])
        self.env.cr.execute(
            'SELECT api_key_secret, instance_token_secret, webhook_hmac_secret '
            'FROM alter3d_whatsapp_session WHERE id = %s',
            (self.id,),
        )
        row = self.env.cr.fetchone() or (None, None, None)
        return {
            'api_key': row[0] or '',
            'instance_token': row[1] or '',
            'webhook_secret': row[2] or '',
        }

    @api.private
    def _write_session_guarded(self, vals, _token=None):
        if _token is not _WA_SESSION_TOKEN:
            raise AccessError(_('Direct WhatsApp session state mutation refused (RC-2).'))
        return super(Alter3dWhatsappSession, self.sudo()).write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if 'promotions_locked_off' in vals and not vals['promotions_locked_off']:
                raise ValidationError(_(
                    'R-21: Promotional WhatsApp messages are strictly locked OFF and cannot be enabled.'
                ))
            if 'visibility_mode' not in vals and vals.get('line_slot') == 'line_1_owner':
                vals['visibility_mode'] = 'private_primary_owner'
            if not self.env.su and self.env.uid != SUPERUSER_ID:
                cid = vals.get('company_id') or self.env.company.id
                if vals.get('visibility_mode') == 'private_primary_owner' and not self._is_primary_owner_user(cid, user=self.env.user):
                    raise AccessError(_('WA-LINE-PRIVACY-01: Seul le propriétaire principal peut créer une ligne WhatsApp privée.'))
                if (self._SECRET_FIELDS & set(vals)) or vals.get('transport_mode') == 'live' or vals.get('live_authorized'):
                    self.env['alter3d.security.settings']._assert_operational_owner(cid)
                elif not (
                    self.env.user.has_group('alter3d_security.group_alter3d_owner')
                    or self.env.user.has_group('alter3d_security.group_alter3d_manager')
                ):
                    raise AccessError(_('Only Operational Owners or Managers may create WhatsApp sessions.'))
        with self.env.cr.savepoint():
            records = super().create(vals_list)
        return records

    def write(self, vals):
        if 'promotions_locked_off' in vals and not vals['promotions_locked_off']:
            raise ValidationError(_(
                'R-21: Promotional WhatsApp messages are strictly locked OFF and cannot be enabled.'
            ))
        if self._GUARDED_SESSION_FIELDS & set(vals):
            raise AccessError(_('Direct modification of WhatsApp session state is forbidden; use session actions.'))
        wvals = dict(vals)
        for sfield in self._SECRET_FIELDS:
            if sfield in wvals and isinstance(wvals[sfield], str) and wvals[sfield].startswith('••••'):
                wvals.pop(sfield)
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            touching_sec = bool((self._SECRET_FIELDS & set(wvals)) or 'transport_mode' in wvals or 'live_authorized' in wvals)
            for rec in self:
                self._assert_session_visible_to_user(rec)
                if 'visibility_mode' in wvals and not self._is_primary_owner_user(rec.company_id.id, user=self.env.user):
                    raise AccessError(_('WA-LINE-PRIVACY-01: Seul le propriétaire principal peut modifier la visibilité privée.'))
                if touching_sec:
                    self.env['alter3d.security.settings']._assert_operational_owner(rec.company_id)
                elif not (
                    self.env.user.has_group('alter3d_security.group_alter3d_owner')
                    or self.env.user.has_group('alter3d_security.group_alter3d_manager')
                ):
                    raise AccessError(_('Only Operational Owners or Managers may update WhatsApp sessions.'))
        with self.env.cr.savepoint():
            return super().write(wvals)

    @api.constrains('transport_mode', 'live_authorized')
    def _check_live_session_gate(self):
        for rec in self.sudo():
            if rec.transport_mode == 'live':
                secrets = rec._get_raw_wa_secrets(_token=_WA_SECRET_TOKEN)
                if not rec.live_authorized or not secrets['api_key'].strip():
                    raise ValidationError(_(
                        'P13-01: Live Evolution API mode requires Operational Owner authorization and API key.'
                    ))

    @api.model
    @api.private
    def _get_or_create_company_session(self, company, session_id=False, line_slot=False):
        co = company if isinstance(company, models.BaseModel) else self.env['res.company'].sudo().browse(int(company))
        is_primary = self.env.su or self._is_primary_owner_user(co.id, user=self.env.user)
        if session_id is not False and session_id is not None and int(session_id) != 0:
            explicit = self.sudo().browse(int(session_id))
            if not explicit.exists() or not explicit.active:
                raise ValidationError(_('Selected WhatsApp session is missing or inactive.'))
            if explicit.company_id.id != co.id:
                raise AccessError(_('Cross-company WhatsApp session selection is forbidden.'))
            if not is_primary:
                self._assert_session_visible_to_user(explicit)
            return explicit
        vis_dom = [] if is_primary else [('visibility_mode', '=', 'shared_company')]
        if line_slot:
            by_slot = self.sudo().search([
                ('company_id', '=', co.id),
                ('active', '=', True),
                ('line_slot', '=', line_slot),
            ] + vis_dom, order='is_default desc, id asc', limit=1)
            if by_slot:
                return by_slot
        sess = self.sudo().search(
            [('company_id', '=', co.id), ('active', '=', True)] + vis_dom,
            order='is_default desc, id asc',
            limit=1,
        )
        if not sess:
            has_any_co_sess = bool(self.sudo().search_count([('company_id', '=', co.id)]))
            slot_val = 'line_2_partner' if has_any_co_sess else 'line_1_owner'
            inst_suffix = f'_{slot_val}' if has_any_co_sess else ''
            sess = self.sudo().create({
                'name': f'{co.name} — {"Line 2 (Shared)" if has_any_co_sess else "Line 1 (Evolution)"}',
                'company_id': co.id,
                'line_slot': slot_val,
                'visibility_mode': 'shared_company',
                'instance_name': f'alter3d_sim_co_{co.id}{inst_suffix}',
                'transport_mode': 'simulation',
                'session_state': 'connected',
                'is_default': not has_any_co_sess,
            })
        return sess

    def action_enter_post_restore_quarantine(self):
        """P13-04: Freeze outbound sends after backup restore until Owner reviews queued items."""
        for rec in self:
            self.env['alter3d.security.settings']._assert_operational_owner(rec.company_id)
            rec._write_session_guarded(
                {'session_state': 'quarantined_post_restore', 'session_epoch': rec.session_epoch + 1},
                _token=_WA_SESSION_TOKEN,
            )
        return True

    def action_release_post_restore_quarantine(self):
        """P13-04: Explicit Operational Owner release of post-restore outbox quarantine."""
        for rec in self:
            self.env['alter3d.security.settings']._assert_operational_owner(rec.company_id)
            rec._write_session_guarded(
                {
                    'session_state': 'connected',
                    'quarantine_released_by': self.env.user.id,
                    'quarantine_released_at': fields.Datetime.now(),
                },
                _token=_WA_SESSION_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='WA_QUARANTINE_RELEASED',
                summary=f'WhatsApp post-restore quarantine released on {rec.name}',
                res_model=rec._name,
                res_id=rec.id,
                details={'session_id': rec.id, 'session_epoch': rec.session_epoch},
            )
        return True

    def verify_webhook_signature(self, raw_body_bytes, signature_header='', shared_secret_header=''):
        """P13-01 & PH-TD-09: Constant-time UTF-8 HMAC-SHA256 / shared-secret verification guard."""
        self.ensure_one()
        secrets_map = self._get_raw_wa_secrets(_token=_WA_SECRET_TOKEN)
        secret_str = (secrets_map.get('webhook_secret') or '').strip()
        if not secret_str:
            raise AccessError(_('Webhook rejected: session has no configured webhook verification secret.'))

        def _to_utf8_bytes(val):
            if isinstance(val, (bytes, bytearray)):
                return bytes(val)
            return str(val or '').encode('utf-8')

        def _safe_compare_utf8(val_a, val_b):
            try:
                return hmac.compare_digest(_to_utf8_bytes(val_a), _to_utf8_bytes(val_b))
            except (UnicodeError, TypeError, ValueError):
                return False

        try:
            body_bytes = _to_utf8_bytes(raw_body_bytes)
            expected_hex = hmac.new(_to_utf8_bytes(secret_str), body_bytes, hashlib.sha256).hexdigest()
            sig_text = (
                signature_header.decode('utf-8')
                if isinstance(signature_header, (bytes, bytearray))
                else str(signature_header or '')
            ).strip()
            secret_header_text = (
                shared_secret_header.decode('utf-8')
                if isinstance(shared_secret_header, (bytes, bytearray))
                else str(shared_secret_header or '')
            ).strip()
        except (UnicodeError, TypeError, ValueError):
            raise AccessError(_('Webhook signature / shared-secret verification failed.')) from None

        if sig_text.lower().startswith('sha256='):
            sig_text = sig_text[7:].strip()

        if sig_text and _safe_compare_utf8(sig_text.lower(), expected_hex.lower()):
            return True
        if secret_header_text and _safe_compare_utf8(secret_header_text, secret_str):
            return True

        raise AccessError(_('Webhook signature / shared-secret verification failed.'))

    @api.private
    def _notify_wa_bus_update(self):
        """Emit live company-scoped bus.bus pulse for WhatsApp inbox & shell badge."""
        for rec in self:
            try:
                self.env['bus.bus']._sendone(
                    f'alter3d_wa_company_{rec.company_id.id}',
                    'alter3d_wa_update',
                    {'session_id': rec.id, 'company_id': rec.company_id.id},
                )
            except Exception:
                pass

    @api.private
    def _resolve_evolution_base_url(self):
        """Resolve safe Evolution API base URL, normalizing loopback to internal Docker host when applicable."""
        self.ensure_one()
        raw = (self.sudo().api_base_url or '').strip().rstrip('/')
        env_internal = os.environ.get('EVOLUTION_INTERNAL_URL', '').strip().rstrip('/')
        is_local = (
            not raw
            or '127.0.0.1' in raw
            or 'localhost' in raw
            or raw.endswith(':18089')
        )
        if is_local and env_internal:
            target = env_internal
        elif is_local and os.path.exists('/.dockerenv'):
            target = 'http://evolution-api:8080'
        else:
            target = raw or env_internal or 'http://evolution-api:8080'

        parsed = urlparse(target)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname:
            raise ValidationError(_('Invalid Evolution API base URL configuration.'))
        host = parsed.hostname.lower()
        if host != 'evolution-api':
            try:
                ip = ipaddress.ip_address(host)
                if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
                    raise ValidationError(_('Unsafe Evolution API host refused.'))
            except ValueError:
                pass
        return target

    @api.private
    def _resolve_evolution_api_key(self):
        """Read Evolution API key from session DB secret or runtime env (never exposed)."""
        self.ensure_one()
        secrets_map = self._get_raw_wa_secrets(_token=_WA_SECRET_TOKEN)
        key = (secrets_map.get('api_key') or '').strip()
        if not key and not odoo.tools.config.get('test_enable'):
            key = os.environ.get('EVOLUTION_API_KEY', '').strip()
        return key, secrets_map

    @api.private
    def _evolution_http_json(self, method, path, payload=None, api_key='', extra_sentinels=(), timeout=8):
        """Execute a guarded Evolution HTTP JSON call with strict secret/phone error redaction."""
        self.ensure_one()
        if odoo.tools.config.get('test_enable'):
            raise ValidationError(_('Safety block: Live Evolution HTTP calls are disabled during automated tests.'))
        base = self._resolve_evolution_base_url()
        url = f'{base}{path}'
        data = json.dumps(payload).encode('utf-8') if payload is not None else None
        headers = {
            'apikey': api_key,
            'Content-Type': 'application/json',
            'User-Agent': 'alter3d-odoo/19.0',
        }
        req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw_resp = resp.read().decode('utf-8', errors='replace')
                if not raw_resp.strip():
                    return {}
                try:
                    return json.loads(raw_resp)
                except ValueError:
                    return {'raw': raw_resp[:300]}
        except urllib.error.HTTPError as exc:
            err_body = ''
            try:
                err_body = exc.read().decode('utf-8', errors='replace')[:300]
            except Exception:
                err_body = ''
            redacted = sanitize_whatsapp_text(
                f'HTTP {exc.code} on {path}: {err_body}',
                extra_sentinels=(api_key,) + tuple(extra_sentinels),
            )
            raise ValidationError(_('Evolution API error: %s') % redacted) from None
        except (TimeoutError, urllib.error.URLError, OSError) as exc:
            redacted = sanitize_whatsapp_text(
                str(exc),
                extra_sentinels=(api_key,) + tuple(extra_sentinels),
            )
            raise ValidationError(_('Evolution API connection failed: %s') % redacted) from None

    @api.model
    @api.private
    def _is_ignored_evolution_jid(self, jid_str):
        """Return True for WhatsApp Status broadcasts, Channels/Newsletters, and group JIDs."""
        low = str(jid_str or '').strip().lower()
        if not low:
            return False
        return (
            low == 'status@broadcast'
            or low.endswith('@broadcast')
            or low.endswith('@newsletter')
            or low.endswith('@g.us')
            or '@broadcast' in low
            or '@newsletter' in low
        )

    @api.model
    @api.private
    def _looks_like_real_phone_digits(self, raw_val):
        """Distinguish real E.164 / national phone numbers from 14-16 digit internal Baileys @lid IDs."""
        digits = re.sub(r'\D', '', str(raw_val or ''))
        if not digits or set(digits) == {'0'}:
            return False
        norm = normalize_wa_phone(digits)
        if len(norm) == 10 and norm.startswith('0') and norm[1] in ('5', '6', '7', '2', '3', '4'):
            return True
        if digits.startswith('00') and 9 <= len(digits) <= 15:
            return True
        if 8 <= len(digits) <= 13:
            return True
        return False

    @api.model
    @api.private
    def _extract_evolution_phone(self, msg_obj, envelope=None, contact_map=None):
        """Extract phone digits from synthetic from_phone or Evolution @s.whatsapp.net / @lid / senderPn / contacts."""
        explicit = (
            msg_obj.get('from_phone')
            or msg_obj.get('to_phone')
            or (envelope or {}).get('from_phone')
            or (envelope or {}).get('to_phone')
            or ''
        )
        if explicit:
            return str(explicit).split('@')[0].split(':')[0]

        cmap = contact_map if isinstance(contact_map, dict) else {}
        key = msg_obj.get('key') if isinstance(msg_obj.get('key'), dict) else {}
        jid_candidates = [
            key.get('remoteJid') or msg_obj.get('remoteJid') or '',
            key.get('remoteJidAlt') or msg_obj.get('remoteJidAlt') or '',
            key.get('senderPn') or msg_obj.get('senderPn') or '',
            key.get('participantAlt') or msg_obj.get('participantAlt') or '',
            key.get('participant') or msg_obj.get('participant') or '',
        ]
        # 1. Prefer explicit @s.whatsapp.net / @c.us phone JIDs over internal @lid identifiers
        for jid in jid_candidates:
            j_str = str(jid or '').strip()
            j_low = j_str.lower()
            if j_low.endswith(('@s.whatsapp.net', '@c.us')):
                cand = j_str.split('@')[0].split(':')[0]
                if self._looks_like_real_phone_digits(cand):
                    return cand

        # 2. Resolve @lid or JID via Evolution /chat/findContacts + batch mapping
        for jid in jid_candidates:
            j_str = str(jid or '').strip()
            if not j_str:
                continue
            bare = j_str.split('@')[0].split(':')[0]
            for lookup_key in (j_str.lower(), bare):
                mapped = cmap.get(lookup_key)
                if isinstance(mapped, dict) and mapped.get('phone'):
                    return mapped['phone']

        # 3. Non-@lid fallback only if it looks like a real phone number (never return 14-digit @lid IDs!)
        for jid in jid_candidates:
            j_str = str(jid or '').strip()
            j_low = j_str.lower()
            if j_str and not j_low.endswith(('@lid', '@g.us', '@broadcast', '@newsletter')):
                cand = j_str.split('@')[0].split(':')[0]
                if self._looks_like_real_phone_digits(cand):
                    return cand
        return ''

    @api.model
    @api.private
    def _extract_evolution_media_and_content(self, msg_obj):
        """Extract text/caption, interactive reply, typed media preview, MIME/filename, and inline base64 from Evolution API v2."""
        direct = str(msg_obj.get('text') or msg_obj.get('body') or '').strip()
        msg_data = msg_obj.get('data') if isinstance(msg_obj.get('data'), dict) else {}
        raw_message = msg_obj.get('message') if isinstance(msg_obj.get('message'), dict) else {}
        message = raw_message
        # Unwrap ephemeral / viewOnce / documentWithCaption / edited wrappers
        for _depth in range(3):
            unwrapped = False
            for wrapper_key in (
                'ephemeralMessage',
                'viewOnceMessage',
                'viewOnceMessageV2',
                'viewOnceMessageV2Extension',
                'editedMessage',
                'documentWithCaptionMessage',
            ):
                wrapped = message.get(wrapper_key)
                if isinstance(wrapped, dict) and isinstance(wrapped.get('message'), dict):
                    message = wrapped['message']
                    unwrapped = True
                    break
            if not unwrapped:
                break

        is_voice = False
        voice_dur = 0.0
        media_kind = 'none'
        media_mime = ''
        media_fname = ''
        media_caption = ''
        interactive_row_id = ''
        interactive_title = ''
        is_placeholder_stub = False
        inline_b64 = str(
            msg_obj.get('media_base64')
            or msg_obj.get('base64')
            or msg_data.get('base64')
            or raw_message.get('base64')
            or message.get('base64')
            or ''
        ).strip()

        # Detect Baileys placeholderMessage / keepInChatMessage / empty protocolMessage stubs before ingestion
        stub_keys = {'placeholderMessage', 'keepInChatMessage'}
        if (stub_keys & set(raw_message.keys())) or (stub_keys & set(message.keys())):
            is_placeholder_stub = True
        elif message and not direct:
            meaningful_keys = set(message.keys()) - {
                'protocolMessage',
                'senderKeyDistributionMessage',
                'messageContextInfo',
            }
            if not meaningful_keys and ('protocolMessage' in message or 'protocolMessage' in raw_message):
                is_placeholder_stub = True

        text = direct
        if message and not is_placeholder_stub:
            ext = message.get('extendedTextMessage') if isinstance(message.get('extendedTextMessage'), dict) else {}
            img = message.get('imageMessage') if isinstance(message.get('imageMessage'), dict) else {}
            vid = (
                message.get('videoMessage')
                if isinstance(message.get('videoMessage'), dict)
                else (
                    message.get('videoNoteMessage')
                    if isinstance(message.get('videoNoteMessage'), dict)
                    else (message.get('ptvMessage') if isinstance(message.get('ptvMessage'), dict) else {})
                )
            )
            doc_wrap = message.get('documentWithCaptionMessage') if isinstance(message.get('documentWithCaptionMessage'), dict) else {}
            doc = (
                message.get('documentMessage')
                if isinstance(message.get('documentMessage'), dict)
                else (doc_wrap.get('documentMessage') if isinstance(doc_wrap.get('documentMessage'), dict) else {})
            )
            aud = message.get('audioMessage') if isinstance(message.get('audioMessage'), dict) else {}
            stk = message.get('stickerMessage') if isinstance(message.get('stickerMessage'), dict) else {}
            list_resp = message.get('listResponseMessage') if isinstance(message.get('listResponseMessage'), dict) else {}
            single_sel = list_resp.get('singleSelectReply') if isinstance(list_resp.get('singleSelectReply'), dict) else {}
            btn_resp = message.get('buttonsResponseMessage') if isinstance(message.get('buttonsResponseMessage'), dict) else {}
            tmpl_btn = message.get('templateButtonReplyMessage') if isinstance(message.get('templateButtonReplyMessage'), dict) else {}

            if list_resp or btn_resp or tmpl_btn:
                interactive_row_id = str(
                    single_sel.get('selectedRowId')
                    or btn_resp.get('selectedButtonId')
                    or tmpl_btn.get('selectedId')
                    or ''
                ).strip()
                interactive_title = str(
                    single_sel.get('title')
                    or list_resp.get('title')
                    or list_resp.get('description')
                    or btn_resp.get('selectedDisplayText')
                    or tmpl_btn.get('selectedDisplayText')
                    or ''
                ).strip()

            if img or 'imageMessage' in message:
                media_kind = 'image'
                media_mime = str(img.get('mimetype') or 'image/jpeg').strip()
                media_fname = str(img.get('fileName') or 'photo.jpg').strip()
                media_caption = str(img.get('caption') or direct or '').strip()
                inline_b64 = inline_b64 or str(img.get('base64') or '').strip()
                text = media_caption or 'Photo'
            elif vid or 'videoMessage' in message or 'videoNoteMessage' in message or 'ptvMessage' in message:
                media_kind = 'video'
                media_mime = str(vid.get('mimetype') or 'video/mp4').strip()
                media_fname = str(vid.get('fileName') or 'video.mp4').strip()
                media_caption = str(vid.get('caption') or direct or '').strip()
                inline_b64 = inline_b64 or str(vid.get('base64') or '').strip()
                text = media_caption or 'Vidéo'
            elif doc or 'documentMessage' in message:
                media_kind = 'document'
                media_mime = str(doc.get('mimetype') or 'application/pdf').strip()
                media_fname = str(doc.get('fileName') or doc.get('title') or 'Document.pdf').strip()
                media_caption = str(doc.get('caption') or direct or '').strip()
                inline_b64 = inline_b64 or str(doc.get('base64') or '').strip()
                text = media_caption or 'Document'
            elif aud or 'audioMessage' in message:
                is_voice = True
                media_kind = 'audio'
                voice_dur = float(aud.get('seconds') or 0.0)
                media_mime = str(aud.get('mimetype') or 'audio/ogg; codecs=opus').strip()
                media_fname = str(aud.get('fileName') or 'vocal.ogg').strip()
                inline_b64 = inline_b64 or str(aud.get('base64') or '').strip()
                text = direct or 'Message vocal'
            elif stk or 'stickerMessage' in message:
                media_kind = 'image'
                media_mime = str(stk.get('mimetype') or 'image/webp').strip()
                media_fname = 'sticker.webp'
                inline_b64 = inline_b64 or str(stk.get('base64') or '').strip()
                text = direct or 'Photo'
            elif not text:
                if interactive_title or interactive_row_id:
                    text = interactive_title or interactive_row_id
                elif message.get('conversation'):
                    text = str(message.get('conversation')).strip()
                elif ext.get('text'):
                    text = str(ext.get('text')).strip()
                elif message.get('reactionMessage'):
                    react = message.get('reactionMessage') if isinstance(message.get('reactionMessage'), dict) else {}
                    text = str(react.get('text') or '👍').strip()

        return {
            'text': text,
            'is_voice': is_voice,
            'voice_dur': voice_dur,
            'media_kind': media_kind,
            'media_mimetype': media_mime,
            'media_filename': media_fname,
            'media_caption': media_caption,
            'inline_b64': inline_b64,
            'is_placeholder_stub': is_placeholder_stub,
            'interactive_row_id': interactive_row_id,
            'interactive_title': interactive_title,
        }

    @api.model
    @api.private
    def _extract_evolution_content(self, msg_obj):
        """Extract text/caption and voice-note metadata from Evolution API v2 or synthetic payloads."""
        parsed = self._extract_evolution_media_and_content(msg_obj)
        return parsed['text'], parsed['is_voice'], parsed['voice_dur']

    @api.private
    def _attach_inbound_media_bytes(self, msg, raw_b64, declared_mime='', declared_filename='', declared_caption=''):
        """Validate & store private company-scoped ir.attachment for an inbound/synced WhatsApp message."""
        self.ensure_one()
        if not msg or not msg.exists() or msg.sudo().document_attachment_id:
            return False
        from .whatsapp_template_message import (
            WA_INBOUND_MAX_BYTES,
            _WA_MSG_TOKEN,
            validate_wa_media_payload,
        )
        raw_bytes, clean_mime, safe_fname, att_kind, sha_hex = validate_wa_media_payload(
            self.env,
            raw_b64,
            declared_mime=declared_mime,
            declared_filename=declared_filename,
            max_bytes=WA_INBOUND_MAX_BYTES,
        )
        with self.env.cr.savepoint():
            att = self.env['ir.attachment'].sudo().create({
                'name': safe_fname,
                'type': 'binary',
                'datas': base64.b64encode(raw_bytes),
                'mimetype': clean_mime,
                'res_model': 'alter3d.whatsapp.message',
                'res_id': msg.id,
                'company_id': self.company_id.id,
                'public': False,
                'access_token': False,
            })
            upd = {
                'document_attachment_id': att.id,
                'attachment_sha256': sha_hex,
                'media_mimetype': clean_mime,
                'media_filename': safe_fname,
            }
            if declared_caption and not msg.sudo().media_caption:
                upd['media_caption'] = sanitize_whatsapp_text(declared_caption)
            if msg.sudo().attachment_kind == 'none':
                upd['attachment_kind'] = att_kind
            msg._write_msg_guarded(upd, _token=_WA_MSG_TOKEN)
        return att

    @api.model
    @api.private
    def _clear_media_backfill_cooldown(self, company_id, message_id):
        with _WA_MEDIA_COOLDOWN_LOCK:
            _WA_MEDIA_BACKFILL_COOLDOWN.pop((int(company_id or 0), int(message_id or 0)), None)

    @api.model
    @api.private
    def _build_evolution_media_key_candidates(self, msg):
        """Return ordered Evolution message.key candidates, prioritizing original_lid_id@lid for relabelled chats."""
        if not msg or not msg.provider_message_id:
            return []
        candidates = []
        seen_jids = set()

        def _add(rjid):
            r = str(rjid or '').strip().lower()
            if r and r not in seen_jids:
                seen_jids.add(r)
                candidates.append({
                    'id': msg.provider_message_id,
                    'fromMe': msg.direction == 'outbound',
                    'remoteJid': r,
                })

        orig_lid = str(getattr(msg, 'original_lid_id', '') or '').split('@')[0].split(':')[0].strip()
        if orig_lid:
            _add(f'{orig_lid}@lid')

        raw_ph = (msg.recipient_phone or '').strip()
        if raw_ph.lower().startswith('lid:'):
            lid_part = raw_ph.split(':', 1)[1].split('@')[0].split(':')[0].strip()
            if lid_part:
                _add(f'{lid_part}@lid')
        else:
            norm_m = normalize_wa_phone(raw_ph)
            evo_m = ('213' + norm_m[1:]) if (norm_m.startswith('0') and len(norm_m) == 10) else re.sub(r'\D', '', norm_m)
            if evo_m:
                _add(f'{evo_m}@s.whatsapp.net')
        return candidates

    @api.private
    def _fetch_and_attach_live_media(
        self,
        msg,
        msg_key,
        declared_mime='',
        declared_filename='',
        declared_caption='',
        full_message=None,
    ):
        """Fetch base64 media from Evolution API with full-message fallback when key-only returns empty."""
        self.ensure_one()
        if (
            odoo.tools.config.get('test_enable')
            or self.transport_mode != 'live'
            or not self.sudo().live_authorized
            or not msg
            or msg.sudo().document_attachment_id
            or not isinstance(msg_key, dict)
            or not msg_key.get('id')
        ):
            return False
        api_key, secrets_map = self._resolve_evolution_api_key()
        if not api_key:
            return False
        sentinels = (api_key, secrets_map.get('webhook_secret') or '')

        def _extract_b64_from_resp(resp_obj):
            if not isinstance(resp_obj, dict):
                return '', '', ''
            d_obj = resp_obj.get('data') if isinstance(resp_obj.get('data'), dict) else resp_obj
            b64_str = str(
                d_obj.get('base64')
                or resp_obj.get('base64')
                or d_obj.get('media')
                or ''
            ).strip()
            r_mime = str(d_obj.get('mimetype') or resp_obj.get('mimetype') or '').strip()
            r_fname = str(d_obj.get('fileName') or resp_obj.get('fileName') or '').strip()
            return b64_str, r_mime, r_fname

        try:
            resp = self._evolution_http_json(
                'POST',
                f'/chat/getBase64FromMediaMessage/{self.instance_name}',
                payload={
                    'message': {'key': msg_key},
                    'convertToMp4': False,
                },
                api_key=api_key,
                extra_sentinels=sentinels,
                timeout=20,
            )
            b64_val, resp_mime, resp_fname = _extract_b64_from_resp(resp)
            if not b64_val:
                fallback_msg = None
                if isinstance(full_message, dict) and full_message:
                    inner_msg = full_message.get('message') if isinstance(full_message.get('message'), dict) else full_message
                    if inner_msg and inner_msg != {'key': msg_key}:
                        fallback_msg = {'key': msg_key, 'message': inner_msg}
                if not fallback_msg:
                    att_k = msg.sudo().attachment_kind
                    msg_node_key = {
                        'image': 'imageMessage',
                        'video': 'videoMessage',
                        'audio': 'audioMessage',
                        'voice_ogg_opus': 'audioMessage',
                        'document': 'documentMessage',
                        'pdf_a4': 'documentMessage',
                        'pdf_a6': 'documentMessage',
                    }.get(att_k)
                    if msg_node_key:
                        fallback_msg = {
                            'key': msg_key,
                            'message': {msg_node_key: {'mimetype': declared_mime or 'application/octet-stream'}},
                        }
                if fallback_msg:
                    try:
                        resp_fb = self._evolution_http_json(
                            'POST',
                            f'/chat/getBase64FromMediaMessage/{self.instance_name}',
                            payload={
                                'message': fallback_msg,
                                'convertToMp4': False,
                            },
                            api_key=api_key,
                            extra_sentinels=sentinels,
                            timeout=20,
                        )
                        b64_val, resp_mime, resp_fname = _extract_b64_from_resp(resp_fb)
                    except (ValidationError, AccessError):
                        b64_val = ''
            if not b64_val:
                return False
            return self._attach_inbound_media_bytes(
                msg,
                b64_val,
                declared_mime=resp_mime or declared_mime or '',
                declared_filename=resp_fname or declared_filename or '',
                declared_caption=declared_caption,
            )
        except (ValidationError, AccessError):
            return False
        except Exception as exc:
            _logger.warning(
                'WhatsApp media fetch skipped for message %s: %s',
                msg.id,
                sanitize_whatsapp_text(str(exc), extra_sentinels=sentinels),
            )
            return False

    @api.private
    def _build_evolution_contact_map(self, contacts_resp=None, chats_resp=None, msg_records=None):
        """Build JID / phone / @lid -> {'phone', 'lid_id', 'push_name', 'profile_pic_url', 'remote_jid'} map."""
        from .whatsapp_contact import is_valid_wa_avatar_url

        cmap = {}

        def _clean_display_name(val):
            raw = sanitize_whatsapp_text(str(val or '').strip())
            low = raw.lower()
            if low in ('unlinked contact', 'contact non lié', 'unknown', 'unknown number') or re.fullmatch(
                r'whatsapp\s*#\d+', low
            ):
                return ''
            return raw[:160]

        def _store(
            jid_or_id,
            phone_val='',
            name_val='',
            lid_val='',
            pic_val='',
            canonical_jid='',
            from_evolution=False,
            evo_pair_verified=False,
            bind_lid_keys=True,
        ):
            k = str(jid_or_id or '').strip()
            if not k or self._is_ignored_evolution_jid(k):
                return
            k_low = k.lower()
            bare = k.split('@')[0].split(':')[0].strip()
            clean_ph = ''
            if phone_val and self._looks_like_real_phone_digits(phone_val):
                clean_ph = normalize_wa_phone(phone_val)
            clean_lid = str(lid_val or '').split('@')[0].split(':')[0].strip()
            if not clean_lid and k_low.endswith('@lid'):
                clean_lid = bare
            clean_nm = _clean_display_name(name_val)
            clean_pic = str(pic_val or '').strip()
            if clean_pic and not is_valid_wa_avatar_url(clean_pic):
                clean_pic = ''
            canon = str(canonical_jid or (k_low if '@' in k_low else '')).strip().lower()

            keys_to_bind = [k_low, bare]
            if clean_ph:
                keys_to_bind.append(clean_ph)
            if clean_lid and bind_lid_keys:
                keys_to_bind.extend([clean_lid, f'{clean_lid}@lid'])

            for map_k in keys_to_bind:
                if not map_k:
                    continue
                cur = cmap.setdefault(map_k, {
                    'phone': '',
                    'lid_id': '',
                    'evo_lid_id': '',
                    'evo_phone_lid_verified': False,
                    'push_name': '',
                    'profile_pic_url': '',
                    'remote_jid': '',
                })
                if clean_ph and (from_evolution or not cur['phone']):
                    cur['phone'] = clean_ph
                if clean_lid:
                    if from_evolution:
                        # SEC5-L1: Authoritative Evolution LID overrides any cached manual LID
                        cur['lid_id'] = clean_lid
                        cur['evo_lid_id'] = clean_lid
                    elif not cur['lid_id']:
                        cur['lid_id'] = clean_lid
                if evo_pair_verified and from_evolution and clean_ph and clean_lid:
                    cur['evo_phone_lid_verified'] = True
                if clean_nm and not cur['push_name']:
                    cur['push_name'] = clean_nm
                if clean_pic and not cur['profile_pic_url']:
                    cur['profile_pic_url'] = clean_pic
                if canon and not cur['remote_jid']:
                    cur['remote_jid'] = canon

        def _extract_list(resp_obj, list_keys):
            if isinstance(resp_obj, list):
                return resp_obj
            if isinstance(resp_obj, dict):
                for kn in list_keys:
                    if isinstance(resp_obj.get(kn), list):
                        return resp_obj[kn]
            return []

        # Include already-cached company contacts first so previously synced names/phones stay warm
        # SEC5-L1: Cached manual LIDs never count as Evolution-verified and do not bind cross-keys
        if self and len(self) == 1 and 'alter3d.whatsapp.contact' in self.env:
            cached_contacts = self.env['alter3d.whatsapp.contact'].sudo().search([
                ('company_id', '=', self.company_id.id),
            ])
            for cc in cached_contacts:
                _store(
                    cc.remote_jid,
                    phone_val=cc.normalized_phone or '',
                    name_val=cc.push_name or '',
                    lid_val=cc.lid_id or '',
                    pic_val=cc.profile_pic_url or '',
                    canonical_jid=cc.remote_jid,
                    from_evolution=False,
                    evo_pair_verified=False,
                    bind_lid_keys=bool(cc.lid_verified_by_sync),
                )

        raw_contacts = _extract_list(contacts_resp, ('contacts', 'records', 'data'))
        for ct in raw_contacts:
            if not isinstance(ct, dict):
                continue
            rjid = str(ct.get('remoteJid') or ct.get('jid') or ct.get('id') or '').strip()
            ralt = str(ct.get('remoteJidAlt') or ct.get('senderPn') or '').strip()
            lid = str(ct.get('lid') or ct.get('lidJid') or '').strip()
            if not lid and rjid.lower().endswith('@lid'):
                lid = rjid
            wuid = str(ct.get('wuid') or '').strip()
            num_candidates = [
                ct.get('number') or '',
                ct.get('phoneNumber') or '',
                ct.get('phone') or '',
                rjid.split('@')[0].split(':')[0] if rjid.lower().endswith(('@s.whatsapp.net', '@c.us')) else '',
                ralt.split('@')[0].split(':')[0] if ralt.lower().endswith(('@s.whatsapp.net', '@c.us')) else '',
                wuid.split('@')[0].split(':')[0] if wuid.lower().endswith(('@s.whatsapp.net', '@c.us')) else '',
            ]
            resolved_ph = ''
            for cand in num_candidates:
                if cand and self._looks_like_real_phone_digits(cand):
                    resolved_ph = str(cand)
                    break
            cname = (
                ct.get('pushName')
                or ct.get('name')
                or ct.get('verifiedName')
                or ct.get('notify')
                or ''
            )
            pic_url = str(ct.get('profilePicUrl') or ct.get('profilePictureUrl') or ct.get('imgUrl') or '').strip()
            canon = (rjid if '@' in rjid else (ralt if '@' in ralt else '')).lower()
            has_evo_pair = bool(resolved_ph and lid)
            _store(
                rjid, resolved_ph, cname, lid_val=lid, pic_val=pic_url, canonical_jid=canon,
                from_evolution=True, evo_pair_verified=has_evo_pair,
            )
            if ralt:
                _store(
                    ralt, resolved_ph, cname, lid_val=lid, pic_val=pic_url, canonical_jid=canon,
                    from_evolution=True, evo_pair_verified=has_evo_pair,
                )
            if lid:
                _store(
                    lid, resolved_ph, cname, lid_val=lid, pic_val=pic_url, canonical_jid=canon,
                    from_evolution=True, evo_pair_verified=has_evo_pair,
                )
            if ct.get('id') and str(ct.get('id')) != rjid:
                _store(
                    ct.get('id'), resolved_ph, cname, lid_val=lid, pic_val=pic_url, canonical_jid=canon,
                    from_evolution=True, evo_pair_verified=has_evo_pair,
                )

        raw_chats = _extract_list(chats_resp, ('chats', 'records', 'data'))
        for ch in raw_chats:
            if not isinstance(ch, dict):
                continue
            nested_ct = ch.get('contact') if isinstance(ch.get('contact'), dict) else {}
            last_msg = ch.get('lastMessage') if isinstance(ch.get('lastMessage'), dict) else {}
            lm_key = last_msg.get('key') if isinstance(last_msg.get('key'), dict) else {}
            rjid = str(
                ch.get('remoteJid')
                or ch.get('jid')
                or nested_ct.get('remoteJid')
                or lm_key.get('remoteJid')
                or ch.get('id')
                or ''
            ).strip()
            ralt = str(
                ch.get('remoteJidAlt')
                or ch.get('senderPn')
                or nested_ct.get('remoteJidAlt')
                or nested_ct.get('senderPn')
                or lm_key.get('remoteJidAlt')
                or lm_key.get('senderPn')
                or lm_key.get('participantAlt')
                or ''
            ).strip()
            lid = str(ch.get('lid') or ch.get('lidJid') or nested_ct.get('lid') or '').strip()
            if not lid and rjid.lower().endswith('@lid'):
                lid = rjid
            resolved_ph = ''
            for cand in (
                ch.get('number') or '',
                ch.get('phoneNumber') or '',
                nested_ct.get('number') or '',
                nested_ct.get('phoneNumber') or '',
                rjid.split('@')[0].split(':')[0] if rjid.lower().endswith(('@s.whatsapp.net', '@c.us')) else '',
                ralt.split('@')[0].split(':')[0] if ralt.lower().endswith(('@s.whatsapp.net', '@c.us')) else '',
            ):
                if cand and self._looks_like_real_phone_digits(cand):
                    resolved_ph = str(cand)
                    break
            lm_push = '' if lm_key.get('fromMe') else str(last_msg.get('pushName') or '').strip()
            cname = (
                ch.get('pushName')
                or ch.get('name')
                or nested_ct.get('pushName')
                or nested_ct.get('name')
                or lm_push
                or ''
            )
            pic_url = str(
                ch.get('profilePicUrl')
                or ch.get('profilePictureUrl')
                or nested_ct.get('profilePicUrl')
                or ''
            ).strip()
            canon = (rjid if '@' in rjid else (ralt if '@' in ralt else '')).lower()
            has_evo_pair = bool(resolved_ph and lid)
            _store(
                rjid, resolved_ph, cname, lid_val=lid, pic_val=pic_url, canonical_jid=canon,
                from_evolution=True, evo_pair_verified=has_evo_pair,
            )
            if ralt:
                _store(
                    ralt, resolved_ph, cname, lid_val=lid, pic_val=pic_url, canonical_jid=canon,
                    from_evolution=True, evo_pair_verified=has_evo_pair,
                )
            if lid:
                _store(
                    lid, resolved_ph, cname, lid_val=lid, pic_val=pic_url, canonical_jid=canon,
                    from_evolution=True, evo_pair_verified=has_evo_pair,
                )

        for msg in (msg_records or ()):
            if not isinstance(msg, dict):
                continue
            key = msg.get('key') if isinstance(msg.get('key'), dict) else {}
            rjid = str(key.get('remoteJid') or msg.get('remoteJid') or '').strip()
            alt = str(key.get('remoteJidAlt') or msg.get('remoteJidAlt') or '').strip()
            spn = str(key.get('senderPn') or msg.get('senderPn') or '').strip()
            palt = str(key.get('participantAlt') or msg.get('participantAlt') or '').strip()
            pname = '' if key.get('fromMe') else str(msg.get('pushName') or '').strip()
            lid_guess = ''
            real_ph = ''
            for jid in (rjid, alt, spn, palt):
                j_low = jid.lower()
                if j_low.endswith('@lid') and not lid_guess:
                    lid_guess = jid
                if j_low.endswith(('@s.whatsapp.net', '@c.us')) and not real_ph:
                    cand = jid.split('@')[0].split(':')[0]
                    if self._looks_like_real_phone_digits(cand):
                        real_ph = cand
            canon = (rjid if '@' in rjid else (alt if '@' in alt else '')).lower()
            has_evo_pair = bool(real_ph and lid_guess)
            for jid in (rjid, alt, spn, palt):
                _store(
                    jid, real_ph, pname, lid_val=lid_guess, canonical_jid=canon,
                    from_evolution=True, evo_pair_verified=has_evo_pair,
                )

        # Cross-match any @lid contact whose exact WhatsApp CDN avatar filename matches a @s.whatsapp.net contact
        def _pic_stem(url_str):
            raw = str(url_str or '').strip().split('?')[0].rstrip('/')
            if not raw or '/' not in raw:
                return ''
            stem = raw.rsplit('/', 1)[-1]
            return stem if len(stem) >= 12 else ''

        pic_to_phone_info = {}
        for info in cmap.values():
            if not isinstance(info, dict):
                continue
            if info.get('phone') and info.get('profile_pic_url'):
                stem = _pic_stem(info['profile_pic_url'])
                if stem and stem not in pic_to_phone_info:
                    pic_to_phone_info[stem] = info

        if pic_to_phone_info:
            for map_k, info in list(cmap.items()):
                if not isinstance(info, dict) or info.get('phone') or not info.get('profile_pic_url'):
                    continue
                if not (info.get('lid_id') or str(map_k).endswith('@lid')):
                    continue
                matched = pic_to_phone_info.get(_pic_stem(info['profile_pic_url']))
                if matched and matched.get('phone'):
                    info['phone'] = matched['phone']
                    if matched.get('push_name') and not info.get('push_name'):
                        info['push_name'] = matched['push_name']

        return cmap

    @api.private
    def _upsert_evolution_contacts_and_heal_messages(self, contacts_resp=None, chats_resp=None, msg_records=None):
        """Upsert company-scoped alter3d.whatsapp.contact cache and heal existing message names & phones."""
        self.ensure_one()
        cmap = self._build_evolution_contact_map(
            contacts_resp=contacts_resp,
            chats_resp=chats_resp,
            msg_records=msg_records,
        )
        if 'alter3d.whatsapp.contact' not in self.env:
            return cmap

        Contact = self.env['alter3d.whatsapp.contact'].sudo()
        existing_contacts = Contact.search([('company_id', '=', self.company_id.id)])
        existing_by_jid = {
            c.remote_jid.lower(): c
            for c in existing_contacts
            if c.remote_jid
        }
        existing_lids = {c.lid_id for c in existing_contacts if c.lid_id}
        now_dt = fields.Datetime.now()
        seen_jids = set()

        for map_key, info in list(cmap.items()):
            if not isinstance(info, dict):
                continue
            rjid = (info.get('remote_jid') or (map_key if '@' in map_key else '')).strip().lower()
            if not rjid or '@' not in rjid or self._is_ignored_evolution_jid(rjid) or rjid in seen_jids:
                continue
            seen_jids.add(rjid)

            norm_ph = info.get('phone') or ''
            lid_val = info.get('lid_id') or ''
            evo_lid = info.get('evo_lid_id') or ''
            evo_verified = bool(info.get('evo_phone_lid_verified'))
            push_nm = info.get('push_name') or ''
            pic_url = info.get('profile_pic_url') or ''
            if not (norm_ph or lid_val or evo_lid or push_nm or pic_url):
                continue

            cur_rec = existing_by_jid.get(rjid)
            if cur_rec:
                # Only write when an actual contact attribute changed (avoids locking all 444 rows every poll)
                # SEC5-L1: Only Evolution-reported LIDs update lid_id or set lid_verified_by_sync=True
                upd = {}
                if self.id and not cur_rec.session_id:
                    upd['session_id'] = self.id
                if norm_ph and norm_ph != (cur_rec.normalized_phone or ''):
                    upd['normalized_phone'] = norm_ph
                if evo_lid and evo_lid != (cur_rec.lid_id or ''):
                    upd['lid_id'] = evo_lid
                    upd['lid_verified_by_sync'] = evo_verified
                elif evo_verified and evo_lid and evo_lid == (cur_rec.lid_id or '') and not cur_rec.lid_verified_by_sync:
                    upd['lid_verified_by_sync'] = True
                if push_nm and push_nm != (cur_rec.push_name or ''):
                    upd['push_name'] = push_nm
                if pic_url and pic_url != (cur_rec.profile_pic_url or ''):
                    upd['profile_pic_url'] = pic_url
                    upd['avatar_attachment_id'] = False
                if upd:
                    upd['last_synced_at'] = now_dt
                    try:
                        with self.env.cr.savepoint():
                            cur_rec.write(upd)
                    except psycopg2.IntegrityError:
                        _logger.warning('WhatsApp contact sync skipped duplicate key on remote_jid=%s', rjid)
            else:
                new_lid = (evo_lid or lid_val) or False
                if new_lid and new_lid in existing_lids:
                    if not norm_ph:
                        continue
                    new_lid = False
                try:
                    with self.env.cr.savepoint():
                        created = Contact.create([{
                            'company_id': self.company_id.id,
                            'session_id': self.id,
                            'remote_jid': rjid,
                            'normalized_phone': norm_ph or False,
                            'lid_id': new_lid,
                            'lid_verified_by_sync': bool(evo_verified and new_lid),
                            'push_name': push_nm or False,
                            'profile_pic_url': pic_url or False,
                            'last_synced_at': now_dt,
                        }])[0]
                    existing_by_jid[rjid] = created
                    if new_lid:
                        existing_lids.add(new_lid)
                except psycopg2.IntegrityError:
                    _logger.warning('WhatsApp contact sync skipped concurrent duplicate create on remote_jid=%s', rjid)

        # Cache synced WhatsApp avatars internally with SSRF protection (never on GET controller, never in test_enable)
        if not odoo.tools.config.get('test_enable') and self.transport_mode == 'live' and self.sudo().live_authorized:
            to_cache = Contact.browse([
                c.id for c in existing_by_jid.values()
                if c.profile_pic_url and not c.avatar_attachment_id
            ][:20])
            if to_cache:
                to_cache._fetch_and_cache_avatar_internal()

        # Purge any empty Baileys placeholderMessage 'Photo' stubs before healing real rows
        self._purge_empty_placeholder_photo_stubs(company_id=self.company_id.id)

        # Heal existing alter3d.whatsapp.message rows in this company (display name, resolved phone & legacy placeholders)
        Message = self.env['alter3d.whatsapp.message'].sudo()
        legacy_body_map = {
            '[Inbound Media/Event]': 'Photo',
            'Inbound Media/Event': 'Photo',
            '[Média / Événement entrant]': 'Photo',
            '[Image]': 'Photo',
            '[Sticker]': 'Photo',
            '[Video]': 'Vidéo',
            '[Voice Note]': 'Message vocal',
            '[Document]': 'Document',
        }
        company_msgs = Message.search([('company_id', '=', self.company_id.id)], order='id desc', limit=400)
        for m in company_msgs:
            heal = {}
            raw_ph = (m.recipient_phone or '').strip()
            info = None
            if raw_ph.lower().startswith('lid:'):
                lid_part = raw_ph.split(':', 1)[1].split('@')[0].split(':')[0].strip()
                info = cmap.get(lid_part) or cmap.get(f'{lid_part}@lid')
                if isinstance(info, dict) and info.get('phone'):
                    heal['recipient_phone'] = info['phone']
            else:
                norm_m_ph = normalize_wa_phone(raw_ph)
                if norm_m_ph:
                    info = cmap.get(norm_m_ph) or cmap.get(f'{norm_m_ph}@s.whatsapp.net')

            cur_disp = (m.sender_display_name or '').strip()
            is_bad_disp = (
                not cur_disp
                or cur_disp.lower() in ('unlinked contact', 'contact non lié', 'unknown')
                or bool(re.fullmatch(r'whatsapp\s*#\d+', cur_disp.lower()))
            )
            if isinstance(info, dict) and info.get('push_name') and is_bad_disp:
                heal['sender_display_name'] = info['push_name']
            elif cur_disp and re.fullmatch(r'whatsapp\s*#\d+', cur_disp.lower()):
                heal['sender_display_name'] = False

            cur_body = (m.rendered_body or '').strip()
            if cur_body in legacy_body_map:
                if m.is_voice_note or m.attachment_kind in ('voice_ogg_opus', 'audio'):
                    heal['rendered_body'] = 'Message vocal'
                elif m.attachment_kind in ('pdf_a4', 'pdf_a6', 'document'):
                    heal['rendered_body'] = 'Document'
                elif m.attachment_kind == 'video':
                    heal['rendered_body'] = 'Vidéo'
                else:
                    heal['rendered_body'] = legacy_body_map[cur_body]

            if heal:
                from .whatsapp_template_message import _WA_MSG_TOKEN
                m._write_msg_guarded(heal, _token=_WA_MSG_TOKEN)

        return cmap

    @api.private
    def _ingest_evolution_message_item(self, msg_obj, envelope=None, is_backfill=False, contact_map=None):
        """Ingest one Evolution v2 or synthetic message object idempotently within session company."""
        self.ensure_one()
        if not isinstance(msg_obj, dict):
            return {'skipped': True, 'reason': 'non_dict', 'deduplicated': False}

        key = msg_obj.get('key') if isinstance(msg_obj.get('key'), dict) else {}
        remote_jid = str(key.get('remoteJid') or msg_obj.get('remoteJid') or '').strip()
        remote_alt = str(key.get('remoteJidAlt') or msg_obj.get('remoteJidAlt') or '').strip()
        participant = str(key.get('participant') or msg_obj.get('participant') or '').strip()
        if (
            self._is_ignored_evolution_jid(remote_jid)
            or self._is_ignored_evolution_jid(remote_alt)
            or self._is_ignored_evolution_jid(participant)
        ):
            return {'skipped': True, 'reason': 'broadcast_or_newsletter', 'deduplicated': False}

        provider_msg_id = str(msg_obj.get('message_id') or key.get('id') or msg_obj.get('id') or '').strip()
        if not provider_msg_id:
            raise ValidationError(_('Webhook payload requires a provider message_id.'))

        from_me = bool(key.get('fromMe') if 'fromMe' in key else msg_obj.get('fromMe'))
        idem_key = f'OUTBOUND-SYNC-{provider_msg_id}' if from_me else f'INBOUND-{provider_msg_id}'

        cmap = contact_map if isinstance(contact_map, dict) else self._build_evolution_contact_map(msg_records=[msg_obj])
        raw_sender = self._extract_evolution_phone(msg_obj, envelope=envelope, contact_map=cmap)
        norm_phone = normalize_wa_phone(raw_sender)
        parsed_media = self._extract_evolution_media_and_content(msg_obj)
        if parsed_media.get('is_placeholder_stub'):
            return {'skipped': True, 'reason': 'placeholder_stub', 'deduplicated': False}
        text_body = parsed_media['text']
        is_voice = parsed_media['is_voice']
        voice_dur = parsed_media['voice_dur']
        media_kind = parsed_media['media_kind']
        media_mime = parsed_media['media_mimetype']
        media_fname = parsed_media['media_filename']
        media_caption = parsed_media['media_caption']
        inline_b64 = parsed_media['inline_b64']

        # Skip non-content protocol/history-sync wrappers from Baileys
        raw_msg_dict = msg_obj.get('message') if isinstance(msg_obj.get('message'), dict) else {}
        if not text_body and not is_voice and media_kind == 'none' and raw_msg_dict:
            if set(raw_msg_dict.keys()) <= {
                'placeholderMessage',
                'keepInChatMessage',
                'protocolMessage',
                'senderKeyDistributionMessage',
                'messageContextInfo',
            }:
                return {'skipped': True, 'reason': 'placeholder_stub', 'deduplicated': False}

        raw_push_name = '' if from_me else str(msg_obj.get('pushName') or (envelope or {}).get('pushName') or '').strip()
        if not raw_push_name:
            for jid in (remote_jid, remote_alt, norm_phone):
                j_str = str(jid or '').strip()
                if not j_str:
                    continue
                info = cmap.get(j_str.lower()) or cmap.get(j_str.split('@')[0].split(':')[0])
                if isinstance(info, dict) and info.get('push_name'):
                    raw_push_name = info['push_name']
                    break
        push_name = sanitize_whatsapp_text(raw_push_name)
        if push_name.lower() in ('unlinked contact', 'contact non lié', 'unknown', 'unknown number') or re.fullmatch(
            r'whatsapp\s*#\d+', push_name.lower()
        ):
            push_name = ''

        # Cache single inbound contact into alter3d.whatsapp.contact when a real JID + name/phone is present
        if not is_backfill and remote_jid and '@' in remote_jid and not self._is_ignored_evolution_jid(remote_jid) and 'alter3d.whatsapp.contact' in self.env:
            if norm_phone or push_name:
                Contact = self.env['alter3d.whatsapp.contact'].sudo()
                rjid_low = remote_jid.lower()
                cur_ct = Contact.search([('company_id', '=', self.company_id.id), ('remote_jid', '=', rjid_low)], limit=1)
                lid_hint = remote_jid.split('@')[0].split(':')[0] if rjid_low.endswith('@lid') else ''
                now_ct = fields.Datetime.now()
                if cur_ct:
                    ct_upd = {'last_synced_at': now_ct, 'session_id': self.id}
                    if norm_phone and norm_phone != (cur_ct.normalized_phone or ''):
                        ct_upd['normalized_phone'] = norm_phone
                    if push_name and push_name != (cur_ct.push_name or ''):
                        ct_upd['push_name'] = push_name
                    super(type(cur_ct), cur_ct).write(ct_upd)
                else:
                    super(type(Contact), Contact).create([{
                        'company_id': self.company_id.id,
                        'session_id': self.id,
                        'remote_jid': rjid_low,
                        'normalized_phone': norm_phone or False,
                        'lid_id': lid_hint or False,
                        'push_name': push_name or False,
                        'last_synced_at': now_ct,
                    }])

        # Extract raw @lid identifier ONLY when Evolution did not resolve a real phone number.
        # Never infer or substitute a customer phone from pushName on @lid messages.
        raw_lid_id = ''
        if not norm_phone:
            for cand_jid in (remote_jid, remote_alt, participant):
                c_str = str(cand_jid or '').strip()
                if c_str.lower().endswith('@lid'):
                    raw_lid_id = c_str.split('@')[0].split(':')[0].strip()
                    if raw_lid_id:
                        break
            if remote_jid.lower().endswith('@lid') and not raw_lid_id:
                return {'skipped': True, 'reason': 'invalid_lid', 'deduplicated': False}

        effective_key = dict(key) if key else {'id': provider_msg_id, 'fromMe': from_me, 'remoteJid': remote_jid}
        if not effective_key.get('id'):
            effective_key['id'] = provider_msg_id

        Message = self.env['alter3d.whatsapp.message'].sudo()
        # Replay-idempotent check scoped to session company (never trust payload company claims!)
        existing = Message.search([
            ('company_id', '=', self.company_id.id),
            '|', '|',
            ('idempotency_key', '=', idem_key),
            ('idempotency_key', '=', f'INBOUND-{provider_msg_id}'),
            ('provider_message_id', '=', provider_msg_id),
        ], limit=1)
        if existing:
            heal_vals = {}
            cur_ph = existing.recipient_phone or ''
            if norm_phone and (
                not cur_ph
                or cur_ph.lower().startswith('lid:')
                or not self._looks_like_real_phone_digits(cur_ph)
            ):
                heal_vals['recipient_phone'] = norm_phone
            elif not cur_ph and raw_lid_id:
                heal_vals['recipient_phone'] = f'lid:{raw_lid_id}'
            if push_name and (
                not existing.sender_display_name
                or existing.sender_display_name.strip().lower() in ('unlinked contact', 'contact non lié')
            ):
                heal_vals['sender_display_name'] = push_name
            if (existing.rendered_body or '').strip() in (
                '[Inbound Media/Event]',
                '[Image]',
                '[Video]',
                '[Voice Note]',
                '[Document]',
                '[Sticker]',
            ) and text_body:
                heal_vals['rendered_body'] = sanitize_whatsapp_text(text_body)
            if media_kind != 'none' and existing.attachment_kind == 'none':
                heal_vals['attachment_kind'] = 'voice_ogg_opus' if is_voice else media_kind
            if heal_vals:
                from .whatsapp_template_message import _WA_MSG_TOKEN
                existing._write_msg_guarded(heal_vals, _token=_WA_MSG_TOKEN)
            if media_kind != 'none' and not existing.document_attachment_id:
                if inline_b64:
                    try:
                        self._attach_inbound_media_bytes(
                            existing,
                            inline_b64,
                            declared_mime=media_mime,
                            declared_filename=media_fname,
                            declared_caption=media_caption,
                        )
                    except (ValidationError, AccessError):
                        pass
                else:
                    self._fetch_and_attach_live_media(
                        existing,
                        effective_key,
                        declared_mime=media_mime,
                        declared_filename=media_fname,
                        declared_caption=media_caption,
                        full_message=msg_obj,
                    )
            return {
                'deduplicated': True,
                'message_id': existing.id,
                'link_state': existing.inbound_link_state,
            }

        # Resolve company-scoped Customer strictly within session's company (PH-TC-05)
        Partner = self.env['res.partner'].sudo()
        matches = Partner.browse()
        if norm_phone:
            matches = Partner.search([
                ('company_id', '=', self.company_id.id),
                ('alter3d_partner_role', '=', 'customer'),
                '|',
                ('alter3d_phone_normalized', '=', norm_phone),
                ('alter3d_wa_phone_normalized', '=', norm_phone),
            ], order='id asc')
        elif raw_lid_id:
            matches = Partner.search([
                ('company_id', '=', self.company_id.id),
                ('alter3d_partner_role', '=', 'customer'),
                ('alter3d_wa_lid', '=', raw_lid_id),
            ], order='id asc')

        linked_partner = False
        if len(matches) == 1 and matches.alter3d_wa_link_state == 'linked':
            linked_partner = matches
            link_state = 'linked'
        elif len(matches) == 1:
            # Known phone or LID in same company -> suggested (does NOT auto-expose ERP data until linked)
            link_state = 'suggested'
        elif len(matches) > 1:
            link_state = 'conflict'
        else:
            link_state = 'unlinked'

        upper_text = text_body.upper().strip()
        opted_out_now = False
        stop_targets = matches if norm_phone else (matches if len(matches) == 1 else Partner.browse())
        if not from_me and upper_text in STOP_KEYWORDS:
            if norm_phone or raw_lid_id:
                self.env['alter3d.whatsapp.suppression'].sudo()._record_stop(
                    self.company_id.id,
                    norm_phone=norm_phone,
                    lid_id=raw_lid_id,
                    keyword=upper_text,
                    source='inbound_webhook',
                )
            if stop_targets:
                for partner_rec in stop_targets:
                    partner_rec._apply_wa_stop_opt_out_internal(keyword=upper_text, source='inbound_webhook')
                opted_out_now = True

        resolved_partner_phone = ''
        if not norm_phone and linked_partner:
            resolved_partner_phone = normalize_wa_phone(linked_partner.alter3d_wa_phone or linked_partner.phone or '')
        recipient_phone_val = norm_phone or resolved_partner_phone or (f'lid:{raw_lid_id}' if raw_lid_id else '0000000000')

        sent_at_val = False
        raw_ts = msg_obj.get('messageTimestamp')
        if raw_ts:
            try:
                ts_num = int(raw_ts)
                if ts_num > 10_000_000_000:
                    ts_num = ts_num // 1000
                if ts_num > 0:
                    sent_at_val = datetime.fromtimestamp(ts_num, tz=timezone.utc).replace(tzinfo=None)
            except (TypeError, ValueError, OSError):
                sent_at_val = False

        if is_voice:
            resolved_att_kind = 'audio' if media_kind == 'audio' else 'voice_ogg_opus'
        elif media_kind != 'none':
            resolved_att_kind = media_kind
        else:
            resolved_att_kind = 'none'

        clean_rendered = sanitize_whatsapp_text(text_body).strip()
        if not clean_rendered:
            fallback_by_kind = {
                'image': 'Photo',
                'video': 'Vidéo',
                'audio': 'Message vocal',
                'voice_ogg_opus': 'Message vocal',
                'document': 'Document',
            }
            clean_rendered = fallback_by_kind.get(resolved_att_kind, 'Message')

        vals = {
            'company_id': self.company_id.id,
            'session_id': self.id,
            'partner_id': linked_partner.id if linked_partner else False,
            'direction': 'outbound' if from_me else 'inbound',
            'message_category': 'transactional',
            'template_family': 'order_ready' if from_me else 'inbound_reply',
            'recipient_phone': recipient_phone_val,
            'sender_display_name': push_name or False,
            'rendered_body': clean_rendered,
            'idempotency_key': idem_key,
            'provider_message_id': provider_msg_id,
            'inbound_link_state': link_state,
            'is_read_in_erp': True if from_me else False,
            'is_synthetic': self.transport_mode != 'live',
            'state': 'sent' if from_me else 'received',
            'is_voice_note': is_voice,
            'attachment_kind': resolved_att_kind,
            'media_mimetype': media_mime or False,
            'media_filename': media_fname or False,
            'media_caption': sanitize_whatsapp_text(media_caption) if media_caption else False,
            'voice_duration_sec': voice_dur if is_voice and voice_dur > 0 else 0.0,
        }
        if sent_at_val:
            vals['sent_at'] = sent_at_val

        msg = Message._create_inbound_message_internal(vals)
        if media_kind != 'none':
            if inline_b64:
                try:
                    self._attach_inbound_media_bytes(
                        msg,
                        inline_b64,
                        declared_mime=media_mime,
                        declared_filename=media_fname,
                        declared_caption=media_caption,
                    )
                except (ValidationError, AccessError):
                    pass
            else:
                self._fetch_and_attach_live_media(
                    msg,
                    effective_key,
                    declared_mime=media_mime,
                    declared_filename=media_fname,
                    declared_caption=media_caption,
                    full_message=msg_obj,
                )

        onboarding_rec = False
        if 'alter3d.whatsapp.onboarding' in self.env:
            Onb = self.env['alter3d.whatsapp.onboarding'].sudo()
            if from_me and not idem_key.startswith('ONBOARD-'):
                Onb._pause_by_human_for_thread(
                    self.company_id.id,
                    norm_phone=norm_phone,
                    lid_id=raw_lid_id,
                    remote_jid=remote_jid,
                    recipient_phone=recipient_phone_val,
                )
            elif (
                not from_me
                and not is_backfill
                and self.auto_onboarding_enabled
                and link_state == 'unlinked'
                and upper_text not in STOP_KEYWORDS
            ):
                onboarding_rec = Onb._maybe_trigger_for_first_inbound(
                    session=self,
                    recipient_phone_val=recipient_phone_val,
                    norm_phone=norm_phone,
                    lid_id=raw_lid_id,
                    remote_jid=remote_jid,
                    push_name=push_name,
                )

        if not is_backfill:
            self._notify_wa_bus_update()
        return {
            'deduplicated': False,
            'message_id': msg.id,
            'link_state': link_state,
            'opt_out_applied': opted_out_now,
            'direction': vals['direction'],
            'onboarding_id': onboarding_rec.id if onboarding_rec else False,
        }

    def process_inbound_webhook(self, raw_body_bytes, signature_header='', shared_secret_header=''):
        """Authenticate Evolution webhook, deduplicate replay, handle STOP opt-out, and quarantine unknown phones."""
        self.ensure_one()
        # Step 1: Verify HMAC/shared secret BEFORE parsing or touching any DB row (RC-5)!
        self.verify_webhook_signature(
            raw_body_bytes=raw_body_bytes,
            signature_header=signature_header,
            shared_secret_header=shared_secret_header,
        )
        body_bytes = raw_body_bytes if isinstance(raw_body_bytes, (bytes, bytearray)) else str(raw_body_bytes or '').encode('utf-8')
        try:
            payload = json.loads(bytes(body_bytes).decode('utf-8'))
        except Exception:
            raise ValidationError(_('Invalid JSON webhook payload.')) from None

        if not isinstance(payload, dict):
            raise ValidationError(_('Webhook JSON root must be an object.'))

        event_raw = str(payload.get('event') or '').strip().lower().replace('_', '.')
        data = payload.get('data')

        # Handle Evolution v2 connection.update envelope
        if event_raw == 'connection.update':
            data_dict = data if isinstance(data, dict) else {}
            inst_dict = data_dict.get('instance') if isinstance(data_dict.get('instance'), dict) else {}
            raw_conn = str(
                data_dict.get('state')
                or data_dict.get('connectionStatus')
                or inst_dict.get('state')
                or payload.get('state')
                or ''
            ).strip().lower()
            state_map = {
                'open': 'connected',
                'connected': 'connected',
                'connecting': 'qr_pending',
                'qr': 'qr_pending',
                'close': 'disconnected',
                'closed': 'disconnected',
                'disconnected': 'disconnected',
            }
            mapped = state_map.get(raw_conn)
            updates = {}
            if mapped and self.session_state != 'quarantined_post_restore' and mapped != self.session_state:
                updates['session_state'] = mapped
            sender_jid = str(payload.get('sender') or data_dict.get('wuid') or data_dict.get('ownerJid') or '').strip()
            if sender_jid:
                norm_sender = normalize_wa_phone(sender_jid.split('@')[0].split(':')[0])
                if norm_sender and not self.sudo().sender_phone:
                    updates['sender_phone'] = norm_sender
            if updates:
                self._write_session_guarded(updates, _token=_WA_SESSION_TOKEN)
                self._notify_wa_bus_update()
            return {
                'event': 'connection.update',
                'session_state': self.session_state,
                'deduplicated': False,
            }

        # Handle Evolution v2 contacts/chats live upsert & update webhooks (capped per payload)
        if event_raw in ('contacts.upsert', 'contacts.update', 'chats.upsert', 'chats.update'):
            if event_raw in ('contacts.update', 'chats.update') and not odoo.tools.config.get('test_enable'):
                self.env.cr.execute(
                    'SELECT pg_try_advisory_xact_lock(%s, %s)',
                    (_WA_SYNC_ADVISORY_LOCK_NS + 1, int(self.company_id.id)),
                )
                lock_row = self.env.cr.fetchone()
                if not (lock_row and lock_row[0]):
                    return {
                        'event': event_raw,
                        'synced': False,
                        'deferred_busy': True,
                        'deduplicated': False,
                    }
            if isinstance(data, dict):
                data_list = [data]
            elif isinstance(data, list):
                data_list = [x for x in data if isinstance(x, dict)][:500]
            else:
                data_list = []
            if data_list:
                self._upsert_evolution_contacts_and_heal_messages(
                    contacts_resp=data_list if event_raw.startswith('contacts.') else None,
                    chats_resp=data_list if event_raw.startswith('chats.') else None,
                )
                self._notify_wa_bus_update()
            return {
                'event': event_raw,
                'synced': bool(data_list),
                'count': len(data_list),
                'deduplicated': False,
            }

        # Evolution v2 envelope (messages.upsert / send.message) vs synthetic flat payload
        if event_raw in ('messages.upsert', 'send.message', 'messages.update') or (isinstance(data, (dict, list)) and 'event' in payload):
            if isinstance(data, list):
                items = [x for x in data if isinstance(x, dict)][:100]
            elif isinstance(data, dict) and isinstance(data.get('messages'), list):
                items = [x for x in data['messages'] if isinstance(x, dict)][:100]
            elif isinstance(data, dict):
                items = [data]
            else:
                items = []
            if not items:
                return {'skipped': True, 'reason': 'empty_event_data', 'deduplicated': False}
            results = [self._ingest_evolution_message_item(item, envelope=payload, is_backfill=False) for item in items]
            return results[0] if len(results) == 1 else {'batch': True, 'count': len(results), 'results': results}

        # Legacy/synthetic flat payload
        return self._ingest_evolution_message_item(payload, envelope=payload, is_backfill=False)

    @api.private
    def _sync_evolution_live_internal(self):
        """Server-internal Evolution live sync (instances, webhook registration, and message backfill)."""
        if odoo.tools.config.get('test_enable'):
            return {'skipped': True, 'reason': 'test_enable', 'synced_messages': 0}

        total_synced = 0
        updated_sessions = 0
        locked_companies = {}
        for rec in self:
            if rec.transport_mode != 'live' or not rec.sudo().live_authorized:
                continue
            cid = int(rec.company_id.id)
            if cid not in locked_companies:
                self.env.cr.execute(
                    'SELECT pg_try_advisory_xact_lock(%s, %s)',
                    (_WA_SYNC_ADVISORY_LOCK_NS, cid),
                )
                row = self.env.cr.fetchone()
                locked_companies[cid] = bool(row and row[0])
            if not locked_companies[cid]:
                continue

            api_key, secrets_map = rec._resolve_evolution_api_key()
            if not api_key:
                continue

            try:
                with self.env.cr.savepoint():
                    # Ensure webhook_hmac_secret is populated with a strong random secret if blank
                    wh_secret = (secrets_map.get('webhook_secret') or '').strip()
                    if not wh_secret:
                        wh_secret = secrets.token_hex(24)
                        rec._write_session_guarded({'webhook_hmac_secret': wh_secret}, _token=_WA_SESSION_TOKEN)

                    sentinels = (api_key, wh_secret)
                    state_changed = False

                    # 1. Fetch instance status & phone
                    instances = rec._evolution_http_json('GET', '/instance/fetchInstances', api_key=api_key, extra_sentinels=sentinels)
                    inst_list = instances if isinstance(instances, list) else (instances.get('instances') or [] if isinstance(instances, dict) else [])
                    matched = None
                    for item in inst_list:
                        if not isinstance(item, dict):
                            continue
                        iname = item.get('name') or (item.get('instance') or {}).get('instanceName')
                        if iname == rec.instance_name:
                            matched = item
                            break

                    if matched:
                        raw_conn = str(
                            matched.get('connectionStatus')
                            or (matched.get('instance') or {}).get('state')
                            or matched.get('state')
                            or ''
                        ).strip().lower()
                        conn_map = {
                            'open': 'connected',
                            'connected': 'connected',
                            'connecting': 'qr_pending',
                            'close': 'disconnected',
                            'closed': 'disconnected',
                        }
                        mapped_state = conn_map.get(raw_conn)
                        sess_updates = {}
                        if mapped_state and rec.session_state != 'quarantined_post_restore' and mapped_state != rec.session_state:
                            sess_updates['session_state'] = mapped_state
                        owner_jid = str(matched.get('ownerJid') or matched.get('number') or '').strip()
                        if owner_jid:
                            norm_owner = normalize_wa_phone(owner_jid.split('@')[0].split(':')[0])
                            if norm_owner and norm_owner != (rec.sudo().sender_phone or ''):
                                sess_updates['sender_phone'] = norm_owner
                        prof_name = sanitize_whatsapp_text(
                            str(matched.get('profileName') or (matched.get('instance') or {}).get('profileName') or '').strip()
                        )
                        if prof_name and prof_name != (rec.sudo().sender_push_name or ''):
                            sess_updates['sender_push_name'] = prof_name
                        if sess_updates:
                            rec._write_session_guarded(sess_updates, _token=_WA_SESSION_TOKEN)
                            state_changed = True
                            updated_sessions += 1

                    # 1b. Sync live Evolution instance settings (/settings/find/{instance})
                    try:
                        cur_settings = rec._evolution_http_json(
                            'GET', f'/settings/find/{rec.instance_name}', api_key=api_key, extra_sentinels=sentinels
                        )
                        if isinstance(cur_settings, dict):
                            sobj = cur_settings.get('settings') if isinstance(cur_settings.get('settings'), dict) else cur_settings
                            setting_updates = {}
                            if 'readMessages' in sobj or 'readReceipts' in sobj:
                                val = bool(sobj.get('readMessages') if 'readMessages' in sobj else sobj.get('readReceipts'))
                                if val != bool(rec.evo_read_receipts):
                                    setting_updates['evo_read_receipts'] = val
                            if 'alwaysOnline' in sobj and bool(sobj.get('alwaysOnline')) != bool(rec.evo_always_online):
                                setting_updates['evo_always_online'] = bool(sobj.get('alwaysOnline'))
                            if 'rejectCall' in sobj and bool(sobj.get('rejectCall')) != bool(rec.evo_reject_calls):
                                setting_updates['evo_reject_calls'] = bool(sobj.get('rejectCall'))
                            if setting_updates:
                                rec._write_session_guarded(setting_updates, _token=_WA_SESSION_TOKEN)
                    except ValidationError:
                        pass

                    # 2. Ensure Evolution webhook points to http://odoo-dev:8069/alter3d/whatsapp/webhook/{session.id}
                    # Evolution v2.2.3 DTO reads webhook.base64 & webhook.byEvents; include both names for v2.2/v2.3 compatibility
                    target_wh_url = f'http://odoo-dev:8069/alter3d/whatsapp/webhook/{rec.id}'
                    needs_wh_set = True
                    try:
                        cur_wh = rec._evolution_http_json(
                            'GET', f'/webhook/find/{rec.instance_name}', api_key=api_key, extra_sentinels=sentinels
                        )
                        if isinstance(cur_wh, dict):
                            wh_obj = cur_wh.get('webhook') if isinstance(cur_wh.get('webhook'), dict) else cur_wh
                            cur_headers = wh_obj.get('headers') if isinstance(wh_obj.get('headers'), dict) else {}
                            cur_events = {str(e).strip().upper() for e in (wh_obj.get('events') or []) if e}
                            if (
                                wh_obj.get('enabled')
                                and wh_obj.get('url') == target_wh_url
                                and bool(wh_obj.get('webhookBase64') or wh_obj.get('base64'))
                                and cur_headers.get('X-Webhook-Secret') == wh_secret
                                and set(_WA_EVO_WEBHOOK_EVENTS).issubset(cur_events)
                            ):
                                needs_wh_set = False
                    except ValidationError:
                        needs_wh_set = True

                    if needs_wh_set:
                        wh_payload = {
                            'webhook': {
                                'enabled': True,
                                'url': target_wh_url,
                                'byEvents': False,
                                'webhookByEvents': False,
                                'base64': True,
                                'webhookBase64': True,
                                'headers': {'X-Webhook-Secret': wh_secret},
                                'events': list(_WA_EVO_WEBHOOK_EVENTS),
                            }
                        }
                        rec._evolution_http_json(
                            'POST',
                            f'/webhook/set/{rec.instance_name}',
                            payload=wh_payload,
                            api_key=api_key,
                            extra_sentinels=sentinels,
                        )

                    # 3. Query Evolution contacts (/chat/findContacts/{instance}) & active chats (/chat/findChats/{instance})
                    contacts_resp = {}
                    try:
                        contacts_resp = rec._evolution_http_json(
                            'POST',
                            f'/chat/findContacts/{rec.instance_name}',
                            payload={'where': {}},
                            api_key=api_key,
                            extra_sentinels=sentinels,
                        )
                    except ValidationError:
                        contacts_resp = {}

                    chats_resp = {}
                    try:
                        chats_resp = rec._evolution_http_json(
                            'POST',
                            f'/chat/findChats/{rec.instance_name}',
                            payload={'where': {}},
                            api_key=api_key,
                            extra_sentinels=sentinels,
                        )
                    except ValidationError:
                        try:
                            chats_resp = rec._evolution_http_json(
                                'GET',
                                f'/chat/findChats/{rec.instance_name}',
                                api_key=api_key,
                                extra_sentinels=sentinels,
                            )
                        except ValidationError:
                            chats_resp = {}

                    # 4. Backfill latest 80 messages idempotently with contact & media mapping
                    msg_resp = rec._evolution_http_json(
                        'POST',
                        f'/chat/findMessages/{rec.instance_name}',
                        payload={'where': {}, 'limit': 80},
                        api_key=api_key,
                        extra_sentinels=sentinels,
                    )
                    records = []
                    if isinstance(msg_resp, list):
                        records = msg_resp
                    elif isinstance(msg_resp, dict):
                        if isinstance(msg_resp.get('messages'), dict) and isinstance(msg_resp['messages'].get('records'), list):
                            records = msg_resp['messages']['records']
                        elif isinstance(msg_resp.get('records'), list):
                            records = msg_resp['records']
                        elif isinstance(msg_resp.get('messages'), list):
                            records = msg_resp['messages']

                    records_sorted = sorted(
                        [r for r in records if isinstance(r, dict)],
                        key=lambda r: int(r.get('messageTimestamp') or 0),
                    )
                    contact_map = rec._upsert_evolution_contacts_and_heal_messages(
                        contacts_resp=contacts_resp,
                        chats_resp=chats_resp,
                        msg_records=records_sorted,
                    )

                    new_in_session = 0
                    for item in records_sorted:
                        try:
                            with self.env.cr.savepoint():
                                ing = rec._ingest_evolution_message_item(
                                    item, envelope={}, is_backfill=True, contact_map=contact_map
                                )
                            if not ing.get('deduplicated') and not ing.get('skipped'):
                                new_in_session += 1
                                total_synced += 1
                        except ValidationError:
                            continue

                    # Backfill missing recent media attachments (< 48h; older CDN links are expired and retryable manually)
                    media_cutoff = fields.Datetime.now() - timedelta(hours=48)
                    missing_media_msgs = self.env['alter3d.whatsapp.message'].sudo().search([
                        ('company_id', '=', rec.company_id.id),
                        ('session_id', '=', rec.id),
                        ('is_synthetic', '=', False),
                        ('document_attachment_id', '=', False),
                        ('provider_message_id', '!=', False),
                        ('create_date', '>=', media_cutoff),
                        ('attachment_kind', 'in', ('image', 'video', 'audio', 'voice_ogg_opus', 'document')),
                    ], order='id desc', limit=15)
                    now_mono = time.monotonic()
                    attempted_media = 0
                    for mm in missing_media_msgs:
                        if attempted_media >= 3:
                            break
                        cd_key = (cid, mm.id)
                        with _WA_MEDIA_COOLDOWN_LOCK:
                            if now_mono < _WA_MEDIA_BACKFILL_COOLDOWN.get(cd_key, 0.0):
                                continue
                        attempted_media += 1
                        attached = False
                        for key_cand in rec._build_evolution_media_key_candidates(mm):
                            attached = rec._fetch_and_attach_live_media(
                                mm,
                                key_cand,
                                declared_mime=mm.media_mimetype or '',
                                declared_filename=mm.media_filename or '',
                                declared_caption=mm.media_caption or '',
                            )
                            if attached:
                                break
                        if not attached:
                            with _WA_MEDIA_COOLDOWN_LOCK:
                                _WA_MEDIA_BACKFILL_COOLDOWN[cd_key] = now_mono + 900.0

                    if new_in_session > 0 or state_changed:
                        rec._notify_wa_bus_update()
            except PG_CONCURRENCY_ERRORS_TO_RETRY:
                _logger.warning('WhatsApp live sync deferred due to concurrent transaction on session %s', rec.id)
                continue
            except Exception as exc:
                _logger.warning(
                    'WhatsApp live sync deferred on session %s: %s',
                    rec.id,
                    sanitize_whatsapp_text(str(exc), extra_sentinels=(api_key,)),
                )
                continue

        return {
            'skipped': False,
            'synced_messages': total_synced,
            'updated_sessions': updated_sessions,
        }

    @api.model
    @api.private
    def _sync_live_from_evolution(self, company_id, throttle_sec=15):
        """Throttled best-effort live sync with Evolution API for dashboard / WhatsApp Web."""
        if odoo.tools.config.get('test_enable') or not company_id:
            return {'skipped': True, 'reason': 'test_or_no_company'}
        now_ts = time.time()
        cache_attr = '_alter3d_wa_sync_ts'
        cache = getattr(self.env.registry, cache_attr, None)
        if cache is None:
            cache = {}
            setattr(self.env.registry, cache_attr, cache)
        last_ts = cache.get(int(company_id), 0.0)
        if throttle_sec and (now_ts - last_ts) < float(throttle_sec):
            return {'skipped': True, 'reason': 'throttled'}
        cache[int(company_id)] = now_ts
        try:
            with self.env.cr.savepoint():
                live_sessions = self.sudo().search([
                    ('company_id', '=', int(company_id)),
                    ('active', '=', True),
                    ('transport_mode', '=', 'live'),
                    ('live_authorized', '=', True),
                ])
                if not live_sessions:
                    return {'skipped': True, 'reason': 'no_live_sessions'}
                return live_sessions._sync_evolution_live_internal()
        except Exception as exc:
            _logger.warning('Best-effort Evolution live sync deferred: %s', sanitize_whatsapp_text(str(exc)))
            return {'skipped': True, 'reason': 'sync_error'}

    @api.private
    def _get_live_qr_payload(self):
        """Fetch live connection state and QR code (data URI + pairing code) from Evolution API."""
        self.ensure_one()
        # Trigger fresh status pull first inside savepoint so transient sync errors never abort caller cursor
        if not odoo.tools.config.get('test_enable') and self.transport_mode == 'live' and self.sudo().live_authorized:
            try:
                with self.env.cr.savepoint():
                    self._sync_evolution_live_internal()
            except Exception:
                pass
        state_val = self.session_state or 'disconnected'
        phone_disp = format_wa_phone_display(self.sudo().sender_phone or '')
        if state_val == 'connected':
            return {
                'session_id': self.id,
                'name': self.name,
                'state': 'connected',
                'phone_display': phone_disp,
                'base64': '',
                'pairingCode': '',
                'message': _('Connected and syncing live.'),
            }
        if odoo.tools.config.get('test_enable') or self.transport_mode != 'live' or not self.sudo().live_authorized:
            return {
                'session_id': self.id,
                'name': self.name,
                'state': state_val,
                'phone_display': phone_disp,
                'base64': '',
                'pairingCode': '',
                'message': _('Simulation or unauthorized live transport.'),
            }
        api_key, secrets_map = self._resolve_evolution_api_key()
        if not api_key:
            return {
                'session_id': self.id,
                'name': self.name,
                'state': state_val,
                'phone_display': phone_disp,
                'base64': '',
                'pairingCode': '',
                'message': _('Evolution API key is not configured.'),
            }
        sentinels = (api_key, secrets_map.get('webhook_secret') or '')
        try:
            resp = self._evolution_http_json(
                'GET',
                f'/instance/connect/{self.instance_name}',
                api_key=api_key,
                extra_sentinels=sentinels,
            )
        except Exception as exc:
            return {
                'session_id': self.id,
                'name': self.name,
                'state': state_val,
                'phone_display': phone_disp,
                'base64': '',
                'pairingCode': '',
                'message': str(exc),
            }
        data = resp if isinstance(resp, dict) else {}
        qr_b64 = str(data.get('base64') or (data.get('qrcode') or {}).get('base64') or '').strip()
        if qr_b64 and not qr_b64.startswith('data:image'):
            qr_b64 = f'data:image/png;base64,{qr_b64}'
        pairing_code = str(data.get('pairingCode') or data.get('code') or '').strip()
        return {
            'session_id': self.id,
            'name': self.name,
            'state': 'qr_pending' if qr_b64 else state_val,
            'phone_display': phone_disp,
            'base64': qr_b64,
            'pairingCode': pairing_code if not qr_b64 else str(data.get('pairingCode') or '').strip(),
            'message': '' if qr_b64 else _('Waiting for QR from Evolution API. Click Refresh Status.'),
        }

    def action_sync_evolution_live(self):
        """Live Evolution sync action (strictly skipped under test_enable or simulation transport)."""
        for rec in self:
            if not self.env.su and self.env.uid != SUPERUSER_ID:
                self.env['alter3d.whatsapp.message']._assert_wa_action_caller(
                    rec.company_id,
                    (
                        'alter3d_security.group_alter3d_owner',
                        'alter3d_security.group_alter3d_manager',
                        'alter3d_security.group_alter3d_sales',
                        'alter3d_security.group_alter3d_shipping',
                    ),
                )
        if odoo.tools.config.get('test_enable'):
            return {'skipped': True, 'reason': 'test_enable', 'synced_messages': 0}
        return self._sync_evolution_live_internal()

    def action_sync_evolution_live_button(self):
        """Form button entry point returning True so Odoo 19 clean_action never warns on stats dict keys."""
        self.action_sync_evolution_live()
        return True

    @api.model
    def rpc_get_wa_parameters_state(self):
        """Return Line 1 (Amine) & Line 2 (Chahine) status cards, Evolution settings, and demo message count."""
        cid = self.env.company.id
        self.env['alter3d.whatsapp.message']._assert_wa_action_caller(
            cid,
            (
                'alter3d_security.group_alter3d_owner',
                'alter3d_security.group_alter3d_manager',
                'alter3d_security.group_alter3d_sales',
                'alter3d_security.group_alter3d_shipping',
            ),
        )
        user = self.env.user
        is_owner = bool(self.env.su or user.has_group('alter3d_security.group_alter3d_owner'))
        is_primary_owner = self._is_primary_owner_user(cid, user=user)
        can_manage_lines = bool(is_owner or user.has_group('alter3d_security.group_alter3d_manager'))
        co = self.env.company
        cf1 = getattr(co, 'alter3d_cofounder_1_name', None) or 'Chamil AMINE'
        cf2 = getattr(co, 'alter3d_cofounder_2_name', None) or 'Cherouat Chahine'

        visible_ids = self._visible_session_ids_for_user(cid, user=user)
        sess_recs = self.sudo().browse(visible_ids)

        def _initials(txt):
            parts = [p[0].upper() for p in str(txt or '').split() if p and p[0].isalnum()]
            return ''.join(parts[:2]) or 'WA'

        by_slot = {}
        extra_lines = []
        for s in sess_recs:
            slot = s.line_slot or 'line_1_owner'
            founder_default = cf1 if slot == 'line_1_owner' else (cf2 if slot == 'line_2_partner' else s.name)
            push_nm = (s.sender_push_name or '').strip() or founder_default
            card = {
                'id': s.id,
                'exists_in_db': True,
                'name': s.name,
                'line_slot': slot,
                'visibility_mode': s.visibility_mode or 'shared_company',
                'auto_onboarding_enabled': bool(s.auto_onboarding_enabled),
                'slot_badge': 'Ligne 1 · Amine' if slot == 'line_1_owner' else (
                    'Ligne 2 · Chahine' if slot == 'line_2_partner' else 'Ligne sup.'
                ),
                'founder_name': founder_default,
                'push_name': push_nm,
                'initials': _initials(push_nm),
                'phone_display': format_wa_phone_display(s.sender_phone or ''),
                'instance_name': s.instance_name or '',
                'transport_mode': s.transport_mode,
                'live_authorized': bool(s.live_authorized),
                'state': s.session_state or 'disconnected',
                'read_receipts': bool(s.evo_read_receipts),
                'always_online': bool(s.evo_always_online),
                'reject_calls': bool(s.evo_reject_calls),
            }
            if slot in ('line_1_owner', 'line_2_partner') and slot not in by_slot:
                by_slot[slot] = card
            else:
                extra_lines.append(card)

        lines = []
        slot_defs = [('line_2_partner', 'Ligne 2 · Chahine', cf2)]
        if is_primary_owner or 'line_1_owner' in by_slot:
            slot_defs.insert(0, ('line_1_owner', 'Ligne 1 · Amine', cf1))
        for slot_key, badge_lbl, founder_nm in slot_defs:
            if slot_key in by_slot:
                lines.append(by_slot[slot_key])
            else:
                lines.append({
                    'id': 0,
                    'exists_in_db': False,
                    'name': badge_lbl,
                    'line_slot': slot_key,
                    'visibility_mode': 'private_primary_owner' if slot_key == 'line_1_owner' else 'shared_company',
                    'auto_onboarding_enabled': True,
                    'slot_badge': badge_lbl,
                    'founder_name': founder_nm,
                    'push_name': founder_nm,
                    'initials': _initials(founder_nm),
                    'phone_display': '',
                    'instance_name': '',
                    'transport_mode': 'simulation',
                    'live_authorized': False,
                    'state': 'disconnected',
                    'read_receipts': True,
                    'always_online': False,
                    'reject_calls': False,
                })
        lines.extend(extra_lines)

        demo_count = self.env['alter3d.whatsapp.message']._count_non_live_demo_messages(cid)

        # Google Drive Encrypted Offsite Backup & Private WhatsApp Media Storage Summary (scoped to visible lines)
        att_msg_dom = [
            ('company_id', '=', cid),
            ('document_attachment_id', '!=', False),
        ]
        if not is_primary_owner:
            att_msg_dom.append(('session_id', 'in', visible_ids or [0]))
        wa_msgs_with_att = self.env['alter3d.whatsapp.message'].sudo().search(att_msg_dom)
        private_atts = wa_msgs_with_att.mapped('document_attachment_id').filtered(
            lambda a: not a.public and (not a.company_id or a.company_id.id == cid)
        )
        wa_media_count = len(private_atts)
        wa_media_bytes = sum(int(a.file_size or 0) for a in private_atts)
        wa_media_mb = round(wa_media_bytes / (1024.0 * 1024.0), 2)
        synced_contacts_count = (
            self.env['alter3d.whatsapp.contact'].sudo().search_count([('company_id', '=', cid)])
            if 'alter3d.whatsapp.contact' in self.env
            else 0
        )

        offsite_status = 'local_only'
        offsite_encrypted = False
        last_backup_ref = ''
        last_backup_at = ''
        last_media_backup_at = ''
        if 'alter3d.backup.run' in self.env:
            BkpRun = self.env['alter3d.backup.run'].sudo()
            latest_bkp = BkpRun.search([
                ('company_id', '=', cid),
                ('state', 'in', ('completed', 'verified_restored')),
            ], order='completed_at desc, id desc', limit=1)
            latest_media_bkp = BkpRun.search([
                ('company_id', '=', cid),
                ('backup_tier', '=', 'nightly_media_2am'),
                ('state', 'in', ('completed', 'verified_restored')),
            ], order='completed_at desc, id desc', limit=1)
            if latest_bkp:
                offsite_status = latest_bkp.offsite_status or 'local_only'
                offsite_encrypted = bool(latest_bkp.offsite_encrypted)
                last_backup_ref = latest_bkp.name or ''
                last_backup_at = fields.Datetime.to_string(latest_bkp.completed_at) if latest_bkp.completed_at else ''
            if latest_media_bkp and latest_media_bkp.completed_at:
                last_media_backup_at = fields.Datetime.to_string(latest_media_bkp.completed_at)

        gdrive_storage = {
            'offsite_status': offsite_status,
            'offsite_encrypted': offsite_encrypted,
            'encryption_cipher': 'AES-256-GCM',
            'last_backup_ref': last_backup_ref,
            'last_backup_at': last_backup_at,
            'last_media_backup_at': last_media_backup_at,
            'wa_media_count': wa_media_count,
            'wa_media_size_bytes': wa_media_bytes,
            'wa_media_size_mb': wa_media_mb,
            'synced_contacts_count': synced_contacts_count,
        }

        return {
            'company_id': cid,
            'company_name': co.name,
            'can_manage_lines': can_manage_lines,
            'can_purge_demo': is_owner,
            'demo_messages_count': demo_count,
            'synced_contacts_count': synced_contacts_count,
            'gdrive_storage': gdrive_storage,
            'lines': lines,
        }

    @api.model
    def rpc_update_wa_instance_settings(self, session_id, settings_vals=None):
        """Update Read Receipts, Always Online, and Reject Calls (syncing to Evolution API when live)."""
        cid = self.env.company.id
        self.env['alter3d.whatsapp.message']._assert_wa_action_caller(
            cid,
            (
                'alter3d_security.group_alter3d_owner',
                'alter3d_security.group_alter3d_manager',
            ),
        )
        if isinstance(session_id, bool):
            raise ValidationError(_('Invalid WhatsApp session identifier.'))
        try:
            sid_int = int(session_id or 0)
        except (TypeError, ValueError) as exc:
            raise ValidationError(_('Invalid WhatsApp session identifier.')) from exc
        sess = self.sudo().browse(sid_int)
        if not sess.exists() or sess.company_id.id != cid:
            raise ValidationError(_('WhatsApp session not found in your active company.'))
        self._assert_session_visible_to_user(sess)

        raw = settings_vals if isinstance(settings_vals, dict) else {}
        updates = {}
        if 'read_receipts' in raw:
            updates['evo_read_receipts'] = bool(raw['read_receipts'])
        if 'always_online' in raw:
            updates['evo_always_online'] = bool(raw['always_online'])
        if 'reject_calls' in raw:
            updates['evo_reject_calls'] = bool(raw['reject_calls'])

        if updates:
            sess._write_session_guarded(updates, _token=_WA_SESSION_TOKEN)

        synced_live = False
        if (
            updates
            and not odoo.tools.config.get('test_enable')
            and sess.transport_mode == 'live'
            and sess.live_authorized
        ):
            api_key, secrets_map = sess._resolve_evolution_api_key()
            if api_key:
                sentinels = (api_key, secrets_map.get('webhook_secret') or '')
                base_settings = {
                    'rejectCall': bool(sess.evo_reject_calls),
                    'msgCall': '',
                    'groupsIgnore': True,
                    'alwaysOnline': bool(sess.evo_always_online),
                    'readMessages': bool(sess.evo_read_receipts),
                    'readStatus': False,
                    'syncFullHistory': False,
                }
                try:
                    cur = sess._evolution_http_json(
                        'GET', f'/settings/find/{sess.instance_name}', api_key=api_key, extra_sentinels=sentinels
                    )
                    if isinstance(cur, dict):
                        cobj = cur.get('settings') if isinstance(cur.get('settings'), dict) else cur
                        for keep_k in ('msgCall', 'groupsIgnore', 'readStatus', 'syncFullHistory'):
                            if keep_k in cobj:
                                base_settings[keep_k] = cobj[keep_k]
                except ValidationError:
                    pass
                sess._evolution_http_json(
                    'POST',
                    f'/settings/set/{sess.instance_name}',
                    payload=base_settings,
                    api_key=api_key,
                    extra_sentinels=sentinels,
                )
                synced_live = True

        self.env['alter3d.audit.log'].log_event(
            company=sess.company_id,
            event_code='WA_INSTANCE_SETTINGS_UPDATED',
            summary=f'WhatsApp instance settings updated on {sess.name}',
            res_model=sess._name,
            res_id=sess.id,
            details={
                'session_id': sess.id,
                'read_receipts': bool(sess.evo_read_receipts),
                'always_online': bool(sess.evo_always_online),
                'reject_calls': bool(sess.evo_reject_calls),
                'synced_live': synced_live,
            },
        )
        res = self.rpc_get_wa_parameters_state()
        res['synced_live'] = synced_live
        return res

    @api.model
    def rpc_wa_session_action(self, session_id, action_name):
        """Execute in-app Line action: sync_now, restart, or logout (strictly guarded)."""
        cid = self.env.company.id
        act = str(action_name or '').strip().lower()
        if act not in ('sync_now', 'restart', 'logout'):
            raise ValidationError(_('Unsupported WhatsApp session action.'))

        if act == 'logout':
            self.env['alter3d.security.settings']._assert_operational_owner(cid)
        elif act == 'restart':
            self.env['alter3d.whatsapp.message']._assert_wa_action_caller(
                cid,
                ('alter3d_security.group_alter3d_owner', 'alter3d_security.group_alter3d_manager'),
            )
        else:
            self.env['alter3d.whatsapp.message']._assert_wa_action_caller(
                cid,
                (
                    'alter3d_security.group_alter3d_owner',
                    'alter3d_security.group_alter3d_manager',
                    'alter3d_security.group_alter3d_sales',
                    'alter3d_security.group_alter3d_shipping',
                ),
            )

        if isinstance(session_id, bool):
            raise ValidationError(_('Invalid WhatsApp session identifier.'))
        try:
            sid_int = int(session_id or 0)
        except (TypeError, ValueError) as exc:
            raise ValidationError(_('Invalid WhatsApp session identifier.')) from exc
        sess = self.sudo().browse(sid_int)
        if not sess.exists() or sess.company_id.id != cid:
            raise ValidationError(_('WhatsApp session not found in your active company.'))
        self._assert_session_visible_to_user(sess)

        is_live_ready = (
            not odoo.tools.config.get('test_enable')
            and sess.transport_mode == 'live'
            and sess.live_authorized
        )

        if act == 'sync_now':
            if is_live_ready:
                sess._sync_evolution_live_internal()
            sess._notify_wa_bus_update()
        elif act == 'restart':
            if is_live_ready:
                api_key, secrets_map = sess._resolve_evolution_api_key()
                if api_key:
                    sentinels = (api_key, secrets_map.get('webhook_secret') or '')
                    try:
                        sess._evolution_http_json(
                            'PUT', f'/instance/restart/{sess.instance_name}', api_key=api_key, extra_sentinels=sentinels
                        )
                    except ValidationError:
                        sess._evolution_http_json(
                            'POST', f'/instance/restart/{sess.instance_name}', api_key=api_key, extra_sentinels=sentinels
                        )
                    sess._sync_evolution_live_internal()
            self.env['alter3d.audit.log'].log_event(
                company=sess.company_id,
                event_code='WA_SESSION_RESTARTED',
                summary=f'WhatsApp session restart requested on {sess.name}',
                res_model=sess._name,
                res_id=sess.id,
                details={'session_id': sess.id, 'transport_mode': sess.transport_mode},
            )
        elif act == 'logout':
            if is_live_ready:
                api_key, secrets_map = sess._resolve_evolution_api_key()
                if api_key:
                    sentinels = (api_key, secrets_map.get('webhook_secret') or '')
                    try:
                        sess._evolution_http_json(
                            'DELETE', f'/instance/logout/{sess.instance_name}', api_key=api_key, extra_sentinels=sentinels
                        )
                    except ValidationError:
                        pass
            if sess.session_state != 'quarantined_post_restore':
                sess._write_session_guarded({'session_state': 'disconnected'}, _token=_WA_SESSION_TOKEN)
            sess._notify_wa_bus_update()
            self.env['alter3d.audit.log'].log_event(
                company=sess.company_id,
                event_code='WA_SESSION_LOGGED_OUT',
                summary=f'WhatsApp line logged out on {sess.name}',
                res_model=sess._name,
                res_id=sess.id,
                details={'session_id': sess.id, 'transport_mode': sess.transport_mode},
            )

        res = self.rpc_get_wa_parameters_state()
        res['executed_action'] = act
        return res

    @api.model
    def rpc_sync_all_company_sessions(self, session_id=False):
        """Synchronize all active live-authorized WhatsApp sessions (or one selected session) in active company."""
        cid = self.env.company.id
        self.env['alter3d.whatsapp.message']._assert_wa_action_caller(
            cid,
            (
                'alter3d_security.group_alter3d_owner',
                'alter3d_security.group_alter3d_manager',
                'alter3d_security.group_alter3d_sales',
                'alter3d_security.group_alter3d_shipping',
            ),
        )
        if session_id not in (False, None, '', 0):
            if isinstance(session_id, bool):
                raise ValidationError(_('Invalid WhatsApp session identifier.'))
            try:
                sid_int = int(session_id)
            except (TypeError, ValueError) as exc:
                raise ValidationError(_('Invalid WhatsApp session identifier.')) from exc
            if sid_int <= 0:
                raise ValidationError(_('Invalid WhatsApp session identifier.'))
            target_sessions = self.sudo().browse(sid_int)
            if not target_sessions.exists() or target_sessions.company_id.id != cid or not target_sessions.active:
                raise ValidationError(_('WhatsApp session not found in your active company.'))
            self._assert_session_visible_to_user(target_sessions)
        else:
            visible_ids = self._visible_session_ids_for_user(cid, user=self.env.user)
            target_sessions = self.sudo().browse(visible_ids[:8])

        live_ready = target_sessions.filtered(
            lambda s: s.transport_mode == 'live' and s.live_authorized
        )
        sync_stats = {'skipped': True, 'synced_messages': 0, 'updated_sessions': 0}
        if not odoo.tools.config.get('test_enable') and live_ready:
            sync_stats = live_ready._sync_evolution_live_internal()
        if target_sessions:
            target_sessions[:1]._notify_wa_bus_update()

        res = self.rpc_get_wa_parameters_state()
        connected_lines = sum(
            1 for ln in (res.get('lines') or ())
            if ln.get('exists_in_db') and ln.get('state') == 'connected'
        )
        res['executed_action'] = 'sync_all'
        res['synced_messages'] = int((sync_stats or {}).get('synced_messages') or 0)
        res['synced_live_lines'] = len(live_ready)
        res['connected_lines'] = connected_lines
        return res

    @api.model
    def rpc_link_wa_lid_to_partner(self, message_id, partner_id):
        """Delegate staff @lid confirmation to res.partner.rpc_link_wa_lid_to_partner."""
        return self.env['res.partner'].rpc_link_wa_lid_to_partner(message_id, partner_id)

    @api.model
    def rpc_get_wa_onboarding_funnel_stats(self, period='30d'):
        """Delegate WhatsApp onboarding funnel KPIs to alter3d.whatsapp.onboarding."""
        return self.env['alter3d.whatsapp.onboarding'].rpc_get_wa_onboarding_funnel_stats(period=period)

    @api.model
    def rpc_link_wa_lid_to_phone_contact(self, message_id, contact_id):
        """Link an unlinked @lid thread to a synced WhatsApp Business phone contact (saves lid_id & resolves phone/name)."""
        import hashlib
        from .whatsapp_template_message import _WA_MSG_TOKEN

        cid = self.env.company.id
        self.env['alter3d.whatsapp.message']._assert_wa_action_caller(
            cid,
            (
                'alter3d_security.group_alter3d_owner',
                'alter3d_security.group_alter3d_manager',
                'alter3d_security.group_alter3d_sales',
            ),
        )
        msg = self.env['alter3d.whatsapp.message'].with_company(cid).browse(int(message_id or 0))
        if not msg.exists():
            raise ValidationError(_('WhatsApp message not found.'))
        msg.check_access('read')
        if msg.sudo().company_id.id != cid:
            raise AccessError(_('Cross-company WhatsApp message linking is forbidden.'))
        if msg.sudo().partner_id:
            raise ValidationError(_('Selected WhatsApp message is already linked to a customer.'))

        raw_phone = str(msg.sudo().recipient_phone or '').strip()
        if not raw_phone.lower().startswith('lid:'):
            raise ValidationError(_('Selected WhatsApp message is not an unlinked @lid message.'))
        raw_lid_id = raw_phone.split(':', 1)[1].split('@')[0].split(':')[0].strip()
        if not raw_lid_id:
            raise ValidationError(_('WhatsApp message does not contain a valid LID identifier.'))

        contact = self.env['alter3d.whatsapp.contact'].sudo().browse(int(contact_id or 0))
        if not contact.exists() or contact.company_id.id != cid:
            raise ValidationError(_('Synced WhatsApp contact not found in your active company.'))

        norm_ph = normalize_wa_phone(contact.normalized_phone or '')
        if not norm_ph:
            raise ValidationError(_('Selected WhatsApp contact has no phone number to bind.'))

        if contact.lid_id and contact.lid_id != raw_lid_id:
            raise ValidationError(_('Selected WhatsApp contact is already linked to a different LID identifier.'))

        other_ct = self.env['alter3d.whatsapp.contact'].sudo().search([
            ('company_id', '=', cid),
            ('lid_id', '=', raw_lid_id),
            ('id', '!=', contact.id),
        ], limit=1)
        if other_ct:
            raise ValidationError(_('This WhatsApp LID is already linked to another synced contact in this company.'))

        matched_partner = self.env['res.partner'].sudo().search([
            ('company_id', '=', cid),
            ('alter3d_partner_role', '=', 'customer'),
            ('alter3d_wa_phone_normalized', '=', norm_ph),
        ], limit=1)
        if matched_partner:
            # N5: Enforce caller write access & refuse overwriting an existing different LID on matched customer
            partner_as_user = self.env['res.partner'].with_company(cid).browse(matched_partner.id)
            partner_as_user.check_access('write')
            partner_as_user._assert_partner_role_access('write', company_id=cid)
            if matched_partner.alter3d_wa_lid and matched_partner.alter3d_wa_lid != raw_lid_id:
                raise ValidationError(_('Matched customer is already linked to a different WhatsApp LID.'))

        partner_conflict_domain = [
            ('company_id', '=', cid),
            ('alter3d_wa_lid', '=', raw_lid_id),
        ]
        if matched_partner:
            partner_conflict_domain.append(('id', '!=', matched_partner.id))
        if self.env['res.partner'].sudo().search(partner_conflict_domain, limit=1):
            raise ValidationError(_('This WhatsApp LID is already linked to another customer in this company.'))

        was_sync_verified = bool(contact.lid_id == raw_lid_id and contact.lid_verified_by_sync)

        with self.env.cr.savepoint():
            if contact.lid_id != raw_lid_id:
                contact.write({'lid_id': raw_lid_id, 'lid_verified_by_sync': False})
            Msg = self.env['alter3d.whatsapp.message']
            target_msgs = Msg.sudo().search([
                ('company_id', '=', cid),
                ('recipient_phone', '=', raw_phone),
                ('partner_id', '=', False),
            ] + Msg._line_privacy_domain())
            Suppression = self.env['alter3d.whatsapp.suppression'].sudo()
            lid_has_stop = Suppression._is_suppressed(cid, lid_id=raw_lid_id) or any(
                (m.direction == 'inbound' and (m.rendered_body or '').strip().upper() in STOP_KEYWORDS)
                for m in target_msgs
            )
            if lid_has_stop:
                Suppression._record_stop(
                    cid,
                    norm_phone=norm_ph,
                    lid_id=raw_lid_id,
                    keyword='STOP',
                    source='linked_lid_contact',
                )
            upd_vals = {
                'recipient_phone': norm_ph,
                'original_lid_id': raw_lid_id,
                'lid_relabel_unverified': not was_sync_verified,
            }
            if contact.push_name:
                upd_vals['sender_display_name'] = sanitize_whatsapp_text(contact.push_name)[:160]
            if matched_partner:
                upd_vals['partner_id'] = matched_partner.id
                upd_vals['inbound_link_state'] = 'linked'
                if not matched_partner.alter3d_wa_lid:
                    partner_as_user.write({
                        'alter3d_wa_lid': raw_lid_id,
                        'alter3d_wa_link_state': 'linked',
                    })
                if lid_has_stop:
                    matched_partner._apply_wa_stop_opt_out_internal(keyword='STOP', source='linked_lid_contact')
            for m in target_msgs:
                m._write_msg_guarded(upd_vals, _token=_WA_MSG_TOKEN)

        self.env['alter3d.audit.log'].log_event(
            company=self.env.company,
            event_code='WA_LID_LINKED_TO_PHONE_CONTACT',
            summary='Linked WhatsApp LID thread to synced WhatsApp Business phone contact',
            res_model='alter3d.whatsapp.contact',
            res_id=contact.id,
            details={
                'contact_id': contact.id,
                'message_id': msg.id,
                'original_lid_id': raw_lid_id,
                'normalized_phone': norm_ph,
                'lid_verified_by_sync': was_sync_verified,
                'linked_messages': len(target_msgs),
                'matched_partner_id': matched_partner.id if matched_partner else False,
            },
        )
        if msg.sudo().session_id:
            msg.sudo().session_id._notify_wa_bus_update()

        ph_hash = hashlib.sha256(f'{cid}:{norm_ph}'.encode('utf-8')).hexdigest()[:16]
        return {
            'contact_id': contact.id,
            'partner_id': matched_partner.id if matched_partner else False,
            'thread_key': str(matched_partner.id) if matched_partner else f'unlinked_{ph_hash}',
            'name': contact.push_name or format_wa_phone_display(norm_ph),
            'phone_display': format_wa_phone_display(norm_ph),
            'linked_messages': len(target_msgs),
        }


_WA_SUPPRESSION_TOKEN = object()


class Alter3dWhatsappSuppression(models.Model):
    """SEC3-M2 / SEC4-L2 / R-21: Append-only per-company STOP suppression list for matched and unmatched phones / LIDs."""

    _name = 'alter3d.whatsapp.suppression'
    _inherit = ['alter3d.company.validator.mixin']
    _description = 'ALTER3D WhatsApp STOP Suppression List'
    _check_company_auto = True
    _order = 'id desc'

    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='cascade',
        default=lambda self: self.env.company,
    )
    normalized_phone = fields.Char(string='Normalized Phone', index=True, copy=False)
    lid_id = fields.Char(string='WhatsApp LID', index=True, copy=False)
    keyword = fields.Char(string='STOP Keyword', default='STOP', copy=False)
    source = fields.Char(string='Source', default='inbound_webhook', copy=False)
    recorded_at = fields.Datetime(string='Recorded At', default=fields.Datetime.now, readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.context.get('_wa_suppression_token') is not _WA_SUPPRESSION_TOKEN:
            raise AccessError(_('SEC4-L2: STOP suppression rows are managed strictly through internal R-21 STOP/re-opt-in handlers.'))
        return super().create(vals_list)

    def write(self, vals):
        if self.env.context.get('_wa_suppression_token') is not _WA_SUPPRESSION_TOKEN:
            raise AccessError(_('SEC4-L2: STOP suppression rows cannot be edited directly over RPC.'))
        return super().write(vals)

    def unlink(self):
        if self.env.context.get('_wa_suppression_token') is not _WA_SUPPRESSION_TOKEN:
            raise AccessError(_('SEC4-L2: STOP suppression rows cannot be deleted directly; use audited re-opt-in.'))
        return super().unlink()

    @api.model
    @api.private
    def _record_stop(self, company_id, norm_phone='', lid_id='', keyword='STOP', source='inbound_webhook'):
        cid = int(company_id or 0)
        ph = normalize_wa_phone(norm_phone or '') if norm_phone else ''
        lid = str(lid_id or '').strip()
        if not cid or (not ph and not lid):
            return self.sudo().browse()
        clauses = []
        if ph:
            clauses.append(('normalized_phone', '=', ph))
        if lid:
            clauses.append(('lid_id', '=', lid))
        dom = [('company_id', '=', cid)]
        if len(clauses) == 2:
            dom = dom + ['|', clauses[0], clauses[1]]
        else:
            dom = dom + clauses
        existing = self.sudo().search(dom, limit=1)
        vals = {
            'keyword': str(keyword or 'STOP')[:40],
            'source': str(source or 'inbound_webhook')[:64],
            'recorded_at': fields.Datetime.now(),
        }
        if ph:
            vals['normalized_phone'] = ph
        if lid:
            vals['lid_id'] = lid
        scoped_env = self.sudo().with_context(_wa_suppression_token=_WA_SUPPRESSION_TOKEN)
        if existing:
            existing.with_context(_wa_suppression_token=_WA_SUPPRESSION_TOKEN).write(vals)
            return existing
        vals['company_id'] = cid
        return scoped_env.create([vals])[0]

    @api.model
    @api.private
    def _is_suppressed(self, company_id, norm_phone='', lid_id=''):
        cid = int(company_id or 0)
        ph = normalize_wa_phone(norm_phone or '') if norm_phone else ''
        lid = str(lid_id or '').strip()
        if not cid or (not ph and not lid):
            return False
        clauses = []
        if ph:
            clauses.append(('normalized_phone', '=', ph))
        if lid:
            clauses.append(('lid_id', '=', lid))
        dom = [('company_id', '=', cid)]
        if len(clauses) == 2:
            dom = dom + ['|', clauses[0], clauses[1]]
        else:
            dom = dom + clauses
        return bool(self.sudo().search_count(dom))

    @api.model
    @api.private
    def _clear_suppression(self, company_id, norm_phone='', lid_id=''):
        cid = int(company_id or 0)
        ph = normalize_wa_phone(norm_phone or '') if norm_phone else ''
        lid = str(lid_id or '').strip()
        if not cid or (not ph and not lid):
            return 0
        clauses = []
        if ph:
            clauses.append(('normalized_phone', '=', ph))
        if lid:
            clauses.append(('lid_id', '=', lid))
        dom = [('company_id', '=', cid)]
        if len(clauses) == 2:
            dom = dom + ['|', clauses[0], clauses[1]]
        else:
            dom = dom + clauses
        recs = self.sudo().search(dom)
        cnt = len(recs)
        if recs:
            recs.with_context(_wa_suppression_token=_WA_SUPPRESSION_TOKEN).unlink()
        return cnt


class ResPartnerWhatsapp(models.Model):
    """P13-02, P13-05 & R-21: Company-scoped Customer WhatsApp consent & 1-click STOP opt-out."""

    _inherit = 'res.partner'

    # tracking=False so raw WhatsApp numbers never echo into mail.message chatter (RC-4)
    alter3d_wa_phone = fields.Char(string='WhatsApp Number', tracking=False, copy=False)
    alter3d_wa_phone_normalized = fields.Char(
        string='Normalized WhatsApp Phone',
        compute='_compute_alter3d_wa_phone_normalized',
        store=True,
        index=True,
        copy=False,
    )
    alter3d_wa_phone_masked = fields.Char(string='WhatsApp (Masked)', compute='_compute_alter3d_wa_phone_masked')
    alter3d_wa_lid = fields.Char(string='Confirmed WhatsApp LID', index=True, copy=False)
    alter3d_wa_link_state = fields.Selection(
        selection=[
            ('unlinked', 'Unlinked (Non lié)'),
            ('suggested', 'Suggested (Suggéré)'),
            ('linked', 'Linked (Lié)'),
            ('conflict', 'Conflict (Conflit)'),
        ],
        string='WhatsApp Link State',
        default='unlinked',
        tracking=True,
        copy=False,
    )
    alter3d_wa_language = fields.Selection(
        selection=[
            ('fr', 'Français'),
            ('ar', 'Arabe'),
        ],
        string='WhatsApp Template Language',
        default='fr',
        tracking=True,
    )
    alter3d_wa_transactional_consent = fields.Selection(
        selection=[
            ('unknown', 'Unknown (Denies Send)'),
            ('granted', 'Granted (Order Updates Enabled)'),
            ('refused', 'Refused / STOP Opt-Out'),
        ],
        string='Order Updates Consent (R-21)',
        default='unknown',
        tracking=True,
        copy=False,
    )
    alter3d_wa_promotional_consent = fields.Selection(
        selection=[
            ('refused', 'Strictly OFF (R-21 Ban Protection)'),
        ],
        string='Promotional Consent (Locked OFF)',
        default='refused',
        readonly=True,
        copy=False,
    )
    alter3d_wa_opt_out = fields.Boolean(string='STOP Opt-Out Active', default=False, tracking=True, copy=False)
    alter3d_wa_opt_out_keyword = fields.Char(string='Opt-Out Keyword', readonly=True, copy=False)
    alter3d_wa_opt_out_at = fields.Datetime(string='Opted Out At', readonly=True, copy=False)

    @api.depends('alter3d_wa_phone', 'phone')
    def _compute_alter3d_wa_phone_normalized(self):
        for partner in self:
            raw = partner.alter3d_wa_phone or partner.phone or ''
            partner.alter3d_wa_phone_normalized = normalize_wa_phone(raw) or False

    def _compute_alter3d_wa_phone_masked(self):
        for partner in self:
            raw = partner.sudo().alter3d_wa_phone or partner.sudo().phone or ''
            partner.alter3d_wa_phone_masked = mask_wa_phone(raw)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('alter3d_wa_promotional_consent') not in (None, False, 'refused'):
                raise ValidationError(_('R-21: Promotional WhatsApp consent is permanently locked OFF.'))
            if vals.get('alter3d_wa_opt_out'):
                vals['alter3d_wa_transactional_consent'] = 'refused'
                vals.setdefault('alter3d_wa_opt_out_keyword', 'STOP')
                vals.setdefault('alter3d_wa_opt_out_at', fields.Datetime.now())
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('alter3d_wa_promotional_consent') not in (None, False, 'refused'):
            raise ValidationError(_('R-21: Promotional WhatsApp consent is permanently locked OFF.'))
        wvals = dict(vals)
        if wvals.get('alter3d_wa_opt_out') is True:
            wvals['alter3d_wa_transactional_consent'] = 'refused'
            wvals.setdefault('alter3d_wa_opt_out_keyword', 'STOP')
            wvals.setdefault('alter3d_wa_opt_out_at', fields.Datetime.now())
        elif (
            not self.env.su
            and not _in_wa_re_opt_in_scope(self.env)
            and (
                ('alter3d_wa_opt_out' in wvals and not bool(wvals['alter3d_wa_opt_out']))
                or (
                    'alter3d_wa_transactional_consent' in wvals
                    and wvals['alter3d_wa_transactional_consent'] != 'refused'
                )
            )
        ):
            for rec in self.sudo():
                if rec.alter3d_wa_opt_out or rec.alter3d_wa_transactional_consent == 'refused':
                    raise ValidationError(_(
                        'R-21: Customer previously opted out (STOP / Refused). Use an explicit audited '
                        're-opt-in reason via action_wa_grant_order_updates(re_opt_in_reason=...) to re-enable.'
                    ))
        return super().write(wvals)

    @api.private
    def _apply_wa_stop_opt_out_internal(self, keyword='STOP', source='staff_1click'):
        Suppression = self.env['alter3d.whatsapp.suppression'].sudo()
        for partner in self:
            super(ResPartnerWhatsapp, partner.sudo()).write({
                'alter3d_wa_opt_out': True,
                'alter3d_wa_transactional_consent': 'refused',
                'alter3d_wa_opt_out_keyword': keyword,
                'alter3d_wa_opt_out_at': fields.Datetime.now(),
            })
            if partner.company_id:
                p_nums = {
                    p for p in (
                        partner.sudo().alter3d_wa_phone_normalized,
                        partner.sudo().alter3d_phone_normalized,
                        normalize_wa_phone(partner.sudo().alter3d_wa_phone or ''),
                        normalize_wa_phone(partner.sudo().phone or ''),
                    ) if p
                }
                p_lid = (partner.sudo().alter3d_wa_lid or '').strip()
                if p_nums:
                    for p_num in p_nums:
                        Suppression._record_stop(
                            partner.company_id.id,
                            norm_phone=p_num,
                            lid_id=p_lid,
                            keyword=keyword,
                            source=source,
                        )
                elif p_lid:
                    Suppression._record_stop(
                        partner.company_id.id,
                        lid_id=p_lid,
                        keyword=keyword,
                        source=source,
                    )
            # Suppress future shipment reminders on active shipments of this partner (§33 / PH-TD-08)
            if 'alter3d.shipment' in self.env and partner.company_id:
                shipments = self.env['alter3d.shipment'].sudo().search([
                    ('company_id', '=', partner.company_id.id),
                    ('partner_id', '=', partner.id),
                    ('stop_undelivered_reminders', '=', False),
                ])
                for shp in shipments:
                    shp._write_guarded(
                        {'stop_undelivered_reminders': True},
                        _token=_WORKFLOW_TOKEN,
                    )
                self.env['alter3d.audit.log'].log_event(
                    company=partner.company_id,
                    event_code='WA_CONTACT_OPTED_OUT',
                    summary='Customer WhatsApp STOP opt-out recorded',
                    res_model='res.partner',
                    res_id=partner.id,
                    details={'partner_id': partner.id, 'keyword': keyword, 'source': source},
                )
        return True

    def action_wa_grant_order_updates(self, re_opt_in_reason=False):
        """R-21 / P-1: Practical 1-click consent for unknown customers; audited Owner/Manager re-opt-in after STOP."""
        Suppression = self.env['alter3d.whatsapp.suppression'].sudo()
        for rec in self:
            cid = rec.company_id.id if rec.company_id else self.env.company.id
            rec.check_access('write')
            rec._assert_partner_role_access('write', company_id=cid)
            norm = rec.alter3d_wa_phone_normalized or normalize_wa_phone(rec.alter3d_wa_phone or rec.phone)
            if not norm:
                raise ValidationError(_('Provide a valid customer WhatsApp or phone number before linking WhatsApp.'))

            p_lid = (rec.sudo().alter3d_wa_lid or '').strip()
            was_refused = bool(
                rec.alter3d_wa_opt_out
                or rec.alter3d_wa_transactional_consent == 'refused'
                or (rec.alter3d_wa_opt_out_keyword or '').strip().upper() in STOP_KEYWORDS
                or Suppression._is_suppressed(cid, norm_phone=norm, lid_id=p_lid)
            )
            clean_reason = sanitize_whatsapp_text(re_opt_in_reason or '') if isinstance(re_opt_in_reason, str) else ''
            if was_refused:
                if not clean_reason or len(clean_reason) < 6:
                    raise ValidationError(_(
                        'R-21: Customer previously opted out (STOP / Refused). Provide an explicit customer '
                        're-opt-in reason (minimum 6 characters) to re-enable order updates.'
                    ))
                if not self.env.su and not (
                    self.env.user.has_group('alter3d_security.group_alter3d_owner')
                    or self.env.user.has_group('alter3d_security.group_alter3d_manager')
                ):
                    raise AccessError(_(
                        'R-21: Only an Operational Owner or Manager can record a customer WhatsApp re-opt-in after STOP.'
                    ))

            with _wa_re_opt_in_scope(self.env.cr):
                if was_refused:
                    Suppression._clear_suppression(cid, norm_phone=norm, lid_id=p_lid)
                rec.write({
                    'alter3d_wa_phone': rec.alter3d_wa_phone or rec.phone,
                    'alter3d_wa_link_state': 'linked',
                    'alter3d_wa_opt_out': False,
                    'alter3d_wa_opt_out_keyword': False,
                    'alter3d_wa_transactional_consent': 'granted',
                })
            if rec.company_id:
                self.env['alter3d.audit.log'].log_event(
                    company=rec.company_id,
                    event_code='WA_CONTACT_RE_OPTED_IN' if was_refused else 'WA_ORDER_UPDATES_GRANTED',
                    summary=(
                        'Customer explicitly re-opted into WhatsApp order updates after STOP (R-21)'
                        if was_refused
                        else 'Customer granted WhatsApp transactional order updates (R-21)'
                    ),
                    res_model='res.partner',
                    res_id=rec.id,
                    details={
                        'partner_id': rec.id,
                        'language': rec.alter3d_wa_language,
                        're_opt_in_reason': clean_reason if was_refused else '',
                    },
                )
        return True

    def action_wa_stop_opt_out(self):
        """R-21: 1-Click STOP opt-out immediately blocking all future WhatsApp sends."""
        for rec in self:
            rec._assert_partner_role_access('write', company_id=rec.company_id.id if rec.company_id else None)
            rec._apply_wa_stop_opt_out_internal(keyword='STOP', source='staff_1click')
        return True

    @api.model
    def rpc_link_wa_lid_to_partner(self, message_id, partner_id):
        """Confirm and link an unlinked @lid WhatsApp thread to a company Customer."""
        cid = self.env.company.id
        self.env['alter3d.whatsapp.message']._assert_wa_action_caller(
            cid,
            (
                'alter3d_security.group_alter3d_owner',
                'alter3d_security.group_alter3d_manager',
                'alter3d_security.group_alter3d_sales',
            ),
        )
        msg = self.env['alter3d.whatsapp.message'].with_company(cid).browse(int(message_id or 0))
        if not msg.exists():
            raise ValidationError(_('WhatsApp message not found.'))
        msg.check_access('read')
        if msg.sudo().company_id.id != cid:
            raise AccessError(_('Cross-company WhatsApp message linking is forbidden.'))

        raw_phone = str(msg.sudo().recipient_phone or '').strip()
        if not raw_phone.lower().startswith('lid:'):
            raise ValidationError(_('Selected WhatsApp message is not an unlinked @lid message.'))
        raw_lid_id = raw_phone.split(':', 1)[1].split('@')[0].split(':')[0].strip()
        if not raw_lid_id:
            raise ValidationError(_('WhatsApp message does not contain a valid LID identifier.'))

        partner = self.env['res.partner'].with_company(cid).browse(int(partner_id or 0))
        if not partner.exists():
            raise ValidationError(_('Target customer not found.'))
        partner.check_access('write')
        partner._assert_partner_role_access('write', company_id=cid)
        if not partner.company_id or partner.company_id.id != cid:
            raise AccessError(_('Cross-company customer linking is forbidden.'))
        if partner.alter3d_partner_role != 'customer':
            raise ValidationError(_('WhatsApp LID can only be linked to a company Customer.'))

        conflict = self.env['res.partner'].sudo().search([
            ('company_id', '=', cid),
            ('alter3d_wa_lid', '=', raw_lid_id),
            ('id', '!=', partner.id),
        ], limit=1)
        if conflict:
            raise ValidationError(_('This WhatsApp LID is already linked to another customer in this company.'))

        with self.env.cr.savepoint():
            partner.write({
                'alter3d_wa_lid': raw_lid_id,
                'alter3d_wa_link_state': 'linked',
            })
            linked_count = self.env['alter3d.whatsapp.message']._link_lid_messages_internal(
                cid, raw_lid_id, partner
            )

        self.env['alter3d.audit.log'].log_event(
            company=self.env.company,
            event_code='WA_LID_LINKED_TO_PARTNER',
            summary='Confirmed WhatsApp LID linked to customer',
            res_model='res.partner',
            res_id=partner.id,
            details={
                'partner_id': partner.id,
                'message_id': msg.id,
                'linked_messages': linked_count,
            },
        )
        if msg.sudo().session_id:
            msg.sudo().session_id._notify_wa_bus_update()

        return {
            'partner_id': partner.id,
            'message_id': msg.id,
            'alter3d_wa_lid': raw_lid_id,
            'link_state': 'linked',
            'linked_messages': linked_count,
        }
