{
    'name': 'ALTER3D Printer Fleet, AMS & Queue Hub',
    'version': '19.0.1.0.0',
    'category': 'Manufacturing',
    'summary': 'Phase 7 Bambu P1S/A1 fleet, 4/8-slot AMS mapping, conflict-locked print queue, telemetry & Phase 8 pre-flight',
    'description': """
ALTER3D ERP Phase 7 Printer Fleet, AMS Mapping, Queue Scheduling & Telemetry Module (Odoo 19.0 Community, LGPL-3).
Implements:
- P7-01: Owned fleet (Bambu P1S + AMS, A1 + AMS Lite, future units) vs resale stock (N-2), nozzle (0.2/0.4/0.6/0.8mm) & build-plate tracking
- 4/8-Slot AMS Mapping (alter3d.printer.ams.slot -> alter3d.filament.spool) blocking <= 0g or duplicate spool loading
- P7-02 & P7-03: Operator Queue Board with row-locked conflict detection (overlapping slots, duplicate active jobs, nozzle/material/food-contact mismatch) and role-checked operator actions
- P7-04 & P7-05 & INT-02: Append-only telemetry store (alter3d.printer.telemetry) with stale/unknown state awareness, maintenance visibility banner, and Phase 8 pre-flight checks
""",
    'author': 'ALTER3D',
    'license': 'LGPL-3',
    'depends': [
        'alter3d_filament',
        'maintenance',
    ],
    'data': [
        'security/printer_hub_security.xml',
        'security/ir.model.access.csv',
        'data/printer_hub_data.xml',
        'views/printer_hub_views.xml',
    ],
    'installable': True,
    'application': True,
}
