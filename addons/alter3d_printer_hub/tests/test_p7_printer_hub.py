from datetime import timedelta

from odoo import Command, api, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.service.model import call_kw
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.alter3d_security.tests.common_rc import (
    assert_all_write_routes_refused,
    assert_company_validator_reflection,
    assert_state_unchanged,
    assert_two_company_isolation,
)


@tagged('post_install', '-at_install')
class TestPhase7PrinterHub(TransactionCase):
    """Phase 7 (P7-01..P7-05, Bambu P1S/A1 AMS 4/8 slots, Queue Conflict Locks, Telemetry, INT-02) tests."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.company_b = cls.env.ref('alter3d_core.company_alter_candle_synthetic')
        cls.admin_user = cls.env.ref('base.user_admin')
        cls.settings = cls.env['alter3d.security.settings'].get_settings()

        cls.group_owner = cls.env.ref('alter3d_security.group_alter3d_owner')
        cls.group_sales = cls.env.ref('alter3d_security.group_alter3d_sales')
        cls.group_operator = cls.env.ref('alter3d_security.group_alter3d_printer_operator')
        cls.group_tech = cls.env.ref('alter3d_security.group_alter3d_technician')

        Users = cls.env['res.users']
        cls.owner_a = Users.create({
            'name': 'P7 Owner A',
            'login': 'p7_owner_a',
            'email': 'p7.owner.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_b = Users.create({
            'name': 'P7 Owner B',
            'login': 'p7_owner_b',
            'email': 'p7.owner.b@synthetic.alter3d.local',
            'company_id': cls.company_b.id,
            'company_ids': [Command.set([cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_dual = Users.create({
            'name': 'P7 Owner Dual',
            'login': 'p7_owner_dual',
            'email': 'p7.owner.dual@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id, cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.operator_a = Users.create({
            'name': 'P7 Operator A',
            'login': 'p7_operator_a',
            'email': 'p7.operator.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_operator.id])],
        })
        cls.tech_a = Users.create({
            'name': 'P7 Technician A',
            'login': 'p7_tech_a',
            'email': 'p7.tech.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_tech.id])],
        })
        cls.sales_a = Users.create({
            'name': 'P7 Sales A',
            'login': 'p7_sales_a',
            'email': 'p7.sales.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_sales.id])],
        })

        cls.settings.with_user(cls.admin_user).write({
            'primary_security_admin_user_id': cls.owner_a.id,
        })

        cls.wh_a = cls.env['stock.warehouse'].search([('company_id', '=', cls.company_a.id)], limit=1)
        if not cls.wh_a:
            cls.wh_a = cls.env['stock.warehouse'].create({
                'name': 'P7 WH A',
                'code': 'P7WA',
                'company_id': cls.company_a.id,
                'is_alter3d_main_warehouse': True,
            })
        cls.wh_a.alter3d_ensure_zones()

        uom_gram = cls.env.ref('uom.product_uom_gram')
        cls.pla_prod = cls.env['product.product'].with_company(cls.company_a.id).create({
            'name': 'P7 PLA Spool (g)',
            'type': 'consu',
            'is_storable': True,
            'tracking': 'lot',
            'uom_id': uom_gram.id,
            'company_id': cls.company_a.id,
        })
        cls.petg_prod = cls.env['product.product'].with_company(cls.company_a.id).create({
            'name': 'P7 PETG Spool (g)',
            'type': 'consu',
            'is_storable': True,
            'tracking': 'lot',
            'uom_id': uom_gram.id,
            'company_id': cls.company_a.id,
        })

    def _as_user(self, user, company=None):
        co = company or user.company_id
        return api.Environment(self.env.cr, user.id, {'allowed_company_ids': [co.id]})

    def _make_active_spool(self, owner_env, product, material, grams=500.0):
        lot = owner_env['stock.lot'].with_company(self.company_a.id).create({
            'product_id': product.id,
            'company_id': self.company_a.id,
        })
        seed_req = owner_env['alter3d.stock.request'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'warehouse_id': self.wh_a.id,
            'location_id': self.wh_a.lot_stock_id.id,
            'request_type': 'adjustment',
            'reason': f'Seed {grams}g on {lot.name}',
            'line_ids': [Command.create({
                'product_id': product.id,
                'lot_id': lot.id,
                'counted_qty': grams,
            })],
        })
        seed_req.action_submit()
        seed_req.action_approve_and_post()
        spool = owner_env['alter3d.filament.spool'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'product_id': product.id,
            'lot_id': lot.id,
            'warehouse_id': self.wh_a.id,
            'material_type': material,
            'initial_net_grams': grams,
            'remaining_grams': grams,
        })
        spool.action_activate()
        return spool

    def test_01_fleet_bambu_p1s_a1_ams_slots_and_resale_exclusion(self):
        """P7-01: Bambu P1S + AMS (4->8 slots), A1 + AMS Lite (4 slots), resale stock (N-2), and AMS guards."""
        owner_env = self._as_user(self.owner_a, self.company_a)

        p1s = owner_env['alter3d.printer'].with_company(self.company_a.id).create({
            'name': 'Bambu Lab P1S #1 (Synthetic)',
            'company_id': self.company_a.id,
            'ownership_type': 'owned_fleet',
            'printer_model': 'bambu_p1s_ams',
            'ams_slot_count': '4',
            'installed_nozzle_mm': '0.4',
            'firmware_version': '01.10.00.00',
            'ams_firmware_version': '01.00.06.83',
        })
        a1 = owner_env['alter3d.printer'].with_company(self.company_a.id).create({
            'name': 'Bambu Lab A1 #1 (Synthetic)',
            'company_id': self.company_a.id,
            'ownership_type': 'owned_fleet',
            'printer_model': 'bambu_a1_ams_lite',
            'ams_slot_count': '4',
            'installed_nozzle_mm': '0.4',
            'firmware_version': '01.09.00.00',
            'ams_firmware_version': '00.00.08.15',
        })
        resale_unit = owner_env['alter3d.printer'].with_company(self.company_a.id).create({
            'name': 'Boxed Bambu A1 Mini (For Resale)',
            'company_id': self.company_a.id,
            'ownership_type': 'resale_stock',
            'printer_model': 'bambu_a1_mini',
            'ams_slot_count': '0',
        })

        self.assertEqual(len(p1s.ams_slot_ids), 4)
        self.assertEqual(len(a1.ams_slot_ids), 4)
        self.assertTrue(p1s.equipment_id)
        self.assertEqual(p1s.telemetry_state, 'unknown')  # Unobserved = unknown, never fresh!

        # Upgrade P1S to 8-slot Dual AMS
        p1s.write({'ams_slot_count': '8'})
        self.assertEqual(len(p1s.ams_slot_ids), 8)

        # Load active PLA spool into P1S AMS-A1; refuse loading SAME physical spool into A1 simultaneously!
        spool_pla = self._make_active_spool(owner_env, self.pla_prod, 'PLA', grams=800.0)
        p1s.ams_slot_ids[0].write({'spool_id': spool_pla.id})
        with self.assertRaises(ValidationError):
            a1.ams_slot_ids[0].write({'spool_id': spool_pla.id})

        # Refuse loading a sealed (unactivated) or 0g depleted spool into AMS!
        lot_sealed = owner_env['stock.lot'].create({'product_id': self.pla_prod.id, 'company_id': self.company_a.id})
        sealed_spool = owner_env['alter3d.filament.spool'].create({
            'company_id': self.company_a.id,
            'product_id': self.pla_prod.id,
            'lot_id': lot_sealed.id,
            'warehouse_id': self.wh_a.id,
            'material_type': 'PLA',
            'initial_net_grams': 1000.0,
        })
        with self.assertRaises(ValidationError):
            p1s.ams_slot_ids[1].write({'spool_id': sealed_spool.id})

        # Resale printer cannot be scheduled onto the production queue (N-2)!
        job = owner_env['alter3d.print.job'].create({
            'company_id': self.company_a.id,
            'job_type': 'internal',
            'part_ids': [Command.create({'name': 'Test Cube', 'estimated_grams': 20.0, 'estimated_hours': 0.5})],
        })
        job.action_approve_design()
        job.action_queue()
        with self.assertRaises(ValidationError):
            owner_env['alter3d.printer.queue.slot'].create({
                'company_id': self.company_a.id,
                'printer_id': resale_unit.id,
                'job_id': job.id,
            })

    def test_02_queue_conflict_locks_preflight_operator_actions_and_telemetry(self):
        """P7-02..P7-05 & INT-02: Overlap lock, nozzle/material mismatch, preflight, execution & stale telemetry."""
        owner_env = self._as_user(self.owner_a, self.company_a)
        op_env = self._as_user(self.operator_a, self.company_a)
        tech_env = self._as_user(self.tech_a, self.company_a)
        sales_env = self._as_user(self.sales_a, self.company_a)

        p1s = owner_env['alter3d.printer'].create({
            'name': 'Bambu Lab P1S Queue Test',
            'company_id': self.company_a.id,
            'ownership_type': 'owned_fleet',
            'printer_model': 'bambu_p1s_ams',
            'ams_slot_count': '4',
            'installed_nozzle_mm': '0.4',
            'maintenance_threshold_hours': 10.0,
            'hours_since_maintenance': 8.5,
        })
        spool_pla = self._make_active_spool(owner_env, self.pla_prod, 'PLA', grams=500.0)
        slot_1 = p1s.ams_slot_ids[0]
        slot_1.write({'spool_id': spool_pla.id})

        job1 = owner_env['alter3d.print.job'].create({
            'company_id': self.company_a.id,
            'job_type': 'internal',
            'required_material': 'PLA',
            'required_nozzle_mm': '0.4',
            'part_ids': [Command.create({'name': 'Gear A', 'estimated_grams': 60.0, 'estimated_hours': 2.0})],
        })
        job1.action_approve_design()
        job1.action_queue()

        job2 = owner_env['alter3d.print.job'].create({
            'company_id': self.company_a.id,
            'job_type': 'internal',
            'required_material': 'PLA',
            'required_nozzle_mm': '0.4',
            'part_ids': [Command.create({'name': 'Gear B', 'estimated_grams': 50.0, 'estimated_hours': 2.0})],
        })
        job2.action_approve_design()
        job2.action_queue()

        t0 = fields.Datetime.now() + timedelta(hours=1)
        q1 = op_env['alter3d.printer.queue.slot'].create({
            'company_id': self.company_a.id,
            'printer_id': p1s.id,
            'job_id': job1.id,
            'ams_slot_id': slot_1.id,
            'scheduled_start': t0,
            'scheduled_end': t0 + timedelta(hours=2),
        })

        # 1. Overlapping time window on the SAME printer MUST raise ValidationError leaving DB untouched!
        assert_state_unchanged(
            self,
            op_env,
            ['alter3d.printer.queue.slot'],
            lambda: op_env['alter3d.printer.queue.slot'].create({
                'company_id': self.company_a.id,
                'printer_id': p1s.id,
                'job_id': job2.id,
                'ams_slot_id': slot_1.id,
                'scheduled_start': t0 + timedelta(hours=1),
                'scheduled_end': t0 + timedelta(hours=3),
            }),
        )

        # 2. Nozzle mismatch (0.6mm job on 0.4mm printer) refused!
        with self.assertRaises(ValidationError):
            op_env['alter3d.printer.queue.slot'].create({
                'company_id': self.company_a.id,
                'printer_id': p1s.id,
                'job_id': job2.id,
                'required_nozzle_mm': '0.6',
                'scheduled_start': t0 + timedelta(hours=3),
                'scheduled_end': t0 + timedelta(hours=5),
            })

        # 3. Material mismatch (PETG required against PLA loaded AMS slot) refused!
        with self.assertRaises(ValidationError):
            op_env['alter3d.printer.queue.slot'].create({
                'company_id': self.company_a.id,
                'printer_id': p1s.id,
                'job_id': job2.id,
                'ams_slot_id': slot_1.id,
                'required_material': 'PETG',
                'scheduled_start': t0 + timedelta(hours=3),
                'scheduled_end': t0 + timedelta(hours=5),
            })

        # 4. Non-overlapping valid second slot succeeds
        q2 = op_env['alter3d.printer.queue.slot'].create({
            'company_id': self.company_a.id,
            'printer_id': p1s.id,
            'job_id': job2.id,
            'ams_slot_id': slot_1.id,
            'scheduled_start': t0 + timedelta(hours=2, minutes=5),
            'scheduled_end': t0 + timedelta(hours=4),
        })

        # 5. Sales role CANNOT start or manipulate physical printer queue slots (P7-03)!
        with self.assertRaises(AccessError):
            sales_env['alter3d.printer.queue.slot'].browse(q1.id).action_start_slot()

        # 5b. F3 regression: forged RPC context (_alter3d_queue_transition / install_mode) CANNOT force queue state!
        with self.assertRaises(AccessError):
            call_kw(
                op_env['alter3d.printer.queue.slot'],
                'write',
                [[q1.id], {'state': 'completed'}],
                {'context': {'_alter3d_queue_transition': True, 'install_mode': True}},
            )
        with self.assertRaises(AccessError):
            call_kw(
                op_env['alter3d.printer.queue.slot'],
                '_write_queue_guarded',
                [[q1.id], {'state': 'completed'}],
                {},
            )
        q1.invalidate_recordset(['state'])
        self.assertEqual(q1.state, 'scheduled')

        # 5c. RC17-M1: Job assigned to a non-cancelled printer queue slot whose AMS slot already holds an active spool
        # MUST NOT authorize a non-Owner operator to break the seal on an additional sealed spool!
        lot_extra = owner_env['stock.lot'].with_company(self.company_a.id).create({
            'product_id': self.pla_prod.id,
            'company_id': self.company_a.id,
        })
        self.env['stock.quant'].sudo()._update_available_quantity(
            self.pla_prod, self.wh_a.lot_stock_id, 1000.0, lot_id=lot_extra
        )
        spool_extra = owner_env['alter3d.filament.spool'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'product_id': self.pla_prod.id,
            'lot_id': lot_extra.id,
            'warehouse_id': self.wh_a.id,
            'material_type': 'PLA',
            'initial_net_grams': 1000.0,
        })
        with self.assertRaisesRegex(ValidationError, r'already has spool .* assigned via printer queue slot'):
            op_env['alter3d.filament.spool'].browse(spool_extra.id).action_open_spool(job_id=job1.id)
        self.assertEqual(spool_extra.state, 'sealed')

        # 6. Operator runs INT-02 pre-flight check, starts q1, cannot start q2 concurrently while q1 is active!
        q1.action_run_preflight_check()
        self.assertTrue(q1.preflight_passed)
        q1.action_start_slot()
        self.assertEqual(q1.state, 'active')
        self.assertEqual(p1s.operational_state, 'printing')

        with self.assertRaises(ValidationError):
            q2.action_start_slot()

        # Simulated telemetry ingestion -> fresh, then backdated -> stale (P7-04)
        op_env['alter3d.printer'].browse(p1s.id).action_record_simulated_telemetry()
        self.assertEqual(p1s.telemetry_state, 'fresh')
        old_obs = fields.Datetime.now() - timedelta(minutes=20)
        self.env['alter3d.printer.telemetry']._ingest_telemetry_sample(
            printer=p1s,
            observed_at=old_obs,
            printer_status='printing',
            progress_pct=85.0,
            external_event_key='STALE-PROBE-1',
        )
        p1s.invalidate_recordset()
        self.assertEqual(p1s.telemetry_state, 'stale')
        tel_rec = self.env['alter3d.printer.telemetry'].sudo().search([('printer_id', '=', p1s.id)], limit=1)
        with self.assertRaises(AccessError):
            tel_rec.sudo().write({'progress_pct': 0.0})
        with self.assertRaises(AccessError):
            tel_rec.sudo().unlink()

        # Bug 2 (b): Completing queue slot with unmeasured actual_grams (None or <= 0) & no prior consumption MUST fail!
        with self.assertRaises(ValidationError):
            q1.action_complete_slot()
        with self.assertRaises(ValidationError):
            q1.action_complete_slot(actual_grams=0.0, actual_hours=2.0)
        q1.invalidate_recordset(['state'])
        spool_pla.invalidate_recordset(['remaining_grams'])
        self.assertEqual(q1.state, 'active')
        self.assertAlmostEqual(spool_pla.remaining_grams, 500.0, places=2)

        # Complete q1 (2.0 hrs, 62g) -> deducts spool to 438g, increments printer hours 8.5 + 2.0 = 10.5 >= 10.0 -> maintenance_due!
        q1.action_complete_slot(actual_grams=62.0, actual_hours=2.0)
        self.assertEqual(q1.state, 'completed')
        spool_pla.invalidate_recordset()
        p1s.invalidate_recordset()
        self.assertAlmostEqual(spool_pla.remaining_grams, 438.0, places=2)
        self.assertAlmostEqual(
            self.env['stock.quant'].sudo()._get_available_quantity(
                self.pla_prod, self.wh_a.alter3d_open_spools_loc_id, lot_id=spool_pla.lot_id, strict=True
            ),
            438.0,
            places=2,
        )
        self.assertAlmostEqual(p1s.hours_since_maintenance, 10.5, places=2)
        self.assertTrue(p1s.maintenance_due)

        # Technician places Maintenance Hold -> blocks starting q2; releasing hold unlocks q2!
        tech_env['alter3d.printer'].browse(p1s.id).action_place_maintenance_hold('10h nozzle & rod lubrication')
        with self.assertRaises(ValidationError):
            q2.action_start_slot()
        tech_env['alter3d.printer'].browse(p1s.id).action_release_maintenance_hold()
        self.assertFalse(p1s.maintenance_due)
        q2.action_start_slot()
        self.assertEqual(q2.state, 'active')

        # Prior logged consumption on q2 allows action_complete_slot() without double-deduction
        op_env['alter3d.print.attempt'].browse(q2.attempt_id.id).action_record_spool_consumption(
            spool=spool_pla.id, grams=52.0, is_waste=False
        )
        q2.action_complete_slot(actual_hours=1.8)
        self.assertEqual(q2.state, 'completed')
        spool_pla.invalidate_recordset(['remaining_grams'])
        self.assertAlmostEqual(spool_pla.remaining_grams, 386.0, places=2)

    def test_03_rc_isolation_and_private_rpc(self):
        """RC-1, RC-3, RC-9 & @api.private call_kw checks on Phase 7 models."""
        assert_company_validator_reflection(self, self.env, ('alter3d.',))

        owner_a_env = self._as_user(self.owner_a, self.company_a)
        owner_b_env = self._as_user(self.owner_b, self.company_b)
        sales_a_env = self._as_user(self.sales_a, self.company_a)

        prt_a = owner_a_env['alter3d.printer'].with_company(self.company_a.id).create({
            'name': 'Printer Co A',
            'company_id': self.company_a.id,
        })
        prt_b = owner_b_env['alter3d.printer'].with_company(self.company_b.id).create({
            'name': 'Printer Co B',
            'company_id': self.company_b.id,
        })

        assert_two_company_isolation(
            self,
            'alter3d.printer',
            prt_a,
            prt_b,
            {'only_a': self.owner_a, 'only_b': self.owner_b, 'dual': self.owner_dual},
            self.company_a,
            self.company_b,
            read_fields=['id', 'code', 'name'],
        )
        assert_all_write_routes_refused(
            self,
            owner_a_env,
            'alter3d.printer',
            create_vals={'name': 'Illegal Co B Printer', 'company_id': self.company_b.id},
            target_rec=prt_b,
            write_vals={'name': 'Tampered'},
            import_fields=['company_id/id', 'name'],
            import_rows=[['alter3d_core.company_alter_candle_synthetic', 'Imported Printer']],
        )

        # Direct telemetry ingestion via RPC call_kw blocked by @api.private
        with self.assertRaises(AccessError):
            call_kw(
                sales_a_env['alter3d.printer.telemetry'],
                '_ingest_telemetry_sample',
                [prt_a.id],
                {},
            )
