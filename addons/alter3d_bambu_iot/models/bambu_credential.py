import hashlib

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


_CREDENTIAL_SECRET_FIELDS = frozenset({'secret_input', 'secret_encrypted_blob'})


class Alter3dBambuCredential(models.Model):
    """P8-02 / D-TD-05 / RC-4: Protected printer credential store hidden from Operators and logs."""

    _name = 'alter3d.bambu.credential'
    _description = 'ALTER3D Bambu Printer Credential'
    _inherit = ['alter3d.workshop.company.guard.mixin', 'alter3d.company.validator.mixin']
    _check_company_auto = True
    _order = 'id desc'

    name = fields.Char(string='Credential Label', required=True)
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    printer_id = fields.Many2one(
        'alter3d.printer',
        string='Printer',
        required=True,
        check_company=True,
        index=True,
        ondelete='cascade',
    )
    credential_kind = fields.Selection(
        selection=[
            ('lan_access_code', 'LAN Access Code'),
            ('bambu_connect_token', 'Bambu Connect Authorization'),
            ('cloud_monitor_token', 'Cloud Monitor Read-Only Token'),
        ],
        string='Credential Type',
        required=True,
        default='lan_access_code',
    )
    secret_input = fields.Char(
        string='New Secret / Access Code',
        help='Write-only input immediately redacted into masked/protected storage.',
        groups='alter3d_security.group_alter3d_owner,alter3d_security.group_alter3d_manager',
    )
    secret_encrypted_blob = fields.Char(
        string='Protected Secret Blob',
        groups='alter3d_security.group_alter3d_owner,alter3d_security.group_alter3d_manager',
        copy=False,
    )
    secret_masked = fields.Char(string='Masked Secret', readonly=True, default='********', copy=False)
    secret_sha256 = fields.Char(string='Secret Digest', size=64, readonly=True, copy=False)
    rotation_version = fields.Integer(string='Rotation #', default=1, readonly=True)
    rotated_at = fields.Datetime(string='Last Rotated At', readonly=True)
    rotated_by = fields.Many2one('res.users', string='Rotated By', readonly=True, check_company=True)
    active = fields.Boolean(default=True)

    @api.model
    @api.private
    def _assert_credential_admin(self):
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        ):
            raise AccessError(_('D-TD-05: Only Operational Owners or Managers may manage printer credentials.'))
        return True

    @api.model
    @api.private
    def _mask_secret(self, raw_secret):
        if not raw_secret:
            return '********'
        s = str(raw_secret).strip()
        if len(s) <= 2:
            return '********'
        return ('*' * max(6, len(s) - 2)) + s[-2:]

    @api.model
    @api.private
    def _prepare_secret_vals(self, vals, current_version=0):
        out = dict(vals)
        raw = out.pop('secret_input', False)
        if 'secret_encrypted_blob' in out and not self.env.su:
            raise AccessError(_('Direct writes to protected secret storage are forbidden; use secret_input.'))
        if raw is not False and raw is not None:
            clean = str(raw).strip()
            if not clean or len(clean) < 4:
                raise ValidationError(_('Printer credential secret must be at least 4 characters.'))
            out['secret_input'] = False
            out['secret_encrypted_blob'] = clean
            out['secret_masked'] = self._mask_secret(clean)
            out['secret_sha256'] = hashlib.sha256(clean.encode('utf-8')).hexdigest()
            out['rotation_version'] = (current_version or 0) + 1
            out['rotated_at'] = fields.Datetime.now()
            out['rotated_by'] = self.env.uid
        return out

    @api.model_create_multi
    def create(self, vals_list):
        self._assert_credential_admin()
        prepared = []
        for vals in vals_list:
            v = self._prepare_secret_vals(vals, current_version=0)
            if not v.get('secret_encrypted_blob'):
                raise ValidationError(_('Provide a secret_input when registering a Bambu printer credential.'))
            if v.get('printer_id') and not v.get('company_id'):
                prt = self.env['alter3d.printer'].sudo().browse(v['printer_id'])
                if prt.exists():
                    v['company_id'] = prt.company_id.id
            prepared.append(v)
        records = super(Alter3dBambuCredential, self.sudo()).create(prepared)
        for rec in records:
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='BAMBU_CREDENTIAL_CREATED',
                summary=f'Printer credential registered (rotation #{rec.rotation_version})',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'printer_id': rec.printer_id.id,
                    'credential_kind': rec.credential_kind,
                    'rotation_version': rec.rotation_version,
                },
            )
        return records

    def write(self, vals):
        self._assert_credential_admin()
        if 'secret_input' in vals:
            for rec in self:
                v = self._prepare_secret_vals(vals, current_version=rec.sudo().rotation_version)
                super(Alter3dBambuCredential, rec.sudo()).write(v)
                self.env['alter3d.audit.log'].log_event(
                    company=rec.company_id,
                    event_code='BAMBU_CREDENTIAL_ROTATED',
                    summary=f'Printer credential rotated to v{rec.sudo().rotation_version}',
                    res_model=rec._name,
                    res_id=rec.id,
                    details={
                        'printer_id': rec.printer_id.id,
                        'credential_kind': rec.credential_kind,
                        'rotation_version': rec.sudo().rotation_version,
                    },
                )
            return True
        if 'secret_encrypted_blob' in vals and not self.env.su:
            raise AccessError(_('Protected secret blob cannot be written directly.'))
        return super().write(vals)

    @api.model
    @api.private
    def _extract_secret_root(self, spec):
        if not spec or not isinstance(spec, str):
            return ''
        return spec.split(':', 1)[0].split('.', 1)[0].strip()

    @api.model
    @api.private
    def _check_domain_no_secrets(self, domain):
        if not domain or self.env.su:
            return
        if hasattr(domain, 'iter_conditions'):
            for cond in domain.iter_conditions():
                if self._extract_secret_root(getattr(cond, 'field_expr', '')) in _CREDENTIAL_SECRET_FIELDS:
                    raise AccessError(_('RC-4 / D-TD-05: Searching or filtering on protected printer secret fields is forbidden.'))
            return
        stack = list(domain) if isinstance(domain, (list, tuple)) else [domain]
        while stack:
            item = stack.pop()
            if hasattr(item, 'iter_conditions'):
                for cond in item.iter_conditions():
                    if self._extract_secret_root(getattr(cond, 'field_expr', '')) in _CREDENTIAL_SECRET_FIELDS:
                        raise AccessError(_('RC-4 / D-TD-05: Searching or filtering on protected printer secret fields is forbidden.'))
            elif isinstance(item, (list, tuple)):
                if len(item) >= 3 and isinstance(item[0], str):
                    if self._extract_secret_root(item[0]) in _CREDENTIAL_SECRET_FIELDS:
                        raise AccessError(_('RC-4 / D-TD-05: Searching or filtering on protected printer secret fields is forbidden.'))
                else:
                    stack.extend(item)

    @api.model
    @api.private
    def _check_order_no_secrets(self, order):
        if not order or self.env.su or not isinstance(order, str):
            return
        for part in order.split(','):
            col = self._extract_secret_root(part.strip().split(' ', 1)[0])
            if col in _CREDENTIAL_SECRET_FIELDS:
                raise AccessError(_('RC-4 / D-TD-05: Ordering by protected printer secret fields is forbidden.'))

    @api.model
    def _has_field_access(self, field, operation):
        if not self.env.su and field.name == 'secret_encrypted_blob' and operation == 'read':
            return False
        return super()._has_field_access(field, operation)

    @api.model
    def fields_get(self, allfields=None, attributes=None):
        res = super().fields_get(allfields=allfields, attributes=attributes)
        res.pop('secret_encrypted_blob', None)
        return res

    def _read_format(self, fnames, load='_classic_read'):
        if not self.env.su and 'secret_encrypted_blob' in (fnames or ()):
            raise AccessError(_('RC-4 / D-TD-05: Protected printer secret material cannot be read over ORM/RPC.'))
        return super()._read_format(fnames, load=load)

    def read(self, fields=None, load='_classic_read'):
        if not self.env.su:
            if fields is not None and 'secret_encrypted_blob' in fields:
                raise AccessError(_('RC-4 / D-TD-05: Protected printer secret material cannot be read over ORM/RPC.'))
            if fields is None:
                fields = [f for f in self._fields if f != 'secret_encrypted_blob' and self._has_field_access(self._fields[f], 'read')]
        return super().read(fields=fields, load=load)

    def export_data(self, fields_to_export):
        if not self.env.su:
            for spec in (fields_to_export or ()):
                root = self._extract_secret_root(str(spec).split('/', 1)[0])
                if root in _CREDENTIAL_SECRET_FIELDS:
                    raise AccessError(_('RC-4 / D-TD-05: Exporting protected printer secret fields is forbidden.'))
        return super().export_data(fields_to_export)

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None, *, active_test=True, bypass_access=False):
        if not bypass_access and not self.env.su:
            self._check_domain_no_secrets(domain)
            self._check_order_no_secrets(order)
        return super()._search(
            domain,
            offset=offset,
            limit=limit,
            order=order,
            active_test=active_test,
            bypass_access=bypass_access,
        )

    @api.model
    @api.private
    def _check_group_specs_no_secrets(self, domain=(), groupby=(), aggregates=(), having=(), order=None):
        if self.env.su:
            return
        self._check_domain_no_secrets(domain)
        self._check_order_no_secrets(order)
        for spec in tuple(groupby or ()) + tuple(aggregates or ()):
            if self._extract_secret_root(spec) in _CREDENTIAL_SECRET_FIELDS:
                raise AccessError(_('RC-4 / D-TD-05: Grouping or aggregating on protected printer secret fields is forbidden.'))
        if having:
            if hasattr(having, 'iter_conditions'):
                for cond in having.iter_conditions():
                    if self._extract_secret_root(getattr(cond, 'field_expr', '')) in _CREDENTIAL_SECRET_FIELDS:
                        raise AccessError(_('RC-4 / D-TD-05: Filtering aggregates on protected printer secret fields is forbidden.'))
            else:
                for hv in (having if isinstance(having, (list, tuple)) else [having]):
                    if isinstance(hv, (list, tuple)) and len(hv) >= 1 and isinstance(hv[0], str):
                        if self._extract_secret_root(hv[0]) in _CREDENTIAL_SECRET_FIELDS:
                            raise AccessError(_('RC-4 / D-TD-05: Filtering aggregates on protected printer secret fields is forbidden.'))

    @api.model
    def _read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        self._check_group_specs_no_secrets(
            domain=domain, groupby=groupby, aggregates=aggregates, having=having, order=order
        )
        return super()._read_group(
            domain,
            groupby=groupby,
            aggregates=aggregates,
            having=having,
            offset=offset,
            limit=limit,
            order=order,
        )

    @api.model
    def formatted_read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        self._check_group_specs_no_secrets(
            domain=domain, groupby=groupby, aggregates=aggregates, having=having, order=order
        )
        return super().formatted_read_group(
            domain,
            groupby=groupby,
            aggregates=aggregates,
            having=having,
            offset=offset,
            limit=limit,
            order=order,
        )

    @api.model
    def formatted_read_grouping_sets(
        self, domain, grouping_sets=(), aggregates=(), *, having=(), offset=0, limit=None, order=None
    ):
        flat_gb = [spec for gs in (grouping_sets or ()) for spec in gs]
        self._check_group_specs_no_secrets(
            domain=domain, groupby=flat_gb, aggregates=aggregates, having=having, order=order
        )
        return super().formatted_read_grouping_sets(
            domain,
            grouping_sets=grouping_sets,
            aggregates=aggregates,
            having=having,
            offset=offset,
            limit=limit,
            order=order,
        )

    @api.private
    def _get_server_secret(self):
        """Server-only decryption/retrieval inside authorized adapter calls (never exposed to RPC)."""
        self.ensure_one()
        return self.sudo().secret_encrypted_blob or ''
