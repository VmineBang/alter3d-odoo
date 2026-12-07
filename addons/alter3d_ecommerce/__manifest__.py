{
    'name': 'ALTER3D E-Commerce & Dual Storefront Engine',
    'version': '19.0.1.0.1',
    'category': 'Website/eCommerce',
    'summary': 'SHOPIFY-12-CONFIRMED dual-brand Alter 3D Print (02-Cobalt-Matte) & Layl storefronts, collections, bundles, coupons, abandoned-cart Darja recovery, reviews & 58-wilaya COD preview',
    'description': """
ALTER3D ERP Phase 20 Shopify-Parity Storefront & Commerce Engine (Odoo 19.0 Community, LGPL-3).
Implements SHOPIFY-12-CONFIRMED:
- Dual-brand storefront config (Alter 3D Print #166FFF active vs Layl #221E1B on hold), SEO/OG defaults, drawer-cart, dynamic 58-wilaya Home/Stop-Desk COD checkout & order tracking portal toggles
- Smart & manual product collections with slug & SEO metadata
- Product bundles & quantity-break upsells (Buy 2 save 10%, starter kits, sale.order.line expansion & strict price-floor compliance)
- Promo & coupon engine (percentage / fixed_dzd / free_shipping, validity dates, max uses, atomic FOR UPDATE redemption)
- Abandoned-cart checkout recovery tracker + PRO-12 / R-21 30-minute Darja WhatsApp recovery queue strictly gated on customer consent and STOP opt-out + 1-click conversion to sale.order
- Moderated customer reviews (1..5 rating, pending -> approved/rejected by Owner/Manager/Sales, verified-buyer sale.order link)
- Launch ticket campaign: verified WhatsApp entries, pre-shuffled cryptographic 100-ticket stock, one-use customer-bound coupons with Africa/Algiers one-month expiry
- compute_cod_checkout_preview(wilaya_id, delivery_type, lines, coupon_code=None) combining product subtotal, Yalidine Home/Stop-Desk tariff, promo discount, and PRO-08 Fake-COD deposit requirement
""",
    'author': 'ALTER3D',
    'license': 'LGPL-3',
    'depends': [
        'alter3d_core',
        'alter3d_security',
        'alter3d_contacts',
        'alter3d_inventory',
        'alter3d_sales',
        'alter3d_shipping',
        'alter3d_whatsapp',
        'alter3d_documents',
        'alter3d_analytics',
    ],
    'data': [
        'security/ecommerce_security.xml',
        'security/ir.model.access.csv',
        'data/ecommerce_sequences.xml',
        'data/launch_campaign_data.xml',
        'views/ecommerce_views.xml',
        'views/launch_campaign_views.xml',
        'views/coming_soon_templates.xml',
    ],
    'installable': True,
    'application': True,
}
