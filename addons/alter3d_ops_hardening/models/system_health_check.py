import logging

from odoo import Command, SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .backup_run import _OPS_TOKEN

_logger = logging.getLogger(__name__)


_FINDING_TOKEN = object()

_HEALTH_GUARDED_FIELDS = frozenset({
    'state',
    'overall_status',
    'checked_at',
    'checked_by',
    'audit_chain_ok',
    'audit_entries_verified',
    'companies_verified_count',
    'acl_scan_ok',
    'models_scanned_count',
    'acl_rules_verified_count',
    'company_rules_verified_count',
    'unguarded_models_count',
    'backup_rpo_status',
    'latest_db_backup_id',
    'latest_db_backup_age_hours',
    'latest_media_backup_id',
    'latest_media_backup_age_hours',
    'queue_health_ok',
    'pending_jobs_count',
    'failed_jobs_count',
    'wa_quarantined_sessions_count',
    'wa_failed_messages_count',
    'shipping_unknown_count',
    'summary_report',
})

_CHATTER_FIELDS = frozenset({
    'message_follower_ids',
    'message_ids',
    'activity_ids',
    'message_main_attachment_id',
})


class Alter3dSystemHealthCheck(models.Model):
    """P17-01, P17-05..P17-07 Server-Side Security, Audit-Chain, Backup RPO & Queue Health Scanner."""

    _name = 'alter3d.system.health.check'
    _description = 'ALTER3D System Health & Security Integrity Check'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'checked_at desc, id desc'

    _alter3d_company_excluded_fields = frozenset({
        'company_id',
        'create_uid',
        'write_uid',
        'checked_by',
        'message_ids',
        'message_follower_ids',
        'message_partner_ids',
        'message_main_attachment_id',
        'activity_ids',
        'website_message_ids',
        'rating_ids',
    })

    name = fields.Char(
        string='Health Check Ref',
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
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('completed', 'Completed'),
        ],
        string='Run State',
        required=True,
        default='draft',
        readonly=True,
        index=True,
        tracking=True,
    )
    overall_status = fields.Selection(
        selection=[
            ('pending', 'Pending Scan'),
            ('healthy', 'Healthy (All Invariants Verified)'),
            ('warning', 'Warning (Action Recommended)'),
            ('critical', 'Critical (Security / Integrity Breach)'),
        ],
        string='Overall Health',
        required=True,
        default='pending',
        readonly=True,
        index=True,
        tracking=True,
    )
    rpo_db_target_hours = fields.Float(string='Online DB RPO Target (h)', default=2.0, required=True)
    rpo_media_target_hours = fields.Float(string='Nightly Media RPO Target (h)', default=26.0, required=True)

    checked_at = fields.Datetime(string='Checked At', readonly=True, copy=False)
    checked_by = fields.Many2one('res.users', string='Checked By', readonly=True, copy=False)

    # 1. Audit Chain Integrity (P1-04 / P17-01)
    audit_chain_ok = fields.Boolean(string='SHA-256 Audit Chain Intact', readonly=True, default=False, copy=False)
    audit_entries_verified = fields.Integer(string='Audit Entries Verified', readonly=True, default=0, copy=False)
    companies_verified_count = fields.Integer(string='Companies Verified', readonly=True, default=0, copy=False)

    # 2. Threat Model ACL & Multi-Company Rule Reflection (P17-01 / RC-9)
    acl_scan_ok = fields.Boolean(string='ACL & Company Rules Verified', readonly=True, default=False, copy=False)
    models_scanned_count = fields.Integer(string='alter3d.* Models Scanned', readonly=True, default=0, copy=False)
    acl_rules_verified_count = fields.Integer(string='ir.model.access Rows Verified', readonly=True, default=0, copy=False)
    company_rules_verified_count = fields.Integer(string='Company ir.rule Verified', readonly=True, default=0, copy=False)
    unguarded_models_count = fields.Integer(string='Unguarded Models Found', readonly=True, default=0, copy=False)

    # 3. Backup RPO Freshness (R-24 / P17-02)
    backup_rpo_status = fields.Selection(
        selection=[
            ('healthy', 'Fresh Within RPO'),
            ('warning_missing_recent', 'No Recent Backup / RPO Warning'),
            ('breach', 'RPO Breached'),
        ],
        string='Split Backup RPO Status',
        readonly=True,
        default='warning_missing_recent',
        copy=False,
    )
    latest_db_backup_id = fields.Many2one(
        'alter3d.backup.run',
        string='Latest Online DB Backup',
        readonly=True,
        check_company=True,
        copy=False,
    )
    latest_db_backup_age_hours = fields.Float(
        string='Latest DB Backup Age (h)',
        digits=(10, 2),
        readonly=True,
        default=-1.0,
        copy=False,
    )
    latest_media_backup_id = fields.Many2one(
        'alter3d.backup.run',
        string='Latest Nightly Media Backup',
        readonly=True,
        check_company=True,
        copy=False,
    )
    latest_media_backup_age_hours = fields.Float(
        string='Latest Media Backup Age (h)',
        digits=(10, 2),
        readonly=True,
        default=-1.0,
        copy=False,
    )

    # 4. Job Queue & Channel Backlog Health (P17-05 / P17-06)
    queue_health_ok = fields.Boolean(string='Queues & Channels Healthy', readonly=True, default=False, copy=False)
    pending_jobs_count = fields.Integer(string='Pending Queued Jobs', readonly=True, default=0, copy=False)
    failed_jobs_count = fields.Integer(string='Failed Queued Jobs', readonly=True, default=0, copy=False)
    wa_quarantined_sessions_count = fields.Integer(string='Quarantined WA Sessions', readonly=True, default=0, copy=False)
    wa_failed_messages_count = fields.Integer(string='Failed WA Messages', readonly=True, default=0, copy=False)
    shipping_unknown_count = fields.Integer(string='Shipments in Booking Unknown', readonly=True, default=0, copy=False)

    summary_report = fields.Text(string='Diagnostic Summary', readonly=True, copy=False)
    notes = fields.Text(string='Operator / Owner Notes')
    finding_ids = fields.One2many(
        'alter3d.system.health.finding',
        'health_check_id',
        string='Detailed Health Findings',
        readonly=True,
        copy=False,
    )

    _rpo_targets_positive = models.Constraint(
        'CHECK (rpo_db_target_hours > 0 AND rpo_media_target_hours > 0)',
        'RPO target hours must be strictly positive.',
    )

    @api.private
    def _assert_health_check_actor(self):
        self.ensure_one()
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if not user or not user.active:
            raise AccessError(_('Active user required to run system health checks.'))
        if self.company_id.id not in user.company_ids.ids or self.company_id.id not in self.env.companies.ids:
            raise AccessError(_('Cross-company system health check execution is forbidden.'))
        allowed = (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        )
        if not allowed:
            raise AccessError(_('Only Operational Owners or Workshop Managers may execute System Health Checks.'))
        return True

    @api.private
    def _write_health_guarded(self, vals, _token=None):
        if _token is not _OPS_TOKEN:
            raise AccessError(_('RC-2: Direct mutation of system health check results is forbidden.'))
        return super(Alter3dSystemHealthCheck, self.sudo()).write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if not self.env.su and self.env.uid != SUPERUSER_ID:
                if vals.get('state', 'draft') != 'draft' or vals.get('overall_status', 'pending') != 'pending':
                    raise AccessError(_('RC-2: System health checks must be created in Draft/Pending state.'))
                if _HEALTH_GUARDED_FIELDS & set(vals) or 'finding_ids' in vals:
                    raise AccessError(_('RC-2: Direct assignment of health scan findings or results is forbidden.'))
                user = self.env.user
                if not (
                    user.has_group('alter3d_security.group_alter3d_owner')
                    or user.has_group('alter3d_security.group_alter3d_manager')
                ):
                    raise AccessError(_('Only Operational Owners or Managers may create System Health Checks.'))
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = seq.next_by_code('alter3d.system.health.check') or 'ALTER-HLTH-NEW'
        return super().create(vals_list)

    def write(self, vals):
        if _HEALTH_GUARDED_FIELDS & set(vals) or 'finding_ids' in vals:
            raise AccessError(_('RC-2: Health scan results are computed server-side only; use Run Full Health Scan.'))
        business_keys = set(vals.keys()) - _CHATTER_FIELDS
        if business_keys:
            if 'company_id' in business_keys and not self.env.su and self.env.uid != SUPERUSER_ID:
                raise AccessError(_('System health check company cannot be reassigned.'))
            if any(rec.state == 'completed' for rec in self.sudo()) and (business_keys - {'notes'}):
                raise AccessError(_('Completed system health check parameters are immutable.'))
        return super().write(vals)

    def unlink(self):
        if any(rec.state == 'completed' for rec in self.sudo()):
            raise AccessError(_('Completed system health check records are auditable and cannot be deleted.'))
        return super().unlink()

    @api.private
    def _scan_audit_chains(self):
        """Scan SHA-256 hash-chained audit logs across target company and granted ALTER3D companies."""
        self.ensure_one()
        AuditLog = self.env['alter3d.audit.log']
        findings = []
        companies = self.company_id
        if self.env.su or self.env.user.has_group('alter3d_security.group_alter3d_owner'):
            granted_ids = set(self.env.user.sudo().company_ids.ids) if not self.env.su else set(
                self.env['res.company'].sudo().search([]).ids
            )
            alter_companies = self.env['res.company'].sudo().search([
                ('id', 'in', list(granted_ids | {self.company_id.id})),
            ])
            if alter_companies:
                companies = alter_companies

        total_entries = 0
        all_ok = True
        for co in companies:
            try:
                verified_cnt = AuditLog.verify_company_chain(co)
                total_entries += int(verified_cnt)
            except ValidationError as exc:
                all_ok = False
                findings.append({
                    'category': 'audit_chain',
                    'severity': 'critical',
                    'code': 'AUDIT_CHAIN_TAMPER_OR_GAP',
                    'target_name': co.name,
                    'message': str(exc),
                })

        if all_ok:
            findings.append({
                'category': 'audit_chain',
                'severity': 'info',
                'code': 'AUDIT_CHAIN_OK',
                'target_name': ', '.join(companies.mapped('name')),
                'message': f'Verified {total_entries} SHA-256 hash-chained audit entries across {len(companies)} company(ies).',
            })
        return all_ok, total_entries, len(companies), findings

    @api.private
    def _scan_acl_and_company_rules(self):
        """P17-01: Scan all concrete alter3d.* models for ACLs, zero wildcard writes, mixin & company ir.rule."""
        self.ensure_one()
        IrModel = self.env['ir.model'].sudo()
        IrAccess = self.env['ir.model.access'].sudo()
        IrRule = self.env['ir.rule'].sudo()
        validator_cls = type(self.env['alter3d.company.validator.mixin'])

        models_scanned = 0
        acl_rows_total = 0
        company_rules_verified = 0
        unguarded_count = 0
        findings = []

        for model_name in sorted(self.env.registry.keys()):
            if not model_name.startswith('alter3d.'):
                continue
            model_obj = self.env[model_name]
            if model_obj._abstract or not model_obj._auto:
                continue

            models_scanned += 1
            ir_model = IrModel.search([('model', '=', model_name)], limit=1)
            if not ir_model:
                unguarded_count += 1
                findings.append({
                    'category': 'acl_permissions',
                    'severity': 'critical',
                    'code': 'IR_MODEL_MISSING',
                    'target_name': model_name,
                    'message': f'Model {model_name} has no ir.model metadata record.',
                })
                continue

            acls = IrAccess.search([('model_id', '=', ir_model.id), ('active', '=', True)])
            acl_rows_total += len(acls)
            if not acls:
                unguarded_count += 1
                findings.append({
                    'category': 'acl_permissions',
                    'severity': 'critical',
                    'code': 'ACL_MISSING',
                    'target_name': model_name,
                    'message': f'Concrete model {model_name} has zero active ir.model.access rows.',
                })

            wildcard_writes = acls.filtered(
                lambda a: not a.group_id and (a.perm_write or a.perm_create or a.perm_unlink)
            )
            if wildcard_writes:
                unguarded_count += 1
                findings.append({
                    'category': 'acl_permissions',
                    'severity': 'critical',
                    'code': 'ACL_WILDCARD_MUTATION',
                    'target_name': model_name,
                    'message': f'Model {model_name} grants ungrouped (group_id=False) write/create/unlink access.',
                })

            if not model_obj._transient and 'company_id' in model_obj._fields:
                if not model_obj._check_company_auto:
                    unguarded_count += 1
                    findings.append({
                        'category': 'company_isolation',
                        'severity': 'critical',
                        'code': 'CHECK_COMPANY_AUTO_DISABLED',
                        'target_name': model_name,
                        'message': f'Company-owned model {model_name} has _check_company_auto=False.',
                    })
                if not issubclass(type(model_obj), validator_cls):
                    unguarded_count += 1
                    findings.append({
                        'category': 'company_isolation',
                        'severity': 'critical',
                        'code': 'COMPANY_VALIDATOR_MIXIN_MISSING',
                        'target_name': model_name,
                        'message': f'Company-owned model {model_name} does not inherit alter3d.company.validator.mixin.',
                    })

                rules = IrRule.search([('model_id', '=', ir_model.id), ('active', '=', True)])
                co_rules = rules.filtered(
                    lambda r: r['global'] and ('company_id' in (r.domain_force or '') or 'company_ids' in (r.domain_force or ''))
                )
                if co_rules:
                    company_rules_verified += 1
                else:
                    unguarded_count += 1
                    findings.append({
                        'category': 'company_isolation',
                        'severity': 'critical',
                        'code': 'COMPANY_RULE_MISSING',
                        'target_name': model_name,
                        'message': f'Company-owned persistent model {model_name} lacks a global company_id ir.rule.',
                    })

        acl_ok = (unguarded_count == 0)
        if acl_ok:
            findings.append({
                'category': 'acl_permissions',
                'severity': 'info',
                'code': 'ACL_AND_COMPANY_RULES_OK',
                'target_name': 'alter3d.*',
                'message': (
                    f'Scanned {models_scanned} alter3d.* models ({acl_rows_total} ACL rows, '
                    f'{company_rules_verified} global company ir.rules): 0 unguarded models.'
                ),
            })
        return acl_ok, models_scanned, acl_rows_total, company_rules_verified, unguarded_count, findings

    @api.private
    def _scan_backup_rpo(self):
        """R-24, P17-02 & F3: Require verified, encrypted uploaded_verified DB and media backups within RPO."""
        self.ensure_one()
        Backup = self.env['alter3d.backup.run'].sudo()
        now_dt = fields.Datetime.now()
        findings = []

        db_bkp = Backup.search([
            ('company_id', '=', self.company_id.id),
            ('backup_tier', '=', 'online_db_pgdump'),
            ('state', 'in', ('completed', 'verified_restored', 'failed')),
        ], order='completed_at desc, id desc', limit=1)

        media_bkp = Backup.search([
            ('company_id', '=', self.company_id.id),
            ('backup_tier', '=', 'nightly_media_2am'),
            ('state', 'in', ('completed', 'verified_restored', 'failed')),
        ], order='completed_at desc, id desc', limit=1)

        db_age = -1.0
        media_age = -1.0
        if db_bkp and db_bkp.completed_at:
            db_age = max(0.0, round((now_dt - db_bkp.completed_at).total_seconds() / 3600.0, 2))
        if media_bkp and media_bkp.completed_at:
            media_age = max(0.0, round((now_dt - media_bkp.completed_at).total_seconds() / 3600.0, 2))

        target_db = float(self.rpo_db_target_hours or 2.0)
        target_media = float(self.rpo_media_target_hours or 26.0)

        if not db_bkp:
            rpo_status = 'warning_missing_recent'
            findings.append({
                'category': 'backup_rpo',
                'severity': 'warning',
                'code': 'BACKUP_DB_NONE_RECORDED',
                'target_name': self.company_id.name,
                'message': 'No online_db_pgdump split backup recorded yet; run scripts/backup-split-online.ps1.',
            })
        elif db_bkp.state == 'failed' or db_bkp.offsite_status == 'failed':
            rpo_status = 'breach'
            findings.append({
                'category': 'backup_rpo',
                'severity': 'warning',
                'code': 'BACKUP_DB_FAILED',
                'target_name': db_bkp.name,
                'message': (
                    f'Latest online_db_pgdump ({db_bkp.name}) failed '
                    f'(state={db_bkp.state}, offsite_status={db_bkp.offsite_status}).'
                ),
            })
        elif db_bkp.offsite_status != 'uploaded_verified' or not db_bkp.offsite_encrypted:
            rpo_status = 'warning_missing_recent'
            findings.append({
                'category': 'backup_rpo',
                'severity': 'warning',
                'code': 'BACKUP_DB_OFFSITE_UNVERIFIED',
                'target_name': db_bkp.name,
                'message': (
                    f'Latest online_db_pgdump ({db_bkp.name}) lacks verified encrypted off-site copy '
                    f'(offsite_status={db_bkp.offsite_status}, offsite_encrypted={db_bkp.offsite_encrypted}).'
                ),
            })
        elif db_age < 0.0 or db_age > target_db * 4.0:
            rpo_status = 'breach'
            findings.append({
                'category': 'backup_rpo',
                'severity': 'warning',
                'code': 'BACKUP_DB_RPO_BREACH',
                'target_name': db_bkp.name,
                'message': f'Latest online_db_pgdump ({db_bkp.name}) is {db_age:.2f}h old (target RPO <= {target_db:.1f}h).',
            })
        elif db_age > target_db:
            rpo_status = 'warning_missing_recent'
            findings.append({
                'category': 'backup_rpo',
                'severity': 'warning',
                'code': 'BACKUP_DB_RPO_AGING',
                'target_name': db_bkp.name,
                'message': f'Latest online_db_pgdump ({db_bkp.name}) is {db_age:.2f}h old (target RPO <= {target_db:.1f}h).',
            })
        else:
            rpo_status = 'healthy'
            findings.append({
                'category': 'backup_rpo',
                'severity': 'info',
                'code': 'BACKUP_DB_FRESH',
                'target_name': db_bkp.name,
                'message': (
                    f'Online DB backup {db_bkp.name} is fresh and verified off-site '
                    f'({db_age:.2f}h <= {target_db:.1f}h, zero_downtime={db_bkp.zero_downtime_verified}).'
                ),
            })

        if not media_bkp:
            if rpo_status == 'healthy':
                rpo_status = 'warning_missing_recent'
            findings.append({
                'category': 'backup_rpo',
                'severity': 'warning',
                'code': 'BACKUP_MEDIA_NONE_RECORDED',
                'target_name': self.company_id.name,
                'message': (
                    'No nightly_media_2am backup recorded yet; run scripts/backup-split-online.ps1 -IncludeNightlyMedia.'
                ),
            })
        elif media_bkp.state == 'failed' or media_bkp.offsite_status == 'failed':
            rpo_status = 'breach'
            findings.append({
                'category': 'backup_rpo',
                'severity': 'warning',
                'code': 'BACKUP_MEDIA_FAILED',
                'target_name': media_bkp.name,
                'message': (
                    f'Latest nightly_media_2am ({media_bkp.name}) failed '
                    f'(state={media_bkp.state}, offsite_status={media_bkp.offsite_status}).'
                ),
            })
        elif media_bkp.offsite_status != 'uploaded_verified' or not media_bkp.offsite_encrypted:
            if rpo_status == 'healthy':
                rpo_status = 'warning_missing_recent'
            findings.append({
                'category': 'backup_rpo',
                'severity': 'warning',
                'code': 'BACKUP_MEDIA_OFFSITE_UNVERIFIED',
                'target_name': media_bkp.name,
                'message': (
                    f'Latest nightly_media_2am ({media_bkp.name}) lacks verified encrypted off-site copy '
                    f'(offsite_status={media_bkp.offsite_status}, offsite_encrypted={media_bkp.offsite_encrypted}).'
                ),
            })
        elif media_age < 0.0 or media_age > target_media * 2.0:
            rpo_status = 'breach'
            findings.append({
                'category': 'backup_rpo',
                'severity': 'warning',
                'code': 'BACKUP_MEDIA_RPO_BREACH',
                'target_name': media_bkp.name,
                'message': f'Nightly media sync {media_bkp.name} is {media_age:.2f}h old (target <= {target_media:.1f}h).',
            })
        elif media_age > target_media:
            if rpo_status == 'healthy':
                rpo_status = 'warning_missing_recent'
            findings.append({
                'category': 'backup_rpo',
                'severity': 'warning',
                'code': 'BACKUP_MEDIA_AGING',
                'target_name': media_bkp.name,
                'message': f'Nightly media sync {media_bkp.name} is {media_age:.2f}h old (target <= {target_media:.1f}h).',
            })
        else:
            findings.append({
                'category': 'backup_rpo',
                'severity': 'info',
                'code': 'BACKUP_MEDIA_FRESH',
                'target_name': media_bkp.name,
                'message': (
                    f'Nightly media backup {media_bkp.name} is fresh and verified off-site '
                    f'({media_age:.2f}h <= {target_media:.1f}h).'
                ),
            })

        return rpo_status, db_bkp, db_age, media_bkp, media_age, findings

    @api.private
    def _scan_queues_and_channels(self):
        """P17-05 & P17-06: Inspect durable job queue, WhatsApp quarantine/failures, and courier unknown holds."""
        self.ensure_one()
        cid = self.company_id.id
        findings = []

        Queue = self.env['alter3d.job.queue'].sudo()
        pending_jobs = Queue.search_count([('company_id', '=', cid), ('state', '=', 'pending')])
        failed_jobs = Queue.search_count([('company_id', '=', cid), ('state', '=', 'failed')])

        wa_quarantined = 0
        if 'alter3d.whatsapp.session' in self.env:
            wa_quarantined = self.env['alter3d.whatsapp.session'].sudo().search_count([
                ('company_id', '=', cid),
                ('active', '=', True),
                ('session_state', '=', 'quarantined_post_restore'),
            ])

        wa_failed = 0
        if 'alter3d.whatsapp.message' in self.env:
            wa_failed = self.env['alter3d.whatsapp.message'].sudo().search_count([
                ('company_id', '=', cid),
                ('state', '=', 'failed'),
            ])

        shp_unknown = 0
        if 'alter3d.shipment' in self.env:
            shp_unknown = self.env['alter3d.shipment'].sudo().search_count([
                ('company_id', '=', cid),
                ('state', '=', 'booking_unknown'),
            ])

        queue_ok = (failed_jobs == 0 and shp_unknown == 0)
        if failed_jobs > 0:
            findings.append({
                'category': 'queue_backlog',
                'severity': 'warning',
                'code': 'JOB_QUEUE_FAILED_ITEMS',
                'target_name': 'alter3d.job.queue',
                'message': f'{failed_jobs} queued job(s) are in Failed state and require review.',
            })
        if shp_unknown > 0:
            findings.append({
                'category': 'queue_backlog',
                'severity': 'warning',
                'code': 'SHIPMENT_BOOKING_UNKNOWN',
                'target_name': 'alter3d.shipment',
                'message': f'{shp_unknown} shipment(s) are in booking_unknown state; use R-20 Auto-Lookup Retry.',
            })
        if wa_quarantined > 0:
            findings.append({
                'category': 'queue_backlog',
                'severity': 'warning',
                'code': 'WA_POST_RESTORE_QUARANTINE_ACTIVE',
                'target_name': 'alter3d.whatsapp.session',
                'message': f'{wa_quarantined} WhatsApp session(s) paused in post-restore quarantine.',
            })
        if queue_ok and wa_quarantined == 0:
            findings.append({
                'category': 'queue_backlog',
                'severity': 'info',
                'code': 'QUEUES_HEALTHY',
                'target_name': self.company_id.name,
                'message': f'Queues healthy (pending_jobs={pending_jobs}, failed_jobs=0, booking_unknown=0).',
            })

        return queue_ok, pending_jobs, failed_jobs, wa_quarantined, wa_failed, shp_unknown, findings

    def action_run_health_scan(self):
        """Execute full server-side security, audit-chain, ACL/rule, backup RPO, and queue scan."""
        Finding = self.env['alter3d.system.health.finding']
        now_dt = fields.Datetime.now()

        for rec in self:
            rec._assert_health_check_actor()

            audit_ok, audit_cnt, co_cnt, f_audit = rec._scan_audit_chains()
            acl_ok, mod_cnt, acl_cnt, rule_cnt, unguarded_cnt, f_acl = rec._scan_acl_and_company_rules()
            rpo_status, db_bkp, db_age, med_bkp, med_age, f_bkp = rec._scan_backup_rpo()
            q_ok, q_pend, q_fail, wa_quar, wa_fail, shp_unk, f_q = rec._scan_queues_and_channels()

            all_findings = f_audit + f_acl + f_bkp + f_q
            has_critical = any(item['severity'] == 'critical' for item in all_findings)
            has_warning = any(item['severity'] == 'warning' for item in all_findings)

            if has_critical or not audit_ok or not acl_ok:
                overall = 'critical'
            elif has_warning or rpo_status != 'healthy' or not q_ok:
                overall = 'warning'
            else:
                overall = 'healthy'

            summary_lines = [
                f'Overall Status: {overall.upper()}',
                f'Audit Chain: {"OK" if audit_ok else "CRITICAL"} ({audit_cnt} entries across {co_cnt} company(ies))',
                f'Model ACL & Isolation: {"OK" if acl_ok else "CRITICAL"} ({mod_cnt} models, {acl_cnt} ACLs, {rule_cnt} company rules, {unguarded_cnt} unguarded)',
                f'Split Backup RPO: {rpo_status} (latest DB age={db_age:.2f}h)' if db_age >= 0 else f'Split Backup RPO: {rpo_status} (no online DB backup recorded yet)',
                f'Queues & Channels: {"OK" if q_ok else "WARNING"} (pending={q_pend}, failed={q_fail}, wa_quarantined={wa_quar}, booking_unknown={shp_unk})',
            ]

            Finding._replace_findings_for_check(rec, all_findings, _token=_FINDING_TOKEN)
            rec._write_health_guarded(
                {
                    'state': 'completed',
                    'overall_status': overall,
                    'checked_at': now_dt,
                    'checked_by': self.env.user.id,
                    'audit_chain_ok': audit_ok,
                    'audit_entries_verified': audit_cnt,
                    'companies_verified_count': co_cnt,
                    'acl_scan_ok': acl_ok,
                    'models_scanned_count': mod_cnt,
                    'acl_rules_verified_count': acl_cnt,
                    'company_rules_verified_count': rule_cnt,
                    'unguarded_models_count': unguarded_cnt,
                    'backup_rpo_status': rpo_status,
                    'latest_db_backup_id': db_bkp.id if db_bkp else False,
                    'latest_db_backup_age_hours': db_age,
                    'latest_media_backup_id': med_bkp.id if med_bkp else False,
                    'latest_media_backup_age_hours': med_age,
                    'queue_health_ok': q_ok,
                    'pending_jobs_count': q_pend,
                    'failed_jobs_count': q_fail,
                    'wa_quarantined_sessions_count': wa_quar,
                    'wa_failed_messages_count': wa_fail,
                    'shipping_unknown_count': shp_unk,
                    'summary_report': '\n'.join(summary_lines),
                },
                _token=_OPS_TOKEN,
            )

            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='SYSTEM_HEALTH_CHECK_COMPLETED',
                summary=f'System health check {rec.name} completed ({overall})',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'health_ref': rec.name,
                    'overall_status': overall,
                    'audit_chain_ok': audit_ok,
                    'acl_scan_ok': acl_ok,
                    'models_scanned': mod_cnt,
                    'unguarded_models': unguarded_cnt,
                    'backup_rpo_status': rpo_status,
                    'queue_health_ok': q_ok,
                },
            )
        return True

    @api.model
    def run_quick_company_health_check(self, company=None):
        """Convenience creator + runner returning a completed alter3d.system.health.check record."""
        co = company or self.env.company
        co_rec = co if isinstance(co, models.BaseModel) else self.env['res.company'].browse(int(co))
        check = self.with_company(co_rec.id).create({'company_id': co_rec.id})
        check.action_run_health_scan()
        return check

    @api.model
    def cron_run_hourly_backup_health_watchdog(self, company=None):
        """F3: Hourly server-side health & backup RPO watchdog; logs WARNING/ERROR locally with zero external calls."""
        if company is not None:
            companies = company if isinstance(company, models.BaseModel) else self.env['res.company'].sudo().browse(int(company))
        else:
            companies = self.env['res.company'].sudo().search([('active', '=', True)], order='id asc')

        checks = self.browse()
        for co in companies:
            check = self.sudo().with_company(co.id).run_quick_company_health_check(co)
            checks |= check
            if check.overall_status != 'healthy':
                alert_codes = ', '.join(
                    check.finding_ids.filtered(lambda f: f.severity != 'info').mapped('code')
                ) or 'NONE'
                msg = (
                    'ALTER3D health watchdog non-healthy snapshot %s for company %s (id=%s): '
                    'overall=%s, backup_rpo=%s, codes=[%s]'
                )
                args = (check.name, co.name, co.id, check.overall_status, check.backup_rpo_status, alert_codes)
                if check.overall_status == 'critical' or check.backup_rpo_status == 'breach':
                    _logger.error(msg, *args)
                else:
                    _logger.warning(msg, *args)
        return checks


class Alter3dSystemHealthFinding(models.Model):
    """Immutable server-generated diagnostic line items attached to alter3d.system.health.check."""

    _name = 'alter3d.system.health.finding'
    _description = 'ALTER3D System Health Diagnostic Finding'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
    ]
    _check_company_auto = True
    _order = 'id asc'

    health_check_id = fields.Many2one(
        'alter3d.system.health.check',
        string='Health Check',
        required=True,
        index=True,
        ondelete='cascade',
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        related='health_check_id.company_id',
        store=True,
        readonly=True,
        index=True,
    )
    category = fields.Selection(
        selection=[
            ('audit_chain', 'Audit Chain Integrity'),
            ('acl_permissions', 'Model ACL Permissions'),
            ('company_isolation', 'Multi-Company Isolation'),
            ('backup_rpo', 'Split Backup RPO'),
            ('queue_backlog', 'Queues & Channel Quarantine'),
        ],
        string='Category',
        required=True,
        readonly=True,
    )
    severity = fields.Selection(
        selection=[
            ('info', 'Info / Verified'),
            ('warning', 'Warning'),
            ('critical', 'Critical'),
        ],
        string='Severity',
        required=True,
        readonly=True,
    )
    code = fields.Char(string='Check Code', required=True, readonly=True)
    target_name = fields.Char(string='Target Model / Scope', readonly=True)
    message = fields.Text(string='Details', required=True, readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(_('RC-2: System health findings are created exclusively by Run Full Health Scan.'))

    def write(self, vals):
        raise AccessError(_('RC-2: System health findings are immutable.'))

    def unlink(self):
        raise AccessError(_('RC-2: System health findings are immutable and cannot be deleted directly.'))

    @api.model
    @api.private
    def _replace_findings_for_check(self, check_rec, finding_dicts, _token=None):
        if _token is not _FINDING_TOKEN:
            raise AccessError(_('Unauthorized health finding mutation refused.'))
        existing = self.sudo().search([('health_check_id', '=', check_rec.id)])
        if existing:
            super(Alter3dSystemHealthFinding, existing).unlink()
        rows = [
            {
                'health_check_id': check_rec.id,
                'category': item['category'],
                'severity': item['severity'],
                'code': item['code'],
                'target_name': item.get('target_name') or '',
                'message': item['message'],
            }
            for item in (finding_dicts or [])
        ]
        if rows:
            return super(Alter3dSystemHealthFinding, self.sudo()).create(rows)
        return self.browse()
