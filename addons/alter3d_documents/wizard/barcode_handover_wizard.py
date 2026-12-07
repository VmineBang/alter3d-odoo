from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


_HANDOVER_ALLOWED_GROUPS = (
    'alter3d_security.group_alter3d_owner',
    'alter3d_security.group_alter3d_manager',
    'alter3d_security.group_alter3d_sales',
    'alter3d_security.group_alter3d_shipping',
    'alter3d_security.group_alter3d_production',
    'alter3d_security.group_alter3d_printer_operator',
    'alter3d_security.group_alter3d_technician',
)


class Alter3dBarcodeHandoverWizard(models.TransientModel):
    """P14-05 & R-06: Barcode verification at handover + audited Owner/Manager damaged-sticker override."""

    _name = 'alter3d.barcode.handover.wizard'
    _description = 'ALTER3D Barcode Handover Verification Wizard (P14-05 / R-06)'
    _inherit = ['alter3d.company.validator.mixin']
    _check_company_auto = True

    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        default=lambda self: self.env.company,
    )
    handover_target_type = fields.Selection(
        selection=[
            ('client_piece', 'Client Piece Return (INTAKE-01)'),
            ('print_handover', '3D Print Pickup (PA-04)'),
            ('shipment', 'Courier Shipment Dispatch (Phase 12)'),
            ('product_lookup', 'Company-Scoped Barcode Verification'),
        ],
        string='Handover Target Type',
        required=True,
        default='client_piece',
    )
    client_piece_id = fields.Many2one(
        'alter3d.client.piece',
        string='Client Piece Custody',
        check_company=True,
        ondelete='cascade',
    )
    print_handover_id = fields.Many2one(
        'alter3d.print.handover',
        string='Print Pickup Handover',
        check_company=True,
        ondelete='cascade',
    )
    shipment_id = fields.Many2one(
        'alter3d.shipment',
        string='Courier Shipment',
        check_company=True,
        ondelete='cascade',
    )

    expected_barcode = fields.Char(string='Expected Reference / Barcode', compute='_compute_expected_barcode')
    scanned_barcode = fields.Char(string='Scanned Barcode')
    barcode_matched = fields.Boolean(string='Barcode Matched', compute='_compute_expected_barcode')

    manual_override = fields.Boolean(string='Damaged Sticker Override (R-06, Owner/Manager)', default=False)
    override_reason = fields.Char(string='Override Reason')
    recipient_name = fields.Char(string='Picked Up By (Name)')
    exit_condition_notes = fields.Text(string='Exit Condition Notes')

    @api.depends(
        'handover_target_type',
        'client_piece_id.barcode',
        'print_handover_id.name',
        'shipment_id.tracking_number',
        'shipment_id.name',
        'scanned_barcode',
    )
    def _compute_expected_barcode(self):
        for wiz in self:
            expected = ''
            if wiz.handover_target_type == 'client_piece' and wiz.client_piece_id:
                expected = wiz.client_piece_id.barcode or wiz.client_piece_id.name or ''
            elif wiz.handover_target_type == 'print_handover' and wiz.print_handover_id:
                expected = wiz.print_handover_id.name or ''
            elif wiz.handover_target_type == 'shipment' and wiz.shipment_id:
                expected = wiz.shipment_id.tracking_number or wiz.shipment_id.name or ''
            wiz.expected_barcode = expected
            scan = (wiz.scanned_barcode or '').strip()
            wiz.barcode_matched = bool(scan and expected and scan == expected)

    @api.private
    def _assert_handover_actor(self):
        self.ensure_one()
        if self.env.su:
            return True
        user = self.env.user
        if not user or not user.active:
            raise AccessError(_('Active user required.'))
        if self.company_id.id not in user.company_ids.ids or self.company_id.id not in self.env.companies.ids:
            raise AccessError(_('Cross-company barcode handover is forbidden.'))
        if not any(user.has_group(grp) for grp in _HANDOVER_ALLOWED_GROUPS):
            raise AccessError(_('Your role is not authorized to perform barcode handovers.'))
        return True

    @api.private
    def _assert_override_authority(self):
        user = self.env.user
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        if not (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        ):
            raise AccessError(_('R-06: Only an Operational Owner or Manager may authorize a damaged-sticker override.'))
        return True

    def action_confirm_handover(self):
        """P14-05 / R-06: Enforce strict barcode match or audited Owner/Manager damaged-sticker override."""
        self.ensure_one()
        self._assert_handover_actor()

        scan = (self.scanned_barcode or '').strip()
        expected = (self.expected_barcode or '').strip()

        if self.handover_target_type == 'product_lookup':
            if scan:
                found = self.env['alter3d.barcode'].lookup_barcode(scan)
                if not found or found.get('company_id') != self.company_id.id:
                    raise ValidationError(_('Barcode "%s" not found in active company registry.') % scan)
                return found
            if not self.manual_override:
                raise ValidationError(_('Scan a barcode or authorize an Owner/Manager override (R-06).'))
            self._assert_override_authority()
            reason = (self.override_reason or 'Damaged sticker override (R-06)').strip()
            self.env['alter3d.audit.log'].log_event(
                company=self.company_id,
                event_code='BARCODE_HANDOVER_OVERRIDE',
                summary='R-06 manual handover override executed',
                res_model=self._name,
                res_id=self.id,
                details={'target_type': 'product_lookup', 'reason': reason},
            )
            return {'override': True, 'reason': reason}

        matched = bool(scan and expected and scan == expected)
        if not matched:
            if not self.manual_override:
                raise ValidationError(_(
                    'R-06 Handover Blocked: Scanned barcode "%(scan)s" does not match expected "%(exp)s". '
                    'Scan the matching sticker or ask an Owner/Manager for a 1-click override.'
                ) % {'scan': scan or '<empty>', 'exp': expected or '<unset>'})
            self._assert_override_authority()

        reason = (self.override_reason or 'Damaged physical sticker override (R-06)').strip()

        if self.handover_target_type == 'client_piece':
            if not self.client_piece_id:
                raise ValidationError(_('Select a Client Piece Custody record.'))
            self.client_piece_id.action_return_to_customer(
                scanned_barcode=scan if matched else None,
                manual_override=bool(self.manual_override and not matched),
                override_reason=reason,
                recipient_name=self.recipient_name,
                exit_condition_notes=self.exit_condition_notes,
            )
        elif self.handover_target_type == 'print_handover':
            if not self.print_handover_id:
                raise ValidationError(_('Select a 3D Print Pickup Handover record.'))
            ho = self.print_handover_id
            ho.write({
                'scanned_barcode': scan if matched else False,
                'manual_scan_override': bool(self.manual_override and not matched),
                'override_reason': reason if (self.manual_override and not matched) else False,
            })
            ho.action_confirm_handover()
        elif self.handover_target_type == 'shipment':
            if not self.shipment_id:
                raise ValidationError(_('Select a Courier Shipment record.'))
            if self.shipment_id.state not in ('booked', 'in_transit', 'at_stop_desk'):
                raise ValidationError(_('Shipment %s must be Booked before dispatch handover.') % self.shipment_id.name)
            self.env['alter3d.audit.log'].log_event(
                company=self.company_id,
                event_code='SHIPMENT_BARCODE_HANDOVER' if matched else 'BARCODE_HANDOVER_OVERRIDE',
                summary=f'Shipment {self.shipment_id.name} courier dispatch verified',
                res_model='alter3d.shipment',
                res_id=self.shipment_id.id,
                details={
                    'expected': expected,
                    'scanned': scan,
                    'override_used': bool(not matched),
                    'reason': reason if not matched else '',
                },
            )

        if not matched:
            self.env['alter3d.audit.log'].log_event(
                company=self.company_id,
                event_code='BARCODE_HANDOVER_OVERRIDE',
                summary=f'Damaged sticker override on {self.handover_target_type}',
                res_model=self._name,
                res_id=self.id,
                details={
                    'target_type': self.handover_target_type,
                    'expected': expected,
                    'scanned': scan,
                    'reason': reason,
                },
            )
        return {'verified': True, 'matched': matched, 'override': bool(not matched)}
