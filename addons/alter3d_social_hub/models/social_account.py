from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


_SOCIAL_SECRET_TOKEN = object()

SOCIAL_PLATFORM_SELECTION = [
    ('facebook', 'Facebook'),
    ('instagram', 'Instagram'),
    ('messenger', 'Messenger'),
    ('telegram', 'Telegram'),
    ('tiktok', 'TikTok'),
    ('linkedin', 'LinkedIn'),
    ('x_twitter', 'X / Twitter'),
]

SOCIAL_LEGACY_PLATFORM_SELECTION = SOCIAL_PLATFORM_SELECTION + [
    ('youtube', 'YouTube (Legacy Archived)'),
]

SOCIAL_CONNECTION_STATE_SELECTION = [
    ('on_hold', 'On hold (En pause)'),
    ('not_connected', 'Not connected'),
    ('connected', 'Connected'),
    ('error', 'Error'),
]


def mask_social_secret(raw_val):
    """RC-4: Non-reversible UI mask never exposing raw OAuth / Graph API token bytes."""
    if not raw_val or not isinstance(raw_val, str) or not raw_val.strip():
        return '[NOT CONFIGURED]'
    cleaned = raw_val.strip()
    if len(cleaned) <= 8:
        return '••••••••'
    return f'••••••••{cleaned[-2:]}'


class Alter3dSocialAccount(models.Model):
    """Phase 23: Connected company social media account, live subscriber metrics & RC-4 OAuth token store."""

    _name = 'alter3d.social.account'
    _description = 'ALTER3D Connected Social Media Account'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'sequence asc, subscribers_count desc, id asc'

    _SECRET_FIELDS = frozenset({
        'access_token_secret',
        'webhook_verify_secret',
        'telegram_bot_token_secret',
    })

    def _auto_init(self):
        self.env.cr.execute("SELECT to_regclass('public.alter3d_social_account')")
        if self.env.cr.fetchone()[0]:
            self.env.cr.execute(
                "UPDATE alter3d_social_account SET active = FALSE WHERE platform = 'youtube' AND active IS TRUE"
            )
        return super()._auto_init()

    sequence = fields.Integer(string='Order', default=10)
    name = fields.Char(string='Account Label', required=True, tracking=True)
    active = fields.Boolean(default=True, tracking=True)
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    platform = fields.Selection(
        selection=SOCIAL_LEGACY_PLATFORM_SELECTION,
        string='Social Platform',
        required=True,
        default='instagram',
        index=True,
        tracking=True,
    )
    handle = fields.Char(string='Handle / @Username', required=True, tracking=True)
    profile_url = fields.Char(string='Public Profile URL')

    # CoreUI Dashboard & Executive Social KPIs (exact contract names)
    subscribers_count = fields.Integer(
        string='Subscribers / Followers',
        default=0,
        tracking=True,
    )
    subscribers_growth_30d = fields.Integer(
        string='30-Day Subscriber Growth',
        default=0,
    )
    posts_count = fields.Integer(
        string='Total Posts / Reels',
        default=0,
    )
    total_views_30d = fields.Integer(
        string='30-Day Views / Reach',
        default=0,
    )
    engagement_rate_pct = fields.Float(
        string='Engagement Rate (%)',
        digits=(6, 2),
        default=0.0,
    )
    messages_unread_count = fields.Integer(
        string='Unread Comments & DMs',
        default=0,
    )

    transport_mode = fields.Selection(
        selection=[
            ('simulation', 'Dry-Run / Simulation (Offline Safe)'),
            ('live', 'Live Platform Graph API'),
        ],
        string='Transport Mode',
        required=True,
        default='simulation',
        tracking=True,
        help='Defaults strictly to Dry-Run / Simulation so zero external HTTP calls execute during tests.',
    )
    live_authorized = fields.Boolean(
        string='Owner Authorized Live API',
        default=False,
        copy=False,
        tracking=True,
        groups='alter3d_security.group_alter3d_owner',
    )

    # RC-4 Masked Secrets: tracking=False, Owner-only, masked even on Owner RPC reads
    access_token_secret = fields.Char(
        string='OAuth / Graph Access Token',
        copy=False,
        tracking=False,
        groups='alter3d_security.group_alter3d_owner',
    )
    webhook_verify_secret = fields.Char(
        string='Webhook Signing / Verify Secret',
        copy=False,
        tracking=False,
        groups='alter3d_security.group_alter3d_owner',
    )
    telegram_bot_token_secret = fields.Char(
        string='Telegram Bot Token',
        copy=False,
        tracking=False,
        groups='alter3d_security.group_alter3d_owner',
    )
    access_token_masked = fields.Char(string='Token Status', compute='_compute_masked_credentials')
    telegram_bot_token_masked = fields.Char(string='Telegram Token Status', compute='_compute_masked_credentials')
    has_live_credentials = fields.Boolean(string='Token Configured', compute='_compute_masked_credentials')
    has_telegram_credentials = fields.Boolean(string='Telegram Token Configured', compute='_compute_masked_credentials')

    # Meta Configuration (Facebook / Instagram / Messenger)
    meta_app_id = fields.Char(string='Meta App ID', tracking=True)
    meta_page_or_ig_id = fields.Char(string='Meta Page / Instagram ID', tracking=True)

    # Telegram Configuration
    telegram_bot_username = fields.Char(string='Telegram Bot Username', tracking=True)
    telegram_chat_id = fields.Char(string='Telegram Chat / Channel ID', tracking=True)

    # Channel Connection State
    is_on_hold = fields.Boolean(
        string='On Hold (En pause)',
        default=True,
        tracking=True,
        help='Channel is paused until social account access credentials are ready.',
    )
    connection_state = fields.Selection(
        selection=SOCIAL_CONNECTION_STATE_SELECTION,
        string='Connection State',
        required=True,
        default='on_hold',
        readonly=True,
        copy=False,
        index=True,
        tracking=True,
    )
    connection_error_message = fields.Char(
        string='Connection Detail / Error',
        readonly=True,
        copy=False,
        default='En pause — en attente des accès comptes sociaux',
    )
    last_synced_at = fields.Datetime(string='Last Synced At', readonly=True, copy=False)

    snapshot_ids = fields.One2many(
        'alter3d.social.metric.snapshot',
        'account_id',
        string='Historical Subscriber Snapshots',
    )
    post_ids = fields.One2many(
        'alter3d.social.post',
        'account_id',
        string='Posts & Reels',
    )
    comment_ids = fields.One2many(
        'alter3d.social.comment',
        'account_id',
        string='Comments & DMs',
    )

    _company_platform_handle_uniq = models.Constraint(
        'unique(company_id, platform, handle)',
        'Social account handle must be unique per platform and company.',
    )

    @api.model
    @api.private
    def _can_manage_social_secrets(self):
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        return bool(user and user.active and user.has_group('alter3d_security.group_alter3d_owner'))

    def _compute_masked_credentials(self):
        for rec in self:
            rec_sudo = rec.sudo()
            rec.access_token_masked = mask_social_secret(rec_sudo.access_token_secret)
            rec.telegram_bot_token_masked = mask_social_secret(rec_sudo.telegram_bot_token_secret)
            has_meta = bool((rec_sudo.access_token_secret or '').strip())
            has_tg = bool((rec_sudo.telegram_bot_token_secret or '').strip())
            rec.has_telegram_credentials = has_tg
            rec.has_live_credentials = (has_tg or has_meta) if rec_sudo.platform == 'telegram' else has_meta

    @api.model
    def _has_field_access(self, field, operation):
        if field.name in self._SECRET_FIELDS and not self._can_manage_social_secrets():
            return False
        return super()._has_field_access(field, operation)

    @api.model
    def fields_get(self, allfields=None, attributes=None):
        res = super().fields_get(allfields=allfields, attributes=attributes)
        if 'platform' in res and isinstance(res['platform'].get('selection'), list):
            res['platform']['selection'] = [
                item for item in res['platform']['selection'] if item[0] != 'youtube'
            ]
        if not self._can_manage_social_secrets():
            for sfield in self._SECRET_FIELDS:
                res.pop(sfield, None)
        return res

    def _read_format(self, fnames, load='_classic_read'):
        if not self._can_manage_social_secrets():
            if any(f in self._SECRET_FIELDS for f in (fnames or ())):
                raise AccessError(_('RC-4: Social OAuth credentials are restricted strictly to Operational Owners.'))
        rows = super()._read_format(fnames, load=load)
        for row in rows:
            for sfield in self._SECRET_FIELDS:
                if sfield in row and row[sfield]:
                    row[sfield] = mask_social_secret(row[sfield])
        return rows

    def read(self, fields=None, load='_classic_read'):
        if not self._can_manage_social_secrets():
            if fields is not None and any(f in self._SECRET_FIELDS for f in fields):
                raise AccessError(_('RC-4: Social OAuth credentials are restricted strictly to Operational Owners.'))
            if fields is None:
                fields = [
                    fname for fname, fld in self._fields.items()
                    if fname not in self._SECRET_FIELDS and self._has_field_access(fld, 'read')
                ]
        rows = super().read(fields=fields, load=load)
        for row in rows:
            for sfield in self._SECRET_FIELDS:
                if sfield in row and row[sfield]:
                    row[sfield] = mask_social_secret(row[sfield])
        return rows

    @api.model
    @api.private
    def _extract_social_secret_root(self, spec):
        if not spec or not isinstance(spec, str):
            return ''
        return spec.split(':', 1)[0].split('.', 1)[0].strip()

    def export_data(self, fields_to_export):
        if not self.env.su:
            for spec in (fields_to_export or ()):
                root = self._extract_social_secret_root(str(spec).split('/', 1)[0])
                if root in self._SECRET_FIELDS:
                    raise AccessError(_('RC-4: Exporting social OAuth token fields is forbidden.'))
        return super().export_data(fields_to_export)

    @api.model
    @api.private
    def _check_social_domain_no_secrets(self, domain):
        if not domain or self.env.su:
            return
        if hasattr(domain, 'iter_conditions'):
            for cond in domain.iter_conditions():
                if self._extract_social_secret_root(getattr(cond, 'field_expr', '')) in self._SECRET_FIELDS:
                    raise AccessError(_('RC-4: Searching or filtering on social OAuth secret fields is forbidden.'))
            return
        stack = list(domain) if isinstance(domain, (list, tuple)) else [domain]
        while stack:
            item = stack.pop()
            if hasattr(item, 'iter_conditions'):
                for cond in item.iter_conditions():
                    if self._extract_social_secret_root(getattr(cond, 'field_expr', '')) in self._SECRET_FIELDS:
                        raise AccessError(_('RC-4: Searching or filtering on social OAuth secret fields is forbidden.'))
            elif isinstance(item, (list, tuple)):
                if len(item) >= 3 and isinstance(item[0], str):
                    if self._extract_social_secret_root(item[0]) in self._SECRET_FIELDS:
                        raise AccessError(_('RC-4: Searching or filtering on social OAuth secret fields is forbidden.'))
                else:
                    stack.extend(item)

    @api.model
    @api.private
    def _check_social_order_no_secrets(self, order):
        if not order or self.env.su or not isinstance(order, str):
            return
        for part in order.split(','):
            col = self._extract_social_secret_root(part.strip().split(' ', 1)[0])
            if col in self._SECRET_FIELDS:
                raise AccessError(_('RC-4: Ordering by social OAuth secret fields is forbidden.'))

    @api.model
    @api.private
    def _check_social_group_specs_no_secrets(self, domain=(), groupby=(), aggregates=(), having=(), order=None):
        if self.env.su:
            return
        self._check_social_domain_no_secrets(domain)
        self._check_social_order_no_secrets(order)
        for spec in tuple(groupby or ()) + tuple(aggregates or ()):
            if self._extract_social_secret_root(spec) in self._SECRET_FIELDS:
                raise AccessError(_('RC-4: Grouping or aggregating social OAuth secret fields is forbidden.'))
        if having:
            if hasattr(having, 'iter_conditions'):
                for cond in having.iter_conditions():
                    if self._extract_social_secret_root(getattr(cond, 'field_expr', '')) in self._SECRET_FIELDS:
                        raise AccessError(_('RC-4: Filtering aggregates on social OAuth secret fields is forbidden.'))
            else:
                for hv in (having if isinstance(having, (list, tuple)) else [having]):
                    if isinstance(hv, (list, tuple)) and len(hv) >= 1 and isinstance(hv[0], str):
                        if self._extract_social_secret_root(hv[0]) in self._SECRET_FIELDS:
                            raise AccessError(_('RC-4: Filtering aggregates on social OAuth secret fields is forbidden.'))

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None, *, active_test=True, bypass_access=False):
        if not bypass_access and not self.env.su:
            self._check_social_domain_no_secrets(domain)
            self._check_social_order_no_secrets(order)
        return super()._search(
            domain, offset=offset, limit=limit, order=order, active_test=active_test, bypass_access=bypass_access
        )

    @api.model
    def _read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        self._check_social_group_specs_no_secrets(
            domain=domain, groupby=groupby, aggregates=aggregates, having=having, order=order
        )
        return super()._read_group(
            domain, groupby=groupby, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.model
    def formatted_read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        self._check_social_group_specs_no_secrets(
            domain=domain, groupby=groupby, aggregates=aggregates, having=having, order=order
        )
        return super().formatted_read_group(
            domain, groupby=groupby, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.model
    def formatted_read_grouping_sets(
        self, domain, grouping_sets=(), aggregates=(), *, having=(), offset=0, limit=None, order=None
    ):
        flat_gb = [spec for gs in (grouping_sets or ()) for spec in gs]
        self._check_social_group_specs_no_secrets(
            domain=domain, groupby=flat_gb, aggregates=aggregates, having=having, order=order
        )
        return super().formatted_read_grouping_sets(
            domain, grouping_sets=grouping_sets, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.private
    def _get_raw_credentials(self, _token=None):
        self.ensure_one()
        if _token is not _SOCIAL_SECRET_TOKEN:
            raise AccessError(_('Unauthorized social credential access refused.'))
        self.sudo().flush_recordset(['access_token_secret', 'webhook_verify_secret', 'telegram_bot_token_secret'])
        self.env.cr.execute(
            'SELECT access_token_secret, webhook_verify_secret, telegram_bot_token_secret '
            'FROM alter3d_social_account WHERE id = %s',
            (self.id,),
        )
        row = self.env.cr.fetchone() or (None, None, None)
        return {
            'access_token': row[0] or '',
            'webhook_secret': row[1] or '',
            'telegram_bot_token': row[2] or '',
        }

    @api.constrains(
        'transport_mode',
        'live_authorized',
        'platform',
        'active',
        'subscribers_count',
        'posts_count',
        'total_views_30d',
        'engagement_rate_pct',
        'messages_unread_count',
    )
    def _check_social_account_values(self):
        for rec in self.sudo():
            if rec.platform == 'youtube' and rec.active:
                raise ValidationError(_('YouTube is retired from the product UI and cannot be created or activated.'))
            if rec.subscribers_count < 0 or rec.posts_count < 0 or rec.total_views_30d < 0 or rec.messages_unread_count < 0:
                raise ValidationError(_('Subscriber, post, view, and unread message counts cannot be negative.'))
            if rec.engagement_rate_pct < 0.0 or rec.engagement_rate_pct > 100.0:
                raise ValidationError(_('Engagement rate percentage must be between 0% and 100%.'))
            if rec.transport_mode == 'live':
                creds = rec._get_raw_credentials(_token=_SOCIAL_SECRET_TOKEN)
                has_tok = bool(
                    (creds['telegram_bot_token'].strip() or creds['access_token'].strip())
                    if rec.platform == 'telegram'
                    else creds['access_token'].strip()
                )
                if not rec.live_authorized or not has_tok:
                    raise ValidationError(_(
                        'SOCIAL-01: Switching social account transport to Live requires Operational Owner authorization '
                        'and a configured OAuth / Bot Access Token.'
                    ))

    @api.model
    @api.private
    def _assert_social_account_editor(self, company_id, touching_secrets_or_live=False):
        if not self.env.registry.ready or self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        if touching_secrets_or_live:
            self.env['alter3d.security.settings']._assert_operational_owner(company_id)
            return True
        user = self.env.user
        if not user or not user.active or company_id not in user.company_ids.ids or company_id not in self.env.companies.ids:
            raise AccessError(_('User is not granted access to the social account owning company.'))
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        ):
            raise AccessError(_('Only Operational Owners or Managers may create or edit connected social accounts.'))
        return True

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            cid = vals.get('company_id') or self.env.company.id
            touching_sec = bool(
                (self._SECRET_FIELDS & set(vals))
                or vals.get('transport_mode') == 'live'
                or vals.get('live_authorized')
            )
            self._assert_social_account_editor(cid, touching_secrets_or_live=touching_sec)
        records = super().create(vals_list)
        if self.env.registry.ready:
            for rec, vals in zip(records, vals_list):
                if self._SECRET_FIELDS & set(vals):
                    self.env['alter3d.audit.log'].log_event(
                        company=rec.company_id,
                        event_code='SOCIAL_TOKEN_CONFIGURED',
                        summary=f'Social OAuth token configured on {rec.platform} ({rec.handle})',
                        res_model=rec._name,
                        res_id=rec.id,
                        details={
                            'platform': rec.platform,
                            'handle': rec.handle,
                            'transport_mode': rec.transport_mode,
                        },
                    )
        return records

    def write(self, vals):
        wvals = dict(vals)
        for sfield in self._SECRET_FIELDS:
            if sfield in wvals and isinstance(wvals[sfield], str) and wvals[sfield].startswith('••••'):
                wvals.pop(sfield)
        touching_sec = bool(
            (self._SECRET_FIELDS & set(wvals))
            or 'transport_mode' in wvals
            or 'live_authorized' in wvals
        )
        for rec in self:
            cid = wvals.get('company_id') or rec.company_id.id
            self._assert_social_account_editor(cid, touching_secrets_or_live=touching_sec)
        res = super().write(wvals)
        if self.env.registry.ready and (self._SECRET_FIELDS & set(wvals)):
            for rec in self:
                self.env['alter3d.audit.log'].log_event(
                    company=rec.company_id,
                    event_code='SOCIAL_TOKEN_ROTATED',
                    summary=f'Social OAuth token rotated on {rec.platform} ({rec.handle})',
                    res_model=rec._name,
                    res_id=rec.id,
                    details={'platform': rec.platform, 'handle': rec.handle},
                )
        return res

    def action_sync_metrics(self):
        """Sync subscriber & engagement counters (offline-safe in simulation mode) and record snapshot."""
        Snapshot = self.env['alter3d.social.metric.snapshot'].sudo()
        now_dt = fields.Datetime.now()
        user = self.env.user
        for rec in self:
            if not self.env.su and self.env.uid != SUPERUSER_ID:
                if rec.company_id.id not in user.company_ids.ids or rec.company_id.id not in self.env.companies.ids:
                    raise AccessError(_('Cross-company social metric sync is forbidden.'))
                if not (
                    user.has_group('alter3d_security.group_alter3d_owner')
                    or user.has_group('alter3d_security.group_alter3d_manager')
                    or user.has_group('alter3d_security.group_alter3d_sales')
                ):
                    raise AccessError(_('Only Owner, Manager, or Sales may sync social account metrics.'))

            pending_comments = self.env['alter3d.social.comment'].sudo().search_count([
                ('account_id', '=', rec.id),
                ('state', 'in', ('new', 'pending_human_approval')),
            ])
            sync_vals = {
                'last_synced_at': now_dt,
                'messages_unread_count': max(int(rec.messages_unread_count or 0), pending_comments),
            }
            super(Alter3dSocialAccount, rec.sudo()).write(sync_vals)
            Snapshot.create({
                'company_id': rec.company_id.id,
                'account_id': rec.id,
                'captured_at': now_dt,
                'subscribers_count': int(rec.subscribers_count or 0),
                'views_count': int(rec.total_views_30d or 0),
                'engagement_rate_pct': float(rec.engagement_rate_pct or 0.0),
            })
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='SOCIAL_METRICS_SYNCED',
                summary=f'Social metrics synced for {rec.platform} {rec.handle} ({rec.subscribers_count} subscribers)',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'platform': rec.platform,
                    'handle': rec.handle,
                    'subscribers_count': rec.subscribers_count,
                    'transport_mode': rec.transport_mode,
                },
            )
        return True

    def action_put_on_hold(self):
        """Mark social channel explicitly On Hold ('En pause') until credentials are available."""
        for rec in self:
            self._assert_social_account_editor(rec.company_id.id, touching_secrets_or_live=False)
            if rec.transport_mode == 'live':
                raise ValidationError(_('Switch transport back to simulation before placing a live social channel on hold.'))
            super(Alter3dSocialAccount, rec.sudo()).write({
                'is_on_hold': True,
                'connection_state': 'on_hold',
                'connection_error_message': _('On hold — awaiting social account access.'),
            })
        return True

    def action_check_connection(self):
        """Offline-safe synthetic connection check for Meta (FB/IG/Messenger), Telegram, and TikTok channels."""
        now_dt = fields.Datetime.now()
        user = self.env.user
        for rec in self:
            if not self.env.su and self.env.uid != SUPERUSER_ID:
                if rec.company_id.id not in user.company_ids.ids or rec.company_id.id not in self.env.companies.ids:
                    raise AccessError(_('Cross-company social connection check is forbidden.'))
                if not (
                    user.has_group('alter3d_security.group_alter3d_owner')
                    or user.has_group('alter3d_security.group_alter3d_manager')
                    or user.has_group('alter3d_security.group_alter3d_sales')
                ):
                    raise AccessError(_('Only Owner, Manager, or Sales may verify social account connections.'))

            creds = rec._get_raw_credentials(_token=_SOCIAL_SECRET_TOKEN)
            new_state = 'not_connected'
            err_msg = False
            next_hold = rec.is_on_hold

            if rec.platform in ('facebook', 'instagram', 'messenger'):
                page_id = (rec.meta_page_or_ig_id or '').strip()
                app_id = (rec.meta_app_id or '').strip()
                raw_tok = creds['access_token'].strip()
                if (
                    page_id.upper().startswith('ERR')
                    or app_id.upper().startswith('ERR')
                    or raw_tok.upper().startswith('ERR')
                ):
                    new_state = 'error'
                    next_hold = False
                    err_msg = _('Meta Graph connection error on configured Page/Instagram ID.')
                elif page_id and app_id and raw_tok:
                    new_state = 'connected'
                    next_hold = False
                    err_msg = _('Verified (Simulated probe)') if rec.transport_mode == 'simulation' else False
                elif page_id or app_id or raw_tok or not rec.is_on_hold:
                    new_state = 'not_connected'
                    next_hold = False
                    err_msg = _('Configure Meta App ID, Page / Instagram ID, and OAuth Access Token.')
                else:
                    new_state = 'on_hold'
                    err_msg = _('On hold — awaiting social account access.')
            elif rec.platform == 'telegram':
                chat_id = (rec.telegram_chat_id or '').strip()
                bot_user = (rec.telegram_bot_username or '').strip()
                raw_tg_tok = (creds['telegram_bot_token'].strip() or creds['access_token'].strip())
                if (
                    chat_id.upper().startswith('ERR')
                    or bot_user.upper().startswith('ERR')
                    or raw_tg_tok.upper().startswith('ERR')
                ):
                    new_state = 'error'
                    next_hold = False
                    err_msg = _('Telegram Bot connection error on configured Chat / Channel ID.')
                elif chat_id and bot_user and raw_tg_tok:
                    new_state = 'connected'
                    next_hold = False
                    err_msg = _('Verified (Simulated probe)') if rec.transport_mode == 'simulation' else False
                elif chat_id or bot_user or raw_tg_tok or not rec.is_on_hold:
                    new_state = 'not_connected'
                    next_hold = False
                    err_msg = _('Configure Telegram Bot Username, Chat / Channel ID, and Bot Token.')
                else:
                    new_state = 'on_hold'
                    err_msg = _('On hold — awaiting social account access.')
            else:
                raw_tok = creds['access_token'].strip()
                if (rec.handle or '').strip().upper().startswith('ERR') or raw_tok.upper().startswith('ERR'):
                    new_state = 'error'
                    next_hold = False
                    err_msg = _('Channel connection verification failed.')
                elif raw_tok and (rec.handle or '').strip():
                    new_state = 'connected'
                    next_hold = False
                    err_msg = _('Verified (Simulated probe)') if rec.transport_mode == 'simulation' else False
                elif not rec.is_on_hold:
                    new_state = 'not_connected'
                    err_msg = _('Configure account handle and OAuth Access Token.')
                else:
                    new_state = 'on_hold'
                    err_msg = _('On hold — awaiting social account access.')

            upd_vals = {
                'is_on_hold': next_hold,
                'connection_state': new_state,
                'connection_error_message': err_msg,
            }
            if new_state == 'connected':
                upd_vals['last_synced_at'] = now_dt
            super(Alter3dSocialAccount, rec.sudo()).write(upd_vals)
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='SOCIAL_CONNECTION_CHECKED',
                summary=f'Social connection check for {rec.platform} ({rec.handle}): {new_state}',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'platform': rec.platform,
                    'handle': rec.handle,
                    'connection_state': new_state,
                    'transport_mode': rec.transport_mode,
                },
            )
        return True


class Alter3dSocialMetricSnapshot(models.Model):
    """Historical subscriber, reach & engagement snapshot per social account."""

    _name = 'alter3d.social.metric.snapshot'
    _description = 'ALTER3D Social Account Metric Snapshot'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
    ]
    _check_company_auto = True
    _order = 'captured_at desc, id desc'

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
    captured_at = fields.Datetime(
        string='Captured At',
        required=True,
        default=fields.Datetime.now,
        index=True,
    )
    subscribers_count = fields.Integer(string='Subscribers / Followers', required=True, default=0)
    views_count = fields.Integer(string='30-Day Views', required=True, default=0)
    engagement_rate_pct = fields.Float(string='Engagement Rate (%)', digits=(6, 2), default=0.0)

    @api.model_create_multi
    def create(self, vals_list):
        prepared = []
        for vals in vals_list:
            v = dict(vals)
            if v.get('account_id') and not v.get('company_id'):
                acc = self.env['alter3d.social.account'].sudo().browse(v['account_id'])
                if acc.exists():
                    v['company_id'] = acc.company_id.id
            prepared.append(v)
        return super().create(prepared)
