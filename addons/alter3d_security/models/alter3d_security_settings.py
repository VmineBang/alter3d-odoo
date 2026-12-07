from odoo import Command, SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


_WORKFLOW_TOKEN = object()


class Alter3dGuardedWorkflowMixin(models.AbstractModel):
    """P1-04 / RC-2 server-side boundary blocking direct state/approval field writes."""

    _name = 'alter3d.guarded.workflow.mixin'
    _description = 'ALTER3D Guarded Workflow State Boundary Mixin'

    _alter3d_is_guarded_workflow = True
    _alter3d_guarded_fields = ('state', 'approved_by', 'approved_at')
    _alter3d_chatter_fields = frozenset({
        'message_follower_ids',
        'message_ids',
        'activity_ids',
        'message_main_attachment_id',
    })

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if 'state' in vals and vals['state'] != 'draft':
                raise AccessError(_('Direct creation in a non-draft workflow state is forbidden (RC-2).'))
            if vals.get('approved_by') or vals.get('approved_at'):
                raise AccessError(_('Direct assignment of approval metadata is forbidden (RC-2).'))
        return super().create(vals_list)

    def write(self, vals):
        if any(field in vals for field in self._alter3d_guarded_fields):
            raise AccessError(_(
                'Direct modification of workflow state or approval metadata is forbidden (RC-2). '
                'Use the authorized workflow action instead.'
            ))
        non_chatter_keys = set(vals.keys()) - self._alter3d_chatter_fields
        if non_chatter_keys and any(rec.state != 'draft' for rec in self):
            raise AccessError(_('Approved or cancelled governance records are immutable.'))
        return super().write(vals)

    def unlink(self):
        if any(rec.state != 'draft' for rec in self):
            raise AccessError(_('Approved or cancelled governance records cannot be deleted.'))
        return super().unlink()

    def _write_guarded(self, vals, _token=None):
        """Internal transition writer callable solely by server-side workflow actions."""
        if _token is not _WORKFLOW_TOKEN:
            raise AccessError(_('Unauthorized workflow state transition attempt refused (RC-2).'))
        return super().write(vals)


class Alter3dSecuritySettings(models.Model):
    """P1-02 / P1-03 / R-01 security administration & operational owner authority binding."""

    _name = 'alter3d.security.settings'
    _description = 'ALTER3D Security Settings'
    _order = 'id asc'

    name = fields.Char(string='Policy Name', required=True, default='ALTER3D Security Policy')
    primary_security_admin_user_id = fields.Many2one(
        'res.users',
        string='Primary Security Admin',
        ondelete='restrict',
        help='Single named security administrator authorized alongside bootstrap recovery admin '
             'to manage ALTER3D roles, company grants, and founder approval designations.',
    )
    bootstrap_admin_login = fields.Char(
        string='Bootstrap Recovery Login',
        required=True,
        default='admin',
        help='Setup/recovery bootstrap administrator login excluded from operational approvals.',
    )

    @api.constrains('primary_security_admin_user_id', 'bootstrap_admin_login')
    def _check_primary_security_admin(self):
        for rec in self:
            user = rec.primary_security_admin_user_id
            if not user:
                continue
            user_sudo = user.sudo()
            if self._is_bootstrap_admin_record(user_sudo, bootstrap_login=rec.bootstrap_admin_login):
                raise ValidationError(_(
                    'Primary Security Admin must be a dedicated named user, never SUPERUSER_ID or bootstrap admin.'
                ))
            if user_sudo.share or not user_sudo.active:
                raise ValidationError(_('Primary Security Admin must be an active internal user.'))

    @api.model
    @api.private
    def get_settings(self):
        settings = self.sudo().search([], order='id asc', limit=1)
        if not settings:
            settings = self.sudo().create({'name': 'ALTER3D Security Policy'})
        return settings

    @api.model
    def _is_bootstrap_admin_record(self, user, bootstrap_login=None):
        if not user:
            return False
        user_sudo = user.sudo()
        if user_sudo.id == SUPERUSER_ID:
            return True
        admin_user = self.env.ref('base.user_admin', raise_if_not_found=False)
        if admin_user and user_sudo.id == admin_user.id:
            return True
        boot_login = bootstrap_login
        if boot_login is None:
            existing = self.sudo().search([], order='id asc', limit=1)
            boot_login = existing.bootstrap_admin_login if existing else 'admin'
        return user_sudo.login in ('admin', 'alter3d_bootstrap_admin', boot_login)

    @api.model
    def _active_primary_owner_holders(self):
        """Return active, non-share, non-bootstrap users currently holding group_alter3d_primary_owner."""
        primary_grp = self.env.ref('alter3d_security.group_alter3d_primary_owner', raise_if_not_found=False)
        if not primary_grp:
            return self.env['res.users'].browse()
        settings = self.get_settings()
        candidates = self.env['res.users'].sudo().search([
            ('active', '=', True),
            ('share', '=', False),
            ('all_group_ids', 'in', [primary_grp.id]),
        ], order='id asc')
        return candidates.filtered(
            lambda u: not self._is_bootstrap_admin_record(u, bootstrap_login=settings.bootstrap_admin_login)
        )

    @api.model
    def _assert_security_admin(self, action_label='security administration'):
        """Allow the server console (uid 1) and whoever holds security authority right now.

        Once a Primary Owner holds group_alter3d_primary_owner, only that holder may manage users,
        roles and company grants. The bootstrap admin is refused from then on, so a demoted
        `admin` cannot hand base.group_system back to itself. Before any holder exists (fresh
        install, legacy fixtures) the bootstrap admin and the bound Primary Security Admin keep
        working.
        """
        if self.env.uid == SUPERUSER_ID:
            return True
        if self.env.su:
            raise AccessError(_(
                'Refused %(action)s: escalated sudo() bypass is not permitted for non-superuser actors.'
            ) % {'action': action_label})
        user = self.env.user
        if not user or not user.active:
            raise AccessError(_('Refused %(action)s: inactive or missing user.') % {'action': action_label})
        settings = self.get_settings()
        is_bootstrap = self._is_bootstrap_admin_record(user, bootstrap_login=settings.bootstrap_admin_login)
        holders = self._active_primary_owner_holders()
        if holders:
            if user.id in holders.ids and not is_bootstrap:
                return True
            raise AccessError(_(
                'Refused %(action)s: seul le Propriétaire Principal actif (ou la console serveur) peut '
                'administrer les utilisateurs, rôles et accès ; le compte de secours ne le peut plus.'
            ) % {'action': action_label})
        if is_bootstrap:
            return True
        if settings.primary_security_admin_user_id and user.id == settings.primary_security_admin_user_id.id:
            return True
        raise AccessError(_(
            'Refused %(action)s: only Primary Security Admin or bootstrap recovery administrator is authorized.'
        ) % {'action': action_label})

    @api.model
    def _assert_operational_owner(self, company):
        """R-01 / P1-02 / P1-03 R1: Allow BOTH Operational Owners in granted company; refuse admin/su."""
        if self.env.su or self.env.uid == SUPERUSER_ID:
            raise AccessError(_(
                'Operational Owner approval refuses superuser/sudo execution (P1-02 / P1-03 R1).'
            ))
        user = self.env.user
        if not user or not user.active:
            raise AccessError(_('Inactive user cannot perform operational owner approvals.'))
        settings = self.get_settings()
        if self._is_bootstrap_admin_record(user, bootstrap_login=settings.bootstrap_admin_login):
            raise AccessError(_(
                'Bootstrap recovery administrator account is excluded from operational owner approvals (P1-03 R1).'
            ))
        if not user.has_group('alter3d_security.group_alter3d_owner'):
            raise AccessError(_('Operational Owner role is required for this approval.'))
        company_id = company.id if isinstance(company, models.BaseModel) else int(company)
        if not company_id or company_id not in user.company_ids.ids or company_id not in self.env.companies.ids:
            raise AccessError(_('Operational Owner is not granted access to the record owning company.'))
        return True

    @api.model
    @api.private
    def bind_primary_owner_and_demote_bootstrap(self, primary_login, bootstrap_login='admin'):
        """Bind one named Primary Owner and take system rights away from the bootstrap admin.

        Callable by the server console (uid 1) or the current Primary Owner. Afterwards the named
        user is the only Primary Owner holder (direct or implied), and no bootstrap admin holds
        base.group_system, so that account cannot schedule code that runs as uid 1. Scheduled jobs that
        belonged to a demoted account (bootstrap admin or former Primary Owner) pass to the new Primary Owner,
        because the technical-action guard would refuse them on every tick otherwise. uid 1 keeps its own jobs.
        Idempotent: a second call with the same login changes nothing.
        """
        holders = self._active_primary_owner_holders()
        if not (self.env.su or self.env.uid == SUPERUSER_ID or self.env.uid in holders.ids):
            raise AccessError(_(
                'Seule la console serveur ou le Propriétaire Principal actuel peut lier le Propriétaire Principal.'
            ))
        root = self.with_user(SUPERUSER_ID)
        user = root.env['res.users'].with_context(active_test=False).search([
            ('login', '=', primary_login),
            ('active', '=', True),
            ('share', '=', False),
        ])
        if len(user) != 1:
            raise ValidationError(_('Aucun utilisateur interne actif unique ne porte le login « %s ».', primary_login))
        if root._is_bootstrap_admin_record(user, bootstrap_login=bootstrap_login):
            raise ValidationError(_('Le compte de secours ne peut jamais être le Propriétaire Principal.'))

        root.get_settings().write({
            'bootstrap_admin_login': bootstrap_login,
            'primary_security_admin_user_id': user.id,
        })
        primary_group = root.env.ref('alter3d_security.group_alter3d_primary_owner')
        if primary_group not in user.group_ids:
            user.write({'group_ids': [Command.link(primary_group.id)]})
        former_holders = root._strip_other_primary_owner_holders(user, primary_group)
        boot_users = root._strip_bootstrap_system_rights(user, bootstrap_login)
        root._reassign_crons_to_primary_owner(former_holders | boot_users, user)

        root.env.invalidate_all()
        root.env.registry.clear_cache()
        if root._active_primary_owner_holders() != user:
            raise ValidationError(_('Le Propriétaire Principal n’est pas le seul détenteur après la liaison.'))
        protected_groups = root._bootstrap_protected_groups()
        if boot_users.filtered(lambda boot: protected_groups & boot.all_group_ids):
            raise ValidationError(_(
                'Le compte de secours détient encore le rôle système ou le rôle Droits d’accès après la liaison.'
            ))
        return user

    @api.model
    def _strip_other_primary_owner_holders(self, keep_user, primary_group):
        """Remove the Primary Owner group, held directly or through an implying group, from every other user."""
        others = self.env['res.users'].with_context(active_test=False).search([
            ('all_group_ids', 'in', [primary_group.id]),
            ('id', '!=', keep_user.id),
        ])
        for other in others:
            carriers = other.group_ids.filtered(lambda grp: primary_group in grp.all_implied_ids)
            other.write({'group_ids': [Command.unlink(grp.id) for grp in carriers]})
        return others

    @api.model
    def _reassign_crons_to_primary_owner(self, former_users, new_owner):
        """Hand scheduled actions of demoted accounts to the new Primary Owner.

        A scheduled action runs as its ``user_id``. Once the bootstrap admin or a former Primary Owner
        is demoted, the technical-action guard would refuse that job on every tick, so the new Primary
        Owner takes it over. uid 1 keeps its own jobs. Inactive jobs move too, so they work when switched on.
        """
        former = former_users.filtered(lambda usr: usr.id != SUPERUSER_ID)
        crons = self.env['ir.cron']
        if former:
            crons = crons.with_context(active_test=False).search([('user_id', 'in', former.ids)])
            if crons:
                crons.write({'user_id': new_owner.id})
        return crons

    @api.model
    def _bootstrap_protected_groups(self):
        """base.group_system and base.group_erp_manager: the two groups that can widen anyone's rights."""
        return self.env.ref('base.group_system') | self.env.ref('base.group_erp_manager')

    @api.model
    def _strip_bootstrap_system_rights(self, keep_user, bootstrap_login):
        """Take base.group_system, base.group_erp_manager and any group implying either from every bootstrap admin except uid 1.

        Access Rights (erp_manager) edits res.groups and ACLs, so it is as much a system door as the
        system group itself. uid 1 stays untouched: it is the server console identity, never logs in,
        and skips ACLs anyway. Each demoted account keeps base.group_user so it stays an internal user.
        """
        protected_groups = self._bootstrap_protected_groups()
        internal_group = self.env.ref('base.group_user')
        candidates = self.env['res.users'].with_context(active_test=False).search([
            ('id', 'not in', [keep_user.id, SUPERUSER_ID]),
        ])
        boot_users = candidates.filtered(
            lambda usr: self._is_bootstrap_admin_record(usr, bootstrap_login=bootstrap_login)
        )
        for boot in boot_users:
            commands = [Command.unlink(grp.id) for grp in boot.group_ids if grp.all_implied_ids & protected_groups]
            if internal_group not in boot.group_ids:
                commands.append(Command.link(internal_group.id))
            if commands:
                boot.write({'group_ids': commands})
        return boot_users

    @api.model_create_multi
    def create(self, vals_list):
        self._assert_security_admin('creating security settings')
        if self.sudo().search_count([]):
            raise AccessError(_('Only one ALTER3D Security Settings record may exist.'))
        return super().create(vals_list)

    def write(self, vals):
        self._assert_security_admin('updating security settings')
        if (
            ('primary_security_admin_user_id' in vals or 'bootstrap_admin_login' in vals)
            and self.env.uid != SUPERUSER_ID
        ):
            holders = self._active_primary_owner_holders()
            if holders and self.env.uid not in holders.ids:
                raise AccessError(_(
                    'Une fois le Propriétaire Principal lié, seul ce Propriétaire Principal (ou la console serveur) '
                    'peut modifier les paramètres d’administrateur de sécurité.'
                ))
        old_admin_ids = {rec.id: rec.primary_security_admin_user_id.id for rec in self.sudo()}
        res = super().write(vals)
        if (
            'primary_security_admin_user_id' in vals
            and self.env.registry.ready
        ):
            audit_model = self.env['alter3d.audit.log']
            target_company = self.env.company
            for rec in self.sudo():
                new_admin_id = rec.primary_security_admin_user_id.id
                if old_admin_ids.get(rec.id) != new_admin_id and target_company:
                    audit_model.log_event(
                        company=target_company,
                        event_code='SECURITY_ADMIN_CHANGED',
                        summary='Primary Security Admin binding updated',
                        res_model=self._name,
                        res_id=rec.id,
                        details={
                            'old_primary_admin_id': old_admin_ids.get(rec.id) or False,
                            'new_primary_admin_id': new_admin_id or False,
                        },
                    )
        return res

    def unlink(self):
        raise AccessError(_('ALTER3D Security Settings record cannot be deleted.'))
