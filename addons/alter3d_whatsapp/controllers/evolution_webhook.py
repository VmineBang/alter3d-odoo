import json

from odoo import http
from odoo.exceptions import AccessError, ValidationError
from odoo.http import Response, request


class Alter3dEvolutionWebhookController(http.Controller):
    """P13-01 & PH-TD-09: Constant-time HMAC / shared-secret verified Evolution API webhook endpoint."""

    @http.route(
        '/alter3d/whatsapp/webhook/<int:session_id>',
        type='http',
        auth='none',
        methods=['POST'],
        csrf=False,
        save_session=False,
    )
    def receive_evolution_webhook(self, session_id, **kwargs):
        raw_body = request.httprequest.get_data() or b'{}'
        sig_header = (
            request.httprequest.headers.get('X-Evolution-Signature')
            or request.httprequest.headers.get('X-Hub-Signature-256')
            or ''
        )
        secret_header = request.httprequest.headers.get('X-Webhook-Secret') or ''

        Session = request.env['alter3d.whatsapp.session'].sudo()
        session = Session.browse(session_id)
        if (not sig_header.strip() and not secret_header.strip()) or not session.exists() or not session.active:
            return Response(
                json.dumps({'status': 'denied', 'reason': 'invalid_webhook_signature'}),
                status=401,
                content_type='application/json',
            )
        try:
            with request.env.cr.savepoint():
                result = session.process_inbound_webhook(
                    raw_body_bytes=raw_body,
                    signature_header=sig_header,
                    shared_secret_header=secret_header,
                )
            return Response(
                json.dumps({'status': 'ok', 'result': result}),
                status=200,
                content_type='application/json',
            )
        except AccessError:
            return Response(
                json.dumps({'status': 'denied', 'reason': 'invalid_webhook_signature'}),
                status=401,
                content_type='application/json',
            )
        except ValidationError:
            return Response(
                json.dumps({'status': 'rejected', 'reason': 'invalid_payload'}),
                status=400,
                content_type='application/json',
            )
