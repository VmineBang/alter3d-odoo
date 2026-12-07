from odoo import Command, SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


_POST_GUARD_TOKEN = object()

_POST_GUARDED_FIELDS = frozenset({
    'is_calendar_approved',
    'approved_by',
    'approved_at',
    'published_by',
    'published_at',
    'external_post_ref',
    'state',
})


class Alter3dSocialPost(models.Model):
    """SOCIAL-01: Hybrid Social Media Post & Reel Publishing Workflow."""

    _name = 'alter3d.social.post'
    _description = 'ALTER3D Hybrid Social Post & Reel'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
        'mail.activity.mixin',
    ]
    _check_company_auto = True
    _order = 'scheduled_at desc, id desc'

    _alter3d_company_excluded_fields = (
        models.BaseModel._alter3d_company_excluded_fields
        if hasattr(models.BaseModel, '_alter3d_company_excluded_fields')
        else frozenset()
    ) | frozenset({
        'company_id',
        'create_uid',
        'write_uid',
        'approved_by',
        'published_by',
        'message_ids',
        'message_follower_ids',
        'message_partner_ids',
        'message_main_attachment_id',
        'activity_ids',
        'website_message_ids',
        'rating_ids',
    })

    name = fields.Char(string='Post Title / Hook', required=True, tracking=True)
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
        ondelete='restrict',
    )
    platform = fields.Selection(
        related='account_id.platform',
        store=True,
        readonly=True,
    )
    content_format = fields.Selection(
        selection=[
            ('reel_short', 'Reel / TikTok / Short Video'),
            ('carousel', 'Multi-Photo Carousel'),
            ('single_image', 'Single Studio Photo'),
            ('story', '24h Story'),
        ],
        string='Content Format',
        required=True,
        default='reel_short',
        tracking=True,
    )
    caption_body = fields.Text(string='Caption (FR / Darja / EN)', required=True)
    hashtags = fields.Char(string='Hashtags', default='#Alter3DPrint #Impression3D #Algerie')

    product_tmpl_id = fields.Many2one(
        'product.template',
        string='Featured Product',
        check_company=True,
        ondelete='set null',
    )
    product_media_ids = fields.Many2many(
        'alter3d.product.media',
        'alter3d_social_post_media_rel',
        'post_id',
        'media_id',
        string='Attached Product Gallery Media',
        check_company=True,
        domain="[('product_tmpl_id', '=', product_tmpl_id)]",
    )

    publish_mode = fields.Selection(
        selection=[
            ('manual_approve_now', 'Approve & Publish Immediately'),
            ('approved_calendar_auto', 'Approved Calendar Auto-Publish'),
        ],
        string='Publishing Mode (SOCIAL-01)',
        required=True,
        default='manual_approve_now',
        tracking=True,
    )
    scheduled_at = fields.Datetime(string='Scheduled Publish Time', tracking=True)

    is_calendar_approved = fields.Boolean(
        string='Calendar Slot Approved',
        default=False,
        readonly=True,
        copy=False,
        tracking=True,
    )
    approved_by = fields.Many2one('res.users', string='Approved By', readonly=True, copy=False)
    approved_at = fields.Datetime(string='Approved At', readonly=True, copy=False)
    published_by = fields.Many2one('res.users', string='Published By', readonly=True, copy=False)
    published_at = fields.Datetime(string='Published At', readonly=True, copy=False)
    external_post_ref = fields.Char(string='Platform Post ID', readonly=True, copy=False)

    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('scheduled_approved', 'Approved for Auto-Publish'),
            ('published', 'Published'),
            ('cancelled', 'Cancelled'),
        ],
        string='Publishing State',
        required=True,
        default='draft',
        readonly=True,
        index=True,
        tracking=True,
    )

    @api.private
    def _write_post_guarded(self, vals, _token=None):
        if _token is not _POST_GUARD_TOKEN:
            raise AccessError(_('RC-2: Direct modification of social post approval/publish state is forbidden.'))
        return super(Alter3dSocialPost, self.sudo()).write(vals)

    @api.private
    def _assert_post_approver(self):
        self.ensure_one()
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if not user or not user.active:
            raise AccessError(_('Active user required to approve or publish social posts.'))
        if self.company_id.id not in user.company_ids.ids or self.company_id.id not in self.env.companies.ids:
            raise AccessError(_('Cross-company social post approval is forbidden.'))
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        ):
            raise AccessError(_('SOCIAL-01: Only an Operational Owner or Manager may approve or publish social posts.'))
        return True

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not self.env.su and self.env.uid != SUPERUSER_ID:
                if _POST_GUARDED_FIELDS & set(vals):
                    raise AccessError(_('RC-2: Social posts must start in Draft without forged approval flags.'))
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            if _POST_GUARDED_FIELDS & set(vals):
                raise AccessError(_('RC-2: Use the SOCIAL-01 approval/publish actions instead of direct state writes.'))
            if any(rec.state == 'published' for rec in self.sudo()):
                raise ValidationError(_('Published social posts are locked and cannot be overwritten.'))
        return super().write(vals)

    def action_load_product_media(self):
        """PRODUCT-MEDIA-01 -> SOCIAL-01: Attach active gallery photos/videos from Featured Product."""
        for rec in self:
            if not rec.product_tmpl_id:
                raise ValidationError(_('Select a Featured Product first to pull gallery media.'))
            media_items = rec.product_tmpl_id.sudo().alter3d_media_ids.filtered('active')
            if media_items:
                rec.write({'product_media_ids': [Command.set(media_items.ids)]})
        return True

    def action_approve_and_publish_now(self):
        """SOCIAL-01 Mode 1: Approve & publish immediately in 1 click."""
        now_dt = fields.Datetime.now()
        for rec in self:
            rec._assert_post_approver()
            if rec.state == 'published':
                continue
            if rec.state == 'cancelled':
                raise ValidationError(_('Cancelled social posts cannot be published.'))
            ext_ref = f'SIM-POST-{rec.account_id.platform.upper()}-{rec.id}'
            rec._write_post_guarded(
                {
                    'state': 'published',
                    'is_calendar_approved': True,
                    'approved_by': self.env.user.id,
                    'approved_at': now_dt,
                    'published_by': self.env.user.id,
                    'published_at': now_dt,
                    'external_post_ref': ext_ref,
                },
                _token=_POST_GUARD_TOKEN,
            )
            super(type(rec.account_id), rec.account_id.sudo()).write({
                'posts_count': int(rec.account_id.sudo().posts_count or 0) + 1,
            })
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='SOCIAL_POST_PUBLISHED_NOW',
                summary=f'Social post "{rec.name}" approved & published on {rec.account_id.handle}',
                res_model=rec._name,
                res_id=rec.id,
                details={'platform': rec.platform, 'external_post_ref': ext_ref},
            )
        return True

    def action_approve_calendar_slot(self):
        """SOCIAL-01 Mode 2: Human approval of scheduled calendar slot prior to auto-publish."""
        now_dt = fields.Datetime.now()
        for rec in self:
            rec._assert_post_approver()
            if rec.publish_mode != 'approved_calendar_auto':
                raise ValidationError(_('Switch publish_mode to Approved Calendar Auto-Publish before approving a slot.'))
            if not rec.scheduled_at:
                raise ValidationError(_('Scheduled Publish Time is mandatory for calendar auto-publishing.'))
            if rec.state != 'draft':
                raise ValidationError(_('Only Draft posts can be approved for scheduled auto-publishing.'))
            rec._write_post_guarded(
                {
                    'is_calendar_approved': True,
                    'approved_by': self.env.user.id,
                    'approved_at': now_dt,
                    'state': 'scheduled_approved',
                },
                _token=_POST_GUARD_TOKEN,
            )
        return True

    def action_run_scheduled_autopublish(self, reference_dt=None):
        """SOCIAL-01: Execute auto-publish strictly for approved calendar posts; block unapproved posts."""
        eval_dt = reference_dt or fields.Datetime.now()
        for rec in self:
            rec._assert_post_approver()
            if rec.publish_mode != 'approved_calendar_auto' or not rec.is_calendar_approved or rec.state != 'scheduled_approved':
                raise ValidationError(_(
                    'SOCIAL-01 Guardrail: Auto-publishing is strictly blocked unless publish_mode is '
                    'approved_calendar_auto and is_calendar_approved is True.'
                ))
            if not rec.scheduled_at or rec.scheduled_at > eval_dt:
                raise ValidationError(_('Scheduled Publish Time has not been reached yet.'))
            ext_ref = f'SIM-AUTOPOST-{rec.account_id.platform.upper()}-{rec.id}'
            rec._write_post_guarded(
                {
                    'state': 'published',
                    'published_by': rec.approved_by.id or self.env.user.id,
                    'published_at': eval_dt,
                    'external_post_ref': ext_ref,
                },
                _token=_POST_GUARD_TOKEN,
            )
            super(type(rec.account_id), rec.account_id.sudo()).write({
                'posts_count': int(rec.account_id.sudo().posts_count or 0) + 1,
            })
        return True

    def action_cancel_post(self):
        for rec in self:
            rec._assert_post_approver()
            if rec.state == 'published':
                raise ValidationError(_('Already published posts cannot be cancelled locally.'))
            rec._write_post_guarded({'state': 'cancelled', 'is_calendar_approved': False}, _token=_POST_GUARD_TOKEN)
        return True
