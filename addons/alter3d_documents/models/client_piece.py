from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


_INTAKE_TOKEN = object()

INTAKE_PURPOSE_SELECTION = [
    ('scan_3d', '3D Scanning (Numérisation 3D)'),
    ('reverse_cad', 'Reverse Engineering / CAD'),
    ('custom_mold_copy', 'Custom Mold Copy (Copie Moule)'),
    ('print_copy', '3D Print Copy (Reproduction 3D)'),
]

PIECE_STATE_SELECTION = [
    ('draft', 'Draft Intake'),
    ('received', 'Received in Custody'),
    ('in_work', 'In Work (Scan / CAD / Mold)'),
    ('ready_for_return', 'Ready for Customer Return'),
    ('returned', 'Returned to Customer'),
    ('cancelled', 'Cancelled'),
]

_PIECE_GUARDED_FIELDS = frozenset({
    'state',
    'barcode',
    'intake_date',
    'received_by',
    'received_at',
    'work_started_by',
    'work_started_at',
    'ready_by',
    'ready_at',
    'returned_by',
    'returned_at',
    'return_scan_verified',
    'return_override_used',
    'return_override_reason',
    'cancelled_by',
    'cancelled_at',
    'cancel_reason',
})

_PIECE_STAFF_GROUPS = (
    'alter3d_security.group_alter3d_owner',
    'alter3d_security.group_alter3d_manager',
    'alter3d_security.group_alter3d_sales',
    'alter3d_security.group_alter3d_production',
    'alter3d_security.group_alter3d_printer_operator',
    'alter3d_security.group_alter3d_technician',
    'alter3d_security.group_alter3d_shipping',
)

_PIECE_COMMERCIAL_GROUPS = (
    'alter3d_security.group_alter3d_owner',
    'alter3d_security.group_alter3d_manager',
    'alter3d_security.group_alter3d_sales',
    'alter3d_security.group_alter3d_finance',
    'alter3d_security.group_alter3d_shipping',
)
_PIECE_COMMERCIAL_GROUPS_CSV = ','.join(_PIECE_COMMERCIAL_GROUPS)
_PIECE_VALUE_FIELDS = frozenset({'declared_value_dzd'})
_PIECE_MASKED_PARTNER_FIELDS = frozenset({'partner_id', 'returned_to_name'})
_PIECE_RESTRICTED_QUERY_FIELDS = _PIECE_VALUE_FIELDS | _PIECE_MASKED_PARTNER_FIELDS

_CHATTER_FIELDS = frozenset({
    'message_follower_ids',
    'message_ids',
    'activity_ids',
    'message_main_attachment_id',
})


class Alter3dClientPieceExitConfig(models.Model):
    """INTAKE-01: Per-company configurable Bon / Etat de Sortie checklist & clause."""

    _name = 'alter3d.client.piece.exit.config'
    _description = 'ALTER3D Client Piece Exit (Etat de Sortie) Config'
    _inherit = ['alter3d.workshop.company.guard.mixin', 'alter3d.company.validator.mixin', 'mail.thread']
    _check_company_auto = True
    _order = 'company_id asc, id desc'

    name = fields.Char(string='Exit Config Name', required=True, default='Standard Client Piece Exit Config')
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    active = fields.Boolean(default=True, tracking=True)
    is_default = fields.Boolean(string='Default Exit Config', default=True, tracking=True)
    default_paper_size = fields.Selection(
        selection=[('a4', 'A4'), ('a6', 'A6')],
        string='Exit Slip Paper Size',
        required=True,
        default='a4',
    )
    require_exit_condition_notes = fields.Boolean(string='Require Exit Condition Notes', default=True)
    require_exit_photo = fields.Boolean(string='Require Exit Photo Asset / Preview', default=False)
    require_barcode_or_override = fields.Boolean(string='Require Barcode Scan or Override', default=True)
    require_recipient_signature_name = fields.Boolean(string='Require Recipient Name at Return', default=True)
    show_declared_value_on_exit = fields.Boolean(string='Show Declared Value on Sortie', default=True)
    show_work_summary_on_exit = fields.Boolean(string='Show Work Performed Summary on Sortie', default=True)

    exit_title_fr = fields.Char(
        string='Exit Title (FR)',
        default='BON / ÉTAT DE SORTIE — PIÈCE CLIENT',
        required=True,
    )
    exit_title_ar = fields.Char(
        string='Exit Title (AR)',
        default='وصل / محضر إخراج قطعة العميل',
    )
    exit_clause_fr = fields.Text(
        string='Discharge Clause (FR)',
        default=(
            "Le client ou son représentant reconnaît avoir récupéré la pièce physique ci-dessus "
            "après vérification contradictoire de son état de sortie."
        ),
    )
    exit_clause_ar = fields.Text(
        string='Discharge Clause (AR)',
        default='يقر العميل باستلام قطعته الفعلية بعد معاينة حالتها عند الخروج.',
    )

    @api.model
    @api.private
    def _assert_config_editor(self, company):
        if self.env.su:
            return True
        user = self.env.user
        if not user or not user.active:
            raise AccessError(_('Active user required.'))
        if company.id not in user.company_ids.ids or company.id not in self.env.companies.ids:
            raise AccessError(_('Cross-company exit config modification is forbidden.'))
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        ):
            raise AccessError(_('Only Operational Owners or Managers can modify Bon de Sortie configurations.'))
        return True

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.registry.ready and not self.env.su:
            for vals in vals_list:
                cid = vals.get('company_id') or self.env.company.id
                self._assert_config_editor(self.env['res.company'].browse(cid))
        return super().create(vals_list)

    def write(self, vals):
        if self.env.registry.ready and not self.env.su:
            for rec in self:
                self._assert_config_editor(rec.company_id)
        return super().write(vals)

    @api.model
    @api.private
    def _get_default_for_company(self, company):
        cfg = self.sudo().search([
            ('company_id', '=', company.id),
            ('active', '=', True),
        ], order='is_default desc, id desc', limit=1)
        return cfg

    @api.model
    @api.private
    def _bootstrap_default_exit_configs(self):
        for company in self.env['res.company'].sudo().search([]):
            if not self.sudo().search_count([('company_id', '=', company.id)]):
                self.sudo().create({
                    'name': f'{company.name} — État de Sortie Standard',
                    'company_id': company.id,
                    'is_default': True,
                })
        return True


class Alter3dClientPiece(models.Model):
    """INTAKE-01: Customer-first physical piece custody with Bon de Reception & Etat de Sortie."""

    _name = 'alter3d.client.piece'
    _description = 'ALTER3D Client Physical Piece Custody (INTAKE-01)'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
        'mail.activity.mixin',
    ]
    _check_company_auto = True
    _order = 'id desc'

    _alter3d_company_excluded_fields = (
        models.BaseModel._alter3d_company_excluded_fields
        if hasattr(models.BaseModel, '_alter3d_company_excluded_fields')
        else frozenset()
    ) | frozenset({
        'company_id',
        'create_uid',
        'write_uid',
        'received_by',
        'work_started_by',
        'ready_by',
        'returned_by',
        'cancelled_by',
        'message_ids',
        'message_follower_ids',
        'message_partner_ids',
        'message_main_attachment_id',
        'activity_ids',
        'website_message_ids',
        'rating_ids',
    })

    name = fields.Char(string='Custody Ref', required=True, copy=False, default='New', readonly=True, index=True, tracking=True)
    barcode = fields.Char(string='Custody Barcode', readonly=True, copy=False, index=True)
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one(
        'res.currency',
        related='company_id.currency_id',
        store=True,
        readonly=True,
    )

    # Customer MUST be registered first (alter3d_partner_role == 'customer', same company)
    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        required=True,
        check_company=True,
        index=True,
        ondelete='restrict',
        domain="[('alter3d_partner_role', '=', 'customer'), ('company_id', '=', company_id)]",
        tracking=False,
    )
    piece_name = fields.Char(string='Physical Piece / Sample Name', required=True, tracking=True)
    piece_description = fields.Text(string='Physical Specifications / Notes')
    intake_purpose = fields.Selection(
        selection=INTAKE_PURPOSE_SELECTION,
        string='Intake Purpose',
        required=True,
        default='scan_3d',
        tracking=True,
    )
    quantity = fields.Integer(string='Pieces Count', required=True, default=1)
    declared_value_dzd = fields.Monetary(
        string='Declared Client Value (DA)',
        currency_field='currency_id',
        default=0.0,
        groups=_PIECE_COMMERCIAL_GROUPS_CSV,
    )
    is_fragile_disclaimer_accepted = fields.Boolean(
        string='Fragile / Processing Disclaimer Accepted',
        default=True,
        required=True,
        tracking=True,
    )
    intake_condition_notes = fields.Text(
        string='Intake Condition Notes',
        required=True,
        tracking=True,
    )
    intake_date = fields.Datetime(string='Received Timestamp', readonly=True, copy=False)
    expected_return_date = fields.Date(string='Expected Return Date', tracking=True)
    is_overdue = fields.Boolean(string='Return Overdue', compute='_compute_is_overdue')

    # Intake & Exit Photos (private vault assets + inline preview binary)
    intake_photo_asset_ids = fields.Many2many(
        'alter3d.file.asset',
        'alter3d_client_piece_intake_photo_rel',
        'piece_id',
        'asset_id',
        string='Intake Photo Assets (Vault)',
        check_company=True,
        domain="[('asset_kind', '=', 'image')]",
    )
    intake_photo_preview = fields.Binary(string='Quick Intake Photo', attachment=False)
    image_1920 = fields.Image(string='Photo', max_width=1920, max_height=1920)
    image_128 = fields.Image(string='Thumbnail', related='image_1920', max_width=128, max_height=128, store=True)
    exit_photo_asset_ids = fields.Many2many(
        'alter3d.file.asset',
        'alter3d_client_piece_exit_photo_rel',
        'piece_id',
        'asset_id',
        string='Exit Photo Assets (Vault)',
        check_company=True,
        domain="[('asset_kind', '=', 'image')]",
    )
    exit_photo_preview = fields.Binary(string='Quick Exit Photo', attachment=False)

    # Linked Digital Scans / Commercial Order / Print Job / Mold Master
    file_asset_ids = fields.Many2many(
        'alter3d.file.asset',
        'alter3d_client_piece_cad_asset_rel',
        'piece_id',
        'asset_id',
        string='3D Scans / CAD Vault Assets',
        check_company=True,
    )
    sale_order_id = fields.Many2one(
        'sale.order',
        string='Linked Quotation / Order',
        check_company=True,
        ondelete='restrict',
    )
    print_job_id = fields.Many2one(
        'alter3d.print.job',
        string='Linked Print Job',
        check_company=True,
        ondelete='restrict',
    )
    mold_master_id = fields.Many2one(
        'alter3d.mold.master',
        string='Linked Mold Master Buck',
        check_company=True,
        ondelete='restrict',
    )

    # Configurable Exit / Return (Bon / Etat de Sortie)
    exit_config_id = fields.Many2one(
        'alter3d.client.piece.exit.config',
        string='Exit Slip Configuration',
        check_company=True,
        ondelete='restrict',
    )
    exit_condition_notes = fields.Text(string='Exit Condition Notes')
    exit_work_summary = fields.Text(string='Work Performed Summary')
    returned_to_name = fields.Char(string='Picked Up By (Name)', copy=False, tracking=False)

    # Guarded State Machine & Audit Fields
    state = fields.Selection(
        selection=PIECE_STATE_SELECTION,
        string='Custody State',
        required=True,
        default='draft',
        readonly=True,
        copy=False,
        index=True,
        tracking=True,
    )
    received_by = fields.Many2one('res.users', string='Received By', readonly=True, copy=False)
    received_at = fields.Datetime(string='Received At', readonly=True, copy=False)
    work_started_by = fields.Many2one('res.users', string='Work Started By', readonly=True, copy=False)
    work_started_at = fields.Datetime(string='Work Started At', readonly=True, copy=False)
    ready_by = fields.Many2one('res.users', string='Marked Ready By', readonly=True, copy=False)
    ready_at = fields.Datetime(string='Marked Ready At', readonly=True, copy=False)
    returned_by = fields.Many2one('res.users', string='Returned By', readonly=True, copy=False)
    returned_at = fields.Datetime(string='Returned At', readonly=True, copy=False)
    return_scan_verified = fields.Boolean(string='Barcode Scan Verified at Exit', default=False, readonly=True, copy=False)
    return_override_used = fields.Boolean(string='Override Used at Exit', default=False, readonly=True, copy=False)
    return_override_reason = fields.Char(string='Override Reason', readonly=True, copy=False)
    cancelled_by = fields.Many2one('res.users', string='Cancelled By', readonly=True, copy=False)
    cancelled_at = fields.Datetime(string='Cancelled At', readonly=True, copy=False)
    cancel_reason = fields.Char(string='Cancel Reason', readonly=True, copy=False)

    _company_name_uniq = models.Constraint('UNIQUE (company_id, name)', 'Client piece reference must be unique per company.')
    _qty_positive = models.Constraint('CHECK (quantity >= 1)', 'Physical pieces count must be at least 1.')
    _value_non_negative = models.Constraint('CHECK (declared_value_dzd >= 0)', 'Declared value cannot be negative.')

    @api.depends('expected_return_date', 'state')
    def _compute_is_overdue(self):
        today = fields.Date.context_today(self)
        for rec in self:
            rec.is_overdue = bool(
                rec.state in ('received', 'in_work', 'ready_for_return')
                and rec.expected_return_date
                and rec.expected_return_date < today
            )

    @api.model
    @api.private
    def _validate_customer_first(self, company_id, partner_id):
        if not partner_id:
            raise ValidationError(_('INTAKE-01: Register and select the Customer BEFORE creating a physical piece intake.'))
        partner = self.env['res.partner'].sudo().browse(int(partner_id))
        if not partner.exists():
            raise ValidationError(_('INTAKE-01: Selected Customer record does not exist.'))
        eff_role = partner._get_effective_commercial_role() if hasattr(partner, '_get_effective_commercial_role') else partner.alter3d_partner_role
        if eff_role != 'customer':
            raise ValidationError(_(
                'INTAKE-01: Client piece custody partner must have role Customer (cannot use Supplier or Internal contact).'
            ))
        if not partner.company_id or partner.company_id.id != int(company_id):
            raise ValidationError(_('INTAKE-01: Customer must belong to the same owning company.'))

    @api.constrains('partner_id', 'company_id', 'quantity', 'declared_value_dzd')
    def _check_intake_constraints(self):
        for rec in self.sudo():
            self._validate_customer_first(rec.company_id.id, rec.partner_id.id)
            if int(rec.quantity or 0) < 1:
                raise ValidationError(_('Physical pieces count must be at least 1.'))
            if float(rec.declared_value_dzd or 0.0) < 0.0:
                raise ValidationError(_('Declared value cannot be negative.'))

    @api.private
    def _assert_piece_staff(self, require_owner_or_manager=False):
        self.ensure_one()
        if self.env.su:
            return True
        user = self.env.user
        if not user or not user.active:
            raise AccessError(_('Active user required.'))
        if self.company_id.id not in user.company_ids.ids or self.company_id.id not in self.env.companies.ids:
            raise AccessError(_('Cross-company client piece operation is forbidden.'))
        if require_owner_or_manager:
            if not (
                user.has_group('alter3d_security.group_alter3d_owner')
                or user.has_group('alter3d_security.group_alter3d_manager')
            ):
                raise AccessError(_('Only Operational Owners or Managers may perform this action.'))
            return True
        if not any(user.has_group(grp) for grp in _PIECE_STAFF_GROUPS):
            raise AccessError(_('Your role is not authorized to operate client physical piece custody.'))
        return True

    @api.model_create_multi
    def create(self, vals_list):
        seq_sudo = self.env['ir.sequence'].sudo()
        ExitCfg = self.env['alter3d.client.piece.exit.config']
        prepared = []
        for vals in vals_list:
            v = dict(vals)
            if not self.env.su:
                if _PIECE_GUARDED_FIELDS & set(v):
                    if v.get('state', 'draft') != 'draft' or (_PIECE_GUARDED_FIELDS - {'state'}) & set(v):
                        raise AccessError(_('RC-2: Direct assignment of client piece state, barcode, or audit metadata is forbidden.'))
            cid = v.get('company_id') or self.env.company.id
            v['company_id'] = cid
            self._validate_customer_first(cid, v.get('partner_id'))
            if not v.get('name') or v['name'] == 'New':
                v['name'] = seq_sudo.next_by_code('alter3d.client.piece') or 'ALTER-PCS-000001'
            v['barcode'] = v['name']
            if not v.get('exit_config_id'):
                cfg = ExitCfg._get_default_for_company(self.env['res.company'].sudo().browse(cid))
                if cfg:
                    v['exit_config_id'] = cfg.id
            prepared.append(v)
        return super().create(prepared)

    @api.private
    def _write_intake_guarded(self, vals, _token=None):
        if _token is not _INTAKE_TOKEN:
            raise AccessError(_('RC-2: Unauthorized client piece state transition refused.'))
        return super(Alter3dClientPiece, self.sudo()).write(vals)

    def write(self, vals):
        if _PIECE_GUARDED_FIELDS & set(vals):
            raise AccessError(_('RC-2: Direct write to custody state, barcode, or return audit metadata is forbidden.'))
        if not self.env.su and self.env.registry.ready:
            non_chatter = set(vals.keys()) - _CHATTER_FIELDS
            for rec in self:
                rec._assert_piece_staff()
                if non_chatter and rec.state in ('returned', 'cancelled'):
                    raise AccessError(_('Returned or cancelled client piece records are immutable.'))
                if 'partner_id' in vals:
                    if rec.state != 'draft':
                        raise AccessError(_('Customer cannot be changed after physical piece reception.'))
                    self._validate_customer_first(vals.get('company_id', rec.company_id.id), vals['partner_id'])
        return super().write(vals)

    def unlink(self):
        self.check_access('unlink')
        for rec in self:
            if not self.env.su:
                rec._assert_piece_staff()
            rec_sudo = rec.sudo()
            if (
                rec_sudo.state not in ('draft', 'cancelled')
                or rec_sudo.received_at
                or rec_sudo.received_by
                or rec_sudo.work_started_at
                or rec_sudo.returned_at
            ):
                raise UserError(_(
                    'Suppression refusée : ce dossier a déjà engagé du stock, un paiement ou une écriture. '
                    'Utilisez Annuler ou Archiver.'
                ))
        return super().unlink()

    def action_mark_received(self):
        """draft -> received: Enforce customer, disclaimer acceptance, and intake condition notes."""
        for rec in self:
            rec._assert_piece_staff()
            if rec.state != 'draft':
                raise ValidationError(_('Only Draft piece intakes can be marked Received.'))
            rec._validate_customer_first(rec.company_id.id, rec.sudo().partner_id.id)
            if not rec.is_fragile_disclaimer_accepted:
                raise ValidationError(_(
                    'INTAKE-01: Fragile / processing risk disclaimer must be accepted before receiving client piece.'
                ))
            if not (rec.intake_condition_notes or '').strip():
                raise ValidationError(_('INTAKE-01: Intake condition notes are required when receiving a client piece.'))
            now_dt = fields.Datetime.now()
            rec._write_intake_guarded(
                {
                    'state': 'received',
                    'intake_date': now_dt,
                    'received_by': self.env.uid,
                    'received_at': now_dt,
                },
                _token=_INTAKE_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='CLIENT_PIECE_RECEIVED',
                summary=f'Client piece {rec.name} received in custody',
                res_model=rec._name,
                res_id=rec.id,
                details={'piece_ref': rec.name, 'purpose': rec.intake_purpose, 'qty': rec.quantity},
            )
        return True

    def action_start_work(self):
        """received -> in_work."""
        for rec in self:
            rec._assert_piece_staff()
            if rec.state != 'received':
                raise ValidationError(_('Piece %s must be in Received state before starting work.') % rec.name)
            rec._write_intake_guarded(
                {
                    'state': 'in_work',
                    'work_started_by': self.env.uid,
                    'work_started_at': fields.Datetime.now(),
                },
                _token=_INTAKE_TOKEN,
            )
        return True

    def action_mark_ready_for_return(self):
        """in_work -> ready_for_return."""
        for rec in self:
            rec._assert_piece_staff()
            if rec.state != 'in_work':
                raise ValidationError(_('Piece %s must be In Work before marking Ready for Return.') % rec.name)
            rec._write_intake_guarded(
                {
                    'state': 'ready_for_return',
                    'ready_by': self.env.uid,
                    'ready_at': fields.Datetime.now(),
                },
                _token=_INTAKE_TOKEN,
            )
        return True

    def action_return_to_customer(
        self,
        scanned_barcode=None,
        manual_override=False,
        override_reason=None,
        recipient_name=None,
        exit_condition_notes=None,
        work_summary=None,
    ):
        """ready_for_return -> returned: Enforces configurable Etat de Sortie & R-06 barcode/override."""
        for rec in self:
            rec._assert_piece_staff()
            if rec.state != 'ready_for_return':
                raise ValidationError(_('Piece %s must be Ready for Return before returning to customer.') % rec.name)

            cfg = rec.exit_config_id or self.env['alter3d.client.piece.exit.config']._get_default_for_company(rec.company_id)
            eff_recipient = (recipient_name if recipient_name is not None else rec.sudo().returned_to_name) or rec.sudo().partner_id.name
            eff_exit_notes = exit_condition_notes if exit_condition_notes is not None else rec.exit_condition_notes
            eff_work_sum = work_summary if work_summary is not None else rec.exit_work_summary

            if cfg:
                if cfg.require_recipient_signature_name and not (eff_recipient or '').strip():
                    raise ValidationError(_('État de Sortie requires the recipient name before returning the piece.'))
                if cfg.require_exit_condition_notes and not (eff_exit_notes or '').strip():
                    raise ValidationError(_('État de Sortie requires recording exit condition notes before handover.'))
                if cfg.require_exit_photo and not (rec.exit_photo_asset_ids or rec.exit_photo_preview):
                    raise ValidationError(_('État de Sortie policy requires an exit verification photo before handover.'))

            need_scan = bool(cfg.require_barcode_or_override) if cfg else True
            clean_scan = (scanned_barcode or '').strip()
            scan_ok = bool(clean_scan and clean_scan == rec.barcode)

            if need_scan and not scan_ok:
                if not manual_override:
                    raise ValidationError(_(
                        'R-06: Scan piece barcode "%s" or use Owner/Manager 1-click damaged-sticker override.'
                    ) % rec.barcode)
                rec._assert_piece_staff(require_owner_or_manager=True)

            write_vals = {
                'state': 'returned',
                'returned_by': self.env.uid,
                'returned_at': fields.Datetime.now(),
                'return_scan_verified': scan_ok,
                'return_override_used': bool(manual_override and not scan_ok),
                'return_override_reason': (override_reason or 'Damaged custody sticker override (R-06)').strip() if (manual_override and not scan_ok) else False,
            }
            if eff_recipient:
                super(Alter3dClientPiece, rec.sudo()).write({
                    'returned_to_name': eff_recipient.strip(),
                    'exit_condition_notes': eff_exit_notes,
                    'exit_work_summary': eff_work_sum,
                })
            rec._write_intake_guarded(write_vals, _token=_INTAKE_TOKEN)
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='CLIENT_PIECE_RETURNED',
                summary=f'Client piece {rec.name} returned to customer',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'piece_ref': rec.name,
                    'scan_verified': scan_ok,
                    'override_used': bool(manual_override and not scan_ok),
                },
            )
        return True

    def action_cancel(self, reason=None):
        for rec in self:
            rec._assert_piece_staff()
            if rec.state in ('returned', 'cancelled'):
                raise ValidationError(_('Returned or already cancelled custody pieces cannot be cancelled.'))
            clean_reason = (reason or 'Cancelled by workshop/sales').strip()
            rec._write_intake_guarded(
                {
                    'state': 'cancelled',
                    'cancelled_by': self.env.uid,
                    'cancelled_at': fields.Datetime.now(),
                    'cancel_reason': clean_reason,
                },
                _token=_INTAKE_TOKEN,
            )
        return True

    def action_open_return_handover_wizard(self):
        self.ensure_one()
        self._assert_piece_staff()
        return {
            'name': _('Barcode Return Handover'),
            'type': 'ir.actions.act_window',
            'res_model': 'alter3d.barcode.handover.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_company_id': self.company_id.id,
                'default_handover_target_type': 'client_piece',
                'default_client_piece_id': self.id,
            },
        }

    def action_print_reception_a4(self):
        self.ensure_one()
        if not self._has_piece_commercial_access():
            raise AccessError(_('BD-10b / B-04: Commercial reception slips are restricted from shop-floor roles.'))
        return self.env.ref('alter3d_documents.action_report_client_piece_reception_a4').report_action(self)

    def action_print_reception_a6(self):
        self.ensure_one()
        if not self._has_piece_commercial_access():
            raise AccessError(_('BD-10b / B-04: Commercial reception slips are restricted from shop-floor roles.'))
        return self.env.ref('alter3d_documents.action_report_client_piece_reception_a6').report_action(self)

    def action_print_exit_slip(self):
        self.ensure_one()
        if not self._has_piece_commercial_access():
            raise AccessError(_('BD-10b / B-04: Commercial exit slips are restricted from shop-floor roles.'))
        cfg = self.exit_config_id or self.env['alter3d.client.piece.exit.config']._get_default_for_company(self.company_id)
        xmlid = (
            'alter3d_documents.action_report_client_piece_exit_a6'
            if (cfg and cfg.default_paper_size == 'a6')
            else 'alter3d_documents.action_report_client_piece_exit_a4'
        )
        return self.env.ref(xmlid).report_action(self)

    @api.model
    @api.private
    def _has_piece_commercial_access(self):
        """BD-10b / B-04: Only commercial/management roles may see customer identity and DA value on client pieces."""
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        return bool(user and user.active and any(user.has_group(grp) for grp in _PIECE_COMMERCIAL_GROUPS))

    @api.model
    def _has_field_access(self, field, operation):
        if field.name in _PIECE_VALUE_FIELDS and not self._has_piece_commercial_access():
            return False
        return super()._has_field_access(field, operation)

    @api.model
    def fields_get(self, allfields=None, attributes=None):
        res = super().fields_get(allfields=allfields, attributes=attributes)
        if not self._has_piece_commercial_access():
            for vfield in _PIECE_VALUE_FIELDS:
                res.pop(vfield, None)
        return res

    def _read_format(self, fnames, load='_classic_read'):
        if not self._has_piece_commercial_access():
            if any(f in _PIECE_VALUE_FIELDS for f in (fnames or ())):
                raise AccessError(_('BD-10b / B-04: Declared client value is restricted from shop-floor roles.'))
        rows = super()._read_format(fnames, load=load)
        if not self._has_piece_commercial_access():
            for row in rows:
                for pfield in _PIECE_MASKED_PARTNER_FIELDS:
                    if pfield in row:
                        row[pfield] = False
                for vfield in _PIECE_VALUE_FIELDS:
                    row.pop(vfield, None)
        return rows

    def read(self, fields=None, load='_classic_read'):
        if not self._has_piece_commercial_access():
            if fields is not None and any(f in _PIECE_VALUE_FIELDS for f in fields):
                raise AccessError(_('BD-10b / B-04: Declared client value is restricted from shop-floor roles.'))
            if fields is None:
                fields = [
                    fname for fname, fld in self._fields.items()
                    if fname not in _PIECE_VALUE_FIELDS and self._has_field_access(fld, 'read')
                ]
        rows = super().read(fields=fields, load=load)
        if not self._has_piece_commercial_access():
            for row in rows:
                for pfield in _PIECE_MASKED_PARTNER_FIELDS:
                    if pfield in row:
                        row[pfield] = False
        return rows

    def web_read(self, specification):
        if self._has_piece_commercial_access():
            return super().web_read(specification)
        spec = dict(specification or {})
        if _PIECE_VALUE_FIELDS & set(spec):
            raise AccessError(_('BD-10b / B-04: Declared client value is restricted from shop-floor roles.'))
        requested_masked = [f for f in _PIECE_MASKED_PARTNER_FIELDS if f in spec]
        clean_spec = {k: v for k, v in spec.items() if k not in _PIECE_MASKED_PARTNER_FIELDS}
        rows = super().web_read(clean_spec)
        if requested_masked:
            for row in rows:
                for pfield in requested_masked:
                    row[pfield] = False
        return rows

    def export_data(self, fields_to_export):
        if not self._has_piece_commercial_access():
            for spec in (fields_to_export or ()):
                root = self._extract_piece_field_root(str(spec).split('/', 1)[0])
                if root in _PIECE_RESTRICTED_QUERY_FIELDS:
                    raise AccessError(_(
                        'BD-10b / B-04: Exporting customer identity or declared value from client pieces is forbidden.'
                    ))
        return super().export_data(fields_to_export)

    def copy_data(self, default=None):
        if not self._has_piece_commercial_access():
            raise AccessError(_(
                'BD-10b / B-04: Copying or reading copy payloads of client pieces is restricted to commercial/management roles.'
            ))
        return super().copy_data(default=default)

    def copy(self, default=None):
        if not self._has_piece_commercial_access():
            raise AccessError(_(
                'BD-10b / B-04: Duplicating client pieces is restricted to commercial/management roles.'
            ))
        return super().copy(default=default)

    def _track_filter_for_display(self, tracking_values):
        tracking_values = super()._track_filter_for_display(tracking_values)
        if not self._has_piece_commercial_access():
            tracking_values = tracking_values.filtered(
                lambda tv: (tv.sudo().field_id.name or (tv.sudo().field_info or {}).get('name'))
                not in _PIECE_RESTRICTED_QUERY_FIELDS
            )
        return tracking_values

    @api.model
    @api.private
    def _extract_piece_field_root(self, spec):
        if not spec or not isinstance(spec, str):
            return ''
        return spec.split(':', 1)[0].split('.', 1)[0].strip()

    @api.model
    @api.private
    def _check_piece_domain_blindfold(self, domain):
        if not domain or self._has_piece_commercial_access():
            return
        if hasattr(domain, 'iter_conditions'):
            for cond in domain.iter_conditions():
                if self._extract_piece_field_root(getattr(cond, 'field_expr', '')) in _PIECE_RESTRICTED_QUERY_FIELDS:
                    raise AccessError(_('BD-10b / B-04: Filtering client pieces by customer or declared value is forbidden.'))
            return
        stack = list(domain) if isinstance(domain, (list, tuple)) else [domain]
        while stack:
            item = stack.pop()
            if hasattr(item, 'iter_conditions'):
                for cond in item.iter_conditions():
                    if self._extract_piece_field_root(getattr(cond, 'field_expr', '')) in _PIECE_RESTRICTED_QUERY_FIELDS:
                        raise AccessError(_('BD-10b / B-04: Filtering client pieces by customer or declared value is forbidden.'))
            elif isinstance(item, (list, tuple)):
                if len(item) >= 3 and isinstance(item[0], str):
                    if self._extract_piece_field_root(item[0]) in _PIECE_RESTRICTED_QUERY_FIELDS:
                        raise AccessError(_('BD-10b / B-04: Filtering client pieces by customer or declared value is forbidden.'))
                else:
                    stack.extend(item)

    @api.model
    @api.private
    def _check_piece_order_blindfold(self, order):
        if not order or self._has_piece_commercial_access() or not isinstance(order, str):
            return
        for part in order.split(','):
            col = self._extract_piece_field_root(part.strip().split(' ', 1)[0])
            if col in _PIECE_RESTRICTED_QUERY_FIELDS:
                raise AccessError(_('BD-10b / B-04: Ordering client pieces by customer or declared value is forbidden.'))

    @api.model
    @api.private
    def _check_piece_group_specs_blindfold(self, domain=(), groupby=(), aggregates=(), having=(), order=None):
        if self._has_piece_commercial_access():
            return
        self._check_piece_domain_blindfold(domain)
        self._check_piece_order_blindfold(order)
        for spec in tuple(groupby or ()) + tuple(aggregates or ()):
            if self._extract_piece_field_root(spec) in _PIECE_RESTRICTED_QUERY_FIELDS:
                raise AccessError(_('BD-10b / B-04: Grouping or aggregating client pieces by customer or declared value is forbidden.'))
        if having:
            if hasattr(having, 'iter_conditions'):
                for cond in having.iter_conditions():
                    if self._extract_piece_field_root(getattr(cond, 'field_expr', '')) in _PIECE_RESTRICTED_QUERY_FIELDS:
                        raise AccessError(_('BD-10b / B-04: Filtering aggregates by customer or declared value is forbidden.'))
            else:
                for hv in (having if isinstance(having, (list, tuple)) else [having]):
                    if isinstance(hv, (list, tuple)) and len(hv) >= 1 and isinstance(hv[0], str):
                        if self._extract_piece_field_root(hv[0]) in _PIECE_RESTRICTED_QUERY_FIELDS:
                            raise AccessError(_('BD-10b / B-04: Filtering aggregates by customer or declared value is forbidden.'))

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None, *, active_test=True, bypass_access=False):
        if not bypass_access and not self._has_piece_commercial_access():
            self._check_piece_domain_blindfold(domain)
            self._check_piece_order_blindfold(order)
        return super()._search(
            domain, offset=offset, limit=limit, order=order, active_test=active_test, bypass_access=bypass_access
        )

    @api.model
    def _read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        self._check_piece_group_specs_blindfold(
            domain=domain, groupby=groupby, aggregates=aggregates, having=having, order=order
        )
        return super()._read_group(
            domain, groupby=groupby, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.model
    def formatted_read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        self._check_piece_group_specs_blindfold(
            domain=domain, groupby=groupby, aggregates=aggregates, having=having, order=order
        )
        return super().formatted_read_group(
            domain, groupby=groupby, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.model
    def formatted_read_grouping_sets(
        self, domain, grouping_sets=(), aggregates=(), *, having=(), offset=0, limit=None, order=None
    ):
        flat_groupby = [spec for gs in (grouping_sets or ()) for spec in gs]
        self._check_piece_group_specs_blindfold(
            domain=domain, groupby=flat_groupby, aggregates=aggregates, having=having, order=order
        )
        return super().formatted_read_grouping_sets(
            domain, grouping_sets=grouping_sets, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.private
    def _can_user_read_piece_partners(self):
        """Check whether the active user may read customer partners linked to these client pieces."""
        if not self._has_piece_commercial_access():
            return False
        if self.env.su:
            return True
        if not self:
            return True
        partner_ids = self.sudo().mapped('partner_id').ids
        if not partner_ids:
            return True
        try:
            partners = self.env['res.partner'].sudo(False).browse(partner_ids)
            partners.check_access('read')
            partners.mapped('name')
        except AccessError:
            return False
        return True

    @api.model
    def _mail_get_partner_fields(self, introspect_fields=False):
        """Avoid leaking customer res.partner lookup in chatter/mail/data to shop-floor roles."""
        if not self._can_user_read_piece_partners():
            return []
        return super()._mail_get_partner_fields(introspect_fields=introspect_fields)

    def _mail_get_partners(self, introspect_fields=False):
        if not self._can_user_read_piece_partners():
            return {rec.id: self.env['res.partner'] for rec in self}
        return super()._mail_get_partners(introspect_fields=introspect_fields)

    def _message_get_suggested_recipients_batch(
        self,
        reply_discussion=False,
        reply_message=None,
        no_create=True,
        primary_email=False,
        additional_partners=None,
    ):
        if not self._can_user_read_piece_partners():
            return {rec.id: [] for rec in self}
        return super()._message_get_suggested_recipients_batch(
            reply_discussion=reply_discussion,
            reply_message=reply_message,
            no_create=no_create,
            primary_email=primary_email,
            additional_partners=additional_partners,
        )
