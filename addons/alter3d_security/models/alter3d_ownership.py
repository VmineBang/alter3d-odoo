from odoo import Command, SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.tools import config as odoo_config

from .alter3d_security_settings import _WORKFLOW_TOKEN


_SHAREHOLDING_WRITE_TOKEN = object()


class Alter3dCompanyShareholding(models.Model):
    """P1-03: Per-company founder shareholding (locked outside approved Ownership Events)."""

    _name = 'alter3d.company.shareholding'
    _description = 'ALTER3D Company Shareholding'
    _inherit = ['alter3d.company.validator.mixin']
    _check_company_auto = True
    _order = 'company_id asc, share_pct desc, id asc'

    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    partner_user_id = fields.Many2one(
        'res.users',
        string='Founder Login',
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    founder_name = fields.Char(string='Founder / Shareholder', required=True)
    share_pct = fields.Float(string='Share (%)', digits=(6, 2), required=True)
    is_designated_approver = fields.Boolean(
        string='Designated Ownership Approver',
        default=False,
        help='P1-03 D2/D3: Set solely by Primary Security Admin or bootstrap recovery admin.',
    )
    last_event_id = fields.Many2one(
        'alter3d.ownership.event',
        string='Last Approved Event',
        readonly=True,
        check_company=True,
        ondelete='restrict',
    )

    _share_pct_range = models.Constraint(
        'CHECK (share_pct > 0.0 AND share_pct <= 100.0)',
        'Share percentage must be greater than 0% and at most 100%.',
    )
    _company_founder_name_uniq = models.Constraint(
        'UNIQUE (company_id, founder_name)',
        'Founder name must be unique per owning company.',
    )

    @api.constrains('company_id', 'share_pct')
    def _check_total_share_pct(self):
        companies = self.mapped('company_id')
        for company in companies:
            rows = self.sudo().search([('company_id', '=', company.id)])
            total = sum(rows.mapped('share_pct'))
            if round(total, 2) > 100.0:
                raise ValidationError(_(
                    'Total shareholding per company cannot exceed 100.00%% (got %(total).2f%%).'
                ) % {'total': total})

    @api.constrains('company_id', 'partner_user_id', 'is_designated_approver')
    def _check_partner_user_and_designation(self):
        settings_model = self.env['alter3d.security.settings'].sudo()
        for rec in self.sudo():
            if rec.partner_user_id:
                dup = self.sudo().search_count([
                    ('company_id', '=', rec.company_id.id),
                    ('partner_user_id', '=', rec.partner_user_id.id),
                    ('id', '!=', rec.id),
                ])
                if dup:
                    raise ValidationError(_('A founder user can appear at most once per company shareholding.'))
                if settings_model._is_bootstrap_admin_record(rec.partner_user_id):
                    if rec.is_designated_approver:
                        raise ValidationError(_(
                            'Bootstrap administrator or SUPERUSER_ID cannot be designated as an ownership approver (P1-03 R1).'
                        ))
            elif rec.is_designated_approver:
                raise ValidationError(_(
                    'Designated ownership approver requires a named Founder Login (P1-03 R1).'
                ))

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(_(
            'Direct shareholding creation is forbidden (P1-03). '
            'Create and approve an Ownership Event instead.'
        ))

    def write(self, vals):
        if set(vals.keys()) <= {'is_designated_approver'}:
            self.env['alter3d.security.settings']._assert_security_admin(
                'founder approval designation'
            )
            res = super().write(vals)
            if self.env.registry.ready:
                audit_model = self.env['alter3d.audit.log']
                for rec in self.sudo():
                    audit_model.log_event(
                        company=rec.company_id,
                        event_code='FOUNDER_DESIGNATION_CHANGED',
                        summary='Founder ownership-approver designation updated',
                        res_model=self._name,
                        res_id=rec.id,
                        details={
                            'founder_name': rec.founder_name,
                            'partner_user_id': rec.partner_user_id.id or False,
                            'is_designated_approver': bool(rec.is_designated_approver),
                        },
                    )
            return res
        raise AccessError(_(
            'Direct modification of shareholding percentages is forbidden (P1-03). '
            'Use a reasoned Ownership Event instead.'
        ))

    def unlink(self):
        raise AccessError(_(
            'Direct deletion of shareholding records is forbidden (P1-03). '
            'Use a reasoned Ownership Event instead.'
        ))

    @api.model
    def _apply_ownership_snapshot(self, company, event, lines, _token=None):
        """Atomically apply approved Ownership Event lines to company shareholding."""
        if _token is not _SHAREHOLDING_WRITE_TOKEN:
            raise AccessError(_('Unauthorized shareholding mutation refused.'))
        existing = self.sudo().search([('company_id', '=', company.id)])
        if existing:
            super(Alter3dCompanyShareholding, existing).unlink()
        vals_list = []
        for line in lines:
            vals_list.append({
                'company_id': company.id,
                'partner_user_id': line.partner_user_id.id if line.partner_user_id else False,
                'founder_name': line.founder_name,
                'share_pct': line.target_share_pct,
                'is_designated_approver': line.is_designated_approver,
                'last_event_id': event.id,
            })
        return super(Alter3dCompanyShareholding, self.sudo()).create(vals_list)

    @api.model
    def ensure_default_50_50_founder_shareholding(self, company=None):
        """Seed initial 50% Chamil AMINE / 50% Cherouat Chahine shareholding on empty companies.

        Strictly skipped under test_enable (unless _force_seed_50_50_in_test is passed by a security admin)
        so existing Phase 1 founder/ownership unit tests run on clean empty companies.
        """
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            self.env['alter3d.security.settings']._assert_security_admin(
                'default 50/50 founder shareholding bootstrap'
            )
        if odoo_config.get('test_enable') and not self.env.context.get('_force_seed_50_50_in_test'):
            return self.browse()

        if isinstance(company, models.BaseModel):
            companies = company.sudo()
        elif company:
            companies = self.env['res.company'].sudo().browse(int(company))
        else:
            companies = self.env['res.company'].sudo().search([])

        Event = self.env['alter3d.ownership.event'].sudo()
        Users = self.env['res.users'].sudo()
        primary_admin = self.env['alter3d.security.settings'].sudo().get_settings().primary_security_admin_user_id
        seq = self.env['ir.sequence'].sudo()
        seeded = self.browse()
        for comp in companies:
            if not comp.exists() or self.sudo().search_count([('company_id', '=', comp.id)]) > 0:
                continue
            amine_user = primary_admin if (
                primary_admin and not primary_admin.share and comp in primary_admin.company_ids
            ) else Users.browse()
            chahine_user = Users.browse()
            if amine_user:
                primary_group = self.env.ref('alter3d_security.group_alter3d_primary_owner')
                if primary_group not in amine_user.group_ids:
                    self.env['res.users']._alter3d_assert_primary_owner_mutation_allowed()
                    amine_user.with_user(SUPERUSER_ID).write({'group_ids': [Command.link(primary_group.id)]})

            ev = Event.create({
                'name': seq.next_by_code('alter3d.ownership.event') or 'OWN/INIT',
                'company_id': comp.id,
                'effective_date': fields.Date.context_today(self),
                'reason': 'Constitution initiale 50% / 50% Co-Fondateurs (Chamil AMINE & Cherouat Chahine)',
                'line_ids': [
                    Command.create({
                        'founder_name': 'Chamil AMINE',
                        'partner_user_id': amine_user.id if amine_user else False,
                        'target_share_pct': 50.0,
                        'is_designated_approver': False,
                    }),
                    Command.create({
                        'founder_name': 'Cherouat Chahine',
                        'partner_user_id': chahine_user.id if chahine_user else False,
                        'target_share_pct': 50.0,
                        'is_designated_approver': False,
                    }),
                ],
            })
            rows = self._apply_ownership_snapshot(comp, ev, ev.line_ids, _token=_SHAREHOLDING_WRITE_TOKEN)
            ev._write_guarded(
                {
                    'state': 'approved',
                    'approved_at': fields.Datetime.now(),
                },
                _token=_WORKFLOW_TOKEN,
            )
            seeded |= rows
        return seeded


class Alter3dOwnershipEvent(models.Model):
    """P1-03: Reasoned ownership-change event updating shareholding atomically on approval."""

    _name = 'alter3d.ownership.event'
    _description = 'ALTER3D Ownership Change Event'
    _inherit = ['alter3d.guarded.workflow.mixin', 'alter3d.company.validator.mixin', 'mail.thread']
    _check_company_auto = True
    _order = 'id desc'

    name = fields.Char(string='Reference', required=True, copy=False, default='New')
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    effective_date = fields.Date(
        string='Effective Date',
        required=True,
        default=fields.Date.context_today,
    )
    reason = fields.Text(string='Reason', required=True)
    line_ids = fields.One2many(
        'alter3d.ownership.event.line',
        'event_id',
        string='Target Allocations',
        copy=True,
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('approved', 'Approved'),
            ('cancelled', 'Cancelled'),
        ],
        string='State',
        required=True,
        default='draft',
        readonly=True,
        tracking=True,
    )
    approved_by = fields.Many2one(
        'res.users',
        string='Approved By',
        readonly=True,
        copy=False,
        check_company=True,
        ondelete='restrict',
    )
    approved_at = fields.Datetime(string='Approved At', readonly=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = seq.next_by_code('alter3d.ownership.event') or 'OWN/NEW'
        return super().create(vals_list)

    def _assert_can_approve_ownership(self, company):
        """P1-03 D2/D3/R1: Primary Security Admin or designated Founder (NEVER admin/su/uid=1)."""
        if self.env.su or self.env.uid == 1:
            raise AccessError(_('Ownership event approval refuses superuser/sudo execution (P1-03 R1).'))
        user = self.env.user
        if not user or not user.active:
            raise AccessError(_('Inactive user cannot approve ownership events.'))
        settings_model = self.env['alter3d.security.settings']
        settings = settings_model.get_settings()
        if settings_model._is_bootstrap_admin_record(user, bootstrap_login=settings.bootstrap_admin_login):
            raise AccessError(_(
                'Bootstrap recovery administrator cannot approve ownership changes (P1-03 R1).'
            ))
        if not company or company.id not in user.company_ids.ids or company.id not in self.env.companies.ids:
            raise AccessError(_('Approver does not hold a valid grant for the owning company.'))

        is_primary_admin = bool(
            settings.primary_security_admin_user_id and user.id == settings.primary_security_admin_user_id.id
        )
        is_designated_founder = bool(
            self.env['alter3d.company.shareholding'].sudo().search_count([
                ('company_id', '=', company.id),
                ('partner_user_id', '=', user.id),
                ('is_designated_approver', '=', True),
            ])
        )
        if not (is_primary_admin or is_designated_founder):
            raise AccessError(_(
                'Ownership event approval requires Primary Security Admin or a designated Founder for this company.'
            ))

    def action_approve(self):
        """Approve reasoned ownership event and atomically replace company shareholding."""
        for rec in self:
            rec._assert_can_approve_ownership(rec.company_id)

            # Serialize concurrent approvals cleanly under REPEATABLE READ (RC-7).
            self.env.cr.execute(
                'UPDATE res_company SET alter3d_audit_seq = COALESCE(alter3d_audit_seq, 0) + 1 '
                'WHERE id = %s',
                (rec.company_id.id,),
                log_exceptions=False,
            )
            rec.invalidate_recordset(['state'])
            if rec.state != 'draft':
                raise ValidationError(_('Only draft ownership events can be approved.'))
            if not rec.reason or not rec.reason.strip():
                raise ValidationError(_('A written reason is required to approve an ownership event.'))
            if not rec.line_ids:
                raise ValidationError(_('At least one target shareholding allocation is required.'))

            total_pct = sum(rec.line_ids.mapped('target_share_pct'))
            if round(total_pct, 2) > 100.0 or total_pct <= 0.0:
                raise ValidationError(_(
                    'Target shareholding allocations must total > 0%% and <= 100.00%% (got %(total).2f%%).'
                ) % {'total': total_pct})

            # P1-03 D3: Only Primary Security Admin or bootstrap admin may add/remove/change designations.
            existing_shares = self.env['alter3d.company.shareholding'].sudo().search([
                ('company_id', '=', rec.company_id.id),
            ])
            existing_flags = {
                (row.partner_user_id.id if row.partner_user_id else f'name:{row.founder_name}'): bool(row.is_designated_approver)
                for row in existing_shares
            }
            seen_users = set()
            target_flags = {}
            for line in rec.line_ids:
                if line.partner_user_id:
                    if line.partner_user_id.id in seen_users:
                        raise ValidationError(_('A founder user can appear at most once per ownership event.'))
                    seen_users.add(line.partner_user_id.id)
                key = line.partner_user_id.id if line.partner_user_id else f'name:{line.founder_name}'
                target_flags[key] = bool(line.is_designated_approver)

            existing_designated = {key for key, flag in existing_flags.items() if flag}
            target_designated = {key for key, flag in target_flags.items() if flag}
            has_unbound_designated = any(
                line.is_designated_approver and not line.partner_user_id
                for line in rec.line_ids
            )
            if has_unbound_designated or target_designated != existing_designated or any(
                bool(line.is_designated_approver) != existing_flags.get(
                    line.partner_user_id.id if line.partner_user_id else f'name:{line.founder_name}',
                    False,
                )
                for line in rec.line_ids
            ):
                self.env['alter3d.security.settings']._assert_security_admin(
                    'founder approval designation'
                )

            self.env['alter3d.company.shareholding']._apply_ownership_snapshot(
                rec.company_id,
                rec,
                rec.line_ids,
                _token=_SHAREHOLDING_WRITE_TOKEN,
            )
            approved_at = fields.Datetime.now()
            rec._write_guarded(
                {
                    'state': 'approved',
                    'approved_by': self.env.user.id,
                    'approved_at': approved_at,
                },
                _token=_WORKFLOW_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='OWNERSHIP_EVENT_APPROVED',
                summary='Ownership event approved and shareholding updated',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'event_name': rec.name,
                    'effective_date': str(rec.effective_date),
                    'total_share_pct': round(total_pct, 2),
                    'allocations': [
                        {
                            'founder_name': line.founder_name,
                            'partner_user_id': line.partner_user_id.id or False,
                            'share_pct': round(line.target_share_pct, 2),
                            'is_designated_approver': bool(line.is_designated_approver),
                        }
                        for line in rec.line_ids
                    ],
                },
            )
        return True

    def action_cancel(self):
        for rec in self:
            if rec.state != 'draft':
                raise ValidationError(_('Only draft ownership events can be cancelled.'))
            # Allow creator/Primary Admin/designated Founder in same company to cancel draft.
            try:
                rec._assert_can_approve_ownership(rec.company_id)
            except AccessError:
                if rec.create_uid.id != self.env.uid or rec.company_id.id not in self.env.companies.ids:
                    raise
            rec._write_guarded({'state': 'cancelled'}, _token=_WORKFLOW_TOKEN)
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='OWNERSHIP_EVENT_CANCELLED',
                summary='Draft ownership event cancelled',
                res_model=rec._name,
                res_id=rec.id,
                details={'event_name': rec.name},
            )
        return True


class Alter3dOwnershipEventLine(models.Model):
    """Target shareholder allocation lines inside an ownership event."""

    _name = 'alter3d.ownership.event.line'
    _description = 'ALTER3D Ownership Event Line'
    _inherit = ['alter3d.company.validator.mixin']
    _check_company_auto = True
    _order = 'target_share_pct desc, id asc'

    event_id = fields.Many2one(
        'alter3d.ownership.event',
        string='Ownership Event',
        required=True,
        ondelete='cascade',
        index=True,
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        related='event_id.company_id',
        store=True,
        readonly=True,
        index=True,
    )
    partner_user_id = fields.Many2one(
        'res.users',
        string='Founder Login',
        check_company=True,
        ondelete='restrict',
    )
    founder_name = fields.Char(string='Founder / Shareholder', required=True)
    target_share_pct = fields.Float(string='Target Share (%)', digits=(6, 2), required=True)
    is_designated_approver = fields.Boolean(string='Designated Approver', default=False)

    _target_share_range = models.Constraint(
        'CHECK (target_share_pct > 0.0 AND target_share_pct <= 100.0)',
        'Target share percentage must be > 0% and <= 100%.',
    )

    @api.constrains('partner_user_id', 'is_designated_approver')
    def _check_line_approver(self):
        settings_model = self.env['alter3d.security.settings'].sudo()
        for line in self.sudo():
            if line.is_designated_approver:
                if not line.partner_user_id or settings_model._is_bootstrap_admin_record(line.partner_user_id):
                    raise ValidationError(_(
                        'Designated approver line must point to a named non-bootstrap user (P1-03 R1).'
                    ))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            pct = vals.get('target_share_pct', 0.0)
            if pct <= 0.0 or pct > 100.0:
                raise ValidationError(_('Target share percentage must be > 0% and <= 100%.'))
        lines = super().create(vals_list)
        for line in lines:
            if line.event_id.state != 'draft':
                raise AccessError(_('Cannot add allocation lines to a non-draft ownership event (RC-1).'))
        return lines

    def write(self, vals):
        if 'target_share_pct' in vals:
            pct = vals['target_share_pct']
            if pct <= 0.0 or pct > 100.0:
                raise ValidationError(_('Target share percentage must be > 0% and <= 100%.'))
        if any(line.event_id.state != 'draft' for line in self):
            raise AccessError(_('Cannot modify allocation lines of a non-draft ownership event (RC-1).'))
        res = super().write(vals)
        if any(line.event_id.state != 'draft' for line in self):
            raise AccessError(_('Cannot move allocation lines onto a non-draft ownership event (RC-1).'))
        return res

    def unlink(self):
        if any(line.event_id.state != 'draft' for line in self):
            raise AccessError(_('Cannot delete allocation lines of a non-draft ownership event (RC-1).'))
        return super().unlink()
