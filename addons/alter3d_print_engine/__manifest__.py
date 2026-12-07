{
    'name': 'ALTER3D 3D Print Engine & Costing',
    'version': '19.0.1.0.0',
    'category': 'Manufacturing',
    'summary': 'Phase 5 3D print quoting/costing engine, job vs physical attempt model, repeat print, QC, and handover',
    'description': """
ALTER3D ERP Phase 5 3D Print Costing & Job Engine (Odoo 19.0 Community, LGPL-3).
Implements:
- P5-01..P5-08: Print Job vs physical Print Attempt state model, failure/reprint chains, post-processing, and mandatory QC Pass gate
- P5-04 / B-01 / B-04: Transparent quoting & costing engine mapped to sale.order lines while blocking internal cost/margin access for Sales & Printer Operators across fields_get, read, _read_group, and search
- R-15: Simple Job Type dropdown (Customer / Internal / Mold Master / Prototype), multi-part assembly breakdown linked to alter3d_files versions, and 1-click Repeat Approved Print
- PA-04 / D-6 & Unpaid Hold: Partial/full/multi-order pickup records and Owner-only unpaid pay-later hold disposition
""",
    'author': 'ALTER3D',
    'license': 'LGPL-3',
    'depends': [
        'alter3d_sales',
        'alter3d_files',
        'mrp',
    ],
    'data': [
        'security/print_engine_security.xml',
        'security/ir.model.access.csv',
        'data/print_engine_data.xml',
        'views/print_engine_views.xml',
    ],
    'installable': True,
    'application': True,
}
