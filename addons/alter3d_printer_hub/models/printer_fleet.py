import base64
from functools import lru_cache

from odoo import Command, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.tools.misc import file_open

from odoo.addons.alter3d_filament.models.filament_spool import FILAMENT_MATERIAL_SELECTION


@lru_cache(maxsize=4)
def _load_default_printer_photo_b64(filename):
    for mod in ('alter3d_printer_hub', 'alter3d_workspace_ui'):
        try:
            with file_open(f'{mod}/static/src/img/printers/{filename}', 'rb') as fh:
                return base64.b64encode(fh.read())
        except OSError:
            continue
    return False


PRINTER_MODEL_SELECTION = [
    ('bambu_p1s_ams', 'Bambu Lab P1S + AMS'),
    ('bambu_a1_ams_lite', 'Bambu Lab A1 + AMS Lite'),
    ('bambu_x1c_ams', 'Bambu Lab X1C + AMS'),
    ('bambu_p1p', 'Bambu Lab P1P'),
    ('bambu_a1_mini', 'Bambu Lab A1 Mini'),
    ('future_fdm', 'Future / Other FDM Unit'),
]

NOZZLE_MM_SELECTION = [
    ('0.2', '0.2 mm'),
    ('0.4', '0.4 mm'),
    ('0.6', '0.6 mm'),
    ('0.8', '0.8 mm'),
]


class Alter3dPrinter(models.Model):
    """P7-01, P7-04, P7-05 & INT-02 Printer Fleet Master with AMS, Nozzle/Plate & Maintenance Visibility."""

    _name = 'alter3d.printer'
    _description = 'ALTER3D 3D Printer Fleet Record'
    _inherit = ['alter3d.workshop.company.guard.mixin', 'alter3d.company.validator.mixin', 'mail.thread', 'mail.activity.mixin']
    _check_company_auto = True
    _order = 'ownership_type asc, name asc, id asc'

    name = fields.Char(string='Printer Name', required=True, tracking=True)
    code = fields.Char(string='Printer Code', required=True, copy=False, default='New', index=True)
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    ownership_type = fields.Selection(
        selection=[
            ('owned_fleet', 'Owned Workshop Fleet (N-2 Asset)'),
            ('resale_stock', 'Resale Stock Unit (Not Dispatchable)'),
        ],
        string='Ownership Class',
        required=True,
        default='owned_fleet',
        tracking=True,
    )
    printer_model = fields.Selection(
        selection=PRINTER_MODEL_SELECTION,
        string='Printer Model',
        required=True,
        default='bambu_p1s_ams',
        tracking=True,
    )
    equipment_id = fields.Many2one(
        'maintenance.equipment',
        string='Maintenance Asset',
        check_company=True,
        ondelete='restrict',
    )
    lot_id = fields.Many2one(
        'stock.lot',
        string='Machine Serial / Lot',
        check_company=True,
        ondelete='restrict',
    )
    serial_number_display = fields.Char(string='Serial Number')

    # INT-02 & R-19 Phase 8 connectivity readiness (safe simulation in Phases 0-7)
    access_mode = fields.Selection(
        selection=[
            ('simulation_manual', 'Simulation / Manual Declaration (Phases 0-7 Safe Mode)'),
            ('bambu_studio_monitor', 'Bambu Studio + Handy Cloud/Monitor (R-19)'),
            ('bambu_lan_readonly', 'LAN Read-Only Telemetry (Phase 8)'),
            ('bambu_lan_dev_optional', 'LAN Developer Mode (Optional per Printer)'),
        ],
        string='Integration Mode',
        required=True,
        default='simulation_manual',
        tracking=True,
    )
    firmware_version = fields.Char(string='Printer Firmware', default='01.10.00.00')
    ams_firmware_version = fields.Char(string='AMS Firmware', default='01.00.06.83')

    # AMS 4/8-slot configuration
    ams_slot_count = fields.Selection(
        selection=[('0', 'No AMS (Single Spool)'), ('4', '4-Slot AMS / AMS Lite'), ('8', '8-Slot Dual AMS')],
        string='AMS Capacity',
        required=True,
        default='4',
    )
    ams_slot_ids = fields.One2many('alter3d.printer.ams.slot', 'printer_id', string='AMS Slots')

    # Nozzle & Build-Plate Tracking
    installed_nozzle_mm = fields.Selection(
        selection=NOZZLE_MM_SELECTION,
        string='Installed Nozzle',
        required=True,
        default='0.4',
        tracking=True,
    )
    nozzle_material = fields.Selection(
        selection=[
            ('hardened_steel', 'Hardened Steel'),
            ('stainless', 'Stainless Steel'),
            ('brass', 'Brass'),
        ],
        string='Nozzle Material',
        required=True,
        default='hardened_steel',
    )
    build_plate_type = fields.Selection(
        selection=[
            ('textured_pei', 'Textured PEI Plate'),
            ('smooth_pei', 'Smooth PEI / High Temp Plate'),
            ('cool_plate', 'Cool Plate'),
            ('engineering_plate', 'Engineering Plate'),
            ('supertack', 'Bambu Cool Plate SuperTack'),
        ],
        string='Installed Build Plate',
        required=True,
        default='textured_pei',
        tracking=True,
    )
    build_plate_clean = fields.Boolean(string='Build Plate Cleaned & Ready', default=True, tracking=True)
    build_plate_cycles = fields.Integer(string='Plate Cycles Since Clean', default=0, readonly=True)

    # Operational state, maintenance hours & visibility banner (P7-04, P7-05)
    operational_state = fields.Selection(
        selection=[
            ('idle', 'Idle / Ready'),
            ('printing', 'Printing'),
            ('paused', 'Paused'),
            ('maintenance_hold', 'Maintenance Hold'),
            ('error', 'Fault / Error'),
            ('offline', 'Offline'),
            ('retired', 'Retired'),
        ],
        string='Operational State',
        required=True,
        default='idle',
        tracking=True,
    )
    cumulative_print_hours = fields.Float(string='Cumulative Print Hours', digits=(12, 2), default=0.0, readonly=True)
    hours_since_maintenance = fields.Float(string='Hours Since Maintenance', digits=(12, 2), default=0.0)
    maintenance_threshold_hours = fields.Float(
        string='Service Interval Threshold (hrs)',
        digits=(10, 2),
        default=0.0,
        help='0.0 = Not configured (Non configuree per Package J §4.1).',
    )
    maintenance_hold = fields.Boolean(string='Active Maintenance Hold', default=False, tracking=True)
    maintenance_hold_reason = fields.Char(string='Maintenance Hold Reason')
    maintenance_due = fields.Boolean(
        string='Maintenance Due',
        compute='_compute_maintenance_and_telemetry_status',
    )
    maintenance_banner = fields.Char(
        string='Maintenance Visibility Banner',
        compute='_compute_maintenance_and_telemetry_status',
    )

    # Telemetry freshness & stale/unknown awareness (P7-04 / PJ-TD-06)
    last_telemetry_at = fields.Datetime(string='Last Telemetry Received At', readonly=True)
    stale_after_seconds = fields.Integer(string='Stale Telemetry Threshold (s)', default=300, required=True)
    telemetry_state = fields.Selection(
        selection=[
            ('unknown', 'Unknown (No Telemetry Yet)'),
            ('fresh', 'Fresh'),
            ('stale', 'Stale'),
        ],
        string='Telemetry Freshness',
        compute='_compute_maintenance_and_telemetry_status',
    )
    last_nozzle_temp_c = fields.Float(string='Nozzle Temp (C)', digits=(6, 1), readonly=True)
    target_nozzle_temp_c = fields.Float(string='Target Nozzle Temp (C)', digits=(6, 1), default=0.0)
    last_bed_temp_c = fields.Float(string='Bed Temp (C)', digits=(6, 1), readonly=True)
    target_bed_temp_c = fields.Float(string='Target Bed Temp (C)', digits=(6, 1), default=0.0)
    last_progress_pct = fields.Float(string='Observed Progress (%)', digits=(5, 1), readonly=True)
    current_layer = fields.Integer(string='Current Layer', default=0)
    total_layers = fields.Integer(string='Total Layers', default=0)
    remaining_minutes = fields.Integer(string='Remaining Time (min)', default=0)
    active_job_filename = fields.Char(string='Active Job Filename (.3mf)')
    image_1920 = fields.Image(string='Printer Photo', max_width=1920, max_height=1920)
    printer_photo_128 = fields.Image(
        string='Printer Card Photo',
        compute='_compute_printer_photo_128',
        max_width=256,
        max_height=256,
    )
    active_job_thumbnail = fields.Image(string='Active Piece Preview', max_width=512, max_height=512)
    active_job_thumbnail_128 = fields.Image(
        string='Active Piece Thumbnail',
        related='active_job_thumbnail',
        max_width=128,
        max_height=128,
        store=True,
    )

    @api.depends('image_1920', 'printer_model')
    def _compute_printer_photo_128(self):
        for rec in self:
            if rec.image_1920:
                rec.printer_photo_128 = rec.image_1920
                continue
            model_key = rec.printer_model or ''
            if model_key in ('bambu_a1_ams_lite', 'bambu_a1_mini'):
                fname = 'bambu_a1.png'
            else:
                fname = 'bambu_p1s_matte.png'
            rec.printer_photo_128 = _load_default_printer_photo_b64(fname)

    queue_slot_ids = fields.One2many('alter3d.printer.queue.slot', 'printer_id', string='Scheduled Queue')
    telemetry_ids = fields.One2many('alter3d.printer.telemetry', 'printer_id', string='Telemetry History', readonly=True)

    _company_code_uniq = models.Constraint(
        'UNIQUE (company_id, code)',
        'Printer code must be unique per owning company.',
    )

    @api.depends(
        'maintenance_hold',
        'maintenance_hold_reason',
        'hours_since_maintenance',
        'maintenance_threshold_hours',
        'last_telemetry_at',
        'stale_after_seconds',
        'ownership_type',
    )
    def _compute_maintenance_and_telemetry_status(self):
        now_dt = fields.Datetime.now()
        for rec in self:
            # Telemetry freshness (missing = unknown, never assumed fresh/idle)
            if not rec.last_telemetry_at:
                rec.telemetry_state = 'unknown'
            else:
                age_sec = (now_dt - rec.last_telemetry_at).total_seconds()
                rec.telemetry_state = 'stale' if age_sec > max(10, int(rec.stale_after_seconds or 300)) else 'fresh'

            # Maintenance visibility banner (P7-05)
            thresh = float(rec.maintenance_threshold_hours or 0.0)
            since = float(rec.hours_since_maintenance or 0.0)
            is_due = bool(rec.maintenance_hold or (thresh > 0.0 and since >= thresh))
            rec.maintenance_due = is_due
            if rec.ownership_type == 'resale_stock':
                rec.maintenance_banner = _('Resale Stock Unit — Not Dispatchable for Workshop Production')
            elif rec.maintenance_hold:
                rec.maintenance_banner = _('MAINTENANCE HOLD: %s') % (rec.maintenance_hold_reason or _('Technician Hold'))
            elif thresh <= 0.0:
                rec.maintenance_banner = _('Schedule Threshold: Not Configured (%.1f hrs logged)') % since
            elif is_due:
                rec.maintenance_banner = _('MAINTENANCE DUE: %.1f / %.1f hrs reached') % (since, thresh)
            else:
                rec.maintenance_banner = _('OK — %.1f / %.1f hrs until scheduled maintenance') % (since, thresh)

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        Equip = self.env['maintenance.equipment'].sudo()
        for vals in vals_list:
            if not vals.get('code') or vals['code'] == 'New':
                vals['code'] = seq.next_by_code('alter3d.printer') or 'PRT/NEW'
            cid = vals.get('company_id') or self.env.company.id
            if vals.get('ownership_type', 'owned_fleet') == 'owned_fleet' and not vals.get('equipment_id'):
                eq = Equip.with_company(cid).create({
                    'name': vals.get('name') or vals['code'],
                    'company_id': cid,
                })
                vals['equipment_id'] = eq.id
        printers = super().create(vals_list)
        for prt in printers:
            if prt.ownership_type == 'owned_fleet':
                prt._sync_ams_slots()
        return printers

    def write(self, vals):
        res = super().write(vals)
        if 'ams_slot_count' in vals or 'ownership_type' in vals:
            for prt in self:
                if prt.ownership_type == 'owned_fleet':
                    prt._sync_ams_slots()
        return res

    @api.private
    def _sync_ams_slots(self):
        """Ensure AMS slots 1..N exist when ams_slot_count is 4 or 8 without dropping loaded active spools."""
        self.ensure_one()
        target_count = int(self.ams_slot_count or '0')
        Slot = self.env['alter3d.printer.ams.slot'].sudo()
        existing_map = {s.slot_number: s for s in self.sudo().ams_slot_ids}
        for num in range(1, target_count + 1):
            if num not in existing_map:
                unit_prefix = 'AMS-A' if num <= 4 else 'AMS-B'
                sub_idx = num if num <= 4 else (num - 4)
                Slot.create({
                    'printer_id': self.id,
                    'slot_number': num,
                    'slot_label': f'{unit_prefix}{sub_idx}',
                })
        # Remove empty excess slots if capacity reduced
        for num, slot in existing_map.items():
            if num > target_count:
                if slot.spool_id:
                    raise ValidationError(_(
                        'Unload spool %s from AMS slot #%s before reducing AMS slot count.'
                    ) % (slot.spool_id.name, num))
                slot.unlink()

    @api.private
    def _assert_printer_staff(self, require_tech_or_manager=False):
        self.ensure_one()
        user = self.env.user
        if not user or not user.active:
            raise AccessError(_('Active user required.'))
        if self.company_id.id not in user.company_ids.ids or self.company_id.id not in self.env.companies.ids:
            raise AccessError(_('User is not granted access to the printer owning company.'))
        if require_tech_or_manager:
            ok = (
                user.has_group('alter3d_security.group_alter3d_owner')
                or user.has_group('alter3d_security.group_alter3d_manager')
                or user.has_group('alter3d_security.group_alter3d_technician')
            )
        else:
            ok = (
                user.has_group('alter3d_security.group_alter3d_owner')
                or user.has_group('alter3d_security.group_alter3d_manager')
                or user.has_group('alter3d_security.group_alter3d_technician')
                or user.has_group('alter3d_security.group_alter3d_production')
                or user.has_group('alter3d_security.group_alter3d_printer_operator')
            )
        if not ok:
            raise AccessError(_('Your role is not authorized to perform this printer operation.'))

    def action_mark_plate_cleaned(self):
        for prt in self:
            prt._assert_printer_staff(require_tech_or_manager=False)
            prt.sudo().write({'build_plate_clean': True, 'build_plate_cycles': 0})
        return True

    def action_place_maintenance_hold(self, reason='Scheduled inspection / nozzle check'):
        for prt in self:
            prt._assert_printer_staff(require_tech_or_manager=True)
            if any(q.state == 'active' for q in prt.sudo().queue_slot_ids):
                raise ValidationError(_('Finish or pause the active print job on %s before placing Maintenance Hold.') % prt.name)
            prt.sudo().write({
                'maintenance_hold': True,
                'maintenance_hold_reason': reason,
                'operational_state': 'maintenance_hold',
            })
            self.env['alter3d.audit.log'].log_event(
                company=prt.company_id,
                event_code='PRINTER_MAINT_HOLD_SET',
                summary=f'Printer {prt.name} placed on Maintenance Hold',
                res_model=prt._name,
                res_id=prt.id,
                details={'printer_code': prt.code, 'reason': reason},
            )
        return True

    def action_release_maintenance_hold(self):
        for prt in self:
            prt._assert_printer_staff(require_tech_or_manager=True)
            prt.sudo().write({
                'maintenance_hold': False,
                'maintenance_hold_reason': False,
                'hours_since_maintenance': 0.0,
                'operational_state': 'idle',
            })
            self.env['alter3d.audit.log'].log_event(
                company=prt.company_id,
                event_code='PRINTER_MAINT_HOLD_RELEASED',
                summary=f'Printer {prt.name} Maintenance Hold released',
                res_model=prt._name,
                res_id=prt.id,
                details={'printer_code': prt.code},
            )
        return True

    def action_record_simulated_telemetry(self):
        """Safe Phase 7 simulated heartbeat in simulation_manual mode (INT-02)."""
        Telemetry = self.env['alter3d.printer.telemetry']
        for prt in self:
            prt._assert_printer_staff(require_tech_or_manager=False)
            is_printing = prt.operational_state == 'printing'
            target_nozzle = float(prt.target_nozzle_temp_c or 220.0) if is_printing else 0.0
            target_bed = float(prt.target_bed_temp_c or 60.0) if is_printing else 0.0
            progress_val = float(prt.last_progress_pct or 50.0) if is_printing else 0.0
            rem_mins = int(prt.remaining_minutes or 30) if is_printing else 0
            Telemetry._ingest_telemetry_sample(
                printer=prt,
                source_mode='simulation',
                printer_status=prt.operational_state,
                progress_pct=progress_val,
                remaining_minutes=rem_mins,
                nozzle_temp_c=target_nozzle if is_printing else 26.0,
                bed_temp_c=target_bed if is_printing else 25.0,
                ams_humidity_index=2,
            )
            if is_printing:
                active_slot = prt.sudo().queue_slot_ids.filtered(lambda q: q.state == 'active')[:1]
                default_fname = (
                    f"{active_slot.job_id.name.replace('/', '_')}.3mf"
                    if active_slot and active_slot.job_id
                    else f"{(prt.code or 'PRINTER').replace('/', '_')}_plate_01.3mf"
                )
                tot_layers = int(prt.total_layers or 240)
                cur_layers = int(prt.current_layer or max(1, round(tot_layers * (progress_val / 100.0))))
                if cur_layers > tot_layers:
                    cur_layers = tot_layers
                prt.sudo().write({
                    'target_nozzle_temp_c': target_nozzle,
                    'target_bed_temp_c': target_bed,
                    'total_layers': tot_layers,
                    'current_layer': cur_layers,
                    'remaining_minutes': rem_mins,
                    'active_job_filename': prt.active_job_filename or default_fname,
                })
            else:
                prt.sudo().write({
                    'target_nozzle_temp_c': 0.0,
                    'target_bed_temp_c': 0.0,
                    'remaining_minutes': 0,
                })
        return True


class Alter3dPrinterAmsSlot(models.Model):
    """4/8-slot AMS mapping to physical active filament spools."""

    _name = 'alter3d.printer.ams.slot'
    _description = 'ALTER3D Printer AMS Filament Slot'
    _inherit = ['alter3d.workshop.company.guard.mixin', 'alter3d.company.validator.mixin']
    _check_company_auto = True
    _order = 'printer_id asc, slot_number asc'

    printer_id = fields.Many2one(
        'alter3d.printer',
        string='Printer',
        required=True,
        index=True,
        ondelete='cascade',
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        related='printer_id.company_id',
        store=True,
        readonly=True,
        index=True,
    )
    slot_number = fields.Integer(string='Slot #', required=True, default=1)
    slot_label = fields.Char(string='AMS Slot Label', required=True, default='AMS-A1')
    spool_id = fields.Many2one(
        'alter3d.filament.spool',
        string='Loaded Spool',
        check_company=True,
        ondelete='restrict',
    )
    loaded_material = fields.Selection(
        selection=FILAMENT_MATERIAL_SELECTION,
        string='Loaded Material',
        related='spool_id.material_type',
        readonly=True,
    )
    loaded_color = fields.Char(
        string='Loaded Color',
        related='spool_id.color_name',
        readonly=True,
    )
    remaining_grams = fields.Float(
        string='Remaining (g)',
        related='spool_id.remaining_grams',
        readonly=True,
    )
    is_food_contact = fields.Boolean(
        string='Food-Contact',
        related='spool_id.is_food_contact',
        readonly=True,
    )
    cloud_tray_present = fields.Boolean(string='AMS Spool Detected', default=False)
    cloud_material = fields.Char(string='AMS Material')
    cloud_color_hex = fields.Char(string='AMS Color Hex')
    cloud_color_name = fields.Char(string='AMS Color')
    cloud_remain_pct = fields.Integer(string='AMS Remaining (%)', default=-1)

    _printer_slot_uniq = models.Constraint(
        'UNIQUE (printer_id, slot_number)',
        'AMS slot number must be unique per printer.',
    )

    @api.constrains('printer_id', 'slot_number', 'spool_id')
    def _check_ams_slot_and_spool(self):
        for slot in self.sudo():
            max_slots = int(slot.printer_id.ams_slot_count or '0')
            if slot.slot_number < 1 or (max_slots > 0 and slot.slot_number > max_slots):
                raise ValidationError(_(
                    'AMS slot #%(num)s is outside printer %(prt)s capacity (1..%(max)s).'
                ) % {'num': slot.slot_number, 'prt': slot.printer_id.name, 'max': max_slots})
            if max_slots == 0:
                raise ValidationError(_('Printer %s is configured with 0 AMS slots.') % slot.printer_id.name)

            if slot.spool_id:
                spool = slot.spool_id
                if spool.state != 'active' or float(spool.remaining_grams or 0.0) <= 0.0:
                    raise ValidationError(_(
                        'Cannot load spool %(spool)s into AMS slot %(lbl)s: spool must be Active and have > 0g remaining.'
                    ) % {'spool': spool.name, 'lbl': slot.slot_label})

                dup = self.sudo().search([
                    ('spool_id', '=', spool.id),
                    ('id', '!=', slot.id),
                ], limit=1)
                if dup:
                    raise ValidationError(_(
                        'Physical spool %(spool)s is already loaded in %(prt)s %(lbl)s.'
                    ) % {'spool': spool.name, 'prt': dup.printer_id.name, 'lbl': dup.slot_label})

    def write(self, vals):
        with self.env.cr.savepoint():
            res = super().write(vals)
            self.flush_recordset()
        return res
