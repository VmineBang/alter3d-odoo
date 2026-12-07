import hashlib

from odoo import Command, api
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged

from odoo.addons.alter3d_security.tests.common_rc import (
    assert_all_write_routes_refused,
    assert_company_validator_reflection,
    assert_no_sentinel_leak,
    assert_refused,
    assert_state_unchanged,
    assert_two_company_isolation,
)


@tagged('post_install', '-at_install')
class TestPhase17OpsHardening(TransactionCase):
    """P17-01..P17-07 & R-24 Threat Model Reflection, Audit Chain Scan, Split Backups & Quarantine."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.company_b = cls.env.ref('alter3d_core.company_alter_candle_synthetic')
        cls.company_c = cls.env['res.company'].create({'name': 'Isolated Third Co P17 (Synthetic)'})

        Users = cls.env['res.users'].with_context(no_reset_password=True)
        grp_owner = cls.env.ref('alter3d_security.group_alter3d_owner')
        grp_manager = cls.env.ref('alter3d_security.group_alter3d_manager')
        grp_sales = cls.env.ref('alter3d_security.group_alter3d_sales')
        grp_operator = cls.env.ref('alter3d_security.group_alter3d_printer_operator')

        cls.owner_dual = Users.create({
            'name': 'P17 Owner Dual',
            'login': 'p17.owner.dual@synthetic.alter3d.local',
            'email': 'p17.owner.dual@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id, cls.company_b.id])],
            'group_ids': [Command.set([grp_owner.id])],
        })
        cls.manager_a = Users.create({
            'name': 'P17 Manager A',
            'login': 'p17.manager.a@synthetic.alter3d.local',
            'email': 'p17.manager.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([grp_manager.id])],
        })
        cls.manager_b = Users.create({
            'name': 'P17 Manager B',
            'login': 'p17.manager.b@synthetic.alter3d.local',
            'email': 'p17.manager.b@synthetic.alter3d.local',
            'company_id': cls.company_b.id,
            'company_ids': [Command.set([cls.company_b.id])],
            'group_ids': [Command.set([grp_manager.id])],
        })
        cls.manager_c = Users.create({
            'name': 'P17 Manager C',
            'login': 'p17.manager.c@synthetic.alter3d.local',
            'email': 'p17.manager.c@synthetic.alter3d.local',
            'company_id': cls.company_c.id,
            'company_ids': [Command.set([cls.company_c.id])],
            'group_ids': [Command.set([grp_manager.id])],
        })
        cls.sales_a = Users.create({
            'name': 'P17 Sales A',
            'login': 'p17.sales.a@synthetic.alter3d.local',
            'email': 'p17.sales.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([grp_sales.id])],
        })
        cls.operator_a = Users.create({
            'name': 'P17 Operator A',
            'login': 'p17.operator.a@synthetic.alter3d.local',
            'email': 'p17.operator.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([grp_operator.id])],
        })

    def _as(self, user, company):
        return api.Environment(self.env.cr, user.id, {'allowed_company_ids': [company.id]})

    def test_01_p17_acl_company_reflection_and_health_scan(self):
        """P17-01 & RC-9: Verify every alter3d.* model passes ACL, mixin & company_id rule reflection."""
        assert_company_validator_reflection(self, self.env)

        owner_env = self._as(self.owner_dual, self.company_a)
        self.assertEqual(
            self.env['ir.config_parameter'].sudo().get_param('auth_signup.invitation_scope'),
            'b2b',
        )
        # Seed verified + encrypted uploaded_verified DB and nightly media backups so RPO is healthy (F3)
        bkp = owner_env['alter3d.backup.run'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'backup_tier': 'online_db_pgdump',
        })
        sample_digest = hashlib.sha256(b'P17_ONLINE_PGDUMP_SAMPLE').hexdigest()
        sample_enc_digest = hashlib.sha256(b'P17_ONLINE_PGDUMP_SAMPLE_ENC').hexdigest()
        bkp.action_record_verified_backup(
            artifact_filename='alter3d_dev_online_20261124T183000Z.dump',
            artifact_size_bytes=524288,
            sha256_checksum=sample_digest,
            duration_sec=1.45,
            http_probes_total=6,
            http_probes_200=6,
            offsite_status='uploaded_verified',
            offsite_encrypted=True,
            offsite_sha256=sample_enc_digest,
        )
        self.assertEqual(bkp.state, 'completed')
        self.assertTrue(bkp.zero_downtime_verified)

        media_bkp = owner_env['alter3d.backup.run'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'backup_tier': 'nightly_media_2am',
        })
        media_digest = hashlib.sha256(b'P17_NIGHTLY_MEDIA_SAMPLE').hexdigest()
        media_enc_digest = hashlib.sha256(b'P17_NIGHTLY_MEDIA_SAMPLE_ENC').hexdigest()
        media_bkp.action_record_verified_backup(
            artifact_filename='alter3d_dev_media_2am_20261124T020000Z.tar.gz',
            artifact_size_bytes=2097152,
            sha256_checksum=media_digest,
            duration_sec=3.10,
            http_probes_total=4,
            http_probes_200=4,
            offsite_status='uploaded_verified',
            offsite_encrypted=True,
            offsite_sha256=media_enc_digest,
        )
        self.assertEqual(media_bkp.state, 'completed')

        # Ensure queues have 0 failed/unknown items on company_a before scan
        self.env['alter3d.job.queue'].sudo().search([
            ('company_id', '=', self.company_a.id),
            ('state', '=', 'failed'),
        ]).write({'state': 'done'})

        hc = owner_env['alter3d.system.health.check'].run_quick_company_health_check(self.company_a)
        self.assertEqual(hc.state, 'completed')
        self.assertTrue(hc.audit_chain_ok)
        self.assertGreater(hc.audit_entries_verified, 0)
        self.assertGreaterEqual(hc.companies_verified_count, 2)
        self.assertTrue(hc.acl_scan_ok, f'Unguarded models found: {hc.finding_ids.mapped("message")}')
        self.assertEqual(hc.unguarded_models_count, 0)
        self.assertGreaterEqual(hc.models_scanned_count, 25)
        self.assertEqual(hc.backup_rpo_status, 'healthy')
        self.assertEqual(hc.latest_db_backup_id, bkp)
        self.assertEqual(hc.latest_media_backup_id, media_bkp)
        self.assertTrue(hc.queue_health_ok)
        self.assertEqual(hc.overall_status, 'healthy')

    def test_02_p17_audit_tamper_detection_and_forged_token_refusal(self):
        """P17-01 & RC-2: Prove tampered SHA-256 audit row triggers critical health alert & forged writes fail."""
        owner_env = self._as(self.owner_dual, self.company_a)
        self.env['alter3d.audit.log'].log_event(
            company=self.company_a,
            event_code='P17_TAMPER_PROBE',
            summary='Audit entry prior to tamper simulation',
            actor_user=self.owner_dual,
        )

        # Forged state/result writes over ORM/RPC must fail (RC-2)
        hc_draft = owner_env['alter3d.system.health.check'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
        })
        assert_refused(self, hc_draft.write, {'overall_status': 'healthy'})
        assert_refused(self, hc_draft.write, {'audit_chain_ok': True})
        assert_refused(self, hc_draft._write_health_guarded, {'overall_status': 'healthy'}, _token='forged')
        assert_refused(
            self,
            owner_env['alter3d.system.health.finding'].create,
            [{'health_check_id': hc_draft.id, 'category': 'audit_chain', 'severity': 'info', 'code': 'FAKE', 'message': 'x'}],
        )

        # Simulate raw SQL tamper inside a rolled-back savepoint and prove health scan catches it
        with self.env.cr.savepoint():
            last_entry = self.env['alter3d.audit.log'].sudo().search(
                [('company_id', '=', self.company_a.id)], order='seq_num desc', limit=1
            )
            self.env.cr.execute(
                'UPDATE alter3d_audit_log SET summary = %s WHERE id = %s',
                ('TAMPERED_BY_RAW_SQL', last_entry.id),
            )
            self.env['alter3d.audit.log'].invalidate_model(['summary'])

            hc_tampered = owner_env['alter3d.system.health.check'].run_quick_company_health_check(self.company_a)
            self.assertFalse(hc_tampered.audit_chain_ok)
            self.assertEqual(hc_tampered.overall_status, 'critical')
            crit_codes = hc_tampered.finding_ids.filtered(lambda f: f.severity == 'critical').mapped('code')
            self.assertIn('AUDIT_CHAIN_TAMPER_OR_GAP', crit_codes)

    def test_03_r24_split_backup_guards_and_post_restore_quarantine(self):
        """R-24, P17-02 & P17-05: Split backup path sanitization, RC-4 leak guard, and post-restore quarantine."""
        owner_env = self._as(self.owner_dual, self.company_a)
        bkp = owner_env['alter3d.backup.run'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'backup_tier': 'nightly_media_2am',
        })
        self.assertEqual(bkp.rpo_target_minutes, 1440)

        # Reject path traversal, empty size, or bad SHA-256 without mutating state (RC-5)
        assert_state_unchanged(
            self,
            owner_env,
            ['alter3d.backup.run'],
            lambda: bkp.action_record_verified_backup('bad..name.tar.gz', 100, 'a' * 64),
        )
        assert_refused(self, bkp.action_record_verified_backup, 'valid.tar.gz', 0, 'a' * 64)
        assert_refused(self, bkp.action_record_verified_backup, 'valid.tar.gz', 1024, 'not-a-sha256')

        # Valid nightly media archive strips host path prefix cleanly (RC-4)
        media_sha = hashlib.sha256(b'NIGHTLY_MEDIA_TARBALL').hexdigest()
        bkp.action_record_verified_backup(
            artifact_filename='/var/backups/secret_dir/alter3d_media_20261124T020000Z.tar.gz',
            artifact_size_bytes=4096000,
            sha256_checksum=media_sha,
            duration_sec=8.2,
            http_probes_total=4,
            http_probes_200=4,
            verified_restored=True,
            rto_measured_sec=14.6,
        )
        self.assertEqual(bkp.artifact_filename, 'alter3d_media_20261124T020000Z.tar.gz')
        self.assertEqual(bkp.state, 'verified_restored')
        assert_refused(self, bkp.unlink)

        # Ensure active WhatsApp session exists, then apply post-restore quarantine
        wa_sess = self.env['alter3d.whatsapp.session']._get_or_create_company_session(self.company_a)
        bkp.action_apply_post_restore_quarantine()
        self.assertTrue(bkp.post_restore_quarantine_applied)
        wa_sess.invalidate_recordset(['session_state'])
        self.assertEqual(wa_sess.session_state, 'quarantined_post_restore')

        # Release quarantine cleanly via Operational Owner
        wa_sess.with_user(self.owner_dual).with_company(self.company_a.id).action_release_post_restore_quarantine()
        self.assertEqual(wa_sess.session_state, 'connected')

    def test_04_rc1_rc3_rc4_role_refusals_and_two_company_isolation(self):
        """RC-1, RC-3 & RC-4: Sales/Operator refused on Health & Backups; strict Company A vs B isolation."""
        owner_a = self._as(self.owner_dual, self.company_a)
        owner_b = self._as(self.owner_dual, self.company_b)

        hc_a = owner_a['alter3d.system.health.check'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
        })
        hc_b = owner_b['alter3d.system.health.check'].with_company(self.company_b.id).create({
            'company_id': self.company_b.id,
        })

        for unauth_user in (self.sales_a, self.operator_a):
            u_env = self._as(unauth_user, self.company_a)
            assert_all_write_routes_refused(
                self,
                u_env,
                'alter3d.system.health.check',
                create_vals={'company_id': self.company_a.id},
                target_rec=hc_a,
                write_vals={'notes': 'unauth'},
            )
            assert_all_write_routes_refused(
                self,
                u_env,
                'alter3d.backup.run',
                create_vals={'company_id': self.company_a.id, 'backup_tier': 'online_db_pgdump'},
            )
            with self.assertRaises(AccessError):
                u_env['alter3d.system.health.check'].browse(hc_a.id).read(['name'])

        # Manager can run health checks in own company, but CANNOT create/modify backup runs (Owner-only)
        mgr_env = self._as(self.manager_a, self.company_a)
        assert_no_sentinel_leak(
            self,
            mgr_env,
            ['SENTINEL_SECRET_BKP_KEY_99'],
            lambda: mgr_env['alter3d.backup.run'].create({
                'company_id': self.company_a.id,
                'notes': 'SENTINEL_SECRET_BKP_KEY_99',
            }),
        )

        # RC-3 2-company x grant-shape isolation on alter3d.system.health.check
        assert_two_company_isolation(
            self,
            'alter3d.system.health.check',
            hc_a,
            hc_b,
            users_by_grant={
                'only_a': self.manager_a,
                'only_b': self.manager_b,
                'dual': self.owner_dual,
                'no_grant': self.manager_c,
            },
            company_a=self.company_a,
            company_b=self.company_b,
            read_fields=['id', 'name', 'overall_status'],
        )

    def test_05_encrypted_gdrive_offsite_ledger_and_self_profile_avatar_guards(self):
        """Verify AES-256-GCM Google Drive offsite ledger invariants & self-only res.users profile/avatar RPCs."""
        import base64
        import io
        from PIL import Image

        owner_a = self._as(self.owner_dual, self.company_a)
        sales_env = self._as(self.sales_a, self.company_a)
        op_env = self._as(self.operator_a, self.company_a)

        # 1. Google Drive Encrypted Offsite Backup Ledger Invariants
        bkp_gdrive = owner_a['alter3d.backup.run'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'backup_tier': 'online_db_pgdump',
        })
        plain_sha = hashlib.sha256(b'PLAIN_PGDUMP_BYTES').hexdigest()
        enc_sha = hashlib.sha256(b'AES256GCM_ENCRYPTED_BLOB_BYTES').hexdigest()

        # Uploaded offsite without encryption or without .enc SHA-256 MUST fail leaving DB unchanged (RC-5)
        assert_state_unchanged(
            self,
            owner_a,
            ['alter3d.backup.run'],
            lambda: bkp_gdrive.action_record_verified_backup(
                artifact_filename='alter3d_dev_online_20261128T100000Z.dump',
                artifact_size_bytes=262144,
                sha256_checksum=plain_sha,
                offsite_status='uploaded_verified',
                offsite_encrypted=False,
                offsite_sha256=enc_sha,
            ),
        )
        assert_state_unchanged(
            self,
            owner_a,
            ['alter3d.backup.run'],
            lambda: bkp_gdrive.action_record_verified_backup(
                artifact_filename='alter3d_dev_online_20261128T100000Z.dump',
                artifact_size_bytes=262144,
                sha256_checksum=plain_sha,
                offsite_status='uploaded_verified',
                offsite_encrypted=True,
                offsite_sha256='',
            ),
        )
        assert_refused(self, bkp_gdrive.write, {'offsite_status': 'uploaded_verified'})

        bkp_gdrive.action_record_verified_backup(
            artifact_filename='alter3d_dev_online_20261128T100000Z.dump',
            artifact_size_bytes=262144,
            sha256_checksum=plain_sha,
            duration_sec=1.2,
            http_probes_total=5,
            http_probes_200=5,
            offsite_status='uploaded_verified',
            offsite_encrypted=True,
            offsite_sha256=enc_sha,
        )
        self.assertEqual(bkp_gdrive.offsite_status, 'uploaded_verified')
        self.assertTrue(bkp_gdrive.offsite_encrypted)
        self.assertEqual(bkp_gdrive.offsite_sha256, enc_sha)
        self.assertTrue(bkp_gdrive.offsite_verified_at)

        # 2. res.users self-only Profile Name & Photo Uploader (PNG/JPEG/WebP <= 5MB, zero admin escalation)
        groups_before = set(self.sales_a.sudo().group_ids.ids)
        owner_name_before = self.owner_dual.sudo().name

        prof0 = sales_env['res.users'].alter3d_get_my_profile()
        self.assertEqual(prof0['user_id'], self.sales_a.id)
        self.assertEqual(prof0['display_name'], 'P17 Sales A')

        # Clearing photo first removes Odoo's auto-generated default image_1920
        prof_init_clear = sales_env['res.users'].alter3d_update_my_profile(image_base64='')
        self.assertFalse(prof_init_clear['has_custom_image'])

        buf = io.BytesIO()
        Image.new('RGBA', (16, 16), (22, 111, 255, 255)).save(buf, format='PNG')
        valid_png_b64 = 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode('ascii')

        prof1 = sales_env['res.users'].alter3d_update_my_profile(
            display_name='Nadia Ventes',
            image_base64=valid_png_b64,
        )
        self.assertEqual(prof1['display_name'], 'Nadia Ventes')
        self.assertTrue(prof1['has_custom_image'])
        self.assertTrue(prof1['image_data_url'].startswith('data:image/png;base64,'))
        self.assertEqual(self.sales_a.sudo().name, 'Nadia Ventes')
        self.assertEqual(self.owner_dual.sudo().name, owner_name_before)
        self.assertEqual(set(self.sales_a.sudo().group_ids.ids), groups_before)

        # Reject SVG/XML polyglot, invalid bytes, blank name, and >5MB payload
        svg_b64 = base64.b64encode(b'<svg xmlns="http://www.w3.org/2000/svg"></svg>').decode('ascii')
        with self.assertRaises(ValidationError):
            sales_env['res.users'].alter3d_update_my_profile(image_base64=svg_b64)
        with self.assertRaises(ValidationError):
            sales_env['res.users'].alter3d_update_my_profile(display_name='   ')
        oversized_b64 = base64.b64encode(b'\x89PNG\r\n\x1a\n' + (b'0' * (5 * 1024 * 1024 + 64))).decode('ascii')
        with self.assertRaises(ValidationError):
            sales_env['res.users'].alter3d_update_my_profile(image_base64=oversized_b64)

        # Clear photo restores default avatar state cleanly
        prof_cleared = sales_env['res.users'].alter3d_update_my_profile(image_base64='')
        self.assertFalse(prof_cleared['has_custom_image'])

        # Notifications feed strictly scoped to self.env.user
        notif_res = op_env['res.users'].alter3d_get_my_notifications()
        self.assertIn('unread_count', notif_res)
        self.assertIsInstance(notif_res['items'], list)

    def test_06_alt3dgcm2_crypto_rotation_and_fingerprint_mismatch(self):
        """SEC-M7 & RH-L3: Verify ALT3DGCM2 29B header, ALT3DGCM1 compat, archive key rotation & mismatch refusal."""
        import os
        import struct
        import tempfile
        from cryptography.exceptions import InvalidTag
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        magic_v1 = b'ALT3DGCM1'
        magic_v2 = b'ALT3DGCM2'
        chunk_size = 1024  # small deterministic chunk size to test multi-chunk streaming

        def key_fp(key_bytes):
            return hashlib.sha256(key_bytes).digest()[:8]

        def encrypt_v2(key_bytes, src_bytes, aad_name):
            fp = key_fp(key_bytes)
            nonce_prefix = os.urandom(8)
            header = magic_v2 + fp + nonce_prefix + struct.pack('>I', chunk_size)
            self.assertEqual(len(header), 29)
            aesgcm = AESGCM(key_bytes)
            aad_base = aad_name.encode('utf-8')
            out = bytearray(header)
            total = len(src_bytes)
            idx = 0
            pos = 0
            while True:
                chunk = src_bytes[pos:pos + chunk_size]
                pos += len(chunk)
                is_final = 1 if (pos >= total or len(chunk) < chunk_size) else 0
                nonce = nonce_prefix + struct.pack('>I', idx)
                aad = header + struct.pack('>IB', idx, is_final) + b'|' + aad_base
                ct = aesgcm.encrypt(nonce, chunk, aad)
                out.extend(struct.pack('>IB', len(ct), is_final))
                out.extend(ct)
                idx += 1
                if is_final:
                    break
            return bytes(out), header

        def encrypt_v1(key_bytes, src_bytes, aad_name):
            nonce_prefix = os.urandom(8)
            header = magic_v1 + nonce_prefix + struct.pack('>I', chunk_size)
            self.assertEqual(len(header), 21)
            aesgcm = AESGCM(key_bytes)
            aad = header + struct.pack('>IB', 0, 1) + b'|' + aad_name.encode('utf-8')
            ct = aesgcm.encrypt(nonce_prefix + struct.pack('>I', 0), src_bytes, aad)
            return header + struct.pack('>IB', len(ct), 1) + ct

        def load_key_file(path):
            return bytes.fromhex(open(path, 'r', encoding='ascii').read().strip())

        def decrypt_stream(primary_key_path, blob, aad_name, key_archive_dir=''):
            primary_key = load_key_file(primary_key_path)
            if blob[:9] == magic_v2:
                header = blob[:29]
                expected_fp = header[9:17]
                nonce_prefix = header[17:25]
                hdr_chunk_size = struct.unpack('>I', header[25:29])[0]
                if key_fp(primary_key) == expected_fp:
                    active_key = primary_key
                else:
                    active_key = None
                    if key_archive_dir and os.path.isdir(key_archive_dir):
                        for fn in sorted(os.listdir(key_archive_dir)):
                            if fn.endswith('.key'):
                                cand = load_key_file(os.path.join(key_archive_dir, fn))
                                if key_fp(cand) == expected_fp:
                                    active_key = cand
                                    break
                    if active_key is None:
                        raise ValueError(
                            f'Key fingerprint mismatch: expected {expected_fp.hex()}, got {key_fp(primary_key).hex()}'
                        )
                offset = 29
            elif blob[:9] == magic_v1:
                header = blob[:21]
                nonce_prefix = header[9:17]
                hdr_chunk_size = struct.unpack('>I', header[17:21])[0]
                active_key = primary_key
                offset = 21
            else:
                raise ValueError('Invalid backup magic header')

            aesgcm = AESGCM(active_key)
            aad_base = aad_name.encode('utf-8')
            plain = bytearray()
            idx = 0
            while offset < len(blob):
                ct_len, is_final = struct.unpack('>IB', blob[offset:offset + 5])
                self.assertLessEqual(ct_len, hdr_chunk_size + 1024)
                offset += 5
                ct = blob[offset:offset + ct_len]
                offset += ct_len
                nonce = nonce_prefix + struct.pack('>I', idx)
                aad = header + struct.pack('>IB', idx, is_final) + b'|' + aad_base
                plain.extend(aesgcm.decrypt(nonce, ct, aad))
                idx += 1
                if is_final == 1:
                    break
            return bytes(plain)

        with tempfile.TemporaryDirectory() as tmpdir:
            key_old = os.urandom(32)
            key_new = os.urandom(32)
            old_fp_hex = key_fp(key_old).hex()

            active_key_file = os.path.join(tmpdir, 'gdrive_backup.key')
            archive_dir = os.path.join(tmpdir, 'key_archive')
            os.makedirs(archive_dir, exist_ok=True)
            archived_key_file = os.path.join(archive_dir, f'gdrive_backup_{old_fp_hex}_20261128T150000Z.key')

            # Encrypt multi-chunk payload with old key (ALT3DGCM2) and legacy ALT3DGCM1
            with open(active_key_file, 'w', encoding='ascii') as fh:
                fh.write(key_old.hex() + '\n')

            payload = b'ALTER3D_BACKUP_PAYLOAD_' * 150
            aad_name = 'alter3d_dev_online_20261128T150000Z.dump'
            blob_v2, hdr_v2 = encrypt_v2(key_old, payload, aad_name)
            self.assertEqual(hdr_v2[:9], b'ALT3DGCM2')
            self.assertEqual(hdr_v2[9:17], key_fp(key_old))
            self.assertEqual(decrypt_stream(active_key_file, blob_v2, aad_name), payload)

            blob_v1 = encrypt_v1(key_old, b'LEGACY_V1_PAYLOAD', 'legacy.dump')
            self.assertEqual(decrypt_stream(active_key_file, blob_v1, 'legacy.dump'), b'LEGACY_V1_PAYLOAD')

            # Rotate key: archive old key, write new key
            with open(archived_key_file, 'w', encoding='ascii') as fh:
                fh.write(key_old.hex() + '\n')
            with open(active_key_file, 'w', encoding='ascii') as fh:
                fh.write(key_new.hex() + '\n')

            # Wrong key WITHOUT KeyArchiveDir must fail with explicit Key fingerprint mismatch
            with self.assertRaisesRegex(ValueError, 'Key fingerprint mismatch'):
                decrypt_stream(active_key_file, blob_v2, aad_name, key_archive_dir='')

            # Passing KeyArchiveDir resolves archived key by fingerprint and decrypts cleanly
            self.assertEqual(decrypt_stream(active_key_file, blob_v2, aad_name, key_archive_dir=archive_dir), payload)

            # Tampering with a byte in the 29-byte header (AAD-bound) must fail AEAD verification
            tampered_blob = bytearray(blob_v2)
            tampered_blob[20] ^= 0x01
            with self.assertRaises(InvalidTag):
                decrypt_stream(active_key_file, bytes(tampered_blob), aad_name, key_archive_dir=archive_dir)

    def test_07_f3_backup_health_watchdog_negative_cases_and_cron(self):
        """F3 & Bug 5: Health check rejects local_only, failed, or missing nightly media backups; hourly cron logs alerts."""
        cron = self.env.ref('alter3d_ops_hardening.ir_cron_alter3d_backup_health_watchdog')
        self.assertTrue(cron.active)
        self.assertEqual(cron.interval_number, 1)
        self.assertEqual(cron.interval_type, 'hours')

        owner_c = self._as(self.owner_dual, self.company_a)
        # Isolate backup RPO scenarios cleanly on a dedicated company granted to owner_dual
        co_rpo = self.env['res.company'].create({'name': 'P17 RPO Test Co (Synthetic)'})
        self.owner_dual.sudo().write({'company_ids': [Command.link(co_rpo.id)]})
        env_rpo = self._as(self.owner_dual, co_rpo)
        Health = env_rpo['alter3d.system.health.check']
        Backup = env_rpo['alter3d.backup.run'].with_company(co_rpo.id)

        sha_plain = hashlib.sha256(b'F3_PLAIN').hexdigest()
        sha_enc = hashlib.sha256(b'F3_ENC').hexdigest()

        # 1. Verified encrypted online_db_pgdump alone WITHOUT nightly_media_2am MUST NOT be healthy
        db_ok = Backup.create({'company_id': co_rpo.id, 'backup_tier': 'online_db_pgdump'})
        db_ok.action_record_verified_backup(
            artifact_filename='alter3d_rpo_online_1.dump',
            artifact_size_bytes=102400,
            sha256_checksum=sha_plain,
            http_probes_total=3,
            http_probes_200=3,
            offsite_status='uploaded_verified',
            offsite_encrypted=True,
            offsite_sha256=sha_enc,
        )
        hc_missing_media = Health.run_quick_company_health_check(co_rpo)
        self.assertEqual(hc_missing_media.backup_rpo_status, 'warning_missing_recent')
        self.assertNotEqual(hc_missing_media.overall_status, 'healthy')
        self.assertIn('BACKUP_MEDIA_NONE_RECORDED', hc_missing_media.finding_ids.mapped('code'))

        # 2. Seed local_only nightly_media_2am -> still NOT healthy
        media_local = Backup.create({'company_id': co_rpo.id, 'backup_tier': 'nightly_media_2am'})
        media_local.action_record_verified_backup(
            artifact_filename='alter3d_rpo_media_2am_local.tar.gz',
            artifact_size_bytes=204800,
            sha256_checksum=sha_plain,
            offsite_status='local_only',
            offsite_encrypted=False,
        )
        with self.assertLogs(
            'odoo.addons.alter3d_ops_hardening.models.system_health_check', level='WARNING'
        ) as warn_cm:
            hc_local_media = Health.cron_run_hourly_backup_health_watchdog(co_rpo)
        self.assertEqual(len(hc_local_media), 1)
        self.assertEqual(hc_local_media.backup_rpo_status, 'warning_missing_recent')
        self.assertNotEqual(hc_local_media.overall_status, 'healthy')
        self.assertIn('BACKUP_MEDIA_OFFSITE_UNVERIFIED', hc_local_media.finding_ids.mapped('code'))
        self.assertTrue(any('BACKUP_MEDIA_OFFSITE_UNVERIFIED' in m for m in warn_cm.output))

        # 3. Seed verified encrypted nightly_media_2am -> both tiers uploaded_verified -> healthy!
        media_ok = Backup.create({'company_id': co_rpo.id, 'backup_tier': 'nightly_media_2am'})
        media_ok.action_record_verified_backup(
            artifact_filename='alter3d_rpo_media_2am_ok.tar.gz',
            artifact_size_bytes=204800,
            sha256_checksum=sha_plain,
            offsite_status='uploaded_verified',
            offsite_encrypted=True,
            offsite_sha256=sha_enc,
        )
        hc_both_ok = Health.cron_run_hourly_backup_health_watchdog(co_rpo)
        self.assertEqual(hc_both_ok.backup_rpo_status, 'healthy')
        self.assertEqual(hc_both_ok.overall_status, 'healthy')

        # 4. Newer local_only DB backup supersedes earlier uploaded_verified DB backup -> warning
        db_local = Backup.create({'company_id': co_rpo.id, 'backup_tier': 'online_db_pgdump'})
        db_local.action_record_verified_backup(
            artifact_filename='alter3d_rpo_online_local.dump',
            artifact_size_bytes=102400,
            sha256_checksum=sha_plain,
            offsite_status='local_only',
            offsite_encrypted=False,
        )
        hc_local_db = Health.run_quick_company_health_check(co_rpo)
        self.assertEqual(hc_local_db.backup_rpo_status, 'warning_missing_recent')
        self.assertNotEqual(hc_local_db.overall_status, 'healthy')
        self.assertIn('BACKUP_DB_OFFSITE_UNVERIFIED', hc_local_db.finding_ids.mapped('code'))

        # 5. Newer failed DB backup run -> breach + ERROR logged by cron watchdog
        db_failed = Backup.create({'company_id': co_rpo.id, 'backup_tier': 'online_db_pgdump'})
        db_failed.action_mark_failed('Simulated rclone off-site upload failure')
        with self.assertLogs(
            'odoo.addons.alter3d_ops_hardening.models.system_health_check', level='ERROR'
        ) as err_cm:
            hc_failed_db = Health.cron_run_hourly_backup_health_watchdog(co_rpo)
        self.assertEqual(hc_failed_db.backup_rpo_status, 'breach')
        self.assertNotEqual(hc_failed_db.overall_status, 'healthy')
        self.assertIn('BACKUP_DB_FAILED', hc_failed_db.finding_ids.mapped('code'))
        self.assertTrue(any('BACKUP_DB_FAILED' in m for m in err_cm.output))
        self.assertTrue(owner_c)

    def test_08_f4_full_post_restore_quarantine_across_all_outbound_channels(self):
        """F4: Quarantine demotes active + archived couriers, AI providers, voice engines, social, COD pixels & pixel outbox."""
        owner_a = self._as(self.owner_dual, self.company_a)

        # 1. Active live courier + archived paused-but-authorized courier (simulation + live_authorized=True)
        Courier = owner_a['alter3d.courier.account'].with_company(self.company_a.id)
        courier_live = Courier.create({
            'name': 'P17 F4 Live Yalidine',
            'company_id': self.company_a.id,
            'courier_code': 'yalidine',
            'api_id_secret': 'SYNTH-F4-YAL-ID-0001',
            'api_token_secret': 'SYNTH-F4-YAL-TOK-0001',
            'live_authorized': True,
            'transport_mode': 'live',
        })
        courier_archived_auth = Courier.create({
            'name': 'P17 F4 Archived Authorized ZR',
            'company_id': self.company_a.id,
            'courier_code': 'zr_express',
            'api_id_secret': 'SYNTH-F4-ZR-ID-0002',
            'api_token_secret': 'SYNTH-F4-ZR-TOK-0002',
            'live_authorized': True,
            'transport_mode': 'simulation',
            'active': False,
        })

        # 2. Active + archived AI providers
        Provider = owner_a['alter3d.ai.provider'].with_company(self.company_a.id)
        ai_live = Provider.create({
            'name': 'P17 F4 Live Gemini',
            'company_id': self.company_a.id,
            'provider_kind': 'google_gemini',
            'model_name': 'gemini-2.5-flash',
            'endpoint_url': 'https://generativelanguage.googleapis.com/v1beta/models',
            'api_key_secret': 'SYNTH-F4-AI-KEY-0001',
            'live_authorized': True,
            'transport_mode': 'live',
            'is_default': False,
        })
        ai_archived = Provider.create({
            'name': 'P17 F4 Archived AI',
            'company_id': self.company_a.id,
            'provider_kind': 'google_gemini',
            'model_name': 'gemini-2.5-flash',
            'endpoint_url': 'https://generativelanguage.googleapis.com/v1beta/models',
            'api_key_secret': 'SYNTH-F4-AI-KEY-0002',
            'live_authorized': True,
            'transport_mode': 'simulation',
            'is_default': False,
            'active': False,
        })

        # 3. Active + archived Voice engines
        Voice = owner_a['alter3d.ai.voice.engine'].with_company(self.company_a.id)
        voice_live = Voice.create({
            'name': 'P17 F4 Live ElevenLabs',
            'company_id': self.company_a.id,
            'adapter_kind': 'elevenlabs',
            'api_key_secret': 'SYNTH-F4-XI-KEY-0001',
            'live_authorized': True,
            'transport_mode': 'live',
            'is_default': False,
        })
        voice_archived = Voice.create({
            'name': 'P17 F4 Archived Voice',
            'company_id': self.company_a.id,
            'adapter_kind': 'elevenlabs',
            'api_key_secret': 'SYNTH-F4-XI-KEY-0002',
            'live_authorized': True,
            'transport_mode': 'simulation',
            'is_default': False,
            'active': False,
        })

        social_live = social_archived = False
        if 'alter3d.social.account' in self.env:
            Social = owner_a['alter3d.social.account'].with_company(self.company_a.id)
            social_live = Social.create({
                'name': 'P17 F4 Live IG',
                'company_id': self.company_a.id,
                'platform': 'instagram',
                'handle': '@p17_f4_live_ig',
                'access_token_secret': 'SYNTH-F4-IG-TOK-0001',
                'live_authorized': True,
                'transport_mode': 'live',
            })
            social_archived = Social.create({
                'name': 'P17 F4 Archived TG',
                'company_id': self.company_a.id,
                'platform': 'telegram',
                'handle': '@p17_f4_arch_tg',
                'telegram_bot_token_secret': 'SYNTH-F4-TG-TOK-0002',
                'live_authorized': True,
                'transport_mode': 'simulation',
                'active': False,
            })

        funnel_live = funnel_archived = pending_px = False
        if 'alter3d.cod.funnel' in self.env and 'alter3d.pixel.event.outbox' in self.env:
            from odoo.addons.alter3d_landing_cod.models.pixel_event_outbox import _PIXEL_OUTBOX_TOKEN
            hero_tmpl = self.env['product.template'].with_company(self.company_a.id).create({
                'name': 'P17 F4 Hero Piece',
                'company_id': self.company_a.id,
                'list_price': 3000.0,
                'alter3d_min_sale_price_dzd': 1500.0,
                'sale_ok': True,
            })
            Funnel = owner_a['alter3d.cod.funnel'].with_company(self.company_a.id)
            funnel_live = Funnel.create({
                'name': 'P17 F4 Live Funnel',
                'slug': 'p17-f4-live-funnel',
                'company_id': self.company_a.id,
                'headline_fr': 'Support Mural Sur Mesure',
                'headline_ar_darja': 'Support mural 3D',
                'hero_product_id': hero_tmpl.product_variant_id.id,
                'meta_pixel_id': '9911223344',
                'meta_capi_token_secret': 'SYNTH-F4-CAPI-TOK-0001',
                'live_pixel_authorized': True,
                'pixel_transport_mode': 'live',
            })
            funnel_archived = Funnel.create({
                'name': 'P17 F4 Archived Funnel',
                'slug': 'p17-f4-arch-funnel',
                'company_id': self.company_a.id,
                'headline_fr': 'Ancienne Offre',
                'headline_ar_darja': 'Offre archivee',
                'hero_product_id': hero_tmpl.product_variant_id.id,
                'meta_pixel_id': '9911223355',
                'meta_capi_token_secret': 'SYNTH-F4-CAPI-TOK-0002',
                'live_pixel_authorized': True,
                'pixel_transport_mode': 'simulation',
                'active': False,
            })
            pending_px = self.env['alter3d.pixel.event.outbox']._queue_deduplicated_event(
                funnel=funnel_live,
                platform='meta_capi',
                event_name='Purchase',
                event_id='P17-F4-QUEUED-0001',
                pixel_id='9911223344',
                event_value_dzd=3000.0,
                raw_phone='0550123456',
                _token=_PIXEL_OUTBOX_TOKEN,
            )
            self.assertEqual(pending_px.state, 'queued')
            self.assertEqual(pending_px.transport_mode, 'live')

        res = owner_a['alter3d.backup.run'].action_apply_company_post_restore_quarantine(self.company_a)
        self.assertGreaterEqual(res['demoted_live_couriers'], 2)
        self.assertGreaterEqual(res['demoted_ai_providers'], 2)
        self.assertGreaterEqual(res['demoted_voice_engines'], 2)

        for rec in (courier_live, courier_archived_auth, ai_live, ai_archived, voice_live, voice_archived):
            rec_sudo = rec.sudo().with_context(active_test=False)
            rec_sudo.invalidate_recordset(['transport_mode', 'live_authorized'])
            self.assertEqual(rec_sudo.transport_mode, 'simulation')
            self.assertFalse(rec_sudo.live_authorized)

        self.assertEqual(
            self.env['alter3d.courier.account'].sudo().with_context(active_test=False).search_count([
                ('company_id', '=', self.company_a.id),
                '|', ('transport_mode', '=', 'live'), ('live_authorized', '=', True),
            ]),
            0,
        )

        if social_live:
            self.assertGreaterEqual(res['demoted_social_accounts'], 2)
            for srec in (social_live, social_archived):
                s_sudo = srec.sudo().with_context(active_test=False)
                s_sudo.invalidate_recordset(['transport_mode', 'live_authorized'])
                self.assertEqual(s_sudo.transport_mode, 'simulation')
                self.assertFalse(s_sudo.live_authorized)

        if funnel_live:
            self.assertGreaterEqual(res['demoted_cod_funnels'], 2)
            self.assertGreaterEqual(res['quarantined_pixel_outbox'], 1)
            for frec in (funnel_live, funnel_archived):
                f_sudo = frec.sudo().with_context(active_test=False)
                f_sudo.invalidate_recordset(['pixel_transport_mode', 'live_pixel_authorized'])
                self.assertEqual(f_sudo.pixel_transport_mode, 'simulation')
                self.assertFalse(f_sudo.live_pixel_authorized)
            pending_px.invalidate_recordset(['state', 'transport_mode', 'last_error_redacted'])
            self.assertEqual(pending_px.state, 'failed')
            self.assertEqual(pending_px.transport_mode, 'simulation')
            self.assertIn('Quarantined post-restore', pending_px.last_error_redacted or '')

