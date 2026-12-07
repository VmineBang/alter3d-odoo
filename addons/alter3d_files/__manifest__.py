{
    'name': 'ALTER3D Private File Vault & Photo Inheritance',
    'version': '19.0.1.0.0',
    'category': 'Document Management',
    'summary': 'Versioned CAD/Slicing/Image assets (3mf/stl/step/obj/gcode), AR-1 attachment hardening, R-10 90-day Trash, and variant photo inheritance',
    'description': """
ALTER3D ERP Phase 2 File Vault Module (Odoo 19.0 Community, LGPL-3).
Implements:
- P2-13 / FD-8 / A2 / AR-1: Hardened ir.attachment owning-record access, write-before-blob check, and deliberate same-company copy
- CAD / Slicing / Image Vault: Versioned alter3d.file.asset & alter3d.file.version with SHA-256 hashes and slicing metadata (estimated_grams, estimated_hours, printer_model_hint, nozzle_hint)
- R-10: Draft files freely deletable/replaceable; Approved/Confirmed files lock & move to 90-day recoverable Trash (trashed_at, purge_after)
- R-10 Photo Inheritance: Product variants inherit template photo via effective_image_1920 unless given their own variant image
""",
    'author': 'ALTER3D',
    'license': 'LGPL-3',
    'depends': [
        'alter3d_inventory',
    ],
    'data': [
        'security/alter3d_files_security.xml',
        'security/ir.model.access.csv',
        'views/file_vault_views.xml',
    ],
    'installable': True,
    'application': True,
}
