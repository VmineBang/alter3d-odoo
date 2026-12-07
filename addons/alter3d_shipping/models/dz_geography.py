import json
from pathlib import Path

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


WILAYA_ZONE_SELECTION = [
    ('algiers_blida', 'Zone 1 — Alger & Blida'),
    ('north_center', 'Zone 2 — North Center'),
    ('east_west', 'Zone 3 — Coastal & Major East/West'),
    ('high_plateaus', 'Zone 4 — High Plateaus (Hauts Plateaux)'),
    ('south', 'Zone 5 — North Sahara / Oasis'),
    ('deep_south', 'Zone 6 — Grand Sud'),
]


class Alter3dDzWilaya(models.Model):
    """P12-02 & P12-05: Shared reference directory of all 58 Algerian Wilayas (01..58)."""

    _name = 'alter3d.dz.wilaya'
    _description = 'Algerian Wilaya (01-58)'
    _order = 'code_num asc, code asc'

    code = fields.Char(string='Wilaya Code', size=2, required=True, index=True)
    code_num = fields.Integer(string='Wilaya Number', required=True, index=True)
    name = fields.Char(string='Wilaya Name (FR)', required=True, index=True)
    name_ar = fields.Char(string='Wilaya Name (AR)')
    zone_tier = fields.Selection(
        selection=WILAYA_ZONE_SELECTION,
        string='Tariff Zone Tier',
        required=True,
        default='north_center',
    )
    has_stop_desk = fields.Boolean(string='Stop-Desk Available', default=True)
    default_home_fee_dzd = fields.Float(string='Default Home Fee (DA)', digits=(12, 2), default=600.0)
    default_stop_desk_fee_dzd = fields.Float(string='Default Stop-Desk Fee (DA)', digits=(12, 2), default=400.0)
    default_retour_fee_dzd = fields.Float(string='Default Retour Fee (DA)', digits=(12, 2), default=250.0)
    transit_days_est = fields.Integer(string='Estimated Transit (Days)', default=2)
    active = fields.Boolean(default=True)
    commune_ids = fields.One2many('alter3d.dz.commune', 'wilaya_id', string='Communes & Stop-Desks')

    _code_uniq = models.Constraint('unique(code)', 'Wilaya 2-digit code must be unique.')
    _code_num_uniq = models.Constraint('unique(code_num)', 'Wilaya number (1..58) must be unique.')

    @api.depends('code', 'name')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = f'{rec.code} - {rec.name}' if rec.code and rec.name else (rec.name or '')

    @api.constrains('code_num', 'default_home_fee_dzd', 'default_stop_desk_fee_dzd', 'default_retour_fee_dzd')
    def _check_wilaya_bounds(self):
        for rec in self:
            if rec.code_num < 1 or rec.code_num > 58:
                raise ValidationError(_('Algerian wilaya number must be between 1 and 58.'))
            if rec.default_home_fee_dzd < 0 or rec.default_stop_desk_fee_dzd < 0 or rec.default_retour_fee_dzd < 0:
                raise ValidationError(_('Default shipping and retour tariffs cannot be negative.'))

    @api.model
    @api.private
    def _assert_reference_catalog_editor(self):
        """PD-9: Shared geographic reference catalog is editable only by Owner or Manager."""
        if not self.env.registry.ready or self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if user and (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        ):
            return True
        raise AccessError(_('PD-9: Only Operational Owners or Managers may modify the 58-Wilaya reference catalog.'))

    @api.model_create_multi
    def create(self, vals_list):
        self._assert_reference_catalog_editor()
        return super().create(vals_list)

    def write(self, vals):
        self._assert_reference_catalog_editor()
        return super().write(vals)

    def unlink(self):
        self._assert_reference_catalog_editor()
        return super().unlink()


class Alter3dDzCommune(models.Model):
    """P12-05: Algerian Commune & Courier Stop-Desk hub directory."""

    _name = 'alter3d.dz.commune'
    _description = 'Algerian Commune & Stop-Desk Hub'
    _order = 'wilaya_id asc, name asc'

    name = fields.Char(string='Commune Name', required=True, index=True)
    name_ar = fields.Char(string='Commune Name (AR)')
    daira_name = fields.Char(string='Daïra')
    wilaya_id = fields.Many2one(
        'alter3d.dz.wilaya',
        string='Wilaya',
        required=True,
        index=True,
        ondelete='cascade',
    )
    wilaya_code = fields.Char(related='wilaya_id.code', store=True, readonly=True)
    has_stop_desk = fields.Boolean(string='Has Courier Stop-Desk', default=False)
    stop_desk_code = fields.Char(string='Yalidine / Stop-Desk Center Code', index=True)
    stop_desk_address = fields.Char(string='Stop-Desk Desk Address')
    active = fields.Boolean(default=True)

    _wilaya_commune_uniq = models.Constraint(
        'unique(wilaya_id, name)',
        'Commune name must be unique within its Wilaya.',
    )

    @api.depends('name', 'wilaya_id.code', 'stop_desk_code')
    def _compute_display_name(self):
        for rec in self:
            wcode = rec.wilaya_id.code or ''
            suffix = f' [{rec.stop_desk_code}]' if rec.stop_desk_code else ''
            rec.display_name = f'{wcode} - {rec.name}{suffix}' if wcode else f'{rec.name}{suffix}'

    @api.model_create_multi
    def create(self, vals_list):
        self.env['alter3d.dz.wilaya']._assert_reference_catalog_editor()
        return super().create(vals_list)

    def write(self, vals):
        self.env['alter3d.dz.wilaya']._assert_reference_catalog_editor()
        return super().write(vals)

    def unlink(self):
        self.env['alter3d.dz.wilaya']._assert_reference_catalog_editor()
        return super().unlink()

    @api.model
    @api.private
    def _seed_1541_algerian_communes(self):
        """Idempotently bulk-seed all 1,541 official Algerian Baladiyat across 58 wilayas without touching XML hubs."""
        self.env['alter3d.dz.wilaya']._assert_reference_catalog_editor()
        json_path = Path(__file__).resolve().parent.parent / 'data' / 'dz_1541_communes.json'
        if not json_path.is_file():
            return 0

        with json_path.open('r', encoding='utf-8') as fh:
            commune_rows = json.load(fh)
        if not isinstance(commune_rows, list) or not commune_rows:
            return 0

        Wilaya = self.env['alter3d.dz.wilaya'].sudo().with_context(active_test=False)
        wilaya_by_code = {str(w.code).zfill(2): w.id for w in Wilaya.search([]) if w.code}
        if not wilaya_by_code:
            return 0

        self.env.cr.execute('SELECT wilaya_id, name FROM alter3d_dz_commune')
        existing_pairs = {(int(r[0]), r[1]) for r in self.env.cr.fetchall() if r[0] and r[1]}

        to_create = []
        for item in commune_rows:
            if not isinstance(item, dict):
                continue
            wcode = str(item.get('w') or '').strip().zfill(2)
            wid = wilaya_by_code.get(wcode)
            cname = (item.get('n') or '').strip()
            if not wid or not cname or (wid, cname) in existing_pairs:
                continue
            existing_pairs.add((wid, cname))
            to_create.append({
                'wilaya_id': wid,
                'name': cname,
                'name_ar': (item.get('a') or '').strip() or False,
                'daira_name': (item.get('d') or '').strip() or False,
                'has_stop_desk': False,
                'active': True,
            })

        if to_create:
            self.sudo().create(to_create)
        return len(to_create)
