import base64
from datetime import timedelta
import json

from odoo import Command, api, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged

from odoo.addons.alter3d_security.tests.common_rc import assert_state_unchanged


@tagged('post_install', '-at_install')
class TestPhase18EndToEnd(TransactionCase):
    """P18-01..P18-04 Multi-Role End-to-End Business Acceptance Scenarios Across Phases 1-16."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.co_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.co_b = cls.env.ref('alter3d_core.company_alter_candle_synthetic')
        dz_country = cls.env.ref('base.dz', raise_if_not_found=False)

        for co in (cls.co_a, cls.co_b):
            if dz_country and co.country_id != dz_country:
                co.write({'country_id': dz_country.id})
            if co.alter3d_fiscal_mode != 'standard_private':
                co.write({'alter3d_fiscal_mode': 'standard_private'})
            if hasattr(co, '_alter3d_chart_ref') and not co._alter3d_chart_ref('l10n_dz_411'):
                cls.env['account.chart.template'].try_loading('dz', company=co, install_demo=False)
            if hasattr(co, '_alter3d_apply_scf_fixups'):
                co._alter3d_apply_scf_fixups()
            if hasattr(co, '_alter3d_ensure_custody_journals'):
                co._alter3d_ensure_custody_journals()

        cls.env['stock.warehouse']._bootstrap_company_warehouses_and_zones()
        cls.wh_a = cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.co_a.id)], order='is_alter3d_main_warehouse desc, id asc', limit=1
        )
        cls.wh_b = cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.co_b.id)], order='is_alter3d_main_warehouse desc, id asc', limit=1
        )

        Users = cls.env['res.users'].with_context(no_reset_password=True)
        cls.owner = Users.create({
            'name': 'P18 Operational Owner',
            'login': 'p18.owner@synthetic.alter3d.local',
            'email': 'p18.owner@synthetic.alter3d.local',
            'company_id': cls.co_a.id,
            'company_ids': [Command.set([cls.co_a.id, cls.co_b.id])],
            'group_ids': [Command.set([cls.env.ref('alter3d_security.group_alter3d_owner').id])],
        })
        cls.sales_a = Users.create({
            'name': 'P18 Sales Staff',
            'login': 'p18.sales@synthetic.alter3d.local',
            'email': 'p18.sales@synthetic.alter3d.local',
            'company_id': cls.co_a.id,
            'company_ids': [Command.set([cls.co_a.id])],
            'group_ids': [Command.set([cls.env.ref('alter3d_security.group_alter3d_sales').id])],
        })
        cls.operator_a = Users.create({
            'name': 'P18 Printer Operator',
            'login': 'p18.operator@synthetic.alter3d.local',
            'email': 'p18.operator@synthetic.alter3d.local',
            'company_id': cls.co_a.id,
            'company_ids': [Command.set([cls.co_a.id])],
            'group_ids': [Command.set([cls.env.ref('alter3d_security.group_alter3d_printer_operator').id])],
        })
        cls.shipping_a = Users.create({
            'name': 'P18 Shipping Staff',
            'login': 'p18.shipping@synthetic.alter3d.local',
            'email': 'p18.shipping@synthetic.alter3d.local',
            'company_id': cls.co_a.id,
            'company_ids': [Command.set([cls.co_a.id])],
            'group_ids': [Command.set([cls.env.ref('alter3d_security.group_alter3d_shipping').id])],
        })

    def _as(self, user, company, extra_companies=()):
        allowed = [company.id] + [c.id for c in extra_companies if c.id != company.id]
        return api.Environment(self.env.cr, user.id, {'allowed_company_ids': allowed})

    def _stock_in_via_request(self, owner_env, company, warehouse, product, qty, lot=False):
        sreq = owner_env['alter3d.stock.request'].with_company(company.id).create({
            'company_id': company.id,
            'warehouse_id': warehouse.id,
            'location_id': warehouse.lot_stock_id.id,
            'request_type': 'adjustment',
            'reason': f'P18 E2E initial stock for {product.display_name}',
            'line_ids': [Command.create({
                'product_id': product.id,
                'lot_id': lot.id if lot else False,
                'counted_qty': qty,
            })],
        })
        sreq.action_submit()
        sreq.action_approve_and_post()
        return sreq

    def test_01_p18_client_piece_to_print_spool_yalidine_whatsapp(self):
        """P18-01 Scenario 1: Customer -> Client Piece Bon de Reception -> Print Job -> Spool -> Yalidine -> WhatsApp."""
        owner_env = self._as(self.owner, self.co_a)
        sales_env = self._as(self.sales_a, self.co_a)
        op_env = self._as(self.operator_a, self.co_a)
        ship_env = self._as(self.shipping_a, self.co_a)

        # 1. Sales registers Customer & grants R-21 transactional WhatsApp order updates
        cust = sales_env['res.partner'].with_company(self.co_a.id).create({
            'name': 'Client Mécanique Blida (Synthetic)',
            'company_id': self.co_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0552102030',
            'street': '24 Boulevard Larbi Tebessi, Blida',
            'alter3d_first_source': 'whatsapp',
        })
        cust.action_wa_grant_order_updates()

        # 2. Sales logs physical piece custody (INTAKE-01) & renders Bon de Reception A4
        piece = sales_env['alter3d.client.piece'].with_company(self.co_a.id).create({
            'company_id': self.co_a.id,
            'partner_id': cust.id,
            'piece_name': 'Pignon Pompe Industrielle',
            'intake_purpose': 'print_copy',
            'quantity': 1,
            'declared_value_dzd': 15000.0,
            'is_fragile_disclaimer_accepted': True,
            'intake_condition_notes': 'Deux dents usées, alésage intact',
        })
        piece.action_mark_received()
        self.assertEqual(piece.state, 'received')
        self.assertTrue(piece.barcode.startswith('ALTER-PCS-'))

        html_bytes, _ = self.env['ir.actions.report']._render_qweb_html(
            'alter3d_documents.report_client_piece_reception_a4',
            piece.ids,
        )
        html_text = html_bytes.decode('utf-8', errors='ignore')
        self.assertIn(piece.name, html_text)
        self.assertIn('Pignon Pompe Industrielle', html_text)

        # 3. Prepare filament product, lot, 2-step stock, and 0g spool activation
        uom_gram = self.env.ref('uom.product_uom_gram')
        pla_prod = owner_env['product.product'].with_company(self.co_a.id).create({
            'name': 'P18 PLA Pro Grey (g)',
            'type': 'consu',
            'is_storable': True,
            'tracking': 'lot',
            'uom_id': uom_gram.id,
            'company_id': self.co_a.id,
            'alter3d_catalog_type': 'filament',
            'alter3d_material_type': 'pla',
            'standard_price': 4.0,
            'list_price': 6.5,
            'taxes_id': [Command.clear()],
        })
        pla_lot = owner_env['stock.lot'].with_company(self.co_a.id).create({
            'name': 'P18-LOT-PLA-01',
            'product_id': pla_prod.id,
            'company_id': self.co_a.id,
        })
        self._stock_in_via_request(owner_env, self.co_a, self.wh_a, pla_prod, 1000.0, lot=pla_lot)

        spool = owner_env['alter3d.filament.spool'].with_company(self.co_a.id).create({
            'company_id': self.co_a.id,
            'product_id': pla_prod.id,
            'lot_id': pla_lot.id,
            'warehouse_id': self.wh_a.id,
            'material_type': 'PLA',
            'color_name': 'Industrial Grey',
            'initial_net_grams': 1000.0,
            'tare_weight_grams': 210.0,
            'spool_purchase_cost_dzd': 4000.0,
            'unit_cost_per_g': 4.0,
        })
        # Standalone operator activation from Stock without an approved job/request is strictly refused (Bug 1)
        with self.assertRaises(AccessError):
            op_env['alter3d.filament.spool'].browse(spool.id).action_activate()
        self.assertEqual(spool.state, 'sealed')
        owner_env['alter3d.filament.spool'].browse(spool.id).action_activate()
        self.assertEqual(spool.state, 'active')
        self.assertEqual(spool.remaining_grams, 1000.0)

        # 4. Upload .3mf vault asset, confirm 0% TVA order, Owner-verify payment, spawn Print Job
        svc_prod = owner_env['product.product'].with_company(self.co_a.id).create({
            'name': 'P18 Service Reproduction 3D',
            'type': 'service',
            'company_id': self.co_a.id,
            'alter3d_catalog_type': 'print_service',
            'list_price': 4500.0,
            'taxes_id': [Command.clear()],
        })
        cad_asset = owner_env['alter3d.file.asset'].with_company(self.co_a.id).create({
            'name': 'pignon_pompe_v1.3mf',
            'company_id': self.co_a.id,
            'res_model': 'res.partner',
            'res_id': cust.id,
            'asset_kind': 'cad_3mf',
            'file_format': '3mf',
            'estimated_grams': 110.0,
            'estimated_hours': 2.5,
            'nozzle_hint': '0.4',
            'draft_filename': 'pignon_pompe_v1.3mf',
            'draft_file_data': base64.b64encode(b'P18_SYNTHETIC_3MF_PAYLOAD').decode('ascii'),
        })
        cad_asset.action_approve()

        so = sales_env['sale.order'].with_company(self.co_a.id).create({
            'partner_id': cust.id,
            'company_id': self.co_a.id,
            'alter3d_order_channel': 'whatsapp',
            'order_line': [Command.create({
                'product_id': svc_prod.id,
                'product_uom_qty': 1.0,
                'alter3d_pe_is_print_line': True,
                'alter3d_pe_design_asset_id': cad_asset.id,
                'alter3d_pe_filament_grams': 110.0,
                'alter3d_pe_purge_grams': 10.0,
                'alter3d_pe_print_hours': 2.5,
                'price_unit': 4800.0,
                'tax_ids': [Command.clear()],
            })],
        })
        so.action_confirm()
        self.assertEqual(so.amount_tax, 0.0)

        pay = sales_env['alter3d.sale.payment'].with_company(self.co_a.id).create({
            'order_id': so.id,
            'kind': 'balance',
            'method': 'baridimob',
            'amount': 4800.0,
            'reference': 'BMOB-P18-001',
        })
        owner_env['alter3d.sale.payment'].browse(pay.id).action_owner_verify()
        self.assertEqual(so.alter3d_balance_due, 0.0)

        jobs = owner_env['sale.order'].browse(so.id).action_create_print_jobs()
        job = jobs[0]
        sales_env['alter3d.client.piece'].browse(piece.id).write({
            'sale_order_id': so.id,
            'print_job_id': job.id,
        })
        sales_env['alter3d.client.piece'].browse(piece.id).action_start_work()

        # 5. Operator executes Print Job & atomic spool deduction; verify PII/cost blindfolds
        job.action_approve_design()
        job.action_assign_operator(self.operator_a.id)
        job.action_queue()

        job_as_op = op_env['alter3d.print.job'].browse(job.id)
        with self.assertRaises(AccessError):
            job_as_op.read(['partner_id'])
        with self.assertRaises(AccessError):
            job_as_op.read(['actual_total_cost_dzd'])

        att = op_env['alter3d.print.attempt'].search([('job_id', '=', job.id)], limit=1)
        att.action_start_printing()
        op_env['alter3d.filament.spool'].browse(spool.id).action_consume_grams(
            grams=124.0,
            job=job.id,
            attempt=att.id,
            estimated_grams=120.0,
            idempotency_key='P18-E2E-CONSUME-01',
        )
        spool.invalidate_recordset(['remaining_grams', 'consumed_grams'])
        self.assertAlmostEqual(spool.remaining_grams, 876.0, places=2)

        att.action_mark_succeeded(actual_grams=124.0, actual_hours=2.4)
        if job.postproc_ids:
            job_as_op.action_complete_postproc()
        op_env['alter3d.print.quality.check'].with_company(self.co_a.id).create({
            'job_id': job.id,
            'attempt_id': att.id,
            'dimensional_ok': True,
            'surface_ok': True,
            'result': 'pass',
        })
        job_as_op.action_mark_ready()
        self.assertEqual(job.state, 'ready')

        # Return physical piece cleanly with barcode verification
        sales_env['alter3d.client.piece'].browse(piece.id).action_mark_ready_for_return()
        sales_env['alter3d.client.piece'].browse(piece.id).action_return_to_customer(
            scanned_barcode=piece.barcode,
            recipient_name=cust.name,
            exit_condition_notes='Pièce rendue intacte avec copie 3D',
            work_summary='Numérisation et impression PLA Pro terminées',
        )
        self.assertEqual(piece.state, 'returned')

        # 6. Shipping books Yalidine Home parcel & dispatches WhatsApp tracking notification
        yal_acc = owner_env['alter3d.courier.account'].search([
            ('company_id', '=', self.co_a.id),
            ('courier_code', '=', 'yalidine'),
        ], limit=1)
        if not yal_acc:
            yal_acc = owner_env['alter3d.courier.account'].with_company(self.co_a.id).create({
                'name': 'P18 Yalidine Dry-Run',
                'company_id': self.co_a.id,
                'courier_code': 'yalidine',
                'is_default': True,
            })
            yal_acc.action_seed_58_wilaya_tariffs()

        w09 = self.env.ref('alter3d_shipping.dz_wilaya_09')
        shp = ship_env['alter3d.shipment'].with_company(self.co_a.id).create({
            'company_id': self.co_a.id,
            'courier_account_id': yal_acc.id,
            'sale_order_id': so.id,
            'print_job_id': job.id,
            'partner_id': cust.id,
            'recipient_name': cust.name,
            'recipient_phone': '0552102030',
            'delivery_type': 'home',
            'wilaya_id': w09.id,
            'street_address': '24 Boulevard Larbi Tebessi, Blida',
            'order_product_amount_dzd': 4800.0,
            'is_cod': False,
        })
        shp.action_book_shipment()
        self.assertEqual(shp.state, 'booked')
        self.assertTrue(shp.has_bordereau)
        self.assertTrue(shp.tracking_number)

        wa_msg = ship_env['alter3d.shipment'].browse(shp.id).action_send_wa_bordereau_tracking()
        self.assertTrue(wa_msg)
        self.assertEqual(
            self.env['alter3d.audit.log'].verify_company_chain(self.co_a),
            self.env['alter3d.audit.log'].sudo().search_count([('company_id', '=', self.co_a.id)]),
        )

    def test_02_p18_alimentaire_petg_mold_50pct_deposit_and_cacqe_qr_label(self):
        """P18-01 Scenario 2: Alimentaire PETG Mold -> PRO-03 50% Deposit Gate -> CACQE QR Label (+ Non-Food Refusal)."""
        owner_env = self._as(self.owner, self.co_a)
        uom_gram = self.env.ref('uom.product_uom_gram')
        uom_unit = self.env.ref('uom.product_uom_unit')

        cust = owner_env['res.partner'].with_company(self.co_a.id).create({
            'name': 'Chocolaterie Artisanale Alger (Synthetic)',
            'company_id': self.co_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0553445566',
        })

        petg_sheet = owner_env['product.product'].with_company(self.co_a.id).create({
            'name': 'Feuille PETG Cristal Alimentaire 0.8mm (g)',
            'type': 'consu',
            'is_storable': True,
            'tracking': 'lot',
            'uom_id': uom_gram.id,
            'company_id': self.co_a.id,
            'is_food_contact': True,
            'food_grade_cert_ref': 'CACQE-DZ-16-299-PETG-SHEET',
            'standard_price': 2.8,
            'taxes_id': [Command.clear()],
        })
        petg_lot = owner_env['stock.lot'].with_company(self.co_a.id).create({
            'name': 'LOT-PETG-FOOD-P18',
            'product_id': petg_sheet.id,
            'company_id': self.co_a.id,
            'is_food_contact': True,
            'food_grade_cert_ref': 'CACQE-DZ-16-299-LOT-88',
        })
        self._stock_in_via_request(owner_env, self.co_a, self.wh_a, petg_sheet, 2000.0, lot=petg_lot)

        fg_mold_prod = owner_env['product.product'].with_company(self.co_a.id).create({
            'name': 'Moule Chocolat Tablette Alger (Unit)',
            'type': 'consu',
            'is_storable': True,
            'uom_id': uom_unit.id,
            'company_id': self.co_a.id,
            'is_food_contact': True,
            'food_grade_cert_ref': 'CACQE-DZ-16-299-MOLD-FG',
            'list_price': 20000.0,
            'taxes_id': [Command.clear()],
        })

        master = owner_env['alter3d.mold.master'].with_company(self.co_a.id).create({
            'name': 'P18 Food-Grade Chocolate Buck',
            'company_id': self.co_a.id,
            'mold_family': 'thermoformed_plastic',
            'master_method': 'sla_resin',
            'draft_angle_deg': 3.0,
            'vent_holes_count': 12,
            'is_food_contact': True,
            'food_grade_cert_ref': 'CACQE-DZ-16-299-MASTER-01',
            'ip_ownership': 'client_exclusive',
            'exclusive_partner_id': cust.id,
        })
        master.action_mark_ready()

        so = owner_env['sale.order'].with_company(self.co_a.id).create({
            'partner_id': cust.id,
            'company_id': self.co_a.id,
            'order_line': [Command.create({
                'product_id': fg_mold_prod.id,
                'product_uom_qty': 2.0,
                'price_unit': 20000.0,
                'tax_ids': [Command.clear()],
            })],
        })
        so.action_confirm()
        self.assertEqual(so.amount_total, 40000.0)

        mold_job = owner_env['alter3d.mold.job'].with_company(self.co_a.id).create({
            'company_id': self.co_a.id,
            'mold_family': 'thermoformed_plastic',
            'thermo_sheet_polymer': 'petg',
            'is_commercial': True,
            'partner_id': cust.id,
            'sale_order_id': so.id,
            'selling_price_dzd': 40000.0,
            'master_id': master.id,
            'ip_ownership': 'client_exclusive',
            'is_food_contact': True,
            'warehouse_id': self.wh_a.id,
            'primary_material_product_id': petg_sheet.id,
            'primary_material_lot_id': petg_lot.id,
            'planned_primary_grams': 450.0,
            'finished_mold_product_id': fg_mold_prod.id,
            'molds_planned_qty': 2,
            'create_reusable_tooling': True,
        })

        # PRO-03 Gate: Refuse starting mold fabrication before >= 50% verified deposit (RC-5)
        assert_state_unchanged(
            self,
            owner_env,
            ['alter3d.mold.job'],
            mold_job.action_lock_master_and_deposit,
        )
        self.assertEqual(mold_job.state, 'draft')

        # Record & Owner-verify exact 50% deposit (20,000 DA on 40,000 DA)
        dep = owner_env['alter3d.sale.payment'].with_company(self.co_a.id).create({
            'order_id': so.id,
            'kind': 'deposit',
            'method': 'ccp',
            'amount': 20000.0,
            'reference': 'CCP-DEP-50PCT',
        })
        dep.action_owner_verify()

        mold_job.action_lock_master_and_deposit()
        mold_job.action_pour_or_form()
        mold_job.action_mark_curing()
        mold_job.action_demold_qc()
        mold_job.action_complete_mold_job(produced_qty=2)
        self.assertEqual(mold_job.state, 'completed')
        self.assertTrue(mold_job.tooling_id)

        tooling = mold_job.tooling_id
        self.assertTrue(tooling.is_food_contact)
        rep_act = tooling.action_print_food_grade_qr_label()
        self.assertEqual(rep_act['type'], 'ir.actions.report')
        qr_html_bytes, _ = self.env['ir.actions.report']._render_qweb_html(
            'alter3d_documents.report_food_grade_qr_label',
            tooling.ids,
        )
        qr_html = qr_html_bytes.decode('utf-8', errors='ignore')
        self.assertIn('CACQE-DZ-16-299', qr_html)

        # PRO-11 Hard Refusal: Non-food tooling MUST fail CACQE QR label generation!
        non_food_tooling = owner_env['alter3d.mold.tooling'].with_company(self.co_a.id).create({
            'name': 'Non-Food Concrete Planter Mold',
            'company_id': self.co_a.id,
            'mold_family': 'platinum_silicone',
            'is_food_contact': False,
        })
        with self.assertRaises(ValidationError):
            non_food_tooling.action_print_food_grade_qr_label()
        with self.assertRaises(ValidationError):
            self.env['ir.actions.report']._render_qweb_html(
                'alter3d_documents.report_food_grade_qr_label',
                non_food_tooling.ids,
            )

    def test_03_p18_candle_mts_intercompany_loan_ai_proposal_and_dual_margin_kpi(self):
        """P18-01 Scenario 3: Alter Candle MTS Batch + R-12 Loan + AI Draft Proposal + PRO-05 Dual Margin KPI."""
        owner_dual_env = self._as(self.owner, self.co_a, extra_companies=(self.co_b,))
        owner_b_env = self._as(self.owner, self.co_b, extra_companies=(self.co_a,))

        # 1. R-12 Inter-Company Loan from Alter 3D Print -> Alter Candle (balanced books on both sides)
        ico = owner_dual_env['alter3d.intercompany.entry'].with_company(self.co_a.id).create({
            'company_id': self.co_a.id,
            'counterparty_company_id': self.co_b.id,
            'kind': 'loan',
            'settlement_method': 'bank',
            'amount': 95000.0,
            'description': 'P18 E2E Seed Working Capital Loan to Alter Candle',
        })
        ico.action_record_loan()
        self.assertEqual(ico.state, 'posted')
        self.assertEqual(ico.move_id.state, 'posted')
        self.assertEqual(ico.counter_move_id.state, 'posted')
        self.assertEqual(ico.move_id.company_id, self.co_a)
        self.assertEqual(ico.counter_move_id.company_id, self.co_b)

        # 2. Alter Candle MTS Batch (50 candles, <= 12% fragrance) + Cross-Company Isolation Proof
        if not self.co_b.alter3d_candles_enabled:
            owner_b_env['res.company'].browse(self.co_b.id).action_alter3d_enable_candles()

        uom_gram = self.env.ref('uom.product_uom_gram')
        uom_unit = self.env.ref('uom.product_uom_unit')
        candle_fg = owner_b_env['product.product'].with_company(self.co_b.id).create({
            'name': 'P18 Bougie Jasmin d\'Alger 200g',
            'type': 'consu',
            'is_storable': True,
            'tracking': 'lot',
            'uom_id': uom_unit.id,
            'company_id': self.co_b.id,
            'list_price': 2600.0,
            'standard_price': 800.0,
            'taxes_id': [Command.clear()],
        })
        wax_p = owner_b_env['product.product'].with_company(self.co_b.id).create({
            'name': 'P18 Cire Soja (g)', 'type': 'consu', 'is_storable': True,
            'uom_id': uom_gram.id, 'company_id': self.co_b.id, 'standard_price': 2.0, 'taxes_id': [Command.clear()],
        })
        frag_p = owner_b_env['product.product'].with_company(self.co_b.id).create({
            'name': 'P18 Parfum Jasmin (g)', 'type': 'consu', 'is_storable': True,
            'uom_id': uom_gram.id, 'company_id': self.co_b.id, 'standard_price': 16.0, 'taxes_id': [Command.clear()],
        })
        wick_p = owner_b_env['product.product'].with_company(self.co_b.id).create({
            'name': 'P18 Mèche ECO-8', 'type': 'consu', 'is_storable': True,
            'uom_id': uom_unit.id, 'company_id': self.co_b.id, 'standard_price': 25.0, 'taxes_id': [Command.clear()],
        })
        jar_p = owner_b_env['product.product'].with_company(self.co_b.id).create({
            'name': 'P18 Pot Verre', 'type': 'consu', 'is_storable': True,
            'uom_id': uom_unit.id, 'company_id': self.co_b.id, 'standard_price': 150.0, 'taxes_id': [Command.clear()],
        })
        self._stock_in_via_request(owner_b_env, self.co_b, self.wh_b, wax_p, 20000.0)
        self._stock_in_via_request(owner_b_env, self.co_b, self.wh_b, frag_p, 2500.0)
        self._stock_in_via_request(owner_b_env, self.co_b, self.wh_b, wick_p, 200.0)
        self._stock_in_via_request(owner_b_env, self.co_b, self.wh_b, jar_p, 200.0)

        bom = owner_b_env['mrp.bom'].with_company(self.co_b.id).create({
            'product_tmpl_id': candle_fg.product_tmpl_id.id,
            'product_id': candle_fg.id,
            'product_qty': 1.0,
            'company_id': self.co_b.id,
            'bom_line_ids': [
                Command.create({'product_id': wax_p.id, 'product_qty': 200.0}),
                Command.create({'product_id': frag_p.id, 'product_qty': 18.0}),
                Command.create({'product_id': wick_p.id, 'product_qty': 1.0}),
                Command.create({'product_id': jar_p.id, 'product_qty': 1.0}),
            ],
        })
        c_mold = owner_b_env['alter3d.mold.tooling'].with_company(self.co_b.id).create({
            'name': 'P18 Clamshell PC Candle Mold',
            'company_id': self.co_b.id,
            'mold_family': 'rigid_clamshell_pc',
            'max_cycles': 400,
        })
        batch = owner_b_env['alter3d.candle.batch'].with_company(self.co_b.id).create({
            'company_id': self.co_b.id,
            'product_id': candle_fg.id,
            'bom_id': bom.id,
            'qty': 50.0,
            'wax_product_id': wax_p.id,
            'fragrance_product_id': frag_p.id,
            'wick_product_id': wick_p.id,
            'jar_product_id': jar_p.id,
            'wax_qty': 10000.0,
            'fragrance_qty': 900.0,
            'wick_size': 'eco_8',
            'cure_hours': 0.01,
            'unit_sale_price_dzd': 2600.0,
            'mold_id': c_mold.id,
        })
        batch.action_confirm()
        batch.action_produce()
        self.assertEqual(batch.state, 'curing')
        self.assertEqual(c_mold.cycle_count, 1)

        # Backdate cure_ready_at slightly via batch token to test full Ready release cleanly
        from odoo.addons.alter3d_candles.models.candle_batch import BATCH_TOKEN
        batch._write_batch_guarded(
            {'cure_ready_at': fields.Datetime.now() - timedelta(minutes=5)},
            _token=BATCH_TOKEN,
        )
        batch.action_mark_ready()
        self.assertEqual(batch.state, 'ready')
        self.assertEqual(batch.good_qty, 50.0)

        # Alter 3D Printer Operator is strictly refused access to Alter Candle batch
        op_env_a = self._as(self.operator_a, self.co_a)
        with self.assertRaises(AccessError):
            op_env_a['alter3d.candle.batch'].browse(batch.id).read(['name'])

        # 3. Phase 16 Darja AI Co-Pilot Draft Proposal -> Human Approval -> Confirmed Order -> PRO-05 Dual Margin KPI
        cust_a = owner_dual_env['res.partner'].with_company(self.co_a.id).create({
            'name': 'B2B Design Studio Oran (Synthetic)',
            'company_id': self.co_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
        })
        prod_a = owner_dual_env['product.product'].with_company(self.co_a.id).create({
            'name': 'Pack Bobines PETG Pro (Synthetic)',
            'type': 'consu',
            'company_id': self.co_a.id,
            'standard_price': 10000.0,
            'list_price': 18000.0,
            'taxes_id': [Command.clear()],
        })

        proposal = owner_dual_env['alter3d.ai.proposal'].with_company(self.co_a.id).create({
            'company_id': self.co_a.id,
            'proposal_type': 'draft_quotation',
            'summary': 'Devis brouillon proposé par Darja Co-Pilot',
            'payload_json': json.dumps({
                'partner_id': cust_a.id,
                'order_channel': 'whatsapp',
                'is_cod': False,
                'lines': [{'product_id': prod_a.id, 'qty': 2.0, 'price_unit': 18000.0}],
            }),
            'idempotency_key': 'P18-E2E-AIP-01',
        })
        self.assertEqual(proposal.state, 'draft')

        # AI self-approval context is strictly refused
        with self.assertRaises(AccessError):
            proposal.with_context(ai_auto_approve=True).action_approve_and_execute()

        exec_res = proposal.action_approve_and_execute(decision_note='Approved by Owner in P18 E2E')
        self.assertEqual(proposal.state, 'approved_executed')
        self.assertEqual(exec_res['executed_model'], 'sale.order')

        ai_so = owner_dual_env['sale.order'].browse(exec_res['executed_res_id'])
        self.assertEqual(ai_so.state, 'draft')
        ai_so.order_line.write({'tax_ids': [Command.clear()]})
        ai_so.action_confirm()
        self.assertGreater(ai_so.alter3d_margin_preview_offbooks, ai_so.alter3d_margin_preview_official_tva)

        # 4. Phase 15 Consolidated & Financial BI Reconciliation + Sales/Operator Refusal
        snap_cons = owner_dual_env['alter3d.kpi.snapshot'].action_generate_snapshot(
            dashboard_scope='consolidated',
            company_id=self.co_a.id,
        )
        self.assertGreater(snap_cons.orders_confirmed_value_dzd, 0.0)
        self.assertGreater(snap_cons.pro05_margin_offbooks_dzd, snap_cons.pro05_margin_official_tva_dzd)
        self.assertGreaterEqual(snap_cons.candle_units_good_qty, 50.0)

        sales_env_a = self._as(self.sales_a, self.co_a)
        with self.assertRaises(AccessError):
            sales_env_a['alter3d.kpi.snapshot'].browse(snap_cons.id).read(['pro05_margin_offbooks_dzd'])
        with self.assertRaises(AccessError):
            sales_env_a['alter3d.kpi.snapshot'].action_generate_snapshot(dashboard_scope='financial')
