import io
import zipfile

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from odoo.addons.alter3d_files.models.file_vault import _decode_raw_bytes


MATERIAL_DENSITY_PRESETS = {
    'platinum_silicone': 1.15,
    'tin_silicone': 1.20,
    'petg_sheet': 1.27,
    'pc_optical': 1.20,
    'frp_resin': 1.55,
    'wax_soy': 0.90,
    'pla': 1.24,
}


class Alter3dMoldWeightWizard(models.TransientModel):
    """MOLD-CALC-01: Dual Weight Wizard (L x W x H ±15-25% approx vs .STL/.3MF CAD mesh cm3 x density 98-99%)."""

    _name = 'alter3d.mold.weight.wizard'
    _description = 'ALTER3D Dual Mold Weight Calculator Wizard (MOLD-CALC-01)'
    _inherit = ['alter3d.company.validator.mixin']
    _check_company_auto = True

    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        default=lambda self: self.env.company,
    )
    calc_mode = fields.Selection(
        selection=[
            ('lwh_approx', 'L × W × H Shell Approx (±15–25%)'),
            ('cad_exact', 'CAD Exact Mesh (.STL / .3MF, 98–99% Accuracy)'),
        ],
        string='Calculation Mode',
        required=True,
        default='lwh_approx',
    )
    lwh_geometry = fields.Selection(
        selection=[
            ('box_pour', 'Silicone Mold Box Pour (Box - Cavity Displacement %)'),
            ('shell_wall', 'Thermoform / FRP Hollow Shell Wall (mm)'),
        ],
        string='Approx Geometry Type',
        required=True,
        default='box_pour',
    )
    accuracy_badge = fields.Char(string='Accuracy Badge', compute='_compute_mold_weights')

    mold_job_id = fields.Many2one(
        'alter3d.mold.job',
        string='Target Mold Job (Optional)',
        check_company=True,
        ondelete='cascade',
    )
    mold_master_id = fields.Many2one(
        'alter3d.mold.master',
        string='Target Master Buck (Optional)',
        check_company=True,
        ondelete='cascade',
    )
    material_product_id = fields.Many2one(
        'product.product',
        string='Polymer / Silicone Material (Optional)',
        check_company=True,
        ondelete='set null',
    )
    material_preset = fields.Selection(
        selection=[
            ('platinum_silicone', 'Platinum RTV-2 Silicone (1.15 g/cm³)'),
            ('tin_silicone', 'Tin RTV-2 Silicone (1.20 g/cm³)'),
            ('petg_sheet', 'Thermoform PETG / APET Sheet (1.27 g/cm³)'),
            ('pc_optical', 'Optical Polycarbonate PC (1.20 g/cm³)'),
            ('frp_resin', 'Fiberglass FRP Mother-Mold Resin (1.55 g/cm³)'),
            ('wax_soy', 'Soy / Paraffin Candle Wax (0.90 g/cm³)'),
            ('pla', 'PLA+ Master Filament (1.24 g/cm³)'),
            ('custom', 'Custom Density'),
        ],
        string='Material Density Preset',
        required=True,
        default='platinum_silicone',
    )
    density_g_cm3 = fields.Float(string='Density (g/cm³)', digits=(6, 3), required=True, default=1.15)
    waste_allowance_pct = fields.Float(string='Pour / Mix Waste Allowance (%)', digits=(5, 2), default=8.0)

    # Mode 1: Fast L x W x H Approx inputs (mm)
    length_mm = fields.Float(string='Length L (mm)', digits=(10, 2), default=120.0)
    width_mm = fields.Float(string='Width W (mm)', digits=(10, 2), default=80.0)
    height_mm = fields.Float(string='Height H (mm)', digits=(10, 2), default=45.0)
    cavity_displacement_pct = fields.Float(
        string='Master Cavity Displacement (%)',
        digits=(5, 2),
        default=35.0,
        help='Fraction of outer mold box volume occupied by the positive master buck.',
    )
    shell_wall_mm = fields.Float(string='Shell Wall Thickness (mm)', digits=(8, 2), default=4.0)

    # Mode 2: Exact CAD (.stl / .3mf) inputs
    file_asset_id = fields.Many2one(
        'alter3d.file.asset',
        string='Vault CAD Asset (.stl / .3mf)',
        check_company=True,
        ondelete='set null',
    )
    cad_filename = fields.Char(string='Uploaded CAD Filename')
    cad_file_data = fields.Binary(string='Upload .STL / .3MF Mesh', attachment=False)
    cad_volume_cm3 = fields.Float(string='CAD Mesh Volume (cm³)', digits=(12, 3), default=0.0)

    # Results
    net_volume_cm3 = fields.Float(string='Computed Net Volume (cm³)', digits=(12, 3), compute='_compute_mold_weights')
    net_weight_grams = fields.Float(string='Net Material Weight (g)', digits=(12, 2), compute='_compute_mold_weights')
    recommended_pour_grams = fields.Float(string='Recommended Pour / Sheet Weight (g)', digits=(12, 2), compute='_compute_mold_weights')
    min_range_grams = fields.Float(string='Expected Min (g)', digits=(12, 2), compute='_compute_mold_weights')
    max_range_grams = fields.Float(string='Expected Max (g)', digits=(12, 2), compute='_compute_mold_weights')

    @api.onchange('material_preset')
    def _onchange_material_preset(self):
        if self.material_preset in MATERIAL_DENSITY_PRESETS:
            self.density_g_cm3 = MATERIAL_DENSITY_PRESETS[self.material_preset]

    @api.onchange('material_product_id')
    def _onchange_material_product_id(self):
        if self.material_product_id and self.material_product_id.alter3d_density_g_cm3 > 0.0:
            self.density_g_cm3 = self.material_product_id.alter3d_density_g_cm3
            self.material_preset = 'custom'

    @api.model
    @api.private
    def _extract_3mf_mesh_volume_cm3(self, raw_bytes, filename):
        """Parse 3MF via Phase 8 PRO-04 safe parser first, then compute exact signed mesh volume in cm3."""
        parser = self.env['alter3d.bambu.file.parser']
        parsed = parser._parse_3mf_bytes(raw_bytes, filename=filename)
        if float(parsed.get('volume_cm3') or 0.0) > 0.0:
            return round(float(parsed['volume_cm3']), 3)

        signed_vol = 0.0
        with zipfile.ZipFile(io.BytesIO(raw_bytes), 'r') as zf:
            for zi in zf.infolist():
                norm = parser._validate_zip_member_safety(zi)
                if zi.is_dir() or not norm.lower().endswith('.model'):
                    continue
                _sz, xml_bytes = parser._read_zip_member_bounded(zf, zi, 20 * 1024 * 1024, 50 * 1024 * 1024)
                root = parser._parse_safe_xml_bytes(xml_bytes, norm)
                for mesh in root.iter():
                    if mesh.tag.split('}')[-1].lower() != 'mesh':
                        continue
                    verts = []
                    tris = []
                    for child in mesh.iter():
                        ctag = child.tag.split('}')[-1].lower()
                        if ctag == 'vertex':
                            try:
                                verts.append((
                                    float(child.attrib['x']),
                                    float(child.attrib['y']),
                                    float(child.attrib['z']),
                                ))
                            except (KeyError, ValueError):
                                continue
                        elif ctag == 'triangle':
                            try:
                                tris.append((
                                    int(child.attrib['v1']),
                                    int(child.attrib['v2']),
                                    int(child.attrib['v3']),
                                ))
                            except (KeyError, ValueError):
                                continue
                    for i0, i1, i2 in tris:
                        if 0 <= i0 < len(verts) and 0 <= i1 < len(verts) and 0 <= i2 < len(verts):
                            x0, y0, z0 = verts[i0]
                            x1, y1, z1 = verts[i1]
                            x2, y2, z2 = verts[i2]
                            signed_vol += (
                                x0 * (y1 * z2 - y2 * z1)
                                - y0 * (x1 * z2 - x2 * z1)
                                + z0 * (x1 * y2 - x2 * y1)
                            ) / 6.0
        return round(abs(signed_vol) / 1000.0, 3)

    @api.private
    def _extract_volume_from_source(self):
        """Safely inspect uploaded or Vault-linked .stl / .3mf mesh without ever writing to disk."""
        self.ensure_one()
        raw_bytes = b''
        fname = (self.cad_filename or '').strip()

        if self.cad_file_data:
            raw_bytes = _decode_raw_bytes(self.cad_file_data)
            fname = fname or 'mesh.stl'
        elif self.file_asset_id:
            asset = self.file_asset_id
            if asset.company_id.id != self.company_id.id:
                raise AccessError(_('Cross-company CAD file access is forbidden.'))
            asset._validate_owner_record(asset.company_id.id, asset.res_model, asset.res_id, 'read')
            ver = asset.sudo().current_version_id
            if ver and ver.attachment_id and ver.attachment_id.datas:
                raw_bytes = _decode_raw_bytes(ver.attachment_id.datas)
                fname = ver.filename or f'{asset.name}.{asset.file_format}'

        if not raw_bytes:
            return float(self.cad_volume_cm3 or 0.0)

        parser = self.env['alter3d.bambu.file.parser']
        lower_name = fname.lower()
        if lower_name.endswith('.3mf'):
            vol_cm3 = self._extract_3mf_mesh_volume_cm3(raw_bytes, fname)
        elif lower_name.endswith('.stl'):
            parsed = parser._parse_stl_bytes(raw_bytes, filename=fname)
            vol_cm3 = float(parsed.get('volume_cm3') or 0.0)
        else:
            raise ValidationError(_('MOLD-CALC-01: CAD Exact mode accepts only .stl or .3mf / .gcode.3mf meshes.'))

        if vol_cm3 <= 0.0:
            raise ValidationError(_('MOLD-CALC-01: Extracted CAD mesh volume must be strictly positive (check watertight mesh).'))
        return round(vol_cm3, 3)

    @api.depends(
        'calc_mode', 'lwh_geometry', 'density_g_cm3', 'waste_allowance_pct',
        'length_mm', 'width_mm', 'height_mm', 'cavity_displacement_pct', 'shell_wall_mm',
        'cad_volume_cm3',
    )
    def _compute_mold_weights(self):
        for wiz in self:
            density = max(0.0, float(wiz.density_g_cm3 or 0.0))
            waste_pct = max(0.0, float(wiz.waste_allowance_pct or 0.0))
            if wiz.calc_mode == 'lwh_approx':
                L = max(0.0, float(wiz.length_mm or 0.0))
                W = max(0.0, float(wiz.width_mm or 0.0))
                H = max(0.0, float(wiz.height_mm or 0.0))
                outer_cm3 = (L * W * H) / 1000.0
                if wiz.lwh_geometry == 'shell_wall':
                    t = max(0.0, float(wiz.shell_wall_mm or 0.0))
                    inner_l = max(0.0, L - 2.0 * t)
                    inner_w = max(0.0, W - 2.0 * t)
                    inner_h = max(0.0, H - t)
                    vol_cm3 = max(0.0, outer_cm3 - ((inner_l * inner_w * inner_h) / 1000.0))
                else:
                    disp = min(95.0, max(0.0, float(wiz.cavity_displacement_pct or 0.0)))
                    vol_cm3 = outer_cm3 * (1.0 - disp / 100.0)
                badge = 'Approx ±15–25% (L × W × H Shell / Pour)'
                band = 0.20
            else:
                vol_cm3 = max(0.0, float(wiz.cad_volume_cm3 or 0.0))
                badge = 'Exact 98–99% (CAD Mesh cm³ × Density)'
                band = 0.015

            net_vol = round(vol_cm3, 3)
            net_g = round(net_vol * density, 2)
            rec_g = round(net_g * (1.0 + waste_pct / 100.0), 2)
            wiz.accuracy_badge = badge
            wiz.net_volume_cm3 = net_vol
            wiz.net_weight_grams = net_g
            wiz.recommended_pour_grams = rec_g
            wiz.min_range_grams = round(net_g * (1.0 - band), 2)
            wiz.max_range_grams = round(net_g * (1.0 + band), 2)

    def action_compute_and_apply(self):
        """Validate mode inputs, extract CAD mesh volume if needed, and optionally update Draft Mold Job."""
        self.ensure_one()
        if float(self.density_g_cm3 or 0.0) <= 0.0:
            raise ValidationError(_('MOLD-CALC-01: Material density (g/cm³) must be strictly positive.'))
        if float(self.waste_allowance_pct or 0.0) < 0.0 or float(self.waste_allowance_pct or 0.0) > 50.0:
            raise ValidationError(_('MOLD-CALC-01: Waste allowance must be between 0% and 50%.'))

        if self.calc_mode == 'lwh_approx':
            if self.length_mm <= 0.0 or self.width_mm <= 0.0 or self.height_mm <= 0.0:
                raise ValidationError(_('MOLD-CALC-01: Length, Width, and Height must be strictly positive (mm).'))
        else:
            vol = self._extract_volume_from_source()
            if vol <= 0.0:
                raise ValidationError(_('MOLD-CALC-01: Provide a valid .STL/.3MF mesh or positive CAD volume (cm³).'))
            self.cad_volume_cm3 = vol

        self.invalidate_recordset(['net_volume_cm3', 'net_weight_grams', 'recommended_pour_grams', 'min_range_grams', 'max_range_grams', 'accuracy_badge'])
        if self.mold_job_id:
            job = self.mold_job_id
            job._assert_mold_staff()
            if job.state != 'draft':
                raise ValidationError(_('MOLD-CALC-01: Planned grams can only be pushed onto a Draft mold job.'))
            job.write({'planned_primary_grams': self.recommended_pour_grams})
        return {
            'net_volume_cm3': self.net_volume_cm3,
            'net_weight_grams': self.net_weight_grams,
            'recommended_pour_grams': self.recommended_pour_grams,
            'accuracy_badge': self.accuracy_badge,
            'min_range_grams': self.min_range_grams,
            'max_range_grams': self.max_range_grams,
        }
