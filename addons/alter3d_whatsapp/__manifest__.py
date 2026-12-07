{
    'name': 'ALTER3D WhatsApp Center (Evolution API, R-21 Guard, Vocaux & PRO-07 Alerts)',
    'version': '19.0.1.0.1',
    'category': 'Marketing/Messaging',
    'summary': 'Evolution API session/webhook HMAC, strict R-21 Promo OFF & STOP opt-out, A4/A6 PDFs, .ogg/opus Vocaux & PRO-07 Owner alerts',
    'description': """
ALTER3D ERP Phase 13 WhatsApp Messaging & Owner Escalation Module (Odoo 19.0 Community, LGPL-3).
Implements:
- P13-01: Evolution API (WhatsApp Web / Baileys mode) session foundation (dry_run / simulation default), post-restore quarantine & constant-time HMAC-SHA256 / shared-secret webhook guard
- P13-02..P13-05 & R-21: Practical transactional order updates (devis_sent, order_ready, shipping_tracking, owner_approval_alert + Master §34.2 families), 1-click STOP opt-out, and strict Promotions/Broadcast OFF server lock (ValidationError leaving DB unchanged)
- AI-01 Foundation: Private SHA-256 A4/A6/Bordereau PDF attachments, .ogg/opus AI Voice Notes (vocaux) metadata validation, and 4-12s human typing-delay field ready for Phase 16 Darja AI
- PRO-07: Dual-Owner instant Push (bus.bus + activity) + WhatsApp escalation for >= 100k DA POs, failed 3D prints, 0g spool depletion, and 50% deposit/credit holds
""",
    'author': 'ALTER3D',
    'license': 'LGPL-3',
    'depends': [
        'alter3d_shipping',
        'alter3d_molds',
    ],
    'data': [
        'security/whatsapp_security.xml',
        'security/ir.model.access.csv',
        'data/whatsapp_sequences_and_templates.xml',
        'views/whatsapp_views.xml',
    ],
    'installable': True,
    'application': True,
}
