{
    'name': 'Layl — Luxury Candle Atelier (On Hold)',
    'version': '19.0.1.0.0',
    'category': 'Manufacturing',
    'summary': 'Layl (ليل) Night & Wax Make-to-Stock candle batches, BOM/MRP traceability, jar labels & hidden margin (kept hidden until launch)',
    'description': """
Layl (ليل) Luxury Candle Atelier, Phase 11 Module (Odoo 19.0 Community, LGPL-3).

- Option A Multi-Company Isolation: Dedicated to the Layl company books (kept archived/hidden until owner launch notice).
- P11-01..P11-05 / R-18: Wrapped native mrp.bom + mrp.production through alter3d.candle.batch (Make-to-Stock, 50 candles), fragrance load cap (max 12%), wick sizing, mold tooling cycle count, cure timer before Ready, waste/scrap deduction, lot traceability, cost/margin privacy, and Layl Night & Wax brand reports.
""",
    'author': 'ALTER3D',
    'license': 'LGPL-3',
    'depends': [
        'alter3d_maintenance',
        'mrp',
    ],
    'data': [
        'security/candles_security.xml',
        'security/ir.model.access.csv',
        'data/candles_data.xml',
        'report/layl_candle_reports.xml',
        'views/candles_views.xml',
    ],
    'installable': True,
    'application': True,
}
