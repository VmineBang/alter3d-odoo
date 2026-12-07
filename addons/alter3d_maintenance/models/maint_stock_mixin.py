from odoo import _, api, models
from odoo.exceptions import AccessError, ValidationError

from .maint_tokens import MAINT_STAFF_GROUPS


_CONSUMPTION_LOCATION_NAMES = {
    'maintenance': 'Maintenance Consumption',
    'repair': 'Repair Consumption',
}

_NON_STOCK_CATALOG_TYPES = ('filament', 'service', 'print_service')


class Alter3dMaintStockMixin(models.AbstractModel):
    """Shared server-side spare-part stock issue through the authorized R-08 hook."""

    _name = 'alter3d.maint.stock.mixin'
    _description = 'ALTER3D Maintenance & Repair Stock Issue Helper'

    @api.private
    def _alter3d_assert_staff(self, company, groups=MAINT_STAFF_GROUPS, label='this operation'):
        """Named, company-granted staff user holding one of the groups (never su)."""
        user = self.env.user
        if self.env.su or not user or not user.active:
            raise AccessError(_('A named staff account is required for %s.') % label)
        company_id = company.id if hasattr(company, 'id') else int(company)
        if company_id not in user.company_ids.ids or company_id not in self.env.companies.ids:
            raise AccessError(_('You are not granted access to the owning company.'))
        if not any(user.has_group(grp) for grp in groups):
            raise AccessError(_('Your role is not authorized for %s.') % label)
        return True

    @api.model
    @api.private
    def _alter3d_main_warehouse(self, company):
        wh = self.env['stock.warehouse'].sudo().search(
            [('company_id', '=', company.id)],
            order='is_alter3d_main_warehouse desc, id asc',
            limit=1,
        )
        if not wh:
            raise ValidationError(_('Main warehouse not found for company %s.') % company.name)
        return wh

    @api.model
    @api.private
    def _alter3d_consumption_location(self, company, kind):
        name = _CONSUMPTION_LOCATION_NAMES[kind]
        Location = self.env['stock.location'].sudo().with_context(active_test=False)
        loc = Location.search([
            ('company_id', '=', company.id),
            ('name', '=', name),
            ('usage', '=', 'inventory'),
        ], limit=1)
        if not loc:
            loss = Location.search([('company_id', '=', company.id), ('usage', '=', 'inventory')], limit=1)
            parent = loss.location_id or self.env.ref('stock.stock_location_locations_virtual', raise_if_not_found=False)
            loc = Location.create({
                'name': name,
                'usage': 'inventory',
                'company_id': company.id,
                'location_id': parent.id if parent else False,
            })
        elif not loc.active:
            loc.active = True
        return loc

    @api.model
    @api.private
    def _alter3d_issue_stock(self, company, product, qty, lot, kind, ref):
        """Issue stock from the main warehouse to the consumption location; return (picking, unit_cost)."""
        if not qty or qty <= 0.0:
            raise ValidationError(_('Spare part quantity must be strictly positive.'))
        product_s = product.sudo()
        if product_s.company_id != company:
            raise ValidationError(_('Spare part must belong to the same owning company.'))
        if not product_s.is_storable:
            raise ValidationError(_('Spare part %s is not a stocked product.') % product_s.display_name)
        if product_s.alter3d_catalog_type in _NON_STOCK_CATALOG_TYPES:
            raise ValidationError(_('Product %s cannot be issued as a spare part.') % product_s.display_name)
        lot_s = lot.sudo() if lot else False
        if lot_s:
            if lot_s.company_id != company or lot_s.product_id != product_s:
                raise ValidationError(_('Selected lot/serial does not match the spare part or owning company.'))
        elif product_s.tracking != 'none':
            raise ValidationError(_('Tracked spare part %s requires selecting a lot/serial.') % product_s.display_name)
        self.env.cr.execute(
            'UPDATE product_product SET write_date = write_date WHERE id = %s',
            (product_s.id,),
            log_exceptions=False,
        )
        wh = self._alter3d_main_warehouse(company)
        dest = self._alter3d_consumption_location(company, kind)
        unit_cost = float(product_s.with_company(company).standard_price or 0.0)
        with self.env.cr.savepoint():
            picking = self.env['alter3d.stock.request']._post_authorized_production_move(
                company, product_s, qty, wh.lot_stock_id, dest,
                lot=lot_s, job_ref=ref, job_id=0,
            )
        return picking, unit_cost

    @api.model
    @api.private
    def _alter3d_default_team(self, company):
        Team = self.env['maintenance.team'].sudo()
        team = Team.search([('company_id', '=', company.id)], limit=1)
        if not team:
            team = Team.create({'name': 'Workshop Maintenance', 'company_id': company.id})
        return team
