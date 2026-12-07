import base64
import hashlib
import io
import json
import math
from pathlib import PurePosixPath
import re
import stat
import struct
import zipfile

from PIL import Image, ImageDraw
from defusedxml import DefusedXmlException
from defusedxml import ElementTree as DefusedET

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from odoo.addons.alter3d_files.models.file_vault import _decode_raw_bytes
from odoo.addons.alter3d_security.models.alter3d_security_settings import _WORKFLOW_TOKEN


MAX_3MF_ARCHIVE_BYTES = 50 * 1024 * 1024
MAX_3MF_ENTRIES = 500
MAX_3MF_ENTRY_UNCOMPRESSED_BYTES = 20 * 1024 * 1024
MAX_3MF_MODEL_UNCOMPRESSED_BYTES = 200 * 1024 * 1024
MAX_3MF_TOTAL_UNCOMPRESSED_BYTES = 250 * 1024 * 1024
MAX_3MF_COMPRESSION_RATIO = 100.0
STREAM_MODEL_THRESHOLD_BYTES = 4 * 1024 * 1024
MAX_3MF_MODEL_DOM_BYTES = 32 * 1024 * 1024
MAX_3MF_COMPONENT_EXPANSIONS = 2_000
MAX_3MF_RESOLVED_VERTICES = 500_000
MAX_3MF_RESOLVED_TRIANGLES = 500_000
MAX_3MF_BUILD_ITEMS = 200
MAX_3MF_MODEL_ELEM_VISITS = 500_000
MAX_3MF_RAW_PRIMITIVES = 350_000

MAX_STL_BYTES = 64 * 1024 * 1024
MAX_STL_TRIANGLES = 2_000_000
_CHUNK_SIZE = 65536
_STREAM_TAG_TAIL_LIMIT = 65536
_MODEL_VERTEX_RE = re.compile(
    rb'<vertex\b[^>]*\bx\s*=\s*["\']([^"\']+)["\'][^>]*\by\s*=\s*["\']([^"\']+)["\'][^>]*\bz\s*=\s*["\']([^"\']+)["\']',
    re.IGNORECASE,
)
_MODEL_TRI_RE = re.compile(rb'<triangle\b', re.IGNORECASE)

_NOZZLE_MAP = ('0.2', '0.4', '0.6', '0.8')
_MATERIAL_CODES = ('PLA+', 'PLA', 'PETG', 'ABS', 'ASA', 'TPU', 'PA-CF', 'PVA')
_ASCII_VERTEX_RE = re.compile(
    r'^\s*vertex\s+([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s+'
    r'([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s+'
    r'([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*$'
)


class Alter3dBambuFileParser(models.AbstractModel):
    """PRO-04: Pure-Python safe .3mf / .gcode.3mf / .stl parser (no shell-outs, no disk writes)."""

    _name = 'alter3d.bambu.file.parser'
    _description = 'ALTER3D Safe 3MF and STL Parser'

    @api.model
    @api.private
    def _validate_zip_member_safety(self, zinfo):
        """Reject zip-slip (../), absolute paths, backslashes, null bytes, and symlinks."""
        raw_name = zinfo.filename or ''
        if '\x00' in raw_name:
            raise ValidationError(_('PRO-04 Security: Archive entry contains null byte.'))
        if '\\' in raw_name or raw_name.startswith('/'):
            raise ValidationError(_('PRO-04 Zip-Slip blocked: unsafe archive path "%s".') % raw_name)
        if len(raw_name) >= 2 and raw_name[1] == ':':
            raise ValidationError(_('PRO-04 Zip-Slip blocked: drive-qualified path "%s".') % raw_name)
        mode = (zinfo.external_attr >> 16) & 0o170000
        if mode and stat.S_ISLNK(mode):
            raise ValidationError(_('PRO-04 Security: Symlink entry blocked inside 3MF archive ("%s").') % raw_name)

        parts = PurePosixPath(raw_name).parts
        if any(part in ('..', '') for part in parts if part != '.'):
            raise ValidationError(_('PRO-04 Zip-Slip blocked: path traversal segment in "%s".') % raw_name)
        if '..' in raw_name.split('/'):
            raise ValidationError(_('PRO-04 Zip-Slip blocked: traversal sequence in "%s".') % raw_name)
        return raw_name.lstrip('./')

    @api.model
    @api.private
    def _read_zip_member_bounded(self, zf, zinfo, max_bytes, total_budget_left, collect_bytes=True):
        """Stream zip entry in chunks counting actual decompressed bytes to stop spoofed-header zip bombs."""
        if zinfo.file_size > max_bytes or zinfo.file_size > total_budget_left:
            raise ValidationError(_(
                'PRO-04 Zip-Bomb blocked: entry "%(name)s" declared size %(sz)s exceeds safe limit.'
            ) % {'name': zinfo.filename, 'sz': zinfo.file_size})

        limit = min(max_bytes, total_budget_left)
        actual_size = 0
        buf = bytearray() if collect_bytes else None
        with zf.open(zinfo, 'r') as member_fp:
            while True:
                chunk = member_fp.read(_CHUNK_SIZE)
                if not chunk:
                    break
                actual_size += len(chunk)
                if actual_size > limit:
                    raise ValidationError(_(
                        'PRO-04 Zip-Bomb blocked: entry "%s" uncompressed stream exceeds limit.'
                    ) % zinfo.filename)
                if zinfo.compress_size > 0 and actual_size > (1024 * 1024):
                    if (actual_size / float(zinfo.compress_size)) > MAX_3MF_COMPRESSION_RATIO:
                        raise ValidationError(_(
                            'PRO-04 Zip-Bomb blocked: abnormal compression ratio on "%s".'
                        ) % zinfo.filename)
                if collect_bytes:
                    buf.extend(chunk)
        return actual_size, bytes(buf) if collect_bytes else b''

    @api.model
    @api.private
    def _stream_scan_large_model_entry(self, zf, zinfo, max_bytes, total_budget_left, result):
        """Stream large .model XML entries in 64KB chunks (O(1) RAM) while enforcing zip-bomb & XXE safety."""
        if zinfo.file_size > max_bytes or zinfo.file_size > total_budget_left:
            raise ValidationError(_(
                'PRO-04 Zip-Bomb blocked: model entry "%(name)s" declared size %(sz)s exceeds safe limit.'
            ) % {'name': zinfo.filename, 'sz': zinfo.file_size})

        limit = min(max_bytes, total_budget_left)
        actual_size = 0
        tail = b''
        prev_lower_tail = b''
        tri_count = 0
        min_x = min_y = min_z = math.inf
        max_x = max_y = max_z = -math.inf

        with zf.open(zinfo, 'r') as member_fp:
            while True:
                chunk = member_fp.read(_CHUNK_SIZE)
                if not chunk:
                    break
                actual_size += len(chunk)
                if actual_size > limit:
                    raise ValidationError(_(
                        'PRO-04 Zip-Bomb blocked: model entry "%s" uncompressed stream exceeds limit.'
                    ) % zinfo.filename)
                if zinfo.compress_size > 0 and actual_size > (1024 * 1024):
                    if (actual_size / float(zinfo.compress_size)) > MAX_3MF_COMPRESSION_RATIO:
                        raise ValidationError(_(
                            'PRO-04 Zip-Bomb blocked: abnormal compression ratio on "%s".'
                        ) % zinfo.filename)

                chunk_lower = prev_lower_tail + chunk.lower()
                if b'<!doctype' in chunk_lower or b'<!entity' in chunk_lower:
                    raise ValidationError(_(
                        'PRO-04 XML Security blocked: DOCTYPE / ENTITY expansion is forbidden in %s.'
                    ) % zinfo.filename)
                prev_lower_tail = chunk_lower[-32:]

                buf = tail + chunk
                last_gt = buf.rfind(b'>')
                if last_gt >= 0:
                    scan_slice = buf[:last_gt + 1]
                    tail = buf[last_gt + 1:]
                    tri_count += len(_MODEL_TRI_RE.findall(scan_slice))
                    for m in _MODEL_VERTEX_RE.finditer(scan_slice):
                        try:
                            vx = float(m.group(1))
                            vy = float(m.group(2))
                            vz = float(m.group(3))
                        except ValueError:
                            continue
                        if math.isfinite(vx) and math.isfinite(vy) and math.isfinite(vz):
                            min_x = min(min_x, vx)
                            min_y = min(min_y, vy)
                            min_z = min(min_z, vz)
                            max_x = max(max_x, vx)
                            max_y = max(max_y, vy)
                            max_z = max(max_z, vz)
                else:
                    tail = buf
                if len(tail) > _STREAM_TAG_TAIL_LIMIT:
                    tail = tail[-_STREAM_TAG_TAIL_LIMIT:]

        if tail:
            tri_count += len(_MODEL_TRI_RE.findall(tail))
            for m in _MODEL_VERTEX_RE.finditer(tail):
                try:
                    vx = float(m.group(1))
                    vy = float(m.group(2))
                    vz = float(m.group(3))
                except ValueError:
                    continue
                if math.isfinite(vx) and math.isfinite(vy) and math.isfinite(vz):
                    min_x = min(min_x, vx)
                    min_y = min(min_y, vy)
                    min_z = min(min_z, vz)
                    max_x = max(max_x, vx)
                    max_y = max(max_y, vy)
                    max_z = max(max_z, vz)

        if tri_count:
            result['triangle_count'] += tri_count
        if math.isfinite(min_x):
            bx = round(max(0.0, max_x - min_x), 2)
            by = round(max(0.0, max_y - min_y), 2)
            bz = round(max(0.0, max_z - min_z), 2)
            result['bbox_x_mm'] = max(result['bbox_x_mm'], bx)
            result['bbox_y_mm'] = max(result['bbox_y_mm'], by)
            result['bbox_z_mm'] = max(result['bbox_z_mm'], bz)
        return actual_size

    @api.model
    @api.private
    def _parse_safe_xml_bytes(self, xml_bytes, label='XML'):
        """Parse XML with defusedxml while explicitly rejecting DOCTYPE/ENTITY declarations."""
        head_lower = xml_bytes[:4096].lower()
        if b'<!doctype' in head_lower or b'<!entity' in head_lower or b'<!entity' in xml_bytes.lower():
            raise ValidationError(_(
                'PRO-04 XML Security blocked: DOCTYPE / ENTITY expansion is forbidden in %s.'
            ) % label)
        try:
            return DefusedET.fromstring(xml_bytes)
        except DefusedXmlException as exc:
            raise ValidationError(_('PRO-04 XML Security blocked unsafe %s payload.') % label) from exc
        except Exception as exc:
            raise ValidationError(_('PRO-04 Malformed XML in %s.') % label) from exc

    @api.model
    @api.private
    def _normalize_nozzle(self, raw_val):
        if raw_val is None or raw_val is False:
            return False
        s = str(raw_val).strip().lower().replace('mm', '').strip()
        try:
            num = f'{float(s):.1f}'
            if num in _NOZZLE_MAP:
                return num
        except ValueError:
            pass
        return False

    @api.model
    @api.private
    def _normalize_material(self, raw_val):
        if not raw_val:
            return False
        up = str(raw_val).strip().upper()
        for mat in _MATERIAL_CODES:
            if mat in up:
                return mat
        return False

    @api.model
    @api.private
    def _parse_3mf_bytes(self, raw_bytes, filename='model.3mf', extract_piece_renders=False):
        """Safely parse .3mf / .gcode.3mf in memory and extract Bambu metadata, thumbnails & risk alerts."""
        if not raw_bytes:
            raise ValidationError(_('Cannot parse empty 3MF file.'))
        if len(raw_bytes) > MAX_3MF_ARCHIVE_BYTES:
            raise ValidationError(_('PRO-04 Zip-Bomb blocked: 3MF archive exceeds maximum compressed size.'))

        try:
            zf = zipfile.ZipFile(io.BytesIO(raw_bytes), 'r')
        except zipfile.BadZipFile as exc:
            raise ValidationError(_('Invalid or corrupted .3mf ZIP archive (%s).') % filename) from exc

        result = {
            'file_format': '3mf',
            'estimated_grams': 0.0,
            'estimated_purge_grams': 0.0,
            'estimated_hours': 0.0,
            'plate_count': 1,
            'longest_plate_hours': 0.0,
            'plate_index': 1,
            'plate_name': '',
            'printer_model_hint': '',
            'nozzle_hint': False,
            'material_hint': '',
            'filament_color_hex': '',
            'filament_colors': [],
            'studio_version': '',
            'triangle_count': 0,
            'bbox_x_mm': 0.0,
            'bbox_y_mm': 0.0,
            'bbox_z_mm': 0.0,
            'volume_cm3': 0.0,
            'has_plate_thumbnail': False,
            'plate_thumbnail_b64': '',
            'piece_renders': [],
            'pro04_risk_level': 'low',
            'pro04_risk_notes': 'OK',
            'extraction_status': 'imported',
        }

        with zf:
            infos = zf.infolist()
            if len(infos) > MAX_3MF_ENTRIES:
                raise ValidationError(_('PRO-04 Zip-Bomb blocked: too many archive entries (%s).') % len(infos))

            total_declared = sum(max(0, zi.file_size) for zi in infos)
            if total_declared > MAX_3MF_TOTAL_UNCOMPRESSED_BYTES:
                raise ValidationError(_(
                    'PRO-04 Zip-Bomb blocked: declared total uncompressed size (%s bytes) exceeds safe limit.'
                ) % total_declared)

            budget_left = MAX_3MF_TOTAL_UNCOMPRESSED_BYTES
            dom_budget_left = MAX_3MF_MODEL_DOM_BYTES
            model_uncompressed_left = MAX_3MF_MODEL_UNCOMPRESSED_BYTES
            metadata_blobs = {}
            wanted_meta = {
                'metadata/slice_info.config',
                'metadata/project_settings.config',
                'metadata/model_settings.config',
                '3d/3dmodel.model',
                '[content_types].xml',
            }

            for zi in infos:
                norm = self._validate_zip_member_safety(zi)
                if zi.is_dir():
                    continue
                lower_norm = norm.lower()
                is_plate_png = lower_norm.startswith('metadata/plate_') and lower_norm.endswith('.png')
                if lower_norm == 'metadata/plate_1.png' or is_plate_png:
                    result['has_plate_thumbnail'] = True
                is_model = lower_norm.endswith('.model')
                max_entry = MAX_3MF_MODEL_UNCOMPRESSED_BYTES if is_model else MAX_3MF_ENTRY_UNCOMPRESSED_BYTES
                if is_model and zi.file_size > STREAM_MODEL_THRESHOLD_BYTES:
                    if model_uncompressed_left <= 0 or (zi.file_size <= max_entry and zi.file_size > model_uncompressed_left):
                        raise ValidationError(_(
                            'PRO-04 Zip-Bomb blocked: cumulative 3MF .model payload exceeds safe limit.'
                        ))
                    try:
                        sz = self._stream_scan_large_model_entry(
                            zf,
                            zi,
                            min(max_entry, model_uncompressed_left),
                            budget_left,
                            result,
                        )
                    except ValidationError as exc:
                        if model_uncompressed_left < max_entry and 'exceeds safe limit' in str(exc):
                            raise ValidationError(_(
                                'PRO-04 Zip-Bomb blocked: cumulative 3MF .model payload exceeds safe limit.'
                            )) from exc
                        raise
                    budget_left -= sz
                    model_uncompressed_left -= sz
                    continue

                is_wanted = (
                    lower_norm in wanted_meta
                    or (lower_norm.startswith('metadata/plate_') and (lower_norm.endswith('.json') or lower_norm.endswith('.png')))
                    or is_model
                    or lower_norm.endswith('.config')
                    or lower_norm.endswith('.xml')
                )
                is_dom_xml = is_wanted and (is_model or lower_norm.endswith('.xml') or lower_norm.endswith('.config'))
                # Enforce cumulative DOM bytes cap across ALL .model/XML entries regardless of spoofed zi.file_size
                if is_dom_xml:
                    if dom_budget_left <= 0 or (zi.file_size <= max_entry and zi.file_size > dom_budget_left):
                        raise ValidationError(_(
                            'PRO-04 Zip-Bomb blocked: cumulative 3MF XML/model DOM payload exceeds safe limit.'
                        ))
                    if is_model and (model_uncompressed_left <= 0 or (zi.file_size <= max_entry and zi.file_size > model_uncompressed_left)):
                        raise ValidationError(_(
                            'PRO-04 Zip-Bomb blocked: cumulative 3MF .model payload exceeds safe limit.'
                        ))
                    dom_cap = min(max_entry, dom_budget_left, model_uncompressed_left if is_model else dom_budget_left)
                else:
                    dom_cap = max_entry
                try:
                    sz, content = self._read_zip_member_bounded(
                        zf,
                        zi,
                        dom_cap,
                        budget_left,
                        collect_bytes=is_wanted,
                    )
                except ValidationError as exc:
                    if is_dom_xml and dom_cap < max_entry and 'exceeds safe limit' in str(exc):
                        raise ValidationError(_(
                            'PRO-04 Zip-Bomb blocked: cumulative 3MF XML/model DOM payload exceeds safe limit.'
                        )) from exc
                    raise
                budget_left -= sz
                if is_dom_xml:
                    dom_budget_left -= sz
                if is_model:
                    model_uncompressed_left -= sz
                if is_wanted:
                    metadata_blobs[lower_norm] = content

        # Parse slice_info.config (Bambu Studio XML)
        if 'metadata/slice_info.config' in metadata_blobs:
            root = self._parse_safe_xml_bytes(metadata_blobs['metadata/slice_info.config'], 'Metadata/slice_info.config')
            self._extract_bambu_slice_info(root, result)

        # Parse model_settings.config / any other XML metadata for safety + nozzle/plate/face_count hints
        parsed_roots = {}
        for k, blob in metadata_blobs.items():
            if k.endswith('.xml') or k.endswith('.model') or (k.endswith('.config') and blob.lstrip().startswith(b'<')):
                if k == 'metadata/slice_info.config':
                    continue
                root = self._parse_safe_xml_bytes(blob, k)
                if k.endswith('.model'):
                    self._extract_3dmodel_bbox(root, result)
                    if extract_piece_renders:
                        parsed_roots[k] = root
                else:
                    if extract_piece_renders or k == 'metadata/model_settings.config':
                        parsed_roots[k] = root
                    if k == 'metadata/model_settings.config' and result['triangle_count'] == 0:
                        total_faces = 0
                        for elem in root.iter():
                            if elem.tag.split('}')[-1].lower() == 'mesh_stat':
                                fc = elem.attrib.get('face_count')
                                if fc and str(fc).isdigit():
                                    total_faces += int(fc)
                        if total_faces:
                            result['triangle_count'] = total_faces

        # Parse project_settings.config (JSON)
        if 'metadata/project_settings.config' in metadata_blobs:
            self._extract_project_settings_json(metadata_blobs['metadata/project_settings.config'], result)

        # Parse Metadata/plate_*.json
        for k, blob in metadata_blobs.items():
            if k.startswith('metadata/plate_') and k.endswith('.json'):
                self._extract_plate_json(blob, result)

        # Select primary valid plate thumbnail PNG/JPEG
        plate_png_candidates = [
            f"metadata/plate_{int(result.get('plate_index') or 1)}.png",
            'metadata/plate_1.png',
        ]
        for k in sorted(metadata_blobs):
            if k.startswith('metadata/plate_') and k.endswith('.png') and k not in plate_png_candidates:
                plate_png_candidates.append(k)
        for cand_key in plate_png_candidates:
            blob = metadata_blobs.get(cand_key)
            if blob and (blob.startswith(b'\x89PNG\r\n\x1a\n') or blob.startswith(b'\xff\xd8\xff')):
                result['has_plate_thumbnail'] = True
                result['plate_thumbnail_b64'] = base64.b64encode(blob).decode('ascii')
                break

        if extract_piece_renders:
            result['piece_renders'] = self._extract_3mf_piece_renders(parsed_roots, result)

        self._evaluate_pro04_risk(result)
        return result

    @api.model
    @api.private
    def _extract_bambu_slice_info(self, root, result):
        header_app = root.attrib.get('version') or ''
        for header_meta in root.findall('.//header/header_item'):
            key = (header_meta.attrib.get('key') or '').lower()
            val = header_meta.attrib.get('value') or ''
            if 'version' in key and val:
                header_app = val
        if header_app:
            result['studio_version'] = header_app

        plates = root.findall('.//plate')
        if plates:
            result['plate_count'] = len(plates)
            total_g_all = 0.0
            purge_g_all = 0.0
            total_hours_all = 0.0
            longest_plate_hours = 0.0
            first_plate_name = ''
            materials = []
            colors = []

            for p_idx, plate in enumerate(plates):
                plate_g = 0.0
                plate_secs = 0.0
                for meta in plate.findall('./metadata'):
                    key = (meta.attrib.get('key') or '').strip().lower()
                    val = (meta.attrib.get('value') or '').strip()
                    if key == 'index' and val.isdigit() and p_idx == 0:
                        result['plate_index'] = int(val)
                    elif key in ('plate_name', 'name') and val and not first_plate_name:
                        first_plate_name = val
                    elif key == 'prediction' and val:
                        try:
                            secs = float(val)
                            if math.isfinite(secs) and secs > 0.0:
                                plate_secs = max(plate_secs, secs)
                        except ValueError:
                            pass
                    elif key == 'weight' and val:
                        try:
                            w_val = float(val)
                            if math.isfinite(w_val) and w_val > 0.0:
                                plate_g = max(plate_g, w_val)
                        except ValueError:
                            pass
                    elif key == 'printer_model_id' and val and not result['printer_model_hint']:
                        result['printer_model_hint'] = val
                    elif key == 'nozzle_diameters' and val and not result['nozzle_hint']:
                        noz = self._normalize_nozzle(val.split(',')[0])
                        if noz:
                            result['nozzle_hint'] = noz

                filaments = plate.findall('./filament')
                fil_used_sum = 0.0
                for fil in filaments:
                    used_raw = fil.attrib.get('used_g')
                    if used_raw:
                        try:
                            u_val = float(used_raw)
                            if math.isfinite(u_val) and u_val > 0.0:
                                fil_used_sum += u_val
                        except ValueError:
                            pass
                    mat = self._normalize_material(fil.attrib.get('type'))
                    if mat and mat not in materials:
                        materials.append(mat)
                    col = fil.attrib.get('color')
                    if col and col not in colors:
                        colors.append(col)

                if fil_used_sum > 0.0 and plate_g <= 0.0:
                    plate_g = fil_used_sum
                total_g_all += plate_g
                plate_hours = max(0.0, plate_secs / 3600.0)
                total_hours_all += plate_hours
                longest_plate_hours = max(longest_plate_hours, plate_hours)

            if first_plate_name:
                if len(plates) > 1:
                    result['plate_name'] = f"{first_plate_name} (+{len(plates) - 1} plateaux)"
                else:
                    result['plate_name'] = first_plate_name
            elif len(plates) > 1:
                result['plate_name'] = f"{len(plates)} plateaux"

            if total_hours_all > 0.0:
                result['estimated_hours'] = round(total_hours_all, 2)
            result['longest_plate_hours'] = round(longest_plate_hours, 2)
            if total_g_all > 0.0:
                result['estimated_grams'] = round(total_g_all, 3)
            if purge_g_all > 0.0:
                result['estimated_purge_grams'] = round(purge_g_all, 3)
            if materials and not result['material_hint']:
                result['material_hint'] = ', '.join(materials)
            if colors:
                result['filament_colors'] = colors
                if not result['filament_color_hex']:
                    result['filament_color_hex'] = colors[0]

    @api.model
    @api.private
    def _extract_project_settings_json(self, raw_bytes, result):
        try:
            data = json.loads(raw_bytes.decode('utf-8'))
        except Exception:
            return
        if not isinstance(data, dict):
            return
        if not result['printer_model_hint']:
            pm = data.get('printer_model') or data.get('printer_settings_id')
            if isinstance(pm, list) and pm:
                pm = pm[0]
            if pm:
                result['printer_model_hint'] = str(pm)
        if not result['nozzle_hint']:
            nd = data.get('nozzle_diameter')
            if isinstance(nd, list) and nd:
                nd = nd[0]
            noz = self._normalize_nozzle(nd)
            if noz:
                result['nozzle_hint'] = noz
        if not result['material_hint']:
            ft = data.get('filament_type')
            if isinstance(ft, list) and ft:
                ft = ft[0]
            mat = self._normalize_material(ft)
            if mat:
                result['material_hint'] = mat
        fcols = data.get('filament_colour')
        if isinstance(fcols, list) and fcols and not result.get('filament_colors'):
            clean_cols = [str(c).strip() for c in fcols if str(c or '').strip()]
            result['filament_colors'] = clean_cols
            if clean_cols and not result.get('filament_color_hex'):
                result['filament_color_hex'] = clean_cols[0]

    @api.model
    @api.private
    def _extract_plate_json(self, raw_bytes, result):
        try:
            data = json.loads(raw_bytes.decode('utf-8'))
        except Exception:
            return
        if not isinstance(data, dict):
            return
        if not result['plate_name'] and data.get('plate_name'):
            result['plate_name'] = str(data['plate_name'])
        bbox_objs = data.get('bbox_objects') or []
        if isinstance(bbox_objs, list) and bbox_objs and result['bbox_x_mm'] <= 0.0:
            xs, ys = [], []
            for obj in bbox_objs:
                bb = obj.get('bbox') if isinstance(obj, dict) else None
                if isinstance(bb, (list, tuple)) and len(bb) >= 4:
                    try:
                        vals = [float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3])]
                    except (TypeError, ValueError):
                        continue
                    if all(math.isfinite(v) for v in vals):
                        xs.extend([vals[0], vals[2]])
                        ys.extend([vals[1], vals[3]])
            if xs and ys:
                result['bbox_x_mm'] = round(max(xs) - min(xs), 2)
                result['bbox_y_mm'] = round(max(ys) - min(ys), 2)

    @api.model
    @api.private
    def _extract_3dmodel_bbox(self, root, result):
        xs, ys, zs = [], [], []
        tri_count = 0
        for elem in root.iter():
            tag = elem.tag.split('}')[-1].lower()
            if tag == 'vertex':
                try:
                    vx = float(elem.attrib['x'])
                    vy = float(elem.attrib['y'])
                    vz = float(elem.attrib['z'])
                except (KeyError, ValueError, TypeError):
                    continue
                if math.isfinite(vx) and math.isfinite(vy) and math.isfinite(vz):
                    xs.append(vx)
                    ys.append(vy)
                    zs.append(vz)
            elif tag == 'triangle':
                tri_count += 1
        if tri_count:
            result['triangle_count'] += tri_count
        if xs and ys and zs:
            result['bbox_x_mm'] = max(result['bbox_x_mm'], round(max(xs) - min(xs), 2))
            result['bbox_y_mm'] = max(result['bbox_y_mm'], round(max(ys) - min(ys), 2))
            result['bbox_z_mm'] = max(result['bbox_z_mm'], round(max(zs) - min(zs), 2))

    @api.model
    @api.private
    def _parse_stl_bytes(self, raw_bytes, filename='model.stl'):
        """Safely inspect Binary or ASCII .stl in memory: bbox, triangle count, volume & risk alert."""
        if not raw_bytes:
            raise ValidationError(_('Cannot parse empty STL file.'))
        if len(raw_bytes) > MAX_STL_BYTES:
            raise ValidationError(_('PRO-04: STL file exceeds maximum permitted size.'))

        tri_count = 0
        min_x = min_y = min_z = math.inf
        max_x = max_y = max_z = -math.inf
        signed_vol = 0.0

        is_binary = False
        if len(raw_bytes) >= 84:
            declared_tris = struct.unpack_from('<I', raw_bytes, 80)[0]
            if 84 + declared_tris * 50 == len(raw_bytes):
                is_binary = True

        if is_binary:
            tri_count = struct.unpack_from('<I', raw_bytes, 80)[0]
            if tri_count > MAX_STL_TRIANGLES:
                raise ValidationError(_('PRO-04: Binary STL triangle count (%s) exceeds safety cap.') % tri_count)
            offset = 84
            unpack_tri = struct.Struct('<12fH').unpack_from
            for _i in range(tri_count):
                vals = unpack_tri(raw_bytes, offset)
                offset += 50
                x0, y0, z0 = vals[3], vals[4], vals[5]
                x1, y1, z1 = vals[6], vals[7], vals[8]
                x2, y2, z2 = vals[9], vals[10], vals[11]
                for vx, vy, vz in ((x0, y0, z0), (x1, y1, z1), (x2, y2, z2)):
                    if not (math.isfinite(vx) and math.isfinite(vy) and math.isfinite(vz)):
                        raise ValidationError(_('PRO-04: Non-finite coordinate in Binary STL.'))
                    min_x = min(min_x, vx)
                    min_y = min(min_y, vy)
                    min_z = min(min_z, vz)
                    max_x = max(max_x, vx)
                    max_y = max(max_y, vy)
                    max_z = max(max_z, vz)
                signed_vol += (
                    x0 * (y1 * z2 - y2 * z1)
                    - y0 * (x1 * z2 - x2 * z1)
                    + z0 * (x1 * y2 - x2 * y1)
                ) / 6.0
        else:
            try:
                text = raw_bytes.decode('utf-8', errors='strict')
            except UnicodeDecodeError as exc:
                raise ValidationError(_('PRO-04: Invalid binary length or non-UTF8 STL file (%s).') % filename) from exc
            stripped = text.lstrip()
            if not stripped.lower().startswith('solid'):
                raise ValidationError(_('PRO-04: Unrecognized STL header in "%s".') % filename)
            verts = []
            for line in text.splitlines():
                m = _ASCII_VERTEX_RE.match(line)
                if not m:
                    continue
                vx, vy, vz = float(m.group(1)), float(m.group(2)), float(m.group(3))
                if not (math.isfinite(vx) and math.isfinite(vy) and math.isfinite(vz)):
                    raise ValidationError(_('PRO-04: Non-finite coordinate in ASCII STL.'))
                min_x = min(min_x, vx)
                min_y = min(min_y, vy)
                min_z = min(min_z, vz)
                max_x = max(max_x, vx)
                max_y = max(max_y, vy)
                max_z = max(max_z, vz)
                verts.append((vx, vy, vz))
                if len(verts) == 3:
                    tri_count += 1
                    if tri_count > MAX_STL_TRIANGLES:
                        raise ValidationError(_('PRO-04: ASCII STL triangle count exceeds safety cap.'))
                    (x0, y0, z0), (x1, y1, z1), (x2, y2, z2) = verts
                    signed_vol += (
                        x0 * (y1 * z2 - y2 * z1)
                        - y0 * (x1 * z2 - x2 * z1)
                        + z0 * (x1 * y2 - x2 * y1)
                    ) / 6.0
                    verts.clear()

        if tri_count == 0 or not math.isfinite(min_x):
            bx = by = bz = 0.0
            vol_cm3 = 0.0
        else:
            bx = round(max(0.0, max_x - min_x), 2)
            by = round(max(0.0, max_y - min_y), 2)
            bz = round(max(0.0, max_z - min_z), 2)
            vol_cm3 = round(abs(signed_vol) / 1000.0, 3)

        # Conservative filament weight estimate (PLA ~1.24 g/cm3 at ~30% effective fill) when no 3MF slice exists
        est_g = round(vol_cm3 * 1.24 * 0.35, 2) if vol_cm3 > 0.0 else 0.0
        result = {
            'file_format': 'stl',
            'estimated_grams': est_g,
            'estimated_purge_grams': 0.0,
            'estimated_hours': 0.0,
            'plate_count': 1,
            'longest_plate_hours': 0.0,
            'plate_index': 1,
            'plate_name': '',
            'printer_model_hint': '',
            'nozzle_hint': False,
            'material_hint': '',
            'filament_color_hex': '',
            'studio_version': '',
            'triangle_count': tri_count,
            'bbox_x_mm': bx,
            'bbox_y_mm': by,
            'bbox_z_mm': bz,
            'volume_cm3': vol_cm3,
            'pro04_risk_level': 'low',
            'pro04_risk_notes': 'OK',
            'extraction_status': 'imported',
        }
        self._evaluate_pro04_risk(result)
        return result

    @api.model
    @api.private
    def _evaluate_pro04_risk(self, result):
        """PRO-04: Flag thin walls, extreme aspect ratio (warping), oversize build box, or heavy prints."""
        warnings = []
        risk = 'low'
        dims = [d for d in (result.get('bbox_x_mm', 0.0), result.get('bbox_y_mm', 0.0), result.get('bbox_z_mm', 0.0)) if d > 0.0]
        if dims:
            min_dim = min(dims)
            max_dim = max(dims)
            ratio = (max_dim / min_dim) if min_dim > 0.0 else 0.0
            if min_dim < 1.2:
                risk = 'high'
                warnings.append(f'Thin wall/feature detected ({min_dim:.2f} mm < 1.2 mm; high fragility/under-extrusion risk)')
            elif min_dim < 2.0:
                if risk == 'low':
                    risk = 'medium'
                warnings.append(f'Slender section ({min_dim:.2f} mm < 2.0 mm)')
            if ratio > 20.0:
                risk = 'high'
                warnings.append(f'Extreme aspect ratio ({ratio:.1f}:1; warping/adhesion failure risk)')
            elif ratio > 10.0 and risk == 'low':
                risk = 'medium'
                warnings.append(f'High aspect ratio ({ratio:.1f}:1)')
            if max_dim > 256.0:
                risk = 'high'
                warnings.append(f'Exceeds 256mm Bambu P1S/A1 build envelope ({max_dim:.1f} mm)')

        hrs = float(result.get('estimated_hours') or 0.0)
        tot_g = float(result.get('estimated_grams') or 0.0)
        purge_g = float(result.get('estimated_purge_grams') or 0.0)
        if hrs > 12.0:
            risk = 'high'
            warnings.append(f'Long print duration ({hrs:.1f}h > 12h)')
        elif hrs > 6.0 and risk == 'low':
            risk = 'medium'
            warnings.append(f'Extended print duration ({hrs:.1f}h > 6h)')
        if tot_g > 0.0 and (purge_g / tot_g) > 0.35:
            risk = 'high'
            warnings.append('High AMS purge/support waste ratio (>35%)')

        result['pro04_risk_level'] = risk
        result['pro04_risk_notes'] = '; '.join(warnings) if warnings else 'OK — within nominal geometry & print thresholds'
        return result

    @api.model
    @api.private
    def _normalize_hex_rgb(self, color_hex, default=(22, 111, 255)):
        raw = str(color_hex or '').strip().lstrip('#')
        if len(raw) >= 6:
            try:
                return (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16))
            except ValueError:
                pass
        return default

    @api.model
    @api.private
    def _apply_3mf_transform(self, verts, matrix_str):
        if not matrix_str or not verts:
            return verts
        parts = str(matrix_str).strip().split()
        if len(parts) != 12:
            return verts
        try:
            m = [float(v) for v in parts]
        except ValueError:
            return verts
        if not all(math.isfinite(v) for v in m):
            return verts
        m0, m1, m2, m3, m4, m5, m6, m7, m8, tx, ty, tz = m
        return [
            (
                x * m0 + y * m3 + z * m6 + tx,
                x * m1 + y * m4 + z * m7 + ty,
                x * m2 + y * m5 + z * m8 + tz,
            )
            for (x, y, z) in verts
        ]

    @api.model
    @api.private
    def _parse_model_settings_names(self, settings_root):
        obj_names = {}
        obj_extruders = {}
        part_names = {}
        if settings_root is None:
            return obj_names, obj_extruders, part_names
        for obj_el in settings_root.findall('.//object'):
            oid = str(obj_el.attrib.get('id') or '').strip()
            if not oid:
                continue
            for meta in obj_el.findall('./metadata'):
                k = (meta.attrib.get('key') or '').strip().lower()
                v = (meta.attrib.get('value') or '').strip()
                if k == 'name' and v:
                    obj_names[oid] = v
                elif k == 'extruder' and v.isdigit():
                    obj_extruders[oid] = int(v)
            ordered_parts = []
            for p_el in obj_el.findall('./part'):
                pname = str(p_el.attrib.get('name') or '').strip()
                for meta in p_el.findall('./metadata'):
                    if (meta.attrib.get('key') or '').strip().lower() == 'name':
                        mv = (meta.attrib.get('value') or '').strip()
                        if mv:
                            pname = mv
                if pname:
                    ordered_parts.append(pname)
            if ordered_parts:
                part_names[oid] = ordered_parts
        return obj_names, obj_extruders, part_names

    @api.model
    @api.private
    def _extract_3mf_piece_renders(self, parsed_roots, parsed_result):
        """Parse multi-piece .3mf objects/components in a bounded O(nodes) pass and render each piece."""
        obj_names, obj_extruders, part_names = self._parse_model_settings_names(
            (parsed_roots or {}).get('metadata/model_settings.config')
        )
        colors = parsed_result.get('filament_colors') or []
        default_hex = parsed_result.get('filament_color_hex') or '#166FFF'
        plate_b64 = parsed_result.get('plate_thumbnail_b64') or ''

        def _plate_fallback_renders():
            if not plate_b64:
                return []
            fallback_specs = []
            for oid, pname in part_names.items():
                for sub_name in pname:
                    fallback_specs.append((sub_name, oid))
            if not fallback_specs and obj_names:
                for oid, oname in obj_names.items():
                    fallback_specs.append((oname, oid))
            if not fallback_specs:
                fallback_specs.append((parsed_result.get('plate_name') or 'Plate 1', '1'))
            total_fb = len(fallback_specs)
            out = []
            for idx, (pname, oid) in enumerate(fallback_specs[:MAX_3MF_BUILD_ITEMS]):
                ext_idx = obj_extruders.get(oid, 1) - 1
                col_hex = colors[ext_idx] if 0 <= ext_idx < len(colors) else default_hex
                img_b64 = plate_b64 if total_fb <= 1 else self._render_named_piece_plate_crop_or_iso(
                    pname,
                    color_hex=col_hex,
                    part_index=idx,
                    total_parts=total_fb,
                    cover_b64=plate_b64,
                    size=512,
                )
                out.append({
                    'name': pname,
                    'object_id': oid,
                    'color_hex': col_hex,
                    'triangle_count': int(parsed_result.get('triangle_count') or 0),
                    'image_b64': img_b64,
                })
            return out

        # SEC4-M1: Single-pass iterative stack walk (O(nodes)), refusing nested <object> and bounding visits/primitives
        model_objs = {}
        elem_visits = 0
        raw_prims = 0
        nested_object_detected = False
        for mpath, root in (parsed_roots or {}).items():
            if not mpath.endswith('.model') or root is None:
                continue
            objs = {}
            stack = [(root, False, None)]
            while stack:
                elem, is_exit, active_obj = stack.pop()
                if is_exit:
                    tris = []
                    idx_remap = active_obj['idx_remap']
                    for v1, v2, v3 in active_obj['raw_tris']:
                        i1 = idx_remap.get(v1)
                        i2 = idx_remap.get(v2)
                        i3 = idx_remap.get(v3)
                        if i1 is not None and i2 is not None and i3 is not None:
                            tris.append((i1, i2, i3))
                    objs[active_obj['id']] = {
                        'name': active_obj['name'],
                        'vertices': active_obj['verts'],
                        'triangles': tris,
                        'components': active_obj['comps'],
                    }
                    continue

                elem_visits += 1
                if elem_visits > MAX_3MF_MODEL_ELEM_VISITS:
                    return _plate_fallback_renders()

                tag = elem.tag.split('}')[-1].lower()
                if tag == 'object':
                    if active_obj is not None:
                        # 3MF core spec forbids <object> nested inside <object>; skip hostile nested subtree
                        nested_object_detected = True
                        continue
                    oid = str(elem.attrib.get('id') or '').strip()
                    if not oid:
                        continue
                    new_obj = {
                        'id': oid,
                        'name': str(elem.attrib.get('name') or '').strip(),
                        'verts': [],
                        'raw_vert_idx': 0,
                        'idx_remap': {},
                        'raw_tris': [],
                        'comps': [],
                    }
                    stack.append((elem, True, new_obj))
                    children = list(elem)
                    for child in reversed(children):
                        stack.append((child, False, new_obj))
                    continue

                if active_obj is not None:
                    if tag == 'vertex':
                        raw_prims += 1
                        if raw_prims > MAX_3MF_RAW_PRIMITIVES:
                            return _plate_fallback_renders()
                        cur_idx = active_obj['raw_vert_idx']
                        active_obj['raw_vert_idx'] = cur_idx + 1
                        try:
                            vx = float(elem.attrib['x'])
                            vy = float(elem.attrib['y'])
                            vz = float(elem.attrib['z'])
                        except (KeyError, ValueError, TypeError):
                            vx = vy = vz = None
                        if vx is not None and math.isfinite(vx) and math.isfinite(vy) and math.isfinite(vz):
                            active_obj['idx_remap'][cur_idx] = len(active_obj['verts'])
                            active_obj['verts'].append((vx, vy, vz))
                    elif tag == 'triangle':
                        raw_prims += 1
                        if raw_prims > MAX_3MF_RAW_PRIMITIVES:
                            return _plate_fallback_renders()
                        try:
                            v1 = int(elem.attrib['v1'])
                            v2 = int(elem.attrib['v2'])
                            v3 = int(elem.attrib['v3'])
                            active_obj['raw_tris'].append((v1, v2, v3))
                        except (KeyError, ValueError, TypeError):
                            pass
                    elif tag == 'component':
                        raw_prims += 1
                        if raw_prims > MAX_3MF_RAW_PRIMITIVES:
                            return _plate_fallback_renders()
                        c_oid = str(elem.attrib.get('objectid') or '').strip()
                        c_path = ''
                        for ak, av in elem.attrib.items():
                            if ak.split('}')[-1].lower() == 'path':
                                c_path = str(av or '').lstrip('/').lower()
                                break
                        c_xform = str(elem.attrib.get('transform') or '').strip()
                        if c_oid:
                            active_obj['comps'].append((c_path or mpath, c_oid, c_xform))

                children = list(elem)
                for child in reversed(children):
                    stack.append((child, False, active_obj))

            model_objs[mpath] = objs

        if nested_object_detected:
            return _plate_fallback_renders()

        main_path = '3d/3dmodel.model'
        main_root = (parsed_roots or {}).get(main_path)
        if main_root is None:
            for k, r in (parsed_roots or {}).items():
                if k.endswith('.model'):
                    main_path = k
                    main_root = r
                    break
        if main_root is None:
            return _plate_fallback_renders()

        class _MeshBudgetExceeded(Exception):
            pass

        mesh_memo = {}
        mesh_budget = {
            'expansions': 0,
            'verts': 0,
            'tris': 0,
        }

        def _charge_mesh_budget(add_v, add_t):
            if (
                mesh_budget['verts'] + add_v > MAX_3MF_RESOLVED_VERTICES
                or mesh_budget['tris'] + add_t > MAX_3MF_RESOLVED_TRIANGLES
            ):
                raise _MeshBudgetExceeded()
            mesh_budget['verts'] += add_v
            mesh_budget['tris'] += add_t

        def _resolve_mesh(mpath, oid, depth=0, visited=None):
            if depth > 8:
                return [], [], False
            visited = visited or set()
            key = (mpath, oid)
            if key in visited:
                return [], [], True
            if key in mesh_memo:
                cv, ct = mesh_memo[key]
                _charge_mesh_budget(len(cv), len(ct))
                return list(cv), list(ct), False
            obj = (model_objs.get(mpath) or {}).get(oid)
            if not obj:
                return [], [], False
            base_v = obj['vertices']
            base_t = obj['triangles']
            _charge_mesh_budget(len(base_v), len(base_t))
            next_visited = set(visited) | {key}
            all_v = list(base_v)
            all_t = list(base_t)
            saw_cycle = False
            for c_path, c_oid, c_xform in obj['components']:
                mesh_budget['expansions'] += 1
                if mesh_budget['expansions'] > MAX_3MF_COMPONENT_EXPANSIONS:
                    raise _MeshBudgetExceeded()
                cv, ct, child_cycle = _resolve_mesh(c_path, c_oid, depth=depth + 1, visited=next_visited)
                saw_cycle = saw_cycle or child_cycle
                if cv and ct:
                    if (
                        len(all_v) + len(cv) > MAX_3MF_RESOLVED_VERTICES
                        or len(all_t) + len(ct) > MAX_3MF_RESOLVED_TRIANGLES
                    ):
                        raise _MeshBudgetExceeded()
                    if c_xform:
                        cv = self._apply_3mf_transform(cv, c_xform)
                    off = len(all_v)
                    all_v.extend(cv)
                    all_t.extend((a + off, b + off, c + off) for (a, b, c) in ct)
            if not saw_cycle:
                mesh_memo[key] = (tuple(all_v), tuple(all_t))
            return all_v, all_t, saw_cycle

        build_items = []
        for elem in main_root.iter():
            if elem.tag.split('}')[-1].lower() == 'build':
                for item in elem:
                    if item.tag.split('}')[-1].lower() == 'item':
                        oid = str(item.attrib.get('objectid') or '').strip()
                        if oid:
                            build_items.append((main_path, oid, str(item.attrib.get('transform') or '').strip()))
                            if len(build_items) > MAX_3MF_BUILD_ITEMS:
                                return _plate_fallback_renders()

        pieces_spec = []
        seen_keys = set()
        try:
            if len(build_items) == 1:
                b_path, b_oid, b_xform = build_items[0]
                root_obj = (model_objs.get(b_path) or {}).get(b_oid)
                if root_obj and not root_obj['triangles'] and len(root_obj['components']) > 1:
                    if len(root_obj['components']) > MAX_3MF_BUILD_ITEMS:
                        raise _MeshBudgetExceeded()
                    pnames = part_names.get(b_oid) or []
                    for idx, (c_path, c_oid, c_xform) in enumerate(root_obj['components']):
                        cv, ct, _cyc = _resolve_mesh(c_path, c_oid)
                        if not cv or not ct:
                            continue
                        if c_xform:
                            cv = self._apply_3mf_transform(cv, c_xform)
                        if b_xform:
                            cv = self._apply_3mf_transform(cv, b_xform)
                        c_obj = (model_objs.get(c_path) or {}).get(c_oid) or {}
                        stem = PurePosixPath(c_path).stem if c_path and c_path != b_path else ''
                        pname = (
                            (pnames[idx] if idx < len(pnames) else '')
                            or c_obj.get('name')
                            or obj_names.get(c_oid)
                            or stem
                            or f'Piece {idx + 1}'
                        )
                        pieces_spec.append((pname, b_oid, cv, ct))

            if not pieces_spec and build_items:
                for idx, (b_path, b_oid, b_xform) in enumerate(build_items):
                    dedup_key = (b_path, b_oid)
                    if dedup_key in seen_keys:
                        continue
                    seen_keys.add(dedup_key)
                    verts, tris, _cyc = _resolve_mesh(b_path, b_oid)
                    if not verts or not tris:
                        continue
                    if b_xform:
                        verts = self._apply_3mf_transform(verts, b_xform)
                    b_obj = (model_objs.get(b_path) or {}).get(b_oid) or {}
                    pname = obj_names.get(b_oid) or b_obj.get('name') or f'Piece {idx + 1}'
                    pieces_spec.append((pname, b_oid, verts, tris))

            if not pieces_spec:
                idx = 0
                for mpath in sorted(model_objs):
                    for oid, obj in model_objs[mpath].items():
                        if obj['vertices'] and obj['triangles']:
                            _charge_mesh_budget(len(obj['vertices']), len(obj['triangles']))
                            idx += 1
                            pname = obj_names.get(oid) or obj.get('name') or f'Piece {idx}'
                            pieces_spec.append((pname, oid, obj['vertices'], obj['triangles']))
                            if len(pieces_spec) >= MAX_3MF_BUILD_ITEMS:
                                break
                    if len(pieces_spec) >= MAX_3MF_BUILD_ITEMS:
                        break
        except _MeshBudgetExceeded:
            return _plate_fallback_renders()

        renders = []
        for idx, (pname, oid, verts, tris) in enumerate(pieces_spec[:MAX_3MF_BUILD_ITEMS]):
            ext_idx = obj_extruders.get(oid, 1) - 1
            col_hex = colors[ext_idx] if 0 <= ext_idx < len(colors) else default_hex
            img_b64 = self._render_mesh_isometric_png(verts, tris, color_hex=col_hex, size=512)
            renders.append({
                'name': pname,
                'object_id': oid,
                'color_hex': col_hex,
                'triangle_count': len(tris),
                'image_b64': img_b64,
            })
        if not renders:
            return _plate_fallback_renders()
        return renders

    @api.model
    @api.private
    def _render_mesh_isometric_png(self, vertices, triangles, color_hex='#166FFF', size=512):
        """Render mesh from fixed canonical studio isometric angle (yaw=45 deg, pitch=35.264 deg)."""
        sz = max(128, min(1024, int(size or 512)))
        img = Image.new('RGB', (sz, sz), (244, 246, 251))
        draw = ImageDraw.Draw(img)
        draw.rectangle((0, 0, sz - 1, sz - 1), outline=(218, 224, 234), width=2)

        finite_verts = [
            (float(x), float(y), float(z))
            for (x, y, z) in (vertices or ())
            if math.isfinite(float(x)) and math.isfinite(float(y)) and math.isfinite(float(z))
        ]
        if not finite_verts or len(finite_verts) != len(vertices or ()) or not triangles:
            pad = sz * 0.22
            draw.ellipse((pad, sz * 0.62, sz - pad, sz * 0.84), fill=(226, 232, 240), outline=(196, 206, 220), width=2)
            buf = io.BytesIO()
            img.save(buf, format='PNG', optimize=True)
            return base64.b64encode(buf.getvalue()).decode('ascii')

        base_r, base_g, base_b = self._normalize_hex_rgb(color_hex)

        # Canonical isometric camera basis: yaw = 45 deg, pitch = 35.264 deg (arcsin(1/sqrt(3)))
        inv_s2 = 0.7071067811865475
        inv_s6 = 0.4082482904638631
        two_inv_s6 = 0.8164965809277261
        inv_s3 = 0.5773502691896258
        # Directional softbox studio light (upper-left-camera)
        lx, ly, lz = 0.08, -0.58, 0.81
        l_len = math.sqrt(lx * lx + ly * ly + lz * lz)
        lx, ly, lz = lx / l_len, ly / l_len, lz / l_len

        min_x = min_y = min_z = math.inf
        max_x = max_y = max_z = -math.inf
        for x, y, z in vertices:
            if x < min_x:
                min_x = x
            if x > max_x:
                max_x = x
            if y < min_y:
                min_y = y
            if y > max_y:
                max_y = y
            if z < min_z:
                min_z = z
            if z > max_z:
                max_z = z
        mx = 0.5 * (min_x + max_x)
        my = 0.5 * (min_y + max_y)
        mz = 0.5 * (min_z + max_z)

        proj_x = []
        proj_y = []
        proj_d = []
        p_xmin = p_ymin = math.inf
        p_xmax = p_ymax = -math.inf
        for x, y, z in vertices:
            dx = x - mx
            dy = y - my
            dz = z - mz
            px = (dx + dy) * inv_s2
            py = (-dx + dy) * inv_s6 + dz * two_inv_s6
            pd = (dx - dy + dz) * inv_s3
            proj_x.append(px)
            proj_y.append(py)
            proj_d.append(pd)
            if px < p_xmin:
                p_xmin = px
            if px > p_xmax:
                p_xmax = px
            if py < p_ymin:
                p_ymin = py
            if py > p_ymax:
                p_ymax = py

        span_x = max(p_xmax - p_xmin, 1e-6)
        span_y = max(p_ymax - p_ymin, 1e-6)
        scale = (sz * 0.76) / max(span_x, span_y)
        cx = sz * 0.50
        cy = sz * 0.48
        mid_px = 0.5 * (p_xmin + p_xmax)
        mid_py = 0.5 * (p_ymin + p_ymax)

        # Build-plate shadow & subtle isometric studio base under the piece
        plate_rx = min(sz * 0.43, max(sz * 0.24, (span_x * scale) * 0.58))
        plate_ry = max(sz * 0.08, plate_rx * 0.34)
        base_sy = min(sz * 0.90, cy - (p_ymin - mid_py) * scale)
        draw.ellipse(
            (cx - plate_rx, base_sy - plate_ry * 0.55, cx + plate_rx, base_sy + plate_ry * 0.85),
            fill=(226, 232, 241),
            outline=(203, 213, 225),
            width=2,
        )
        inner_rx = plate_rx * 0.78
        inner_ry = plate_ry * 0.48
        draw.ellipse(
            (cx - inner_rx, base_sy - inner_ry * 0.25, cx + inner_rx, base_sy + inner_ry * 0.75),
            fill=(213, 221, 232),
        )

        # Stride-decimate large meshes > 8000 triangles so each piece stays fast (< 120ms)
        tri_count = len(triangles)
        tris = triangles if tri_count <= 8000 else triangles[:: math.ceil(tri_count / 8000)]

        sx_list = [cx + (px - mid_px) * scale for px in proj_x]
        sy_list = [cy - (py - mid_py) * scale for py in proj_y]

        n_verts = len(vertices)
        sortable = []
        for i0, i1, i2 in tris:
            if i0 < 0 or i1 < 0 or i2 < 0 or i0 >= n_verts or i1 >= n_verts or i2 >= n_verts:
                continue
            v0x, v0y, v0z = vertices[i0]
            v1x, v1y, v1z = vertices[i1]
            v2x, v2y, v2z = vertices[i2]
            ax = v1x - v0x
            ay = v1y - v0y
            az = v1z - v0z
            bx = v2x - v0x
            by = v2y - v0y
            bz = v2z - v0z
            nx = ay * bz - az * by
            ny = az * bx - ax * bz
            nz = ax * by - ay * bx
            n_len = math.sqrt(nx * nx + ny * ny + nz * nz)
            if n_len <= 1e-12:
                continue
            inv_n = 1.0 / n_len
            nx *= inv_n
            ny *= inv_n
            nz *= inv_n
            view_dot = nx * inv_s3 - ny * inv_s3 + nz * inv_s3
            if view_dot < 0.0:
                nx = -nx
                ny = -ny
                nz = -nz
                view_dot = -view_dot
            diff = max(0.0, nx * lx + ny * ly + nz * lz)
            intensity = min(1.12, 0.28 + 0.72 * diff + 0.10 * view_dot)
            r = min(255, int(base_r * intensity))
            g = min(255, int(base_g * intensity))
            b = min(255, int(base_b * intensity))
            depth = proj_d[i0] + proj_d[i1] + proj_d[i2]
            sortable.append((
                depth,
                (sx_list[i0], sy_list[i0], sx_list[i1], sy_list[i1], sx_list[i2], sy_list[i2]),
                (r, g, b),
            ))

        sortable.sort(key=lambda item: item[0])
        for _d, pts, rgb in sortable:
            draw.polygon(pts, fill=rgb)

        buf = io.BytesIO()
        img.save(buf, format='PNG', optimize=True)
        return base64.b64encode(buf.getvalue()).decode('ascii')

    @api.model
    @api.private
    def _render_named_piece_plate_crop_or_iso(
        self, title, color_hex='#166FFF', part_index=0, total_parts=1, cover_b64='', size=512
    ):
        """Return real plate cover for single-piece tasks or a fixed-angle isometric piece render fallback."""
        if int(total_parts or 1) <= 1 and cover_b64:
            return cover_b64

        digest = hashlib.sha256(f"{title or 'piece'}:{part_index}".encode('utf-8')).digest()
        wx = 18.0 + (digest[0] % 16)
        wy = 16.0 + (digest[1] % 16)
        wz = 10.0 + (digest[2] % 12)
        step_x = wx * (0.45 + (digest[3] % 25) / 100.0)
        step_z = wz * 0.55

        # Stepped isometric L-bracket / functional piece profile so cloud fallback reads cleanly in 3D
        verts = [
            (0.0, 0.0, 0.0), (wx, 0.0, 0.0), (wx, wy, 0.0), (0.0, wy, 0.0),
            (0.0, 0.0, step_z), (wx, 0.0, step_z), (wx, wy, step_z), (0.0, wy, step_z),
            (0.0, 0.0, wz), (step_x, 0.0, wz), (step_x, wy, wz), (0.0, wy, wz),
        ]
        tris = [
            (0, 2, 1), (0, 3, 2),
            (4, 5, 6), (4, 6, 7),
            (0, 1, 5), (0, 5, 4),
            (1, 2, 6), (1, 6, 5),
            (2, 3, 7), (2, 7, 6),
            (3, 0, 4), (3, 4, 7),
            (8, 9, 10), (8, 10, 11),
            (4, 9, 8), (4, 5, 9),
            (9, 10, 6), (9, 6, 5),
            (10, 11, 7), (10, 7, 6),
            (11, 8, 4), (11, 4, 7),
        ]
        iso_b64 = self._render_mesh_isometric_png(verts, tris, color_hex=color_hex or '#166FFF', size=size)
        raw = base64.b64decode(iso_b64)
        img = Image.open(io.BytesIO(raw)).convert('RGB')
        draw = ImageDraw.Draw(img)
        sz = img.size[0]
        label = str(title or f'Piece {part_index + 1}').strip()[:30]
        draw.rectangle((14, sz - 42, sz - 14, sz - 14), fill=(24, 30, 44))
        draw.text((24, sz - 34), label, fill=(241, 245, 249))
        buf = io.BytesIO()
        img.save(buf, format='PNG', optimize=True)
        return base64.b64encode(buf.getvalue()).decode('ascii')

    @api.model
    @api.private
    def _extract_3mf_piece_previews_for_job(self, jobs, create_missing_parts=False, only_missing=False):
        """Extract plate thumbnail + same-angle per-piece isometric PNGs onto draft/active piece jobs (never molds)."""
        Part = self.env['alter3d.print.job.part'].sudo()
        for job in jobs:
            job_sudo = job.sudo()
            if job_sudo.job_type == 'mold_master':
                continue
            asset_cache = {}
            for part in job_sudo.part_ids.sorted(key=lambda p: (p.sequence, p.id)):
                ver = part.design_version_id or (part.design_asset_id.current_version_id if part.design_asset_id else False)
                if not ver or not ver.attachment_id or not ver.attachment_id.sudo().datas:
                    continue
                fname = (ver.filename or part.design_asset_id.draft_filename or '').lower()
                if not (fname.endswith('.3mf') or (part.design_asset_id and part.design_asset_id.file_format == '3mf')):
                    continue
                if ver.id not in asset_cache:
                    raw_bytes = _decode_raw_bytes(ver.attachment_id.sudo().datas)
                    asset_cache[ver.id] = self._parse_3mf_bytes(
                        raw_bytes,
                        filename=ver.filename or 'model.3mf',
                        extract_piece_renders=True,
                    )

            if not asset_cache:
                continue

            # Populate job cover from plate PNG (fallback to first rendered piece)
            is_draft_job = job_sudo.state == 'draft'
            can_write_cover = (is_draft_job and not only_missing) or not job_sudo.image_1920
            if can_write_cover:
                cover_b64 = ''
                for parsed in asset_cache.values():
                    cover_b64 = parsed.get('plate_thumbnail_b64') or (
                        parsed['piece_renders'][0]['image_b64'] if parsed.get('piece_renders') else ''
                    )
                    if cover_b64:
                        break
                if cover_b64:
                    if is_draft_job:
                        job_sudo.write({'image_1920': cover_b64})
                    elif not job_sudo.image_1920:
                        job_sudo._write_guarded({'image_1920': cover_b64}, _token=_WORKFLOW_TOKEN)

            # Map extracted renders per version onto job parts (and optionally expand missing pieces on draft jobs)
            for ver_id, parsed in asset_cache.items():
                renders = list(parsed.get('piece_renders') or [])
                plate_b64 = parsed.get('plate_thumbnail_b64') or ''
                ver_parts = job_sudo.part_ids.filtered(
                    lambda p, vid=ver_id: (p.design_version_id.id or (p.design_asset_id.current_version_id.id if p.design_asset_id else 0)) == vid
                )
                used_indices = set()

                def _norm_piece_name(val):
                    s = str(val or '').strip().lower()
                    for ext in ('.gcode.3mf', '.3mf', '.stl'):
                        if s.endswith(ext):
                            s = s[:-len(ext)]
                    return s

                for part in ver_parts:
                    p_norm = _norm_piece_name(part.name)
                    matched_idx = None
                    for idx, ren in enumerate(renders):
                        if idx in used_indices:
                            continue
                        r_norm = _norm_piece_name(ren['name'])
                        if p_norm and r_norm and (p_norm == r_norm or r_norm in p_norm or p_norm in r_norm):
                            matched_idx = idx
                            break
                    if matched_idx is None:
                        for idx in range(len(renders)):
                            if idx not in used_indices:
                                matched_idx = idx
                                break
                    chosen_b64 = ''
                    if matched_idx is not None:
                        used_indices.add(matched_idx)
                        chosen_b64 = renders[matched_idx]['image_b64']
                    elif plate_b64:
                        chosen_b64 = plate_b64
                    if chosen_b64 and ((is_draft_job and not only_missing) or not part.image_1920):
                        part._set_preview_image(chosen_b64)

                if create_missing_parts and job_sudo.state == 'draft' and len(renders) > 1 and len(used_indices) < len(renders):
                    template_part = ver_parts[:1]
                    max_seq = max(job_sudo.part_ids.mapped('sequence') or [10])
                    for idx, ren in enumerate(renders):
                        if idx in used_indices:
                            continue
                        max_seq += 10
                        Part.with_context(skip_3mf_auto_extract=True).create({
                            'job_id': job_sudo.id,
                            'sequence': max_seq,
                            'name': ren['name'] or f'Piece {idx + 1}',
                            'design_asset_id': template_part.design_asset_id.id if template_part else False,
                            'design_version_id': ver_id,
                            'sha256_snapshot': template_part.sha256_snapshot if template_part else '',
                            'material_type': template_part.material_type if template_part else 'PLA',
                            'color_name': template_part.color_name if template_part else '',
                            'nozzle_mm': template_part.nozzle_mm if template_part else '0.4',
                            'estimated_grams': 0.0,
                            'estimated_hours': 0.0,
                            'image_1920': ren['image_b64'],
                        })


class Alter3dBambuStudioImport(models.Model):
    """D-TD-07 / PRO-04: Immutable parsed Bambu Studio .3mf / .stl inspection ledger."""

    _name = 'alter3d.bambu.studio.import'
    _description = 'ALTER3D Bambu Studio Import Record'
    _inherit = ['alter3d.workshop.company.guard.mixin', 'alter3d.company.validator.mixin']
    _check_company_auto = True
    _order = 'id desc'

    name = fields.Char(string='Import Ref', required=True, readonly=True, default='New')
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        readonly=True,
        index=True,
        ondelete='restrict',
    )
    asset_id = fields.Many2one(
        'alter3d.file.asset',
        string='Vault Asset',
        required=True,
        readonly=True,
        check_company=True,
        ondelete='cascade',
    )
    version_id = fields.Many2one(
        'alter3d.file.version',
        string='File Version',
        readonly=True,
        check_company=True,
        ondelete='set null',
    )
    source_sha256 = fields.Char(string='Source SHA-256', size=64, readonly=True)
    file_format = fields.Selection(
        selection=[('3mf', '3MF'), ('stl', 'STL')],
        string='Format',
        required=True,
        readonly=True,
    )
    estimated_grams = fields.Float(string='Imported Grams (g)', digits=(12, 3), readonly=True)
    estimated_purge_grams = fields.Float(string='Imported Purge (g)', digits=(12, 3), readonly=True)
    estimated_hours = fields.Float(string='Imported Hours (h)', digits=(10, 2), readonly=True)
    plate_count = fields.Integer(string='Plates', default=1, readonly=True)
    longest_plate_hours = fields.Float(string='Longest Plate (h)', digits=(10, 2), default=0.0, readonly=True)
    plate_index = fields.Integer(string='Plate #', default=1, readonly=True)
    plate_name = fields.Char(string='Plate Name', readonly=True)
    printer_model_hint = fields.Char(string='Printer Model Hint', readonly=True)
    nozzle_hint = fields.Char(string='Nozzle Hint', readonly=True)
    material_hint = fields.Char(string='Material Hint', readonly=True)
    filament_color_hex = fields.Char(string='Color Hex', readonly=True)
    studio_version = fields.Char(string='Slicer Version', readonly=True)
    triangle_count = fields.Integer(string='Mesh Triangles', readonly=True)
    bbox_x_mm = fields.Float(string='BBox X (mm)', digits=(10, 2), readonly=True)
    bbox_y_mm = fields.Float(string='BBox Y (mm)', digits=(10, 2), readonly=True)
    bbox_z_mm = fields.Float(string='BBox Z (mm)', digits=(10, 2), readonly=True)
    volume_cm3 = fields.Float(string='Mesh Volume (cm3)', digits=(12, 3), readonly=True)
    pro04_risk_level = fields.Selection(
        selection=[('low', 'Low Risk'), ('medium', 'Medium Risk'), ('high', 'High Failure Risk')],
        string='PRO-04 Risk Alert',
        required=True,
        default='low',
        readonly=True,
    )
    pro04_risk_notes = fields.Text(string='PRO-04 Risk Analysis', readonly=True)
    extraction_status = fields.Selection(
        selection=[('imported', 'STUDIO_IMPORTED'), ('manual', 'MANUAL_OVERRIDE'), ('rejected', 'REJECTED')],
        default='imported',
        readonly=True,
    )
    parser_version = fields.Char(string='Parser Version', default='pro04-1.0', readonly=True)
    imported_by = fields.Many2one('res.users', string='Imported By', readonly=True, check_company=True)
    imported_at = fields.Datetime(string='Imported At', readonly=True, default=fields.Datetime.now)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            raise AccessError(_('Studio import records are generated solely by the PRO-04 parser.'))
        seq = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = seq.next_by_code('alter3d.bambu.studio.import') or 'BIMP/NEW'
        return super().create(vals_list)

    def write(self, vals):
        raise AccessError(_('D-TD-07: Imported Bambu Studio metadata records are immutable.'))

    def unlink(self):
        raise AccessError(_('D-TD-07: Imported Bambu Studio metadata records cannot be deleted.'))


class Alter3dFileAssetPro04(models.Model):
    """PRO-04 safe parser integration on alter3d.file.asset."""

    _inherit = 'alter3d.file.asset'

    pro04_risk_level = fields.Selection(
        selection=[('low', 'Low Risk'), ('medium', 'Medium Risk'), ('high', 'High Failure Risk')],
        string='PRO-04 Risk Alert',
        default='low',
        readonly=True,
    )
    pro04_risk_notes = fields.Text(string='PRO-04 Risk Analysis', readonly=True)
    pro04_triangle_count = fields.Integer(string='Triangles', readonly=True)
    pro04_bbox_mm = fields.Char(string='Bounding Box (mm)', readonly=True)
    pro04_plate_hint = fields.Char(string='Plate Hint', readonly=True)
    pro04_plate_count = fields.Integer(string='Plates', default=1, readonly=True)
    pro04_longest_plate_hours = fields.Float(string='Longest Plate (h)', digits=(10, 2), default=0.0, readonly=True)
    pro04_material_hint = fields.Char(string='Material Hint', readonly=True)
    pro04_parsed_at = fields.Datetime(string='Parsed At', readonly=True)
    bambu_import_ids = fields.One2many('alter3d.bambu.studio.import', 'asset_id', string='Studio Parse History', readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        """Validate .3mf uploads before creating the asset record so rejected archives leave zero DB rows (RC-5)."""
        Parser = self.env['alter3d.bambu.file.parser']
        for vals in vals_list:
            raw_b64 = vals.get('draft_file_data')
            fname = (vals.get('draft_filename') or vals.get('name') or '').strip().lower()
            if raw_b64 and fname.endswith('.3mf'):
                raw_bytes = _decode_raw_bytes(raw_b64)
                if raw_bytes and zipfile.is_zipfile(io.BytesIO(raw_bytes)):
                    Parser._parse_3mf_bytes(raw_bytes, filename=vals.get('draft_filename') or fname)
        return super().create(vals_list)

    def add_version(
        self,
        filename,
        data,
        estimated_grams=None,
        estimated_hours=None,
        printer_model_hint=None,
        nozzle_hint=None,
        notes=None,
    ):
        """Enforce PRO-04 zip-slip/zip-bomb/XXE check on any real .3mf archive before persisting attachment."""
        raw_bytes = _decode_raw_bytes(data)
        lower_fn = (filename or '').strip().lower()
        Parser = self.env['alter3d.bambu.file.parser']
        parsed = None
        if lower_fn.endswith('.3mf') and raw_bytes and zipfile.is_zipfile(io.BytesIO(raw_bytes)):
            parsed = Parser._parse_3mf_bytes(raw_bytes, filename=filename)

        ver = super().add_version(
            filename=filename,
            data=data,
            estimated_grams=estimated_grams,
            estimated_hours=estimated_hours,
            printer_model_hint=printer_model_hint,
            nozzle_hint=nozzle_hint,
            notes=notes,
        )
        if parsed:
            self._apply_parsed_metadata(ver, parsed)
        return ver

    @api.private
    def _apply_parsed_metadata(self, ver, parsed):
        self.ensure_one()
        asset_vals = {
            'pro04_risk_level': parsed['pro04_risk_level'],
            'pro04_risk_notes': parsed['pro04_risk_notes'],
            'pro04_triangle_count': parsed['triangle_count'],
            'pro04_bbox_mm': (
                f"{parsed['bbox_x_mm']:.1f} x {parsed['bbox_y_mm']:.1f} x {parsed['bbox_z_mm']:.1f}"
                if parsed['bbox_x_mm'] > 0 or parsed['bbox_y_mm'] > 0 or parsed['bbox_z_mm'] > 0
                else ''
            ),
            'pro04_plate_hint': parsed['plate_name'] or (f"Plate {parsed['plate_index']}" if parsed['plate_index'] else ''),
            'pro04_plate_count': int(parsed.get('plate_count') or 1),
            'pro04_longest_plate_hours': float(parsed.get('longest_plate_hours') or 0.0),
            'pro04_material_hint': parsed['material_hint'] or '',
            'pro04_parsed_at': fields.Datetime.now(),
        }
        if parsed['estimated_grams'] and not self.estimated_grams:
            asset_vals['estimated_grams'] = parsed['estimated_grams']
        if parsed['estimated_hours'] and not self.estimated_hours:
            asset_vals['estimated_hours'] = parsed['estimated_hours']
        if parsed['printer_model_hint'] and not self.printer_model_hint:
            asset_vals['printer_model_hint'] = parsed['printer_model_hint']
        if parsed['nozzle_hint'] in _NOZZLE_MAP and not self.nozzle_hint:
            asset_vals['nozzle_hint'] = parsed['nozzle_hint']

        self._write_guarded(asset_vals, _token=_WORKFLOW_TOKEN)

        if parsed.get('plate_thumbnail_b64') and self.res_model == 'alter3d.print.job' and self.res_id:
            linked_job = self.env['alter3d.print.job'].sudo().browse(self.res_id)
            if linked_job.exists() and linked_job.job_type != 'mold_master' and not linked_job.image_1920:
                if linked_job.state == 'draft':
                    linked_job.write({'image_1920': parsed['plate_thumbnail_b64']})
                else:
                    linked_job._write_guarded({'image_1920': parsed['plate_thumbnail_b64']}, _token=_WORKFLOW_TOKEN)

        imp = self.env['alter3d.bambu.studio.import'].sudo().create({
            'company_id': self.company_id.id,
            'asset_id': self.id,
            'version_id': ver.id,
            'source_sha256': ver.sha256_hash,
            'file_format': parsed['file_format'],
            'estimated_grams': parsed['estimated_grams'],
            'estimated_purge_grams': parsed['estimated_purge_grams'],
            'estimated_hours': parsed['estimated_hours'],
            'plate_count': int(parsed.get('plate_count') or 1),
            'longest_plate_hours': float(parsed.get('longest_plate_hours') or 0.0),
            'plate_index': parsed['plate_index'],
            'plate_name': parsed['plate_name'],
            'printer_model_hint': parsed['printer_model_hint'],
            'nozzle_hint': parsed['nozzle_hint'] or '',
            'material_hint': parsed['material_hint'],
            'filament_color_hex': parsed['filament_color_hex'],
            'studio_version': parsed['studio_version'],
            'triangle_count': parsed['triangle_count'],
            'bbox_x_mm': parsed['bbox_x_mm'],
            'bbox_y_mm': parsed['bbox_y_mm'],
            'bbox_z_mm': parsed['bbox_z_mm'],
            'volume_cm3': parsed['volume_cm3'],
            'pro04_risk_level': parsed['pro04_risk_level'],
            'pro04_risk_notes': parsed['pro04_risk_notes'],
            'extraction_status': parsed['extraction_status'],
            'imported_by': self.env.uid,
        })
        return imp

    def action_parse_3mf_stl(self):
        """PRO-04: Explicitly parse current .3mf/.gcode.3mf/.stl attachment in memory without shell-outs."""
        Parser = self.env['alter3d.bambu.file.parser']
        created = self.env['alter3d.bambu.studio.import']
        for asset in self:
            asset._validate_owner_record(asset.company_id.id, asset.res_model, asset.res_id, 'write')
            ver = asset.current_version_id
            if not ver or not ver.attachment_id or not ver.attachment_id.sudo().datas:
                raise ValidationError(_('Attach a .3mf or .stl file version before parsing.'))
            raw_bytes = _decode_raw_bytes(ver.attachment_id.sudo().datas)
            fname = (ver.filename or '').lower()
            with self.env.cr.savepoint():
                try:
                    if fname.endswith('.3mf') or asset.file_format == '3mf':
                        parsed = Parser._parse_3mf_bytes(raw_bytes, filename=ver.filename, extract_piece_renders=True)
                    elif fname.endswith('.stl') or asset.file_format == 'stl':
                        parsed = Parser._parse_stl_bytes(raw_bytes, filename=ver.filename)
                    else:
                        raise ValidationError(_('PRO-04 parser supports .3mf, .gcode.3mf, and .stl files only.'))
                except (ValidationError, AccessError):
                    raise
                except Exception as exc:
                    raise ValidationError(_(
                        'PRO-04: Unable to parse file "%(name)s" safely (%(err)s).'
                    ) % {'name': ver.filename or asset.name, 'err': type(exc).__name__}) from exc
                created |= asset._apply_parsed_metadata(ver, parsed)
        return created
