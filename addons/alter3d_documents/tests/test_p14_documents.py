import base64
import io
import struct
import zipfile

from odoo import Command, api, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.service.model import call_kw
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.mail.tools.discuss import Store

from odoo.addons.alter3d_documents.models.brand_svg_renderer import (
    amount_to_french_dinars,
    format_dzd,
    format_qty,
    render_brand_svg_pages,
)

from odoo.addons.alter3d_security.tests.common_rc import (
    assert_all_write_routes_refused,
    assert_company_validator_reflection,
    assert_refused,
    assert_state_unchanged,
    assert_two_company_isolation,
)


_PNG_1X1_B64 = (
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=='
)
_PNG_1X1_ALT_B64 = (
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aF9sAAAAASUVORK5CYII='
)


def _build_box_binary_stl(lx=10.0, ly=10.0, lz=10.0):
    """Build a watertight axis-aligned box [0..lx]x[0..ly]x[0..lz] in binary STL."""
    v = [
        (0.0, 0.0, 0.0),
        (lx, 0.0, 0.0),
        (lx, ly, 0.0),
        (0.0, ly, 0.0),
        (0.0, 0.0, lz),
        (lx, 0.0, lz),
        (lx, ly, lz),
        (0.0, ly, lz),
    ]
    tris = [
        (0, 2, 1), (0, 3, 2),  # bottom (z=0)
        (4, 5, 6), (4, 6, 7),  # top (z=lz)
        (0, 1, 5), (0, 5, 4),  # front (y=0)
        (1, 2, 6), (1, 6, 5),  # right (x=lx)
        (2, 3, 7), (2, 7, 6),  # back (y=ly)
        (3, 0, 4), (3, 4, 7),  # left (x=0)
    ]
    buf = bytearray(b'ALTER3D SYNTHETIC WATERBOX STL'.ljust(80, b' '))
    buf.extend(struct.pack('<I', len(tris)))
    for i0, i1, i2 in tris:
        p0, p1, p2 = v[i0], v[i1], v[i2]
        buf.extend(struct.pack('<12fH', 0.0, 0.0, 0.0, *p0, *p1, *p2, 0))
    return bytes(buf)


def _build_box_3mf(lx=20.0, ly=10.0, lz=10.0, zip_slip=False):
    """Build a valid 3MF archive with 3D/3dmodel.model mesh (or malicious zip-slip entry)."""
    verts = [
        (0.0, 0.0, 0.0),
        (lx, 0.0, 0.0),
        (lx, ly, 0.0),
        (0.0, ly, 0.0),
        (0.0, 0.0, lz),
        (lx, 0.0, lz),
        (lx, ly, lz),
        (0.0, ly, lz),
    ]
    tris = [
        (0, 2, 1), (0, 3, 2),
        (4, 5, 6), (4, 6, 7),
        (0, 1, 5), (0, 5, 4),
        (1, 2, 6), (1, 6, 5),
        (2, 3, 7), (2, 7, 6),
        (3, 0, 4), (3, 4, 7),
    ]
    v_xml = ''.join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in verts)
    t_xml = ''.join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in tris)
    model_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
        '<resources><object id="1" type="model"><mesh>'
        f'<vertices>{v_xml}</vertices><triangles>{t_xml}</triangles>'
        '</mesh></object></resources><build><item objectid="1"/></build></model>'
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('3D/3dmodel.model', model_xml.encode('utf-8'))
        if zip_slip:
            zf.writestr('../escape.txt', b'malicious')
    return out.getvalue()


@tagged('post_install', '-at_install')
class TestPhase14Documents(TransactionCase):
    """Phase 14 (P14-01..05, R-06, R-22, INTAKE-01, PRODUCT-MEDIA-01, PRO-10/11, MOLD-CALC-01, RC-1..9)."""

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
        cls.group_production = cls.env.ref('alter3d_security.group_alter3d_production')
        cls.group_operator = cls.env.ref('alter3d_security.group_alter3d_printer_operator')
        cls.group_technician = cls.env.ref('alter3d_security.group_alter3d_technician')
        cls.group_shipping = cls.env.ref('alter3d_security.group_alter3d_shipping')
        cls.group_finance = cls.env.ref('alter3d_security.group_alter3d_finance')

        Users = cls.env['res.users']
        cls.owner_a = Users.create({
            'name': 'P14 Owner A',
            'login': 'p14_owner_a',
            'email': 'p14.owner.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_b = Users.create({
            'name': 'P14 Owner B',
            'login': 'p14_owner_b',
            'email': 'p14.owner.b@synthetic.alter3d.local',
            'company_id': cls.company_b.id,
            'company_ids': [Command.set([cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_dual = Users.create({
            'name': 'P14 Owner Dual',
            'login': 'p14_owner_dual',
            'email': 'p14.owner.dual@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id, cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.manager_a = Users.create({
            'name': 'P14 Manager A',
            'login': 'p14_manager_a',
            'email': 'p14.mgr.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_manager.id])],
        })
        cls.sales_a = Users.create({
            'name': 'P14 Sales A',
            'login': 'p14_sales_a',
            'email': 'p14.sales.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_sales.id])],
        })
        cls.operator_a = Users.create({
            'name': 'P14 Operator A',
            'login': 'p14_operator_a',
            'email': 'p14.op.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_operator.id])],
        })
        cls.production_a = Users.create({
            'name': 'P14 Production A',
            'login': 'p14_production_a',
            'email': 'p14.prod.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_production.id])],
        })
        cls.finance_a = Users.create({
            'name': 'P14 Finance A',
            'login': 'p14_finance_a',
            'email': 'p14.fin.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_finance.id])],
        })
        cls.technician_a = Users.create({
            'name': 'P14 Technician A',
            'login': 'p14_technician_a',
            'email': 'p14.tech.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_technician.id])],
        })

        cls.settings.with_user(cls.admin_user).write({
            'primary_security_admin_user_id': cls.owner_a.id,
        })

        Partner = cls.env['res.partner']
        cls.customer_a = Partner.with_company(cls.company_a.id).create({
            'name': 'P14 Customer Alpha',
            'company_id': cls.company_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0551234501',
        })
        cls.customer_b = Partner.with_company(cls.company_b.id).create({
            'name': 'P14 Customer Beta',
            'company_id': cls.company_b.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0661234502',
        })
        cls.supplier_a = Partner.with_company(cls.company_a.id).create({
            'name': 'P14 Supplier Alpha',
            'company_id': cls.company_a.id,
            'alter3d_partner_role': 'supplier',
            'supplier_rank': 1,
            'phone': '0771234503',
        })

    def _as_user(self, user, company=None):
        co = company or user.company_id
        return api.Environment(self.env.cr, user.id, {'allowed_company_ids': [co.id]})

    def test_01_document_layout_fr_ar_health_check_and_guards(self):
        """P14-01..04 & R-22: Editable FR/AR layouts, XSS/data-URI rejection, official fiscal gate & health check."""
        owner_env = self._as_user(self.owner_a, self.company_a)
        sales_env = self._as_user(self.sales_a, self.company_a)
        Layout = owner_env['alter3d.document.layout.config']

        # Seeded Day-1 layouts exist
        default_rec = Layout._get_active_layout(self.company_a, 'client_piece_receipt', 'a4')
        self.assertTrue(default_rec)
        self.assertEqual(default_rec.state, 'published')

        # Sales cannot create or edit document layouts (Owner/Manager only)
        with self.assertRaises(AccessError):
            sales_env['alter3d.document.layout.config'].with_company(self.company_a.id).create({
                'name': 'Sales Rogue Layout',
                'company_id': self.company_a.id,
                'doc_type': 'client_piece_receipt',
            })
        with self.assertRaises(AccessError):
            call_kw(sales_env['alter3d.document.layout.config'], '_write_layout_guarded', [[default_rec.id], {'state': 'draft'}], {})

        # XSS / script / data-URI / remote URL snippets must raise ValidationError
        for bad_html in (
            '<script>alert(1)</script>',
            '<img src="data:image/png;base64,AAAA"/>',
            '<div onclick="steal()">hi</div>',
            '<img src="http://evil.local/pixel.png"/>',
        ):
            with self.assertRaises(ValidationError):
                Layout.with_company(self.company_a.id).create({
                    'name': 'Bad HTML Layout',
                    'company_id': self.company_a.id,
                    'doc_type': 'client_piece_receipt',
                    'header_html': bad_html,
                })

        # Official presentation mode fails render health check in standard_private mode
        lay = Layout.with_company(self.company_a.id).create({
            'name': 'Custom FR/AR Reception A4',
            'company_id': self.company_a.id,
            'doc_type': 'client_piece_receipt',
            'paper_size': 'a4',
            'presentation_mode': 'facture_officielle',
            'header_title_fr': 'BON RÉCEPTION CUSTOM',
            'header_title_ar': 'وصل استلام مخصص',
            'accent_color': '#2c6fba',
        })
        with self.assertRaises(ValidationError):
            lay.action_run_render_health_check()
        self.assertEqual(lay.state, 'draft')

        # Switch to auto/private -> passes health check and publishes revision 1
        lay.write({'presentation_mode': 'bon_simplifie'})
        lay.action_publish_layout()
        self.assertEqual(lay.state, 'published')
        self.assertEqual(lay.revision_no, 1)
        self.assertEqual(lay.last_health_status, 'ok')

        # Published layout fields are immutable until reset to Draft
        with self.assertRaises(AccessError):
            lay.write({'header_title_fr': 'Tampered'})

    def test_02_intake_01_client_piece_lifecycle_reports_and_barcode_override(self):
        """INTAKE-01 & R-06: Customer-first check, ALTER-PCS-000001, A4/A6 QWeb & Barcode Handover Wizard."""
        sales_env = self._as_user(self.sales_a, self.company_a)
        owner_env = self._as_user(self.owner_a, self.company_a)
        op_env = self._as_user(self.operator_a, self.company_a)

        PieceSales = sales_env['alter3d.client.piece'].with_company(self.company_a.id)

        # Customer FIRST rule: missing partner, Supplier partner, or cross-company customer all refused (RC-5)
        for bad_partner_id in (False, self.supplier_a.id, self.customer_b.id):
            assert_state_unchanged(
                self,
                self.env,
                ['alter3d.client.piece'],
                lambda pid=bad_partner_id: PieceSales.create({
                    'company_id': self.company_a.id,
                    'partner_id': pid,
                    'piece_name': 'Broken Impeller Sample',
                    'intake_purpose': 'reverse_cad',
                    'intake_condition_notes': 'Minor surface wear.',
                }),
            )

        # Create valid client piece -> sequence ALTER-PCS-XXXXXX & matching barcode
        piece = PieceSales.create({
            'company_id': self.company_a.id,
            'partner_id': self.customer_a.id,
            'piece_name': 'Automotive Gear Housing Sample',
            'intake_purpose': 'scan_3d',
            'quantity': 1,
            'declared_value_dzd': 15000.0,
            'is_fragile_disclaimer_accepted': False,
            'intake_condition_notes': 'Clean aluminum part, 1 small scratch on flange.',
            'expected_return_date': fields.Date.today(),
            'intake_photo_preview': _PNG_1X1_B64,
        })
        self.assertTrue(piece.name.startswith('ALTER-PCS-'))
        self.assertEqual(piece.barcode, piece.name)
        self.assertEqual(piece.state, 'draft')

        # Forged state / barcode / _INTAKE_TOKEN attempts refused (RC-2)
        with self.assertRaises(AccessError):
            call_kw(sales_env['alter3d.client.piece'], 'write', [[piece.id], {'state': 'returned'}], {})
        with self.assertRaises(AccessError):
            call_kw(sales_env['alter3d.client.piece'], 'write', [[piece.id], {'barcode': 'ALTER-PCS-999999'}], {})
        with self.assertRaises(AccessError):
            call_kw(sales_env['alter3d.client.piece'], '_write_intake_guarded', [[piece.id], {'state': 'returned'}], {'_token': 'forged'})

        # Must accept fragile disclaimer before receiving
        with self.assertRaises(ValidationError):
            piece.action_mark_received()
        piece.write({'is_fragile_disclaimer_accepted': True})
        piece.action_mark_received()
        self.assertEqual(piece.state, 'received')

        # Operator advances work -> ready_for_return, and both Operator & Technician open chatter (/mail/data) cleanly (F2)
        piece.sudo().message_subscribe(partner_ids=[self.customer_a.id])
        owner_env['alter3d.client.piece'].browse(piece.id).message_post(body='Intake verified', subtype_xmlid='mail.mt_comment')
        tech_env = self._as_user(self.technician_a, self.company_a)
        req_list = ['activities', 'attachments', 'contact_fields', 'followers', 'scheduledMessages', 'suggestedRecipients']
        for staff_env in (op_env, tech_env):
            staff_piece = staff_env['alter3d.client.piece'].browse(piece.id)
            form_data = staff_piece.web_read({'name': {}, 'piece_name': {}, 'partner_id': {'fields': {'display_name': {}}}, 'state': {}})
            self.assertEqual(form_data[0]['name'], piece.name)
            store_res = Store().add(staff_piece, [], as_thread=True, request_list=req_list).get_result()
            thread_entry = store_res['mail.thread'][0]
            self.assertEqual(thread_entry.get('partner_fields'), [])
            self.assertEqual(thread_entry.get('suggestedRecipients'), [])

        # Sales still sees partner_fields in /mail/data
        sales_store = Store().add(piece, [], as_thread=True, request_list=req_list).get_result()
        self.assertIn('partner_id', sales_store['mail.thread'][0].get('partner_fields', []))

        op_piece = op_env['alter3d.client.piece'].browse(piece.id)
        op_piece.action_start_work()
        self.assertEqual(piece.state, 'in_work')
        op_piece.action_mark_ready_for_return()
        self.assertEqual(piece.state, 'ready_for_return')

        # Print Bon de Reception (A4 & A6) + Etat de Sortie (A4 & A6) QWeb HTML & PDF
        Report = sales_env['ir.actions.report']
        for rep_name in (
            'alter3d_documents.report_client_piece_reception_a4',
            'alter3d_documents.report_client_piece_reception_a6',
            'alter3d_documents.report_client_piece_exit_a4',
            'alter3d_documents.report_client_piece_exit_a6',
        ):
            html_bytes, _fmt = Report._render_qweb_html(rep_name, [piece.id])
            html = html_bytes.decode('utf-8')
            self.assertIn(piece.name, html)
            self.assertIn(self.customer_a.name, html)
            self.assertIn('Code128', html)
            pdf_or_html, rep_fmt = Report._render_qweb_pdf(rep_name, [piece.id])
            self.assertIn(rep_fmt, ('pdf', 'html'))
            self.assertTrue(len(pdf_or_html) > 100)
        self.assertTrue(Report.barcode('Code128', piece.barcode).startswith(b'\x89PNG'))

        # Barcode Handover Wizard (P14-05 / R-06): mismatch refused; Sales override refused; Owner override succeeds
        wiz_sales = sales_env['alter3d.barcode.handover.wizard'].create({
            'company_id': self.company_a.id,
            'handover_target_type': 'client_piece',
            'client_piece_id': piece.id,
            'scanned_barcode': 'WRONG-SCAN',
            'recipient_name': 'Karim Client',
            'exit_condition_notes': 'Returned intact after 3D scan.',
        })
        with self.assertRaises(ValidationError):
            wiz_sales.action_confirm_handover()
        wiz_sales.write({'manual_override': True, 'override_reason': 'Sales tries override'})
        with self.assertRaises(AccessError):
            wiz_sales.action_confirm_handover()

        # Owner 1-click damaged-sticker override succeeds & logs audit
        wiz_owner = owner_env['alter3d.barcode.handover.wizard'].create({
            'company_id': self.company_a.id,
            'handover_target_type': 'client_piece',
            'client_piece_id': piece.id,
            'scanned_barcode': '',
            'manual_override': True,
            'override_reason': 'Sticker torn in scanner cradle',
            'recipient_name': 'Karim Client',
            'exit_condition_notes': 'Returned intact after 3D scan.',
        })
        res = wiz_owner.action_confirm_handover()
        self.assertTrue(res['override'])
        self.assertEqual(piece.state, 'returned')
        self.assertTrue(piece.return_override_used)
        self.assertFalse(piece.return_scan_verified)
        self.assertTrue(self.env['alter3d.audit.log'].sudo().search_count([
            ('company_id', '=', self.company_a.id),
            ('event_code', '=', 'BARCODE_HANDOVER_OVERRIDE'),
        ]))

        # Second piece returned via exact barcode scan match by Sales
        piece2 = PieceSales.create({
            'company_id': self.company_a.id,
            'partner_id': self.customer_a.id,
            'piece_name': 'Valve Cover Prototype',
            'intake_purpose': 'custom_mold_copy',
            'intake_condition_notes': 'Good condition.',
        })
        piece2.action_mark_received()
        piece2.action_start_work()
        piece2.action_mark_ready_for_return()
        wiz_match = sales_env['alter3d.barcode.handover.wizard'].create({
            'company_id': self.company_a.id,
            'handover_target_type': 'client_piece',
            'client_piece_id': piece2.id,
            'scanned_barcode': piece2.barcode,
            'recipient_name': 'Client Walk-In',
            'exit_condition_notes': 'Scan matched and verified.',
        })
        res2 = wiz_match.action_confirm_handover()
        self.assertTrue(res2['matched'])
        self.assertEqual(piece2.state, 'returned')
        self.assertTrue(piece2.return_scan_verified)

    def test_03_product_media_01_gallery_videos_and_web_publish(self):
        """PRODUCT-MEDIA-01: 1 cover + unlimited ordered photos/videos + web publish flag & copy isolation."""
        owner_env = self._as_user(self.owner_a, self.company_a)
        sales_env = self._as_user(self.sales_a, self.company_a)
        op_env = self._as_user(self.operator_a, self.company_a)

        prod = owner_env['product.template'].with_company(self.company_a.id).create({
            'name': 'Custom Chocolate Mold 6-Cavity',
            'type': 'consu',
            'company_id': self.company_a.id,
            'alter3d_catalog_type': 'mold_silicone',
            'list_price': 3500.0,
        })
        Media = sales_env['alter3d.product.media'].with_company(self.company_a.id)

        m_cover1 = Media.create({
            'name': 'Hero Cover Photo',
            'product_tmpl_id': prod.id,
            'sequence': 10,
            'media_type': 'image',
            'is_cover': True,
            'image_1920': _PNG_1X1_B64,
            'alt_text': 'Front angle mold',
        })
        m_extra = Media.create({
            'name': 'Detail Cavity View',
            'product_tmpl_id': prod.id,
            'sequence': 20,
            'media_type': 'image',
            'is_cover': False,
            'image_1920': _PNG_1X1_ALT_B64,
        })
        m_video = Media.create({
            'name': 'Demolding Reel',
            'product_tmpl_id': prod.id,
            'sequence': 30,
            'media_type': 'video',
            'video_url': 'https://cdn.synthetic.alter3d.local/reels/mold-demo.mp4',
            'alt_text': 'Smooth demold clip',
        })
        self.assertEqual(prod.alter3d_media_count, 3)
        self.assertEqual(prod.alter3d_video_count, 1)
        self.assertTrue(prod.image_1920)

        # New cover demotes prior cover automatically
        m_cover2 = Media.create({
            'name': 'Updated Hero Cover',
            'product_tmpl_id': prod.id,
            'sequence': 5,
            'media_type': 'image',
            'is_cover': True,
            'image_1920': _PNG_1X1_ALT_B64,
        })
        m_cover1.invalidate_recordset(['is_cover'])
        self.assertFalse(m_cover1.is_cover)
        self.assertTrue(m_cover2.is_cover)

        # Unsafe video URLs or video-as-cover are refused
        with self.assertRaises(ValidationError):
            Media.create({
                'name': 'XSS Video',
                'product_tmpl_id': prod.id,
                'media_type': 'video',
                'video_url': 'javascript:alert(1)',
            })
        with self.assertRaises(ValidationError):
            Media.create({
                'name': 'Video As Cover',
                'product_tmpl_id': prod.id,
                'media_type': 'video',
                'is_cover': True,
                'video_url': 'https://cdn.synthetic.alter3d.local/x.mp4',
            })

        # Operator cannot create product media
        with self.assertRaises(AccessError):
            op_env['alter3d.product.media'].create({
                'name': 'Op Rogue Media',
                'product_tmpl_id': prod.id,
                'media_type': 'image',
                'image_1920': _PNG_1X1_B64,
            })

        # Sales cannot flip web publish flag directly or via action; Owner toggles it
        with self.assertRaises(AccessError):
            sales_env['product.template'].browse(prod.id).write({'alter3d_web_publish_ready': True})
        with self.assertRaises(AccessError):
            sales_env['product.template'].browse(prod.id).action_toggle_web_publish_ready()

        owner_env['product.template'].browse(prod.id).action_toggle_web_publish_ready()
        self.assertTrue(prod.alter3d_web_publish_ready)

        # Duplicated product template does not copy media gallery or web publish state (R-10)
        dup = owner_env['product.template'].browse(prod.id).copy({'name': 'Copied Mold Product'})
        self.assertFalse(dup.alter3d_media_ids)
        self.assertFalse(dup.alter3d_web_publish_ready)

    def test_04_pro10_shot_life_pro11_cacqe_qr_and_mold_calc_01(self):
        """PRO-10 shot alerts, PRO-11 CACQE QR ValidationError gate, and MOLD-CALC-01 Dual Weight Wizard."""
        prod_env = self._as_user(self.production_a, self.company_a)
        sales_env = self._as_user(self.sales_a, self.company_a)
        Tooling = prod_env['alter3d.mold.tooling'].with_company(self.company_a.id)

        non_food = Tooling.create({
            'name': 'Decor Wall Silicone Mold',
            'company_id': self.company_a.id,
            'mold_family': 'platinum_silicone',
            'is_food_contact': False,
            'max_cycles': 10,
            'shot_life_warn_pct': 80.0,
            'shrinkage_pct': 0.8,
        })
        food_pending = Tooling.create({
            'name': 'Chocolate Mold Pending Cert',
            'company_id': self.company_a.id,
            'mold_family': 'thermoformed_plastic',
            'is_food_contact': True,
            'food_grade_cert_ref': '',
            'max_cycles': 20,
        })
        food_cert = Tooling.create({
            'name': 'Certified PETG Chocolate Mold',
            'company_id': self.company_a.id,
            'mold_family': 'thermoformed_plastic',
            'is_food_contact': True,
            'food_grade_cert_ref': 'CACQE-DZ-2026-8841',
            'max_cycles': 10,
            'shot_life_warn_pct': 80.0,
            'shrinkage_pct': 0.4,
        })

        # PRO-10: 7/10 = ok; 8/10 = warn_80; 10/10 = retired_limit
        self.assertEqual(food_cert.shot_life_alert, 'ok')
        food_cert.sudo()._record_pour_cycles(7, source_ref='BATCH-1')
        self.assertEqual(food_cert.shot_life_used_pct, 70.0)
        self.assertEqual(food_cert.shot_life_alert, 'ok')
        food_cert.sudo()._record_pour_cycles(1, source_ref='BATCH-2')
        self.assertEqual(food_cert.shot_life_used_pct, 80.0)
        self.assertEqual(food_cert.shot_life_alert, 'warn_80')
        food_cert.sudo()._record_pour_cycles(2, source_ref='BATCH-3')
        self.assertEqual(food_cert.state, 'retired')
        self.assertEqual(food_cert.shot_life_alert, 'retired_limit')

        # Direct write to shot_life_alert is refused (RC-2)
        with self.assertRaises(AccessError):
            call_kw(prod_env['alter3d.mold.tooling'], 'write', [[food_cert.id], {'shot_life_alert': 'ok'}], {})

        # PRO-11: Food-Grade QR label MUST refuse with ValidationError unless is_food_contact=True & certified!
        Report = prod_env['ir.actions.report']
        for ineligible in (non_food, food_pending):
            with self.assertRaises(ValidationError):
                ineligible.action_print_food_grade_qr_label()
            with self.assertRaises(ValidationError):
                Report._render_qweb_html('alter3d_documents.report_food_grade_qr_label', [ineligible.id])

        # Certified tooling prints CACQE QR label cleanly (HTML + PDF)
        qr_html = Report._render_qweb_html('alter3d_documents.report_food_grade_qr_label', [food_cert.id])[0].decode('utf-8')
        self.assertIn('CACQE-DZ-2026-8841', qr_html)
        self.assertIn('barcode_type=QR', qr_html)
        qr_out, qr_fmt = Report._render_qweb_pdf('alter3d_documents.report_food_grade_qr_label', [food_cert.id])
        self.assertIn(qr_fmt, ('pdf', 'html'))
        self.assertIn(b'CACQE-DZ-2026-8841', qr_out)
        self.assertTrue(Report.barcode('QR', food_cert.food_grade_qr_payload).startswith(b'\x89PNG'))

        # MOLD-CALC-01 Dual Weight Wizard: Mode 1 lwh_approx vs Mode 2 cad_exact (.stl & .3mf)
        job = sales_env['alter3d.mold.job'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'mold_family': 'platinum_silicone',
            'is_commercial': False,
            'internal_purpose': 'catalog_prototype',
            'planned_primary_grams': 50.0,
        })

        Wiz = sales_env['alter3d.mold.weight.wizard'].with_company(self.company_a.id)
        wiz_lwh = Wiz.create({
            'company_id': self.company_a.id,
            'calc_mode': 'lwh_approx',
            'lwh_geometry': 'box_pour',
            'material_preset': 'platinum_silicone',
            'density_g_cm3': 1.15,
            'length_mm': 100.0,
            'width_mm': 100.0,
            'height_mm': 50.0,
            'cavity_displacement_pct': 20.0,
            'waste_allowance_pct': 10.0,
        })
        res_lwh = wiz_lwh.action_compute_and_apply()
        # 500 cm3 * 0.8 = 400 cm3 * 1.15 = 460g net -> +10% = 506g
        self.assertIn('±15–25%', res_lwh['accuracy_badge'])
        self.assertAlmostEqual(res_lwh['net_volume_cm3'], 400.0, places=2)
        self.assertAlmostEqual(res_lwh['net_weight_grams'], 460.0, places=2)
        self.assertAlmostEqual(res_lwh['recommended_pour_grams'], 506.0, places=2)

        # CAD Exact via Binary .STL (10x10x10 mm = 1.000 cm3) - Production/Mold staff pushes onto Draft Mold Job
        stl_b64 = base64.b64encode(_build_box_binary_stl(10.0, 10.0, 10.0)).decode('ascii')
        wiz_stl_sales = Wiz.create({
            'company_id': self.company_a.id,
            'calc_mode': 'cad_exact',
            'material_preset': 'platinum_silicone',
            'density_g_cm3': 1.15,
            'waste_allowance_pct': 0.0,
            'cad_filename': 'cube_10mm.stl',
            'cad_file_data': stl_b64,
            'mold_job_id': job.id,
        })
        with self.assertRaises(AccessError):
            wiz_stl_sales.action_compute_and_apply()

        WizProd = prod_env['alter3d.mold.weight.wizard'].with_company(self.company_a.id)
        wiz_stl = WizProd.create({
            'company_id': self.company_a.id,
            'calc_mode': 'cad_exact',
            'material_preset': 'platinum_silicone',
            'density_g_cm3': 1.15,
            'waste_allowance_pct': 0.0,
            'cad_filename': 'cube_10mm.stl',
            'cad_file_data': stl_b64,
            'mold_job_id': job.id,
        })
        res_stl = wiz_stl.action_compute_and_apply()
        self.assertIn('98–99%', res_stl['accuracy_badge'])
        self.assertAlmostEqual(res_stl['net_volume_cm3'], 1.0, places=3)
        self.assertAlmostEqual(res_stl['recommended_pour_grams'], 1.15, places=2)
        self.assertAlmostEqual(job.planned_primary_grams, 1.15, places=2)

        # CAD Exact via safe .3MF (20x10x10 mm = 2.000 cm3)
        tmf_b64 = base64.b64encode(_build_box_3mf(20.0, 10.0, 10.0)).decode('ascii')
        wiz_3mf = Wiz.create({
            'company_id': self.company_a.id,
            'calc_mode': 'cad_exact',
            'material_preset': 'petg_sheet',
            'density_g_cm3': 1.27,
            'waste_allowance_pct': 0.0,
            'cad_filename': 'tray_20mm.3mf',
            'cad_file_data': tmf_b64,
        })
        res_3mf = wiz_3mf.action_compute_and_apply()
        self.assertAlmostEqual(res_3mf['net_volume_cm3'], 2.0, places=3)
        self.assertAlmostEqual(res_3mf['net_weight_grams'], 2.54, places=2)

        # Malicious zip-slip .3mf rejected with ValidationError
        evil_3mf_b64 = base64.b64encode(_build_box_3mf(zip_slip=True)).decode('ascii')
        wiz_evil = Wiz.create({
            'company_id': self.company_a.id,
            'calc_mode': 'cad_exact',
            'density_g_cm3': 1.15,
            'cad_filename': 'evil.3mf',
            'cad_file_data': evil_3mf_b64,
        })
        with self.assertRaises(ValidationError):
            wiz_evil.action_compute_and_apply()

    def test_05_company_isolation_write_routes_and_rc9_reflection(self):
        """RC-1..RC-9: 2-company isolation, immutable returned/published write routes, and reflection."""
        owner_a_env = self._as_user(self.owner_a, self.company_a)
        owner_b_env = self._as_user(self.owner_b, self.company_b)
        sales_a_env = self._as_user(self.sales_a, self.company_a)

        p_a = owner_a_env['alter3d.client.piece'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'partner_id': self.customer_a.id,
            'piece_name': 'Iso Piece A',
            'intake_purpose': 'print_copy',
            'intake_condition_notes': 'Intact A',
        })
        p_b = owner_b_env['alter3d.client.piece'].with_company(self.company_b.id).create({
            'company_id': self.company_b.id,
            'partner_id': self.customer_b.id,
            'piece_name': 'Iso Piece B',
            'intake_purpose': 'scan_3d',
            'intake_condition_notes': 'Intact B',
        })
        assert_two_company_isolation(
            self,
            'alter3d.client.piece',
            p_a,
            p_b,
            {'only_a': self.owner_a, 'only_b': self.owner_b, 'dual': self.owner_dual},
            self.company_a,
            self.company_b,
        )

        # Received piece cannot be deleted or written on restricted fields
        p_a.action_mark_received()
        assert_refused(self, sales_a_env['alter3d.client.piece'].browse(p_a.id).unlink)
        assert_all_write_routes_refused(
            self,
            sales_a_env,
            'alter3d.document.layout.config',
            create_vals={
                'name': 'Blocked Layout',
                'company_id': self.company_a.id,
                'doc_type': 'client_piece_receipt',
            },
            target_rec=owner_a_env['alter3d.document.layout.config'].search([('company_id', '=', self.company_a.id)], limit=1),
            write_vals={'header_title_fr': 'Hack'},
        )

        assert_company_validator_reflection(
            self,
            self.env,
            model_prefixes=(
                'alter3d.document.layout',
                'alter3d.document.customizer',
                'alter3d.client.piece',
                'alter3d.product.media',
                'alter3d.mold.weight',
                'alter3d.barcode.handover',
            ),
        )

    def test_06_printer_operator_piece_blindfold_and_technical_read_access(self):
        """4.2 / BD-10b / B-04: Operator/Production/Technician see technical photos/dims, NEVER customer PII or DA value."""
        sales_env = self._as_user(self.sales_a, self.company_a)
        owner_env = self._as_user(self.owner_a, self.company_a)
        fin_env = self._as_user(self.finance_a, self.company_a)
        op_env = self._as_user(self.operator_a, self.company_a)
        prod_env = self._as_user(self.production_a, self.company_a)
        tech_env = self._as_user(self.technician_a, self.company_a)

        piece = sales_env['alter3d.client.piece'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'partner_id': self.customer_a.id,
            'piece_name': 'Blindfold Flange Sample 120x80mm',
            'piece_description': 'Tolerance +-0.1mm, 4x M5 mounting holes',
            'intake_purpose': 'scan_3d',
            'quantity': 2,
            'declared_value_dzd': 42500.0,
            'is_fragile_disclaimer_accepted': True,
            'intake_condition_notes': 'Anodized finish, intact.',
            'intake_photo_preview': _PNG_1X1_B64,
            'returned_to_name': 'Secret Recipient Name',
        })
        vault_img = owner_env['alter3d.file.asset'].with_company(self.company_a.id).create({
            'name': 'blindfold_tech_photo.png',
            'company_id': self.company_a.id,
            'res_model': 'alter3d.client.piece',
            'res_id': piece.id,
            'asset_kind': 'image',
            'file_format': 'png',
            'draft_filename': 'blindfold_tech_photo.png',
            'draft_file_data': _PNG_1X1_B64,
        })
        vault_cad = owner_env['alter3d.file.asset'].with_company(self.company_a.id).create({
            'name': 'blindfold_scan.stl',
            'company_id': self.company_a.id,
            'res_model': 'alter3d.client.piece',
            'res_id': piece.id,
            'asset_kind': 'cad_stl',
            'file_format': 'stl',
            'draft_filename': 'blindfold_scan.stl',
            'draft_file_data': base64.b64encode(_build_box_binary_stl(10.0, 10.0, 10.0)).decode('ascii'),
        })
        piece.write({
            'intake_photo_asset_ids': [Command.set([vault_img.id])],
            'file_asset_ids': [Command.set([vault_cad.id])],
        })
        piece.action_mark_received()

        # Positive commercial access: Sales, Owner & Finance read partner_id, returned_to_name & declared_value_dzd
        for comm_env in (sales_env, owner_env, fin_env):
            cp = comm_env['alter3d.client.piece'].browse(piece.id)
            row = cp.read(['name', 'partner_id', 'returned_to_name', 'declared_value_dzd'])[0]
            self.assertEqual(row['partner_id'][0], self.customer_a.id)
            self.assertIn(self.customer_a.name, row['partner_id'][1])
            self.assertEqual(row['returned_to_name'], 'Secret Recipient Name')
            self.assertAlmostEqual(row['declared_value_dzd'], 42500.0, places=2)
            self.assertIn('declared_value_dzd', comm_env['alter3d.client.piece'].fields_get())

        # Shop-floor blindfold: Operator, Production & Technician read technical fields cleanly, zero PII/DA leak
        tech_fields = [
            'name', 'barcode', 'piece_name', 'piece_description', 'intake_purpose',
            'quantity', 'intake_condition_notes', 'intake_photo_preview',
            'intake_photo_asset_ids', 'file_asset_ids',
        ]
        for shop_env in (op_env, prod_env, tech_env):
            Model = shop_env['alter3d.client.piece']
            rec = Model.browse(piece.id)

            # 1. Technical fields readable via read(), search_read() & web_read()
            tech_row = rec.read(tech_fields)[0]
            self.assertEqual(tech_row['piece_name'], 'Blindfold Flange Sample 120x80mm')
            self.assertEqual(tech_row['piece_description'], 'Tolerance +-0.1mm, 4x M5 mounting holes')
            self.assertEqual(tech_row['quantity'], 2)
            self.assertTrue(tech_row['intake_photo_preview'])
            self.assertEqual(tech_row['intake_photo_asset_ids'], [vault_img.id])
            self.assertEqual(tech_row['file_asset_ids'], [vault_cad.id])

            # 2. partner_id & returned_to_name masked to False across read, search_read, web_read & full read()
            masked_read = rec.read(['name', 'partner_id', 'returned_to_name'])[0]
            self.assertFalse(masked_read['partner_id'])
            self.assertFalse(masked_read['returned_to_name'])
            self.assertNotIn(self.customer_a.name, str(masked_read))

            masked_sr = Model.search_read([('id', '=', piece.id)], ['name', 'partner_id', 'returned_to_name'])
            self.assertEqual(len(masked_sr), 1)
            self.assertFalse(masked_sr[0]['partner_id'])
            self.assertFalse(masked_sr[0]['returned_to_name'])
            self.assertNotIn(self.customer_a.name, str(masked_sr))

            masked_wr = rec.web_read({
                'name': {},
                'piece_name': {},
                'partner_id': {'fields': {'display_name': {}, 'phone': {}}},
                'returned_to_name': {},
            })
            self.assertFalse(masked_wr[0]['partner_id'])
            self.assertFalse(masked_wr[0]['returned_to_name'])
            self.assertNotIn(self.customer_a.name, str(masked_wr))
            self.assertNotIn('0551234501', str(masked_wr))

            full_read = rec.read()[0]
            self.assertNotIn('declared_value_dzd', full_read)
            self.assertFalse(full_read.get('partner_id'))
            self.assertFalse(full_read.get('returned_to_name'))
            self.assertNotIn('42500', str(full_read))

            # 3. declared_value_dzd completely hidden & refused across fields_get, read, search_read, web_read
            self.assertNotIn('declared_value_dzd', Model.fields_get())
            with self.assertRaises(AccessError):
                rec.read(['declared_value_dzd'])
            with self.assertRaises(AccessError):
                Model.search_read([('id', '=', piece.id)], ['declared_value_dzd'])
            with self.assertRaises(AccessError):
                rec.web_read({'declared_value_dzd': {}})
            with self.assertRaises(AccessError):
                call_kw(Model, 'write', [[piece.id], {'declared_value_dzd': 1.0}], {})

            # 4. export_data, search, _read_group & formatted_read_group refuse restricted fields
            for forbidden_field in ('declared_value_dzd', 'partner_id', 'returned_to_name'):
                with self.assertRaises(AccessError):
                    rec.export_data([forbidden_field])
                with self.assertRaises(AccessError):
                    Model.search([(forbidden_field, '!=', False)])
                with self.assertRaises(AccessError):
                    Model._read_group([('id', '>', 0)], groupby=[forbidden_field], aggregates=['__count'])

            # 5. Commercial customer slips (Bon de Reception / Etat de Sortie) refused for shop-floor roles
            with self.assertRaises(AccessError):
                rec.action_print_reception_a4()
            with self.assertRaises(AccessError):
                shop_env['ir.actions.report']._render_qweb_html(
                    'alter3d_documents.report_client_piece_reception_a4', [piece.id]
                )

            # 6. Views strip partner_id, returned_to_name & declared_value_dzd from shop-floor UI arches
            views = Model.get_views([(False, 'list'), (False, 'form')])
            for vtype in ('list', 'form'):
                arch = views['views'][vtype]['arch']
                self.assertNotIn('declared_value_dzd', arch)
                self.assertNotIn('partner_id', arch)
                self.assertNotIn('returned_to_name', arch)

            # 7. F2 regression: copy_data(default=...) & copy() refused for shop-floor roles
            with self.assertRaises(AccessError):
                rec.copy_data()
            with self.assertRaises(AccessError):
                call_kw(
                    Model,
                    'copy_data',
                    [[piece.id]],
                    {
                        'default': {
                            'declared_value_dzd': 0.0,
                            'intake_photo_asset_ids': [],
                            'exit_photo_asset_ids': [],
                            'file_asset_ids': [],
                        }
                    },
                )
            with self.assertRaises(AccessError):
                rec.copy()

        # F2: returned_to_name is copy=False even for Owner copy_data()
        owner_copy_vals = owner_env['alter3d.client.piece'].browse(piece.id).copy_data()[0]
        self.assertNotIn('returned_to_name', owner_copy_vals)

        # F1 regression: editing partner_id on draft piece creates ZERO partner_id tracking values,
        # and even synthetic legacy partner_id tracking values are stripped from chatter for Operator!
        customer_a2 = self.env['res.partner'].with_company(self.company_a.id).create({
            'name': 'P14 Customer Alpha Renamed Secret',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
            'customer_rank': 1,
            'phone': '0551234599',
        })
        draft_piece = sales_env['alter3d.client.piece'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'partner_id': self.customer_a.id,
            'piece_name': 'Draft Partner Edit Piece',
            'intake_purpose': 'scan_3d',
            'intake_condition_notes': 'Clean draft.',
        })
        draft_piece.write({'partner_id': customer_a2.id})
        self.env.cr.precommit.run()
        partner_field = self.env['ir.model.fields'].sudo().search([
            ('model', '=', 'alter3d.client.piece'),
            ('name', '=', 'partner_id'),
        ], limit=1)
        tracked_partner_vals = self.env['mail.tracking.value'].sudo().search([
            ('mail_message_id.model', '=', 'alter3d.client.piece'),
            ('mail_message_id.res_id', '=', draft_piece.id),
            ('field_id', '=', partner_field.id),
        ])
        self.assertFalse(tracked_partner_vals)

        # Defense-in-depth: even if a legacy tracking row exists, _track_filter_for_display strips it for Operator
        legacy_msg = draft_piece.sudo().message_post(body='Legacy partner change check', subtype_xmlid='mail.mt_note')
        legacy_tv = self.env['mail.tracking.value'].sudo().create({
            'mail_message_id': legacy_msg.id,
            'field_id': partner_field.id,
            'old_value_char': self.customer_a.name,
            'new_value_char': customer_a2.name,
        })
        op_draft = op_env['alter3d.client.piece'].browse(draft_piece.id)
        self.assertFalse(op_draft._track_filter_for_display(legacy_tv))
        op_msgs = op_env['mail.message'].browse(legacy_msg.id)
        op_store = Store().add(op_msgs).get_result()
        self.assertNotIn(self.customer_a.name, str(op_store))
        self.assertNotIn(customer_a2.name, str(op_store))
        # Owner still sees the legacy tracking value cleanly
        owner_draft = owner_env['alter3d.client.piece'].browse(draft_piece.id)
        self.assertTrue(owner_draft._track_filter_for_display(legacy_tv))

        # N1 regression: 4 commercial ir.actions.report records enforce commercial group_ids
        expected_group_ids = {
            self.group_owner.id,
            self.group_manager.id,
            self.group_sales.id,
            self.group_finance.id,
            self.group_shipping.id,
        }
        for rep_xmlid in (
            'alter3d_documents.action_report_client_piece_reception_a4',
            'alter3d_documents.action_report_client_piece_reception_a6',
            'alter3d_documents.action_report_client_piece_exit_a4',
            'alter3d_documents.action_report_client_piece_exit_a6',
        ):
            rep = self.env.ref(rep_xmlid)
            self.assertEqual(set(rep.group_ids.ids), expected_group_ids)

    def test_07_brand_svg_renderer_multipage_checkmarks_stock_and_sales(self):
        """Brand SVG Engine: DZD/French words, >5-line pagination, case-1..3 checkmarks, stock & commercial SVG A4."""
        # 1. Pure DZD formatting & French Dinars converter
        self.assertEqual(format_dzd(0), '0,00')
        self.assertEqual(format_dzd(12450), '12 450,00')
        self.assertEqual(format_dzd(12450.5), '12 450,50')
        self.assertEqual(format_dzd(-350.75), '-350,75')
        self.assertEqual(format_qty(2.0), '2')
        self.assertEqual(format_qty(2.5), '2,5')
        self.assertEqual(format_qty(1250.25), '1 250,25')

        self.assertEqual(amount_to_french_dinars(0), 'Zéro dinar algérien')
        self.assertEqual(amount_to_french_dinars(1), 'Un dinar algérien')
        self.assertEqual(amount_to_french_dinars(71), 'Soixante et onze dinars algériens')
        self.assertEqual(amount_to_french_dinars(80), 'Quatre-vingts dinars algériens')
        self.assertEqual(amount_to_french_dinars(81), 'Quatre-vingt-un dinars algériens')
        self.assertEqual(amount_to_french_dinars(200), 'Deux cents dinars algériens')
        self.assertEqual(amount_to_french_dinars(205), 'Deux cent cinq dinars algériens')
        self.assertEqual(amount_to_french_dinars(1000), 'Mille dinars algériens')
        self.assertEqual(
            amount_to_french_dinars(12450.50),
            'Douze mille quatre cent cinquante dinars algériens et cinquante centimes',
        )
        self.assertEqual(amount_to_french_dinars(1000000), 'Un million de dinars algériens')

        # 2. Direct single-page & >5-line multi-page SVG rendering + case-1..3 checkmark verification
        one_page = str(render_brand_svg_pages(
            'etat-de-sortie.svg',
            header_fields={'document-numero': 'ES-2026-001'},
            lines=[{'reference': 'REF-1', 'designation': 'Gear Box Cover', 'quantite': '2'}],
            company=self.company_a,
            active_choice='Remis',
        ))
        self.assertEqual(one_page.count('class="alter3d-brand-svg-page"'), 1)
        self.assertIn('viewBox="0 0 1050 1485"', one_page)
        self.assertIn('#166FFF', one_page)
        self.assertIn('#111318', one_page)
        self.assertIn('Geist', one_page)
        self.assertIn('Montserrat', one_page)
        self.assertIn('ES-2026-001', one_page)
        self.assertNotIn('(Page 1/', one_page)
        self.assertIn('data-checkmark-for="case-2"', one_page)

        seven_lines = [
            {
                'reference': f'REF-{i:02d}',
                'designation': f'Precision Part {i}',
                'quantite': str(i),
                'prix-ht': format_dzd(1000 * i),
                'montant-ht': format_dzd(1000 * i * i),
            }
            for i in range(1, 8)
        ]
        two_pages = str(render_brand_svg_pages(
            'devis.svg',
            header_fields={'document-numero': 'DEV-2026-007'},
            lines=seven_lines,
            company=self.company_a,
            totals_fields={
                'montant-ttc': format_dzd(140000),
                'montant-lettres': amount_to_french_dinars(140000),
            },
        ))
        self.assertEqual(two_pages.count('class="alter3d-brand-svg-page"'), 2)
        self.assertIn('DEV-2026-007 (Page 1/2)', two_pages)
        self.assertIn('DEV-2026-007 (Page 2/2)', two_pages)
        self.assertIn('Precision Part 1', two_pages)
        self.assertIn('Precision Part 7', two_pages)
        self.assertIn('Cent quarante mille dinars algériens', two_pages)
        self.assertIn('a3d_p1_hatch', two_pages)
        self.assertIn('a3d_p2_hatch', two_pages)

        # 3. Default layout accent color updated to Cobalt #166FFF
        owner_env = self._as_user(self.owner_a, self.company_a)
        sales_env = self._as_user(self.sales_a, self.company_a)
        default_rec = owner_env['alter3d.document.layout.config']._get_active_layout(
            self.company_a, 'client_piece_receipt', 'a4'
        )
        self.assertEqual(default_rec.accent_color, '#166FFF')

        # 4. Stock Picking Brand SVG A4 reports (Etat de Sortie with 7 lines -> 2 pages, Bon de Reception -> 1 page)
        wh_a = owner_env['stock.warehouse'].search([('company_id', '=', self.company_a.id)], limit=1)
        self.assertTrue(wh_a)
        stock_prods = []
        for idx in range(1, 8):
            stock_prods.append(owner_env['product.product'].with_company(self.company_a.id).create({
                'name': f'Brand Stock Part {idx:02d}',
                'default_code': f'STK-{idx:02d}',
                'type': 'consu',
                'company_id': self.company_a.id,
            }))
        cust_loc = owner_env.ref('stock.stock_location_customers')
        supp_loc = owner_env.ref('stock.stock_location_suppliers')

        out_picking = owner_env['stock.picking'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'partner_id': self.customer_a.id,
            'picking_type_id': wh_a.out_type_id.id,
            'location_id': wh_a.lot_stock_id.id,
            'location_dest_id': cust_loc.id,
            'origin': 'SO-SVG-MULTI',
            'move_ids': [
                Command.create({
                    'product_id': p.id,
                    'product_uom_qty': float(idx),
                    'product_uom': p.uom_id.id,
                    'location_id': wh_a.lot_stock_id.id,
                    'location_dest_id': cust_loc.id,
                    'company_id': self.company_a.id,
                })
                for idx, p in enumerate(stock_prods, start=1)
            ],
        })
        ReportOwner = owner_env['ir.actions.report']
        out_html_bytes, _fmt = ReportOwner._render_qweb_html(
            'alter3d_documents.report_stock_picking_etat_sortie_a4', [out_picking.id]
        )
        out_html = out_html_bytes.decode('utf-8')
        self.assertEqual(out_html.count('class="alter3d-brand-svg-page"'), 2)
        self.assertIn('(Page 1/2)', out_html)
        self.assertIn('(Page 2/2)', out_html)
        self.assertIn('Brand Stock Part 01', out_html)
        self.assertIn('Brand Stock Part 07', out_html)
        self.assertIn('viewBox="0 0 1050 1485"', out_html)
        self.assertIn('data-checkmark-for="case-1"', out_html)
        out_pdf, _fmt = ReportOwner._render_qweb_pdf(
            'alter3d_documents.report_stock_picking_etat_sortie_a4', [out_picking.id]
        )
        self.assertTrue(len(out_pdf) > 100)

        # M-01 regression: Warehouse prints customer-linked out_picking without AccessError or customer PII leak
        grp_wh = self.env.ref('alter3d_security.group_alter3d_warehouse')
        wh_user = self.env['res.users'].create({
            'name': 'P14 Warehouse A',
            'login': 'p14_wh_a',
            'email': 'p14.wh.a@synthetic.alter3d.local',
            'company_id': self.company_a.id,
            'company_ids': [Command.set([self.company_a.id])],
            'group_ids': [Command.set([grp_wh.id])],
        })
        wh_report = self._as_user(wh_user, self.company_a)['ir.actions.report']
        wh_html = wh_report._render_qweb_html(
            'alter3d_documents.report_stock_picking_etat_sortie_a4', [out_picking.id]
        )[0].decode('utf-8')
        self.assertIn('Brand Stock Part 01', wh_html)
        self.assertNotIn(self.customer_a.name, wh_html)

        in_picking = owner_env['stock.picking'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'partner_id': self.supplier_a.id,
            'picking_type_id': wh_a.in_type_id.id,
            'location_id': supp_loc.id,
            'location_dest_id': wh_a.lot_stock_id.id,
            'origin': 'PO-SVG-REC',
            'move_ids': [
                Command.create({
                    'product_id': stock_prods[0].id,
                    'product_uom_qty': 5.0,
                    'product_uom': stock_prods[0].uom_id.id,
                    'location_id': supp_loc.id,
                    'location_dest_id': wh_a.lot_stock_id.id,
                    'company_id': self.company_a.id,
                }),
            ],
        })
        in_html_bytes, _fmt = ReportOwner._render_qweb_html(
            'alter3d_documents.report_stock_picking_bon_reception_a4', [in_picking.id]
        )
        in_html = in_html_bytes.decode('utf-8')
        self.assertEqual(in_html.count('class="alter3d-brand-svg-page"'), 1)
        self.assertIn('Brand Stock Part 01', in_html)
        self.assertIn('viewBox="0 0 1050 1485"', in_html)

        # 5. alter3d_sales Brand SVG A4 reports (Devis, Proforma, Facture) + R-22 official fiscal gate
        svc_prod = owner_env['product.product'].with_company(self.company_a.id).create({
            'name': 'Custom 3D Print Service SVG',
            'default_code': 'SVC-3D',
            'type': 'service',
            'company_id': self.company_a.id,
            'list_price': 2000.0,
        })
        order = sales_env['sale.order'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'partner_id': self.customer_a.id,
            'alter3d_doc_mode': 'bon_simplifie',
            'order_line': [
                Command.create({
                    'product_id': svc_prod.id,
                    'name': f'3D Prototype Lot {i}',
                    'product_uom_qty': 1.0,
                    'price_unit': 2000.0,
                    'tax_ids': [Command.clear()],
                })
                for i in range(1, 7)
            ],
        })
        ReportSales = sales_env['ir.actions.report']
        for rep_xml in (
            'alter3d_sales.report_brand_devis_svg_a4',
            'alter3d_sales.report_brand_proforma_svg_a4',
        ):
            s_html_bytes, _fmt = ReportSales._render_qweb_html(rep_xml, [order.id])
            s_html = s_html_bytes.decode('utf-8')
            self.assertEqual(s_html.count('class="alter3d-brand-svg-page"'), 2)
            self.assertIn('(Page 1/2)', s_html)
            self.assertIn('(Page 2/2)', s_html)
            self.assertIn('Douze mille dinars algériens', s_html)
            self.assertIn('Document non fiscal', s_html)
            self.assertIn('viewBox="0 0 1050 1485"', s_html)

        # R-22 gate: cannot switch to facture_officielle without official fiscal mode & RC/NIF/NIS/AI
        with self.assertRaises(ValidationError):
            order.action_alter3d_set_facture_officielle()
        self.company_a.sudo().write({
            'alter3d_fiscal_mode': 'official_ifu',
            'alter3d_company_rc': 'RC-SVG-01',
            'alter3d_company_nif': 'NIF-SVG-01',
            'alter3d_company_nis': 'NIS-SVG-01',
            'alter3d_company_ai': 'AI-SVG-01',
        })
        order.action_alter3d_set_facture_officielle()
        off_devis = ReportSales._render_qweb_html('alter3d_sales.report_brand_devis_svg_a4', [order.id])[0].decode('utf-8')
        self.assertIn('RC-SVG-01', off_devis)
        self.company_a.sudo().write({'alter3d_company_ai': False})
        with self.assertRaises(UserError):
            ReportSales._render_qweb_html('alter3d_sales.report_brand_devis_svg_a4', [order.id])
        with self.assertRaises(UserError):
            ReportSales._render_qweb_html('alter3d_sales.report_brand_proforma_svg_a4', [order.id])
        order.action_alter3d_set_bon_simplifie()
        self.company_a.sudo().write({
            'alter3d_fiscal_mode': 'standard_private',
            'alter3d_company_rc': False,
            'alter3d_company_nif': False,
            'alter3d_company_nis': False,
            'alter3d_company_ai': False,
        })

        # Facture Brand SVG A4 in private bon_simplifie mode
        if not self.env['account.journal'].sudo().search([('company_id', '=', self.company_a.id), ('type', '=', 'sale')], limit=1):
            self.env['account.chart.template'].try_loading('dz', company=self.company_a, install_demo=False)
        inv = owner_env['account.move'].with_company(self.company_a.id).create({
            'move_type': 'out_invoice',
            'company_id': self.company_a.id,
            'partner_id': self.customer_a.id,
            'alter3d_doc_mode': 'bon_simplifie',
            'invoice_line_ids': [
                Command.create({
                    'product_id': svc_prod.id,
                    'name': 'CNC Mold Cavity Print',
                    'quantity': 1.0,
                    'price_unit': 12450.50,
                    'tax_ids': [Command.clear()],
                }),
            ],
        })
        inv_html_bytes, _fmt = ReportOwner._render_qweb_html(
            'alter3d_sales.report_brand_facture_svg_a4', [inv.id]
        )
        inv_html = inv_html_bytes.decode('utf-8')
        self.assertIn('viewBox="0 0 1050 1485"', inv_html)
        self.assertIn('12 450,50', inv_html)
        self.assertIn('Douze mille quatre cent cinquante dinars algériens et cinquante centimes', inv_html)

    def test_08_brand_svg_print_job_blindfold_and_business_cards(self):
        """BD-10b blindfold on Fabrication Sheet & Part Label + Owner-only Co-Founders Business Cards."""
        owner_env = self._as_user(self.owner_a, self.company_a)
        owner_b_env = self._as_user(self.owner_b, self.company_b)
        manager_env = self._as_user(self.manager_a, self.company_a)
        sales_env = self._as_user(self.sales_a, self.company_a)
        op_env = self._as_user(self.operator_a, self.company_a)
        prod_env = self._as_user(self.production_a, self.company_a)
        tech_env = self._as_user(self.technician_a, self.company_a)

        # 1. Print Job with sensitive customer PII & commercial price attached
        job = owner_env['alter3d.print.job'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'job_type': 'customer',
            'order_ref_code': 'WK-BLIND-042',
            'partner_id': self.customer_a.id,
            'selling_price_dzd': 98765.0,
            'required_material': 'PETG',
            'required_color': 'Graphite',
            'required_nozzle_mm': '0.6',
            'requested_qty': 3.0,
            'part_ids': [
                Command.create({
                    'name': 'Bracket Top Housing',
                    'quantity': 3.0,
                    'estimated_grams': 65.0,
                    'estimated_purge_grams': 5.0,
                    'estimated_hours': 2.5,
                }),
            ],
        })

        # Operator, Production & Owner print Fabrication Sheet (A4) & Part Label (90x50mm) with ZERO customer PII/prices
        for role_env in (op_env, prod_env, owner_env):
            Rep = role_env['ir.actions.report']
            fab_bytes, _fmt = Rep._render_qweb_html(
                'alter3d_documents.report_print_job_fabrication_sheet_a4', [job.id]
            )
            fab_html = fab_bytes.decode('utf-8')
            self.assertIn('viewBox="0 0 840 1188"', fab_html)
            self.assertIn('#166FFF', fab_html)
            self.assertIn(job.name, fab_html)
            self.assertIn('WK-BLIND-042', fab_html)
            self.assertIn('Bracket Top Housing', fab_html)
            self.assertIn('PETG', fab_html)
            self.assertIn('0.6', fab_html)
            self.assertNotIn(self.customer_a.name, fab_html)
            self.assertNotIn('0551234501', fab_html)
            self.assertNotIn('98765', fab_html)
            self.assertNotIn('98 765', fab_html)

            lbl_bytes, _fmt = Rep._render_qweb_html(
                'alter3d_documents.report_print_job_part_label_90x50', [job.id]
            )
            lbl_html = lbl_bytes.decode('utf-8')
            self.assertIn('viewBox="0 0 900 500"', lbl_html)
            self.assertIn('width:90mm;height:50mm', lbl_html)
            self.assertIn(job.name, lbl_html)
            self.assertIn('Bracket Top Housing', lbl_html)
            self.assertIn('PETG', lbl_html)
            self.assertNotIn(self.customer_a.name, lbl_html)
            self.assertNotIn('0551234501', lbl_html)
            self.assertNotIn('98765', lbl_html)
            self.assertNotIn('98 765', lbl_html)

        # Technician has no read ACL on alter3d.print.job -> refused cleanly (no .sudo() bypass)
        with self.assertRaises(AccessError):
            tech_env['ir.actions.report']._render_qweb_html(
                'alter3d_documents.report_print_job_part_label_90x50', [job.id]
            )

        # 2. Co-Founders Business Cards (90x51.43mm): strictly Owner-only and company-scoped
        bc_rep = self.env.ref('alter3d_documents.action_report_company_business_cards_55x85')
        self.assertEqual(set(bc_rep.group_ids.ids), {self.group_owner.id})

        bc_html_bytes, _fmt = owner_env['ir.actions.report']._render_qweb_html(
            'alter3d_documents.report_company_business_cards_55x85', [self.company_a.id]
        )
        bc_html = bc_html_bytes.decode('utf-8')
        self.assertEqual(bc_html.count('alter3d-business-card-page'), 4)
        self.assertIn('width:90mm;height:51.43mm', bc_html)
        self.assertIn('viewBox="0 0 900 514.3"', bc_html)
        self.assertIn('Alter 3D Print', bc_html)
        self.assertIn('www.alter3dprint.com', bc_html)
        bc_pdf, _fmt = owner_env['ir.actions.report']._render_qweb_pdf(
            'alter3d_documents.report_company_business_cards_55x85', [self.company_a.id]
        )
        self.assertTrue(len(bc_pdf) > 100)

        for denied_env in (manager_env, sales_env, op_env, prod_env, tech_env):
            with self.assertRaises(AccessError):
                denied_env['ir.actions.report']._render_qweb_html(
                    'alter3d_documents.report_company_business_cards_55x85', [self.company_a.id]
                )
        # Cross-company Owner B cannot print Company A business cards
        with self.assertRaises(AccessError):
            owner_b_env['ir.actions.report']._render_qweb_html(
                'alter3d_documents.report_company_business_cards_55x85', [self.company_a.id]
            )

    def test_09_document_customizer_global_and_per_document_overrides(self):
        """01-Cobalt (#166FFF), alter3d.document.customizer global edits, per-doc overrides, reset, M1 & FIN-02 guards."""
        owner_env = self._as_user(self.owner_a, self.company_a)
        manager_env = self._as_user(self.manager_a, self.company_a)
        sales_env = self._as_user(self.sales_a, self.company_a)
        op_env = self._as_user(self.operator_a, self.company_a)

        CustomizerOwner = owner_env['alter3d.document.customizer'].with_company(self.company_a.id)
        CustomizerOwner._bootstrap_default_customizers()

        all_fams = CustomizerOwner.search([('company_id', '=', self.company_a.id)])
        self.assertEqual(len(all_fams), 11)
        devis_cust = CustomizerOwner._get_company_customizer(self.company_a, 'devis')
        self.assertTrue(devis_cust)
        self.assertEqual(devis_cust.accent_hex_override, '#166FFF')
        self.assertEqual(devis_cust.custom_doc_title, 'DEVIS')

        # Operator & Sales can read customizer profiles, but cannot write, reset, create, or delete
        op_cust = op_env['alter3d.document.customizer'].browse(devis_cust.id)
        self.assertEqual(op_cust.read(['custom_doc_title'])[0]['custom_doc_title'], 'DEVIS')
        for denied_env in (op_env, sales_env):
            denied_rec = denied_env['alter3d.document.customizer'].browse(devis_cust.id)
            with self.assertRaises(AccessError):
                denied_rec.write({'custom_doc_title': 'HACKED'})
            with self.assertRaises(AccessError):
                denied_rec.action_reset_to_brand_defaults()
            with self.assertRaises(AccessError):
                denied_rec.unlink()

        # Invalid hex color or FIN-02 TVA wording outside Régime Réel rejected with ValidationError
        with self.assertRaises(ValidationError):
            devis_cust.write({'accent_hex_override': 'not-a-hex'})
        with self.assertRaises(ValidationError):
            devis_cust.write({'default_tax_exemption_note': 'TVA 19% incluse'})
        with self.assertRaises(ValidationError):
            devis_cust.write({'custom_doc_title': 'FACTURE OFFICIELLE'})

        # Global customizer edits on Devis
        devis_cust.write({
            'custom_doc_title': 'DEVIS INGÉNIERIE 3D',
            'custom_doc_category': 'OFFRE TECHNIQUE ATELIER',
            'header_tagline_override': 'Prototypage Rapide & Moules Silicone',
            'header_phone_1_override': '07 70 99 88 77',
            'seller_box_title': 'ATELIER ÉMETTEUR',
            'buyer_box_title': 'PARTENAIRE CLIENT',
            'col_1_label': 'CODE',
            'col_2_label': 'DESCRIPTION PIÈCE',
            'default_payment_mode': '50% Acompte · 50% Livraison',
            'default_bank_ccp_info': 'BEA Alger · RIB 002000123456',
            'default_observation_1': 'Garantie dimensionnelle ±0.15 mm',
            'left_signature_title': 'ACCORD DU DONNEUR D’ORDRE',
            'right_signature_title': 'VISA DIRECTION TECHNIQUE',
            'bottom_left_footer': 'ALTER 3D PRINT ALGÉRIE',
            'accent_hex_override': '#0F52BA',
        })

        svc_prod = owner_env['product.product'].with_company(self.company_a.id).create({
            'name': 'Cobalt Customizer Test Part',
            'default_code': 'COB-01',
            'type': 'service',
            'company_id': self.company_a.id,
            'list_price': 5000.0,
        })
        order = sales_env['sale.order'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'partner_id': self.customer_a.id,
            'alter3d_doc_mode': 'bon_simplifie',
            'order_line': [
                Command.create({
                    'product_id': svc_prod.id,
                    'name': 'Cobalt Bracket Set',
                    'product_uom_qty': 2.0,
                    'price_unit': 5000.0,
                    'tax_ids': [Command.clear()],
                }),
            ],
        })
        ReportSales = sales_env['ir.actions.report']
        devis_html = ReportSales._render_qweb_html(
            'alter3d_sales.report_brand_devis_svg_a4', [order.id]
        )[0].decode('utf-8')
        self.assertIn('DEVIS INGÉNIERIE 3D', devis_html)
        self.assertIn('OFFRE TECHNIQUE ATELIER', devis_html)
        self.assertIn('Prototypage Rapide &amp; Moules Silicone', devis_html)
        self.assertIn('07 70 99 88 77', devis_html)
        self.assertIn('ATELIER ÉMETTEUR', devis_html)
        self.assertIn('PARTENAIRE CLIENT', devis_html)
        self.assertIn('DESCRIPTION PIÈCE', devis_html)
        self.assertIn('50% Acompte · 50% Livraison', devis_html)
        self.assertIn('BEA Alger · RIB 002000123456', devis_html)
        self.assertIn('Garantie dimensionnelle ±0.15 mm', devis_html)
        self.assertIn('ACCORD DU DONNEUR D’ORDRE', devis_html)
        self.assertIn('VISA DIRECTION TECHNIQUE', devis_html)
        self.assertIn('ALTER 3D PRINT ALGÉRIE', devis_html)
        self.assertIn('#0F52BA', devis_html)

        # M1 (a): Sales refused on doc_custom_bank_line and doc_custom_title
        with self.assertRaises(AccessError):
            order.write({'doc_custom_bank_line': 'Rogue CCP 999999'})
        with self.assertRaises(AccessError):
            order.write({'doc_custom_title': 'DEVIS ROGUE'})

        # M1 (c): FIN-02 rejects TVA wording outside Régime Réel & FACTURE title on Bon Simplifié
        mgr_order = manager_env['sale.order'].browse(order.id)
        with self.assertRaises(ValidationError):
            mgr_order.write({'doc_custom_obs_1': 'Montant soumis à TVA 19%'})
        with self.assertRaises(ValidationError):
            mgr_order.write({'doc_custom_title': 'FACTURE DÉFINITIVE'})

        # Manager / Owner can set per-document overrides on draft sale.order
        mgr_order.write({
            'doc_custom_title': 'DEVIS URGENT SPÉCIAL',
            'doc_custom_subtitle': 'DOSSIER PRIORITAIRE',
            'doc_custom_payment_note': 'Paiement Comptant Espèces',
            'doc_custom_bank_line': 'Caisse Principale Atelier',
            'doc_custom_obs_1': 'Livraison express 24h',
            'doc_custom_left_sig': 'SIGNATURE CLIENT VIP',
            'doc_custom_right_sig': 'CACHET CO-FONDATEUR',
        })
        override_html = ReportSales._render_qweb_html(
            'alter3d_sales.report_brand_devis_svg_a4', [order.id]
        )[0].decode('utf-8')
        self.assertIn('DEVIS URGENT SPÉCIAL', override_html)
        self.assertIn('DOSSIER PRIORITAIRE', override_html)
        self.assertIn('Paiement Comptant Espèces', override_html)
        self.assertIn('Caisse Principale Atelier', override_html)
        self.assertIn('Livraison express 24h', override_html)
        self.assertIn('SIGNATURE CLIENT VIP', override_html)
        self.assertIn('CACHET CO-FONDATEUR', override_html)

        # M1 (b): Confirm order -> Manager & Sales locked out of doc_custom_*; Owner succeeds
        owner_order = owner_env['sale.order'].browse(order.id)
        owner_order.action_confirm()
        self.assertEqual(owner_order.state, 'sale')
        with self.assertRaises(AccessError):
            mgr_order.write({'doc_custom_obs_1': 'Manager post-confirm edit'})
        owner_order.write({'doc_custom_obs_1': 'Owner post-confirm note'})
        self.assertEqual(owner_order.doc_custom_obs_1, 'Owner post-confirm note')

        # Posted account.move lock: Manager refused on posted invoice; Owner succeeds
        if not self.env['account.journal'].sudo().search([('company_id', '=', self.company_a.id), ('type', '=', 'sale')], limit=1):
            self.env['account.chart.template'].try_loading('dz', company=self.company_a, install_demo=False)
        inv = owner_env['account.move'].with_company(self.company_a.id).create({
            'move_type': 'out_invoice',
            'company_id': self.company_a.id,
            'partner_id': self.customer_a.id,
            'invoice_date': fields.Date.today(),
            'alter3d_doc_mode': 'bon_simplifie',
            'invoice_line_ids': [
                Command.create({
                    'product_id': svc_prod.id,
                    'name': 'Cobalt Invoice Line',
                    'quantity': 1.0,
                    'price_unit': 5000.0,
                    'tax_ids': [Command.clear()],
                }),
            ],
        })
        inv.action_post()
        with self.assertRaises(AccessError):
            manager_env['account.move'].browse(inv.id).write({'doc_custom_obs_1': 'Manager edit on posted invoice'})
        inv.write({'doc_custom_obs_1': 'Owner amendment on posted invoice'})
        self.assertEqual(inv.doc_custom_obs_1, 'Owner amendment on posted invoice')

        # Reset customizer to 01-cobalt defaults
        devis_cust.action_reset_to_brand_defaults()
        self.assertEqual(devis_cust.custom_doc_title, 'DEVIS')
        self.assertEqual(devis_cust.accent_hex_override, '#166FFF')
        self.assertFalse(devis_cust.default_payment_mode)

        # Per-document overrides on alter3d.client.piece (Sales refused on doc_custom_title; Manager succeeds)
        with self.assertRaises(AccessError):
            sales_env['alter3d.client.piece'].with_company(self.company_a.id).create({
                'company_id': self.company_a.id,
                'partner_id': self.customer_a.id,
                'piece_name': 'Rogue Title Piece',
                'intake_purpose': 'scan_3d',
                'intake_condition_notes': 'Intact.',
                'doc_custom_title': 'SALES CUSTOM TITLE',
            })
        piece = manager_env['alter3d.client.piece'].with_company(self.company_a.id).create({
            'company_id': self.company_a.id,
            'partner_id': self.customer_a.id,
            'piece_name': 'Turbine Impeller Sample',
            'intake_purpose': 'scan_3d',
            'intake_condition_notes': 'Intact sample.',
            'doc_custom_title': 'BON D’ENTRÉE SCAN 3D',
            'doc_custom_subtitle': 'CUSTODY ATELIER',
            'doc_custom_obs_1': 'Manipulation avec gants nitrile uniquement',
            'doc_custom_left_sig': 'AGENT RÉCEPTION',
            'doc_custom_right_sig': 'CLIENT DÉPOSANT',
        })
        piece_html = ReportSales._render_qweb_html(
            'alter3d_documents.report_client_piece_reception_a4', [piece.id]
        )[0].decode('utf-8')
        self.assertIn('#166FFF', piece_html)
        self.assertIn('BON D’ENTRÉE SCAN 3D', piece_html)
        self.assertIn('CUSTODY ATELIER', piece_html)
        self.assertIn('Manipulation avec gants nitrile uniquement', piece_html)
        self.assertIn('AGENT RÉCEPTION', piece_html)
        self.assertIn('CLIENT DÉPOSANT', piece_html)

