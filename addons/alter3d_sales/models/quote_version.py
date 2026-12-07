from odoo import _, api, fields, models
from odoo.exceptions import AccessError


class Alter3dQuoteVersion(models.Model):
    """R-13: immutable V1/V2/V3 snapshot stored automatically on Send and Approve."""

    _name = 'alter3d.quote.version'
    _description = 'ALTER3D Quote Version Snapshot'
    _inherit = ['alter3d.company.validator.mixin']
    _check_company_auto = True
    _order = 'order_id, version_no desc, id desc'

    order_id = fields.Many2one(
        'sale.order', string='Quotation', required=True, index=True, ondelete='restrict', check_company=True,
    )
    company_id = fields.Many2one(related='order_id.company_id', store=True, index=True)
    currency_id = fields.Many2one(related='order_id.currency_id', store=True)
    version_no = fields.Integer(string='Version', required=True, readonly=True)
    version_label = fields.Char(string='Label', compute='_compute_version_label', store=True)
    event = fields.Selection(
        selection=[('sent', 'Sent'), ('approved', 'Approved')], string='Event', required=True, readonly=True,
    )
    content_hash = fields.Char(string='Content Hash (SHA-256)', size=64, required=True, readonly=True)
    snapshot_json = fields.Text(string='Snapshot', required=True, readonly=True)
    amount_untaxed = fields.Monetary(currency_field='currency_id', readonly=True)
    amount_total = fields.Monetary(currency_field='currency_id', readonly=True)
    created_by = fields.Many2one('res.users', string='Created By', readonly=True, ondelete='restrict')
    created_at = fields.Datetime(string='Created At', readonly=True)

    _version_event_uniq = models.Constraint(
        'unique (order_id, version_no, event)',
        'This quote already stores that event for the given version.',
    )

    @api.depends('version_no')
    def _compute_version_label(self):
        for rec in self:
            rec.version_label = 'V%s' % rec.version_no

    def write(self, vals):
        raise AccessError(_('Quote version snapshots are immutable.'))

    def unlink(self):
        raise AccessError(_('Quote version snapshots can never be deleted.'))
