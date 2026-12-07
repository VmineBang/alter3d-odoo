from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


class ResCompany(models.Model):
    """Repair quote Owner-approval threshold (Owner-only policy field)."""

    _inherit = 'res.company'

    alter3d_repair_owner_threshold = fields.Monetary(
        string='Repair Quote Owner Approval Threshold',
        currency_field='currency_id',
        default=50000.0,
        help='Customer printer repair quotes at or above this amount need an Operational Owner approval.',
    )

    @api.constrains('alter3d_repair_owner_threshold')
    def _check_alter3d_repair_threshold(self):
        for company in self:
            if company.alter3d_repair_owner_threshold <= 0.0:
                raise ValidationError(_('Repair Owner approval threshold must be positive.'))

    def write(self, vals):
        if 'alter3d_repair_owner_threshold' in vals:
            if self.env.registry.ready and not self.env.su and self.env.uid != SUPERUSER_ID:
                if not self.env.user.has_group('alter3d_security.group_alter3d_owner'):
                    raise AccessError(_('Only an Operational Owner may change the repair approval threshold.'))
        return super().write(vals)
