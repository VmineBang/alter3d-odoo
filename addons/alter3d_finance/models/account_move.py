from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


class AccountMove(models.Model):
    """PA-04 / FIN-02 / R-22: fiscal-mode gates, document mode, Timbre helper and immutable posted entries."""

    _inherit = 'account.move'

    alter3d_doc_mode = fields.Selection(
        selection=[
            ('bon_simplifie', 'Bon Simplifié / Privé'),
            ('facture_officielle', 'Facture Officielle'),
        ],
        string='Document Mode',
        default=lambda self: self._alter3d_default_doc_mode(),
        copy=True,
        tracking=True,
        help='R-22: 1-click toggle between a private simplified slip and an official invoice.',
    )
    alter3d_cash_settled = fields.Boolean(string='Settled in Cash', copy=False)
    alter3d_timbre_due = fields.Monetary(
        string='Droit de Timbre (info)',
        currency_field='company_currency_id',
        compute='_compute_alter3d_timbre_due',
    )

    @api.model
    @api.private
    def _alter3d_default_doc_mode(self):
        company = self.env.company
        return 'facture_officielle' if company._alter3d_official_ready() else 'bon_simplifie'

    @api.depends('alter3d_cash_settled', 'amount_total_signed', 'company_id.alter3d_fiscal_mode',
                 'company_id.alter3d_timbre_enabled', 'move_type')
    def _compute_alter3d_timbre_due(self):
        for move in self:
            due = 0.0
            if (
                move.alter3d_cash_settled
                and move.move_type in ('out_invoice', 'out_refund')
                and move.alter3d_doc_mode == 'facture_officielle'
            ):
                due = move.company_id._alter3d_timbre_amount(abs(move.amount_total_signed))
            move.alter3d_timbre_due = due

    @api.constrains('alter3d_doc_mode', 'company_id', 'move_type')
    def _check_alter3d_doc_mode(self):
        for move in self:
            if (
                move.move_type in ('out_invoice', 'out_refund')
                and move.alter3d_doc_mode == 'facture_officielle'
                and not move.company_id._alter3d_official_ready()
            ):
                raise ValidationError(_(
                    'Facture Officielle requires an official fiscal mode and the company RC, NIF, NIS and AI.'
                ))

    @api.private
    def _alter3d_check_vat_mode(self):
        """FIN-02: only the Réel regime may post customer invoices carrying non-zero sale taxes."""
        for move in self:
            if move.move_type not in ('out_invoice', 'out_refund'):
                continue
            allowed = move.company_id._alter3d_allowed_vat_rates()
            for line in move.invoice_line_ids.filtered(lambda ln: ln.display_type == 'product'):
                for tax in line.tax_ids:
                    if tax.amount_type == 'percent' and tax.amount not in allowed:
                        raise ValidationError(_(
                            'Fiscal mode %(mode)s forbids charging TVA at %(rate)s%% on customer invoices.'
                        ) % {'mode': move.company_id.alter3d_fiscal_mode, 'rate': tax.amount})

    @api.private
    def _alter3d_check_bill_owner_gate(self):
        """D-5 / B1: a bill at or above the threshold without a linked order needs an Operational Owner."""
        settings = self.env['alter3d.security.settings']
        for move in self:
            if move.move_type != 'in_invoice':
                continue
            threshold = move.company_id.alter3d_po_owner_threshold
            if abs(move.amount_total_signed) < threshold:
                continue
            if any(line.purchase_line_id for line in move.invoice_line_ids):
                continue
            settings._assert_operational_owner(move.company_id)

    def _post(self, soft=True):
        to_post = self.filtered(lambda m: m.state == 'draft')
        to_post._alter3d_check_vat_mode()
        to_post._alter3d_check_bill_owner_gate()
        return super()._post(soft=soft)

    def button_draft(self):
        if any(move.state == 'posted' for move in self):
            raise UserError(_('Posted entries are immutable: create a reversal (credit note or reversing entry) instead.'))
        return super().button_draft()

    def write(self, vals):
        if vals.get('state') in ('draft', 'cancel') and any(move.state == 'posted' for move in self):
            raise AccessError(_('Posted entries are immutable and cannot be reset or cancelled; reverse them instead.'))
        return super().write(vals)

    def unlink(self):
        if any(move.posted_before or move.state == 'posted' for move in self):
            raise AccessError(_('Posted entries can never be deleted; reverse them instead.'))
        return super().unlink()
