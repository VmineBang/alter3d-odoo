from odoo import api, fields, models

from .launch_campaign import format_algiers_datetime


_LAUNCH_TICKET_GROUPS = (
    'alter3d_security.group_alter3d_owner,'
    'alter3d_security.group_alter3d_manager,'
    'alter3d_security.group_alter3d_sales'
)


class ResPartnerLaunchTicket(models.Model):
    """Ticket de lancement summary on the client record for Owner, Manager and Sales."""

    _inherit = 'res.partner'

    alter3d_launch_entry_ids = fields.One2many(
        'alter3d.launch.entry',
        'partner_id',
        string='Launch Ticket Entries',
        readonly=True,
        groups='alter3d_security.group_alter3d_owner,alter3d_security.group_alter3d_manager',
    )
    alter3d_has_launch_ticket = fields.Boolean(
        string='Has Launch Ticket',
        compute='_compute_alter3d_launch_ticket',
        groups=_LAUNCH_TICKET_GROUPS,
    )
    alter3d_launch_ticket_code = fields.Char(
        string='Ticket Code',
        compute='_compute_alter3d_launch_ticket',
        groups=_LAUNCH_TICKET_GROUPS,
    )
    alter3d_launch_ticket_percent = fields.Integer(
        string='Ticket Discount (%)',
        compute='_compute_alter3d_launch_ticket',
        groups=_LAUNCH_TICKET_GROUPS,
    )
    alter3d_launch_ticket_issued_at = fields.Datetime(
        string='Ticket Issued At',
        compute='_compute_alter3d_launch_ticket',
        groups=_LAUNCH_TICKET_GROUPS,
    )
    alter3d_launch_ticket_expires_at = fields.Datetime(
        string='Ticket Expires At',
        compute='_compute_alter3d_launch_ticket',
        groups=_LAUNCH_TICKET_GROUPS,
    )
    alter3d_launch_ticket_expiry_label = fields.Char(
        string='Expiry (Algiers Time)',
        compute='_compute_alter3d_launch_ticket',
        groups=_LAUNCH_TICKET_GROUPS,
    )
    alter3d_launch_ticket_status = fields.Selection(
        selection=[
            ('available', 'Available'),
            ('reserved', 'Reserved on quotation'),
            ('redeemed', 'Redeemed'),
            ('expired', 'Expired'),
            ('inactive', 'Inactive'),
        ],
        string='Ticket Status',
        compute='_compute_alter3d_launch_ticket',
        groups=_LAUNCH_TICKET_GROUPS,
    )

    def _compute_alter3d_launch_ticket(self):
        Entry = self.env['alter3d.launch.entry'].sudo()
        for partner in self:
            entry = Entry.browse()
            if isinstance(partner.id, int) and partner.company_id:
                entry = Entry.search([
                    ('partner_id', '=', partner.id),
                    ('company_id', '=', partner.company_id.id),
                    ('coupon_id', '!=', False),
                ], order='issued_at desc, id desc', limit=1)
            coupon = entry.coupon_id
            partner.alter3d_has_launch_ticket = bool(coupon)
            partner.alter3d_launch_ticket_code = coupon.code or False
            partner.alter3d_launch_ticket_percent = int(entry.discount_pct or 0)
            partner.alter3d_launch_ticket_issued_at = entry.issued_at or False
            partner.alter3d_launch_ticket_expires_at = coupon.date_end or False
            partner.alter3d_launch_ticket_expiry_label = (
                format_algiers_datetime(coupon.date_end, 'fr') if coupon else False
            )
            partner.alter3d_launch_ticket_status = coupon.redemption_state if coupon else False

    @api.model
    def alter3d_get_launch_ticket_summary(self, partner_id):
        """Scoped read used by the staff mobile client detail (same groups as the form section)."""
        partner = self.browse(int(partner_id))
        partner.check_access('read')
        if not self.env.su and not any(self.env.user.has_group(g) for g in _LAUNCH_TICKET_GROUPS.split(',')):
            return {}
        if not partner.alter3d_has_launch_ticket:
            return {'has_ticket': False}
        return {
            'has_ticket': True,
            'code': partner.alter3d_launch_ticket_code,
            'percent': partner.alter3d_launch_ticket_percent,
            'issued_at': fields.Datetime.to_string(partner.alter3d_launch_ticket_issued_at),
            'expires_at': fields.Datetime.to_string(partner.alter3d_launch_ticket_expires_at),
            'expiry_label': partner.alter3d_launch_ticket_expiry_label,
            'status': partner.alter3d_launch_ticket_status,
        }
