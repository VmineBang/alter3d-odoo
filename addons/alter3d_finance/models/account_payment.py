from odoo import _, models


class AccountPayment(models.Model):
    """OQ-04 / R-11: large outbound payouts can only be posted by an Operational Owner."""

    _inherit = 'account.payment'

    def action_post(self):
        settings = self.env['alter3d.security.settings']
        for payment in self.filtered(lambda p: p.state == 'draft' and p.payment_type == 'outbound'):
            company = payment.company_id
            amount_cc = payment.currency_id._convert(
                payment.amount, company.currency_id, company, payment.date or payment.create_date,
            )
            if amount_cc >= company.alter3d_po_owner_threshold:
                settings._assert_operational_owner(company)
        return super().action_post()
