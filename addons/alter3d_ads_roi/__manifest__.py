{
    'name': 'ALTER3D Parallel-FX Ads ROAS & True CPA Tracker',
    'version': '19.0.1.0.0',
    'category': 'Marketing',
    'summary': 'PRO-09 / ADS-FX-01 Parallel-Market EUR/USD Ad Spend DZD Valuation, Yalidine Retour Loss Deduction & True Net ROAS',
    'description': """
ALTER3D ERP Phase 22 Paid Ads True ROAS & Parallel-Market FX Module (Odoo 19.0 Community, LGPL-3).
Implements:
- ADS-FX-01 / PRO-09: Strict Parallel / Square Market EUR & USD exchange rate log (refuses official bank rates)
- Meta Ads, TikTok Ads & Google Ads campaign and daily spend tracking valued at true parallel-market DZD cost
- Automatic deduction of Yalidine / courier retour shipping losses from delivered net revenue, True CPA, Net ROAS & Net Profit
- Strict Owner & Finance server-side privacy across fields_get, read, _read_format, export_data, _search, and _read_group
""",
    'author': 'Alter 3D Print',
    'license': 'LGPL-3',
    'depends': [
        'alter3d_core',
        'alter3d_security',
        'alter3d_sales',
        'alter3d_shipping',
        'alter3d_analytics',
    ],
    'data': [
        'security/ads_roi_security.xml',
        'security/ir.model.access.csv',
        'data/ads_roi_data.xml',
        'views/ads_roi_views.xml',
    ],
    'installable': True,
    'application': True,
}
