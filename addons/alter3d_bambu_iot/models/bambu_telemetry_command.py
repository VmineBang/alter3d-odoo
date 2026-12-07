from datetime import timedelta
import hashlib
import json
import uuid

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


_COMMAND_TOKEN = object()

_COMMAND_GUARDED_FIELDS = frozenset({
    'state',
    'idempotency_key',
    'dispatched_by',
    'dispatched_at',
    'acknowledged_at',
    'expires_at',
    'outcome_code',
    'attempt_count',
    'approved_file_sha256',
})


class Alter3dBambuTelemetrySync(models.Model):
    """P8-03 / D-TD-08: Append-only Bambu MQTT/Cloud telemetry & progress/ETA correlation ledger."""

    _name = 'alter3d.bambu.telemetry.sync'
    _description = 'ALTER3D Bambu Telemetry Sync Observation'
    _inherit = ['alter3d.company.validator.mixin']
    _check_company_auto = True
    _order = 'observed_at desc, id desc'

    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        readonly=True,
        index=True,
        ondelete='restrict',
    )
    printer_id = fields.Many2one(
        'alter3d.printer',
        string='Printer',
        required=True,
        readonly=True,
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    telemetry_id = fields.Many2one(
        'alter3d.printer.telemetry',
        string='Hub Telemetry Record',
        readonly=True,
        check_company=True,
        ondelete='set null',
    )
    job_id = fields.Many2one(
        'alter3d.print.job',
        string='Correlated Print Job',
        readonly=True,
        check_company=True,
        ondelete='set null',
    )
    attempt_id = fields.Many2one(
        'alter3d.print.attempt',
        string='Correlated Attempt',
        readonly=True,
        check_company=True,
        ondelete='set null',
    )
    queue_slot_id = fields.Many2one(
        'alter3d.printer.queue.slot',
        string='Correlated Queue Slot',
        readonly=True,
        check_company=True,
        ondelete='set null',
    )
    source_mode = fields.Selection(
        selection=[
            ('simulation', 'Safe Simulator'),
            ('bambu_studio', 'Bambu Studio / Handy Cloud'),
            ('lan_mqtt', 'Bambu LAN MQTT'),
        ],
        string='Source Mode',
        required=True,
        readonly=True,
        default='simulation',
    )
    raw_gcode_state = fields.Char(string='Bambu gcode_state', required=True, readonly=True)
    normalized_status = fields.Selection(
        selection=[
            ('idle', 'Idle'),
            ('preparing', 'Preparing'),
            ('printing', 'Printing'),
            ('paused', 'Paused'),
            ('completed', 'Completed'),
            ('failed', 'Failed'),
            ('unknown', 'Unknown'),
        ],
        string='Normalized Status',
        required=True,
        readonly=True,
    )
    progress_pct = fields.Float(string='Progress (%)', digits=(5, 1), readonly=True)
    remaining_minutes = fields.Integer(string='Remaining (min)', readonly=True)
    eta_at = fields.Datetime(string='Estimated Completion (ETA)', readonly=True)
    nozzle_temp_c = fields.Float(string='Nozzle Temp (C)', digits=(6, 1), readonly=True)
    bed_temp_c = fields.Float(string='Bed Temp (C)', digits=(6, 1), readonly=True)
    chamber_temp_c = fields.Float(string='Chamber Temp (C)', digits=(6, 1), readonly=True)
    ams_humidity_index = fields.Integer(string='AMS Humidity Index', readonly=True)
    active_slot_no = fields.Integer(string='Active AMS Slot #', readonly=True)
    hms_code = fields.Char(string='HMS / Error Code', readonly=True)
    subtask_name = fields.Char(string='Vendor Subtask Label', readonly=True)
    is_unmatched_external = fields.Boolean(string='Unmatched External Print (D-TD-08)', default=False, readonly=True)
    observed_at = fields.Datetime(string='Observed At', required=True, readonly=True)
    payload_hash = fields.Char(string='Payload SHA-256', size=64, required=True, readonly=True, index=True)

    _company_hash_uniq = models.Constraint(
        'UNIQUE (company_id, payload_hash)',
        'Duplicate Bambu telemetry sync payload hash in company.',
    )

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            raise AccessError(_('Bambu telemetry sync entries must be recorded through server-side telemetry collectors.'))
        return super().create(vals_list)

    def write(self, vals):
        raise AccessError(_('Bambu telemetry sync records are append-only and immutable.'))

    def unlink(self):
        raise AccessError(_('Bambu telemetry sync records are append-only and cannot be deleted.'))

    @api.model
    @api.private
    def _ingest_bambu_observation(
        self,
        printer,
        raw_payload,
        source_mode='simulation',
        external_event_key=False,
        job=False,
        attempt=False,
        queue_slot=False,
    ):
        """Validate Bambu payload, deduplicate, feed Phase 7 telemetry, and correlate explicitly (never guess)."""
        if not isinstance(raw_payload, dict) or 'gcode_state' not in raw_payload:
            raise ValidationError(_('D-TD-05: Malformed Bambu telemetry payload (missing gcode_state).'))

        prt = printer.sudo()
        Adapter = self.env['alter3d.bambu.adapter']
        Telemetry = self.env['alter3d.printer.telemetry']

        raw_state = str(raw_payload.get('gcode_state') or '').strip().upper()
        norm_status = Adapter._normalize_gcode_state(raw_state)
        prog = float(raw_payload.get('mc_percent') or 0.0)
        rem_min = max(0, int(raw_payload.get('mc_remaining_time') or 0))
        noz_t = float(raw_payload.get('nozzle_temper') or 0.0)
        bed_t = float(raw_payload.get('bed_temper') or 0.0)
        ch_t = float(raw_payload.get('chamber_temper') or 0.0)
        hum = int(raw_payload.get('ams_humidity_index') or 0)
        slot_no = int(raw_payload.get('active_tray_id') or 0)
        hms_code = str(raw_payload.get('hms_code') or '').strip() or False
        subtask_name = str(raw_payload.get('subtask_name') or '').strip() or False

        obs_dt = fields.Datetime.now()
        if raw_payload.get('observed_at'):
            try:
                obs_dt = fields.Datetime.to_datetime(raw_payload['observed_at']) or obs_dt
            except Exception:
                obs_dt = fields.Datetime.now()
        eta_dt = (obs_dt + timedelta(minutes=rem_min)) if rem_min > 0 else False

        ext_key = external_event_key or f'{prt.id}-{fields.Datetime.to_string(obs_dt)}-{raw_state}-{prog:.1f}-{uuid.uuid4().hex[:8]}'
        canonical = json.dumps({
            'printer_id': prt.id,
            'source_mode': source_mode,
            'gcode_state': raw_state,
            'progress': round(prog, 1),
            'remaining': rem_min,
            'ext_key': ext_key,
        }, sort_keys=True)
        digest = hashlib.sha256(canonical.encode('utf-8')).hexdigest()

        existing = self.sudo().search([
            ('company_id', '=', prt.company_id.id),
            ('payload_hash', '=', digest),
        ], limit=1)
        if existing:
            return existing

        # Explicit job / attempt / queue_slot correlation ONLY (D-TD-08: never guess by filename similarity)
        qslot = queue_slot.sudo() if isinstance(queue_slot, models.BaseModel) and queue_slot else False
        att = attempt.sudo() if isinstance(attempt, models.BaseModel) and attempt else (qslot.attempt_id if qslot else False)
        job_rec = job.sudo() if isinstance(job, models.BaseModel) and job else (qslot.job_id if qslot else (att.job_id if att else False))
        if not qslot and not job_rec and not att:
            active_slots = prt.queue_slot_ids.filtered(lambda q: q.state == 'active')
            if len(active_slots) == 1:
                qslot = active_slots[0]
                att = qslot.attempt_id
                job_rec = qslot.job_id

        if job_rec and job_rec.company_id != prt.company_id:
            raise ValidationError(_('Cross-company telemetry correlation is forbidden.'))

        unmatched = bool(norm_status in ('preparing', 'printing', 'paused') and not job_rec and not qslot)

        hub_tel = Telemetry._ingest_telemetry_sample(
            printer=prt,
            source_mode=source_mode,
            observed_at=obs_dt,
            printer_status=norm_status,
            progress_pct=prog,
            remaining_minutes=rem_min,
            nozzle_temp_c=noz_t,
            bed_temp_c=bed_t,
            chamber_temp_c=ch_t,
            ams_humidity_index=hum,
            active_slot_no=slot_no,
            error_code=hms_code,
            attempt=att,
            external_event_key=ext_key,
        )

        return self.sudo().create({
            'company_id': prt.company_id.id,
            'printer_id': prt.id,
            'telemetry_id': hub_tel.id,
            'job_id': job_rec.id if job_rec else False,
            'attempt_id': att.id if att else False,
            'queue_slot_id': qslot.id if qslot else False,
            'source_mode': source_mode,
            'raw_gcode_state': raw_state,
            'normalized_status': norm_status,
            'progress_pct': round(prog, 1),
            'remaining_minutes': rem_min,
            'eta_at': eta_dt,
            'nozzle_temp_c': noz_t,
            'bed_temp_c': bed_t,
            'chamber_temp_c': ch_t,
            'ams_humidity_index': hum,
            'active_slot_no': slot_no,
            'hms_code': hms_code,
            'subtask_name': subtask_name,
            'is_unmatched_external': unmatched,
            'observed_at': obs_dt,
            'payload_hash': digest,
        })


class Alter3dBambuCommand(models.Model):
    """P8-04 & P8-05: 4-gate supervised printer command ledger with expiry & uncertain-outcome reconciliation."""

    _name = 'alter3d.bambu.command'
    _description = 'ALTER3D Bambu Supervised Printer Command'
    _inherit = ['alter3d.workshop.company.guard.mixin', 'alter3d.company.validator.mixin', 'mail.thread']
    _check_company_auto = True
    _order = 'id desc'

    name = fields.Char(string='Command Ref', required=True, copy=False, default='New', readonly=True)
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    printer_id = fields.Many2one(
        'alter3d.printer',
        string='Printer',
        required=True,
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    command_type = fields.Selection(
        selection=[
            ('upload_file', 'Upload Sliced .3MF'),
            ('start_job', 'Start Print Job'),
            ('pause_job', 'Pause Print'),
            ('resume_job', 'Resume Print'),
            ('cancel_job', 'Cancel Print'),
        ],
        string='Command',
        required=True,
        default='upload_file',
    )
    job_id = fields.Many2one(
        'alter3d.print.job',
        string='Print Job',
        check_company=True,
        ondelete='restrict',
    )
    queue_slot_id = fields.Many2one(
        'alter3d.printer.queue.slot',
        string='Queue Slot',
        check_company=True,
        ondelete='restrict',
    )
    file_asset_id = fields.Many2one(
        'alter3d.file.asset',
        string='Sliced File Asset',
        check_company=True,
        ondelete='restrict',
    )
    file_version_id = fields.Many2one(
        'alter3d.file.version',
        string='Approved File Version',
        check_company=True,
        ondelete='restrict',
    )
    approved_file_sha256 = fields.Char(string='Bound SHA-256', size=64, readonly=True, copy=False)
    idempotency_key = fields.Char(string='Idempotency Key', readonly=True, copy=False, index=True)
    ttl_seconds = fields.Integer(string='Expiry TTL (s)', default=60, required=True)
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('dispatched', 'Dispatched (Awaiting Ack)'),
            ('acknowledged', 'Acknowledged'),
            ('uncertain', 'Uncertain Outcome (Reconcile Required)'),
            ('expired', 'Expired'),
            ('failed', 'Failed / Rejected'),
            ('cancelled', 'Cancelled'),
        ],
        string='State',
        required=True,
        default='draft',
        readonly=True,
        index=True,
        tracking=True,
    )
    dispatched_by = fields.Many2one('res.users', string='Dispatched By', readonly=True, check_company=True)
    dispatched_at = fields.Datetime(string='Dispatched At', readonly=True)
    expires_at = fields.Datetime(string='Expires At', readonly=True)
    acknowledged_at = fields.Datetime(string='Acknowledged At', readonly=True)
    outcome_code = fields.Char(string='Outcome Code', readonly=True)
    outcome_detail = fields.Text(string='Outcome Detail', readonly=True)
    attempt_count = fields.Integer(string='Dispatch Attempts', default=0, readonly=True)

    _company_idem_uniq = models.Constraint(
        'UNIQUE (company_id, idempotency_key)',
        'Command idempotency key must be unique per company.',
    )

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if not self.env.su:
                if vals.get('state', 'draft') != 'draft':
                    raise AccessError(_('RC-2: Supervised Bambu commands must be created in Draft state.'))
                if _COMMAND_GUARDED_FIELDS & set(vals):
                    raise AccessError(_('RC-2: Direct assignment of command lifecycle or idempotency metadata is forbidden.'))
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = seq.next_by_code('alter3d.bambu.command') or 'BCMD/NEW'
            if vals.get('printer_id') and not vals.get('company_id'):
                prt = self.env['alter3d.printer'].sudo().browse(vals['printer_id'])
                if prt.exists():
                    vals['company_id'] = prt.company_id.id
        return super().create(vals_list)

    @api.private
    def _write_command_guarded(self, vals, _token=None):
        """Module-private transition writer gated by _COMMAND_TOKEN (RC-2)."""
        if _token is not _COMMAND_TOKEN:
            raise AccessError(_('RC-2: Unauthorized Bambu command state transition refused.'))
        return super(Alter3dBambuCommand, self.sudo()).write(vals)

    def write(self, vals):
        if _COMMAND_GUARDED_FIELDS & set(vals):
            raise AccessError(_(
                'RC-2: Direct modification of Bambu command state, expiry, or idempotency metadata is forbidden.'
            ))
        if any(rec.state != 'draft' for rec in self.sudo()):
            raise AccessError(_('Dispatched or terminal Bambu commands cannot be edited.'))
        return super().write(vals)

    def unlink(self):
        if any(rec.state != 'draft' for rec in self.sudo()):
            raise AccessError(_('Non-draft Bambu commands are auditable records and cannot be deleted.'))
        return super().unlink()

    @api.private
    def _assert_four_gates_and_lock(self):
        """D-TD-09: Enforce Capability, User Permission, Business Workflow/SHA-256, and Printer State gates."""
        self.ensure_one()
        cmd = self.sudo()
        prt = cmd.printer_id

        # Gate 2: User permission (Company-scoped workshop operator / production / manager / owner)
        prt._assert_printer_staff(require_tech_or_manager=False)

        # Gate 4 (Concurrency lock first): Serialize commands per printer row
        self.env.cr.execute('SELECT id FROM alter3d_printer WHERE id = %s FOR UPDATE', (prt.id,))
        in_flight = self.sudo().search([
            ('printer_id', '=', prt.id),
            ('id', '!=', cmd.id),
            ('state', 'in', ('dispatched', 'uncertain')),
        ], limit=1)
        if in_flight:
            raise ValidationError(_(
                'D-TD-06: Printer %(prt)s already has an in-flight or uncertain command (%(cmd)s). '
                'Reconcile or let it expire first.'
            ) % {'prt': prt.name, 'cmd': in_flight.name})

        if prt.ownership_type != 'owned_fleet':
            raise ValidationError(_('Cannot dispatch commands to Resale Stock unit %s.') % prt.name)
        if prt.maintenance_hold or prt.operational_state in ('maintenance_hold', 'retired', 'error'):
            raise ValidationError(_('Printer %s is on Maintenance Hold or Fault state.') % prt.name)

        # R-19: Bambu Cloud/Handy mode and LAN Read-Only forbid remote control/upload commands
        if cmd.command_type in ('upload_file', 'start_job', 'pause_job', 'resume_job', 'cancel_job'):
            if prt.bambu_connection_mode == 'bambu_cloud_handy':
                raise ValidationError(_(
                    'R-19: Printer %s is in Bambu Studio + Handy Monitor mode; remote LAN control/upload commands are blocked.'
                ) % prt.name)
            if prt.bambu_connection_mode == 'lan_readonly':
                raise ValidationError(_(
                    'Printer %s is in LAN Read-Only mode; remote control/upload commands are blocked.'
                ) % prt.name)
        if cmd.command_type in ('start_job', 'pause_job', 'resume_job', 'cancel_job'):
            if prt.bambu_connection_mode == 'lan_developer' and not prt.bambu_remote_control_enabled:
                raise ValidationError(_(
                    'Remote Control Opt-In must be explicitly enabled for LAN Developer Mode on %s.'
                ) % prt.name)
            if prt.telemetry_state != 'fresh':
                raise ValidationError(_(
                    'D-TD-09 Gate 4: Fresh printer telemetry is required before dispatching %s (current=%s).'
                ) % (cmd.command_type, prt.telemetry_state))

        # Gate 1: Capability matrix check (must be VERIFIED SUPPORTED for current firmware)
        cap = prt.bambu_capability_ids.filtered(lambda c: c.capability_key == cmd.command_type)[:1]
        if not cap or cap.support_status != 'verified_supported':
            raise ValidationError(_(
                'D-TD-09 Gate 1: Capability %(cap)s is not VERIFIED SUPPORTED on %(prt)s (status=%(st)s).'
            ) % {'cap': cmd.command_type, 'prt': prt.name, 'st': cap.support_status if cap else 'missing'})
        if cap.observed_firmware and prt.firmware_version and cap.observed_firmware != prt.firmware_version:
            raise ValidationError(_(
                'D-TD-04: Printer firmware changed (%s -> %s); re-verify capability %s before dispatch.'
            ) % (cap.observed_firmware, prt.firmware_version, cmd.command_type))

        # Gate 3: Business workflow & approved file SHA-256 lineage check (AF-09)
        sha_to_bind = False
        if cmd.command_type in ('upload_file', 'start_job'):
            job = cmd.job_id
            if not job:
                raise ValidationError(_('D-TD-09 Gate 3: Print Job is required for %s.') % cmd.command_type)
            if job.state not in ('design_approved', 'queued', 'printing'):
                raise ValidationError(_('Print Job %s must be Design Approved / Queued before dispatch.') % job.name)
            job._assert_commercial_release_eligible()

            asset = cmd.file_asset_id
            ver = cmd.file_version_id or (asset.current_version_id if asset else False)
            if not asset or not ver:
                raise ValidationError(_('D-TD-09 Gate 3: Approved file asset & version are required before upload/start.'))
            if getattr(asset, 'in_trash', False) or asset.state == 'trashed':
                raise ValidationError(_('Cannot dispatch a trashed file asset (%s).') % asset.name)
            matching_part = job.part_ids.filtered(lambda p: p.design_asset_id == asset)[:1]
            if not matching_part:
                raise ValidationError(_('File asset %s is not bound to Print Job %s.') % (asset.name, job.name))
            if matching_part.sha256_snapshot and ver.sha256_hash != matching_part.sha256_snapshot:
                raise ValidationError(_(
                    'AF-09: File SHA-256 mismatch on %s; re-approve design before dispatching.'
                ) % asset.name)
            sha_to_bind = ver.sha256_hash
        return sha_to_bind

    def action_dispatch(self, simulated_outcome='acknowledged'):
        """P8-04 / P8-05: Execute 4-gate supervised command dispatch with idempotency & expiry."""
        Adapter = self.env['alter3d.bambu.adapter']
        for rec in self:
            if rec.state == 'uncertain':
                raise ValidationError(_(
                    'P8-05: Command %s has an UNCERTAIN outcome; reconcile printer state before retrying.'
                ) % rec.name)
            if rec.state not in ('draft', 'expired', 'failed'):
                raise ValidationError(_('Only Draft, Expired, or Failed commands can be dispatched.'))

            sha_bound = rec._assert_four_gates_and_lock()
            now_dt = fields.Datetime.now()
            exp_dt = now_dt + timedelta(seconds=max(10, int(rec.ttl_seconds or 60)))
            idem_key = rec.idempotency_key or f'CMD-{rec.company_id.id}-{rec.id}-{uuid.uuid4().hex[:12]}'

            pre_vals = {
                'idempotency_key': idem_key,
                'dispatched_by': self.env.uid,
                'dispatched_at': now_dt,
                'expires_at': exp_dt,
                'attempt_count': (rec.sudo().attempt_count or 0) + 1,
                'state': 'dispatched',
            }
            if sha_bound:
                pre_vals['approved_file_sha256'] = sha_bound
            rec._write_command_guarded(pre_vals, _token=_COMMAND_TOKEN)

            result = Adapter._dispatch_control_command(rec, simulated_outcome=simulated_outcome)
            status = result.get('status')
            if status == 'rejected':
                raise ValidationError(result.get('detail') or _('Command rejected by Bambu adapter.'))

            post_vals = {
                'outcome_code': result.get('outcome_code'),
                'outcome_detail': result.get('detail'),
            }
            if status == 'acknowledged':
                post_vals['state'] = 'acknowledged'
                post_vals['acknowledged_at'] = fields.Datetime.now()
            elif status == 'uncertain':
                post_vals['state'] = 'uncertain'
            elif status == 'failed':
                post_vals['state'] = 'failed'
            else:
                post_vals['state'] = 'dispatched'

            rec._write_command_guarded(post_vals, _token=_COMMAND_TOKEN)
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='BAMBU_COMMAND_DISPATCHED',
                summary=f'Command {rec.name} ({rec.command_type}) -> {post_vals["state"]}',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'command_ref': rec.name,
                    'command_type': rec.command_type,
                    'printer_id': rec.printer_id.id,
                    'state': post_vals['state'],
                    'outcome_code': result.get('outcome_code'),
                    'idempotency_key': idem_key,
                },
            )
        return True

    def action_reconcile_outcome(self, observed_succeeded=True, note='Reconciled against printer telemetry'):
        """P8-05: Explicitly reconcile an UNCERTAIN command after verifying actual printer state."""
        for rec in self:
            rec.printer_id._assert_printer_staff(require_tech_or_manager=False)
            if rec.state != 'uncertain':
                raise ValidationError(_('Only UNCERTAIN commands can be reconciled.'))
            target_state = 'acknowledged' if observed_succeeded else 'failed'
            vals = {
                'state': target_state,
                'outcome_code': 'RECONCILED_CONFIRMED' if observed_succeeded else 'RECONCILED_NOT_EXECUTED',
                'outcome_detail': note,
            }
            if observed_succeeded:
                vals['acknowledged_at'] = fields.Datetime.now()
            rec._write_command_guarded(vals, _token=_COMMAND_TOKEN)
        return True

    def action_expire_stale_commands(self):
        """P8-05: Transition timed-out dispatched commands past expires_at into Expired."""
        now_dt = fields.Datetime.now()
        targets = self if self else self.search([('state', '=', 'dispatched'), ('expires_at', '<=', now_dt)])
        expired = 0
        for rec in targets:
            rec.printer_id._assert_printer_staff(require_tech_or_manager=False)
            if rec.state == 'dispatched' and rec.expires_at and now_dt >= rec.expires_at:
                rec._write_command_guarded(
                    {
                        'state': 'expired',
                        'outcome_code': 'COMMAND_EXPIRED',
                        'outcome_detail': 'Command TTL elapsed before printer acknowledgment.',
                    },
                    _token=_COMMAND_TOKEN,
                )
                expired += 1
        return expired

    def action_cancel_command(self):
        for rec in self:
            rec.printer_id._assert_printer_staff(require_tech_or_manager=False)
            if rec.state not in ('draft', 'failed', 'expired'):
                raise ValidationError(_('Cannot cancel a dispatched/acknowledged/uncertain command directly.'))
            rec._write_command_guarded({'state': 'cancelled'}, _token=_COMMAND_TOKEN)
        return True


class Alter3dBambuMedia(models.Model):
    """P8-06: Camera snapshot and timelapse attachment metadata hooks."""

    _name = 'alter3d.bambu.media'
    _description = 'ALTER3D Bambu Camera & Timelapse Hook'
    _inherit = ['alter3d.workshop.company.guard.mixin', 'alter3d.company.validator.mixin']
    _check_company_auto = True
    _order = 'capture_at desc, id desc'

    name = fields.Char(string='Media Ref', required=True, copy=False, default='New', readonly=True)
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    printer_id = fields.Many2one(
        'alter3d.printer',
        string='Printer',
        required=True,
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    job_id = fields.Many2one('alter3d.print.job', string='Print Job', check_company=True, ondelete='set null')
    attempt_id = fields.Many2one('alter3d.print.attempt', string='Attempt', check_company=True, ondelete='set null')
    media_type = fields.Selection(
        selection=[
            ('camera_snapshot', 'Camera Snapshot'),
            ('timelapse_video', 'Timelapse Recording'),
            ('hms_frame', 'HMS Fault Frame'),
        ],
        string='Media Type',
        required=True,
        default='camera_snapshot',
    )
    source_mode = fields.Char(string='Capture Source Mode', default='simulation_safe')
    capture_at = fields.Datetime(string='Captured At', required=True, default=fields.Datetime.now, readonly=True)
    file_asset_id = fields.Many2one(
        'alter3d.file.asset',
        string='Vault File Asset',
        check_company=True,
        ondelete='set null',
    )
    stream_descriptor = fields.Char(
        string='Sanitized Stream / Hook Descriptor',
        help='Metadata reference only; never embeds passwords or access codes.',
    )
    state = fields.Selection(
        selection=[
            ('captured', 'Captured'),
            ('archived', 'Archived (R-24 Nightly Media)'),
            ('unavailable', 'Unavailable'),
        ],
        string='State',
        required=True,
        default='captured',
    )
    notes = fields.Text(string='Notes')

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = seq.next_by_code('alter3d.bambu.media') or 'BMED/NEW'
            if vals.get('printer_id') and not vals.get('company_id'):
                prt = self.env['alter3d.printer'].sudo().browse(vals['printer_id'])
                if prt.exists():
                    vals['company_id'] = prt.company_id.id
        return super().create(vals_list)
