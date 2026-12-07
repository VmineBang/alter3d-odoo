from odoo import fields, models


class Alter3dPhaseProbe(models.Model):
    """Phase 0-1 audited probe model enforcing mandatory owning-company isolation."""

    _name = 'alter3d.phase.probe'
    _description = 'ALTER3D Phase 0 Multi-Company Audit Probe'
    _inherit = ['alter3d.company.validator.mixin']
    _check_company_auto = True
    _order = 'id desc'

    name = fields.Char(required=True)
    probe_code = fields.Char(required=True, index=True)
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        default=lambda self: self.env.company,
    )
    parent_id = fields.Many2one(
        'alter3d.phase.probe',
        string='Parent Probe',
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Related Partner',
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    active = fields.Boolean(default=True)
    notes = fields.Text()

    _probe_code_company_uniq = models.Constraint(
        'unique (company_id, probe_code)',
        'Probe code must be unique per owning company.',
    )
