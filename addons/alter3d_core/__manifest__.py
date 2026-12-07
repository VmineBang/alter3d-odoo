{
    'name': 'ALTER3D Core Foundation',
    'version': '19.0.1.2.0',
    'category': 'Technical',
    'summary': 'Phase 0-1 multi-company validator, fiscal mode, and non-superuser job runner for ALTER3D ERP',
    'description': """
ALTER3D ERP Core Foundation Module (Odoo 19.0 Community, LGPL-3).
Provides:
- Mandatory non-null owning-company enforcement and PA-01/RC-9 Alter3dCompanyValidatorMixin
- Synthetic multi-company fixtures (Alter 3D Print (Synthetic) and Alter Candle (Synthetic) in DZD)
- FIN-02 res.company.alter3d_fiscal_mode (defaulting to standard_private / Bon Simplifie)
- VR-10 / RC-8 alter3d.job.queue and run_with_explicit_actor() non-superuser execution guard
""",
    'author': 'ALTER3D',
    'license': 'LGPL-3',
    'depends': [
        'base',
        'web',
        'mail',
        'contacts',
        'l10n_dz',
    ],
    'data': [
        'security/alter3d_security.xml',
        'security/ir.model.access.csv',
        'data/synthetic_demo_data.xml',
        'data/company_brand_defaults.xml',
        'views/res_company_views.xml',
    ],
    'installable': True,
    'application': False,
}
