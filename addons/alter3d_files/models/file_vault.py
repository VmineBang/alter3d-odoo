import base64
import hashlib
import os
from datetime import timedelta

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from odoo.addons.alter3d_security.models.alter3d_security_settings import (
    _WORKFLOW_TOKEN,
    Alter3dGuardedWorkflowMixin,
)
from .ir_attachment_guard import _VAULT_DELETE_TOKEN


_ASSET_KIND_SELECTION = [
    ('cad_3mf', 'Bambu / 3MF Project'),
    ('cad_stl', 'STL Mesh'),
    ('cad_step', 'STEP CAD'),
    ('cad_obj', 'OBJ Mesh'),
    ('cad_glb', 'GLB 3D Binary'),
    ('gcode', 'G-Code Slice'),
    ('image', 'Reference Image'),
    ('certificate', 'Certificate / Compliance Doc'),
    ('other', 'Other'),
]

_FILE_FORMAT_SELECTION = [
    ('3mf', '3MF'),
    ('stl', 'STL'),
    ('step', 'STEP'),
    ('obj', 'OBJ'),
    ('glb', 'GLB'),
    ('gcode', 'GCODE'),
    ('png', 'PNG'),
    ('jpg', 'JPG'),
    ('pdf', 'PDF'),
    ('other', 'Other'),
]

_NOZZLE_HINT_SELECTION = [
    ('0.2', '0.2 mm'),
    ('0.4', '0.4 mm'),
    ('0.6', '0.6 mm'),
    ('0.8', '0.8 mm'),
]

_ALLOWED_EXTENSIONS = {
    '3mf': '3mf',
    'stl': 'stl',
    'step': 'step',
    'stp': 'step',
    'obj': 'obj',
    # Only the self-contained binary form: a standalone .gltf points at external .bin/texture files that the
    # vault does not store, so it is not accepted as a 3D asset format (it falls back to 'other').
    'glb': 'glb',
    'gcode': 'gcode',
    'gco': 'gcode',
    'png': 'png',
    'jpg': 'jpg',
    'jpeg': 'jpg',
    'pdf': 'pdf',
}


def _detect_file_format(filename, fallback='other'):
    if not filename:
        return fallback
    ext = os.path.splitext(filename.strip().lower())[1].lstrip('.')
    return _ALLOWED_EXTENSIONS.get(ext, fallback)


def _decode_raw_bytes(data_or_b64):
    if data_or_b64 is None or data_or_b64 is False:
        return b''
    if isinstance(data_or_b64, (bytes, bytearray)):
        raw = bytes(data_or_b64)
        # Heuristic: Odoo Binary fields pass base64-encoded ASCII bytes.
        try:
            decoded = base64.b64decode(raw, validate=True)
            if decoded and base64.b64encode(decoded) == raw.strip():
                return decoded
        except Exception:
            pass
        return raw
    if isinstance(data_or_b64, str):
        return base64.b64decode(data_or_b64)
    raise ValidationError(_('Unsupported file data payload.'))


class Alter3dFileAsset(models.Model):
    """P2-13 / R-10 / FD-8 / A2: Versioned CAD/Slicing/Image asset with Draft delete & 90-day Trash."""

    _name = 'alter3d.file.asset'
    _description = 'ALTER3D Private CAD & File Asset'
    _inherit = ['alter3d.guarded.workflow.mixin', 'alter3d.company.validator.mixin', 'mail.thread']
    _check_company_auto = True
    _order = 'id desc'

    _alter3d_guarded_fields = (
        'state',
        'approved_by',
        'approved_at',
        'in_trash',
        'trashed_at',
        'trashed_by',
        'purge_after',
    )

    name = fields.Char(string='Asset Name', required=True, tracking=True)
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    res_model = fields.Char(string='Owning Model', required=True, index=True)
    res_id = fields.Integer(string='Owning Record ID', required=True, index=True)
    asset_kind = fields.Selection(
        selection=_ASSET_KIND_SELECTION,
        string='Asset Kind',
        required=True,
        default='cad_3mf',
        tracking=True,
    )
    file_format = fields.Selection(
        selection=_FILE_FORMAT_SELECTION,
        string='File Format',
        required=True,
        default='3mf',
    )
    estimated_grams = fields.Float(string='Estimated Grams (g)', digits=(12, 3), default=0.0)
    estimated_hours = fields.Float(string='Estimated Print Hours (h)', digits=(10, 2), default=0.0)
    printer_model_hint = fields.Char(string='Printer Model Hint')
    nozzle_hint = fields.Selection(selection=_NOZZLE_HINT_SELECTION, string='Nozzle Hint')
    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('approved', 'Approved / Confirmed'),
            ('trashed', 'In Trash (90d)'),
        ],
        string='State',
        required=True,
        default='draft',
        readonly=True,
        tracking=True,
        index=True,
    )
    approved_by = fields.Many2one('res.users', string='Approved By', readonly=True, copy=False, check_company=True)
    approved_at = fields.Datetime(string='Approved At', readonly=True, copy=False)
    active = fields.Boolean(default=True, tracking=True)
    in_trash = fields.Boolean(string='In Trash', default=False, readonly=True, tracking=True)
    trashed_at = fields.Datetime(string='Trashed At', readonly=True, copy=False)
    trashed_by = fields.Many2one('res.users', string='Trashed By', readonly=True, copy=False, check_company=True)
    purge_after = fields.Datetime(string='Purge Eligible After (90d)', readonly=True, copy=False)
    trash_reason = fields.Char(string='Trash Reason', readonly=True, copy=False)
    source_asset_id = fields.Many2one(
        'alter3d.file.asset',
        string='Copied From Asset',
        readonly=True,
        copy=False,
        check_company=True,
        ondelete='set null',
    )
    current_version_id = fields.Many2one(
        'alter3d.file.version',
        string='Current Version',
        readonly=True,
        copy=False,
        check_company=True,
        ondelete='set null',
    )
    current_sha256 = fields.Char(string='Current SHA-256', related='current_version_id.sha256_hash', readonly=True)
    version_ids = fields.One2many('alter3d.file.version', 'asset_id', string='Version History', copy=False)
    version_count = fields.Integer(string='Versions', compute='_compute_version_count')

    # UI upload helper fields for 1-step draft upload in form view
    draft_filename = fields.Char(string='Upload Filename')
    draft_file_data = fields.Binary(string='Upload File', attachment=False)

    @api.depends('version_ids')
    def _compute_version_count(self):
        for asset in self:
            asset.version_count = len(asset.version_ids)

    @api.model
    @api.private
    def _validate_owner_record(self, company_id, res_model, res_id, operation):
        if not res_model or res_model not in self.env:
            raise ValidationError(_('Invalid owning model "%s".') % (res_model or ''))
        if not res_id or int(res_id) <= 0:
            raise ValidationError(_('A saved owning record ID is required before attaching files (AR1-R1).'))
        owner_sudo = self.env[res_model].sudo().browse(int(res_id))
        if not owner_sudo.exists():
            raise ValidationError(_('Owning record does not exist.'))
        if 'company_id' in owner_sudo._fields and owner_sudo.company_id:
            if owner_sudo.company_id.id != company_id:
                raise ValidationError(_('File asset owning company must match the owning record company.'))
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            self.env[res_model].browse(int(res_id)).check_access(operation)
        return owner_sudo

    @api.model_create_multi
    def create(self, vals_list):
        is_install = not self.env.registry.ready
        upload_payloads = []
        cleaned_vals = []
        for vals in vals_list:
            v = dict(vals)
            if not v.get('company_id'):
                v['company_id'] = self.env.company.id
            if not is_install:
                self._validate_owner_record(v['company_id'], v.get('res_model'), v.get('res_id'), 'write')
            if v.get('draft_filename') and not v.get('file_format'):
                v['file_format'] = _detect_file_format(v['draft_filename'])
            raw_b64 = v.pop('draft_file_data', False)
            fname = v.get('draft_filename')
            upload_payloads.append((fname, raw_b64))
            cleaned_vals.append(v)

        assets = super().create(cleaned_vals)
        for asset, (fname, raw_b64) in zip(assets, upload_payloads):
            if raw_b64:
                asset.add_version(
                    filename=fname or f'{asset.name}.{asset.file_format}',
                    data=raw_b64,
                    estimated_grams=asset.estimated_grams,
                    estimated_hours=asset.estimated_hours,
                    printer_model_hint=asset.printer_model_hint,
                    nozzle_hint=asset.nozzle_hint,
                )
        return assets

    def _check_access(self, operation):
        res = super()._check_access(operation)
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            owner_op = 'write' if operation in ('write', 'create', 'unlink') else 'read'
            for asset in self.sudo():
                if asset.exists():
                    self._validate_owner_record(asset.company_id.id, asset.res_model, asset.res_id, owner_op)
        return res

    def read(self, fields=None, load='_classic_read'):
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            for asset in self.sudo():
                self._validate_owner_record(asset.company_id.id, asset.res_model, asset.res_id, 'read')
        return super().read(fields=fields, load=load)

    def write(self, vals):
        is_install = not self.env.registry.ready
        if not is_install:
            for asset in self:
                target_co = vals.get('company_id', asset.company_id.id)
                target_model = vals.get('res_model', asset.res_model)
                target_id = vals.get('res_id', asset.res_id)
                if ('res_model' in vals and vals['res_model'] != asset.res_model) or (
                    'res_id' in vals and vals['res_id'] != asset.res_id
                ):
                    raise AccessError(_('AR1-R1: Relinking a file asset to another record is forbidden.'))
                self._validate_owner_record(target_co, target_model, target_id, 'write')
                if asset.state == 'trashed':
                    raise AccessError(_('R-10: Trashed file assets cannot be modified; restore first.'))

        write_vals = dict(vals)
        raw_b64 = write_vals.pop('draft_file_data', False)
        fname = write_vals.get('draft_filename')
        res = super().write(write_vals)
        if raw_b64:
            for asset in self:
                asset.replace_draft_file(
                    filename=fname or asset.draft_filename or f'{asset.name}.{asset.file_format}',
                    data=raw_b64,
                )
        return res

    @api.private
    def _create_protected_attachment(self, filename, raw_bytes):
        self.ensure_one()
        b64 = base64.b64encode(raw_bytes).decode('ascii')
        return self.env['ir.attachment'].create({
            'name': filename,
            'datas': b64,
            'res_model': self._name,
            'res_id': self.id,
            'company_id': self.company_id.id,
            'public': False,
        })

    def add_version(
        self,
        filename,
        data,
        estimated_grams=None,
        estimated_hours=None,
        printer_model_hint=None,
        nozzle_hint=None,
        notes=None,
    ):
        """Upload a new immutable version row (free in Draft; adds v2+ in Approved)."""
        self.ensure_one()
        self._validate_owner_record(self.company_id.id, self.res_model, self.res_id, 'write')
        if self.state == 'trashed':
            raise AccessError(_('R-10: Cannot add versions to a trashed file asset.'))
        raw_bytes = _decode_raw_bytes(data)
        if not raw_bytes:
            raise ValidationError(_('Cannot store an empty file version.'))
        fmt = _detect_file_format(filename, fallback=self.file_format or 'other')
        sha256 = hashlib.sha256(raw_bytes).hexdigest()
        next_num = max(self.version_ids.mapped('version_number') or [0]) + 1
        att = self._create_protected_attachment(filename, raw_bytes)

        grams = self.estimated_grams if estimated_grams is None else estimated_grams
        hours = self.estimated_hours if estimated_hours is None else estimated_hours
        printer_hint = self.printer_model_hint if printer_model_hint is None else printer_model_hint
        noz_hint = self.nozzle_hint if nozzle_hint is None else nozzle_hint

        ver = self.env['alter3d.file.version'].create({
            'asset_id': self.id,
            'version_number': next_num,
            'attachment_id': att.id,
            'filename': filename,
            'file_format': fmt,
            'file_size': len(raw_bytes),
            'sha256_hash': sha256,
            'estimated_grams': grams,
            'estimated_hours': hours,
            'printer_model_hint': printer_hint,
            'nozzle_hint': noz_hint,
            'uploaded_by': self.env.uid,
            'uploaded_at': fields.Datetime.now(),
            'is_locked': self.state == 'approved',
            'notes': notes,
        })
        self._write_guarded(
            {
                'current_version_id': ver.id,
                'file_format': fmt,
                'estimated_grams': grams,
                'estimated_hours': hours,
                'printer_model_hint': printer_hint,
                'nozzle_hint': noz_hint,
            },
            _token=_WORKFLOW_TOKEN,
        )
        return ver

    def replace_draft_file(self, filename, data):
        """R-10: Freely replace content on a Draft asset without approval ceremony."""
        self.ensure_one()
        self._validate_owner_record(self.company_id.id, self.res_model, self.res_id, 'write')
        if self.state != 'draft':
            raise AccessError(_('R-10: Approved files are locked; upload a new version instead of replacing.'))
        raw_bytes = _decode_raw_bytes(data)
        if not raw_bytes:
            raise ValidationError(_('Cannot replace with empty file data.'))
        old_ver = self.current_version_id
        old_att = old_ver.attachment_id if old_ver else False
        new_ver = self.add_version(filename, raw_bytes)
        if old_ver and not old_ver.is_locked:
            old_ver._unlink_internal(_token=_VAULT_DELETE_TOKEN)
            if old_att and not self.env['alter3d.file.version'].sudo().search_count([('attachment_id', '=', old_att.id)]):
                old_att._unlink_vault_attachments(_token=_VAULT_DELETE_TOKEN)
        return new_ver

    @api.private
    def _assert_can_approve_or_restore(self):
        self.ensure_one()
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        ):
            raise AccessError(_('Only Operational Owners or Managers can approve or restore file assets.'))
        if self.company_id.id not in self.env.companies.ids:
            raise AccessError(_('Cross-company file approval or restore is forbidden.'))
        return True

    def action_approve(self):
        """R-10: Lock asset and its versions as Approved / Confirmed."""
        for rec in self:
            rec._assert_can_approve_or_restore()
            rec._validate_owner_record(rec.company_id.id, rec.res_model, rec.res_id, 'read')
            if rec.state != 'draft':
                raise ValidationError(_('Only draft file assets can be approved.'))
            if not rec.current_version_id:
                raise ValidationError(_('Attach a file version before approving the file asset.'))
            rec.version_ids.sudo().write({'is_locked': True})
            rec._write_guarded(
                {
                    'state': 'approved',
                    'approved_by': self.env.uid,
                    'approved_at': fields.Datetime.now(),
                },
                _token=_WORKFLOW_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='FILE_ASSET_APPROVED',
                summary=f'File asset {rec.name} locked as Approved',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'asset_id': rec.id,
                    'res_model': rec.res_model,
                    'res_id': rec.res_id,
                    'version_number': rec.current_version_id.version_number,
                    'sha256': rec.current_sha256,
                },
            )
        return True

    def action_move_to_trash(self, reason='Moved to 90-day Trash'):
        """R-10 / FD-8: Move an Approved file into 90-day recoverable Trash."""
        for rec in self:
            rec._validate_owner_record(rec.company_id.id, rec.res_model, rec.res_id, 'write')
            if rec.state == 'trashed':
                continue
            if rec.state == 'draft':
                raise ValidationError(_('Draft files can be deleted directly; Trash applies to Approved files.'))
            now = fields.Datetime.now()
            purge_dt = now + timedelta(days=90)
            clean_reason = (reason or '').strip() or 'Moved to 90-day Trash'
            rec._write_guarded(
                {
                    'state': 'trashed',
                    'active': False,
                    'in_trash': True,
                    'trashed_at': now,
                    'trashed_by': self.env.uid,
                    'purge_after': purge_dt,
                    'trash_reason': clean_reason,
                },
                _token=_WORKFLOW_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='FILE_ASSET_TRASHED',
                summary=f'Approved file asset {rec.name} moved to 90-day Trash',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'asset_id': rec.id,
                    'purge_after': fields.Datetime.to_string(purge_dt),
                    'reason': clean_reason,
                },
            )
        return True

    def action_restore_from_trash(self):
        """R-10 / FD-8: Recover a trashed asset within the 90-day retention window."""
        for rec in self:
            rec._assert_can_approve_or_restore()
            if rec.state != 'trashed' or not rec.in_trash:
                raise ValidationError(_('Only trashed file assets can be restored.'))
            rec._write_guarded(
                {
                    'state': 'approved',
                    'active': True,
                    'in_trash': False,
                    'trashed_at': False,
                    'trashed_by': False,
                    'purge_after': False,
                    'trash_reason': False,
                },
                _token=_WORKFLOW_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='FILE_ASSET_RESTORED',
                summary=f'Trashed file asset {rec.name} restored by Owner/Manager',
                res_model=rec._name,
                res_id=rec.id,
                details={'asset_id': rec.id},
            )
        return True

    def action_purge_expired(self):
        """R-10: Operational Owner permanently purges trashed files ONLY after 90-day retention expires."""
        settings_model = self.env['alter3d.security.settings']
        now = fields.Datetime.now()
        for rec in self:
            settings_model._assert_operational_owner(rec.company_id)
            if rec.state != 'trashed' or not rec.in_trash:
                raise ValidationError(_('Only trashed files can be purged.'))
            if not rec.purge_after or now < rec.purge_after:
                raise ValidationError(_(
                    'R-10: File cannot be purged before its 90-day retention expires (purge_after=%s).'
                ) % rec.purge_after)
        att_ids = self.mapped('version_ids.attachment_id').ids
        self.mapped('version_ids')._unlink_internal(_token=_VAULT_DELETE_TOKEN)
        res = super(Alter3dGuardedWorkflowMixin, self.sudo()).unlink()
        if att_ids:
            orphans = self.env['ir.attachment'].sudo().browse(att_ids).exists()
            if orphans:
                orphans._unlink_vault_attachments(_token=_VAULT_DELETE_TOKEN)
        return res

    def unlink(self):
        """R-10: Draft files delete permanently; Approved files lock and enter 90-day recoverable Trash."""
        drafts = self.env['alter3d.file.asset']
        for rec in self:
            rec._validate_owner_record(rec.company_id.id, rec.res_model, rec.res_id, 'write')
            if rec.state == 'draft':
                drafts |= rec
            elif rec.state == 'approved':
                rec.action_move_to_trash(reason='Deleted via unlink -> moved to 90-day Trash')
            elif rec.state == 'trashed':
                raise AccessError(_(
                    'R-10: Trashed files cannot be permanently deleted before 90-day expiry; '
                    'use Restore or wait until purge_after.'
                ))
        if not drafts:
            return True
        att_ids = drafts.mapped('version_ids.attachment_id').ids
        drafts.mapped('version_ids')._unlink_internal(_token=_VAULT_DELETE_TOKEN)
        res = super(Alter3dFileAsset, drafts).unlink()
        if att_ids:
            orphans = self.env['ir.attachment'].sudo().browse(att_ids).exists()
            if orphans:
                orphans._unlink_vault_attachments(_token=_VAULT_DELETE_TOKEN)
        return res

    def action_copy_to_record(self, target_model, target_id, new_name=None):
        """A2: Deliberate same-company copy requiring read on source and write on destination."""
        self.ensure_one()
        self._validate_owner_record(self.company_id.id, self.res_model, self.res_id, 'read')
        if target_model not in self.env or not target_id:
            raise ValidationError(_('Invalid copy destination record.'))
        target_sudo = self.env[target_model].sudo().browse(int(target_id))
        if not target_sudo.exists():
            raise ValidationError(_('Destination record does not exist.'))
        if 'company_id' in target_sudo._fields and target_sudo.company_id:
            if target_sudo.company_id.id != self.company_id.id:
                raise AccessError(_('A2: Cross-company deliberate file copying is forbidden.'))
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            self.env[target_model].browse(int(target_id)).check_access('write')

        copied = self.create({
            'name': new_name or f'{self.name} (Copy)',
            'company_id': self.company_id.id,
            'res_model': target_model,
            'res_id': int(target_id),
            'asset_kind': self.asset_kind,
            'file_format': self.file_format,
            'estimated_grams': self.estimated_grams,
            'estimated_hours': self.estimated_hours,
            'printer_model_hint': self.printer_model_hint,
            'nozzle_hint': self.nozzle_hint,
            'source_asset_id': self.id,
        })
        if self.current_version_id and self.current_version_id.attachment_id:
            raw_b64 = self.current_version_id.attachment_id.sudo().datas
            if raw_b64:
                copied.add_version(
                    filename=self.current_version_id.filename,
                    data=raw_b64,
                    estimated_grams=self.estimated_grams,
                    estimated_hours=self.estimated_hours,
                    printer_model_hint=self.printer_model_hint,
                    nozzle_hint=self.nozzle_hint,
                    notes=f'Copied from asset #{self.id}',
                )
        return copied


class Alter3dFileVersion(models.Model):
    """Immutable SHA-256 version record inside alter3d.file.asset."""

    _name = 'alter3d.file.version'
    _description = 'ALTER3D File Asset Version'
    _inherit = ['alter3d.company.validator.mixin']
    _check_company_auto = True
    _order = 'version_number desc, id desc'

    _alter3d_company_excluded_fields = frozenset({
        'company_id',
        'create_uid',
        'write_uid',
        'uploaded_by',
        'message_ids',
        'message_follower_ids',
        'message_partner_ids',
        'message_main_attachment_id',
        'activity_ids',
        'website_message_ids',
        'rating_ids',
    })

    asset_id = fields.Many2one(
        'alter3d.file.asset',
        string='File Asset',
        required=True,
        ondelete='cascade',
        check_company=True,
        index=True,
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        related='asset_id.company_id',
        store=True,
        readonly=True,
        index=True,
    )
    version_number = fields.Integer(string='Version #', required=True, default=1)
    attachment_id = fields.Many2one(
        'ir.attachment',
        string='Attachment',
        required=True,
        ondelete='restrict',
    )
    filename = fields.Char(string='Filename', required=True)
    file_format = fields.Selection(selection=_FILE_FORMAT_SELECTION, string='Format', required=True)
    file_size = fields.Integer(string='Size (Bytes)', readonly=True)
    sha256_hash = fields.Char(string='SHA-256 Hash', size=64, required=True, readonly=True, index=True)
    estimated_grams = fields.Float(string='Estimated Grams (g)', digits=(12, 3))
    estimated_hours = fields.Float(string='Estimated Hours (h)', digits=(10, 2))
    printer_model_hint = fields.Char(string='Printer Model Hint')
    nozzle_hint = fields.Selection(selection=_NOZZLE_HINT_SELECTION, string='Nozzle Hint')
    uploaded_by = fields.Many2one('res.users', string='Uploaded By', readonly=True)
    uploaded_at = fields.Datetime(string='Uploaded At', readonly=True)
    is_locked = fields.Boolean(string='Locked (Approved)', default=False, readonly=True)
    notes = fields.Text(string='Notes')

    _asset_version_uniq = models.Constraint(
        'UNIQUE (asset_id, version_number)',
        'Version number must be unique per file asset.',
    )

    def _check_access(self, operation):
        res = super()._check_access(operation)
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            for ver in self.sudo():
                if ver.exists() and ver.asset_id:
                    ver.asset_id._check_access(operation)
        return res

    def write(self, vals):
        if any(v.is_locked for v in self) and any(
            k in vals for k in ('attachment_id', 'sha256_hash', 'filename', 'file_size', 'version_number', 'is_locked')
        ):
            if vals != {'is_locked': True}:
                raise AccessError(_('R-10: Locked file versions are immutable.'))
        return super().write(vals)

    @api.private
    def _unlink_internal(self, _token=None):
        """R-10 / F2: Private version deletion requiring module-private token."""
        if _token is not _VAULT_DELETE_TOKEN:
            raise AccessError(_('R-10: Unauthorized internal file version deletion.'))
        for ver in self.sudo():
            if ver.asset_id.state == 'approved' or (ver.is_locked and ver.asset_id.state != 'trashed'):
                raise AccessError(_('R-10: Approved file versions cannot be deleted while active.'))
        return super(Alter3dFileVersion, self.sudo()).unlink()

    def unlink(self):
        if any(v.is_locked or v.asset_id.state != 'draft' for v in self.sudo()):
            raise AccessError(_('R-10: Approved file versions cannot be deleted; move the asset to Trash instead.'))
        for ver in self:
            ver.asset_id._validate_owner_record(ver.asset_id.company_id.id, ver.asset_id.res_model, ver.asset_id.res_id, 'write')
        return super().unlink()


class ProductProductEffectiveImage(models.Model):
    """R-10: Product variants inherit template photo via effective_image_1920 unless given their own."""

    _inherit = 'product.product'

    effective_image_1920 = fields.Image(
        string='Effective Product Photo',
        compute='_compute_effective_image_1920',
        max_width=1920,
        max_height=1920,
    )
    effective_image_128 = fields.Image(
        string='Effective Product Photo (128)',
        compute='_compute_effective_image_1920',
        max_width=128,
        max_height=128,
    )
    has_own_variant_image = fields.Boolean(
        string='Has Own Variant Photo',
        compute='_compute_effective_image_1920',
    )

    @api.depends('image_variant_1920', 'image_variant_128', 'product_tmpl_id.image_1920', 'product_tmpl_id.image_128')
    def _compute_effective_image_1920(self):
        for variant in self:
            own_1920 = variant.image_variant_1920
            variant.has_own_variant_image = bool(own_1920)
            variant.effective_image_1920 = own_1920 or variant.product_tmpl_id.image_1920
            variant.effective_image_128 = variant.image_variant_128 or variant.product_tmpl_id.image_128
