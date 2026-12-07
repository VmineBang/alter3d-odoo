from odoo import Command, _, api, models
from odoo.exceptions import ValidationError


class Alter3dCompanyValidatorMixin(models.AbstractModel):
    """PA-01 / RC-9 strict non-null owning-company consistency validator."""

    _name = 'alter3d.company.validator.mixin'
    _description = 'ALTER3D Strict Company Consistency Validator Mixin'
    _check_company_auto = True

    _alter3d_company_excluded_fields = frozenset({
        'company_id',
        'create_uid',
        'write_uid',
        'message_ids',
        'message_follower_ids',
        'message_partner_ids',
        'message_main_attachment_id',
        'activity_ids',
        'website_message_ids',
        'rating_ids',
    })

    @api.model
    def _alter3d_get_company_rel_fields(self):
        """Return relational fields whose target comodel carries company ownership."""
        excluded = self._alter3d_company_excluded_fields
        rel_fields = []
        for fname, field in self._fields.items():
            if fname in excluded or not field.relational:
                continue
            if field.type in ('many2one', 'many2many') and not field.store:
                continue
            comodel_name = field.comodel_name
            if not comodel_name or comodel_name == 'res.company' or comodel_name not in self.env:
                continue
            target_model = self.env[comodel_name]
            if 'company_id' in target_model._fields or 'company_ids' in target_model._fields:
                rel_fields.append((fname, field))
        return rel_fields

    @api.model
    def _alter3d_check_target_records(self, company_id, fname, field, targets):
        """Enforce strict non-null company equality without leaking target names."""
        if not targets:
            return
        target_sudo = targets.sudo()
        # res.users carries both default company_id and granted company_ids; check granted membership.
        if 'company_id' in target_sudo._fields and field.comodel_name != 'res.users':
            for target in target_sudo:
                if not target.company_id:
                    raise ValidationError(_(
                        "Company consistency error on %(model)s field '%(field)s': "
                        "linked record must belong to a non-null owning company."
                    ) % {'model': self._name, 'field': fname})
                if target.company_id.id != company_id:
                    raise ValidationError(_(
                        "Company consistency error on %(model)s field '%(field)s': "
                        "cross-company link is forbidden."
                    ) % {'model': self._name, 'field': fname})
        elif 'company_ids' in target_sudo._fields:
            for target in target_sudo:
                if not target.company_ids or company_id not in target.company_ids.ids:
                    raise ValidationError(_(
                        "Company consistency error on %(model)s field '%(field)s': "
                        "linked record is not granted the owning company."
                    ) % {'model': self._name, 'field': fname})

    @api.model
    def _alter3d_validate_raw_rel_value(self, company_id, fname, field, raw_val):
        """Validate a relational value passed in create/write vals before DB mutation."""
        if not raw_val:
            return
        target_model = self.env[field.comodel_name].sudo()
        target_ids = []

        if field.type == 'many2one':
            if isinstance(raw_val, models.BaseModel):
                target_ids.extend(raw_val.ids)
            elif isinstance(raw_val, int):
                target_ids.append(raw_val)
        elif isinstance(raw_val, models.BaseModel):
            target_ids.extend(raw_val.ids)
        elif isinstance(raw_val, (list, tuple)):
            for item in raw_val:
                if isinstance(item, int):
                    target_ids.append(item)
                elif isinstance(item, (list, tuple)) and item:
                    cmd = item[0]
                    if cmd == Command.CREATE and len(item) >= 3 and isinstance(item[2], dict):
                        child_vals = item[2]
                        if 'company_id' in child_vals:
                            if not child_vals['company_id'] or child_vals['company_id'] != company_id:
                                raise ValidationError(_(
                                    "Company consistency error on %(model)s field '%(field)s': "
                                    "child record company must match owning company."
                                ) % {'model': self._name, 'field': fname})
                    elif cmd == Command.UPDATE and len(item) >= 3:
                        if item[1]:
                            target_ids.append(item[1])
                        if isinstance(item[2], dict) and 'company_id' in item[2]:
                            if not item[2]['company_id'] or item[2]['company_id'] != company_id:
                                raise ValidationError(_(
                                    "Company consistency error on %(model)s field '%(field)s': "
                                    "child record company must match owning company."
                                ) % {'model': self._name, 'field': fname})
                    elif cmd == Command.LINK and len(item) >= 2 and item[1]:
                        target_ids.append(item[1])
                    elif cmd == Command.SET and len(item) >= 3 and item[2]:
                        target_ids.extend(item[2])

        if target_ids:
            self._alter3d_check_target_records(company_id, fname, field, target_model.browse(target_ids))

    def _alter3d_validate_company_consistency(self):
        """Post-mutation verification across all company-owned relational links."""
        if 'company_id' not in self._fields:
            return
        rel_fields = self._alter3d_get_company_rel_fields()
        for rec in self:
            if not rec.company_id:
                raise ValidationError(_('Owning company is mandatory for %s records.') % self._name)
            rec_sudo = rec.sudo()
            for fname, field in rel_fields:
                targets = rec_sudo[fname]
                if targets:
                    self._alter3d_check_target_records(rec.company_id.id, fname, field, targets)

    @api.model_create_multi
    def create(self, vals_list):
        if 'company_id' in self._fields:
            company_field = self._fields['company_id']
            rel_fields = self._alter3d_get_company_rel_fields()
            is_computed_company = bool(company_field.compute or company_field.related)

            for vals in vals_list:
                if 'company_id' in vals and not vals['company_id']:
                    raise ValidationError(_('Owning company is mandatory for %s records.') % self._name)

                if 'company_id' in vals:
                    eff_company_id = vals['company_id']
                elif not is_computed_company:
                    eff_company_id = self.default_get(['company_id']).get('company_id') or self.env.company.id
                else:
                    eff_company_id = False

                if not is_computed_company and not eff_company_id:
                    raise ValidationError(_('Owning company is mandatory for %s records.') % self._name)

                if eff_company_id:
                    for fname, field in rel_fields:
                        if fname in vals:
                            self._alter3d_validate_raw_rel_value(eff_company_id, fname, field, vals[fname])

        records = super().create(vals_list)
        records._alter3d_validate_company_consistency()
        return records

    def write(self, vals):
        if 'company_id' in self._fields:
            if 'company_id' in vals and not vals['company_id']:
                raise ValidationError(_('Owning company cannot be cleared on %s records.') % self._name)

            rel_fields = self._alter3d_get_company_rel_fields()
            changing_company = 'company_id' in vals
            for rec in self:
                eff_company_id = vals['company_id'] if changing_company else rec.company_id.id
                if not eff_company_id:
                    raise ValidationError(_('Owning company is mandatory for %s records.') % self._name)
                rec_sudo = rec.sudo()
                for fname, field in rel_fields:
                    if fname in vals:
                        self._alter3d_validate_raw_rel_value(eff_company_id, fname, field, vals[fname])
                    elif changing_company:
                        existing_targets = rec_sudo[fname]
                        if existing_targets:
                            self._alter3d_check_target_records(eff_company_id, fname, field, existing_targets)

        res = super().write(vals)
        self._alter3d_validate_company_consistency()
        return res
