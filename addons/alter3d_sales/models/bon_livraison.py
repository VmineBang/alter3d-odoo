from odoo import Command, SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import float_compare

from odoo.addons.alter3d_core.models.company_validator_mixin import Alter3dCompanyValidatorMixin
from odoo.addons.alter3d_inventory.models.stock_warehouse_request import _authorized_stock_cursor
from odoo.addons.alter3d_security.models.alter3d_security_settings import (
    Alter3dGuardedWorkflowMixin,
    _WORKFLOW_TOKEN,
)

_BL_CANCEL_GROUPS = (
    'alter3d_security.group_alter3d_owner',
    'alter3d_security.group_alter3d_manager',
    'alter3d_security.group_alter3d_finance',
)
_BL_LOCK1_FROZEN_FIELDS = frozenset({'partner_id', 'currency_id', 'line_ids'})
_BL_LINE_PRICING_FIELDS = frozenset({'product_id', 'price_unit', 'discount', 'uom_id', 'sale_line_id', 'bl_id'})
_BL_LINE_PRIVILEGED_GROUPS = (
    'alter3d_security.group_alter3d_owner',
    'alter3d_security.group_alter3d_manager',
)
_MONEY_TOLERANCE = 0.009
_BL_INVOICING_GROUPS = (
    'alter3d_security.group_alter3d_owner',
    'alter3d_security.group_alter3d_finance',
    'alter3d_security.group_alter3d_manager',
    'alter3d_security.group_alter3d_sales',
)


def _render_brand_pdf_bytes_for_record(env, record):
    """Render Brand SVG PDF bytes + filename + report xmlid without side effects."""
    if record._name == 'sale.order':
        is_proforma = getattr(record, 'alter3d_quote_stage', 'devis') == 'proforma'
        xmlid = (
            'alter3d_sales.action_report_brand_proforma_svg_a4'
            if is_proforma
            else 'alter3d_sales.action_report_brand_devis_svg_a4'
        )
        prefix = 'Proforma' if is_proforma else 'Devis'
        ref_code = (record.name or 'DRAFT').replace('/', '_')
        filename = f'{prefix}_{ref_code}.pdf'
    elif record._name == 'alter3d.bon.livraison':
        xmlid = 'alter3d_sales.action_report_bon_livraison_a4'
        ref_code = (record.name or 'BL').replace('/', '_')
        filename = f'{ref_code}.pdf' if ref_code.upper().startswith('BL_') else f'BL_{ref_code}.pdf'
    elif record._name == 'account.move':
        xmlid = 'alter3d_sales.action_report_brand_facture_svg_a4'
        ref_code = (record.name if record.name and record.name != '/' else 'DRAFT').replace('/', '_')
        filename = f'Facture_{ref_code}.pdf'
    else:
        raise ValidationError(_('Modèle non pris en charge pour le rendu PDF : %s') % record._name)

    report = env.ref(xmlid)
    try:
        with env.cr.savepoint():
            pdf_bytes, _ext = env['ir.actions.report']._render_qweb_pdf(report.report_name, [record.id])
            if pdf_bytes:
                return pdf_bytes, filename, xmlid
    except Exception as exc:
        if isinstance(exc, (AccessError, UserError, ValidationError)):
            raise
    html_bytes, _ext = env['ir.actions.report']._render_qweb_html(report.report_name, [record.id])
    return bytes(html_bytes or b'%PDF-1.4\n'), filename, xmlid


class Alter3dBonLivraison(models.Model):
    """Algerian non-fiscal Bon de Livraison (BL) with strict 2-lock confirmation gate and BL -> Facture."""

    _name = 'alter3d.bon.livraison'
    _description = 'Alter 3D Print — Bon de Livraison'
    _inherit = [
        'alter3d.guarded.workflow.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
        'mail.activity.mixin',
    ]
    _check_company_auto = True
    _order = 'date_bl desc, id desc'

    _alter3d_guarded_fields = (
        'state',
        'payment_gate_state',
        'payment_gate_approved_by',
        'payment_gate_approved_at',
        'handover_gate_state',
        'handover_validated_by',
        'handover_validated_at',
        'confirmed_by',
        'confirmed_at',
        'destock_picking_id',
        'invoice_id',
    )
    _alter3d_company_excluded_fields = (
        Alter3dCompanyValidatorMixin._alter3d_company_excluded_fields
        | frozenset({
            'payment_gate_approved_by',
            'handover_validated_by',
            'confirmed_by',
        })
    )

    name = fields.Char(
        string='N° Bon de Livraison',
        required=True,
        copy=False,
        default='New',
        readonly=True,
        tracking=True,
    )
    company_id = fields.Many2one(
        'res.company',
        string='Société',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one(
        'res.currency',
        string='Devise',
        required=True,
        default=lambda self: self.env.company.currency_id or self.env.ref('base.DZD'),
    )
    sale_order_id = fields.Many2one(
        'sale.order',
        string='Commande Client',
        index=True,
        ondelete='restrict',
        check_company=True,
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Client',
        required=True,
        index=True,
        ondelete='restrict',
        check_company=True,
    )
    date_bl = fields.Date(
        string='Date BL',
        required=True,
        default=fields.Date.context_today,
        tracking=True,
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Brouillon'),
            ('waiting_gates', 'En attente des 2 verrous'),
            ('confirmed', 'Confirmé / Livré'),
            ('invoiced', 'Facturé'),
            ('cancelled', 'Annulé'),
        ],
        string='Statut BL',
        default='waiting_gates',
        required=True,
        readonly=True,
        copy=False,
        tracking=True,
    )
    payment_gate_state = fields.Selection(
        selection=[
            ('pending', 'En attente finance'),
            ('paid_full', 'Payé intégralement'),
            ('cod_authorized', 'Contre-Remboursement (COD) autorisé'),
            ('b2b_credit_approved', 'Crédit B2B / Accord Propriétaire'),
        ],
        string='Verrou 1 : Règlement',
        default='pending',
        required=True,
        readonly=True,
        copy=False,
        tracking=True,
    )
    payment_gate_approved_by = fields.Many2one(
        'res.users',
        string='Verrou 1 validé par',
        readonly=True,
        copy=False,
        ondelete='restrict',
    )
    payment_gate_approved_at = fields.Datetime(
        string='Verrou 1 validé le',
        readonly=True,
        copy=False,
    )
    handover_gate_state = fields.Selection(
        selection=[
            ('pending', 'En attente remise / déstockage'),
            ('validated', 'Remise & Déstockage validés'),
        ],
        string='Verrou 2 : Remise / Stock',
        default='pending',
        required=True,
        readonly=True,
        copy=False,
        tracking=True,
    )
    handover_validated_by = fields.Many2one(
        'res.users',
        string='Verrou 2 validé par',
        readonly=True,
        copy=False,
        ondelete='restrict',
    )
    handover_validated_at = fields.Datetime(
        string='Verrou 2 validé le',
        readonly=True,
        copy=False,
    )
    confirmed_by = fields.Many2one(
        'res.users',
        string='BL confirmé par',
        readonly=True,
        copy=False,
        ondelete='restrict',
    )
    confirmed_at = fields.Datetime(
        string='BL confirmé le',
        readonly=True,
        copy=False,
    )
    destock_picking_id = fields.Many2one(
        'stock.picking',
        string='Bon de Sortie Magasin',
        readonly=True,
        copy=False,
        check_company=True,
        ondelete='restrict',
    )
    invoice_id = fields.Many2one(
        'account.move',
        string='Facture générée',
        readonly=True,
        copy=False,
        check_company=True,
        ondelete='set null',
    )
    settlement_mode = fields.Selection(
        selection=[
            ('cash', 'Espèces'),
            ('ccp', 'CCP'),
            ('baridimob', 'BaridiMob'),
            ('bank', 'Virement bancaire'),
            ('check', 'Chèque'),
            ('cib', 'Carte CIB / Edahabia'),
        ],
        string='Mode de règlement',
        default='bank',
    )
    recipient_name = fields.Char(string='Réceptionné par')
    notes = fields.Text(string='Observations Atelier / Livraison')
    doc_custom_obs_1 = fields.Char(string='Observation PDF 1')
    doc_custom_obs_2 = fields.Char(string='Observation PDF 2')
    line_ids = fields.One2many(
        'alter3d.bon.livraison.line',
        'bl_id',
        string='Pièces & Articles Livrés',
        copy=True,
    )

    amount_total = fields.Monetary(
        string='Total (DA)',
        currency_field='currency_id',
        compute='_compute_bl_amounts',
        store=True,
    )
    paid_amount = fields.Monetary(
        string='Déjà réglé',
        currency_field='currency_id',
        compute='_compute_bl_payment_state',
    )
    balance_due = fields.Monetary(
        string='Reste à payer',
        currency_field='currency_id',
        compute='_compute_bl_payment_state',
    )
    alter3d_payment_status_badge = fields.Selection(
        selection=[
            ('unpaid', 'Non payé'),
            ('partial', 'Partiellement réglé'),
            ('paid', 'Payé'),
        ],
        string='Statut Règlement',
        compute='_compute_bl_payment_state',
    )

    has_cod_order = fields.Boolean(string='Commande avec COD', compute='_compute_has_cod_order')

    def _compute_has_cod_order(self):
        for bl in self:
            bl.has_cod_order = bl._order_has_cod()

    @api.depends('line_ids.subtotal')
    def _compute_bl_amounts(self):
        for bl in self:
            bl.amount_total = round(sum(float(ln.subtotal or 0.0) for ln in bl.line_ids), 2)

    @api.private
    def _required_payment_total(self):
        """What must be collected before Lock 1 can say 'paid': the larger of the BL and its whole order."""
        self.ensure_one()
        bl_sudo = self.sudo()
        total = float(bl_sudo.amount_total or 0.0)
        if bl_sudo.sale_order_id:
            total = max(total, float(bl_sudo.sale_order_id.amount_total or 0.0))
        return total

    @api.private
    def _total_matches_sale_order(self):
        """True when the BL carries exactly the order total (no partial delivery, no drift)."""
        self.ensure_one()
        bl_sudo = self.sudo()
        if not bl_sudo.sale_order_id:
            return True
        return bl_sudo.currency_id.compare_amounts(
            bl_sudo.amount_total, bl_sudo.sale_order_id.amount_total
        ) == 0

    def _compute_bl_payment_state(self):
        for bl in self:
            bl_sudo = bl.sudo()
            total = bl_sudo._required_payment_total()
            paid = 0.0
            if bl_sudo.sale_order_id:
                paid = float(bl_sudo.sale_order_id.alter3d_paid_amount or 0.0)
            if bl_sudo.invoice_id and bl_sudo.invoice_id.state == 'posted':
                inv_paid = max(
                    0.0,
                    float(bl_sudo.invoice_id.amount_total or 0.0) - float(bl_sudo.invoice_id.amount_residual or 0.0),
                )
                paid = max(paid, inv_paid)
            if bl_sudo.sale_order_id and 'alter3d.shipment' in self.env:
                reconciled_cod = self.env['alter3d.shipment'].sudo().search([
                    ('sale_order_id', '=', bl_sudo.sale_order_id.id),
                    ('cod_reconciliation_state', '=', 'reconciled'),
                    ('cod_sale_payment_id.state', '=', 'verified'),
                ])
                paid = max(paid, sum(float(p.amount or 0.0) for p in reconciled_cod.cod_sale_payment_id))
            paid = min(paid, total) if total > 0.0 else paid
            rem = max(0.0, round(total - paid, 2))
            bl.paid_amount = round(paid, 2)
            bl.balance_due = rem
            if total > _MONEY_TOLERANCE and rem <= _MONEY_TOLERANCE:
                bl.alter3d_payment_status_badge = 'paid'
            elif paid > _MONEY_TOLERANCE:
                bl.alter3d_payment_status_badge = 'partial'
            else:
                bl.alter3d_payment_status_badge = 'unpaid'

    def init(self):
        super().init()
        self.env.cr.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS alter3d_bl_active_sale_order_uniq
                ON alter3d_bon_livraison (sale_order_id)
             WHERE sale_order_id IS NOT NULL AND state != 'cancelled'
            """
        )

    def _assert_single_active_bl(self, order_id, exclude_ids=()):
        if order_id and self.sudo().search_count([
            ('sale_order_id', '=', order_id),
            ('state', '!=', 'cancelled'),
            ('id', 'not in', list(exclude_ids)),
        ]):
            raise ValidationError(_(
                'Cette commande a déjà un Bon de Livraison actif. Annulez-le avant d’en créer un autre (RC-2).'
            ))

    @api.constrains('sale_order_id', 'state')
    def _check_one_active_bl_per_sale_order(self):
        for bl in self.sudo().filtered(lambda r: r.sale_order_id and r.state != 'cancelled'):
            self._assert_single_active_bl(bl.sale_order_id.id, exclude_ids=bl.ids)

    def _lines_editable(self):
        """Lines and header stay editable only while Lock 1 is pending on a draft / waiting BL."""
        return all(
            bl.state in ('draft', 'waiting_gates') and bl.payment_gate_state == 'pending'
            for bl in self.sudo()
        )

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        is_auto_create = bool(self.env.su and self.env.context.get('_alter3d_auto_create_bl'))
        for raw in vals_list:
            self._assert_single_active_bl(raw.get('sale_order_id'))
        prepared = []
        transitions = []
        for raw_vals in vals_list:
            vals = dict(raw_vals)
            if not vals.get('name') or vals['name'] == 'New':
                cid = vals.get('company_id') or self.env.company.id
                vals['name'] = seq.with_company(cid).next_by_code('alter3d.bon.livraison') or 'BL/NEW'
            if not is_auto_create:
                forbidden = (set(self._alter3d_guarded_fields) & set(vals)) - {
                    'state',
                    'payment_gate_state',
                    'handover_gate_state',
                }
                if forbidden:
                    raise AccessError(_('Les champs de validation du BL sont protégés (RC-2).'))
                if 'state' in vals and vals['state'] not in ('draft', 'waiting_gates'):
                    raise AccessError(_('Un Bon de Livraison doit passer par les 2 verrous avant confirmation (RC-2).'))
                if 'payment_gate_state' in vals and vals['payment_gate_state'] != 'pending':
                    raise AccessError(_('Le verrou règlement doit être validé via le bouton dédié (RC-2).'))
                if 'handover_gate_state' in vals and vals['handover_gate_state'] != 'pending':
                    raise AccessError(_('Le verrou remise/déstockage doit être validé via le bouton dédié (RC-2).'))
            else:
                never_on_create = (set(self._alter3d_guarded_fields) & set(vals)) - {
                    'state',
                    'payment_gate_state',
                    'payment_gate_approved_by',
                    'payment_gate_approved_at',
                    'handover_gate_state',
                }
                if never_on_create:
                    raise AccessError(_('Les champs de confirmation/facturation du BL sont protégés à la création (RC-2).'))
                if 'state' in vals and vals['state'] not in ('draft', 'waiting_gates'):
                    raise AccessError(_('Un Bon de Livraison doit être créé en brouillon ou en attente des verrous (RC-2).'))
                if 'handover_gate_state' in vals and vals['handover_gate_state'] != 'pending':
                    raise AccessError(_('Le verrou remise/déstockage doit être initialisé en attente (RC-2).'))

            target_state = vals.pop('state', 'waiting_gates')
            auto_pay_gate = vals.pop('payment_gate_state', 'pending')
            auto_pay_by = vals.pop('payment_gate_approved_by', False)
            auto_pay_at = vals.pop('payment_gate_approved_at', False)
            vals.pop('handover_gate_state', None)
            vals['state'] = 'draft'
            prepared.append(vals)
            transitions.append((target_state, auto_pay_gate, auto_pay_by, auto_pay_at))

        records = super().create(prepared)
        for rec, (target_state, auto_pay_gate, auto_pay_by, auto_pay_at) in zip(records, transitions):
            if target_state != 'draft' or auto_pay_gate != 'pending':
                rec._write_guarded(
                    {
                        'state': target_state,
                        'payment_gate_state': auto_pay_gate,
                        'payment_gate_approved_by': auto_pay_by,
                        'payment_gate_approved_at': auto_pay_at,
                        'handover_gate_state': 'pending',
                    },
                    _token=_WORKFLOW_TOKEN,
                )
        return records

    def write(self, vals):
        if any(field in vals for field in self._alter3d_guarded_fields):
            raise AccessError(_('Direct modification of BL workflow state or lock metadata is forbidden (RC-2).'))
        if 'sale_order_id' in vals and any(
            (vals['sale_order_id'] or False) != (rec.sale_order_id.id or False) for rec in self
        ):
            raise AccessError(_('La commande liée à un Bon de Livraison ne peut plus être changée (RC-2).'))
        if _BL_LOCK1_FROZEN_FIELDS & set(vals) and not self._lines_editable():
            raise AccessError(_(
                'Après le Verrou 1, le client, la devise et les lignes du Bon de Livraison sont figés (RC-2).'
            ))
        non_chatter_keys = set(vals.keys()) - self._alter3d_chatter_fields
        if non_chatter_keys and any(rec.state not in ('draft', 'waiting_gates') for rec in self):
            raise AccessError(_('Les Bons de Livraison confirmés, facturés ou annulés sont immuables.'))
        return super(Alter3dGuardedWorkflowMixin, self).write(vals)

    def _write_guarded(self, vals, _token=None):
        if _token is not _WORKFLOW_TOKEN:
            raise AccessError(_('Unauthorized workflow state transition attempt refused (RC-2).'))
        return super(Alter3dGuardedWorkflowMixin, self).write(vals)

    def unlink(self):
        self.check_access('unlink')
        for rec in self:
            rec_sudo = rec.sudo()
            has_done_move = bool(
                rec_sudo.destock_picking_id
                and (
                    rec_sudo.destock_picking_id.state == 'done'
                    or any(m.state == 'done' for m in rec_sudo.destock_picking_id.move_ids)
                )
            )
            has_fiscal_invoice = bool(
                rec_sudo.invoice_id
                and (
                    rec_sudo.invoice_id.state == 'posted'
                    or (rec_sudo.invoice_id.name and rec_sudo.invoice_id.name != '/')
                )
            )
            if (
                rec_sudo.state not in ('draft', 'cancelled')
                or rec_sudo.payment_gate_state != 'pending'
                or rec_sudo.handover_gate_state != 'pending'
                or rec_sudo.confirmed_by
                or rec_sudo.destock_picking_id
                or has_done_move
                or rec_sudo.invoice_id
                or has_fiscal_invoice
            ):
                raise UserError(_(
                    'Suppression refusée : ce dossier a déjà engagé du stock, un paiement ou une écriture. '
                    'Utilisez Annuler ou Archiver.'
                ))
        return super(Alter3dGuardedWorkflowMixin, self).unlink()

    @api.model
    @api.private
    def _ensure_from_sale_order(self, order):
        """Idempotently create a waiting_gates Bon de Livraison when a Sales Order is confirmed."""
        order_sudo = order.sudo()
        existing = self.sudo().search([
            ('sale_order_id', '=', order_sudo.id),
            ('state', '!=', 'cancelled'),
        ], order='id asc', limit=1)
        if existing:
            return existing

        line_vals = []
        for idx, sol in enumerate(order_sudo.order_line.filtered(lambda l: not l.display_type), start=1):
            qty = float(sol.product_uom_qty or 0.0)
            if qty <= 0.0:
                continue
            unit_da, discount = self.env['alter3d.bon.livraison.line']._pricing_from_sale_line(sol)
            line_vals.append(Command.create({
                'sequence': idx * 10,
                'sale_line_id': sol.id,
                'product_id': sol.product_id.id or False,
                'description': sol.name or (sol.product_id.display_name if sol.product_id else 'Pièce'),
                'uom_id': self.env['alter3d.bon.livraison.line']._sale_line_uom(sol).id,
                'quantity': qty,
                'price_unit': unit_da,
                'discount': discount,
            }))

        is_prepaid_full = (
            float(order_sudo.amount_total or 0.0) > 0.009
            and float(order_sudo.alter3d_balance_due or 0.0) <= 0.009
        )
        pay_gate = 'paid_full' if is_prepaid_full else 'pending'
        verified_pays = order_sudo.alter3d_payment_ids.filtered(lambda p: p.state == 'verified')
        default_mode = 'bank'
        if verified_pays:
            last_m = verified_pays[0].method
            if last_m in ('cash', 'ccp', 'baridimob', 'bank'):
                default_mode = last_m

        bl = self.sudo().with_company(order_sudo.company_id).with_context(_alter3d_auto_create_bl=True).create({
            'company_id': order_sudo.company_id.id,
            'currency_id': (order_sudo.currency_id or order_sudo.company_id.currency_id).id,
            'sale_order_id': order_sudo.id,
            'partner_id': order_sudo.partner_id.id,
            'date_bl': fields.Date.context_today(order_sudo),
            'state': 'waiting_gates',
            'payment_gate_state': pay_gate,
            'payment_gate_approved_by': self.env.user.id if is_prepaid_full else False,
            'payment_gate_approved_at': fields.Datetime.now() if is_prepaid_full else False,
            'handover_gate_state': 'pending',
            'settlement_mode': default_mode,
            'line_ids': line_vals,
        })
        return bl

    @api.private
    def _assert_company_access(self):
        self.ensure_one()
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return
        user = self.env.user
        if self.company_id.id not in user.company_ids.ids or self.company_id.id not in self.env.companies.ids:
            raise AccessError(_("Accès refusé : ce Bon de Livraison appartient à une autre société."))

    @api.private
    def _order_has_cod(self):
        self.ensure_one()
        so = self.sudo().sale_order_id
        if not so or 'alter3d.shipment' not in self.env:
            return False
        unpaid = float(so.alter3d_balance_due or 0.0)
        cod_shipments = self.env['alter3d.shipment'].sudo().search([
            ('sale_order_id', '=', so.id),
            ('is_cod', '=', True),
            ('state', 'in', ('booked', 'in_transit', 'at_stop_desk', 'delivered')),
        ])
        return any(
            max(0.0, float(shp.cod_expected_dzd or 0.0) - float(shp.shipping_fee_dzd or 0.0)) + 0.01 >= unpaid
            for shp in cod_shipments
        )

    def action_approve_payment_gate(self, mode='auto'):
        """Lock 1: Owner or Finance approves payment gate ('paid_full', 'cod_authorized', 'b2b_credit_approved')."""
        user = self.env.user
        is_owner = (
            self.env.su
            or self.env.uid == SUPERUSER_ID
            or user.has_group('alter3d_security.group_alter3d_owner')
        )
        is_finance = user.has_group('alter3d_security.group_alter3d_finance')
        if not (is_owner or is_finance):
            raise AccessError(_('Seul le Propriétaire Opérationnel ou la Finance peut valider le Verrou 1 (Règlement).'))

        now_dt = fields.Datetime.now()
        norm_mode = (mode or 'auto').strip().lower()
        for bl in self:
            bl._assert_company_access()
            if bl.state in ('confirmed', 'invoiced', 'cancelled'):
                raise ValidationError(_(
                    'Le Verrou 1 ne peut plus être modifié : le Bon de Livraison %s est confirmé, facturé ou annulé.'
                ) % bl.name)

            rem_due = float(bl.balance_due or 0.0)
            has_cod = bl._order_has_cod()
            comm_partner = bl.partner_id.commercial_partner_id.sudo()
            so_sudo = bl.sudo().sale_order_id
            is_b2b = bool(
                getattr(comm_partner, 'alter3d_is_trusted_b2b', False)
                or (so_sudo and so_sudo.alter3d_credit_released_by)
            )

            if norm_mode == 'paid_full' or (norm_mode == 'auto' and rem_due <= _MONEY_TOLERANCE):
                if rem_due > _MONEY_TOLERANCE:
                    raise ValidationError(_(
                        'Impossible de valider "Payé intégralement" : il reste %.2f DA à encaisser.'
                    ) % rem_due)
                if norm_mode == 'auto' and not bl._total_matches_sale_order():
                    raise ValidationError(_(
                        'Le total du BL %(bl)s (%(bl_total).2f DA) diffère de celui de la commande '
                        '(%(so_total).2f DA) : livraison partielle ou écart. Choisissez le mode '
                        '« Payé intégralement », COD ou Crédit B2B explicitement.'
                    ) % {
                        'bl': bl.name,
                        'bl_total': float(bl.amount_total or 0.0),
                        'so_total': float(bl.sudo().sale_order_id.amount_total or 0.0),
                    })
                target_gate = 'paid_full'
            elif norm_mode in ('cod', 'cod_authorized') or (norm_mode == 'auto' and has_cod):
                if not has_cod:
                    raise ValidationError(_(
                        'Impossible d’autoriser le mode COD : aucune expédition Contre-Remboursement réservée '
                        'couvrant le solde produit n’est rattachée à cette commande.'
                    ))
                target_gate = 'cod_authorized'
            elif norm_mode in ('b2b', 'b2b_credit_approved', 'credit') or (norm_mode == 'auto' and (is_b2b or is_owner)):
                if not is_owner and not is_b2b:
                    raise ValidationError(_(
                        'Seul un Propriétaire Opérationnel peut accorder une sortie à crédit hors compte B2B agréé.'
                    ))
                target_gate = 'b2b_credit_approved'
            else:
                raise ValidationError(_(
                    'Verrou 1 non satisfait : solde restant de %.2f DA sans expédition COD ni accord crédit B2B.'
                ) % rem_due)

            bl._write_guarded(
                {
                    'payment_gate_state': target_gate,
                    'payment_gate_approved_by': self.env.user.id,
                    'payment_gate_approved_at': now_dt,
                },
                _token=_WORKFLOW_TOKEN,
            )
            self.env['alter3d.audit.log'].log_event(
                company=bl.company_id,
                event_code='BL_PAYMENT_GATE_APPROVED',
                summary=f'BL {bl.name} Verrou 1 validé ({target_gate})',
                res_model=bl._name,
                res_id=bl.id,
                details={
                    'bl_ref': bl.name,
                    'payment_gate_state': target_gate,
                    'balance_due': rem_due,
                },
            )
        return True

    def action_approve_payment_gate_auto(self):
        return self.action_approve_payment_gate(mode='auto')

    def action_approve_payment_gate_paid_full(self):
        return self.action_approve_payment_gate(mode='paid_full')

    def action_approve_payment_gate_cod(self):
        return self.action_approve_payment_gate(mode='cod')

    def action_approve_payment_gate_b2b(self):
        return self.action_approve_payment_gate(mode='b2b')

    @api.private
    def _mark_cod_remitted_paid(self):
        """Mark BL payment gate as paid_full when COD remittance arrives or Owner verifies full payment."""
        now_dt = fields.Datetime.now()
        for bl in self:
            bl_sudo = bl.sudo()
            if bl_sudo.state == 'cancelled':
                continue
            bl_sudo._write_guarded(
                {
                    'payment_gate_state': 'paid_full',
                    'payment_gate_approved_by': bl_sudo.payment_gate_approved_by.id or self.env.user.id,
                    'payment_gate_approved_at': bl_sudo.payment_gate_approved_at or now_dt,
                },
                _token=_WORKFLOW_TOKEN,
            )
            if bl_sudo.sale_order_id:
                bl_sudo.sale_order_id._compute_alter3d_payment_status_badge()
        return True

    @api.private
    def _assert_destock_available(self, product, location, qty, lots, Quant, own_reserved=0.0):
        """Lock 2 fails closed: a storable item that cannot leave stock must stop the handover.

        `own_reserved` is what the picking's own move already holds, so it is not counted against itself.
        """
        required = float(qty or 0.0)
        avail = float(Quant._get_available_quantity(product, location)) + float(own_reserved or 0.0)
        if avail + 1e-6 < required:
            raise ValidationError(_(
                'Remise impossible : %(product)s — %(required).2f requis, %(avail).2f disponible en stock.'
            ) % {'product': product.display_name, 'required': required, 'avail': avail})
        if product.tracking != 'none' and not lots:
            has_lot_stock = Quant.search_count([
                ('product_id', '=', product.id),
                ('location_id', 'child_of', location.id),
                ('lot_id', '!=', False),
                ('quantity', '>', 0),
            ])
            if not has_lot_stock:
                raise ValidationError(_(
                    'Remise impossible : aucun lot / numéro de série disponible pour %s.'
                ) % product.display_name)

    @api.private
    def _destock_sale_picking(self, bl, picking, Quant):
        storable_moves = picking.move_ids.filtered(
            lambda m: m.state not in ('done', 'cancel') and getattr(m.product_id, 'is_storable', False)
        )
        for mv in storable_moves:
            self._assert_destock_available(
                mv.product_id, mv.location_id, mv.product_uom_qty, mv.move_line_ids.mapped('lot_id'), Quant,
                own_reserved=sum(mv.move_line_ids.mapped('quantity')),
            )
        picking.action_assign()
        for mv in picking.move_ids.filtered(lambda m: m.state not in ('done', 'cancel')):
            if not mv.move_line_ids:
                lot_id = False
                if mv.product_id.tracking != 'none':
                    q_lot = Quant.search([
                        ('product_id', '=', mv.product_id.id),
                        ('location_id', 'child_of', mv.location_id.id),
                        ('lot_id', '!=', False),
                        ('quantity', '>', 0),
                    ], order='in_date asc, id asc', limit=1)
                    lot_id = q_lot.lot_id.id if q_lot else False
                self.env['stock.move.line'].sudo().create({
                    'move_id': mv.id,
                    'picking_id': picking.id,
                    'company_id': bl.company_id.id,
                    'product_id': mv.product_id.id,
                    'product_uom_id': mv.product_uom.id,
                    'quantity': mv.product_uom_qty,
                    'lot_id': lot_id,
                    'location_id': mv.location_id.id,
                    'location_dest_id': mv.location_dest_id.id,
                })
            else:
                for ml in mv.move_line_ids:
                    if float(ml.quantity or 0.0) <= 0.0:
                        ml.quantity = mv.product_uom_qty
            mv.picked = True
        picking.button_validate()
        if picking.state != 'done':
            raise ValidationError(_(
                'Remise impossible : le transfert %s n’a pas pu être validé (état : %s).'
            ) % (picking.name, picking.state))
        return picking

    @api.private
    def _destock_bl_lines(self, bl, Quant):
        storable_lines = bl.sudo().line_ids.filtered(
            lambda ln: ln.product_id
            and getattr(ln.product_id, 'is_storable', False)
            and float(ln.quantity or 0.0) > 0.0
        )
        if not storable_lines:
            return self.env['stock.picking']
        wh = self.env['stock.warehouse'].sudo().search(
            [('company_id', '=', bl.company_id.id)],
            order='is_alter3d_main_warehouse desc, id asc',
            limit=1,
        )
        if not (wh and wh.lot_stock_id and wh.out_type_id):
            raise ValidationError(_(
                'Remise impossible : aucun entrepôt avec opération de sortie pour la société %s.'
            ) % bl.company_id.display_name)
        resolved_lots = {}
        for ln in storable_lines:
            lot = ln.lot_id
            if ln.product_id.tracking != 'none' and not lot:
                q_lot = Quant.search([
                    ('product_id', '=', ln.product_id.id),
                    ('location_id', '=', wh.lot_stock_id.id),
                    ('lot_id', '!=', False),
                    ('quantity', '>=', float(ln.quantity)),
                ], order='in_date asc, id asc', limit=1)
                lot = q_lot.lot_id if q_lot else False
                if not lot:
                    raise ValidationError(_(
                        'Remise impossible : aucun lot / numéro de série disponible pour %s.'
                    ) % ln.product_id.display_name)
            avail = float(Quant._get_available_quantity(ln.product_id, wh.lot_stock_id, lot_id=lot or None, strict=True))
            if avail + 1e-6 < float(ln.quantity):
                raise ValidationError(_(
                    'Remise impossible : %(product)s — %(required).2f requis, %(avail).2f disponible en stock.'
                ) % {'product': ln.product_id.display_name, 'required': float(ln.quantity), 'avail': avail})
            resolved_lots[ln.id] = lot
        cust_loc = self.env.ref('stock.stock_location_customers')
        Picking = (
            self.env['stock.picking'].sudo().with_company(bl.company_id).with_context(allowed_company_ids=[bl.company_id.id])
        )
        picking = Picking.create({
            'company_id': bl.company_id.id,
            'partner_id': bl.partner_id.id,
            'picking_type_id': wh.out_type_id.id,
            'location_id': wh.lot_stock_id.id,
            'location_dest_id': cust_loc.id,
            'origin': bl.name,
            'move_ids': [
                Command.create({
                    'product_id': ln.product_id.id,
                    'product_uom_qty': ln.quantity,
                    'product_uom': (ln.uom_id or ln.product_id.uom_id).id,
                    'location_id': wh.lot_stock_id.id,
                    'location_dest_id': cust_loc.id,
                    'company_id': bl.company_id.id,
                })
                for ln in storable_lines
            ],
        })
        picking.action_confirm()
        for mv, ln in zip(picking.move_ids, storable_lines):
            mv.move_line_ids.unlink()
            lot_rec = resolved_lots.get(ln.id)
            self.env['stock.move.line'].sudo().create({
                'move_id': mv.id,
                'picking_id': picking.id,
                'company_id': bl.company_id.id,
                'product_id': ln.product_id.id,
                'product_uom_id': (ln.uom_id or ln.product_id.uom_id).id,
                'quantity': ln.quantity,
                'lot_id': lot_rec.id if lot_rec else False,
                'location_id': mv.location_id.id,
                'location_dest_id': mv.location_dest_id.id,
            })
            mv.picked = True
        picking.button_validate()
        if picking.state != 'done':
            raise ValidationError(_(
                'Remise impossible : le transfert %s n’a pas pu être validé (état : %s).'
            ) % (picking.name, picking.state))
        return picking

    def action_validate_handover_and_destock(self):
        """Lock 2: Validate physical handover and destock available storable items inside _authorized_stock_cursor."""
        user = self.env.user
        allowed = (
            self.env.su
            or self.env.uid == SUPERUSER_ID
            or user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
            or user.has_group('alter3d_security.group_alter3d_warehouse')
            or user.has_group('alter3d_security.group_alter3d_shipping')
            or user.has_group('alter3d_security.group_alter3d_production')
            or user.has_group('alter3d_security.group_alter3d_sales')
        )
        if not allowed:
            raise AccessError(_("Votre rôle n'est pas autorisé à valider la remise atelier / déstockage (Verrou 2)."))

        Quant = self.env['stock.quant'].sudo()
        now_dt = fields.Datetime.now()
        for bl in self:
            bl._assert_company_access()
            if bl.state in ('confirmed', 'invoiced', 'cancelled') or bl.handover_gate_state == 'validated':
                raise ValidationError(_(
                    'La remise du Bon de Livraison %s est déjà validée, ou le BL est confirmé, facturé ou annulé.'
                ) % bl.name)
            if bl.payment_gate_state == 'pending':
                raise ValidationError(_(
                    'Remise refusée sur %s : validez d\'abord le Verrou 1 (Règlement, COD expédition ou '
                    'Crédit B2B Propriétaire) avant le déstockage.'
                ) % bl.name)

            validated_picking = bl.sudo().destock_picking_id
            so_sudo = bl.sudo().sale_order_id
            with _authorized_stock_cursor(self.env.cr):
                if so_sudo and 'picking_ids' in so_sudo._fields and so_sudo.picking_ids:
                    for picking in so_sudo.picking_ids.filtered(lambda p: p.state not in ('done', 'cancel')):
                        validated_picking = self._destock_sale_picking(bl, picking, Quant) or validated_picking
                elif not validated_picking:
                    validated_picking = self._destock_bl_lines(bl, Quant)

            update_vals = {
                'handover_gate_state': 'validated',
                'handover_validated_by': self.env.user.id,
                'handover_validated_at': now_dt,
            }
            bl._write_guarded(update_vals, _token=_WORKFLOW_TOKEN)
            if validated_picking:
                bl.sudo()._write_guarded({'destock_picking_id': validated_picking.id}, _token=_WORKFLOW_TOKEN)
            self.env['alter3d.audit.log'].log_event(
                company=bl.company_id,
                event_code='BL_HANDOVER_VALIDATED',
                summary=f'BL {bl.name} Verrou 2 (Remise & Déstockage) validé',
                res_model=bl._name,
                res_id=bl.id,
                details={
                    'bl_ref': bl.name,
                    'destock_picking_id': validated_picking.id if validated_picking else False,
                },
            )
        return True

    def action_confirm_bl(self):
        """Strict 2-lock confirmation gate: BOTH Lock 1 (payment) and Lock 2 (handover/destock) are mandatory."""
        now_dt = fields.Datetime.now()
        for bl in self:
            bl._assert_company_access()
            if bl.state == 'cancelled':
                raise ValidationError(_('Impossible de confirmer un Bon de Livraison annulé.'))
            if bl.payment_gate_state == 'pending':
                raise ValidationError(_(
                    'Confirmation du Bon de Livraison %s refusée : le Verrou 1 (Règlement / COD / Crédit B2B) '
                    'est toujours en attente.'
                ) % bl.name)
            if bl.handover_gate_state != 'validated':
                raise ValidationError(_(
                    'Confirmation du Bon de Livraison %s refusée : le Verrou 2 (Remise atelier & déstockage) '
                    'doit être validé avant confirmation.'
                ) % bl.name)
            if bl.state == 'waiting_gates' or bl.state == 'draft':
                bl._write_guarded(
                    {
                        'state': 'confirmed',
                        'confirmed_by': self.env.user.id,
                        'confirmed_at': now_dt,
                    },
                    _token=_WORKFLOW_TOKEN,
                )
                self.env['alter3d.audit.log'].log_event(
                    company=bl.company_id,
                    event_code='BL_CONFIRMED',
                    summary=f'Bon de Livraison {bl.name} confirmé (2 verrous validés)',
                    res_model=bl._name,
                    res_id=bl.id,
                    details={
                        'bl_ref': bl.name,
                        'payment_gate_state': bl.payment_gate_state,
                        'handover_gate_state': bl.handover_gate_state,
                    },
                )
        return True

    @api.private
    def _return_destocked_items(self):
        """Receive back what Lock 2 shipped out (same lots and quantities) so a cancelled BL leaves zero stock drift."""
        self.ensure_one()
        picking = self.sudo().destock_picking_id
        done_lines = picking.move_line_ids.filtered(lambda ml: float(ml.quantity or 0.0) > 0.0) if picking else False
        if not picking or picking.state != 'done' or not done_lines:
            return self.env['stock.picking']
        wh = picking.picking_type_id.warehouse_id or self.env['stock.warehouse'].sudo().search(
            [('company_id', '=', self.company_id.id)],
            order='is_alter3d_main_warehouse desc, id asc',
            limit=1,
        )
        if not (wh and wh.in_type_id and wh.lot_stock_id):
            raise ValidationError(_('Annulation impossible : aucune opération de réception pour reprendre le stock.'))
        cust_loc = picking.location_dest_id
        with _authorized_stock_cursor(self.env.cr):
            ret = (
                self.env['stock.picking'].sudo().with_company(self.company_id)
                .with_context(allowed_company_ids=[self.company_id.id])
                .create({
                    'company_id': self.company_id.id,
                    'partner_id': self.partner_id.id,
                    'picking_type_id': wh.in_type_id.id,
                    'location_id': cust_loc.id,
                    'location_dest_id': wh.lot_stock_id.id,
                    'origin': _('Retour %s') % self.name,
                    'move_ids': [
                        Command.create({
                            'product_id': ml.product_id.id,
                            'product_uom_qty': ml.quantity,
                            'product_uom': ml.product_uom_id.id,
                            'location_id': cust_loc.id,
                            'location_dest_id': wh.lot_stock_id.id,
                            'company_id': self.company_id.id,
                        })
                        for ml in done_lines
                    ],
                })
            )
            ret.action_confirm()
            for mv, ml in zip(ret.move_ids, done_lines):
                mv.move_line_ids.unlink()
                self.env['stock.move.line'].sudo().create({
                    'move_id': mv.id,
                    'picking_id': ret.id,
                    'company_id': self.company_id.id,
                    'product_id': ml.product_id.id,
                    'product_uom_id': ml.product_uom_id.id,
                    'quantity': ml.quantity,
                    'lot_id': ml.lot_id.id or False,
                    'location_id': mv.location_id.id,
                    'location_dest_id': mv.location_dest_id.id,
                })
                mv.picked = True
            ret.button_validate()
            if ret.state != 'done':
                raise ValidationError(_('Annulation impossible : le retour en stock %s n’a pas pu être validé.') % ret.name)
        return ret

    def action_cancel_bl(self, reason=''):
        """Owner / Manager / Finance cancel a BL; anything Lock 2 already took out of stock is received back."""
        if not (
            self.env.su
            or self.env.uid == SUPERUSER_ID
            or any(self.env.user.has_group(g) for g in _BL_CANCEL_GROUPS)
        ):
            raise AccessError(_('Seul le Propriétaire, le Manager ou la Finance peut annuler un Bon de Livraison.'))
        clean_reason = (reason or '').strip() or 'Annulation BL autorisée'
        for bl in self:
            bl._assert_company_access()
            if bl.state in ('confirmed', 'invoiced'):
                raise ValidationError(_('Un Bon de Livraison confirmé ou facturé ne peut plus être annulé directement.'))
            if bl.state == 'cancelled':
                continue
            previous_state = bl.state
            return_picking = bl._return_destocked_items()
            bl._write_guarded({'state': 'cancelled'}, _token=_WORKFLOW_TOKEN)
            self.env['alter3d.audit.log'].log_event(
                company=bl.company_id,
                event_code='BL_CANCELLED',
                summary=f'BL {bl.name} annulé',
                res_model=bl._name,
                res_id=bl.id,
                details={
                    'bl_ref': bl.name,
                    'reason': clean_reason,
                    'previous_state': previous_state,
                    'return_picking_id': return_picking.id if return_picking else False,
                },
            )
        return True

    @api.model
    @api.private
    def _invoice_line_commands(self, company, bl, ln, sol, taxes, price_unit, line_discount, label):
        """Invoice line command(s) for one BL line.

        A tax-stripped Bon Simplifié bills "tax-included total / quantity" as its unit price, and that unit price
        cannot always multiply back to the total the customer was quoted (3 x 333.34 = 1000.02 for 1000.03). The
        Facture must equal the BL total to the centime, so the gap is placed in the lines and never left to drift.
        """
        qty = float(ln.quantity or 1.0)
        line_vals = {
            'product_id': ln.product_id.id or False,
            'name': label,
            'quantity': qty,
            'price_unit': price_unit,
            'discount': line_discount,
            'tax_ids': [Command.set(taxes.ids)],
        }
        if ln.uom_id:
            line_vals['product_uom_id'] = ln.uom_id.id
        sol_qty = float(sol.product_uom_qty or 0.0) if sol else 0.0
        if not sol or sol_qty <= 0.0:
            return [Command.create(line_vals)]
        line_vals['sale_line_ids'] = [Command.link(sol.id)]
        if taxes:
            return [Command.create(line_vals)]

        target_total = round(float(sol.price_total or 0.0) * qty / sol_qty, 2)
        unit_rounded = round(price_unit, self.env['decimal.precision'].precision_get('Product Price'))
        kept = 1.0 - line_discount / 100.0
        computed = round(qty * unit_rounded * kept, 2)
        if abs(target_total - computed) < 0.005:
            return [Command.create(line_vals)]

        if qty >= 2.0 and float(int(qty)) == qty and line_discount == 0.0:
            # Whole units without a discount: bill all but one unit at the rounded price and the last unit at
            # whatever completes the total (2 x 333.33 + 1 x 333.34 = 1000.00). Both stay tied to the order line.
            last_unit = round(target_total - round((qty - 1.0) * unit_rounded, 2), 2)
            return [
                Command.create(dict(line_vals, quantity=qty - 1.0, price_unit=unit_rounded)),
                Command.create(dict(line_vals, quantity=1.0, price_unit=last_unit)),
            ]

        # Fractional quantity or a discount: keep the real line and add the missing centime(s) as its own line,
        # on the same income account, with no tax and no link to the order line (so nothing is invoiced twice).
        adjust_vals = {
            'name': f'Ajustement arrondi TTC — {ln.description}',
            'quantity': 1.0,
            'price_unit': round(target_total - computed, 2),
            'tax_ids': [Command.set([])],
        }
        if ln.product_id:
            fiscal_pos = self.env['account.fiscal.position'].sudo().with_company(company)._get_fiscal_position(
                bl.partner_id,
            )
            income = ln.product_id.sudo().with_company(company).product_tmpl_id.get_product_accounts(
                fiscal_pos=fiscal_pos,
            )['income']
            if income:
                adjust_vals['account_id'] = income.id
        return [
            Command.create(dict(line_vals, price_unit=unit_rounded)),
            Command.create(adjust_vals),
        ]

    def action_create_facture_from_bl(self, payment_mode=None):
        """Convert 1 BL or a multi-BL batch (Facture Récapitulative) into an account.move Facture.

        Art. 100 Droit de Timbre applies strictly when settled in cash ('cash' -> alter3d_cash_settled=True);
        CCP, BaridiMob, bank transfer, check, and CIB carry 0 DA timbre.
        """
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            if not any(self.env.user.has_group(g) for g in _BL_INVOICING_GROUPS):
                raise AccessError(_(
                    'Accès refusé : seuls le Propriétaire, la Finance, le Manager ou l’équipe Commerciale '
                    'peuvent convertir un Bon de Livraison en Facture.'
                ))
        if not self:
            raise ValidationError(_('Veuillez sélectionner au moins un Bon de Livraison.'))

        companies = self.mapped('company_id')
        if len(companies) != 1:
            raise ValidationError(_('Une facture récapitulative ne peut regrouper que des BL de la même société.'))
        company = companies[0]

        for bl in self:
            bl._assert_company_access()
            if bl.state == 'cancelled':
                raise ValidationError(_('Le Bon de Livraison %s est annulé.') % bl.name)
            if bl.state != 'confirmed':
                if not (len(self) == 1 and bl.invoice_id and bl.invoice_id.state == 'draft' and bl.state == 'invoiced'):
                    raise ValidationError(_(
                        'Le Bon de Livraison %s doit être confirmé (2 verrous validés) avant facturation.'
                    ) % bl.name)
            if bl.invoice_id and bl.invoice_id.state != 'cancel':
                if not (len(self) == 1 and bl.invoice_id.state == 'draft'):
                    raise ValidationError(_(
                        'Le Bon de Livraison %(bl)s est déjà rattaché à la facture %(inv)s.'
                    ) % {'bl': bl.name, 'inv': bl.invoice_id.display_name})

        if len(self.mapped('currency_id')) != 1:
            raise ValidationError(_('Une facture récapitulative ne peut regrouper que des BL dans la même devise.'))
        comm_partners = self.mapped('partner_id.commercial_partner_id')
        if len(comm_partners) != 1:
            raise ValidationError(_(
                'Une Facture Récapitulative ne peut regrouper que des Bons de Livraison du même client.'
            ))

        first_bl = self[0]
        raw_mode = payment_mode
        if not raw_mode and len(self) > 1:
            modes = set(self.mapped('settlement_mode'))
            if 'cash' in modes and len(modes) > 1:
                raise ValidationError(_(
                    'Ces BL mélangent règlement en espèces et autres modes : indiquez le mode de règlement de la facture.'
                ))
        if not raw_mode:
            raw_mode = first_bl.settlement_mode
            if not raw_mode and first_bl.sale_order_id:
                ver_pays = first_bl.sudo().sale_order_id.alter3d_payment_ids.filtered(lambda p: p.state == 'verified')
                if ver_pays:
                    raw_mode = ver_pays[0].method
        eff_mode = (raw_mode or 'bank').strip().lower()
        is_cash = eff_mode in ('cash', 'especes', 'espece', 'espèces', 'espèce')
        valid_modes = {'cash', 'ccp', 'baridimob', 'bank', 'check', 'cib'}
        stored_mode = 'cash' if is_cash else (eff_mode if eff_mode in valid_modes else 'bank')

        # Reuse auto-created Proforma draft invoice when converting a single BL that already points to one
        if len(self) == 1 and first_bl.invoice_id and first_bl.invoice_id.state == 'draft':
            inv = first_bl.invoice_id
            inv.sudo().write({'alter3d_cash_settled': is_cash})
            first_bl._write_guarded(
                {'state': 'invoiced', 'settlement_mode': stored_mode},
                _token=_WORKFLOW_TOKEN,
            )
            return inv

        doc_mode = 'facture_officielle' if company._alter3d_official_ready() else 'bon_simplifie'
        allowed_rates = company._alter3d_allowed_vat_rates()
        BLLine = self.env['alter3d.bon.livraison.line']
        inv_lines = []
        for bl in self:
            for ln in bl.line_ids:
                sol = ln.sudo().sale_line_id
                taxes = self.env['account.tax'].browse()
                price_unit = float(ln.price_unit or 0.0)
                line_discount = float(ln.discount or 0.0)
                if sol:
                    price_unit, line_discount = BLLine._pricing_from_sale_line(sol)
                    sol_taxes = sol.tax_ids.filtered(
                        lambda t: t.company_id == company
                        and (t.amount_type != 'percent' or t.amount in allowed_rates)
                    )
                    if sol_taxes and doc_mode == 'facture_officielle':
                        taxes = sol_taxes
                        price_unit = float(sol.price_unit or 0.0)
                label = f'[{bl.name}] {ln.description}' if len(self) > 1 else ln.description
                inv_lines.extend(self._invoice_line_commands(
                    company, bl, ln, sol, taxes, price_unit, line_discount, label,
                ))

        origin_str = ', '.join(self.mapped('name'))
        recap_note = (
            f'Facture récapitulative regroupant : {origin_str}'
            if len(self) > 1
            else f'Suivant Bon de Livraison {first_bl.name}'
        )
        move_vals = {
            'move_type': 'out_invoice',
            'company_id': company.id,
            'partner_id': first_bl.partner_id.id,
            'currency_id': first_bl.currency_id.id,
            'invoice_date': fields.Date.context_today(self),
            'invoice_origin': origin_str,
            'alter3d_doc_mode': doc_mode,
            'alter3d_cash_settled': is_cash,
            'doc_custom_obs_1': recap_note if len(self) > 1 else False,
            'invoice_line_ids': inv_lines,
        }
        move = self.env['account.move'].sudo().with_company(company).create(move_vals)
        for bl in self:
            bl._write_guarded(
                {
                    'state': 'invoiced',
                    'settlement_mode': stored_mode,
                },
                _token=_WORKFLOW_TOKEN,
            )
            bl.sudo()._write_guarded({'invoice_id': move.id}, _token=_WORKFLOW_TOKEN)
        self.env['alter3d.audit.log'].log_event(
            company=company,
            event_code='BL_FACTURE_CREATED',
            summary=f'Facture {move.display_name} créée depuis BL ({origin_str})',
            res_model='account.move',
            res_id=move.id,
            details={
                'bl_refs': self.mapped('name'),
                'is_recapitulative': len(self) > 1,
                'payment_mode': stored_mode,
                'alter3d_cash_settled': is_cash,
            },
        )
        return self.env['account.move'].browse(move.id)

    def action_download_brand_pdf(self):
        self.ensure_one()
        self._assert_company_access()
        return self.env.ref('alter3d_sales.action_report_bon_livraison_a4').report_action(self)

    def action_open_email_draft_wizard(self):
        self.ensure_one()
        self._assert_company_access()
        return self.env['alter3d.document.email.draft.wizard']._open_for_record(self)

    def action_queue_whatsapp_pdf_approval(self):
        self.ensure_one()
        self._assert_company_access()
        if 'alter3d.whatsapp.message' not in self.env:
            raise UserError(_("Le module WhatsApp Alter 3D Print n'est pas installé."))
        pdf_bytes, filename, _xmlid = _render_brand_pdf_bytes_for_record(self.env, self)
        caption = f'Bon de Livraison {self.name} — Alter 3D Print'
        msg = self.env['alter3d.whatsapp.message'].queue_pdf_for_owner_approval(
            company=self.company_id,
            partner=self.partner_id,
            pdf_bytes=pdf_bytes,
            filename=filename,
            caption=caption,
            sale_order=self.sale_order_id or False,
            shipment=False,
            bon_livraison_ref=self.name or '',
        )
        return {
            'type': 'ir.actions.act_window',
            'name': _('Approbation WhatsApp (Propriétaire)'),
            'res_model': 'alter3d.whatsapp.message',
            'res_id': msg.id,
            'view_mode': 'form',
            'target': 'current',
        }


_LINES_LOCKED_MSG = (
    "Les lignes d'un Bon de Livraison sont figées dès que le Verrou 1 est validé, "
    "ou si le BL est confirmé, facturé ou annulé (RC-2)."
)


class Alter3dBonLivraisonLine(models.Model):
    _name = 'alter3d.bon.livraison.line'
    _description = 'Ligne de Bon de Livraison Alter 3D Print'
    _inherit = ['alter3d.company.validator.mixin']
    _check_company_auto = True
    _order = 'sequence asc, id asc'

    sequence = fields.Integer(default=10)
    bl_id = fields.Many2one(
        'alter3d.bon.livraison',
        string='Bon de Livraison',
        required=True,
        index=True,
        ondelete='cascade',
    )
    company_id = fields.Many2one(
        'res.company',
        related='bl_id.company_id',
        store=True,
        readonly=True,
        index=True,
    )
    currency_id = fields.Many2one(
        'res.currency',
        related='bl_id.currency_id',
        store=True,
        readonly=True,
    )
    sale_line_id = fields.Many2one(
        'sale.order.line',
        string='Ligne Commande',
        ondelete='restrict',
        check_company=True,
        readonly=True,
        copy=False,
        index=True,
    )
    product_id = fields.Many2one(
        'product.product',
        string='Article / Pièce',
        check_company=True,
        ondelete='restrict',
    )
    lot_id = fields.Many2one(
        'stock.lot',
        string='Lot / N° Série',
        check_company=True,
        ondelete='restrict',
    )
    description = fields.Char(string='Désignation', required=True)
    uom_id = fields.Many2one('uom.uom', string='Unité')
    quantity = fields.Float(string='Quantité', digits=(12, 2), required=True, default=1.0)
    price_unit = fields.Monetary(string='Prix Unit. (DA)', currency_field='currency_id', default=0.0)
    discount = fields.Float(string='Remise (%)', digits='Discount', default=0.0, readonly=True)
    subtotal = fields.Monetary(
        string='Montant (DA)',
        currency_field='currency_id',
        compute='_compute_subtotal',
        store=True,
    )

    @api.model
    def _sale_line_uom(self, sale_line):
        return getattr(sale_line, 'product_uom_id', False) or getattr(sale_line, 'product_uom', False) or self.env['uom.uom']

    @api.model
    def _pricing_from_sale_line(self, sale_line):
        """Tax-included unit price before discount, and the discount %, exactly as the order line prices them."""
        discount = float(sale_line.discount or 0.0)
        if not sale_line.tax_ids:
            # Nothing to strip: the order line's own unit price is already exact. Dividing the total by the
            # quantity would only add a rounding error (3 x 333.33 = 999.99 for a 1000.00 line).
            return float(sale_line.price_unit or 0.0), discount
        qty = float(sale_line.product_uom_qty or 0.0)
        kept = 1.0 - discount / 100.0
        if qty > 0.0 and kept > 0.0:
            return round(float(sale_line.price_total or 0.0) / (qty * kept), 2), discount
        return float(sale_line.price_unit or 0.0), discount

    @api.depends('quantity', 'price_unit', 'discount', 'sale_line_id')
    def _compute_subtotal(self):
        for ln in self:
            net = float(ln.quantity or 0.0) * float(ln.price_unit or 0.0) * (1.0 - float(ln.discount or 0.0) / 100.0)
            sol = ln.sudo().sale_line_id
            if sol and sol.product_uom_qty:
                net = float(sol.price_total or 0.0) * float(ln.quantity or 0.0) / float(sol.product_uom_qty)
            ln.subtotal = round(net, 2)

    @api.constrains('quantity')
    def _check_quantity_positive(self):
        for ln in self:
            if float_compare(ln.quantity, 0.0, precision_digits=2) <= 0:
                raise ValidationError(_('La quantité d’une ligne de Bon de Livraison doit être strictement positive.'))

    @api.constrains('quantity', 'sale_line_id', 'bl_id')
    def _check_quantity_within_order_line(self):
        for ln in self.sudo().filtered('sale_line_id'):
            sol = ln.sale_line_id
            active = self.sudo().search([('sale_line_id', '=', sol.id), ('bl_id.state', '!=', 'cancelled')])
            if float_compare(
                sum(active.mapped('quantity')), sol.product_uom_qty, precision_digits=2,
            ) > 0:
                raise ValidationError(_(
                    'Quantité refusée sur « %(line)s » : le total livré dépasserait les %(qty).2f commandés.'
                ) % {'line': ln.description, 'qty': float(sol.product_uom_qty)})

    @api.private
    def _is_privileged_editor(self):
        user = self.env.user
        return self.env.su or any(user.has_group(g) for g in _BL_LINE_PRIVILEGED_GROUPS)

    @api.model
    def _expected_from_sale_line(self, sale_line):
        gross, discount = self._pricing_from_sale_line(sale_line)
        return {
            'product_id': sale_line.product_id.id or False,
            'price_unit': gross,
            'discount': discount,
            'uom_id': self._sale_line_uom(sale_line).id or False,
        }

    @api.private
    def _assert_matches_sale_line(self, vals, current=None):
        """A line tied to an order line can never diverge from it: edit the Devis instead."""
        current = current or self.browse()
        sol = self.env['sale.order.line'].sudo().browse(
            vals.get('sale_line_id') or current.sale_line_id.id or 0
        )
        if not sol.exists():
            return
        expected = self._expected_from_sale_line(sol)
        for fname, want in expected.items():
            value = vals.get(fname, current[fname] if current else want)
            value = value.id if hasattr(value, 'id') else value
            if fname in ('price_unit', 'discount'):
                same = float_compare(float(value or 0.0), float(want or 0.0), precision_digits=2) == 0
            else:
                same = (value or False) == (want or False)
            if not same:
                raise AccessError(_(
                    'Une ligne de Bon de Livraison liée à la commande suit exactement le Devis '
                    '(article, prix, remise, unité) : corrigez le Devis avant sa confirmation.'
                ))

    @api.model_create_multi
    def create(self, vals_list):
        BL = self.env['alter3d.bon.livraison'].sudo()
        vals_list = [dict(vals) for vals in vals_list]
        for vals in vals_list:
            if vals.get('bl_id'):
                parent_bl = BL.browse(vals['bl_id'])
                if parent_bl.exists() and not parent_bl._lines_editable():
                    raise AccessError(_LINES_LOCKED_MSG)
            if vals.get('sale_line_id'):
                sol_defaults = self._expected_from_sale_line(self.env['sale.order.line'].sudo().browse(vals['sale_line_id']))
                for fname, want in sol_defaults.items():
                    vals.setdefault(fname, want)
            if not self.env.su:
                if not self._is_privileged_editor():
                    raise AccessError(_(
                        'Seul le Propriétaire ou le Manager peut ajouter une ligne à un Bon de Livraison ; '
                        'les lignes viennent de la commande.'
                    ))
                if vals.get('sale_line_id'):
                    parent_order = BL.browse(vals.get('bl_id') or 0).sale_order_id
                    sol = self.env['sale.order.line'].sudo().browse(vals['sale_line_id'])
                    if sol.order_id != parent_order:
                        raise AccessError(_('Cette ligne de commande n’appartient pas à la commande de ce BL.'))
                    self._assert_matches_sale_line(vals)
        lines = super().create(vals_list)
        if not lines.bl_id._lines_editable():
            raise AccessError(_LINES_LOCKED_MSG)
        return lines

    def _assert_line_links_unchanged(self, vals):
        """A line stays on its BL and on its order line; both links are set at creation only."""
        for ln in self.sudo():
            if 'bl_id' in vals and (vals['bl_id'] or False) != (ln.bl_id.id or False):
                raise AccessError(_('Une ligne de Bon de Livraison ne peut pas être déplacée vers un autre BL.'))
            if 'sale_line_id' in vals and (vals['sale_line_id'] or False) != (ln.sale_line_id.id or False):
                raise AccessError(_(
                    'Le rattachement d’une ligne de Bon de Livraison à une ligne de commande '
                    'ne peut être défini qu’à la création.'
                ))

    def write(self, vals):
        if not self.bl_id._lines_editable():
            raise AccessError(_LINES_LOCKED_MSG)
        if not self.env.su and {'bl_id', 'sale_line_id'} & vals.keys():
            self._assert_line_links_unchanged(vals)
        if vals.get('bl_id'):
            target_bl = self.env['alter3d.bon.livraison'].sudo().browse(vals['bl_id'])
            if target_bl.exists() and not target_bl._lines_editable():
                raise AccessError(_LINES_LOCKED_MSG)
        if not self.env.su and _BL_LINE_PRICING_FIELDS & set(vals):
            privileged = self._is_privileged_editor()
            for ln in self.sudo():
                order_bound = bool(ln.sale_line_id or ln.bl_id.sale_order_id)
                if order_bound and not privileged:
                    raise AccessError(_(
                        'Le prix, la remise, l’article et l’unité d’une ligne de Bon de Livraison '
                        'viennent du Devis : seul le Propriétaire ou le Manager peut intervenir.'
                    ))
                if ln.sale_line_id:
                    if {'sale_line_id', 'bl_id'} & set(vals) and any(
                        (vals.get(k) or False) != (ln[k].id or False) for k in ('sale_line_id', 'bl_id') if k in vals
                    ):
                        raise AccessError(_('Une ligne de Bon de Livraison ne peut pas changer de commande ni de BL.'))
                    self._assert_matches_sale_line(vals, current=ln)
        res = super().write(vals)
        if not self.bl_id._lines_editable():
            raise AccessError(_LINES_LOCKED_MSG)
        return res

    def unlink(self):
        if not self.bl_id._lines_editable():
            raise AccessError(_LINES_LOCKED_MSG)
        if not self.env.su and not self._is_privileged_editor() and self.sudo().filtered('sale_line_id'):
            raise AccessError(_('Une ligne de Bon de Livraison issue de la commande ne peut pas être supprimée.'))
        return super().unlink()


class AccountMoveCommercialBadgesAndOutbound(models.Model):
    _inherit = 'account.move'

    alter3d_source_bl_ids = fields.One2many(
        'alter3d.bon.livraison',
        'invoice_id',
        string='Bons de Livraison sources',
    )
    alter3d_payment_status_badge = fields.Selection(
        selection=[
            ('unpaid', 'Non payé'),
            ('partial', 'Partiellement réglé'),
            ('paid', 'Payé'),
        ],
        string='Statut Règlement',
        compute='_compute_alter3d_move_payment_status_badge',
        store=True,
    )

    @api.depends('state', 'payment_state', 'amount_total', 'amount_residual', 'move_type')
    def _compute_alter3d_move_payment_status_badge(self):
        for move in self:
            move_sudo = move.sudo()
            total = abs(float(move_sudo.amount_total or 0.0))
            residual = abs(float(move_sudo.amount_residual or 0.0))
            if move_sudo.payment_state in ('paid', 'in_payment') or (
                move_sudo.state == 'posted' and total > 0.009 and residual <= 0.009
            ):
                move.alter3d_payment_status_badge = 'paid'
            elif move_sudo.payment_state == 'partial' or (
                move_sudo.state == 'posted' and total > 0.009 and residual + 0.009 < total
            ):
                move.alter3d_payment_status_badge = 'partial'
            else:
                move.alter3d_payment_status_badge = 'unpaid'

    def action_download_brand_pdf(self):
        self.ensure_one()
        return self.env.ref('alter3d_sales.action_report_brand_facture_svg_a4').report_action(self)

    def action_open_email_draft_wizard(self):
        self.ensure_one()
        return self.env['alter3d.document.email.draft.wizard']._open_for_record(self)

    def action_queue_whatsapp_pdf_approval(self):
        self.ensure_one()
        if 'alter3d.whatsapp.message' not in self.env:
            raise UserError(_("Le module WhatsApp Alter 3D Print n'est pas installé."))
        pdf_bytes, filename, _xmlid = _render_brand_pdf_bytes_for_record(self.env, self)
        doc_ref = self.name if (self.name and self.name != '/') else 'Brouillon'
        caption = f'Facture {doc_ref} — Alter 3D Print'
        sale_orders = self.invoice_line_ids.mapped('sale_line_ids.order_id')
        bl_refs = ', '.join(self.alter3d_source_bl_ids.mapped('name'))
        msg = self.env['alter3d.whatsapp.message'].queue_pdf_for_owner_approval(
            company=self.company_id,
            partner=self.partner_id,
            pdf_bytes=pdf_bytes,
            filename=filename,
            caption=caption,
            sale_order=sale_orders[:1] if sale_orders else False,
            shipment=False,
            bon_livraison_ref=bl_refs or '',
        )
        return {
            'type': 'ir.actions.act_window',
            'name': _('Approbation WhatsApp (Propriétaire)'),
            'res_model': 'alter3d.whatsapp.message',
            'res_id': msg.id,
            'view_mode': 'form',
            'target': 'current',
        }
