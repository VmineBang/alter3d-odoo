{
    'name': 'ALTER3D Social Media Hub, Subscribers & Hybrid Studio',
    'version': '19.0.1.0.0',
    'category': 'Marketing',
    'summary': 'Connected Instagram, TikTok, Facebook, YouTube, LinkedIn & X Accounts, Live Subscriber Counters, Hybrid Publishing & 1-Tap Comment/DM Triage',
    'description': """
ALTER3D ERP Phase 23 Social Media Accounts, Live Subscribers & SOCIAL-01 Hybrid Content/Comments Hub (Odoo 19.0 Community, LGPL-3).
Implements:
- Connected Social Accounts per company (Instagram, TikTok, Facebook, YouTube, LinkedIn, X/Twitter) with live Subscribers, 30d Growth, Posts, Views & Engagement Rate feeding CoreUI Dashboard cards
- Full RC-4 OAuth / Graph API token masking across fields_get, read, _read_format, export_data, _search, and _read_group
- Historical subscriber & engagement metric snapshots (alter3d.social.metric.snapshot)
- SOCIAL-01 Hybrid Post & Reel Studio (Approve & Publish Immediately vs Approved Calendar Auto-Publish; blocks unapproved auto-posts; links alter3d.product.media)
- SOCIAL-01 Hybrid Comment & DM Triage (FAQ Price/Wilaya Auto-Reply + DM vs 1-Tap Human Approval Queue for custom/sensitive comments)
""",
    'author': 'Alter 3D Print',
    'license': 'LGPL-3',
    'depends': [
        'alter3d_core',
        'alter3d_security',
        'alter3d_documents',
        'alter3d_whatsapp',
    ],
    'data': [
        'security/social_hub_security.xml',
        'security/ir.model.access.csv',
        'data/social_hub_data.xml',
        'views/social_hub_views.xml',
    ],
    'installable': True,
    'application': True,
}
