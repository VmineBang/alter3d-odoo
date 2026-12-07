{
    'name': 'ALTER3D Sales (Devis, Pricing, Payments, A4/A6 PDFs)',
    'version': '19.0.1.0.1',
    'category': 'Sales',
    'summary': 'Quote versions, pricing floor, cost hiding, Owner-verified payments, B2B credit and A4/A6 documents',
    'description': """
ALTER3D ERP Phase 4 Commercial Module (Odoo 19.0 Community, LGPL-3).
Implements:
- R-13: free draft edits, automatic V1/V2/V3 snapshots on Send/Approve, 1-click cancel with Price / No reply / Mistake tag
- Pricing floor and hidden cost guard (field-level groups protect fields_get, read and _read_group)
- R-14: 1-click Owner verification of CCP/BaridiMob/Cash, walk-in prepay and trusted B2B credit limit with Owner hold release
- R-22 / R-06: ready A4 and A6 QWeb templates with Bon Simplifie / Facture Officielle toggle and Code128 barcode
""",
    'author': 'ALTER3D',
    'license': 'LGPL-3',
    'depends': [
        'alter3d_finance',
        'alter3d_files',
        'sale_management',
    ],
    'data': [
        'security/alter3d_sales_security.xml',
        'security/ir.model.access.csv',
        'data/alter3d_sales_data.xml',
        'report/alter3d_sales_reports.xml',
        'report/alter3d_sales_report_templates.xml',
        'views/sale_order_views.xml',
        'views/sale_payment_views.xml',
        'views/bon_livraison_views.xml',
        'views/email_draft_views.xml',
        'views/alter3d_sales_menus.xml',
    ],
    'installable': True,
    'application': True,
}
