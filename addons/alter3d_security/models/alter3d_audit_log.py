import hashlib
import json
import re

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


_SENSITIVE_KEY_TOKENS = (
    'password',
    'passwd',
    'pwd',
    'secret',
    'token',
    'api_key',
    'apikey',
    'authorization',
    'auth',
    'cookie',
    'session',
    'credential',
    'private_key',
    'phone',
    'mobile',
    'telephone',
    'tel',
)

_PHONE_PATTERN = re.compile(r'(?<!\d)(?:\+?213|0)[567]\d{8}(?!\d)')
_SECRET_KV_PATTERN = re.compile(
    r'(?i)\b(password|passwd|pwd|secret|token|api_key|apikey|bearer)\b(\s*[:=]\s*)(\S+)'
)
_EMAIL_SENSITIVE_PATTERN = re.compile(
    r'(?i)\b(email|mail)\b(\s*[:=]\s*)([^\s,;]+@[^\s,;]+)'
)


def _redact_string(value):
    """Mask phone-like sentinels and inline credential tokens from audit strings."""
    if not isinstance(value, str):
        return value
    cleaned = _PHONE_PATTERN.sub('[REDACTED]', value)
    cleaned = _SECRET_KV_PATTERN.sub(r'\1\2[REDACTED]', cleaned)
    cleaned = _EMAIL_SENSITIVE_PATTERN.sub(r'\1\2[REDACTED]', cleaned)
    return cleaned


def _redact_payload(obj):
    """Recursively redact sensitive dictionary keys and string patterns."""
    if isinstance(obj, dict):
        result = {}
        for key, val in obj.items():
            key_str = str(key)
            key_lower = key_str.lower()
            if any(tok in key_lower for tok in _SENSITIVE_KEY_TOKENS):
                result[key_str] = '[REDACTED]'
            else:
                result[key_str] = _redact_payload(val)
        return result
    if isinstance(obj, (list, tuple)):
        return [_redact_payload(item) for item in obj]
    if isinstance(obj, str):
        return _redact_string(obj)
    return obj


class Alter3dAuditLog(models.Model):
    """P1-04 append-only SHA-256 hash-chained audit ledger per owning company."""

    _name = 'alter3d.audit.log'
    _description = 'ALTER3D Immutable Hash-Chained Audit Ledger'
    _inherit = ['alter3d.company.validator.mixin']
    _check_company_auto = True
    _order = 'company_id asc, seq_num desc, id desc'

    _alter3d_company_excluded_fields = frozenset({
        'company_id',
        'create_uid',
        'write_uid',
        'actor_user_id',
        'message_ids',
        'message_follower_ids',
        'message_partner_ids',
        'message_main_attachment_id',
        'activity_ids',
        'website_message_ids',
        'rating_ids',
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
    seq_num = fields.Integer(string='Sequence #', required=True, readonly=True, index=True)
    event_code = fields.Char(string='Event Code', required=True, readonly=True, index=True)
    res_model = fields.Char(string='Model', readonly=True, index=True)
    res_id = fields.Integer(string='Record ID', readonly=True, index=True)
    actor_user_id = fields.Many2one(
        'res.users',
        string='Actor',
        required=True,
        readonly=True,
        ondelete='restrict',
    )
    actor_login = fields.Char(string='Actor Login', required=True, readonly=True)
    summary = fields.Char(string='Summary', required=True, readonly=True)
    details_json = fields.Text(string='Redacted Details (JSON)', readonly=True)
    prev_hash = fields.Char(string='Previous Hash', size=64, required=True, readonly=True)
    entry_hash = fields.Char(string='Entry Hash (SHA-256)', size=64, required=True, readonly=True, index=True)
    logged_at = fields.Datetime(string='Logged At', required=True, readonly=True)

    _company_seq_uniq = models.Constraint(
        'unique (company_id, seq_num)',
        'Audit sequence number must be unique per company.',
    )
    _entry_hash_uniq = models.Constraint(
        'unique (entry_hash)',
        'Audit entry hash must be unique.',
    )

    @api.model
    def _compute_entry_hash(
        self,
        company_id,
        seq_num,
        event_code,
        res_model,
        res_id,
        actor_user_id,
        actor_login,
        summary,
        details_json,
        logged_at_str,
        prev_hash,
    ):
        payload = {
            'company_id': int(company_id),
            'seq_num': int(seq_num),
            'event_code': event_code or '',
            'res_model': res_model or '',
            'res_id': int(res_id or 0),
            'actor_user_id': int(actor_user_id),
            'actor_login': actor_login or '',
            'summary': summary or '',
            'details_json': details_json or '{}',
            'logged_at': logged_at_str,
            'prev_hash': prev_hash,
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=True)
        return hashlib.sha256(canonical.encode('utf-8')).hexdigest()

    @api.model
    def _normalize_details_json(self, details_raw):
        if not details_raw:
            parsed = {}
        elif isinstance(details_raw, str):
            try:
                parsed = json.loads(details_raw)
            except ValueError:
                parsed = {'raw': details_raw}
        else:
            parsed = details_raw
        redacted = _redact_payload(parsed)
        return json.dumps(redacted, sort_keys=True, separators=(',', ':'), ensure_ascii=True)

    @api.model_create_multi
    def create(self, vals_list):
        if not vals_list:
            return self.browse()

        prepared_list = []
        company_ids = sorted({
            int(vals.get('company_id') or self.env.company.id)
            for vals in vals_list
        })
        if any(cid <= 0 for cid in company_ids):
            raise ValidationError(_('Owning company is mandatory for alter3d.audit.log.'))

        # Serialize per-company hash chains under PostgreSQL REPEATABLE READ via row update (RC-7).
        self.env.cr.execute(
            'UPDATE res_company SET alter3d_audit_seq = COALESCE(alter3d_audit_seq, 0) + 1 '
            'WHERE id = ANY(%s)',
            (company_ids,),
            log_exceptions=False,
        )
        chain_state = {}
        for cid in company_ids:
            self.env.cr.execute(
                'SELECT seq_num, entry_hash FROM alter3d_audit_log '
                'WHERE company_id = %s ORDER BY seq_num DESC LIMIT 1',
                (cid,),
            )
            row = self.env.cr.fetchone()
            chain_state[cid] = (row[0], row[1]) if row else (0, '0' * 64)

        now_dt = fields.Datetime.now()
        for vals in vals_list:
            cid = int(vals.get('company_id') or self.env.company.id)
            if not cid:
                raise ValidationError(_('Owning company is mandatory for alter3d.audit.log.'))

            last_seq, prev_hash = chain_state[cid]
            seq_num = last_seq + 1

            actor_id = int(vals.get('actor_user_id') or self.env.uid)
            actor_rec = self.env['res.users'].sudo().browse(actor_id)
            actor_login = vals.get('actor_login') or actor_rec.login or f'uid:{actor_id}'
            event_code = (vals.get('event_code') or 'EVENT').strip()
            res_model = vals.get('res_model') or ''
            res_id = int(vals.get('res_id') or 0)
            summary = _redact_string(vals.get('summary') or event_code)
            details_json = self._normalize_details_json(vals.get('details_json'))

            logged_dt = fields.Datetime.to_datetime(vals.get('logged_at')) or now_dt
            logged_str = fields.Datetime.to_string(logged_dt)

            entry_hash = self._compute_entry_hash(
                company_id=cid,
                seq_num=seq_num,
                event_code=event_code,
                res_model=res_model,
                res_id=res_id,
                actor_user_id=actor_id,
                actor_login=actor_login,
                summary=summary,
                details_json=details_json,
                logged_at_str=logged_str,
                prev_hash=prev_hash,
            )

            prepared_list.append({
                'company_id': cid,
                'seq_num': seq_num,
                'event_code': event_code,
                'res_model': res_model,
                'res_id': res_id,
                'actor_user_id': actor_id,
                'actor_login': actor_login,
                'summary': summary,
                'details_json': details_json,
                'prev_hash': prev_hash,
                'entry_hash': entry_hash,
                'logged_at': logged_dt,
            })
            chain_state[cid] = (seq_num, entry_hash)

        records = super().create(prepared_list)
        records.flush_recordset()
        return records

    def write(self, vals):
        """Strictly append-only: refuse modification even under sudo() or SUPERUSER_ID."""
        raise AccessError(_('ALTER3D audit ledger entries are strictly immutable and cannot be modified.'))

    def unlink(self):
        """Strictly append-only: refuse deletion even under sudo() or SUPERUSER_ID."""
        raise AccessError(_('ALTER3D audit ledger entries are strictly append-only and cannot be deleted.'))

    @api.model
    @api.private
    def log_event(self, company, event_code, summary, res_model=False, res_id=False, details=None, actor_user=None):
        """Append a redacted, hash-chained audit entry for the given company."""
        company_id = company.id if isinstance(company, models.BaseModel) else int(company)
        if not company_id:
            raise ValidationError(_('Audit event requires a valid owning company.'))
        actor = actor_user or self.env.user
        actor_sudo = actor.sudo()
        return self.sudo().create({
            'company_id': company_id,
            'event_code': event_code,
            'summary': summary,
            'res_model': res_model or '',
            'res_id': int(res_id or 0),
            'actor_user_id': actor_sudo.id,
            'actor_login': actor_sudo.login or f'uid:{actor_sudo.id}',
            'details_json': details or {},
        })

    @api.model
    @api.private
    def verify_company_chain(self, company):
        """Verify monotonic sequence numbers and unbroken SHA-256 links for a company."""
        company_id = company.id if isinstance(company, models.BaseModel) else int(company)
        entries = self.sudo().search([('company_id', '=', company_id)], order='seq_num asc, id asc')
        expected_prev = '0' * 64
        expected_seq = 1
        for entry in entries:
            if entry.seq_num != expected_seq:
                raise ValidationError(_(
                    'Audit chain sequence gap detected at seq %(seq)s (expected %(exp)s).'
                ) % {'seq': entry.seq_num, 'exp': expected_seq})
            if entry.prev_hash != expected_prev:
                raise ValidationError(_(
                    'Audit chain prev_hash mismatch at seq %(seq)s.'
                ) % {'seq': entry.seq_num})
            recomputed = self._compute_entry_hash(
                company_id=entry.company_id.id,
                seq_num=entry.seq_num,
                event_code=entry.event_code,
                res_model=entry.res_model,
                res_id=entry.res_id,
                actor_user_id=entry.actor_user_id.id,
                actor_login=entry.actor_login,
                summary=entry.summary,
                details_json=entry.details_json,
                logged_at_str=fields.Datetime.to_string(entry.logged_at),
                prev_hash=entry.prev_hash,
            )
            if entry.entry_hash != recomputed:
                raise ValidationError(_(
                    'Audit chain entry_hash tamper detected at seq %(seq)s.'
                ) % {'seq': entry.seq_num})
            expected_prev = entry.entry_hash
            expected_seq += 1
        return len(entries)
