from odoo import SUPERUSER_ID, _, api, models
from odoo.exceptions import AccessError, ValidationError


_PROTECTED_OWNER_MODELS = frozenset({
    'res.partner',
    'product.template',
    'product.product',
    'stock.lot',
    'alter3d.stock.request',
    'alter3d.file.asset',
    'alter3d.file.version',
})
_VAULT_DELETE_TOKEN = object()


class IrAttachment(models.Model):
    """FD-8 / A2 / AR-1 / AR1-R1: Owning-record permission inheritance, write-before-blob, and share block."""

    _inherit = 'ir.attachment'

    @api.model
    @api.private
    def _is_alter3d_protected_owner(self, res_model):
        if not res_model:
            return False
        return res_model in _PROTECTED_OWNER_MODELS or res_model.startswith('alter3d.')

    @api.model
    @api.private
    def _resolve_owner_and_assert(self, res_model, res_id, operation, res_field=False):
        """AR-1: Verify owning record exists, actor holds permission, and company matches before blob write."""
        if not res_model or res_model not in self.env:
            raise AccessError(_('AR-1: Protected attachment requires a valid owning model.'))
        if not res_id or not isinstance(res_id, int):
            raise AccessError(_('AR-1: Protected attachment requires a saved owning record ID (save record first).'))

        owner = self.env[res_model].sudo().browse(res_id)
        if not owner.exists():
            raise ValidationError(_('AR-1: Owning record %(model)s(%(id)s) does not exist.') % {
                'model': res_model,
                'id': res_id,
            })

        # Allow internal user/company partner avatar writes cleanly without weakening business partners.
        is_internal_partner_avatar = (
            res_model == 'res.partner'
            and res_field
            and owner.alter3d_partner_role == 'internal'
        )
        owner_company_id = False
        if 'company_id' in owner._fields and owner.company_id:
            owner_company_id = owner.company_id.id

        if not self.env.su and self.env.uid != SUPERUSER_ID and not is_internal_partner_avatar:
            user_owner = self.env[res_model].browse(res_id)
            user_owner.check_access(operation)
            if owner_company_id and owner_company_id not in self.env.companies.ids:
                raise AccessError(_('AR-1: Cross-company attachment access is forbidden.'))

        return owner, owner_company_id, is_internal_partner_avatar

    @api.model_create_multi
    def create(self, vals_list):
        is_install = not self.env.registry.ready
        prepared = []
        for vals in vals_list:
            v = dict(vals)
            res_model = v.get('res_model')
            res_id = v.get('res_id')
            res_field = v.get('res_field')
            if not is_install and self._is_alter3d_protected_owner(res_model):
                if v.get('public') or v.get('access_token'):
                    raise AccessError(_('FD-8: Public sharing or access tokens on protected files are forbidden.'))
                _owner, owner_co_id, is_internal_avatar = self._resolve_owner_and_assert(
                    res_model, res_id, 'write', res_field=res_field
                )
                if not is_internal_avatar and owner_co_id:
                    if 'company_id' in v and v['company_id'] and v['company_id'] != owner_co_id:
                        raise ValidationError(_('AR-1: Attachment company_id must match owning record company_id.'))
                    v['company_id'] = owner_co_id
            prepared.append(v)
        return super().create(prepared)

    def write(self, vals):
        is_install = not self.env.registry.ready
        if not is_install:
            for att in self:
                att_sudo = att.sudo()
                cur_model = att_sudo.res_model
                cur_id = att_sudo.res_id
                target_model = vals.get('res_model', cur_model)
                target_id = vals.get('res_id', cur_id)
                is_protected = self._is_alter3d_protected_owner(cur_model) or self._is_alter3d_protected_owner(target_model)
                if not is_protected:
                    continue

                if vals.get('public') or vals.get('access_token'):
                    raise AccessError(_('FD-8: Protected files cannot be made public or assigned external share tokens.'))

                # AR1-R1: Block unchecked relinking of an existing protected attachment to another record.
                if (
                    ('res_model' in vals and vals['res_model'] != cur_model)
                    or ('res_id' in vals and vals['res_id'] != cur_id)
                ):
                    if cur_model and cur_id:
                        raise AccessError(_('AR1-R1: Relinking a protected attachment to another record is forbidden.'))

                _owner, owner_co_id, is_internal_avatar = self._resolve_owner_and_assert(
                    target_model,
                    target_id,
                    'write',
                    res_field=vals.get('res_field', att_sudo.res_field),
                )
                if not is_internal_avatar and owner_co_id and 'company_id' in vals:
                    if not vals['company_id'] or vals['company_id'] != owner_co_id:
                        raise ValidationError(_('AR-1: Attachment company_id cannot differ from owning record company.'))
        return super().write(vals)

    def generate_access_token(self):
        for att in self.sudo():
            if self._is_alter3d_protected_owner(att.res_model):
                raise AccessError(_('FD-8: Generating external share tokens for protected files is disabled.'))
        return super().generate_access_token()

    def _check_access(self, operation):
        """Enforce strict owning-record read/write/unlink + active-company match on protected attachments."""
        res = super()._check_access(operation)
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return res
        # Odoo 19 contract: return (forbidden, error_fn) so bulk paths (ir.attachment search, ir.binary)
        # filter cleanly instead of crashing on the first attachment whose owner is refused.
        forbidden = res[0] if res else self.browse()
        error_func = res[1] if res else None
        for att in self - forbidden:
            att_sudo = att.sudo()
            if self._is_alter3d_protected_owner(att_sudo.res_model) and att_sudo.res_id:
                try:
                    _owner, owner_co_id, is_internal_avatar = self._resolve_owner_and_assert(
                        att_sudo.res_model, att_sudo.res_id, 'write' if operation in ('write', 'create', 'unlink') else 'read',
                        res_field=att_sudo.res_field,
                    )
                    if not is_internal_avatar and owner_co_id and owner_co_id not in self.env.companies.ids:
                        raise AccessError(_('Cross-company attachment access refused.'))
                except AccessError as exc:
                    forbidden |= att
                    if error_func is None:
                        error_func = lambda msg=exc.args[0]: AccessError(msg)  # noqa: E731
        return (forbidden, error_func) if forbidden else None

    @api.private
    def _unlink_vault_attachments(self, _token=None):
        """R-10 / F2: Private orphan attachment cleanup requiring module-private token."""
        if _token is not _VAULT_DELETE_TOKEN:
            raise AccessError(_('R-10: Invalid vault attachment deletion token.'))
        if not self:
            return True
        return super(IrAttachment, self.sudo()).unlink()

    def unlink(self):
        is_install = not self.env.registry.ready
        if not is_install:
            Version = self.env['alter3d.file.version'].sudo()
            for att in self.sudo():
                if Version.search_count([('attachment_id', '=', att.id)]):
                    raise AccessError(_(
                        'FD-8 / R-10: Versioned vault attachments cannot be deleted directly; '
                        'use the file asset Draft delete or 90-day Trash workflow.'
                    ))
                if self._is_alter3d_protected_owner(att.res_model) and att.res_id and not att.res_field:
                    if not (self.env.su or self.env.uid == SUPERUSER_ID):
                        self._resolve_owner_and_assert(att.res_model, att.res_id, 'write')
        return super().unlink()
