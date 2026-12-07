{
    'name': 'ALTER3D Worldwide Export & Customs Compliance Hub',
    'version': '19.0.1.0.0',
    'category': 'Inventory/Delivery',
    'summary': 'EXPORT-01 International Export Dossiers, ICC Incoterms, HS Codes, Bank Domiciliation, Transitaire & Mandatory Customs Compliance Gate',
    'description': """
ALTER3D ERP Phase 24 Worldwide Export & Customs Compliance Module (Odoo 19.0 Community, LGPL-3).
Implements:
- EXPORT-01: International shipment & customs compliance dossier (alter3d.export.dossier)
- ICC 2020 Incoterms (EXW, FOB, CPT, CIF, DAP, DDP), foreign currency billing & HS/SH tariff classification (8485.20, 3916.90, 3926.90, 3406.00)
- Algerian export bank domiciliation, transitaire agréé, Certificate of Origin, Commercial Export Invoice, Packing List & CACQE/MSDS compliance gate
- Guarded workflow (draft -> docs_verified -> customs_cleared -> shipped_abroad) strictly refusing customs_cleared when mandatory export documents are incomplete
""",
    'author': 'Alter 3D Print',
    'license': 'LGPL-3',
    'depends': [
        'alter3d_core',
        'alter3d_security',
        'alter3d_sales',
        'alter3d_finance',
        'alter3d_documents',
    ],
    'data': [
        'security/export_security.xml',
        'security/ir.model.access.csv',
        'data/export_data.xml',
        'views/export_views.xml',
    ],
    'installable': True,
    'application': True,
}
