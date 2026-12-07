{
    'name': 'ALTER3D Security & Governance',
    'version': '19.0.1.0.0',
    'category': 'Administration',
    'summary': 'Multi-company isolation, 12 work roles, 2 operational owners, shareholding, partner ops, and hash-chained audit ledger',
    'description': """
ALTER3D ERP Phase 1 Security & Governance Module (Odoo 19.0 Community, LGPL-3).
Implements:
- P1-01: Single-company GL accounts, warehouse/location company isolation, and global ir.rule guards
- P1-02 / R-01: 12 work-based roles, Primary Security Admin vs bootstrap admin vs 2 Operational Owners
- P1-03 / R-02: Locked company shareholding (60/40) via reasoned Ownership Events vs 1-click Partner Operations
- P1-04: Append-only SHA-256 hash-chained audit ledger, automatic secret redaction, user delete block, and RC-1..RC-9 checks
- OD-04: Clean Odoo 19 + web_responsive #2c6fba accent palette and ALTER3D Governance app
""",
    'author': 'ALTER3D',
    'license': 'LGPL-3',
    'depends': [
        'alter3d_core',
        'base_setup',
        'auth_signup',
        'auth_totp',
        'account',
        'stock',
        'mail',
        'web_responsive',
        'web_company_context_highlight',
        'web_notify',
    ],
    'data': [
        'security/alter3d_security.xml',
        'security/ir.model.access.csv',
        'data/alter3d_security_data.xml',
        'data/auth_signup_policy.xml',
        'views/alter3d_governance_views.xml',
    ],
    'assets': {
        'web._assets_primary_variables': [
            ('prepend', 'alter3d_security/static/src/scss/primary_variables.scss'),
        ],
    },
    'installable': True,
    'application': True,
}
