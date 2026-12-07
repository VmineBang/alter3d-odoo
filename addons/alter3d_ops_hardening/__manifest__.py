{
    'name': 'ALTER3D Ops Hardening, System Health & Split Backups',
    'version': '19.0.1.0.0',
    'category': 'Administration',
    'summary': 'P17-P18 Threat Model ACL/Rule Scanner, Audit Chain Verification, R-24 Zero-Downtime Split Backups & E2E Acceptance',
    'author': 'ALTER3D',
    'license': 'LGPL-3',
    'depends': [
        'alter3d_ai_copilot',
    ],
    'data': [
        'security/ops_hardening_security.xml',
        'security/ir.model.access.csv',
        'data/ops_hardening_sequences.xml',
        'data/ir_cron_health_watchdog.xml',
        'views/ops_hardening_views.xml',
    ],
    'installable': True,
    'application': True,
}
