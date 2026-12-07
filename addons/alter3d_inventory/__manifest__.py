{
    'name': 'ALTER3D Inventory, Barcodes & 2-Step Stock',
    'version': '19.0.1.0.0',
    'category': 'Inventory/Inventory',
    'summary': 'Company-owned products/categories/lots, ALTER-000001 barcodes, 1 WH + 4 zones, 2-step Owner stock posting, cost hiding, and food-grade certs',
    'description': """
ALTER3D ERP Phase 2 Inventory & Masters Module (Odoo 19.0 Community, LGPL-3).
Implements:
- P2-04..P2-07 / R-05: Company-owned product templates, variants, categories, and lots (editable while 0 tx, locked on first tx)
- R-06: ALTER-000001 company-scoped barcode registry, scanner lookup, and logged Owner/Manager override
- R-07: Native CSV/XLSX import guardrails via load()
- R-08 / R-09 / FD-3 / F-04a: 1 Main Warehouse + 4 internal zones (Stock, Open Spools, Scrap, Quarantine), 2-step stock requests, negative stock refusal, and D-4 Option A production move hook
- B-01 / B-04: Cost-hiding across fields_get, read(), _read_group(), formatted_read_group(), and search()
- LEGAL-01: Food-contact (Alimentaire / CACQE) traceability on products and stock.lot
""",
    'author': 'ALTER3D',
    'license': 'LGPL-3',
    'depends': [
        'alter3d_contacts',
        'stock',
        'stock_account',
        'barcodes',
    ],
    'data': [
        'security/alter3d_inventory_security.xml',
        'security/ir.model.access.csv',
        'data/alter3d_inventory_data.xml',
        'views/product_views.xml',
        'views/stock_views.xml',
    ],
    'installable': True,
    'application': False,
}
