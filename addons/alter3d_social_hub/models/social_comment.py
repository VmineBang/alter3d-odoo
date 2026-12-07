from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


_COMMENT_GUARD_TOKEN = object()

_COMMENT_GUARDED_FIELDS = frozenset({
    'public_reply_sent',
    'dm_followup_sent',
    'moderated_by',
    'moderated_at',
    'state',
})

_FAQ_KEYWORDS = (
    'prix', 'bchhal', 'chhal', 'tarif', 'wilaya', 'livraison', 'yalidine',
    'bureau', 'stop desk', 'domicile', 'disponible', 'commande', 'price',
)
_SENSITIVE_KEYWORDS = (
    'sur mesure', 'scan', 'moule', 'silicone', 'problème', 'probleme',
    'retard', 'cassé', 'casse', 'remboursement', 'réclamation', 'reclamation',
    'facture', 'b2b', 'devis',
)


class Alter3dSocialComment(models.Model):
    """SOCIAL-01: Hybrid Comment & DM Triage (FAQ Auto-Reply + DM vs 1-Tap Human Approval Queue)."""

    _name = 'alter3d.social.comment'
    _description = 'ALTER3D Social Comment & DM Triage'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'received_at desc, id desc'

    _alter3d_company_excluded_fields = (
        models.BaseModel._alter3d_company_excluded_fields
        if hasattr(models.BaseModel, '_alter3d_company_excluded_fields')
        else frozenset()
    ) | frozenset({
        'company_id',
        'create_uid',
        'write_uid',
        'moderated_by',
        'message_ids',
        'message_follower_ids',
        'message_partner_ids',
        'message_main_attachment_id',
        'activity_ids',
        'website_message_ids',
        'rating_ids',
    })

    name = fields.Char(
        string='Comment Ref',
        required=True,
        copy=False,
        default='New',
        readonly=True,
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    account_id = fields.Many2one(
        'alter3d.social.account',
        string='Social Account',
        required=True,
        index=True,
        check_company=True,
        ondelete='cascade',
    )
    platform = fields.Selection(
        related='account_id.platform',
        store=True,
        readonly=True,
    )
    post_id = fields.Many2one(
        'alter3d.social.post',
        string='Related Post / Reel',
        check_company=True,
        ondelete='set null',
    )
    interaction_channel = fields.Selection(
        selection=[
            ('public_comment', 'Public Comment'),
            ('direct_message', 'Direct Message (DM)'),
        ],
        string='Interaction Type',
        required=True,
        default='public_comment',
    )
    author_handle = fields.Char(string='Author @Handle', required=True)
    comment_text = fields.Text(string='Inbound Comment / Message', required=True)
    received_at = fields.Datetime(string='Received At', required=True, default=fields.Datetime.now)

    classification = fields.Selection(
        selection=[
            ('faq_price_wilaya', 'Standard FAQ (Price / Wilaya / Delivery -> Auto-Reply + DM)'),
            ('custom_or_sensitive', 'Custom Quote, Complaint or Sensitive (-> 1-Tap Human Approval)'),
        ],
        string='SOCIAL-01 Classification',
        required=True,
        default='custom_or_sensitive',
        tracking=True,
    )
    suggested_public_reply = fields.Text(string='Public Reply Draft / Sent')
    suggested_dm_followup = fields.Text(string='Private DM Draft / Sent')

    public_reply_sent = fields.Boolean(string='Public Reply Sent', default=False, readonly=True, copy=False)
    dm_followup_sent = fields.Boolean(string='DM Follow-Up Sent', default=False, readonly=True, copy=False)
    moderated_by = fields.Many2one('res.users', string='Moderated By', readonly=True, copy=False)
    moderated_at = fields.Datetime(string='Moderated At', readonly=True, copy=False)

    state = fields.Selection(
        selection=[
            ('new', 'New Inbound'),
            ('auto_replied', 'Auto-Replied + DM Sent (FAQ)'),
            ('pending_human_approval', 'Pending 1-Tap Human Approval'),
            ('human_approved_sent', 'Approved & Replied'),
            ('ignored', 'Ignored'),
        ],
        string='Triage State',
        required=True,
        default='new',
        readonly=True,
        index=True,
        tracking=True,
    )

    @api.private
    def _write_comment_guarded(self, vals, _token=None):
        if _token is not _COMMENT_GUARD_TOKEN:
            raise AccessError(_('RC-2: Direct mutation of social comment moderation state is forbidden.'))
        return super(Alter3dSocialComment, self.sudo()).write(vals)

    @api.private
    def _assert_comment_moderator(self):
        self.ensure_one()
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if not user or not user.active:
            raise AccessError(_('Active user required for social comment triage.'))
        if self.company_id.id not in user.company_ids.ids or self.company_id.id not in self.env.companies.ids:
            raise AccessError(_('Cross-company social comment moderation is forbidden.'))
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
            or user.has_group('alter3d_security.group_alter3d_sales')
        ):
            raise AccessError(_('SOCIAL-01: Only Owner, Manager, or Sales may triage or reply to social comments.'))
        return True

    @api.model
    def classify_inbound_text(self, text):
        """2-Brain External Safe Classifier: route custom/sensitive comments strictly to human approval."""
        lowered = (text or '').lower()
        if any(kw in lowered for kw in _SENSITIVE_KEYWORDS):
            return 'custom_or_sensitive'
        if any(kw in lowered for kw in _FAQ_KEYWORDS):
            return 'faq_price_wilaya'
        return 'custom_or_sensitive'

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        prepared = []
        for vals in vals_list:
            if not self.env.su and self.env.uid != SUPERUSER_ID:
                if _COMMENT_GUARDED_FIELDS & set(vals):
                    raise AccessError(_('RC-2: Inbound social comments cannot forge moderation/sent flags on create.'))
            v = dict(vals)
            if v.get('account_id') and not v.get('company_id'):
                acc = self.env['alter3d.social.account'].sudo().browse(v['account_id'])
                if acc.exists():
                    v['company_id'] = acc.company_id.id
            if not v.get('name') or v['name'] == 'New':
                v['name'] = seq.next_by_code('alter3d.social.comment') or 'SOC-CMT-NEW'
            if 'classification' not in v and v.get('comment_text'):
                v['classification'] = self.classify_inbound_text(v['comment_text'])
            prepared.append(v)
        return super().create(prepared)

    def write(self, vals):
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            if _COMMENT_GUARDED_FIELDS & set(vals):
                raise AccessError(_('RC-2: Use Triage / 1-Tap Approve actions instead of direct state writes.'))
        return super().write(vals)

    def action_triage_comment(self, auto_classify=False):
        """SOCIAL-01: Auto-reply + DM for standard FAQs; queue custom/sensitive items for 1-tap human approval."""
        for rec in self:
            rec._assert_comment_moderator()
            if rec.state in ('auto_replied', 'human_approved_sent'):
                continue
            cls_val = self.classify_inbound_text(rec.comment_text) if auto_classify else rec.classification
            if cls_val != rec.classification:
                rec.write({'classification': cls_val})

            if cls_val == 'faq_price_wilaya':
                pub_reply = rec.suggested_public_reply or (
                    'Salam ! Merci pour votre message 🙌 Je vous ai envoyé le tarif et la livraison 58 wilayas (Yalidine) en privé (DM).'
                )
                dm_reply = rec.suggested_dm_followup or (
                    'Salam merhba bik chez Alter 3D Print ! Livraison disponible vers les 58 wilayas (À domicile ou Stop-Desk Yalidine). Envoyez votre wilaya pour confirmation immédiate.'
                )
                rec.write({
                    'suggested_public_reply': pub_reply,
                    'suggested_dm_followup': dm_reply,
                })
                rec._write_comment_guarded(
                    {
                        'public_reply_sent': True,
                        'dm_followup_sent': True,
                        'state': 'auto_replied',
                        'moderated_at': fields.Datetime.now(),
                    },
                    _token=_COMMENT_GUARD_TOKEN,
                )
            else:
                draft_reply = rec.suggested_public_reply or (
                    'Salam ! Merci pour votre demande sur mesure. Un ingénieur Alter 3D Print vous répond tout de suite.'
                )
                rec.write({'suggested_public_reply': draft_reply})
                rec._write_comment_guarded(
                    {
                        'public_reply_sent': False,
                        'dm_followup_sent': False,
                        'state': 'pending_human_approval',
                    },
                    _token=_COMMENT_GUARD_TOKEN,
                )
        return True

    def action_approve_and_send_reply(self):
        """SOCIAL-01: 1-Tap Human Approval & Dispatch for custom/sensitive comments & DMs."""
        now_dt = fields.Datetime.now()
        for rec in self:
            rec._assert_comment_moderator()
            if rec.state not in ('new', 'pending_human_approval'):
                raise ValidationError(_('Only New or Pending Human Approval comments can be approved and sent.'))
            if not (rec.suggested_public_reply or rec.suggested_dm_followup):
                raise ValidationError(_('Provide a Public Reply or Private DM message before approving.'))
            rec._write_comment_guarded(
                {
                    'public_reply_sent': bool((rec.suggested_public_reply or '').strip()),
                    'dm_followup_sent': bool((rec.suggested_dm_followup or '').strip()),
                    'moderated_by': self.env.user.id,
                    'moderated_at': now_dt,
                    'state': 'human_approved_sent',
                },
                _token=_COMMENT_GUARD_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='SOCIAL_COMMENT_APPROVED_SENT',
                summary=f'Social comment {rec.name} ({rec.author_handle}) human-approved & replied',
                res_model=rec._name,
                res_id=rec.id,
                details={'platform': rec.platform, 'classification': rec.classification},
            )
        return True

    def action_ignore_comment(self):
        for rec in self:
            rec._assert_comment_moderator()
            rec._write_comment_guarded(
                {
                    'state': 'ignored',
                    'moderated_by': self.env.user.id,
                    'moderated_at': fields.Datetime.now(),
                },
                _token=_COMMENT_GUARD_TOKEN,
            )
        return True
