{
    'name': 'ALTER3D Contacts, Customers & Suppliers',
    'version': '19.0.1.0.0',
    'category': 'Sales/CRM',
    'summary': 'Company-isolated Customers, Suppliers, Contacts & Addresses with OD-02 separation, R-03 phone warnings, R-05 lock, and R-14 B2B fields',
    'description': """
ALTER3D ERP Phase 2 Contacts Module (Odoo 19.0 Community, LGPL-3).
Implements:
- OD-02: Strict Customer vs Supplier isolation per company (Sales vs Purchasing)
- R-03 / V-D8: Yellow non-blocking duplicate phone warning + 1-click relationship tag logged to alter3d.audit.log
- R-04: Clean company-scoped contacts and delivery addresses (parent_id company equality)
- R-05: Company & internal reference code freely editable/deletable while 0 transactions, locked permanently on first transaction
- PD-3: Supplier normalized tax ID uniqueness per company + same-name warning
- R-14: Trusted B2B credit limit & Owner-only hold release fields for alter3d_sales
""",
    'author': 'ALTER3D',
    'license': 'LGPL-3',
    'depends': [
        'alter3d_security',
        'contacts',
        'sale',
        'purchase',
    ],
    'data': [
        'security/alter3d_contacts_security.xml',
        'security/ir.model.access.csv',
        'data/alter3d_contacts_data.xml',
        'views/res_partner_views.xml',
    ],
    'installable': True,
    'application': False,
}
