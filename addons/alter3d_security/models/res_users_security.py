import threading

from odoo import Command, SUPERUSER_ID, _, api, models
from odoo.exceptions import AccessError
from odoo.tools import reset_cached_properties


_SECURITY_USER_FIELDS = frozenset({
    'group_ids',
    'company_ids',
    'active',
    'role',
})

_USER_WRITE_STATE = threading.local()
_PRIMARY_OWNER_GROUP_XMLID = 'alter3d_security.group_alter3d_primary_owner'
_SYSTEM_GROUP_XMLIDS = ('base.group_system', 'base.group_erp_manager')
_SYSTEM_ROLES = frozenset({'group_system', 'group_erp_manager'})
_DYNAMIC_GROUP_PREFIXES = ('in_group_', 'sel_groups_')
# Fields that decide who can log in as a user, or who receives that user's reset link.
_PRIMARY_OWNER_IDENTITY_FIELDS = frozenset({
    'login',
    'password',
    'new_password',
    'share',
    'partner_id',
    'email',
    'notification_type',
    'totp_secret',
    'signup_type',
    'api_key_ids',
})


def _has_security_user_fields(vals):
    if _SECURITY_USER_FIELDS & vals.keys():
        return True
    return any(
        key.startswith(('sel_groups_', 'in_group_'))
        for key in vals
    )


class ResUsers(models.Model):
    """P1-02 / P1-04: Security admin enforcement, cache clearing, and user delete block."""

    _inherit = 'res.users'

    def _clear_user_security_caches(self):
        for env in list(self.env.transaction.envs):
            if env.user in self:
                reset_cached_properties(env)
        self.invalidate_recordset(['company_id', 'company_ids', 'group_ids', 'all_group_ids', 'active'])
        self.env['ir.model.access'].call_cache_clearing_methods()
        self.env.registry.clear_cache()

    @api.model
    def _alter3d_group_ids_after(self, current_ids, commands):
        """Apply many2many commands to a set of group ids without writing anything."""
        ids = set(current_ids)
        if commands and all(isinstance(cmd, int) for cmd in commands):
            return set(commands)
        for cmd in commands or ():
            if not isinstance(cmd, (list, tuple)) or not cmd:
                continue
            op = cmd[0]
            if op == 4 and len(cmd) > 1:
                ids.add(cmd[1])
            elif op in (2, 3) and len(cmd) > 1:
                ids.discard(cmd[1])
            elif op == 5:
                ids.clear()
            elif op == 6 and len(cmd) > 2:
                ids = set(cmd[2] or ())
        return ids

    @api.model
    def _alter3d_group_commands_change_primary_owner(self, users, commands):
        """True when applying `commands` to `users` would add or remove a Primary Owner holder (reads only)."""
        primary = self.env.ref(_PRIMARY_OWNER_GROUP_XMLID, raise_if_not_found=False)
        if not primary:
            return False
        Groups = self.env['res.groups'].sudo()
        for user in (users.sudo() if users else [self.browse()]):
            current = user.group_ids.ids
            had = bool(user) and primary in user.all_group_ids
            will = primary.id in Groups.browse(list(self._alter3d_group_ids_after(current, commands))).all_implied_ids.ids
            if had != will:
                return True
        return False

    @api.model
    def _alter3d_assert_primary_owner_mutation_allowed(self):
        """Only SUPERUSER_ID or an active Primary Owner holder (or bound admin before first grant) may mutate Primary Owner."""
        if self.env.uid == SUPERUSER_ID:
            return
        settings_model = self.env['alter3d.security.settings'].sudo()
        settings = settings_model.get_settings()
        # Every refusal here happens before any write, so there is nothing to roll back and no cache to flush.
        if settings_model._is_bootstrap_admin_record(self.env.user, bootstrap_login=settings.bootstrap_admin_login):
            raise AccessError(_(
                'Seul le Propriétaire Principal lié (ou la console serveur) peut accorder ou '
                'retirer le rôle Propriétaire Principal ; le compte de secours ne le peut pas.'
            ))
        holders = settings_model._active_primary_owner_holders()
        if holders:
            if self.env.uid in holders.ids:
                return
            raise AccessError(_(
                'Seul un Propriétaire Principal actif (ou la console serveur) peut accorder ou '
                'retirer le rôle Propriétaire Principal.'
            ))
        bound = settings.primary_security_admin_user_id
        if bound and self.env.uid == bound.id:
            return
        raise AccessError(_(
            'Seul l’administrateur de sécurité principal désigné (ou la console serveur) peut accorder ou '
            'retirer le rôle Propriétaire Principal ; le compte de secours ne le peut pas.'
        ))

    def _action_reset_password(self, signup_type="reset"):
        """Sending a reset link to a Primary Owner is a change to that account.

        action_reset_password and reset_password both end here. Server-side callers using
        sudo(), such as the public "forgot password" page, stay allowed.
        """
        if not (self.env.su or self.env.uid == SUPERUSER_ID):
            holders = self.env['alter3d.security.settings'].sudo()._active_primary_owner_holders()
            if set(self.ids) & set(holders.ids):
                self._alter3d_assert_primary_owner_mutation_allowed()
        return super()._action_reset_password(signup_type=signup_type)

    def action_totp_disable(self):
        """Non-holders cannot disable 2FA or revoke trusted devices on a Primary Owner."""
        if not (self.env.su or self.env.uid == SUPERUSER_ID):
            holders = self.env['alter3d.security.settings'].sudo()._active_primary_owner_holders()
            if set(self.ids) & set(holders.ids):
                self._alter3d_assert_primary_owner_mutation_allowed()
        return super().action_totp_disable()

    def _revoke_all_devices(self):
        """Refuse revoking a Primary Owner's trusted 2FA devices by any non-holder."""
        if not (self.env.su or self.env.uid == SUPERUSER_ID):
            holders = self.env['alter3d.security.settings'].sudo()._active_primary_owner_holders()
            if set(self.ids) & set(holders.ids):
                self._alter3d_assert_primary_owner_mutation_allowed()
        return super()._revoke_all_devices()

    def _action_revoke_all_devices(self):
        """Refuse revoking a Primary Owner's active login sessions by any non-holder."""
        if not (self.env.su or self.env.uid == SUPERUSER_ID):
            holders = self.env['alter3d.security.settings'].sudo()._active_primary_owner_holders()
            if set(self.ids) & set(holders.ids):
                self._alter3d_assert_primary_owner_mutation_allowed()
        parent_fn = getattr(super(), '_action_revoke_all_devices', None)
        return parent_fn() if parent_fn else True

    @api.model
    def _alter3d_protected_system_group_ids(self):
        return {
            gid
            for xid in _SYSTEM_GROUP_XMLIDS
            if (gid := self.env['ir.model.data']._xmlid_to_res_id(xid, raise_if_not_found=False))
        }

    @api.model
    def _alter3d_can_grant_system_groups(self):
        """Who may hand out base.group_system / base.group_erp_manager, directly or through another group.

        Once a Primary Owner holds group_alter3d_primary_owner, only that holder (or uid 1) may: the demoted
        bootstrap admin may not hand itself the role back. Before any holder exists, only the bootstrap admin may.
        """
        if self.env.uid == SUPERUSER_ID:
            return True
        settings_model = self.env['alter3d.security.settings'].sudo()
        is_bootstrap = settings_model._is_bootstrap_admin_record(self.env.user)
        holders = settings_model._active_primary_owner_holders()
        if holders:
            return self.env.uid in holders.ids and not is_bootstrap
        return is_bootstrap

    def _forbid_system_escalation(self, vals):
        """Refuse any create/write that would give a user base.group_system or base.group_erp_manager.

        Callers who may grant them are decided by `_alter3d_can_grant_system_groups`. Everyone else is refused
        on the direct group id, on any group that implies one of them, on `role`, and on the dynamic
        in_group_*/sel_groups_* keys that older form views post.
        """
        if self._alter3d_can_grant_system_groups():
            return
        protected_ids = self._alter3d_protected_system_group_ids()
        refusal = _(
            'Seul le Propriétaire Principal lié (ou, avant la liaison, le compte de secours) peut accorder '
            'les rôles système Odoo.'
        )
        if vals.get('role') in _SYSTEM_ROLES or any(key.startswith(_DYNAMIC_GROUP_PREFIXES) for key in vals):
            raise AccessError(refusal)
        group_commands = vals.get('group_ids') or []
        if not isinstance(group_commands, (list, tuple)):
            return
        for cmd in group_commands:
            if isinstance(cmd, int) and cmd in protected_ids:
                raise AccessError(refusal)
            if isinstance(cmd, (list, tuple)) and cmd:
                if cmd[0] in (Command.LINK, 4) and len(cmd) >= 2 and cmd[1] in protected_ids:
                    raise AccessError(refusal)
                if cmd[0] in (Command.SET, 6) and len(cmd) >= 3 and (set(cmd[2] or []) & protected_ids):
                    raise AccessError(refusal)
        # Indirect: a carrier group that implies a system group gives the same rights.
        groups = self.env['res.groups'].sudo()
        for user in (self.sudo() if self else [self.browse()]):
            after_ids = self._alter3d_group_ids_after(user.group_ids.ids, group_commands)
            implied_ids = set(groups.browse(list(after_ids)).exists().all_implied_ids.ids)
            held_ids = set(user.all_group_ids.ids) if user else set()
            if (protected_ids & implied_ids) - held_ids:
                raise AccessError(refusal)

    @api.model_create_multi
    def create(self, vals_list):
        self.env['alter3d.security.settings']._assert_security_admin('creating user accounts')
        for vals in vals_list:
            self._forbid_system_escalation(vals)
        if self.env.uid != SUPERUSER_ID and any(
            self._alter3d_group_commands_change_primary_owner(self.browse(), vals.get('group_ids'))
            for vals in vals_list
        ):
            self._alter3d_assert_primary_owner_mutation_allowed()
        if self.env.uid != SUPERUSER_ID:
            target_partner_ids = {vals['partner_id'] for vals in vals_list if vals.get('partner_id')}
            if target_partner_ids:
                holders = self.env['alter3d.security.settings'].sudo()._active_primary_owner_holders()
                if holders and (target_partner_ids & set(holders.sudo().mapped('partner_id').ids)):
                    self._alter3d_assert_primary_owner_mutation_allowed()
        prev_depth = getattr(_USER_WRITE_STATE, 'depth', 0)
        _USER_WRITE_STATE.depth = prev_depth + 1
        try:
            users = super(ResUsers, self.sudo()).create(vals_list)
        finally:
            _USER_WRITE_STATE.depth = prev_depth
        users._clear_user_security_caches()
        if self.env.registry.ready:
            audit_model = self.env['alter3d.audit.log']
            for user in users.sudo():
                company = user.company_id or self.env.company
                if company:
                    audit_model.log_event(
                        company=company,
                        event_code='USER_CREATED',
                        summary='User account created',
                        res_model='res.users',
                        res_id=user.id,
                        details={
                            'target_user_id': user.id,
                            'target_login': user.login,
                            'company_ids': user.company_ids.ids,
                        },
                    )
        return users

    def write(self, vals):
        # Allow internal recursive writes (multi-company group sync, avatar generation) inside an authorized create/write.
        if getattr(_USER_WRITE_STATE, 'depth', 0) > 0:
            return super().write(vals)

        settings_model = self.env['alter3d.security.settings']
        # Allow legitimate self-service profile updates (lang, tz, own company_id within granted company_ids).
        if self == self.env.user and not _has_security_user_fields(vals):
            self_writeable = set(self._self_accessible_fields()[1])
            if set(vals.keys()) <= self_writeable:
                if 'company_id' in vals and vals['company_id'] not in self.env.user.company_ids.ids:
                    raise AccessError(_('Cannot switch active company to an ungranted company.'))
                return super().write(vals)

        security_edit = _has_security_user_fields(vals) or ('company_id' in vals) or (self != self.env.user)
        if security_edit:
            settings_model._assert_security_admin('user role, company grant, or status administration')
            self._forbid_system_escalation(vals)

            # uid 1 is the server console identity: nobody else edits it, not even the Primary Owner.
            # The bootstrap `admin` account stays manageable by the active Primary Owner (see below).
            if self.env.uid != SUPERUSER_ID and SUPERUSER_ID in self.ids:
                raise AccessError(_(
                    'Seule la console serveur (uid 1) peut modifier le compte technique SUPERUSER_ID.'
                ))

            # Before binding, a non-bootstrap Primary Security Admin may not mutate the bootstrap admin or
            # SUPERUSER_ID. Once bound, the active Primary Owner may manage (e.g. disable) the bootstrap account.
            if self.env.uid != SUPERUSER_ID and not settings_model._is_bootstrap_admin_record(self.env.user):
                holders = settings_model.sudo()._active_primary_owner_holders()
                if self.env.uid not in holders.ids:
                    for target in self.sudo():
                        if settings_model._is_bootstrap_admin_record(target):
                            raise AccessError(_(
                                'Only bootstrap administrator may modify the bootstrap recovery account.'
                            ))

        if self.env.uid != SUPERUSER_ID:
            identity_or_sec_change = _has_security_user_fields(vals) or bool(
                _PRIMARY_OWNER_IDENTITY_FIELDS & vals.keys()
            )
            if identity_or_sec_change:
                holders = settings_model.sudo()._active_primary_owner_holders()
                if holders and (set(self.ids) & set(holders.ids)):
                    self._alter3d_assert_primary_owner_mutation_allowed()
            if 'group_ids' in vals and self._alter3d_group_commands_change_primary_owner(self, vals['group_ids']):
                self._alter3d_assert_primary_owner_mutation_allowed()
            if vals.get('partner_id'):
                holders = settings_model.sudo()._active_primary_owner_holders()
                if holders and vals['partner_id'] in holders.sudo().mapped('partner_id').ids:
                    self._alter3d_assert_primary_owner_mutation_allowed()
        prev_depth = getattr(_USER_WRITE_STATE, 'depth', 0)
        _USER_WRITE_STATE.depth = prev_depth + 1
        try:
            target = self.sudo() if security_edit else self
            res = super(ResUsers, target).write(vals)

            # Keep active default company_id consistent when company_ids grants are narrowed.
            if 'company_ids' in vals:
                for user in self.sudo():
                    if user.company_ids and user.company_id not in user.company_ids:
                        super(ResUsers, user).write({'company_id': user.company_ids[0].id})
        finally:
            _USER_WRITE_STATE.depth = prev_depth

        if security_edit:
            self._clear_user_security_caches()
            if self.env.registry.ready:
                audit_model = self.env['alter3d.audit.log']
                for user in self.sudo():
                    company = user.company_id or (user.company_ids[:1]) or self.env.company
                    if not company:
                        continue
                    if 'active' in vals:
                        code = 'USER_ENABLED' if vals['active'] else 'USER_DISABLED'
                        summary = 'User account enabled' if vals['active'] else 'User account disabled'
                    elif 'company_ids' in vals:
                        code = 'USER_COMPANY_GRANTS_CHANGED'
                        summary = 'User company grants updated'
                    elif 'group_ids' in vals or 'role' in vals:
                        code = 'USER_ROLES_CHANGED'
                        summary = 'User role assignments updated'
                    else:
                        code = 'USER_UPDATED'
                        summary = 'User security profile updated'
                    audit_model.log_event(
                        company=company,
                        event_code=code,
                        summary=summary,
                        res_model='res.users',
                        res_id=user.id,
                        details={
                            'target_user_id': user.id,
                            'target_login': user.login,
                            'active': user.active,
                            'company_ids': user.company_ids.ids,
                            'group_count': len(user.group_ids),
                        },
                    )
        return res

    def unlink(self):
        """P1-04: Block generic user deletion for every actor, including admin and SUPERUSER_ID."""
        raise AccessError(_(
            'Deleting user accounts is permanently disabled (P1-04). '
            'Disable the user account (active=False) instead.'
        ))


class ResGroups(models.Model):
    """P1-02: Guard membership writes on ALTER3D and system groups from the group side too."""

    _inherit = 'res.groups'

    def write(self, vals):
        if {'user_ids', 'all_user_ids', 'implied_ids', 'implied_by_ids'} & vals.keys():
            ext_ids = self.sudo()._get_external_ids()
            is_protected_group = any(
                any(
                    xid.startswith(('alter3d_core.', 'alter3d_security.'))
                    or xid in ('base.group_system', 'base.group_erp_manager')
                    for xid in ext_ids.get(gid, ())
                )
                for gid in self.ids
            )
            if is_protected_group:
                self.env['alter3d.security.settings']._assert_security_admin(
                    'ALTER3D group membership administration'
                )
        res = super().write(vals)
        if {'user_ids', 'all_user_ids', 'implied_ids', 'implied_by_ids'} & vals.keys():
            self.env['ir.model.access'].call_cache_clearing_methods()
            self.env.registry.clear_cache()
        return res


class ResUsersDeletion(models.Model):
    """P1-04: Disable user deletion queue alongside res.users.unlink."""

    _inherit = 'res.users.deletion'

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(_('User account deletion requests are disabled by ALTER3D policy (P1-04).'))

    @api.model
    def _gc_portal_users(self, batch_size=50):
        return None
