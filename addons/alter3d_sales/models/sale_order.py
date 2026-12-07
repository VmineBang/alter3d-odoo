import hashlib
import json

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from odoo.addons.alter3d_finance.models.timbre import compute_timbre
from odoo.addons.alter3d_inventory.models.cost_guard import _PROCUREMENT_INTERNAL_TOKEN
from odoo.addons.alter3d_security.models.alter3d_security_settings import _WORKFLOW_TOKEN

_UNLINK_REFUSED_MSG = (
    'Suppression refusée : ce dossier a déjà engagé du stock, un paiement ou une écriture. '
    'Utilisez Annuler ou Archiver.'
)

COST_GROUPS = (
    'alter3d_security.group_alter3d_owner,'
    'alter3d_security.group_alter3d_manager,'
    'alter3d_security.group_alter3d_finance'
)
_PROTECTED_ORDER_FIELDS = frozenset({
    'alter3d_work_started',
    'alter3d_credit_released_by',
    'alter3d_credit_released_at',
})

ORDER_CHANNELS = [
    ('counter', 'Counter / Walk-in'),
    ('whatsapp', 'WhatsApp'),
    ('phone', 'Phone'),
    ('instagram', 'Instagram'),
    ('facebook', 'Facebook'),
    ('tiktok', 'TikTok'),
    ('website', 'Website'),
    ('b2b', 'B2B Contact'),
    ('other', 'Other'),
]


class SaleOrder(models.Model):
    """R-13 / R-14 / R-22: quote history, cancel tags, payment gates, credit and document mode."""

    _inherit = 'sale.order'

    alter3d_doc_mode = fields.Selection(
        selection=[
            ('bon_simplifie', 'Bon Simplifié / Privé'),
            ('facture_officielle', 'Facture Officielle'),
        ],
        string='Document Mode',
        default=lambda self: self.env['account.move']._alter3d_default_doc_mode(),
        tracking=True,
        help='R-22: 1-click toggle printed on the A4/A6 documents.',
    )
    alter3d_quote_stage = fields.Selection(
        selection=[
            ('devis', 'Devis'),
            ('proforma', 'Facture Proforma'),
        ],
        string='Type de Proposition',
        default='devis',
        required=True,
        tracking=True,
    )
    alter3d_payment_status_badge = fields.Selection(
        selection=[
            ('unpaid', 'Non payé'),
            ('partial', 'Partiellement réglé'),
            ('paid', 'Payé'),
        ],
        string='Statut Règlement',
        compute='_compute_alter3d_payment_status_badge',
        store=True,
    )
    alter3d_bl_ids = fields.One2many(
        'alter3d.bon.livraison',
        'sale_order_id',
        string='Bons de Livraison',
        copy=False,
    )
    alter3d_bl_count = fields.Integer(
        string='Bons de Livraison',
        compute='_compute_alter3d_bl_count',
    )
    alter3d_order_channel = fields.Selection(
        selection=ORDER_CHANNELS, string='Order Channel', default='counter', tracking=True,
    )
    alter3d_cancel_reason = fields.Selection(
        selection=[('price', 'Price'), ('no_reply', 'No reply'), ('mistake', 'Mistake')],
        string='Cancel Reason', copy=False, tracking=True,
    )
    alter3d_work_started = fields.Boolean(
        string='Work Started / Printed', readonly=True, copy=False,
        help='Set by the workshop once printing/production starts; blocks 1-click cancellation.',
    )
    alter3d_credit_released_by = fields.Many2one(
        'res.users', string='Credit / Pickup Released By', readonly=True, copy=False, ondelete='restrict',
    )
    alter3d_credit_released_at = fields.Datetime(string='Released At', readonly=True, copy=False)
    alter3d_quote_floor = fields.Monetary(
        string='Quote Floor (untaxed)', currency_field='currency_id', copy=False, groups=COST_GROUPS,
        help='Sales cannot send or approve a quote whose untaxed total is below this floor.',
    )
    alter3d_margin_dzd = fields.Monetary(
        string='Margin', currency_field='currency_id', compute='_compute_alter3d_margin',
        store=True, compute_sudo=True, groups=COST_GROUPS,
    )
    alter3d_margin_preview_offbooks = fields.Monetary(
        string='Margin Preview (Off-Books / 0% TVA)',
        currency_field='currency_id',
        compute='_compute_alter3d_margin',
        store=True,
        compute_sudo=True,
        groups='alter3d_inventory.group_alter3d_cost_viewer',
        help='PRO-05: Projected margin under Standard / Off-Books (Bon Simplifie, 0% TVA, 0 Timbre).',
    )
    alter3d_margin_preview_official_tva = fields.Monetary(
        string='Margin Preview (Official 19% TVA + Timbre)',
        currency_field='currency_id',
        compute='_compute_alter3d_margin',
        store=True,
        compute_sudo=True,
        groups='alter3d_inventory.group_alter3d_cost_viewer',
        help='PRO-05: Projected margin at the same customer price TTC after 19% TVA extraction and cash Droit de Timbre.',
    )
    alter3d_version_ids = fields.One2many('alter3d.quote.version', 'order_id', string='Quote Versions', readonly=True)
    alter3d_version_label = fields.Char(string='Current Version', compute='_compute_alter3d_version_label')
    alter3d_payment_ids = fields.One2many('alter3d.sale.payment', 'order_id', string='Payments')
    alter3d_paid_amount = fields.Monetary(
        string='Verified Paid', currency_field='currency_id', compute='_compute_alter3d_paid',
    )
    alter3d_balance_due = fields.Monetary(
        string='Balance Due', currency_field='currency_id', compute='_compute_alter3d_paid',
    )

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------
    @api.depends(
        'order_line.alter3d_margin_dzd',
        'order_line.alter3d_unit_cost',
        'order_line.product_uom_qty',
        'amount_untaxed',
        'amount_total',
        'currency_id',
        'company_id',
    )
    def _compute_alter3d_margin(self):
        for order in self:
            order_sudo = order.sudo()
            lines = order_sudo.order_line.filtered(lambda l: not l.display_type)
            total_cost = sum(float(l.alter3d_unit_cost or 0.0) * float(l.product_uom_qty or 0.0) for l in lines)
            offbooks_margin = round(float(order_sudo.amount_untaxed or 0.0) - total_cost, 2)
            order_sudo.alter3d_margin_dzd = offbooks_margin
            order_sudo.alter3d_margin_preview_offbooks = offbooks_margin

            gross_ttc = float(order_sudo.amount_total or order_sudo.amount_untaxed or 0.0)
            if gross_ttc > 0.0:
                net_ht_after_19_tva = gross_ttc / 1.19
                timbre_dzd = compute_timbre(gross_ttc)
                official_margin = round(net_ht_after_19_tva - timbre_dzd - total_cost, 2)
            else:
                official_margin = round(-total_cost, 2)
            order_sudo.alter3d_margin_preview_official_tva = official_margin

    @api.depends('alter3d_version_ids.version_no')
    def _compute_alter3d_version_label(self):
        for order in self:
            versions = order.sudo().alter3d_version_ids
            order.alter3d_version_label = 'V%s' % max(versions.mapped('version_no')) if versions else False

    @api.depends('amount_total', 'alter3d_payment_ids.state', 'alter3d_payment_ids.amount')
    def _compute_alter3d_paid(self):
        for order in self:
            paid = sum(order.sudo().alter3d_payment_ids.filtered(lambda p: p.state == 'verified').mapped('amount'))
            order.alter3d_paid_amount = paid
            order.alter3d_balance_due = max(order.amount_total - paid, 0.0)

    @api.depends(
        'amount_total',
        'alter3d_payment_ids.state',
        'alter3d_payment_ids.amount',
        'invoice_ids.state',
        'invoice_ids.move_type',
        'invoice_ids.amount_residual',
    )
    def _compute_alter3d_payment_status_badge(self):
        for order in self:
            order_sudo = order.sudo()
            total = float(order_sudo.amount_total or 0.0)
            verified_paid = sum(
                float(p.amount or 0.0)
                for p in order_sudo.alter3d_payment_ids.filtered(lambda p: p.state == 'verified')
            )
            posted_invs = order_sudo.invoice_ids.filtered(
                lambda m: m.state == 'posted' and m.move_type == 'out_invoice'
            )
            inv_paid = sum(
                max(0.0, float(m.amount_total or 0.0) - float(m.amount_residual or 0.0))
                for m in posted_invs
            )
            eff_paid = max(verified_paid, inv_paid)
            if total > 0.009 and eff_paid + 0.009 >= total:
                order.alter3d_payment_status_badge = 'paid'
            elif eff_paid > 0.009:
                order.alter3d_payment_status_badge = 'partial'
            else:
                order.alter3d_payment_status_badge = 'unpaid'

    def _compute_alter3d_bl_count(self):
        for order in self:
            order.alter3d_bl_count = len(order.alter3d_bl_ids)

    # ------------------------------------------------------------------
    # Protected writes
    # ------------------------------------------------------------------
    @api.private
    def _alter3d_write_protected(self, vals):
        """Single internal door for protected workflow fields (skips this class's RPC write guard)."""
        return super(SaleOrder, self).write(vals)

    @api.private
    def _alter3d_mark_work_started(self):
        """Called by the workshop (Phase 5) when printing starts on an approved order."""
        for order in self.filtered(lambda o: not o.alter3d_work_started):
            order._alter3d_write_protected({'alter3d_work_started': True})
        return True

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if _PROTECTED_ORDER_FIELDS & set(vals):
                raise AccessError(_('Workflow fields can only be changed through their dedicated buttons.'))
            if vals.get('state') not in (None, 'draft') and not self.env.su:
                raise AccessError(_('Quotations must be created as drafts; use the Send / Approve buttons.'))
        return super().create(vals_list)

    def write(self, vals):
        if _PROTECTED_ORDER_FIELDS & set(vals):
            raise AccessError(_('Workflow fields can only be changed through their dedicated buttons.'))
        new_state = vals.get('state')
        targets = self.browse()
        if new_state in ('sent', 'sale'):
            targets = self.filtered(lambda o: o.state != new_state)
            targets._alter3d_assert_can_advance(new_state)
        res = super().write(vals)
        for order in targets:
            order._alter3d_snapshot('sent' if new_state == 'sent' else 'approved')
        return res

    def _alter3d_assert_can_unlink(self):
        for order in self:
            order_sudo = order.sudo()
            if order_sudo.state not in ('draft', 'cancel'):
                raise UserError(_(_UNLINK_REFUSED_MSG))
            if order_sudo.alter3d_version_ids or order_sudo.alter3d_work_started:
                raise UserError(_(_UNLINK_REFUSED_MSG))
            if 'picking_ids' in order_sudo._fields and any(
                m.state == 'done' for m in order_sudo.picking_ids.move_ids
            ):
                raise UserError(_(_UNLINK_REFUSED_MSG))
            if order_sudo.alter3d_payment_ids:
                raise UserError(_(_UNLINK_REFUSED_MSG))
            if any(
                inv.state == 'posted' or (inv.name and inv.name != '/')
                for inv in order_sudo.invoice_ids
            ):
                raise UserError(_(_UNLINK_REFUSED_MSG))
            if any(
                bl.state not in ('draft', 'cancelled')
                or bl.payment_gate_state != 'pending'
                or bl.handover_gate_state != 'pending'
                or bl.confirmed_by
                or bl.destock_picking_id
                or bl.invoice_id
                for bl in order_sudo.alter3d_bl_ids
            ):
                raise UserError(_(_UNLINK_REFUSED_MSG))
            if 'alter3d_print_job_ids' in order_sudo._fields and order_sudo.alter3d_print_job_ids:
                raise UserError(_(_UNLINK_REFUSED_MSG))
            if 'alter3d.mold.job' in self.env and self.env['alter3d.mold.job'].sudo().search_count(
                [('sale_order_id', '=', order_sudo.id)]
            ):
                raise UserError(_(_UNLINK_REFUSED_MSG))
            if 'alter3d.client.piece' in self.env and self.env['alter3d.client.piece'].sudo().search_count(
                [('sale_order_id', '=', order_sudo.id)]
            ):
                raise UserError(_(_UNLINK_REFUSED_MSG))

    def unlink(self):
        self.check_access('unlink')
        self._alter3d_assert_can_unlink()
        for order in self:
            order_sudo = order.sudo()
            empty_bls = order_sudo.alter3d_bl_ids.filtered(
                lambda b: b.state in ('draft', 'cancelled')
                and b.payment_gate_state == 'pending'
                and b.handover_gate_state == 'pending'
                and not b.destock_picking_id
                and not b.invoice_id
            )
            if empty_bls:
                empty_bls.unlink()
        return super().unlink()

    # ------------------------------------------------------------------
    # R-13 snapshots
    # ------------------------------------------------------------------
    @api.private
    def _alter3d_snapshot_payload(self):
        self.ensure_one()
        order = self.sudo()
        lines = []
        for line in order.order_line.sorted('sequence'):
            lines.append({
                'product': line.product_id.display_name or '',
                'name': line.name or '',
                'display_type': line.display_type or '',
                'qty': float(line.product_uom_qty),
                'price_unit': float(line.price_unit),
                'discount': float(line.discount or 0.0),
                'taxes': sorted(line.tax_ids.mapped('name')),
                'subtotal': float(line.price_subtotal),
            })
        return {
            'partner_id': order.partner_id.id,
            'currency': order.currency_id.name,
            'doc_mode': order.alter3d_doc_mode,
            'lines': lines,
            'untaxed': float(order.amount_untaxed),
            'total': float(order.amount_total),
        }

    @api.private
    def _alter3d_snapshot(self, event):
        self.ensure_one()
        blob = json.dumps(self._alter3d_snapshot_payload(), sort_keys=True, separators=(',', ':'), ensure_ascii=True)
        digest = hashlib.sha256(blob.encode('utf-8')).hexdigest()
        Version = self.env['alter3d.quote.version'].sudo()
        last = Version.search([('order_id', '=', self.id)], order='version_no desc, id desc', limit=1)
        version_no = 1 if not last else (last.version_no if last.content_hash == digest else last.version_no + 1)
        existing = Version.search([
            ('order_id', '=', self.id), ('version_no', '=', version_no), ('event', '=', event),
        ], limit=1)
        if existing:
            return existing
        version = Version.create({
            'order_id': self.id,
            'version_no': version_no,
            'event': event,
            'content_hash': digest,
            'snapshot_json': blob,
            'amount_untaxed': self.amount_untaxed,
            'amount_total': self.amount_total,
            'created_by': self.env.uid,
            'created_at': fields.Datetime.now(),
        })
        self.env['alter3d.audit.log'].log_event(
            company=self.company_id,
            event_code='QUOTE_VERSION_STORED',
            summary='Quote version V%s stored on %s' % (version_no, event),
            res_model=self._name,
            res_id=self.id,
            details={'order': self.name, 'version': version_no, 'event': event, 'total': float(self.amount_total)},
        )
        return version

    # ------------------------------------------------------------------
    # Gates: floor, credit, pickup
    # ------------------------------------------------------------------
    @api.private
    def _alter3d_is_price_privileged(self):
        user = self.env.user
        return (
            self.env.uid == SUPERUSER_ID
            or user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        )

    @api.private
    def _alter3d_assert_can_advance(self, new_state):
        for order in self:
            order.order_line._alter3d_assert_price_floor()
            floor = order.sudo().alter3d_quote_floor
            if floor and not order._alter3d_is_price_privileged():
                untaxed_cc = order.currency_id._convert(
                    order.amount_untaxed, order.company_id.currency_id, order.company_id,
                    order.date_order or fields.Date.context_today(order),
                )
                if order.company_id.currency_id.compare_amounts(untaxed_cc, floor) < 0:
                    raise ValidationError(_('The quote total is below the minimum allowed for this quotation.'))
            if new_state == 'sale':
                order._alter3d_assert_credit_ok(for_pickup=False)

    @api.private
    def _alter3d_balance_cc(self):
        self.ensure_one()
        company = self.company_id
        return self.currency_id._convert(
            self.alter3d_balance_due, company.currency_id, company, fields.Date.context_today(self),
        )

    @api.private
    def _alter3d_open_exposure(self):
        """Unpaid balance of this order plus all other approved orders of the same customer in this company."""
        self.ensure_one()
        commercial = self.partner_id.commercial_partner_id
        others = self.sudo().search([
            ('company_id', '=', self.company_id.id),
            ('state', '=', 'sale'),
            ('id', '!=', self.id),
            ('partner_id.commercial_partner_id', '=', commercial.id),
        ])
        return self._alter3d_balance_cc() + sum(o._alter3d_balance_cc() for o in others)

    @api.private
    def _alter3d_assert_credit_ok(self, for_pickup=False):
        """R-14: trusted B2B within its credit limit, walk-in paid before pickup, Owner release overrides."""
        for order in self:
            if order.alter3d_credit_released_by:
                continue
            partner = order.partner_id.commercial_partner_id.sudo()
            if partner.alter3d_credit_hold:
                raise ValidationError(_('This customer is on credit hold: an Operational Owner must release it.'))
            has_credit = partner.alter3d_is_trusted_b2b and partner.alter3d_credit_limit_dzd > 0
            if has_credit:
                exposure = order._alter3d_open_exposure()
                currency = order.company_id.currency_id
                if currency.compare_amounts(exposure, partner.alter3d_credit_limit_dzd) > 0:
                    raise ValidationError(_(
                        'The customer credit limit would be exceeded: an Operational Owner must release the hold.'
                    ))
            elif for_pickup and order.currency_id.compare_amounts(order.alter3d_balance_due, 0.0) > 0:
                raise ValidationError(_('Walk-in customers must pay in full before pickup.'))

    @api.private
    def _alter3d_assert_pickup_allowed(self):
        """Gate used by the pickup/handover workflow (Phase 5)."""
        for order in self:
            if order.state != 'sale':
                raise ValidationError(_('Only approved orders can be handed over.'))
            order._alter3d_assert_credit_ok(for_pickup=True)
        return True

    def action_alter3d_release_credit_hold(self):
        """1-click Operational Owner release (credit hold, credit limit or unpaid pickup)."""
        settings = self.env['alter3d.security.settings']
        for order in self:
            settings._assert_operational_owner(order.company_id)
            if order.alter3d_credit_released_by:
                raise ValidationError(_('This order has already been released by an Owner.'))
            partner = order.partner_id.commercial_partner_id
            outstanding = order.alter3d_balance_due
            if partner.sudo().alter3d_credit_hold:
                partner.action_release_credit_hold()
            order._alter3d_write_protected({
                'alter3d_credit_released_by': self.env.user.id,
                'alter3d_credit_released_at': fields.Datetime.now(),
            })
            self.env['alter3d.audit.log'].log_event(
                company=order.company_id,
                event_code='SALE_CREDIT_HOLD_RELEASED',
                summary='Owner released credit hold / pickup gate on order',
                res_model=order._name,
                res_id=order.id,
                details={'order': order.name, 'outstanding': float(outstanding)},
            )
        return True

    # ------------------------------------------------------------------
    # Cancel with reason tag
    # ------------------------------------------------------------------
    @api.private
    def _alter3d_assert_cancellable(self):
        for order in self:
            if not order.alter3d_cancel_reason:
                raise ValidationError(_('Pick a cancel reason tag (Price / No reply / Mistake) first.'))
            if order.alter3d_work_started:
                raise ValidationError(_('Work has started on this order; it can no longer be cancelled in 1 click.'))
            if order.sudo().alter3d_payment_ids.filtered(lambda p: p.state in ('draft', 'verified')):
                raise ValidationError(_('A payment or deposit is recorded on this order; it cannot be cancelled in 1 click.'))
            if order.sudo().invoice_ids.filtered(lambda inv: inv.state == 'posted'):
                raise ValidationError(_('A posted invoice exists on this order; reverse the invoice first.'))

    def _action_cancel(self):
        self._alter3d_assert_cancellable()
        res = super()._action_cancel()
        for order in self:
            self.env['alter3d.audit.log'].log_event(
                company=order.company_id,
                event_code='QUOTE_CANCELLED',
                summary='Quotation cancelled with reason %s' % order.alter3d_cancel_reason,
                res_model=order._name,
                res_id=order.id,
                details={'order': order.name, 'reason': order.alter3d_cancel_reason},
            )
        return res

    def action_alter3d_quick_cancel(self):
        """1-click cancel of an unpaid/unprinted devis using the dropdown reason tag."""
        return self.action_cancel()

    def action_alter3d_set_bon_simplifie(self):
        self.write({'alter3d_doc_mode': 'bon_simplifie'})
        return True

    def action_alter3d_set_facture_officielle(self):
        self.write({'alter3d_doc_mode': 'facture_officielle'})
        return True

    def action_set_quote_proforma(self):
        self.write({'alter3d_quote_stage': 'proforma'})
        return True

    def action_set_quote_devis(self):
        self.write({'alter3d_quote_stage': 'devis'})
        return True

    def _action_confirm(self):
        self.check_access('write')
        return super(
            SaleOrder,
            self.with_context(_alter3d_procurement_token=_PROCUREMENT_INTERNAL_TOKEN),
        )._action_confirm()

    def action_confirm(self):
        self.check_access('write')
        res = super(
            SaleOrder,
            self.with_context(_alter3d_procurement_token=_PROCUREMENT_INTERNAL_TOKEN),
        ).action_confirm()
        BL = self.env['alter3d.bon.livraison']
        for order in self:
            bl = BL._ensure_from_sale_order(order)
            order_sudo = order.sudo()
            if (
                order_sudo.alter3d_quote_stage == 'proforma'
                and order_sudo.company_id._alter3d_official_ready()
                and not order_sudo.invoice_ids.filtered(lambda m: m.move_type == 'out_invoice' and m.state != 'cancel')
            ):
                if any(float(ln.qty_to_invoice or 0.0) > 0.0 for ln in order_sudo.order_line if not ln.display_type):
                    invs = order_sudo.with_company(order_sudo.company_id)._create_invoices()
                    for inv in invs:
                        inv.write({'alter3d_doc_mode': 'facture_officielle'})
                    if invs and bl and not bl.sudo().invoice_id:
                        bl.sudo()._write_guarded({'invoice_id': invs[0].id}, _token=_WORKFLOW_TOKEN)
        return res

    def action_view_bons_livraison(self):
        self.ensure_one()
        bls = self.alter3d_bl_ids
        action = {
            'type': 'ir.actions.act_window',
            'name': _('Bons de Livraison'),
            'res_model': 'alter3d.bon.livraison',
            'view_mode': 'list,form',
            'domain': [('id', 'in', bls.ids)],
            'context': {
                'default_sale_order_id': self.id,
                'default_partner_id': self.partner_id.id,
                'default_company_id': self.company_id.id,
            },
        }
        if len(bls) == 1:
            action.update({'view_mode': 'form', 'res_id': bls.id})
        return action

    def action_download_brand_pdf(self):
        self.ensure_one()
        xmlid = (
            'alter3d_sales.action_report_brand_proforma_svg_a4'
            if self.alter3d_quote_stage == 'proforma'
            else 'alter3d_sales.action_report_brand_devis_svg_a4'
        )
        return self.env.ref(xmlid).report_action(self)

    def action_open_email_draft_wizard(self):
        self.ensure_one()
        return self.env['alter3d.document.email.draft.wizard']._open_for_record(self)

    def action_open_create_client_piece(self):
        self.ensure_one()
        if 'alter3d.client.piece' not in self.env:
            raise UserError(_("Le module de garde des pièces clients n'est pas installé."))
        return {
            'type': 'ir.actions.act_window',
            'name': _('Réception pièce client'),
            'res_model': 'alter3d.client.piece',
            'view_mode': 'form',
            'target': 'current',
            'context': {
                'default_partner_id': self.partner_id.id or False,
                'default_company_id': self.company_id.id or False,
                'default_sale_order_id': self.id,
                'default_piece_description': self.name or '',
            },
        }

    def action_queue_whatsapp_pdf_approval(self):
        self.ensure_one()
        if 'alter3d.whatsapp.message' not in self.env:
            raise UserError(_("Le module WhatsApp Alter 3D Print n'est pas installé."))
        from .bon_livraison import _render_brand_pdf_bytes_for_record
        pdf_bytes, filename, _xmlid = _render_brand_pdf_bytes_for_record(self.env, self)
        stage_lbl = 'Facture Proforma' if self.alter3d_quote_stage == 'proforma' else 'Devis'
        caption = f'{stage_lbl} {self.name} — Alter 3D Print'
        msg = self.env['alter3d.whatsapp.message'].queue_pdf_for_owner_approval(
            company=self.company_id,
            partner=self.partner_id,
            pdf_bytes=pdf_bytes,
            filename=filename,
            caption=caption,
            sale_order=self,
            shipment=False,
            bon_livraison_ref='',
        )
        return {
            'type': 'ir.actions.act_window',
            'name': _('Approbation WhatsApp (Propriétaire)'),
            'res_model': 'alter3d.whatsapp.message',
            'res_id': msg.id,
            'view_mode': 'form',
            'target': 'current',
        }

    @api.constrains('alter3d_doc_mode', 'company_id')
    def _check_alter3d_doc_mode(self):
        for order in self:
            if order.alter3d_doc_mode == 'facture_officielle' and not order.company_id._alter3d_official_ready():
                raise ValidationError(_(
                    'Facture Officielle requires an official fiscal mode and the company RC, NIF, NIS and AI.'
                ))

    def _prepare_invoice(self):
        vals = super()._prepare_invoice()
        vals['alter3d_doc_mode'] = self.alter3d_doc_mode
        return vals


class SaleOrderLineProcurementAndCatalogGuard(models.Model):
    """Scoped procurement token for storable stock rules + company/catalog product guard."""

    _inherit = 'sale.order.line'

    def _action_launch_stock_rule(self, *args, **kwargs):
        self.check_access('read')
        return super(
            SaleOrderLineProcurementAndCatalogGuard,
            self.with_context(_alter3d_procurement_token=_PROCUREMENT_INTERNAL_TOKEN),
        )._action_launch_stock_rule(*args, **kwargs)

    @api.model
    def _alter3d_catalog_refusal(self, product_name, product_company, catalog_type, order_company):
        """Why this item cannot be sold by this company, or '' when it fits (flag based, never name based)."""
        if product_company and order_company and product_company != order_company:
            return _(
                'Article multi-société interdit : "%(product)s" appartient à %(prod_co)s et ne peut pas '
                'être vendu sur une commande %(order_co)s.'
            ) % {
                'product': product_name,
                'prod_co': product_company.display_name,
                'order_co': order_company.display_name,
            }
        if catalog_type == 'candle' and order_company and not order_company.alter3d_is_candle_company:
            return _(
                'Catalogue séparé : l’article bougie "%(product)s" est réservé à la société Layl / Candle '
                'et ne peut pas être ajouté sur une commande %(order_co)s.'
            ) % {'product': product_name, 'order_co': order_company.display_name}
        return ''

    @api.constrains('product_id', 'order_id')
    def _check_alter3d_company_and_catalog_guard(self):
        for line in self:
            if line.display_type or not line.product_id or not line.order_id:
                continue
            product = line.product_id.sudo()
            refusal = self._alter3d_catalog_refusal(
                product.display_name,
                product.company_id,
                product.product_tmpl_id.alter3d_catalog_type,
                line.order_id.sudo().company_id,
            )
            if refusal:
                raise ValidationError(refusal)


class SaleOrderCatalogCompanyGuard(models.Model):
    """Re-check the catalog guard when the order's company changes after its lines exist."""

    _inherit = 'sale.order'

    @api.constrains('company_id', 'order_line')
    def _check_alter3d_catalog_company_guard(self):
        Line = self.env['sale.order.line']
        for order in self.sudo():
            for line in order.order_line.filtered(lambda l: not l.display_type and l.product_id):
                refusal = Line._alter3d_catalog_refusal(
                    line.product_id.display_name,
                    line.product_id.company_id,
                    line.product_id.product_tmpl_id.alter3d_catalog_type,
                    order.company_id,
                )
                if refusal:
                    raise ValidationError(refusal)


class ProductTemplateCatalogCompanyGuard(models.Model):
    """A product cannot change company or catalog type under orders that already sell it."""

    _inherit = 'product.template'

    def write(self, vals):
        if {'company_id', 'alter3d_catalog_type'} & set(vals):
            self._alter3d_assert_open_order_lines_still_fit(vals)
        return super().write(vals)

    @api.private
    def _alter3d_assert_open_order_lines_still_fit(self, vals):
        Company = self.env['res.company'].sudo()
        Line = self.env['sale.order.line'].sudo()
        for tmpl in self.sudo():
            new_company = Company.browse(vals['company_id']) if 'company_id' in vals else tmpl.company_id
            new_type = vals.get('alter3d_catalog_type', tmpl.alter3d_catalog_type)
            open_lines = Line.search([
                ('product_id.product_tmpl_id', '=', tmpl.id),
                ('order_id.state', '!=', 'cancel'),
                ('display_type', '=', False),
            ])
            for line in open_lines:
                refusal = Line._alter3d_catalog_refusal(
                    tmpl.display_name, new_company, new_type, line.order_id.company_id,
                )
                if refusal:
                    raise ValidationError(refusal)
