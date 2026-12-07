from odoo import fields, models


class AccountJournal(models.Model):
    """Custody classification for cash, petty cash, CCP, BaridiMob and bank journals."""

    _inherit = 'account.journal'

    alter3d_custody_type = fields.Selection(
        selection=[
            ('cash_main', 'Main Cash (Caisse)'),
            ('petty_cash', 'Petty Cash'),
            ('ccp', 'CCP'),
            ('baridimob', 'BaridiMob'),
            ('bank', 'Bank'),
        ],
        string='ALTER3D Custody Type',
        copy=False,
        index='btree_not_null',
    )

    _alter3d_custody_company_uniq = models.Constraint(
        'unique (company_id, alter3d_custody_type)',
        'Only one journal per custody type is allowed in each company.',
    )
