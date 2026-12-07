import hashlib
import json
import re
import time

import odoo
from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .cod_funnel import _PIXEL_SECRET_TOKEN, sanitize_pixel_text


_PIXEL_OUTBOX_TOKEN = object()

_RAW_PHONE_LEAK_RE = re.compile(r'(?<!\d)(?:\+?213|00213|0)[567]\d{8}(?!\d)')
_RAW_EMAIL_LEAK_RE = re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}')


def normalize_e164_dz_digits(phone_str):
    """Normalize Algerian mobile number to canonical digits-only E.164 (213[567]XXXXXXXX) per Meta CAPI spec."""
    if not phone_str or not isinstance(phone_str, str):
        return ''
    digits = re.sub(r'\D', '', phone_str.strip())
    if not digits:
        return ''
    if digits.startswith('00213') and len(digits) == 14:
        digits = digits[2:]
    elif digits.startswith('0') and len(digits) == 10 and digits[1] in ('5', '6', '7'):
        digits = '213' + digits[1:]
    elif len(digits) == 9 and digits[0] in ('5', '6', '7'):
        digits = '213' + digits
    return digits


def hash_meta_phone_sha256(phone_str):
    """Return lowercase SHA-256 hex digest of normalized E.164 digits per Meta CAPI / TikTok spec."""
    e164 = normalize_e164_dz_digits(phone_str)
    if not e164:
        return ''
    return hashlib.sha256(e164.encode('utf-8')).hexdigest()


def hash_meta_email_sha256(email_str):
    """Return lowercase SHA-256 hex digest of trimmed lowercase email per Meta CAPI / TikTok spec."""
    if not email_str or not isinstance(email_str, str):
        return ''
    cleaned = email_str.strip().lower()
    if not cleaned:
        return ''
    return hashlib.sha256(cleaned.encode('utf-8')).hexdigest()


class Alter3dPixelEventOutbox(models.Model):
    """P21-03: Simulation-default Meta CAPI & TikTok Events API server-side outbox (zero plaintext PII)."""

    _name = 'alter3d.pixel.event.outbox'
    _description = 'ALTER3D Server-Side Pixel Event Outbox (Meta CAPI / TikTok)'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'id desc'

    _alter3d_company_excluded_fields = frozenset({
        'company_id',
        'create_uid',
        'write_uid',
        'message_ids',
        'message_follower_ids',
        'message_partner_ids',
        'message_main_attachment_id',
        'activity_ids',
        'website_message_ids',
        'rating_ids',
    })

    _GUARDED_PIXEL_FIELDS = frozenset({
        'state',
        'sent_at',
        'provider_trace_id',
        'retry_count',
        'payload_sha256',
    })

    name = fields.Char(string='Outbox Ref', required=True, copy=False, default='New', readonly=True)
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one(
        'res.currency',
        string='Currency',
        required=True,
        default=lambda self: self.env.company.currency_id or self.env.ref('base.DZD'),
    )
    funnel_id = fields.Many2one(
        'alter3d.cod.funnel',
        string='COD Funnel',
        required=True,
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    submission_id = fields.Many2one(
        'alter3d.cod.submission',
        string='COD Submission',
        check_company=True,
        index=True,
        ondelete='set null',
    )
    sale_order_id = fields.Many2one(
        'sale.order',
        string='Sales Order',
        check_company=True,
        index=True,
        ondelete='set null',
    )
    platform = fields.Selection(
        selection=[
            ('meta_capi', 'Meta Conversions API (CAPI)'),
            ('tiktok_events', 'TikTok Events API'),
        ],
        string='Ad Platform',
        required=True,
        default='meta_capi',
        index=True,
    )
    event_name = fields.Selection(
        selection=[
            ('Purchase', 'Purchase'),
            ('Lead', 'Lead'),
            ('InitiateCheckout', 'InitiateCheckout'),
            ('ViewContent', 'ViewContent'),
        ],
        string='Server-Side Event',
        required=True,
        default='Purchase',
        index=True,
    )
    event_id = fields.Char(
        string='Deterministic Event ID (Dedup)',
        required=True,
        index=True,
        copy=False,
    )
    pixel_id = fields.Char(string='Target Pixel ID', required=True)
    transport_mode = fields.Selection(
        selection=[
            ('simulation', 'Dry-Run / Simulation (Zero Outbound HTTP)'),
            ('live', 'Live Server-Side API'),
        ],
        string='Transport Mode',
        required=True,
        default='simulation',
        readonly=True,
    )
    event_time = fields.Integer(string='Event Unix Timestamp', required=True, default=lambda self: int(time.time()))
    event_value_dzd = fields.Monetary(string='Event Value (DA)', currency_field='currency_id', default=0.0)

    # Strictly SHA-256 hashed PII fields ONLY (zero raw phone/email stored in outbox!)
    ph_sha256 = fields.Char(string='Hashed Phone (SHA-256)', size=64, readonly=True, copy=False)
    em_sha256 = fields.Char(string='Hashed Email (SHA-256)', size=64, readonly=True, copy=False)
    payload_json = fields.Text(string='Sanitized Event Payload (Zero PII)', readonly=True, copy=False)
    payload_sha256 = fields.Char(string='Payload SHA-256', size=64, readonly=True, copy=False)

    state = fields.Selection(
        selection=[
            ('queued', 'Queued (Outbox)'),
            ('sent_sim', 'Dispatched (Simulation — Zero HTTP)'),
            ('sent_live', 'Dispatched (Live API)'),
            ('failed', 'Failed'),
        ],
        string='Dispatch State',
        required=True,
        default='queued',
        readonly=True,
        index=True,
        tracking=True,
    )
    provider_trace_id = fields.Char(string='Platform Trace ID', readonly=True, copy=False)
    sent_at = fields.Datetime(string='Dispatched At', readonly=True, copy=False)
    retry_count = fields.Integer(string='Retries', default=0, readonly=True, copy=False)
    last_error_redacted = fields.Char(string='Last Error (Redacted)', readonly=True, copy=False)

    _company_platform_event_uniq = models.Constraint(
        'unique(company_id, platform, event_id)',
        'Server-side pixel event_id must be unique per platform and company (deduplication guard).',
    )

    @api.model
    @api.private
    def _assert_pixel_actor(self, company_id):
        if not self.env.registry.ready or self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if not user or not user.active or company_id not in user.company_ids.ids or company_id not in self.env.companies.ids:
            raise AccessError(_('Cross-company pixel event outbox access is forbidden.'))
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
            or user.has_group('alter3d_security.group_alter3d_sales')
        ):
            raise AccessError(_('Only Owner, Manager, or Sales may manage server-side pixel events.'))
        return True

    @api.private
    def _write_pixel_guarded(self, vals, _token=None):
        if _token is not _PIXEL_OUTBOX_TOKEN:
            raise AccessError(_('RC-2: Direct mutation of pixel event outbox delivery state is forbidden.'))
        return super(Alter3dPixelEventOutbox, self.sudo()).write(vals)

    @api.model
    @api.private
    def _assert_no_plaintext_pii_in_payload(self, payload_str, raw_sentinels=()):
        """Defense-in-depth RC-4 guard: refuse persisting any payload containing plaintext phone, email, or secret."""
        blob = str(payload_str or '')
        if _RAW_PHONE_LEAK_RE.search(blob) or _RAW_EMAIL_LEAK_RE.search(blob):
            raise ValidationError(_('RC-4: Plaintext phone or email detected in pixel payload; SHA-256 hashing is mandatory.'))
        for sent in (raw_sentinels or ()):
            if sent and isinstance(sent, str) and len(sent.strip()) >= 4:
                if sent.strip().lower() in blob.lower():
                    raise ValidationError(_('RC-4: Raw customer PII or secret leaked into pixel outbox payload; refused.'))

    @api.model
    @api.private
    def _queue_deduplicated_event(
        self,
        funnel,
        platform,
        event_name,
        event_id,
        pixel_id,
        event_value_dzd=0.0,
        raw_phone='',
        raw_email='',
        submission=False,
        sale_order=False,
        product_ref='',
        quantity=1,
        source_url='',
        fbp='',
        fbc='',
        ttclid='',
        _token=None,
    ):
        """Create or reuse a deduplicated server-side pixel event with SHA-256 hashed PII."""
        if _token is not _PIXEL_OUTBOX_TOKEN:
            raise AccessError(_('Direct internal pixel outbox enqueue refused.'))
        co = funnel.company_id
        existing = self.sudo().search([
            ('company_id', '=', co.id),
            ('platform', '=', platform),
            ('event_id', '=', event_id),
        ], limit=1)
        if existing:
            return existing

        ph_hash = hash_meta_phone_sha256(raw_phone)
        em_hash = hash_meta_email_sha256(raw_email)
        country_hash = hashlib.sha256(b'dz').hexdigest()
        ts = int(time.time())

        if platform == 'meta_capi':
            user_data = {'country': [country_hash]}
            if ph_hash:
                user_data['ph'] = [ph_hash]
            if em_hash:
                user_data['em'] = [em_hash]
            if fbp:
                user_data['fbp'] = str(fbp).strip()
            if fbc:
                user_data['fbc'] = str(fbc).strip()
            payload_obj = {
                'data': [{
                    'event_name': event_name,
                    'event_time': ts,
                    'event_id': event_id,
                    'action_source': 'website',
                    'event_source_url': (source_url or f'https://{funnel.storefront_id.domain_name or "alter3dprint.com"}/p/{funnel.slug}'),
                    'user_data': user_data,
                    'custom_data': {
                        'currency': 'DZD',
                        'value': round(float(event_value_dzd or 0.0), 2),
                        'content_ids': [product_ref] if product_ref else [],
                        'content_type': 'product',
                        'num_items': int(round(float(quantity or 1))),
                    },
                }],
            }
        else:
            user_ctx = {}
            if ph_hash:
                user_ctx['phone_number'] = ph_hash
            if em_hash:
                user_ctx['email'] = em_hash
            if ttclid:
                user_ctx['ttclid'] = str(ttclid).strip()
            payload_obj = {
                'pixel_code': pixel_id,
                'event': 'CompletePayment' if event_name == 'Purchase' else event_name,
                'event_id': event_id,
                'timestamp': ts,
                'context': {
                    'page': {'url': (source_url or f'https://{funnel.storefront_id.domain_name or "alter3dprint.com"}/p/{funnel.slug}')},
                    'user': user_ctx,
                },
                'properties': {
                    'currency': 'DZD',
                    'value': round(float(event_value_dzd or 0.0), 2),
                    'content_id': product_ref or '',
                    'quantity': int(round(float(quantity or 1))),
                },
            }

        payload_str = json.dumps(payload_obj, sort_keys=True, separators=(',', ':'), ensure_ascii=True)
        # Hard guard guaranteeing zero plaintext phone, email, or secret token ever lands in payload_json!
        tokens = funnel.sudo()._get_raw_pixel_tokens(_token=_PIXEL_SECRET_TOKEN)
        self._assert_no_plaintext_pii_in_payload(
            payload_str,
            raw_sentinels=(
                raw_phone,
                raw_email,
                tokens.get('meta_capi_token', ''),
                tokens.get('tiktok_events_token', ''),
            ),
        )
        payload_sha = hashlib.sha256(payload_str.encode('utf-8')).hexdigest()
        seq = self.env['ir.sequence'].sudo()
        ref = seq.next_by_code('alter3d.pixel.event.outbox') or f'PXL-{co.id}-{event_id[:8]}'

        rec = super(Alter3dPixelEventOutbox, self.sudo()).create([{
            'name': ref,
            'company_id': co.id,
            'currency_id': funnel.currency_id.id,
            'funnel_id': funnel.id,
            'submission_id': submission.id if submission else False,
            'sale_order_id': sale_order.id if sale_order else False,
            'platform': platform,
            'event_name': event_name,
            'event_id': event_id,
            'pixel_id': pixel_id,
            'transport_mode': funnel.pixel_transport_mode or 'simulation',
            'event_time': ts,
            'event_value_dzd': round(float(event_value_dzd or 0.0), 2),
            'ph_sha256': ph_hash,
            'em_sha256': em_hash,
            'payload_json': payload_str,
            'payload_sha256': payload_sha,
            'state': 'queued',
        }])[0]
        return rec

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        prepared = []
        for vals in vals_list:
            v = dict(vals)
            cid = int(v.get('company_id') or self.env.company.id)
            self._assert_pixel_actor(cid)
            if not self.env.su and (self._GUARDED_PIXEL_FIELDS & set(v)):
                if set(v.keys()) & (self._GUARDED_PIXEL_FIELDS - {'state'}) or v.get('state', 'queued') != 'queued':
                    raise AccessError(_('RC-2: Pixel outbox events must be created in Queued state.'))
            if v.get('payload_json'):
                self._assert_no_plaintext_pii_in_payload(v['payload_json'])
                v['payload_sha256'] = hashlib.sha256(str(v['payload_json']).encode('utf-8')).hexdigest()
            if not v.get('name') or v['name'] == 'New':
                v['name'] = seq.next_by_code('alter3d.pixel.event.outbox') or 'PXL/NEW'
            v.setdefault('transport_mode', 'simulation')
            prepared.append(v)
        return super().create(prepared)

    def write(self, vals):
        if self._GUARDED_PIXEL_FIELDS & set(vals):
            raise AccessError(_('RC-2: Direct modification of pixel outbox dispatch state is forbidden.'))
        if any(rec.state in ('sent_sim', 'sent_live') for rec in self.sudo()):
            raise AccessError(_('Dispatched pixel outbox events are immutable audit records.'))
        if vals.get('payload_json'):
            self._assert_no_plaintext_pii_in_payload(vals['payload_json'])
        for rec in self:
            cid = int(vals.get('company_id') or rec.company_id.id)
            self._assert_pixel_actor(cid)
        return super().write(vals)

    def unlink(self):
        raise AccessError(_('Server-side pixel outbox events are permanent audit records and cannot be deleted.'))

    def action_dispatch_events(self):
        """Dispatch queued pixel events (strictly zero outbound HTTP in simulation default mode)."""
        now_dt = fields.Datetime.now()
        for rec in self:
            self._assert_pixel_actor(rec.company_id.id)
            if rec.state in ('sent_sim', 'sent_live'):
                continue
            funnel = rec.funnel_id.sudo()
            mode = funnel.pixel_transport_mode or rec.transport_mode or 'simulation'
            if mode != 'simulation':
                if odoo.tools.config.get('test_enable'):
                    raise ValidationError(_('Safety block: Live Meta CAPI / TikTok HTTP calls are disabled during automated tests.'))
                tokens = funnel._get_raw_pixel_tokens(_token=_PIXEL_SECRET_TOKEN)
                tok = tokens['meta_capi_token'] if rec.platform == 'meta_capi' else tokens['tiktok_events_token']
                if not funnel.live_pixel_authorized or not tok.strip():
                    raise ValidationError(_('Live pixel dispatch requires Operational Owner authorization and configured token.'))
                # Keep offline-safe guard until live HTTP worker is explicitly activated
                raise ValidationError(_('Live HTTP pixel transport must run via the approved production gateway; switch to Simulation locally.'))

            # Simulation mode: strictly ZERO outbound HTTP calls, deterministic trace ID
            trace_id = f"SIM-{rec.platform[:3].upper()}-{(rec.payload_sha256 or rec.event_id)[:12].upper()}"
            rec._write_pixel_guarded(
                {
                    'state': 'sent_sim',
                    'provider_trace_id': trace_id,
                    'sent_at': now_dt,
                    'last_error_redacted': False,
                },
                _token=_PIXEL_OUTBOX_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='PIXEL_EVENT_DISPATCHED_SIM',
                summary=f'Simulated {rec.platform} {rec.event_name} event ({rec.event_id})',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'platform': rec.platform,
                    'event_name': rec.event_name,
                    'event_id': rec.event_id,
                    'trace_id': trace_id,
                    'transport_mode': 'simulation',
                },
            )
        return True
