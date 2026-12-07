import base64
from datetime import datetime, timezone
import hashlib
import ipaddress
import json
import os
import re
import socket
import ssl
import struct
import time
import urllib.error
import urllib.parse
import urllib.request

import odoo
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


_BAMBU_CLOUD_BASE = 'https://api.bambulab.com'
_BAMBU_MQTT_HOST = 'us.mqtt.bambulab.com'
_BAMBU_MQTT_PORT = 8883
_BAMBU_USER_AGENT = 'bambu_network_agent/01.09.05.01'
_BAMBU_HEX_RE = re.compile(r'^#?([0-9A-Fa-f]{6})(?:[0-9A-Fa-f]{2})?$')
_BAMBU_UID_CACHE = {}
_ALLOWED_COVER_HOST_SUFFIXES = ('.amazonaws.com', '.bambulab.com')
_MAX_COVER_BYTES = 4 * 1024 * 1024

_KNOWN_COLOR_NAMES = (
    ((255, 255, 255), 'White'),
    ((0, 0, 0), 'Black'),
    ((22, 22, 22), 'Black'),
    ((155, 158, 160), 'Grey'),
    ((128, 128, 128), 'Grey'),
    ((220, 38, 38), 'Red'),
    ((174, 4, 15), 'Red'),
    ((37, 99, 235), 'Blue'),
    ((22, 111, 255), 'Cobalt Blue'),
    ((22, 163, 74), 'Green'),
    ((234, 179, 8), 'Yellow'),
    ((249, 115, 22), 'Orange'),
)


def _describe_hex_color(hex_str):
    clean = _normalize_bambu_hex(hex_str)
    if not clean:
        return ''
    r, g, b = int(clean[1:3], 16), int(clean[3:5], 16), int(clean[5:7], 16)
    best_name, best_dist = clean, 1e12
    for (cr, cg, cb), cname in _KNOWN_COLOR_NAMES:
        d = (r - cr) ** 2 + (g - cg) ** 2 + (b - cb) ** 2
        if d < best_dist:
            best_dist = d
            best_name = cname
    return best_name if best_dist <= 9500 else clean


def _mqtt_enc_len(n):
    out = bytearray()
    while True:
        b = n % 128
        n //= 128
        if n > 0:
            b |= 128
        out.append(b)
        if n == 0:
            break
    return bytes(out)


def _mqtt_enc_str(val):
    raw = str(val).encode('utf-8')
    return struct.pack('!H', len(raw)) + raw


def _sanitize_bambu_error(text, token=''):
    """Strip any Bambu Cloud Bearer token from exception strings (RC-4)."""
    cleaned = str(text or '')
    if token and len(token.strip()) >= 4:
        cleaned = cleaned.replace(token.strip(), '[REDACTED_BAMBU_TOKEN]')
    cleaned = re.sub(r'(?i)(bearer\s+)[^\s,;\"\']+', r'\1[REDACTED_BAMBU_TOKEN]', cleaned)
    return cleaned


def _parse_bambu_cloud_env_file(path='/run/alter3d-secrets/bambu_cloud.env'):
    """Parse gitignored bambu_cloud.env into token + device descriptors without exposing secrets."""
    if not path or not os.path.exists(path):
        return '', []
    env_map = {}
    with open(path, 'r', encoding='utf-8') as fh:
        for line in fh:
            stripped = line.strip()
            if not stripped or stripped.startswith('#') or '=' not in stripped:
                continue
            k, v = stripped.split('=', 1)
            env_map[k.strip()] = v.strip()
    token = env_map.get('BAMBU_CLOUD_ACCESS_TOKEN', '').strip()
    devices = []
    idx = 1
    while True:
        serial = env_map.get(f'BAMBU_DEVICE_{idx}_SERIAL', '').strip()
        name = env_map.get(f'BAMBU_DEVICE_{idx}_NAME', '').strip()
        model = env_map.get(f'BAMBU_DEVICE_{idx}_MODEL', '').strip()
        if not (serial or name or model):
            break
        devices.append({'dev_id': serial, 'name': name, 'dev_product_name': model})
        idx += 1
    return token, devices


def _normalize_bambu_hex(raw_color):
    cleaned = str(raw_color or '').strip()
    m = _BAMBU_HEX_RE.fullmatch(cleaned)
    if m:
        return f'#{m.group(1).upper()}'
    return ''


def _parse_iso_utc(raw_dt):
    if not raw_dt:
        return None
    if isinstance(raw_dt, (int, float)):
        ts = float(raw_dt)
        if ts > 10_000_000_000:
            ts /= 1000.0
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    s = str(raw_dt).strip()
    if s.endswith('Z'):
        s = s[:-1] + '+00:00'
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


class Alter3dBambuAdapter(models.AbstractModel):
    """P8-02 / D-TD-02 / D-TD-03 / R-19: Capability-aware Bambu adapter + safe synthetic simulator."""

    _name = 'alter3d.bambu.adapter'
    _description = 'ALTER3D Bambu Printer Normalized Adapter'

    @api.model
    @api.private
    def _normalize_gcode_state(self, gcode_state):
        mapping = {
            'IDLE': 'idle',
            'FINISH': 'completed',
            'PREPARE': 'preparing',
            'RUNNING': 'printing',
            'PAUSE': 'paused',
            'FAILED': 'failed',
        }
        key = str(gcode_state or '').strip().upper()
        return mapping.get(key, 'unknown')

    @api.model
    @api.private
    def _simulate_mqtt_payload(
        self,
        printer,
        gcode_state=None,
        progress_pct=None,
        remaining_minutes=None,
        nozzle_temp_c=None,
        bed_temp_c=None,
        chamber_temp_c=None,
        ams_humidity_index=2,
        active_slot_no=1,
        subtask_name=False,
        hms_code=False,
    ):
        """Deterministic synthetic Bambu MQTT 'print' observation payload (0 live hardware calls)."""
        prt = printer.sudo()
        if gcode_state is None:
            st_map = {
                'idle': 'IDLE',
                'printing': 'RUNNING',
                'paused': 'PAUSE',
                'error': 'FAILED',
            }
            gcode_state = st_map.get(prt.operational_state, 'IDLE')
        running = gcode_state in ('RUNNING', 'PREPARE', 'PAUSE')
        prog = float(progress_pct if progress_pct is not None else (45.0 if gcode_state == 'RUNNING' else (100.0 if gcode_state == 'FINISH' else 0.0)))
        rem = int(remaining_minutes if remaining_minutes is not None else (40 if gcode_state == 'RUNNING' else 0))
        noz_t = float(nozzle_temp_c if nozzle_temp_c is not None else (220.0 if running else 28.0))
        bed_t = float(bed_temp_c if bed_temp_c is not None else (60.0 if running else 26.0))
        ch_t = float(chamber_temp_c if chamber_temp_c is not None else (34.0 if 'p1s' in (prt.printer_model or '') else 25.0))
        return {
            'printer_model': prt.printer_model,
            'device_serial': prt.bambu_device_serial or prt.code,
            'connection_mode': prt.bambu_connection_mode,
            'gcode_state': gcode_state,
            'mc_percent': round(max(0.0, min(100.0, prog)), 1),
            'mc_remaining_time': max(0, rem),
            'nozzle_temper': round(noz_t, 1),
            'bed_temper': round(bed_t, 1),
            'chamber_temper': round(ch_t, 1),
            'ams_humidity_index': int(ams_humidity_index or 0),
            'active_tray_id': int(active_slot_no or 0),
            'subtask_name': subtask_name or '',
            'hms_code': hms_code or '',
            'observed_at': fields.Datetime.to_string(fields.Datetime.now()),
        }

    @api.model
    @api.private
    def _bambu_cloud_get_json(self, path, token, timeout=6):
        """Read-only Bambu Cloud GET JSON call with strict token redaction and 401/403 handling."""
        if odoo.tools.config.get('test_enable'):
            raise ValidationError(_('Safety block: Live Bambu Cloud HTTP calls are disabled during automated tests.'))
        url = f'{_BAMBU_CLOUD_BASE}{path}'
        req = urllib.request.Request(
            url,
            headers={
                'Authorization': f'Bearer {token}',
                'User-Agent': _BAMBU_USER_AGENT,
                'Accept': 'application/json',
            },
            method='GET',
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode('utf-8', errors='replace')
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise ValidationError(_(
                    'Bambu Cloud token expired or rejected (HTTP %s). Re-run connect-bambu-cloud.ps1 to refresh.'
                ) % exc.code) from None
            raise ValidationError(_(
                'Bambu Cloud API error (HTTP %(code)s): %(msg)s'
            ) % {'code': exc.code, 'msg': _sanitize_bambu_error(exc.reason, token)}) from None
        except (TimeoutError, urllib.error.URLError, OSError, ValueError) as exc:
            raise ValidationError(_(
                'Bambu Cloud connection failed: %s'
            ) % _sanitize_bambu_error(str(exc), token)) from None

    @api.model
    @api.private
    def _is_allowed_cover_url(self, cover_url, resolve_dns=None):
        """Enforce strict HTTPS allowlist, port 443, no credentials, and global-only DNS resolution to stop SSRF."""
        raw = str(cover_url or '').strip()
        if not raw or len(raw) > 2048:
            return False
        parsed = urllib.parse.urlparse(raw)
        if parsed.scheme.lower() != 'https' or parsed.username or parsed.password:
            return False
        try:
            port = parsed.port
        except ValueError:
            return False
        if port not in (None, 443):
            return False
        host = (parsed.hostname or '').lower().rstrip('.')
        if not host:
            return False
        try:
            if not ipaddress.ip_address(host).is_global:
                return False
        except ValueError:
            pass
        if not (
            host in ('amazonaws.com', 'bambulab.com')
            or any(host.endswith(suffix) for suffix in _ALLOWED_COVER_HOST_SUFFIXES)
        ):
            return False
        if resolve_dns is None:
            resolve_dns = not odoo.tools.config.get('test_enable')
        if resolve_dns:
            try:
                infos = socket.getaddrinfo(host, port or 443, type=socket.SOCK_STREAM)
            except OSError:
                return False
            if not infos:
                return False
            for _fam, _kind, _proto, _canon, sockaddr in infos:
                if not sockaddr:
                    return False
                ip_str = str(sockaddr[0]).split('%')[0]
                try:
                    if not ipaddress.ip_address(ip_str).is_global:
                        return False
                except ValueError:
                    return False
        return True

    @api.model
    @api.private
    def _download_bambu_cover_bytes(self, cover_url, token='', timeout=6):
        """Download Bambu Cloud task cover image safely (strict HTTPS allowlist, DNS global IP, 4 MB cap, PNG/JPEG magic)."""
        if odoo.tools.config.get('test_enable') or not self._is_allowed_cover_url(cover_url, resolve_dns=True):
            return ''

        adapter = self

        class _SafeCoverRedirectHandler(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                abs_new = urllib.parse.urljoin(req.full_url, newurl)
                if not adapter._is_allowed_cover_url(abs_new, resolve_dns=True):
                    raise ValidationError(_('Blocked unsafe redirect on Bambu cover URL.'))
                next_req = super().redirect_request(req, fp, code, msg, headers, abs_new)
                if next_req is not None:
                    # Never forward Bambu Cloud Bearer tokens across redirects to S3/CDN domains
                    next_host = (urllib.parse.urlparse(abs_new).hostname or '').lower().rstrip('.')
                    if not (next_host == 'bambulab.com' or next_host.endswith('.bambulab.com')):
                        next_req.remove_header('Authorization')
                return next_req

        parsed = urllib.parse.urlparse(str(cover_url).strip())
        host = (parsed.hostname or '').lower().rstrip('.')
        headers = {'User-Agent': _BAMBU_USER_AGENT, 'Accept': 'image/png,image/jpeg,*/*'}
        if token and (host == 'bambulab.com' or host.endswith('.bambulab.com')):
            headers['Authorization'] = f'Bearer {token}'
        req = urllib.request.Request(str(cover_url).strip(), headers=headers, method='GET')
        opener = urllib.request.build_opener(_SafeCoverRedirectHandler)
        try:
            with opener.open(req, timeout=timeout) as resp:
                raw = resp.read(_MAX_COVER_BYTES + 1)
        except Exception:
            return ''
        if not raw or len(raw) > _MAX_COVER_BYTES:
            return ''
        if not (raw.startswith(b'\x89PNG\r\n\x1a\n') or raw.startswith(b'\xff\xd8\xff')):
            return ''
        return base64.b64encode(raw).decode('ascii')

    @api.model
    @api.private
    def _validate_bambu_cover_b64(self, raw_b64):
        """Validate PNG/JPEG magic bytes and 4 MB cap on base64 cover payloads (SEC3-L3)."""
        try:
            raw = base64.b64decode(re.sub(r'\s+', '', str(raw_b64 or '')), validate=True)
        except Exception:
            return ''
        if not raw or len(raw) > _MAX_COVER_BYTES:
            return ''
        if not (raw.startswith(b'\x89PNG\r\n\x1a\n') or raw.startswith(b'\xff\xd8\xff')):
            return ''
        return base64.b64encode(raw).decode('ascii')

    @api.model
    @api.private
    def _is_compatible_cloud_device(self, printer, dev):
        """Return False when a cloud device's model/name clearly contradicts printer.printer_model."""
        p_model = (printer.printer_model or '').lower()
        d_prod = (dev.get('dev_product_name') or '').lower()
        d_name = (dev.get('name') or '').lower()
        if not (d_prod or d_name):
            return True
        is_dev_p1s = 'p1s' in d_prod or 'p1s' in d_name
        is_dev_a1_mini = 'mini' in d_prod or 'mini' in d_name
        is_dev_a1 = (('a1' in d_prod or d_name == 'a1' or 'a1' in d_name) and not is_dev_a1_mini)
        if 'p1s' in p_model:
            return not (is_dev_a1 or is_dev_a1_mini)
        if 'a1_mini' in p_model:
            return not (is_dev_p1s or is_dev_a1)
        if 'a1' in p_model:
            return not (is_dev_p1s or is_dev_a1_mini)
        return True

    @api.model
    @api.private
    def _match_bambu_cloud_device(self, printer, devices):
        """Match Bambu Cloud device by serial only if model-compatible, otherwise by dev_product_name / name."""
        prt = printer.sudo()
        serial = (prt.bambu_device_serial or '').strip()
        if serial:
            for dev in devices or ():
                if str(dev.get('dev_id') or '').strip() == serial and self._is_compatible_cloud_device(prt, dev):
                    return dev

        p_model = (prt.printer_model or '').lower()
        p_name = (prt.name or '').lower()
        if 'p1s' in p_model or 'p1s' in p_name:
            for dev in devices or ():
                d_prod = (dev.get('dev_product_name') or '').lower()
                d_name = (dev.get('name') or '').lower()
                if 'p1s' in d_prod or 'p1s' in d_name:
                    return dev
        elif 'a1_mini' in p_model or 'mini' in p_name:
            for dev in devices or ():
                d_prod = (dev.get('dev_product_name') or '').lower()
                d_name = (dev.get('name') or '').lower()
                if 'mini' in d_prod or 'mini' in d_name:
                    return dev
        elif 'a1' in p_model or 'a1' in p_name:
            for dev in devices or ():
                d_prod = (dev.get('dev_product_name') or '').lower()
                d_name = (dev.get('name') or '').lower()
                if ('a1' in d_prod or d_name == 'a1' or 'a1' in d_name) and 'mini' not in d_prod:
                    return dev
        return None

    @api.model
    @api.private
    def _get_bambu_cloud_uid(self, token):
        if odoo.tools.config.get('test_enable') or not token:
            return ''
        tok_key = hashlib.sha256(token.encode('utf-8')).hexdigest()[:16]
        if tok_key in _BAMBU_UID_CACHE:
            return _BAMBU_UID_CACHE[tok_key]
        try:
            prof = self._bambu_cloud_get_json('/v1/user-service/my/profile', token=token, timeout=4)
            uid = str((prof or {}).get('uid') or '').strip()
            if uid:
                _BAMBU_UID_CACHE[tok_key] = uid
                return uid
        except Exception:
            return ''
        return ''

    @api.model
    @api.private
    def _fetch_bambu_cloud_mqtt_reports(self, token, device_serials, timeout=3.6):
        """Read-only Bambu Cloud MQTT pushall to capture live AMS slot trays & exact telemetry."""
        if odoo.tools.config.get('test_enable') or not token or not device_serials:
            return {}
        serials = [str(s).strip() for s in device_serials if str(s or '').strip()]
        if not serials:
            return {}
        uid = self._get_bambu_cloud_uid(token)
        if not uid:
            return {}
        username = f'u_{uid}'
        client_id = f'alter3d_{int(time.time())}'
        vh = _mqtt_enc_str('MQTT') + bytes([4, 0xC2, 0, 30])
        pl = _mqtt_enc_str(client_id) + _mqtt_enc_str(username) + _mqtt_enc_str(token)
        connect_pkt = bytes([0x10]) + _mqtt_enc_len(len(vh) + len(pl)) + vh + pl

        reports = {}
        try:
            ctx = ssl.create_default_context()
            with socket.create_connection((_BAMBU_MQTT_HOST, _BAMBU_MQTT_PORT), timeout=4.0) as raw:
                with ctx.wrap_socket(raw, server_hostname=_BAMBU_MQTT_HOST) as ss:
                    ss.settimeout(3.5)
                    ss.sendall(connect_pkt)
                    connack = ss.recv(4)
                    if len(connack) < 4 or connack[3] != 0:
                        return {}
                    for idx, dev_id in enumerate(serials, 1):
                        topic = f'device/{dev_id}/report'
                        sp = _mqtt_enc_str(topic) + bytes([0])
                        sub = bytes([0x82]) + _mqtt_enc_len(2 + len(sp)) + struct.pack('!H', idx) + sp
                        ss.sendall(sub)
                        ss.recv(5)
                        pub_top = f'device/{dev_id}/request'
                        pub_msg = json.dumps({'pushing': {'sequence_id': str(idx), 'command': 'pushall'}}).encode('utf-8')
                        pub_body = _mqtt_enc_str(pub_top) + pub_msg
                        ss.sendall(bytes([0x30]) + _mqtt_enc_len(len(pub_body)) + pub_body)

                    buf = b''
                    deadline = time.time() + float(timeout)
                    decoder = json.JSONDecoder()
                    while time.time() < deadline and len(reports) < len(serials):
                        try:
                            chunk = ss.recv(65536)
                            if not chunk:
                                break
                            buf += chunk
                            for dev_id in serials:
                                if dev_id in reports:
                                    continue
                                marker = f'device/{dev_id}/report'.encode('utf-8')
                                pos = 0
                                while True:
                                    m_idx = buf.find(marker, pos)
                                    if m_idx < 0:
                                        break
                                    pos = m_idx + len(marker)
                                    txt = buf[pos:].decode('utf-8', errors='ignore')
                                    jstart = txt.find('{')
                                    if jstart >= 0:
                                        try:
                                            obj, _end = decoder.raw_decode(txt[jstart:])
                                            pr = (obj or {}).get('print')
                                            if isinstance(pr, dict) and ('ams' in pr or 'gcode_state' in pr):
                                                reports[dev_id] = pr
                                                break
                                        except Exception:
                                            pass
                        except socket.timeout:
                            break
        except Exception:
            return {}
        return reports

    @api.model
    @api.private
    def _build_cloud_payload_from_api(self, printer, bind_resp, tasks_resp=None, mqtt_report=None):
        """Normalize Bambu Cloud bind + tasks JSON responses into Alter3D telemetry payload."""
        prt = printer.sudo()
        devices = (bind_resp or {}).get('devices') or []
        dev = self._match_bambu_cloud_device(prt, devices)
        if not dev:
            raise ValidationError(_('Printer %s was not found among Bambu Cloud bound devices.') % prt.name)

        online = bool(dev.get('online'))
        raw_status = str(dev.get('print_status') or '').strip().upper()
        status_map = {
            'ACTIVE': 'RUNNING',
            'RUNNING': 'RUNNING',
            'PRINTING': 'RUNNING',
            'PAUSE': 'PAUSE',
            'PAUSED': 'PAUSE',
            'PREPARE': 'PREPARE',
            'FAILED': 'FAILED',
            'FINISH': 'FINISH',
            'SUCCESS': 'FINISH',
            'IDLE': 'IDLE',
            'OFFLINE': 'IDLE',
        }
        if not online and raw_status in ('', 'IDLE', 'OFFLINE'):
            gcode_state = 'IDLE'
        else:
            gcode_state = status_map.get(raw_status, 'RUNNING' if (online and raw_status == 'ACTIVE') else 'IDLE')

        dev_id = str(dev.get('dev_id') or prt.bambu_device_serial or prt.code or '').strip()
        total_print_sec = float(dev.get('total_print_time') or 0.0)
        cum_hours = round(total_print_sec / 3600.0, 2) if total_print_sec > 0 else float(prt.cumulative_print_hours or 0.0)

        hits = []
        if isinstance(tasks_resp, dict):
            hits = tasks_resp.get('hits') or tasks_resp.get('tasks') or []
        matched_task = None
        for t in hits:
            if isinstance(t, dict) and str(t.get('deviceId') or '').strip() == dev_id:
                matched_task = t
                break

        subtask_name = ''
        mc_percent = 100.0 if gcode_state == 'FINISH' else 0.0
        mc_remaining_time = 0
        nozzle_temper = float(prt.last_nozzle_temp_c or (220.0 if gcode_state == 'RUNNING' else 26.0))
        bed_temper = float(prt.last_bed_temp_c or (60.0 if gcode_state == 'RUNNING' else 25.0))
        chamber_temper = 34.0 if 'p1s' in (prt.printer_model or '') else 25.0
        ams_detail = []
        mqtt_slots = {}

        if matched_task:
            subtask_name = str(matched_task.get('title') or matched_task.get('designTitle') or '').strip()
            if gcode_state in ('RUNNING', 'PREPARE', 'PAUSE'):
                cost_sec = float(matched_task.get('costTime') or 0.0)
                start_dt = _parse_iso_utc(matched_task.get('startTime'))
                if cost_sec > 0 and start_dt:
                    elapsed_sec = max(0.0, (datetime.now(timezone.utc) - start_dt).total_seconds())
                    mc_percent = round(min(99.0, max(1.0, (elapsed_sec / cost_sec) * 100.0)), 1)
                    mc_remaining_time = max(0, int(round(max(0.0, cost_sec - elapsed_sec) / 60.0)))
                else:
                    mc_percent = float(prt.last_progress_pct or 50.0)
                    mc_remaining_time = int(prt.remaining_minutes or 30)

            for item in matched_task.get('amsDetailMapping') or ():
                if not isinstance(item, dict):
                    continue
                col_hex = _normalize_bambu_hex(item.get('sourceColor') or item.get('targetColor'))
                ftype = str(item.get('filamentType') or '').strip()
                if ftype or col_hex:
                    ams_detail.append({
                        'slot': int(item.get('ams') or 0),
                        'filament_type': ftype,
                        'color_hex': col_hex,
                    })

        if isinstance(mqtt_report, dict):
            if mqtt_report.get('gcode_state'):
                gcode_state = str(mqtt_report['gcode_state']).strip().upper()
            if mqtt_report.get('mc_percent') is not None:
                mc_percent = float(mqtt_report['mc_percent'])
            if mqtt_report.get('mc_remaining_time') is not None:
                mc_remaining_time = int(mqtt_report['mc_remaining_time'] or 0)
            if mqtt_report.get('nozzle_temper') is not None:
                nozzle_temper = round(float(mqtt_report['nozzle_temper']), 1)
            if mqtt_report.get('bed_temper') is not None:
                bed_temper = round(float(mqtt_report['bed_temper']), 1)
            if mqtt_report.get('chamber_temper') is not None:
                chamber_temper = round(float(mqtt_report['chamber_temper']), 1)
            if mqtt_report.get('subtask_name'):
                subtask_name = str(mqtt_report['subtask_name']).strip()

            ams_units = (mqtt_report.get('ams') or {}).get('ams') or []
            for u_idx, ams_u in enumerate(ams_units[:2]):
                for tr in (ams_u.get('tray') or []):
                    raw_tid = str(tr.get('id') or '').strip()
                    if not raw_tid.isdigit():
                        continue
                    slot_no = (u_idx * 4) + int(raw_tid) + 1
                    ftype = str(tr.get('tray_type') or '').strip()
                    col_hex = _normalize_bambu_hex(tr.get('tray_color'))
                    present = bool(ftype or col_hex)
                    rem_pct = tr.get('remain')
                    mqtt_slots[slot_no] = {
                        'present': present,
                        'material': ftype if present else '',
                        'color_hex': col_hex if present else '',
                        'color_name': _describe_hex_color(col_hex) if present else '',
                        'remain_pct': int(rem_pct) if isinstance(rem_pct, (int, float)) else -1,
                    }

        return {
            'printer_model': prt.printer_model,
            'device_serial': dev_id,
            'device_name': str(dev.get('name') or prt.name or '').strip(),
            'connection_mode': prt.bambu_connection_mode,
            'online': online,
            'gcode_state': gcode_state,
            'mc_percent': round(max(0.0, min(100.0, mc_percent)), 1),
            'mc_remaining_time': max(0, mc_remaining_time),
            'nozzle_temper': nozzle_temper,
            'bed_temper': bed_temper,
            'chamber_temper': chamber_temper,
            'ams_humidity_index': 2,
            'active_tray_id': 1,
            'subtask_name': subtask_name if gcode_state in ('RUNNING', 'PREPARE', 'PAUSE') else '',
            'cover_url': str(matched_task.get('cover') or '').strip() if matched_task else '',
            'task_id': str(matched_task.get('id') or '').strip() if matched_task else '',
            'cumulative_print_hours': cum_hours,
            'ams_detail': ams_detail,
            'mqtt_slots': mqtt_slots,
            'hms_code': '',
            'observed_at': fields.Datetime.to_string(fields.Datetime.now()),
        }

    @api.model
    @api.private
    def _fetch_telemetry_payload(self, printer, prefetched_cloud=None):
        """Read printer status via safe simulator (automated tests) or guarded live transport."""
        prt = printer.sudo()
        if (
            odoo.tools.config.get('test_enable')
            or prt.bambu_connection_mode == 'simulation_safe'
            or not prt.bambu_live_io_enabled
        ):
            return self._simulate_mqtt_payload(prt)

        if prt.bambu_connection_mode == 'bambu_cloud_handy':
            cred = prt.bambu_credential_ids.filtered(
                lambda c: c.active and c.credential_kind == 'cloud_monitor_token'
            )[:1]
            token = cred._get_server_secret().strip() if cred else ''
            if not token:
                token, _devs = _parse_bambu_cloud_env_file()
            if not token:
                raise ValidationError(_('Bambu Cloud token is not configured for printer %s.') % prt.name)
            if isinstance(prefetched_cloud, dict):
                bind_resp = prefetched_cloud.get('bind_resp') or {}
                tasks_resp = prefetched_cloud.get('tasks_resp') or {}
                mqtt_reports = prefetched_cloud.get('mqtt_reports') or {}
            else:
                bind_resp = self._bambu_cloud_get_json('/v1/iot-service/api/user/bind', token=token)
                try:
                    tasks_resp = self._bambu_cloud_get_json('/v1/user-service/my/tasks?limit=12', token=token)
                except ValidationError as exc:
                    if '401' in str(exc) or '403' in str(exc):
                        raise
                    tasks_resp = {}
                serial = (prt.bambu_device_serial or '').strip()
                mqtt_reports = self._fetch_bambu_cloud_mqtt_reports(token, [serial]) if serial else {}
            dev_match = self._match_bambu_cloud_device(prt, bind_resp.get('devices') or [])
            dev_id = str((dev_match or {}).get('dev_id') or prt.bambu_device_serial or '').strip()
            return self._build_cloud_payload_from_api(
                prt,
                bind_resp,
                tasks_resp=tasks_resp,
                mqtt_report=mqtt_reports.get(dev_id),
            )

        # Live hardware LAN path requires explicit RFC1918 LAN IP + INT-02 live I/O enablement.
        prt._check_bambu_network_safety()
        if prt.bambu_connection_mode in ('lan_readonly', 'lan_developer') and not prt.bambu_lan_ip:
            raise ValidationError(_('INT-02: Configure a private LAN IP before enabling live LAN telemetry.'))
        # Safe redacted placeholder until physical LAN MQTT/FTPS bridge daemon is connected at runtime
        raise ValidationError(_(
            'INT-02: Live hardware MQTT/FTPS socket polling is disabled in isolated server workers; '
            'use simulation_safe or external telemetry sync.'
        ))

    @api.model
    @api.private
    def _dispatch_control_command(self, command, simulated_outcome='acknowledged'):
        """Execute supervised command through safe synthetic simulator or guarded LAN Developer transport."""
        cmd = command.sudo()
        prt = cmd.printer_id.sudo()

        if prt.bambu_connection_mode == 'bambu_cloud_handy':
            return {
                'status': 'rejected',
                'outcome_code': 'UNSUPPORTED_IN_CLOUD_HANDY_MODE',
                'detail': 'R-19: Bambu Studio + Handy mode preserves read-only monitoring without LAN Developer control.',
            }
        if prt.bambu_connection_mode == 'lan_readonly':
            return {
                'status': 'rejected',
                'outcome_code': 'READ_ONLY_MODE',
                'detail': 'LAN Read-Only mode forbids control commands.',
            }

        if prt.bambu_connection_mode == 'simulation_safe' or not prt.bambu_live_io_enabled:
            allowed_outcomes = ('acknowledged', 'dispatched_pending', 'uncertain', 'failed')
            outcome = simulated_outcome if simulated_outcome in allowed_outcomes else 'acknowledged'
            if outcome == 'uncertain':
                return {
                    'status': 'uncertain',
                    'outcome_code': 'OUTCOME_UNKNOWN',
                    'detail': 'Simulated transport timeout; reconcile printer state before retry.',
                }
            if outcome == 'failed':
                return {
                    'status': 'failed',
                    'outcome_code': 'OFFLINE_OR_TIMEOUT',
                    'detail': 'Simulated printer rejected or timed out command.',
                }
            if outcome == 'dispatched_pending':
                return {
                    'status': 'dispatched',
                    'outcome_code': 'DISPATCHED_AWAITING_ACK',
                    'detail': 'Command dispatched to simulator awaiting acknowledgment.',
                }
            digest = hashlib.sha256(
                json.dumps({'cmd': cmd.name, 'idem': cmd.idempotency_key}, sort_keys=True).encode('utf-8')
            ).hexdigest()[:16]
            return {
                'status': 'acknowledged',
                'outcome_code': f'SIM_ACK_{digest}',
                'detail': f'Simulator acknowledged {cmd.command_type} cleanly.',
            }

        # Live hardware path gated by INT-02
        if prt.bambu_connection_mode != 'lan_developer' or not prt.bambu_remote_control_enabled:
            return {
                'status': 'rejected',
                'outcome_code': 'PERMISSION_DENIED',
                'detail': 'LAN Developer Mode and remote control opt-in are required.',
            }
        return {
            'status': 'uncertain',
            'outcome_code': 'OUTCOME_UNKNOWN',
            'detail': 'Live hardware bridge not connected in isolated worker; verify state before retry.',
        }
