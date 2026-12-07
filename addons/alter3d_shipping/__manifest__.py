{
    'name': 'ALTER3D Shipping & Couriers (Yalidine, ZR Express, Ecom Delivery)',
    'version': '19.0.1.0.2',
    'category': 'Inventory/Delivery',
    'summary': '58 Algerian wilayas, Yalidine/ZR/Ecom CourierAdapter, R-20 auto-lookup retry, bordereau PDF & COD reconciliation',
    'description': """
ALTER3D ERP Phase 12 Shipping & Algerian Courier Integration Module (Odoo 19.0 Community, LGPL-3).
Implements:
- P12-01 & INT-01: Modular CourierAdapter contract (dry_run / simulation default), API secret masking & RC-4 zero secret leakage
- P12-02..P12-05: First-class Yalidine adapter + modular ZR Express & Ecom Delivery adapters, 58 Algerian wilayas & Stop-Desk vs Home tariff matrix
- R-20: Deterministic idempotency key, Auto-Lookup before Retry preventing duplicate bordereaux on internet hiccups, and 1-click manual tracking override
- P12-06..P12-07: Private SHA-256 bordereau PDF attachment + badge, tracking event ledger, COD mismatch hold, and Owner/Finance 1-click COD/retour fee adjustment
""",
    'author': 'ALTER3D',
    'license': 'LGPL-3',
    'depends': [
        'alter3d_sales',
        'alter3d_print_engine',
    ],
    'data': [
        'security/shipping_security.xml',
        'security/ir.model.access.csv',
        'data/shipping_sequences.xml',
        'data/dz_wilayas_data.xml',
        'views/shipping_views.xml',
    ],
    'post_init_hook': 'post_init_hook',
    'installable': True,
    'application': True,
}
