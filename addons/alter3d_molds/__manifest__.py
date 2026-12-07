{
    'name': 'ALTER3D Silicone, Thermoformed & Composite Molds',
    'version': '19.0.1.0.0',
    'category': 'Manufacturing',
    'summary': 'Phase 9 5-family mold workshop (PETG thermoform, Platinum/Tin silicone, Lave-Main Silicone+FRP, 2-pc PC clamshell), vented bucks, LEGAL-01, PRO-03 & PRO-06',
    'description': """
ALTER3D ERP Phase 9 Mold Engineering & Production Module (Odoo 19.0 Community, LGPL-3).
Implements:
- MOLDS-01: All 5 industrial mold families (thermoformed_plastic, platinum_silicone, tin_silicone, composite_mother_mold Lave-Main 30-40 Shore A + FRP, rigid_clamshell_pc)
- P9-01: Master Positive Bucks (draft_angle_deg >= 2.0, vent_holes_count, SLA/CNC specs) linked to alter3d.print.job & PRO-06 IP ownership
- LEGAL-01: Hard refusal blocking Food-Contact molds from tin_silicone or uncertified raw sheets/lots
- P9-02..P9-04 & R-17: Real-time silicone/resin waste scrap deduction, native stock integration, reusable tooling lifecycle, and upfront vs N-mold amortization
- PRO-03: Mandatory 50% verified deposit gate before locking custom commercial mold runs
""",
    'author': 'ALTER3D',
    'license': 'LGPL-3',
    'depends': [
        'alter3d_bambu_iot',
        'alter3d_filament',
    ],
    'data': [
        'security/molds_security.xml',
        'security/ir.model.access.csv',
        'data/molds_data.xml',
        'views/molds_views.xml',
    ],
    'installable': True,
    'application': True,
}
