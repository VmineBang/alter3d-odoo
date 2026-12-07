{
    'name': 'ALTER3D Algerian COD Landing Funnels & Server-Side Pixels',
    'version': '19.0.1.0.0',
    'category': 'Website/eCommerce',
    'summary': '1-page Algerian COD landing funnels (FR + AR/Darja), 1-step wilaya/commune Home/Stop-Desk checkout, PRO-08 Fake-COD scoring & deduplicated Meta CAPI / TikTok server-side pixel outbox',
    'description': """
ALTER3D ERP Phase 21 High-Conversion COD Landing Funnels & Server-Side Pixels (Odoo 19.0 Community, LGPL-3).
Implements:
- alter3d.cod.funnel: 1-page Algerian COD landing page builder (slug, FR & AR/Darja headlines, hero product, quantity offers JSON, WhatsApp click-to-chat line, Meta CAPI & TikTok Events API pixel tokens with strict RC-4 masking, conversion rate metrics)
- alter3d.cod.submission: 1-step COD funnel order submission validating Algerian 05/06/07 mobile numbers, creating/reusing company-scoped customer partners, running PRO-08 alter3d.cod.risk.scorer, creating draft website COD sale.order, and queuing deduplicated Purchase/Lead server-side pixel events
- alter3d.pixel.event.outbox: Simulation-default (zero outbound HTTP) Meta CAPI & TikTok Events API outbox with deterministic event_id deduplication, Meta CAPI spec SHA-256 phone/email hashing, and zero plaintext PII in stored payloads or logs
""",
    'author': 'ALTER3D',
    'license': 'LGPL-3',
    'depends': [
        'alter3d_ecommerce',
        'alter3d_shipping',
        'alter3d_analytics',
    ],
    'data': [
        'security/landing_cod_security.xml',
        'security/ir.model.access.csv',
        'data/landing_cod_sequences.xml',
        'views/landing_cod_views.xml',
    ],
    'installable': True,
    'application': True,
}
