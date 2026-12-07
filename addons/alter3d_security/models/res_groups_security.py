from odoo import SUPERUSER_ID, _, api, models
from odoo.exceptions import AccessError

_HOLDER_FIELDS = frozenset({'user_ids', 'all_user_ids', 'users'})
_IMPLICATION_FIELDS = frozenset({'implied_ids', 'implied_by_ids'})
_PRIMARY_OWNER_GROUP_XMLID = 'alter3d_security.group_alter3d_primary_owner'
_SYSTEM_GROUP_XMLIDS = ('base.group_system', 'base.group_erp_manager')


def _extract_command_ids(commands):
    """Collect every group ID referenced by an x2many command list."""
    ids = set()
    for cmd in commands or ():
        if isinstance(cmd, int):
            ids.add(cmd)
        elif isinstance(cmd, (list, tuple)) and cmd:
            op = cmd[0]
            if op in (1, 2, 3, 4) and len(cmd) > 1 and isinstance(cmd[1], int):
                ids.add(cmd[1])
            elif op == 6 and len(cmd) > 2:
                ids.update(i for i in (cmd[2] or ()) if isinstance(i, int))
    return ids


def _commands_imply_group(env, commands, target_group):
    """True when any group referenced by `commands` is or transitively implies `target_group`."""
    ref_ids = _extract_command_ids(commands)
    if not ref_ids:
        return False
    if target_group.id in ref_ids:
        return True
    return target_group in env['res.groups'].sudo().browse(list(ref_ids)).all_implied_ids


class ResGroups(models.Model):
    """Group-side doors (user_ids, implied_ids) obey the same Primary Owner rule as res.users.

    The check runs before the write, on committed state: a rolled back write must never leave
    a registry-level group definition cache that still carries the refused implication.
    """

    _inherit = 'res.groups'

    @api.private
    def _alter3d_touches_group(self, vals, target):
        """True when writing `vals` on these groups would make `target` reach more users or more groups."""
        if not target:
            return False
        if _HOLDER_FIELDS & vals.keys() and target in self.all_implied_ids:
            return True
        if _IMPLICATION_FIELDS & vals.keys():
            if target in self.all_implied_ids:
                return True
            if any(_commands_imply_group(self.env, vals.get(name), target) for name in _IMPLICATION_FIELDS):
                return True
        return False

    @api.private
    def _alter3d_system_groups(self):
        groups = self.env['res.groups']
        for xmlid in _SYSTEM_GROUP_XMLIDS:
            groups |= self.env.ref(xmlid, raise_if_not_found=False) or self.env['res.groups']
        return groups

    @api.private
    def _alter3d_assert_system_group_mutation_allowed(self):
        """Only who may hand system rights to a user may widen who reaches base.group_system/erp_manager.

        This is the group-side twin of `res.users._forbid_system_escalation`, so both doors share one rule
        (`_alter3d_can_grant_system_groups`): once a Primary Owner holds the group, that holder alone; before
        any holder exists, the bootstrap admin alone. A bound-but-unpromoted security admin or an Access
        Rights manager can no longer make a carrier group before the bind.
        """
        if not self.env['res.users']._alter3d_can_grant_system_groups():
            raise AccessError(_(
                'Seul le Propriétaire Principal lié (ou, avant la liaison, le compte de secours) peut accorder '
                'les rôles système Odoo.'
            ))

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.uid != SUPERUSER_ID:
            primary = self.env.ref(_PRIMARY_OWNER_GROUP_XMLID, raise_if_not_found=False)
            if primary and any(
                _commands_imply_group(self.env, vals.get('implied_ids'), primary) for vals in vals_list
            ):
                self.env['res.users']._alter3d_assert_primary_owner_mutation_allowed()
            if any(
                _commands_imply_group(self.env, vals.get('implied_ids'), system_group)
                for vals in vals_list
                for system_group in self._alter3d_system_groups()
            ):
                self._alter3d_assert_system_group_mutation_allowed()
        return super().create(vals_list)

    def write(self, vals):
        if self.env.uid != SUPERUSER_ID:
            primary = self.env.ref(_PRIMARY_OWNER_GROUP_XMLID, raise_if_not_found=False)
            if self._alter3d_touches_group(vals, primary):
                self.env['res.users']._alter3d_assert_primary_owner_mutation_allowed()
            if any(self._alter3d_touches_group(vals, grp) for grp in self._alter3d_system_groups()):
                self._alter3d_assert_system_group_mutation_allowed()
        return super().write(vals)
