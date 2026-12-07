from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


_TOOLING_COMPUTED_PROTECTED = frozenset({'shot_life_used_pct', 'shot_life_alert'})


class Alter3dMoldToolingDocuments(models.Model):
    """PRO-10 & PRO-11: Mold Tooling shot-life warning %, shrinkage & fail-closed CACQE QR label."""

    _inherit = 'alter3d.mold.tooling'

    shot_life_warn_pct = fields.Float(
        string='Shot-Life Warning Threshold (%)',
        digits=(5, 2),
        required=True,
        default=80.0,
        tracking=True,
    )
    shot_life_used_pct = fields.Float(
        string='Shot-Life Used (%)',
        digits=(6, 2),
        compute='_compute_shot_life_alert',
        store=True,
    )
    shot_life_alert = fields.Selection(
        selection=[
            ('ok', 'OK / Healthy'),
            ('warn_80', 'Warning: Approaching Shot-Life Limit'),
            ('retired_limit', 'Shot Limit Reached / Retired'),
        ],
        string='Shot-Life Alert (PRO-10)',
        compute='_compute_shot_life_alert',
        store=True,
        tracking=True,
    )
    shrinkage_pct = fields.Float(
        string='Measured Shrinkage (%)',
        digits=(5, 2),
        default=0.5,
        tracking=True,
    )
    food_grade_qr_payload = fields.Char(
        string='CACQE Traceability QR Payload',
        compute='_compute_food_grade_qr_payload',
    )

    @api.constrains('shot_life_warn_pct', 'shrinkage_pct')
    def _check_pro10_thresholds(self):
        for rec in self:
            if rec.shot_life_warn_pct <= 0.0 or rec.shot_life_warn_pct > 100.0:
                raise ValidationError(_('PRO-10: shot_life_warn_pct must be between 0.01 and 100.0%.'))
            if rec.shrinkage_pct < 0.0 or rec.shrinkage_pct > 25.0:
                raise ValidationError(_('PRO-10: shrinkage_pct must be between 0 and 25%.'))

    @api.depends('cycle_count', 'max_cycles', 'shot_life_warn_pct', 'state')
    def _compute_shot_life_alert(self):
        for rec in self:
            max_c = int(rec.max_cycles or 0)
            cyc = int(rec.cycle_count or 0)
            if max_c > 0:
                used = round(min(999.99, (cyc / float(max_c)) * 100.0), 2)
            else:
                used = 0.0
            rec.shot_life_used_pct = used
            if rec.state == 'retired' or (max_c > 0 and cyc >= max_c):
                rec.shot_life_alert = 'retired_limit'
            elif max_c > 0 and used >= float(rec.shot_life_warn_pct or 80.0):
                rec.shot_life_alert = 'warn_80'
            else:
                rec.shot_life_alert = 'ok'

    @api.depends('code', 'company_id', 'is_food_contact', 'food_grade_cert_ref', 'mold_family', 'shore_hardness_a')
    def _compute_food_grade_qr_payload(self):
        for rec in self:
            if rec.is_food_contact and (rec.food_grade_cert_ref or '').strip():
                cert = rec.food_grade_cert_ref.strip()
                rec.food_grade_qr_payload = (
                    f'ALTER3D-CACQE|CO={rec.company_id.id}|TOOL={rec.code}|'
                    f'CERT={cert}|FAM={rec.mold_family}|SHORE={rec.shore_hardness_a}'
                )
            else:
                rec.food_grade_qr_payload = False

    def write(self, vals):
        if _TOOLING_COMPUTED_PROTECTED & set(vals) and not self.env.su:
            raise AccessError(_('RC-2: Shot-life computed alert fields cannot be forged directly.'))
        if 'shot_life_warn_pct' in vals and not self.env.su and self.env.registry.ready:
            for rec in self:
                rec._assert_tooling_staff()
        return super().write(vals)

    @api.private
    def _record_pour_cycles(self, cycles=1, source_ref=False):
        """Ensure ORM pending cycle writes are flushed before row-locked SQL SELECT FOR UPDATE."""
        self.flush_recordset(['state', 'cycle_count', 'max_cycles'])
        return super()._record_pour_cycles(cycles=cycles, source_ref=source_ref)

    @api.private
    def _assert_food_grade_qr_eligible(self):
        """PRO-11 / LEGAL-01: Hard ValidationError gate blocking CACQE label unless food-contact & certified."""
        for rec in self:
            if not rec.is_food_contact:
                raise ValidationError(_(
                    'PRO-11 Refusal: Tooling "%s" is NOT Food-Contact (is_food_contact=False). '
                    'CACQE Food-Grade QR label cannot be printed.'
                ) % rec.name)
            if rec.mold_family == 'tin_silicone':
                raise ValidationError(_(
                    'LEGAL-01 / PRO-11 Refusal: Tin-Cure Silicone tooling "%s" can never carry a Food-Grade QR label.'
                ) % rec.name)
            if not (rec.food_grade_cert_ref or '').strip():
                raise ValidationError(_(
                    "PRO-11 Refusal: Tooling \"%s\" lacks a valid Certificat d'Alimentarité / CACQE reference."
                ) % rec.name)
            job = rec.sudo().source_mold_job_id
            if job and job.primary_material_lot_id:
                lot = job.primary_material_lot_id
                if not lot.is_food_contact or not (lot.food_grade_cert_ref or '').strip():
                    raise ValidationError(_(
                        'PRO-11 Refusal: Source material lot "%s" on mold job is not Food-Contact certified.'
                    ) % lot.name)
        return True

    def action_print_food_grade_qr_label(self):
        """PRO-11: Validate food-grade certification and launch CACQE QR Label report."""
        self.ensure_one()
        self._assert_food_grade_qr_eligible()
        return self.env.ref('alter3d_documents.action_report_food_grade_qr_label').report_action(self)

    def action_print_tooling_shot_label(self):
        self.ensure_one()
        return self.env.ref('alter3d_documents.action_report_mold_tooling_label').report_action(self)


class Alter3dMoldJobWeightCalc(models.Model):
    _inherit = 'alter3d.mold.job'

    def action_open_mold_weight_wizard(self):
        self.ensure_one()
        self._assert_mold_staff()
        return {
            'name': _('Dual Mold Weight Calculator (MOLD-CALC-01)'),
            'type': 'ir.actions.act_window',
            'res_model': 'alter3d.mold.weight.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_company_id': self.company_id.id,
                'default_mold_job_id': self.id,
                'default_mold_master_id': self.master_id.id if self.master_id else False,
            },
        }
