from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

_PROTECTED_FIELDS = frozenset({
    'alter3d_owner_approved_by',
    'alter3d_owner_approved_at',
    'alter3d_owner_approved_amount',
})


class PurchaseOrder(models.Model):
    """R-11 / D-5: purchase orders at or above the company threshold need an Operational Owner approval."""

    _inherit = 'purchase.order'

    alter3d_owner_approved_by = fields.Many2one(
        'res.users', string='Owner Approved By', readonly=True, copy=False, ondelete='restrict',
    )
    alter3d_owner_approved_at = fields.Datetime(string='Owner Approved At', readonly=True, copy=False)
    alter3d_owner_approved_amount = fields.Monetary(
        string='Owner Approved Total',
        currency_field='company_currency_id',
        readonly=True,
        copy=False,
        help='Order total (company currency) covered by the Owner approval; increasing the order needs a new approval.',
    )
    alter3d_requires_owner_approval = fields.Boolean(
        string='Requires Owner Approval',
        compute='_compute_alter3d_requires_owner_approval',
    )
    alter3d_reception_count = fields.Integer(
        string='Bons de Réception',
        compute='_compute_alter3d_reception_count',
    )

    @api.depends('amount_total_cc', 'company_id.alter3d_po_owner_threshold')
    def _compute_alter3d_requires_owner_approval(self):
        for order in self:
            order.alter3d_requires_owner_approval = (
                order.amount_total_cc >= order.company_id.alter3d_po_owner_threshold
            )

    @api.depends('picking_ids')
    def _compute_alter3d_reception_count(self):
        for order in self:
            pickings = order.picking_ids if 'picking_ids' in order._fields else self.env['stock.picking']
            order.alter3d_reception_count = len(pickings)

    @api.private
    def _alter3d_write_approval(self, vals):
        """Single internal door for approval metadata (bypasses this class's RPC write guard)."""
        return super(PurchaseOrder, self).write(vals)

    @api.private
    def _alter3d_assert_owner_gate(self):
        for order in self:
            threshold = order.company_id.alter3d_po_owner_threshold
            total = order.amount_total_cc
            if total < threshold:
                continue
            approved = order.alter3d_owner_approved_amount
            if not order.alter3d_owner_approved_by or approved + 0.005 < total:
                raise ValidationError(_(
                    'Purchase orders at or above %(threshold)s (tax included) need an Operational Owner approval '
                    'covering the current total before they can be confirmed.'
                ) % {'threshold': order.company_id.currency_id.format(threshold)})

    @api.constrains('state', 'amount_total_cc', 'alter3d_owner_approved_amount')
    def _check_alter3d_owner_gate(self):
        self.filtered(lambda po: po.state == 'purchase')._alter3d_assert_owner_gate()

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if _PROTECTED_FIELDS & set(vals):
                raise AccessError(_('Owner approval metadata can only be set through the approval button.'))
        return super().create(vals_list)

    def write(self, vals):
        if _PROTECTED_FIELDS & set(vals):
            raise AccessError(_('Owner approval metadata can only be set through the approval button.'))
        if vals.get('state') == 'purchase':
            self.filtered(lambda po: po.state != 'purchase')._alter3d_assert_owner_gate()
        return super().write(vals)

    def button_confirm(self):
        self.filtered(lambda po: po.state in ('draft', 'sent'))._alter3d_assert_owner_gate()
        return super().button_confirm()

    def action_alter3d_owner_approve(self):
        """1-click Operational Owner approval of the current order total."""
        settings = self.env['alter3d.security.settings']
        for order in self:
            settings._assert_operational_owner(order.company_id)
            if order.state not in ('draft', 'sent', 'to approve', 'purchase'):
                raise ValidationError(_('Only open purchase orders can be approved.'))
            if order.amount_total_cc <= 0:
                raise ValidationError(_('Cannot approve an order with a zero total.'))
            order._alter3d_write_approval({
                'alter3d_owner_approved_by': self.env.user.id,
                'alter3d_owner_approved_at': fields.Datetime.now(),
                'alter3d_owner_approved_amount': order.amount_total_cc,
            })
            self.env['alter3d.audit.log'].log_event(
                company=order.company_id,
                event_code='PO_OWNER_APPROVED',
                summary='Purchase order approved by Operational Owner',
                res_model=order._name,
                res_id=order.id,
                details={'order': order.name, 'approved_total': float(order.amount_total_cc)},
            )
        return True

    @api.private
    def _alter3d_assert_po_company_reader(self):
        self.ensure_one()
        self.check_access('read')
        if not self.env.su and self.company_id:
            if self.company_id.id not in self.env.companies.ids or self.company_id.id not in self.env.user.company_ids.ids:
                raise AccessError(_('Cross-company purchase document access is forbidden.'))

    def action_view_bon_reception(self):
        """1-click button opening linked incoming stock receptions (Bons de Réception)."""
        self.ensure_one()
        self._alter3d_assert_po_company_reader()
        pickings = self.picking_ids if 'picking_ids' in self._fields else self.env['stock.picking']
        action = {
            'name': _('Bon de Réception'),
            'type': 'ir.actions.act_window',
            'res_model': 'stock.picking',
            'context': {
                'default_purchase_id': self.id,
                'default_partner_id': self.partner_id.id,
                'default_company_id': self.company_id.id,
                'default_origin': self.name,
            },
        }
        if len(pickings) == 1:
            action.update({
                'view_mode': 'form',
                'res_id': pickings.id,
            })
        else:
            action.update({
                'view_mode': 'list,form',
                'domain': [('id', 'in', pickings.ids)],
            })
        return action

    def action_download_po_pdf(self):
        """1-click download of Brand SVG Bon de Commande / Demande de Prix PDF."""
        self.ensure_one()
        self._alter3d_assert_po_company_reader()
        xmlid = (
            'purchase.action_report_purchase_order'
            if self.state in ('purchase', 'done')
            else 'purchase.report_purchase_quotation'
        )
        report = self.env.ref(xmlid, raise_if_not_found=False) or self.env.ref('purchase.action_report_purchase_order')
        return report.report_action(self)
