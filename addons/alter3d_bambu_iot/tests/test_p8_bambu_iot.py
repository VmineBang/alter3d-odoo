import base64
from datetime import timedelta
import hashlib
import io
import json
import struct
from unittest import mock
import zipfile

import odoo
from odoo import Command, api, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.service.model import call_kw
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.alter3d_security.tests.common_rc import (
    assert_all_write_routes_refused,
    assert_company_validator_reflection,
    assert_no_sentinel_leak,
    assert_state_unchanged,
    assert_two_company_isolation,
)


def _make_valid_bambu_3mf(
    grams=64.5,
    prediction_sec=7200,
    printer_model='Bambu Lab P1S',
    nozzle='0.4',
    material='PETG',
    extra_entries=None,
    xml_override=None,
):
    buf = io.BytesIO()
    slice_xml = xml_override or f"""<?xml version="1.0" encoding="UTF-8"?>
<config>
  <header>
    <header_item key="X-BBL-Client-Type" value="slicer"/>
    <header_item key="X-BBL-Client-Version" value="01.09.05.51"/>
  </header>
  <plate>
    <metadata key="index" value="1"/>
    <metadata key="plate_name" value="Main Chocolate Tray"/>
    <metadata key="prediction" value="{prediction_sec}"/>
    <metadata key="weight" value="{grams}"/>
    <metadata key="printer_model_id" value="{printer_model}"/>
    <metadata key="nozzle_diameters" value="{nozzle}"/>
    <filament id="1" type="{material}" color="#112233" used_g="{grams}"/>
  </plate>
</config>
""".encode('utf-8')
    proj_json = json.dumps({
        'printer_model': printer_model,
        'nozzle_diameter': [nozzle],
        'filament_type': [material],
    }).encode('utf-8')
    with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('Metadata/slice_info.config', slice_xml)
        zf.writestr('Metadata/project_settings.config', proj_json)
        if extra_entries:
            for name, payload in extra_entries:
                zf.writestr(name, payload)
    return buf.getvalue()


def _make_binary_stl_box(dx=40.0, dy=30.0, dz=0.8):
    """Build a minimal watertight 12-triangle binary STL box of dimensions dx x dy x dz mm."""
    v = [
        (0.0, 0.0, 0.0), (dx, 0.0, 0.0), (dx, dy, 0.0), (0.0, dy, 0.0),
        (0.0, 0.0, dz), (dx, 0.0, dz), (dx, dy, dz), (0.0, dy, dz),
    ]
    tris = [
        (0, 2, 1), (0, 3, 2),  # bottom
        (4, 5, 6), (4, 6, 7),  # top
        (0, 1, 5), (0, 5, 4),  # front
        (2, 3, 7), (2, 7, 6),  # back
        (1, 2, 6), (1, 6, 5),  # right
        (3, 0, 4), (3, 4, 7),  # left
    ]
    out = bytearray(b'ALTER3D BINARY STL TEST'.ljust(80, b' '))
    out.extend(struct.pack('<I', len(tris)))
    for a, b, c in tris:
        out.extend(struct.pack(
            '<12fH',
            0.0, 0.0, 0.0,
            *v[a], *v[b], *v[c],
            0,
        ))
    return bytes(out)


def _make_ascii_stl_triangle():
    return (
        b'solid cube_face\n'
        b'  facet normal 0 0 1\n'
        b'    outer loop\n'
        b'      vertex 0.0 0.0 0.0\n'
        b'      vertex 20.0 0.0 0.0\n'
        b'      vertex 20.0 15.0 5.0\n'
        b'    endloop\n'
        b'  endfacet\n'
        b'endsolid cube_face\n'
    )


@tagged('post_install', '-at_install')
class TestPhase8BambuIot(TransactionCase):
    """Phase 8 (P8-01..P8-07, R-19, INT-02, PRO-04, RC-1..RC-9) tests."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.company_b = cls.env.ref('alter3d_core.company_alter_candle_synthetic')

        cls.group_owner = cls.env.ref('alter3d_security.group_alter3d_owner')
        cls.group_manager = cls.env.ref('alter3d_security.group_alter3d_manager')
        cls.group_tech = cls.env.ref('alter3d_security.group_alter3d_technician')
        cls.group_operator = cls.env.ref('alter3d_security.group_alter3d_printer_operator')
        cls.group_sales = cls.env.ref('alter3d_security.group_alter3d_sales')

        Users = cls.env['res.users']
        cls.owner_a = Users.create({
            'name': 'P8 Owner A',
            'login': 'p8_owner_a',
            'email': 'p8.owner.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_b = Users.create({
            'name': 'P8 Owner B',
            'login': 'p8_owner_b',
            'email': 'p8.owner.b@synthetic.alter3d.local',
            'company_id': cls.company_b.id,
            'company_ids': [Command.set([cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_dual = Users.create({
            'name': 'P8 Owner Dual',
            'login': 'p8_owner_dual',
            'email': 'p8.owner.dual@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id, cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.tech_a = Users.create({
            'name': 'P8 Tech A',
            'login': 'p8_tech_a',
            'email': 'p8.tech.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_tech.id])],
        })
        cls.operator_a = Users.create({
            'name': 'P8 Operator A',
            'login': 'p8_operator_a',
            'email': 'p8.op.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_operator.id])],
        })
        cls.sales_a = Users.create({
            'name': 'P8 Sales A',
            'login': 'p8_sales_a',
            'email': 'p8.sales.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_sales.id])],
        })

        cls.printer_p1s = cls.env['alter3d.printer'].with_company(cls.company_a.id).create({
            'name': 'Bambu P1S + AMS (P8 Synthetic)',
            'company_id': cls.company_a.id,
            'printer_model': 'bambu_p1s_ams',
            'ams_slot_count': '4',
            'bambu_connection_mode': 'simulation_safe',
            'bambu_device_serial': '01P00A000000001',
            'bambu_lan_ip': '192.168.10.51',
            'firmware_version': '01.10.00.00',
        })
        cls.printer_a1 = cls.env['alter3d.printer'].with_company(cls.company_a.id).create({
            'name': 'Bambu A1 + AMS Lite (P8 Synthetic)',
            'company_id': cls.company_a.id,
            'printer_model': 'bambu_a1_ams_lite',
            'ams_slot_count': '4',
            'bambu_connection_mode': 'bambu_cloud_handy',
            'bambu_device_serial': '03900A000000002',
            'firmware_version': '01.09.00.00',
        })
        cls.printer_b = cls.env['alter3d.printer'].with_company(cls.company_b.id).create({
            'name': 'Bambu Candle Unit B',
            'company_id': cls.company_b.id,
            'printer_model': 'future_fdm',
            'ams_slot_count': '4',
            'bambu_connection_mode': 'simulation_safe',
        })

    def _as(self, user, company=None):
        co = company or user.company_id
        return api.Environment(self.env.cr, user.id, {'allowed_company_ids': [co.id]})

    def test_01_capability_inventory_firmware_invalidation_ssrf_and_credential_rc4(self):
        """P8-01, P8-02, D-TD-04/05 & RC-4: Capabilities do not default true, fw change invalidates, SSRF & credential leaks blocked."""
        assert_company_validator_reflection(self, self.env, ('alter3d.',))

        owner_env = self._as(self.owner_a, self.company_a)
        tech_env = self._as(self.tech_a, self.company_a)
        op_env = self._as(self.operator_a, self.company_a)

        caps = self.printer_p1s.bambu_capability_ids
        self.assertGreaterEqual(len(caps), 10)
        self.assertFalse(any(c.support_status == 'verified_supported' for c in caps))

        start_cap = caps.filtered(lambda c: c.capability_key == 'start_job')[:1]
        tech_env['alter3d.bambu.capability'].browse(start_cap.id).action_verify_capability('Bench check')
        self.assertEqual(start_cap.support_status, 'verified_supported')
        self.assertEqual(start_cap.observed_firmware, '01.10.00.00')

        # Firmware update invalidates verified_supported -> firmware_dependent + emits audit event
        owner_env['alter3d.printer'].browse(self.printer_p1s.id).write({'firmware_version': '01.11.00.00'})
        self.assertEqual(start_cap.support_status, 'firmware_dependent')
        self.assertTrue(self.env['alter3d.audit.log'].sudo().search([
            ('company_id', '=', self.company_a.id),
            ('event_code', '=', 'BAMBU_FIRMWARE_CHANGED'),
            ('res_id', '=', self.printer_p1s.id),
        ], limit=1))

        # SSRF protection: public IP, cloud metadata IP, or hostname rejected
        for bad_ip in ('8.8.8.8', '169.254.169.254', '0.0.0.0', 'evil.example.com'):
            with self.assertRaises(ValidationError):
                owner_env['alter3d.printer'].browse(self.printer_p1s.id).write({'bambu_lan_ip': bad_ip})

        # Credential isolation & RC-4 zero-leak
        secret_sentinel = 'BAMBU_ACCESS_994411'
        cred = owner_env['alter3d.bambu.credential'].create({
            'name': 'P1S LAN Access Code',
            'printer_id': self.printer_p1s.id,
            'credential_kind': 'lan_access_code',
            'secret_input': secret_sentinel,
        })
        self.assertFalse(cred.secret_input)
        self.assertNotIn(secret_sentinel, cred.secret_masked)
        self.assertTrue(cred.secret_masked.endswith('11'))
        with self.assertRaises(AccessError):
            owner_env['alter3d.bambu.credential'].browse(cred.id).read(['secret_encrypted_blob'])
        self.assertNotIn('secret_encrypted_blob', owner_env['alter3d.bambu.credential'].fields_get())
        assert_no_sentinel_leak(
            self,
            self.env,
            [secret_sentinel],
            lambda: op_env['alter3d.bambu.credential'].browse(cred.id).read(['name']),
        )

        # F1 regression: Manager & Owner cannot leak secrets via formatted_read_group / _read_group / search oracle
        mgr_a = self.env['res.users'].create({
            'name': 'P8 Manager A',
            'login': 'p8_manager_a',
            'email': 'p8.mgr.a@synthetic.alter3d.local',
            'company_id': self.company_a.id,
            'company_ids': [Command.set([self.company_a.id])],
            'group_ids': [Command.set([self.group_manager.id])],
        })
        mgr_env = self._as(mgr_a, self.company_a)
        for actor_env in (mgr_env, owner_env):
            cred_proxy = actor_env['alter3d.bambu.credential']
            with self.assertRaises(AccessError):
                call_kw(cred_proxy, 'formatted_read_group', [[], ['secret_encrypted_blob'], []], {})
            with self.assertRaises(AccessError):
                call_kw(cred_proxy, '_read_group', [[], ['secret_input'], []], {})
            with self.assertRaises(AccessError):
                call_kw(cred_proxy, 'search', [[('secret_encrypted_blob', '=like', 'BAMBU_%')]], {})
            with self.assertRaises(AccessError):
                call_kw(cred_proxy, 'search', [[('secret_input', '!=', False)]], {})
            with self.assertRaises(AccessError):
                call_kw(cred_proxy, 'search', [[]], {'order': 'secret_encrypted_blob desc'})
            # Form view loading secret_input (always cleared to False) must stay clean for Owner/Manager
            form_row = call_kw(cred_proxy, 'read', [[cred.id], ['name', 'secret_input', 'secret_masked']], {})
            self.assertEqual(form_row[0]['secret_input'], False)
            with self.assertRaises(AccessError):
                call_kw(
                    cred_proxy,
                    'formatted_read_grouping_sets',
                    [[], [('secret_encrypted_blob',)], ['__count']],
                    {},
                )
            with self.assertRaises(AccessError):
                cred_proxy.browse(cred.id)._read_format(['name', 'secret_encrypted_blob'])
            with self.assertRaises(AccessError):
                cred_proxy.browse(cred.id).export_data(['name', 'secret_encrypted_blob'])

    def test_02_telemetry_sync_r19_handy_vs_4gate_command_expiry_and_uncertain(self):
        """P8-03..P8-07, R-19: Telemetry sync, R-19 Cloud/Handy read-only protection, 4-gate command, expiry, uncertain reconcile."""
        owner_env = self._as(self.owner_a, self.company_a)
        op_env = self._as(self.operator_a, self.company_a)
        sales_env = self._as(self.sales_a, self.company_a)

        # Create approved design asset & Print Job
        asset = owner_env['alter3d.file.asset'].create({
            'name': 'Bambu Test Bracket',
            'company_id': self.company_a.id,
            'res_model': 'alter3d.printer',
            'res_id': self.printer_p1s.id,
            'asset_kind': 'cad_3mf',
            'file_format': '3mf',
            'draft_filename': 'bracket.3mf',
            'draft_file_data': base64.b64encode(_make_valid_bambu_3mf()),
        })
        asset.action_approve()
        job = owner_env['alter3d.print.job'].create({
            'company_id': self.company_a.id,
            'job_type': 'internal',
            'part_ids': [Command.create({
                'name': 'Bracket',
                'design_asset_id': asset.id,
                'estimated_grams': 64.5,
                'estimated_hours': 2.0,
            })],
        })
        job.action_approve_design()
        job.action_queue()

        # Sync safe simulated telemetry on P1S & A1
        op_env['alter3d.printer'].browse(self.printer_p1s.id).action_sync_bambu_telemetry_now()
        op_env['alter3d.printer'].browse(self.printer_a1.id).action_sync_bambu_telemetry_now()
        self.assertEqual(self.printer_p1s.telemetry_state, 'fresh')
        self.assertEqual(self.printer_a1.telemetry_state, 'fresh')

        # Unmatched external print signal detected cleanly without fabricating spool deductions (D-TD-08)
        Adapter = self.env['alter3d.bambu.adapter']
        Sync = self.env['alter3d.bambu.telemetry.sync']
        unmatched_payload = Adapter._simulate_mqtt_payload(
            self.printer_p1s, gcode_state='RUNNING', progress_pct=33.0, remaining_minutes=55, subtask_name='manual_sd_print'
        )
        sync_rec = Sync._ingest_bambu_observation(self.printer_p1s, unmatched_payload, source_mode='simulation')
        self.assertTrue(sync_rec.is_unmatched_external)
        self.assertEqual(sync_rec.normalized_status, 'printing')
        self.assertAlmostEqual(sync_rec.progress_pct, 33.0, places=1)
        self.assertTrue(sync_rec.eta_at)
        with self.assertRaises(AccessError):
            op_env['alter3d.bambu.telemetry.sync'].browse(sync_rec.id).write({'progress_pct': 99.0})
        with self.assertRaises(AccessError):
            op_env['alter3d.bambu.telemetry.sync'].browse(sync_rec.id).unlink()

        # R-19: A1 in bambu_cloud_handy mode refuses remote control commands cleanly (RC-5 untouched)
        a1_cmd = op_env['alter3d.bambu.command'].create({
            'company_id': self.company_a.id,
            'printer_id': self.printer_a1.id,
            'command_type': 'start_job',
            'job_id': job.id,
            'file_asset_id': asset.id,
            'file_version_id': asset.current_version_id.id,
        })
        assert_state_unchanged(self, self.env, ['alter3d.bambu.command'], a1_cmd.action_dispatch)

        # P1S start_job refused BEFORE capability verification (Gate 1)
        p1s_cmd = op_env['alter3d.bambu.command'].create({
            'company_id': self.company_a.id,
            'printer_id': self.printer_p1s.id,
            'command_type': 'start_job',
            'job_id': job.id,
            'file_asset_id': asset.id,
            'file_version_id': asset.current_version_id.id,
        })
        with self.assertRaises(ValidationError):
            p1s_cmd.action_dispatch()

        # Verify capability & test uncertain outcome -> blocks blind retry -> reconcile -> success!
        start_cap = self.printer_p1s.bambu_capability_ids.filtered(lambda c: c.capability_key == 'start_job')[:1]
        owner_env['alter3d.bambu.capability'].browse(start_cap.id).action_verify_capability('P8 test')
        p1s_cmd.action_dispatch(simulated_outcome='uncertain')
        self.assertEqual(p1s_cmd.state, 'uncertain')
        self.assertEqual(p1s_cmd.approved_file_sha256, asset.current_sha256)
        with self.assertRaises(ValidationError):
            p1s_cmd.action_dispatch()  # Must reconcile before retry!
        p1s_cmd.action_reconcile_outcome(observed_succeeded=False, note='Confirmed job did not start')
        self.assertEqual(p1s_cmd.state, 'failed')

        # Dispatched pending -> expiry transition
        p1s_cmd.action_dispatch(simulated_outcome='dispatched_pending')
        self.assertEqual(p1s_cmd.state, 'dispatched')
        p1s_cmd.flush_recordset()
        expired_cutoff = fields.Datetime.now() - timedelta(minutes=5)
        self.env.cr.execute(
            "UPDATE alter3d_bambu_command SET expires_at = %s WHERE id = %s",
            (expired_cutoff, p1s_cmd.id),
        )
        p1s_cmd.invalidate_recordset(['expires_at'])
        expired_cnt = p1s_cmd.action_expire_stale_commands()
        self.assertEqual(expired_cnt, 1)
        self.assertEqual(p1s_cmd.state, 'expired')

        # Final clean dispatch -> acknowledged
        p1s_cmd.action_dispatch(simulated_outcome='acknowledged')
        self.assertEqual(p1s_cmd.state, 'acknowledged')

        # Camera hook gated by capability matrix (P8-06)
        with self.assertRaises(ValidationError):
            op_env['alter3d.printer'].browse(self.printer_p1s.id).action_capture_bambu_snapshot()
        cam_cap = self.printer_p1s.bambu_capability_ids.filtered(lambda c: c.capability_key == 'camera_snapshot')[:1]
        owner_env['alter3d.bambu.capability'].browse(cam_cap.id).action_verify_capability('Camera test')
        op_env['alter3d.printer'].browse(self.printer_p1s.id).action_capture_bambu_snapshot()
        self.assertEqual(len(self.printer_p1s.bambu_media_ids), 1)

        # RC-2: Forged command state write & Sales permission refusal
        with self.assertRaises(AccessError):
            op_env['alter3d.bambu.command'].browse(p1s_cmd.id).write({'state': 'acknowledged'})
        with self.assertRaises(AccessError):
            call_kw(
                op_env['alter3d.bambu.command'],
                '_write_command_guarded',
                [[p1s_cmd.id], {'state': 'draft'}],
                {},
            )
        with self.assertRaises(AccessError):
            sales_env['alter3d.bambu.command'].create({
                'company_id': self.company_a.id,
                'printer_id': self.printer_p1s.id,
                'command_type': 'start_job',
            })

        # RC-3: Two-company isolation
        cmd_b = self._as(self.owner_b, self.company_b)['alter3d.bambu.command'].create({
            'company_id': self.company_b.id,
            'printer_id': self.printer_b.id,
            'command_type': 'upload_file',
        })
        assert_two_company_isolation(
            self,
            'alter3d.bambu.command',
            p1s_cmd,
            cmd_b,
            {'only_a': self.owner_a, 'only_b': self.owner_b, 'dual': self.owner_dual},
            self.company_a,
            self.company_b,
            read_fields=['id', 'name', 'state'],
        )

    def test_03_pro04_safe_3mf_and_stl_parser_security_and_risk_alerts(self):
        """PRO-04: Extract 3MF/STL metadata & thin-wall alerts while rejecting zip-slip, zip-bombs, and XML entity expansion."""
        owner_env = self._as(self.owner_a, self.company_a)
        Parser = self.env['alter3d.bambu.file.parser']

        # 1. Valid .gcode.3mf extraction
        valid_3mf = _make_valid_bambu_3mf(grams=82.5, prediction_sec=10800, printer_model='Bambu Lab A1', nozzle='0.4', material='PETG')
        asset_3mf = owner_env['alter3d.file.asset'].create({
            'name': 'Chocolate Tray Master',
            'company_id': self.company_a.id,
            'res_model': 'alter3d.printer',
            'res_id': self.printer_a1.id,
            'asset_kind': 'cad_3mf',
            'file_format': '3mf',
            'draft_filename': 'choc_tray.gcode.3mf',
            'draft_file_data': base64.b64encode(valid_3mf),
        })
        self.assertAlmostEqual(asset_3mf.estimated_grams, 82.5, places=2)
        self.assertAlmostEqual(asset_3mf.estimated_hours, 3.0, places=2)
        self.assertEqual(asset_3mf.nozzle_hint, '0.4')
        self.assertEqual(asset_3mf.pro04_material_hint, 'PETG')
        self.assertEqual(asset_3mf.pro04_plate_hint, 'Main Chocolate Tray')
        self.assertEqual(len(asset_3mf.bambu_import_ids), 1)
        with self.assertRaises(AccessError):
            asset_3mf.bambu_import_ids[0].write({'estimated_grams': 1.0})

        # 2. Zip-Slip (../escape) MUST raise ValidationError with zero DB/attachment mutations
        zip_slip_bytes = _make_valid_bambu_3mf(extra_entries=[('../../etc/passwd', b'root:x:0:0')])
        assert_state_unchanged(
            self,
            self.env,
            ['alter3d.file.asset', 'alter3d.file.version', 'ir.attachment'],
            lambda: owner_env['alter3d.file.asset'].create({
                'name': 'Evil ZipSlip',
                'company_id': self.company_a.id,
                'res_model': 'alter3d.printer',
                'res_id': self.printer_p1s.id,
                'draft_filename': 'slip.3mf',
                'draft_file_data': base64.b64encode(zip_slip_bytes),
            }),
        )
        with self.assertRaises(ValidationError):
            Parser._parse_3mf_bytes(zip_slip_bytes, 'slip.3mf')

        # 3. Zip-Bomb (excessive uncompressed size / ratio) MUST raise ValidationError
        bomb_payload = b'\x00' * (22 * 1024 * 1024)  # 22 MB > 20 MB per-entry limit, compresses to ~22 KB!
        zip_bomb_bytes = _make_valid_bambu_3mf(extra_entries=[('Metadata/huge_bomb.bin', bomb_payload)])
        assert_state_unchanged(
            self,
            self.env,
            ['alter3d.file.asset', 'alter3d.file.version', 'ir.attachment'],
            lambda: owner_env['alter3d.file.asset'].create({
                'name': 'Evil ZipBomb',
                'company_id': self.company_a.id,
                'res_model': 'alter3d.printer',
                'res_id': self.printer_p1s.id,
                'draft_filename': 'bomb.3mf',
                'draft_file_data': base64.b64encode(zip_bomb_bytes),
            }),
        )

        # 4. XML Entity Expansion (Billion Laughs / XXE) MUST raise ValidationError
        xxe_xml = (
            b'<?xml version="1.0"?>'
            b'<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;">]>'
            b'<config><plate><metadata key="plate_name" value="&lol2;"/></plate></config>'
        )
        xxe_3mf = _make_valid_bambu_3mf(xml_override=xxe_xml)
        assert_state_unchanged(
            self,
            self.env,
            ['alter3d.file.asset', 'alter3d.file.version', 'ir.attachment'],
            lambda: owner_env['alter3d.file.asset'].create({
                'name': 'Evil XXE',
                'company_id': self.company_a.id,
                'res_model': 'alter3d.printer',
                'res_id': self.printer_p1s.id,
                'draft_filename': 'xxe.3mf',
                'draft_file_data': base64.b64encode(xxe_3mf),
            }),
        )

        # 5. Binary STL bounding box + thin-wall (< 1.2mm) high-failure-risk alert
        thin_stl = _make_binary_stl_box(dx=40.0, dy=30.0, dz=0.8)
        stl_asset = owner_env['alter3d.file.asset'].create({
            'name': 'Thin Chocolate Wall STL',
            'company_id': self.company_a.id,
            'res_model': 'alter3d.printer',
            'res_id': self.printer_p1s.id,
            'asset_kind': 'cad_stl',
            'file_format': 'stl',
            'draft_filename': 'thin_wall.stl',
            'draft_file_data': base64.b64encode(thin_stl),
        })
        stl_asset.action_parse_3mf_stl()
        self.assertEqual(stl_asset.pro04_triangle_count, 12)
        self.assertEqual(stl_asset.pro04_bbox_mm, '40.0 x 30.0 x 0.8')
        self.assertEqual(stl_asset.pro04_risk_level, 'high')
        self.assertIn('Thin wall', stl_asset.pro04_risk_notes)

        # 6. ASCII STL parsing
        ascii_stl = _make_ascii_stl_triangle()
        ascii_parsed = Parser._parse_stl_bytes(ascii_stl, 'ascii.stl')
        self.assertEqual(ascii_parsed['triangle_count'], 1)
        self.assertAlmostEqual(ascii_parsed['bbox_x_mm'], 20.0, places=2)
        self.assertAlmostEqual(ascii_parsed['bbox_y_mm'], 15.0, places=2)
        self.assertAlmostEqual(ascii_parsed['bbox_z_mm'], 5.0, places=2)

        # 7. Large multi-object 3D/Objects/*.model (>4MB streaming threshold, realistic <100x ratio) parses in O(1) RAM
        model_parts = [b'<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter"><resources><object id="1"><mesh><vertices>\n']
        for idx in range(25000):
            model_parts.append(
                f'          <vertex x="{10.0 + ((idx * 17) % 197) * 0.53:.3f}" y="{20.0 + ((idx * 31) % 189) * 0.47:.3f}" z="{((idx * 13) % 120) * 0.71:.3f}" />\n'.encode('ascii')
            )
        model_parts.append(b'        </vertices><triangles>\n')
        for idx in range(70000):
            v1 = (idx * 7) % 24997
            v2 = (idx * 13 + 5) % 24998
            v3 = (idx * 29 + 11) % 24999
            model_parts.append(f'          <triangle v1="{v1}" v2="{v2}" v3="{v3}" />\n'.encode('ascii'))
        model_parts.append(b'        </triangles></mesh></object></resources></model>')
        large_model_xml = b''.join(model_parts)
        large_3mf = _make_valid_bambu_3mf(
            grams=145.0,
            prediction_sec=14400,
            extra_entries=[
                ('3D/Objects/object_1.model', large_model_xml),
                ('Metadata/plate_1.png', b'\x89PNG\r\n\x1a\nFAKE'),
            ],
        )
        streamed = Parser._parse_3mf_bytes(large_3mf, 'large_multi_object.3mf')
        self.assertEqual(streamed['triangle_count'], 70000)
        self.assertTrue(streamed['has_plate_thumbnail'])
        self.assertGreater(streamed['bbox_z_mm'], 40.0)

    def test_04_bambu_cloud_device_matching_payload_mapping_and_test_isolation(self):
        """Bambu Cloud model/name matching (P1S/A1), tasks+AMS payload normalization, token redaction & test_enable offline isolation."""
        from datetime import datetime, timedelta as td, timezone
        from odoo.addons.alter3d_bambu_iot.models.bambu_adapter import _sanitize_bambu_error

        Adapter = self.env['alter3d.bambu.adapter']
        # Reversed API device order [A1, P1S] must still match P1S -> P1S and A1 -> A1 (never by raw index!)
        p1s_no_serial = self.env['alter3d.printer'].with_company(self.company_a.id).create({
            'name': 'Shop P1S',
            'company_id': self.company_a.id,
            'printer_model': 'bambu_p1s_ams',
            'ams_slot_count': '4',
            'bambu_connection_mode': 'bambu_cloud_handy',
            'bambu_live_io_enabled': True,
        })
        a1_no_serial = self.env['alter3d.printer'].with_company(self.company_a.id).create({
            'name': 'Shop A1',
            'company_id': self.company_a.id,
            'printer_model': 'bambu_a1_ams_lite',
            'ams_slot_count': '4',
            'bambu_connection_mode': 'bambu_cloud_handy',
            'bambu_live_io_enabled': True,
        })

        reversed_devices = [
            {'dev_id': '03919A000000001', 'name': 'A1', 'dev_product_name': 'A1', 'online': True, 'print_status': 'IDLE', 'total_print_time': 7200},
            {'dev_id': '01P00A000000099', 'name': '3DP1S 01', 'dev_product_name': 'P1S', 'online': True, 'print_status': 'ACTIVE', 'total_print_time': 36000},
        ]
        self.assertEqual(Adapter._match_bambu_cloud_device(p1s_no_serial, reversed_devices)['name'], '3DP1S 01')
        self.assertEqual(Adapter._match_bambu_cloud_device(a1_no_serial, reversed_devices)['name'], 'A1')

        # Even if swapped serials were previously persisted on P1S/A1, model compatibility overrides the stale serial!
        p1s_no_serial.sudo().write({'bambu_device_serial': '03919A000000001'})
        a1_no_serial.sudo().write({'bambu_device_serial': '01P00A000000099'})
        self.assertEqual(Adapter._match_bambu_cloud_device(p1s_no_serial, reversed_devices)['name'], '3DP1S 01')
        self.assertEqual(Adapter._match_bambu_cloud_device(a1_no_serial, reversed_devices)['name'], 'A1')

        p1s_no_serial.sudo().write({'bambu_device_serial': '01P00A000000099'})
        start_iso = (datetime.now(timezone.utc) - td(minutes=30)).isoformat()
        tasks_mock = {
            'hits': [{
                'deviceId': '01P00A000000099',
                'title': 'chocolate_mold_v5.3mf',
                'startTime': start_iso,
                'costTime': 3600,
                'amsDetailMapping': [{'ams': 1, 'filamentType': 'PETG', 'sourceColor': 'AE040FFF'}],
            }],
        }
        payload = Adapter._build_cloud_payload_from_api(p1s_no_serial, {'devices': reversed_devices}, tasks_resp=tasks_mock)
        self.assertEqual(payload['gcode_state'], 'RUNNING')
        self.assertAlmostEqual(payload['cumulative_print_hours'], 10.0, places=2)
        self.assertEqual(payload['subtask_name'], 'chocolate_mold_v5.3mf')
        self.assertTrue(40.0 <= payload['mc_percent'] <= 60.0)
        self.assertTrue(25 <= payload['mc_remaining_time'] <= 35)
        self.assertEqual(payload['ams_detail'][0]['color_hex'], '#AE040F')
        self.assertEqual(payload['ams_detail'][0]['filament_type'], 'PETG')

        # Even with bambu_live_io_enabled=True, test_enable keeps _fetch_telemetry_payload & bind strictly offline!
        sim_payload = Adapter._fetch_telemetry_payload(p1s_no_serial)
        self.assertEqual(sim_payload['connection_mode'], 'bambu_cloud_handy')
        bind_res = self.env['alter3d.printer'].action_bind_bambu_cloud_from_env(company_id=self.company_a.id)
        self.assertTrue(bind_res.get('skipped'))
        self.assertEqual(bind_res.get('reason'), 'test_enable')

        # RC-4: Token redaction
        tok = 'BAMBU_CLOUD_SECRET_TOK_778899'
        cleaned = _sanitize_bambu_error(f'Failed Authorization: Bearer {tok} with {tok}', token=tok)
        self.assertNotIn(tok, cleaned)

    def test_05_isometric_3mf_piece_renders_cover_ssrf_and_cloud_task_sync(self):
        """Pic 6: Per-piece same-angle isometric .3mf rendering, cover SSRF guard & Cloud task + part splitting."""
        import time
        from PIL import Image as _PilImage

        owner_env = self._as(self.owner_a, self.company_a)
        Parser = owner_env['alter3d.bambu.file.parser']
        Adapter = owner_env['alter3d.bambu.adapter']

        # Build a valid 4-piece .3mf with Metadata/model_settings.config + Metadata/plate_1.png
        plate_buf = io.BytesIO()
        _PilImage.new('RGB', (120, 120), (35, 85, 190)).save(plate_buf, format='PNG')
        plate_png = plate_buf.getvalue()

        piece_names = ['Z3_Y3_X1.stl', 'Z1_Y1_X1.stl', 'Z3_Y4_X1.stl', 'Z3_Y1_X1.stl']
        objs_xml = []
        build_xml = []
        settings_objs = []
        for idx, pname in enumerate(piece_names, 1):
            w = 15.0 + idx * 5.0
            h = 10.0 + idx * 4.0
            objs_xml.append(f"""
    <object id="{idx}" type="model" name="{pname}">
      <mesh>
        <vertices>
          <vertex x="0" y="0" z="0"/><vertex x="{w}" y="0" z="0"/>
          <vertex x="{w}" y="{w}" z="0"/><vertex x="0" y="{w}" z="0"/>
          <vertex x="0" y="0" z="{h}"/><vertex x="{w}" y="0" z="{h}"/>
          <vertex x="{w}" y="{w}" z="{h}"/><vertex x="0" y="{w}" z="{h}"/>
        </vertices>
        <triangles>
          <triangle v1="0" v2="2" v3="1"/><triangle v1="0" v2="3" v3="2"/>
          <triangle v1="4" v2="5" v3="6"/><triangle v1="4" v2="6" v3="7"/>
          <triangle v1="0" v2="1" v3="5"/><triangle v1="0" v2="5" v3="4"/>
          <triangle v1="1" v2="2" v3="6"/><triangle v1="1" v2="6" v3="5"/>
          <triangle v1="2" v2="3" v3="7"/><triangle v1="2" v2="7" v3="6"/>
          <triangle v1="3" v2="0" v3="4"/><triangle v1="3" v2="4" v3="7"/>
        </triangles>
      </mesh>
    </object>""")
            build_xml.append(f'<item objectid="{idx}" transform="1 0 0 0 1 0 0 0 1 {idx * 30} 10 0"/>')
            settings_objs.append(
                f'<object id="{idx}"><metadata key="name" value="{pname}"/><metadata key="extruder" value="1"/></object>'
            )

        model_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n'
            '  <resources>' + ''.join(objs_xml) + '\n  </resources>\n'
            '  <build>' + ''.join(build_xml) + '</build>\n'
            '</model>'
        ).encode('utf-8')
        settings_xml = ('<?xml version="1.0" encoding="UTF-8"?><config>' + ''.join(settings_objs) + '</config>').encode('utf-8')

        multi_3mf = _make_valid_bambu_3mf(extra_entries=[
            ('3D/3dmodel.model', model_xml),
            ('Metadata/model_settings.config', settings_xml),
            ('Metadata/plate_1.png', plate_png),
        ])

        t0 = time.monotonic()
        parsed = Parser._parse_3mf_bytes(multi_3mf, 'gridfinity_4parts.3mf', extract_piece_renders=True)
        elapsed_ms = (time.monotonic() - t0) * 1000.0
        self.assertTrue(parsed['has_plate_thumbnail'])
        self.assertEqual(base64.b64decode(parsed['plate_thumbnail_b64'])[:8], b'\x89PNG\r\n\x1a\n')
        self.assertEqual(len(parsed['piece_renders']), 4)
        self.assertEqual([r['name'] for r in parsed['piece_renders']], piece_names)
        self.assertLess(elapsed_ms, 2000.0)
        distinct_renders = {r['image_b64'] for r in parsed['piece_renders']}
        self.assertEqual(len(distinct_renders), 4)
        for ren in parsed['piece_renders']:
            raw_png = base64.b64decode(ren['image_b64'])
            self.assertEqual(raw_png[:8], b'\x89PNG\r\n\x1a\n')
            im = _PilImage.open(io.BytesIO(raw_png))
            self.assertEqual(im.size, (512, 512))

        # Automatic extraction + manual expand onto Print Job parts (never on mold_master)
        asset_multi = owner_env['alter3d.file.asset'].create({
            'name': 'Gridfinity Plate (4 parts)',
            'company_id': self.company_a.id,
            'res_model': 'alter3d.printer',
            'res_id': self.printer_a1.id,
            'asset_kind': 'cad_3mf',
            'file_format': '3mf',
            'draft_filename': 'gridfinity_4parts.3mf',
            'draft_file_data': base64.b64encode(multi_3mf),
        })
        job = owner_env['alter3d.print.job'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'job_type': 'internal',
            'required_material': 'PETG',
            'part_ids': [Command.create({
                'name': 'Z3_Y3_X1.stl',
                'design_asset_id': asset_multi.id,
                'estimated_grams': 64.5,
                'estimated_hours': 2.0,
            })],
        })
        self.assertTrue(job.image_1920)
        self.assertTrue(job.part_ids[0].image_1920)
        job.action_extract_3mf_piece_previews()
        self.assertEqual(len(job.part_ids), 4)
        self.assertTrue(all(bool(p.image_1920) and bool(p.image_128) for p in job.part_ids))

        # SSRF & test_enable guard on Bambu Cloud cover downloads
        self.assertTrue(Adapter._is_allowed_cover_url('https://public-cdn.bambulab.com/tasks/plate_1.png'))
        self.assertTrue(Adapter._is_allowed_cover_url('https://bbl-storage-us.s3.us-east-1.amazonaws.com/plate.png?X-Amz-Signature=abc'))
        self.assertFalse(Adapter._is_allowed_cover_url('http://public-cdn.bambulab.com/plate.png'))
        self.assertFalse(Adapter._is_allowed_cover_url('https://169.254.169.254/latest/meta-data/'))
        self.assertFalse(Adapter._is_allowed_cover_url('https://evil.example.com/plate.png'))
        self.assertEqual(Adapter._download_bambu_cover_bytes('https://public-cdn.bambulab.com/tasks/plate_1.png'), '')

        # Cloud task sync splits + separated titles idempotently & exposes active_job_thumbnail on printer
        prt = owner_env['alter3d.printer'].with_company(self.company_a.id).create({
            'name': 'P1S Cover Sync',
            'company_id': self.company_a.id,
            'printer_model': 'bambu_p1s_ams',
            'bambu_device_serial': '01P00A000009999',
            'bambu_connection_mode': 'bambu_cloud_handy',
            'bambu_live_io_enabled': True,
        })
        printer_views = owner_env['alter3d.printer'].get_views([(False, 'kanban'), (False, 'form')])['views']
        self.assertIn('printer_photo_128', printer_views['kanban']['arch'])
        self.assertNotIn('active_job_thumbnail_128', printer_views['kanban']['arch'])
        self.assertIn('active_job_thumbnail_128', printer_views['form']['arch'])
        self.assertTrue(prt.action_sync_bambu_recent_print_jobs().get('skipped'))

        fake_hits = [
            {
                'id': 987654321,
                'deviceId': '01P00A000009999',
                'title': 'Z3_Y3_X1.stl + Z1_Y1_X1.stl + Z3_Y4_X1.stl + Z3_Y1_X1.stl',
                'weight': 120.0,
                'costTime': 7200,
                'status': 2,
                '_test_cover_b64': base64.b64encode(plate_png).decode('ascii'),
                'amsDetailMapping': [{'ams': 0, 'filamentType': 'PLA', 'sourceColor': '166FFFFF'}],
            },
            {
                'id': 987654322,
                'deviceId': '01P00A000009999',
                'title': 'Single Bracket.stl',
                'weight': 35.0,
                'costTime': 3600,
                'status': 2,
                '_test_cover_b64': base64.b64encode(plate_png).decode('ascii'),
            },
        ]
        res1 = prt._ingest_cloud_recent_tasks(prt, fake_hits, limit=6)
        self.assertEqual(res1['created'], 2)
        synced_multi = owner_env['alter3d.print.job'].search([('bambu_task_id', '=', '987654321')], limit=1)
        self.assertTrue(synced_multi)
        self.assertEqual(len(synced_multi.part_ids), 4)
        self.assertEqual(synced_multi.part_ids.mapped('name'), piece_names)
        self.assertTrue(all(bool(p.image_1920) for p in synced_multi.part_ids))
        # Idempotent re-sync does not create duplicates
        res2 = prt._ingest_cloud_recent_tasks(prt, fake_hits, limit=6)
        self.assertEqual(res2['created'], 0)
        self.assertEqual(res2['updated'], 2)

    def test_06_3mf_nan_streaming_blank_serial_nondraft_preview_and_ssrf_port_dns(self):
        """High #2, Medium #4, Medium #5 & Low #7 regression tests."""
        import socket
        from unittest.mock import patch
        from PIL import Image as _PilImage

        owner_env = self._as(self.owner_a, self.company_a)
        Parser = owner_env['alter3d.bambu.file.parser']
        Adapter = owner_env['alter3d.bambu.adapter']

        plate_buf = io.BytesIO()
        _PilImage.new('RGB', (120, 120), (35, 85, 190)).save(plate_buf, format='PNG')
        plate_png = plate_buf.getvalue()

        # 1. NaN / Inf vertex coordinates in .model are skipped cleanly without Pillow ValueError
        nan_model_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n'
            '  <resources><object id="1" type="model" name="SafeBracket.stl"><mesh><vertices>\n'
            '    <vertex x="0" y="0" z="0"/><vertex x="20" y="0" z="0"/>\n'
            '    <vertex x="20" y="20" z="0"/><vertex x="0" y="20" z="15"/>\n'
            '    <vertex x="NaN" y="Inf" z="-Inf"/>\n'
            '  </vertices><triangles>\n'
            '    <triangle v1="0" v2="1" v3="2"/><triangle v1="0" v2="2" v3="3"/>\n'
            '    <triangle v1="0" v2="1" v3="4"/>\n'
            '  </triangles></mesh></object></resources>\n'
            '  <build><item objectid="1"/></build>\n'
            '</model>'
        ).encode('utf-8')
        nan_3mf = _make_valid_bambu_3mf(extra_entries=[
            ('3D/3dmodel.model', nan_model_xml),
            ('Metadata/plate_1.png', plate_png),
        ])
        parsed_nan = Parser._parse_3mf_bytes(nan_3mf, 'nan_vertex.3mf', extract_piece_renders=True)
        self.assertEqual(len(parsed_nan['piece_renders']), 1)
        self.assertEqual(base64.b64decode(parsed_nan['piece_renders'][0]['image_b64'])[:8], b'\x89PNG\r\n\x1a\n')

        # 2. Large (>4 MB) .model fallback produces plate-cover piece_renders instead of silently returning []
        big_parts = [b'<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter"><resources><object id="1"><mesh><vertices>\n']
        for idx in range(25000):
            big_parts.append(
                f'  <vertex x="{10.0 + ((idx * 17) % 197) * 0.53:.3f}" y="{20.0 + ((idx * 31) % 189) * 0.47:.3f}" z="{((idx * 13) % 120) * 0.71:.3f}"/>\n'.encode('ascii')
            )
        big_parts.append(b'</vertices><triangles>\n')
        for idx in range(70000):
            big_parts.append(f'  <triangle v1="{idx % 24997}" v2="{(idx + 1) % 24998}" v3="{(idx + 2) % 24999}"/>\n'.encode('ascii'))
        big_parts.append(b'</triangles></mesh></object></resources></model>')
        large_model_bytes = b''.join(big_parts)
        self.assertGreater(len(large_model_bytes), 4 * 1024 * 1024)
        large_3mf = _make_valid_bambu_3mf(extra_entries=[
            ('3D/3dmodel.model', large_model_bytes),
            ('Metadata/plate_1.png', plate_png),
        ])
        parsed_large = Parser._parse_3mf_bytes(large_3mf, 'large_fallback.3mf', extract_piece_renders=True)
        self.assertTrue(parsed_large['piece_renders'])
        self.assertEqual(parsed_large['piece_renders'][0]['image_b64'], parsed_large['plate_thumbnail_b64'])

        # 3. Actual-streamed-bytes DOM cap blocks .model members > MAX_3MF_MODEL_DOM_BYTES even when zi.file_size <= 4 MB
        from odoo.addons.alter3d_bambu_iot.models import bambu_file_parser as _bfp
        self.assertEqual(_bfp.MAX_3MF_MODEL_DOM_BYTES, 32 * 1024 * 1024)
        # Build a ~2.2 MB low-compressibility .model (zi.file_size <= 4 MB, ratio < 20x) and cap DOM at 1 MB
        rng_xml_lines = [
            f'  <vertex x="{(idx * 97) % 991}.{(idx * 31) % 899}" y="{(idx * 53) % 977}.{(idx * 17) % 887}" z="{(idx * 41) % 941}.{(idx * 13) % 863}"/>\n'
            for idx in range(32000)
        ]
        mid_model = (
            b'<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter"><resources><object id="1"><mesh><vertices>\n'
            + ''.join(rng_xml_lines).encode('ascii')
            + b'</vertices><triangles/></mesh></object></resources></model>'
        )
        mid_3mf = _make_valid_bambu_3mf(extra_entries=[('3D/3dmodel.model', mid_model)])
        with patch.object(_bfp, 'MAX_3MF_MODEL_DOM_BYTES', 1 * 1024 * 1024):
            with self.assertRaises(ValidationError):
                Parser._parse_3mf_bytes(mid_3mf, 'dom_cap.3mf', extract_piece_renders=False)

        # 4. Blank bambu_device_serial skips task ingestion immediately
        prt_blank = owner_env['alter3d.printer'].with_company(self.company_a.id).create({
            'name': 'Blank Serial Printer',
            'company_id': self.company_a.id,
            'printer_model': 'bambu_p1s_ams',
            'bambu_device_serial': '',
            'bambu_connection_mode': 'bambu_cloud_handy',
            'bambu_live_io_enabled': True,
        })
        blank_res = prt_blank._ingest_cloud_recent_tasks(prt_blank, [{
            'id': 555000111,
            'deviceId': 'OTHER-SERIAL',
            'title': 'Should Not Ingest',
        }], limit=6)
        self.assertTrue(blank_res.get('skipped'))
        self.assertEqual(blank_res.get('reason'), 'missing_device_serial')
        self.assertFalse(owner_env['alter3d.print.job'].search([('bambu_task_id', '=', '555000111')]))

        # 5. Non-draft print.job missing cover backfill uses _write_guarded safely, while part preview overwrite is blocked
        asset = owner_env['alter3d.file.asset'].create({
            'name': 'Non-Draft Cover Asset',
            'company_id': self.company_a.id,
            'res_model': 'alter3d.printer',
            'res_id': self.printer_a1.id,
            'asset_kind': 'cad_3mf',
            'file_format': '3mf',
            'draft_filename': 'nan_vertex.3mf',
            'draft_file_data': base64.b64encode(nan_3mf),
        })
        job = owner_env['alter3d.print.job'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'job_type': 'internal',
            'required_material': 'PETG',
            'part_ids': [Command.create({
                'name': 'SafeBracket.stl',
                'design_asset_id': asset.id,
                'estimated_grams': 25.0,
                'estimated_hours': 1.0,
            })],
        })
        # Clear job cover while draft, approve job (making it non-draft), then backfill missing cover cleanly!
        job.write({'image_1920': False})
        job.action_approve_design()
        self.assertEqual(job.state, 'design_approved')
        self.assertFalse(job.image_1920)
        job.action_extract_3mf_piece_previews()
        self.assertTrue(job.image_1920)
        # Direct attempt to overwrite existing part preview on approved job must raise AccessError
        with self.assertRaises(AccessError):
            job.part_ids[0]._set_preview_image(base64.b64encode(plate_png).decode('ascii'))

        # 6. Cover URL SSRF port & DNS global IP guard
        self.assertFalse(Adapter._is_allowed_cover_url('https://public-cdn.bambulab.com:8443/plate.png'))
        self.assertFalse(Adapter._is_allowed_cover_url('https://user:pass@public-cdn.bambulab.com/plate.png'))
        with patch('socket.getaddrinfo', return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('169.254.169.254', 443))]):
            self.assertFalse(Adapter._is_allowed_cover_url('https://public-cdn.bambulab.com/plate.png', resolve_dns=True))
        with patch('socket.getaddrinfo', return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('127.0.0.1', 443))]):
            self.assertFalse(Adapter._is_allowed_cover_url('https://public-cdn.bambulab.com/plate.png', resolve_dns=True))
        with patch('socket.getaddrinfo', return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('93.184.216.34', 443))]):
            self.assertTrue(Adapter._is_allowed_cover_url('https://public-cdn.bambulab.com/plate.png', resolve_dns=True))

    def test_07_sec3_m1_and_l3_3mf_dag_budget_cumulative_model_cap_and_test_cover_gate(self):
        """SEC3-M1 & SEC3-L3: Bound 3MF DAG expansion, cumulative .model DOM/size caps, and test_enable cover gate."""
        import time
        from unittest.mock import patch
        from PIL import Image as _PilImage

        owner_env = self._as(self.owner_a, self.company_a)
        Parser = owner_env['alter3d.bambu.file.parser']
        Adapter = owner_env['alter3d.bambu.adapter']

        plate_buf = io.BytesIO()
        _PilImage.new('RGB', (120, 120), (22, 111, 255)).save(plate_buf, format='PNG')
        plate_png = plate_buf.getvalue()

        # 1. SEC3-M1a: 9 objects x 10 components DAG with a 12-triangle leaf (1.2e9 logical triangles)
        #    MUST finish in < 2s using plate-fallback render without blowing memory or CPU.
        objs_xml = []
        # Leaf object 9: 8 vertices, 12 triangles (unit cube)
        objs_xml.append(
            '<object id="9" type="model" name="CubeLeaf"><mesh><vertices>'
            '<vertex x="0" y="0" z="0"/><vertex x="10" y="0" z="0"/>'
            '<vertex x="10" y="10" z="0"/><vertex x="0" y="10" z="0"/>'
            '<vertex x="0" y="0" z="10"/><vertex x="10" y="0" z="10"/>'
            '<vertex x="10" y="10" z="10"/><vertex x="0" y="10" z="10"/>'
            '</vertices><triangles>'
            '<triangle v1="0" v2="1" v3="2"/><triangle v1="0" v2="2" v3="3"/>'
            '<triangle v1="4" v2="5" v3="6"/><triangle v1="4" v2="6" v3="7"/>'
            '<triangle v1="0" v2="1" v3="5"/><triangle v1="0" v2="5" v3="4"/>'
            '<triangle v1="2" v2="3" v3="7"/><triangle v1="2" v2="7" v3="6"/>'
            '<triangle v1="0" v2="3" v3="7"/><triangle v1="0" v2="7" v3="4"/>'
            '<triangle v1="1" v2="2" v3="6"/><triangle v1="1" v2="6" v3="5"/>'
            '</triangles></mesh></object>'
        )
        for oid in range(8, 0, -1):
            comps = ''.join(f'<component objectid="{oid + 1}"/>' for _ in range(10))
            objs_xml.append(f'<object id="{oid}" type="model"><components>{comps}</components></object>')
        dag_model_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
            '<resources>' + ''.join(objs_xml) + '</resources>'
            '<build><item objectid="1"/></build>'
            '</model>'
        )
        dag_buf = io.BytesIO()
        with zipfile.ZipFile(dag_buf, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr('3D/3dmodel.model', dag_model_xml.encode('utf-8'))
            zf.writestr('Metadata/plate_1.png', plate_png)
        t0 = time.monotonic()
        dag_res = Parser._parse_3mf_bytes(dag_buf.getvalue(), 'dag_bomb.3mf', extract_piece_renders=True)
        elapsed = time.monotonic() - t0
        self.assertLess(elapsed, 2.0, f'3MF DAG expansion took too long: {elapsed:.2f}s')
        self.assertTrue(dag_res.get('piece_renders'))
        self.assertEqual(dag_res['piece_renders'][0]['image_b64'], base64.b64encode(plate_png).decode('ascii'))

        # 2. SEC3-M1b / SEC4-L3: Seven 30 MB low-ratio (~8.5:1 < 100:1) .model entries (210 MB total > 200 MB cumulative .model cap,
        # < 250 MB total cap, < 50 MB archive cap) must trip ONLY the cumulative .model cap (and pass when cap is raised 10x).
        from odoo.addons.alter3d_bambu_iot.models import bambu_file_parser as bfp_mod
        uniq_3840 = b''.join(hashlib.sha256(f'l3-blk-{i}'.encode()).hexdigest().encode() for i in range(60))
        chunk_33k = uniq_3840 + b' ' * (33000 - len(uniq_3840))
        big_pad = chunk_33k * 950  # ~31.35 MB uncompressed; compresses ~8.5:1 (< 100:1 ratio guard)
        model_30mb = (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<model xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"><resources>'
            b'<!-- ' + big_pad + b' -->'
            b'</resources><build/></model>'
        )
        seven_buf = io.BytesIO()
        with zipfile.ZipFile(seven_buf, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
            for idx in range(7):
                zf.writestr(f'3D/Objects/part_{idx}.model', model_30mb)
        seven_bytes = seven_buf.getvalue()
        with self.assertRaisesRegex(ValidationError, r'cumulative 3MF \.model payload'):
            Parser._parse_3mf_bytes(seven_bytes, 'seven_30mb_models.3mf', extract_piece_renders=True)
        with mock.patch.object(bfp_mod, 'MAX_3MF_MODEL_UNCOMPRESSED_BYTES', bfp_mod.MAX_3MF_MODEL_UNCOMPRESSED_BYTES * 10):
            lifted_res = Parser._parse_3mf_bytes(seven_bytes, 'seven_30mb_models.3mf', extract_piece_renders=False)
            self.assertEqual(lifted_res['file_format'], '3mf')

        # 3. SEC3-M1c / SEC4-L3: Ten 3.6 MB ZIP_STORED (1:1 ratio) DOM .model entries (36 MB total > 32 MB cumulative DOM cap,
        # < 50 MB archive cap) must trip ONLY the cumulative DOM cap (and pass when DOM cap is raised 10x).
        dom_pad = b' ' * 3_600_000
        model_3_6mb = (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<model xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"><resources>'
            b'<!-- ' + dom_pad + b' -->'
            b'</resources><build/></model>'
        )
        dom_buf = io.BytesIO()
        with zipfile.ZipFile(dom_buf, 'w', compression=zipfile.ZIP_STORED) as zf:
            for idx in range(10):
                zf.writestr(f'3D/Objects/dom_{idx}.model', model_3_6mb)
        dom_bytes = dom_buf.getvalue()
        with self.assertRaisesRegex(ValidationError, r'cumulative 3MF XML/model DOM payload'):
            Parser._parse_3mf_bytes(dom_bytes, 'ten_dom_models.3mf', extract_piece_renders=True)
        with mock.patch.object(bfp_mod, 'MAX_3MF_MODEL_DOM_BYTES', bfp_mod.MAX_3MF_MODEL_DOM_BYTES * 10):
            dom_lifted = Parser._parse_3mf_bytes(dom_bytes, 'ten_dom_models.3mf', extract_piece_renders=False)
            self.assertEqual(dom_lifted['file_format'], '3mf')

        # 3b. SEC4-M1: Nested <object> DoS (20,040 nested objects + 120,000 vertex leaves, ZIP_STORED so ratio=1:1)
        # must stay O(nodes) < 2s and return the plate fallback via both direct parser and file-vault action_parse_3mf_stl().
        batch_open = ''.join(f'<object id="{i}">' for i in range(1, 501))
        batch_close = '</object>' * 500
        nested_20k = ''.join(
            f'<object id="b{b}">' + batch_open.replace('id="', f'id="b{b}_') + '<vertex x="1" y="2" z="3"/>' * 3000 + batch_close + '</object>'
            for b in range(40)
        )  # 40 * 501 = 20,040 nested objects + 120,000 vertex leaves (~3.55 MB < 4 MB DOM threshold)
        nested_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
            '<resources>' + nested_20k + '</resources>'
            '<build><item objectid="b0"/></build>'
            '</model>'
        )
        nested_buf = io.BytesIO()
        with zipfile.ZipFile(nested_buf, 'w', compression=zipfile.ZIP_STORED) as zf:
            zf.writestr('3D/3dmodel.model', nested_xml.encode('utf-8'))
            zf.writestr('Metadata/plate_1.png', plate_png)
        nested_bytes = nested_buf.getvalue()
        t_n0 = time.monotonic()
        nested_res = Parser._parse_3mf_bytes(nested_bytes, 'nested_20k_objects.3mf', extract_piece_renders=True)
        nested_elapsed = time.monotonic() - t_n0
        self.assertLess(nested_elapsed, 2.0, f'SEC4-M1 nested 20k objects took too long: {nested_elapsed:.2f}s')
        self.assertTrue(nested_res.get('piece_renders'))
        self.assertEqual(nested_res['piece_renders'][0]['image_b64'], base64.b64encode(plate_png).decode('ascii'))

        # Verify file-vault entry point action_parse_3mf_stl() stays fast and safe on the same nested .3mf
        vault_asset = owner_env['alter3d.file.asset'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'name': 'SEC4-M1 Nested 3MF Asset',
            'res_model': 'res.company',
            'res_id': self.company_a.id,
            'asset_kind': 'cad_3mf',
            'file_format': '3mf',
            'draft_filename': 'nested_20k_objects.3mf',
            'draft_file_data': base64.b64encode(nested_bytes),
        })
        t_v0 = time.monotonic()
        imp_nested = vault_asset.action_parse_3mf_stl()
        self.assertLess(time.monotonic() - t_v0, 2.0, 'Vault action_parse_3mf_stl exceeded 2s on nested 3MF')
        self.assertTrue(imp_nested.exists())

        # 3c. Nit 3: MAX_3MF_RAW_PRIMITIVES (350,000) is strictly below MAX_3MF_MODEL_ELEM_VISITS (500,000) and triggers cleanly
        from odoo.addons.alter3d_bambu_iot.models.bambu_file_parser import (
            MAX_3MF_MODEL_ELEM_VISITS,
            MAX_3MF_RAW_PRIMITIVES,
        )
        self.assertLess(MAX_3MF_RAW_PRIMITIVES, MAX_3MF_MODEL_ELEM_VISITS)
        flat_verts_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
            '<resources><object id="1"><mesh><vertices>'
            + '<vertex/>' * (MAX_3MF_RAW_PRIMITIVES + 5)
            + '</vertices><triangles/></mesh></object></resources>'
            '<build><item objectid="1"/></build></model>'
        )
        prim_buf = io.BytesIO()
        with zipfile.ZipFile(prim_buf, 'w', compression=zipfile.ZIP_STORED) as zf:
            zf.writestr('3D/3dmodel.model', flat_verts_xml.encode('utf-8'))
            zf.writestr('Metadata/plate_1.png', plate_png)
        prim_res = Parser._parse_3mf_bytes(prim_buf.getvalue(), 'raw_prims_cap.3mf', extract_piece_renders=True)
        self.assertTrue(prim_res.get('piece_renders'))
        self.assertEqual(prim_res['piece_renders'][0]['image_b64'], base64.b64encode(plate_png).decode('ascii'))

        # 4. SEC3-L3: _test_cover_b64 is strictly ignored when test_enable is False, and rejects non-PNG/JPEG bytes
        self.assertEqual(Adapter._validate_bambu_cover_b64(base64.b64encode(b'<svg onload=1/>').decode('ascii')), '')
        self.assertTrue(bool(Adapter._validate_bambu_cover_b64(base64.b64encode(plate_png).decode('ascii'))))
        prt = owner_env['alter3d.printer'].with_company(self.company_a.id).create({
            'name': 'P1S L3 Cover Gate',
            'company_id': self.company_a.id,
            'printer_model': 'bambu_p1s_ams',
            'bambu_device_serial': '01P00A000009998',
            'bambu_connection_mode': 'bambu_cloud_handy',
            'bambu_live_io_enabled': True,
        })
        plate_b64 = base64.b64encode(plate_png).decode('ascii')
        fake_prod_hit = [{
            'id': 987654999,
            'deviceId': '01P00A000009998',
            'title': 'Prod Test Cover Gate.stl',
            'weight': 20.0,
            'costTime': 1800,
            'status': 2,
            '_test_cover_b64': plate_b64,
        }]
        real_get = odoo.tools.config.get

        def _fake_config_get(key, default=None):
            if key == 'test_enable':
                return False
            return real_get(key, default)

        with patch.object(odoo.tools.config, 'get', side_effect=_fake_config_get), patch.object(
            type(Adapter), '_validate_bambu_cover_b64', wraps=Adapter._validate_bambu_cover_b64
        ) as spy_cover_val:
            prt._ingest_cloud_recent_tasks(prt, fake_prod_hit, limit=2)
        self.assertEqual(spy_cover_val.call_count, 0)
        prod_job = owner_env['alter3d.print.job'].search([('bambu_task_id', '=', '987654999')], limit=1)
        self.assertTrue(prod_job)
        self.assertNotEqual(prod_job.image_1920, plate_b64.encode('ascii'))

    def test_08_sync_telemetry_rbac_before_cloud_prefetch_and_postcommit_cover_cache(self):
        """Sync telemetry enforces RBAC/company scope before Bambu Cloud prefetch and caches covers post-commit only."""
        from odoo.addons.alter3d_bambu_iot.models.bambu_fleet_iot import (
            _LAST_COVER_URL_BY_PRINTER,
            _LAST_COVER_URL_LOCK,
        )

        owner_env = self._as(self.owner_a, self.company_a)
        sales_env = self._as(self.sales_a, self.company_a)
        owner_b_env = self._as(self.owner_b, self.company_b)
        Adapter = self.env['alter3d.bambu.adapter']
        PrinterModel = self.env['alter3d.printer']

        prt1 = owner_env['alter3d.printer'].with_company(self.company_a.id).create({
            'name': 'P1S RBAC Prefetch Gate 1',
            'company_id': self.company_a.id,
            'printer_model': 'bambu_p1s_ams',
            'bambu_device_serial': '01P00A000009991',
            'bambu_connection_mode': 'bambu_cloud_handy',
            'bambu_live_io_enabled': True,
        })
        prt2 = owner_env['alter3d.printer'].with_company(self.company_a.id).create({
            'name': 'P1S RBAC Prefetch Gate 2',
            'company_id': self.company_a.id,
            'printer_model': 'bambu_a1_ams_lite',
            'bambu_device_serial': '03900A000009992',
            'bambu_connection_mode': 'bambu_cloud_handy',
            'bambu_live_io_enabled': True,
        })

        real_get = odoo.tools.config.get

        def _fake_config_get(key, default=None):
            if key == 'test_enable':
                return False
            return real_get(key, default)

        # 1. Non-workshop role (Sales) and cross-company Owner B must fail RBAC before ANY cloud/token call
        with mock.patch.object(odoo.tools.config, 'get', side_effect=_fake_config_get), \
             mock.patch.object(type(PrinterModel), '_extract_cloud_token_from_printers', side_effect=AssertionError('Token extracted before RBAC')) as spy_tok, \
             mock.patch.object(type(Adapter), '_bambu_cloud_get_json', side_effect=AssertionError('Cloud HTTP called before RBAC')) as spy_http, \
             mock.patch.object(type(Adapter), '_fetch_bambu_cloud_mqtt_reports', side_effect=AssertionError('Cloud MQTT called before RBAC')) as spy_mqtt:
            with self.assertRaises(AccessError):
                sales_env['alter3d.printer'].browse(prt1.id).action_sync_bambu_telemetry_now()
            with self.assertRaises(AccessError):
                owner_b_env['alter3d.printer'].browse(prt1.id).action_sync_bambu_telemetry_now()
            self.assertEqual(spy_tok.call_count, 0)
            self.assertEqual(spy_http.call_count, 0)
            self.assertEqual(spy_mqtt.call_count, 0)

        # 2. Failed batch savepoint must NOT populate _LAST_COVER_URL_BY_PRINTER for prt1; success queues postcommit
        tiny_png = base64.b64encode(
            b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'
            b'\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0'
            b'\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82'
        ).decode('ascii')
        cover_url = 'https://public-cdn.bblmw.com/test/cover_rollback_check.png'
        cache_key = (self.env.cr.dbname, prt1.id)

        def _fake_fetch_payload(adapter_self, printer, prefetched_cloud=None):
            if printer.id == prt2.id:
                raise ValidationError('Simulated printer 2 batch failure')
            return {
                'gcode_state': 'RUNNING',
                'mc_percent': 42,
                'mc_remaining_time': 25,
                'subtask_name': 'Tray_Test.3mf',
                'cover_url': cover_url,
                'online': True,
            }

        try:
            with _LAST_COVER_URL_LOCK:
                _LAST_COVER_URL_BY_PRINTER.pop(cache_key, None)
                _LAST_COVER_URL_BY_PRINTER.pop(prt1.id, None)

            with mock.patch.object(odoo.tools.config, 'get', side_effect=_fake_config_get), \
                 mock.patch.object(type(PrinterModel), '_extract_cloud_token_from_printers', return_value='SYNTHETIC_CLOUD_TOK'), \
                 mock.patch.object(type(Adapter), '_bambu_cloud_get_json', return_value={'devices': []}), \
                 mock.patch.object(type(Adapter), '_fetch_bambu_cloud_mqtt_reports', return_value={}), \
                 mock.patch.object(type(Adapter), '_download_bambu_cover_bytes', return_value=tiny_png), \
                 mock.patch.object(type(Adapter), '_fetch_telemetry_payload', autospec=True, side_effect=_fake_fetch_payload):
                before_postcommit = len(self.env.cr.postcommit._funcs)
                with self.assertRaises(ValidationError):
                    with self.env.cr.savepoint():
                        owner_env['alter3d.printer'].browse([prt1.id, prt2.id]).action_sync_bambu_telemetry_now()
                self.assertEqual(len(self.env.cr.postcommit._funcs), before_postcommit)
                with _LAST_COVER_URL_LOCK:
                    self.assertNotIn(cache_key, _LAST_COVER_URL_BY_PRINTER)
                    self.assertNotIn(prt1.id, _LAST_COVER_URL_BY_PRINTER)

                # Single-printer sync succeeds: still does NOT mutate in-memory cache pre-commit, queues postcommit
                owner_env['alter3d.printer'].browse(prt1.id).action_sync_bambu_telemetry_now()
                self.assertEqual(len(self.env.cr.postcommit._funcs), before_postcommit + 1)
                with _LAST_COVER_URL_LOCK:
                    self.assertNotIn(cache_key, _LAST_COVER_URL_BY_PRINTER)
                commit_cb = self.env.cr.postcommit._funcs[-1]
                commit_cb()
                with _LAST_COVER_URL_LOCK:
                    self.assertEqual(_LAST_COVER_URL_BY_PRINTER.get(cache_key), cover_url)
        finally:
            with _LAST_COVER_URL_LOCK:
                _LAST_COVER_URL_BY_PRINTER.pop(cache_key, None)
                _LAST_COVER_URL_BY_PRINTER.pop(prt1.id, None)

    def test_09_multi_plate_3mf_sums_weights_hours_longest_plate_and_build_cap_200(self):
        """Wave 6A: Multi-plate .3mf sums filament grams & prediction hours across all plates and raises build cap to 200."""
        from odoo.addons.alter3d_bambu_iot.models.bambu_file_parser import MAX_3MF_BUILD_ITEMS

        self.assertEqual(MAX_3MF_BUILD_ITEMS, 200)
        Parser = self.env['alter3d.bambu.file.parser']

        verts = [
            (0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0),
            (0.0, 0.0, 10.0), (10.0, 0.0, 10.0), (10.0, 10.0, 10.0), (0.0, 10.0, 10.0),
        ]
        tris = [
            (0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7),
            (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5),
            (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7),
        ]
        v_xml = ''.join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in verts)
        t_xml = ''.join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in tris)
        items_xml = ''.join('<item objectid="1"/>' for _ in range(12))
        model_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
            '<resources><object id="1" type="model"><mesh>'
            f'<vertices>{v_xml}</vertices><triangles>{t_xml}</triangles>'
            f'</mesh></object></resources><build>{items_xml}</build></model>'
        )
        slice_multi_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<config>'
            '<plate>'
            '<metadata key="index" value="1"/>'
            '<metadata key="plater_name" value="Plateau 1"/>'
            '<metadata key="prediction" value="7200"/>'
            '<metadata key="weight" value="80.5"/>'
            '<filament id="1" type="PLA" color="#166FFF" used_g="80.5"/>'
            '</plate>'
            '<plate>'
            '<metadata key="index" value="2"/>'
            '<metadata key="plater_name" value="Plateau 2"/>'
            '<metadata key="prediction" value="14400"/>'
            '<metadata key="weight" value="120.0"/>'
            '<filament id="1" type="PLA" color="#166FFF" used_g="120.0"/>'
            '</plate>'
            '<plate>'
            '<metadata key="index" value="3"/>'
            '<metadata key="plater_name" value="Plateau 3"/>'
            '<metadata key="prediction" value="3600"/>'
            '<metadata key="weight" value="49.5"/>'
            '<filament id="2" type="PETG" color="#111318" used_g="49.5"/>'
            '</plate>'
            '</config>'
        )
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr('3D/3dmodel.model', model_xml.encode('utf-8'))
            zf.writestr('Metadata/slice_info.config', slice_multi_xml.encode('utf-8'))

        res = Parser._parse_3mf_bytes(buf.getvalue())
        self.assertEqual(res['plate_count'], 3)
        self.assertAlmostEqual(res['estimated_grams'], 250.0, places=2)
        self.assertAlmostEqual(res['estimated_hours'], 7.0, places=2)
        self.assertAlmostEqual(res['longest_plate_hours'], 4.0, places=2)
        self.assertEqual(res['material_hint'], 'PLA, PETG')
        self.assertEqual(res['filament_colors'], ['#166FFF', '#111318'])

        # File vault sync stores pro04_plate_count and pro04_longest_plate_hours
        owner_env = self._as(self.owner_a, self.company_a)
        asset = owner_env['alter3d.file.asset'].with_company(self.company_a.id).create({
            'name': 'MultiPlate_Job.3mf',
            'company_id': self.company_a.id,
            'res_model': 'res.company',
            'res_id': self.company_a.id,
            'asset_kind': 'cad_3mf',
            'file_format': '3mf',
            'draft_file_data': base64.b64encode(buf.getvalue()),
            'draft_filename': 'MultiPlate_Job.3mf',
        })
        self.assertEqual(asset.pro04_plate_count, 3)
        self.assertAlmostEqual(asset.estimated_grams, 250.0, places=2)
        self.assertAlmostEqual(asset.estimated_hours, 7.0, places=2)
        self.assertAlmostEqual(asset.pro04_longest_plate_hours, 4.0, places=2)
