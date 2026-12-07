import base64
import hashlib

from odoo import Command, SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from odoo.addons.alter3d_print_engine.models.print_cost_profile import COST_GROUPS_CSV
from odoo.addons.alter3d_security.models.alter3d_security_settings import _WORKFLOW_TOKEN

from .courier_account import COURIER_CODE_SELECTION, sanitize_shipping_text
from .courier_adapter import TransientCourierHiccup, get_courier_adapter


_SHIPPING_EVENT_TOKEN = object()
_DEAD_PAYMENT_STATES = ('rejected', 'cancelled')

SHIPMENT_ACTOR_GROUPS = (
    'alter3d_security.group_alter3d_owner',
    'alter3d_security.group_alter3d_manager',
    'alter3d_security.group_alter3d_shipping',
    'alter3d_security.group_alter3d_sales',
)

COD_FINANCE_GROUPS = (
    'alter3d_security.group_alter3d_owner',
    'alter3d_security.group_alter3d_finance',
)


def _mask_dz_phone(phone_raw):
    if not phone_raw or not isinstance(phone_raw, str):
        return ''
    digits = ''.join(ch for ch in phone_raw if ch.isdigit())
    if len(digits) < 4:
        return '••••'
    return f'+213••••••{digits[-2:]}'


class Alter3dShipment(models.Model):
    """P12-01..P12-07 & R-20 Algerian courier shipment, bordereau & COD reconciliation record."""

    _name = 'alter3d.shipment'
    _description = 'ALTER3D Courier Shipment & Bordereau'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.guarded.workflow.mixin',
        'alter3d.company.validator.mixin',
        'alter3d.cost.privacy.mixin',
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
        'approved_by',
        'booked_by',
        'cod_adjusted_by',
        'message_ids',
        'message_follower_ids',
        'message_partner_ids',
        'message_main_attachment_id',
        'activity_ids',
        'website_message_ids',
        'rating_ids',
    })

    _alter3d_guarded_fields = (
        'state',
        'approved_by',
        'approved_at',
        'booking_generation',
        'idempotency_key',
        'tracking_number',
        'tracking_source',
        'courier_parcel_ref',
        'bordereau_attachment_id',
        'bordereau_sha256',
        'has_bordereau',
        'label_state',
        'booked_by',
        'booked_at',
        'delivered_at',
        'returned_at',
        'cod_reconciliation_state',
        'cod_collected_dzd',
        'courier_fee_deducted_dzd',
        'cod_fee_deducted_dzd',
        'retour_fee_applied_dzd',
        'cod_net_received_dzd',
        'cod_variance_dzd',
        'cod_adjusted_by',
        'cod_adjusted_at',
        'cod_settlement_move_id',
        'cod_sale_payment_id',
        'cod_amount_match_state',
        'simulated_remote_booked_key',
        'simulated_remote_tracking',
        'stop_undelivered_reminders',
        'undelivered_days_logged',
    )

    _alter3d_cost_fields = frozenset({
        'internal_packaging_cost_dzd',
        'net_shipping_impact_dzd',
    })

    name = fields.Char(string='Shipment Ref', required=True, copy=False, default='New', readonly=True, tracking=True)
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
        string='Currency',
        required=True,
        default=lambda self: self.env.company.currency_id or self.env.ref('base.DZD'),
    )
    courier_account_id = fields.Many2one(
        'alter3d.courier.account',
        string='Courier Account',
        required=True,
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    courier_code = fields.Selection(
        related='courier_account_id.courier_code',
        store=True,
        readonly=True,
        index=True,
    )
    transport_mode = fields.Selection(
        related='courier_account_id.transport_mode',
        readonly=True,
    )

    sale_order_id = fields.Many2one(
        'sale.order',
        string='Sales Order',
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    print_job_id = fields.Many2one(
        'alter3d.print.job',
        string='3D Print Job',
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    external_order_ref = fields.Char(string='External / Manual Ref')
    partner_id = fields.Many2one(
        'res.partner',
        string='Customer',
        required=True,
        check_company=True,
        index=True,
        ondelete='restrict',
    )
    recipient_name = fields.Char(string='Recipient Full Name', required=True)
    # tracking=False so raw phone numbers never echo into mail.message chatter (RC-4)
    recipient_phone = fields.Char(string='Recipient Phone', required=True, tracking=False, copy=False)
    recipient_phone_masked = fields.Char(string='Phone (Masked)', compute='_compute_recipient_phone_masked')

    # P12-05: 58 Algerian Wilayas + Home vs Stop-Desk selector
    delivery_type = fields.Selection(
        selection=[
            ('home', 'Home Delivery (À Domicile)'),
            ('stop_desk', 'Stop-Desk Pickup (Bureau Courier)'),
        ],
        string='Delivery Mode',
        required=True,
        default='home',
        tracking=True,
    )
    wilaya_id = fields.Many2one(
        'alter3d.dz.wilaya',
        string='Destination Wilaya (01-58)',
        required=True,
        index=True,
        ondelete='restrict',
    )
    commune_id = fields.Many2one(
        'alter3d.dz.commune',
        string='Commune / Stop-Desk Hub',
        domain="[('wilaya_id', '=', wilaya_id)]",
        ondelete='restrict',
    )
    stop_desk_code = fields.Char(string='Stop-Desk Center Code')
    street_address = fields.Char(string='Home Delivery Street Address')
    package_description = fields.Char(string='Parcel Content Summary', default='Commande ALTER3D')
    weight_kg = fields.Float(string='Parcel Weight (kg)', digits=(8, 2), default=0.5)

    # Commercial & COD amounts (Master §32.2: shipping separate from product margin)
    is_cod = fields.Boolean(string='Cash on Delivery (COD / Contre-Remboursement)', default=True, tracking=True)
    order_product_amount_dzd = fields.Monetary(string='Product Amount (DA)', currency_field='currency_id', default=0.0)
    shipping_fee_dzd = fields.Monetary(string='Customer Shipping Fee (DA)', currency_field='currency_id', default=0.0)
    cod_expected_dzd = fields.Monetary(
        string='Total COD Expected from Customer (DA)',
        currency_field='currency_id',
        default=0.0,
    )
    estimated_cod_fee_dzd = fields.Monetary(string='Est. Courier COD Fee (DA)', currency_field='currency_id', default=0.0)
    estimated_retour_fee_dzd = fields.Monetary(string='Est. Retour Fee (DA)', currency_field='currency_id', default=250.0)

    # Protected internal cost fields (hidden from Sales/Operator/Shipping via Alter3dCostPrivacyMixin)
    internal_packaging_cost_dzd = fields.Monetary(
        string='Internal Packaging Cost (DA)',
        currency_field='currency_id',
        default=50.0,
        groups=COST_GROUPS_CSV,
    )
    net_shipping_impact_dzd = fields.Monetary(
        string='Net Shipping / Fee Impact (DA)',
        currency_field='currency_id',
        compute='_compute_net_shipping_impact',
        store=True,
        groups=COST_GROUPS_CSV,
    )

    # Booking idempotency, tracking & bordereau fields (guarded)
    booking_generation = fields.Integer(string='Booking Generation', default=1, required=True, readonly=True, copy=False)
    idempotency_key = fields.Char(string='Idempotency Key', readonly=True, copy=False, index=True)
    tracking_number = fields.Char(string='Tracking Number', readonly=True, copy=False, index=True, tracking=True)
    tracking_source = fields.Selection(
        selection=[
            ('api', 'Courier API'),
            ('auto_lookup_recovery', 'R-20 Auto-Lookup Recovery'),
            ('manual', 'R-20 Manual Entry Override'),
        ],
        string='Tracking Source',
        readonly=True,
        copy=False,
    )
    courier_parcel_ref = fields.Char(string='Courier Parcel ID', readonly=True, copy=False)
    manual_tracking_reason = fields.Char(string='Manual Tracking Note', readonly=True, copy=False)

    bordereau_attachment_id = fields.Many2one(
        'ir.attachment',
        string='Bordereau PDF (Private)',
        readonly=True,
        copy=False,
        check_company=True,
        ondelete='restrict',
    )
    bordereau_sha256 = fields.Char(string='Bordereau SHA-256', size=64, readonly=True, copy=False)
    has_bordereau = fields.Boolean(string='Bordereau Attached', default=False, readonly=True, copy=False)
    label_state = fields.Selection(
        selection=[
            ('none', 'Aucun'),
            ('simulation', 'Simulation'),
            ('official_ok', 'Officiel'),
            ('official_missing', 'Bordereau officiel manquant'),
        ],
        string='Statut bordereau',
        default='none',
        readonly=True,
        copy=False,
    )
    bordereau_badge_label = fields.Char(string='Bordereau Badge', compute='_compute_bordereau_badge')

    state = fields.Selection(
        selection=[
            ('draft', 'Draft'),
            ('booking_unknown', 'Booking Unknown (Retry / Lookup)'),
            ('booked', 'Booked (Bordereau Ready)'),
            ('in_transit', 'In Transit'),
            ('at_stop_desk', 'At Stop-Desk'),
            ('delivered', 'Delivered'),
            ('returned', 'Returned (Retour)'),
            ('cancelled', 'Cancelled'),
        ],
        string='Shipment State',
        required=True,
        default='draft',
        readonly=True,
        index=True,
        tracking=True,
    )
    approved_by = fields.Many2one('res.users', string='Approved By', readonly=True, copy=False)
    approved_at = fields.Datetime(string='Approved At', readonly=True, copy=False)
    booked_by = fields.Many2one('res.users', string='Booked By', readonly=True, copy=False)
    booked_at = fields.Datetime(string='Booked At', readonly=True, copy=False)
    delivered_at = fields.Datetime(string='Delivered At', readonly=True, copy=False)
    returned_at = fields.Datetime(string='Returned At', readonly=True, copy=False)
    last_error_redacted = fields.Char(string='Last Courier Warning (Redacted)', readonly=True, copy=False)

    # Undelivered reminder tracking (Master §33)
    undelivered_days_logged = fields.Integer(string='Undelivered Attempts', default=0, readonly=True, copy=False)
    stop_undelivered_reminders = fields.Boolean(string='Stop Reminders', default=False, readonly=True, copy=False)

    # P12-06 & R-20 COD Reconciliation & Fee Adjustment fields (guarded)
    cod_reconciliation_state = fields.Selection(
        selection=[
            ('not_applicable', 'Prepaid / No COD'),
            ('pending_collection', 'Pending Courier Collection'),
            ('mismatch_hold', 'COD Mismatch Hold (Needs Review)'),
            ('reconciled', 'COD Reconciled'),
            ('retour_settled', 'Retour Fee Settled'),
        ],
        string='COD Status',
        required=True,
        default='pending_collection',
        readonly=True,
        copy=False,
        tracking=True,
    )
    cod_payout_ref = fields.Char(string='Courier Payout / Slip Ref', readonly=True, copy=False)
    cod_collected_dzd = fields.Monetary(string='COD Collected by Courier (DA)', currency_field='currency_id', default=0.0, readonly=True, copy=False)
    courier_fee_deducted_dzd = fields.Monetary(string='Shipping Fee Deducted (DA)', currency_field='currency_id', default=0.0, readonly=True, copy=False)
    cod_fee_deducted_dzd = fields.Monetary(string='COD Fee Deducted (DA)', currency_field='currency_id', default=0.0, readonly=True, copy=False)
    retour_fee_applied_dzd = fields.Monetary(string='Retour Fee Applied (DA)', currency_field='currency_id', default=0.0, readonly=True, copy=False)
    cod_net_received_dzd = fields.Monetary(string='Net Payout Received (DA)', currency_field='currency_id', default=0.0, readonly=True, copy=False)
    cod_variance_dzd = fields.Monetary(string='COD Variance vs Expected (DA)', currency_field='currency_id', default=0.0, readonly=True, copy=False)
    cod_adjustment_note = fields.Char(string='COD / Retour Adjustment Note', readonly=True, copy=False)
    cod_adjusted_by = fields.Many2one('res.users', string='COD Adjusted By', readonly=True, copy=False)
    cod_adjusted_at = fields.Datetime(string='COD Adjusted At', readonly=True, copy=False)
    cod_settlement_move_id = fields.Many2one('account.move', string='COD Settlement Entry', readonly=True, copy=False, check_company=True)
    cod_sale_payment_id = fields.Many2one(
        'alter3d.sale.payment',
        string='Linked Quote Payment',
        readonly=True,
        copy=False,
        check_company=True,
        ondelete='set null',
    )
    cod_amount_match_state = fields.Selection(
        selection=[
            ('pending', 'Pending'),
            ('paid_upfront', 'Paid 100% Upfront'),
            ('exact_match', 'Exact COD Match'),
            ('mismatch', 'COD Amount Mismatch'),
        ],
        string='Quote COD Match',
        default='pending',
        readonly=True,
        copy=False,
        tracking=True,
    )

    # Deterministic offline simulation controls (used strictly when transport_mode == 'simulation')
    simulation_fault_mode = fields.Selection(
        selection=[
            ('none', 'Normal Success'),
            ('timeout_after_remote_create', 'Simulate 3s Hiccup After Remote Create (R-20)'),
            ('transient_503_before_create', 'Simulate HTTP 503 Before Remote Create'),
            ('auth_error_leak_probe', 'Simulate 401 Auth Error (RC-4 Leak Probe)'),
        ],
        string='Simulation Fault Injection',
        default='none',
        copy=False,
    )
    simulation_next_tracking_stage = fields.Selection(
        selection=[
            ('in_transit', 'In Transit'),
            ('at_stop_desk', 'At Stop-Desk'),
            ('undelivered_attempt', 'Undelivered Attempt'),
            ('delivered', 'Delivered'),
            ('returned', 'Returned (Retour)'),
        ],
        string='Next Simulated Tracking Stage',
        default='in_transit',
        copy=False,
    )
    simulated_cod_collected_dzd = fields.Monetary(
        string='Simulated COD Collected (DA)',
        currency_field='currency_id',
        default=0.0,
        copy=False,
    )
    simulated_remote_booked_key = fields.Char(readonly=True, copy=False)
    simulated_remote_tracking = fields.Char(readonly=True, copy=False)

    event_ids = fields.One2many('alter3d.shipment.event', 'shipment_id', string='Tracking & Document Events', readonly=True)

    _company_idem_uniq = models.Constraint(
        'unique(company_id, idempotency_key)',
        'Shipment booking idempotency key must be unique per company.',
    )

    def _compute_recipient_phone_masked(self):
        for rec in self:
            rec.recipient_phone_masked = _mask_dz_phone(rec.sudo().recipient_phone)

    @api.depends('has_bordereau', 'tracking_number', 'state', 'label_state')
    def _compute_bordereau_badge(self):
        for rec in self:
            if rec.has_bordereau and rec.tracking_number:
                rec.bordereau_badge_label = f'PDF Ready ({rec.tracking_number})'
            elif rec.label_state == 'official_missing':
                rec.bordereau_badge_label = 'Bordereau officiel manquant'
            elif rec.state == 'booking_unknown':
                rec.bordereau_badge_label = 'Pending R-20 Auto-Lookup'
            else:
                rec.bordereau_badge_label = 'No Bordereau Yet'

    @api.depends(
        'shipping_fee_dzd',
        'courier_fee_deducted_dzd',
        'cod_fee_deducted_dzd',
        'retour_fee_applied_dzd',
        'internal_packaging_cost_dzd',
    )
    def _compute_net_shipping_impact(self):
        for rec in self:
            rec_sudo = rec.sudo()
            charged = float(rec_sudo.shipping_fee_dzd or 0.0)
            deducted = (
                float(rec_sudo.courier_fee_deducted_dzd or 0.0)
                + float(rec_sudo.cod_fee_deducted_dzd or 0.0)
                + float(rec_sudo.retour_fee_applied_dzd or 0.0)
                + float(rec_sudo.internal_packaging_cost_dzd or 0.0)
            )
            rec_sudo.net_shipping_impact_dzd = round(charged - deducted, 2)

    @api.onchange('partner_id')
    def _onchange_partner_id(self):
        if self.partner_id:
            self.recipient_name = self.recipient_name or self.partner_id.name
            self.recipient_phone = self.recipient_phone or self.partner_id.phone
            if self.partner_id.street and not self.street_address:
                self.street_address = self.partner_id.street

    @api.onchange('courier_account_id', 'wilaya_id', 'commune_id', 'delivery_type', 'order_product_amount_dzd', 'is_cod')
    def _onchange_recompute_tariff(self):
        if self.commune_id and self.commune_id.stop_desk_code and self.delivery_type == 'stop_desk':
            self.stop_desk_code = self.commune_id.stop_desk_code
        if self.courier_account_id and self.wilaya_id:
            quote = self.courier_account_id._quote_tariff_for_destination(
                wilaya=self.wilaya_id,
                delivery_type=self.delivery_type,
                commune=self.commune_id,
                cod_amount_dzd=float(self.order_product_amount_dzd or 0.0),
            )
            self.shipping_fee_dzd = quote['shipping_fee_dzd']
            self.estimated_retour_fee_dzd = quote['retour_fee_dzd']
            total_due = round(float(self.order_product_amount_dzd or 0.0) + float(self.shipping_fee_dzd or 0.0), 2)
            self.cod_expected_dzd = total_due if self.is_cod else 0.0
            quote2 = self.courier_account_id._quote_tariff_for_destination(
                wilaya=self.wilaya_id,
                delivery_type=self.delivery_type,
                commune=self.commune_id,
                cod_amount_dzd=self.cod_expected_dzd,
            )
            self.estimated_cod_fee_dzd = quote2['cod_fee_dzd']

    @api.constrains('weight_kg', 'shipping_fee_dzd', 'cod_expected_dzd', 'order_product_amount_dzd', 'commune_id', 'wilaya_id', 'sale_order_id')
    def _check_shipment_amounts_and_geo(self):
        for rec in self.sudo():
            if rec.weight_kg <= 0.0:
                raise ValidationError(_('Parcel weight must be strictly greater than 0 kg.'))
            if rec.shipping_fee_dzd < 0.0 or rec.cod_expected_dzd < 0.0 or rec.order_product_amount_dzd < 0.0:
                raise ValidationError(_('Shipment product, shipping, and COD amounts cannot be negative.'))
            if rec.sale_order_id:
                cur = rec.currency_id or rec.sale_order_id.currency_id or self.env.company.currency_id
                so_total = float(rec.sale_order_id.amount_total or 0.0)
                if cur.compare_amounts(float(rec.order_product_amount_dzd or 0.0), so_total + 0.01) > 0:
                    raise ValidationError(_(
                        'Shipment product amount (%(amt).2f) cannot exceed Sales Order total (%(total).2f).'
                    ) % {'amt': float(rec.order_product_amount_dzd or 0.0), 'total': so_total})
            if rec.commune_id and rec.wilaya_id and rec.commune_id.wilaya_id != rec.wilaya_id:
                raise ValidationError(_('Selected Commune does not belong to the selected Destination Wilaya.'))

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = seq.next_by_code('alter3d.shipment') or 'SHP/NEW'
            # Auto-populate tariff defaults on programmatic create if not explicitly passed
            if vals.get('courier_account_id') and vals.get('wilaya_id') and 'shipping_fee_dzd' not in vals:
                acc = self.env['alter3d.courier.account'].sudo().browse(vals['courier_account_id'])
                wilaya = self.env['alter3d.dz.wilaya'].sudo().browse(vals['wilaya_id'])
                commune = self.env['alter3d.dz.commune'].sudo().browse(vals['commune_id']) if vals.get('commune_id') else False
                dtype = vals.get('delivery_type') or 'home'
                prod_amt = float(vals.get('order_product_amount_dzd') or 0.0)
                q = acc._quote_tariff_for_destination(wilaya, delivery_type=dtype, commune=commune, cod_amount_dzd=prod_amt)
                vals['shipping_fee_dzd'] = q['shipping_fee_dzd']
                vals.setdefault('estimated_retour_fee_dzd', q['retour_fee_dzd'])
            is_cod = vals.get('is_cod', True)
            if is_cod and 'cod_expected_dzd' not in vals:
                vals['cod_expected_dzd'] = round(
                    float(vals.get('order_product_amount_dzd') or 0.0) + float(vals.get('shipping_fee_dzd') or 0.0),
                    2,
                )
            elif not is_cod:
                vals.setdefault('cod_expected_dzd', 0.0)
            if vals.get('commune_id') and vals.get('delivery_type') == 'stop_desk' and not vals.get('stop_desk_code'):
                commune = self.env['alter3d.dz.commune'].sudo().browse(vals['commune_id'])
                if commune.stop_desk_code:
                    vals['stop_desk_code'] = commune.stop_desk_code
        with self.env.cr.savepoint():
            return super().create(vals_list)

    @api.private
    def _assert_shipping_actor(self):
        self.ensure_one()
        user = self.env.user
        if not user or not user.active:
            raise AccessError(_('Active authenticated user required for shipping operations.'))
        if self.company_id.id not in user.company_ids.ids or self.company_id.id not in self.env.companies.ids:
            raise AccessError(_('User is not granted access to the shipment owning company.'))
        if not any(user.has_group(g) for g in SHIPMENT_ACTOR_GROUPS):
            raise AccessError(_('Your role is not authorized to book or manage courier shipments.'))

    @api.private
    def _assert_cod_finance_actor(self):
        self.ensure_one()
        if self.env.su or self.env.uid == SUPERUSER_ID:
            raise AccessError(_('COD reconciliation and fee adjustments require a named Operational Owner or Finance user.'))
        user = self.env.user
        if not user or not user.active:
            raise AccessError(_('Active user required for COD reconciliation.'))
        if self.company_id.id not in user.company_ids.ids or self.company_id.id not in self.env.companies.ids:
            raise AccessError(_('User is not granted access to the shipment owning company.'))
        if not any(user.has_group(g) for g in COD_FINANCE_GROUPS):
            raise AccessError(_('R-20 / P12-06: Only an Operational Owner or Finance user may reconcile COD or adjust fees.'))

    @api.private
    def _validate_ready_for_booking(self):
        """P12-05: Validate Home vs Stop-Desk address rules and linked job readiness before mutation (RC-5)."""
        self.ensure_one()
        rec = self.sudo()
        if not rec.wilaya_id:
            raise ValidationError(_('Destination Wilaya (01-58) is mandatory before booking.'))
        phone_digits = ''.join(ch for ch in (rec.recipient_phone or '') if ch.isdigit())
        if len(phone_digits) < 9:
            raise ValidationError(_('A valid Algerian recipient phone number is required before courier booking.'))
        quote = rec.courier_account_id._quote_tariff_for_destination(
            wilaya=rec.wilaya_id,
            delivery_type=rec.delivery_type,
            commune=rec.commune_id,
            cod_amount_dzd=rec.cod_expected_dzd,
        )
        if rec.delivery_type == 'home':
            if not (rec.street_address or '').strip():
                raise ValidationError(_('P12-05: Home Delivery requires a non-empty street address.'))
        elif rec.delivery_type == 'stop_desk':
            if not quote['stop_desk_supported'] or not rec.wilaya_id.has_stop_desk:
                raise ValidationError(_(
                    'P12-05: Stop-Desk pickup is not supported for Wilaya %s on this courier account.'
                ) % rec.wilaya_id.display_name)
            desk_code = (rec.stop_desk_code or (rec.commune_id.stop_desk_code if rec.commune_id else '') or '').strip()
            if not desk_code:
                raise ValidationError(_(
                    'P12-05: Stop-Desk delivery requires selecting a Stop-Desk commune or Stop-Desk center code.'
                ))
        if rec.print_job_id and rec.print_job_id.state not in ('ready', 'delivered'):
            raise ValidationError(_(
                'Linked 3D Print Job %s must pass QC and reach Ready state before courier dispatch.'
            ) % rec.print_job_id.name)

    @api.private
    def _record_simulated_remote_creation(self, idempotency_key, tracking_number):
        self.ensure_one()
        self._write_guarded(
            {
                'simulated_remote_booked_key': idempotency_key,
                'simulated_remote_tracking': tracking_number,
            },
            _token=_WORKFLOW_TOKEN,
        )

    @api.private
    def _attach_bordereau_pdf_once(self, pdf_bytes, tracking_number):
        """Store private SHA-256 bordereau PDF attachment without ever duplicating on retry."""
        self.ensure_one()
        if self.sudo().bordereau_attachment_id:
            return self.sudo().bordereau_attachment_id, self.sudo().bordereau_sha256
        sha = hashlib.sha256(pdf_bytes).hexdigest()
        att = self.env['ir.attachment'].sudo().create({
            'name': f'Bordereau_{tracking_number}.pdf',
            'type': 'binary',
            'datas': base64.b64encode(pdf_bytes).decode('ascii'),
            'mimetype': 'application/pdf',
            'res_model': self._name,
            'res_id': self.id,
            'company_id': self.company_id.id,
            'public': False,
        })
        return att, sha

    @api.private
    def _bordereau_write_vals(self, adapter_result, tracking_number):
        """Guarded write values for the label an adapter returned, plus its SHA-256 ('' when no PDF exists)."""
        self.ensure_one()
        pdf_bytes = adapter_result.get('bordereau_pdf_bytes') or b''
        if not pdf_bytes:
            return {'label_state': 'official_missing'}, ''
        att, sha = self._attach_bordereau_pdf_once(pdf_bytes, tracking_number)
        return {
            'bordereau_attachment_id': att.id,
            'bordereau_sha256': sha,
            'has_bordereau': True,
            'label_state': adapter_result.get('label_state') or 'none',
        }, sha

    def action_retry_official_bordereau(self):
        """SEC-M4: Re-fetch the official courier label after a CDN or network outage; never invents a label."""
        for rec in self:
            rec._assert_shipping_actor()
            if rec.label_state != 'official_missing' or not rec.tracking_number or not rec.idempotency_key:
                raise ValidationError(_('Aucun bordereau officiel à récupérer pour cette expédition.'))
            lookup = get_courier_adapter(rec.courier_account_id).lookup_existing_parcel(rec, rec.idempotency_key)
            if not lookup.get('found') or not lookup.get('bordereau_pdf_bytes'):
                raise UserError(_('Le bordereau officiel est toujours indisponible chez le transporteur. Réessayez plus tard.'))
            label_vals, sha = rec._bordereau_write_vals(lookup, rec.tracking_number)
            rec._write_guarded(label_vals, _token=_WORKFLOW_TOKEN)
            rec._append_shipment_event(
                f'DOC-{rec.idempotency_key}', 'document_ready', f'Bordereau PDF officiel récupéré ({sha[:12]})',
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='SHIPMENT_OFFICIAL_LABEL_RETRIED',
                summary=f'Shipment {rec.name} official label retrieved ({rec.tracking_number})',
                res_model=rec._name,
                res_id=rec.id,
                details={'shipment_ref': rec.name, 'tracking_number': rec.tracking_number},
            )
        return True

    @api.private
    def _append_shipment_event(self, event_key, event_type, status_label, wilaya_code='', undelivered_day=0, stop_reminders=False):
        self.ensure_one()
        Event = self.env['alter3d.shipment.event'].sudo()
        existing = Event.search([
            ('company_id', '=', self.company_id.id),
            ('event_key', '=', event_key),
        ], limit=1)
        if existing:
            return existing
        return Event._create_event_internal(
            {
                'company_id': self.company_id.id,
                'shipment_id': self.id,
                'event_key': event_key,
                'event_type': event_type,
                'status_label': sanitize_shipping_text(status_label),
                'wilaya_code': wilaya_code or (self.wilaya_id.code if self.wilaya_id else ''),
                'undelivered_day_count': int(undelivered_day or 0),
                'stop_reminders': bool(stop_reminders),
            },
            _token=_SHIPPING_EVENT_TOKEN,
        )

    def action_book_shipment(self):
        """P12-01..P12-07 & R-20: Idempotent booking with Auto-Lookup before create & safe hiccup state."""
        for rec in self:
            rec._assert_shipping_actor()
            self.env.cr.execute(
                'SELECT state, tracking_number, idempotency_key, booking_generation '
                'FROM alter3d_shipment WHERE id = %s FOR UPDATE',
                (rec.id,),
            )
            row = self.env.cr.fetchone()
            if not row:
                raise ValidationError(_('Shipment record no longer exists.'))
            cur_state, cur_trk, cur_idem, cur_gen = row[0], row[1], row[2], int(row[3] or 1)
            rec.invalidate_recordset(['state', 'tracking_number', 'idempotency_key', 'booking_generation', 'bordereau_attachment_id'])

            # Idempotent no-op if already booked
            if cur_state in ('booked', 'in_transit', 'at_stop_desk', 'delivered') and cur_trk:
                continue
            if cur_state in ('cancelled', 'returned'):
                raise ValidationError(_('Cancelled or Returned shipments cannot be re-booked on the same generation.'))

            rec._validate_ready_for_booking()
            if rec.delivery_type == 'stop_desk' and not rec.stop_desk_code and rec.commune_id and rec.commune_id.stop_desk_code:
                rec._write_guarded({'stop_desk_code': rec.commune_id.stop_desk_code}, _token=_WORKFLOW_TOKEN)

            idem_key = cur_idem or f'SHP-{rec.company_id.id}-{rec.id}-G{cur_gen}'
            adapter = get_courier_adapter(rec.courier_account_id)

            # R-20 Step 1: Always run Auto-Lookup FIRST to prevent duplicate bordereau after transient hiccup!
            try:
                lookup = adapter.lookup_existing_parcel(rec, idem_key)
            except TransientCourierHiccup as hiccup:
                rec._write_guarded(
                    {
                        'state': 'booking_unknown',
                        'idempotency_key': idem_key,
                        'last_error_redacted': sanitize_shipping_text(str(hiccup)),
                    },
                    _token=_WORKFLOW_TOKEN,
                )
                continue

            if lookup.get('found'):
                trk = lookup['tracking_number']
                label_vals, sha = rec._bordereau_write_vals(lookup, trk)
                rec._write_guarded(
                    {
                        'state': 'booked',
                        'idempotency_key': idem_key,
                        'tracking_number': trk,
                        'tracking_source': 'auto_lookup_recovery',
                        'courier_parcel_ref': lookup.get('courier_parcel_ref') or trk,
                        **label_vals,
                        'booked_by': self.env.user.id,
                        'booked_at': fields.Datetime.now(),
                        'cod_reconciliation_state': 'pending_collection' if rec.is_cod else 'not_applicable',
                        'last_error_redacted': False,
                    },
                    _token=_WORKFLOW_TOKEN,
                )
                rec._append_shipment_event(f'BOOKED-{idem_key}', 'booked', f'Recovered via R-20 Auto-Lookup ({trk})')
                if sha:
                    rec._append_shipment_event(f'DOC-{idem_key}', 'document_ready', f'Bordereau PDF verified ({sha[:12]})')
                self.env['alter3d.audit.log'].log_event(
                    company=rec.company_id,
                    event_code='SHIPMENT_RECOVERED_BY_LOOKUP',
                    summary=f'Shipment {rec.name} recovered via R-20 auto-lookup ({trk})',
                    res_model=rec._name,
                    res_id=rec.id,
                    details={'shipment_ref': rec.name, 'tracking_number': trk, 'idempotency_key': idem_key},
                )
                continue

            # Step 2: Create parcel on courier API
            try:
                booked = adapter.create_parcel(rec, idem_key)
            except TransientCourierHiccup as hiccup:
                rec._write_guarded(
                    {
                        'state': 'booking_unknown',
                        'idempotency_key': idem_key,
                        'last_error_redacted': sanitize_shipping_text(str(hiccup)),
                    },
                    _token=_WORKFLOW_TOKEN,
                )
                self.env['alter3d.audit.log'].log_event(
                    company=rec.company_id,
                    event_code='SHIPMENT_BOOKING_UNKNOWN',
                    summary=f'Shipment {rec.name} entered R-20 Booking Unknown after transient hiccup',
                    res_model=rec._name,
                    res_id=rec.id,
                    details={'shipment_ref': rec.name, 'idempotency_key': idem_key},
                )
                continue

            trk = booked['tracking_number']
            label_vals, sha = rec._bordereau_write_vals(booked, trk)
            rec._write_guarded(
                {
                    'state': 'booked',
                    'idempotency_key': idem_key,
                    'tracking_number': trk,
                    'tracking_source': 'api',
                    'courier_parcel_ref': booked.get('courier_parcel_ref') or trk,
                    **label_vals,
                    'booked_by': self.env.user.id,
                    'booked_at': fields.Datetime.now(),
                    'cod_reconciliation_state': 'pending_collection' if rec.is_cod else 'not_applicable',
                    'last_error_redacted': False,
                },
                _token=_WORKFLOW_TOKEN,
            )
            rec._append_shipment_event(f'BOOKED-{idem_key}', 'booked', booked.get('raw_status') or f'Booked ({trk})')
            if sha:
                rec._append_shipment_event(f'DOC-{idem_key}', 'document_ready', f'Bordereau PDF attached ({sha[:12]})')
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='SHIPMENT_BOOKED',
                summary=f'Shipment {rec.name} booked on {rec.courier_code} ({trk})',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'shipment_ref': rec.name,
                    'courier_code': rec.courier_code,
                    'delivery_type': rec.delivery_type,
                    'wilaya': rec.wilaya_id.code,
                    'tracking_number': trk,
                    'idempotency_key': idem_key,
                },
            )
        return True

    def action_retry_booking(self):
        """R-20: 1-Click Retry running Auto-Lookup FIRST so transient timeouts never duplicate bordereaux."""
        for rec in self:
            rec._assert_shipping_actor()
            if rec.courier_account_id.transport_mode == 'simulation' and rec.simulation_fault_mode in (
                'timeout_after_remote_create',
                'transient_503_before_create',
            ):
                rec._write_guarded({'simulation_fault_mode': 'none'}, _token=_WORKFLOW_TOKEN)
        return self.action_book_shipment()

    def action_open_manual_tracking_wizard(self):
        self.ensure_one()
        self._assert_shipping_actor()
        return {
            'name': _('R-20 Manual Tracking Entry'),
            'type': 'ir.actions.act_window',
            'res_model': 'alter3d.shipment.manual.tracking.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_shipment_id': self.id},
        }

    def action_set_manual_tracking(self, tracking_number, reason=False):
        """R-20: 1-click manual tracking override when portal booking was used during outage."""
        for rec in self:
            rec._assert_shipping_actor()
            if rec.state not in ('draft', 'booking_unknown'):
                raise ValidationError(_('Manual tracking entry is only allowed on Draft or Booking Unknown shipments.'))
            rec._validate_ready_for_booking()
            trk = (tracking_number or '').strip().upper()
            if len(trk) < 4:
                raise ValidationError(_('Manual tracking code must be at least 4 characters.'))
            idem_key = rec.idempotency_key or f'SHP-{rec.company_id.id}-{rec.id}-G{rec.booking_generation or 1}'
            rec._write_guarded(
                {
                    'state': 'booked',
                    'idempotency_key': idem_key,
                    'tracking_number': trk,
                    'tracking_source': 'manual',
                    'manual_tracking_reason': sanitize_shipping_text(reason or 'Manual R-20 portal tracking entry'),
                    'booked_by': self.env.user.id,
                    'booked_at': fields.Datetime.now(),
                    'cod_reconciliation_state': 'pending_collection' if rec.is_cod else 'not_applicable',
                    'last_error_redacted': False,
                },
                _token=_WORKFLOW_TOKEN,
            )
            rec._append_shipment_event(f'MANUAL-{idem_key}-{trk}', 'booked', f'Manual R-20 tracking recorded ({trk})')
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='SHIPMENT_MANUAL_TRACKING_SET',
                summary=f'Manual tracking {trk} set on {rec.name}',
                res_model=rec._name,
                res_id=rec.id,
                details={'shipment_ref': rec.name, 'tracking_number': trk},
            )
        return True

    def action_set_simulated_tracking_stage(self, stage):
        """Controlled simulation-only stage selector for offline tracking walkthroughs."""
        for rec in self:
            rec._assert_shipping_actor()
            if rec.courier_account_id.transport_mode != 'simulation':
                raise ValidationError(_('Simulated tracking stages are available only in Dry-Run / Simulation mode.'))
            rec._write_guarded({'simulation_next_tracking_stage': stage}, _token=_WORKFLOW_TOKEN)
        return True

    def action_sync_tracking(self):
        """P12-07 & Master §33: Poll courier checkpoints and stop reminders on terminal states."""
        for rec in self:
            rec._assert_shipping_actor()
            if rec.state not in ('booked', 'in_transit', 'at_stop_desk') or not rec.tracking_number:
                raise ValidationError(_('Only active Booked / In-Transit shipments with a tracking code can sync tracking.'))
            adapter = get_courier_adapter(rec.courier_account_id)
            checkpoints = adapter.fetch_tracking_events(rec)
            max_rem_days = int(rec.courier_account_id.undelivered_reminder_max_days or 3)
            for cp in checkpoints:
                ev_type = cp['event_type']
                undeliv_days = rec.undelivered_days_logged
                stop_rem = rec.stop_undelivered_reminders
                updates = {}
                if ev_type == 'undelivered_attempt':
                    undeliv_days += 1
                    updates['undelivered_days_logged'] = undeliv_days
                    if undeliv_days >= max_rem_days:
                        stop_rem = True
                        updates['stop_undelivered_reminders'] = True
                elif ev_type == 'in_transit':
                    updates['state'] = 'in_transit'
                elif ev_type == 'at_stop_desk':
                    updates['state'] = 'at_stop_desk'
                elif ev_type == 'delivered':
                    stop_rem = True
                    updates.update({
                        'state': 'delivered',
                        'delivered_at': fields.Datetime.now(),
                        'stop_undelivered_reminders': True,
                    })
                    if 'cod_collected_dzd' in cp and rec.is_cod and rec.cod_reconciliation_state == 'pending_collection':
                        cp_cod = round(float(cp.get('cod_collected_dzd') or 0.0), 2)
                        cur = rec.currency_id or self.env.company.currency_id
                        if cur.compare_amounts(cp_cod, 0.0) > 0:
                            updates['cod_collected_dzd'] = cp_cod
                elif ev_type == 'returned':
                    stop_rem = True
                    updates.update({
                        'state': 'returned',
                        'returned_at': fields.Datetime.now(),
                        'stop_undelivered_reminders': True,
                    })
                rec._append_shipment_event(
                    event_key=cp['event_key'],
                    event_type=ev_type,
                    status_label=cp['status_label'],
                    wilaya_code=cp.get('wilaya_code') or '',
                    undelivered_day=undeliv_days if ev_type == 'undelivered_attempt' else 0,
                    stop_reminders=stop_rem,
                )
                if updates:
                    rec._write_guarded(updates, _token=_WORKFLOW_TOKEN)
                if ev_type == 'delivered' and rec.sale_order_id and rec.is_cod:
                    if 'cod_collected_dzd' in cp:
                        cp_cod = round(float(cp.get('cod_collected_dzd') or 0.0), 2)
                        rec._sync_cod_payment_to_sale_order(cp_cod, verify_devis_payment=False)
                    rec._notify_linked_cod_bon_livraison()
        return True

    @api.private
    def _notify_linked_cod_bon_livraison(self):
        """Mark linked cod_authorized Bons de Livraison paid only once the courier cash is delivered AND reconciled."""
        if 'alter3d.bon.livraison' not in self.env:
            return
        BonLivraison = self.env['alter3d.bon.livraison'].sudo()
        if 'payment_gate_state' not in BonLivraison._fields:
            return
        for rec in self:
            rec_sudo = rec.sudo()
            if not rec_sudo.is_cod or rec_sudo.state != 'delivered' or not rec_sudo.sale_order_id:
                continue
            if rec_sudo.cod_reconciliation_state != 'reconciled':
                continue
            bls = BonLivraison.search([
                ('company_id', '=', rec_sudo.company_id.id),
                ('sale_order_id', '=', rec_sudo.sale_order_id.id),
                ('payment_gate_state', '=', 'cod_authorized'),
            ])
            if bls and hasattr(bls, '_mark_cod_remitted_paid'):
                bls._mark_cod_remitted_paid()

    @api.private
    def _sync_cod_payment_to_sale_order(self, collected_dzd, verify_devis_payment=False):
        """Compare courier COD collected against Devis remaining balance, link courier_cod payment, and flag mismatches."""
        SalePayment = self.env['alter3d.sale.payment']
        for rec in self:
            if isinstance(rec.id, int):
                self.env.cr.execute('SELECT id FROM alter3d_shipment WHERE id = %s FOR UPDATE', [rec.id])
                rec.invalidate_recordset([
                    'cod_sale_payment_id',
                    'cod_amount_match_state',
                    'cod_reconciliation_state',
                    'cod_variance_dzd',
                ])
            rec_sudo = rec.sudo()
            order = rec_sudo.sale_order_id
            if not order or order.state == 'cancel':
                continue

            cur = rec_sudo.currency_id or order.currency_id or self.env.company.currency_id
            collected = cur.round(float(collected_dzd or 0.0))
            ship_fee = cur.round(float(rec_sudo.shipping_fee_dzd or 0.0))
            expected_cod = cur.round(float(rec_sudo.cod_expected_dzd or 0.0))
            product_portion = cur.round(collected - ship_fee)
            balance_due = cur.round(float(order.sudo().alter3d_balance_due or 0.0))
            variance_dzd = cur.round(collected - expected_cod)

            existing_pay = rec_sudo.cod_sale_payment_id
            if not existing_pay or existing_pay.state in _DEAD_PAYMENT_STATES:
                existing_pay = SalePayment.sudo().search([
                    ('shipment_id', '=', rec_sudo.id),
                    ('order_id', '=', order.id),
                    ('state', 'not in', _DEAD_PAYMENT_STATES),
                ], order='id desc', limit=1)

            if existing_pay and existing_pay.state not in _DEAD_PAYMENT_STATES:
                already_accounted = cur.round(float(existing_pay.amount or 0.0))
                expected_product_due = cur.round(
                    balance_due + (already_accounted if existing_pay.state == 'verified' else 0.0)
                )
                is_exact = (
                    cur.compare_amounts(collected, expected_cod) == 0
                    and cur.compare_amounts(product_portion, expected_product_due) == 0
                )
                match_state = 'exact_match' if is_exact else 'mismatch'
                # Immutable verified/rejected payments must NEVER be mutated directly
                if existing_pay.state == 'draft':
                    pay_upd = {
                        'courier_expected_dzd': expected_cod,
                        'courier_collected_dzd': collected,
                    }
                    if cur.compare_amounts(product_portion, 0.0) > 0:
                        pay_upd['amount'] = product_portion
                    existing_pay.sudo().write(pay_upd)
                    if (
                        verify_devis_payment
                        and is_exact
                        and not self.env.su
                        and self.env.user.has_group('alter3d_security.group_alter3d_owner')
                    ):
                        existing_pay.with_env(self.env).action_owner_verify()
                upd = {
                    'cod_sale_payment_id': existing_pay.id,
                    'cod_amount_match_state': match_state,
                }
                if not is_exact:
                    upd['cod_reconciliation_state'] = 'mismatch_hold'
                    upd['cod_variance_dzd'] = (
                        variance_dzd
                        if not cur.is_zero(variance_dzd)
                        else cur.round(product_portion - expected_product_due)
                    )
                rec._write_guarded(upd, _token=_WORKFLOW_TOKEN)
                continue

            if cur.compare_amounts(balance_due, 0.0) <= 0:
                is_shipping_match = cur.compare_amounts(collected, expected_cod) == 0
                match_state = 'paid_upfront' if is_shipping_match else 'mismatch'
                upd = {'cod_amount_match_state': match_state}
                if not is_shipping_match:
                    upd['cod_reconciliation_state'] = 'mismatch_hold'
                    upd['cod_variance_dzd'] = variance_dzd
                rec._write_guarded(upd, _token=_WORKFLOW_TOKEN)
                continue

            if cur.compare_amounts(product_portion, 0.0) <= 0:
                rec._write_guarded({
                    'cod_amount_match_state': 'mismatch',
                    'cod_reconciliation_state': 'mismatch_hold',
                    'cod_variance_dzd': (
                        variance_dzd
                        if not cur.is_zero(variance_dzd)
                        else cur.round(product_portion - balance_due)
                    ),
                }, _token=_WORKFLOW_TOKEN)
                continue

            is_exact = (
                cur.compare_amounts(collected, expected_cod) == 0
                and cur.compare_amounts(product_portion, balance_due) == 0
            )
            pay = SalePayment.sudo().create({
                'order_id': order.id,
                'shipment_id': rec_sudo.id,
                'kind': 'balance',
                'method': 'courier_cod',
                'amount': product_portion,
                'reference': rec_sudo.tracking_number or rec_sudo.cod_payout_ref or rec_sudo.name,
                'date': fields.Date.context_today(rec),
                'notes': f'Courier COD sync from {rec_sudo.name} (Collected {collected:.2f} DA - Shipping {ship_fee:.2f} DA)',
                'courier_expected_dzd': expected_cod,
                'courier_collected_dzd': collected,
            })
            if (
                verify_devis_payment
                and is_exact
                and not self.env.su
                and self.env.user.has_group('alter3d_security.group_alter3d_owner')
            ):
                pay.with_env(self.env).action_owner_verify()

            upd = {
                'cod_sale_payment_id': pay.id,
                'cod_amount_match_state': 'exact_match' if is_exact else 'mismatch',
            }
            if not is_exact:
                upd['cod_reconciliation_state'] = 'mismatch_hold'
                upd['cod_variance_dzd'] = (
                    variance_dzd
                    if not cur.is_zero(variance_dzd)
                    else cur.round(product_portion - balance_due)
                )
            rec._write_guarded(upd, _token=_WORKFLOW_TOKEN)

    def action_open_cod_reconcile_wizard(self):
        self.ensure_one()
        self._assert_cod_finance_actor()
        return {
            'name': _('P12-06 / R-20 COD Reconciliation & Fee Adjustment'),
            'type': 'ir.actions.act_window',
            'res_model': 'alter3d.cod.reconcile.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_shipment_id': self.id,
                'default_collected_dzd': self.cod_expected_dzd,
                'default_courier_fee_dzd': self.shipping_fee_dzd,
                'default_cod_fee_dzd': self.estimated_cod_fee_dzd,
                'default_retour_fee_dzd': self.estimated_retour_fee_dzd if self.state == 'returned' else 0.0,
            },
        }

    def action_record_cod_remittance(
        self,
        collected_dzd,
        courier_fee_dzd=0.0,
        cod_fee_dzd=0.0,
        retour_fee_dzd=0.0,
        payout_ref=False,
        verify_devis_payment=False,
    ):
        """P12-06: Record courier COD statement; auto-hold on mismatch until Owner/Finance 1-click adjustment."""
        for rec in self:
            rec._assert_cod_finance_actor()
            if not rec.is_cod:
                raise ValidationError(_('Prepaid shipments do not carry a COD balance to reconcile.'))
            if rec.state in ('draft', 'booking_unknown', 'cancelled'):
                raise ValidationError(_('Cannot reconcile COD on an unbooked or cancelled shipment.'))
            cur = rec.currency_id or self.env.company.currency_id
            collected = cur.round(float(collected_dzd or 0.0))
            c_fee = cur.round(float(courier_fee_dzd or 0.0))
            k_fee = cur.round(float(cod_fee_dzd or 0.0))
            r_fee = cur.round(float(retour_fee_dzd or 0.0))
            if collected < 0 or c_fee < 0 or k_fee < 0 or r_fee < 0:
                raise ValidationError(_('COD remittance and fee deductions cannot be negative.'))

            expected = cur.round(float(rec.cod_expected_dzd or 0.0))
            variance = cur.round(collected - expected)
            net_rec = cur.round(collected - c_fee - k_fee - r_fee)
            cod_state = 'reconciled' if cur.is_zero(variance) else 'mismatch_hold'

            rec._write_guarded(
                {
                    'cod_payout_ref': sanitize_shipping_text(payout_ref or f'COD-{rec.name}'),
                    'cod_collected_dzd': collected,
                    'courier_fee_deducted_dzd': c_fee,
                    'cod_fee_deducted_dzd': k_fee,
                    'retour_fee_applied_dzd': r_fee,
                    'cod_net_received_dzd': net_rec,
                    'cod_variance_dzd': variance,
                    'cod_reconciliation_state': cod_state,
                },
                _token=_WORKFLOW_TOKEN,
            )
            if rec.sale_order_id:
                rec._sync_cod_payment_to_sale_order(collected, verify_devis_payment=verify_devis_payment)
                if rec.state == 'delivered' and cod_state == 'reconciled':
                    rec._notify_linked_cod_bon_livraison()
            rec._append_shipment_event(
                event_key=f'COD-REM-{rec.id}-{cod_state}-{collected:.2f}',
                event_type='cod_reconciled',
                status_label=f'COD statement recorded ({cod_state})',
            )
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='SHIPMENT_COD_RECORDED',
                summary=f'COD remittance recorded on {rec.name} ({cod_state})',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'shipment_ref': rec.name,
                    'expected_dzd': expected,
                    'collected_dzd': collected,
                    'variance_dzd': variance,
                    'net_received_dzd': net_rec,
                    'cod_state': cod_state,
                },
            )
        return True

    def action_adjust_cod_or_retour_fee(
        self,
        adjustment_note=False,
        adjusted_cod_fee_dzd=None,
        retour_fee_dzd=None,
        post_settlement_entry=False,
    ):
        """R-20 & P12-06: Owner/Finance 1-click COD mismatch or retour fee adjustment."""
        for rec in self:
            rec._assert_cod_finance_actor()
            if rec.cod_reconciliation_state not in ('mismatch_hold', 'pending_collection') and rec.state != 'returned':
                raise ValidationError(_('Shipment %s does not have an open COD mismatch or retour fee to adjust.') % rec.name)

            new_cod_fee = (
                round(float(adjusted_cod_fee_dzd), 2)
                if adjusted_cod_fee_dzd is not None
                else float(rec.cod_fee_deducted_dzd or rec.estimated_cod_fee_dzd or 0.0)
            )
            new_retour = (
                round(float(retour_fee_dzd), 2)
                if retour_fee_dzd is not None
                else (
                    float(rec.retour_fee_applied_dzd or rec.estimated_retour_fee_dzd or 0.0)
                    if rec.state == 'returned'
                    else float(rec.retour_fee_applied_dzd or 0.0)
                )
            )
            if new_cod_fee < 0 or new_retour < 0:
                raise ValidationError(_('Adjusted COD or retour fees cannot be negative.'))

            collected = float(rec.cod_collected_dzd or 0.0)
            c_fee = float(rec.courier_fee_deducted_dzd or 0.0)
            net_rec = round(collected - c_fee - new_cod_fee - new_retour, 2)
            target_state = 'retour_settled' if rec.state == 'returned' else 'reconciled'

            move_id = rec.cod_settlement_move_id.id
            if post_settlement_entry and not move_id and abs(new_retour + new_cod_fee) > 0.005:
                journal = rec.company_id._alter3d_custody_journal('bank')
                exp_acc = rec.company_id._alter3d_chart_ref('l10n_dz_600')
                fee_total = round(new_retour + new_cod_fee, 2)
                if journal and journal.default_account_id and exp_acc:
                    move = self.env['account.move'].with_company(rec.company_id).sudo().create({
                        'move_type': 'entry',
                        'journal_id': journal.id,
                        'date': fields.Date.context_today(rec),
                        'ref': f'COD-ADJ / {rec.name}',
                        'line_ids': [
                            Command.create({
                                'name': f'Courier COD/Retour Fee {rec.name}',
                                'account_id': exp_acc.id,
                                'debit': fee_total,
                                'credit': 0.0,
                            }),
                            Command.create({
                                'name': f'Courier COD/Retour Fee {rec.name}',
                                'account_id': journal.default_account_id.id,
                                'debit': 0.0,
                                'credit': fee_total,
                            }),
                        ],
                    })
                    move.action_post()
                    move_id = move.id

            note = sanitize_shipping_text(adjustment_note or 'R-20 1-click Owner/Finance fee adjustment')
            rec._write_guarded(
                {
                    'cod_fee_deducted_dzd': new_cod_fee,
                    'retour_fee_applied_dzd': new_retour,
                    'cod_net_received_dzd': net_rec,
                    'cod_reconciliation_state': target_state,
                    'cod_adjustment_note': note,
                    'cod_adjusted_by': self.env.user.id,
                    'cod_adjusted_at': fields.Datetime.now(),
                    'cod_settlement_move_id': move_id,
                },
                _token=_WORKFLOW_TOKEN,
            )
            if rec.sale_order_id and rec.state == 'delivered' and target_state == 'reconciled':
                rec._notify_linked_cod_bon_livraison()
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='SHIPMENT_COD_FEE_ADJUSTED',
                summary=f'1-click COD/Retour fee adjusted on {rec.name} ({target_state})',
                res_model=rec._name,
                res_id=rec.id,
                details={
                    'shipment_ref': rec.name,
                    'cod_fee_dzd': new_cod_fee,
                    'retour_fee_dzd': new_retour,
                    'net_received_dzd': net_rec,
                    'cod_state': target_state,
                },
            )
        return True

    def action_cancel_shipment(self):
        for rec in self:
            rec._assert_shipping_actor()
            if rec.state in ('in_transit', 'at_stop_desk', 'delivered', 'returned'):
                raise ValidationError(_('In-transit, Delivered, or Returned shipments cannot be cancelled.'))
            rec._write_guarded(
                {
                    'state': 'cancelled',
                    'stop_undelivered_reminders': True,
                    'cod_reconciliation_state': 'not_applicable',
                },
                _token=_WORKFLOW_TOKEN,
            )
        return True


class Alter3dShipmentEvent(models.Model):
    """P12-07 append-only immutable tracking & bordereau event ledger."""

    _name = 'alter3d.shipment.event'
    _description = 'ALTER3D Immutable Shipment Tracking Event'
    _inherit = ['alter3d.company.validator.mixin']
    _check_company_auto = True
    _order = 'occurred_at desc, id desc'

    company_id = fields.Many2one('res.company', required=True, readonly=True, index=True, ondelete='restrict')
    shipment_id = fields.Many2one('alter3d.shipment', required=True, readonly=True, index=True, ondelete='restrict')
    event_key = fields.Char(string='Idempotent Event Key', required=True, readonly=True, index=True)
    event_type = fields.Selection(
        selection=[
            ('booked', 'Parcel Booked'),
            ('document_ready', 'Bordereau PDF Ready'),
            ('picked_up', 'Picked Up'),
            ('in_transit', 'In Transit'),
            ('at_stop_desk', 'Arrived at Stop-Desk'),
            ('undelivered_attempt', 'Undelivered Attempt'),
            ('delivered', 'Delivered'),
            ('returned', 'Returned (Retour)'),
            ('cancelled', 'Cancelled'),
            ('cod_reconciled', 'COD Reconciled'),
        ],
        string='Event Type',
        required=True,
        readonly=True,
    )
    status_label = fields.Char(string='Status Summary', required=True, readonly=True)
    wilaya_code = fields.Char(string='Wilaya', size=2, readonly=True)
    undelivered_day_count = fields.Integer(string='Undelivered Day #', default=0, readonly=True)
    stop_reminders = fields.Boolean(string='Reminders Stopped', default=False, readonly=True)
    occurred_at = fields.Datetime(string='Occurred At', required=True, default=fields.Datetime.now, readonly=True)

    _company_event_key_uniq = models.Constraint(
        'unique(company_id, event_key)',
        'Shipment event key must be unique per company.',
    )

    @api.model
    @api.private
    def _create_event_internal(self, vals, _token=None):
        if _token is not _SHIPPING_EVENT_TOKEN:
            raise AccessError(_('Direct creation of shipment tracking events is forbidden.'))
        return super(Alter3dShipmentEvent, self.sudo()).create([vals])[0]

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(_('Shipment tracking events can only be recorded by courier booking/sync actions.'))

    def write(self, vals):
        raise AccessError(_('Shipment tracking events are strictly append-only and cannot be modified.'))

    def unlink(self):
        raise AccessError(_('Shipment tracking events are strictly append-only and cannot be deleted.'))


class Alter3dShipmentManualTrackingWizard(models.TransientModel):
    """R-20 1-click manual tracking override wizard."""

    _name = 'alter3d.shipment.manual.tracking.wizard'
    _description = 'ALTER3D Manual Tracking Entry Wizard (R-20)'

    shipment_id = fields.Many2one('alter3d.shipment', string='Shipment', required=True, readonly=True)
    tracking_number = fields.Char(string='Courier Tracking Number', required=True)
    reason = fields.Char(string='Note', default='Portal booking during internet hiccup (R-20)')

    def action_apply_manual_tracking(self):
        self.ensure_one()
        self.shipment_id.action_set_manual_tracking(self.tracking_number, reason=self.reason)
        return {'type': 'ir.actions.act_window_close'}


class Alter3dCodReconcileWizard(models.TransientModel):
    """P12-06 & R-20 COD statement entry and 1-click fee/retour adjustment wizard."""

    _name = 'alter3d.cod.reconcile.wizard'
    _description = 'ALTER3D COD Reconciliation & Fee Adjustment Wizard'

    shipment_id = fields.Many2one('alter3d.shipment', string='Shipment', required=True, readonly=True)
    currency_id = fields.Many2one(related='shipment_id.currency_id', readonly=True)
    payout_ref = fields.Char(string='Courier Payout Ref')
    collected_dzd = fields.Monetary(string='COD Collected (DA)', currency_field='currency_id', required=True)
    courier_fee_dzd = fields.Monetary(string='Shipping Fee Deducted (DA)', currency_field='currency_id', default=0.0)
    cod_fee_dzd = fields.Monetary(string='COD Fee Deducted (DA)', currency_field='currency_id', default=0.0)
    retour_fee_dzd = fields.Monetary(string='Retour Fee (DA)', currency_field='currency_id', default=0.0)
    verify_devis_payment = fields.Boolean(string='Verify Matching Devis Payment Now (Owner)', default=True)
    approve_fee_adjustment = fields.Boolean(string='1-Click Approve Fee / Mismatch Adjustment (R-20)', default=False)
    adjustment_note = fields.Char(string='Adjustment Note')

    def action_confirm_cod(self):
        self.ensure_one()
        self.shipment_id.action_record_cod_remittance(
            collected_dzd=self.collected_dzd,
            courier_fee_dzd=self.courier_fee_dzd,
            cod_fee_dzd=self.cod_fee_dzd,
            retour_fee_dzd=self.retour_fee_dzd,
            payout_ref=self.payout_ref,
            verify_devis_payment=self.verify_devis_payment,
        )
        if self.approve_fee_adjustment and self.shipment_id.cod_reconciliation_state == 'mismatch_hold':
            self.shipment_id.action_adjust_cod_or_retour_fee(
                adjustment_note=self.adjustment_note or 'Approved via COD wizard (R-20)',
                adjusted_cod_fee_dzd=self.cod_fee_dzd,
                retour_fee_dzd=self.retour_fee_dzd,
            )
        return {'type': 'ir.actions.act_window_close'}


class SaleOrderShipping(models.Model):
    """Master §32 & §32.2: Link courier selection & shipments onto sale.order without distorting product margin."""

    _inherit = 'sale.order'

    alter3d_preferred_courier = fields.Selection(
        selection=COURIER_CODE_SELECTION,
        string='Preferred Courier',
        default='yalidine',
        tracking=True,
    )
    alter3d_delivery_type = fields.Selection(
        selection=[
            ('home', 'Home Delivery (À Domicile)'),
            ('stop_desk', 'Stop-Desk Pickup (Bureau)'),
        ],
        string='Delivery Mode',
        default='home',
        tracking=True,
    )
    alter3d_wilaya_id = fields.Many2one('alter3d.dz.wilaya', string='Destination Wilaya (01-58)')
    alter3d_commune_id = fields.Many2one(
        'alter3d.dz.commune',
        string='Destination Commune',
        domain="[('wilaya_id', '=', alter3d_wilaya_id)]",
    )
    alter3d_shipping_fee_dzd = fields.Monetary(
        string='Customer Shipping Fee (DA)',
        currency_field='currency_id',
        default=0.0,
        help='Master §32.2: Customer-paid shipping fee kept distinct from product margin.',
    )
    alter3d_customer_total_with_shipping = fields.Monetary(
        string='Order + Shipping Total (DA)',
        currency_field='currency_id',
        compute='_compute_customer_total_with_shipping',
    )
    alter3d_shipment_ids = fields.One2many('alter3d.shipment', 'sale_order_id', string='Courier Shipments')
    alter3d_shipment_count = fields.Integer(string='Shipments', compute='_compute_alter3d_shipment_count')

    @api.depends('amount_total', 'alter3d_shipping_fee_dzd')
    def _compute_customer_total_with_shipping(self):
        for order in self:
            order.alter3d_customer_total_with_shipping = round(
                float(order.amount_total or 0.0) + float(order.alter3d_shipping_fee_dzd or 0.0),
                2,
            )

    @api.depends('alter3d_shipment_ids')
    def _compute_alter3d_shipment_count(self):
        for order in self:
            order.alter3d_shipment_count = len(order.sudo().alter3d_shipment_ids)

    def action_view_alter3d_shipments(self):
        self.ensure_one()
        return {
            'name': _('Courier Shipments'),
            'type': 'ir.actions.act_window',
            'res_model': 'alter3d.shipment',
            'view_mode': 'list,form',
            'domain': [('sale_order_id', '=', self.id)],
            'context': {'default_sale_order_id': self.id, 'default_company_id': self.company_id.id},
        }

    def action_create_alter3d_shipment(self):
        """1-click creation of a Draft shipment from a confirmed Sales Order."""
        self.ensure_one()
        if self.state != 'sale':
            raise ValidationError(_('Confirm the Sales Order before creating a courier shipment.'))
        if not self.alter3d_wilaya_id:
            raise ValidationError(_('Select a Destination Wilaya (01-58) on the Sales Order before creating a shipment.'))
        if not self.env.context.get('alter3d_allow_additional_shipment'):
            existing_active = self.alter3d_shipment_ids.filtered(
                lambda s: s.state not in ('cancelled', 'returned')
            )[:1]
            if existing_active:
                return {
                    'name': _('Courier Shipment'),
                    'type': 'ir.actions.act_window',
                    'res_model': 'alter3d.shipment',
                    'res_id': existing_active.id,
                    'view_mode': 'form',
                }
        Account = self.env['alter3d.courier.account']
        account = Account.search([
            ('company_id', '=', self.company_id.id),
            ('courier_code', '=', self.alter3d_preferred_courier or 'yalidine'),
            ('active', '=', True),
        ], order='is_default desc, id asc', limit=1)
        if not account:
            raise ValidationError(_('Configure an active Courier Account for %s first.') % self.company_id.name)
        cur = self.currency_id or self.company_id.currency_id
        balance_due = cur.round(float(self.alter3d_balance_due or 0.0))
        shipment = self.env['alter3d.shipment'].with_company(self.company_id.id).create({
            'company_id': self.company_id.id,
            'courier_account_id': account.id,
            'sale_order_id': self.id,
            'partner_id': self.partner_id.id,
            'recipient_name': self.partner_id.name,
            'recipient_phone': self.partner_id.phone or '0550000000',
            'delivery_type': self.alter3d_delivery_type or 'home',
            'wilaya_id': self.alter3d_wilaya_id.id,
            'commune_id': self.alter3d_commune_id.id or False,
            'street_address': self.partner_id.street or '',
            'order_product_amount_dzd': balance_due,
            'is_cod': bool(cur.compare_amounts(balance_due, 0.0) > 0),
        })
        return {
            'name': _('Courier Shipment'),
            'type': 'ir.actions.act_window',
            'res_model': 'alter3d.shipment',
            'res_id': shipment.id,
            'view_mode': 'form',
        }


class Alter3dSalePaymentShipping(models.Model):
    """Link courier COD payments back to the originating courier shipment."""

    _inherit = 'alter3d.sale.payment'

    shipment_id = fields.Many2one(
        'alter3d.shipment',
        string='Courier Shipment',
        index=True,
        copy=False,
        ondelete='set null',
        check_company=True,
    )

    def action_owner_verify(self):
        """SEC3-L4 / COD-DEVIS-01: Refuse Bank verification of courier_cod drafts until remittance is reconciled."""
        for pay in self:
            if pay.method == 'courier_cod':
                shp = pay.sudo().shipment_id
                if not shp or shp.cod_reconciliation_state != 'reconciled':
                    raise ValidationError(_(
                        'COD-DEVIS-01: Courier COD payment %s cannot be verified into Bank custody until '
                        'the courier remittance statement is reconciled on shipment %s.'
                    ) % (pay.name, shp.name if shp else '-'))
        return super().action_owner_verify()

    def _auto_init(self):
        res = super()._auto_init()
        self.env.cr.execute('DROP INDEX IF EXISTS alter3d_sale_payment_shipment_active_uniq')
        self.env.cr.execute(
            """
            CREATE UNIQUE INDEX alter3d_sale_payment_shipment_active_uniq
            ON alter3d_sale_payment (shipment_id)
            WHERE shipment_id IS NOT NULL AND state NOT IN ('rejected', 'cancelled')
            """
        )
        return res
