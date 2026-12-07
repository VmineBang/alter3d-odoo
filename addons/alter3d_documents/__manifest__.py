{
    'name': 'ALTER3D Documents, Intake Custody, Product Media & Mold Calculators',
    'version': '19.0.1.0.0',
    'category': 'Operations/Documents',
    'summary': 'Editable FR/AR A4/A6/Label Layouts, Barcode Handover, Client Piece Bon de Reception/Sortie, Product Media Gallery, PRO-10/11 Shot-Life & CACQE QR, MOLD-CALC-01',
    'description': """
ALTER3D ERP Phase 14 Documents, Custody & Tooling Labels Module (Odoo 19.0 Community, LGPL-3).
Implements:
- P14-01..P14-04 & R-22: Editable FR/AR A4/A6/Thermal Label layout manager with HTML/URI sanitization, official fiscal gate, and render health check
- P14-05 & R-06: Audited barcode handover wizard with Owner/Manager 1-click damaged-sticker override
- INTAKE-01: Customer-first Client Physical Piece Custody (ALTER-PCS-000001), intake photos, CAD/order/master links, Bon de Reception (A4/A6) & configurable Bon / Etat de Sortie
- PRODUCT-MEDIA-01: 1 cover + unlimited ordered product gallery images/videos & alter3d_web_publish_ready flag
- PRO-10 & PRO-11: Mold Tooling 80% shot-life alerts, shrinkage tracking & fail-closed CACQE Food-Grade QR Label
- MOLD-CALC-01: Dual Weight Wizard (L x W x H shell approx +/-15-25% vs .STL/.3MF CAD mesh cm3 x density 98-99%)
""",
    'author': 'ALTER3D',
    'license': 'LGPL-3',
    'depends': [
        'purchase',
        'alter3d_sales',
        'alter3d_molds',
        'alter3d_shipping',
        'alter3d_candles',
    ],
    'data': [
        'security/documents_security.xml',
        'security/ir.model.access.csv',
        'data/documents_data.xml',
        'report/documents_reports.xml',
        'report/documents_report_templates.xml',
        'data/documents_seed_layouts.xml',
        'views/documents_views.xml',
    ],
    'installable': True,
    'application': True,
}
