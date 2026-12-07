from datetime import timedelta
import logging
import re
import secrets

import odoo
from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from odoo.addons.alter3d_contacts.models.res_partner import (
    transliterate_dz_name_to_french_title,
)
from .whatsapp_session import (
    STOP_KEYWORDS,
    normalize_wa_phone,
    sanitize_whatsapp_text,
)

_logger = logging.getLogger(__name__)

_AR_CHARS_RE = re.compile(r'[\u0600-\u06FF]')

POLITE_ONBOARDING_GREETING_TEMPLATE = (
    "Salam, marhba bikoum chez Alter 3D Print ! Merci de nous avoir contactés. "
    "Afin de préparer votre dossier dans les meilleures conditions avant qu'un ingénieur "
    "de notre équipe ne prenne le relais, veuillez compléter votre fiche client en quelques "
    "secondes (sélection Profil, Wilaya 01–58 et Commune) : {url}"
)

POLITE_ONBOARDING_CONFIRMATION_TEMPLATE = (
    "Baraka Allahou fikoum {name} ! Votre fiche client est bien enregistrée chez Alter 3D Print "
    "({wilaya}, {commune}). Un ingénieur de notre équipe prend le relais pour traiter votre demande."
)


class Alter3dWhatsappOnboarding(models.Model):
    """WA-ONBOARDING-BOT-01: Polite Algerian-French tap-to-select customer onboarding sheet."""

    _name = 'alter3d.whatsapp.onboarding'
    _description = 'ALTER3D WhatsApp Client Auto-Onboarding'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'id desc'

    name = fields.Char(
        string='Référence',
        required=True,
        default='New',
        readonly=True,
        copy=False,
    )
    token = fields.Char(
        string='Jeton sécurisé',
        required=True,
        index=True,
        readonly=True,
        copy=False,
        default=lambda self: secrets.token_urlsafe(32),
        groups='alter3d_security.group_alter3d_owner,alter3d_security.group_alter3d_manager',
    )
    company_id = fields.Many2one(
        'res.company',
        string='Société',
        required=True,
        index=True,
        ondelete='cascade',
        default=lambda self: self.env.company,
    )
    session_id = fields.Many2one(
        'alter3d.whatsapp.session',
        string='Ligne WhatsApp',
        required=True,
        check_company=True,
        index=True,
        ondelete='cascade',
    )
    recipient_phone = fields.Char(
        string='Téléphone / Clé fil',
        index=True,
        tracking=False,
        copy=False,
    )
    normalized_phone = fields.Char(
        string='Téléphone normalisé',
        index=True,
        tracking=False,
        copy=False,
    )
    lid_id = fields.Char(
        string='WhatsApp LID',
        index=True,
        copy=False,
    )
    remote_jid = fields.Char(
        string='Remote JID',
        index=True,
        copy=False,
    )
    current_step = fields.Integer(
        string='Étape',
        default=1,
    )
    raw_name_input = fields.Char(
        string='Nom saisi (origine)',
        copy=False,
    )
    french_name_title = fields.Char(
        string='Nom & Prénom (Français)',
        copy=False,
    )
    client_profile = fields.Selection(
        selection=[
            ('private', 'Particulier'),
            ('company', 'Société / Entreprise'),
            ('online_shop', 'Boutique en ligne'),
        ],
        string='Profil client',
        default='private',
        required=True,
    )
    organization_name = fields.Char(
        string='Raison sociale / Boutique',
        copy=False,
    )
    wilaya_id = fields.Many2one(
        'alter3d.dz.wilaya',
        string='Wilaya',
        ondelete='restrict',
    )
    commune_id = fields.Many2one(
        'alter3d.dz.commune',
        string='Commune (Baladiya)',
        ondelete='restrict',
    )
    street_address = fields.Char(
        string='Adresse / Quartier',
        copy=False,
    )
    state = fields.Selection(
        selection=[
            ('invited', 'Lien envoyé'),
            ('in_progress', 'En cours'),
            ('validated', 'Fiche validée'),
            ('paused_by_human', "Repris par l'équipe"),
            ('expired', 'Expiré'),
        ],
        string='Statut',
        default='invited',
        required=True,
        index=True,
        tracking=True,
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Client lié',
        check_company=True,
        index=True,
        ondelete='set null',
    )
    greeting_message_id = fields.Many2one(
        'alter3d.whatsapp.message',
        string="Message d'accueil",
        ondelete='set null',
    )
    confirmation_message_id = fields.Many2one(
        'alter3d.whatsapp.message',
        string='Message de confirmation',
        ondelete='set null',
    )
    expires_at = fields.Datetime(
        string='Expire le',
        required=True,
        default=lambda self: fields.Datetime.now() + timedelta(days=7),
    )
    validated_at = fields.Datetime(
        string='Validé le',
        readonly=True,
        copy=False,
    )
    rate_window_start = fields.Datetime(string='Début fenêtre POST', readonly=True, copy=False)
    post_attempt_count = fields.Integer(string='POST dans la fenêtre', readonly=True, copy=False, default=0)
    total_post_count = fields.Integer(string='POST au total', readonly=True, copy=False, default=0)

    _token_uniq = models.Constraint(
        'unique(token)',
        'Each WhatsApp onboarding token must be globally unique.',
    )

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = seq.next_by_code('alter3d.whatsapp.onboarding') or f"WAO-{secrets.token_hex(3).upper()}"
            if not vals.get('token'):
                vals['token'] = secrets.token_urlsafe(32)
            if vals.get('recipient_phone') and not vals.get('normalized_phone'):
                norm = normalize_wa_phone(str(vals['recipient_phone']))
                if norm:
                    vals['normalized_phone'] = norm
        return super().create(vals_list)

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None, *, active_test=True, bypass_access=False):
        if not bypass_access and not self.env.su:
            Sess = self.env['alter3d.whatsapp.session']
            if not Sess._is_primary_owner_user(None, user=self.env.user):
                domain = [('session_id.visibility_mode', '!=', 'private_primary_owner')] + list(domain or [])
        return super()._search(
            domain, offset=offset, limit=limit, order=order, active_test=active_test, bypass_access=bypass_access
        )

    def _check_access(self, operation):
        """SEC-H1: Line 1 privacy also applies to ir.binary / ir.attachment paths that never call _search or read."""
        res = super()._check_access(operation)
        return self.env['alter3d.whatsapp.session']._wa_private_line_access(self, res)

    _POST_WINDOW_SEC = 60
    _POST_MAX_PER_WINDOW = 20
    _POST_MAX_LIFETIME = 60
    _POST_QUOTA_OK = 'ok'
    _POST_QUOTA_WINDOW_LIMIT = 'window_limit'
    _POST_QUOTA_LIFETIME_LIMIT = 'lifetime_limit'

    @api.private
    def _consume_post_quota(self, count_lifetime=False):
        """Spend one POST slot in PostgreSQL so every worker enforces the same limit.

        Every route obeys the per-minute ceiling. Only the final submit passes
        ``count_lifetime=True``: it alone spends and checks the lifetime ceiling, so the
        typing helper cannot lock a sheet. A refused call changes no counter.

        :return: ``'ok'``, ``'window_limit'`` (retry in a minute) or ``'lifetime_limit'`` (sheet locked).
        """
        self.ensure_one()
        now = fields.Datetime.now()
        self.env.cr.execute(
            """
            UPDATE alter3d_whatsapp_onboarding
               SET post_attempt_count = CASE
                       WHEN rate_window_start IS NULL OR rate_window_start < %(cutoff)s THEN 1
                       ELSE COALESCE(post_attempt_count, 0) + 1
                   END,
                   rate_window_start = CASE
                       WHEN rate_window_start IS NULL OR rate_window_start < %(cutoff)s THEN %(now)s
                       ELSE rate_window_start
                   END,
                   total_post_count = COALESCE(total_post_count, 0) + %(life_step)s
             WHERE id = %(rid)s
               AND (
                   rate_window_start IS NULL
                   OR rate_window_start < %(cutoff)s
                   OR COALESCE(post_attempt_count, 0) < %(max_win)s
               )
               AND (NOT %(count_life)s OR COALESCE(total_post_count, 0) < %(max_life)s)
         RETURNING id
            """,
            {
                'cutoff': now - timedelta(seconds=self._POST_WINDOW_SEC),
                'now': now,
                'rid': self.id,
                'max_win': self._POST_MAX_PER_WINDOW,
                'max_life': self._POST_MAX_LIFETIME,
                'count_life': bool(count_lifetime),
                'life_step': 1 if count_lifetime else 0,
            },
        )
        consumed = bool(self.env.cr.fetchone())
        self.invalidate_recordset(['rate_window_start', 'post_attempt_count', 'total_post_count'])
        if consumed:
            return self._POST_QUOTA_OK
        if count_lifetime and self.sudo().total_post_count >= self._POST_MAX_LIFETIME:
            return self._POST_QUOTA_LIFETIME_LIMIT
        return self._POST_QUOTA_WINDOW_LIMIT

    @api.model
    @api.private
    def _resolve_public_base_url(self):
        raw_base = (self.env['ir.config_parameter'].sudo().get_param('web.base.url') or '').strip().rstrip('/')
        if not raw_base or not raw_base.startswith(('https://', 'http://')):
            raw_base = 'https://erp.alter3dprint.com'
        return raw_base

    def _build_sheet_url(self):
        self.ensure_one()
        return f'{self._resolve_public_base_url()}/bienvenue/{self.sudo().token}'

    @api.model
    @api.private
    def _send_onboarding_text_message(self, session, recipient_phone_val, norm_phone, remote_jid, body_text, idem_key, partner_id=False, display_name=False):
        """Record polite transactional onboarding message and dispatch via Evolution when live."""
        Message = self.env['alter3d.whatsapp.message'].sudo()
        existing = Message.search([
            ('company_id', '=', session.company_id.id),
            ('idempotency_key', '=', idem_key),
        ], limit=1)
        if existing:
            return existing

        provider_msg_id = f'EVO-ONB-SIM-{secrets.token_hex(6).upper()}'
        if (
            not odoo.tools.config.get('test_enable')
            and session.transport_mode == 'live'
            and session.sudo().live_authorized
        ):
            api_key, secrets_map = session._resolve_evolution_api_key()
            target_dest = ''
            if norm_phone:
                target_dest = ('213' + norm_phone[1:]) if (norm_phone.startswith('0') and len(norm_phone) == 10) else re.sub(r'\D', '', norm_phone)
            elif remote_jid:
                target_dest = remote_jid
            if api_key and target_dest:
                sentinels = (api_key, secrets_map.get('webhook_secret') or '', target_dest)
                try:
                    resp = session._evolution_http_json(
                        'POST',
                        f'/message/sendText/{session.instance_name}',
                        payload={
                            'number': target_dest,
                            'text': body_text,
                            'delay': 1200,
                        },
                        api_key=api_key,
                        extra_sentinels=sentinels,
                        timeout=15,
                    )
                    resp_key = resp.get('key') if isinstance(resp, dict) and isinstance(resp.get('key'), dict) else {}
                    live_id = str(resp_key.get('id') or (resp.get('id') if isinstance(resp, dict) else '') or '').strip()
                    if live_id:
                        provider_msg_id = live_id
                except Exception as exc:
                    _logger.warning(
                        'WhatsApp onboarding live send deferred on session %s: %s',
                        session.id,
                        sanitize_whatsapp_text(str(exc), extra_sentinels=sentinels),
                    )

        vals = {
            'company_id': session.company_id.id,
            'session_id': session.id,
            'partner_id': partner_id or False,
            'direction': 'outbound',
            'message_category': 'transactional',
            'template_family': 'order_ready',
            'recipient_phone': recipient_phone_val,
            'sender_display_name': display_name or False,
            'rendered_body': body_text,
            'idempotency_key': idem_key,
            'provider_message_id': provider_msg_id,
            'inbound_link_state': 'linked' if partner_id else 'unlinked',
            'is_read_in_erp': True,
            'is_synthetic': session.transport_mode != 'live',
            'state': 'sent',
            'sent_at': fields.Datetime.now(),
            'attachment_kind': 'none',
        }
        return Message._create_inbound_message_internal(vals)

    @api.model
    @api.private
    def _pause_by_human_for_thread(
        self,
        company_id,
        norm_phone='',
        lid_id='',
        remote_jid='',
        recipient_phone='',
        partner_id=0,
        **_kwargs,
    ):
        """Auto-pause active onboarding the instant Amine/Chahine or staff sends a manual message."""
        cid = int(company_id or 0)
        if not cid:
            return 0
        ph = normalize_wa_phone(norm_phone or recipient_phone or '')
        lid = str(lid_id or '').split('@')[0].split(':')[0].strip()
        if not lid and str(recipient_phone or '').lower().startswith('lid:'):
            lid = str(recipient_phone).split(':', 1)[1].split('@')[0].split(':')[0].strip()
        rjid = str(remote_jid or '').strip().lower()
        pid = int(partner_id or 0)

        clauses = []
        if ph:
            clauses.append(('normalized_phone', '=', ph))
            clauses.append(('recipient_phone', '=', ph))
        if lid:
            clauses.append(('lid_id', '=', lid))
            clauses.append(('recipient_phone', '=', f'lid:{lid}'))
        if rjid:
            clauses.append(('remote_jid', '=', rjid))
        if pid > 0:
            clauses.append(('partner_id', '=', pid))
        if not clauses:
            return 0

        or_ops = ['|'] * (len(clauses) - 1) + clauses
        dom = [
            ('company_id', '=', cid),
            ('state', 'in', ('invited', 'in_progress')),
        ] + or_ops
        open_rows = self.sudo().search(dom)
        if open_rows:
            open_rows.write({'state': 'paused_by_human'})
        return len(open_rows)

    @api.model
    @api.private
    def _maybe_trigger_for_first_inbound(
        self,
        session,
        recipient_phone_val='',
        norm_phone='',
        lid_id='',
        remote_jid='',
        push_name='',
    ):
        """Send polite tap-to-select onboarding link once on first inbound message from an unlinked contact."""
        if not session or not session.auto_onboarding_enabled:
            return self.sudo().browse()

        cid = session.company_id.id
        ph = normalize_wa_phone(norm_phone or '')
        clean_lid = str(lid_id or '').split('@')[0].split(':')[0].strip()
        clean_jid = str(remote_jid or '').strip().lower()
        rec_ph = (recipient_phone_val or ph or (f'lid:{clean_lid}' if clean_lid else '')).strip()
        if not rec_ph or rec_ph == '0000000000':
            return self.sudo().browse()

        if self.env['alter3d.whatsapp.suppression'].sudo()._is_suppressed(cid, norm_phone=ph, lid_id=clean_lid):
            return self.sudo().browse()

        # Check prior onboarding records for this contact in this company
        clauses = [('recipient_phone', '=', rec_ph)]
        if ph:
            clauses.append(('normalized_phone', '=', ph))
        if clean_lid:
            clauses.append(('lid_id', '=', clean_lid))
        if clean_jid:
            clauses.append(('remote_jid', '=', clean_jid))
        or_dom = ['|'] * (len(clauses) - 1) + clauses
        existing_onb = self.sudo().search([('company_id', '=', cid)] + or_dom, limit=1)
        if existing_onb:
            return self.sudo().browse()

        # Check if a human already sent a manual outbound reply on this thread
        Message = self.env['alter3d.whatsapp.message'].sudo()
        msg_clauses = [('recipient_phone', '=', rec_ph)]
        if ph and ph != rec_ph:
            msg_clauses.append(('recipient_phone', '=', ph))
        if clean_lid and f'lid:{clean_lid}' != rec_ph:
            msg_clauses.append(('recipient_phone', '=', f'lid:{clean_lid}'))
        msg_or_dom = ['|'] * (len(msg_clauses) - 1) + msg_clauses
        prior_human_out = Message.search_count([
            ('company_id', '=', cid),
            ('direction', '=', 'outbound'),
            '!', ('idempotency_key', '=like', 'ONBOARD-%'),
        ] + msg_or_dom)
        if prior_human_out:
            return self.sudo().browse()

        initial_raw = push_name if (push_name and not re.fullmatch(r'[+\d\s().-]+', push_name)) else ''
        initial_fr = transliterate_dz_name_to_french_title(initial_raw) if initial_raw else ''

        with self.env.cr.savepoint():
            onb = self.sudo().create([{
                'company_id': cid,
                'session_id': session.id,
                'recipient_phone': rec_ph,
                'normalized_phone': ph or False,
                'lid_id': clean_lid or False,
                'remote_jid': clean_jid or False,
                'raw_name_input': initial_raw or False,
                'french_name_title': initial_fr or False,
                'state': 'invited',
                'current_step': 1,
                'expires_at': fields.Datetime.now() + timedelta(days=7),
            }])[0]
            sheet_url = onb._build_sheet_url()
            greeting_body = POLITE_ONBOARDING_GREETING_TEMPLATE.format(url=sheet_url)
            greet_msg = self._send_onboarding_text_message(
                session=session,
                recipient_phone_val=rec_ph,
                norm_phone=ph,
                remote_jid=clean_jid,
                body_text=greeting_body,
                idem_key=f'ONBOARD-INVITE-{cid}-{onb.id}',
                partner_id=False,
                display_name=push_name or False,
            )
            onb.write({'greeting_message_id': greet_msg.id})
        return onb

    @api.private
    def _complete_onboarding_submission(
        self,
        raw_name_input,
        french_name_override='',
        client_profile='private',
        organization_name='',
        wilaya_id=0,
        commune_id=0,
        street_address='',
    ):
        """Validate tap-to-select wizard answers, create/link res.partner, heal thread, and confirm politely."""
        self.ensure_one()
        onb = self.sudo()
        now_dt = fields.Datetime.now()
        if onb.state == 'validated' and onb.partner_id:
            return {
                'ok': True,
                'already_validated': True,
                'partner_id': onb.partner_id.id,
                'name': onb.partner_id.name,
                'wilaya_name': onb.wilaya_id.name if onb.wilaya_id else '',
                'commune_name': onb.commune_id.name if onb.commune_id else '',
                'message': onb.confirmation_message_id.rendered_body if onb.confirmation_message_id else '',
            }
        if onb.state == 'expired' or (onb.expires_at and onb.expires_at < now_dt):
            if onb.state != 'expired':
                onb.write({'state': 'expired'})
            raise ValidationError(_('Ce lien de fiche client a expiré. Envoyez un message sur WhatsApp pour recevoir un nouveau lien.'))

        clean_raw_name = re.sub(r'\s+', ' ', str(raw_name_input or '').strip())[:120]
        clean_fr_override = re.sub(r'\s+', ' ', str(french_name_override or '').strip())[:120]
        final_fr_name = transliterate_dz_name_to_french_title(clean_fr_override or clean_raw_name)
        if not final_fr_name or len(final_fr_name) < 2:
            raise ValidationError(_('Veuillez indiquer votre Nom et Prénom.'))

        profile = str(client_profile or 'private').strip()
        if profile not in ('private', 'company', 'online_shop'):
            raise ValidationError(_('Veuillez sélectionner un profil client valide.'))

        clean_org = re.sub(r'\s+', ' ', str(organization_name or '').strip())[:140]
        if clean_org:
            clean_org = transliterate_dz_name_to_french_title(clean_org)

        Wilaya = self.env['alter3d.dz.wilaya'].sudo()
        Commune = self.env['alter3d.dz.commune'].sudo()
        wilaya = Wilaya.browse(int(wilaya_id or 0))
        if not wilaya.exists():
            raise ValidationError(_('Veuillez sélectionner votre Wilaya (01 à 58).'))
        commune = Commune.browse(int(commune_id or 0))
        if not commune.exists() or commune.wilaya_id.id != wilaya.id:
            raise ValidationError(_('Veuillez sélectionner une Commune appartenant à la Wilaya choisie.'))

        clean_street = re.sub(r'\s+', ' ', str(street_address or '').strip())[:180]
        has_arabic_name = bool(_AR_CHARS_RE.search(clean_raw_name))
        cid = onb.company_id.id
        sess = onb.session_id.sudo()
        norm_ph = normalize_wa_phone(onb.normalized_phone or onb.recipient_phone or '')
        lid_val = (onb.lid_id or '').strip()

        is_stop_suppressed = self.env['alter3d.whatsapp.suppression'].sudo()._is_suppressed(
            cid, norm_phone=norm_ph, lid_id=lid_val
        )

        Partner = self.env['res.partner'].sudo()
        matched_partner = Partner.browse()
        if norm_ph:
            matched_partner = Partner.search([
                ('company_id', '=', cid),
                ('alter3d_partner_role', '=', 'customer'),
                '|',
                ('alter3d_phone_normalized', '=', norm_ph),
                ('alter3d_wa_phone_normalized', '=', norm_ph),
            ], order='id asc', limit=1)
        if not matched_partner and lid_val:
            matched_partner = Partner.search([
                ('company_id', '=', cid),
                ('alter3d_partner_role', '=', 'customer'),
                ('alter3d_wa_lid', '=', lid_val),
            ], order='id asc', limit=1)

        dz_country = self.env.ref('base.dz', raise_if_not_found=False)

        with self.env.cr.savepoint():
            if matched_partner:
                upd_p = {
                    'name': final_fr_name,
                    'alter3d_client_profile': profile,
                    'city': commune.name,
                    'alter3d_wa_link_state': 'linked',
                }
                if clean_street:
                    upd_p['street'] = clean_street
                if clean_org:
                    upd_p['street2'] = clean_org
                if has_arabic_name:
                    upd_p['alter3d_name_ar'] = clean_raw_name
                if norm_ph and not matched_partner.phone:
                    upd_p['phone'] = norm_ph
                if norm_ph and not matched_partner.alter3d_wa_phone:
                    upd_p['alter3d_wa_phone'] = norm_ph
                if lid_val and not matched_partner.alter3d_wa_lid:
                    upd_p['alter3d_wa_lid'] = lid_val
                if not matched_partner.alter3d_first_source:
                    upd_p['alter3d_first_source'] = 'whatsapp'
                if (
                    not is_stop_suppressed
                    and not matched_partner.alter3d_wa_opt_out
                    and matched_partner.alter3d_wa_transactional_consent != 'refused'
                ):
                    upd_p['alter3d_wa_transactional_consent'] = 'granted'
                if dz_country and not matched_partner.country_id:
                    upd_p['country_id'] = dz_country.id
                if 'alter3d_wilaya_id' in Partner._fields:
                    upd_p['alter3d_wilaya_id'] = wilaya.id
                if 'alter3d_commune_id' in Partner._fields:
                    upd_p['alter3d_commune_id'] = commune.id
                super(type(matched_partner), matched_partner).write(upd_p)
                partner = matched_partner
            else:
                create_p = {
                    'company_id': cid,
                    'alter3d_partner_role': 'customer',
                    'customer_rank': 1,
                    'supplier_rank': 0,
                    'name': final_fr_name,
                    'alter3d_name_ar': clean_raw_name if has_arabic_name else False,
                    'alter3d_client_profile': profile,
                    'street': clean_street or False,
                    'street2': clean_org or False,
                    'city': commune.name,
                    'phone': norm_ph or False,
                    'alter3d_wa_phone': norm_ph or False,
                    'alter3d_wa_lid': lid_val or False,
                    'alter3d_first_source': 'whatsapp',
                    'alter3d_wa_link_state': 'linked',
                    'alter3d_wa_transactional_consent': 'refused' if is_stop_suppressed else 'granted',
                    'alter3d_wa_opt_out': bool(is_stop_suppressed),
                    'is_company': profile == 'company' and bool(clean_org),
                }
                if dz_country:
                    create_p['country_id'] = dz_country.id
                if 'alter3d_wilaya_id' in Partner._fields:
                    create_p['alter3d_wilaya_id'] = wilaya.id
                if 'alter3d_commune_id' in Partner._fields:
                    create_p['alter3d_commune_id'] = commune.id
                partner = Partner.create([create_p])[0]

            # Heal all messages in this thread
            from .whatsapp_template_message import _WA_MSG_TOKEN
            Message = self.env['alter3d.whatsapp.message'].sudo()
            thread_keys = {k for k in (onb.recipient_phone, norm_ph, f'lid:{lid_val}' if lid_val else '') if k}
            if thread_keys:
                thread_msgs = Message.search([
                    ('company_id', '=', cid),
                    ('recipient_phone', 'in', list(thread_keys)),
                ])
                heal_vals = {
                    'partner_id': partner.id,
                    'sender_display_name': final_fr_name,
                    'inbound_link_state': 'linked',
                }
                if norm_ph:
                    heal_vals['recipient_phone'] = norm_ph
                for tm in thread_msgs:
                    tm._write_msg_guarded(heal_vals, _token=_WA_MSG_TOKEN)

            # Update cached WhatsApp contact name if present
            if 'alter3d.whatsapp.contact' in self.env:
                Contact = self.env['alter3d.whatsapp.contact'].sudo()
                ct_clauses = []
                if norm_ph:
                    ct_clauses.append(('normalized_phone', '=', norm_ph))
                if lid_val:
                    ct_clauses.append(('lid_id', '=', lid_val))
                if onb.remote_jid:
                    ct_clauses.append(('remote_jid', '=', onb.remote_jid))
                if ct_clauses:
                    ct_or = ['|'] * (len(ct_clauses) - 1) + ct_clauses
                    ct_recs = Contact.search([('company_id', '=', cid)] + ct_or)
                    if ct_recs:
                        super(type(ct_recs), ct_recs).write({'push_name': final_fr_name})

            wilaya_label = f'{wilaya.code} - {wilaya.name}' if getattr(wilaya, 'code', False) else wilaya.name
            confirm_body = POLITE_ONBOARDING_CONFIRMATION_TEMPLATE.format(
                name=final_fr_name,
                wilaya=wilaya_label,
                commune=commune.name,
            )
            confirm_msg = self._send_onboarding_text_message(
                session=sess,
                recipient_phone_val=norm_ph or onb.recipient_phone,
                norm_phone=norm_ph,
                remote_jid=onb.remote_jid or '',
                body_text=confirm_body,
                idem_key=f'ONBOARD-CONFIRM-{cid}-{onb.id}',
                partner_id=partner.id,
                display_name=final_fr_name,
            )
            onb.write({
                'raw_name_input': clean_raw_name,
                'french_name_title': final_fr_name,
                'client_profile': profile,
                'organization_name': clean_org or False,
                'wilaya_id': wilaya.id,
                'commune_id': commune.id,
                'street_address': clean_street or False,
                'partner_id': partner.id,
                'confirmation_message_id': confirm_msg.id,
                'current_step': 4,
                'state': 'validated',
                'validated_at': now_dt,
            })

            self.env['alter3d.audit.log'].sudo().log_event(
                company=onb.company_id,
                event_code='WA_ONBOARDING_VALIDATED',
                summary=f'Fiche client WhatsApp validée ({partner.name})',
                res_model='res.partner',
                res_id=partner.id,
                details={
                    'onboarding_id': onb.id,
                    'partner_id': partner.id,
                    'client_profile': profile,
                    'wilaya_code': wilaya.code or '',
                    'commune_id': commune.id,
                },
            )
            sess._notify_wa_bus_update()

        return {
            'ok': True,
            'already_validated': False,
            'partner_id': partner.id,
            'name': partner.name,
            'wilaya_name': wilaya_label,
            'commune_name': commune.name,
            'message': confirm_body,
        }

    @api.model
    def rpc_get_wa_onboarding_funnel_stats(self, period='30d'):
        """Return Today / 7d / 30d WhatsApp onboarding -> quote -> confirmed sale funnel stats."""
        cid = self.env.company.id
        self.env['alter3d.whatsapp.message']._assert_wa_action_caller(
            cid,
            (
                'alter3d_security.group_alter3d_owner',
                'alter3d_security.group_alter3d_manager',
                'alter3d_security.group_alter3d_sales',
                'alter3d_security.group_alter3d_shipping',
                'alter3d_security.group_alter3d_finance',
                'alter3d_security.group_alter3d_reporting',
            ),
        )
        Session = self.env['alter3d.whatsapp.session']
        visible_sids = Session._visible_session_ids_for_user(cid, user=self.env.user)
        is_primary = Session._is_primary_owner_user(cid, user=self.env.user)

        now_dt = fields.Datetime.now()
        today_start = now_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        window_starts = {
            'today': today_start,
            '7d': now_dt - timedelta(days=7),
            '30d': now_dt - timedelta(days=30),
        }
        req_key = str(period or '30d').strip().lower()
        if req_key in ('1d', 'day'):
            req_key = 'today'
        if req_key not in window_starts:
            req_key = '30d'

        base_dom = [('company_id', '=', cid)]
        if not is_primary:
            base_dom.append(('session_id', 'in', visible_sids or [0]))

        SaleOrder = self.env['sale.order'].sudo() if 'sale.order' in self.env else None

        def _compute_window(since_dt):
            rows = self.sudo().search(base_dom + [('create_date', '>=', since_dt)])
            new_leads = len(rows)
            validated_rows = rows.filtered(lambda r: r.state == 'validated')
            validated_count = len(validated_rows)
            validation_pct = round((validated_count / float(new_leads)) * 100.0, 1) if new_leads else 0.0

            partner_ids = list(set(validated_rows.mapped('partner_id').ids))
            quotes_count = 0
            confirmed_sales_count = 0
            converted_partners = set()
            if SaleOrder is not None and partner_ids:
                orders = SaleOrder.search([
                    ('company_id', '=', cid),
                    ('partner_id', 'in', partner_ids),
                    ('state', '!=', 'cancel'),
                ])
                quotes_count = len(orders)
                confirmed_orders = orders.filtered(lambda o: o.state in ('sale', 'done'))
                confirmed_sales_count = len(confirmed_orders)
                converted_partners = set(confirmed_orders.mapped('partner_id').ids)

            conversion_pct = (
                round((len(converted_partners) / float(validated_count)) * 100.0, 1)
                if validated_count
                else 0.0
            )

            profile_counts = {'private': 0, 'company': 0, 'online_shop': 0}
            wilaya_tally = {}
            for r in validated_rows:
                prof = r.client_profile or 'private'
                profile_counts[prof] = profile_counts.get(prof, 0) + 1
                if r.wilaya_id:
                    wid = r.wilaya_id.id
                    entry = wilaya_tally.setdefault(wid, {
                        'wilaya_id': wid,
                        'code': r.wilaya_id.code or '',
                        'name': r.wilaya_id.name or '',
                        'count': 0,
                    })
                    entry['count'] += 1

            top_wilayas = sorted(
                wilaya_tally.values(),
                key=lambda item: (-item['count'], item['code']),
            )[:5]

            return {
                'new_leads': new_leads,
                'validated_count': validated_count,
                'validation_pct': validation_pct,
                'quotes_count': quotes_count,
                'confirmed_sales_count': confirmed_sales_count,
                'conversion_pct': conversion_pct,
                'profile_counts': profile_counts,
                'top_wilayas': top_wilayas,
            }

        periods_map = {
            k: _compute_window(dt_start)
            for k, dt_start in window_starts.items()
        }
        selected = dict(periods_map[req_key])
        selected['period'] = req_key
        selected['periods'] = periods_map
        return selected
