from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from odoo.addons.alter3d_inventory.models.stock_warehouse_request import _authorized_stock_cursor
from odoo.addons.alter3d_maintenance.models.maint_tokens import (
    MANAGER_GROUP,
    OWNER_GROUP,
    PRODUCTION_GROUP,
)
from odoo.addons.alter3d_print_engine.models.print_cost_profile import COST_GROUPS_CSV


BATCH_TOKEN = object()
TRACE_TOKEN = object()

MAX_FRAGRANCE_PCT = 12.0
CANDLE_MOLD_FAMILIES = ('platinum_silicone', 'rigid_clamshell_pc')
BATCH_ROLES = (OWNER_GROUP, MANAGER_GROUP, PRODUCTION_GROUP)

BATCH_STATE_SELECTION = [
    ('draft', 'Draft'),
    ('confirmed', 'Confirmed (MO reserved)'),
    ('curing', 'Poured / Curing'),
    ('ready', 'Ready'),
    ('cancelled', 'Cancelled'),
]

_BATCH_GUARDED_FIELDS = frozenset({
    'state', 'mo_id', 'lot_id', 'produced_at', 'cure_ready_at', 'ready_at',
    'component_cost_dzd', 'waste_cost_dzd', 'confirmed_by', 'produced_by', 'ready_by',
    'total_cost_dzd', 'unit_cost_dzd', 'margin_dzd', 'margin_pct',
})
_DRAFT_ONLY_FIELDS = frozenset({
    'company_id', 'product_id', 'bom_id', 'qty', 'wax_product_id', 'fragrance_product_id',
    'wick_product_id', 'jar_product_id', 'wax_qty', 'fragrance_qty', 'wick_size', 'cure_hours',
    'mold_id', 'mold_pours',
})
_PRE_PRODUCE_FIELDS = frozenset({'waste_wax_qty', 'waste_fragrance_qty'})
_CHATTER_FIELDS = frozenset({
    'message_follower_ids', 'message_ids', 'activity_ids', 'message_main_attachment_id',
})


class Alter3dCandleBatch(models.Model):
    """P11-02..P11-05 Make-to-Stock candle batch wrapping native mrp.bom and mrp.production."""

    _name = 'alter3d.candle.batch'
    _description = 'ALTER3D Candle Make-to-Stock Batch'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'alter3d.cost.privacy.mixin',
        'alter3d.maint.stock.mixin',
        'mail.thread',
        'mail.activity.mixin',
    ]
    _check_company_auto = True
    _order = 'id desc'

    _alter3d_cost_fields = frozenset({
        'component_cost_dzd', 'waste_cost_dzd', 'total_cost_dzd', 'unit_cost_dzd', 'margin_dzd', 'margin_pct',
    })

    name = fields.Char(string='Batch', required=True, copy=False, default='New', index=True)
    company_id = fields.Many2one(
        'res.company', string='Company', required=True, index=True, ondelete='restrict',
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one('res.currency', related='company_id.currency_id')
    state = fields.Selection(
        selection=BATCH_STATE_SELECTION, string='Status', default='draft', required=True,
        readonly=True, copy=False, index=True, tracking=True,
    )
    product_id = fields.Many2one(
        'product.product', string='Candle (finished variant)', required=True, check_company=True,
        ondelete='restrict',
    )
    bom_id = fields.Many2one('mrp.bom', string='Recipe (BOM)', required=True, check_company=True, ondelete='restrict')
    qty = fields.Float(string='Candles Planned', digits='Product Unit', required=True, default=50.0)

    wax_product_id = fields.Many2one('product.product', string='Wax', required=True, check_company=True,
                                     ondelete='restrict')
    fragrance_product_id = fields.Many2one('product.product', string='Fragrance Oil', required=True,
                                           check_company=True, ondelete='restrict')
    wick_product_id = fields.Many2one('product.product', string='Wick', required=True, check_company=True,
                                      ondelete='restrict')
    jar_product_id = fields.Many2one('product.product', string='Jar / Vessel', required=True, check_company=True,
                                     ondelete='restrict')
    wax_qty = fields.Float(string='Wax Load (product unit, e.g. kg)', digits=(12, 4), required=True)
    fragrance_qty = fields.Float(string='Fragrance Load (same unit as wax)', digits=(12, 4), required=True)
    fragrance_pct = fields.Float(
        string='Fragrance Load (%)', digits=(6, 2), compute='_compute_fragrance_pct', store=True,
    )
    wick_size = fields.Selection(
        selection=[
            ('cd_6', 'CD-6'), ('cd_8', 'CD-8'), ('cd_10', 'CD-10'),
            ('eco_6', 'ECO-6'), ('eco_8', 'ECO-8'), ('eco_10', 'ECO-10'),
            ('wood_s', 'Wooden Wick S'), ('wood_m', 'Wooden Wick M'),
        ],
        string='Wick Size', required=True,
    )
    cure_hours = fields.Float(string='Cure Time (hours)', digits=(8, 2), required=True, default=48.0)

    mold_id = fields.Many2one('alter3d.mold.tooling', string='Mold Tooling', check_company=True, ondelete='restrict')
    mold_pours = fields.Integer(string='Pours Counted on Mold', default=1)

    mo_id = fields.Many2one('mrp.production', string='Manufacturing Order', readonly=True, copy=False,
                            check_company=True)
    lot_id = fields.Many2one('stock.lot', string='Finished Lot', readonly=True, copy=False, check_company=True)
    trace_ids = fields.One2many('alter3d.candle.batch.trace', 'batch_id', string='Lot Traceability', readonly=True)
    confirmed_by = fields.Many2one('res.users', string='Confirmed By', readonly=True, copy=False)
    produced_by = fields.Many2one('res.users', string='Poured By', readonly=True, copy=False)
    produced_at = fields.Datetime(string='Poured At', readonly=True, copy=False)
    cure_ready_at = fields.Datetime(string='Cure Complete At', readonly=True, copy=False)
    ready_by = fields.Many2one('res.users', string='Released By', readonly=True, copy=False)
    ready_at = fields.Datetime(string='Released At', readonly=True, copy=False)
    cure_remaining_hours = fields.Float(string='Cure Remaining (h)', digits=(8, 2),
                                        compute='_compute_cure_remaining')

    waste_wax_qty = fields.Float(string='Wax Waste', digits=(12, 4), default=0.0, copy=False)
    waste_fragrance_qty = fields.Float(string='Fragrance Waste', digits=(12, 4), default=0.0, copy=False)
    cure_scrap_qty = fields.Float(string='Cure Scrap (candles)', digits='Product Unit', default=0.0, copy=False)
    good_qty = fields.Float(string='Good Candles', digits='Product Unit', compute='_compute_good_qty', store=True)
    unit_sale_price_dzd = fields.Monetary(string='Unit Sale Price', currency_field='currency_id', default=0.0)
    revenue_dzd = fields.Monetary(string='Expected Revenue', currency_field='currency_id',
                                  compute='_compute_good_qty', store=True)
    note = fields.Text(string='Batch Note')

    # Cost snapshot, margin: Owner, Manager and Finance only (B-01 / B-04).
    component_cost_dzd = fields.Monetary(string='Component Cost Snapshot', currency_field='currency_id',
                                         readonly=True, copy=False, groups=COST_GROUPS_CSV)
    waste_cost_dzd = fields.Monetary(string='Waste Cost Snapshot', currency_field='currency_id',
                                     readonly=True, copy=False, groups=COST_GROUPS_CSV)
    total_cost_dzd = fields.Monetary(string='Total Batch Cost', currency_field='currency_id',
                                     compute='_compute_margin', store=True, groups=COST_GROUPS_CSV)
    unit_cost_dzd = fields.Monetary(string='Cost per Good Candle', currency_field='currency_id',
                                    compute='_compute_margin', store=True, groups=COST_GROUPS_CSV)
    margin_dzd = fields.Monetary(string='Gross Margin', currency_field='currency_id',
                                 compute='_compute_margin', store=True, groups=COST_GROUPS_CSV)
    margin_pct = fields.Float(string='Gross Margin (%)', digits=(6, 2), compute='_compute_margin', store=True,
                              groups=COST_GROUPS_CSV)

    @api.depends('wax_qty', 'fragrance_qty')
    def _compute_fragrance_pct(self):
        for b in self:
            total = float(b.wax_qty or 0.0) + float(b.fragrance_qty or 0.0)
            b.fragrance_pct = round(float(b.fragrance_qty or 0.0) / total * 100.0, 4) if total > 0.0 else 0.0

    @api.depends('qty', 'cure_scrap_qty', 'unit_sale_price_dzd')
    def _compute_good_qty(self):
        for b in self:
            good = max(0.0, float(b.qty or 0.0) - float(b.cure_scrap_qty or 0.0))
            b.good_qty = good
            b.revenue_dzd = round(good * float(b.unit_sale_price_dzd or 0.0), 2)

    @api.depends('component_cost_dzd', 'waste_cost_dzd', 'good_qty', 'revenue_dzd', 'state')
    def _compute_margin(self):
        for b in self:
            r = b.sudo()
            if r.state in ('curing', 'ready'):
                total = round(float(r.component_cost_dzd or 0.0) + float(r.waste_cost_dzd or 0.0), 2)
                good = float(r.good_qty or 0.0)
                r.total_cost_dzd = total
                r.unit_cost_dzd = round(total / good, 4) if good > 0.0 else 0.0
                r.margin_dzd = round(float(r.revenue_dzd or 0.0) - total, 2)
                r.margin_pct = round(r.margin_dzd / r.revenue_dzd * 100.0, 2) if r.revenue_dzd else 0.0
            else:
                r.total_cost_dzd = r.unit_cost_dzd = r.margin_dzd = r.margin_pct = 0.0

    @api.depends('cure_ready_at', 'state')
    def _compute_cure_remaining(self):
        now = fields.Datetime.now()
        for b in self:
            if b.state == 'curing' and b.cure_ready_at:
                b.cure_remaining_hours = max(0.0, round((b.cure_ready_at - now).total_seconds() / 3600.0, 2))
            else:
                b.cure_remaining_hours = 0.0

    # ------------------------------------------------------------------
    # Constraints
    # ------------------------------------------------------------------
    @api.constrains('fragrance_qty', 'wax_qty')
    def _check_fragrance_load(self):
        for b in self:
            if b.wax_qty <= 0.0:
                raise ValidationError(_('Wax load must be strictly positive.'))
            if b.fragrance_qty < 0.0:
                raise ValidationError(_('Fragrance load cannot be negative.'))
            if round(b.fragrance_pct, 2) > MAX_FRAGRANCE_PCT:
                raise ValidationError(_(
                    'Fragrance load is %(pct).2f%%; the maximum for a candle batch is %(max).0f%%.'
                ) % {'pct': b.fragrance_pct, 'max': MAX_FRAGRANCE_PCT})

    @api.constrains('qty', 'cure_hours', 'waste_wax_qty', 'waste_fragrance_qty', 'cure_scrap_qty', 'mold_pours')
    def _check_quantities(self):
        for b in self:
            if b.qty <= 0.0:
                raise ValidationError(_('Planned candle quantity must be strictly positive.'))
            if b.cure_hours <= 0.0:
                raise ValidationError(_('Cure time must be strictly positive.'))
            if min(b.waste_wax_qty, b.waste_fragrance_qty, b.cure_scrap_qty) < 0.0:
                raise ValidationError(_('Waste and scrap quantities cannot be negative.'))
            if b.cure_scrap_qty > b.qty:
                raise ValidationError(_('Cure scrap cannot exceed the planned candles.'))
            if b.mold_pours < 1:
                raise ValidationError(_('At least one pour must be counted on the mold.'))

    @api.constrains('wax_product_id', 'fragrance_product_id', 'wick_product_id', 'jar_product_id',
                    'product_id', 'bom_id', 'mold_id')
    def _check_recipe_links(self):
        for b in self.sudo():
            products = b.wax_product_id | b.fragrance_product_id | b.wick_product_id | b.jar_product_id
            if len(products) != 4 or b.product_id in products:
                raise ValidationError(_('Wax, fragrance, wick and jar must be four distinct components.'))
            if b.wax_product_id.uom_id != b.fragrance_product_id.uom_id:
                raise ValidationError(_('Wax and fragrance must use the same unit of measure.'))
            if b.product_id.tracking == 'serial':
                raise ValidationError(_('Candle batch product must use Lot or No tracking, not unique Serial numbers.'))
            if b.product_id.company_id != b.company_id or b.bom_id.company_id != b.company_id:
                raise ValidationError(_('Candle product and recipe must belong to the Candle company.'))
            bom = b.bom_id
            if bom.product_id and bom.product_id != b.product_id:
                raise ValidationError(_('The recipe does not produce the selected candle variant.'))
            if bom.product_tmpl_id != b.product_id.product_tmpl_id:
                raise ValidationError(_('The recipe does not produce the selected candle.'))
            bom_products = bom.bom_line_ids.product_id
            missing = products - bom_products
            if missing:
                raise ValidationError(_('The recipe is missing the components: %s.') % ', '.join(
                    missing.mapped('display_name')))
            if b.mold_id and b.mold_id.mold_family not in CANDLE_MOLD_FAMILIES:
                raise ValidationError(_('Only candle silicone or rigid PC clamshell molds can be linked.'))

    # ------------------------------------------------------------------
    # Write boundary
    # ------------------------------------------------------------------
    @api.private
    def _write_batch_guarded(self, vals, _token=None):
        if _token is not BATCH_TOKEN:
            raise AccessError(_('Unauthorized candle batch mutation refused.'))
        return super(Alter3dCandleBatch, self.sudo()).write(vals)

    @api.private
    def _alter3d_assert_gate(self, company):
        comp_s = company.sudo()
        if not comp_s._alter3d_is_candle_company() or not comp_s.alter3d_candles_enabled:
            raise ValidationError(_(
                'Make-to-Stock candle batches are not activated for %s. An Operational Owner must activate them.'
            ) % company.name)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if _BATCH_GUARDED_FIELDS & set(vals) or vals.get('state', 'draft') != 'draft':
                raise AccessError(_('Candle batch state, costs and traceability are set by the workflow only.'))
            company = self.env['res.company'].browse(vals.get('company_id') or self.env.company.id)
            self._alter3d_assert_staff(company, groups=BATCH_ROLES, label='candle batches')
            self._alter3d_assert_gate(company)
            wax_q = float(vals.get('wax_qty') or 0.0)
            frag_q = float(vals.get('fragrance_qty') or 0.0)
            if wax_q <= 0.0:
                raise ValidationError(_('Wax load must be strictly positive.'))
            if frag_q < 0.0:
                raise ValidationError(_('Fragrance load cannot be negative.'))
            if round(frag_q / (wax_q + frag_q) * 100.0, 2) > MAX_FRAGRANCE_PCT:
                raise ValidationError(_('Fragrance load exceeds the maximum %s%% limit.') % int(MAX_FRAGRANCE_PCT))
        seq = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = seq.next_by_code('alter3d.candle.batch') or 'CND/NEW'
        return super().create(vals_list)

    def write(self, vals):
        keys = set(vals)
        if _BATCH_GUARDED_FIELDS & keys:
            raise AccessError(_('Candle batch state, costs and traceability are set by the workflow only.'))
        business = keys - _CHATTER_FIELDS
        if business:
            for b in self:
                self._alter3d_assert_staff(b.company_id, groups=BATCH_ROLES, label='editing candle batches')
                state = b.sudo().state
                if business & _DRAFT_ONLY_FIELDS and state != 'draft':
                    raise AccessError(_('Batch recipe and loads are locked after confirmation.'))
                if business & _PRE_PRODUCE_FIELDS and state not in ('draft', 'confirmed'):
                    raise AccessError(_('Waste is recorded before the pour.'))
                if state in ('ready', 'cancelled'):
                    raise AccessError(_('Closed candle batches are immutable.'))
                if 'cure_scrap_qty' in keys and state not in ('curing',):
                    raise AccessError(_('Cure scrap is recorded while the batch is curing.'))
            if 'company_id' in keys:
                raise AccessError(_('A candle batch cannot change company.'))
        return super().write(vals)

    def unlink(self):
        if any(b.sudo().state != 'draft' for b in self):
            raise AccessError(_('Only draft candle batches can be deleted.'))
        return super().unlink()

    # ------------------------------------------------------------------
    # Workflow
    # ------------------------------------------------------------------
    @api.private
    def _alter3d_lock_state(self, expected):
        self.ensure_one()
        self.env.cr.execute('SELECT id FROM alter3d_candle_batch WHERE id = %s FOR UPDATE', (self.id,))
        self.invalidate_recordset()
        b = self.sudo()
        if b.state not in expected:
            raise ValidationError(_('Batch %(name)s is in state "%(state)s"; this action is not available.') % {
                'name': b.name, 'state': dict(BATCH_STATE_SELECTION).get(b.state)})
        return b

    @api.private
    def _alter3d_audit(self, code, summary, details=None):
        self.ensure_one()
        self.env['alter3d.audit.log'].log_event(
            company=self.company_id, event_code=code, summary=summary,
            res_model=self._name, res_id=self.id, details=dict(details or {}, batch=self.name),
        )

    @api.private
    def _alter3d_component_move(self, mo, product):
        moves = mo.move_raw_ids.filtered(lambda m: m.product_id == product)
        if len(moves) != 1:
            raise ValidationError(_('The recipe must contain exactly one line for %s.') % product.display_name)
        if moves.product_uom != product.uom_id:
            raise ValidationError(_('The recipe line for %s must use the product unit of measure.')
                                  % product.display_name)
        return moves

    def action_confirm(self):
        """Create and confirm the native MO with the batch loads; fails closed if components are short."""
        for batch in self:
            self._alter3d_assert_staff(batch.company_id, groups=BATCH_ROLES, label='confirming candle batches')
            self._alter3d_assert_gate(batch.company_id)
            b = batch._alter3d_lock_state(('draft',))
            if b.mold_id:
                mold = b.mold_id
                if mold.state in ('retired', 'maintenance'):
                    raise ValidationError(_('The selected mold is retired or in maintenance.'))
                if mold.max_cycles > 0 and mold.cycle_count + b.mold_pours > mold.max_cycles:
                    raise ValidationError(_(
                        'Selected mold %(mold)s has insufficient cycles left (%(cur)d + %(add)d > %(max)d).'
                    ) % {'mold': mold.name, 'cur': mold.cycle_count, 'add': b.mold_pours, 'max': mold.max_cycles})
            company = b.company_id
            wh = self._alter3d_main_warehouse(company)
            comp_ids = sorted({
                b.wax_product_id.id, b.fragrance_product_id.id, b.wick_product_id.id, b.jar_product_id.id,
            })
            self.env.cr.execute(
                'UPDATE product_product SET write_date = write_date WHERE id = ANY(%s)',
                (comp_ids,),
                log_exceptions=False,
            )
            with self.env.cr.savepoint():
                mo = self.env['mrp.production'].sudo().with_company(company).create({
                    'product_id': b.product_id.id,
                    'bom_id': b.bom_id.id,
                    'product_qty': b.qty,
                    'product_uom_id': b.product_id.uom_id.id,
                    'company_id': company.id,
                    'picking_type_id': wh.manu_type_id.id,
                    'origin': b.name,
                })
                wax_move = self._alter3d_component_move(mo, b.wax_product_id)
                frag_move = self._alter3d_component_move(mo, b.fragrance_product_id)
                wax_move.product_uom_qty = b.wax_qty
                frag_move.product_uom_qty = b.fragrance_qty
                mo.action_confirm()
                mo.action_assign()
                short = mo.move_raw_ids.filtered(lambda m: m.product_uom_qty > 0 and m.state != 'assigned')
                if short:
                    raise ValidationError(_('Insufficient stock to reserve the components: %s.') % ', '.join(
                        short.mapped('product_id.display_name')))
                b._write_batch_guarded({
                    'state': 'confirmed', 'mo_id': mo.id, 'confirmed_by': self.env.uid,
                }, _token=BATCH_TOKEN)
            batch._alter3d_audit('CANDLE_BATCH_CONFIRMED', 'Candle batch confirmed', {'mo_id': mo.id})
        return True

    @api.private
    def _alter3d_pick_scrap_lot(self, company, product, qty, preferred_lot=False):
        if product.tracking == 'none':
            return False
        wh = self._alter3d_main_warehouse(company)
        Quant = self.env['stock.quant'].sudo()
        if preferred_lot and Quant._get_available_quantity(product, wh.lot_stock_id, lot_id=preferred_lot) >= qty:
            return preferred_lot
        quants = Quant.search([
            ('company_id', '=', company.id),
            ('product_id', '=', product.id),
            ('location_id', '=', wh.lot_stock_id.id),
            ('lot_id', '!=', False),
            ('quantity', '>', 0),
        ], order='in_date asc, id asc')
        for q in quants:
            if Quant._get_available_quantity(product, wh.lot_stock_id, lot_id=q.lot_id) >= qty:
                return q.lot_id
        raise ValidationError(_('Insufficient lot-tracked stock for waste scrap of %s.') % product.display_name)

    @api.private
    def _alter3d_scrap(self, company, product, qty, lot, reason, ref):
        """Post a stock.scrap through the authorized stock cursor (R-08)."""
        wh = self._alter3d_main_warehouse(company)
        loss = self.env['stock.location'].sudo().search(
            [('company_id', '=', company.id), ('usage', '=', 'inventory')], limit=1)
        if not loss:
            raise ValidationError(_('Company inventory scrap loss location not found.'))
        with _authorized_stock_cursor(self.env.cr):
            scrap = self.env['stock.scrap'].sudo().with_company(company).create({
                'company_id': company.id,
                'product_id': product.id,
                'product_uom_id': product.uom_id.id,
                'lot_id': lot.id if lot else False,
                'location_id': wh.lot_stock_id.id,
                'scrap_location_id': loss.id,
                'scrap_qty': qty,
                'origin': ref,
                'alter3d_scrap_reason': reason,
            })
            scrap.action_validate()
        return scrap

    def action_produce(self):
        """Pour: produce the native MO, count the mold cycle, snapshot cost, record waste and traceability."""
        for batch in self:
            self._alter3d_assert_staff(batch.company_id, groups=BATCH_ROLES, label='pouring candle batches')
            self._alter3d_assert_gate(batch.company_id)
            b = batch._alter3d_lock_state(('confirmed',))
            company = b.company_id
            mo = b.mo_id.sudo().with_company(company)
            with self.env.cr.savepoint():
                if b.mold_id:
                    b.mold_id.sudo()._record_pour_cycles(cycles=b.mold_pours, source_ref=b.name)
                lot = False
                if b.product_id.tracking != 'none':
                    lot = self.env['stock.lot'].sudo().with_company(company).create({
                        'name': b.name, 'product_id': b.product_id.id, 'company_id': company.id,
                    })
                    mo.lot_producing_ids = [(6, 0, [lot.id])]
                mo.qty_producing = mo.product_qty
                for move in mo.move_raw_ids:
                    move.picked = True
                    move.quantity = move.product_uom_qty
                with _authorized_stock_cursor(self.env.cr):
                    mo.with_context(skip_consumption=True, skip_backorder=True).button_mark_done()
                if mo.state != 'done':
                    raise ValidationError(_('The manufacturing order could not be completed.'))
                # Real consumed lots (traceability) and cost snapshot from the done moves.
                trace_vals = []
                comp_cost = 0.0
                lots_by_product = {}
                for move in mo.move_raw_ids:
                    cost = float(move.product_id.sudo().with_company(company).standard_price or 0.0)
                    done_qty = move.product_uom._compute_quantity(float(move.quantity or 0.0), move.product_id.uom_id)
                    comp_cost += done_qty * cost
                    for ml in move.move_line_ids:
                        trace_vals.append({
                            'batch_id': b.id, 'role': 'component', 'product_id': move.product_id.id,
                            'lot_id': ml.lot_id.id or False, 'qty': ml.quantity,
                        })
                        if ml.lot_id and move.product_id.id not in lots_by_product:
                            lots_by_product[move.product_id.id] = ml.lot_id
                    if not move.move_line_ids:
                        trace_vals.append({
                            'batch_id': b.id, 'role': 'component', 'product_id': move.product_id.id,
                            'lot_id': False, 'qty': move.quantity,
                        })
                trace_vals.append({
                    'batch_id': b.id, 'role': 'finished', 'product_id': b.product_id.id,
                    'lot_id': lot.id if lot else False, 'qty': b.qty,
                })
                waste_cost = 0.0
                for product, qty in ((b.wax_product_id, b.waste_wax_qty),
                                     (b.fragrance_product_id, b.waste_fragrance_qty)):
                    if qty > 0.0:
                        waste_lot = b._alter3d_pick_scrap_lot(
                            company, product, qty, preferred_lot=lots_by_product.get(product.id),
                        )
                        b._alter3d_scrap(company, product, qty, waste_lot, 'Candle batch waste', b.name)
                        waste_cost += qty * float(product.sudo().with_company(company).standard_price or 0.0)
                        trace_vals.append({
                            'batch_id': b.id, 'role': 'waste', 'product_id': product.id,
                            'lot_id': waste_lot.id if waste_lot else False, 'qty': qty,
                        })
                self.env['alter3d.candle.batch.trace']._alter3d_create_trace(trace_vals, _token=TRACE_TOKEN)
                now = fields.Datetime.now()
                b._write_batch_guarded({
                    'state': 'curing',
                    'lot_id': lot.id if lot else False,
                    'produced_by': self.env.uid,
                    'produced_at': now,
                    'cure_ready_at': now + timedelta(hours=b.cure_hours),
                    'component_cost_dzd': round(comp_cost, 2),
                    'waste_cost_dzd': round(waste_cost, 2),
                }, _token=BATCH_TOKEN)
            batch._alter3d_audit('CANDLE_BATCH_POURED', 'Candle batch poured', {'mo_id': mo.id})
        return True

    def action_mark_ready(self):
        """Release after the cure timer; post cure scrap from stock."""
        for batch in self:
            self._alter3d_assert_staff(batch.company_id, groups=BATCH_ROLES, label='releasing candle batches')
            self._alter3d_assert_gate(batch.company_id)
            b = batch._alter3d_lock_state(('curing',))
            now = fields.Datetime.now()
            if now < b.cure_ready_at:
                remaining = (b.cure_ready_at - now).total_seconds() / 3600.0
                raise ValidationError(_('Cure timer running: %.2f hours remaining before the batch can be Ready.')
                                      % remaining)
            with self.env.cr.savepoint():
                if b.cure_scrap_qty > 0.0:
                    b._alter3d_scrap(b.company_id, b.product_id, b.cure_scrap_qty, b.lot_id,
                                     'Candle cure scrap', b.name)
                b._write_batch_guarded({
                    'state': 'ready', 'ready_by': self.env.uid, 'ready_at': now,
                }, _token=BATCH_TOKEN)
            batch._alter3d_audit('CANDLE_BATCH_READY', 'Candle batch released', {'cure_scrap': b.cure_scrap_qty})
        return True

    def action_cancel(self):
        for batch in self:
            self._alter3d_assert_staff(batch.company_id, groups=BATCH_ROLES, label='cancelling candle batches')
            b = batch._alter3d_lock_state(('draft', 'confirmed'))
            with self.env.cr.savepoint():
                if b.mo_id:
                    b.mo_id.sudo().with_company(b.company_id).action_cancel()
                b._write_batch_guarded({'state': 'cancelled'}, _token=BATCH_TOKEN)
            batch._alter3d_audit('CANDLE_BATCH_CANCELLED', 'Candle batch cancelled')
        return True


class Alter3dCandleBatchTrace(models.Model):
    """Immutable lot traceability lines copied from real consumed move lines."""

    _name = 'alter3d.candle.batch.trace'
    _description = 'ALTER3D Candle Batch Lot Traceability'
    _inherit = ['alter3d.workshop.company.guard.mixin', 'alter3d.company.validator.mixin']
    _check_company_auto = True
    _order = 'batch_id asc, role asc, id asc'

    batch_id = fields.Many2one('alter3d.candle.batch', string='Batch', required=True, index=True,
                               ondelete='cascade')
    company_id = fields.Many2one('res.company', string='Company', related='batch_id.company_id',
                                 store=True, readonly=True, index=True)
    role = fields.Selection(
        [('component', 'Component Consumed'), ('finished', 'Finished Candle'), ('waste', 'Batch Waste')],
        string='Role', required=True,
    )
    product_id = fields.Many2one('product.product', string='Product', required=True, check_company=True,
                                 ondelete='restrict')
    lot_id = fields.Many2one('stock.lot', string='Lot', check_company=True, ondelete='restrict')
    qty = fields.Float(string='Quantity', digits=(12, 4))

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(_('Traceability lines are created by the batch pour only.'))

    @api.model
    @api.private
    def _alter3d_create_trace(self, vals_list, _token=None):
        if _token is not TRACE_TOKEN:
            raise AccessError(_('Unauthorized traceability mutation refused.'))
        return super(Alter3dCandleBatchTrace, self.sudo()).create(vals_list)

    def write(self, vals):
        raise AccessError(_('Traceability lines are immutable.'))

    def unlink(self):
        raise AccessError(_('Traceability lines are immutable.'))
