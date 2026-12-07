import base64
from datetime import timedelta

from odoo import Command, api, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.service.model import call_kw
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.alter3d_files.models.file_vault import _ALLOWED_EXTENSIONS, _detect_file_format
from odoo.addons.alter3d_security.tests.common_rc import (
    assert_company_validator_reflection,
    assert_state_forge_refused,
    assert_two_company_isolation,
)


# Valid 1x1 PNG (transparent) and 1x1 PNG (variant) for photo inheritance testing
_PNG_TEMPLATE = base64.b64decode(
    b'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='
)
_PNG_VARIANT = base64.b64decode(
    b'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=='
)


@tagged('post_install', '-at_install')
class TestPhase2Files(TransactionCase):
    """P2-13, R-10, FD-8, A2, AR-1, AR1-R1 tests."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.ref('alter3d_core.company_alter_3d_print_synthetic')
        cls.company_b = cls.env.ref('alter3d_core.company_alter_candle_synthetic')
        cls.company_c = cls.env['res.company'].create({
            'name': 'Files Third Synthetic Co',
            'currency_id': cls.env.ref('base.DZD').id,
            'country_id': cls.env.ref('base.dz').id,
        })

        cls.group_owner = cls.env.ref('alter3d_security.group_alter3d_owner')
        cls.group_manager = cls.env.ref('alter3d_security.group_alter3d_manager')
        cls.group_sales = cls.env.ref('alter3d_security.group_alter3d_sales')
        cls.group_purchasing = cls.env.ref('alter3d_security.group_alter3d_purchasing')
        cls.group_operator = cls.env.ref('alter3d_security.group_alter3d_printer_operator')

        Users = cls.env['res.users']
        cls.owner_a = Users.create({
            'name': 'Files Owner A',
            'login': 'p2_fl_owner_a',
            'email': 'p2.fl.owner.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_b = Users.create({
            'name': 'Files Owner B',
            'login': 'p2_fl_owner_b',
            'email': 'p2.fl.owner.b@synthetic.alter3d.local',
            'company_id': cls.company_b.id,
            'company_ids': [Command.set([cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_dual = Users.create({
            'name': 'Files Owner Dual',
            'login': 'p2_fl_owner_dual',
            'email': 'p2.fl.owner.dual@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id, cls.company_b.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.owner_c = Users.create({
            'name': 'Files Owner C',
            'login': 'p2_fl_owner_c',
            'email': 'p2.fl.owner.c@synthetic.alter3d.local',
            'company_id': cls.company_c.id,
            'company_ids': [Command.set([cls.company_c.id])],
            'group_ids': [Command.set([cls.group_owner.id])],
        })
        cls.manager_a = Users.create({
            'name': 'Files Manager A',
            'login': 'p2_fl_mgr_a',
            'email': 'p2.fl.mgr.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_manager.id])],
        })
        cls.sales_a = Users.create({
            'name': 'Files Sales A',
            'login': 'p2_fl_sales_a',
            'email': 'p2.fl.sales.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_sales.id])],
        })
        cls.purch_a = Users.create({
            'name': 'Files Purchasing A',
            'login': 'p2_fl_purch_a',
            'email': 'p2.fl.purch.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_purchasing.id])],
        })
        cls.operator_a = Users.create({
            'name': 'Files Operator A',
            'login': 'p2_fl_op_a',
            'email': 'p2.fl.op.a@synthetic.alter3d.local',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            'group_ids': [Command.set([cls.group_operator.id])],
        })

    def _env_as(self, user, company):
        return api.Environment(self.env.cr, user.id, {'allowed_company_ids': [company.id]})

    def test_01_r10_draft_delete_vs_approved_lock_90d_trash_and_cad_metadata(self):
        """R-10 / RC-2: CAD/slicing metadata, Draft free replace/delete, Approved lock & 90-day recoverable Trash."""
        assert_company_validator_reflection(self, self.env, ('alter3d.',))

        owner_a_env = self._env_as(self.owner_a, self.company_a)
        mgr_a_env = self._env_as(self.manager_a, self.company_a)
        sales_a_env = self._env_as(self.sales_a, self.company_a)
        op_a_env = self._env_as(self.operator_a, self.company_a)

        cust_a = sales_a_env['res.partner'].create({
            'name': 'CAD Client A',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
        })

        # Draft asset freely replaceable and permanently deletable (R-10)
        draft_asset = sales_a_env['alter3d.file.asset'].create({
            'name': 'Bracket Prototype',
            'company_id': self.company_a.id,
            'res_model': 'res.partner',
            'res_id': cust_a.id,
            'asset_kind': 'cad_3mf',
            'file_format': '3mf',
            'estimated_grams': 42.5,
            'estimated_hours': 1.75,
            'printer_model_hint': 'Bambu P1S',
            'nozzle_hint': '0.4',
            'draft_filename': 'bracket_v1.3mf',
            'draft_file_data': base64.b64encode(b'PK\x03\x04_3MF_V1'),
        })
        self.assertEqual(draft_asset.state, 'draft')
        self.assertEqual(draft_asset.version_count, 1)

        # RC-2: Forging state / approved_by / in_trash or unauthorized approve refused
        assert_state_forge_refused(self, op_a_env, 'alter3d.file.asset', draft_asset, action_method='action_approve')

        # Replace draft freely
        draft_asset.replace_draft_file('bracket_v1_fixed.3mf', b'PK\x03\x04_3MF_V1_FIXED')
        self.assertEqual(draft_asset.version_count, 1)
        self.assertEqual(draft_asset.current_version_id.filename, 'bracket_v1_fixed.3mf')

        # Delete draft -> physically removed
        draft_id = draft_asset.id
        draft_asset.unlink()
        self.assertFalse(self.env['alter3d.file.asset'].sudo().with_context(active_test=False).search([('id', '=', draft_id)]))

        # Create & approve an asset -> locked & unlink moves to 90-day Trash
        approved_asset = sales_a_env['alter3d.file.asset'].create({
            'name': 'Final Customer Mold Master',
            'company_id': self.company_a.id,
            'res_model': 'res.partner',
            'res_id': cust_a.id,
            'asset_kind': 'cad_stl',
            'file_format': 'stl',
            'estimated_grams': 118.25,
            'estimated_hours': 4.5,
            'printer_model_hint': 'Bambu A1',
            'nozzle_hint': '0.2',
            'draft_filename': 'master_part.stl',
            'draft_file_data': base64.b64encode(b'solid master\nendsolid master\n'),
        })
        mgr_a_env['alter3d.file.asset'].browse(approved_asset.id).action_approve()
        self.assertEqual(approved_asset.state, 'approved')
        self.assertTrue(approved_asset.current_version_id.is_locked)

        # Approved version cannot be modified or deleted directly (even with forged context flags, F2)
        with self.assertRaises(AccessError):
            sales_a_env['alter3d.file.asset'].browse(approved_asset.id).replace_draft_file('hack.stl', b'bad')
        with self.assertRaises(AccessError):
            sales_a_env['alter3d.file.version'].browse(approved_asset.current_version_id.id).unlink()
        with self.assertRaises(AccessError):
            sales_a_env['ir.attachment'].browse(approved_asset.current_version_id.attachment_id.id).unlink()
        forged_del_ctx = {'context': {'_alter3d_draft_asset_delete': True}}
        with self.assertRaises(AccessError):
            call_kw(
                sales_a_env['alter3d.file.version'],
                'unlink',
                [[approved_asset.current_version_id.id]],
                forged_del_ctx,
            )
        with self.assertRaises(AccessError):
            call_kw(
                sales_a_env['ir.attachment'],
                'unlink',
                [[approved_asset.current_version_id.attachment_id.id]],
                forged_del_ctx,
            )
        with self.assertRaises(AccessError):
            call_kw(sales_a_env['alter3d.file.version'], '_unlink_internal', [[approved_asset.current_version_id.id]], {})
        with self.assertRaises(AccessError):
            call_kw(sales_a_env['ir.attachment'], '_unlink_vault_attachments', [[approved_asset.current_version_id.attachment_id.id]], {})

        # Deleting an Approved asset moves it into 90-day recoverable Trash!
        sales_a_env['alter3d.file.asset'].browse(approved_asset.id).unlink()
        trashed = self.env['alter3d.file.asset'].sudo().with_context(active_test=False).browse(approved_asset.id)
        self.assertTrue(trashed.exists())
        self.assertFalse(trashed.active)
        self.assertTrue(trashed.in_trash)
        self.assertEqual(trashed.state, 'trashed')
        self.assertTrue(trashed.trashed_at)
        self.assertAlmostEqual(
            (trashed.purge_after - trashed.trashed_at).total_seconds(),
            timedelta(days=90).total_seconds(),
            delta=5.0,
        )

        # Purge before 90 days expires is refused
        with self.assertRaises(ValidationError):
            owner_a_env['alter3d.file.asset'].with_context(active_test=False).browse(approved_asset.id).action_purge_expired()

        # Restore from Trash restores approved asset cleanly
        owner_a_env['alter3d.file.asset'].with_context(active_test=False).browse(approved_asset.id).action_restore_from_trash()
        self.assertTrue(approved_asset.active)
        self.assertFalse(approved_asset.in_trash)
        self.assertEqual(approved_asset.state, 'approved')

    def test_02_ar1_a2_fd8_attachment_isolation_copy_and_no_public_shares(self):
        """FD-8 / A2 / AR-1 / RC-3: Owning-record ACL inheritance, write-before-blob, public share block, and A2 copy."""
        owner_a_env = self._env_as(self.owner_a, self.company_a)
        owner_b_env = self._env_as(self.owner_b, self.company_b)
        sales_a_env = self._env_as(self.sales_a, self.company_a)
        purch_a_env = self._env_as(self.purch_a, self.company_a)

        prod_a = owner_a_env['product.template'].create({'name': 'Vault Part A', 'company_id': self.company_a.id})
        prod_b = owner_b_env['product.template'].create({'name': 'Vault Part B', 'company_id': self.company_b.id})

        asset_a = owner_a_env['alter3d.file.asset'].create({
            'name': 'Part A GCode',
            'company_id': self.company_a.id,
            'res_model': 'product.template',
            'res_id': prod_a.id,
            'asset_kind': 'gcode',
            'file_format': 'gcode',
            'draft_filename': 'part_a.gcode',
            'draft_file_data': base64.b64encode(b'G28\nG1 X10 Y10\n'),
        })
        asset_b = owner_b_env['alter3d.file.asset'].create({
            'name': 'Part B GCode',
            'company_id': self.company_b.id,
            'res_model': 'product.template',
            'res_id': prod_b.id,
            'asset_kind': 'gcode',
            'file_format': 'gcode',
            'draft_filename': 'part_b.gcode',
            'draft_file_data': base64.b64encode(b'G28\nG1 X20 Y20\n'),
        })
        assert_two_company_isolation(
            self,
            'alter3d.file.asset',
            asset_a,
            asset_b,
            {
                'only_a': self.owner_a,
                'only_b': self.owner_b,
                'dual': self.owner_dual,
                'no_grant': self.owner_c,
            },
            self.company_a,
            self.company_b,
            read_fields=['id', 'name', 'file_format'],
        )

        # OD-02 + FD-8: Sales cannot read/attach files owned by a Company A Supplier!
        sup_a = purch_a_env['res.partner'].create({
            'name': 'Private Vendor A',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'supplier',
        })
        sup_asset = purch_a_env['alter3d.file.asset'].create({
            'name': 'Vendor Quote PDF',
            'company_id': self.company_a.id,
            'res_model': 'res.partner',
            'res_id': sup_a.id,
            'asset_kind': 'certificate',
            'file_format': 'pdf',
            'draft_filename': 'vendor_quote.pdf',
            'draft_file_data': base64.b64encode(b'%PDF-1.4\n'),
        })
        with self.assertRaises(AccessError):
            sales_a_env['alter3d.file.asset'].browse(sup_asset.id).read(['name'])
        with self.assertRaises(AccessError):
            sales_a_env['ir.attachment'].browse(sup_asset.current_version_id.attachment_id.id).read(['name'])

        # AR-1: Write-before-blob refuses attaching onto record without write rights
        with self.assertRaises(AccessError):
            sales_a_env['ir.attachment'].create({
                'name': 'Unauthorized Attachment',
                'datas': base64.b64encode(b'secret'),
                'res_model': 'res.partner',
                'res_id': sup_a.id,
            })

        # FD-8: Public sharing and share tokens blocked on protected attachments (including forged install_mode=True, F1)
        with self.assertRaises(AccessError):
            asset_a.current_version_id.attachment_id.write({'public': True})
        with self.assertRaises(AccessError):
            asset_a.current_version_id.attachment_id.generate_access_token()
        cust_a = sales_a_env['res.partner'].create({
            'name': 'Vault Cust F1 A',
            'company_id': self.company_a.id,
            'alter3d_partner_role': 'customer',
        })
        cust_asset = sales_a_env['alter3d.file.asset'].create({
            'name': 'Cust Asset F1',
            'company_id': self.company_a.id,
            'res_model': 'res.partner',
            'res_id': cust_a.id,
            'asset_kind': 'cad_stl',
            'file_format': 'stl',
            'draft_filename': 'cust_f1.stl',
            'draft_file_data': base64.b64encode(b'solid c\nendsolid c\n'),
        })
        glb_asset = sales_a_env['alter3d.file.asset'].create({
            'name': 'Cust Mesh GLB',
            'company_id': self.company_a.id,
            'res_model': 'res.partner',
            'res_id': cust_a.id,
            'asset_kind': 'cad_glb',
            'draft_filename': 'housing_preview.glb',
            'draft_file_data': base64.b64encode(b'glTF\x02\x00\x00\x00'),
        })
        self.assertEqual(glb_asset.file_format, 'glb')
        # NIT-2: a standalone .gltf points at external .bin/texture files the vault never stores, so it is not
        # accepted as a 3D format: it falls back to 'other' on create and on a later version upload.
        gltf_asset = sales_a_env['alter3d.file.asset'].create({
            'name': 'Cust Mesh glTF',
            'company_id': self.company_a.id,
            'res_model': 'res.partner',
            'res_id': cust_a.id,
            'asset_kind': 'cad_glb',
            'draft_filename': 'housing_preview.gltf',
            'draft_file_data': base64.b64encode(b'{"asset": {"version": "2.0"}}'),
        })
        self.assertEqual(gltf_asset.file_format, 'other')
        self.assertEqual(gltf_asset.current_version_id.file_format, 'other')
        self.assertNotIn('gltf', _ALLOWED_EXTENSIONS)
        self.assertEqual(_detect_file_format('Scene.GLTF'), 'other')
        self.assertEqual(_detect_file_format('Scene.GLB'), 'glb')
        self.assertEqual(
            dict(sales_a_env['alter3d.file.asset']._fields['asset_kind'].selection)['cad_glb'],
            'GLB 3D Binary',
        )
        forged_install_ctx = {'context': {'install_mode': True}}
        with self.assertRaises(AccessError):
            call_kw(
                sales_a_env['ir.attachment'],
                'create',
                [[{
                    'name': 'Forged Public Vault Att',
                    'datas': base64.b64encode(b'leak'),
                    'res_model': 'alter3d.file.asset',
                    'res_id': cust_asset.id,
                    'public': True,
                }]],
                forged_install_ctx,
            )
        with self.assertRaises(AccessError):
            call_kw(
                sales_a_env['ir.attachment'],
                'write',
                [[cust_asset.current_version_id.attachment_id.id], {'public': True}],
                forged_install_ctx,
            )

        # A2: Deliberate same-company copy preserves provenance; cross-company copy refused
        prod_a2 = owner_a_env['product.template'].create({'name': 'Vault Part A2', 'company_id': self.company_a.id})
        copied = owner_a_env['alter3d.file.asset'].browse(asset_a.id).action_copy_to_record('product.template', prod_a2.id)
        self.assertEqual(copied.source_asset_id, asset_a)
        self.assertNotEqual(copied.current_version_id.attachment_id, asset_a.current_version_id.attachment_id)
        with self.assertRaises(AccessError):
            self._env_as(self.owner_dual, self.company_a)['alter3d.file.asset'].browse(asset_a.id).action_copy_to_record(
                'product.template', prod_b.id
            )

        # @api.private RPC blocked
        with self.assertRaises(AccessError):
            call_kw(sales_a_env['ir.attachment'], '_is_alter3d_protected_owner', ['res.partner'], {})

    def test_03_r10_variant_photo_inheritance_effective_image_1920(self):
        """R-10: Product variants inherit template photo via effective_image_1920 unless given their own."""
        owner_a_env = self._env_as(self.owner_a, self.company_a)
        tmpl_b64 = base64.b64encode(_PNG_TEMPLATE)
        var_b64 = base64.b64encode(_PNG_VARIANT)

        attr = owner_a_env['product.attribute'].create({'name': 'Filament Color Test'})
        val_red = owner_a_env['product.attribute.value'].create({'name': 'Red', 'attribute_id': attr.id})
        val_blue = owner_a_env['product.attribute.value'].create({'name': 'Blue', 'attribute_id': attr.id})

        tmpl = owner_a_env['product.template'].create({
            'name': 'Multi-Color Printed Vase',
            'company_id': self.company_a.id,
            'image_1920': tmpl_b64,
            'attribute_line_ids': [Command.create({
                'attribute_id': attr.id,
                'value_ids': [Command.set([val_red.id, val_blue.id])],
            })],
        })
        variants = tmpl.product_variant_ids.sorted('id')
        self.assertEqual(len(variants), 2)
        v_red, v_blue = variants[0], variants[1]

        # Variant without own photo inherits template photo
        self.assertFalse(v_red.has_own_variant_image)
        self.assertTrue(v_red.effective_image_1920)
        self.assertEqual(v_red.effective_image_1920, tmpl.image_1920)

        # Variant given its own photo overrides effective_image_1920 without altering sibling
        v_blue.write({'image_variant_1920': var_b64})
        self.assertTrue(v_blue.has_own_variant_image)
        self.assertEqual(v_blue.effective_image_1920, v_blue.image_variant_1920)
        self.assertNotEqual(v_blue.effective_image_1920, v_red.effective_image_1920)
