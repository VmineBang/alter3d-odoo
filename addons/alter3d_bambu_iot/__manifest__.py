{
    'name': 'ALTER3D Bambu Lab IoT & Safe 3MF/STL Parser',
    'version': '19.0.1.0.0',
    'category': 'Manufacturing',
    'summary': 'Phase 8 Bambu P1S/A1 capability inventory, safe simulator/MQTT-FTPS adapter, telemetry sync, guarded commands, media hooks & PRO-04 .3mf/.stl parser',
    'description': """
ALTER3D ERP Phase 8 Bambu Lab Integration & PRO-04 File Safety Module (Odoo 19.0 Community, LGPL-3).
Implements:
- P8-01: Evidence-bearing capability inventory per printer/model/firmware with firmware-change invalidation
- P8-02 & R-19 & INT-02: Read-only MQTT/FTPS adapter + deterministic safe synthetic simulator (0 live sockets in tests) preserving Bambu Studio + Handy alongside optional LAN Developer Mode
- P8-03: Idempotent Bambu telemetry/progress/ETA observation sync with explicit job correlation
- P8-04 & P8-05: 4-gate supervised command ledger (upload/start/pause/resume/cancel) with module-private token, expiry, and uncertain-outcome reconciliation
- P8-06: Camera snapshot & timelapse attachment metadata hooks
- PRO-04: Pure-Python safe .3mf/.gcode.3mf/.stl parser rejecting zip-slip, zip-bombs, and XML entity expansion with thin-wall/high-risk mesh alerts
""",
    'author': 'ALTER3D',
    'license': 'LGPL-3',
    'depends': [
        'alter3d_printer_hub',
    ],
    'data': [
        'security/bambu_iot_security.xml',
        'security/ir.model.access.csv',
        'data/bambu_iot_data.xml',
        'views/bambu_iot_views.xml',
    ],
    'installable': True,
    'application': False,
}
