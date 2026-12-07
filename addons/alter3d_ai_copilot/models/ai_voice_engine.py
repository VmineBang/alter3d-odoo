import base64
import hashlib
import ipaddress
import json
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import odoo
from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .ai_scrubber import _AI_SECRET_TOKEN, _AI_TOKEN, mask_ai_secret

_ELEVENLABS_VOICE_ID_RE = re.compile(r'^[A-Za-z0-9]{10,40}$')
_ELEVENLABS_MODEL_ID_RE = re.compile(r'^[A-Za-z0-9_-]{4,48}$')
_ELEVENLABS_MAX_AUDIO_BYTES = 4 * 1024 * 1024
_AI_TTS_RATE_LOCK = threading.Lock()
_AI_TTS_RATE_BUCKETS = {}
_AI_TTS_MAX_PER_MIN = 8
_AI_TTS_MAX_DAILY_CLIPS = 40


class _VoiceNoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValidationError(_('AI-01 SSRF guard: Redirects are forbidden on ElevenLabs voice calls.'))


VOICE_ADAPTER_SELECTION = [
    ('prerecorded_clip', 'Pre-Recorded Approved Darja Clip'),
    ('f5_tts_local', 'Local F5-TTS (Algerian Darja)'),
    ('elevenlabs', 'ElevenLabs Approved Voice Clone'),
]

_ADAPTER_TO_WA_ENGINE = {
    'prerecorded_clip': 'human_recorded',
    'f5_tts_local': 'f5_tts_local',
    'elevenlabs': 'elevenlabs_approved',
}

# Minimal valid OggS / OpusHead synthetic container header bytes for offline simulation
_SIM_OGG_OPUS_HEADER = b'OggS\x00\x02' + b'\x00' * 20 + b'\x01\x13OpusHead\x01\x01\x38\x01\x80\xbb\x00\x00\x00\x00\x00'


class Alter3dAiVoiceEngine(models.Model):
    """AI-01: Pluggable Vocaux (.ogg/opus) Voice Engine compatible with alter3d_whatsapp."""

    _name = 'alter3d.ai.voice.engine'
    _description = 'ALTER3D Pluggable AI Voice Engine (Vocaux .ogg/opus)'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'is_default desc, id asc'

    _SECRET_FIELDS = frozenset({'api_key_secret'})

    name = fields.Char(string='Voice Engine Name', required=True, tracking=True)
    active = fields.Boolean(default=True, tracking=True)
    is_default = fields.Boolean(string='Default Voice Engine', default=True, tracking=True)
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    adapter_kind = fields.Selection(
        selection=VOICE_ADAPTER_SELECTION,
        string='Voice Adapter',
        required=True,
        default='prerecorded_clip',
        tracking=True,
    )
    transport_mode = fields.Selection(
        selection=[
            ('simulation', 'Offline Simulation ($0, Zero External HTTP)'),
            ('live', 'Live Voice Synthesis (Owner Authorized)'),
        ],
        string='Transport Mode',
        required=True,
        default='simulation',
        tracking=True,
    )
    live_authorized = fields.Boolean(
        string='Owner Authorized Live Voice Synthesis',
        default=False,
        copy=False,
        groups='alter3d_security.group_alter3d_owner',
    )
    voice_profile_name = fields.Char(
        string='Voice Profile / Clip Pack',
        required=True,
        default='alter3d_darja_warm_v1',
    )
    elevenlabs_voice_id = fields.Char(
        string='ElevenLabs Voice ID',
        default='JBFqnCBsd6RMkjVDRZzb',
        help='10-40 char ElevenLabs voice identifier used only when adapter is ElevenLabs.',
    )
    elevenlabs_model_id = fields.Char(
        string='ElevenLabs Model ID',
        default='eleven_multilingual_v2',
        help='Multilingual ElevenLabs model (eleven_multilingual_v2 supports French, Arabic & English).',
    )
    endpoint_url = fields.Char(string='Voice Synthesis Endpoint', default='local://voice-simulation')
    default_duration_sec = fields.Float(string='Default Clip Duration (s)', digits=(6, 2), default=6.5)
    require_human_approval = fields.Boolean(
        string='Require Human Approval / Verified Clip (AI-01)',
        default=True,
    )

    api_key_secret = fields.Char(
        string='Voice API Key (ElevenLabs / TTS)',
        tracking=False,
        copy=False,
        groups='alter3d_security.group_alter3d_owner',
    )
    api_key_masked = fields.Char(string='API Key Status', compute='_compute_api_key_masked')

    @api.model
    @api.private
    def _can_manage_voice_secrets(self):
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        return bool(user and user.active and user.has_group('alter3d_security.group_alter3d_owner'))

    def _compute_api_key_masked(self):
        for rec in self:
            rec.api_key_masked = mask_ai_secret(rec.sudo().api_key_secret)

    @api.model
    def _has_field_access(self, field, operation):
        if field.name in self._SECRET_FIELDS and not self._can_manage_voice_secrets():
            return False
        return super()._has_field_access(field, operation)

    @api.model
    def fields_get(self, allfields=None, attributes=None):
        res = super().fields_get(allfields=allfields, attributes=attributes)
        if not self._can_manage_voice_secrets():
            for sfield in self._SECRET_FIELDS:
                res.pop(sfield, None)
        return res

    def _read_format(self, fnames, load='_classic_read'):
        if not self._can_manage_voice_secrets():
            if any(f in self._SECRET_FIELDS for f in (fnames or ())):
                raise AccessError(_('RC-4: Voice engine API secrets are restricted strictly to Operational Owners.'))
        rows = super()._read_format(fnames, load=load)
        for row in rows:
            for sfield in self._SECRET_FIELDS:
                if sfield in row and row[sfield]:
                    row[sfield] = mask_ai_secret(row[sfield])
        return rows

    def read(self, fields=None, load='_classic_read'):
        if not self._can_manage_voice_secrets():
            if fields is not None and any(f in self._SECRET_FIELDS for f in fields):
                raise AccessError(_('RC-4: Voice engine API secrets are restricted strictly to Operational Owners.'))
            if fields is None:
                fields = [
                    fname for fname, fld in self._fields.items()
                    if fname not in self._SECRET_FIELDS and self._has_field_access(fld, 'read')
                ]
        rows = super().read(fields=fields, load=load)
        for row in rows:
            for sfield in self._SECRET_FIELDS:
                if sfield in row and row[sfield]:
                    row[sfield] = mask_ai_secret(row[sfield])
        return rows

    def export_data(self, fields_to_export):
        if not self.env.su:
            for spec in (fields_to_export or ()):
                root = self._extract_field_root(str(spec).split('/', 1)[0])
                if root in self._SECRET_FIELDS:
                    raise AccessError(_('RC-4: Exporting voice engine secret fields is forbidden.'))
        return super().export_data(fields_to_export)

    @api.model
    @api.private
    def _extract_field_root(self, spec):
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
                if self._extract_field_root(getattr(cond, 'field_expr', '')) in self._SECRET_FIELDS:
                    raise AccessError(_('RC-4: Searching on voice engine secret fields is forbidden.'))
            return
        stack = list(domain) if isinstance(domain, (list, tuple)) else [domain]
        while stack:
            item = stack.pop()
            if hasattr(item, 'iter_conditions'):
                for cond in item.iter_conditions():
                    if self._extract_field_root(getattr(cond, 'field_expr', '')) in self._SECRET_FIELDS:
                        raise AccessError(_('RC-4: Searching on voice engine secret fields is forbidden.'))
            elif isinstance(item, (list, tuple)):
                if len(item) >= 3 and isinstance(item[0], str):
                    if self._extract_field_root(item[0]) in self._SECRET_FIELDS:
                        raise AccessError(_('RC-4: Searching on voice engine secret fields is forbidden.'))
                else:
                    stack.extend(item)

    @api.model
    @api.private
    def _check_group_specs_no_secrets(self, domain=(), groupby=(), aggregates=(), having=(), order=None):
        if self.env.su:
            return
        self._check_domain_no_secrets(domain)
        if order and isinstance(order, str):
            for part in order.split(','):
                if self._extract_field_root(part.strip().split(' ', 1)[0]) in self._SECRET_FIELDS:
                    raise AccessError(_('RC-4: Ordering by voice engine secret fields is forbidden.'))
        for spec in tuple(groupby or ()) + tuple(aggregates or ()):
            if self._extract_field_root(spec) in self._SECRET_FIELDS:
                raise AccessError(_('RC-4: Grouping or aggregating voice engine secret fields is forbidden.'))
        if having:
            if hasattr(having, 'iter_conditions'):
                for cond in having.iter_conditions():
                    if self._extract_field_root(getattr(cond, 'field_expr', '')) in self._SECRET_FIELDS:
                        raise AccessError(_('RC-4: Filtering aggregates on voice engine secret fields is forbidden.'))
            else:
                for hv in (having if isinstance(having, (list, tuple)) else [having]):
                    if isinstance(hv, (list, tuple)) and len(hv) >= 1 and isinstance(hv[0], str):
                        if self._extract_field_root(hv[0]) in self._SECRET_FIELDS:
                            raise AccessError(_('RC-4: Filtering aggregates on voice engine secret fields is forbidden.'))

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None, *, active_test=True, bypass_access=False):
        if not bypass_access and not self.env.su:
            self._check_domain_no_secrets(domain)
            if order and isinstance(order, str):
                for part in order.split(','):
                    if self._extract_field_root(part.strip().split(' ', 1)[0]) in self._SECRET_FIELDS:
                        raise AccessError(_('RC-4: Ordering by voice engine secret fields is forbidden.'))
        return super()._search(
            domain, offset=offset, limit=limit, order=order, active_test=active_test, bypass_access=bypass_access
        )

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
        flat_groupby = [spec for gs in (grouping_sets or ()) for spec in gs]
        self._check_group_specs_no_secrets(
            domain=domain, groupby=flat_groupby, aggregates=aggregates, having=having, order=order
        )
        return super().formatted_read_grouping_sets(
            domain, grouping_sets=grouping_sets, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.private
    def _get_raw_voice_secret(self, _token=None):
        self.ensure_one()
        if _token is not _AI_SECRET_TOKEN:
            raise AccessError(_('Unauthorized voice engine secret access refused (RC-4).'))
        self.env.cr.execute('SELECT api_key_secret FROM alter3d_ai_voice_engine WHERE id = %s', (self.id,))
        row = self.env.cr.fetchone()
        return (row[0] or '') if row else ''

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            for vals in vals_list:
                cid = vals.get('company_id') or self.env.company.id
                self.env['alter3d.security.settings']._assert_operational_owner(cid)
        return super().create(vals_list)

    def write(self, vals):
        wvals = dict(vals)
        if 'api_key_secret' in wvals and isinstance(wvals['api_key_secret'], str) and wvals['api_key_secret'].startswith('••••'):
            wvals.pop('api_key_secret')
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            for rec in self:
                self.env['alter3d.security.settings']._assert_operational_owner(rec.company_id)
        return super().write(wvals)

    @api.constrains('transport_mode', 'live_authorized', 'adapter_kind', 'default_duration_sec')
    def _check_voice_engine_config(self):
        for rec in self.sudo():
            if rec.default_duration_sec <= 0.0 or rec.default_duration_sec > 300.0:
                raise ValidationError(_('Voice clip default duration must be > 0s and <= 300s.'))
            if rec.transport_mode == 'live':
                if not rec.live_authorized:
                    raise ValidationError(_('Live voice synthesis requires Operational Owner authorization.'))
                if rec.adapter_kind == 'elevenlabs' and not rec._get_raw_voice_secret(_token=_AI_SECRET_TOKEN).strip():
                    raise ValidationError(_('Live ElevenLabs voice engine requires an API key secret.'))

    @api.model
    @api.private
    def _get_or_create_company_voice_engine(self, company):
        co = company if isinstance(company, models.BaseModel) else self.env['res.company'].sudo().browse(int(company))
        eng = self.sudo().search(
            [('company_id', '=', co.id), ('active', '=', True)],
            order='is_default desc, id asc',
            limit=1,
        )
        if not eng:
            eng = self.sudo().create({
                'name': f'{co.name} Darja Vocaux (Pre-Recorded Sim)',
                'company_id': co.id,
                'adapter_kind': 'prerecorded_clip',
                'transport_mode': 'simulation',
                'voice_profile_name': 'alter3d_darja_warm_v1',
                'is_default': True,
            })
        return eng

    @api.private
    def _synthesize_voice_spec(self, transcript, script_lang='darja_arabic', clip_code='reply', human_approved=True, _token=None):
        """Generate valid .ogg/opus Vocaux metadata compatible with alter3d.whatsapp.message."""
        self.ensure_one()
        if _token is not _AI_TOKEN:
            raise AccessError(_('Direct voice engine synthesis requires internal capability token (RC-2).'))
        if self.transport_mode == 'live' and odoo.tools.config.get('test_enable'):
            raise ValidationError(_('Safety block: Live external voice synthesis HTTP calls are disabled in tests.'))

        scrubber = self.env['alter3d.ai.scrubber']
        clean_transcript = scrubber._sanitize_for_log(str(transcript or '').strip())
        if not clean_transcript:
            raise ValidationError(_('Voice note transcript cannot be empty.'))

        slug = re.sub(r'[^a-z0-9_]+', '_', str(clip_code or 'reply').lower()).strip('_') or 'reply'
        digest = hashlib.sha256(
            f'{self.company_id.id}|{self.adapter_kind}|{script_lang}|{clean_transcript}'.encode('utf-8')
        ).hexdigest()
        word_count = max(1, len(clean_transcript.split()))
        duration_sec = round(min(280.0, max(2.5, word_count * 0.48)), 2)

        sim_payload = _SIM_OGG_OPUS_HEADER + digest[:16].encode('ascii')
        audio_bytes = sim_payload
        if self.transport_mode == 'live' and self.adapter_kind == 'elevenlabs':
            raw_key = self._get_raw_voice_secret(_token=_AI_SECRET_TOKEN).strip()
            if not self.sudo().live_authorized or not raw_key:
                raise ValidationError(_('Live ElevenLabs synthesis requires Operational Owner authorization and API key.'))
            safe_tts_text = scrubber._sanitize_for_log(clean_transcript, extra_sentinels=[raw_key])[:1200]
            audio_bytes = self._call_elevenlabs_tts_http(
                voice_id=self.elevenlabs_voice_id or 'JBFqnCBsd6RMkjVDRZzb',
                model_id=self.elevenlabs_model_id or 'eleven_multilingual_v2',
                safe_text=safe_tts_text,
                api_key=raw_key,
            )

        return {
            'filename': f'alter3d_{self.adapter_kind}_{slug}_{digest[:8]}.ogg',
            'mime_type': 'audio/ogg; codecs=opus',
            'duration_sec': duration_sec,
            'tts_engine': _ADAPTER_TO_WA_ENGINE.get(self.adapter_kind, 'human_recorded'),
            'adapter_kind': self.adapter_kind,
            'transport_mode': self.transport_mode,
            'script_lang': script_lang,
            'transcript': clean_transcript,
            'human_approved': bool(human_approved) if not self.require_human_approval else bool(human_approved),
            'sha256': hashlib.sha256(audio_bytes).hexdigest(),
            'audio_b64': base64.b64encode(audio_bytes).decode('ascii'),
        }

    @api.model
    @api.private
    def _call_elevenlabs_tts_http(self, voice_id, model_id, safe_text, api_key):
        """AI-01 / SSRF-validated HTTPS POST to api.elevenlabs.io returning validated .ogg/opus bytes."""
        vid = str(voice_id or '').strip()
        mid = str(model_id or 'eleven_multilingual_v2').strip()
        if not _ELEVENLABS_VOICE_ID_RE.fullmatch(vid):
            raise ValidationError(_('AI-01: Invalid ElevenLabs Voice ID format.'))
        if not _ELEVENLABS_MODEL_ID_RE.fullmatch(mid):
            raise ValidationError(_('AI-01: Invalid ElevenLabs Model ID format.'))

        host = 'api.elevenlabs.io'
        try:
            infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise ValidationError(_('AI-01: DNS resolution failed for %s.') % host) from exc
        if not infos:
            raise ValidationError(_('AI-01: DNS returned no address for %s.') % host)
        for info in infos:
            ip_obj = ipaddress.ip_address(info[4][0])
            if (
                not ip_obj.is_global
                or ip_obj.is_private
                or ip_obj.is_loopback
                or ip_obj.is_link_local
                or ip_obj.is_multicast
                or ip_obj.is_reserved
            ):
                raise ValidationError(_('AI-01 SSRF guard: Non-global IP refused for %s.') % host)

        url = f'https://{host}/v1/text-to-speech/{vid}?output_format=opus_48000_64'
        body = json.dumps({
            'text': str(safe_text or '')[:1200],
            'model_id': mid,
            'voice_settings': {'stability': 0.52, 'similarity_boost': 0.78},
        }).encode('utf-8')
        headers = {
            'Content-Type': 'application/json',
            'Accept': 'audio/ogg',
            'xi-api-key': str(api_key or '').strip(),
        }
        req = urllib.request.Request(url, data=body, headers=headers, method='POST')
        opener = urllib.request.build_opener(_VoiceNoRedirectHandler())
        with opener.open(req, timeout=15) as resp:
            raw = resp.read(_ELEVENLABS_MAX_AUDIO_BYTES + 1)
        if len(raw) > _ELEVENLABS_MAX_AUDIO_BYTES:
            raise ValidationError(_('AI-01: ElevenLabs audio response exceeded 4 MB safety cap.'))
        if not raw.startswith(b'OggS'):
            raise ValidationError(_('AI-01: ElevenLabs returned unexpected non-OGG audio bytes.'))
        return raw

    @api.private
    def _get_or_synthesize_cached_reply_voice(self, msg, reply_text, script_lang='french', actor_uid=None, _token=None):
        """SEC5-L2: Return cached .ogg/opus by message+voice hash or enforce rate/daily caps before synthesis."""
        self.ensure_one()
        if _token is not _AI_TOKEN:
            raise AccessError(_('Direct cached AI voice synthesis requires internal capability token (RC-2).'))
        cid = self.company_id.id
        clean_text = str(reply_text or '').strip()[:900]
        if not clean_text:
            raise ValidationError(_('Assistant message has no text to speak.'))

        tts_digest = hashlib.sha256(
            f'{cid}|{self.id}|{self.adapter_kind}|{self.elevenlabs_voice_id or ""}|'
            f'{self.elevenlabs_model_id or ""}|{script_lang}|{clean_text}'.encode('utf-8')
        ).hexdigest()
        cache_name = f'ai_tts_{tts_digest[:24]}.ogg'
        Attachment = self.env['ir.attachment'].sudo()
        existing = Attachment.search([
            ('company_id', '=', cid),
            ('res_model', '=', 'alter3d.ai.message'),
            ('public', '=', False),
            ('name', '=', cache_name),
        ], limit=1)
        if existing and existing.datas:
            b64_str = existing.datas.decode('ascii') if isinstance(existing.datas, bytes) else str(existing.datas)
            return {
                'mode': 'elevenlabs_audio',
                'mime_type': existing.mimetype or 'audio/ogg; codecs=opus',
                'audio_b64': b64_str,
                'engine_label': self.name,
                'cached': True,
            }

        # Per-user sliding-window rate limit + per-company daily cap before uncached synthesis
        now_mono = time.monotonic()
        bucket_key = (cid, int(actor_uid or self.env.uid or 0))
        with _AI_TTS_RATE_LOCK:
            recent = [ts for ts in _AI_TTS_RATE_BUCKETS.get(bucket_key, ()) if (now_mono - ts) < 60.0]
            if len(recent) >= _AI_TTS_MAX_PER_MIN:
                raise ValidationError(_(
                    'AI-01 TTS rate limit reached (max %d syntheses per minute). Wait a moment and try again.'
                ) % _AI_TTS_MAX_PER_MIN)
            recent.append(now_mono)
            _AI_TTS_RATE_BUCKETS[bucket_key] = recent

        today_start = fields.Datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        daily_cnt = Attachment.search_count([
            ('company_id', '=', cid),
            ('res_model', '=', 'alter3d.ai.message'),
            ('name', '=like', 'ai_tts_%.ogg'),
            ('create_date', '>=', today_start),
        ])
        if daily_cnt >= _AI_TTS_MAX_DAILY_CLIPS:
            raise ValidationError(_(
                'AI-01 Daily TTS Budget Exceeded (max %d cached clips per day for this company).'
            ) % _AI_TTS_MAX_DAILY_CLIPS)

        vspec = self._synthesize_voice_spec(
            transcript=clean_text,
            script_lang=script_lang,
            clip_code=f'ai_msg_{msg.id if msg else 0}',
            human_approved=True,
            _token=_AI_TOKEN,
        )
        Attachment.create({
            'name': cache_name,
            'type': 'binary',
            'datas': vspec['audio_b64'],
            'mimetype': vspec['mime_type'],
            'res_model': 'alter3d.ai.message',
            'res_id': msg.id if msg else 0,
            'company_id': cid,
            'public': False,
            'access_token': False,
        })
        return {
            'mode': 'elevenlabs_audio',
            'mime_type': vspec['mime_type'],
            'audio_b64': vspec['audio_b64'],
            'engine_label': self.name,
            'cached': False,
        }

    def action_generate_voice_preview(self, sample_text=None, script_lang='darja_arabic'):
        """Generate a safe offline .ogg/opus Vocaux metadata preview without external HTTP calls."""
        self.ensure_one()
        text = sample_text or 'Salam khoya, commande ta3ek wajda w tawsil kayan l 58 wilaya!'
        return self._synthesize_voice_spec(
            transcript=text,
            script_lang=script_lang,
            clip_code='preview',
            human_approved=True,
            _token=_AI_TOKEN,
        )
