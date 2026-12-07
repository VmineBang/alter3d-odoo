import base64
from html import escape as html_escape

from markupsafe import Markup
from odoo import Command, SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .bon_livraison import _render_brand_pdf_bytes_for_record

_EMAIL_WIZ_TOKEN = object()


def _build_3d_signature_card_html(full_name, role_title, email_addr, phone_str='', website='alter3dprint.com'):
    """Sleek Cobalt (#166FFF) & Carbon (#111318) 3D-engineering HTML email signature."""
    safe_name = html_escape(full_name or 'Alter 3D Print')
    safe_role = html_escape(role_title or 'Ingénierie & Fabrication Additive 3D')
    safe_email = html_escape(email_addr or 'contact@alter3dprint.com')
    safe_site = html_escape(website or 'alter3dprint.com')
    phone_row = (
        f'<span style="color:#64748B;"> · </span>'
        f'<span style="color:#111318;font-weight:600;">{html_escape(phone_str)}</span>'
        if phone_str
        else ''
    )
    return (
        '<div data-alter3d-sig="3d-cobalt-carbon" '
        'style="margin-top:18px;padding:14px 18px;background:#111318;border-left:4px solid #166FFF;'
        'border-radius:6px;color:#F8FAFC;font-family:\'Geist\',\'Montserrat\',Arial,sans-serif;max-width:520px;">'
        '<table role="presentation" cellpadding="0" cellspacing="0" style="border-collapse:collapse;width:100%;">'
        '<tr>'
        '<td style="padding-right:14px;vertical-align:top;width:42px;">'
        '<div style="width:38px;height:38px;border-radius:6px;background:#166FFF;color:#FFFFFF;'
        'font-weight:800;font-size:13px;line-height:38px;text-align:center;letter-spacing:0.5px;">A3D</div>'
        '</td>'
        '<td style="vertical-align:top;">'
        f'<div style="font-size:14px;font-weight:700;color:#FFFFFF;letter-spacing:0.3px;">{safe_name}</div>'
        f'<div style="font-size:11.5px;font-weight:600;color:#60A5FA;margin-top:2px;">{safe_role}</div>'
        '<div style="font-size:11px;color:#CBD5E1;margin-top:6px;">'
        '<strong>ALTER 3D PRINT</strong> — Impression 3D Industrielle · Prototypage · Outillage Silicone'
        '</div>'
        '<div style="font-size:11px;color:#94A3B8;margin-top:4px;">'
        f'<a href="mailto:{safe_email}" style="color:#93C5FD;text-decoration:none;">{safe_email}</a>'
        f'{phone_row}'
        f'<span style="color:#64748B;"> · </span>'
        f'<a href="https://{safe_site}" style="color:#93C5FD;text-decoration:none;">{safe_site}</a>'
        '</div>'
        '</td>'
        '</tr>'
        '</table>'
        '</div>'
    )


class ResUsersEmailSignature3D(models.Model):
    _inherit = 'res.users'

    alter3d_email_signature_html = fields.Html(
        string='Signature Email 3D (Cobalt / Carbon)',
        sanitize_style=False,
        copy=False,
        help='Signature HTML industrielle Alter 3D Print pré-insérée dans les brouillons emails (modifiable).',
    )

    @property
    def SELF_READABLE_FIELDS(self):
        return super().SELF_READABLE_FIELDS + ['alter3d_email_signature_html']

    @property
    def SELF_WRITEABLE_FIELDS(self):
        return super().SELF_WRITEABLE_FIELDS + ['alter3d_email_signature_html']

    @api.private
    def _default_founder_or_staff_signature_html(self):
        self.ensure_one()
        user_sudo = self.sudo()
        probe = f'{user_sudo.name or ""} {user_sudo.login or ""} {user_sudo.email or ""}'.lower()
        company = user_sudo.company_id or self.env.company
        phone = getattr(company, 'alter3d_contact_phone_1', '') or company.phone or ''
        website = (company.website or 'alter3dprint.com').replace('https://', '').replace('http://', '').strip('/')
        if 'amine' in probe or 'chamil' in probe:
            return _build_3d_signature_card_html(
                full_name='Chamil AMINE',
                role_title='Co-Fondateur · Ingénierie & Fabrication Additive 3D',
                email_addr=user_sudo.email or 'amine@alter3dprint.com',
                phone_str=phone,
                website=website or 'alter3dprint.com',
            )
        if 'chahine' in probe or 'cherouat' in probe:
            return _build_3d_signature_card_html(
                full_name='Cherouat Chahine',
                role_title='Co-Fondateur · Opérations Atelier & Production 3D',
                email_addr=user_sudo.email or 'chahine@alter3dprint.com',
                phone_str=phone,
                website=website or 'alter3dprint.com',
            )
        return _build_3d_signature_card_html(
            full_name=user_sudo.name or 'Équipe Alter 3D Print',
            role_title='Service Commercial & Atelier 3D',
            email_addr=user_sudo.email or getattr(company, 'alter3d_contact_email_1', '') or 'contact@alter3dprint.com',
            phone_str=phone,
            website=website or 'alter3dprint.com',
        )

    @api.private
    def _get_effective_3d_signature_html(self):
        self.ensure_one()
        sig = self.sudo().alter3d_email_signature_html
        if sig and str(sig).strip():
            return str(sig)
        return self._default_founder_or_staff_signature_html()

    def action_reset_3d_email_signature(self):
        for user in self:
            if not self.env.su and user.id != self.env.uid:
                if not self.env.user.has_group('alter3d_security.group_alter3d_owner'):
                    raise AccessError(_('Vous ne pouvez réinitialiser que votre propre signature email.'))
            default_html = user._default_founder_or_staff_signature_html()
            super(ResUsersEmailSignature3D, user.sudo()).write({
                'alter3d_email_signature_html': default_html,
            })
        return True

    @api.model_create_multi
    def create(self, vals_list):
        users = super().create(vals_list)
        for user, vals in zip(users, vals_list):
            if not vals.get('alter3d_email_signature_html'):
                probe = f'{user.name or ""} {user.login or ""}'.lower()
                if any(tok in probe for tok in ('amine', 'chamil', 'chahine', 'cherouat')):
                    super(ResUsersEmailSignature3D, user.sudo()).write({
                        'alter3d_email_signature_html': user._default_founder_or_staff_signature_html(),
                    })
        return users

    @api.model
    def _bootstrap_founder_3d_email_signatures(self):
        """Seed editable Cobalt/Carbon 3D email signatures on founder accounts lacking a custom one."""
        users = self.sudo().search([('share', '=', False)])
        for user in users:
            if user.alter3d_email_signature_html and str(user.alter3d_email_signature_html).strip():
                continue
            probe = f'{user.name or ""} {user.login or ""} {user.email or ""}'.lower()
            if any(tok in probe for tok in ('amine', 'chamil', 'chahine', 'cherouat', 'owner', 'admin')):
                super(ResUsersEmailSignature3D, user).write({
                    'alter3d_email_signature_html': user._default_founder_or_staff_signature_html(),
                })
        return True


class Alter3dDocumentEmailDraftWizard(models.TransientModel):
    """Option 4A: Email Draft Modal pre-attaching Brand SVG PDF + recipient + 3D signature (NEVER auto-sends!)."""

    _name = 'alter3d.document.email.draft.wizard'
    _description = 'Alter 3D Print — Brouillon Email Document (Sans envoi automatique)'
    _inherit = ['alter3d.company.validator.mixin']
    _check_company_auto = True

    company_id = fields.Many2one(
        'res.company',
        string='Société',
        required=True,
        default=lambda self: self.env.company,
    )
    res_model = fields.Selection(
        selection=[
            ('sale.order', 'Devis / Proforma'),
            ('alter3d.bon.livraison', 'Bon de Livraison'),
            ('account.move', 'Facture'),
        ],
        string='Type de document',
        required=True,
    )
    res_id = fields.Integer(string='ID Document', required=True)
    partner_id = fields.Many2one(
        'res.partner',
        string='Client destinataire',
        check_company=True,
    )
    recipient_email = fields.Char(string='Email destinataire')
    subject = fields.Char(string='Objet', required=True)
    body_html = fields.Html(
        string='Message (avec Signature 3D)',
        sanitize_style=False,
    )
    attachment_ids = fields.Many2many(
        'ir.attachment',
        'alter3d_doc_email_draft_att_rel',
        'wizard_id',
        'attachment_id',
        string='Pièces jointes (PDF)',
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Brouillon prêt (Non envoyé)'),
            ('queued', 'Enregistré dans la file email'),
            ('sent', 'Envoyé manuellement'),
        ],
        default='draft',
        readonly=True,
        required=True,
    )
    mail_id = fields.Many2one('mail.mail', string='Email créé', readonly=True)

    @api.model
    @api.private
    def _build_draft_values_for_record(self, record):
        company = record.company_id
        partner = record.partner_id
        pdf_bytes, filename, _xmlid = _render_brand_pdf_bytes_for_record(self.env, record)

        if record._name == 'sale.order':
            is_proforma = getattr(record, 'alter3d_quote_stage', 'devis') == 'proforma'
            doc_label = 'Facture Proforma' if is_proforma else 'Devis'
            doc_ref = record.name or 'Brouillon'
        elif record._name == 'alter3d.bon.livraison':
            doc_label = 'Bon de Livraison'
            doc_ref = record.name or 'BL'
        else:
            doc_label = 'Facture'
            doc_ref = record.name if (record.name and record.name != '/') else 'Brouillon'

        attachment = self.env['ir.attachment'].sudo().create({
            'name': filename,
            'type': 'binary',
            'datas': base64.b64encode(pdf_bytes),
            'mimetype': 'application/pdf',
            'res_model': record._name,
            'res_id': record.id,
            'company_id': company.id,
            'public': False,
        })

        sig_html = self.env.user._get_effective_3d_signature_html()
        client_name = html_escape(partner.name or 'Madame, Monsieur')
        safe_label = html_escape(doc_label)
        safe_ref = html_escape(doc_ref)
        body = Markup(
            f'<div style="font-family:\'Geist\',\'Montserrat\',Arial,sans-serif;font-size:13.5px;color:#111318;">'
            f'<p>Bonjour {client_name},</p>'
            f'<p>Veuillez trouver ci-joint votre <strong>{safe_label} {safe_ref}</strong> '
            f'établi par notre atelier <strong>Alter 3D Print</strong>.</p>'
            f'<p>Nous restons à votre entière disposition pour toute précision technique ou validation.</p>'
            f'<p>Cordialement,</p>'
            f'{sig_html}'
            f'</div>'
        )
        return {
            'company_id': company.id,
            'res_model': record._name,
            'res_id': record.id,
            'partner_id': partner.id if partner else False,
            'recipient_email': partner.email or '',
            'subject': f'{doc_label} {doc_ref} — {company.name}',
            'body_html': body,
            'attachment_ids': [Command.set([attachment.id])],
            'state': 'draft',
        }

    @api.private
    def _write_wiz_internal(self, vals, _token=None):
        if _token is not _EMAIL_WIZ_TOKEN:
            raise AccessError(_('Direct email draft wizard state mutation is forbidden.'))
        return super().write(vals)

    @api.private
    def _assert_record_and_attachments_access(self):
        allowed_models = ('sale.order', 'alter3d.bon.livraison', 'account.move')
        for rec in self:
            if not self.env.su and self.env.uid != SUPERUSER_ID:
                if rec.company_id not in self.env.companies or rec.company_id not in self.env.user.company_ids:
                    raise AccessError(_('Accès refusé à cette société pour le brouillon email.'))
            if rec.res_model not in allowed_models or not rec.res_id:
                raise AccessError(_('Modèle ou document source invalide pour le brouillon email.'))
            target = self.env[rec.res_model].with_company(rec.company_id).browse(rec.res_id)
            if not target.exists():
                raise AccessError(_('Document source introuvable ou inaccessible.'))
            target.check_access('read')
            target.read(['id'])
            target_company = target.sudo().company_id
            if target_company and target_company != rec.company_id:
                raise AccessError(_('Isolation inter-sociétés refusée sur le document source du brouillon email.'))
            for att in rec.attachment_ids:
                att_user = self.env['ir.attachment'].with_company(rec.company_id).browse(att.id)
                att_user.check_access('read')
                att_user.read(['id', 'name'])
                att_su = att.sudo()
                if att_su.company_id and att_su.company_id != rec.company_id:
                    raise AccessError(_('Isolation inter-sociétés refusée sur la pièce jointe email.'))
                if att_su.res_model not in (rec.res_model, rec._name, False):
                    raise AccessError(_(
                        'Pièce jointe refusée : seules les pièces rattachées au document commercial courant sont autorisées.'
                    ))
                if att_su.res_model == rec.res_model and att_su.res_id and att_su.res_id != rec.res_id:
                    raise AccessError(_(
                        'Pièce jointe refusée : la pièce appartient à un autre enregistrement.'
                    ))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not self.env.su and self.env.uid != SUPERUSER_ID:
                if vals.get('mail_id') or vals.get('state', 'draft') != 'draft':
                    raise AccessError(_('Création directe d’un brouillon email déjà mis en file ou envoyé interdite.'))
        records = super().create(vals_list)
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            records._assert_record_and_attachments_access()
        return records

    def write(self, vals):
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            if 'mail_id' in vals or 'state' in vals or 'res_model' in vals or 'res_id' in vals:
                raise AccessError(_('Modification directe des métadonnées système du brouillon email interdite.'))
        res = super().write(vals)
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            self._assert_record_and_attachments_access()
        return res

    @api.model
    @api.private
    def _open_for_record(self, record):
        vals = self._build_draft_values_for_record(record)
        wiz = self.create(vals)
        return {
            'type': 'ir.actions.act_window',
            'name': _('Brouillon Email (Vérification avant envoi)'),
            'res_model': self._name,
            'res_id': wiz.id,
            'view_mode': 'form',
            'target': 'new',
        }

    def action_save_outgoing_draft(self):
        """Save an unscheduled draft mail.mail ('cancel' state) so cron NEVER auto-sends before human click."""
        self.ensure_one()
        self._assert_record_and_attachments_access()
        if not (self.recipient_email or '').strip():
            raise ValidationError(_('Veuillez renseigner une adresse email destinataire valide.'))
        mail_vals = {
            'subject': self.subject,
            'email_to': self.recipient_email.strip(),
            'body_html': self.body_html or '',
            'attachment_ids': [Command.set(self.attachment_ids.ids)],
            'model': self.res_model,
            'res_id': self.res_id,
            'state': 'cancel',
            'auto_delete': False,
        }
        if self.mail_id:
            self.mail_id.sudo().write(mail_vals)
            mail = self.mail_id
        else:
            mail = self.env['mail.mail'].sudo().create(mail_vals)
        self._write_wiz_internal({'state': 'queued', 'mail_id': mail.id}, _token=_EMAIL_WIZ_TOKEN)
        return True

    def action_send_manual_email(self):
        """Explicit user button click to send after reviewing draft."""
        self.ensure_one()
        self._assert_record_and_attachments_access()
        if not self.mail_id:
            self.action_save_outgoing_draft()
        self.mail_id.sudo().write({'state': 'outgoing'})
        self.mail_id.sudo().send()
        self._write_wiz_internal({'state': 'sent'}, _token=_EMAIL_WIZ_TOKEN)
        return {'type': 'ir.actions.act_window_close'}
