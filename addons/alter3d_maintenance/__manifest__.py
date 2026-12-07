{
    'name': 'ALTER3D Machinery Maintenance & Customer Printer Repairs',
    'version': '19.0.1.0.0',
    'category': 'Manufacturing',
    'summary': 'Phase 10 internal fleet PM schedules, hour counters, spare-part cost rollup and separate customer printer repair tickets',
    'description': """
ALTER3D ERP Phase 10 Machinery Maintenance & Printer Repairs (Odoo 19.0 Community, LGPL-3).

- P10-01..P10-04: native maintenance equipment and requests extended with machine class, hour counters, hour-or-day PM rules, authorized spare-part issue, completion gate and cost rollup hidden from Operator/Sales.
- Customer Printer Repair Tickets (alter3d.repair.ticket): separate from the owned fleet; intake, diagnosis, quote, customer and Owner approval, resale vs internal consumable parts, QC handoff.
""",
    'author': 'ALTER3D',
    'license': 'LGPL-3',
    'depends': [
        'alter3d_printer_hub',
        'alter3d_molds',
        'maintenance',
    ],
    'data': [
        'security/maintenance_security.xml',
        'security/ir.model.access.csv',
        'data/maintenance_data.xml',
        'views/maintenance_views.xml',
    ],
    'installable': True,
    'application': True,
}
