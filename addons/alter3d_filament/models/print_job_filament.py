from odoo import _, fields, models
from odoo.exceptions import ValidationError


class Alter3dPrintJobFilament(models.Model):
    _inherit = 'alter3d.print.job'

    allocated_spool_id = fields.Many2one(
        'alter3d.filament.spool',
        string='Primary Allocated Spool',
        check_company=True,
        ondelete='restrict',
    )
    filament_consumption_ids = fields.One2many(
        'alter3d.filament.consumption',
        'job_id',
        string='Filament Consumption Events',
        readonly=True,
    )

    def action_auto_allocate_spool(self):
        """P6-02: Auto-select a compatible open spool (> 0g, matching material/nozzle/food-contact)."""
        Spool = self.env['alter3d.filament.spool']
        from odoo.addons.alter3d_security.models.alter3d_security_settings import _WORKFLOW_TOKEN

        for job in self:
            job._assert_workshop_or_commercial_actor(job.company_id, allow_sales=False)
            candidates = Spool._find_compatible_spools(
                company=job.company_id,
                material_type=job.required_material,
                color_name=job.required_color,
                required_grams=job.sudo().estimated_total_grams,
                require_food_contact=job.is_food_contact,
            )
            if not candidates:
                raise ValidationError(_(
                    'No active compatible filament spool with >= %(grams).2fg found for %(mat)s in %(co)s.'
                ) % {
                    'grams': job.sudo().estimated_total_grams,
                    'mat': job.required_material,
                    'co': job.company_id.name,
                })
            chosen = candidates[0]
            if chosen.needs_drying:
                raise ValidationError(_(
                    'Compatible spool %s requires filament drying (humidity / exposure exceeded) before printing.'
                ) % chosen.name)
            job._write_guarded({'allocated_spool_id': chosen.id}, _token=_WORKFLOW_TOKEN)
        return True


class Alter3dPrintAttemptFilament(models.Model):
    _inherit = 'alter3d.print.attempt'

    spool_id = fields.Many2one(
        'alter3d.filament.spool',
        string='Consumed Spool',
        check_company=True,
        ondelete='restrict',
    )
    filament_consumption_ids = fields.One2many(
        'alter3d.filament.consumption',
        'attempt_id',
        string='Spool Deductions',
        readonly=True,
    )

    def action_record_spool_consumption(
        self,
        spool=False,
        grams=None,
        is_waste=None,
        failure_tag=False,
        variance_reason=False,
        idempotency_key=False,
    ):
        """Record atomic spool consumption for this attempt using R-16 purge tolerance & D-4 stock sync."""
        self.ensure_one()
        self.job_id._assert_workshop_or_commercial_actor(self.company_id, allow_sales=False)
        target_spool = (
            spool
            if isinstance(spool, models.BaseModel)
            else (self.env['alter3d.filament.spool'].browse(int(spool)) if spool else (self.spool_id or self.job_id.allocated_spool_id))
        )
        if not target_spool:
            raise ValidationError(_('Select an active filament spool before recording consumption.'))
        if self.spool_id != target_spool:
            self.sudo().write({'spool_id': target_spool.id})

        deduct_g = float(self.actual_grams if grams is None else grams)
        waste_flag = (self.state == 'failed') if is_waste is None else bool(is_waste)
        idem = idempotency_key or (f'ATT-{self.id}-SPOOL-{target_spool.id}' if not self.filament_consumption_ids else False)

        return target_spool.action_consume_grams(
            grams=deduct_g,
            job=self.job_id,
            attempt=self,
            estimated_grams=self.estimated_grams,
            is_waste=waste_flag,
            failure_tag=failure_tag or self.failure_tag,
            variance_reason=variance_reason,
            idempotency_key=idem,
        )
