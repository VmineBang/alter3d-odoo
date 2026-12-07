from contextlib import contextmanager

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from odoo.addons.alter3d_security.models.alter3d_security_settings import _WORKFLOW_TOKEN


@contextmanager
def _authorized_stock_cursor(cr):
    """F7: Reentrant server-only cursor depth guard (unforgeable from RPC client context)."""
    depth = getattr(cr, '_alter3d_stock_auth_depth', 0)
    cr._alter3d_stock_auth_depth = depth + 1
    try:
        yield
    finally:
        cr._alter3d_stock_auth_depth = depth


def _is_stock_cursor_authorized(env):
    return getattr(env.cr, '_alter3d_stock_auth_depth', 0) > 0


class StockWarehouse(models.Model):
    """R-09: 1 Main Warehouse + 4 automatic internal zones (Stock, Open Spools, Scrap, Quarantine) per company."""

    _name = 'stock.warehouse'
    _inherit = ['stock.warehouse']
    _check_company_auto = True

    is_alter3d_main_warehouse = fields.Boolean(
        string='Main Company Warehouse',
        default=False,
        index=True,
    )
    alter3d_open_spools_loc_id = fields.Many2one(
        'stock.location',
        string='Open Spools Zone',
        check_company=True,
        ondelete='restrict',
    )
    alter3d_scrap_loc_id = fields.Many2one(
        'stock.location',
        string='Scrap Zone',
        check_company=True,
        ondelete='restrict',
    )
    alter3d_quarantine_loc_id = fields.Many2one(
        'stock.location',
        string='Quarantine Zone',
        check_company=True,
        ondelete='restrict',
    )

    def alter3d_ensure_zones(self):
        """Ensure internal zones (Stock, Open Spools, Scrap, Quarantine) exist under each warehouse."""
        Location = self.env['stock.location'].sudo()
        zone_specs = (
            ('alter3d_open_spools_loc_id', 'Open Spools'),
            ('alter3d_scrap_loc_id', 'Scrap'),
            ('alter3d_quarantine_loc_id', 'Quarantine'),
        )
        for wh in self.sudo():
            if not wh.company_id or not wh.view_location_id:
                continue
            if wh.lot_stock_id and wh.lot_stock_id.name != 'Stock':
                wh.lot_stock_id.write({'name': 'Stock'})
            updates = {}
            for field_name, zone_name in zone_specs:
                existing = wh[field_name]
                if existing and existing.company_id == wh.company_id and existing.usage == 'internal':
                    continue
                found = Location.with_context(active_test=False).search([
                    ('company_id', '=', wh.company_id.id),
                    ('location_id', '=', wh.view_location_id.id),
                    ('name', '=', zone_name),
                    ('usage', '=', 'internal'),
                ], limit=1)
                if not found:
                    found = Location.create({
                        'name': zone_name,
                        'usage': 'internal',
                        'company_id': wh.company_id.id,
                        'location_id': wh.view_location_id.id,
                        'active': True,
                    })
                elif not found.active:
                    found.active = True
                updates[field_name] = found.id
            if updates:
                wh.write(updates)
        return True

    @api.model_create_multi
    def create(self, vals_list):
        warehouses = super().create(vals_list)
        warehouses.alter3d_ensure_zones()
        return warehouses

    @api.model
    @api.private
    def _bootstrap_company_warehouses_and_zones(self):
        """Ensure every company has a Main Warehouse + 4 zones and seeded product categories."""
        for company in self.env['res.company'].sudo().search([]):
            main_wh = self.sudo().search([
                ('company_id', '=', company.id),
                ('is_alter3d_main_warehouse', '=', True),
            ], limit=1)
            if not main_wh:
                existing = self.sudo().search([('company_id', '=', company.id)], order='id asc', limit=1)
                if existing:
                    main_wh = existing
                    main_wh.is_alter3d_main_warehouse = True
                else:
                    code = 'CND' if 'CANDLE' in (company.name or '').upper() else ('A3D' if '3D' in (company.name or '').upper() else f'W{company.id}')
                    main_wh = self.sudo().create({
                        'name': f'{company.name} Main WH',
                        'code': code[:5],
                        'company_id': company.id,
                        'is_alter3d_main_warehouse': True,
                    })
            main_wh.alter3d_ensure_zones()
        self.env['product.category']._bootstrap_company_categories()
        return True


class StockQuant(models.Model):
    """F-04a / R-08 / B-01: No negative internal stock, guarded manual apply, and value hiding."""

    _name = 'stock.quant'
    _inherit = ['stock.quant', 'alter3d.cost.guard.mixin']
    _check_company_auto = True

    _alter3d_cost_fields = frozenset({'value', 'currency_id', 'cost_method'})

    def _check_company(self, fnames=None):
        """Enforce strict company equality on company-owned / internal / transit quants while allowing
        Odoo's shared virtual counterpart locations (Vendors / Customers, company_id=False)."""
        company_quants = self.filtered(
            lambda q: bool(q.company_id) or q.location_id.usage in ('internal', 'transit')
        )
        if company_quants:
            return super(StockQuant, company_quants)._check_company(fnames=fnames)

    @api.constrains('quantity', 'location_id')
    def _check_no_negative_internal_stock(self):
        for quant in self.sudo():
            if quant.location_id and quant.location_id.usage == 'internal':
                rounding = quant.product_id.uom_id.rounding or 0.0001
                if quant.product_id.uom_id.compare(quant.quantity, 0.0) < 0:
                    raise ValidationError(_(
                        'F-04a: Negative stock is forbidden in internal location "%(loc)s" for "%(prod)s" (qty=%(qty).4f).'
                    ) % {
                        'loc': quant.location_id.complete_name,
                        'prod': quant.product_id.display_name,
                        'qty': quant.quantity,
                    })

    @api.model
    def _update_available_quantity(
        self, product_id, location_id, quantity=False, reserved_quantity=False,
        lot_id=None, package_id=None, owner_id=None, in_date=None
    ):
        avail, dt = super()._update_available_quantity(
            product_id,
            location_id,
            quantity=quantity,
            reserved_quantity=reserved_quantity,
            lot_id=lot_id,
            package_id=package_id,
            owner_id=owner_id,
            in_date=in_date,
        )
        if location_id and location_id.usage == 'internal' and product_id.uom_id.compare(avail, 0.0) < 0:
            raise ValidationError(_(
                'F-04a: Insufficient stock in "%(loc)s" for "%(prod)s" — negative quantity is forbidden.'
            ) % {'loc': location_id.complete_name, 'prod': product_id.display_name})
        return avail, dt

    @api.private
    def _assert_authorized_inventory_apply(self):
        if not self.env.registry.ready:
            return
        if _is_stock_cursor_authorized(self.env):
            return
        raise AccessError(_(
            'R-08 / FD-3: Direct manual inventory adjustments are blocked. '
            'Submit an ALTER3D Stock Request for Operational Owner "Approve & Post".'
        ))

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.registry.ready and not self.env.su and not _is_stock_cursor_authorized(self.env):
            if any(any(k in vals for k in ('quantity', 'reserved_quantity')) for vals in vals_list):
                raise AccessError(_(
                    'R-08 / FD-3: Direct stock quant creation is forbidden; use an Owner-approved Stock Request.'
                ))
        return super().create(vals_list)

    def write(self, vals):
        if self.env.registry.ready and not self.env.su and not _is_stock_cursor_authorized(self.env):
            if any(k in vals for k in ('quantity', 'reserved_quantity')):
                raise AccessError(_(
                    'R-08 / FD-3: Direct stock quant modification is forbidden; use an Owner-approved Stock Request.'
                ))
        return super().write(vals)

    def action_apply_inventory(self, date=None):
        self._assert_authorized_inventory_apply()
        return super().action_apply_inventory(date=date)

    def _set_inventory_quantity(self):
        self._assert_authorized_inventory_apply()
        return super()._set_inventory_quantity()

    @api.model
    def load(self, fields_list, data):
        if not (self.env.su or self.env.uid == SUPERUSER_ID or self.env.user.has_group('base.group_system')):
            raise AccessError(_('FD-6 / R-08: Opening/adjusting stock via import is forbidden; use an Owner-approved Stock Request.'))
        return super().load(fields_list, data)


class StockMove(models.Model):
    """B-01: Protect unit cost & valuation fields on stock.move from non-cost roles."""

    _name = 'stock.move'
    _inherit = ['stock.move', 'alter3d.cost.guard.mixin']
    _check_company_auto = True

    _alter3d_cost_fields = frozenset({'price_unit', 'value', 'standard_price', 'remaining_value'})


class StockPicking(models.Model):
    """R-08 / FD-3: Link pickings to alter3d.stock.request and block unauthorized manual internal pickings."""

    _name = 'stock.picking'
    _inherit = ['stock.picking']
    _check_company_auto = True

    alter3d_stock_request_id = fields.Many2one(
        'alter3d.stock.request',
        string='ALTER3D Stock Request',
        readonly=True,
        copy=False,
        check_company=True,
    )
    alter3d_print_job_ref = fields.Char(
        string='Print Job Reference (D-4 Option A)',
        readonly=True,
        copy=False,
    )

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.registry.ready and not _is_stock_cursor_authorized(self.env):
            if any(vals.get('alter3d_stock_request_id') or vals.get('alter3d_print_job_ref') for vals in vals_list):
                raise AccessError(_('R-08 / FD-3: Direct assignment of ALTER3D authorization references is forbidden.'))
        return super().create(vals_list)

    def write(self, vals):
        if self.env.registry.ready and not _is_stock_cursor_authorized(self.env):
            if 'alter3d_stock_request_id' in vals or 'alter3d_print_job_ref' in vals:
                raise AccessError(_('R-08 / FD-3: Direct modification of ALTER3D authorization references is forbidden.'))
        return super().write(vals)

    def button_validate(self):
        if self.env.registry.ready and not _is_stock_cursor_authorized(self.env):
            for picking in self:
                if picking.picking_type_id.code == 'internal' and not picking.alter3d_stock_request_id and not picking.alter3d_print_job_ref:
                    has_linked_flow = bool(
                        ('sale_id' in picking._fields and picking.sale_id)
                        or ('purchase_id' in picking._fields and picking.purchase_id)
                    )
                    if not has_linked_flow:
                        raise AccessError(_(
                            'R-08 / FD-3: Manual internal transfers must go through an ALTER3D Stock Request '
                            'approved & posted by an Operational Owner (or an authorized D-4 Option A print job).'
                        ))

        po_incoming = self.filtered(
            lambda p: p.picking_type_id.code == 'incoming'
            and 'purchase_id' in p._fields
            and bool(p.sudo().purchase_id)
            and p.sudo().purchase_id.state in ('purchase', 'done')
        )
        if po_incoming:
            user = self.env.user
            for p in po_incoming:
                if not self.env.su and self.env.uid != SUPERUSER_ID:
                    if p.company_id.id not in user.company_ids.ids or p.company_id.id not in self.env.companies.ids:
                        raise AccessError(_('Cross-company purchase receipt validation is forbidden.'))
                    allowed_po_recv = (
                        user.has_group('alter3d_security.group_alter3d_owner')
                        or user.has_group('alter3d_security.group_alter3d_manager')
                        or user.has_group('alter3d_security.group_alter3d_warehouse')
                        or user.has_group('alter3d_security.group_alter3d_purchasing')
                        or user.has_group('alter3d_security.group_alter3d_finance')
                    )
                    if not allowed_po_recv:
                        raise AccessError(_('Your role is not authorized to validate supplier purchase receipts.'))

            Quant = self.env['stock.quant'].sudo()
            pre_snapshots = {}
            pre_done_move_ids = set()
            for p in po_incoming.sudo():
                company = p.company_id
                for mv in p.move_ids:
                    if mv.state == 'done':
                        pre_done_move_ids.add(mv.id)
                        continue
                    prod = mv.product_id
                    key = (company.id, prod.id)
                    if key not in pre_snapshots:
                        quants = Quant.search([
                            ('company_id', '=', company.id),
                            ('product_id', '=', prod.id),
                            ('location_id.usage', '=', 'internal'),
                        ])
                        old_qty = max(0.0, sum(float(q.quantity or 0.0) for q in quants))
                        old_cost = float(prod.with_company(company).standard_price or 0.0)
                        pre_snapshots[key] = [old_qty, old_cost]

            if len(po_incoming) == len(self):
                with _authorized_stock_cursor(self.env.cr):
                    res = super().button_validate()
            else:
                other = self - po_incoming
                res = other.button_validate()
                with _authorized_stock_cursor(self.env.cr):
                    po_res = super(StockPicking, po_incoming).button_validate()
                    if isinstance(po_res, dict):
                        res = po_res

            for p in po_incoming.sudo():
                company = p.company_id
                for mv in p.move_ids:
                    if mv.id in pre_done_move_ids or mv.state != 'done':
                        continue
                    if 'purchase_line_id' not in mv._fields or not mv.purchase_line_id:
                        continue
                    prod = mv.product_id
                    po_line = mv.purchase_line_id
                    mv_uom = getattr(mv, 'product_uom', False) or getattr(mv, 'product_uom_id', False)
                    recv_qty = (
                        float(mv_uom._compute_quantity(mv.quantity, prod.uom_id))
                        if mv_uom and mv_uom != prod.uom_id
                        else float(mv.quantity or mv.product_uom_qty or 0.0)
                    )
                    if recv_qty <= 0.0:
                        continue
                    raw_unit = float(po_line.price_unit or 0.0) * (
                        1.0 - float(getattr(po_line, 'discount', 0.0) or 0.0) / 100.0
                    )
                    po_uom = getattr(po_line, 'product_uom_id', False) or getattr(po_line, 'product_uom', False)
                    unit_in_prod_uom = (
                        float(po_uom._compute_price(raw_unit, prod.uom_id))
                        if po_uom and po_uom != prod.uom_id
                        else raw_unit
                    )
                    po_curr = po_line.currency_id or company.currency_id
                    po_cost_dzd = (
                        float(
                            po_curr._convert(
                                unit_in_prod_uom,
                                company.currency_id,
                                company,
                                p.purchase_id.date_order or fields.Date.context_today(mv),
                            )
                        )
                        if po_curr != company.currency_id
                        else unit_in_prod_uom
                    )
                    if po_cost_dzd <= 0.0:
                        continue
                    key = (company.id, prod.id)
                    old_qty, old_cost = pre_snapshots.get(
                        key, [0.0, float(prod.with_company(company).standard_price or 0.0)]
                    )
                    if old_qty > 0.0 and old_cost > 0.0:
                        new_cost = round((old_qty * old_cost + recv_qty * po_cost_dzd) / (old_qty + recv_qty), 2)
                    else:
                        new_cost = round(po_cost_dzd, 2)
                    prod.with_company(company).standard_price = new_cost
                    pre_snapshots[key] = [old_qty + recv_qty, new_cost]
            return res

        return super().button_validate()


class StockScrap(models.Model):
    """R-08 / FD-3 / P2-12: Require scrap reason and block direct manual scrap outside Stock Request / D-4."""

    _name = 'stock.scrap'
    _inherit = ['stock.scrap']
    _check_company_auto = True

    alter3d_scrap_reason = fields.Char(string='Scrap Reason Note')
    alter3d_stock_request_id = fields.Many2one(
        'alter3d.stock.request',
        string='ALTER3D Stock Request',
        readonly=True,
        copy=False,
        check_company=True,
    )

    @api.depends('product_id', 'product_id.uom_id', 'product_id.uom_ids')
    def _compute_allowed_uom_ids(self):
        for scrap in self:
            scrap.allowed_uom_ids = (
                scrap.product_id.uom_id
                | scrap.product_id.uom_ids
                | scrap.sudo().product_id.seller_ids.product_uom_id
            )

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.registry.ready and not _is_stock_cursor_authorized(self.env):
            if any(vals.get('alter3d_stock_request_id') for vals in vals_list):
                raise AccessError(_('R-08 / FD-3: Direct assignment of Stock Request reference on scrap is forbidden.'))
        return super().create(vals_list)

    def write(self, vals):
        if self.env.registry.ready and not _is_stock_cursor_authorized(self.env):
            if 'alter3d_stock_request_id' in vals:
                raise AccessError(_('R-08 / FD-3: Direct modification of Stock Request reference on scrap is forbidden.'))
        return super().write(vals)

    def action_validate(self):
        if self.env.registry.ready and not _is_stock_cursor_authorized(self.env):
            raise AccessError(_(
                'R-08 / FD-3: Manual scrap posting must go through an Operational Owner-approved Stock Request '
                '(or authorized D-4 Option A production job).'
            ))
        for scrap in self:
            if not (scrap.alter3d_scrap_reason and scrap.alter3d_scrap_reason.strip()) and not scrap.scrap_reason_tag_ids:
                raise ValidationError(_('P2-12: A written scrap reason or reason tag is required.'))
        return super().action_validate()


class Alter3dStockRequest(models.Model):
    """R-08 / FD-3: 2-Step Stock Flow (Warehouse counts & submits -> Either Operational Owner 1-click Approve & Post)."""

    _name = 'alter3d.stock.request'
    _description = 'ALTER3D 2-Step Stock Request'
    _inherit = ['alter3d.guarded.workflow.mixin', 'alter3d.company.validator.mixin', 'mail.thread']
    _check_company_auto = True
    _order = 'id desc'

    _alter3d_guarded_fields = ('state', 'approved_by', 'approved_at', 'submitted_by', 'submitted_at', 'picking_id', 'scrap_id')

    name = fields.Char(string='Reference', required=True, copy=False, default='New')
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    warehouse_id = fields.Many2one(
        'stock.warehouse',
        string='Main Warehouse',
        required=True,
        check_company=True,
        ondelete='restrict',
        default=lambda self: self.env['stock.warehouse'].search([('company_id', '=', self.env.company.id)], order='is_alter3d_main_warehouse desc, id asc', limit=1),
    )
    request_type = fields.Selection(
        selection=[
            ('receipt', 'Manual Stock Receipt'),
            ('transfer', 'Internal Zone Transfer'),
            ('open_spool', 'Open Filament Spool'),
            ('adjustment', 'Inventory Count / Adjustment'),
            ('scrap', 'Manual Scrap'),
        ],
        string='Operation Type',
        required=True,
        default='adjustment',
        tracking=True,
    )
    location_id = fields.Many2one(
        'stock.location',
        string='Source Zone',
        check_company=True,
        ondelete='restrict',
    )
    location_dest_id = fields.Many2one(
        'stock.location',
        string='Destination Zone',
        check_company=True,
        ondelete='restrict',
    )
    reason = fields.Text(string='Reason / Count Note', required=True)
    rejection_reason = fields.Text(string='Rejection Reason', readonly=True, copy=False)
    line_ids = fields.One2many(
        'alter3d.stock.request.line',
        'request_id',
        string='Counted Lines',
        copy=True,
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Draft (Counting)'),
            ('submitted', 'Submitted (Awaiting Owner)'),
            ('approved_posted', 'Approved & Posted'),
            ('rejected', 'Rejected'),
            ('cancelled', 'Cancelled'),
        ],
        string='State',
        required=True,
        default='draft',
        readonly=True,
        tracking=True,
        index=True,
    )
    submitted_by = fields.Many2one('res.users', string='Submitted By', readonly=True, copy=False, check_company=True)
    submitted_at = fields.Datetime(string='Submitted At', readonly=True, copy=False)
    approved_by = fields.Many2one('res.users', string='Approved & Posted By', readonly=True, copy=False, check_company=True)
    approved_at = fields.Datetime(string='Approved & Posted At', readonly=True, copy=False)
    picking_id = fields.Many2one('stock.picking', string='Posted Transfer/Receipt', readonly=True, copy=False, check_company=True)
    scrap_id = fields.Many2one('stock.scrap', string='Posted Scrap', readonly=True, copy=False, check_company=True)

    @api.onchange('warehouse_id', 'request_type')
    def _onchange_warehouse_defaults(self):
        for req in self:
            if not req.warehouse_id:
                continue
            if req.request_type == 'receipt':
                req.location_id = False
                req.location_dest_id = req.warehouse_id.lot_stock_id
            elif req.request_type in ('transfer', 'open_spool'):
                req.location_id = req.warehouse_id.lot_stock_id
                req.location_dest_id = req.warehouse_id.alter3d_open_spools_loc_id or req.warehouse_id.lot_stock_id
            elif req.request_type == 'adjustment':
                req.location_id = req.warehouse_id.lot_stock_id
                req.location_dest_id = False
            elif req.request_type == 'scrap':
                req.location_id = req.warehouse_id.lot_stock_id
                req.location_dest_id = req.warehouse_id.alter3d_scrap_loc_id or req.warehouse_id.lot_stock_id

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if any(f in vals for f in ('submitted_by', 'submitted_at', 'picking_id', 'scrap_id')):
                raise AccessError(_('Direct assignment of workflow submission/posting metadata is forbidden (RC-2).'))
        seq_sudo = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = seq_sudo.next_by_code('alter3d.stock.request') or 'STK/NEW'
            if not vals.get('warehouse_id') and vals.get('company_id'):
                wh = self.env['stock.warehouse'].sudo().search([
                    ('company_id', '=', vals['company_id']),
                ], order='is_alter3d_main_warehouse desc, id asc', limit=1)
                if wh:
                    vals['warehouse_id'] = wh.id
        return super().create(vals_list)

    @api.private
    def _assert_can_submit(self):
        self.ensure_one()
        user = self.env.user
        if self.env.su or self.env.uid == SUPERUSER_ID:
            raise AccessError(_('Stock request submission requires a named staff/owner account.'))
        if self.company_id.id not in user.company_ids.ids or self.company_id.id not in self.env.companies.ids:
            raise AccessError(_('You do not have access to this stock request owning company.'))
        allowed = (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
            or user.has_group('alter3d_security.group_alter3d_warehouse')
            or user.has_group('alter3d_security.group_alter3d_purchasing')
            or user.has_group('alter3d_security.group_alter3d_production')
        )
        if not allowed:
            raise AccessError(_('Your role is not permitted to submit stock requests.'))

    def action_submit(self):
        """Step 1 (R-08): Warehouse/Manager/Owner counts and submits request for Owner Approve & Post."""
        for rec in self:
            rec._assert_can_submit()
            if rec.state != 'draft':
                raise ValidationError(_('Only draft stock requests can be submitted.'))
            if not rec.reason or not rec.reason.strip():
                raise ValidationError(_('A written reason or count note is required before submission.'))
            if not rec.line_ids:
                raise ValidationError(_('At least one product count/move line is required before submission.'))
            for line in rec.line_ids:
                if line.counted_qty < 0:
                    raise ValidationError(_('Counted quantities cannot be negative (F-04a).'))
                if rec.request_type != 'adjustment' and line.counted_qty <= 0:
                    raise ValidationError(_('Transfer, receipt, and scrap quantities must be strictly positive.'))

            now = fields.Datetime.now()
            rec._write_guarded(
                {
                    'state': 'submitted',
                    'submitted_by': self.env.user.id,
                    'submitted_at': now,
                },
                _token=_WORKFLOW_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='STOCK_REQUEST_SUBMITTED',
                summary=f'Stock request {rec.name} ({rec.request_type}) submitted for Owner approval',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'request_ref': rec.name,
                    'request_type': rec.request_type,
                    'line_count': len(rec.line_ids),
                },
            )
        return True

    def action_approve_and_post(self):
        """Step 2 (R-08 / FD-3): Operational Owner 1-click Approve & Post into native Odoo stock."""
        settings_model = self.env['alter3d.security.settings']
        for rec in self:
            settings_model._assert_operational_owner(rec.company_id)

            # Serialize per-company stock approval/posting under REPEATABLE READ (RC-7).
            self.env.cr.execute(
                'UPDATE res_company SET alter3d_audit_seq = COALESCE(alter3d_audit_seq, 0) + 1 '
                'WHERE id = %s',
                (rec.company_id.id,),
                log_exceptions=False,
            )
            rec.invalidate_recordset(['state'])
            if rec.state != 'submitted':
                raise ValidationError(_('R-08: Only submitted stock requests can be approved and posted.'))
            if not rec.line_ids:
                raise ValidationError(_('Cannot approve and post an empty stock request.'))

            posted_picking = False
            posted_scrap = False
            ctx_auth = {
                'inventory_mode': True,
                'allowed_company_ids': [rec.company_id.id],
            }
            with _authorized_stock_cursor(self.env.cr):
                if rec.request_type == 'adjustment':
                    Quant = self.env['stock.quant'].sudo().with_company(rec.company_id).with_context(**ctx_auth)
                    for line in rec.line_ids:
                        loc = line.location_id or rec.location_id or rec.warehouse_id.lot_stock_id
                        if loc.company_id != rec.company_id or loc.usage != 'internal':
                            raise ValidationError(_('Adjustment target zone must be an internal zone of the same company.'))
                        quant = Quant._gather(line.product_id, loc, lot_id=line.lot_id or False, strict=True)
                        if quant:
                            quant[0].write({'inventory_quantity': line.counted_qty})
                            quant[0].action_apply_inventory()
                        else:
                            quant = Quant.create({
                                'product_id': line.product_id.id,
                                'location_id': loc.id,
                                'lot_id': line.lot_id.id if line.lot_id else False,
                                'inventory_quantity': line.counted_qty,
                            })
                            quant.action_apply_inventory()
                elif rec.request_type in ('receipt', 'transfer'):
                    Picking = self.env['stock.picking'].sudo().with_company(rec.company_id).with_context(**ctx_auth)
                    picking_type = rec.warehouse_id.in_type_id if rec.request_type == 'receipt' else rec.warehouse_id.int_type_id
                    default_src = (
                        self.env.ref('stock.stock_location_suppliers')
                        if rec.request_type == 'receipt'
                        else (rec.location_id or rec.warehouse_id.lot_stock_id)
                    )
                    default_dest = rec.location_dest_id or rec.warehouse_id.lot_stock_id
                    move_vals = []
                    for line in rec.line_ids:
                        src = line.location_id or default_src
                        dest = line.location_dest_id or default_dest
                        move_vals.append((0, 0, {
                            'product_id': line.product_id.id,
                            'product_uom_qty': line.counted_qty,
                            'product_uom': line.product_id.uom_id.id,
                            'location_id': src.id,
                            'location_dest_id': dest.id,
                            'company_id': rec.company_id.id,
                        }))
                    picking = Picking.create({
                        'company_id': rec.company_id.id,
                        'picking_type_id': picking_type.id,
                        'location_id': default_src.id,
                        'location_dest_id': default_dest.id,
                        'origin': rec.name,
                        'alter3d_stock_request_id': rec.id,
                        'move_ids': move_vals,
                    })
                    picking.action_confirm()
                    for move, line in zip(picking.move_ids, rec.line_ids):
                        move.move_line_ids.unlink()
                        self.env['stock.move.line'].sudo().create({
                            'move_id': move.id,
                            'picking_id': picking.id,
                            'company_id': rec.company_id.id,
                            'product_id': line.product_id.id,
                            'product_uom_id': line.product_id.uom_id.id,
                            'quantity': line.counted_qty,
                            'lot_id': line.lot_id.id if line.lot_id else False,
                            'location_id': move.location_id.id,
                            'location_dest_id': move.location_dest_id.id,
                        })
                        move.picked = True
                    picking.button_validate()
                    posted_picking = picking.id
                elif rec.request_type == 'open_spool':
                    if 'alter3d.filament.spool' not in self.env:
                        raise ValidationError(_('Filament module is required to execute an Open Filament Spool request.'))
                    Spool = self.env['alter3d.filament.spool']
                    Quant = self.env['stock.quant'].sudo()
                    target_spools = Spool.browse()
                    if 'spool_id' in rec._fields and rec.spool_id:
                        target_spools |= rec.spool_id
                    for line in rec.line_ids:
                        if target_spools and line.lot_id in target_spools.sudo().mapped('lot_id'):
                            continue
                        if not line.lot_id:
                            raise ValidationError(_('Open Spool stock request line requires a Stock Lot / Spool reference.'))
                        matched = Spool.sudo().search([
                            ('company_id', '=', rec.company_id.id),
                            ('product_id', '=', line.product_id.id),
                            ('lot_id', '=', line.lot_id.id),
                            ('state', '=', 'sealed'),
                        ], order='id asc', limit=1)
                        if not matched:
                            raise ValidationError(_(
                                'No sealed physical spool found for product "%(prod)s" and lot "%(lot)s".'
                            ) % {'prod': line.product_id.display_name, 'lot': line.lot_id.display_name})
                        target_spools |= Spool.browse(matched.id)
                    if not target_spools:
                        raise ValidationError(_('No physical filament spool selected on Open Spool request %s.') % rec.name)
                    for spool in target_spools:
                        sp_sudo = spool.sudo()
                        if sp_sudo.company_id.id != rec.company_id.id:
                            raise AccessError(_('Cross-company spool activation in stock request is forbidden.'))
                        init_g = float(sp_sudo.initial_net_grams or 0.0)
                        rem_g = float(sp_sudo.remaining_grams or 0.0)
                        if init_g <= 0.0 or rem_g <= 0.0:
                            raise ValidationError(_(
                                'Spool %s must have initial and remaining weights strictly greater than 0g.'
                            ) % sp_sudo.name)
                        wh = sp_sudo.warehouse_id
                        wh.alter3d_ensure_zones()
                        open_loc = wh.alter3d_open_spools_loc_id or wh.lot_stock_id
                        new_loc = rec.location_id or wh.lot_stock_id
                        needed_uom = spool._grams_to_product_uom_qty(rem_g)
                        avail_open = float(
                            Quant._get_available_quantity(sp_sudo.product_id, open_loc, lot_id=sp_sudo.lot_id, strict=True)
                        ) if open_loc else 0.0
                        already_in_open = bool(
                            open_loc
                            and (sp_sudo.location_id == open_loc or (open_loc != new_loc and avail_open >= needed_uom - 1e-6))
                        )
                        check_loc = open_loc if already_in_open else new_loc
                        avail_uom = float(
                            Quant._get_available_quantity(sp_sudo.product_id, check_loc, lot_id=sp_sudo.lot_id, strict=True)
                        )
                        if avail_uom < needed_uom - 1e-6:
                            raise ValidationError(_(
                                'Insufficient native stock on lot %(lot)s in "%(loc)s" to open spool %(spool)s '
                                '(available: %(avail).4f, required: %(req).4f).'
                            ) % {
                                'lot': sp_sudo.lot_id.display_name,
                                'loc': check_loc.display_name,
                                'spool': sp_sudo.name,
                                'avail': avail_uom,
                                'req': needed_uom,
                            })
                        spool.with_context(alter3d_approved_stock_request=True).action_open_spool()
                        if not posted_picking and sp_sudo.activation_picking_id:
                            posted_picking = sp_sudo.activation_picking_id.id
                elif rec.request_type == 'scrap':
                    Scrap = self.env['stock.scrap'].sudo().with_company(rec.company_id).with_context(**ctx_auth)
                    inv_scrap_loc = self.env['stock.location'].sudo().search([
                        ('company_id', '=', rec.company_id.id),
                        ('usage', '=', 'inventory'),
                    ], limit=1)
                    if not inv_scrap_loc:
                        raise ValidationError(_('Company inventory scrap loss location not found.'))
                    for line in rec.line_ids:
                        src = line.location_id or rec.location_id or rec.warehouse_id.lot_stock_id
                        scrap = Scrap.create({
                            'company_id': rec.company_id.id,
                            'product_id': line.product_id.id,
                            'product_uom_id': line.product_id.uom_id.id,
                            'lot_id': line.lot_id.id if line.lot_id else False,
                            'location_id': src.id,
                            'scrap_location_id': inv_scrap_loc.id,
                            'scrap_qty': line.counted_qty,
                            'origin': rec.name,
                            'alter3d_scrap_reason': rec.reason,
                            'alter3d_stock_request_id': rec.id,
                        })
                        scrap.action_validate()
                        if not posted_scrap:
                            posted_scrap = scrap.id

            now = fields.Datetime.now()
            rec._write_guarded(
                {
                    'state': 'approved_posted',
                    'approved_by': self.env.user.id,
                    'approved_at': now,
                    'picking_id': posted_picking,
                    'scrap_id': posted_scrap,
                },
                _token=_WORKFLOW_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='STOCK_REQUEST_APPROVED_POSTED',
                summary=f'Stock request {rec.name} ({rec.request_type}) approved and posted by Operational Owner',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'request_ref': rec.name,
                    'request_type': rec.request_type,
                    'picking_id': posted_picking or False,
                    'scrap_id': posted_scrap or False,
                },
            )
        return True

    def action_reject(self, reason='Rejected by Operational Owner'):
        """R-08 / FD-3: Operational Owner rejects submitted request leaving stock untouched."""
        settings_model = self.env['alter3d.security.settings']
        for rec in self:
            settings_model._assert_operational_owner(rec.company_id)
            if rec.state != 'submitted':
                raise ValidationError(_('Only submitted stock requests can be rejected.'))
            clean_reason = (reason or '').strip() or 'Rejected by Operational Owner'
            rec._write_guarded(
                {
                    'state': 'rejected',
                    'rejection_reason': clean_reason,
                },
                _token=_WORKFLOW_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='STOCK_REQUEST_REJECTED',
                summary=f'Stock request {rec.name} rejected',
                res_model=rec._name,
                res_id=rec.id,
                details={'request_ref': rec.name, 'reason': clean_reason},
            )
        return True

    def action_cancel(self):
        settings_model = self.env['alter3d.security.settings']
        for rec in self:
            if rec.state != 'draft':
                raise ValidationError(_('Only draft stock requests can be cancelled.'))
            try:
                settings_model._assert_operational_owner(rec.company_id)
            except AccessError:
                if rec.create_uid.id != self.env.uid or rec.company_id.id not in self.env.companies.ids:
                    raise
            rec._write_guarded({'state': 'cancelled'}, _token=_WORKFLOW_TOKEN)
        return True

    @api.model
    @api.private
    def _post_authorized_production_move(
        self, company, product, qty, location_src, location_dest,
        lot=False, job_ref='PROD-JOB', job_id=0
    ):
        """D-4 Option A: Server-side authorized print-job spool transfer/consumption hook."""
        if not company or not product or qty <= 0:
            raise ValidationError(_('D-4 Option A move requires valid company, product, and positive quantity.'))
        if product.company_id != company or location_src.company_id != company or location_dest.company_id != company:
            raise ValidationError(_('D-4 Option A move violates owning-company consistency.'))
        if lot and (lot.company_id != company or lot.product_id != product):
            raise ValidationError(_('D-4 Option A lot does not match company or product.'))

        wh = self.env['stock.warehouse'].sudo().search([
            ('company_id', '=', company.id),
        ], order='is_alter3d_main_warehouse desc, id asc', limit=1)
        if not wh:
            raise ValidationError(_('Main warehouse not found for company.'))

        ctx_auth = {
            'allowed_company_ids': [company.id],
        }
        with _authorized_stock_cursor(self.env.cr):
            Picking = self.env['stock.picking'].sudo().with_company(company).with_context(**ctx_auth)
            picking = Picking.create({
                'company_id': company.id,
                'picking_type_id': wh.int_type_id.id,
                'location_id': location_src.id,
                'location_dest_id': location_dest.id,
                'origin': job_ref,
                'alter3d_print_job_ref': job_ref,
                'move_ids': [(0, 0, {
                    'product_id': product.id,
                    'product_uom_qty': qty,
                    'product_uom': product.uom_id.id,
                    'location_id': location_src.id,
                    'location_dest_id': location_dest.id,
                    'company_id': company.id,
                })],
            })
            picking.action_confirm()
            move = picking.move_ids[0]
            move.move_line_ids.unlink()
            self.env['stock.move.line'].sudo().create({
                'move_id': move.id,
                'picking_id': picking.id,
                'company_id': company.id,
                'product_id': product.id,
                'product_uom_id': product.uom_id.id,
                'quantity': qty,
                'lot_id': lot.id if lot else False,
                'location_id': location_src.id,
                'location_dest_id': location_dest.id,
            })
            move.picked = True
            picking.button_validate()
            return picking


class Alter3dStockRequestLine(models.Model):
    """Counted/transfer/scrap lines for alter3d.stock.request."""

    _name = 'alter3d.stock.request.line'
    _description = 'ALTER3D Stock Request Line'
    _inherit = ['alter3d.company.validator.mixin']
    _check_company_auto = True
    _order = 'id asc'

    request_id = fields.Many2one(
        'alter3d.stock.request',
        string='Stock Request',
        required=True,
        ondelete='cascade',
        index=True,
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        related='request_id.company_id',
        store=True,
        readonly=True,
        index=True,
    )
    product_id = fields.Many2one(
        'product.product',
        string='Product',
        required=True,
        check_company=True,
        domain="[('type', '=', 'consu')]",
        ondelete='restrict',
    )
    lot_id = fields.Many2one(
        'stock.lot',
        string='Lot / Spool',
        check_company=True,
        domain="[('product_id', '=', product_id)]",
        ondelete='restrict',
    )
    product_uom_id = fields.Many2one(
        'uom.uom',
        string='Unit',
        related='product_id.uom_id',
        readonly=True,
    )
    counted_qty = fields.Float(
        string='Counted / Move Qty',
        digits='Product Unit',
        required=True,
        default=1.0,
    )
    location_id = fields.Many2one(
        'stock.location',
        string='Source Zone Override',
        check_company=True,
    )
    location_dest_id = fields.Many2one(
        'stock.location',
        string='Dest Zone Override',
        check_company=True,
    )

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        for line in lines:
            if line.request_id.state != 'draft':
                raise AccessError(_('Cannot add lines to a non-draft stock request (RC-1).'))
        return lines

    def write(self, vals):
        if any(line.request_id.state != 'draft' for line in self):
            raise AccessError(_('Cannot modify lines of a non-draft stock request (RC-1).'))
        res = super().write(vals)
        if any(line.request_id.state != 'draft' for line in self):
            raise AccessError(_('Cannot move lines onto a non-draft stock request (RC-1).'))
        return res

    def unlink(self):
        if any(line.request_id.state != 'draft' for line in self):
            raise AccessError(_('Cannot delete lines of a non-draft stock request (RC-1).'))
        return super().unlink()
