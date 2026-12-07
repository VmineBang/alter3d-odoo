import base64

from odoo import Command, api
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.service.model import call_kw
from odoo.tests.common import TransactionCase, tagged
from odoo.tools import mute_logger

from odoo.addons.alter3d_security.tests.common_rc import (
    assert_all_write_routes_refused,
    assert_company_validator_reflection,
    assert_refused,
    assert_state_forge_refused,
    assert_state_unchanged,
    assert_two_company_isolation,
)


@tagged('post_install', '-at_install')
class TestPhase5PrintEngine(TransactionCase):
    """Phase 5 (P5-01..P5-08, R-15, B-01/B-04, PA-04/D-6, Unpaid Hold, RC-1..RC-9) tests."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.company_b = cls.env.ref('alter3d_core.company_alter_candle_synthetic')
        cls.admin_user = cls.env.ref('base.user_admin')
        cls.settings = cls.env['alter3d.security.settings'].get_settings()

        cls.group_owner = cls.env.ref('alter3d_security.group_alter3d_owner')
        cls.group_manager = cls.env.ref('alter3d_security.group_alter3d_manager')
        cls.group_sales = cls.env.ref('alter3d_security.group_alter3d_sales')
        cls.group_finance = cls.env.ref('alter3d_security.group_alter3d_finance')
        cls.group_operator = cls.env.ref('alter3d_security.group_alter3d_printer_operator')
        cls.group_production = cls.env.ref('alter3d_security.group_alter3d_production')

        Users = cls.env['res.users']
        cls.owner_a = Users.create({
            'name': 'P5 Owner A',
            'login': 'p5_owner_a',
            'email': 'p5.owner.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_b = Users.create({
            'name': 'P5 Owner B',
            'login': 'p5_owner_b',
            'email': 'p5.owner.b@synthetic.alter3d.local',
            'company_id': cls.company_b.id,
            'company_ids': [Command.set([cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_dual = Users.create({
            'name': 'P5 Owner Dual',
            'login': 'p5_owner_dual',
            'email': 'p5.owner.dual@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id, cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.sales_a = Users.create({
            'name': 'P5 Sales A',
            'login': 'p5_sales_a',
            'email': 'p5.sales.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_sales.id])],
        })
        cls.finance_a = Users.create({
            'name': 'P5 Finance A',
            'login': 'p5_finance_a',
            'email': 'p5.finance.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_finance.id])],
        })
        cls.operator_a = Users.create({
            'name': 'P5 Operator A',
            'login': 'p5_operator_a',
            'email': 'p5.operator.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_operator.id])],
        })

        cls.settings.with_user(cls.admin_user).write({
            'primary_security_admin_user_id': cls.owner_a.id,
        })

        # Seed company-owned Customer & Service Product in Company A
        partner_vals = {
            'name': 'B2B Client Alpha (Synthetic)',
            'company_id': cls.company_a.id,
            'customer_rank': 1,
        }
        if 'alter3d_partner_role' in cls.env['res.partner']._fields:
            partner_vals['alter3d_partner_role'] = 'customer'
        if 'alter3d_is_trusted_b2b' in cls.env['res.partner']._fields:
            partner_vals['alter3d_is_trusted_b2b'] = True
            partner_vals['alter3d_credit_limit_dzd'] = 250000.0
        cls.customer_a = cls.env['res.partner'].with_company(cls.company_a.id).create(partner_vals)

        prod_vals = {
            'name': 'Custom 3D Print Service (Synthetic)',
            'type': 'service',
            'company_id': cls.company_a.id,
            'list_price': 1000.0,
        }
        cls.print_service_a = cls.env['product.product'].with_company(cls.company_a.id).create(prod_vals)

        cls.profile_a = cls.env['alter3d.print.cost.profile'].with_company(cls.company_a.id).create({
            'name': 'P5 Synthetic Profile A',
            'company_id': cls.company_a.id,
            'is_default': True,
            'default_filament_cost_per_g': 4.0,
            'machine_depreciation_per_hr': 120.0,
            'machine_power_kw': 0.2,
            'kwh_rate_dzd': 6.0,
            'labor_rate_per_hr': 400.0,
            'postproc_rate_per_hr': 300.0,
            'nozzle_plate_wear_per_hr': 30.0,
            'failure_risk_pct': 10.0,
            'internal_setup_cost_dzd': 100.0,
            'default_commercial_setup_fee_dzd': 250.0,
            'target_margin_pct': 50.0,
        })

    def _as_user(self, user, company=None):
        co = company or user.company_id
        return api.Environment(self.env.cr, user.id, {'allowed_company_ids': [co.id]})

    def _create_design_asset(self, company, owner_rec, name='bracket_v1.3mf', grams=80.0, hours=2.5):
        Asset = self.env['alter3d.file.asset'].with_company(company.id)
        return Asset.create({
            'name': name,
            'company_id': company.id,
            'res_model': owner_rec._name,
            'res_id': owner_rec.id,
            'asset_kind': 'cad_3mf',
            'file_format': '3mf',
            'estimated_grams': grams,
            'estimated_hours': hours,
            'nozzle_hint': '0.4',
            'draft_filename': name,
            'draft_file_data': base64.b64encode(b'SYNTHETIC_3MF_PAYLOAD_V1').decode('ascii'),
        })

    def test_01_transparent_quote_costing_floor_and_cost_hiding(self):
        """P5-04 & B-01/B-04: Quote formula, floor enforcement, and strict cost hiding for Sales & Operator."""
        sales_env = self._as_user(self.sales_a, self.company_a)
        owner_env = self._as_user(self.owner_a, self.company_a)
        fin_env = self._as_user(self.finance_a, self.company_a)
        op_env = self._as_user(self.operator_a, self.company_a)

        so_vals = {
            'partner_id': self.customer_a.id,
            'company_id': self.company_a.id,
        }
        if 'alter3d_order_channel' in sales_env['sale.order']._fields:
            sel = sales_env['sale.order']._fields['alter3d_order_channel'].selection
            if isinstance(sel, list) and sel:
                so_vals['alter3d_order_channel'] = sel[0][0]
        so = sales_env['sale.order'].with_company(self.company_a.id).create(so_vals)

        line = sales_env['sale.order.line'].with_company(self.company_a.id).create({
            'order_id': so.id,
            'product_id': self.print_service_a.id,
            'product_uom_qty': 2.0,
            'alter3d_pe_is_print_line': True,
            'alter3d_pe_cost_profile_id': self.profile_a.id,
            'alter3d_pe_filament_grams': 85.0,
            'alter3d_pe_purge_grams': 15.0,  # total = 100g -> 400 DA material
            'alter3d_pe_print_hours': 2.0,   # machine=240, energy=2.4, wear=60
            'alter3d_pe_labor_hours': 0.5,   # labor=200
            'alter3d_pe_postproc_hours': 1.0,  # postproc=300
            'alter3d_pe_setup_fee_dzd': 250.0,
            'alter3d_pe_design_fee_dzd': 150.0,
            'price_unit': 3000.0,
        })
        # Verify exact math as Finance/Owner:
        # subtotal_before_risk = 400 + 240 + 2.40 + 200 + 300 + 60 + 100(internal_setup) = 1302.40 DA
        # risk (10%) = 130.24 DA -> internal_total = 1432.64 DA
        # suggested = round(1432.64 * 1.50 + 250 + 150, 2) = round(2148.96 + 400, 2) = 2548.96 DA
        line_fin = fin_env['sale.order.line'].browse(line.id)
        self.assertAlmostEqual(line_fin.alter3d_pe_total_grams, 100.0, places=2)
        self.assertAlmostEqual(line_fin.alter3d_pe_internal_cost_dzd, 1432.64, places=2)
        self.assertAlmostEqual(line_fin.alter3d_pe_suggested_price_dzd, 2548.96, places=2)

        # Sales can apply suggested unit price in 1 click, CANNOT undercut floor!
        line.action_pe_apply_suggested_price()
        self.assertAlmostEqual(line.price_unit, 2548.96, places=2)
        with self.assertRaises(ValidationError):
            line.write({'price_unit': 2000.0})

        # Owner CAN override price below floor when explicitly authorized
        owner_env['sale.order.line'].browse(line.id).write({'price_unit': 2400.0})

        # Strict Cost-Hiding Probes across fields_get, read, _read_group, formatted_read_group, search
        for restricted_env in (sales_env, op_env):
            sol_model = restricted_env['sale.order.line']
            fg = sol_model.fields_get()
            self.assertNotIn('alter3d_pe_internal_cost_dzd', fg)
            self.assertNotIn('alter3d_pe_expected_margin_dzd', fg)

            if restricted_env.user == self.sales_a:
                with self.assertRaises(AccessError):
                    sol_model.browse(line.id).read(['alter3d_pe_internal_cost_dzd'])
                with self.assertRaises(AccessError):
                    sol_model._read_group([], groupby=[], aggregates=['alter3d_pe_internal_cost_dzd:sum'])
                with self.assertRaises(AccessError):
                    sol_model.formatted_read_group([], groupby=[], aggregates=['alter3d_pe_expected_margin_dzd:sum'])
                with self.assertRaises(AccessError):
                    sol_model.search([('alter3d_pe_internal_cost_dzd', '>', 100.0)])

            prof_fg = restricted_env['alter3d.print.cost.profile'].fields_get()
            self.assertNotIn('default_filament_cost_per_g', prof_fg)
            self.assertNotIn('target_margin_pct', prof_fg)

    def test_02_r15_job_types_multipart_assembly_and_repeat_approved_print(self):
        """R-15 & P5-02/P5-03: Job Type dropdown, alter3d_files version binding, and 1-click Repeat Print."""
        owner_env = self._as_user(self.owner_a, self.company_a)
        op_env = self._as_user(self.operator_a, self.company_a)
        asset = self._create_design_asset(self.company_a, self.print_service_a, name='gear_housing.3mf', grams=45.0, hours=1.5)

        # R-15: Internal, Mold Master, and Prototype jobs queue directly without customer/payment friction
        for jtype in ('internal', 'mold_master', 'prototype'):
            internal_job = owner_env['alter3d.print.job'].with_company(self.company_a.id).create({
                'company_id': self.company_a.id,
                'job_type': jtype,
                'part_ids': [
                    Command.create({
                        'name': f'{jtype} Housing Top',
                        'design_asset_id': asset.id,
                        'estimated_grams': 45.0,
                        'estimated_purge_grams': 5.0,
                        'estimated_hours': 1.5,
                    }),
                    Command.create({
                        'name': f'{jtype} Housing Base',
                        'estimated_grams': 30.0,
                        'estimated_purge_grams': 5.0,
                        'estimated_hours': 1.0,
                    }),
                ],
            })
            internal_job.action_approve_design()
            self.assertEqual(internal_job.state, 'design_approved')
            self.assertTrue(internal_job.approved_design_hash)

            # Approved parts are locked (§17.3)
            with self.assertRaises(AccessError):
                internal_job.part_ids[0].write({'estimated_grams': 999.0})
            with self.assertRaises(AccessError):
                internal_job.part_ids[0].unlink()

            internal_job.action_queue()
            self.assertEqual(internal_job.state, 'queued')
            self.assertEqual(len(internal_job.attempt_ids), 1)

        # Operator reads queued job cleanly without customer PII or internal costs (BD-10a / BD-10b)
        sample_job = owner_env['alter3d.print.job'].search([('job_type', '=', 'mold_master')], limit=1)
        op_job_fg = op_env['alter3d.print.job'].fields_get()
        self.assertNotIn('expected_internal_cost_dzd', op_job_fg)
        self.assertNotIn('actual_margin_dzd', op_job_fg)
        op_rows = op_env['alter3d.print.job'].browse(sample_job.id).read()
        self.assertEqual(len(op_rows), 1)
        self.assertNotIn('expected_internal_cost_dzd', op_rows[0])
        with self.assertRaises(AccessError):
            op_env['alter3d.print.job'].browse(sample_job.id).read(['expected_internal_cost_dzd'])
        with self.assertRaises(AccessError):
            op_env['alter3d.print.job']._read_group([], groupby=[], aggregates=['actual_total_cost_dzd:sum'])

        # 1-Click Repeat Approved Print (R-15)
        repeat_job = sample_job.action_repeat_approved_print()
        self.assertTrue(repeat_job.is_repeat_order)
        self.assertEqual(repeat_job.source_repeat_job_id.id, sample_job.id)
        self.assertEqual(repeat_job.state, 'draft')
        self.assertEqual(len(repeat_job.part_ids), 2)
        self.assertEqual(repeat_job.part_ids[0].design_asset_id.id, asset.id)

    def test_03_failure_reprint_qc_unpaid_hold_and_pa04_handover(self):
        """P5-06..P5-08, R-16 tags, Unpaid Hold & PA-04 partial/full/multi-order pickup with 0 extra GL/stock."""
        owner_env = self._as_user(self.owner_a, self.company_a)
        sales_env = self._as_user(self.sales_a, self.company_a)
        op_env = self._as_user(self.operator_a, self.company_a)

        so_vals = {
            'partner_id': self.customer_a.id,
            'company_id': self.company_a.id,
            'order_line': [Command.create({
                'product_id': self.print_service_a.id,
                'product_uom_qty': 4.0,
                'alter3d_pe_is_print_line': True,
                'alter3d_pe_filament_grams': 50.0,
                'alter3d_pe_print_hours': 1.0,
                'price_unit': 2500.0,
            })],
        }
        if 'alter3d_order_channel' in owner_env['sale.order']._fields:
            sel = owner_env['sale.order']._fields['alter3d_order_channel'].selection
            if isinstance(sel, list) and sel:
                so_vals['alter3d_order_channel'] = sel[0][0]
        so = owner_env['sale.order'].with_company(self.company_a.id).create(so_vals)
        so.action_confirm()

        jobs = so.action_create_print_jobs()
        self.assertEqual(len(jobs), 1)
        job1 = jobs[0]
        job1.write({'postproc_ids': [Command.create({'operation_type': 'support_removal', 'duration_hours': 0.5})]})
        job1.action_approve_design()
        job1.action_queue()

        # Attempt #1 starts and fails via 1-click Adhesion tag (R-16)
        att1 = op_env['alter3d.print.attempt'].browse(job1.attempt_ids[0].id)
        att1.action_start_printing()
        att1.write({'actual_grams': 22.0, 'actual_hours': 0.4})
        att1.action_fail_adhesion()
        self.assertEqual(att1.state, 'failed')
        self.assertEqual(att1.failure_tag, 'adhesion')
        self.assertAlmostEqual(att1.waste_grams, 22.0, places=2)
        with self.assertRaises(UserError) as ctx_att:
            att1.unlink()
        self.assertIn('§19', str(ctx_att.exception))
        with self.assertRaises(UserError):
            att1.sudo().unlink()
        self.assertTrue(att1.exists())

        # Ready must fail before succeeded attempt + postproc + QC Pass
        with self.assertRaises(ValidationError):
            job1.action_mark_ready()

        # Spawn linked Reprint Attempt #2 -> Refuse unmeasured 0g completion, then Succeed with measured grams
        att2 = att1.action_create_reprint_attempt()
        self.assertEqual(att2.parent_attempt_id.id, att1.id)
        self.assertEqual(att2.attempt_no, 2)
        att2.action_start_printing()
        with self.assertRaises(ValidationError):
            att2.action_mark_succeeded()
        with self.assertRaises(ValidationError):
            att2.action_mark_succeeded(actual_grams=0.0, actual_hours=4.0)
        self.assertEqual(att2.state, 'printing')
        att2.action_mark_succeeded(actual_grams=205.0, actual_hours=4.0)
        self.assertEqual(job1.state, 'post_processing')

        # Unpaid Printed Work Hold check:
        # Order `so` now has printed work (`post_processing`) and unpaid positive balance (`10,000 DA`)!
        # 1) Already-printed job1 CAN finish post-processing & QC (not stranded!)
        job1.action_complete_postproc()
        self.assertEqual(job1.state, 'qc_pending')
        with self.assertRaises(ValidationError):
            job1.action_mark_ready()  # Still no QC Pass

        owner_env['alter3d.print.quality.check'].create({
            'job_id': job1.id,
            'attempt_id': att2.id,
            'result': 'pass',
            'notes': 'Clean reprint pass',
        })
        job1.action_mark_ready()
        self.assertEqual(job1.state, 'ready')

        # 2) Creating & trying to queue a NEW attempt/job on the same unpaid held order MUST BE REFUSED!
        job2_same_so = owner_env['alter3d.print.job'].create({
            'company_id': self.company_a.id,
            'job_type': 'customer',
            'partner_id': self.customer_a.id,
            'sale_order_id': so.id,
            'requested_qty': 2.0,
            'part_ids': [Command.create({'name': 'Extra Part', 'estimated_grams': 20.0, 'estimated_hours': 0.5})],
        })
        job2_same_so.action_approve_design()
        with self.assertRaises(ValidationError):
            job2_same_so.action_queue()

        # 3) Handover of unpaid job1 is REFUSED until Owner releases hold!
        handover_blocked = sales_env['alter3d.print.handover'].create({
            'company_id': self.company_a.id,
            'partner_id': self.customer_a.id,
            'recipient_name': 'Client Courier',
            'scanned_barcode': job1.name,
            'line_ids': [Command.create({'job_id': job1.id, 'qty_handed_over': 2.0})],
        })
        with self.assertRaises(ValidationError):
            handover_blocked.action_confirm_handover()

        # Sales cannot forge Owner unpaid disposition
        with self.assertRaises(AccessError):
            sales_env['alter3d.print.unpaid.disposition'].create({
                'sale_order_id': so.id,
                'decision': 'release_handover',
                'reason': 'Sales trying to release',
            })

        # Owner records Libérer la remise -> zero GL / Payment / Stock moves created!
        move_before = self.env['account.move'].sudo().search_count([])
        pay_before = self.env['account.payment'].sudo().search_count([])
        sm_before = self.env['stock.move'].sudo().search_count([])

        disp = owner_env['alter3d.print.unpaid.disposition'].create({
            'sale_order_id': so.id,
            'decision': 'release_handover',
            'reason': 'Trusted B2B client paying at month-end settlement',
        })
        self.assertGreater(disp.outstanding_snapshot_dzd, 0.0)
        with self.assertRaises(AccessError):
            disp.sudo().write({'reason': 'tamper'})
        with self.assertRaises(AccessError):
            disp.sudo().unlink()

        # Bug 3: Mismatched or whitespace barcode is strictly refused; Sales cannot force manual_scan_override
        wrong_scan_pkp = sales_env['alter3d.print.handover'].create({
            'company_id': self.company_a.id,
            'partner_id': self.customer_a.id,
            'recipient_name': 'Client Courier',
            'scanned_barcode': 'WRONG-SCAN',
            'line_ids': [Command.create({'job_id': job1.id, 'qty_handed_over': 1.0})],
        })
        with self.assertRaises(ValidationError):
            wrong_scan_pkp.action_confirm_handover()
        wrong_scan_pkp.write({'scanned_barcode': '   '})
        with self.assertRaises(ValidationError):
            wrong_scan_pkp.action_confirm_handover()
        wrong_scan_pkp.write({'manual_scan_override': True, 'override_reason': 'Sales attempt'})
        with self.assertRaises(AccessError):
            wrong_scan_pkp.action_confirm_handover()
        self.assertAlmostEqual(job1.handed_over_qty, 0.0, places=2)

        # Now partial handover (2 of 4 units) succeeds with matching job barcode and zero extra GL/stock moves!
        handover_blocked.action_confirm_handover()
        self.assertEqual(handover_blocked.state, 'confirmed')
        self.assertAlmostEqual(job1.handed_over_qty, 2.0, places=2)
        self.assertAlmostEqual(job1.remaining_handover_qty, 2.0, places=2)
        self.assertEqual(job1.state, 'ready')

        # Over-delivery (requesting 3 when only 2 remain) refused!
        over_pkp = owner_env['alter3d.print.handover'].create({
            'company_id': self.company_a.id,
            'partner_id': self.customer_a.id,
            'recipient_name': 'Client Courier',
            'scanned_barcode': so.name.lower(),
            'line_ids': [Command.create({'job_id': job1.id, 'qty_handed_over': 3.0})],
        })
        with self.assertRaises(ValidationError):
            over_pkp.action_confirm_handover()

        # Bug 3: Duplicate job lines (1.5 + 1.5 = 3.0 > 2.0 remaining) refused BEFORE mutating job1.handed_over_qty!
        dup_lines_pkp = owner_env['alter3d.print.handover'].create({
            'company_id': self.company_a.id,
            'partner_id': self.customer_a.id,
            'recipient_name': 'Client Courier',
            'scanned_barcode': job1.name.lower(),
            'line_ids': [
                Command.create({'job_id': job1.id, 'qty_handed_over': 1.5}),
                Command.create({'job_id': job1.id, 'qty_handed_over': 1.5}),
            ],
        })
        with self.assertRaises(ValidationError):
            dup_lines_pkp.action_confirm_handover()
        job1.invalidate_recordset(['handed_over_qty', 'remaining_handover_qty', 'state'])
        self.assertAlmostEqual(job1.handed_over_qty, 2.0, places=2)
        self.assertAlmostEqual(job1.remaining_handover_qty, 2.0, places=2)
        self.assertEqual(job1.state, 'ready')

        # Prepare a second ready job for multi-order pickup + R-06 Owner damaged-sticker override
        job2_same_so.action_queue()
        att_j2 = op_env['alter3d.print.attempt'].browse(job2_same_so.attempt_ids[0].id)
        att_j2.action_start_printing()
        att_j2.action_mark_succeeded(actual_grams=40.0, actual_hours=1.0)
        owner_env['alter3d.print.quality.check'].create({
            'job_id': job2_same_so.id,
            'attempt_id': att_j2.id,
            'result': 'pass',
        })
        job2_same_so.action_mark_ready()

        multi_pkp = owner_env['alter3d.print.handover'].create({
            'company_id': self.company_a.id,
            'partner_id': self.customer_a.id,
            'recipient_name': 'Client Rep',
            'manual_scan_override': True,
            'override_reason': 'Torn thermal label at counter',
            'line_ids': [
                Command.create({'job_id': job1.id, 'qty_handed_over': 2.0}),
                Command.create({'job_id': job2_same_so.id, 'qty_handed_over': 2.0}),
            ],
        })
        multi_pkp.action_confirm_handover()
        self.assertEqual(job1.state, 'delivered')
        self.assertEqual(job2_same_so.state, 'delivered')
        self.assertAlmostEqual(job1.remaining_handover_qty, 0.0, places=2)

        # Duplicate pickup on already delivered job refused!
        dup_pkp = owner_env['alter3d.print.handover'].create({
            'company_id': self.company_a.id,
            'partner_id': self.customer_a.id,
            'recipient_name': 'Client Rep',
            'scanned_barcode': job1.name,
            'line_ids': [Command.create({'job_id': job1.id, 'qty_handed_over': 1.0})],
        })
        with self.assertRaises(ValidationError):
            dup_pkp.action_confirm_handover()

        self.assertEqual(self.env['account.move'].sudo().search_count([]), move_before)
        self.assertEqual(self.env['account.payment'].sudo().search_count([]), pay_before)
        self.assertEqual(self.env['stock.move'].sudo().search_count([]), sm_before)

    def test_04_rc_isolation_state_forge_and_private_rpc(self):
        """RC-1, RC-2, RC-3, RC-9 & @api.private call_kw checks on Phase 5 models."""
        assert_company_validator_reflection(self, self.env, ('alter3d.',))

        owner_a_env = self._as_user(self.owner_a, self.company_a)
        owner_b_env = self._as_user(self.owner_b, self.company_b)
        sales_a_env = self._as_user(self.sales_a, self.company_a)

        job_a = owner_a_env['alter3d.print.job'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'job_type': 'internal',
            'part_ids': [Command.create({'name': 'Part A', 'estimated_grams': 15.0, 'estimated_hours': 0.5})],
        })
        job_b = owner_b_env['alter3d.print.job'].with_company(self.company_b.id).create({
            'company_id': self.company_b.id,
            'job_type': 'internal',
            'part_ids': [Command.create({'name': 'Part B', 'estimated_grams': 20.0, 'estimated_hours': 0.8})],
        })

        assert_two_company_isolation(
            self,
            'alter3d.print.job',
            job_a,
            job_b,
            {'only_a': self.owner_a, 'only_b': self.owner_b, 'dual': self.owner_dual},
            self.company_a,
            self.company_b,
            read_fields=['id', 'name', 'job_type'],
        )
        assert_state_forge_refused(self, sales_a_env, 'alter3d.print.job', job_a)

        # Cross-company create/write/copy/unlink/load() refused (RC-1)
        assert_all_write_routes_refused(
            self,
            owner_a_env,
            'alter3d.print.job',
            create_vals={'company_id': self.company_b.id, 'job_type': 'internal'},
            target_rec=job_b,
            write_vals={'notes': 'cross-company write'},
            import_fields=['company_id/id', 'job_type'],
            import_rows=[['alter3d_core.company_alter_candle_synthetic', 'internal']],
        )

        # @api.private RPC helpers blocked via call_kw
        exc = assert_state_unchanged(
            self,
            self.env,
            ['alter3d.print.cost.profile'],
            lambda: call_kw(
                sales_a_env['alter3d.print.cost.profile'],
                '_get_or_create_company_default',
                [self.company_b.id],
                {},
            ),
        )
        self.assertIsInstance(exc, AccessError)
        assert_refused(
            self,
            call_kw,
            sales_a_env['alter3d.print.job'].browse(job_a.id),
            '_compute_assembly_sha256',
            [],
            {},
        )

        # Security audit regression: cost privacy across Domain, _read_format, export_data, formatted_read_grouping_sets
        from odoo.fields import Domain
        sales_job_proxy = sales_a_env['alter3d.print.job']
        with self.assertRaises(AccessError):
            sales_job_proxy.search(Domain('expected_internal_cost_dzd', '>', 0))
        with self.assertRaises(AccessError):
            sales_job_proxy.formatted_read_grouping_sets(
                [],
                grouping_sets=[('job_type',)],
                aggregates=['expected_internal_cost_dzd:sum'],
            )
        with self.assertRaises(AccessError):
            sales_job_proxy.browse(job_a.id)._read_format(['name', 'expected_internal_cost_dzd'])
        with self.assertRaises(AccessError):
            sales_job_proxy.browse(job_a.id).export_data(['name', 'expected_internal_cost_dzd'])

    def test_05_piece_preview_fields_repeat_copy_and_mold_exclusion(self):
        """Pic 6: Piece image_1920/image_128, bambu_task_id, Repeat Print copy, and mold_master exclusion."""
        import base64 as _b64
        import io as _io
        from PIL import Image as _PilImage

        owner_env = self._as_user(self.owner_a, self.company_a)
        _png_buf = _io.BytesIO()
        _PilImage.new('RGB', (4, 4), (22, 111, 255)).save(_png_buf, format='PNG')
        sample_png_b64 = _b64.b64encode(_png_buf.getvalue()).decode('ascii')

        form_view = owner_env['alter3d.print.job'].get_views([(False, 'form')])['views']['form']['arch']
        self.assertIn('action_extract_3mf_piece_previews', form_view)
        self.assertIn('alter_hover_preview', form_view)
        self.assertIn('bambu_task_id', form_view)

        job = owner_env['alter3d.print.job'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'job_type': 'internal',
            'required_material': 'PLA',
            'bambu_task_id': 'TASK-9001',
            'image_1920': sample_png_b64,
            'part_ids': [
                Command.create({
                    'name': 'Piece Left',
                    'estimated_grams': 30.0,
                    'estimated_hours': 1.0,
                    'image_1920': sample_png_b64,
                }),
            ],
        })
        self.assertTrue(job.part_ids[0].image_128)
        job.action_approve_design()
        rep = job.action_repeat_approved_print()
        self.assertEqual(rep.part_ids[0].image_1920, job.part_ids[0].image_1920)
        self.assertFalse(rep.bambu_task_id)

        # Mold masters are strictly skipped by action_extract_3mf_piece_previews
        mold_asset = self._create_design_asset(self.company_a, self.print_service_a, name='silicone_mold.3mf', grams=50.0, hours=2.0)
        mold_job = owner_env['alter3d.print.job'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'job_type': 'mold_master',
            'required_material': 'PETG',
            'part_ids': [Command.create({
                'name': 'Mold Half',
                'design_asset_id': mold_asset.id,
                'estimated_grams': 50.0,
                'estimated_hours': 2.0,
            })],
        })
        mold_job.action_extract_3mf_piece_previews()
        self.assertFalse(mold_job.part_ids[0].image_1920)

    def test_06_zero_gram_service_attempt_and_handover_sql_constraint(self):
        """Bug 2 & Bug 3: Non-filament 0g calibration/service job succeeds cleanly; SQL CHECK guards handed_over_qty."""
        owner_env = self._as_user(self.owner_a, self.company_a)
        op_env = self._as_user(self.operator_a, self.company_a)

        zero_g_job = owner_env['alter3d.print.job'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'job_type': 'internal',
            'requested_qty': 2.0,
            'part_ids': [Command.create({
                'name': 'Laser Bed Calibration Check (0g)',
                'estimated_grams': 0.0,
                'estimated_purge_grams': 0.0,
                'estimated_hours': 0.25,
            })],
        })
        zero_g_job.action_approve_design()
        zero_g_job.action_queue()
        att = op_env['alter3d.print.attempt'].browse(zero_g_job.attempt_ids[0].id)
        att.action_start_printing()
        att.action_mark_succeeded(actual_grams=0.0, actual_hours=0.25)
        self.assertEqual(att.state, 'succeeded')
        self.assertEqual(zero_g_job.state, 'qc_pending')

        with self.assertRaises(Exception), mute_logger('odoo.sql_db'):
            with self.env.cr.savepoint():
                self.env.cr.execute(
                    'UPDATE alter3d_print_job SET handed_over_qty = 5.0 WHERE id = %s',
                    (zero_g_job.id,),
                )

    def test_l3_finished_attempt_is_immutable_for_non_system_writers(self):
        """L-3: a finished attempt is a permanent production record; the workshop can discuss it, not edit it."""
        owner_env = self._as_user(self.owner_a, self.company_a)
        op_env = self._as_user(self.operator_a, self.company_a)
        Users = self.env['res.users']
        production_a = Users.create({
            'name': 'P5 Production L3',
            'login': 'p5_production_l3',
            'email': 'p5.production.l3@synthetic.alter3d.local',
            'company_id': self.company_a.id,
            'company_ids': [Command.set([self.company_a.id])],
            'group_ids': [Command.set([self.group_production.id])],
        })
        manager_a = Users.create({
            'name': 'P5 Manager L3',
            'login': 'p5_manager_l3',
            'email': 'p5.manager.l3@synthetic.alter3d.local',
            'company_id': self.company_a.id,
            'company_ids': [Command.set([self.company_a.id])],
            'group_ids': [Command.set([self.group_manager.id])],
        })
        production_env = self._as_user(production_a, self.company_a)
        manager_env = self._as_user(manager_a, self.company_a)

        def finished_attempt(outcome):
            job = owner_env['alter3d.print.job'].with_company(self.company_a.id).create({
                'company_id': self.company_a.id,
                'job_type': 'internal',
                'requested_qty': 1.0,
                'part_ids': [Command.create({
                    'name': 'Pièce test L3',
                    'estimated_grams': 0.0,
                    'estimated_purge_grams': 0.0,
                    'estimated_hours': 0.5,
                })],
            })
            job.action_approve_design()
            job.action_queue()
            att = op_env['alter3d.print.attempt'].browse(job.attempt_ids[0].id)
            att.action_start_printing()
            att.write({'actual_hours': 0.4})
            self.assertEqual(att.actual_hours, 0.4, 'a running attempt can still be corrected')
            if outcome == 'succeeded':
                att.action_mark_succeeded(actual_grams=0.0, actual_hours=0.5)
            else:
                att.action_fail_power()
            return att

        for outcome in ('succeeded', 'failed'):
            att = finished_attempt(outcome)
            self.assertEqual(att.state, outcome)
            hours_before = att.actual_hours
            for env_actor in (op_env, production_env, manager_env, owner_env):
                target = env_actor['alter3d.print.attempt'].browse(att.id)
                for vals in (
                    {'actual_hours': 99.0},
                    {'actual_grams': 500.0},
                    {'estimated_hours': 9.0},
                    {'estimated_grams': 300.0},
                    {'operator_id': self.owner_a.id},
                    {'failure_tag': 'adhesion'},
                    {'failure_notes': 'Réécrit après coup'},
                ):
                    with self.assertRaisesRegex(AccessError, 'journal de production'):
                        target.write(vals)
            att.invalidate_recordset()
            self.assertEqual(att.actual_hours, hours_before)
            self.assertEqual(att.actual_grams, 0.0)
            self.assertFalse(att.failure_notes)
            # The workshop can still talk about a finished attempt: chatter stays open.
            for env_actor in (op_env, production_env, manager_env, owner_env):
                posted = env_actor['alter3d.print.attempt'].browse(att.id).message_post(
                    body='Contrôle visuel fait')
                self.assertTrue(posted, 'chatter must stay open on a %s attempt' % outcome)
            att.invalidate_recordset()
            self.assertEqual(att.actual_hours, hours_before, 'chatter posts must not alter the attempt')

    def test_07_per_gram_pricing_multi_printer_delay_buffer_and_piece_qc_checklist(self):
        """Wave 6B: Per-gram pricing + floor check, multi-printer parallel hours + 30% buffer, and per-piece QC checklist."""
        owner_env = self._as_user(self.owner_a, self.company_a)
        sales_env = self._as_user(self.sales_a, self.company_a)
        op_env = self._as_user(self.operator_a, self.company_a)

        so = sales_env['sale.order'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'partner_id': self.customer_a.id,
            'order_line': [Command.create({
                'product_id': self.print_service_a.id,
                'name': 'Série Engrenages PA-CF',
                'product_uom_qty': 4.0,
                'alter3d_pe_is_print_line': True,
                'alter3d_pe_filament_grams': 200.0,
                'alter3d_pe_purge_grams': 20.0,
                'alter3d_pe_print_hours': 24.0,
                'alter3d_plate_count': 5,
                'alter3d_longest_plate_hours': 7.0,
                'alter3d_assigned_printers_count': 2,
                'alter3d_delay_safety_buffer_pct': 30.0,
                'alter3d_pe_setup_fee_dzd': 300.0,
                'alter3d_pe_design_fee_dzd': 200.0,
                'alter3d_price_per_gram_dzd': 45.0,
            })],
        })
        line = so.order_line[0]
        # (200 + 20) * 45 + 300 + 200 = 9900 + 500 = 10400.0 DA
        self.assertAlmostEqual(line.price_unit, 10400.0, places=2)
        # SEC-L5: every plate pays one 0.25h changeover (QUOTE-GRAM-MULTI-PRINTER-01).
        # Parallel: max(7.0, (24.0 + 5 * 0.25) / 2) = 12.625 -> 12.62h; Buffered: 12.62 * 1.30 = 16.41h; Days: ceil(16.41 / 16) = 2
        self.assertAlmostEqual(line.alter3d_parallel_print_hours, 12.62, places=2)
        self.assertAlmostEqual(line.alter3d_buffered_print_hours, 16.41, places=2)
        self.assertEqual(line.alter3d_estimated_workshop_days, 2)
        self.assertEqual(so.alter3d_estimated_delay_label, '2 jours ouvrés')
        self.assertFalse(so.alter3d_show_delay_on_pdf)

        # Floor guard still blocks non-privileged Sales when gram rate drops below cost floor
        with self.assertRaises(ValidationError):
            line.write({'alter3d_price_per_gram_dzd': 1.0})

        owner_env['sale.order'].browse(so.id).action_confirm()
        jobs = owner_env['sale.order'].browse(so.id).action_create_print_jobs()
        self.assertEqual(len(jobs), 1)
        job = jobs[0]
        job.action_generate_piece_checklist()
        self.assertEqual(len(job.piece_check_ids), 4)
        # Idempotent second click does not duplicate rows
        job.action_generate_piece_checklist()
        self.assertEqual(len(job.piece_check_ids), 4)

        first_piece = op_env['alter3d.print.job.piece.check'].browse(job.piece_check_ids[0].id)
        first_piece.write({'is_printed': True, 'is_qc_ok': True})
        self.assertEqual(first_piece.checked_by.id, self.operator_a.id)
        self.assertTrue(first_piece.checked_at)

        # Forging another user's checked_by is blocked
        with self.assertRaises(AccessError):
            first_piece.write({'checked_by': self.owner_a.id})
