import os
import re

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


_OPS_TOKEN = object()

_HEX64_RE = re.compile(r'^[0-9a-f]{64}$')
_SAFE_FILENAME_RE = re.compile(r'^[A-Za-z0-9._-]+$')

_BACKUP_GUARDED_FIELDS = frozenset({
    'state',
    'started_at',
    'completed_at',
    'duration_sec',
    'artifact_filename',
    'artifact_size_bytes',
    'sha256_checksum',
    'offsite_status',
    'offsite_encrypted',
    'offsite_sha256',
    'offsite_verified_at',
    'http_probes_total',
    'http_probes_200',
    'zero_downtime_verified',
    'rto_measured_sec',
    'post_restore_quarantine_applied',
    'quarantine_applied_by',
    'quarantine_applied_at',
    'executed_by',
})

_CHATTER_FIELDS = frozenset({
    'message_follower_ids',
    'message_ids',
    'activity_ids',
    'message_main_attachment_id',
})


class Alter3dBackupRun(models.Model):
    """P17-02, P17-05 & R-24 Zero-Downtime Split Backup & Restore Qualification Ledger."""

    _name = 'alter3d.backup.run'
    _description = 'ALTER3D Zero-Downtime Split Backup Run'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'completed_at desc, id desc'

    _alter3d_company_excluded_fields = frozenset({
        'company_id',
        'create_uid',
        'write_uid',
        'executed_by',
        'quarantine_applied_by',
        'message_ids',
        'message_follower_ids',
        'message_partner_ids',
        'message_main_attachment_id',
        'activity_ids',
        'website_message_ids',
        'rating_ids',
    })

    name = fields.Char(
        string='Backup Ref',
        required=True,
        copy=False,
        default='New',
        readonly=True,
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
    backup_tier = fields.Selection(
        selection=[
            ('online_db_pgdump', 'Hourly Online DB pg_dump (Zero-Downtime R-24)'),
            ('nightly_media_2am', 'Nightly 2:00 AM Heavy .3mf / Video / Timelapse Sync (R-24)'),
            ('isolated_restore_drill', 'Isolated Restore & RPO/RTO Verification Drill (P17-02)'),
        ],
        string='Backup Tier (R-24)',
        required=True,
        default='online_db_pgdump',
        index=True,
        tracking=True,
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Scheduled / Draft'),
            ('running', 'Running'),
            ('completed', 'Completed'),
            ('verified_restored', 'Verified via Isolated Restore'),
            ('failed', 'Failed'),
        ],
        string='Status',
        required=True,
        default='draft',
        readonly=True,
        index=True,
        tracking=True,
    )
    rpo_target_minutes = fields.Integer(
        string='Target RPO (min)',
        required=True,
        default=60,
        help='60 min for hourly online_db_pgdump; 1440 min for nightly_media_2am.',
    )
    rto_target_minutes = fields.Integer(
        string='Target RTO (min)',
        required=True,
        default=15,
    )

    started_at = fields.Datetime(string='Started At', readonly=True, copy=False)
    completed_at = fields.Datetime(string='Completed At', readonly=True, copy=False, index=True)
    duration_sec = fields.Float(string='Backup Duration (s)', digits=(10, 2), readonly=True, default=0.0, copy=False)
    rto_measured_sec = fields.Float(string='Measured Restore RTO (s)', digits=(10, 2), readonly=True, default=0.0, copy=False)

    artifact_filename = fields.Char(
        string='Sanitized Artifact Basename',
        readonly=True,
        copy=False,
        help='Safe archive filename inside runtime/backups/ (zero host secrets or raw paths).',
    )
    artifact_size_bytes = fields.Integer(string='Archive Size (Bytes)', readonly=True, default=0, copy=False)
    sha256_checksum = fields.Char(string='Archive SHA-256', size=64, readonly=True, copy=False)

    offsite_status = fields.Selection(
        selection=[
            ('local_only', 'Local Only'),
            ('uploaded_verified', 'Connected & Encrypted (Google Drive Verified)'),
            ('failed', 'Offsite Upload Failed'),
        ],
        string='Google Drive Offsite Status',
        required=True,
        default='local_only',
        readonly=True,
        copy=False,
        index=True,
        tracking=True,
    )
    offsite_encrypted = fields.Boolean(
        string='AES-256-GCM Encrypted (.enc)',
        readonly=True,
        default=False,
        copy=False,
        tracking=True,
    )
    offsite_sha256 = fields.Char(
        string='Encrypted Blob SHA-256 (.enc)',
        size=64,
        readonly=True,
        copy=False,
    )
    offsite_verified_at = fields.Datetime(
        string='Offsite Checksum Verified At',
        readonly=True,
        copy=False,
    )

    http_probes_total = fields.Integer(string='HTTP /web/login Probes', readonly=True, default=0, copy=False)
    http_probes_200 = fields.Integer(string='HTTP 200 OK Responses', readonly=True, default=0, copy=False)
    zero_downtime_verified = fields.Boolean(
        string='Zero-Downtime HTTP 200 Verified',
        readonly=True,
        default=False,
        copy=False,
        tracking=True,
    )

    post_restore_quarantine_applied = fields.Boolean(
        string='Post-Restore Outbound Quarantine Applied',
        readonly=True,
        default=False,
        copy=False,
        tracking=True,
    )
    quarantine_applied_by = fields.Many2one('res.users', string='Quarantined By', readonly=True, copy=False)
    quarantine_applied_at = fields.Datetime(string='Quarantined At', readonly=True, copy=False)
    executed_by = fields.Many2one('res.users', string='Executed By', readonly=True, copy=False)
    notes = fields.Text(string='Run Notes')

    _size_non_negative = models.Constraint(
        'CHECK (artifact_size_bytes >= 0 AND duration_sec >= 0 AND rpo_target_minutes > 0 AND rto_target_minutes > 0)',
        'Backup sizes, durations, and RPO/RTO targets must be valid non-negative values.',
    )

    @api.onchange('backup_tier')
    def _onchange_backup_tier(self):
        if self.backup_tier == 'nightly_media_2am':
            self.rpo_target_minutes = 1440
            self.rto_target_minutes = 30
        else:
            self.rpo_target_minutes = 60
            self.rto_target_minutes = 15

    @api.model
    @api.private
    def _sanitize_artifact_basename(self, raw_name):
        """RC-4: Strip any directory traversal or unsafe characters from backup artifact names."""
        if not raw_name or not isinstance(raw_name, str):
            raise ValidationError(_('A valid backup artifact filename is required.'))
        clean = os.path.basename(raw_name.replace('\\', '/').strip())
        if not clean or '..' in clean or not _SAFE_FILENAME_RE.match(clean):
            raise ValidationError(_('Invalid or unsafe backup artifact filename rejected.'))
        return clean

    @api.private
    def _write_backup_guarded(self, vals, _token=None):
        if _token is not _OPS_TOKEN:
            raise AccessError(_('RC-2: Unauthorized backup ledger state or checksum mutation refused.'))
        return super(Alter3dBackupRun, self.sudo()).write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        settings = self.env['alter3d.security.settings']
        for vals in vals_list:
            if not self.env.su and self.env.uid != SUPERUSER_ID:
                if vals.get('state', 'draft') != 'draft':
                    raise AccessError(_('RC-2: Backup runs must be created in Draft state.'))
                if _BACKUP_GUARDED_FIELDS & set(vals):
                    raise AccessError(_('RC-2: Direct assignment of backup execution or verification metadata is forbidden.'))
                cid = vals.get('company_id') or self.env.company.id
                settings._assert_operational_owner(cid)
            if vals.get('backup_tier') == 'nightly_media_2am' and 'rpo_target_minutes' not in vals:
                vals['rpo_target_minutes'] = 1440
                vals.setdefault('rto_target_minutes', 30)
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = seq.next_by_code('alter3d.backup.run') or 'ALTER-BKP-NEW'
        return super().create(vals_list)

    def write(self, vals):
        if _BACKUP_GUARDED_FIELDS & set(vals):
            raise AccessError(_(
                'RC-2: Direct modification of backup state, checksums, or HTTP probe counters is forbidden.'
            ))
        business_keys = set(vals.keys()) - _CHATTER_FIELDS
        if business_keys:
            if not self.env.su and self.env.uid != SUPERUSER_ID:
                if 'company_id' in business_keys:
                    raise AccessError(_('Backup run company cannot be reassigned.'))
                for rec in self:
                    self.env['alter3d.security.settings']._assert_operational_owner(rec.company_id)
            if any(rec.state in ('completed', 'verified_restored', 'failed') for rec in self.sudo()):
                raise AccessError(_('Completed or finalized backup ledger records are immutable.'))
        return super().write(vals)

    def unlink(self):
        if any(rec.state != 'draft' for rec in self.sudo()):
            raise AccessError(_('Executed backup ledger records are permanent audit evidence and cannot be deleted.'))
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            for rec in self:
                self.env['alter3d.security.settings']._assert_operational_owner(rec.company_id)
        return super().unlink()

    def action_record_verified_backup(
        self,
        artifact_filename,
        artifact_size_bytes,
        sha256_checksum,
        duration_sec=0.0,
        http_probes_total=0,
        http_probes_200=0,
        rto_measured_sec=0.0,
        verified_restored=False,
        notes=False,
        offsite_status='local_only',
        offsite_encrypted=False,
        offsite_sha256=False,
    ):
        """R-24 & P17-02: Record verified split backup artifact, HTTP 200 proof & optional encrypted offsite proof."""
        settings = self.env['alter3d.security.settings']
        clean_file = self._sanitize_artifact_basename(artifact_filename)
        size_int = int(artifact_size_bytes or 0)
        if size_int <= 0:
            raise ValidationError(_('Backup artifact size must be strictly greater than 0 bytes.'))
        digest = (sha256_checksum or '').strip().lower()
        if not _HEX64_RE.match(digest):
            raise ValidationError(_('Backup SHA-256 checksum must be a valid 64-character lowercase hex digest.'))

        offsite_state = (offsite_status or 'local_only').strip()
        if offsite_state not in ('local_only', 'uploaded_verified', 'failed'):
            raise ValidationError(_('Invalid offsite backup status value.'))
        enc_flag = bool(offsite_encrypted)
        enc_digest = (offsite_sha256 or '').strip().lower() if offsite_sha256 else False
        if enc_digest and not _HEX64_RE.match(enc_digest):
            raise ValidationError(_(
                'Offsite encrypted SHA-256 checksum must be a valid 64-character lowercase hex digest.'
            ))
        if offsite_state == 'uploaded_verified' and (not enc_flag or not enc_digest):
            raise ValidationError(_(
                'Google Drive offsite verification requires client-side AES-256 encryption and a verified .enc SHA-256.'
            ))

        probes_tot = max(0, int(http_probes_total or 0))
        probes_ok = max(0, int(http_probes_200 or 0))
        if probes_ok > probes_tot:
            raise ValidationError(_('HTTP 200 probe count cannot exceed total HTTP probes.'))
        zero_down = bool(probes_tot > 0 and probes_ok == probes_tot)

        now_dt = fields.Datetime.now()
        for rec in self:
            if not self.env.su and self.env.uid != SUPERUSER_ID:
                settings._assert_operational_owner(rec.company_id)
            if rec.state in ('completed', 'verified_restored'):
                raise ValidationError(_('Backup run %s is already finalized.') % rec.name)

            target_state = 'verified_restored' if verified_restored else 'completed'
            dur = max(0.0, round(float(duration_sec or 0.0), 2))
            started = rec.started_at or fields.Datetime.subtract(now_dt, seconds=max(1, int(round(dur))))
            updates = {
                'state': target_state,
                'started_at': started,
                'completed_at': now_dt,
                'duration_sec': dur,
                'artifact_filename': clean_file,
                'artifact_size_bytes': size_int,
                'sha256_checksum': digest,
                'offsite_status': offsite_state,
                'offsite_encrypted': enc_flag,
                'offsite_sha256': enc_digest,
                'offsite_verified_at': now_dt if offsite_state == 'uploaded_verified' else False,
                'http_probes_total': probes_tot,
                'http_probes_200': probes_ok,
                'zero_downtime_verified': zero_down,
                'rto_measured_sec': max(0.0, round(float(rto_measured_sec or 0.0), 2)),
                'executed_by': self.env.user.id,
            }
            if notes:
                updates['notes'] = str(notes)[:1000]
            rec._write_backup_guarded(updates, _token=_OPS_TOKEN)
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='SPLIT_BACKUP_VERIFIED',
                summary=f'Split backup {rec.name} ({rec.backup_tier}) verified ({size_int} bytes)',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'backup_ref': rec.name,
                    'tier': rec.backup_tier,
                    'artifact': clean_file,
                    'size_bytes': size_int,
                    'sha256': digest,
                    'offsite_status': offsite_state,
                    'offsite_encrypted': enc_flag,
                    'offsite_sha256': enc_digest or '',
                    'http_probes_total': probes_tot,
                    'http_probes_200': probes_ok,
                    'zero_downtime_verified': zero_down,
                },
            )
        return True

    def action_mark_failed(self, failure_reason='Backup command returned non-zero status'):
        settings = self.env['alter3d.security.settings']
        now_dt = fields.Datetime.now()
        for rec in self:
            if not self.env.su and self.env.uid != SUPERUSER_ID:
                settings._assert_operational_owner(rec.company_id)
            if rec.state in ('completed', 'verified_restored'):
                raise ValidationError(_('Completed backup run %s cannot be marked failed.') % rec.name)
            safe_reason = str(failure_reason or 'Backup failure')[:500]
            rec._write_backup_guarded(
                {
                    'state': 'failed',
                    'completed_at': now_dt,
                    'executed_by': self.env.user.id,
                    'notes': safe_reason,
                },
                _token=_OPS_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='SPLIT_BACKUP_FAILED',
                summary=f'Split backup {rec.name} failed',
                res_model=rec._name,
                res_id=rec.id,
                details={'backup_ref': rec.name, 'tier': rec.backup_tier, 'reason': safe_reason},
            )
        return True

    @api.model
    def action_apply_company_post_restore_quarantine(self, company):
        """P17-02, P17-05 & F4: Freeze all outbound channels & pending pixel outbox rows after a DB restore."""
        co = company if isinstance(company, models.BaseModel) else self.env['res.company'].browse(int(company))
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            self.env['alter3d.security.settings']._assert_operational_owner(co)

        quarantined_sessions = 0
        if 'alter3d.whatsapp.session' in self.env:
            WaSession = self.env['alter3d.whatsapp.session'].sudo()
            live_wa = WaSession.with_context(active_test=False).search([
                ('company_id', '=', co.id),
                '|',
                ('transport_mode', '=', 'live'),
                ('live_authorized', '=', True),
            ])
            if live_wa:
                live_wa.write({'transport_mode': 'simulation', 'live_authorized': False})

            sessions = WaSession.search([
                ('company_id', '=', co.id),
                ('active', '=', True),
            ])
            for sess in sessions:
                if not self.env.su and self.env.uid != SUPERUSER_ID:
                    sess.with_user(self.env.user).with_company(co.id).action_enter_post_restore_quarantine()
                else:
                    from odoo.addons.alter3d_whatsapp.models.whatsapp_session import _WA_SESSION_TOKEN
                    sess._write_session_guarded(
                        {
                            'session_state': 'quarantined_post_restore',
                            'session_epoch': sess.session_epoch + 1,
                        },
                        _token=_WA_SESSION_TOKEN,
                    )
                quarantined_sessions += 1

        switched_couriers = 0
        if 'alter3d.courier.account' in self.env:
            live_couriers = self.env['alter3d.courier.account'].sudo().with_context(active_test=False).search([
                ('company_id', '=', co.id),
                '|',
                ('transport_mode', '=', 'live'),
                ('live_authorized', '=', True),
            ])
            if live_couriers:
                live_couriers.write({'transport_mode': 'simulation', 'live_authorized': False})
                switched_couriers = len(live_couriers)

        demoted_ai_providers = 0
        if 'alter3d.ai.provider' in self.env:
            live_providers = self.env['alter3d.ai.provider'].sudo().with_context(active_test=False).search([
                ('company_id', '=', co.id),
                '|',
                ('transport_mode', '=', 'live'),
                ('live_authorized', '=', True),
            ])
            if live_providers:
                live_providers.write({'transport_mode': 'simulation', 'live_authorized': False})
                demoted_ai_providers = len(live_providers)

        demoted_voice_engines = 0
        if 'alter3d.ai.voice.engine' in self.env:
            live_voices = self.env['alter3d.ai.voice.engine'].sudo().with_context(active_test=False).search([
                ('company_id', '=', co.id),
                '|',
                ('transport_mode', '=', 'live'),
                ('live_authorized', '=', True),
            ])
            if live_voices:
                live_voices.write({'transport_mode': 'simulation', 'live_authorized': False})
                demoted_voice_engines = len(live_voices)

        demoted_social_accounts = 0
        if 'alter3d.social.account' in self.env:
            live_socials = self.env['alter3d.social.account'].sudo().with_context(active_test=False).search([
                ('company_id', '=', co.id),
                '|',
                ('transport_mode', '=', 'live'),
                ('live_authorized', '=', True),
            ])
            if live_socials:
                live_socials.write({'transport_mode': 'simulation', 'live_authorized': False})
                demoted_social_accounts = len(live_socials)

        demoted_cod_funnels = 0
        if 'alter3d.cod.funnel' in self.env:
            live_funnels = self.env['alter3d.cod.funnel'].sudo().with_context(active_test=False).search([
                ('company_id', '=', co.id),
                '|',
                ('pixel_transport_mode', '=', 'live'),
                ('live_pixel_authorized', '=', True),
            ])
            if live_funnels:
                try:
                    with self.env.cr.savepoint():
                        live_funnels.write({'pixel_transport_mode': 'simulation', 'live_pixel_authorized': False})
                except ValidationError:
                    live_funnels.flush_recordset(['pixel_transport_mode', 'live_pixel_authorized'])
                    self.env.cr.execute(
                        "UPDATE alter3d_cod_funnel SET pixel_transport_mode = 'simulation', "
                        "live_pixel_authorized = FALSE WHERE id IN %s",
                        (tuple(live_funnels.ids),),
                    )
                    live_funnels.invalidate_recordset(['pixel_transport_mode', 'live_pixel_authorized'])
                demoted_cod_funnels = len(live_funnels)

        quarantined_pixel_outbox = 0
        if 'alter3d.pixel.event.outbox' in self.env:
            from odoo.addons.alter3d_landing_cod.models.pixel_event_outbox import _PIXEL_OUTBOX_TOKEN
            Outbox = self.env['alter3d.pixel.event.outbox'].sudo().with_context(active_test=False)
            pending_pixels = Outbox.search([
                ('company_id', '=', co.id),
                ('state', '=', 'queued'),
            ])
            if pending_pixels:
                pending_pixels._write_pixel_guarded(
                    {
                        'state': 'failed',
                        'transport_mode': 'simulation',
                        'last_error_redacted': 'Quarantined post-restore (outbound pixel halted)',
                    },
                    _token=_PIXEL_OUTBOX_TOKEN,
                )
                quarantined_pixel_outbox += len(pending_pixels)

            remaining_live_pixels = Outbox.search([
                ('company_id', '=', co.id),
                ('transport_mode', '=', 'live'),
            ])
            if remaining_live_pixels:
                remaining_live_pixels._write_pixel_guarded(
                    {'transport_mode': 'simulation'},
                    _token=_PIXEL_OUTBOX_TOKEN,
                )
                quarantined_pixel_outbox += len(remaining_live_pixels)

        details = {
            'quarantined_wa_sessions': quarantined_sessions,
            'demoted_live_couriers': switched_couriers,
            'demoted_ai_providers': demoted_ai_providers,
            'demoted_voice_engines': demoted_voice_engines,
            'demoted_social_accounts': demoted_social_accounts,
            'demoted_cod_funnels': demoted_cod_funnels,
            'quarantined_pixel_outbox': quarantined_pixel_outbox,
        }
        self.env['alter3d.audit.log'].log_event(
            company=co,
            event_code='POST_RESTORE_QUARANTINE_APPLIED',
            summary=f'Post-restore outbound quarantine applied for {co.name}',
            res_model=self._name,
            res_id=0,
            details=details,
        )
        return details

    def action_apply_post_restore_quarantine(self):
        """Record-level button applying outbound channel quarantine on the backup's company."""
        now_dt = fields.Datetime.now()
        for rec in self:
            self.action_apply_company_post_restore_quarantine(rec.company_id)
            rec._write_backup_guarded(
                {
                    'post_restore_quarantine_applied': True,
                    'quarantine_applied_by': self.env.user.id,
                    'quarantine_applied_at': now_dt,
                },
                _token=_OPS_TOKEN,
            )
        return True
