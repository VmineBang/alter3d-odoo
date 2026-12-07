{
    'name': 'ALTER3D Physical Filament Spools & Costing',
    'version': '19.0.1.0.0',
    'category': 'Manufacturing',
    'summary': 'Phase 6 serialized filament spools, 0g activation, atomic SELECT FOR UPDATE consumption, R-16 purge tolerance & D-4 stock sync',
    'description': """
ALTER3D ERP Phase 6 Physical Filament Spools & Atomic Costing Module (Odoo 19.0 Community, LGPL-3).
Implements:
- P6-01..P6-02: Physical serialized spools linked to stock.lot, dry-box & humidity exposure timer, 0g activation, and compatible spool allocation
- P6-03 & P6-05: Strict <= 0g / insufficient spool ValidationError refusal and PostgreSQL SELECT ... FOR UPDATE concurrency-safe atomic gram deduction
- R-16 & D-4 Option A: Auto-purge tolerance (±15g or ±10%), 0.01 DA monetary rounding, 1-click Update Spool Weight wizard, 1-click failure tags, and automatic native stock/lot move posting
- P6-06..P6-07: Historical batch unit-cost snapshots and actual vs estimated print job profitability
""",
    'author': 'ALTER3D',
    'license': 'LGPL-3',
    'depends': [
        'alter3d_print_engine',
        'alter3d_inventory',
    ],
    'data': [
        'security/filament_security.xml',
        'security/ir.model.access.csv',
        'data/filament_data.xml',
        'wizard/spool_weight_wizard_views.xml',
        'views/filament_views.xml',
    ],
    'installable': True,
    'application': True,
}
