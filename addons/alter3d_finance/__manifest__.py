{
    'name': 'ALTER3D Finance (SCF / PA-04, Petty Cash, Inter-Company, Halal)',
    'version': '19.0.1.0.0',
    'category': 'Accounting/Localizations',
    'summary': 'Algerian SCF fix-ups, fiscal modes, Timbre/TAP, petty cash, PO gates, inter-company and Halal financing',
    'description': """
ALTER3D ERP Phase 3 Finance Module (Odoo 19.0 Community, LGPL-3).
Implements:
- PA-04 / FIN-02: l10n_dz SCF fix-ups (411 / 4191 / 401), fiscal-mode TVA gate, Timbre fiscal helper, TAP toggle
- R-11: configurable petty-cash limit and Owner-approved purchase orders / payouts from 100,000 DA
- R-12: two clean inter-company buttons (loan and matching bill/invoice) with balanced entries on both companies
- LEGAL-01: Halal financing schedules (Murabaha, Ijara Mountahiya Bittamlik) with zero Riba
- Custody journals (cash, petty cash, CCP, BaridiMob, bank), immutable posted entries and role-scoped balance hiding
""",
    'author': 'ALTER3D',
    'license': 'LGPL-3',
    'depends': [
        'alter3d_core',
        'alter3d_security',
        'alter3d_contacts',
        'alter3d_inventory',
        'account',
        'purchase',
        'purchase_stock',
        'l10n_dz',
    ],
    'data': [
        'security/alter3d_finance_security.xml',
        'security/ir.model.access.csv',
        'data/alter3d_finance_data.xml',
        'views/res_company_views.xml',
        'views/account_move_views.xml',
        'views/purchase_order_views.xml',
        'views/petty_cash_views.xml',
        'views/intercompany_views.xml',
        'views/halal_contract_views.xml',
        'views/alter3d_finance_menus.xml',
    ],
    'installable': True,
    'application': True,
}
