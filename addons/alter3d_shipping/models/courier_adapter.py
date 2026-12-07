import hashlib
import ipaddress
import json
import logging
import math
import urllib.error
import urllib.parse
import urllib.request

import odoo
from odoo import _
from odoo.exceptions import UserError, ValidationError

from .courier_account import _SECRET_READ_TOKEN, sanitize_shipping_text

_logger = logging.getLogger(__name__)
_ORIG_URLOPEN = urllib.request.urlopen
_YALIDINE_LABEL_ALLOWED_HOSTS = ('yalidine.app', 'yalidine.com')
_YALIDINE_API_HOST = 'api.yalidine.app'
_CREDENTIAL_HEADERS = ('X-API-ID', 'X-API-TOKEN')
MAX_OFFICIAL_LABEL_PDF_BYTES = 10 * 1024 * 1024  # 10 MB


class _AllowlistedRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Block HTTP redirects that leave allowlisted HTTPS courier label hosts (SSRF defense).

    API credentials never follow a redirect to a CDN or any host other than api.yalidine.app.
    """

    def __init__(self, url_validator):
        super().__init__()
        self._url_validator = url_validator

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self._url_validator(newurl)
        new_req = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new_req is not None and (urllib.parse.urlsplit(newurl).hostname or '').lower() != _YALIDINE_API_HOST:
            for header in _CREDENTIAL_HEADERS:
                new_req.remove_header(header.capitalize())
        return new_req


class TransientCourierHiccup(Exception):
    """Raised during transient timeout / 5xx so shipment enters booking_unknown cleanly (R-20)."""


def _build_synthetic_bordereau_pdf(shipment, tracking_number, courier_label):
    """Generate a valid minimal PDF 1.4 document with zero internal costs or API secrets."""
    mode_label = 'STOP-DESK' if shipment.delivery_type == 'stop_desk' else 'HOME DELIVERY'
    wilaya_str = f'{shipment.wilaya_id.code} {shipment.wilaya_id.name}' if shipment.wilaya_id else 'DZ'
    commune_str = shipment.commune_id.name if shipment.commune_id else ''
    desk_str = shipment.stop_desk_code or ''
    cod_str = f'{float(shipment.cod_expected_dzd or 0.0):.2f} DZD' if shipment.is_cod else 'PREPAID (0.00 DZD)'
    lines = [
        'SIMULATION - DOCUMENT NON VALABLE POUR EXPEDITION',
        f'{courier_label} - BORDEREAU EXPEDITION',
        f'Tracking: {tracking_number}',
        f'Shipment Ref: {shipment.name}',
        f'Order Ref: {shipment.sale_order_id.name if shipment.sale_order_id else shipment.external_order_ref or "-"}',
        f'Delivery Mode: {mode_label} {desk_str}'.strip(),
        f'Destination: {wilaya_str} {commune_str}'.strip(),
        f'Recipient: {shipment.recipient_name or "Customer"}',
        f'COD To Collect: {cod_str}',
    ]
    # Escape PDF literal string characters
    escaped_ops = []
    y_pos = 760
    for line in lines:
        safe = (
            line.encode('ascii', errors='replace')
            .decode('ascii')
            .replace('\\', '\\\\')
            .replace('(', '\\(')
            .replace(')', '\\)')
        )
        escaped_ops.append(f'BT /F1 11 Tf 40 {y_pos} Td ({safe}) Tj ET')
        y_pos -= 22
    stream_body = '\n'.join(escaped_ops).encode('ascii')
    objs = [
        b'1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n',
        b'2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n',
        b'3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 420 820] '
        b'/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n',
        b'4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n',
        f'5 0 obj\n<< /Length {len(stream_body)} >>\nstream\n'.encode('ascii') + stream_body + b'\nendstream\nendobj\n',
    ]
    out = bytearray(b'%PDF-1.4\n')
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f'xref\n0 {len(offsets)}\n0000000000 65535 f \n'.encode('ascii'))
    for off in offsets[1:]:
        out.extend(f'{off:010d} 00000 n \n'.encode('ascii'))
    out.extend(
        f'trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n'.encode('ascii')
    )
    return bytes(out)


class BaseCourierAdapter:
    """P12-01 & INT-01 modular CourierAdapter interface (simulation default; live gated)."""

    courier_code = 'base'
    courier_label = 'Generic Courier'
    tracking_prefix = 'TRK'

    def __init__(self, account):
        self.account = account
        self.env = account.env

    def _get_credentials_and_sentinels(self):
        creds = self.account._get_raw_credentials(_token=_SECRET_READ_TOKEN)
        sentinels = [v for v in creds.values() if v]
        return creds, sentinels

    def _assert_live_allowed_if_not_simulation(self):
        if self.account.transport_mode == 'simulation':
            return False
        if odoo.tools.config.get('test_enable'):
            raise ValidationError(_(
                'Safety block: Live external courier HTTP calls are strictly disabled when test_enable is active.'
            ))
        if not self.account.sudo().live_authorized:
            raise ValidationError(_('Live courier API access is not authorized by an Operational Owner.'))
        return True

    def _deterministic_tracking(self, shipment, idempotency_key):
        digest = hashlib.sha256(f'{self.courier_code}:{shipment.company_id.id}:{idempotency_key}'.encode('utf-8')).hexdigest()
        wcode = shipment.wilaya_id.code if shipment.wilaya_id else '16'
        return f'{self.tracking_prefix}-{wcode}-{digest[:8].upper()}'

    def lookup_existing_parcel(self, shipment, idempotency_key):
        """R-20 Auto-Lookup before Retry: check if courier already booked idempotency_key."""
        creds, sentinels = self._get_credentials_and_sentinels()
        try:
            if not self._assert_live_allowed_if_not_simulation():
                # Simulation mode: check simulated remote registry on shipment
                if shipment.sudo().simulated_remote_booked_key == idempotency_key:
                    trk = shipment.sudo().simulated_remote_tracking or self._deterministic_tracking(shipment, idempotency_key)
                    pdf_bytes = _build_synthetic_bordereau_pdf(shipment, trk, self.courier_label)
                    return {
                        'found': True,
                        'tracking_number': trk,
                        'courier_parcel_ref': f'SIM-LOOKUP-{idempotency_key}',
                        'bordereau_pdf_bytes': pdf_bytes,
                        'label_state': 'simulation',
                        'raw_status': 'booked_recovered_via_lookup',
                    }
                return {'found': False}
            return self._live_lookup_parcel(shipment, idempotency_key, creds)
        except TransientCourierHiccup:
            raise
        except (ValidationError, UserError):
            raise
        except Exception as exc:
            safe_msg = sanitize_shipping_text(str(exc), sentinels)
            raise UserError(_('Courier lookup error (%(courier)s): %(msg)s') % {
                'courier': self.courier_label,
                'msg': safe_msg,
            }) from None

    def create_parcel(self, shipment, idempotency_key):
        """Book parcel idempotently; support deterministic simulation & R-20 hiccup testing."""
        creds, sentinels = self._get_credentials_and_sentinels()
        try:
            if not self._assert_live_allowed_if_not_simulation():
                fault = shipment.sudo().simulation_fault_mode
                if fault == 'auth_error_leak_probe':
                    # Deliberately include raw secret in internal error to prove RC-4 sanitizer scrubs it!
                    raw_tok = creds.get('api_token') or 'EMPTY_TOK'
                    raw_id = creds.get('api_id') or 'EMPTY_ID'
                    raise RuntimeError(f'HTTP 401 Unauthorized for X-API-ID={raw_id} X-API-TOKEN={raw_tok}')
                trk = self._deterministic_tracking(shipment, idempotency_key)
                if fault == 'timeout_after_remote_create':
                    # Simulate courier creating the parcel remotely right before a 3-second internet drop (R-20)!
                    shipment._record_simulated_remote_creation(idempotency_key, trk)
                    raise TransientCourierHiccup('Simulated 3s internet timeout after remote parcel creation')
                if fault == 'transient_503_before_create':
                    raise TransientCourierHiccup('Simulated HTTP 503 courier gateway timeout')

                shipment._record_simulated_remote_creation(idempotency_key, trk)
                pdf_bytes = _build_synthetic_bordereau_pdf(shipment, trk, self.courier_label)
                return {
                    'tracking_number': trk,
                    'courier_parcel_ref': f'SIM-{self.courier_code.upper()}-{shipment.id}',
                    'bordereau_pdf_bytes': pdf_bytes,
                    'label_state': 'simulation',
                    'raw_status': 'En préparation',
                }
            return self._live_create_parcel(shipment, idempotency_key, creds)
        except TransientCourierHiccup:
            raise
        except (ValidationError, UserError):
            raise
        except Exception as exc:
            safe_msg = sanitize_shipping_text(str(exc), sentinels)
            raise UserError(_('Courier booking failed (%(courier)s): %(msg)s') % {
                'courier': self.courier_label,
                'msg': safe_msg,
            }) from None

    def fetch_tracking_events(self, shipment):
        """Fetch normalized tracking checkpoints for P12-07 sync."""
        creds, sentinels = self._get_credentials_and_sentinels()
        try:
            if not self._assert_live_allowed_if_not_simulation():
                next_stage = shipment.sudo().simulation_next_tracking_stage or 'in_transit'
                stage_map = {
                    'in_transit': ('in_transit', 'Expédié vers Wilaya de destination'),
                    'at_stop_desk': ('at_stop_desk', 'Disponible au Bureau Stop-Desk'),
                    'undelivered_attempt': ('undelivered_attempt', 'Tentative de livraison échouée — client injoignable'),
                    'delivered': ('delivered', 'Livré et encaissé'),
                    'returned': ('returned', 'Retour expéditeur confirmé'),
                }
                ev_type, label = stage_map.get(next_stage, ('in_transit', 'En transit'))
                existing_count = len(shipment.sudo().event_ids.filtered(lambda e: e.event_type == ev_type))
                ev_key = f'SIM-TRK-{shipment.tracking_number}-{ev_type}-{existing_count + 1 if ev_type == "undelivered_attempt" else 1}'
                sim_collected = 0.0
                if ev_type == 'delivered' and shipment.sudo().is_cod:
                    sim_collected = round(
                        float(shipment.sudo().simulated_cod_collected_dzd or shipment.sudo().cod_expected_dzd or 0.0),
                        2,
                    )
                return [{
                    'event_key': ev_key,
                    'event_type': ev_type,
                    'status_label': f'[{self.courier_label}] {label}',
                    'wilaya_code': shipment.wilaya_id.code if shipment.wilaya_id else '16',
                    'cod_collected_dzd': sim_collected,
                }]
            return self._live_fetch_tracking(shipment, creds)
        except (ValidationError, UserError):
            raise
        except Exception as exc:
            safe_msg = sanitize_shipping_text(str(exc), sentinels)
            raise UserError(_('Courier tracking sync failed (%(courier)s): %(msg)s') % {
                'courier': self.courier_label,
                'msg': safe_msg,
            }) from None

    # ------------------------------------------------------------------
    # Live HTTP transport hooks (only invoked when live_authorized=True & non-test)
    # ------------------------------------------------------------------
    def _http_json(self, method, url, headers, payload=None, timeout=12):
        data = json.dumps(payload).encode('utf-8') if payload is not None else None
        req_headers = {'Accept': 'application/json', 'Content-Type': 'application/json'}
        req_headers.update(headers or {})
        req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode('utf-8')
                return json.loads(raw) if raw else {}
        except (TimeoutError, urllib.error.URLError) as net_exc:
            if isinstance(net_exc, urllib.error.HTTPError) and net_exc.code < 500 and net_exc.code != 429:
                raise
            raise TransientCourierHiccup('Transient network or courier 5xx/timeout error') from None

    def _live_lookup_parcel(self, shipment, idempotency_key, creds):
        return {'found': False}

    def _live_create_parcel(self, shipment, idempotency_key, creds):
        raise ValidationError(_('Live endpoint not implemented on abstract base adapter.'))

    def _live_fetch_tracking(self, shipment, creds):
        return []

    def _validate_official_label_url(self, label_url):
        """Enforce HTTPS-only & strict domain allowlist (yalidine.app / *.yalidine.app / yalidine.com / *.yalidine.com)."""
        if not isinstance(label_url, str) or not label_url.strip():
            raise ValidationError(_('Official courier label URL is empty.'))
        clean_url = label_url.strip()
        parsed = urllib.parse.urlsplit(clean_url)
        if parsed.scheme.lower() != 'https':
            raise ValidationError(_('SSRF protection: courier label URL must use HTTPS exclusively.'))
        if parsed.username or parsed.password:
            raise ValidationError(_('SSRF protection: credentials in courier label URL are forbidden.'))
        try:
            port = parsed.port
        except ValueError as exc:
            raise ValidationError(_('SSRF protection: invalid port in courier label URL.')) from exc
        if port not in (None, 443):
            raise ValidationError(_('SSRF protection: non-standard HTTPS port is forbidden on courier label URLs.'))
        host = (parsed.hostname or '').rstrip('.').lower()
        if not host or '..' in host:
            raise ValidationError(_('SSRF protection: missing or malformed host in courier label URL.'))
        try:
            ipaddress.ip_address(host)
            is_ip = True
        except ValueError:
            is_ip = False
        if is_ip or host == 'localhost':
            raise ValidationError(_('SSRF protection: IP literals and localhost are forbidden for courier label URLs.'))
        if not any(host == dom or host.endswith('.' + dom) for dom in _YALIDINE_LABEL_ALLOWED_HOSTS):
            raise ValidationError(_('SSRF protection: courier label host "%s" is not allowlisted.') % host)
        return clean_url

    def _official_label_or_missing(self, label_url, creds, tracking_number=''):
        """Fetch the official label as (pdf_bytes, label_state).

        A failure never undoes the remote booking and never produces a look-alike label: the caller gets
        (b'', 'official_missing') and the shipment shows a visible retry action.
        """
        sentinels = [v for v in (creds or {}).values() if v and isinstance(v, str)]
        try:
            return self._download_official_label_pdf(label_url, creds), 'official_ok'
        except (ValidationError, UserError) as exc:
            _logger.warning(
                'Official courier label unavailable for %s: %s',
                tracking_number,
                sanitize_shipping_text(str(exc), sentinels),
            )
            return b'', 'official_missing'

    def _download_official_label_pdf(self, label_url, creds):
        """Download the official PDF label (HTTPS allowlisted, %PDF- header, <= 10 MB). Raises on any failure."""
        sentinels = [v for v in (creds or {}).values() if v and isinstance(v, str)]
        clean_url = self._validate_official_label_url(label_url)
        req_headers = {'Accept': 'application/pdf,*/*'}
        label_host = (urllib.parse.urlsplit(clean_url).hostname or '').lower()
        if label_host == _YALIDINE_API_HOST and creds and creds.get('api_id') and creds.get('api_token'):
            req_headers['X-API-ID'] = creds['api_id']
            req_headers['X-API-TOKEN'] = creds['api_token']
        req = urllib.request.Request(clean_url, headers=req_headers, method='GET')

        try:
            if urllib.request.urlopen is _ORIG_URLOPEN:
                if odoo.tools.config.get('test_enable'):
                    raise ValidationError(_(
                        'Safety block: Live external label PDF downloads are disabled when test_enable is active.'
                    ))
                opener = urllib.request.build_opener(_AllowlistedRedirectHandler(self._validate_official_label_url))
                resp_ctx = opener.open(req, timeout=12)
            else:
                resp_ctx = urllib.request.urlopen(req, timeout=12)
            with resp_ctx as resp:
                final_url = resp.geturl() if hasattr(resp, 'geturl') else ''
                if final_url:
                    self._validate_official_label_url(final_url)
                raw_pdf = resp.read(MAX_OFFICIAL_LABEL_PDF_BYTES + 1)
        except ValidationError:
            raise
        except (TimeoutError, urllib.error.URLError, OSError) as net_exc:
            raw_reason = getattr(net_exc, 'reason', None) or str(net_exc)
            safe_err = sanitize_shipping_text(str(raw_reason), sentinels)
            raise ValidationError(_('Official courier label download unreachable (%s).') % safe_err) from None

        if not raw_pdf:
            raise ValidationError(_('Official courier label response body was empty.'))
        if len(raw_pdf) > MAX_OFFICIAL_LABEL_PDF_BYTES:
            raise ValidationError(_('Official courier label PDF exceeds the 10 MB safety limit.'))
        if not raw_pdf.startswith(b'%PDF-'):
            raise ValidationError(_('Official courier label response is not a valid PDF (%PDF- header missing).'))
        return bytes(raw_pdf)


class YalidineCourierAdapter(BaseCourierAdapter):
    """P12-02 & INT-01: First-class Yalidine Express Algeria adapter (58 Wilayas, Home & Stop-Desk)."""

    courier_code = 'yalidine'
    courier_label = 'Yalidine Express'
    tracking_prefix = 'YAL'

    def _yalidine_headers(self, creds):
        return {
            'X-API-ID': creds['api_id'],
            'X-API-TOKEN': creds['api_token'],
        }

    def _live_lookup_parcel(self, shipment, idempotency_key, creds):
        base = (self.account.api_base_url or 'https://api.yalidine.app/v1').rstrip('/')
        query = urllib.parse.urlencode({'order_id': idempotency_key})
        res = self._http_json('GET', f'{base}/parcels/?{query}', self._yalidine_headers(creds))
        rows = res.get('data') or []
        if rows and isinstance(rows, list) and rows[0].get('tracking'):
            trk = str(rows[0]['tracking'])
            pdf_bytes, label_state = self._official_label_or_missing(rows[0].get('label'), creds, trk)
            return {
                'found': True,
                'tracking_number': trk,
                'courier_parcel_ref': trk,
                'bordereau_pdf_bytes': pdf_bytes,
                'label_state': label_state,
                'raw_status': rows[0].get('last_status') or 'Recovered',
            }
        return {'found': False}

    def _live_create_parcel(self, shipment, idempotency_key, creds):
        base = (self.account.api_base_url or 'https://api.yalidine.app/v1').rstrip('/')
        payload = [{
            'order_id': idempotency_key,
            'firstname': shipment.recipient_name or 'Client',
            'familyname': '',
            'contact_phone': shipment.recipient_phone or '',
            'address': shipment.street_address or (shipment.commune_id.name if shipment.commune_id else ''),
            'to_commune_name': shipment.commune_id.name if shipment.commune_id else shipment.wilaya_id.name,
            'to_wilaya_name': shipment.wilaya_id.name,
            'product_list': shipment.package_description or shipment.name,
            'price': int(round(float(shipment.cod_expected_dzd or 0.0))) if shipment.is_cod else 0,
            'is_stopdesk': bool(shipment.delivery_type == 'stop_desk'),
            'stopdesk_id': shipment.stop_desk_code or '',
            'has_exchange': False,
        }]
        res = self._http_json('POST', f'{base}/parcels/', self._yalidine_headers(creds), payload=payload)
        entry = res.get(idempotency_key) if isinstance(res, dict) else None
        trk = (entry or {}).get('tracking')
        if not trk:
            raise ValidationError(_('Yalidine API did not return a tracking code for order_id %s.') % idempotency_key)
        pdf_bytes, label_state = self._official_label_or_missing((entry or {}).get('label'), creds, str(trk))
        return {
            'tracking_number': str(trk),
            'courier_parcel_ref': str(trk),
            'bordereau_pdf_bytes': pdf_bytes,
            'label_state': label_state,
            'raw_status': 'En préparation',
        }

    def _live_fetch_tracking(self, shipment, creds):
        base = (self.account.api_base_url or 'https://api.yalidine.app/v1').rstrip('/')
        headers = self._yalidine_headers(creds)
        query = urllib.parse.urlencode({'tracking': shipment.tracking_number})
        res = self._http_json('GET', f'{base}/histories/?{query}', headers)

        parcel_cod_collected = 0.0
        parcel_cod_known = False
        try:
            parcel_res = self._http_json('GET', f'{base}/parcels/?{query}', headers)
            p_rows = parcel_res.get('data') or []
            if isinstance(p_rows, list) and p_rows and isinstance(p_rows[0], dict):
                row = p_rows[0]
                raw_price = row.get('price')
                if raw_price is not None and not isinstance(raw_price, bool):
                    try:
                        parsed_price = float(raw_price)
                    except (TypeError, ValueError):
                        parsed_price = None
                    if parsed_price is not None and math.isfinite(parsed_price):
                        parcel_cod_collected = round(parsed_price, 2)
                        parcel_cod_known = True
        except Exception:
            # Parcel detail lookup must not block tracking checkpoint ingestion
            parcel_cod_collected = 0.0
            parcel_cod_known = False

        events = []
        for idx, item in enumerate(res.get('data') or []):
            raw_st = (item.get('status') or '').lower()
            ev_type = 'in_transit'
            if 'livr' in raw_st and 'non' not in raw_st and 'échou' not in raw_st:
                ev_type = 'delivered'
            elif 'retour' in raw_st:
                ev_type = 'returned'
            elif 'bureau' in raw_st or 'stop' in raw_st or 'centre' in raw_st:
                ev_type = 'at_stop_desk'
            elif 'échou' in raw_st or 'tentative' in raw_st or 'injoignable' in raw_st:
                ev_type = 'undelivered_attempt'
            ev_payload = {
                'event_key': f"YAL-{shipment.tracking_number}-{item.get('date_status') or idx}",
                'event_type': ev_type,
                'status_label': item.get('status') or 'Yalidine Update',
                'wilaya_code': shipment.wilaya_id.code if shipment.wilaya_id else '',
            }
            if ev_type == 'delivered' and parcel_cod_known:
                ev_payload['cod_collected_dzd'] = parcel_cod_collected
            events.append(ev_payload)
        return events


class ZrExpressCourierAdapter(BaseCourierAdapter):
    """P12-03 & INT-01: Modular ZR Express Algeria adapter ready for live credentials."""

    courier_code = 'zr_express'
    courier_label = 'ZR Express'
    tracking_prefix = 'ZRE'

    def _zr_headers(self, creds):
        return {
            'token': creds['api_token'],
            'key': creds['api_id'],
        }

    def _live_create_parcel(self, shipment, idempotency_key, creds):
        base = (self.account.api_base_url or 'https://procolis.com/api_v1').rstrip('/')
        payload = {
            'Colis': [{
                'Tracking': idempotency_key,
                'TypeLivraison': '1' if shipment.delivery_type == 'stop_desk' else '0',
                'Client': shipment.recipient_name or 'Client',
                'MobileA': shipment.recipient_phone or '',
                'Adresse': shipment.street_address or '',
                'IDWilaya': str(shipment.wilaya_id.code_num),
                'Commune': shipment.commune_id.name if shipment.commune_id else shipment.wilaya_id.name,
                'Total': str(round(float(shipment.cod_expected_dzd or 0.0), 2)) if shipment.is_cod else '0',
                'TProduit': shipment.package_description or shipment.name,
            }]
        }
        res = self._http_json('POST', f'{base}/add_colis', self._zr_headers(creds), payload=payload)
        trk = (res.get('Tracking') if isinstance(res, dict) else None) or idempotency_key
        return {
            'tracking_number': str(trk),
            'courier_parcel_ref': str(trk),
            'bordereau_pdf_bytes': b'',
            'label_state': 'official_missing',
            'raw_status': 'Enregistré ZR Express',
        }


class EcomDeliveryCourierAdapter(BaseCourierAdapter):
    """P12-04 & INT-01: Modular Ecom Delivery Algeria adapter ready for live credentials."""

    courier_code = 'ecom_delivery'
    courier_label = 'Ecom Delivery'
    tracking_prefix = 'ECM'

    def _ecom_headers(self, creds):
        return {
            'X-Merchant-Id': creds['api_id'],
            'Authorization': f"Bearer {creds['api_token']}",
        }

    def _live_create_parcel(self, shipment, idempotency_key, creds):
        base = (self.account.api_base_url or 'https://api.ecomdelivery.dz/v1').rstrip('/')
        payload = {
            'external_id': idempotency_key,
            'recipient_name': shipment.recipient_name or 'Client',
            'recipient_phone': shipment.recipient_phone or '',
            'wilaya_code': shipment.wilaya_id.code,
            'commune': shipment.commune_id.name if shipment.commune_id else shipment.wilaya_id.name,
            'delivery_mode': shipment.delivery_type,
            'stop_desk_code': shipment.stop_desk_code or '',
            'cod_amount': round(float(shipment.cod_expected_dzd or 0.0), 2) if shipment.is_cod else 0.0,
        }
        res = self._http_json('POST', f'{base}/shipments', self._ecom_headers(creds), payload=payload)
        trk = (res.get('tracking_number') if isinstance(res, dict) else None) or idempotency_key
        return {
            'tracking_number': str(trk),
            'courier_parcel_ref': str(trk),
            'bordereau_pdf_bytes': b'',
            'label_state': 'official_missing',
            'raw_status': 'Booked Ecom Delivery',
        }


ADAPTER_REGISTRY = {
    'yalidine': YalidineCourierAdapter,
    'zr_express': ZrExpressCourierAdapter,
    'ecom_delivery': EcomDeliveryCourierAdapter,
}


def get_courier_adapter(courier_account):
    """Factory returning modular CourierAdapter instance for the given alter3d.courier.account."""
    cls = ADAPTER_REGISTRY.get(courier_account.courier_code, BaseCourierAdapter)
    return cls(courier_account)
