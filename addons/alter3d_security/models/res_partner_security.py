from odoo import SUPERUSER_ID, models


_PRIMARY_OWNER_PARTNER_FIELDS = frozenset({
    'email',
    'email_normalized',
    'active',
    'company_id',
    'parent_id',
    'user_ids',
    'phone',
    'mobile',
    'signup_type',
    'signup_token',
    'signup_expiration',
})


class ResPartner(models.Model):
    """The contact card of a Primary Owner is part of the account: its email receives password resets."""

    _inherit = 'res.partner'

    def _alter3d_assert_not_primary_owner_partner(self):
        """Refuse a non-privileged caller touching the partner of an active Primary Owner holder."""
        if self.env.su or self.env.uid == SUPERUSER_ID or not self.ids:
            return
        linked_users = self.sudo().user_ids
        if not linked_users:
            return
        holders = self.env['alter3d.security.settings'].sudo()._active_primary_owner_holders()
        if linked_users & holders:
            self.env['res.users']._alter3d_assert_primary_owner_mutation_allowed()

    def write(self, vals):
        if _PRIMARY_OWNER_PARTNER_FIELDS & vals.keys():
            self._alter3d_assert_not_primary_owner_partner()
        return super().write(vals)

    def unlink(self):
        self._alter3d_assert_not_primary_owner_partner()
        return super().unlink()

    def _get_signup_url(self):
        """Non-holders cannot read a live signed signup/reset URL for an active Primary Owner."""
        self._alter3d_assert_not_primary_owner_partner()
        return super()._get_signup_url()

    def _get_signup_url_for_action(self, *args, **kwargs):
        """Non-holders cannot mint a signed signup/reset URL for an active Primary Owner via _get_signup_url_for_action."""
        self._alter3d_assert_not_primary_owner_partner()
        return super()._get_signup_url_for_action(*args, **kwargs)

    def _generate_signup_token(self, expiration=None):
        """Non-holders cannot mint an HMAC signup/reset token for an active Primary Owner."""
        self._alter3d_assert_not_primary_owner_partner()
        return super()._generate_signup_token(expiration=expiration)
