import hashlib
import ipaddress
import json
import logging
import re
import socket
import urllib.error
import urllib.parse
import urllib.request

import odoo
from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .ai_scrubber import _AI_SECRET_TOKEN, _AI_TOKEN, mask_ai_secret

_logger = logging.getLogger(__name__)

_CLOUD_LLM_ALLOWED_HOSTS = frozenset({
    'api.openai.com',
    'openrouter.ai',
    'generativelanguage.googleapis.com',
    'api.anthropic.com',
    'api.deepseek.com',
})
_LOCAL_OLLAMA_ALLOWED_HOSTS = frozenset({
    '127.0.0.1',
    'localhost',
    'host.docker.internal',
})
_LLM_MAX_RESPONSE_BYTES = 524_288
_LLM_SAFE_MODEL_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._:/-]{1,95}$')


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValidationError(_('AI-01 SSRF guard: HTTP redirects are refused on AI gateway calls.'))


PROVIDER_KIND_SELECTION = [
    ('simulation_local', 'Local Deterministic ERP Engine ($0 Offline)'),
    ('ollama_local', 'Local Open-Source LLM via Ollama ($0 On-Premise — Qwen / Llama / Gemma)'),
    ('openai_compatible', 'OpenAI / OpenRouter Compatible API (GPT-4o / Mini)'),
    ('google_gemini', 'Google Gemini API (Gemini 2.5 Flash / Pro)'),
    ('anthropic_claude', 'Anthropic Claude API (Sonnet / Opus)'),
    ('deepseek_v4_flash', 'DeepSeek V4.1 Flash API'),
    ('opencode_api', 'OpenCode Cheap Gateway API'),
]

BRAIN_TYPE_SELECTION = [
    ('public_closer', 'Brain #1 — External Public Closer'),
    ('internal_copilot', 'Brain #2 — In-ERP Role Co-Pilot'),
    ('briefing_watchdog', 'Brain #2 — Owner Briefing & Watchdog'),
    ('cod_rescue', 'Brain #1 — PRO-12 COD Rescue'),
]


class Alter3dAiProvider(models.Model):
    """P16-01 & AI-01: Pluggable Zero-Trust AI Provider with RC-4 secret guards and daily token cap."""

    _name = 'alter3d.ai.provider'
    _description = 'ALTER3D AI Provider Gateway'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'is_default desc, id asc'

    _SECRET_FIELDS = frozenset({
        'api_key_secret',
        'org_secret_token',
        'webhook_secret',
    })
    _GUARDED_USAGE_FIELDS = frozenset({
        'tokens_used_today',
        'usage_date',
        'total_calls_count',
    })

    name = fields.Char(string='Provider Label', required=True, tracking=True)
    active = fields.Boolean(default=True, tracking=True)
    is_default = fields.Boolean(string='Default Company Provider', default=True, tracking=True)
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    provider_kind = fields.Selection(
        selection=PROVIDER_KIND_SELECTION,
        string='AI Backend Engine',
        required=True,
        default='simulation_local',
        tracking=True,
    )
    model_name = fields.Char(
        string='Model Identifier',
        required=True,
        default='alter3d-darja-sim-v1',
        tracking=True,
    )
    endpoint_url = fields.Char(
        string='API Endpoint URL',
        default='local://simulation',
    )
    transport_mode = fields.Selection(
        selection=[
            ('simulation', 'Offline Simulation ($0, Zero External HTTP)'),
            ('live', 'Live External API (Owner Authorized)'),
        ],
        string='Transport Mode',
        required=True,
        default='simulation',
        tracking=True,
    )
    live_authorized = fields.Boolean(
        string='Owner Authorized Live Inference',
        default=False,
        copy=False,
        groups='alter3d_security.group_alter3d_owner',
    )
    max_daily_tokens = fields.Integer(
        string='Daily Token Budget Cap',
        required=True,
        default=100000,
        tracking=True,
    )
    tokens_used_today = fields.Integer(string='Tokens Used Today', default=0, readonly=True, copy=False)
    usage_date = fields.Date(
        string='Usage Counter Date',
        default=fields.Date.context_today,
        readonly=True,
        copy=False,
    )
    total_calls_count = fields.Integer(string='Total Audited Calls', default=0, readonly=True, copy=False)

    # AI-01 Zero-Trust boundary: remote low-cost gateways never receive raw PII or financial secrets
    allow_external_pii = fields.Boolean(
        string='External PII Transmission (Locked OFF)',
        default=False,
        readonly=True,
        help='AI-01: Raw customer PII, costs, margins, bank balances, and 60/40 equity are scrubbed server-side.',
    )

    # RC-4: Owner-only API secret fields (never tracked in chatter, blocked across read/_search/_read_group)
    api_key_secret = fields.Char(
        string='Provider API Key',
        tracking=False,
        copy=False,
        groups='alter3d_security.group_alter3d_owner',
    )
    org_secret_token = fields.Char(
        string='Organization / Gateway Secret Token',
        tracking=False,
        copy=False,
        groups='alter3d_security.group_alter3d_owner',
    )
    webhook_secret = fields.Char(
        string='Callback Webhook Secret',
        tracking=False,
        copy=False,
        groups='alter3d_security.group_alter3d_owner',
    )
    api_key_masked = fields.Char(string='API Key Status', compute='_compute_masked_secrets')
    org_token_masked = fields.Char(string='Org Token Status', compute='_compute_masked_secrets')

    usage_log_ids = fields.One2many(
        'alter3d.ai.usage.log',
        'provider_id',
        string='Usage Audit Logs',
        readonly=True,
        groups='alter3d_security.group_alter3d_owner,alter3d_security.group_alter3d_manager,alter3d_security.group_alter3d_finance,alter3d_security.group_alter3d_reporting',
    )

    _token_cap_positive = models.Constraint(
        'CHECK (max_daily_tokens > 0)',
        'Daily AI token budget cap must be strictly positive.',
    )

    @api.model
    @api.private
    def _can_manage_ai_secrets(self):
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        return bool(user and user.active and user.has_group('alter3d_security.group_alter3d_owner'))

    def _compute_masked_secrets(self):
        for rec in self:
            rec_sudo = rec.sudo()
            rec.api_key_masked = mask_ai_secret(rec_sudo.api_key_secret)
            rec.org_token_masked = mask_ai_secret(rec_sudo.org_secret_token)

    @api.model
    def _has_field_access(self, field, operation):
        if field.name in self._SECRET_FIELDS and not self._can_manage_ai_secrets():
            return False
        return super()._has_field_access(field, operation)

    @api.model
    def fields_get(self, allfields=None, attributes=None):
        res = super().fields_get(allfields=allfields, attributes=attributes)
        if not self._can_manage_ai_secrets():
            for sfield in self._SECRET_FIELDS:
                res.pop(sfield, None)
        return res

    def _read_format(self, fnames, load='_classic_read'):
        if not self._can_manage_ai_secrets():
            if any(f in self._SECRET_FIELDS for f in (fnames or ())):
                raise AccessError(_('RC-4: AI provider API secrets are restricted strictly to Operational Owners.'))
        rows = super()._read_format(fnames, load=load)
        for row in rows:
            for sfield in self._SECRET_FIELDS:
                if sfield in row and row[sfield]:
                    row[sfield] = mask_ai_secret(row[sfield])
        return rows

    def read(self, fields=None, load='_classic_read'):
        if not self._can_manage_ai_secrets():
            if fields is not None and any(f in self._SECRET_FIELDS for f in fields):
                raise AccessError(_('RC-4: AI provider API secrets are restricted strictly to Operational Owners.'))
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
                    raise AccessError(_('RC-4: Exporting AI provider secret fields is forbidden.'))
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
                    raise AccessError(_('RC-4: Searching or filtering on AI provider secret fields is forbidden.'))
            return
        stack = list(domain) if isinstance(domain, (list, tuple)) else [domain]
        while stack:
            item = stack.pop()
            if hasattr(item, 'iter_conditions'):
                for cond in item.iter_conditions():
                    if self._extract_field_root(getattr(cond, 'field_expr', '')) in self._SECRET_FIELDS:
                        raise AccessError(_('RC-4: Searching or filtering on AI provider secret fields is forbidden.'))
            elif isinstance(item, (list, tuple)):
                if len(item) >= 3 and isinstance(item[0], str):
                    if self._extract_field_root(item[0]) in self._SECRET_FIELDS:
                        raise AccessError(_('RC-4: Searching or filtering on AI provider secret fields is forbidden.'))
                else:
                    stack.extend(item)

    @api.model
    @api.private
    def _check_order_no_secrets(self, order):
        if not order or self.env.su or not isinstance(order, str):
            return
        for part in order.split(','):
            col = self._extract_field_root(part.strip().split(' ', 1)[0])
            if col in self._SECRET_FIELDS:
                raise AccessError(_('RC-4: Ordering by AI provider secret fields is forbidden.'))

    @api.model
    @api.private
    def _check_group_specs_no_secrets(self, domain=(), groupby=(), aggregates=(), having=(), order=None):
        if self.env.su:
            return
        self._check_domain_no_secrets(domain)
        self._check_order_no_secrets(order)
        for spec in tuple(groupby or ()) + tuple(aggregates or ()):
            if self._extract_field_root(spec) in self._SECRET_FIELDS:
                raise AccessError(_('RC-4: Grouping or aggregating AI provider secret fields is forbidden.'))
        if having:
            if hasattr(having, 'iter_conditions'):
                for cond in having.iter_conditions():
                    if self._extract_field_root(getattr(cond, 'field_expr', '')) in self._SECRET_FIELDS:
                        raise AccessError(_('RC-4: Filtering aggregates on AI provider secret fields is forbidden.'))
            else:
                for hv in (having if isinstance(having, (list, tuple)) else [having]):
                    if isinstance(hv, (list, tuple)) and len(hv) >= 1 and isinstance(hv[0], str):
                        if self._extract_field_root(hv[0]) in self._SECRET_FIELDS:
                            raise AccessError(_('RC-4: Filtering aggregates on AI provider secret fields is forbidden.'))

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None, *, active_test=True, bypass_access=False):
        if not bypass_access and not self.env.su:
            self._check_domain_no_secrets(domain)
            self._check_order_no_secrets(order)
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
    def _get_raw_provider_secrets(self, _token=None):
        self.ensure_one()
        if _token is not _AI_SECRET_TOKEN:
            raise AccessError(_('Unauthorized AI provider secret access refused (RC-4).'))
        self.env.cr.execute(
            'SELECT api_key_secret, org_secret_token, webhook_secret '
            'FROM alter3d_ai_provider WHERE id = %s',
            (self.id,),
        )
        row = self.env.cr.fetchone() or (None, None, None)
        return {
            'api_key': row[0] or '',
            'org_token': row[1] or '',
            'webhook_secret': row[2] or '',
        }

    @api.private
    def _write_provider_guarded(self, vals, _token=None):
        if _token is not _AI_TOKEN:
            raise AccessError(_('Direct AI provider counter/state mutation refused (RC-2).'))
        return super(Alter3dAiProvider, self.sudo()).write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('allow_external_pii'):
                raise ValidationError(_('AI-01: External PII transmission is locked OFF by Zero-Trust policy.'))
            if self._GUARDED_USAGE_FIELDS & set(vals) and not self.env.su:
                raise AccessError(_('AI usage counters are server-managed and cannot be forged (RC-2).'))
            if not self.env.su and self.env.uid != SUPERUSER_ID:
                cid = vals.get('company_id') or self.env.company.id
                self.env['alter3d.security.settings']._assert_operational_owner(cid)
        with self.env.cr.savepoint():
            return super().create(vals_list)

    def write(self, vals):
        if vals.get('allow_external_pii'):
            raise ValidationError(_('AI-01: External PII transmission is locked OFF by Zero-Trust policy.'))
        if self._GUARDED_USAGE_FIELDS & set(vals):
            raise AccessError(_('AI usage counters are server-managed and cannot be modified directly (RC-2).'))
        wvals = dict(vals)
        for sfield in self._SECRET_FIELDS:
            if sfield in wvals and isinstance(wvals[sfield], str) and wvals[sfield].startswith('••••'):
                wvals.pop(sfield)
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            for rec in self:
                self.env['alter3d.security.settings']._assert_operational_owner(rec.company_id)
        with self.env.cr.savepoint():
            return super().write(wvals)

    @api.constrains('transport_mode', 'live_authorized', 'provider_kind', 'max_daily_tokens')
    def _check_provider_gates(self):
        for rec in self.sudo():
            if rec.max_daily_tokens <= 0:
                raise ValidationError(_('Daily AI token budget cap must be strictly positive.'))
            if rec.transport_mode == 'live':
                if rec.provider_kind == 'simulation_local':
                    raise ValidationError(_('simulation_local provider runs strictly in offline simulation mode.'))
                secrets = rec._get_raw_provider_secrets(_token=_AI_SECRET_TOKEN)
                if not rec.live_authorized:
                    raise ValidationError(_(
                        'P16-01: Live external AI inference requires Operational Owner authorization and API key.'
                    ))
                if rec.provider_kind != 'ollama_local' and not secrets['api_key'].strip():
                    raise ValidationError(_(
                        'P16-01: Live external AI inference requires Operational Owner authorization and API key.'
                    ))

    @api.model
    @api.private
    def _get_or_create_company_provider(self, company):
        co = company if isinstance(company, models.BaseModel) else self.env['res.company'].sudo().browse(int(company))
        prov = self.sudo().search(
            [('company_id', '=', co.id), ('active', '=', True)],
            order='is_default desc, id asc',
            limit=1,
        )
        if not prov:
            prov = self.sudo().create({
                'name': f'{co.name} Darja Local Simulation ($0)',
                'company_id': co.id,
                'provider_kind': 'simulation_local',
                'model_name': 'alter3d-darja-sim-v1',
                'endpoint_url': 'local://simulation',
                'transport_mode': 'simulation',
                'max_daily_tokens': 100000,
                'is_default': True,
            })
        return prov

    @api.private
    def _invoke_scrubbed_inference(
        self,
        payload,
        brain_type,
        purpose,
        estimated_tokens=250,
        context_phone=None,
        actor_user=None,
        _token=None,
    ):
        """Zero-Trust gateway: scrubs payload, enforces row-locked daily token cap, blocks live HTTP in tests, audits usage."""
        self.ensure_one()
        if _token is not _AI_TOKEN:
            raise AccessError(_('Direct AI provider gateway invocation requires internal capability token (RC-2).'))

        if self.transport_mode == 'live':
            if odoo.tools.config.get('test_enable'):
                raise ValidationError(_('Safety block: Live external AI HTTP calls are strictly disabled during tests.'))
            secrets = self._get_raw_provider_secrets(_token=_AI_SECRET_TOKEN)
            if not self.sudo().live_authorized or (self.provider_kind != 'ollama_local' and not secrets['api_key'].strip()):
                raise ValidationError(_('Live external AI inference is not authorized by an Operational Owner.'))
            extra_sentinels = [v for v in secrets.values() if v]
        else:
            secrets = self._get_raw_provider_secrets(_token=_AI_SECRET_TOKEN)
            extra_sentinels = [v for v in secrets.values() if v]

        scrubber = self.env['alter3d.ai.scrubber']
        scrubbed_payload, redaction_stats = scrubber._scrub_payload(
            payload,
            extra_sentinels=extra_sentinels,
            context_phone=context_phone,
        )

        # Row-lock provider row to enforce max_daily_tokens atomically under concurrent requests (RC-7)
        self.sudo().flush_recordset(['tokens_used_today', 'usage_date', 'max_daily_tokens', 'total_calls_count'])
        today = fields.Date.context_today(self)
        self.env.cr.execute(
            'SELECT tokens_used_today, usage_date, max_daily_tokens, total_calls_count '
            'FROM alter3d_ai_provider WHERE id = %s FOR UPDATE',
            (self.id,),
        )
        row = self.env.cr.fetchone()
        used_today = int(row[0] or 0)
        usage_date = row[1]
        cap = int(row[2] or 100000)
        total_calls = int(row[3] or 0)

        if usage_date != today:
            used_today = 0

        est = max(1, int(estimated_tokens or 1))
        if used_today + est > cap:
            raise ValidationError(_(
                'AI-01 Token Budget Exceeded: daily cap (%(cap)s tokens) reached for provider %(name)s.'
            ) % {'cap': cap, 'name': self.name})

        canonical_blob = json.dumps(scrubbed_payload, sort_keys=True, ensure_ascii=False, default=str)
        payload_digest = hashlib.sha256(canonical_blob.encode('utf-8')).hexdigest()[:16]
        prompt_tokens = max(10, min(est - 1, max(10, len(canonical_blob) // 4)))
        completion_tokens = max(1, est - prompt_tokens)
        total_tokens = prompt_tokens + completion_tokens

        self._write_provider_guarded(
            {
                'tokens_used_today': used_today + total_tokens,
                'usage_date': today,
                'total_calls_count': total_calls + 1,
            },
            _token=_AI_TOKEN,
        )
        self.sudo().flush_recordset(['tokens_used_today', 'usage_date', 'total_calls_count'])

        actor = actor_user or self.env.user
        usage_log = self.env['alter3d.ai.usage.log']._record_usage_internal(
            {
                'company_id': self.company_id.id,
                'provider_id': self.id,
                'brain_type': brain_type,
                'purpose': scrubber._sanitize_for_log(purpose, extra_sentinels=extra_sentinels),
                'actor_user_id': actor.id if actor else self.env.uid,
                'provider_kind': self.provider_kind,
                'model_name': self.model_name,
                'transport_mode': self.transport_mode,
                'prompt_tokens': prompt_tokens,
                'completion_tokens': completion_tokens,
                'total_tokens': total_tokens,
                'redactions_count': redaction_stats['total_redacted'],
                'payload_digest': payload_digest,
                'status': 'ok',
            },
            _token=_AI_TOKEN,
        )

        self.env['alter3d.audit.log'].log_event(
            company=self.company_id,
            event_code='AI_PROVIDER_CALL',
            summary=f'AI {brain_type} call via {self.provider_kind} ({total_tokens} tokens)',
            res_model=self._name,
            res_id=self.id,
            details={
                'brain_type': brain_type,
                'provider_kind': self.provider_kind,
                'model_name': self.model_name,
                'transport_mode': self.transport_mode,
                'total_tokens': total_tokens,
                'redactions_applied': redaction_stats,
                'usage_log_id': usage_log.id,
            },
            actor_user=actor,
        )

        return {
            'provider_ref': f'{self.provider_kind}:{self.model_name}',
            'transport_mode': self.transport_mode,
            'scrubbed_payload': scrubbed_payload,
            'redaction_stats': redaction_stats,
            'total_tokens': total_tokens,
            'remaining_daily_tokens': max(0, cap - (used_today + total_tokens)),
            'usage_log_id': usage_log.id,
            'payload_digest': payload_digest,
        }

    @api.model
    @api.private
    def _validate_llm_endpoint_url(self, raw_url, allow_local_ollama=False):
        """AI-01 / SSRF guard: validate scheme, port, no userinfo, host allowlist, and global DNS."""
        parsed = urllib.parse.urlparse(str(raw_url or '').strip())
        if parsed.username or parsed.password:
            raise ValidationError(_('AI-01 SSRF guard: URLs with embedded credentials are refused.'))
        if parsed.fragment or '..' in (parsed.path or ''):
            raise ValidationError(_('AI-01 SSRF guard: URL fragments and path traversal segments are refused.'))
        host = (parsed.hostname or '').strip().lower()
        if not host:
            raise ValidationError(_('AI-01 SSRF guard: AI endpoint host is empty.'))

        try:
            raw_port = parsed.port
        except ValueError as exc:
            raise ValidationError(_('AI-01 SSRF guard: Invalid port in AI endpoint URL.')) from exc

        if allow_local_ollama:
            if parsed.scheme != 'http':
                raise ValidationError(_('AI-01: Local Ollama endpoint must use http:// on loopback or host.docker.internal.'))
            port = 11434 if raw_port is None else raw_port
            if host not in _LOCAL_OLLAMA_ALLOWED_HOSTS or port != 11434:
                raise ValidationError(_(
                    'AI-01 SSRF guard: Local Ollama is restricted to 127.0.0.1 / localhost / host.docker.internal port 11434.'
                ))
            norm_path = (parsed.path or '').rstrip('/')
            if parsed.query or norm_path not in ('', '/api/chat'):
                raise ValidationError(_(
                    'AI-01 SSRF guard: Local Ollama endpoint path is restricted strictly to /api/chat.'
                ))
            return f'http://{host}:11434/api/chat'

        if parsed.scheme != 'https':
            raise ValidationError(_('AI-01 SSRF guard: Cloud AI endpoints must use HTTPS.'))
        port = 443 if raw_port is None else raw_port
        if port != 443:
            raise ValidationError(_('AI-01 SSRF guard: Cloud AI endpoints must use port 443.'))
        if host not in _CLOUD_LLM_ALLOWED_HOSTS:
            raise ValidationError(_(
                'AI-01 SSRF guard: Host %s is not in the approved cloud AI allowlist.'
            ) % host)

        try:
            infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise ValidationError(_('AI-01: DNS resolution failed for %s.') % host) from exc
        if not infos:
            raise ValidationError(_('AI-01: DNS returned no address for %s.') % host)
        for info in infos:
            ip_str = info[4][0]
            ip_obj = ipaddress.ip_address(ip_str)
            if (
                not ip_obj.is_global
                or ip_obj.is_private
                or ip_obj.is_loopback
                or ip_obj.is_link_local
                or ip_obj.is_multicast
                or ip_obj.is_reserved
            ):
                raise ValidationError(_('AI-01 SSRF guard: Non-global IP address refused for %s.') % host)
        return parsed.geturl()

    @api.model
    @api.private
    def _execute_validated_llm_http(self, url, headers, body_bytes, allow_local_ollama=False, timeout=15):
        """Execute bounded, redirect-free, SSRF-validated JSON HTTP POST to an approved LLM gateway."""
        safe_url = self._validate_llm_endpoint_url(url, allow_local_ollama=allow_local_ollama)
        req = urllib.request.Request(safe_url, data=body_bytes, headers=headers, method='POST')
        opener = urllib.request.build_opener(_NoRedirectHandler())
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read(_LLM_MAX_RESPONSE_BYTES + 1)
        if len(raw) > _LLM_MAX_RESPONSE_BYTES:
            raise ValidationError(_('AI-01: AI provider response exceeded 512 KB cap.'))
        return json.loads(raw.decode('utf-8', errors='replace'))

    @api.private
    def _build_live_llm_request(self, system_instruction, scrubbed_user_prompt, scrubbed_context_dict, max_output_tokens=450, api_key=''):
        """Build provider-specific URL, headers, and JSON body strictly from scrubbed content."""
        self.ensure_one()
        model = str(self.model_name or '').strip()
        if not _LLM_SAFE_MODEL_RE.fullmatch(model):
            raise ValidationError(_('AI-01: Invalid AI model identifier %s.') % model)
        ctx_json = json.dumps(scrubbed_context_dict or {}, ensure_ascii=False, sort_keys=True, default=str)[:6000]
        user_content = f"{scrubbed_user_prompt}\n\n[SCRUBBED_ERP_CONTEXT_JSON]\n{ctx_json}"
        ep = str(self.endpoint_url or '').strip().rstrip('/')
        headers = {'Content-Type': 'application/json', 'Accept': 'application/json'}

        if self.provider_kind == 'ollama_local':
            raw_ep = ep if ep.startswith('http://') else 'http://host.docker.internal:11434/api/chat'
            url = self._validate_llm_endpoint_url(raw_ep, allow_local_ollama=True)
            body = {
                'model': model,
                'stream': False,
                'messages': [
                    {'role': 'system', 'content': system_instruction},
                    {'role': 'user', 'content': user_content},
                ],
                'options': {'num_predict': int(max_output_tokens)},
            }
            return url, headers, json.dumps(body).encode('utf-8'), True

        if self.provider_kind == 'google_gemini':
            url = f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'
            headers['x-goog-api-key'] = api_key
            body = {
                'systemInstruction': {'parts': [{'text': system_instruction}]},
                'contents': [{'role': 'user', 'parts': [{'text': user_content}]}],
                'generationConfig': {'maxOutputTokens': int(max_output_tokens), 'temperature': 0.2},
            }
            return url, headers, json.dumps(body).encode('utf-8'), False

        if self.provider_kind == 'anthropic_claude':
            url = 'https://api.anthropic.com/v1/messages'
            headers['x-api-key'] = api_key
            headers['anthropic-version'] = '2023-06-01'
            body = {
                'model': model,
                'max_tokens': int(max_output_tokens),
                'temperature': 0.2,
                'system': system_instruction,
                'messages': [{'role': 'user', 'content': user_content}],
            }
            return url, headers, json.dumps(body).encode('utf-8'), False

        # OpenAI / OpenRouter / DeepSeek / OpenCode compatible /v1/chat/completions
        default_urls = {
            'openai_compatible': 'https://api.openai.com/v1/chat/completions',
            'deepseek_v4_flash': 'https://api.deepseek.com/v1/chat/completions',
            'opencode_api': 'https://openrouter.ai/api/v1/chat/completions',
        }
        url = ep if ep.startswith('https://') else default_urls.get(self.provider_kind, 'https://api.openai.com/v1/chat/completions')
        headers['Authorization'] = f'Bearer {api_key}'
        body = {
            'model': model,
            'max_tokens': int(max_output_tokens),
            'temperature': 0.2,
            'messages': [
                {'role': 'system', 'content': system_instruction},
                {'role': 'user', 'content': user_content},
            ],
        }
        return url, headers, json.dumps(body).encode('utf-8'), False

    @api.model
    @api.private
    def _extract_llm_reply_text(self, provider_kind, resp_json):
        """Extract plain text safely from supported LLM JSON responses."""
        if not isinstance(resp_json, dict):
            return ''
        if provider_kind == 'ollama_local':
            return str((resp_json.get('message') or {}).get('content') or '')
        if provider_kind == 'google_gemini':
            cands = resp_json.get('candidates') or []
            if cands and isinstance(cands[0], dict):
                parts = ((cands[0].get('content') or {}).get('parts') or [])
                return ''.join(str(p.get('text') or '') for p in parts if isinstance(p, dict))
            return ''
        if provider_kind == 'anthropic_claude':
            blocks = resp_json.get('content') or []
            return ''.join(str(b.get('text') or '') for b in blocks if isinstance(b, dict) and b.get('type') == 'text')
        choices = resp_json.get('choices') or []
        if choices and isinstance(choices[0], dict):
            return str((choices[0].get('message') or {}).get('content') or '')
        return ''

    @api.model
    @api.private
    def _extract_llm_token_usage(self, provider_kind, resp_json, fallback_input_chars=0, reply_text=''):
        """SEC5-L2: Extract real provider-reported token usage (with conservative UTF-8 char/3 fallback)."""
        prompt_tok = 0
        comp_tok = 0
        total_tok = 0
        if isinstance(resp_json, dict):
            if provider_kind == 'ollama_local':
                prompt_tok = int(resp_json.get('prompt_eval_count') or 0)
                comp_tok = int(resp_json.get('eval_count') or 0)
                total_tok = prompt_tok + comp_tok
            elif provider_kind == 'google_gemini':
                um = resp_json.get('usageMetadata') if isinstance(resp_json.get('usageMetadata'), dict) else {}
                prompt_tok = int(um.get('promptTokenCount') or 0)
                comp_tok = int(um.get('candidatesTokenCount') or 0)
                total_tok = int(um.get('totalTokenCount') or (prompt_tok + comp_tok))
            elif provider_kind == 'anthropic_claude':
                u = resp_json.get('usage') if isinstance(resp_json.get('usage'), dict) else {}
                prompt_tok = (
                    int(u.get('input_tokens') or 0)
                    + int(u.get('cache_creation_input_tokens') or 0)
                    + int(u.get('cache_read_input_tokens') or 0)
                )
                comp_tok = int(u.get('output_tokens') or 0)
                total_tok = prompt_tok + comp_tok
            else:
                u = resp_json.get('usage') if isinstance(resp_json.get('usage'), dict) else {}
                prompt_tok = int(u.get('prompt_tokens') or 0)
                comp_tok = int(u.get('completion_tokens') or 0)
                total_tok = int(u.get('total_tokens') or (prompt_tok + comp_tok))
        if total_tok <= 0:
            prompt_tok = max(1, (int(fallback_input_chars or 0) + 2) // 3)
            comp_tok = max(1, (len(str(reply_text or '')) + 2) // 3)
            total_tok = prompt_tok + comp_tok
        else:
            total_tok = max(total_tok, prompt_tok + comp_tok)
        return {
            'prompt_tokens': max(0, prompt_tok),
            'completion_tokens': max(0, comp_tok),
            'total_tokens': max(1, total_tok),
        }

    @api.private
    def _reconcile_usage_tokens(self, reserved_tokens, actual_usage, actor_user=None, _token=None):
        """SEC5-L2: Reconcile reserved worst-case tokens against provider-reported usage under row lock."""
        self.ensure_one()
        if _token is not _AI_TOKEN:
            raise AccessError(_('Direct token reconciliation requires internal capability token (RC-2).'))
        actual_total = max(1, int((actual_usage or {}).get('total_tokens') or 1))
        reserved = max(1, int(reserved_tokens or 1))
        delta = actual_total - reserved
        self.sudo().flush_recordset(['tokens_used_today', 'usage_date'])
        today = fields.Date.context_today(self)
        self.env.cr.execute(
            'SELECT tokens_used_today, usage_date FROM alter3d_ai_provider WHERE id = %s FOR UPDATE',
            (self.id,),
        )
        row = self.env.cr.fetchone()
        used_today = int(row[0] or 0) if row else 0
        usage_date = row[1] if row else today
        if usage_date != today:
            used_today = 0
            adjusted = actual_total
        else:
            adjusted = max(0, used_today + delta)
        self._write_provider_guarded(
            {
                'tokens_used_today': adjusted,
                'usage_date': today,
            },
            _token=_AI_TOKEN,
        )
        self.sudo().flush_recordset(['tokens_used_today', 'usage_date'])
        if delta != 0:
            self.env['alter3d.audit.log'].log_event(
                company=self.company_id,
                event_code='AI_PROVIDER_USAGE_RECONCILED',
                summary=f'Reconciled AI tokens on {self.provider_kind}: reserved={reserved}, actual={actual_total}',
                res_model=self._name,
                res_id=self.id,
                details={
                    'provider_kind': self.provider_kind,
                    'reserved_tokens': reserved,
                    'actual_prompt_tokens': int((actual_usage or {}).get('prompt_tokens') or 0),
                    'actual_completion_tokens': int((actual_usage or {}).get('completion_tokens') or 0),
                    'actual_total_tokens': actual_total,
                    'tokens_used_today': adjusted,
                },
                actor_user=actor_user or self.env.user,
            )
        return adjusted

    @api.private
    def _call_live_llm_completion(
        self,
        system_instruction,
        scrubbed_user_prompt,
        scrubbed_context_dict,
        max_output_tokens=450,
        return_usage=False,
        _token=None,
    ):
        """Invoke a live Zero-Trust scrubbed LLM completion (never runs in automated tests)."""
        self.ensure_one()
        if _token is not _AI_TOKEN:
            raise AccessError(_('Direct live LLM gateway invocation requires internal capability token (RC-2).'))
        if odoo.tools.config.get('test_enable'):
            raise ValidationError(_('Safety block: Live external AI HTTP calls are strictly disabled during tests.'))
        if self.transport_mode != 'live' or not self.sudo().live_authorized:
            raise ValidationError(_('Live AI inference is not authorized by an Operational Owner.'))

        secrets = self._get_raw_provider_secrets(_token=_AI_SECRET_TOKEN)
        api_key = secrets['api_key'].strip()
        if self.provider_kind != 'ollama_local' and not api_key:
            raise ValidationError(_('Live external AI provider requires an API key secret.'))

        scrubber = self.env['alter3d.ai.scrubber']
        extra_sentinels = [v for v in secrets.values() if v]
        safe_prompt, _ps = scrubber._scrub_payload(scrubbed_user_prompt, extra_sentinels=extra_sentinels)
        safe_ctx, _cs = scrubber._scrub_payload(scrubbed_context_dict or {}, extra_sentinels=extra_sentinels)

        # SEC5-L3 / RC8-L1 (Algerian Law 18-07): Drop unsanitized local_summary, pseudonymize partners & strip cities/tracking
        if self.provider_kind != 'ollama_local':
            if isinstance(safe_ctx, dict):
                safe_ctx = dict(safe_ctx)
                safe_ctx.pop('local_summary', None)
            safe_prompt, _cp = scrubber._scrub_for_cloud_egress(str(safe_prompt or ''), company_id=self.company_id.id)
            safe_ctx, _cc = scrubber._scrub_for_cloud_egress(safe_ctx, company_id=self.company_id.id)

        url, headers, body_bytes, is_ollama = self._build_live_llm_request(
            system_instruction,
            str(safe_prompt or ''),
            safe_ctx,
            max_output_tokens=max_output_tokens,
            api_key=api_key,
        )
        resp_json = self._execute_validated_llm_http(
            url,
            headers,
            body_bytes,
            allow_local_ollama=is_ollama,
            timeout=20 if is_ollama else 15,
        )
        raw_reply = self._extract_llm_reply_text(self.provider_kind, resp_json)
        clean_reply = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', raw_reply).strip()
        clean_reply = scrubber._sanitize_for_log(clean_reply, extra_sentinels=extra_sentinels)[:2000]
        if return_usage:
            usage = self._extract_llm_token_usage(
                self.provider_kind,
                resp_json,
                fallback_input_chars=len(body_bytes),
                reply_text=clean_reply,
            )
            return clean_reply, usage
        return clean_reply


class Alter3dAiUsageLog(models.Model):
    """P16-01 & AI-01: Append-only AI call token usage and redaction audit log."""

    _name = 'alter3d.ai.usage.log'
    _description = 'ALTER3D AI Provider Call Usage Audit Log'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
    ]
    _check_company_auto = True
    _order = 'id desc'

    _alter3d_company_excluded_fields = frozenset({
        'company_id',
        'create_uid',
        'write_uid',
        'actor_user_id',
    })

    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        readonly=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    provider_id = fields.Many2one(
        'alter3d.ai.provider',
        string='AI Provider',
        required=True,
        check_company=True,
        readonly=True,
        index=True,
        ondelete='restrict',
    )
    brain_type = fields.Selection(
        selection=BRAIN_TYPE_SELECTION,
        string='AI Brain',
        required=True,
        readonly=True,
        index=True,
    )
    purpose = fields.Char(string='Call Purpose (Sanitized)', required=True, readonly=True)
    actor_user_id = fields.Many2one('res.users', string='Actor User', readonly=True, ondelete='restrict')
    provider_kind = fields.Selection(selection=PROVIDER_KIND_SELECTION, string='Engine', required=True, readonly=True)
    model_name = fields.Char(string='Model', required=True, readonly=True)
    transport_mode = fields.Selection(
        selection=[('simulation', 'Simulation'), ('live', 'Live')],
        string='Transport',
        required=True,
        readonly=True,
    )
    prompt_tokens = fields.Integer(string='Prompt Tokens', default=0, readonly=True)
    completion_tokens = fields.Integer(string='Completion Tokens', default=0, readonly=True)
    total_tokens = fields.Integer(string='Total Tokens', default=0, readonly=True)
    redactions_count = fields.Integer(string='Zero-Trust Redactions Applied', default=0, readonly=True)
    payload_digest = fields.Char(string='Scrubbed Payload Digest', size=32, readonly=True)
    status = fields.Selection(
        selection=[('ok', 'OK'), ('blocked', 'Blocked'), ('budget_exceeded', 'Budget Exceeded')],
        string='Call Status',
        default='ok',
        required=True,
        readonly=True,
    )
    called_at = fields.Datetime(string='Called At', default=fields.Datetime.now, required=True, readonly=True)

    @api.model
    @api.private
    def _record_usage_internal(self, vals, _token=None):
        if _token is not _AI_TOKEN:
            raise AccessError(_('Direct creation of AI usage audit logs is forbidden (RC-2).'))
        return super(Alter3dAiUsageLog, self.sudo()).create([vals])[0]

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            raise AccessError(_('AI usage audit logs are server-generated append-only records.'))
        return super().create(vals_list)

    def write(self, vals):
        raise AccessError(_('AI usage audit logs are strictly immutable and cannot be modified.'))

    def unlink(self):
        raise AccessError(_('AI usage audit logs are strictly append-only and cannot be deleted.'))
