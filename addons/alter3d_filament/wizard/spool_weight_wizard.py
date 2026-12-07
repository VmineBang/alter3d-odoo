from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from odoo.addons.alter3d_inventory.models.stock_warehouse_request import _authorized_stock_cursor
from ..models.filament_spool import _SPOOL_TOKEN


class Alter3dSpoolWeightWizard(models.TransientModel):
    """R-16: 1-Click Update Spool Weight wizard for workshop scale checks."""

    _name = 'alter3d.spool.weight.wizard'
    _description = 'ALTER3D 1-Click Update Spool Weight Wizard'
    _inherit = ['alter3d.company.validator.mixin']
    _check_company_auto = True

    spool_id = fields.Many2one(
        'alter3d.filament.spool',
        string='Filament Spool',
        required=True,
        check_company=True,
        ondelete='cascade',
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        related='spool_id.company_id',
        store=True,
        readonly=True,
    )
    input_mode = fields.Selection(
        selection=[
            ('gross_scale', 'Scale Gross Weight (Spool + Filament g)'),
            ('net_grams', 'Direct Net Filament (g)'),
        ],
        string='Measurement Type',
        required=True,
        default='gross_scale',
    )
    measured_weight_grams = fields.Float(
        string='Measured Weight (g)',
        digits=(12, 0),
        required=True,
    )
    reason_tag = fields.Selection(
        selection=[
            ('scale_sync', 'Routine Scale Check'),
            ('purge_poop_sync', 'AMS Purge / Poop Chute Sync'),
            ('tangle_trim', 'Tangled / Brittle End Trimmed'),
            ('moisture_scrap', 'Moisture / Degraded Filament'),
        ],
        string='Reason Tag',
        required=True,
        default='scale_sync',
    )
    notes = fields.Char(string='Optional Note')
    preview_net_grams = fields.Float(
        string='Resulting Net Filament (g)',
        digits=(12, 0),
        compute='_compute_preview_net_grams',
    )

    @api.depends('spool_id', 'input_mode', 'measured_weight_grams')
    def _compute_preview_net_grams(self):
        for wiz in self:
            if not wiz.spool_id:
                wiz.preview_net_grams = 0.0
            elif wiz.input_mode == 'gross_scale':
                wiz.preview_net_grams = round(float(wiz.measured_weight_grams or 0.0) - float(wiz.spool_id.tare_weight_grams or 0.0), 0)
            else:
                wiz.preview_net_grams = round(float(wiz.measured_weight_grams or 0.0), 0)

    def action_apply_weight_update(self):
        """Apply scale weight update atomically and log to alter3d.audit.log."""
        self.ensure_one()
        spool = self.spool_id
        spool._assert_workshop_spool_actor()

        self.env.cr.execute(
            'SELECT state, remaining_grams, tare_weight_grams, unit_cost_per_g '
            'FROM alter3d_filament_spool WHERE id = %s FOR UPDATE',
            (spool.id,),
        )
        row = self.env.cr.fetchone()
        if not row:
            raise ValidationError(_('Spool not found.'))
        old_state, old_rem, tare_g, cost_per_g = row[0], round(float(row[1] or 0.0), 0), round(float(row[2] or 0.0), 0), float(row[3] or 0.0)

        if self.input_mode == 'gross_scale':
            new_net = round(float(self.measured_weight_grams) - tare_g, 0)
        else:
            new_net = round(float(self.measured_weight_grams), 0)

        if new_net < 0.0:
            raise ValidationError(_(
                'Resulting net filament weight (%.2fg) cannot be negative (check empty spool tare weight %.2fg).'
            ) % (new_net, tare_g))

        user = self.env.user
        is_owner_or_mgr = (
            self.env.uid == SUPERUSER_ID
            or user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        )
        allowed_upward = old_rem + max(15.0, round(old_rem * 0.10, 4))
        init_cap = float(spool.sudo().initial_net_grams or 0.0)
        if not is_owner_or_mgr:
            if old_state == 'depleted':
                raise AccessError(_(
                    'Only an Operational Owner or Manager can reactivate a depleted (0g) spool via weight correction.'
                ))
            if new_net > allowed_upward + 1e-6 or (init_cap > 0.0 and new_net > init_cap + 1e-6):
                raise AccessError(_(
                    'Increasing spool net weight beyond R-16 scale tolerance or initial spool capacity requires Owner/Manager approval.'
                ))

        new_state = old_state
        if new_net <= 1e-6:
            new_net = 0.0
            if old_state in ('active', 'sealed'):
                new_state = 'depleted'
        elif old_state == 'depleted':
            new_state = 'active'

        wh = spool.sudo().warehouse_id
        wh.alter3d_ensure_zones()
        open_loc = wh.alter3d_open_spools_loc_id or wh.lot_stock_id
        target_loc = open_loc if old_state != 'sealed' else (spool.sudo().location_id or wh.lot_stock_id)
        Quant = self.env['stock.quant'].sudo()
        StockReq = self.env['alter3d.stock.request']
        avail_uom = float(
            Quant._get_available_quantity(
                spool.product_id.sudo(), target_loc, lot_id=spool.lot_id.sudo(), strict=True
            )
        )

        if new_net < old_rem - 1e-6:
            delta_g = round(old_rem - new_net, 0)
            needed_uom = spool._grams_to_product_uom_qty(delta_g)
            if avail_uom < needed_uom - 1e-6:
                raise ValidationError(_(
                    'Insufficient native stock on lot %(lot)s in "%(loc)s" to deduct %(grams).0fg on spool %(spool)s '
                    '(available: %(avail).4f, required: %(req).4f %(uom)s).'
                ) % {
                    'lot': spool.lot_id.display_name,
                    'loc': target_loc.display_name,
                    'spool': spool.name,
                    'grams': delta_g,
                    'avail': avail_uom,
                    'req': needed_uom,
                    'uom': spool.product_id.sudo().uom_id.display_name,
                })
            sink_loc = self.env['stock.location'].sudo().search([
                ('company_id', '=', spool.company_id.id),
                ('usage', '=', 'inventory'),
            ], limit=1) or spool._get_or_create_production_sink_location()
            move_qty = min(avail_uom, needed_uom) if avail_uom < needed_uom else needed_uom
            if move_qty > 0.0:
                StockReq._post_authorized_production_move(
                    company=spool.company_id,
                    product=spool.product_id.sudo(),
                    qty=move_qty,
                    location_src=target_loc,
                    location_dest=sink_loc,
                    lot=spool.lot_id.sudo(),
                    job_ref=f'SCALE-{spool.name}',
                )
        elif new_net > old_rem + 1e-6:
            target_net_uom = spool._grams_to_product_uom_qty(new_net)
            if avail_uom < target_net_uom - 1e-6:
                is_owner = (
                    self.env.uid == SUPERUSER_ID
                    or user.has_group('alter3d_security.group_alter3d_owner')
                )
                if not is_owner:
                    raise AccessError(_(
                        'Increasing spool weight above native lot stock requires Operational Owner approval.'
                    ))
                ctx_auth = {
                    'inventory_mode': True,
                    'allowed_company_ids': [spool.company_id.id],
                }
                with _authorized_stock_cursor(self.env.cr):
                    QuantCo = Quant.with_company(spool.company_id).with_context(**ctx_auth)
                    quant = QuantCo._gather(
                        spool.product_id.sudo(), target_loc, lot_id=spool.lot_id.sudo(), strict=True
                    )
                    if quant:
                        quant[0].write({'inventory_quantity': target_net_uom})
                        quant[0].action_apply_inventory()
                    else:
                        created_q = QuantCo.create({
                            'product_id': spool.product_id.id,
                            'location_id': target_loc.id,
                            'lot_id': spool.lot_id.id,
                            'inventory_quantity': target_net_uom,
                        })
                        created_q.action_apply_inventory()

        guarded_vals = {
            'remaining_grams': new_net,
            'state': new_state,
        }
        if new_state == 'active' and old_state == 'depleted' and open_loc:
            guarded_vals['location_id'] = open_loc.id
        spool._write_spool_guarded(guarded_vals, _token=_SPOOL_TOKEN)
        self.env['alter3d.audit.log'].log_event(
            company=spool.company_id,
            event_code='SPOOL_WEIGHT_UPDATED',
            summary=f'Spool {spool.name} weight updated ({old_rem:.2f}g -> {new_net:.2f}g)',
            res_model=spool._name,
            res_id=spool.id,
            details={
                'spool_ref': spool.name,
                'old_remaining_grams': old_rem,
                'new_remaining_grams': new_net,
                'reason_tag': self.reason_tag,
                'unit_cost_value_after': round(new_net * cost_per_g, 2),
            },
        )
        return {'type': 'ir.actions.act_window_close'}
