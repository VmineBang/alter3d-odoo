from odoo import _, api, fields, models
from odoo.exceptions import AccessError

from odoo.addons.alter3d_print_engine.models.print_cost_profile import COST_GROUPS_CSV


class Alter3dMoldConsumption(models.Model):
    """P9-02 & R-17: Append-only silicone/sheet/FRP consumption & real-time waste scrap ledger."""

    _name = 'alter3d.mold.consumption'
    _description = 'ALTER3D Mold Material Consumption & Waste Event'
    _inherit = ['alter3d.company.validator.mixin', 'alter3d.cost.privacy.mixin']
    _check_company_auto = True
    _order = 'id desc'

    _alter3d_cost_fields = frozenset({
        'unit_cost_per_g_snapshot',
        'cost_snapshot_dzd',
    })

    name = fields.Char(string='Event Ref', required=True, readonly=True, default='New')
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        readonly=True,
        index=True,
        ondelete='restrict',
    )
    currency_id = fields.Many2one(
        'res.currency',
        required=True,
        readonly=True,
        default=lambda self: self.env.company.currency_id or self.env.ref('base.DZD'),
    )
    mold_job_id = fields.Many2one(
        'alter3d.mold.job',
        string='Mold Job',
        required=True,
        readonly=True,
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    material_role = fields.Selection(
        selection=[
            ('primary_polymer', 'Primary Silicone / Sheet / Resin'),
            ('secondary_frp', 'Secondary Fiberglass (FRP) Shell'),
            ('waste_scrap', 'Real-Time Spilled / Failed Waste Scrap (R-17)'),
            ('finished_receipt', 'Finished Mold Stock Receipt'),
        ],
        string='Role',
        required=True,
        readonly=True,
        default='primary_polymer',
    )
    product_id = fields.Many2one(
        'product.product',
        string='Material / Mold Item',
        required=True,
        readonly=True,
        check_company=True,
        ondelete='restrict',
    )
    lot_id = fields.Many2one(
        'stock.lot',
        string='Lot / Batch',
        readonly=True,
        check_company=True,
        ondelete='restrict',
    )
    quantity_grams = fields.Float(string='Quantity (g or units)', digits=(12, 4), required=True, readonly=True)
    is_waste = fields.Boolean(string='Waste / Scrap (R-17)', default=False, readonly=True)
    reason = fields.Char(string='Reason / Note', readonly=True)
    unit_cost_per_g_snapshot = fields.Float(
        string='Unit Cost Snapshot (DA)',
        digits=(12, 6),
        readonly=True,
        groups=COST_GROUPS_CSV,
    )
    cost_snapshot_dzd = fields.Monetary(
        string='Cost Snapshot (DA)',
        currency_field='currency_id',
        readonly=True,
        groups=COST_GROUPS_CSV,
    )
    stock_picking_id = fields.Many2one(
        'stock.picking',
        string='Native Stock Move',
        readonly=True,
        check_company=True,
        ondelete='restrict',
    )
    recorded_by = fields.Many2one('res.users', string='Recorded By', readonly=True, check_company=True)
    recorded_at = fields.Datetime(string='Recorded At', required=True, default=fields.Datetime.now, readonly=True)

    _qty_positive = models.Constraint(
        'CHECK (quantity_grams > 0)',
        'Mold consumption or receipt quantity must be strictly positive.',
    )

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            raise AccessError(_('Mold consumption ledger rows can only be created via authorized mold job actions.'))
        seq = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = seq.next_by_code('alter3d.mold.consumption') or 'MCON/NEW'
        return super().create(vals_list)

    def write(self, vals):
        raise AccessError(_('Mold consumption and waste ledger entries are strictly immutable.'))

    def unlink(self):
        raise AccessError(_('Mold consumption and waste ledger entries cannot be deleted.'))
