{
    'name': 'ALTER3D BI Dashboards, Financial Analytics & PRO-08 Fake-COD Scorer',
    'version': '19.0.1.0.0',
    'category': 'Reporting',
    'summary': 'Reconciled Workshop Operational BI, Strict Financial & Consolidated Multi-Company BI, Annual Objectives & PRO-08 Fake-COD / Retour Risk Scorer',
    'description': """
ALTER3D ERP Phase 15 Reporting, Analytics & Risk Scoring Module (Odoo 19.0 Community, LGPL-3).
Implements:
- P15-01..P15-06: Real-table reconciled KPI Snapshots & Company Objectives across Workshop Operational vs Financial vs Consolidated Multi-Company views
- Strict Financial BI Privacy (alter3d.bi.financial.privacy.mixin): blocks Sales, Operator, Warehouse, Shipping, Technician, Manager across fields_get, read, _search, _read_group and private helpers
- Customer Profitability, Channel vs Separate Customer First Source, and PRO-05 Dual Off-Books vs 19% TVA + Timbre Margins
- PRO-08: Fake-COD & Retour Risk Scorer tracking customer + company-scoped wilaya/commune return ratios with deposit/Owner hold gate
""",
    'author': 'ALTER3D',
    'license': 'LGPL-3',
    'depends': [
        'alter3d_documents',
        'alter3d_whatsapp',
    ],
    'data': [
        'security/analytics_security.xml',
        'security/ir.model.access.csv',
        'data/analytics_data.xml',
        'views/analytics_views.xml',
    ],
    'installable': True,
    'application': True,
}
