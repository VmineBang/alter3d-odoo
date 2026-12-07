import json

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


ROLE_CODE_SELECTION = [
    ('owner', 'Operational Owner'),
    ('partner', 'Partner / Shareholder'),
    ('manager', 'Workshop / Operations Manager'),
    ('sales', 'Sales'),
    ('finance', 'Accounting / Finance'),
    ('warehouse', 'Warehouse'),
    ('purchasing', 'Purchasing'),
    ('shipping', 'Shipping / Dispatch'),
    ('production', 'Production / Workshop'),
    ('printer_operator', 'Printer Operator'),
    ('technician', 'Technician / Maintenance'),
    ('reporting', 'Reporting (Read-Only)'),
]

UI_THEME_MODE_SELECTION = [
    ('dark', 'Dark'),
    ('light', 'Light'),
    ('mix', 'Mix'),
]

THEME_PREVIEW_SELECTION = [
    ('dark', 'Dark'),
    ('light', 'Light'),
    ('mix', 'Mix'),
    ('react_bits_matte', 'Alter 3D Print — Matte React Bits (Legacy)'),
    ('coreui_cobalt_light', 'Alter 3D Print — CoreUI Cobalt Light (Legacy)'),
    ('vision_cornell_light', 'Alter 3D Print — Cobalt & Carbon Light (Legacy)'),
    ('vision_cornell_dark', 'Alter 3D Print — Carbon Night Mode (Legacy)'),
    ('option_1_linear_atelier', 'Cobalt Precision — High-Contrast Technical (Legacy)'),
    ('option_2_mercury_executive', 'Executive Slate — Calm Financial (Legacy)'),
    ('option_3_claude_editorial', 'Warm Paper — Editorial Light (Legacy)'),
    ('option_4_swiss_telemetry', 'Shop-Floor HUD — High-Density Telemetry (Legacy)'),
]

LEGACY_THEME_MODE_MAP = {
    'dark': 'dark',
    'light': 'light',
    'mix': 'mix',
    'react_bits_matte': 'dark',
    'vision_cornell_dark': 'dark',
    'option_1_linear_atelier': 'dark',
    'option_4_swiss_telemetry': 'dark',
    'coreui_cobalt_light': 'light',
    'vision_cornell_light': 'light',
    'option_2_mercury_executive': 'light',
    'option_3_claude_editorial': 'light',
}


def normalize_theme_mode(raw_mode):
    """Map canonical or legacy theme keys onto ('dark', 'light', 'mix'); returns None if invalid."""
    if not raw_mode or not isinstance(raw_mode, str):
        return None
    return LEGACY_THEME_MODE_MAP.get(raw_mode.strip().lower())


class Alter3dRoleWorkspaceProfile(models.Model):
    """Phase 19A Step 1: Explicit simplified menu, shortcut & default widget blueprint per work role."""

    _name = 'alter3d.role.workspace.profile'
    _description = 'ALTER3D 12-Role Simplified Workspace Profile'
    _order = 'sequence asc, id asc'

    sequence = fields.Integer(default=10, required=True)
    active = fields.Boolean(default=True)
    role_code = fields.Selection(
        selection=ROLE_CODE_SELECTION,
        string='Work Role',
        required=True,
        index=True,
    )
    name = fields.Char(string='Workspace Profile Title', required=True)
    group_id = fields.Many2one(
        'res.groups',
        string='Security Group',
        required=True,
        ondelete='restrict',
    )
    primary_focus = fields.Char(string='Everyday Focus Summary', required=True)
    allow_financial_widgets = fields.Boolean(
        string='Eligible for Financial/Cost Widgets',
        default=False,
        readonly=True,
        help='Server-enforced: True ONLY for Operational Owner and Accounting/Finance.',
    )
    default_density = fields.Selection(
        selection=[('compact', 'Compact'), ('comfortable', 'Comfortable')],
        string='Default Density',
        required=True,
        default='comfortable',
    )
    default_animation_level = fields.Selection(
        selection=[('none', 'None (0ms)'), ('subtle', 'Subtle (180ms)'), ('rich', 'Rich Spring (280ms)')],
        string='Default Motion Style',
        required=True,
        default='subtle',
    )
    recommended_theme = fields.Selection(
        selection=THEME_PREVIEW_SELECTION,
        string='Recommended Visual Direction',
        required=True,
        default='dark',
    )
    visible_menus_json = fields.Text(
        string='Kept Everyday Menus (JSON)',
        required=True,
        default='[]',
    )
    hidden_menus_json = fields.Text(
        string='Hidden / Simplified Clutter (JSON)',
        required=True,
        default='[]',
    )
    quick_actions_json = fields.Text(
        string='Quick Launch Shortcuts (JSON)',
        required=True,
        default='[]',
    )
    default_widgets_json = fields.Text(
        string='Default Dashboard Widgets (JSON)',
        required=True,
        default='[]',
    )

    _role_code_uniq = models.Constraint(
        'unique(role_code)',
        'Each ALTER3D work role must have a single canonical workspace profile.',
    )

    @api.model
    @api.private
    def _assert_profile_admin(self):
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if not user or not user.active or not user.has_group('alter3d_security.group_alter3d_owner'):
            raise AccessError(_('Only an Operational Owner may modify 12-Role Workspace Simplification Profiles.'))
        return True

    @api.constrains('role_code', 'allow_financial_widgets', 'visible_menus_json', 'hidden_menus_json', 'quick_actions_json', 'default_widgets_json')
    def _check_profile_integrity(self):
        for rec in self:
            if rec.allow_financial_widgets and rec.role_code not in ('owner', 'finance'):
                raise ValidationError(_(
                    'Phase 19A Security Rule: Financial/cost dashboard eligibility can only be enabled for Owner or Finance.'
                ))
            for fname in ('visible_menus_json', 'hidden_menus_json', 'quick_actions_json', 'default_widgets_json'):
                raw = rec[fname] or '[]'
                try:
                    parsed = json.loads(raw)
                except ValueError as exc:
                    raise ValidationError(_('Invalid JSON in %s: %s') % (fname, exc)) from exc
                if not isinstance(parsed, list):
                    raise ValidationError(_('Field %s must contain a JSON list.') % fname)

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.registry.ready:
            self._assert_profile_admin()
        for vals in vals_list:
            vals['allow_financial_widgets'] = bool(vals.get('role_code') in ('owner', 'finance'))
        return super().create(vals_list)

    def write(self, vals):
        if self.env.registry.ready:
            self._assert_profile_admin()
        if 'allow_financial_widgets' in vals or 'role_code' in vals:
            for rec in self:
                eff_role = vals.get('role_code', rec.role_code)
                if vals.get('allow_financial_widgets', rec.allow_financial_widgets) and eff_role not in ('owner', 'finance'):
                    raise AccessError(_('Cannot grant financial widget eligibility to non-Owner/non-Finance role profiles.'))
        return super().write(vals)

    def unlink(self):
        raise AccessError(_('Canonical 12-role workspace profiles cannot be deleted.'))

    @api.model
    @api.private
    def resolve_profile_for_user(self, user=None):
        """Return highest-priority matching workspace profile for user (ordered by sequence asc)."""
        target_user = (user or self.env.user).sudo()
        profiles = self.sudo().search([('active', '=', True)], order='sequence asc, id asc')
        user_group_ids = set(target_user.group_ids.ids)
        for prof in profiles:
            if prof.group_id.id in user_group_ids:
                return prof
        return profiles[-1:] if profiles else self.browse()
