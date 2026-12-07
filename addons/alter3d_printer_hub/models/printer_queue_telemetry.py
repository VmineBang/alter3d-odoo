from datetime import timedelta
import hashlib
import json

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from odoo.addons.alter3d_filament.models.filament_spool import FILAMENT_MATERIAL_SELECTION
from .printer_fleet import NOZZLE_MM_SELECTION


_QUEUE_TOKEN = object()
_QUEUE_GUARDED_FIELDS = frozenset({
    'state',
    'preflight_passed',
    'preflight_summary',
    'attempt_id',
})


class Alter3dPrinterQueueSlot(models.Model):
    """P7-02 & P7-03 Operator Queue Board with conflict locks & Phase 8 pre-flight checks."""

    _name = 'alter3d.printer.queue.slot'
    _description = 'ALTER3D Printer Queue Scheduled Slot'
    _inherit = ['alter3d.workshop.company.guard.mixin', 'alter3d.company.validator.mixin', 'mail.thread']
    _check_company_auto = True
    _order = 'scheduled_start asc, sequence asc, id asc'

    name = fields.Char(string='Queue Ref', required=True, copy=False, default='New')
    sequence = fields.Integer(default=10)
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
    job_id = fields.Many2one(
        'alter3d.print.job',
        string='Print Job',
        required=True,
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    attempt_id = fields.Many2one(
        'alter3d.print.attempt',
        string='Print Attempt',
        check_company=True,
        ondelete='restrict',
    )
    ams_slot_id = fields.Many2one(
        'alter3d.printer.ams.slot',
        string='AMS Slot',
        check_company=True,
        ondelete='restrict',
    )
    operator_id = fields.Many2one(
        'res.users',
        string='Assigned Operator',
        check_company=True,
        ondelete='restrict',
    )

    scheduled_start = fields.Datetime(
        string='Scheduled Start',
        required=True,
        default=fields.Datetime.now,
    )
    scheduled_end = fields.Datetime(
        string='Scheduled End',
        required=True,
        default=lambda self: fields.Datetime.now() + timedelta(hours=2),
    )
    required_material = fields.Selection(
        selection=FILAMENT_MATERIAL_SELECTION,
        string='Required Material',
        required=True,
        default='PLA',
    )
    required_nozzle_mm = fields.Selection(
        selection=NOZZLE_MM_SELECTION,
        string='Required Nozzle',
        required=True,
        default='0.4',
    )

    state = fields.Selection(
        selection=[
            ('scheduled', 'Scheduled'),
            ('active', 'Printing (Active)'),
            ('completed', 'Completed'),
            ('cancelled', 'Cancelled'),
        ],
        string='Queue State',
        required=True,
        default='scheduled',
        readonly=True,
        index=True,
        tracking=True,
    )
    preflight_passed = fields.Boolean(string='Pre-Flight Passed (INT-02)', default=False, readonly=True)
    preflight_summary = fields.Text(string='Pre-Flight Report', readonly=True)

    @api.onchange('job_id')
    def _onchange_job_id(self):
        if self.job_id:
            self.required_material = self.job_id.required_material
            self.required_nozzle_mm = self.job_id.required_nozzle_mm
            if self.job_id.assigned_operator_id:
                self.operator_id = self.job_id.assigned_operator_id
            hrs = max(0.25, float(self.job_id.sudo().estimated_print_hours or 1.0))
            if self.scheduled_start:
                self.scheduled_end = self.scheduled_start + timedelta(hours=hrs)

    @api.private
    def _validate_queue_conflicts(self, require_loaded_spool=False):
        """Enforce row-locked printer availability, non-overlapping window, nozzle & material locks."""
        for rec in self.sudo():
            prt = rec.printer_id
            if not prt:
                raise ValidationError(_('Printer is required on queue slot.'))

            # Serialize concurrent scheduling on the same printer row
            self.env.cr.execute('SELECT id FROM alter3d_printer WHERE id = %s FOR UPDATE', (prt.id,))

            if prt.ownership_type != 'owned_fleet':
                raise ValidationError(_(
                    'Printer %s is a Resale Stock unit (N-2) and cannot be scheduled for production.'
                ) % prt.name)
            if prt.maintenance_hold or prt.operational_state in ('maintenance_hold', 'retired', 'error'):
                raise ValidationError(_(
                    'Printer %(prt)s is unavailable for scheduling (state=%(st)s, hold=%(hold)s).'
                ) % {'prt': prt.name, 'st': prt.operational_state, 'hold': prt.maintenance_hold})

            if not rec.scheduled_start or not rec.scheduled_end or rec.scheduled_end <= rec.scheduled_start:
                raise ValidationError(_('Queue slot Scheduled End must be strictly after Scheduled Start.'))

            if rec.state in ('scheduled', 'active'):
                # 1. Time-overlap conflict lock on the same printer
                overlap = self.sudo().search([
                    ('printer_id', '=', prt.id),
                    ('id', '!=', rec.id),
                    ('state', 'in', ('scheduled', 'active')),
                    ('scheduled_start', '<', rec.scheduled_end),
                    ('scheduled_end', '>', rec.scheduled_start),
                ], limit=1)
                if overlap:
                    raise ValidationError(_(
                        'Queue conflict on %(prt)s: overlaps with scheduled/active slot %(other)s '
                        '(%(s1)s -> %(e1)s).'
                    ) % {
                        'prt': prt.name,
                        'other': overlap.name,
                        's1': overlap.scheduled_start,
                        'e1': overlap.scheduled_end,
                    })

            if rec.state == 'active':
                dup_active = self.sudo().search([
                    ('printer_id', '=', prt.id),
                    ('id', '!=', rec.id),
                    ('state', '=', 'active'),
                ], limit=1)
                if dup_active:
                    raise ValidationError(_(
                        'Printer %s already has an active running job (%s).'
                    ) % (prt.name, dup_active.name))

            # 2. Nozzle mismatch lock
            if rec.required_nozzle_mm and rec.required_nozzle_mm != prt.installed_nozzle_mm:
                raise ValidationError(_(
                    'Nozzle mismatch on %(prt)s: job requires %(req)s mm, but printer has %(inst)s mm installed.'
                ) % {'prt': prt.name, 'req': rec.required_nozzle_mm, 'inst': prt.installed_nozzle_mm})

            # 3. AMS slot & Material / Depletion / Food-Contact mismatch lock
            if rec.ams_slot_id:
                if rec.ams_slot_id.printer_id != prt:
                    raise ValidationError(_('Selected AMS slot does not belong to printer %s.') % prt.name)
                spool = rec.ams_slot_id.spool_id
                if not spool:
                    raise ValidationError(_('AMS slot %s has no loaded filament spool.') % rec.ams_slot_id.slot_label)
                if spool.state != 'active' or float(spool.remaining_grams or 0.0) <= 0.0:
                    raise ValidationError(_('Loaded spool %s in AMS slot is inactive or depleted (<= 0g).') % spool.name)
                if spool.material_type != rec.required_material:
                    raise ValidationError(_(
                        'Material mismatch on %(prt)s %(slot)s: job requires %(req)s, but loaded spool is %(act)s.'
                    ) % {
                        'prt': prt.name,
                        'slot': rec.ams_slot_id.slot_label,
                        'req': rec.required_material,
                        'act': spool.material_type,
                    })
                if rec.job_id.is_food_contact and not spool.is_food_contact:
                    raise ValidationError(_(
                        'LEGAL-01: Food-contact Print Job %s cannot run with non-food-certified spool %s.'
                    ) % (rec.job_id.name, spool.name))
                est_g = float(rec.attempt_id.estimated_grams if rec.attempt_id else rec.job_id.estimated_total_grams)
                if est_g > 0.0 and float(spool.remaining_grams) + 1e-6 < est_g:
                    raise ValidationError(_(
                        'Insufficient filament on loaded AMS spool %(spool)s (%(rem).2fg < required %(req).2fg).'
                    ) % {'spool': spool.name, 'rem': spool.remaining_grams, 'req': est_g})
            elif require_loaded_spool:
                raise ValidationError(_('Assign a loaded AMS slot before starting printing on %s.') % prt.name)

    @api.model_create_multi
    def create(self, vals_list):
        with self.env.cr.savepoint():
            seq = self.env['ir.sequence'].sudo()
            for vals in vals_list:
                if vals.get('state') and vals['state'] != 'scheduled':
                    raise AccessError(_('Queue slots must be created in Scheduled state; use Start Slot to activate.'))
                if not vals.get('name') or vals['name'] == 'New':
                    vals['name'] = seq.next_by_code('alter3d.printer.queue.slot') or 'QSL/NEW'
                job_id = vals.get('job_id')
                if job_id:
                    job = self.env['alter3d.print.job'].sudo().browse(job_id)
                    vals.setdefault('company_id', job.company_id.id)
                    vals.setdefault('required_material', job.required_material)
                    vals.setdefault('required_nozzle_mm', job.required_nozzle_mm)
                    if not vals.get('attempt_id'):
                        q_att = job.attempt_ids.filtered(lambda a: a.state == 'queued')[:1]
                        if q_att:
                            vals['attempt_id'] = q_att.id
            records = super().create(vals_list)
            for rec in records:
                rec.printer_id._assert_printer_staff(require_tech_or_manager=False)
            records._validate_queue_conflicts(require_loaded_spool=False)
            records.flush_recordset()
        return records

    @api.private
    def _write_queue_guarded(self, vals, _token=None):
        """Internal transition writer gated by module-private _QUEUE_TOKEN (F3 / RC-2)."""
        if _token is not _QUEUE_TOKEN:
            raise AccessError(_('Unauthorized printer queue transition refused (RC-2).'))
        with self.env.cr.savepoint():
            res = super(Alter3dPrinterQueueSlot, self.sudo()).write(vals)
            if any(k in vals for k in ('printer_id', 'scheduled_start', 'scheduled_end', 'required_material', 'required_nozzle_mm', 'ams_slot_id', 'state')):
                self._validate_queue_conflicts(require_loaded_spool=False)
            self.flush_recordset()
        return res

    def write(self, vals):
        if _QUEUE_GUARDED_FIELDS & set(vals):
            raise AccessError(_(
                'Direct modification of queue state, pre-flight status, or attempt link is forbidden (RC-2); '
                'use authorized operator queue actions.'
            ))
        with self.env.cr.savepoint():
            res = super().write(vals)
            if any(k in vals for k in ('printer_id', 'scheduled_start', 'scheduled_end', 'required_material', 'required_nozzle_mm', 'ams_slot_id')):
                self._validate_queue_conflicts(require_loaded_spool=False)
            self.flush_recordset()
        return res

    def action_run_preflight_check(self):
        """INT-02: 6-point pre-flight verification ready for Phase 8 Bambu integration."""
        for rec in self:
            rec.printer_id._assert_printer_staff(require_tech_or_manager=False)
            checks = []
            passed = True
            prt = rec.sudo().printer_id
            job = rec.sudo().job_id

            # 1. Ownership & Health
            if prt.ownership_type != 'owned_fleet' or prt.operational_state in ('maintenance_hold', 'retired', 'error'):
                passed = False
                checks.append(f'[FAIL] Printer state: {prt.operational_state}')
            else:
                checks.append('[PASS] Owned fleet printer healthy')

            # 2. Maintenance Hold & Due check
            if prt.maintenance_hold:
                passed = False
                checks.append('[FAIL] Maintenance hold active')
            else:
                checks.append('[PASS] Maintenance hold clear')

            # 3. Nozzle Diameter Match
            if rec.required_nozzle_mm != prt.installed_nozzle_mm:
                passed = False
                checks.append(f'[FAIL] Nozzle mismatch ({rec.required_nozzle_mm}mm vs {prt.installed_nozzle_mm}mm)')
            else:
                checks.append(f'[PASS] Nozzle {prt.installed_nozzle_mm}mm verified')

            # 4. Build Plate Cleanliness
            if not prt.build_plate_clean:
                passed = False
                checks.append('[FAIL] Build plate requires cleaning')
            else:
                checks.append(f'[PASS] Build plate ({prt.build_plate_type}) clean')

            # 5. AMS Spool, Material, Humidity & Food-Contact
            slot = rec.sudo().ams_slot_id
            if not slot or not slot.spool_id:
                passed = False
                checks.append('[FAIL] No spool loaded in assigned AMS slot')
            else:
                sp = slot.spool_id
                if sp.state != 'active' or sp.remaining_grams <= 0.0:
                    passed = False
                    checks.append(f'[FAIL] Spool {sp.name} inactive/depleted')
                elif sp.material_type != rec.required_material:
                    passed = False
                    checks.append(f'[FAIL] Spool material {sp.material_type} != {rec.required_material}')
                elif sp.needs_drying:
                    passed = False
                    checks.append(f'[FAIL] Spool {sp.name} needs drying')
                elif job.is_food_contact and not sp.is_food_contact:
                    passed = False
                    checks.append(f'[FAIL] Spool {sp.name} lacks LEGAL-01 food-contact certification')
                else:
                    checks.append(f'[PASS] Spool {sp.name} ({sp.remaining_grams:.1f}g) verified')

            # 6. Job Design Approval & Commercial Hold Gate
            if job.state not in ('queued', 'design_approved', 'printing'):
                passed = False
                checks.append(f'[FAIL] Job state {job.state} not eligible')
            else:
                try:
                    job._assert_commercial_release_eligible()
                    checks.append('[PASS] Design & commercial release verified')
                except ValidationError as exc:
                    passed = False
                    checks.append(f'[FAIL] Commercial hold: {exc}')

            rec._write_queue_guarded(
                {
                    'preflight_passed': passed,
                    'preflight_summary': '\n'.join(checks),
                },
                _token=_QUEUE_TOKEN,
            )
            if not passed:
                raise ValidationError(_('Pre-flight check failed on %s:\n%s') % (rec.name, '\n'.join(checks)))
        return True

    def action_start_slot(self):
        """P7-03: Permission-checked operator action starting a scheduled queue slot."""
        for rec in self:
            rec.printer_id._assert_printer_staff(require_tech_or_manager=False)
            if rec.state != 'scheduled':
                raise ValidationError(_('Only Scheduled queue slots can be started.'))
            rec._validate_queue_conflicts(require_loaded_spool=True)
            rec.action_run_preflight_check()

            att = rec.attempt_id
            if not att:
                att = rec.job_id.attempt_ids.filtered(lambda a: a.state == 'queued')[:1]
                if not att:
                    raise ValidationError(_('Queue Print Job %s first so a physical attempt exists.') % rec.job_id.name)
                rec._write_queue_guarded({'attempt_id': att.id}, _token=_QUEUE_TOKEN)

            if att.state == 'queued':
                att.action_start_printing()

            rec._write_queue_guarded(
                {
                    'state': 'active',
                    'operator_id': rec.operator_id.id or self.env.user.id,
                },
                _token=_QUEUE_TOKEN,
            )
            rec.printer_id.sudo().write({'operational_state': 'printing'})
        return True

    def action_complete_slot(self, actual_grams=None, actual_hours=None):
        """P7-03: Complete active print slot, consume measured spool grams, and increment printer wear counters."""
        for rec in self:
            rec.printer_id._assert_printer_staff(require_tech_or_manager=False)
            if rec.state != 'active':
                raise ValidationError(_('Only Active queue slots can be completed.'))

            att = rec.attempt_id
            spool = (
                (rec.ams_slot_id.spool_id if rec.ams_slot_id else False)
                or (att.spool_id if att else False)
                or (rec.job_id.allocated_spool_id if rec.job_id else False)
            )
            prior_cons = (
                att.filament_consumption_ids
                if att
                else self.env['alter3d.filament.consumption'].sudo().search([('job_id', '=', rec.job_id.id)])
            )
            logged_grams = round(sum(float(c.consumed_grams or 0.0) for c in prior_cons), 4) if prior_cons else 0.0
            est_grams = float(
                (att.estimated_grams if att else 0.0)
                or (rec.job_id.sudo().estimated_total_grams if rec.job_id else 0.0)
                or 0.0
            )
            expects_filament = bool(spool or est_grams > 0.0)

            grams = (
                float(actual_grams)
                if actual_grams is not None
                else float((att.actual_grams if att else 0.0) or logged_grams or 0.0)
            )
            if grams < 0.0:
                raise ValidationError(_('Measured filament consumption cannot be negative on %s.') % rec.name)
            if not prior_cons and expects_filament and grams <= 0.0:
                raise ValidationError(_(
                    'Measured filament consumption (actual_grams > 0g) is required before completing queue slot %s.'
                ) % rec.name)
            if prior_cons and grams <= 0.0:
                grams = logged_grams

            hours = float(
                actual_hours
                if actual_hours is not None
                else ((att.actual_hours if att else 0.0) or (att.estimated_hours if att else 0.0) or 1.0)
            )

            if spool and grams > 0.0 and not prior_cons:
                if att:
                    att.action_record_spool_consumption(spool=spool, grams=grams, is_waste=False)
                else:
                    spool.action_consume_grams(grams=grams, job=rec.job_id, estimated_grams=est_grams)
            if att and att.state == 'printing':
                att.action_mark_succeeded(actual_grams=grams, actual_hours=hours)

            prt = rec.printer_id.sudo()
            new_cycles = int(prt.build_plate_cycles or 0) + 1
            prt.write({
                'operational_state': 'idle',
                'cumulative_print_hours': round(float(prt.cumulative_print_hours or 0.0) + max(0.0, hours), 2),
                'hours_since_maintenance': round(float(prt.hours_since_maintenance or 0.0) + max(0.0, hours), 2),
                'build_plate_cycles': new_cycles,
            })
            rec._write_queue_guarded({'state': 'completed'}, _token=_QUEUE_TOKEN)
        return True

    def action_cancel_slot(self):
        for rec in self:
            rec.printer_id._assert_printer_staff(require_tech_or_manager=False)
            if rec.state == 'completed':
                raise ValidationError(_('Completed queue slots cannot be cancelled.'))
            if rec.state == 'active':
                rec.printer_id.sudo().write({'operational_state': 'idle'})
            rec._write_queue_guarded({'state': 'cancelled'}, _token=_QUEUE_TOKEN)
        return True


class Alter3dPrinterTelemetry(models.Model):
    """P7-04 append-only printer telemetry observation log ready for Phase 8 Bambu collector."""

    _name = 'alter3d.printer.telemetry'
    _description = 'ALTER3D Printer Telemetry Observation'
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
    attempt_id = fields.Many2one(
        'alter3d.print.attempt',
        string='Observed Attempt',
        readonly=True,
        check_company=True,
        ondelete='set null',
    )
    source_mode = fields.Selection(
        selection=[
            ('simulation', 'Simulation (Phases 0-7)'),
            ('bambu_studio', 'Bambu Studio / Cloud Monitor'),
            ('lan_mqtt', 'Bambu LAN MQTT'),
        ],
        string='Source Mode',
        required=True,
        readonly=True,
        default='simulation',
    )
    observed_at = fields.Datetime(string='Observed At', required=True, readonly=True)
    received_at = fields.Datetime(string='Received At', required=True, readonly=True)
    printer_status = fields.Char(string='Reported Status', required=True, readonly=True)
    progress_pct = fields.Float(string='Progress (%)', digits=(5, 1), readonly=True)
    remaining_minutes = fields.Integer(string='Remaining (min)', readonly=True)
    nozzle_temp_c = fields.Float(string='Nozzle Temp (C)', digits=(6, 1), readonly=True)
    bed_temp_c = fields.Float(string='Bed Temp (C)', digits=(6, 1), readonly=True)
    chamber_temp_c = fields.Float(string='Chamber Temp (C)', digits=(6, 1), readonly=True)
    ams_humidity_index = fields.Integer(string='AMS Humidity Index (1-5)', readonly=True)
    active_slot_no = fields.Integer(string='Active AMS Slot #', readonly=True)
    error_code = fields.Char(string='Printer Error Code', readonly=True)
    payload_hash = fields.Char(string='Payload SHA-256', size=64, required=True, readonly=True, index=True)

    _company_hash_uniq = models.Constraint(
        'UNIQUE (company_id, payload_hash)',
        'Duplicate telemetry payload hash in company.',
    )

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            raise AccessError(_('Telemetry observations must be ingested through authorized server collectors.'))
        return super().create(vals_list)

    def write(self, vals):
        raise AccessError(_('Printer telemetry observations are append-only and cannot be modified.'))

    def unlink(self):
        raise AccessError(_('Printer telemetry observations are append-only and cannot be deleted.'))

    @api.model
    @api.private
    def _ingest_telemetry_sample(
        self,
        printer,
        source_mode='simulation',
        observed_at=None,
        printer_status='idle',
        progress_pct=0.0,
        remaining_minutes=0,
        nozzle_temp_c=25.0,
        bed_temp_c=25.0,
        chamber_temp_c=0.0,
        ams_humidity_index=0,
        active_slot_no=0,
        error_code=False,
        attempt=False,
        external_event_key=False,
    ):
        """Deduplicated server-side telemetry ingestion updating printer freshness."""
        prt = printer.sudo()
        obs_dt = observed_at or fields.Datetime.now()
        rcv_dt = fields.Datetime.now()
        canonical = json.dumps({
            'printer_id': prt.id,
            'source_mode': source_mode,
            'observed_at': fields.Datetime.to_string(obs_dt),
            'status': printer_status,
            'progress': round(float(progress_pct or 0.0), 1),
            'ext_key': external_event_key or f'{prt.id}-{fields.Datetime.to_string(obs_dt)}-{rcv_dt.microsecond}',
        }, sort_keys=True)
        digest = hashlib.sha256(canonical.encode('utf-8')).hexdigest()

        existing = self.sudo().search([
            ('company_id', '=', prt.company_id.id),
            ('payload_hash', '=', digest),
        ], limit=1)
        if existing:
            return existing

        att_id = attempt.id if isinstance(attempt, models.BaseModel) else (int(attempt) if attempt else False)
        rec = self.sudo().create({
            'company_id': prt.company_id.id,
            'printer_id': prt.id,
            'attempt_id': att_id,
            'source_mode': source_mode,
            'observed_at': obs_dt,
            'received_at': rcv_dt,
            'printer_status': str(printer_status),
            'progress_pct': float(progress_pct or 0.0),
            'remaining_minutes': int(remaining_minutes or 0),
            'nozzle_temp_c': float(nozzle_temp_c or 0.0),
            'bed_temp_c': float(bed_temp_c or 0.0),
            'chamber_temp_c': float(chamber_temp_c or 0.0),
            'ams_humidity_index': int(ams_humidity_index or 0),
            'active_slot_no': int(active_slot_no or 0),
            'error_code': error_code or False,
            'payload_hash': digest,
        })
        prt.write({
            'last_telemetry_at': obs_dt,
            'last_nozzle_temp_c': float(nozzle_temp_c or 0.0),
            'last_bed_temp_c': float(bed_temp_c or 0.0),
            'last_progress_pct': float(progress_pct or 0.0),
        })
        return rec
