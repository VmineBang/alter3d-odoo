import ipaddress
import threading

import odoo
from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from odoo.addons.alter3d_security.models.alter3d_security_settings import _WORKFLOW_TOKEN

from .bambu_adapter import _parse_bambu_cloud_env_file

_LAST_COVER_URL_LOCK = threading.Lock()
_LAST_COVER_URL_BY_PRINTER = {}


CAPABILITY_KEYS = [
    ('monitoring_status', 'Status Monitoring'),
    ('current_job', 'Current Job Identity'),
    ('progress', 'Print Progress (%)'),
    ('eta', 'Remaining Time / ETA'),
    ('temperatures', 'Nozzle / Bed / Chamber Temps'),
    ('file_upload', 'Sliced 3MF File Upload'),
    ('start_job', 'Remote Start Print'),
    ('pause_job', 'Remote Pause Print'),
    ('resume_job', 'Remote Resume Print'),
    ('cancel_job', 'Remote Cancel Print'),
    ('camera_snapshot', 'Camera Snapshot / Stream Descriptor'),
    ('timelapse', 'Timelapse Media Descriptor'),
    ('ams_mapping', 'AMS Slot & Humidity Mapping'),
    ('filament_usage_obs', 'Filament Usage Observation'),
]

SUPPORT_STATUS_SELECTION = [
    ('verified_supported', 'VERIFIED SUPPORTED'),
    ('verified_unsupported', 'VERIFIED UNSUPPORTED'),
    ('source_supported_unverified', 'SOURCE-SUPPORTED — RUNTIME VERIFICATION REQUIRED'),
    ('firmware_dependent', 'FIRMWARE/MODEL DEPENDENT'),
    ('insufficient_evidence', 'INSUFFICIENT EVIDENCE'),
]

_DEFAULT_CAPABILITY_SPECS = (
    ('monitoring_status', 'read', 'source_supported_unverified', 'any'),
    ('current_job', 'read', 'source_supported_unverified', 'any'),
    ('progress', 'read', 'source_supported_unverified', 'any'),
    ('eta', 'read', 'insufficient_evidence', 'any'),
    ('temperatures', 'read', 'source_supported_unverified', 'any'),
    ('file_upload', 'control', 'source_supported_unverified', 'lan_developer'),
    ('start_job', 'control', 'source_supported_unverified', 'lan_developer'),
    ('pause_job', 'control', 'insufficient_evidence', 'lan_developer'),
    ('resume_job', 'control', 'insufficient_evidence', 'lan_developer'),
    ('cancel_job', 'control', 'insufficient_evidence', 'lan_developer'),
    ('camera_snapshot', 'media', 'source_supported_unverified', 'lan_developer'),
    ('timelapse', 'media', 'insufficient_evidence', 'lan_developer'),
    ('ams_mapping', 'read', 'source_supported_unverified', 'any'),
    ('filament_usage_obs', 'event', 'insufficient_evidence', 'any'),
)


class Alter3dBambuCapability(models.Model):
    """P8-01 / D-TD-04: Evidence-bearing capability matrix per printer, model, and observed firmware."""

    _name = 'alter3d.bambu.capability'
    _description = 'ALTER3D Bambu Printer Capability Record'
    _inherit = ['alter3d.workshop.company.guard.mixin', 'alter3d.company.validator.mixin']
    _check_company_auto = True
    _order = 'printer_id asc, direction asc, capability_key asc'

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
    capability_key = fields.Selection(
        selection=CAPABILITY_KEYS,
        string='Capability',
        required=True,
        index=True,
    )
    direction = fields.Selection(
        selection=[('read', 'READ'), ('control', 'CONTROL'), ('media', 'MEDIA'), ('event', 'EVENT')],
        string='Direction',
        required=True,
        default='read',
    )
    support_status = fields.Selection(
        selection=SUPPORT_STATUS_SELECTION,
        string='Evidence Status',
        required=True,
        default='insufficient_evidence',
    )
    required_mode = fields.Selection(
        selection=[
            ('any', 'Any Active Mode'),
            ('bambu_cloud_handy', 'Bambu Cloud / Handy Monitor'),
            ('lan_readonly', 'LAN Read-Only'),
            ('lan_developer', 'LAN Developer Mode'),
        ],
        string='Required Connection Mode',
        required=True,
        default='any',
    )
    observed_firmware = fields.Char(string='Observed Firmware')
    evidence_source = fields.Char(string='Evidence / Citation')
    verified_at = fields.Datetime(string='Verified At', readonly=True)
    verified_by = fields.Many2one('res.users', string='Verified By', readonly=True, check_company=True)
    active = fields.Boolean(default=True)

    _printer_cap_uniq = models.Constraint(
        'UNIQUE (printer_id, capability_key)',
        'Each capability key can appear at most once per printer.',
    )

    def action_verify_capability(self, evidence_source='Runtime device check'):
        """Owner/Manager/Technician marks a capability VERIFIED SUPPORTED for current printer firmware."""
        for cap in self:
            cap.printer_id._assert_printer_staff(require_tech_or_manager=True)
            cap.sudo().write({
                'support_status': 'verified_supported',
                'observed_firmware': cap.printer_id.firmware_version,
                'evidence_source': evidence_source or cap.evidence_source or 'Verified acceptance check',
                'verified_at': fields.Datetime.now(),
                'verified_by': self.env.uid,
            })
        return True

    def action_mark_unsupported(self, reason='Unsupported on observed firmware'):
        for cap in self:
            cap.printer_id._assert_printer_staff(require_tech_or_manager=True)
            cap.sudo().write({
                'support_status': 'verified_unsupported',
                'observed_firmware': cap.printer_id.firmware_version,
                'evidence_source': reason,
                'verified_at': fields.Datetime.now(),
                'verified_by': self.env.uid,
            })
        return True


class Alter3dPrinterBambuIot(models.Model):
    """P8-01..P8-07 & R-19 Bambu fleet extension on alter3d.printer."""

    _inherit = 'alter3d.printer'

    bambu_connection_mode = fields.Selection(
        selection=[
            ('simulation_safe', 'Safe Synthetic Simulator (No Live Hardware)'),
            ('bambu_cloud_handy', 'Bambu Studio + Handy Cloud Monitor (R-19)'),
            ('lan_readonly', 'LAN Read-Only Telemetry (MQTT/FTPS)'),
            ('lan_developer', 'LAN Developer Mode (Optional Remote Control)'),
        ],
        string='Bambu Connection Mode',
        required=True,
        default='simulation_safe',
        tracking=True,
        help='R-19: Keep Bambu Studio + Handy working by default; LAN Developer Mode is strictly optional.',
    )
    bambu_device_serial = fields.Char(string='Bambu Device Serial / USN', copy=False, tracking=True)
    bambu_lan_ip = fields.Char(
        string='LAN IP Address (RFC1918 / Loopback)',
        help='Restricted to private LAN or loopback addresses to prevent SSRF.',
    )
    bambu_mqtt_port = fields.Integer(string='TLS MQTT Port', default=8883)
    bambu_ftps_port = fields.Integer(string='FTPS Port', default=990)
    bambu_remote_control_enabled = fields.Boolean(
        string='Remote Control Opt-In (Developer Mode)',
        default=False,
        tracking=True,
    )
    bambu_live_io_enabled = fields.Boolean(
        string='Live Hardware I/O Authorized (INT-02)',
        default=False,
        tracking=True,
        help='Must remain False during automated synthetic tests; enable only after INT-02 hardware gate.',
    )
    bambu_credential_ids = fields.One2many('alter3d.bambu.credential', 'printer_id', string='Credentials')
    bambu_capability_ids = fields.One2many('alter3d.bambu.capability', 'printer_id', string='Capability Matrix')
    bambu_command_ids = fields.One2many('alter3d.bambu.command', 'printer_id', string='Supervised Commands')
    bambu_telemetry_sync_ids = fields.One2many('alter3d.bambu.telemetry.sync', 'printer_id', string='Bambu Telemetry Syncs')
    bambu_media_ids = fields.One2many('alter3d.bambu.media', 'printer_id', string='Camera & Timelapse Hooks')

    @api.constrains('bambu_lan_ip', 'bambu_mqtt_port', 'bambu_ftps_port')
    def _check_bambu_network_safety(self):
        for prt in self:
            if prt.bambu_lan_ip:
                raw_ip = prt.bambu_lan_ip.strip()
                try:
                    addr = ipaddress.ip_address(raw_ip)
                except ValueError as exc:
                    raise ValidationError(_(
                        'Bambu LAN IP must be a literal private/loopback IPv4 or IPv6 address (SSRF protection).'
                    )) from exc
                if addr.is_unspecified or addr.is_multicast or addr.is_link_local or not (addr.is_private or addr.is_loopback):
                    raise ValidationError(_(
                        'Bambu LAN IP %(ip)s is rejected: only private LAN (RFC1918) or loopback addresses are permitted.'
                    ) % {'ip': raw_ip})
            if prt.bambu_mqtt_port <= 0 or prt.bambu_mqtt_port > 65535:
                raise ValidationError(_('Bambu MQTT port must be between 1 and 65535.'))
            if prt.bambu_ftps_port <= 0 or prt.bambu_ftps_port > 65535:
                raise ValidationError(_('Bambu FTPS port must be between 1 and 65535.'))

    @api.model_create_multi
    def create(self, vals_list):
        printers = super().create(vals_list)
        for prt in printers:
            if prt.ownership_type == 'owned_fleet':
                prt._seed_default_capabilities()
        return printers

    def write(self, vals):
        old_fw = {prt.id: prt.firmware_version for prt in self} if 'firmware_version' in vals else {}
        res = super().write(vals)
        if 'firmware_version' in vals:
            for prt in self:
                if old_fw.get(prt.id) != prt.firmware_version:
                    verified_caps = prt.sudo().bambu_capability_ids.filtered(
                        lambda c: c.support_status == 'verified_supported'
                    )
                    if verified_caps:
                        verified_caps.write({'support_status': 'firmware_dependent'})
                    self.env['alter3d.audit.log'].log_event(
                        company=prt.company_id,
                        event_code='BAMBU_FIRMWARE_CHANGED',
                        summary=f'Printer {prt.name} firmware updated; verified capabilities require re-check',
                        res_model=prt._name,
                        res_id=prt.id,
                        details={
                            'printer_code': prt.code,
                            'old_firmware': old_fw.get(prt.id) or '',
                            'new_firmware': prt.firmware_version or '',
                            'invalidated_count': len(verified_caps),
                        },
                    )
        return res

    @api.private
    def _seed_default_capabilities(self):
        """D-TD-04: Seed capability matrix with NO capability defaulting to verified_supported."""
        self.ensure_one()
        Cap = self.env['alter3d.bambu.capability'].sudo()
        existing = set(self.sudo().bambu_capability_ids.mapped('capability_key'))
        for key, direction, status, req_mode in _DEFAULT_CAPABILITY_SPECS:
            if key in existing:
                continue
            Cap.create({
                'printer_id': self.id,
                'capability_key': key,
                'direction': direction,
                'support_status': status,
                'required_mode': req_mode,
                'observed_firmware': self.firmware_version,
                'evidence_source': 'Package D discovery baseline (unverified until device evidence)',
            })
        return True

    def action_seed_bambu_capabilities(self):
        for prt in self:
            prt._assert_printer_staff(require_tech_or_manager=True)
            prt._seed_default_capabilities()
        return True

    @api.model
    @api.private
    def _extract_cloud_token_from_printers(self, printers):
        token = ''
        for prt in printers:
            cred = prt.sudo().bambu_credential_ids.filtered(
                lambda c: c.active and c.credential_kind == 'cloud_monitor_token'
            )[:1]
            token = cred._get_server_secret().strip() if cred else ''
            if token:
                return token
        env_token, _devs = _parse_bambu_cloud_env_file()
        return env_token

    def action_sync_bambu_telemetry_now(self):
        """Safe Phase 8 telemetry sync button using synthetic simulator unless live I/O is authorized."""
        for prt in self:
            prt._assert_printer_staff(require_tech_or_manager=False)
        Adapter = self.env['alter3d.bambu.adapter']
        Sync = self.env['alter3d.bambu.telemetry.sync']
        prefetched_cloud = None
        cloud_token = ''
        if not odoo.tools.config.get('test_enable'):
            cloud_printers = self.sudo().filtered(
                lambda p: p.bambu_connection_mode == 'bambu_cloud_handy' and p.bambu_live_io_enabled
            )
            if cloud_printers:
                cloud_token = self._extract_cloud_token_from_printers(cloud_printers)
            if cloud_printers and cloud_token:
                bind_resp = Adapter._bambu_cloud_get_json('/v1/iot-service/api/user/bind', token=cloud_token)
                try:
                    tasks_resp = Adapter._bambu_cloud_get_json('/v1/user-service/my/tasks?limit=12', token=cloud_token)
                except ValidationError as exc:
                    if '401' in str(exc) or '403' in str(exc):
                        raise
                    tasks_resp = {}
                devices = (bind_resp or {}).get('devices') or []
                seen_serials = set()
                serials = []
                for p in cloud_printers:
                    dev_match = Adapter._match_bambu_cloud_device(p, devices)
                    cand_serial = str((dev_match or {}).get('dev_id') or p.bambu_device_serial or '').strip()
                    if cand_serial and cand_serial not in seen_serials:
                        seen_serials.add(cand_serial)
                        serials.append(cand_serial)
                mqtt_reports = Adapter._fetch_bambu_cloud_mqtt_reports(cloud_token, serials, timeout=2.4) if serials else {}
                prefetched_cloud = {
                    'bind_resp': bind_resp,
                    'tasks_resp': tasks_resp,
                    'mqtt_reports': mqtt_reports,
                }

        pending_cover_cache = []
        for prt in self:
            payload = Adapter._fetch_telemetry_payload(prt, prefetched_cloud=prefetched_cloud)
            src = 'bambu_studio' if prt.bambu_connection_mode == 'bambu_cloud_handy' else (
                'lan_mqtt' if prt.bambu_connection_mode in ('lan_readonly', 'lan_developer') else 'simulation'
            )
            Sync._ingest_bambu_observation(printer=prt, raw_payload=payload, source_mode=src)
            if (
                not odoo.tools.config.get('test_enable')
                and prt.bambu_connection_mode == 'bambu_cloud_handy'
                and prt.bambu_live_io_enabled
            ):
                norm_st = Adapter._normalize_gcode_state(payload.get('gcode_state'))
                op_state = 'idle'
                if norm_st == 'printing' or norm_st == 'preparing':
                    op_state = 'printing'
                elif norm_st == 'paused':
                    op_state = 'paused'
                elif norm_st == 'failed':
                    op_state = 'error'
                elif not payload.get('online', True):
                    op_state = 'offline'
                prt_updates = {
                    'operational_state': op_state,
                    'remaining_minutes': int(payload.get('mc_remaining_time') or 0),
                    'active_job_filename': payload.get('subtask_name') or False,
                }
                cover_url = payload.get('cover_url') or ''
                cache_key = (self.env.cr.dbname, prt.id)
                if cover_url:
                    with _LAST_COVER_URL_LOCK:
                        cached_cover_url = _LAST_COVER_URL_BY_PRINTER.get(cache_key)
                    if cached_cover_url != cover_url or not prt.sudo().active_job_thumbnail:
                        thumb_b64 = Adapter._download_bambu_cover_bytes(cover_url, token=cloud_token)
                        if thumb_b64:
                            prt_updates['active_job_thumbnail'] = thumb_b64
                            pending_cover_cache.append((cache_key, cover_url))
                cum_h = float(payload.get('cumulative_print_hours') or 0.0)
                if cum_h > float(prt.sudo().cumulative_print_hours or 0.0):
                    prt_updates['cumulative_print_hours'] = cum_h
                prt.sudo().write(prt_updates)

                mqtt_slots = payload.get('mqtt_slots') or {}
                if mqtt_slots:
                    for slot in prt.sudo().ams_slot_ids:
                        sdata = mqtt_slots.get(slot.slot_number)
                        if sdata is None:
                            continue
                        slot.write({
                            'cloud_tray_present': bool(sdata.get('present')),
                            'cloud_material': sdata.get('material') or False,
                            'cloud_color_hex': sdata.get('color_hex') or False,
                            'cloud_color_name': sdata.get('color_name') or False,
                            'cloud_remain_pct': int(sdata.get('remain_pct', -1)),
                        })
        if pending_cover_cache:
            entries = list(pending_cover_cache)

            def _commit_cover_cache(_entries=entries):
                with _LAST_COVER_URL_LOCK:
                    if len(_LAST_COVER_URL_BY_PRINTER) > 512:
                        _LAST_COVER_URL_BY_PRINTER.clear()
                    for _key, _url in _entries:
                        _LAST_COVER_URL_BY_PRINTER[_key] = _url

            self.env.cr.postcommit.add(_commit_cover_cache)
        return True

    @api.private
    def _ingest_cloud_recent_tasks(self, prt, hits, token='', limit=6):
        """Idempotently create/update recent Print Jobs + multi-part previews from Bambu Cloud tasks."""
        prt_sudo = prt.sudo()
        PrintJob = self.env['alter3d.print.job'].sudo()
        Part = self.env['alter3d.print.job.part'].sudo()
        Parser = self.env['alter3d.bambu.file.parser'].sudo()
        Adapter = self.env['alter3d.bambu.adapter']
        dev_serial = (prt_sudo.bambu_device_serial or '').strip()
        if not dev_serial:
            return {'skipped': True, 'reason': 'missing_device_serial', 'created': 0, 'updated': 0}

        matched = []
        for t in hits or ():
            if not isinstance(t, dict):
                continue
            t_dev = str(t.get('deviceId') or '').strip()
            if t_dev != dev_serial:
                continue
            matched.append(t)
            if len(matched) >= int(limit or 6):
                break

        valid_materials = {'PLA', 'PLA+', 'PETG', 'ABS', 'ASA', 'TPU', 'PA-CF', 'PVA', 'OTHER'}
        valid_nozzles = {'0.2', '0.4', '0.6', '0.8'}
        nozzle_mm = prt_sudo.installed_nozzle_mm if prt_sudo.installed_nozzle_mm in valid_nozzles else '0.4'
        created = 0
        updated = 0

        for task in matched:
            task_id = str(task.get('id') or '').strip()
            if not task_id:
                continue
            title = str(task.get('title') or task.get('designTitle') or f'Bambu Task {task_id}').strip()
            cover_url = str(task.get('cover') or '').strip()
            cover_b64 = ''
            if cover_url and not odoo.tools.config.get('test_enable'):
                cover_b64 = Adapter._download_bambu_cover_bytes(cover_url, token=token)
            elif odoo.tools.config.get('test_enable') and task.get('_test_cover_b64'):
                cover_b64 = Adapter._validate_bambu_cover_b64(task.get('_test_cover_b64'))

            mat = 'PLA'
            col_hex = '#166FFF'
            for ams_item in task.get('amsDetailMapping') or ():
                if not isinstance(ams_item, dict):
                    continue
                norm_mat = Parser._normalize_material(ams_item.get('filamentType'))
                if norm_mat and norm_mat in valid_materials:
                    mat = norm_mat
                cand_hex = str(ams_item.get('sourceColor') or ams_item.get('targetColor') or '').strip()
                if cand_hex:
                    col_hex = ('#' + cand_hex.lstrip('#')[:6]) if len(cand_hex.lstrip('#')) >= 6 else col_hex
                    break
            col_name = Adapter._describe_hex_color(col_hex) if hasattr(Adapter, '_describe_hex_color') else ''
            part_titles = [p.strip() for p in title.split('+') if p.strip()] or [title]
            tot_g = float(task.get('weight') or 0.0)
            tot_h = round(max(0.0, float(task.get('costTime') or 0.0) / 3600.0), 2)
            n_parts = len(part_titles)
            per_g = round(tot_g / n_parts, 2) if tot_g > 0 else 0.0
            per_h = round(tot_h / n_parts, 2) if tot_h > 0 else 0.0

            part_renders_b64 = [
                Parser._render_named_piece_plate_crop_or_iso(
                    ptitle,
                    color_hex=col_hex,
                    part_index=idx,
                    total_parts=n_parts,
                    cover_b64=cover_b64,
                    size=512,
                )
                for idx, ptitle in enumerate(part_titles)
            ]

            lock_key = f'{prt_sudo.company_id.id}:{task_id}'
            self.env.cr.execute(
                "SELECT pg_advisory_xact_lock(hashtext('alter3d_bambu_task'), hashtext(%s))",
                (lock_key,),
            )
            existing = PrintJob.search([
                ('company_id', '=', prt_sudo.company_id.id),
                ('bambu_task_id', '=', task_id),
            ], limit=1)
            if existing:
                if cover_b64 and not existing.image_1920:
                    if existing.state == 'draft':
                        existing.write({'image_1920': cover_b64})
                    else:
                        existing._write_guarded({'image_1920': cover_b64}, _token=_WORKFLOW_TOKEN)
                if existing.state == 'draft' and not existing.part_ids:
                    for idx, ptitle in enumerate(part_titles):
                        Part.with_context(skip_3mf_auto_extract=True).create({
                            'job_id': existing.id,
                            'sequence': (idx + 1) * 10,
                            'name': ptitle,
                            'material_type': mat,
                            'color_name': col_name,
                            'nozzle_mm': nozzle_mm,
                            'estimated_grams': per_g,
                            'estimated_hours': per_h,
                            'image_1920': part_renders_b64[idx],
                        })
                updated += 1
                continue

            part_cmds = [
                (0, 0, {
                    'sequence': (idx + 1) * 10,
                    'name': ptitle,
                    'material_type': mat,
                    'color_name': col_name,
                    'nozzle_mm': nozzle_mm,
                    'estimated_grams': per_g,
                    'estimated_hours': per_h,
                    'image_1920': part_renders_b64[idx],
                })
                for idx, ptitle in enumerate(part_titles)
            ]
            job_cover = cover_b64 or (part_renders_b64[0] if part_renders_b64 else False)
            PrintJob.with_context(skip_3mf_auto_extract=True).create({
                'company_id': prt_sudo.company_id.id,
                'job_type': 'internal',
                'order_ref_code': f'{prt_sudo.code}: {title[:64]}',
                'bambu_task_id': task_id,
                'required_material': mat,
                'required_color': col_name,
                'required_nozzle_mm': nozzle_mm,
                'requested_qty': 1.0,
                'image_1920': job_cover,
                'notes': f'Synced from Bambu Cloud ({prt_sudo.name}): {title} [status={task.get("status", "")}]',
                'part_ids': part_cmds,
            })
            created += 1

        return {'skipped': False, 'created': created, 'updated': updated}

    def action_sync_bambu_recent_print_jobs(self, limit=6):
        """Sync up to 6 recent Bambu Cloud tasks per printer into Print Jobs with piece thumbnails."""
        for prt in self:
            prt._assert_printer_staff(require_tech_or_manager=False)
        if odoo.tools.config.get('test_enable'):
            return {'skipped': True, 'reason': 'test_enable', 'created': 0, 'updated': 0}

        Adapter = self.env['alter3d.bambu.adapter']
        cloud_printers = self.sudo().filtered(
            lambda p: p.bambu_connection_mode == 'bambu_cloud_handy' and p.bambu_live_io_enabled
        )
        if not cloud_printers:
            return {'skipped': True, 'reason': 'no_cloud_printers', 'created': 0, 'updated': 0}
        token = self._extract_cloud_token_from_printers(cloud_printers)
        if not token:
            raise ValidationError(_('Bambu Cloud token is not configured for selected printers.'))
        bind_resp = Adapter._bambu_cloud_get_json('/v1/iot-service/api/user/bind', token=token)
        tasks_resp = Adapter._bambu_cloud_get_json('/v1/user-service/my/tasks?limit=24', token=token)
        hits = (tasks_resp or {}).get('hits') or (tasks_resp or {}).get('tasks') or []
        devices = (bind_resp or {}).get('devices') or []

        total_created = 0
        total_updated = 0
        for prt in cloud_printers:
            if not (prt.bambu_device_serial or '').strip() and devices:
                dev = Adapter._match_bambu_cloud_device(prt, devices)
                if dev and dev.get('dev_id'):
                    prt.write({'bambu_device_serial': str(dev['dev_id']).strip()})
            res = self._ingest_cloud_recent_tasks(prt, hits, token=token, limit=limit)
            total_created += res['created']
            total_updated += res['updated']
        return {'skipped': False, 'created': total_created, 'updated': total_updated}

    @api.model
    def action_bind_bambu_cloud_from_env(self, company_id=None, env_path='/run/alter3d-secrets/bambu_cloud.env'):
        """Bind Alter 3D Print fleet printers to real Bambu Cloud devices by model/name from mounted secrets."""
        if odoo.tools.config.get('test_enable'):
            return {'skipped': True, 'reason': 'test_enable', 'bound_count': 0}
        if not self.env.su:
            cid_chk = int(company_id or self.env.company.id)
            self.env['alter3d.security.settings']._assert_operational_owner(cid_chk)
            env_path = '/run/alter3d-secrets/bambu_cloud.env'

        token, env_devices = _parse_bambu_cloud_env_file(env_path)
        if not token:
            raise ValidationError(_('Bambu Cloud token not found in mounted secrets file.'))

        Adapter = self.env['alter3d.bambu.adapter']
        devices = env_devices
        try:
            bind_resp = Adapter._bambu_cloud_get_json('/v1/iot-service/api/user/bind', token=token)
            if isinstance(bind_resp, dict) and bind_resp.get('devices'):
                devices = bind_resp['devices']
        except ValidationError:
            if not devices:
                raise

        cid = int(company_id or self.env.company.id)
        Prn = self.sudo()
        Cred = self.env['alter3d.bambu.credential'].sudo()
        printers = Prn.search([('company_id', '=', cid), ('ownership_type', '=', 'owned_fleet')], order='id asc')
        bound = []
        for prn in printers:
            dev = Adapter._match_bambu_cloud_device(prn, devices)
            if not dev:
                continue
            serial = str(dev.get('dev_id') or prn.bambu_device_serial or '').strip()
            dev_name = str(dev.get('name') or '').strip()
            vals = {
                'bambu_connection_mode': 'bambu_cloud_handy',
                'bambu_live_io_enabled': True,
                'access_mode': 'bambu_studio_monitor',
            }
            if serial:
                vals['bambu_device_serial'] = serial
                vals['serial_number_display'] = serial
            if dev_name:
                vals['name'] = dev_name
            prn.write(vals)

            cred = Cred.search([
                ('company_id', '=', cid),
                ('printer_id', '=', prn.id),
                ('credential_kind', '=', 'cloud_monitor_token'),
            ], limit=1)
            if cred:
                cred.write({'secret_input': token})
            else:
                Cred.create({
                    'name': f'{prn.name} — Bambu Cloud Token',
                    'company_id': cid,
                    'printer_id': prn.id,
                    'credential_kind': 'cloud_monitor_token',
                    'secret_input': token,
                })
            bound.append({'printer_id': prn.id, 'name': prn.name})
        return {'skipped': False, 'bound_count': len(bound), 'bound': bound}

    def action_capture_bambu_snapshot(self):
        """P8-06: Capture camera snapshot metadata hook gated by capability matrix."""
        Media = self.env['alter3d.bambu.media']
        for prt in self:
            prt._assert_printer_staff(require_tech_or_manager=False)
            cap = prt.sudo().bambu_capability_ids.filtered(lambda c: c.capability_key == 'camera_snapshot')[:1]
            if not cap or cap.support_status != 'verified_supported':
                raise ValidationError(_(
                    'P8-06: Camera snapshot capability is not VERIFIED SUPPORTED on printer %s.'
                ) % prt.name)
            host_label = prt.bambu_lan_ip or 'synthetic-local'
            Media.sudo().create({
                'company_id': prt.company_id.id,
                'printer_id': prt.id,
                'media_type': 'camera_snapshot',
                'source_mode': prt.bambu_connection_mode,
                'stream_descriptor': f'rtsps://{host_label}:322/streaming/live/1',
                'state': 'captured',
            })
        return True
