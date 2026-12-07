from datetime import timedelta
import base64
import hashlib
import json
import os
import re
import threading
import time

import odoo
from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.fields import Domain
from odoo.tools import html2plaintext

from odoo.addons.alter3d_whatsapp.models.whatsapp_session import (
    STOP_KEYWORDS,
    format_wa_phone_display,
    mask_wa_phone,
    normalize_wa_phone,
    sanitize_whatsapp_text,
)
from odoo.addons.alter3d_whatsapp.models.whatsapp_template_message import (
    ALLOWED_TRANSACTIONAL_FAMILIES,
    WA_OUTBOUND_MAX_BYTES,
    _assert_r21_not_promotional,
    validate_wa_media_payload,
)

_LIVE_SYNC_LOCK = threading.Lock()
_LIVE_SYNC_LAST_POLL = {}
_WA_MANUAL_MEDIA_RETRY_TS = {}
_WA_MANUAL_MEDIA_RETRY_COOLDOWN = 15.0

from .role_workspace_profile import (
    THEME_PREVIEW_SELECTION,
    UI_THEME_MODE_SELECTION,
    normalize_theme_mode,
)

THEME_SELECTION = THEME_PREVIEW_SELECTION

FINANCIAL_DASHBOARD_GROUPS = (
    'alter3d_security.group_alter3d_owner',
    'alter3d_security.group_alter3d_finance',
)

WHATSAPP_DASHBOARD_GROUPS = (
    'alter3d_security.group_alter3d_owner',
    'alter3d_security.group_alter3d_manager',
    'alter3d_security.group_alter3d_sales',
    'alter3d_security.group_alter3d_shipping',
)

PRINTER_STAFF_GROUPS = (
    'alter3d_security.group_alter3d_owner',
    'alter3d_security.group_alter3d_manager',
    'alter3d_security.group_alter3d_technician',
    'alter3d_security.group_alter3d_production',
    'alter3d_security.group_alter3d_printer_operator',
)

PURCHASING_GROUPS = (
    'alter3d_security.group_alter3d_owner',
    'alter3d_security.group_alter3d_finance',
    'alter3d_security.group_alter3d_purchasing',
    'alter3d_security.group_alter3d_manager',
)

WIDTH_MODE_VALUES = (
    'quarter',
    'small',
    'golden_minor',
    'medium',
    'golden_major',
    'wide',
    'three_quarter',
    'full',
)

HEIGHT_MODE_VALUES = (
    'auto',
    'short',
    'compact',
    'medium',
    'golden',
    'tall',
)

SPIRITUAL_MODE_VALUES = (
    'full_ayah',
    'full_dhikr',
    'random_single',
)

SPIRITUAL_INTERVAL_VALUES = (1, 5, 10, 15, 30)

SUPPORTED_UI_LANGS = ('fr_FR', 'en_US')

UNASSIGNED_FILAMENT_HEX = '#7a7486'
_STRICT_HEX_RE = re.compile(r'^#[0-9A-Fa-f]{3}(?:[0-9A-Fa-f]{3})?(?:[0-9A-Fa-f]{2})?$')

MATERIAL_COLORS = {
    'PLA': '#6D98D2',
    'PLA+': '#5B8FD9',
    'PETG': '#C78652',
    'ABS': '#D97757',
    'ASA': '#B86A4B',
    'TPU': '#5E9F9E',
    'PA-CF': '#5A6475',
    'PVA': '#8A7CB8',
    'OTHER': UNASSIGNED_FILAMENT_HEX,
}

# Zero YouTube in product UI (DESIGN_CONTRACT.md line 18)
SOCIAL_PLATFORM_META = {
    'facebook': {
        'label': 'Facebook',
        'provider': 'Meta',
        'color': '#1877F2',
        'default_handle': 'Alter 3D Print',
    },
    'instagram': {
        'label': 'Instagram',
        'provider': 'Meta',
        'color': '#E1306C',
        'default_handle': '@alter3dprint',
    },
    'messenger': {
        'label': 'Messenger',
        'provider': 'Meta',
        'color': '#0084FF',
        'default_handle': 'Alter 3D Print',
    },
    'telegram': {
        'label': 'Telegram',
        'provider': 'Telegram',
        'color': '#229ED9',
        'default_handle': '@alter3dprint_bot',
    },
    'tiktok': {
        'label': 'TikTok',
        'provider': 'TikTok',
        'color': '#111318',
        'default_handle': '@alter3dprint',
    },
    'linkedin': {
        'label': 'LinkedIn',
        'provider': 'LinkedIn',
        'color': '#0A66C2',
        'default_handle': 'Alter 3D Print',
    },
    'x_twitter': {
        'label': 'X',
        'provider': 'X',
        'color': '#111318',
        'default_handle': '@alter3dprint',
    },
}

CORE_SOCIAL_PLATFORMS = ('facebook', 'instagram', 'messenger', 'telegram')

QUICK_ACTION_FR_MAP = {
    'Verify Payments': 'Vérifier paiements',
    'Financial BI': 'BI Financière',
    'Assistant': 'Assistant',
    'Client Pieces': 'Pièces clients',
    'Partner Ops': 'Opérations associés',
    'System Health': 'Santé système',
    'Partner Operations': 'Opérations associés',
    '60%/40% Shareholding': 'Actionnariat 50/50',
    '50%/50% Shareholding': 'Actionnariat 50/50',
    'Purchases': 'Achats',
    'Expenses': 'Dépenses',
    'Print Queue': 'File d’impression',
    'Print Jobs': 'Travaux 3D',
    'Mold Jobs': 'Travaux moules',
    'Operational BI': 'BI Opérationnelle',
    'Client Piece Intake': 'Réception pièce client',
    'New Repair Intake': 'Nouvelle réparation',
    'Customers': 'Clients',
    'Mold Weight Calc': 'Calcul poids moule',
    'Pickups': 'Retraits comptoir',
    'Shipments': 'Expéditions',
    'WhatsApp Messages': 'Messages WhatsApp',
    'Sale Payments': 'Paiements ventes',
    'Petty Cash': 'Petite caisse',
    'Inter-Company': 'Inter-sociétés',
    'Halal Contracts': 'Contrats Halal',
    'Stock Requests': 'Demandes de stock',
    'Physical Spools': 'Bobines physiques',
    'Barcode Lookup': 'Scan code-barres',
    'Suppliers': 'Fournisseurs',
    'Filament Spools': 'Bobines filament',
    '58 Wilayas': '58 Wilayas',
    'Barcode Handover': 'Remise code-barres',
    'Spools': 'Bobines',
    'Printers': 'Imprimantes',
    'Operator Queue': 'File opérateur',
    'Print Attempts': 'Essais impression',
    'Client Piece Photos': 'Photos pièces clients',
    '3MF / STL Parser': 'Analyseur 3MF / STL',
    'Customer Repair Tickets': 'Tickets réparation',
    'Equipment Fleet': 'Parc machines',
    'PM Rules': 'Règles maintenance',
}

ROLE_TITLE_FR_MAP = {
    'Owner Cockpit': 'Cockpit Direction',
    'Partner Workspace': 'Espace Associé',
    'Workshop Manager Hub': 'Responsable Atelier',
    'Commercial & Intake': 'Commercial & Réception',
    'Finance & Treasury': 'Finance & Trésorerie',
    'Warehouse & Stock': 'Magasin & Stock',
    'Procurement & Suppliers': 'Achats & Fournisseurs',
    'Shipping & Handover': 'Expéditions & Retraits',
    'Production Floor': 'Atelier Production',
    'Printer Operator Station': 'Poste Opérateur 3D',
    'Maintenance & Repair Bench': 'Maintenance & SAV',
    'Operational Reporting': 'Rapports Opérationnels',
}

# Duplicate lower fleet widget consolidated into upper Printer fleet card
LEGACY_DEPRECATED_WIDGET_KEYS = frozenset({'ops_fleet_spools'})

WIDGET_CATALOG = {
    # ------------------------------------------------------------------
    # Primary Adjustable Overview Widgets
    # ------------------------------------------------------------------
    'ops_brand_welcome': {
        'title': 'Studio Home',
        'title_fr': 'Accueil Atelier',
        'subtitle': 'A different way to make it.',
        'subtitle_fr': 'Vous l’imaginez. On le fabrique.',
        'category': 'operational',
        'default_width': 'golden_major',
        'default_height': 'auto',
        'icon': 'fa-compass',
        'action_xmlid': 'alter3d_print_engine.action_alter3d_print_job',
    },
    'ops_live_pulse_radar': {
        'title': 'Quick Actions',
        'title_fr': 'Actions rapides',
        'subtitle': 'Pending tasks & instant shortcuts',
        'subtitle_fr': 'Tâches en attente et actions rapides',
        'category': 'operational',
        'default_width': 'golden_major',
        'default_height': 'auto',
        'icon': 'fa-bolt',
        'action_xmlid': 'alter3d_print_engine.action_alter3d_print_job',
    },
    'ops_voice_quick_note': {
        'title': 'Voice Memo',
        'title_fr': 'Note vocale',
        'subtitle': 'Quick voice notes & AI prompts',
        'subtitle_fr': 'Mémos vocaux et notes rapides',
        'category': 'operational',
        'default_width': 'golden_minor',
        'default_height': 'auto',
        'icon': 'fa-microphone',
        'action_xmlid': 'alter3d_ai_copilot.action_alter3d_ai_threads',
    },
    'ops_workshop_activity_chart': {
        'title': 'Production',
        'title_fr': 'Production',
        'subtitle': 'Jobs by primary filament',
        'subtitle_fr': 'Tâches par filament',
        'category': 'operational',
        'default_width': 'medium',
        'default_height': 'medium',
        'icon': 'fa-bar-chart',
        'action_xmlid': 'alter3d_analytics.action_alter3d_kpi_operational',
    },
    'ops_watchtower_printers': {
        'title': 'Printers',
        'title_fr': 'Imprimantes',
        'subtitle': 'Bambu P1S & A1 live status',
        'subtitle_fr': 'État direct Bambu P1S & A1',
        'category': 'operational',
        'default_width': 'medium',
        'default_height': 'medium',
        'icon': 'fa-microchip',
        'action_xmlid': 'alter3d_printer_hub.action_alter3d_printer',
    },
    'ops_kpi_primary': {
        'title': 'Sales',
        'title_fr': 'Ventes',
        'subtitle': 'Confirmed orders',
        'subtitle_fr': 'Commandes confirmées',
        'category': 'operational',
        'default_width': 'quarter',
        'default_height': 'short',
        'icon': 'fa-file-text-o',
        'action_xmlid': 'sale.action_orders',
    },
    'ops_kpi_active_jobs': {
        'title': 'Jobs',
        'title_fr': 'Tâches',
        'subtitle': 'Prints & molds',
        'subtitle_fr': 'Impressions et moules',
        'category': 'operational',
        'default_width': 'quarter',
        'default_height': 'short',
        'icon': 'fa-cubes',
        'action_xmlid': 'alter3d_print_engine.action_alter3d_print_job',
    },
    'ops_kpi_dispatch': {
        'title': 'Dispatch',
        'title_fr': 'Expéditions',
        'subtitle': 'Ready for review',
        'subtitle_fr': 'Prêtes à suivre',
        'category': 'operational',
        'default_width': 'quarter',
        'default_height': 'short',
        'icon': 'fa-truck',
        'action_xmlid': 'alter3d_shipping.action_alter3d_shipments',
    },
    'ops_kpi_open_filament': {
        'title': 'Filament',
        'title_fr': 'Filament',
        'subtitle': 'Open workshop stock',
        'subtitle_fr': 'Stock ouvert atelier',
        'category': 'operational',
        'default_width': 'quarter',
        'default_height': 'short',
        'icon': 'fa-bullseye',
        'action_xmlid': 'alter3d_filament.action_alter3d_filament_spool',
    },
    'ops_print_queue': {
        'title': 'Print queue',
        'title_fr': 'File d’impression',
        'subtitle': 'Active jobs, printer, QC & ETA',
        'subtitle_fr': 'Travaux actifs, imprimante, QC et délai',
        'category': 'operational',
        'default_width': 'full',
        'default_height': 'auto',
        'icon': 'fa-list-ul',
        'action_xmlid': 'alter3d_print_engine.action_alter3d_print_job',
    },
    'ops_workspace_bento': {
        'title': 'Workspace',
        'title_fr': 'Espace de travail',
        'subtitle': 'Workshop, Finance and Governance',
        'subtitle_fr': 'Atelier, Finance et Gouvernance',
        'category': 'operational',
        'default_width': 'full',
        'default_height': 'auto',
        'icon': 'fa-th-large',
        'action_xmlid': 'alter3d_analytics.action_alter3d_kpi_operational',
    },
    'ops_live_whatsapp_inbox': {
        'title': 'WhatsApp',
        'title_fr': 'WhatsApp',
        'subtitle': 'Client inbox, quote PDF & tracking',
        'subtitle_fr': 'Messagerie clients, devis PDF et suivi',
        'category': 'operational',
        'default_width': 'golden_minor',
        'default_height': 'auto',
        'icon': 'fa-whatsapp',
        'action_xmlid': 'alter3d_whatsapp.action_alter3d_whatsapp_messages',
    },
    'ops_live_ai_chat': {
        'title': 'Assistant',
        'title_fr': 'Assistant',
        'subtitle': 'Role-scoped ERP assistant',
        'subtitle_fr': 'Assistant ERP selon rôle',
        'category': 'operational',
        'default_width': 'golden_major',
        'default_height': 'auto',
        'icon': 'fa-comments',
        'action_xmlid': 'alter3d_ai_copilot.action_alter3d_ai_threads',
    },
    'ops_social_accounts': {
        'title': 'Social',
        'title_fr': 'Réseaux',
        'subtitle': 'Connected social channels',
        'subtitle_fr': 'Réseaux sociaux connectés',
        'category': 'operational',
        'default_width': 'full',
        'default_height': 'auto',
        'icon': 'fa-share-alt',
        'action_xmlid': 'alter3d_social_hub.action_alter3d_social_account',
    },
    # ------------------------------------------------------------------
    # Additional Optional Pinnable Operational Widgets (Zero Costs / Margins)
    # ------------------------------------------------------------------
    'ops_quality_gauge': {
        'title': 'Quality',
        'title_fr': 'Qualité',
        'subtitle': 'QC pass rate & dry spools',
        'subtitle_fr': 'Taux QC et bobines sèches',
        'category': 'operational',
        'default_width': 'golden_minor',
        'default_height': 'auto',
        'icon': 'fa-tachometer',
        'action_xmlid': 'alter3d_print_engine.action_alter3d_print_attempt',
    },
    'ops_client_pieces_repairs': {
        'title': 'Pieces & SAV',
        'title_fr': 'Pièces & SAV',
        'subtitle': 'Client pieces & repair tickets',
        'subtitle_fr': 'Pièces clients et réparations',
        'category': 'operational',
        'default_width': 'small',
        'default_height': 'auto',
        'icon': 'fa-shield',
        'action_xmlid': 'alter3d_documents.action_alter3d_client_piece',
    },
    'ops_molds_shot_life': {
        'title': 'Molds',
        'title_fr': 'Moules',
        'subtitle': 'Active molds & tooling cycles',
        'subtitle_fr': 'Moules en cours et cycles',
        'category': 'operational',
        'default_width': 'small',
        'default_height': 'auto',
        'icon': 'fa-industry',
        'action_xmlid': 'alter3d_molds.action_alter3d_mold_job',
    },
    'ops_shipping_cod_risk': {
        'title': 'COD & Delivery',
        'title_fr': 'Colis & COD',
        'subtitle': 'Active parcels & COD alerts',
        'subtitle_fr': 'Colis en cours et alertes COD',
        'category': 'operational',
        'default_width': 'small',
        'default_height': 'auto',
        'icon': 'fa-truck',
        'action_xmlid': 'alter3d_shipping.action_alter3d_shipments',
    },
    'ops_ai_watchdog': {
        'title': 'Approvals',
        'title_fr': 'À valider',
        'subtitle': 'Draft proposals & reminders',
        'subtitle_fr': 'Propositions et rappels',
        'category': 'operational',
        'default_width': 'medium',
        'default_height': 'auto',
        'icon': 'fa-bell',
        'action_xmlid': 'alter3d_ai_copilot.action_alter3d_ai_proposals',
    },
    'ops_system_health': {
        'title': 'Backups',
        'title_fr': 'Sauvegardes',
        'subtitle': 'Audit integrity & database backups',
        'subtitle_fr': 'Intégrité audit et sauvegardes',
        'category': 'operational',
        'default_width': 'medium',
        'default_height': 'auto',
        'icon': 'fa-heartbeat',
        'action_xmlid': 'alter3d_ops_hardening.action_alter3d_system_health_check',
    },
    # ------------------------------------------------------------------
    # Financial, Cost & Treasury Widgets (STRICTLY Owner & Finance ONLY)
    # ------------------------------------------------------------------
    'fin_cash_custody': {
        'title': 'Cash & Bank',
        'title_fr': 'Trésorerie',
        'subtitle': 'Cash & bank balances (DZD)',
        'subtitle_fr': 'Soldes espèces, CCP et banque (DZD)',
        'category': 'financial',
        'default_width': 'medium',
        'default_height': 'auto',
        'icon': 'fa-university',
        'action_xmlid': 'alter3d_sales.action_alter3d_sale_payment',
    },
    'fin_dual_margin_pro05': {
        'title': 'Margins',
        'title_fr': 'Marges',
        'subtitle': '0% vs 19% TVA margins',
        'subtitle_fr': 'Marges 0% vs 19% TVA',
        'category': 'financial',
        'default_width': 'medium',
        'default_height': 'auto',
        'icon': 'fa-line-chart',
        'action_xmlid': 'sale.action_orders',
    },
    'fin_receivables_po_gates': {
        'title': 'To Collect',
        'title_fr': 'À encaisser',
        'subtitle': 'Customer balance & PO approvals',
        'subtitle_fr': 'Solde clients & achats à valider',
        'category': 'financial',
        'default_width': 'golden_minor',
        'default_height': 'auto',
        'icon': 'fa-gavel',
        'action_xmlid': 'alter3d_whatsapp.action_alter3d_owner_alerts',
    },
    'fin_consolidated_companies': {
        'title': 'Partners 60/40',
        'title_fr': 'Associés 60/40',
        'subtitle': 'Chamil AMINE 60% / Cherouat Chahine 40%',
        'subtitle_fr': 'Chamil AMINE 60% / Cherouat Chahine 40%',
        'category': 'financial',
        'default_width': 'golden_major',
        'default_height': 'auto',
        'icon': 'fa-sitemap',
        'action_xmlid': 'alter3d_security.action_alter3d_partner_operation',
    },
}

# Keep legacy key in Selection solely for non-crashing upgrade reads before migration/cleanup
WIDGET_SELECTION = [(key, meta['title']) for key, meta in WIDGET_CATALOG.items()] + [
    ('ops_fleet_spools', 'Bambu Fleet & Filament Spools (Legacy Consolidated)'),
]

FINANCIAL_WIDGET_KEYS = frozenset(
    key for key, meta in WIDGET_CATALOG.items() if meta['category'] == 'financial'
)
WHATSAPP_WIDGET_KEYS = frozenset({'ops_live_whatsapp_inbox'})


class Alter3dUserDashboard(models.Model):
    """Phase 19A personal adjustable home workspace per (user_id, company_id)."""

    _name = 'alter3d.user.dashboard'
    _description = 'ALTER3D Adjustable User Home Workspace'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
    ]
    _check_company_auto = True
    _order = 'company_id asc, user_id asc, id desc'

    name = fields.Char(string='Workspace Title', required=True, default='My Alter 3D Print Cockpit')
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='cascade',
        default=lambda self: self.env.company,
    )
    user_id = fields.Many2one(
        'res.users',
        string='Owner User',
        required=True,
        index=True,
        check_company=True,
        ondelete='cascade',
        default=lambda self: self.env.user,
    )
    role_profile_id = fields.Many2one(
        'alter3d.role.workspace.profile',
        string='Simplified Role Profile',
        ondelete='set null',
    )
    density = fields.Selection(
        selection=[
            ('compact', 'Compact'),
            ('comfortable', 'Comfortable'),
        ],
        string='Grid Density',
        required=True,
        default='comfortable',
    )
    animation_level = fields.Selection(
        selection=[
            ('none', 'None (Instant 0ms)'),
            ('subtle', 'Subtle (180ms Crisp)'),
            ('rich', 'Rich (280ms Fluid Spring)'),
        ],
        string='Animation Level',
        required=True,
        default='subtle',
    )
    ui_theme_mode = fields.Selection(
        selection=UI_THEME_MODE_SELECTION,
        string='Display Mode',
        required=True,
        default='dark',
    )
    theme_preview = fields.Selection(
        selection=THEME_PREVIEW_SELECTION,
        string='Visual Direction Preview',
        required=True,
        default='dark',
    )
    spiritual_display_mode = fields.Selection(
        selection=[
            ('full_ayah', '1 Complete Ayah (Uthmani Mushaf)'),
            ('full_dhikr', '1 Complete Dhikr'),
            ('random_single', 'Random 1 by 1'),
        ],
        string='Spiritual Display Mode',
        required=True,
        default='full_ayah',
    )
    spiritual_interval_min = fields.Integer(
        string='Spiritual Rotation Interval (min)',
        required=True,
        default=5,
    )
    widget_ids = fields.One2many(
        'alter3d.dashboard.widget',
        'dashboard_id',
        string='Workspace Widgets',
    )

    _user_company_uniq = models.Constraint(
        'unique(user_id, company_id)',
        'Only one adjustable home dashboard may exist per user and company.',
    )

    @api.constrains('spiritual_interval_min')
    def _check_spiritual_interval_min(self):
        for rec in self:
            if int(rec.spiritual_interval_min or 0) not in SPIRITUAL_INTERVAL_VALUES:
                raise ValidationError(_('Spiritual rotation interval must be 1, 5, 10, 15, or 30 minutes.'))

    @api.model
    @api.private
    def _can_user_access_financial_widgets(self, user=None):
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        u = user or self.env.user
        if not u or not u.active:
            return False
        return any(u.has_group(grp) for grp in FINANCIAL_DASHBOARD_GROUPS)

    @api.model
    @api.private
    def _can_user_access_whatsapp_widgets(self, user=None):
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        u = user or self.env.user
        if not u or not u.active:
            return False
        return any(u.has_group(grp) for grp in WHATSAPP_DASHBOARD_GROUPS)

    @api.model
    @api.private
    def _can_user_sync_printers(self, user=None):
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        u = user or self.env.user
        if not u or not u.active:
            return False
        return any(u.has_group(grp) for grp in PRINTER_STAFF_GROUPS)

    @api.private
    def _assert_personal_owner(self):
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        if not user or not user.active:
            raise AccessError(_('Active user session required.'))
        for rec in self.sudo():
            if rec.user_id.id != self.env.uid:
                raise AccessError(_(
                    'Phase 19A Access Denied: You cannot customize, reorder, or modify another user\'s dashboard.'
                ))
            if rec.company_id.id not in user.company_ids.ids or rec.company_id.id not in self.env.companies.ids:
                raise AccessError(_('Cross-company dashboard access is forbidden.'))
        return True

    @api.model_create_multi
    def create(self, vals_list):
        Profile = self.env['alter3d.role.workspace.profile']
        for vals in vals_list:
            target_uid = int(vals.get('user_id') or self.env.uid)
            if not self.env.su and self.env.uid != SUPERUSER_ID:
                if target_uid != self.env.uid:
                    raise AccessError(_(
                        'Phase 19A Access Denied: You cannot create a personal dashboard for another user.'
                    ))
            target_user = self.env['res.users'].sudo().browse(target_uid)
            if not vals.get('role_profile_id'):
                prof = Profile.resolve_profile_for_user(target_user)
                if prof:
                    vals['role_profile_id'] = prof.id
                    vals.setdefault('density', prof.default_density)
                    vals.setdefault('animation_level', prof.default_animation_level)
                    rec_mode = normalize_theme_mode(prof.recommended_theme) or 'dark'
                    vals.setdefault('ui_theme_mode', rec_mode)
                    vals.setdefault('theme_preview', rec_mode)
            if 'ui_theme_mode' in vals and vals['ui_theme_mode']:
                norm = normalize_theme_mode(vals['ui_theme_mode'])
                if not norm:
                    raise ValidationError(_('Display mode must be dark, light, or mix.'))
                vals['ui_theme_mode'] = norm
                vals.setdefault('theme_preview', norm)
            elif 'theme_preview' in vals and vals['theme_preview']:
                norm = normalize_theme_mode(vals['theme_preview'])
                if norm:
                    vals['ui_theme_mode'] = norm
        return super().create(vals_list)

    def read(self, fields=None, load='_classic_read'):
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            is_owner = self.env.user.has_group('alter3d_security.group_alter3d_owner')
            for rec in self.sudo():
                if not is_owner and rec.user_id.id != self.env.uid:
                    raise AccessError(_('Phase 19A Access Denied: Cannot read another user\'s personal dashboard.'))
        return super().read(fields=fields, load=load)

    def write(self, vals):
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            self._assert_personal_owner()
            if 'user_id' in vals and int(vals['user_id'] or 0) != self.env.uid:
                raise AccessError(_('Cannot reassign personal dashboard ownership to another user.'))
            if 'company_id' in vals:
                raise AccessError(_('Dashboard owning company cannot be reassigned.'))
        wvals = dict(vals)
        if 'ui_theme_mode' in wvals and wvals['ui_theme_mode']:
            norm = normalize_theme_mode(wvals['ui_theme_mode'])
            if not norm:
                raise ValidationError(_('Display mode must be dark, light, or mix.'))
            wvals['ui_theme_mode'] = norm
            wvals.setdefault('theme_preview', norm)
        elif 'theme_preview' in wvals and wvals['theme_preview']:
            norm = normalize_theme_mode(wvals['theme_preview'])
            if norm:
                wvals.setdefault('ui_theme_mode', norm)
        return super().write(wvals)

    def copy(self, default=None):
        raise AccessError(_('Personal user dashboards are unique per (user, company) and cannot be duplicated.'))

    def unlink(self):
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            self._assert_personal_owner()
        return super().unlink()

    @api.private
    def _strip_legacy_duplicate_fleet_widgets(self):
        """Remove any legacy duplicate lower fleet widget ('ops_fleet_spools') cleanly."""
        for rec in self:
            stale = rec.sudo().widget_ids.filtered(lambda w: w.widget_key in LEGACY_DEPRECATED_WIDGET_KEYS)
            if stale:
                stale.unlink()

    @api.private
    def _seed_default_widgets_for_user(self, refresh_profile=True):
        self.ensure_one()
        Widget = self.env['alter3d.dashboard.widget']
        Profile = self.env['alter3d.role.workspace.profile']
        resolved_prof = Profile.resolve_profile_for_user(self.user_id)
        if refresh_profile and resolved_prof and self.sudo().role_profile_id != resolved_prof:
            self.sudo().write({'role_profile_id': resolved_prof.id})
        prof = (resolved_prof if refresh_profile else self.role_profile_id) or resolved_prof
        can_fin = self._can_user_access_financial_widgets(self.user_id)
        can_wa = self._can_user_access_whatsapp_widgets(self.user_id)

        wanted_keys = []
        if prof and prof.default_widgets_json:
            try:
                wanted_keys = [
                    k for k in json.loads(prof.default_widgets_json)
                    if k in WIDGET_CATALOG and k not in LEGACY_DEPRECATED_WIDGET_KEYS
                ]
            except ValueError:
                wanted_keys = []
        if not wanted_keys:
            wanted_keys = [
                'ops_brand_welcome',
                'ops_live_pulse_radar',
                'ops_voice_quick_note',
                'ops_workshop_activity_chart',
                'ops_watchtower_printers',
                'ops_kpi_primary',
                'ops_kpi_active_jobs',
                'ops_kpi_dispatch',
                'ops_kpi_open_filament',
                'ops_print_queue',
                'ops_workspace_bento',
                'ops_social_accounts',
            ]

        seq = 10
        created_rows = []
        for wkey in wanted_keys:
            meta = WIDGET_CATALOG[wkey]
            if meta['category'] == 'financial' and not can_fin:
                continue
            if wkey in WHATSAPP_WIDGET_KEYS and not can_wa:
                continue
            created_rows.append({
                'dashboard_id': self.id,
                'widget_key': wkey,
                'sequence': seq,
                'width_mode': meta['default_width'],
                'height_mode': meta.get('default_height', 'auto'),
                'custom_cols': 0,
                'custom_col_start': 0,
                'custom_height_px': 0,
                'is_visible': False if wkey == 'ops_social_accounts' else True,
                'is_collapsed': False,
                'is_pinned': False,
            })
            seq += 10

        if created_rows:
            owner_env = api.Environment(self.env.cr, self.user_id.id, {'allowed_company_ids': [self.company_id.id]})
            Widget.with_env(owner_env).with_company(self.company_id.id).create(created_rows)
        return True

    @api.model
    def action_get_or_bootstrap_my_dashboard(self):
        """Return or initialize the current user's personal dashboard for self.env.company."""
        user = self.env.user
        company = self.env.company
        if not user or not user.active:
            raise AccessError(_('Active user required.'))
        if company.id not in user.sudo().company_ids.ids:
            raise AccessError(_('User is not granted access to company %s.') % company.name)

        dash = self.search([
            ('user_id', '=', user.id),
            ('company_id', '=', company.id),
        ], limit=1)
        if not dash:
            prof = self.env['alter3d.role.workspace.profile'].resolve_profile_for_user(user)
            dash = self.with_company(company.id).create({
                'name': f'{user.name} — {company.name}',
                'company_id': company.id,
                'user_id': user.id,
                'role_profile_id': prof.id if prof else False,
            })
            dash._seed_default_widgets_for_user()
        else:
            dash._strip_legacy_duplicate_fleet_widgets()
            if not dash.sudo().widget_ids:
                dash._seed_default_widgets_for_user()
        return dash

    @api.private
    def _effective_theme_mode(self):
        self.ensure_one()
        return normalize_theme_mode(self.ui_theme_mode) or normalize_theme_mode(self.theme_preview) or 'dark'

    @api.model
    def rpc_get_shell_state(self):
        """Return global authenticated shell state (theme, language, company, WA badge, RBAC nav & launcher)."""
        dash = self.action_get_or_bootstrap_my_dashboard()
        user_lang = dash._resolve_user_lang()
        is_fr = user_lang == 'fr_FR'
        can_fin = dash._can_user_access_financial_widgets()
        can_wa = dash._can_user_access_whatsapp_widgets()
        cid = dash.company_id.id
        wa_unread = dash._compute_wa_unread_count(cid) if can_wa else 0
        _internal_items, internal_unread = dash._build_internal_discuss_items()

        allowed_companies = [
            {'id': co.id, 'name': co.name}
            for co in self.env.user.sudo().company_ids
            if co.active
        ]
        if not allowed_companies and dash.company_id:
            allowed_companies = [{'id': dash.company_id.id, 'name': dash.company_id.name}]

        return {
            'dashboard_id': dash.id,
            'theme_mode': dash._effective_theme_mode(),
            'lang': user_lang,
            'is_french': is_fr,
            'animation_level': dash.animation_level or 'subtle',
            'company_id': dash.company_id.id,
            'company_name': dash.company_id.name,
            'allowed_companies': allowed_companies,
            'wa_unread_count': wa_unread,
            'internal_unread_count': internal_unread,
            'total_unread_count': wa_unread + internal_unread,
            'can_view_whatsapp': can_wa,
            'can_view_financial': can_fin,
            'nav_routes': dash._build_shell_nav_routes(can_fin, can_wa, is_fr=is_fr),
            'launcher_categories': dash._build_launcher_categories(can_fin, can_wa, is_fr=is_fr),
        }

    @api.model
    def rpc_get_shell_messages(self):
        """Return unified top-bar WhatsApp + internal Discuss messages strictly within RBAC & company bounds."""
        user = self.env.user
        if not user or not user.active or user.share:
            raise AccessError(_('Active internal user session required.'))
        dash = self.action_get_or_bootstrap_my_dashboard()
        cid = dash.company_id.id
        is_fr = dash._resolve_user_lang() == 'fr_FR'
        can_wa = dash._can_user_access_whatsapp_widgets()

        whatsapp_items = []
        sessions = []
        wa_unread = 0
        if can_wa:
            wa_data = dash._build_wa_inbox_data(cid, is_fr=is_fr)
            sessions = wa_data.get('sessions') or []
            wa_unread = dash._compute_wa_unread_count(cid)
            for th in (wa_data.get('threads') or [])[:15]:
                whatsapp_items.append({
                    'id': th['id'],
                    'thread_key': th['id'],
                    'partner_id': th['partner_id'],
                    'person': th['person'],
                    'initials': th['initials'],
                    'avatar_url': th.get('avatar_url', ''),
                    'is_silhouette': bool(th.get('is_silhouette', False)),
                    'phone_display': th['phone_display'],
                    'phone_masked': th['phone_masked'],
                    'preview': th['preview'],
                    'last_attachment_kind': th.get('last_attachment_kind', 'none'),
                    'last_time': th['last_time'],
                    'last_ts': th['last_ts'],
                    'unread_count': th['unread_count'],
                    'is_linked': th['is_linked'],
                    'line_label': th['line_label'],
                    'has_voice_note': th['has_voice_note'],
                    'channel': 'whatsapp',
                })

        internal_items, internal_unread = dash._build_internal_discuss_items()
        return {
            'whatsapp_items': whatsapp_items,
            'internal_items': internal_items,
            'wa_unread_count': wa_unread,
            'internal_unread_count': internal_unread,
            'total_unread_count': wa_unread + internal_unread,
            'sessions': sessions,
            'can_view_whatsapp': can_wa,
        }

    @api.model
    def rpc_mark_whatsapp_read(self, thread_key):
        """Mark unread inbound WhatsApp messages in a thread as read in ERP (server-side persisted)."""
        if not self._can_user_access_whatsapp_widgets():
            raise AccessError(_('WhatsApp Inbox is restricted to Owner, Manager, Sales, and Shipping roles.'))
        dash = self.action_get_or_bootstrap_my_dashboard()
        cid = dash.company_id.id
        tkey = str(thread_key or '').strip()
        if not tkey:
            return {'thread_key': '', 'marked_count': 0, 'wa_unread_count': dash._compute_wa_unread_count(cid)}

        WaMsg = self.env['alter3d.whatsapp.message'].with_company(cid)
        unread_msgs = WaMsg.search([
            ('company_id', '=', cid),
            ('direction', '=', 'inbound'),
            ('state', '=', 'received'),
            ('is_read_in_erp', '=', False),
        ])
        matched = WaMsg.browse()
        if tkey.isdigit():
            pid = int(tkey)
            matched = unread_msgs.filtered(lambda m: m.partner_id and m.partner_id.id == pid)
        elif tkey.startswith('unlinked_'):
            for m in unread_msgs:
                if m.partner_id:
                    continue
                raw_ph = (m.sudo().recipient_phone or '').strip()
                if raw_ph.lower().startswith('lid:'):
                    ph_hash = hashlib.sha256(f'{cid}:{raw_ph.lower()}'.encode('utf-8')).hexdigest()[:16]
                else:
                    norm_ph = normalize_wa_phone(raw_ph)
                    ph_hash = hashlib.sha256(f'{cid}:{norm_ph}'.encode('utf-8')).hexdigest()[:16] if norm_ph else ''
                if (
                    (ph_hash and f'unlinked_{ph_hash}' == tkey)
                    or f'unlinked_{m.recipient_phone_masked or m.id}' == tkey
                ):
                    matched |= m
        marked = matched._mark_read_in_erp_internal() if matched else 0
        return {
            'thread_key': tkey,
            'marked_count': marked,
            'wa_unread_count': dash._compute_wa_unread_count(cid),
        }

    @api.model
    def rpc_poll_live_sync(self):
        """Throttled (>=6s/company) live WA + Bambu sync returning fresh unread counts and fleet status."""
        user = self.env.user
        if not user or not user.active or user.share:
            raise AccessError(_('Active internal user session required.'))
        dash = self.action_get_or_bootstrap_my_dashboard()
        cid = dash.company_id.id
        is_fr = dash._resolve_user_lang() == 'fr_FR'

        did_sync = False
        sync_errors = []
        if not odoo.tools.config.get('test_enable'):
            now_mono = time.monotonic()
            should_run = False
            with _LIVE_SYNC_LOCK:
                last_mono = _LIVE_SYNC_LAST_POLL.get(cid, 0.0)
                if (now_mono - last_mono) >= 15.0:
                    _LIVE_SYNC_LAST_POLL[cid] = now_mono
                    should_run = True

            if should_run:
                did_sync = True
                if dash._can_user_access_whatsapp_widgets():
                    try:
                        with self.env.cr.savepoint():
                            self.env['alter3d.whatsapp.session'].sudo()._sync_live_from_evolution(cid, throttle_sec=15)
                    except Exception as exc:
                        sync_errors.append(sanitize_whatsapp_text(str(exc)))
                if dash._can_user_sync_printers():
                    try:
                        live_printers = self.env['alter3d.printer'].with_company(cid).search([
                            ('company_id', '=', cid),
                            ('ownership_type', '=', 'owned_fleet'),
                            ('bambu_connection_mode', '=', 'bambu_cloud_handy'),
                            ('bambu_live_io_enabled', '=', True),
                        ])
                        if live_printers:
                            try:
                                with self.env.cr.savepoint():
                                    live_printers.action_sync_bambu_telemetry_now()
                            except Exception as batch_exc:
                                if len(live_printers) == 1:
                                    sync_errors.append(sanitize_whatsapp_text(str(batch_exc)))
                                else:
                                    for prt in live_printers:
                                        try:
                                            with self.env.cr.savepoint():
                                                prt.action_sync_bambu_telemetry_now()
                                        except Exception as p_exc:
                                            sync_errors.append(sanitize_whatsapp_text(str(p_exc)))
                    except Exception as exc:
                        sync_errors.append(sanitize_whatsapp_text(str(exc)))

        shell_msgs = self.rpc_get_shell_messages()
        units, printing_cnt, maint_cnt = dash._build_printer_fleet_units(cid, is_fr=is_fr)
        return {
            'company_id': cid,
            'synced': did_sync,
            'throttled': not did_sync,
            'wa_unread_count': shell_msgs['wa_unread_count'],
            'internal_unread_count': shell_msgs['internal_unread_count'],
            'total_unread_count': shell_msgs['total_unread_count'],
            'whatsapp_items': shell_msgs['whatsapp_items'],
            'internal_items': shell_msgs['internal_items'],
            'sessions': shell_msgs['sessions'],
            'fleet_units': units,
            'printing_count': printing_cnt,
            'maint_count': maint_cnt,
            'errors': sync_errors,
        }

    @api.model
    def rpc_set_theme_mode(self, mode):
        """Persist user's display mode ('dark'|'light'|'mix', with safe legacy mapping) and return shell state."""
        normalized = normalize_theme_mode(mode)
        if not normalized:
            raise ValidationError(_('Display mode must be dark, light, or mix.'))
        dash = self.action_get_or_bootstrap_my_dashboard()
        dash._assert_personal_owner()
        dash.write({
            'ui_theme_mode': normalized,
            'theme_preview': normalized,
        })
        return self.rpc_get_shell_state()

    @api.model
    def rpc_switch_user_language(self, lang_code):
        """Switch the logged-in user's entire ERP language ('fr_FR' or 'en_US') strictly on self.env.user."""
        code = str(lang_code or '').strip()
        if code not in SUPPORTED_UI_LANGS:
            raise ValidationError(_('Language must be fr_FR or en_US.'))
        user = self.env.user
        if not user or not user.active:
            raise AccessError(_('Active user session required.'))

        lang_rec = self.env['res.lang'].sudo().search([
            ('code', '=', code),
            ('active', '=', True),
        ], limit=1)
        if not lang_rec:
            raise ValidationError(_('Language %s is not active in Odoo.') % code)

        # Strictly write ONLY on self.env.user itself — never mutate res.lang or another user!
        user.sudo().write({'lang': code})
        dash = self.with_context(lang=code).action_get_or_bootstrap_my_dashboard()
        payload = dash.with_context(lang=code).get_my_workspace_payload()
        payload['switched_lang'] = code
        return payload

    def action_update_preferences(
        self,
        density=None,
        animation_level=None,
        theme_preview=None,
        ui_theme_mode=None,
        spiritual_display_mode=None,
        spiritual_interval_min=None,
    ):
        """Persist density, animation_level, ui_theme_mode, spiritual feed settings, or legacy theme_preview."""
        self.ensure_one()
        self._assert_personal_owner()
        updates = {}
        if density is not None:
            if density not in ('compact', 'comfortable'):
                raise ValidationError(_('Invalid density mode: %s') % density)
            updates['density'] = density
        if animation_level is not None:
            if animation_level not in ('none', 'subtle', 'rich'):
                raise ValidationError(_('Invalid animation level: %s') % animation_level)
            updates['animation_level'] = animation_level
        if ui_theme_mode is not None:
            norm = normalize_theme_mode(ui_theme_mode)
            if not norm:
                raise ValidationError(_('Invalid display mode: %s') % ui_theme_mode)
            updates['ui_theme_mode'] = norm
            updates['theme_preview'] = norm
        if theme_preview is not None:
            valid_themes = {t[0] for t in THEME_PREVIEW_SELECTION}
            if theme_preview not in valid_themes:
                raise ValidationError(_('Invalid visual theme option: %s') % theme_preview)
            norm = normalize_theme_mode(theme_preview) or 'dark'
            updates['theme_preview'] = theme_preview
            updates.setdefault('ui_theme_mode', norm)
        if spiritual_display_mode is not None:
            if spiritual_display_mode not in SPIRITUAL_MODE_VALUES:
                raise ValidationError(_('Invalid spiritual display mode: %s') % spiritual_display_mode)
            updates['spiritual_display_mode'] = spiritual_display_mode
        if spiritual_interval_min is not None:
            if isinstance(spiritual_interval_min, bool):
                raise ValidationError(_('Spiritual rotation interval must be 1, 5, 10, 15, or 30 minutes.'))
            try:
                iv_val = int(spiritual_interval_min)
            except (TypeError, ValueError):
                raise ValidationError(_('Spiritual rotation interval must be 1, 5, 10, 15, or 30 minutes.')) from None
            if iv_val not in SPIRITUAL_INTERVAL_VALUES:
                raise ValidationError(_('Spiritual rotation interval must be 1, 5, 10, 15, or 30 minutes.'))
            updates['spiritual_interval_min'] = iv_val
        if updates:
            self.write(updates)
        return self.get_my_workspace_payload()

    @api.model
    @api.private
    def _parse_component_config(self, raw_text):
        """Parse persisted JSON component styling overrides into a safe dict."""
        if not raw_text:
            return {}
        try:
            parsed = json.loads(raw_text) if isinstance(raw_text, str) else raw_text
            return dict(parsed) if isinstance(parsed, dict) else {}
        except (TypeError, ValueError):
            return {}

    @api.model
    @api.private
    def _validate_component_config(self, raw_cfg):
        """Validate & clamp per-card component sizing/color overrides (zero raw CSS/HTML injection)."""
        if raw_cfg is None:
            return None
        if isinstance(raw_cfg, str):
            try:
                raw_cfg = json.loads(raw_cfg or '{}')
            except ValueError:
                raise ValidationError(_('component_config must be valid JSON.')) from None
        if not isinstance(raw_cfg, dict):
            raise ValidationError(_('component_config must be an object.'))

        scale_bounds = {
            'title_scale': (0.60, 2.00),
            'value_scale': (0.60, 2.40),
            'body_scale': (0.65, 1.80),
            'media_scale': (0.50, 2.20),
            'pad_scale': (0.50, 1.70),
        }
        int_bounds = {
            'orb_size_px': (56, 280),
            'mushaf_font_px': (16, 44),
        }
        bool_keys = ('show_clock', 'show_subtitle', 'show_pills')
        allowed_orb_positions = ('right', 'right_tall', 'left', 'center')

        cleaned = {}
        for k, (lo, hi) in scale_bounds.items():
            if k in raw_cfg and raw_cfg[k] is not None:
                if isinstance(raw_cfg[k], bool):
                    raise ValidationError(_('Invalid scale value for %s.') % k)
                try:
                    val = round(max(lo, min(hi, float(raw_cfg[k]))), 2)
                except (TypeError, ValueError):
                    raise ValidationError(_('Invalid scale value for %s.') % k) from None
                cleaned[k] = val

        for k, (lo, hi) in int_bounds.items():
            if k in raw_cfg and raw_cfg[k] is not None:
                if isinstance(raw_cfg[k], bool):
                    raise ValidationError(_('Invalid integer value for %s.') % k)
                try:
                    val = int(round(max(lo, min(hi, float(raw_cfg[k])))))
                except (TypeError, ValueError):
                    raise ValidationError(_('Invalid integer value for %s.') % k) from None
                cleaned[k] = val

        if 'orb_position' in raw_cfg and raw_cfg['orb_position'] is not None:
            pos = str(raw_cfg['orb_position']).strip()
            if pos not in allowed_orb_positions:
                raise ValidationError(_('Invalid orb_position: %s') % pos)
            cleaned['orb_position'] = pos

        if 'orb_colors' in raw_cfg and raw_cfg['orb_colors'] is not None:
            raw_cols = raw_cfg['orb_colors']
            if not isinstance(raw_cols, (list, tuple)) or not (4 <= len(raw_cols) <= 7):
                raise ValidationError(_('orb_colors must be a list of 4 to 7 hex colors.'))
            clean_cols = []
            for c in raw_cols:
                c_str = str(c or '').strip()
                if not re.match(r'^#[0-9A-Fa-f]{6}$', c_str):
                    raise ValidationError(_('Invalid hex color in orb_colors: %s') % c_str)
                clean_cols.append(c_str.lower())
            cleaned['orb_colors'] = clean_cols

        for k in bool_keys:
            if k in raw_cfg and raw_cfg[k] is not None:
                cleaned[k] = bool(raw_cfg[k])

        return json.dumps(cleaned, separators=(',', ':'))

    @api.model
    @api.private
    def _validate_custom_dimensions(
        self,
        custom_cols=None,
        custom_height_px=None,
        custom_col_start=None,
        custom_row_start=None,
    ):
        """Validate free 2D placement & resize bounds: cols {0,2..12}, col_start {0,1..12}, row_start {0,1..600}, height {0,80..2400}."""
        res = {}
        if custom_cols is not None:
            if isinstance(custom_cols, bool):
                raise ValidationError(_('custom_cols must be 0 or an integer between 2 and 12.'))
            try:
                cols_val = int(custom_cols)
            except (TypeError, ValueError):
                raise ValidationError(_('custom_cols must be 0 or an integer between 2 and 12.')) from None
            if cols_val != 0 and not (2 <= cols_val <= 12):
                raise ValidationError(_('custom_cols must be 0 or between 2 and 12.'))
            res['custom_cols'] = cols_val
        if custom_col_start is not None:
            if isinstance(custom_col_start, bool):
                raise ValidationError(_('custom_col_start must be 0 or an integer between 1 and 12.'))
            try:
                start_val = int(custom_col_start)
            except (TypeError, ValueError):
                raise ValidationError(_('custom_col_start must be 0 or an integer between 1 and 12.')) from None
            if start_val != 0 and not (1 <= start_val <= 12):
                raise ValidationError(_('custom_col_start must be 0 or between 1 and 12.'))
            res['custom_col_start'] = start_val
        if custom_row_start is not None:
            if isinstance(custom_row_start, bool):
                raise ValidationError(_('custom_row_start must be 0 or an integer between 1 and 600.'))
            try:
                row_val = int(custom_row_start)
            except (TypeError, ValueError):
                raise ValidationError(_('custom_row_start must be 0 or an integer between 1 and 600.')) from None
            if row_val != 0 and not (1 <= row_val <= 600):
                raise ValidationError(_('custom_row_start must be 0 or between 1 and 600.'))
            res['custom_row_start'] = row_val
        if custom_height_px is not None:
            if isinstance(custom_height_px, bool):
                raise ValidationError(_('custom_height_px must be 0 or an integer between 80 and 2400.'))
            try:
                h_val = int(custom_height_px)
            except (TypeError, ValueError):
                raise ValidationError(_('custom_height_px must be 0 or an integer between 80 and 2400.')) from None
            if h_val != 0 and not (80 <= h_val <= 2400):
                raise ValidationError(_('custom_height_px must be 0 or between 80 and 2400.'))
            res['custom_height_px'] = h_val
        return res

    def action_pin_widget(
        self,
        widget_key,
        width_mode=None,
        height_mode=None,
        custom_cols=None,
        custom_height_px=None,
        custom_col_start=None,
        custom_row_start=None,
        component_config=None,
    ):
        """Add or re-show a widget on the user's own dashboard; refuses unauthorized financial or WhatsApp widgets."""
        self.ensure_one()
        self._assert_personal_owner()
        if widget_key in LEGACY_DEPRECATED_WIDGET_KEYS:
            raise ValidationError(_(
                'The legacy duplicate fleet widget has been consolidated into the upper Printer fleet card.'
            ))
        if widget_key not in WIDGET_CATALOG:
            if isinstance(widget_key, str) and widget_key.startswith('fin_'):
                raise AccessError(_('Financial dashboard widgets are restricted to Operational Owners and Finance.'))
            raise ValidationError(_('Unknown dashboard widget key: %s') % widget_key)

        meta = WIDGET_CATALOG[widget_key]
        if meta['category'] == 'financial' and not self._can_user_access_financial_widgets():
            raise AccessError(_(
                'Phase 19A Security Refusal: Non-Owner / non-Finance users cannot add or pin financial/cost widgets.'
            ))
        if widget_key in WHATSAPP_WIDGET_KEYS and not self._can_user_access_whatsapp_widgets():
            raise AccessError(_(
                'WhatsApp Inbox dashboard widget is strictly restricted to Owner, Manager, Sales, and Shipping roles.'
            ))
        dim_vals = self._validate_custom_dimensions(
            custom_cols=custom_cols,
            custom_height_px=custom_height_px,
            custom_col_start=custom_col_start,
            custom_row_start=custom_row_start,
        )
        comp_json = self._validate_component_config(component_config) if component_config is not None else None

        Widget = self.env['alter3d.dashboard.widget']
        existing = Widget.search([
            ('dashboard_id', '=', self.id),
            ('widget_key', '=', widget_key),
        ], limit=1)
        if existing:
            vals = {'is_visible': True, 'is_collapsed': False}
            if width_mode in WIDTH_MODE_VALUES:
                vals['width_mode'] = width_mode
            if height_mode in HEIGHT_MODE_VALUES:
                vals['height_mode'] = height_mode
            vals.update(dim_vals)
            if comp_json is not None:
                vals['component_config_json'] = comp_json
            existing.write(vals)
        else:
            max_seq = max(self.widget_ids.mapped('sequence') or [0])
            Widget.create({
                'dashboard_id': self.id,
                'widget_key': widget_key,
                'sequence': max_seq + 10,
                'width_mode': width_mode if width_mode in WIDTH_MODE_VALUES else meta['default_width'],
                'height_mode': height_mode if height_mode in HEIGHT_MODE_VALUES else meta.get('default_height', 'auto'),
                'custom_cols': dim_vals.get('custom_cols', 0),
                'custom_col_start': dim_vals.get('custom_col_start', 0),
                'custom_row_start': dim_vals.get('custom_row_start', 0),
                'custom_height_px': dim_vals.get('custom_height_px', 0),
                'component_config_json': comp_json if comp_json is not None else '{}',
                'is_visible': True,
                'is_collapsed': False,
                'is_pinned': False,
            })
        return self.get_my_workspace_payload()

    def action_toggle_widget(self, widget_id, is_visible):
        """Show or hide a widget on the current user's dashboard."""
        self.ensure_one()
        self._assert_personal_owner()
        widget = self.env['alter3d.dashboard.widget'].browse(int(widget_id))
        if not widget.exists() or widget.sudo().dashboard_id.id != self.id:
            raise AccessError(_('Widget does not belong to your personal dashboard.'))
        if widget.sudo().widget_category == 'financial' and not self._can_user_access_financial_widgets():
            raise AccessError(_('Financial dashboard widgets are restricted to Operational Owners and Finance.'))
        if widget.sudo().widget_key in WHATSAPP_WIDGET_KEYS and not self._can_user_access_whatsapp_widgets():
            raise AccessError(_('WhatsApp Inbox dashboard widget is restricted to customer-facing roles.'))
        widget.write({'is_visible': bool(is_visible)})
        return self.get_my_workspace_payload()

    def action_collapse_widget(self, widget_id, is_collapsed):
        """Collapse or expand a widget container on the current user's dashboard."""
        self.ensure_one()
        self._assert_personal_owner()
        widget = self.env['alter3d.dashboard.widget'].browse(int(widget_id))
        if not widget.exists() or widget.sudo().dashboard_id.id != self.id:
            raise AccessError(_('Widget does not belong to your personal dashboard.'))
        if widget.sudo().widget_category == 'financial' and not self._can_user_access_financial_widgets():
            raise AccessError(_('Financial dashboard widgets are restricted to Operational Owners and Finance.'))
        if widget.sudo().widget_key in WHATSAPP_WIDGET_KEYS and not self._can_user_access_whatsapp_widgets():
            raise AccessError(_('WhatsApp Inbox dashboard widget is restricted to customer-facing roles.'))
        widget.write({'is_collapsed': bool(is_collapsed)})
        return self.get_my_workspace_payload()

    def action_toggle_pin_widget(self, widget_id, is_pinned):
        """Pin or unpin a widget on the current user's dashboard."""
        self.ensure_one()
        self._assert_personal_owner()
        widget = self.env['alter3d.dashboard.widget'].browse(int(widget_id))
        if not widget.exists() or widget.sudo().dashboard_id.id != self.id:
            raise AccessError(_('Widget does not belong to your personal dashboard.'))
        if widget.sudo().widget_category == 'financial' and not self._can_user_access_financial_widgets():
            raise AccessError(_('Financial dashboard widgets are restricted to Operational Owners and Finance.'))
        if widget.sudo().widget_key in WHATSAPP_WIDGET_KEYS and not self._can_user_access_whatsapp_widgets():
            raise AccessError(_('WhatsApp Inbox dashboard widget is restricted to customer-facing roles.'))
        widget.write({'is_pinned': bool(is_pinned)})
        return self.get_my_workspace_payload()

    def action_resize_widget(
        self,
        widget_id,
        width_mode=None,
        height_mode=None,
        custom_cols=None,
        custom_height_px=None,
        custom_col_start=None,
        custom_row_start=None,
        component_config=None,
    ):
        """Resize/place a widget card's preset modes, free 2D coordinates, or component styles with server validation."""
        self.ensure_one()
        self._assert_personal_owner()
        updates = {}
        if width_mode is not None:
            if width_mode not in WIDTH_MODE_VALUES:
                raise ValidationError(_('Invalid width mode: %s') % width_mode)
            updates['width_mode'] = width_mode
        if height_mode is not None:
            if height_mode not in HEIGHT_MODE_VALUES:
                raise ValidationError(_('Invalid height mode: %s') % height_mode)
            updates['height_mode'] = height_mode
        updates.update(
            self._validate_custom_dimensions(
                custom_cols=custom_cols,
                custom_height_px=custom_height_px,
                custom_col_start=custom_col_start,
                custom_row_start=custom_row_start,
            )
        )
        if component_config is not None:
            updates['component_config_json'] = self._validate_component_config(component_config)
        if not updates:
            raise ValidationError(_('Specify width_mode, height_mode, custom_cols, custom_col_start, custom_row_start, custom_height_px, or component_config.'))

        widget = self.env['alter3d.dashboard.widget'].browse(int(widget_id))
        if not widget.exists() or widget.sudo().dashboard_id.id != self.id:
            raise AccessError(_('Widget does not belong to your personal dashboard.'))
        if widget.sudo().widget_category == 'financial' and not self._can_user_access_financial_widgets():
            raise AccessError(_('Financial dashboard widgets are restricted to Operational Owners and Finance.'))
        if widget.sudo().widget_key in WHATSAPP_WIDGET_KEYS and not self._can_user_access_whatsapp_widgets():
            raise AccessError(_('WhatsApp Inbox dashboard widget is restricted to customer-facing roles.'))
        widget.write(updates)
        return self.get_my_workspace_payload()

    def action_move_widget(self, widget_id, direction='up'):
        """Move a widget earlier ('up') or later ('down') in deterministic sequence order."""
        self.ensure_one()
        self._assert_personal_owner()
        if direction not in ('up', 'down'):
            raise ValidationError(_('Direction must be up or down.'))

        can_fin = self._can_user_access_financial_widgets()
        can_wa = self._can_user_access_whatsapp_widgets()
        ordered = [
            w for w in self.widget_ids.sorted(key=lambda r: (r.sequence, r.id))
            if w.widget_key not in LEGACY_DEPRECATED_WIDGET_KEYS
            and (can_fin or w.widget_category != 'financial')
            and (can_wa or w.widget_key not in WHATSAPP_WIDGET_KEYS)
        ]
        target_idx = next((idx for idx, w in enumerate(ordered) if w.id == int(widget_id)), None)
        if target_idx is None:
            raise AccessError(_('Widget not found on your dashboard.'))

        swap_idx = target_idx - 1 if direction == 'up' else target_idx + 1
        if 0 <= swap_idx < len(ordered):
            ordered[target_idx], ordered[swap_idx] = ordered[swap_idx], ordered[target_idx]
            for pos, w in enumerate(ordered, start=1):
                w.write({'sequence': pos * 10})
        return self.get_my_workspace_payload()

    def action_reorder_widgets(self, ordered_widget_ids):
        """Persist drag-and-drop card sequence ordering for the user's own dashboard."""
        self.ensure_one()
        self._assert_personal_owner()
        if not isinstance(ordered_widget_ids, (list, tuple)):
            raise ValidationError(_('ordered_widget_ids must be a list of widget IDs.'))

        can_fin = self._can_user_access_financial_widgets()
        can_wa = self._can_user_access_whatsapp_widgets()
        allowed_map = {
            w.id: w
            for w in self.widget_ids.sorted(key=lambda r: (r.sequence, r.id))
            if w.widget_key not in LEGACY_DEPRECATED_WIDGET_KEYS
            and (can_fin or w.widget_category != 'financial')
            and (can_wa or w.widget_key not in WHATSAPP_WIDGET_KEYS)
        }

        reordered = []
        seen_ids = set()
        for raw_id in ordered_widget_ids:
            try:
                wid = int(raw_id)
            except (TypeError, ValueError):
                raise ValidationError(_('Invalid widget ID in reorder list: %s') % raw_id) from None
            if wid not in allowed_map:
                raise AccessError(_('Cannot reorder a widget outside your authorized personal dashboard.'))
            if wid not in seen_ids:
                reordered.append(allowed_map[wid])
                seen_ids.add(wid)

        for wid, widget in allowed_map.items():
            if wid not in seen_ids:
                reordered.append(widget)

        for pos, widget in enumerate(reordered, start=1):
            widget.write({'sequence': pos * 10})
        return self.get_my_workspace_payload()

    def action_save_layout_snapshot(
        self,
        widget_specs,
        density=None,
        animation_level=None,
        spiritual_display_mode=None,
        spiritual_interval_min=None,
    ):
        """Atomically persist Edit Layout draft (order, width, height, col_start, visible, collapsed, pinned, spiritual settings) with RC-5 rollback safety."""
        self.ensure_one()
        self._assert_personal_owner()
        if not isinstance(widget_specs, (list, tuple)):
            raise ValidationError(_('widget_specs must be a list of widget layout descriptors.'))

        can_fin = self._can_user_access_financial_widgets()
        can_wa = self._can_user_access_whatsapp_widgets()
        allowed_map = {
            w.id: w
            for w in self.widget_ids.sorted(key=lambda r: (r.sequence, r.id))
            if w.widget_key not in LEGACY_DEPRECATED_WIDGET_KEYS
            and (can_fin or w.widget_category != 'financial')
            and (can_wa or w.widget_key not in WHATSAPP_WIDGET_KEYS)
        }

        # Pre-validate ALL entries BEFORE writing any row (RC-5: prior valid settings preserved on error!)
        validated_updates = []
        seen_ids = set()
        for idx, spec in enumerate(widget_specs, start=1):
            if not isinstance(spec, dict):
                raise ValidationError(_('Each widget layout descriptor must be an object.'))
            try:
                wid = int(spec.get('id') or 0)
            except (TypeError, ValueError):
                raise ValidationError(_('Invalid widget ID in layout snapshot.')) from None
            if wid not in allowed_map:
                raise AccessError(_('Cannot update a widget outside your authorized personal dashboard.'))
            if wid in seen_ids:
                continue
            seen_ids.add(wid)

            w_mode = spec.get('width_mode')
            if w_mode is not None and w_mode not in WIDTH_MODE_VALUES:
                raise ValidationError(_('Invalid width mode: %s') % w_mode)
            h_mode = spec.get('height_mode')
            if h_mode is not None and h_mode not in HEIGHT_MODE_VALUES:
                raise ValidationError(_('Invalid height mode: %s') % h_mode)
            dim_vals = self._validate_custom_dimensions(
                custom_cols=spec.get('custom_cols') if 'custom_cols' in spec else None,
                custom_height_px=spec.get('custom_height_px') if 'custom_height_px' in spec else None,
                custom_col_start=spec.get('custom_col_start') if 'custom_col_start' in spec else None,
                custom_row_start=spec.get('custom_row_start') if 'custom_row_start' in spec else None,
            )

            vals = {'sequence': idx * 10}
            if w_mode is not None:
                vals['width_mode'] = w_mode
            if h_mode is not None:
                vals['height_mode'] = h_mode
            vals.update(dim_vals)
            if 'component_config' in spec and spec.get('component_config') is not None:
                vals['component_config_json'] = self._validate_component_config(spec.get('component_config'))
            if 'is_visible' in spec:
                vals['is_visible'] = bool(spec['is_visible'])
            if 'is_collapsed' in spec:
                vals['is_collapsed'] = bool(spec['is_collapsed'])
            if 'is_pinned' in spec:
                vals['is_pinned'] = bool(spec['is_pinned'])
            validated_updates.append((allowed_map[wid], vals))

        dash_updates = {}
        if density is not None:
            if density not in ('compact', 'comfortable'):
                raise ValidationError(_('Invalid density mode: %s') % density)
            dash_updates['density'] = density
        if animation_level is not None:
            if animation_level not in ('none', 'subtle', 'rich'):
                raise ValidationError(_('Invalid animation level: %s') % animation_level)
            dash_updates['animation_level'] = animation_level
        if spiritual_display_mode is not None:
            if spiritual_display_mode not in SPIRITUAL_MODE_VALUES:
                raise ValidationError(_('Invalid spiritual display mode: %s') % spiritual_display_mode)
            dash_updates['spiritual_display_mode'] = spiritual_display_mode
        if spiritual_interval_min is not None:
            if isinstance(spiritual_interval_min, bool):
                raise ValidationError(_('Spiritual rotation interval must be 1, 5, 10, 15, or 30 minutes.'))
            try:
                iv_val = int(spiritual_interval_min)
            except (TypeError, ValueError):
                raise ValidationError(_('Spiritual rotation interval must be 1, 5, 10, 15, or 30 minutes.')) from None
            if iv_val not in SPIRITUAL_INTERVAL_VALUES:
                raise ValidationError(_('Spiritual rotation interval must be 1, 5, 10, 15, or 30 minutes.'))
            dash_updates['spiritual_interval_min'] = iv_val

        with self.env.cr.savepoint():
            if dash_updates:
                self.write(dash_updates)
            next_seq = (len(validated_updates) + 1) * 10
            for widget, vals in validated_updates:
                widget.write(vals)
            for wid, widget in allowed_map.items():
                if wid not in seen_ids:
                    widget.write({'sequence': next_seq})
                    next_seq += 10

        return self.get_my_workspace_payload()

    def action_reset_default_widgets(self):
        """Reset widget cards (sequence, width_mode, height_mode, visibility, collapsed, pinned) back to role defaults."""
        self.ensure_one()
        self._assert_personal_owner()
        Profile = self.env['alter3d.role.workspace.profile']
        resolved_prof = Profile.resolve_profile_for_user(self.user_id)
        if resolved_prof and self.sudo().role_profile_id != resolved_prof:
            self.sudo().write({'role_profile_id': resolved_prof.id})
        self.sudo().widget_ids.unlink()
        self._seed_default_widgets_for_user(refresh_profile=True)
        return self.get_my_workspace_payload()

    # ------------------------------------------------------------------
    # Interactive Dashboard RPCs (Watchtower Sync, AI Chat, WhatsApp, QC)
    # ------------------------------------------------------------------
    @api.model
    def rpc_sync_watchtower_printer(self, printer_id=None):
        """Trigger safe simulated telemetry heartbeat for one or all owned fleet printers (staff gated)."""
        dash = self.action_get_or_bootstrap_my_dashboard()
        cid = dash.company_id.id
        Printer = self.env['alter3d.printer'].with_company(cid)

        if printer_id:
            target = Printer.sudo().browse(int(printer_id))
            if not target.exists() or target.company_id.id != cid or target.ownership_type != 'owned_fleet':
                raise AccessError(_('Printer not found in your company owned fleet.'))
            printers = Printer.browse(target.id)
        else:
            fleet_ids = Printer.sudo().search([
                ('company_id', '=', cid),
                ('ownership_type', '=', 'owned_fleet'),
            ]).ids
            printers = Printer.browse(fleet_ids)

        if not printers:
            if not self._can_user_sync_printers():
                raise AccessError(_('Your role is not authorized to sync printer telemetry.'))
        else:
            for prt in printers:
                prt._assert_printer_staff(require_tech_or_manager=False)
            live_cloud = printers.filtered(
                lambda p: (
                    not odoo.tools.config.get('test_enable')
                    and p.sudo().bambu_connection_mode == 'bambu_cloud_handy'
                    and p.sudo().bambu_live_io_enabled
                )
            )
            sim_printers = printers - live_cloud
            if live_cloud:
                try:
                    with self.env.cr.savepoint():
                        live_cloud.action_sync_bambu_telemetry_now()
                except Exception:
                    if len(live_cloud) == 1:
                        raise
                    synced_any = False
                    last_exc = None
                    for prt in live_cloud:
                        try:
                            with self.env.cr.savepoint():
                                prt.action_sync_bambu_telemetry_now()
                            synced_any = True
                        except Exception as p_exc:
                            last_exc = p_exc
                    if not synced_any and last_exc is not None:
                        raise last_exc
            for prt in sim_printers:
                prt.action_record_simulated_telemetry()

        payload = dash.get_my_workspace_payload()
        payload['synced_printer_ids'] = printers.ids
        payload['synced_at_display'] = fields.Datetime.context_timestamp(self, fields.Datetime.now()).strftime('%H:%M:%S')
        return payload

    @api.model
    def rpc_sync_whatsapp_dashboard(self, session_id=False):
        """Force immediate live Evolution sync across all active company WhatsApp lines (staff gated)."""
        if not self._can_user_access_whatsapp_widgets():
            raise AccessError(_(
                'WhatsApp sync is strictly restricted to Owner, Manager, Sales, and Shipping roles.'
            ))
        dash = self.action_get_or_bootstrap_my_dashboard()
        cid = dash.company_id.id
        parsed_sid = self._parse_wa_session_id(session_id)
        sync_res = self.env['alter3d.whatsapp.session'].with_company(cid).rpc_sync_all_company_sessions(
            session_id=parsed_sid
        )
        payload = dash.get_my_workspace_payload()
        payload['whatsapp_sync_result'] = sync_res
        payload['synced_at_display'] = fields.Datetime.context_timestamp(self, fields.Datetime.now()).strftime('%H:%M:%S')
        return payload

    @api.model
    def rpc_ask_dashboard_ai(self, prompt):
        """Execute an inline Darja AI Co-Pilot prompt STRICTLY under self.env.user (ZERO .sudo()!)."""
        if self.env.su or self.env.uid == SUPERUSER_ID:
            raise AccessError(_('P16-03: Dashboard AI Co-Pilot must execute under a real logged-in user, never sudo().'))
        cleaned = str(prompt or '').strip()
        if not cleaned:
            raise ValidationError(_('Enter a prompt before asking the Darja AI Co-Pilot.'))
        if len(cleaned) > 2000:
            raise ValidationError(_('AI-01: Prompt exceeds the 2,000-character safety limit.'))

        dash = self.action_get_or_bootstrap_my_dashboard()
        cid = dash.company_id.id
        Thread = self.env['alter3d.ai.thread'].with_company(cid)
        thread = Thread.search([
            ('company_id', '=', cid),
            ('user_id', '=', self.env.uid),
            ('state', '=', 'active'),
        ], order='id desc', limit=1)
        if not thread:
            thread = Thread.create({
                'company_id': cid,
                'title': f'{self.env.user.name} — Cockpit AI Console',
            })

        ai_result = thread.action_ask_copilot(prompt=cleaned)
        payload = dash.get_my_workspace_payload()
        payload['ai_result'] = ai_result
        return payload

    @api.model
    def rpc_decide_ai_proposal(self, proposal_id, decision):
        """Approve or reject a pending Draft-Only AI proposal STRICTLY under self.env.user."""
        if self.env.su or self.env.uid == SUPERUSER_ID:
            raise AccessError(_('P16-04: AI proposal decisions require a real logged-in human user.'))
        if decision not in ('approve', 'reject'):
            raise ValidationError(_('Decision must be approve or reject.'))

        dash = self.action_get_or_bootstrap_my_dashboard()
        cid = dash.company_id.id
        proposal = self.env['alter3d.ai.proposal'].with_company(cid).browse(int(proposal_id))
        proposal.check_access('write')
        if not proposal.exists() or proposal.company_id.id != cid:
            raise AccessError(_('AI proposal not found in your active company.'))

        user = self.env.user
        is_privileged = (
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        )
        if not is_privileged and proposal.requested_by.id != user.id:
            raise AccessError(_('You may only approve or reject AI proposals that you requested yourself.'))

        if decision == 'approve':
            dec_res = proposal.action_approve_and_execute()
        else:
            dec_res = proposal.action_reject()

        payload = dash.get_my_workspace_payload()
        payload['decision_result'] = {
            'proposal_id': proposal.id,
            'decision': decision,
            'state': proposal.state,
            'result': dec_res,
        }
        return payload

    @api.model
    def rpc_synthesize_ai_reply_voice(self, message_id):
        """AI-01: Synthesize an Assistant reply using ElevenLabs (.ogg/opus) when live-authorized, or browser TTS fallback."""
        if self.env.su or self.env.uid == SUPERUSER_ID:
            raise AccessError(_('P16-03: Voice playback requires a real logged-in human user, never sudo().'))
        if isinstance(message_id, bool):
            raise ValidationError(_('Invalid Assistant message identifier.'))
        try:
            mid = int(message_id or 0)
        except (TypeError, ValueError) as exc:
            raise ValidationError(_('Invalid Assistant message identifier.')) from exc
        if mid <= 0:
            raise ValidationError(_('Invalid Assistant message identifier.'))

        dash = self.action_get_or_bootstrap_my_dashboard()
        cid = dash.company_id.id
        msg = self.env['alter3d.ai.message'].with_company(cid).search(
            [('id', '=', mid), ('company_id', '=', cid)],
            limit=1,
        )
        if not msg:
            raise AccessError(_('Assistant message not found in your active company.'))
        is_owner = self.env.user.has_group('alter3d_security.group_alter3d_owner')
        if not is_owner and msg.sudo().thread_id.user_id.id != self.env.uid:
            raise AccessError(_('You can only play voice replies from your own Assistant thread.'))

        eng = self.env['alter3d.ai.voice.engine']._get_or_create_company_voice_engine(cid)
        script_lang = msg.detected_script or 'french'
        speech_lang = 'ar-DZ' if script_lang == 'darja_arabic' else ('en-US' if script_lang == 'english' else 'fr-FR')
        reply_text = str(msg.reply_text or '').strip()
        if not reply_text:
            raise ValidationError(_('Assistant message has no text to speak.'))

        from odoo.addons.alter3d_ai_copilot.models.ai_copilot_thread import _LOCAL_ONLY_SENSITIVE_TOOLS
        is_sensitive_tool = (msg.tool_used or '') in _LOCAL_ONLY_SENSITIVE_TOOLS

        if (
            not is_sensitive_tool
            and eng.transport_mode == 'live'
            and eng.adapter_kind == 'elevenlabs'
            and eng.sudo().live_authorized
            and not odoo.tools.config.get('test_enable')
        ):
            from odoo.addons.alter3d_ai_copilot.models.ai_scrubber import _AI_TOKEN
            cached_res = eng._get_or_synthesize_cached_reply_voice(
                msg=msg,
                reply_text=reply_text[:900],
                script_lang=script_lang,
                actor_uid=self.env.uid,
                _token=_AI_TOKEN,
            )
            cached_res['lang'] = speech_lang
            return cached_res
        return {
            'mode': 'browser_speech',
            'text': reply_text[:900],
            'lang': speech_lang,
            'engine_label': eng.name,
        }

    @api.model
    @api.private
    def _parse_wa_session_id(self, session_id):
        """Parse optional WhatsApp session_id safely, rejecting invalid non-integer identifiers."""
        if session_id in (False, None, '', 0):
            return False
        if isinstance(session_id, bool):
            raise ValidationError(_('Invalid WhatsApp session identifier.'))
        try:
            sid_int = int(session_id)
        except (TypeError, ValueError) as exc:
            raise ValidationError(_('Invalid WhatsApp session identifier.')) from exc
        if sid_int < 0:
            raise ValidationError(_('Invalid WhatsApp session identifier.'))
        return sid_int or False

    @api.model
    def rpc_send_dashboard_whatsapp(self, partner_id, template_family, note_text='', session_id=False):
        """Dispatch an R-21 transactional WhatsApp update from the dashboard strictly under self.env.user."""
        if not self._can_user_access_whatsapp_widgets():
            raise AccessError(_(
                'WhatsApp Inbox dispatch is strictly restricted to Owner, Manager, Sales, and Shipping roles.'
            ))
        fam = str(template_family or '').strip()
        if fam in ('inbound_reply', 'owner_approval_alert') or not fam:
            raise ValidationError(_('Select a valid customer transactional WhatsApp template family.'))
        _assert_r21_not_promotional(self.env, {'template_family': fam, 'message_category': 'transactional'})

        dash = self.action_get_or_bootstrap_my_dashboard()
        cid = dash.company_id.id
        partner = self.env['res.partner'].with_company(cid).browse(int(partner_id or 0))
        partner.check_access('read')
        if not partner.exists() or partner.company_id.id != cid:
            raise AccessError(_('Selected customer was not found in your active company.'))

        safe_note = str(note_text or '').strip()[:160]
        today_str = str(fields.Date.context_today(self))
        ctx_vars = {
            'customer_name': partner.name,
            'order_number': safe_note or f'ALT-{today_str.replace("-", "")}',
            'product': safe_note or 'Alter 3D Print',
            'tracking_number': safe_note or 'PENDING',
            'courier': 'Yalidine',
            'delivery_type': 'Stop-Desk',
            'amount': '0.00',
            'date': today_str,
        }
        stamp = fields.Datetime.now().strftime('%Y%m%d%H%M%S%f')
        idem_key = f'DASH-WA-{cid}-{partner.id}-{fam}-{stamp}'

        parsed_sid = self._parse_wa_session_id(session_id)
        if parsed_sid:
            sess_chk = self.env['alter3d.whatsapp.session'].sudo().browse(parsed_sid)
            if sess_chk.exists():
                self.env['alter3d.whatsapp.session']._assert_session_visible_to_user(sess_chk, user=self.env.user)
        msg = self.env['alter3d.whatsapp.message'].with_company(cid).dispatch_transactional_event(
            company=dash.company_id,
            template_family=fam,
            partner=partner,
            context_vars=ctx_vars,
            idempotency_key=idem_key,
            session_id=parsed_sid,
        )
        if 'alter3d.whatsapp.onboarding' in self.env:
            self.env['alter3d.whatsapp.onboarding'].sudo()._pause_by_human_for_thread(
                cid,
                norm_phone=normalize_wa_phone(partner.sudo().alter3d_wa_phone or partner.sudo().phone or ''),
                lid_id=getattr(partner.sudo(), 'alter3d_wa_lid', '') or '',
                partner_id=partner.id,
            )
        payload = dash.get_my_workspace_payload()
        payload['whatsapp_result'] = {
            'message_id': msg.id,
            'name': msg.name,
            'state': msg.state,
            'template_family': msg.template_family,
            'partner_id': partner.id,
            'rendered_body': msg.rendered_body,
        }
        return payload

    @api.model
    def rpc_send_devis_whatsapp_dashboard(self, sale_order_id, session_id=False):
        """1-Click Send Devis PDF directly to the client from the Dashboard Native WhatsApp Card."""
        if not self._can_user_access_whatsapp_widgets():
            raise AccessError(_('WhatsApp Devis dispatch is restricted to authorized commercial roles.'))
        dash = self.action_get_or_bootstrap_my_dashboard()
        cid = dash.company_id.id
        order = self.env['sale.order'].with_company(cid).browse(int(sale_order_id or 0))
        order.check_access('write')
        if not order.exists() or order.company_id.id != cid:
            raise AccessError(_('Quotation / Order not found in your active company.'))
        order.action_send_wa_devis(session_id=self._parse_wa_session_id(session_id))
        last_msg = self.env['alter3d.whatsapp.message'].with_company(cid).search([
            ('company_id', '=', cid),
            ('sale_order_id', '=', order.id),
            ('template_family', '=', 'devis_sent'),
        ], order='id desc', limit=1)
        payload = dash.get_my_workspace_payload()
        payload['whatsapp_devis_result'] = {
            'order_id': order.id,
            'order_name': order.name,
            'message_id': last_msg.id if last_msg else 0,
            'attachment_kind': last_msg.attachment_kind if last_msg else 'none',
        }
        return payload

    @api.model
    def rpc_send_whatsapp_devis(self, sale_order_id, session_id=False):
        """Canonical alias for rpc_send_devis_whatsapp_dashboard."""
        return self.rpc_send_devis_whatsapp_dashboard(sale_order_id, session_id=session_id)

    @api.model
    def rpc_send_whatsapp_manual_reply(self, thread_key, message_text, template_family='order_ready', session_id=False):
        """Send a manual R-21 guarded WhatsApp reply to a linked, consented customer thread."""
        if not self._can_user_access_whatsapp_widgets():
            raise AccessError(_(
                'WhatsApp Inbox dispatch is strictly restricted to Owner, Manager, Sales, and Shipping roles.'
            ))
        cleaned_text = str(message_text or '').strip()
        if not cleaned_text:
            raise ValidationError(_('Enter a message before sending on WhatsApp.'))

        fam = str(template_family or 'order_ready').strip()
        if fam in ('inbound_reply', 'owner_approval_alert') or not fam:
            raise ValidationError(_('Select a valid customer transactional WhatsApp template family.'))
        _assert_r21_not_promotional(self.env, {'template_family': fam, 'message_category': 'transactional'})

        dash = self.action_get_or_bootstrap_my_dashboard()
        cid = dash.company_id.id
        tkey = str(thread_key or '').strip()
        if not tkey.isdigit():
            raise ValidationError(_(
                'Link this WhatsApp contact to a company Customer with Granted order-update consent before sending.'
            ))

        partner = self.env['res.partner'].with_company(cid).browse(int(tkey))
        partner.check_access('read')
        if not partner.exists() or partner.company_id.id != cid:
            raise AccessError(_('Selected customer was not found in your active company.'))

        tmpl = self.env['alter3d.whatsapp.template']._get_or_bootstrap_family_template(dash.company_id, fam)
        if not tmpl or not tmpl.active or not tmpl.is_family_enabled or tmpl.state != 'approved':
            raise ValidationError(_('WhatsApp template family "%s" is disabled or unapproved for this company.') % fam)

        sess = self.env['alter3d.whatsapp.session']._get_or_create_company_session(
            dash.company_id,
            session_id=self._parse_wa_session_id(session_id),
        )
        phone = partner.sudo().alter3d_wa_phone or partner.sudo().phone or ''
        stamp = fields.Datetime.now().strftime('%Y%m%d%H%M%S%f')
        idem_key = f'MANUAL-WA-{cid}-{partner.id}-{stamp}'

        Msg = self.env['alter3d.whatsapp.message'].with_company(cid)
        msg = Msg.create({
            'company_id': cid,
            'session_id': sess.id,
            'template_id': tmpl.id,
            'template_family': fam,
            'partner_id': partner.id,
            'recipient_phone': phone,
            'language': partner.alter3d_wa_language or 'fr',
            'rendered_body': sanitize_whatsapp_text(cleaned_text),
            'typing_delay_sec': tmpl.typing_delay_sec,
            'idempotency_key': idem_key,
        })
        msg.action_dispatch()
        if 'alter3d.whatsapp.onboarding' in self.env:
            self.env['alter3d.whatsapp.onboarding'].sudo()._pause_by_human_for_thread(
                cid,
                norm_phone=normalize_wa_phone(phone or ''),
                lid_id=getattr(partner.sudo(), 'alter3d_wa_lid', '') or '',
                partner_id=partner.id,
            )

        payload = dash.get_my_workspace_payload()
        payload['whatsapp_result'] = {
            'message_id': msg.id,
            'name': msg.name,
            'state': msg.state,
            'template_family': msg.template_family,
            'partner_id': partner.id,
            'rendered_body': msg.rendered_body,
        }
        return payload

    @api.model
    def rpc_send_whatsapp_media(
        self,
        thread_key=None,
        filename='',
        mimetype='',
        data_base64='',
        caption='',
        template_family='order_ready',
        session_id=False,
        **kwargs,
    ):
        """Validate & dispatch an outbound WhatsApp media attachment (photo/video/audio/PDF/.3mf/.stl <= 16 MB)."""
        if not self._can_user_access_whatsapp_widgets():
            raise AccessError(_(
                'WhatsApp media dispatch is strictly restricted to Owner, Manager, Sales, and Shipping roles.'
            ))

        if isinstance(thread_key, dict):
            spec = thread_key
            thread_key = spec.get('thread_key') or spec.get('partner_id') or ''
            filename = spec.get('filename') or spec.get('file_name') or filename
            mimetype = spec.get('mimetype') or spec.get('mime_type') or mimetype
            data_base64 = spec.get('data_base64') or spec.get('base64') or spec.get('datas') or data_base64
            caption = spec.get('caption') or spec.get('message_text') or caption
            template_family = spec.get('template_family') or template_family
            session_id = spec.get('session_id', session_id)
        elif isinstance(filename, dict):
            spec = filename
            filename = spec.get('filename') or spec.get('file_name') or ''
            mimetype = spec.get('mimetype') or spec.get('mime_type') or mimetype
            data_base64 = spec.get('data_base64') or spec.get('base64') or spec.get('datas') or data_base64
            caption = spec.get('caption') or spec.get('message_text') or caption
            template_family = spec.get('template_family') or template_family
            session_id = spec.get('session_id', session_id)

        if not thread_key and kwargs.get('partner_id'):
            thread_key = kwargs.get('partner_id')
        if not filename and kwargs.get('file_name'):
            filename = kwargs.get('file_name')
        if not mimetype and kwargs.get('mime_type'):
            mimetype = kwargs.get('mime_type')
        if not data_base64:
            data_base64 = kwargs.get('base64') or kwargs.get('datas') or ''

        fam = str(template_family or 'order_ready').strip()
        if fam in ('inbound_reply', 'owner_approval_alert') or not fam:
            raise ValidationError(_('Select a valid customer transactional WhatsApp template family.'))
        _assert_r21_not_promotional(self.env, {'template_family': fam, 'message_category': 'transactional'})

        dash = self.action_get_or_bootstrap_my_dashboard()
        cid = dash.company_id.id
        tkey = str(thread_key or '').strip()
        if not tkey.isdigit():
            raise ValidationError(_(
                'Link this WhatsApp contact to a company Customer with Granted order-update consent before sending files.'
            ))

        partner = self.env['res.partner'].with_company(cid).browse(int(tkey))
        partner.check_access('read')
        if not partner.exists() or partner.company_id.id != cid:
            raise AccessError(_('Selected customer was not found in your active company.'))

        parsed_sid = self._parse_wa_session_id(session_id)

        raw_bytes, clean_mime, safe_fname, att_kind, _sha_hex = validate_wa_media_payload(
            self.env,
            data_base64,
            declared_mime=mimetype,
            declared_filename=filename,
            max_bytes=WA_OUTBOUND_MAX_BYTES,
        )

        default_labels = {
            'image': 'Photo',
            'video': 'Vidéo',
            'audio': 'Message vocal',
            'document': safe_fname or 'Document',
        }
        clean_caption = sanitize_whatsapp_text(str(caption or '').strip())[:1024]
        rendered_body = clean_caption or default_labels.get(att_kind, 'Document')

        with self.env.cr.savepoint():
            tmpl = self.env['alter3d.whatsapp.template']._get_or_bootstrap_family_template(dash.company_id, fam)
            if not tmpl or not tmpl.active or not tmpl.is_family_enabled or tmpl.state != 'approved':
                raise ValidationError(_('WhatsApp template family "%s" is disabled or unapproved for this company.') % fam)

            sess = self.env['alter3d.whatsapp.session']._get_or_create_company_session(
                dash.company_id,
                session_id=parsed_sid,
            )
            phone = partner.sudo().alter3d_wa_phone or partner.sudo().phone or ''
            stamp = fields.Datetime.now().strftime('%Y%m%d%H%M%S%f')
            idem_key = f'MEDIA-WA-{cid}-{partner.id}-{stamp}'

            Msg = self.env['alter3d.whatsapp.message'].with_company(cid)
            msg = Msg._create_outbound_media_with_bytes(
                {
                    'company_id': cid,
                    'session_id': sess.id,
                    'template_id': tmpl.id,
                    'template_family': fam,
                    'partner_id': partner.id,
                    'recipient_phone': phone,
                    'language': partner.alter3d_wa_language or 'fr',
                    'rendered_body': rendered_body,
                    'typing_delay_sec': tmpl.typing_delay_sec,
                    'media_mimetype': clean_mime,
                    'media_filename': safe_fname,
                    'media_caption': clean_caption or False,
                    'idempotency_key': idem_key,
                },
                raw_bytes=raw_bytes,
                safe_fname=safe_fname,
                clean_mime=clean_mime,
                att_kind=att_kind,
            )
            msg.action_dispatch()
        if 'alter3d.whatsapp.onboarding' in self.env:
            self.env['alter3d.whatsapp.onboarding'].sudo()._pause_by_human_for_thread(
                cid,
                norm_phone=normalize_wa_phone(phone or ''),
                lid_id=getattr(partner.sudo(), 'alter3d_wa_lid', '') or '',
                partner_id=partner.id,
            )

        payload = dash.get_my_workspace_payload()
        payload['whatsapp_media_result'] = {
            'message_id': msg.id,
            'name': msg.name,
            'state': msg.state,
            'attachment_kind': msg.attachment_kind,
            'media_url': f'/alter3d/whatsapp/media/{msg.id}',
            'media_filename': safe_fname,
            'media_mimetype': clean_mime,
            'partner_id': partner.id,
        }
        return payload

    @api.model
    def rpc_approve_wa_outbound(self, message_id):
        """Approve & send a pending_approval outbound WhatsApp PDF (Owner / Manager only)."""
        if not self._can_user_access_whatsapp_widgets():
            raise AccessError(_('WhatsApp outbound approval is restricted to authorized roles.'))
        if isinstance(message_id, bool):
            raise ValidationError(_('Invalid WhatsApp message identifier.'))
        try:
            mid = int(message_id or 0)
        except (TypeError, ValueError) as exc:
            raise ValidationError(_('Invalid WhatsApp message identifier.')) from exc
        if mid <= 0:
            raise ValidationError(_('Invalid WhatsApp message identifier.'))
        dash = self.action_get_or_bootstrap_my_dashboard()
        cid = dash.company_id.id
        msg = self.env['alter3d.whatsapp.message'].with_company(cid).browse(mid)
        if not msg.exists() or msg.sudo().company_id.id != cid:
            raise ValidationError(_('WhatsApp message not found in your active company.'))
        msg.action_approve_and_send_outbound()
        payload = dash.get_my_workspace_payload()
        payload['whatsapp_approval_result'] = {
            'ok': True,
            'message_id': msg.id,
            'name': msg.name,
            'state': msg.state,
        }
        return payload

    @api.model
    def rpc_cancel_wa_outbound(self, message_id):
        """Cancel a pending_approval outbound WhatsApp PDF without sending."""
        if not self._can_user_access_whatsapp_widgets():
            raise AccessError(_('WhatsApp outbound cancellation is restricted to authorized roles.'))
        if isinstance(message_id, bool):
            raise ValidationError(_('Invalid WhatsApp message identifier.'))
        try:
            mid = int(message_id or 0)
        except (TypeError, ValueError) as exc:
            raise ValidationError(_('Invalid WhatsApp message identifier.')) from exc
        if mid <= 0:
            raise ValidationError(_('Invalid WhatsApp message identifier.'))
        dash = self.action_get_or_bootstrap_my_dashboard()
        cid = dash.company_id.id
        msg = self.env['alter3d.whatsapp.message'].with_company(cid).browse(mid)
        if not msg.exists() or msg.sudo().company_id.id != cid:
            raise ValidationError(_('WhatsApp message not found in your active company.'))
        msg.action_cancel_pending_outbound()
        payload = dash.get_my_workspace_payload()
        payload['whatsapp_approval_result'] = {
            'ok': True,
            'message_id': msg.id,
            'name': msg.name,
            'state': msg.state,
        }
        return payload

    @api.model
    def rpc_link_whatsapp_thread_to_customer(self, message_id, partner_id, grant_consent=True):
        """Link an unlinked WhatsApp thread (phone or @lid) to an existing company Customer."""
        if not self._can_user_access_whatsapp_widgets():
            raise AccessError(_('WhatsApp customer linking is restricted to authorized commercial roles.'))
        dash = self.action_get_or_bootstrap_my_dashboard()
        cid = dash.company_id.id
        self.env['alter3d.whatsapp.message']._assert_wa_action_caller(
            cid,
            (
                'alter3d_security.group_alter3d_owner',
                'alter3d_security.group_alter3d_manager',
                'alter3d_security.group_alter3d_sales',
            ),
        )
        if isinstance(message_id, bool) or isinstance(partner_id, bool):
            raise ValidationError(_('Invalid WhatsApp message or customer identifier.'))
        try:
            msg_id_int = int(message_id or 0)
            partner_id_int = int(partner_id or 0)
        except (TypeError, ValueError) as exc:
            raise ValidationError(_('Invalid WhatsApp message or customer identifier.')) from exc

        msg = self.env['alter3d.whatsapp.message'].with_company(cid).browse(msg_id_int)
        if not msg.exists() or msg.sudo().company_id.id != cid:
            raise ValidationError(_('WhatsApp message not found in your active company.'))
        msg.check_access('read')

        partner = self.env['res.partner'].with_company(cid).browse(partner_id_int)
        if not partner.exists() or not partner.company_id or partner.company_id.id != cid:
            raise AccessError(_('Target customer not found in your active company.'))
        partner.check_access('write')
        partner._assert_partner_role_access('write', company_id=cid)
        if partner.alter3d_partner_role != 'customer':
            raise ValidationError(_('WhatsApp threads can only be linked to a company Customer.'))

        opt_out_kw = (partner.alter3d_wa_opt_out_keyword or '').strip().upper()
        can_auto_grant = (
            bool(grant_consent)
            and not partner.alter3d_wa_opt_out
            and partner.alter3d_wa_transactional_consent == 'unknown'
            and opt_out_kw not in STOP_KEYWORDS
        )

        raw_phone = str(msg.sudo().recipient_phone or '').strip()
        if raw_phone.lower().startswith('lid:'):
            # SEC3-M2: Never auto-grant transactional consent on @lid threads.
            res = self.env['res.partner'].with_company(cid).rpc_link_wa_lid_to_partner(msg.id, partner.id)
            res['consent_granted'] = False
            return res

        norm_phone = normalize_wa_phone(raw_phone)
        if not norm_phone or set(norm_phone) == {'0'}:
            raise ValidationError(_('Cannot link a thread without a valid phone number or WhatsApp LID.'))

        Suppression = self.env['alter3d.whatsapp.suppression'].sudo()
        thread_inbound_msgs = self.env['alter3d.whatsapp.message'].sudo().search([
            ('company_id', '=', cid),
            ('direction', '=', 'inbound'),
            ('recipient_phone', '=', norm_phone),
        ])
        thread_has_stop = Suppression._is_suppressed(cid, norm_phone=norm_phone) or any(
            (m.rendered_body or '').strip().upper() in STOP_KEYWORDS
            for m in thread_inbound_msgs
        )
        # SEC4-L1: Never auto-grant consent when the thread originated from a manually relabelled @lid
        # whose LID was not confirmed by Evolution sync.
        unverified_lid_msgs = self.env['alter3d.whatsapp.message'].sudo().search([
            ('company_id', '=', cid),
            ('recipient_phone', '=', norm_phone),
            ('lid_relabel_unverified', '=', True),
        ])
        if msg.sudo().lid_relabel_unverified or unverified_lid_msgs:
            check_lids = {
                m.original_lid_id
                for m in (msg.sudo() | unverified_lid_msgs)
                if m.lid_relabel_unverified and m.original_lid_id
            }
            all_sync_verified = bool(check_lids) and all(
                bool(self.env['alter3d.whatsapp.contact'].sudo().search_count([
                    ('company_id', '=', cid),
                    ('normalized_phone', '=', norm_phone),
                    ('lid_id', '=', lid_val),
                    ('lid_verified_by_sync', '=', True),
                ]))
                for lid_val in check_lids
            )
            if not all_sync_verified:
                can_auto_grant = False
        existing_partner_phones = {
            p for p in (
                partner.sudo().alter3d_wa_phone_normalized,
                partner.sudo().alter3d_phone_normalized,
                normalize_wa_phone(partner.sudo().alter3d_wa_phone or ''),
                normalize_wa_phone(partner.sudo().phone or ''),
            ) if p
        }
        phone_matches = (not existing_partner_phones) or (norm_phone in existing_partner_phones)
        consent_granted = False
        phone_confirm_required = not phone_matches

        with self.env.cr.savepoint():
            if thread_has_stop:
                Suppression._record_stop(cid, norm_phone=norm_phone, keyword='STOP', source='linked_stop_thread')
            p_vals = {'alter3d_wa_link_state': 'linked'}
            if phone_matches and not partner.alter3d_wa_phone:
                p_vals['alter3d_wa_phone'] = norm_phone
            partner.write(p_vals)
            if thread_has_stop:
                if phone_matches:
                    partner._apply_wa_stop_opt_out_internal(keyword='STOP', source='linked_stop_thread')
            elif can_auto_grant and phone_matches:
                partner.action_wa_grant_order_updates()
                consent_granted = True

            Msg = self.env['alter3d.whatsapp.message']
            unlinked_msgs = Msg.sudo().search([
                ('company_id', '=', cid),
                ('partner_id', '=', False),
                ('recipient_phone', '=', norm_phone),
            ] + Msg._line_privacy_domain())
            if unlinked_msgs:
                from odoo.addons.alter3d_whatsapp.models.whatsapp_template_message import _WA_MSG_TOKEN
                unlinked_msgs._write_msg_guarded(
                    {
                        'partner_id': partner.id,
                        'inbound_link_state': 'linked',
                    },
                    _token=_WA_MSG_TOKEN,
                )

        if msg.sudo().session_id:
            msg.sudo().session_id._notify_wa_bus_update()
        return {
            'partner_id': partner.id,
            'message_id': msg.id,
            'link_state': 'linked',
            'linked_messages': len(unlinked_msgs),
            'consent_granted': consent_granted,
            'opt_out_detected': bool(thread_has_stop),
            'phone_confirm_required': phone_confirm_required,
        }

    @api.model
    def rpc_accept_print_job_qc(self, job_id, dimensional_ok=False, surface_ok=False):
        """Accept QC & mark an owned-company Print Job Ready via real P5-07 gates (workshop roles only)."""
        dash = self.action_get_or_bootstrap_my_dashboard()
        cid = dash.company_id.id
        job = self.env['alter3d.print.job'].with_company(cid).browse(int(job_id or 0))
        if not job.exists() or job.sudo().company_id.id != cid:
            raise AccessError(_('Print Job not found in your active company.'))
        job._assert_workshop_or_commercial_actor(job.sudo().company_id, allow_sales=False)

        if job.state in ('ready', 'delivered'):
            raise ValidationError(_('Print Job %s is already Ready or Handed Over.') % job.name)
        if job.state in ('cancelled', 'failed'):
            raise ValidationError(_('Cannot accept QC on a Cancelled or Failed Print Job (%s).') % job.name)
        if job.state not in ('post_processing', 'qc_pending'):
            raise ValidationError(_(
                'Print Job %s must be in Post-Processing or QC Pending state before accepting QC.'
            ) % job.name)

        if not any(att.state == 'succeeded' for att in job.sudo().attempt_ids):
            raise ValidationError(_(
                'Record a succeeded physical print attempt on %s before accepting Quality Control.'
            ) % job.name)

        latest_qc = job.sudo().qc_check_ids.sorted(key=lambda q: q.id, reverse=True)[:1]
        if latest_qc and latest_qc.result == 'fail':
            raise ValidationError(_(
                'Print Job %s has a recorded QC Fail; open the native Print Job form for full reinspection or reprint.'
            ) % job.name)

        if job.state == 'post_processing':
            job.action_complete_postproc()

        if not latest_qc or latest_qc.result != 'pass':
            if not (bool(dimensional_ok) and bool(surface_ok)):
                raise ValidationError(_(
                    'Confirm both Dimensions OK and Surface & Layer Adhesion OK before accepting Quality Control.'
                ))
            succeeded_att = job.sudo().attempt_ids.filtered(lambda a: a.state == 'succeeded')[:1]
            self.env['alter3d.print.quality.check'].with_company(cid).create({
                'job_id': job.id,
                'attempt_id': succeeded_att.id if succeeded_att else False,
                'dimensional_ok': bool(dimensional_ok),
                'surface_ok': bool(surface_ok),
                'result': 'pass',
                'notes': 'QC checklist verified and accepted from Alter 3D Print Operations Overview.',
            })

        job.action_mark_ready()
        payload = dash.get_my_workspace_payload()
        payload['qc_result'] = {
            'job_id': job.id,
            'job_ref': job.name,
            'state': job.state,
        }
        return payload

    # ------------------------------------------------------------------
    # Helpers: Formatting, Safe Action Resolution, Shell Nav & Launcher
    # ------------------------------------------------------------------
    @api.private
    def _format_remaining_label(self, mins):
        total = int(mins or 0)
        if total <= 0:
            return '--'
        hours, rem = divmod(total, 60)
        return f'{hours}h {rem:02d}m' if hours else f'{rem}m'

    @api.private
    def _resolve_user_lang(self):
        raw = self.env.context.get('lang') or self.env.user.lang or 'en_US'
        if isinstance(raw, str) and raw.lower().startswith('fr'):
            return 'fr_FR'
        return 'en_US'

    @api.private
    def _sanitize_hex(self, raw_hex, fallback=UNASSIGNED_FILAMENT_HEX):
        cleaned = str(raw_hex or '').strip()
        if _STRICT_HEX_RE.fullmatch(cleaned):
            return cleaned
        return fallback

    @api.model
    @api.private
    def _is_synthetic_wa_message(self, m_sudo, partner_sudo=False, sess_sudo=False):
        """Return True if a WhatsApp message is marked synthetic or belongs to a non-live session."""
        return bool(m_sudo.is_synthetic or (sess_sudo and sess_sudo.transport_mode != 'live') or not sess_sudo)

    @api.private
    def _has_connected_live_wa_session(self, cid):
        """Return True when the company has at least one visible active connected live Evolution session."""
        Sess = self.env['alter3d.whatsapp.session']
        visible_sids = Sess._visible_session_ids_for_user(cid, user=self.env.user)
        if not visible_sids:
            return False
        return bool(
            Sess.sudo().search_count([
                ('id', 'in', visible_sids),
                ('company_id', '=', cid),
                ('active', '=', True),
                ('transport_mode', '=', 'live'),
                ('session_state', '=', 'connected'),
            ])
        )

    @api.private
    def _compute_wa_unread_count(self, cid):
        """Count unread inbound received WhatsApp messages strictly under self.env.user and WA-LINE-PRIVACY-01."""
        if not self._can_user_access_whatsapp_widgets():
            return 0
        try:
            visible_sids = self.env['alter3d.whatsapp.session']._visible_session_ids_for_user(cid, user=self.env.user)
            WaMsg = self.env['alter3d.whatsapp.message'].with_company(cid)
            domain = [
                ('company_id', '=', cid),
                ('direction', '=', 'inbound'),
                ('state', '=', 'received'),
                ('is_read_in_erp', '=', False),
                '|',
                ('session_id', '=', False),
                ('session_id', 'in', visible_sids),
            ]
            if self._has_connected_live_wa_session(cid):
                domain.extend([
                    ('is_synthetic', '=', False),
                    ('session_id.company_id', '=', cid),
                    ('session_id.transport_mode', '=', 'live'),
                ])
            return WaMsg.search_count(domain)
        except AccessError:
            return 0

    @api.private
    def _build_internal_discuss_items(self):
        """Build internal Discuss channel items & unread count STRICTLY under self.env.user (ZERO .sudo())."""
        items = []
        total_unread = 0
        if 'discuss.channel' not in self.env or 'discuss.channel.member' not in self.env:
            return items, 0
        try:
            channels = self.env['discuss.channel']._get_channels_as_member()
            if not channels:
                return items, 0
            members = self.env['discuss.channel.member'].search([
                ('channel_id', 'in', channels.ids),
                ('is_self', '=', True),
            ])
            member_by_ch = {m.channel_id.id: m for m in members if m.channel_id}
            MailMessage = self.env['mail.message']
            for ch in channels[:15]:
                mem = member_by_ch.get(ch.id)
                unread_cnt = int(mem.message_unread_counter or 0) if mem else 0
                total_unread += unread_cnt
                last_msg = MailMessage.search([
                    ('model', '=', 'discuss.channel'),
                    ('res_id', '=', ch.id),
                    ('message_type', 'in', ('comment', 'email', 'notification')),
                ], order='id desc', limit=1)
                raw_body = last_msg.body if last_msg else ''
                preview = html2plaintext(raw_body or '').strip().replace('\n', ' ')[:110]
                ts_dt = (last_msg.date or last_msg.create_date) if last_msg else ch.write_date
                time_short = fields.Datetime.context_timestamp(self, ts_dt).strftime('%H:%M') if ts_dt else ''
                ts_iso = fields.Datetime.to_string(ts_dt) if ts_dt else ''
                title = ch.display_name or ch.name or 'Discuss'
                parts = [p[0].upper() for p in str(title).split() if p]
                initials = ''.join(parts[:2]) or 'DI'
                items.append({
                    'id': f'discuss_{ch.id}',
                    'channel_id': ch.id,
                    'title': title,
                    'person': title,
                    'initials': initials,
                    'preview': preview,
                    'author_name': last_msg.author_id.name if (last_msg and last_msg.author_id) else '',
                    'last_time': time_short,
                    'last_ts': ts_iso,
                    'unread_count': unread_cnt,
                    'channel_type': ch.channel_type or 'channel',
                    'channel': 'internal',
                })
            items.sort(key=lambda r: (1 if r['unread_count'] > 0 else 0, r['last_ts'] or ''), reverse=True)
        except AccessError:
            return [], 0
        except Exception:
            return [], 0
        return items, total_unread

    @api.private
    def _build_whatsapp_inbox_payload(self, cid, is_fr=False):
        """Canonical alias for _build_wa_inbox_data."""
        return self._build_wa_inbox_data(cid, is_fr=is_fr)

    @api.private
    def _build_wa_inbox_data(self, cid, is_fr=False, sync_live=True):
        """Build company-scoped WhatsApp inbox data (consented customers + live Evolution threads, zero 'Unlinked Contact')."""
        if not self._can_user_access_whatsapp_widgets():
            raise AccessError(_('WhatsApp Inbox is strictly restricted to Owner, Manager, Sales, and Shipping roles.'))
        user = self.env.user
        Partner = self.env['res.partner'].with_company(cid)
        consented = Partner.search([
            ('company_id', '=', cid),
            ('alter3d_partner_role', '=', 'customer'),
            ('alter3d_wa_transactional_consent', '=', 'granted'),
            ('alter3d_wa_opt_out', '=', False),
        ], order='write_date desc, id desc', limit=20)

        all_linkable_partners = Partner.search([
            ('company_id', '=', cid),
            ('alter3d_partner_role', '=', 'customer'),
            ('alter3d_wa_opt_out', '=', False),
        ], order='write_date desc, id desc', limit=50)

        def _person_initials(full_name):
            alpha_words = [
                ''.join(ch for ch in part if ch.isalpha())
                for part in str(full_name or '').split()
            ]
            alpha_words = [w for w in alpha_words if w]
            if not alpha_words:
                return ''
            code = ''.join(w[0].upper() for w in alpha_words[:2])
            if code == 'UC':
                return alpha_words[0][0].upper()
            return code

        # Load synced alter3d.whatsapp.contact directory for this company (WA-LINE-PRIVACY-01 scoped)
        visible_sids = self.env['alter3d.whatsapp.session']._visible_session_ids_for_user(cid, user=user)
        contact_by_phone = {}
        contact_by_lid = {}
        synced_contacts = self.env['alter3d.whatsapp.contact'].browse() if 'alter3d.whatsapp.contact' in self.env else ()
        if 'alter3d.whatsapp.contact' in self.env:
            synced_contacts = self.env['alter3d.whatsapp.contact'].sudo().search([
                ('company_id', '=', cid),
                '|',
                ('session_id', '=', False),
                ('session_id', 'in', visible_sids),
            ])
            for sc in synced_contacts:
                if sc.normalized_phone and sc.normalized_phone not in contact_by_phone:
                    contact_by_phone[sc.normalized_phone] = sc
                if sc.lid_id and sc.lid_id not in contact_by_lid:
                    contact_by_lid[sc.lid_id] = sc
                rjid = (sc.remote_jid or '').strip().lower()
                if rjid.endswith('@lid'):
                    bare_lid = rjid.split('@')[0].split(':')[0].strip()
                    if bare_lid and bare_lid not in contact_by_lid:
                        contact_by_lid[bare_lid] = sc
                elif rjid.endswith(('@s.whatsapp.net', '@c.us')):
                    bare_ph = normalize_wa_phone(rjid.split('@')[0].split(':')[0].strip())
                    if bare_ph and bare_ph not in contact_by_phone:
                        contact_by_phone[bare_ph] = sc

        def _contact_avatar_url(ct_rec):
            if not ct_rec:
                return ''
            att = ct_rec.avatar_attachment_id
            if (
                att
                and att.exists()
                and not att.public
                and not att.access_token
                and att.company_id.id == cid
                and att.res_model == 'alter3d.whatsapp.contact'
                and att.res_id == ct_rec.id
            ):
                return f'/alter3d/whatsapp/contact-avatar/{ct_rec.id}'
            return ''

        customers_list = []
        for c in consented:
            c_raw_ph = c.alter3d_wa_phone or c.phone or ''
            c_phone_disp = format_wa_phone_display(c_raw_ph)
            c_norm_ph = normalize_wa_phone(c_raw_ph)
            c_avatar = (
                f'/web/image/res.partner/{c.id}/image_128'
                if bool(c.image_128)
                else _contact_avatar_url(contact_by_phone.get(c_norm_ph))
            )
            c_init = _person_initials(c.name)
            customers_list.append({
                'id': c.id,
                'name': c.name,
                'initials': c_init,
                'avatar_url': c_avatar,
                'is_silhouette': not bool(c_init),
                'phone_display': c_phone_disp,
                'phone_masked': c_phone_disp,
                'language': c.alter3d_wa_language or 'fr',
            })

        linkable_customers = [
            {
                'id': lp.id,
                'name': lp.name,
                'phone_display': format_wa_phone_display(lp.alter3d_wa_phone or lp.phone or ''),
                'consent': lp.alter3d_wa_transactional_consent or 'unknown',
                'is_refused': bool(
                    lp.alter3d_wa_opt_out
                    or lp.alter3d_wa_transactional_consent == 'refused'
                    or (lp.alter3d_wa_opt_out_keyword or '').strip().upper() in STOP_KEYWORDS
                ),
                'can_auto_grant': bool(
                    not lp.alter3d_wa_opt_out
                    and (lp.alter3d_wa_transactional_consent or 'unknown') == 'unknown'
                    and (lp.alter3d_wa_opt_out_keyword or '').strip().upper() not in STOP_KEYWORDS
                ),
            }
            for lp in all_linkable_partners
        ]

        sessions_list = []
        primary_conn_state = 'disconnected'
        has_connected_live_session = False
        try:
            with self.env.cr.savepoint():
                sess_model = self.env['alter3d.whatsapp.session'].sudo()
                if sync_live and not odoo.tools.config.get('test_enable'):
                    sess_model._sync_live_from_evolution(cid, throttle_sec=15)
                visible_sids = self.env['alter3d.whatsapp.session']._visible_session_ids_for_user(cid, user=user)
                sess_recs = sess_model.search([
                    ('id', 'in', visible_sids),
                    ('company_id', '=', cid),
                    ('active', '=', True),
                ], order='is_default desc, id asc', limit=6)
                for s in sess_recs:
                    s_phone_disp = format_wa_phone_display(s.sender_phone or '')
                    if s.transport_mode == 'live' and s.session_state == 'connected':
                        has_connected_live_session = True
                    sessions_list.append({
                        'id': s.id,
                        'name': s.name,
                        'line_slot': getattr(s, 'line_slot', 'line_1_owner'),
                        'visibility_mode': getattr(s, 'visibility_mode', 'shared_company'),
                        'auto_onboarding_enabled': bool(getattr(s, 'auto_onboarding_enabled', True)),
                        'phone_display': s_phone_disp,
                        'phone_masked': s_phone_disp,
                        'is_default': bool(s.is_default),
                        'transport_mode': s.transport_mode or 'simulation',
                        'state': s.session_state,
                    })
                # Connected line first so an offline secondary line never triggers a false QR banner
                sessions_list.sort(key=lambda item: (
                    0 if item.get('state') == 'connected' else 1,
                    0 if item.get('is_default') else 1,
                    int(item.get('id') or 0),
                ))
                if sessions_list:
                    primary_conn_state = sessions_list[0].get('state') or 'disconnected'
        except Exception:
            sessions_list = []
            primary_conn_state = 'disconnected'
            has_connected_live_session = False

        # Live WhatsApp Real Threads Filter: when a connected live Evolution session exists,
        # exclude zero-message CRM seed customers from threads AND exclude simulation/synthetic messages.
        # Keep synthetic/CRM fallback ONLY when all sessions are in simulation mode (or no connected live session).
        live_only_threads = bool(has_connected_live_session)

        has_connected = any(s.get('state') == 'connected' for s in sessions_list)
        is_disconnected = not has_connected
        if primary_conn_state == 'quarantined_post_restore':
            conn_msg = (
                'Session en quarantaine post-restauration — validation propriétaire requise.'
                if is_fr
                else 'Session in post-restore quarantine — owner release required.'
            )
        elif primary_conn_state == 'qr_pending':
            conn_msg = (
                'Appairage QR WhatsApp en attente.'
                if is_fr
                else 'WhatsApp QR pairing pending.'
            )
        elif is_disconnected:
            conn_msg = 'Session WhatsApp déconnectée.' if is_fr else 'WhatsApp session disconnected.'
        else:
            conn_msg = ''

        quotations_list = []
        if any(user.has_group(g) for g in ('alter3d_security.group_alter3d_owner', 'alter3d_security.group_alter3d_manager', 'alter3d_security.group_alter3d_sales')):
            try:
                so_recs = self.env['sale.order'].with_company(cid).search([
                    ('company_id', '=', cid),
                    ('state', '!=', 'cancel'),
                ], order='id desc', limit=16)
                for so in so_recs:
                    if (
                        so.partner_id
                        and so.partner_id.alter3d_wa_transactional_consent == 'granted'
                        and not so.partner_id.alter3d_wa_opt_out
                    ):
                        quotations_list.append({
                            'id': so.id,
                            'name': so.name,
                            'partner_id': so.partner_id.id,
                            'partner_name': so.partner_id.name,
                            'amount_label': f'{float(so.amount_total or 0.0):,.0f} DZD',
                            'state': so.state,
                        })
            except AccessError:
                quotations_list = []

        WaMsg = self.env['alter3d.whatsapp.message'].with_company(cid)
        recent_msgs = WaMsg.search([
            ('company_id', '=', cid),
            '|',
            ('session_id', '=', False),
            ('session_id', 'in', visible_sids),
        ], order='id desc', limit=80)
        messages_list = []
        threads_map = {}

        if not live_only_threads:
            for cust in customers_list:
                tid = str(cust['id'])
                threads_map[tid] = {
                    'id': tid,
                    'partner_id': cust['id'],
                    'person': cust['name'],
                    'initials': cust['initials'],
                    'avatar_url': cust.get('avatar_url', ''),
                    'is_silhouette': cust.get('is_silhouette', False),
                    'phone_display': cust['phone_display'],
                    'phone_masked': cust['phone_masked'],
                    'language': cust['language'],
                    'is_linked': True,
                    'line_label': '',
                    'session_id': sessions_list[0]['id'] if sessions_list else 0,
                    'preview': 'Prêt à répondre' if is_fr else 'Ready to message',
                    'last_attachment_kind': 'none',
                    'last_direction': 'inbound',
                    'first_message_id': 0,
                    'last_time': '',
                    'last_ts': '',
                    'unread_count': 0,
                    'has_voice_note': False,
                    'messages': [],
                }

        legacy_placeholder_bodies = {
            '[Inbound Media/Event]': 'Photo',
            'Inbound Media/Event': 'Photo',
            '[Média / Événement entrant]': 'Photo',
            '[Image]': 'Photo',
            '[Sticker]': 'Photo',
            '[Video]': 'Vidéo',
            '[Voice Note]': 'Message vocal',
            '[Document]': 'Document',
        }
        forbidden_name_tokens = frozenset({
            'unlinked contact',
            'contact non lié',
            'unknown',
            'unknown number',
            'uc',
            'nouveau client whatsapp (fiche en attente)',
            'new whatsapp client (profile pending)',
        })

        for m in reversed(recent_msgs):
            ts_dt = m.sent_at or m.create_date
            time_short = fields.Datetime.context_timestamp(self, ts_dt).strftime('%H:%M') if ts_dt else ''
            ts_iso = fields.Datetime.to_string(ts_dt) if ts_dt else ''
            m_sudo = m.sudo()
            att_sudo = m_sudo.document_attachment_id
            so_sudo = m_sudo.sale_order_id if (m_sudo.sale_order_id and m_sudo.sale_order_id.company_id.id == cid) else False
            so_ref_name = so_sudo.name if so_sudo else ''
            partner_sudo = m_sudo.partner_id if (m_sudo.partner_id and (not m_sudo.partner_id.company_id or m_sudo.partner_id.company_id.id == cid)) else False
            sess_sudo = m_sudo.session_id if (m_sudo.session_id and m_sudo.session_id.company_id.id == cid) else False

            if live_only_threads and self._is_synthetic_wa_message(m_sudo, partner_sudo=partner_sudo, sess_sudo=sess_sudo):
                continue

            slot = getattr(sess_sudo, 'line_slot', '') if sess_sudo else ''
            if slot == 'line_1_owner':
                line_label = 'Ligne 1' if is_fr else 'Line 1'
            elif slot == 'line_2_partner':
                line_label = 'Ligne 2' if is_fr else 'Line 2'
            else:
                line_label = sess_sudo.name if sess_sudo else ''

            raw_stored_phone = (m_sudo.recipient_phone or '').strip()
            raw_lid_part = ''
            matched_contact = False
            if raw_stored_phone.lower().startswith('lid:'):
                raw_lid_part = raw_stored_phone.split(':', 1)[1].split('@')[0].split(':')[0].strip()
                matched_contact = contact_by_lid.get(raw_lid_part, False)
            else:
                norm_stored = normalize_wa_phone(raw_stored_phone)
                if norm_stored:
                    matched_contact = contact_by_phone.get(norm_stored, False)

            raw_msg_phone = raw_stored_phone
            if (not raw_msg_phone or raw_msg_phone.lower().startswith('lid:')) and matched_contact and matched_contact.normalized_phone:
                raw_msg_phone = matched_contact.normalized_phone
            if (
                not raw_msg_phone
                or raw_msg_phone.lower().startswith('lid:')
                or set(re.sub(r'\D', '', raw_msg_phone)) == {'0'}
            ) and partner_sudo:
                raw_msg_phone = partner_sudo.alter3d_wa_phone or partner_sudo.phone or ''
            msg_phone_disp = format_wa_phone_display(raw_msg_phone)

            pid = partner_sudo.id if partner_sudo else 0
            is_linked = bool(pid)

            # Strict 4-level name priority — NEVER output 'Unlinked Contact', 'Contact non lié', or 'UC'!
            has_named_identity = False
            if partner_sudo and (partner_sudo.name or '').strip():
                pname = partner_sudo.name.strip()
                has_named_identity = True
            else:
                ct_push = sanitize_whatsapp_text((matched_contact.push_name or '').strip()) if matched_contact else ''
                msg_disp = sanitize_whatsapp_text((m_sudo.sender_display_name or '').strip())
                ct_push_valid = bool(
                    ct_push
                    and ct_push.lower() not in forbidden_name_tokens
                    and not re.fullmatch(r'whatsapp\s*#\d+', ct_push.lower())
                )
                msg_disp_valid = bool(
                    msg_disp
                    and msg_disp.lower() not in forbidden_name_tokens
                    and not re.fullmatch(r'whatsapp\s*#\d+', msg_disp.lower())
                )
                if ct_push_valid:
                    pname = ct_push
                    has_named_identity = True
                elif msg_disp_valid:
                    pname = msg_disp
                    has_named_identity = True
                elif msg_phone_disp:
                    pname = msg_phone_disp
                else:
                    pname = 'Nouveau client WhatsApp (Fiche en attente)'

            if partner_sudo and bool(partner_sudo.image_128):
                avatar_url = f'/web/image/res.partner/{partner_sudo.id}/image_128'
            elif matched_contact:
                avatar_url = _contact_avatar_url(matched_contact)
            else:
                avatar_url = ''

            person_init = _person_initials(pname) if has_named_identity else ''
            is_silhouette = not bool(person_init)

            att_kind = m.attachment_kind or 'none'
            is_voice = bool(m.is_voice_note or att_kind in ('voice_ogg_opus', 'audio'))
            has_private_media = bool(att_sudo and not att_sudo.public)
            media_url = f'/alter3d/whatsapp/media/{m.id}' if has_private_media else ''
            media_dl_url = f'/alter3d/whatsapp/media/{m.id}?download=1' if has_private_media else ''
            media_fname = (
                m_sudo.media_filename
                or (att_sudo.name if att_sudo else '')
                or (f'Devis_{so_ref_name}.pdf' if so_ref_name and att_kind == 'pdf_a4' else '')
            )
            media_mime = m_sudo.media_mimetype or (att_sudo.mimetype if att_sudo else '') or ''
            media_caption = m_sudo.media_caption or ''
            media_size_kb = round(int(att_sudo.file_size or 0) / 1024.0, 1) if att_sudo else 0.0

            raw_body_str = (m.rendered_body or '').strip()
            if raw_body_str in legacy_placeholder_bodies:
                if is_voice:
                    clean_body = 'Message vocal' if is_fr else 'Voice message'
                elif att_kind in ('pdf_a4', 'pdf_a6', 'document'):
                    clean_body = media_fname or 'Document'
                elif att_kind == 'video':
                    clean_body = 'Vidéo' if is_fr else 'Video'
                else:
                    clean_body = legacy_placeholder_bodies[raw_body_str]
            else:
                clean_body = raw_body_str

            msg_is_unlinked_lid = bool(not pid and (raw_stored_phone or '').lower().startswith('lid:'))
            msg_dict = {
                'id': m.id,
                'name': m.name,
                'direction': m.direction,
                'template_family': m.template_family,
                'partner_id': pid,
                'partner_name': pname,
                'phone_display': msg_phone_disp,
                'phone_masked': msg_phone_disp,
                'is_unlinked_lid': msg_is_unlinked_lid,
                'session_name': sess_sudo.name if sess_sudo else '',
                'line_label': line_label,
                'body': clean_body,
                'state': m.state,
                'is_voice_note': is_voice,
                'voice_filename': m.voice_filename or '',
                'voice_duration_sec': round(float(m.voice_duration_sec or 0.0), 1),
                'voice_transcript': m.voice_transcript_text or '',
                'attachment_kind': att_kind,
                'attachment_id': att_sudo.id if att_sudo else 0,
                'attachment_name': media_fname,
                'media_url': media_url,
                'media_download_url': media_dl_url,
                'media_mimetype': media_mime,
                'media_filename': media_fname,
                'media_caption': media_caption,
                'media_size_kb': media_size_kb,
                'sale_order_name': so_ref_name,
                'bon_livraison_ref': getattr(m_sudo, 'bon_livraison_ref', '') or '',
                'approved_by_name': m_sudo.approved_by.name if getattr(m_sudo, 'approved_by', False) else '',
                'time_short': time_short,
                'timestamp': ts_iso,
            }
            messages_list.append(msg_dict)

            if pid:
                tid = str(pid)
            else:
                eff_ph = raw_msg_phone or raw_stored_phone
                if eff_ph.lower().startswith('lid:'):
                    ph_hash = hashlib.sha256(f'{cid}:{eff_ph.lower()}'.encode('utf-8')).hexdigest()[:16]
                    tid = f'unlinked_{ph_hash}'
                else:
                    norm_ph = normalize_wa_phone(eff_ph)
                    if norm_ph:
                        ph_hash = hashlib.sha256(f'{cid}:{norm_ph}'.encode('utf-8')).hexdigest()[:16]
                        tid = f'unlinked_{ph_hash}'
                    else:
                        tid = f'unlinked_{m.recipient_phone_masked or m.id}'

            if tid not in threads_map:
                threads_map[tid] = {
                    'id': tid,
                    'partner_id': pid,
                    'person': pname,
                    'initials': person_init,
                    'avatar_url': avatar_url,
                    'is_silhouette': is_silhouette,
                    'phone_display': msg_phone_disp,
                    'phone_masked': msg_phone_disp,
                    'language': m.language or 'fr',
                    'is_linked': is_linked,
                    'is_unlinked_lid': False,
                    'unlinked_lid_message_id': 0,
                    'line_label': line_label,
                    'session_id': sess_sudo.id if sess_sudo else 0,
                    'preview': '',
                    'last_attachment_kind': 'none',
                    'last_direction': m.direction,
                    'first_message_id': m.id,
                    'last_time': '',
                    'last_ts': '',
                    'unread_count': 0,
                    'has_voice_note': False,
                    'messages': [],
                }
            th = threads_map[tid]
            th['messages'].append(msg_dict)
            if msg_is_unlinked_lid:
                th['is_unlinked_lid'] = True
                if not th.get('unlinked_lid_message_id'):
                    th['unlinked_lid_message_id'] = m.id
            if not th.get('first_message_id'):
                th['first_message_id'] = m.id
            if not th.get('phone_display') and msg_phone_disp:
                th['phone_display'] = msg_phone_disp
                th['phone_masked'] = msg_phone_disp
            if not th.get('avatar_url') and avatar_url:
                th['avatar_url'] = avatar_url
            if not is_linked and has_named_identity:
                th['person'] = pname
                th['initials'] = person_init
                th['is_silhouette'] = is_silhouette
            elif not is_linked and (
                th.get('person', '').startswith('WhatsApp #')
                or th.get('person', '').startswith('Nouveau client WhatsApp')
            ) and msg_phone_disp:
                th['person'] = msg_phone_disp
            if line_label:
                th['line_label'] = line_label
            if sess_sudo:
                th['session_id'] = sess_sudo.id
            th['last_attachment_kind'] = att_kind
            th['last_direction'] = m.direction
            th['preview'] = (msg_dict['voice_transcript'] or msg_dict['body'] or '')[:110]
            th['last_time'] = time_short
            th['last_ts'] = ts_iso
            if is_voice:
                th['has_voice_note'] = True
            if m.direction == 'inbound' and m.state == 'received' and not m_sudo.is_read_in_erp:
                th['unread_count'] += 1

        threads_list = sorted(
            threads_map.values(),
            key=lambda th: (
                1 if th['messages'] else 0,
                th['unread_count'],
                th['last_ts'] or '',
            ),
            reverse=True,
        )

        fam_label_map_en = dict(ALLOWED_TRANSACTIONAL_FAMILIES)
        fam_label_map_fr = {
            'order_ready': 'Commande prête / Retrait',
            'devis_sent': 'Devis PDF envoyé',
            'shipping_tracking': "Suivi d'expédition",
            'payment_confirmed': 'Paiement confirmé',
            'print_started': 'Impression démarrée',
            'pickup_ready': 'Prêt au retrait',
            'quote_followup': 'Relance devis',
            'repair_update': 'Suivi réparation',
            'delivery_alert': 'Alerte livraison',
            'receipt_sent': 'Reçu envoyé',
        }
        fam_keys = ['order_ready', 'devis_sent', 'shipping_tracking']
        approved_tmpls = self.env['alter3d.whatsapp.template'].with_company(cid).search([
            ('company_id', '=', cid),
            ('state', '=', 'approved'),
            ('is_family_enabled', '=', True),
            ('template_family', 'not in', ('inbound_reply', 'owner_approval_alert')),
        ])
        for t in approved_tmpls:
            if t.template_family not in fam_keys:
                fam_keys.append(t.template_family)
        families_list = [
            {
                'key': k,
                'label': (fam_label_map_fr.get(k) if is_fr else fam_label_map_en.get(k)) or fam_label_map_en.get(k, k),
            }
            for k in fam_keys
        ]

        unread_total = sum(th['unread_count'] for th in threads_list)
        phone_contacts = []
        seen_pc_keys = set()
        if 'alter3d.whatsapp.contact' in self.env:
            for sc in synced_contacts[:500]:
                sc_rjid = (sc.remote_jid or '').strip().lower()
                if sc_rjid == '0@s.whatsapp.net':
                    continue
                sc_ph_disp = format_wa_phone_display(sc.normalized_phone or '')
                sc_name = sanitize_whatsapp_text(sc.push_name or '').strip()
                if not sc_name and not sc_ph_disp:
                    continue
                dedup_k = (sc.normalized_phone or sc.lid_id or sc_rjid or str(sc.id)).lower()
                if dedup_k in seen_pc_keys:
                    continue
                seen_pc_keys.add(dedup_k)
                disp_title = sc_name or sc_ph_disp
                sc_init = _person_initials(sc_name) if sc_name else ''
                phone_contacts.append({
                    'id': sc.id,
                    'name': disp_title,
                    'phone_display': sc_ph_disp,
                    'normalized_phone': sc.normalized_phone or '',
                    'avatar_url': _contact_avatar_url(sc),
                    'initials': sc_init,
                    'is_silhouette': not bool(sc_init),
                    'has_name': bool(sc_name),
                })
            phone_contacts.sort(key=lambda item: (0 if item.get('has_name') else 1, (item['name'] or '').lower()))

        can_approve_outbound = bool(
            user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
        )
        pending_approvals = []
        try:
            pending_recs = WaMsg.search([
                ('company_id', '=', cid),
                ('state', '=', 'pending_approval'),
                '|',
                ('session_id', '=', False),
                ('session_id', 'in', visible_sids),
            ], order='id desc', limit=20)
            for pm in pending_recs:
                pm_s = pm.sudo()
                pm_att = pm_s.document_attachment_id
                pm_partner = pm_s.partner_id
                pm_so = pm_s.sale_order_id if (pm_s.sale_order_id and pm_s.sale_order_id.company_id.id == cid) else False
                pm_ts = pm.sent_at or pm.create_date
                pm_has_media = bool(pm_att and not pm_att.public)
                pm_fname = pm_s.media_filename or (pm_att.name if pm_att else '') or 'Document.pdf'
                pending_approvals.append({
                    'id': pm.id,
                    'name': pm.name,
                    'partner_id': pm_partner.id if pm_partner else 0,
                    'partner_name': pm_partner.name if pm_partner else (
                        format_wa_phone_display(pm_s.recipient_phone or '')
                        or 'Nouveau client WhatsApp (Fiche en attente)'
                    ),
                    'phone_display': format_wa_phone_display(pm_s.recipient_phone or ''),
                    'filename': pm_fname,
                    'caption': pm_s.media_caption or pm.rendered_body or '',
                    'sale_order_name': pm_so.name if pm_so else '',
                    'bon_livraison_ref': getattr(pm_s, 'bon_livraison_ref', '') or '',
                    'media_url': f'/alter3d/whatsapp/media/{pm.id}' if pm_has_media else '',
                    'media_download_url': f'/alter3d/whatsapp/media/{pm.id}?download=1' if pm_has_media else '',
                    'media_size_kb': round(int(pm_att.file_size or 0) / 1024.0, 1) if pm_att else 0.0,
                    'time_short': fields.Datetime.context_timestamp(self, pm_ts).strftime('%H:%M') if pm_ts else '',
                })
        except Exception:
            pending_approvals = []

        lead_funnel = {}
        if 'alter3d.whatsapp.onboarding' in self.env:
            try:
                lead_funnel = self.env['alter3d.whatsapp.onboarding'].rpc_get_wa_onboarding_funnel_stats('30d')
            except Exception:
                lead_funnel = {}

        return {
            'connection_state': primary_conn_state,
            'is_disconnected': is_disconnected,
            'connection_message': conn_msg,
            'live_only_mode': live_only_threads,
            'unread_total': unread_total,
            'can_approve_outbound': can_approve_outbound,
            'pending_approvals_count': len(pending_approvals),
            'pending_approvals': pending_approvals,
            'lead_funnel': lead_funnel,
            'threads': threads_list,
            'sessions': sessions_list,
            'customers': customers_list,
            'linkable_customers': linkable_customers,
            'phone_contacts': phone_contacts,
            'quotations': quotations_list,
            'messages': messages_list,
            'families': families_list,
        }

    @api.private
    def _resolve_sidebar_action(self, xmlid=None, model_name=None, verify_read_access=False):
        """Resolve ir.actions metadata via .sudo() while enforcing user read access when requested."""
        resolved = None
        if xmlid:
            act = self.sudo().env.ref(xmlid, raise_if_not_found=False)
            if act:
                act_s = act.sudo()
                resolved = {
                    'action_xmlid': xmlid,
                    'action_id': act_s.id,
                    'res_model': getattr(act_s, 'res_model', '') or '',
                }
        if not resolved and model_name and model_name in self.env:
            act = self.env['ir.actions.act_window'].sudo().search(
                [('res_model', '=', model_name)], order='id asc', limit=1
            )
            if act:
                resolved = {'action_xmlid': '', 'action_id': act.id, 'res_model': model_name}
            else:
                resolved = {'action_xmlid': '', 'action_id': 0, 'res_model': model_name}
        if not resolved:
            return None
        if verify_read_access and resolved['res_model'] and resolved['res_model'] in self.env:
            try:
                self.env[resolved['res_model']].check_access('read')
            except AccessError:
                return None
        return resolved

    @api.private
    def _build_shell_nav_routes(self, can_fin, can_wa, is_fr=False):
        """Build canonical top Masthead PillNav items strictly filtered by user groups & model read access."""
        user = self.env.user
        is_owner = user.has_group('alter3d_security.group_alter3d_owner')
        is_mgr = user.has_group('alter3d_security.group_alter3d_manager')
        is_sales = user.has_group('alter3d_security.group_alter3d_sales')
        is_shipping = user.has_group('alter3d_security.group_alter3d_shipping')
        is_op_only = (
            user.has_group('alter3d_security.group_alter3d_printer_operator')
            and not (is_owner or is_mgr or is_sales or can_fin)
        )

        def _route(key, label_en, label_fr, icon, xmlid=None, model_name=None, is_home=False):
            if is_home:
                home_act = self._resolve_sidebar_action(
                    xmlid='alter3d_workspace_ui.action_alter3d_adjustable_workspace_client',
                )
                return {
                    'key': key,
                    'value': key,
                    'label': label_fr if is_fr else label_en,
                    'icon': icon,
                    'is_home': True,
                    'action_xmlid': home_act['action_xmlid'] if home_act else 'alter3d_workspace_ui.action_alter3d_adjustable_workspace_client',
                    'action_id': home_act['action_id'] if home_act else 0,
                    'res_model': '',
                }
            res = self._resolve_sidebar_action(xmlid=xmlid, model_name=model_name, verify_read_access=True)
            if not res:
                return None
            return {
                'key': key,
                'value': key,
                'label': label_fr if is_fr else label_en,
                'icon': icon,
                'is_home': False,
                **res,
            }

        routes = [
            _route('overview', 'Overview', 'Vue d’ensemble', 'grid', is_home=True),
            _route('workshop', 'Workshop', 'Atelier', 'printer', xmlid='alter3d_print_engine.action_alter3d_print_job'),
        ]
        if not is_op_only:
            routes.append(_route('discuss', 'Discuss', 'Discussions', 'chat', xmlid='mail.action_discuss'))
        if is_owner or is_mgr or is_sales or can_fin:
            routes.append(_route('customers', 'Customers', 'Clients', 'users', xmlid='alter3d_contacts.action_alter3d_customers'))
            routes.append(_route('sales', 'Sales', 'Ventes', 'doc', xmlid='sale.action_quotations_with_onboarding'))
        if not is_op_only and any(user.has_group(g) for g in PURCHASING_GROUPS):
            routes.append(_route('purchases', 'Purchases', 'Achats', 'purchases', xmlid='purchase.purchase_rfq', model_name='purchase.order'))
        if not is_op_only and can_fin:
            exp_xmlid = (
                'alter3d_finance.action_alter3d_workshop_expenses'
                if self.sudo().env.ref('alter3d_finance.action_alter3d_workshop_expenses', raise_if_not_found=False)
                else 'alter3d_finance.action_alter3d_petty_cash_expense'
            )
            routes.append(_route('expenses', 'Expenses', 'Dépenses', 'expenses', xmlid=exp_xmlid, model_name='alter3d.petty.cash.expense'))
        routes.append(_route('inventory', 'Inventory', 'Stock', 'spool', xmlid='alter3d_filament.action_alter3d_filament_spool'))
        if not is_op_only or is_shipping:
            routes.append(_route('shipping', 'Shipping', 'Expéditions', 'truck', xmlid='alter3d_shipping.action_alter3d_shipments'))
        routes.append(_route('pieces', 'Client pieces', 'Pièces clients', 'cube', xmlid='alter3d_documents.action_alter3d_client_piece'))
        return [r for r in routes if r]

    @api.private
    def _build_launcher_categories(self, can_fin, can_wa, is_fr=False):
        """Build Open Shelf categories with single Overview, single Sales, and strict RBAC."""
        user = self.env.user
        is_owner = user.has_group('alter3d_security.group_alter3d_owner')
        is_mgr = user.has_group('alter3d_security.group_alter3d_manager')
        is_sales = user.has_group('alter3d_security.group_alter3d_sales')
        is_partner = user.has_group('alter3d_security.group_alter3d_partner')
        is_purch = any(user.has_group(g) for g in PURCHASING_GROUPS)
        is_op_only = (
            user.has_group('alter3d_security.group_alter3d_printer_operator')
            and not (is_owner or is_mgr or is_sales or can_fin)
        )

        def _app(key, label_en, label_fr, xmlid=None, model_name=None, is_home=False, icon=None):
            icon_key = icon or key
            if is_home:
                act = self._resolve_sidebar_action(xmlid='alter3d_workspace_ui.action_alter3d_adjustable_workspace_client')
                return {
                    'key': key,
                    'id': key,
                    'icon': icon_key,
                    'label': label_fr if is_fr else label_en,
                    'is_home': True,
                    'action_xmlid': 'alter3d_workspace_ui.action_alter3d_adjustable_workspace_client',
                    'action_id': act['action_id'] if act else 0,
                    'res_model': '',
                }
            res = self._resolve_sidebar_action(xmlid=xmlid, model_name=model_name, verify_read_access=True)
            if not res:
                return None
            return {
                'key': key,
                'id': key,
                'icon': icon_key,
                'label': label_fr if is_fr else label_en,
                'is_home': False,
                **res,
            }

        categories = []

        # 1. Operations (clean daily workshop items; Overview lives on top logo, Repairs removed)
        ops_items = [
            _app('files', 'Client Pieces', 'Pièces clients', xmlid='alter3d_documents.action_alter3d_client_piece', icon='files'),
            _app('molds', 'Molds', 'Moules', xmlid='alter3d_molds.action_alter3d_mold_job', icon='molds'),
            _app('maintenance', 'Maintenance', 'Maintenance', xmlid='alter3d_maintenance.action_alter3d_machine_requests', icon='maintenance'),
        ]
        ops_items = [x for x in ops_items if x]
        if ops_items:
            categories.append({
                'key': 'operations',
                'mark': 'workspace',
                'label': 'Opérations' if is_fr else 'Operations',
                'items': ops_items,
            })

        # 2. Commercial (single Sales entry + Customers)
        if not is_op_only and (is_owner or is_mgr or is_sales or can_fin):
            comm_items = [
                _app('sales', 'Sales', 'Ventes', xmlid='sale.action_quotations_with_onboarding', icon='sales'),
                _app('contacts', 'Customers', 'Clients', xmlid='alter3d_contacts.action_alter3d_customers', icon='contacts'),
            ]
            if can_fin:
                comm_items.append(_app('invoicing', 'Payments', 'Paiements', xmlid='alter3d_sales.action_alter3d_sale_payment', icon='invoicing'))
            comm_items.extend([
                _app('ecommerce', 'Storefront', 'Boutique', model_name='alter3d.storefront', icon='ecommerce'),
                _app('funnels', 'COD Pages', 'Pages COD', model_name='alter3d.cod.funnel', icon='funnels'),
            ])
            comm_items = [x for x in comm_items if x]
            if comm_items:
                categories.append({
                    'key': 'commercial',
                    'mark': 'sales',
                    'label': 'Commercial',
                    'items': comm_items,
                })

        # 3. Production (Workshop, Printers, Stock, Shipping)
        prod_items = [
            _app('print', 'Print Jobs', 'Travaux 3D', xmlid='alter3d_print_engine.action_alter3d_print_job', icon='print'),
            _app('printers', 'Printers', 'Imprimantes', xmlid='alter3d_printer_hub.action_alter3d_printer', icon='printers'),
            _app('filament', 'Spools', 'Bobines', xmlid='alter3d_filament.action_alter3d_filament_spool', icon='filament'),
            _app('products', 'Products', 'Produits', xmlid='stock.product_template_action_product', model_name='product.template', icon='inventory'),
            _app('inventory', 'Transfers', 'Transferts', xmlid='alter3d_inventory.action_alter3d_stock_request', icon='inventory'),
        ]
        if not is_op_only:
            prod_items.append(_app('shipping', 'Shipments', 'Expéditions', xmlid='alter3d_shipping.action_alter3d_shipments', icon='shipping'))
            prod_items.append(_app('handover', 'Counter Pickups', 'Retraits comptoir', xmlid='alter3d_print_engine.action_alter3d_print_handover', icon='shipping'))
            prod_items.append(_app('export', 'Export', 'Export', xmlid='alter3d_export.action_alter3d_export_dossier', icon='export'))
        prod_items = [x for x in prod_items if x]
        if prod_items:
            categories.append({
                'key': 'production',
                'mark': 'print',
                'label': 'Production',
                'items': prod_items,
            })

        # 4. Communication (Team Chat, WhatsApp, Social, Assistant)
        if not is_op_only:
            chat_items = [
                _app('discuss', 'Team Chat', 'Discussion équipe', xmlid='mail.action_discuss', icon='discuss'),
            ]
            if can_wa:
                chat_items.append(_app('whatsapp', 'WhatsApp', 'WhatsApp', xmlid='alter3d_workspace_ui.action_alter3d_whatsapp_web_client', icon='whatsapp'))
            chat_items.append(_app('social', 'Social', 'Réseaux', xmlid='alter3d_social_hub.action_alter3d_social_account', icon='social'))
            chat_items.append(_app('copilot', 'Assistant', 'Assistant', xmlid='alter3d_ai_copilot.action_alter3d_ai_threads', icon='copilot'))
            chat_items = [x for x in chat_items if x]
            if chat_items:
                categories.append({
                    'key': 'communication',
                    'mark': 'discuss',
                    'label': 'Communication',
                    'items': chat_items,
                })

        # 5. Finance & Governance (STRICTLY Finance / Owner / Partner / Purchasing; hidden from Operator)
        if not is_op_only and (can_fin or is_partner or is_purch):
            fin_items = []
            if can_fin:
                exp_xmlid = (
                    'alter3d_finance.action_alter3d_workshop_expenses'
                    if self.sudo().env.ref('alter3d_finance.action_alter3d_workshop_expenses', raise_if_not_found=False)
                    else 'alter3d_finance.action_alter3d_petty_cash_expense'
                )
                fin_items.append(_app('expenses', 'Expenses', 'Dépenses', xmlid=exp_xmlid, model_name='alter3d.petty.cash.expense', icon='finance'))
                fin_items.append(_app('finance', 'Petty Cash', 'Petite caisse', xmlid='alter3d_finance.action_alter3d_petty_cash', icon='finance'))
                fin_items.append(_app('invoices', 'Invoices', 'Factures', xmlid='account.action_move_out_invoice_type', icon='invoicing'))
            if can_fin or is_partner:
                fin_items.append(_app('governance', 'Partner Ops', 'Opérations associés', xmlid='alter3d_security.action_alter3d_partner_operation', icon='governance'))
                fin_items.append(_app('equity', '50/50 Shareholding', 'Actionnariat 50/50', xmlid='alter3d_security.action_alter3d_company_shareholding', icon='governance'))
            if is_purch:
                fin_items.append(_app('purchases', 'Purchases', 'Achats', xmlid='purchase.purchase_rfq', model_name='purchase.order', icon='purchase'))
                fin_items.append(_app('purchase', 'Suppliers', 'Fournisseurs', xmlid='alter3d_contacts.action_alter3d_suppliers', icon='purchase'))
            fin_items = [x for x in fin_items if x]
            if fin_items:
                categories.append({
                    'key': 'finance_governance',
                    'mark': 'finance',
                    'label': 'Finance & Gouvernance' if is_fr else 'Finance & Governance',
                    'items': fin_items,
                })

        # 6. Rapports (Workshop BI, Financial BI, Ads & ROAS, Home Preferences)
        rapports_items = [
            _app('reporting', 'Workshop BI', 'BI Atelier', xmlid='alter3d_analytics.action_alter3d_kpi_operational', icon='reporting'),
        ]
        if can_fin:
            rapports_items.append(_app('analytics', 'Financial BI', 'BI Financière', xmlid='alter3d_analytics.action_alter3d_kpi_financial', icon='analytics'))
            rapports_items.append(_app('ads', 'Ads & ROAS', 'Publicité & ROAS', xmlid='alter3d_ads_roi.action_alter3d_ad_campaign', model_name='alter3d.ad.campaign', icon='ads'))
        rapports_items.append(_app('prefs', 'Home Preferences', 'Préférences accueil', xmlid='alter3d_workspace_ui.action_alter3d_my_dashboard_settings', icon='settings'))
        rapports_items = [x for x in rapports_items if x]
        if rapports_items:
            categories.append({
                'key': 'rapports',
                'mark': 'analytics',
                'label': 'Rapports' if is_fr else 'Reports',
                'items': rapports_items,
            })

        # 7. Paramètres (Owner / Manager only — all config, setup, templates, integrations & audit logs)
        if is_owner or is_mgr or user.has_group('base.group_system'):
            can_administer = is_owner or user.has_group('base.group_system')
            param_items = [
                can_administer and _app('settings', 'General Settings', 'Paramètres généraux', xmlid='base_setup.action_general_configuration', icon='settings'),
                can_administer and _app('team', 'Team & Access', 'Équipe & Accès', xmlid='alter3d_workspace_ui.action_alter3d_team_users', icon='contacts'),
                _app('companies', 'Companies & Tax', 'Sociétés & Fiscalité', xmlid='base.action_res_company_form', icon='governance'),
                _app('cost_profiles', '3D Price Profiles', 'Profils de prix 3D', xmlid='alter3d_print_engine.action_alter3d_print_cost_profile', icon='print'),
                _app('pdf_templates', 'PDF & Tickets', 'Modèles PDF & Tickets', xmlid='alter3d_documents.action_alter3d_document_layout_config', icon='documents'),
                _app('wa_sessions', 'WhatsApp Sessions', 'Sessions WhatsApp', xmlid='alter3d_whatsapp.action_alter3d_whatsapp_sessions', icon='whatsapp'),
                _app('courier_setup', 'Yalidine & Wilayas', 'Comptes Yalidine & Wilayas', xmlid='alter3d_shipping.action_alter3d_courier_accounts', icon='shipping'),
                _app('expense_cats', 'Expense Categories', 'Catégories dépenses', xmlid='alter3d_finance.action_alter3d_expense_categories', icon='finance'),
                _app('bambu_ai', 'Bambu & AI', 'Connexions Bambu & IA', xmlid='alter3d_ai_copilot.action_alter3d_ai_providers', icon='copilot'),
                _app('health', 'Health & Backups', 'Santé & Sauvegardes', xmlid='alter3d_ops_hardening.action_alter3d_system_health_check', icon='health'),
                _app('audit_log', 'Audit Log', "Journal d'audit", xmlid='alter3d_security.action_alter3d_audit_log', icon='governance'),
            ]
            param_items = [x for x in param_items if x]
            if param_items:
                categories.append({
                    'key': 'parametres',
                    'mark': 'settings',
                    'label': 'Paramètres' if is_fr else 'Settings',
                    'items': param_items,
                })

        return categories

    @api.private
    def _build_sidebar_groups(self, can_fin, can_wa, is_fr=False):
        """Legacy-compatible grouped navigation structure strictly matching user RBAC."""
        user = self.env.user
        is_owner = user.has_group('alter3d_security.group_alter3d_owner')
        is_mgr = user.has_group('alter3d_security.group_alter3d_manager')
        is_sales = user.has_group('alter3d_security.group_alter3d_sales')
        is_purch = any(user.has_group(g) for g in PURCHASING_GROUPS)
        is_op_only = (
            user.has_group('alter3d_security.group_alter3d_printer_operator')
            and not (is_owner or is_mgr or is_sales or can_fin)
        )

        groups = []

        def _make_item(key, label_en, label_fr, icon, xmlid=None, model_name=None, is_home=False):
            if is_home:
                return {
                    'key': key,
                    'label': label_fr if is_fr else label_en,
                    'icon': icon,
                    'is_home': True,
                    'action_xmlid': '',
                    'action_id': 0,
                    'res_model': '',
                }
            resolved = self._resolve_sidebar_action(xmlid=xmlid, model_name=model_name)
            if not resolved:
                return None
            return {
                'key': key,
                'label': label_fr if is_fr else label_en,
                'icon': icon,
                'is_home': False,
                **resolved,
            }

        groups.append({
            'key': 'dashboard',
            'title': 'Opérations' if is_fr else 'Operations',
            'items': [_make_item('nav_home', 'Overview', 'Vue d’ensemble', 'fa-th-large', is_home=True)],
        })

        if not is_op_only:
            comm_items = []
            if is_owner or is_mgr or is_sales or can_fin:
                comm_items.append(_make_item('nav_orders', 'Sales', 'Ventes', 'fa-file-text-o', xmlid='sale.action_orders'))
                comm_items.append(_make_item('nav_customers', 'Customers', 'Clients', 'fa-address-book-o', xmlid='alter3d_contacts.action_alter3d_customers'))
            if can_fin:
                comm_items.append(_make_item('nav_payments', 'Sale Payments', 'Paiements & Encaissements', 'fa-credit-card', xmlid='alter3d_sales.action_alter3d_sale_payment'))
            comm_items.append(_make_item('nav_pieces', 'Client pieces', 'Pièces clients', 'fa-archive', xmlid='alter3d_documents.action_alter3d_client_piece'))
            comm_items = [i for i in comm_items if i]
            if comm_items:
                groups.append({
                    'key': 'commercial',
                    'title': 'Commercial',
                    'items': comm_items,
                })

        atelier_items = [
            _make_item('nav_print_jobs', 'Workshop', 'Atelier', 'fa-cubes', xmlid='alter3d_print_engine.action_alter3d_print_job'),
            _make_item('nav_printers', 'Printer fleet', 'Imprimantes', 'fa-print', xmlid='alter3d_printer_hub.action_alter3d_printer'),
            _make_item('nav_molds', 'Molds Workshop', 'Atelier Moules', 'fa-industry', xmlid='alter3d_molds.action_alter3d_mold_job'),
        ]
        atelier_items = [i for i in atelier_items if i]
        if atelier_items:
            groups.append({
                'key': 'atelier',
                'title': 'Atelier' if is_fr else 'Workshop',
                'items': atelier_items,
            })

        stock_items = [
            _make_item('nav_spools', 'Inventory', 'Stock', 'fa-bullseye', xmlid='alter3d_filament.action_alter3d_filament_spool'),
            _make_item('nav_stock_req', 'Stock Requests', 'Demandes de Stock', 'fa-exchange', xmlid='alter3d_inventory.action_alter3d_stock_request'),
            _make_item('nav_barcode', 'Barcode Lookup', 'Scan Code-Barres', 'fa-barcode', xmlid='alter3d_inventory.action_alter3d_barcode'),
        ]
        if is_purch:
            stock_items.append(_make_item('nav_purchases', 'Purchases', 'Achats', 'fa-shopping-bag', xmlid='purchase.purchase_rfq', model_name='purchase.order'))
            stock_items.append(_make_item('nav_suppliers', 'Suppliers', 'Fournisseurs', 'fa-truck', xmlid='alter3d_contacts.action_alter3d_suppliers'))
        stock_items = [i for i in stock_items if i]
        if stock_items:
            groups.append({
                'key': 'stock',
                'title': 'Stock & Achats' if is_fr else 'Inventory & Purchasing',
                'items': stock_items,
            })

        if not is_op_only:
            ship_items = [
                _make_item('nav_shipments', 'Shipping', 'Expéditions', 'fa-paper-plane-o', xmlid='alter3d_shipping.action_alter3d_shipments'),
                _make_item('nav_handover', 'Counter Pickups', 'Retraits Comptoir', 'fa-check-square-o', xmlid='alter3d_print_engine.action_alter3d_print_handover'),
            ]
            if can_wa:
                ship_items.append(_make_item('nav_whatsapp', 'WhatsApp Center', 'Centre WhatsApp', 'fa-whatsapp', xmlid='alter3d_whatsapp.action_alter3d_whatsapp_messages'))
            ship_items = [i for i in ship_items if i]
            if ship_items:
                groups.append({
                    'key': 'delivery',
                    'title': 'Expéditions & WhatsApp' if is_fr else 'Shipping & WhatsApp',
                    'items': ship_items,
                })

            growth_items = [
                _make_item('nav_social', 'Social', 'Réseaux', 'fa-share-alt', model_name='alter3d.social.account'),
                _make_item('nav_ai', 'Assistant', 'Assistant', 'fa-comments-o', xmlid='alter3d_ai_copilot.action_alter3d_ai_threads'),
            ]
            if can_fin:
                exp_xmlid = (
                    'alter3d_finance.action_alter3d_workshop_expenses'
                    if self.sudo().env.ref('alter3d_finance.action_alter3d_workshop_expenses', raise_if_not_found=False)
                    else 'alter3d_finance.action_alter3d_petty_cash_expense'
                )
                growth_items.append(_make_item('nav_expenses', 'Expenses', 'Dépenses', 'fa-file-text-o', xmlid=exp_xmlid, model_name='alter3d.petty.cash.expense'))
                growth_items.append(_make_item('nav_ads', 'Ads ROI (Parallel FX)', 'ROI Pubs (Devises)', 'fa-line-chart', model_name='alter3d.ad.campaign'))
            if is_owner:
                growth_items.append(_make_item('nav_gov', '50/50 Governance', 'Gouvernance 50/50', 'fa-sitemap', xmlid='alter3d_security.action_alter3d_partner_operation'))
                growth_items.append(_make_item('nav_health', 'System Health', 'Santé Système', 'fa-heartbeat', xmlid='alter3d_ops_hardening.action_alter3d_system_health_check'))
            growth_items = [i for i in growth_items if i]
            if growth_items:
                groups.append({
                    'key': 'growth',
                    'title': 'Communication & Croissance' if is_fr else 'Communication & Growth',
                    'items': growth_items,
                })

        return groups

    # ------------------------------------------------------------------
    # Authoritative Production Chart Data Contract (DESIGN_CONTRACT §§9, 29-31)
    # ------------------------------------------------------------------
    @api.private
    def _resolve_job_filament_bucket(self, print_job, is_fr=False):
        """Derive composite filament bucket strictly from recorded primary spool metadata (never inferred!)."""
        spool = getattr(print_job, 'allocated_spool_id', False)
        if not spool:
            for att in print_job.attempt_ids:
                att_spool = getattr(att, 'spool_id', False)
                if att_spool:
                    spool = att_spool
                    break
        if not spool:
            for cons in getattr(print_job, 'filament_consumption_ids', ()):
                if cons.spool_id:
                    spool = cons.spool_id
                    break

        unassigned_label = 'Non attribué' if is_fr else 'Unassigned'
        if not spool:
            return {
                'key': 'unassigned',
                'material': '',
                'color_name': '',
                'finish': 'unassigned',
                'finish_label': unassigned_label,
                'label': unassigned_label,
                'hex': UNASSIGNED_FILAMENT_HEX,
                'is_glossy': False,
                'is_unassigned': True,
            }

        mat = str(getattr(spool, 'material_type', '') or '').strip()
        color_name = str(getattr(spool, 'color_name', '') or '').strip()
        raw_hex = str(getattr(spool, 'color_hex', '') or '').strip()
        finish = getattr(spool, 'finish', False)

        # Strict Data Contract: never infer color or finish from heuristics!
        if (
            not mat
            or not color_name
            or not _STRICT_HEX_RE.fullmatch(raw_hex)
            or finish not in ('matte', 'brillant')
        ):
            return {
                'key': 'unassigned',
                'material': '',
                'color_name': '',
                'finish': 'unassigned',
                'finish_label': unassigned_label,
                'label': unassigned_label,
                'hex': UNASSIGNED_FILAMENT_HEX,
                'is_glossy': False,
                'is_unassigned': True,
            }

        finish_label = ('Mat' if is_fr else 'Matte') if finish == 'matte' else 'Brillant'
        bkey = f'{mat}|{color_name.lower()}|{raw_hex.lower()}|{finish}'
        return {
            'key': bkey,
            'material': mat,
            'color_name': color_name,
            'finish': finish,
            'finish_label': finish_label,
            'label': f'{mat} · {color_name} · {finish_label}',
            'hex': raw_hex,
            'is_glossy': finish == 'brillant',
            'is_unassigned': False,
        }

    @api.private
    def _build_production_filament_periods(self, cid, is_fr=False):
        """Count 1 job per real alter3d.print.job (+ mold jobs as Unassigned) grouped by primary filament+finish."""
        PJ = self.env['alter3d.print.job'].sudo()
        MJ = self.env['alter3d.mold.job'].sudo()
        Att = self.env['alter3d.print.attempt'].sudo()
        Spool = self.env['alter3d.filament.spool'].sudo()

        today = fields.Date.context_today(self)
        start_90 = today - timedelta(days=95)
        start_90_dt = fields.Datetime.to_string(fields.Datetime.to_datetime(start_90))

        recent_prints = PJ.search([
            ('company_id', '=', cid),
            ('state', '!=', 'cancelled'),
            ('create_date', '>=', start_90_dt),
        ])
        recent_molds = MJ.search([
            ('company_id', '=', cid),
            ('state', '!=', 'cancelled'),
            ('create_date', '>=', start_90_dt),
        ])

        unassigned_label = 'Non attribué' if is_fr else 'Unassigned'
        unassigned_meta = {
            'key': 'unassigned',
            'material': '',
            'color_name': '',
            'finish': 'unassigned',
            'finish_label': unassigned_label,
            'label': unassigned_label,
            'hex': UNASSIGNED_FILAMENT_HEX,
            'is_glossy': False,
            'is_unassigned': True,
        }

        records = []
        series_meta = {}
        for job in recent_prints:
            if not job.create_date:
                continue
            jdate = fields.Datetime.context_timestamp(self, job.create_date).date()
            bucket_info = self._resolve_job_filament_bucket(job, is_fr=is_fr)
            series_meta[bucket_info['key']] = bucket_info
            records.append((jdate, 'print', bucket_info['key']))

        for mold in recent_molds:
            if not mold.create_date:
                continue
            mdate = fields.Datetime.context_timestamp(self, mold.create_date).date()
            series_meta['unassigned'] = unassigned_meta
            records.append((mdate, 'mold', 'unassigned'))

        weekdays_en = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
        weekdays_fr = ['Lun', 'Mar', 'Mer', 'Jeu', 'Ven', 'Sam', 'Dim']
        months_en = ['', 'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
        months_fr = ['', 'Jan', 'Fév', 'Mar', 'Avr', 'Mai', 'Juin', 'Juil', 'Août', 'Sep', 'Oct', 'Nov', 'Déc']
        wd_names = weekdays_fr if is_fr else weekdays_en
        mo_names = months_fr if is_fr else months_en

        def _compile_period(pkey, plabel, slot_specs):
            # slot_specs: list of (slot_label, predicate(date))
            period_counts = {}  # s_key -> [0] * len(slot_specs)
            prints_per_slot = [0] * len(slot_specs)
            molds_per_slot = [0] * len(slot_specs)

            for idx, (_slbl, pred) in enumerate(slot_specs):
                for rec_date, kind, s_key in records:
                    if pred(rec_date):
                        if kind == 'print':
                            prints_per_slot[idx] += 1
                        else:
                            molds_per_slot[idx] += 1
                        if s_key not in period_counts:
                            period_counts[s_key] = [0] * len(slot_specs)
                        period_counts[s_key][idx] += 1

            ordered_keys = sorted(
                period_counts.keys(),
                key=lambda k: (1 if k == 'unassigned' else 0, -sum(period_counts[k]), series_meta[k]['label']),
            )
            series_list = []
            max_bar = 0
            for s_key in ordered_keys:
                cnts = period_counts[s_key]
                tot = sum(cnts)
                if tot <= 0:
                    continue
                max_bar = max(max_bar, max(cnts))
                meta = series_meta[s_key]
                series_list.append({
                    **meta,
                    'counts': cnts,
                    'total': tot,
                })

            y_max = max(2, ((max_bar + 1) // 2) * 2) if max_bar > 0 else 4
            y_ticks = [y_max, y_max // 2, 0]

            buckets = []
            for idx, (slbl, _pred) in enumerate(slot_specs):
                bars = []
                slot_total = 0
                for ser in series_list:
                    c = ser['counts'][idx]
                    slot_total += c
                    bars.append({
                        'series_key': ser['key'],
                        'label': ser['label'],
                        'material': ser['material'],
                        'color_name': ser['color_name'],
                        'finish': ser['finish'],
                        'finish_label': ser['finish_label'],
                        'hex': ser['hex'],
                        'is_glossy': ser['is_glossy'],
                        'is_unassigned': ser['is_unassigned'],
                        'count': c,
                        'height_pct': round((c / float(y_max)) * 100.0, 2) if c > 0 else 0.0,
                    })
                buckets.append({
                    'key': f'{pkey}_{idx}',
                    'label': slbl,
                    'total': slot_total,
                    'prints': prints_per_slot[idx],
                    'molds': molds_per_slot[idx],
                    'bars': bars,
                })

            reconciliation_total = sum(s['total'] for s in series_list)
            return {
                'key': pkey,
                'label': plabel,
                'labels': [s[0] for s in slot_specs],
                'series': series_list,
                'buckets': buckets,
                'prints': prints_per_slot,
                'molds': molds_per_slot,
                'total_prints': sum(prints_per_slot),
                'total_molds': sum(molds_per_slot),
                'reconciliation_total': reconciliation_total,
                'max_count': max_bar,
                'y_max': y_max,
                'y_ticks': y_ticks,
                'has_data': reconciliation_total > 0,
            }

        # 7d: 7 daily slots ending today
        slots_7d = []
        for delta in range(6, -1, -1):
            d = today - timedelta(days=delta)
            slots_7d.append((wd_names[d.weekday()], lambda rd, target=d: rd == target))

        # 30d: 6 x 5-day slots ending today
        slots_30d = []
        for b in range(5, -1, -1):
            b_end = today - timedelta(days=b * 5)
            b_start = b_end - timedelta(days=4)
            lbl = f'{b_start.day} {mo_names[b_start.month]}'
            slots_30d.append((lbl, lambda rd, s=b_start, e=b_end: s <= rd <= e))

        # 90d: 3 monthly slots
        slots_90d = []
        for offset in (2, 1, 0):
            month_idx = today.month - offset
            yy = today.year
            mm = month_idx
            while mm <= 0:
                mm += 12
                yy -= 1
            slots_90d.append((mo_names[mm], lambda rd, y=yy, m=mm: rd.year == y and rd.month == m))

        periods = {
            '7d': _compile_period('7d', '7 jours' if is_fr else '7 days', slots_7d),
            '30d': _compile_period('30d', '30 jours' if is_fr else '30 days', slots_30d),
            '90d': _compile_period('90d', '90 jours' if is_fr else '90 days', slots_90d),
        }

        # Separate verified QC & material weight summary (never mixed with job counts!)
        ok_att = Att.search_count([('company_id', '=', cid), ('state', '=', 'succeeded')])
        fail_att = Att.search_count([('company_id', '=', cid), ('state', '=', 'failed')])
        tot_att = ok_att + fail_att
        qc_pass_pct = round((ok_att / float(tot_att)) * 100.0, 1) if tot_att else 100.0

        spools = Spool.search([('company_id', '=', cid)])
        verified_consumed_g = 0.0
        if 'alter3d.filament.consumption' in self.env:
            cons_recs = self.env['alter3d.filament.consumption'].sudo().search([('company_id', '=', cid)])
            verified_consumed_g = round(sum(float(c.consumed_grams or 0.0) for c in cons_recs), 1)
        if verified_consumed_g <= 0.0:
            verified_consumed_g = round(sum(float(s.consumed_grams or 0.0) for s in spools), 1)

        qc_summary = {
            'qc_pass_pct': qc_pass_pct,
            'succeeded_attempts': ok_att,
            'failed_attempts': fail_att,
            'verified_consumed_grams': verified_consumed_g,
            'active_spools_count': len(spools.filtered(lambda s: s.state == 'active')),
        }

        return periods, qc_summary

    # ------------------------------------------------------------------
    # Merged Upper Printer Fleet Builder (P1S First, A1 Second — DESIGN_CONTRACT §7)
    # ------------------------------------------------------------------
    @api.private
    def _build_printer_fleet_units(self, cid, is_fr=False):
        Prn = self.env['alter3d.printer'].sudo()
        fleet = Prn.search(
            [('company_id', '=', cid), ('ownership_type', '=', 'owned_fleet')],
            order='name asc, id asc',
        )

        def _fleet_sort_key(p):
            m = (p.printer_model or '').lower()
            n = (p.name or '').lower()
            if m.startswith('bambu_p1s') or 'p1s' in n:
                rank = 0
            elif m.startswith('bambu_a1') or 'a1' in n:
                rank = 1
            else:
                rank = 2
            return (rank, 0 if p.operational_state == 'printing' else 1, p.name or '', p.id)

        sorted_fleet = sorted(fleet, key=_fleet_sort_key)
        model_labels = dict(Prn._fields['printer_model'].selection)
        units = []
        printing_cnt = 0
        maint_cnt = 0

        for p in sorted_fleet:
            state = p.operational_state or 'idle'
            prog = round(float(p.last_progress_pct or 0.0), 1)
            prog_int = int(round(prog))
            is_a1 = (p.printer_model or '') in ('bambu_a1_ams_lite', 'bambu_a1_mini')

            if state == 'printing':
                badge = 'PRINTING'
                status_label = 'En cours' if is_fr else 'Printing'
                status_tone = 'green'
                printing_cnt += 1
            elif state == 'idle' and prog >= 99.5:
                badge = 'COMPLETE'
                status_label = 'Prêt' if is_fr else 'Ready'
                status_tone = 'green'
            elif state == 'idle':
                badge = 'IDLE'
                status_label = 'En veille' if is_fr else 'Idle'
                status_tone = 'quiet'
            elif state == 'paused':
                badge = 'PAUSED'
                status_label = 'En pause' if is_fr else 'Paused'
                status_tone = 'amber'
            elif state == 'error':
                badge = 'CANCELLED'
                status_label = 'Erreur' if is_fr else 'Error'
                status_tone = 'amber'
            else:
                badge = 'OFFLINE'
                status_label = 'Hors ligne' if is_fr else 'Offline'
                status_tone = 'quiet'

            if p.maintenance_due:
                maint_cnt += 1

            active_slot = p.queue_slot_ids.filtered(lambda q: q.state == 'active')[:1]
            active_job_ref = active_slot.job_id.name if active_slot and active_slot.job_id else ''
            fname = p.active_job_filename or (
                f"{active_job_ref.replace('/', '_')}.3mf"
                if active_job_ref
                else (('Aucun travail actif' if is_fr else 'No active job') if state == 'idle' else f"{(p.code or 'JOB').replace('/', '_')}.3mf")
            )

            nozzle_actual = round(float(p.last_nozzle_temp_c or 0.0), 1)
            nozzle_target = round(float(p.target_nozzle_temp_c or 0.0), 1)
            bed_actual = round(float(p.last_bed_temp_c or 0.0), 1)
            bed_target = round(float(p.target_bed_temp_c or 0.0), 1)
            rem_label = self._format_remaining_label(p.remaining_minutes)

            if state == 'printing':
                eta_part = (
                    (f'{rem_label} restant' if is_fr else f'{rem_label} left')
                    if rem_label != '--'
                    else ('En cours' if is_fr else 'Printing')
                )
                eta_info = f'{eta_part} · {int(round(nozzle_actual))} °C'
                display_value_mode = 'percent'
            elif state == 'paused' and prog_int > 0:
                eta_info = f"{status_label} · {int(round(nozzle_actual))} °C"
                display_value_mode = 'percent'
            else:
                idle_text = 'Aucun travail actif' if is_fr else 'No active job'
                eta_info = f'{idle_text} · {int(round(nozzle_actual))} °C'
                display_value_mode = 'ready'

            cloud_connected = bool(p.bambu_connection_mode == 'bambu_cloud_handy' and p.bambu_live_io_enabled)
            has_cloud_trays = bool(cloud_connected and any(getattr(s, 'cloud_tray_present', False) or getattr(s, 'cloud_material', False) for s in p.ams_slot_ids))
            ams_list = []
            for slot in p.ams_slot_ids.sorted('slot_number'):
                if has_cloud_trays:
                    is_loaded = bool(getattr(slot, 'cloud_tray_present', False))
                    mat = (getattr(slot, 'cloud_material', '') or '') if is_loaded else ''
                    cname = (getattr(slot, 'cloud_color_name', '') or '') if is_loaded else ''
                    if is_loaded and is_fr:
                        cname_fr = {
                            'White': 'Blanc',
                            'Black': 'Noir',
                            'Grey': 'Gris',
                            'Red': 'Rouge',
                            'Blue': 'Bleu',
                            'Cobalt Blue': 'Bleu Cobalt',
                            'Green': 'Vert',
                            'Yellow': 'Jaune',
                            'Orange': 'Orange',
                        }
                        cname = cname_fr.get(cname, cname)
                    safe_hex = (
                        self._sanitize_hex(getattr(slot, 'cloud_color_hex', '') or '', fallback='#94A3B8')
                        if is_loaded
                        else '#334155'
                    )
                    sp_label = f'{mat} {cname}'.strip() if is_loaded else ('Vide' if is_fr else 'Empty')
                    rem_g = int(getattr(slot, 'cloud_remain_pct', -1))
                    ams_list.append({
                        'id': slot.id,
                        'slot_number': slot.slot_number,
                        'slot_label': slot.slot_label,
                        'short_slot': f'A{slot.slot_number}',
                        'loaded': is_loaded,
                        'spool_name': sp_label,
                        'material': mat,
                        'color_name': cname,
                        'color_hex': safe_hex,
                        'finish': '',
                        'remaining_grams': max(0, rem_g) if rem_g >= 0 else 0,
                        'is_food_contact': False,
                    })
                else:
                    sp = slot.spool_id
                    fallback_hex = MATERIAL_COLORS.get(slot.loaded_material or '', '#64748b')
                    safe_hex = self._sanitize_hex(sp.color_hex if sp else '', fallback=fallback_hex) if sp else '#334155'
                    sp_finish = getattr(sp, 'finish', False) if sp else False
                    ams_list.append({
                        'id': slot.id,
                        'slot_number': slot.slot_number,
                        'slot_label': slot.slot_label,
                        'short_slot': f'A{slot.slot_number}',
                        'loaded': bool(sp),
                        'spool_name': sp.name if sp else ('Vide' if is_fr else 'Empty'),
                        'material': slot.loaded_material or '',
                        'color_name': slot.loaded_color or '',
                        'color_hex': safe_hex,
                        'finish': sp_finish or '',
                        'remaining_grams': round(float(slot.remaining_grams or 0.0), 1),
                        'is_food_contact': bool(slot.is_food_contact),
                    })

            short_model = 'A1 + AMS Lite' if is_a1 else (
                'P1S + AMS' if (p.printer_model or '').startswith('bambu_p1s') else model_labels.get(p.printer_model, p.printer_model or '')
            )
            raw_serial = p.bambu_device_serial or p.serial_number_display or (p.lot_id.name if p.lot_id else p.code) or ''
            masked_serial = f'***{raw_serial[-4:]}' if len(raw_serial) >= 4 else ('***' if raw_serial else '---')
            if cloud_connected:
                conn_label = 'Cloud · Connecté' if is_fr else 'Cloud · Live'
            elif p.bambu_connection_mode in ('lan_readonly', 'lan_developer') and p.bambu_live_io_enabled:
                conn_label = 'LAN · Connecté' if is_fr else 'LAN · Live'
            else:
                conn_label = 'Simulation'
            last_tel_at = fields.Datetime.to_string(p.last_telemetry_at) if p.last_telemetry_at else ''
            active_job_rec = active_slot.job_id if (active_slot and active_slot.job_id) else False
            if getattr(p, 'active_job_thumbnail', False) or getattr(p, 'active_job_thumbnail_128', False):
                active_job_thumbnail_url = f'/web/image/alter3d.printer/{p.id}/active_job_thumbnail_128'
            elif active_job_rec and getattr(active_job_rec, 'image_128', False):
                active_job_thumbnail_url = f'/web/image/alter3d.print.job/{active_job_rec.id}/image_128'
            else:
                active_job_thumbnail_url = ''
            units.append({
                'id': p.id,
                'name': p.name,
                'code': p.code or '',
                'printer_model': p.printer_model or '',
                'printer_model_label': model_labels.get(p.printer_model, p.printer_model or ''),
                'short_model': short_model,
                'is_a1': is_a1,
                'image_url': (
                    '/alter3d_workspace_ui/static/src/img/printers/bambu_a1.png'
                    if is_a1
                    else '/alter3d_workspace_ui/static/src/img/printers/bambu_p1s_matte.png'
                ),
                'active_job_thumbnail_url': active_job_thumbnail_url,
                'piece_thumbnail_url': active_job_thumbnail_url,
                'operational_state': state,
                'status_badge': badge,
                'status_label': status_label,
                'status_tone': status_tone,
                'display_value_mode': display_value_mode,
                'telemetry_state': p.telemetry_state or 'unknown',
                'cloud_connected': cloud_connected,
                'connection_label': conn_label,
                'masked_serial': masked_serial,
                'last_telemetry_at': last_tel_at,
                'nozzle_actual': nozzle_actual,
                'nozzle_target': nozzle_target,
                'bed_actual': bed_actual,
                'bed_target': bed_target,
                'current_layer': int(p.current_layer or 0),
                'total_layers': int(p.total_layers or 0),
                'remaining_minutes': int(p.remaining_minutes or 0),
                'remaining_label': rem_label,
                'eta_caption': eta_info,
                'eta_info': eta_info,
                'progress_pct': prog_int,
                'progress_float': prog,
                'job_ref': active_job_ref or fname,
                'filename': fname,
                'serial': p.serial_number_display or (p.lot_id.name if p.lot_id else p.code),
                'installed_nozzle_mm': p.installed_nozzle_mm,
                'build_plate_type': p.build_plate_type,
                'build_plate_clean': bool(p.build_plate_clean),
                'maintenance_due': bool(p.maintenance_due),
                'maintenance_banner': p.maintenance_banner or '',
                'cumulative_print_hours': round(float(p.cumulative_print_hours or 0.0), 1),
                'firmware_version': p.firmware_version or '',
                'ams_slots': ams_list,
            })

        return units, printing_cnt, maint_cnt

    @api.private
    def _build_printers_watchtower_payload(self, cid, is_fr=False):
        """Canonical helper returning owned Bambu fleet units with active_job_thumbnail_url."""
        units, printing_cnt, maint_cnt = self._build_printer_fleet_units(cid, is_fr=is_fr)
        return {
            'units': units,
            'printing_count': printing_cnt,
            'maintenance_count': maint_cnt,
        }

    @api.private
    def _build_print_queue_payload(self, cid, is_fr=False):
        """Canonical helper returning active print queue rows with piece_thumbnail_url."""
        pilot = self._build_overview_pilot_payload(
            cid,
            self._can_user_access_financial_widgets(),
            self._can_user_access_whatsapp_widgets(),
            self._can_user_sync_printers(),
            is_fr=is_fr,
        )
        return pilot.get('print_queue') or []

    # ------------------------------------------------------------------
    # Workspace Bento Builder (All | Workshop | Finance | Governance)
    # ------------------------------------------------------------------
    @api.private
    def _build_workspace_bento_data(self, cid, can_fin, is_fr=False):
        user = self.env.user
        is_partner = user.has_group('alter3d_security.group_alter3d_partner')
        can_gov = bool(can_fin or is_partner)

        Spool = self.env['alter3d.filament.spool'].sudo()
        PJ = self.env['alter3d.print.job'].sudo()
        Att = self.env['alter3d.print.attempt'].sudo()

        active_spools = Spool.search([('company_id', '=', cid), ('state', '=', 'active')])
        dry_ready = len(active_spools.filtered(lambda s: not s.needs_drying))
        ok_att = Att.search_count([('company_id', '=', cid), ('state', '=', 'succeeded')])
        tot_att = Att.search_count([('company_id', '=', cid), ('state', 'in', ('succeeded', 'failed'))])
        qc_pct = round((ok_att / float(tot_att)) * 100.0, 1) if tot_att else 100.0

        queue_total = PJ.search_count([
            ('company_id', '=', cid),
            ('state', 'in', ('design_approved', 'queued', 'printing', 'post_processing', 'qc_pending', 'ready')),
        ])

        tiles = [
            {
                'key': 'quality_spool_health',
                'group': 'workshop',
                'label': 'Qualité' if is_fr else 'Quality',
                'value_kind': 'ratio',
                'value_a': dry_ready,
                'value_b': len(active_spools),
                'value_text': f'{dry_ready} / {len(active_spools)}',
                'detail': (
                    f'Bobines sèches · QC {qc_pct:.0f}%'
                    if is_fr
                    else f'Dry spools · QC {qc_pct:.0f}%'
                ),
                'action_xmlid': 'alter3d_filament.action_alter3d_filament_spool',
            },
            {
                'key': 'print_queue_count',
                'group': 'workshop',
                'label': 'File d’impression' if is_fr else 'Print queue',
                'value_kind': 'count',
                'value': queue_total,
                'decimals': 0,
                'value_text': str(queue_total),
                'detail': 'Actifs, en file et prêts' if is_fr else 'Active, queued and ready',
                'action_xmlid': 'alter3d_print_engine.action_alter3d_print_job',
            },
        ]

        groups = [
            {'value': 'all', 'label': 'Tout' if is_fr else 'All'},
            {'value': 'workshop', 'label': 'Atelier' if is_fr else 'Workshop'},
        ]

        if can_fin:
            groups.append({'value': 'finance', 'label': 'Finance'})
            Journal = self.env['account.journal'].sudo()
            MoveLine = self.env['account.move.line'].sudo()
            liq_journals = Journal.search([('company_id', '=', cid), ('type', 'in', ('cash', 'bank'))])
            liq_accounts = liq_journals.mapped('default_account_id').filtered(lambda a: a)
            net_liq = 0.0
            if liq_accounts:
                lines = MoveLine.search([
                    ('company_id', '=', cid),
                    ('account_id', 'in', liq_accounts.ids),
                    ('parent_state', '=', 'posted'),
                ])
                net_liq = round(sum(float(l.debit or 0.0) - float(l.credit or 0.0) for l in lines), 0)

            orders = self.env['sale.order'].sudo().search([
                ('company_id', '=', cid),
                ('state', 'in', ('sale', 'done')),
            ])
            offbooks = round(sum(float(o.alter3d_margin_preview_offbooks or 0.0) for o in orders), 0)
            bal_due = round(sum(float(o.alter3d_balance_due or 0.0) for o in orders), 0)
            ccy_code = (self.company_id.currency_id.name if self.company_id.currency_id else 'DZD') or 'DZD'

            tiles.extend([
                {
                    'key': 'custody_liquidity',
                    'group': 'finance',
                    'label': 'Trésorerie' if is_fr else 'Cash & Bank',
                    'value_kind': 'money',
                    'value': net_liq,
                    'decimals': 0,
                    'currency': ccy_code,
                    'value_text': f'{net_liq:,.0f} {ccy_code}',
                    'detail': 'Soldes caisse et banque' if is_fr else 'Cash and bank balances',
                    'action_xmlid': 'alter3d_sales.action_alter3d_sale_payment',
                },
                {
                    'key': 'margin_scenarios',
                    'group': 'finance',
                    'label': 'Marges' if is_fr else 'Margins',
                    'value_kind': 'money',
                    'value': offbooks,
                    'decimals': 0,
                    'currency': ccy_code,
                    'value_text': f'{offbooks:,.0f} {ccy_code}',
                    'detail': 'Marge confirmée 0% TVA' if is_fr else 'Confirmed 0% TVA margin',
                    'action_xmlid': 'sale.action_orders',
                },
                {
                    'key': 'receivables',
                    'group': 'finance',
                    'label': 'À encaisser' if is_fr else 'To Collect',
                    'value_kind': 'money',
                    'value': bal_due,
                    'decimals': 0,
                    'currency': ccy_code,
                    'value_text': f'{bal_due:,.0f} {ccy_code}',
                    'detail': 'Solde clients à encaisser' if is_fr else 'Customer balance due',
                    'action_xmlid': 'alter3d_whatsapp.action_alter3d_owner_alerts',
                },
            ])

        if can_gov:
            groups.append({'value': 'governance', 'label': 'Gouvernance' if is_fr else 'Governance'})
            shares = self.env['alter3d.company.shareholding'].sudo().search(
                [('company_id', '=', cid)], order='share_pct desc, id asc', limit=2
            )
            p1_pct = int(round(float(shares[0].share_pct))) if len(shares) >= 1 else 50
            p2_pct = int(round(float(shares[1].share_pct))) if len(shares) >= 2 else 50
            tiles.append({
                'key': 'partner_equity',
                'group': 'governance',
                'label': f'Actionnariat {p1_pct}/{p2_pct}' if is_fr else f'{p1_pct}%/{p2_pct}% Shareholding',
                'value_kind': 'equity',
                'value_a': p1_pct,
                'value_b': p2_pct,
                'value_text': f'{p1_pct}% / {p2_pct}%',
                'detail': 'Répartition du capital' if is_fr else 'Ownership split',
                'action_xmlid': 'alter3d_security.action_alter3d_partner_operation',
            })

        return {
            'groups': groups,
            'tiles': tiles,
            'can_view_financial': can_fin,
            'can_view_governance': can_gov,
        }

    # ------------------------------------------------------------------
    # Mini Stats (Legacy-compatible 4 cards) & Live Widget Metrics
    # ------------------------------------------------------------------
    @api.private
    def _build_mini_stats(self, cid, can_fin, is_fr=False):
        PJ = self.env['alter3d.print.job'].sudo()
        MJ = self.env['alter3d.mold.job'].sudo()
        Spool = self.env['alter3d.filament.spool'].sudo()
        Shp = self.env['alter3d.shipment'].sudo()

        active_prints = PJ.search_count([('company_id', '=', cid), ('state', 'in', ('design_approved', 'queued', 'printing'))])
        printing_now = PJ.search_count([('company_id', '=', cid), ('state', '=', 'printing')])
        active_molds = MJ.search_count([('company_id', '=', cid), ('state', 'in', ('draft', 'master_ready', 'in_production', 'curing', 'qc_pending'))])
        open_spools = Spool.search([('company_id', '=', cid), ('state', '=', 'active')])
        open_kg = round(sum(float(s.remaining_grams or 0.0) for s in open_spools) / 1000.0, 2)
        pending_ship = Shp.search_count([('company_id', '=', cid), ('state', 'in', ('draft', 'booked', 'in_transit', 'booking_unknown'))])
        holds_ship = Shp.search_count([('company_id', '=', cid), ('state', '=', 'booking_unknown')])

        if can_fin:
            orders = self.env['sale.order'].sudo().search([
                ('company_id', '=', cid),
                ('state', 'in', ('sale', 'done')),
            ])
            revenue_dzd = round(sum(float(o.amount_untaxed or 0.0) for o in orders), 0)
            liq = self._compute_financial_widget_metrics('fin_cash_custody', cid, is_fr=is_fr)
            primary_card = {
                'key': 'stat_orders_revenue',
                'color_variant': 'primary',
                'spark_type': 'line',
                'label': 'Ventes' if is_fr else 'Sales',
                'value': f'{revenue_dzd:,.0f} DZD' if revenue_dzd > 0 else liq['primary_value'],
                'subtitle': f'{len(orders)} commandes' if is_fr else f'{len(orders)} orders',
                'action_xmlid': 'sale.action_orders',
                'spark_points': [38, 46, 42, 58, 54, 68, max(24, min(92, 48 + len(orders) * 5))],
            }
        else:
            primary_card = {
                'key': 'stat_queue',
                'color_variant': 'primary',
                'spark_type': 'line',
                'label': 'File d’impression' if is_fr else 'Print queue',
                'value': f'{active_prints}',
                'subtitle': f'{printing_now} en cours' if is_fr else f'{printing_now} printing',
                'action_xmlid': 'alter3d_print_engine.action_alter3d_print_job',
                'spark_points': [28, 35, 32, 49, 44, 58, max(22, min(90, 36 + active_prints * 8))],
            }

        return [
            primary_card,
            {
                'key': 'stat_active_jobs',
                'color_variant': 'info',
                'spark_type': 'curve',
                'label': 'Tâches' if is_fr else 'Jobs',
                'value': str(active_prints + active_molds),
                'subtitle': f'{active_prints} impressions · {active_molds} moules' if is_fr else f'{active_prints} prints · {active_molds} molds',
                'action_xmlid': 'alter3d_print_engine.action_alter3d_print_job',
                'spark_points': [22, 44, 38, 52, 61, 55, max(25, min(92, 42 + (active_prints + active_molds) * 6))],
            },
            {
                'key': 'stat_spools',
                'color_variant': 'warning',
                'spark_type': 'area',
                'label': 'Filament',
                'value': f'{len(open_spools)}',
                'subtitle': f'{open_kg:.2f} kg disponibles' if is_fr else f'{open_kg:.2f} kg open',
                'action_xmlid': 'alter3d_filament.action_alter3d_filament_spool',
                'spark_points': [64, 58, 66, 60, 72, 68, max(24, min(92, 50 + len(open_spools) * 4))],
            },
            {
                'key': 'stat_shipments',
                'color_variant': 'danger',
                'spark_type': 'bars',
                'label': 'Expéditions' if is_fr else 'Dispatch',
                'value': str(pending_ship),
                'subtitle': f'{holds_ship} alertes' if is_fr else f'{holds_ship} holds',
                'action_xmlid': 'alter3d_shipping.action_alter3d_shipments',
                'spark_points': [32, 48, 40, 62, 50, 72, 44, 58, 46, max(24, min(94, 38 + pending_ship * 8))],
            },
        ]

    @api.private
    def _compute_live_widget_metrics(
        self,
        widget_key,
        quick_actions=None,
        prof=None,
        is_fr=False,
        overview_pilot=None,
        can_fin=None,
    ):
        """Compute live metrics for a single widget strictly within allowed role & company boundaries."""
        self.ensure_one()
        cid = self.company_id.id
        user = self.env.user
        if can_fin is None:
            can_fin = self._can_user_access_financial_widgets()
        meta = WIDGET_CATALOG.get(widget_key)
        if not meta:
            return {'primary_value': '—', 'primary_label': 'Unknown', 'items': [], 'status': 'neutral'}

        if meta['category'] == 'financial':
            if not can_fin:
                raise AccessError(_('Financial widget computation refused for non-Owner/non-Finance user.'))
            return self._compute_financial_widget_metrics(widget_key, cid, is_fr=is_fr)

        if widget_key in WHATSAPP_WIDGET_KEYS:
            if not self._can_user_access_whatsapp_widgets():
                raise AccessError(_('WhatsApp Inbox widget computation refused for non-customer-facing role.'))

        # KPI individual adjustable widgets (mapped directly from role-safe overview_pilot.kpis)
        if widget_key in ('ops_kpi_primary', 'ops_kpi_active_jobs', 'ops_kpi_dispatch', 'ops_kpi_open_filament'):
            kpis = (overview_pilot or {}).get('kpis') or {}
            kmap = {
                'ops_kpi_primary': kpis.get('primary') or {},
                'ops_kpi_active_jobs': kpis.get('active_jobs') or {},
                'ops_kpi_dispatch': kpis.get('dispatch') or {},
                'ops_kpi_open_filament': kpis.get('open_filament') or {},
            }
            kpi = kmap[widget_key]
            val = kpi.get('value', 0)
            unit = kpi.get('unit') or ''
            decs = int(kpi.get('decimals') or 0)
            formatted = f'{val:,.{decs}f}' if decs else f'{int(round(float(val or 0))):,}'
            if unit:
                formatted = f'{formatted} {unit}'
            return {
                'primary_value': formatted,
                'primary_label': kpi.get('subtitle') or kpi.get('label') or meta['title'],
                'status': 'healthy',
                'items': [],
                'kpi_data': kpi,
            }

        if widget_key == 'ops_workspace_bento':
            bento = self._build_workspace_bento_data(cid, can_fin, is_fr=is_fr)
            return {
                'primary_value': str(len(bento['tiles'])),
                'primary_label': 'Indicateurs espace' if is_fr else 'Workspace indicators',
                'status': 'healthy',
                'items': [],
                'bento_data': bento,
            }

        # Social channels: ZERO YouTube; Facebook/Instagram/Messenger (Meta), Telegram, + TikTok only if active!
        if widget_key == 'ops_social_accounts':
            db_by_platform = {}
            is_live_model = 'alter3d.social.account' in self.env
            if is_live_model:
                SocialAccount = self.env['alter3d.social.account'].sudo()
                recs = SocialAccount.search([
                    ('company_id', '=', cid),
                    ('active', '=', True),
                ], order='subscribers_count desc, id asc', limit=16)
                for rec in recs:
                    pkey = getattr(rec, 'platform', '') or ''
                    if pkey == 'youtube' or not pkey:
                        continue
                    if pkey not in db_by_platform:
                        db_by_platform[pkey] = rec

            def _state_label(conn_state):
                if conn_state == 'connected':
                    return 'Connecté' if is_fr else 'Connected'
                if conn_state == 'error':
                    return 'Erreur' if is_fr else 'Error'
                return 'Déconnecté' if is_fr else 'Not connected'

            def _build_channel_row(pkey, rec=None, fallback_id=0):
                pmeta = SOCIAL_PLATFORM_META.get(pkey, {
                    'label': pkey.title(),
                    'provider': pkey.title(),
                    'color': '#557db1',
                    'default_handle': '',
                })
                if rec:
                    conn_state = getattr(rec, 'connection_state', False) or (
                        'connected' if getattr(rec, 'has_live_credentials', False) or getattr(rec, 'has_telegram_credentials', False) else 'not_connected'
                    )
                    if conn_state not in ('connected', 'error', 'not_connected'):
                        conn_state = 'not_connected'
                    subs = int(getattr(rec, 'subscribers_count', 0) or 0)
                    growth = int(getattr(rec, 'subscribers_growth_30d', 0) or 0)
                    posts = int(getattr(rec, 'posts_count', 0) or 0)
                    views = int(getattr(rec, 'total_views_30d', 0) or 0)
                    eng = round(float(getattr(rec, 'engagement_rate_pct', 0.0) or 0.0), 1)
                    err_msg = str(getattr(rec, 'connection_error_message', '') or '')
                    return {
                        'id': rec.id,
                        'platform': pkey,
                        'platform_label': pmeta['label'],
                        'provider': pmeta['provider'],
                        'brand_color': pmeta['color'],
                        'handle': getattr(rec, 'handle', '') or pmeta['default_handle'],
                        'connection_state': conn_state,
                        'connection_label': _state_label(conn_state),
                        'connection_error': err_msg,
                        'is_configured': True,
                        'subscribers_count': subs,
                        'subscribers_label': f'{subs:,}'.replace(',', ' '),
                        'subscribers_growth_30d': growth,
                        'growth_label': f'+{growth:,}'.replace(',', ' ') if growth >= 0 else f'{growth:,}'.replace(',', ' '),
                        'posts_count': posts,
                        'total_views_30d': views,
                        'views_label': f'{views:,}'.replace(',', ' '),
                        'engagement_rate_pct': eng,
                    }
                return {
                    'id': fallback_id,
                    'platform': pkey,
                    'platform_label': pmeta['label'],
                    'provider': pmeta['provider'],
                    'brand_color': pmeta['color'],
                    'handle': '',
                    'connection_state': 'not_connected',
                    'connection_label': _state_label('not_connected'),
                    'connection_error': '',
                    'is_configured': False,
                    'subscribers_count': 0,
                    'subscribers_label': '0',
                    'subscribers_growth_30d': 0,
                    'growth_label': '+0',
                    'posts_count': 0,
                    'total_views_30d': 0,
                    'views_label': '0',
                    'engagement_rate_pct': 0.0,
                }

            accounts = []
            for idx, pkey in enumerate(CORE_SOCIAL_PLATFORMS, start=1):
                accounts.append(_build_channel_row(pkey, rec=db_by_platform.get(pkey), fallback_id=idx))

            # Include TikTok ONLY when an active configured TikTok channel exists in DB
            if 'tiktok' in db_by_platform:
                accounts.append(_build_channel_row('tiktok', rec=db_by_platform['tiktok']))

            connected_cnt = sum(1 for a in accounts if a['connection_state'] == 'connected')
            error_cnt = sum(1 for a in accounts if a['connection_state'] == 'error')
            total_subs = sum(a['subscribers_count'] for a in accounts)
            total_posts = sum(a['posts_count'] for a in accounts)
            avg_eng = round(sum(a['engagement_rate_pct'] for a in accounts) / float(len(accounts)), 1) if accounts else 0.0
            resolved_act = self._resolve_sidebar_action(
                xmlid='alter3d_social_hub.action_alter3d_social_account',
                model_name='alter3d.social.account',
            )
            return {
                'primary_value': f'{connected_cnt} / {len(accounts)}',
                'primary_label': 'Chaînes connectées' if is_fr else 'Connected channels',
                'status': 'warning' if error_cnt > 0 else 'healthy',
                'items': [
                    {'label': 'Connectées' if is_fr else 'Connected', 'value': str(connected_cnt)},
                    {'label': 'Abonnés' if is_fr else 'Subscribers', 'value': f'{total_subs:,}'.replace(',', ' ')},
                    {'label': 'Publications' if is_fr else 'Posts', 'value': str(total_posts)},
                ],
                'social_data': {
                    'accounts': accounts,
                    'connected_count': connected_cnt,
                    'error_count': error_cnt,
                    'total_subscribers': total_subs,
                    'total_posts': total_posts,
                    'avg_engagement_pct': avg_eng,
                    'is_live_model': is_live_model,
                    'is_demo_fallback': not bool(db_by_platform),
                    'action_id': resolved_act['action_id'] if resolved_act else 0,
                    'res_model': resolved_act['res_model'] if resolved_act else '',
                },
            }

        if widget_key == 'ops_brand_welcome':
            PJ = self.env['alter3d.print.job'].sudo()
            Prn = self.env['alter3d.printer'].sudo()
            Spool = self.env['alter3d.filament.spool'].sudo()
            active_jobs = PJ.search_count([('company_id', '=', cid), ('state', 'in', ('design_approved', 'queued', 'printing'))])
            fleet_cnt = Prn.search_count([('company_id', '=', cid), ('ownership_type', '=', 'owned_fleet')])
            printing_cnt = Prn.search_count([
                ('company_id', '=', cid),
                ('ownership_type', '=', 'owned_fleet'),
                ('operational_state', '=', 'printing'),
            ])
            open_spools = Spool.search_count([('company_id', '=', cid), ('state', '=', 'active')])
            is_layl_co = any(k in (self.company_id.name or '').lower() for k in ('layl', 'candle'))
            if is_layl_co:
                slogan = (
                    (getattr(self.company_id, 'alter3d_brand_slogan_fr', None) or 'Nuit et cire.')
                    if is_fr
                    else (getattr(self.company_id, 'alter3d_brand_slogan', None) or 'Night and wax.')
                )
            elif is_fr:
                slogan = getattr(self.company_id, 'alter3d_brand_slogan_fr', None) or 'Vous l’imaginez. On le fabrique.'
            else:
                slogan = getattr(self.company_id, 'alter3d_brand_slogan', None) or 'A different way to make it.'
            tagline = getattr(self.company_id, 'alter3d_brand_tagline_fr', None) or 'Impression 3D · Pièces mécaniques sur mesure'
            raw_role = prof.name if prof else 'Alter 3D Print Staff'
            role_lbl = ROLE_TITLE_FR_MAP.get(raw_role, raw_role) if is_fr else raw_role

            uname_low = (user.name or '').lower()
            if 'amine' in uname_low:
                first_name = 'Amine'
            elif 'chahine' in uname_low:
                first_name = 'Chahine'
            else:
                first_name = (user.name or 'Team').strip().split()[0] or 'Team'
            greeting_full = f'Bienvenue, {first_name}' if is_fr else f'Welcome, {first_name}'
            can_wa = self._can_user_access_whatsapp_widgets()

            live_pills = [
                {
                    'key': 'printing',
                    'label': 'En cours' if is_fr else 'Printing',
                    'value': f'{printing_cnt}/{fleet_cnt}',
                    'action_xmlid': 'alter3d_printer_hub.action_alter3d_printer',
                },
            ]
            if can_wa:
                wa_unread = self._compute_wa_unread_count(cid)
                live_pills.append({
                    'key': 'whatsapp',
                    'label': 'WhatsApp',
                    'value': str(wa_unread),
                    'action_xmlid': 'alter3d_workspace_ui.action_alter3d_whatsapp_web_client',
                })
            else:
                live_pills.append({
                    'key': 'spools',
                    'label': 'Bobines' if is_fr else 'Spools',
                    'value': str(open_spools),
                    'action_xmlid': 'alter3d_filament.action_alter3d_filament_spool',
                })
            live_pills.append({
                'key': 'jobs',
                'label': 'Tâches' if is_fr else 'Jobs',
                'value': str(active_jobs),
                'action_xmlid': 'alter3d_print_engine.action_alter3d_print_job',
            })

            return {
                'primary_value': greeting_full,
                'primary_label': slogan,
                'status': 'healthy',
                'items': [
                    {'label': 'Travaux 3D' if is_fr else 'Active Jobs', 'value': str(active_jobs)},
                    {'label': 'Imprimantes' if is_fr else 'Printers', 'value': f'{printing_cnt} / {fleet_cnt}'},
                    {'label': 'Bobines' if is_fr else 'Open Spools', 'value': str(open_spools)},
                ],
                'welcome_data': {
                    'greeting': 'Bienvenue,' if is_fr else 'Welcome,',
                    'greeting_full': greeting_full,
                    'first_name': first_name,
                    'staff_name': user.name,
                    'role_title': role_lbl,
                    'company_name': self.company_id.name,
                    'slogan': slogan,
                    'tagline': tagline,
                    'live_pills': live_pills,
                    'shortcuts': (quick_actions or [])[:4],
                },
            }

        if widget_key == 'ops_voice_quick_note':
            # Strictly under self.env.user — ZERO .sudo()!
            notes = []
            try:
                MsgModel = self.env['alter3d.ai.message'].with_company(cid)
                recent_msgs = MsgModel.search([
                    ('company_id', '=', cid),
                    ('actor_user_id', '=', self.env.uid),
                ], order='id desc', limit=6)
                for m in recent_msgs:
                    ts_dt = m.created_at or m.create_date
                    ts_short = fields.Datetime.context_timestamp(self, ts_dt).strftime('%H:%M') if ts_dt else ''
                    notes.append({
                        'id': m.id,
                        'text': m.prompt_text or '',
                        'reply': m.reply_text or '',
                        'status': m.status or 'ok',
                        'time': ts_short,
                    })
            except AccessError:
                notes = []
            team_recipients = self._build_team_recipients(cid, is_fr=is_fr)
            instruction_presets = (
                [
                    {'key': 'queue', 'label': 'Vérifier file', 'text': 'Priorité atelier : vérifier la file d’impression et lancer la prochaine pièce.'},
                    {'key': 'dry', 'label': 'Sécher bobine', 'text': 'Mettre les bobines PETG / TPU au séchoir avant le prochain tirage.'},
                    {'key': 'qc', 'label': 'Contrôle QC', 'text': 'Effectuer le contrôle qualité des pièces et moules terminés avant emballage.'},
                    {'key': 'ship', 'label': 'Expédier / Yalidine', 'text': 'Préparer le bordereau Yalidine et notifier le client sur WhatsApp.'},
                ]
                if is_fr
                else [
                    {'key': 'queue', 'label': 'Check Queue', 'text': 'Workshop priority: check print queue and start the next approved job.'},
                    {'key': 'dry', 'label': 'Dry Spools', 'text': 'Dry open PETG / TPU spools before starting the next print batch.'},
                    {'key': 'qc', 'label': 'QC Inspection', 'text': 'Run QC inspection on finished prints and molds before handover.'},
                    {'key': 'ship', 'label': 'Ship / Yalidine', 'text': 'Prepare Yalidine parcel label and send WhatsApp ready update.'},
                ]
            )
            return {
                'primary_value': str(len(notes)),
                'primary_label': 'Notes & Équipe' if is_fr else 'Notes & Team',
                'status': 'healthy',
                'items': [
                    {'label': 'Notes enregistrées' if is_fr else 'Saved notes', 'value': str(len(notes))},
                ],
                'voice_note_data': {
                    'notes': notes,
                    'team_recipients': team_recipients,
                    'instruction_presets': instruction_presets,
                    'prompt_target': 'rpc_ask_dashboard_ai',
                    'team_target': 'rpc_send_team_voice_memo',
                    'action_xmlid': 'alter3d_ai_copilot.action_alter3d_ai_threads',
                    'placeholder': 'Dicter ou envoyer une consigne...' if is_fr else 'Dictate or send a team instruction...',
                },
            }

        if widget_key == 'ops_live_pulse_radar':
            # Strictly RBAC-filtered under self.env.user (ZERO .sudo() leaks!)
            rows = []
            can_wa = self._can_user_access_whatsapp_widgets()
            is_owner = user.has_group('alter3d_security.group_alter3d_owner')
            is_mgr = user.has_group('alter3d_security.group_alter3d_manager')
            is_sales = user.has_group('alter3d_security.group_alter3d_sales')
            is_shipping = user.has_group('alter3d_security.group_alter3d_shipping')

            # 1. Workshop print jobs (QC pending / queued / printing; zero customer PII)
            try:
                PJ = self.env['alter3d.print.job'].with_company(cid)
                jobs = PJ.search([
                    ('company_id', '=', cid),
                    ('state', 'in', ('qc_pending', 'post_processing', 'queued', 'printing')),
                ], order='priority desc, id desc', limit=4)
                for j in jobs:
                    first_part = j.part_ids.sorted(key=lambda p: (p.sequence, p.id))[:1]
                    jtitle = (first_part.name if first_part and first_part.name else j.name)
                    if j.state in ('qc_pending', 'post_processing'):
                        slbl = 'QC en attente' if is_fr else 'QC Pending'
                    elif j.state == 'printing':
                        slbl = 'En cours' if is_fr else 'Printing'
                    else:
                        slbl = 'En file' if is_fr else 'Queued'
                    rows.append({
                        'id': f'job_{j.id}',
                        'res_id': j.id,
                        'action_type': 'print_job',
                        'title': jtitle,
                        'status_label': slbl,
                        'action_xmlid': 'alter3d_print_engine.action_alter3d_print_job',
                    })
            except AccessError:
                pass

            # 2. Spools needing drying (workshop / warehouse)
            try:
                Spool = self.env['alter3d.filament.spool'].with_company(cid)
                wet_spools = Spool.search([
                    ('company_id', '=', cid),
                    ('state', '=', 'active'),
                    ('needs_drying', '=', True),
                ], order='id desc', limit=2)
                for sp in wet_spools:
                    rows.append({
                        'id': f'spool_{sp.id}',
                        'res_id': sp.id,
                        'action_type': 'spool_dry',
                        'title': f'{sp.material_type or "Spool"} · {sp.color_name or sp.name}',
                        'status_label': 'Séchage requis' if is_fr else 'Needs drying',
                        'action_xmlid': 'alter3d_filament.action_alter3d_filament_spool',
                    })
            except AccessError:
                pass

            # 3. Printer maintenance alerts (printer staff)
            if self._can_user_sync_printers():
                try:
                    Prn = self.env['alter3d.printer'].with_company(cid)
                    maint_prns = Prn.search([
                        ('company_id', '=', cid),
                        ('ownership_type', '=', 'owned_fleet'),
                    ], order='id asc').filtered(lambda p: p.maintenance_due)[:2]
                    for prt in maint_prns:
                        rows.append({
                            'id': f'printer_{prt.id}',
                            'res_id': prt.id,
                            'action_type': 'printer_maint',
                            'title': prt.name,
                            'status_label': 'Maintenance' if is_fr else 'Maintenance due',
                            'action_xmlid': 'alter3d_printer_hub.action_alter3d_printer',
                        })
                except AccessError:
                    pass

            # 4. Unread WhatsApp messages (STRICTLY WA-authorized roles!)
            if can_wa:
                try:
                    wa_unread = self._compute_wa_unread_count(cid)
                    if wa_unread > 0:
                        rows.append({
                            'id': f'wa_unread_{cid}',
                            'res_id': 0,
                            'action_type': 'whatsapp_unread',
                            'title': f'{wa_unread} ' + ('messages WhatsApp non lus' if is_fr else 'unread WhatsApp messages'),
                            'status_label': 'À lire' if is_fr else 'Unread',
                            'action_xmlid': 'alter3d_whatsapp.action_alter3d_whatsapp_messages',
                        })
                except AccessError:
                    pass

            # 5. Shipments needing retry (Commercial / Shipping roles ONLY!)
            if is_owner or is_mgr or is_sales or is_shipping:
                try:
                    Shp = self.env['alter3d.shipment'].with_company(cid)
                    retry_shps = Shp.search([
                        ('company_id', '=', cid),
                        ('state', '=', 'booking_unknown'),
                    ], order='id desc', limit=2)
                    for shp in retry_shps:
                        rows.append({
                            'id': f'shp_{shp.id}',
                            'res_id': shp.id,
                            'action_type': 'shipment_retry',
                            'title': shp.name,
                            'status_label': 'Reprise colis' if is_fr else 'Retry booking',
                            'action_xmlid': 'alter3d_shipping.action_alter3d_shipments',
                        })
                except AccessError:
                    pass

            # 6. Financial approvals (STRICTLY Owner & Finance ONLY!)
            if can_fin:
                try:
                    PartnerOp = self.env['alter3d.partner.operation'].with_company(cid)
                    draft_ops = PartnerOp.search([
                        ('company_id', '=', cid),
                        ('state', '=', 'draft'),
                    ], order='id desc', limit=2)
                    for op in draft_ops:
                        rows.append({
                            'id': f'finop_{op.id}',
                            'res_id': op.id,
                            'action_type': 'approval_gate',
                            'title': op.name,
                            'status_label': 'À approuver' if is_fr else 'Pending approval',
                            'action_xmlid': 'alter3d_security.action_alter3d_partner_operation',
                        })
                except AccessError:
                    pass

            # 7. AI draft proposals (strictly user/role scoped)
            try:
                Prop = self.env['alter3d.ai.proposal'].with_company(cid)
                prop_dom = [('company_id', '=', cid), ('state', '=', 'draft')]
                if not (is_owner or is_mgr):
                    prop_dom.append(('requested_by', '=', user.id))
                prop_type_labels = {
                    'draft_quotation': 'Brouillon de devis' if is_fr else 'Quotation draft',
                    'draft_purchase_request': 'Demande d’achat' if is_fr else 'Purchase request',
                    'draft_whatsapp_message': 'Confirmation WhatsApp' if is_fr else 'WhatsApp confirmation',
                    'draft_stock_request': 'Demande de stock' if is_fr else 'Stock request',
                    'draft_activity_reminder': 'Rappel d’activité' if is_fr else 'Activity reminder',
                }
                raw_prefix_re = (
                    r'^(?:AI Draft\s*\([^)]+\)|Brouillon de devis|Demande d[’\']achat|'
                    r'Confirmation WhatsApp|Demande de stock|Rappel d[’\']activité|'
                    r'Quotation draft|Purchase request|WhatsApp confirmation|'
                    r'Stock request|Activity reminder)\s*:\s*'
                )
                for pr in Prop.search(prop_dom, order='id desc', limit=2):
                    raw_title = (pr.summary or pr.name or '').strip()
                    clean_title = re.sub(raw_prefix_re, '', raw_title, flags=re.IGNORECASE).strip()
                    type_lbl = prop_type_labels.get(pr.proposal_type or '', '')
                    if type_lbl and clean_title:
                        display_title = f'{type_lbl} : {clean_title}' if is_fr else f'{type_lbl}: {clean_title}'
                    else:
                        display_title = clean_title or type_lbl or pr.name
                    rows.append({
                        'id': f'prop_{pr.id}',
                        'res_id': pr.id,
                        'action_type': 'ai_proposal',
                        'title': display_title,
                        'status_label': 'À valider' if is_fr else 'Approve draft',
                        'action_xmlid': 'alter3d_ai_copilot.action_alter3d_ai_proposals',
                    })
            except AccessError:
                pass

            rows = rows[:8]
            return {
                'primary_value': str(len(rows)),
                'primary_label': 'Actions en attente' if is_fr else 'Pending actions',
                'status': 'warning' if rows else 'healthy',
                'items': [
                    {'label': r['title'], 'value': r['status_label']} for r in rows[:4]
                ],
                'pulse_data': {
                    'rows': rows,
                    'can_sync_fleet': self._can_user_sync_printers(),
                    'can_view_whatsapp': can_wa,
                    'can_view_financial': can_fin,
                },
            }

        if widget_key == 'ops_quality_gauge':
            Att = self.env['alter3d.print.attempt'].sudo()
            Spool = self.env['alter3d.filament.spool'].sudo()
            ok_att = Att.search_count([('company_id', '=', cid), ('state', '=', 'succeeded')])
            fail_att = Att.search_count([('company_id', '=', cid), ('state', '=', 'failed')])
            tot_att = ok_att + fail_att
            qc_pass_pct = round((ok_att / float(tot_att)) * 100.0, 1) if tot_att else 100.0
            active_spools = Spool.search([('company_id', '=', cid), ('state', '=', 'active')])
            dry_ready = len(active_spools.filtered(lambda s: not s.needs_drying))
            needs_dry = len(active_spools) - dry_ready
            spool_health_pct = round((dry_ready / float(len(active_spools))) * 100.0, 1) if active_spools else 100.0
            return {
                'primary_value': f'{qc_pass_pct:.1f}%',
                'primary_label': 'Taux de réussite QC Atelier' if is_fr else 'Workshop QC Pass Rate',
                'status': 'warning' if (qc_pass_pct < 85.0 or needs_dry > 0) else 'healthy',
                'items': [
                    {'label': 'Essais réussis' if is_fr else 'Succeeded Attempts', 'value': str(ok_att)},
                    {'label': 'Essais échoués' if is_fr else 'Failed Attempts', 'value': str(fail_att)},
                    {'label': 'Bobines sèches prêtes' if is_fr else 'Dry Ready Spools', 'value': f'{dry_ready} / {len(active_spools)}'},
                    {'label': 'Santé bobines' if is_fr else 'Spool Health', 'value': f'{spool_health_pct:.0f}%'},
                ],
                'gauge_data': {
                    'qc_pass_pct': qc_pass_pct,
                    'succeeded_attempts': ok_att,
                    'failed_attempts': fail_att,
                    'total_attempts': tot_att,
                    'active_spools': len(active_spools),
                    'dry_ready_spools': dry_ready,
                    'needs_drying_spools': needs_dry,
                    'spool_health_pct': spool_health_pct,
                },
            }

        if widget_key == 'ops_watchtower_printers':
            printers_data, printing_cnt, maint_cnt = self._build_printer_fleet_units(cid, is_fr=is_fr)
            return {
                'primary_value': f'{printing_cnt} / {len(printers_data)} ' + ('En cours' if is_fr else 'Printing'),
                'primary_label': 'Parc Imprimantes Bambu Lab' if is_fr else 'Owned Bambu Lab Fleet',
                'status': 'warning' if maint_cnt > 0 else 'healthy',
                'items': [
                    {'label': 'Unités parc' if is_fr else 'Owned Fleet Units', 'value': str(len(printers_data))},
                    {'label': 'En cours' if is_fr else 'Actively Printing', 'value': str(printing_cnt)},
                    {'label': 'Alertes maintenance' if is_fr else 'Maintenance Alerts', 'value': str(maint_cnt)},
                ],
                'printers': printers_data,
                'can_sync': self._can_user_sync_printers(),
            }

        if widget_key == 'ops_workshop_activity_chart':
            PJ = self.env['alter3d.print.job'].sudo()
            Att = self.env['alter3d.print.attempt'].sudo()
            Spool = self.env['alter3d.filament.spool'].sudo()
            Prn = self.env['alter3d.printer'].sudo()
            MJ = self.env['alter3d.mold.job'].sudo()

            production_periods, qc_summary = self._build_production_filament_periods(cid, is_fr=is_fr)

            stage_specs = [
                ('draft', 'Brouillon' if is_fr else 'Draft'),
                ('design_approved', 'Validé' if is_fr else 'Approved'),
                ('queued', 'En attente' if is_fr else 'Queued'),
                ('printing', 'En cours' if is_fr else 'Printing'),
                ('ready', 'Prêt' if is_fr else 'Ready'),
                ('delivered', 'Livré' if is_fr else 'Delivered'),
            ]
            jobs_by_state = []
            total_jobs = 0
            for st_key, st_lbl in stage_specs:
                cnt = PJ.search_count([('company_id', '=', cid), ('state', '=', st_key)])
                total_jobs += cnt
                jobs_by_state.append({'key': st_key, 'label': st_lbl, 'count': cnt})

            ok_att = Att.search_count([('company_id', '=', cid), ('state', '=', 'succeeded')])
            fail_att = Att.search_count([('company_id', '=', cid), ('state', '=', 'failed')])
            tot_att = ok_att + fail_att
            qc_pass_pct = round((ok_att / float(tot_att)) * 100.0, 1) if tot_att else 100.0

            spools = Spool.search([('company_id', '=', cid)])
            mat_totals = {}
            total_consumed_g = 0.0
            total_remaining_g = 0.0
            for sp in spools:
                m = sp.material_type or 'OTHER'
                rem = float(sp.remaining_grams or 0.0)
                cons = float(sp.consumed_grams or 0.0)
                total_consumed_g += cons
                total_remaining_g += rem
                entry = mat_totals.setdefault(m, {
                    'material': m,
                    'remaining_g': 0.0,
                    'consumed_g': 0.0,
                    'color': MATERIAL_COLORS.get(m, UNASSIGNED_FILAMENT_HEX),
                })
                entry['remaining_g'] += rem
                entry['consumed_g'] += cons

            filament_by_material = sorted(
                (
                    {
                        'material': v['material'],
                        'remaining_g': round(v['remaining_g'], 1),
                        'consumed_g': round(v['consumed_g'], 1),
                        'total_g': round(v['remaining_g'] + v['consumed_g'], 1),
                        'color': v['color'],
                    }
                    for v in mat_totals.values()
                ),
                key=lambda x: x['total_g'],
                reverse=True,
            )[:6]
            if not filament_by_material:
                filament_by_material = [
                    {'material': 'PLA', 'remaining_g': 0.0, 'consumed_g': 0.0, 'total_g': 0.0, 'color': '#6D98D2'},
                    {'material': 'PETG', 'remaining_g': 0.0, 'consumed_g': 0.0, 'total_g': 0.0, 'color': '#C78652'},
                ]

            fleet = Prn.search([('company_id', '=', cid), ('ownership_type', '=', 'owned_fleet')])
            fleet_hours = sum(float(p.cumulative_print_hours or 0.0) for p in fleet)
            job_hours = sum(float(j.actual_print_hours or 0.0) for j in PJ.search([('company_id', '=', cid)]))
            total_print_hours = round(max(fleet_hours, job_hours), 1)
            active_molds = MJ.search_count([
                ('company_id', '=', cid),
                ('state', 'in', ('draft', 'master_ready', 'in_production', 'curing', 'qc_pending')),
            ])

            # Legacy-compatible keys alongside the authoritative grouped-filament production_periods
            p7 = production_periods['7d']
            p30 = production_periods['30d']
            p90 = production_periods['90d']
            traffic_series = {
                'day': {'labels': p7['labels'], 'primary': p7['prints'], 'secondary': p7['molds'], 'threshold': 1},
                'month': {'labels': p30['labels'], 'primary': p30['prints'], 'secondary': p30['molds'], 'threshold': 1},
                'year': {'labels': p90['labels'], 'primary': p90['prints'], 'secondary': p90['molds'], 'threshold': 1},
            }

            consumed_pct = round(
                (total_consumed_g / float(total_consumed_g + total_remaining_g)) * 100.0, 0
            ) if (total_consumed_g + total_remaining_g) > 0 else 0.0
            footer_stats = [
                {
                    'key': 'jobs',
                    'label': 'Travaux 3D' if is_fr else 'Print Jobs',
                    'value': f'{total_jobs}',
                    'pct': int(min(100, max(10, total_jobs * 10))),
                    'color': '#6D98D2',
                },
                {
                    'key': 'filament',
                    'label': 'Filament utilisé' if is_fr else 'Filament Used',
                    'value': f'{round(qc_summary["verified_consumed_grams"], 0):.0f} g',
                    'pct': int(max(5, min(100, consumed_pct))),
                    'color': '#C78652',
                },
                {
                    'key': 'molds',
                    'label': 'Moules actifs' if is_fr else 'Active Molds',
                    'value': f'{active_molds}',
                    'pct': int(min(100, max(5, active_molds * 20))),
                    'color': '#7a7486',
                },
                {
                    'key': 'qc',
                    'label': 'Taux QC' if is_fr else 'QC Pass Rate',
                    'value': f'{qc_pass_pct:.1f}%',
                    'pct': int(max(5, min(100, round(qc_pass_pct)))),
                    'color': '#8ed9b4',
                },
            ]

            return {
                'primary_value': f'{total_print_hours:.1f} hrs',
                'primary_label': 'Tâches par filament' if is_fr else 'Jobs by primary filament',
                'status': 'healthy',
                'items': [
                    {'label': 'Travaux pipeline' if is_fr else 'Pipeline Print Jobs', 'value': str(total_jobs)},
                    {'label': 'Filament consommé' if is_fr else 'Consumed Filament', 'value': f'{round(qc_summary["verified_consumed_grams"], 0):.0f} g'},
                    {'label': 'Moules actifs' if is_fr else 'Active Mold Runs', 'value': str(active_molds)},
                    {'label': 'Taux QC' if is_fr else 'QC Pass Rate', 'value': f'{qc_pass_pct:.1f}%'},
                ],
                'chart_data': {
                    'production_periods': production_periods,
                    'qc_summary': qc_summary,
                    'jobs_by_state': jobs_by_state,
                    'filament_by_material': filament_by_material,
                    'total_print_hours': total_print_hours,
                    'total_consumed_g': qc_summary['verified_consumed_grams'],
                    'active_molds': active_molds,
                    'traffic_series': traffic_series,
                    'footer_stats': footer_stats,
                },
            }

        if widget_key == 'ops_live_ai_chat':
            # STRICTLY under self.env.user — ZERO .sudo()!
            Thread = self.env['alter3d.ai.thread'].with_company(cid)
            thread = Thread.search([
                ('company_id', '=', cid),
                ('user_id', '=', self.env.uid),
                ('state', '=', 'active'),
            ], order='id desc', limit=1)

            MsgModel = self.env['alter3d.ai.message'].with_company(cid)
            is_owner_actor = user.has_group('alter3d_security.group_alter3d_owner')
            partner_group = self.env.ref('alter3d_security.group_alter3d_partner', raise_if_not_found=False)

            if is_owner_actor:
                # Owner has legitimate company audit visibility via ai_copilot_security.xml (no .sudo())
                msgs = MsgModel.search([('company_id', '=', cid)], order='id desc', limit=16)
            elif thread:
                msgs = MsgModel.search([('thread_id', '=', thread.id)], order='id desc', limit=16)
            else:
                msgs = MsgModel.browse()

            turns = []
            chat_messages = []
            for m in reversed(msgs):
                ts_dt = m.created_at or m.create_date
                ts_short = fields.Datetime.context_timestamp(self, ts_dt).strftime('%H:%M') if ts_dt else ''
                ts_full = fields.Datetime.to_string(ts_dt) if ts_dt else ''
                turns.append({
                    'id': m.id,
                    'prompt': m.prompt_text or '',
                    'reply': m.reply_text or '',
                    'tool_used': m.tool_used or '',
                    'status': m.status or 'ok',
                    'script': m.detected_script or '',
                    'timestamp': ts_full,
                })

                # Resolve actual author identity & role (never conflate other owners/managers with Partner!)
                actor = m.actor_user_id
                if not actor or actor.id == self.env.uid:
                    author_role = 'owner'
                    author_label = 'Vous' if is_fr else 'You'
                else:
                    # Strictly boolean group checks on the already-authorized message actor (zero data sudo)
                    actor_sudo = actor.sudo()
                    actor_is_owner = actor_sudo.has_group('alter3d_security.group_alter3d_owner')
                    actor_is_partner = bool(
                        partner_group and actor_sudo.has_group('alter3d_security.group_alter3d_partner')
                    )
                    if actor_is_partner and not actor_is_owner:
                        author_role = 'partner'
                        author_label = 'Partenaire' if is_fr else 'Partner'
                    else:
                        author_role = 'colleague'
                        if actor_is_owner:
                            role_lbl = 'Propriétaire' if is_fr else 'Owner'
                        elif actor_sudo.has_group('alter3d_security.group_alter3d_manager'):
                            role_lbl = 'Responsable' if is_fr else 'Manager'
                        elif actor_sudo.has_group('alter3d_security.group_alter3d_finance'):
                            role_lbl = 'Finance'
                        elif actor_sudo.has_group('alter3d_security.group_alter3d_sales'):
                            role_lbl = 'Commercial' if is_fr else 'Sales'
                        else:
                            role_lbl = 'Atelier' if is_fr else 'Workshop'
                        author_label = f'{actor.name} · {role_lbl}' if actor.name else role_lbl

                chat_messages.append({
                    'id': f'u_{m.id}',
                    'turn_id': m.id,
                    'role': author_role,
                    'author_label': author_label,
                    'author_name': actor.name if actor else author_label,
                    'text': m.prompt_text or '',
                    'time': ts_short,
                    'timestamp': ts_full,
                    'status': 'ok',
                    'source': '',
                })

                # Authorized source disclosure ONLY on non-refused turns
                source_str = ''
                if m.status not in ('access_denied', 'blocked_injection') and m.tool_used and m.tool_used != 'none':
                    refs = []
                    if m.tool_result_json:
                        try:
                            tdata = json.loads(m.tool_result_json)
                            for r in (tdata.get('records') or [])[:4]:
                                rname = r.get('ref') or r.get('name') or r.get('founder_name')
                                if rname:
                                    refs.append(str(rname))
                        except ValueError:
                            refs = []
                    source_str = ' · '.join([m.tool_used] + refs) if refs else str(m.tool_used)

                chat_messages.append({
                    'id': f'a_{m.id}',
                    'turn_id': m.id,
                    'role': 'assistant',
                    'author_label': 'Assistant',
                    'author_name': 'Assistant',
                    'text': m.reply_text or '',
                    'time': ts_short,
                    'timestamp': ts_full,
                    'status': m.status or 'ok',
                    'source': source_str,
                })

            Prop = self.env['alter3d.ai.proposal'].with_company(cid)
            prop_dom = [('company_id', '=', cid), ('state', '=', 'draft')]
            if not (user.has_group('alter3d_security.group_alter3d_owner') or user.has_group('alter3d_security.group_alter3d_manager')):
                prop_dom.append(('requested_by', '=', user.id))
            draft_props = Prop.search(prop_dom, order='id desc', limit=6)
            proposals = [
                {
                    'id': pr.id,
                    'name': pr.name,
                    'proposal_type': pr.proposal_type,
                    'summary': re.sub(
                        r'^(?:AI Draft\s*\([^)]+\)|Brouillon de devis|Demande d[’\']achat|'
                        r'Confirmation WhatsApp|Demande de stock|Rappel d[’\']activité|'
                        r'Quotation draft|Purchase request|WhatsApp confirmation|'
                        r'Stock request|Activity reminder)\s*:\s*',
                        '',
                        (pr.summary or ''),
                        flags=re.IGNORECASE,
                    ).strip(),
                    'rationale': pr.rationale or '',
                    'target_model': pr.target_model or '',
                }
                for pr in draft_props
            ]

            if is_fr:
                quick_prompts = [
                    'Résumé complet de l’atelier',
                    'État des imprimantes et bobines',
                    'Ventes, devis et reste à encaisser',
                    'Colis Yalidine et COD',
                    'Créer un devis brouillon',
                ]
                if is_owner_actor:
                    quick_prompts.insert(0, 'Qu’a fait Chahine cette semaine ?')
                    quick_prompts.append('Solde trésorerie (Espèces / CCP / Banque)')
            else:
                quick_prompts = [
                    'Workshop full summary',
                    'Printers and filament spools status',
                    'Sales quotes and unpaid balance',
                    'Yalidine shipments and COD',
                    'Create draft quotation',
                ]
                if is_owner_actor:
                    quick_prompts.insert(0, 'What did my partner do this week?')
                    quick_prompts.append('Check bank cash balance')

            prov = self.env['alter3d.ai.provider']._get_or_create_company_provider(cid)
            voice_eng = self.env['alter3d.ai.voice.engine']._get_or_create_company_voice_engine(cid)
            provider_status = {
                'name': prov.name or 'Local',
                'kind': prov.provider_kind or 'simulation_local',
                'transport_mode': prov.transport_mode or 'simulation',
                'model_name': prov.model_name or '',
                'voice_engine': voice_eng.name or 'Local',
                'voice_adapter': voice_eng.adapter_kind or 'prerecorded_clip',
                'voice_mode': voice_eng.transport_mode or 'simulation',
                'can_configure': bool(is_owner_actor),
            }

            return {
                'primary_value': f'{len(turns)} ' + ('Échanges' if is_fr else 'Turns'),
                'primary_label': 'Assistant selon rôle (Zéro Sudo)' if is_fr else 'Role-Scoped Co-Pilot (Zero Sudo)',
                'status': 'warning' if proposals else 'healthy',
                'items': [
                    {'label': 'Fil actif' if is_fr else 'Active Thread', 'value': thread.name if thread else ('Prêt' if is_fr else 'Ready')},
                    {'label': 'Brouillons en attente' if is_fr else 'Pending Drafts', 'value': str(len(proposals))},
                ],
                'ai_data': {
                    'thread_id': thread.id if thread else 0,
                    'thread_ref': thread.name if thread else ('Nouvelle session' if is_fr else 'New Session'),
                    'turns': turns,
                    'messages': chat_messages,
                    'proposals': proposals,
                    'quick_prompts': quick_prompts,
                    'provider_status': provider_status,
                },
            }

        if widget_key == 'ops_live_whatsapp_inbox':
            # Already guarded above by _can_user_access_whatsapp_widgets()! Run under self.env.user!
            wa_data = self._build_wa_inbox_data(cid, is_fr=is_fr)
            customers_list = wa_data['customers']
            sessions_list = wa_data['sessions']
            messages_list = wa_data['messages']
            is_disconnected = wa_data['is_disconnected']
            voice_cnt = sum(1 for m in messages_list if m['is_voice_note'])
            return {
                'primary_value': f'{len(messages_list)} Msgs',
                'primary_label': f'{len(customers_list)} Clients · {len(sessions_list) or 1} ' + ('Ligne(s)' if is_fr else 'Line(s)'),
                'status': 'warning' if is_disconnected else 'healthy',
                'items': [
                    {'label': 'Clients consentants' if is_fr else 'Consented Customers', 'value': str(len(customers_list))},
                    {'label': 'Vocaux (.ogg)' if is_fr else 'Voice Notes (.ogg)', 'value': str(voice_cnt)},
                ],
                'whatsapp_data': wa_data,
            }

        if widget_key == 'ops_print_queue':
            PJ = self.env['alter3d.print.job'].sudo()
            Att = self.env['alter3d.print.attempt'].sudo()
            queued = PJ.search_count([('company_id', '=', cid), ('state', 'in', ('design_approved', 'queued'))])
            printing = PJ.search_count([('company_id', '=', cid), ('state', '=', 'printing')])
            ready = PJ.search_count([('company_id', '=', cid), ('state', '=', 'ready')])
            tot_att = Att.search_count([('company_id', '=', cid), ('state', 'in', ('succeeded', 'failed'))])
            fail_att = Att.search_count([('company_id', '=', cid), ('state', '=', 'failed')])
            fail_pct = round((fail_att / float(tot_att)) * 100.0, 1) if tot_att else 0.0
            return {
                'primary_value': str(queued + printing),
                'primary_label': 'File d’impression' if is_fr else 'Active & Queued Print Jobs',
                'status': 'warning' if fail_pct >= 15.0 else 'healthy',
                'items': [
                    {'label': 'En attente' if is_fr else 'Queued', 'value': str(queued)},
                    {'label': 'En cours' if is_fr else 'Printing', 'value': str(printing)},
                    {'label': 'Prêt' if is_fr else 'Ready', 'value': str(ready)},
                    {'label': 'Taux échec essais' if is_fr else 'Attempt Failure %', 'value': f'{fail_pct:.1f}%'},
                ],
                'queue_rows': (overview_pilot or {}).get('print_queue') or [],
            }

        if widget_key == 'ops_client_pieces_repairs':
            in_custody = 0
            ready_ret = 0
            if 'alter3d.client.piece' in self.env:
                Piece = self.env['alter3d.client.piece'].sudo()
                in_custody = Piece.search_count([
                    ('company_id', '=', cid),
                    ('state', 'in', ('received', 'in_work', 'ready_for_return')),
                ])
                ready_ret = Piece.search_count([('company_id', '=', cid), ('state', '=', 'ready_for_return')])
            open_repairs = 0
            if 'alter3d.repair.ticket' in self.env:
                open_repairs = self.env['alter3d.repair.ticket'].sudo().search_count([
                    ('company_id', '=', cid),
                    ('state', 'not in', ('delivered', 'cancelled')),
                ])
            return {
                'primary_value': str(in_custody),
                'primary_label': 'Pièces clients en garde' if is_fr else 'Client Pieces in Custody',
                'status': 'healthy',
                'items': [
                    {'label': 'En atelier' if is_fr else 'Active Custody Pieces', 'value': str(in_custody)},
                    {'label': 'Prêtes au retour' if is_fr else 'Ready for Client Return', 'value': str(ready_ret)},
                    {'label': 'Réparations ouvertes' if is_fr else 'Open Printer Repairs', 'value': str(open_repairs)},
                ],
            }

        if widget_key == 'ops_molds_shot_life':
            MJ = self.env['alter3d.mold.job'].sudo()
            Tool = self.env['alter3d.mold.tooling'].sudo()
            active_molds = MJ.search_count([
                ('company_id', '=', cid),
                ('state', 'in', ('draft', 'master_ready', 'in_production', 'curing', 'qc_pending')),
            ])
            done_molds = MJ.search_count([('company_id', '=', cid), ('state', '=', 'completed')])
            warn_tools = 0
            if 'shot_life_alert' in Tool._fields:
                warn_tools = Tool.search_count([
                    ('company_id', '=', cid),
                    ('shot_life_alert', 'in', ('warn_80', 'retired_limit')),
                ])
            return {
                'primary_value': str(active_molds),
                'primary_label': 'Travaux moules en cours' if is_fr else 'Active Mold Engineering Jobs',
                'status': 'warning' if warn_tools > 0 else 'healthy',
                'items': [
                    {'label': 'Moules actifs' if is_fr else 'Active Mold Jobs', 'value': str(active_molds)},
                    {'label': 'Terminés' if is_fr else 'Completed Mold Runs', 'value': str(done_molds)},
                    {'label': 'Alertes usure >=80%' if is_fr else 'Shot-Life Alerts', 'value': str(warn_tools)},
                ],
            }

        if widget_key == 'ops_shipping_cod_risk':
            Shp = self.env['alter3d.shipment'].sudo()
            booked = Shp.search_count([('company_id', '=', cid), ('state', 'in', ('booked', 'in_transit'))])
            unknown = Shp.search_count([('company_id', '=', cid), ('state', '=', 'booking_unknown')])
            high_risk = 0
            if 'res.partner' in self.env and 'alter3d_cod_risk_level' in self.env['res.partner']._fields:
                custs = self.env['res.partner'].sudo().search([
                    ('company_id', '=', cid),
                    ('alter3d_partner_role', '=', 'customer'),
                ])
                high_risk = len(custs.filtered(lambda p: p.alter3d_cod_risk_level == 'high_deposit_required'))
            return {
                'primary_value': str(booked),
                'primary_label': 'Colis en transit / réservés' if is_fr else 'Booked / In-Transit Shipments',
                'status': 'warning' if (unknown > 0 or high_risk > 0) else 'healthy',
                'items': [
                    {'label': 'Colis actifs' if is_fr else 'Active Shipments', 'value': str(booked)},
                    {'label': 'Reprises requises' if is_fr else 'Retry Needed', 'value': str(unknown)},
                    {'label': 'Clients COD à risque' if is_fr else 'High-Risk COD Clients', 'value': str(high_risk)},
                ],
            }

        if widget_key == 'ops_ai_watchdog':
            draft_props = 0
            briefings_cnt = 0
            if 'alter3d.ai.proposal' in self.env:
                Prop = self.env['alter3d.ai.proposal'].sudo()
                dom = [('company_id', '=', cid), ('state', '=', 'draft')]
                if not user.has_group('alter3d_security.group_alter3d_owner'):
                    if 'requested_by' in Prop._fields:
                        dom.append(('requested_by', '=', user.id))
                    elif 'create_uid' in Prop._fields:
                        dom.append(('create_uid', '=', user.id))
                draft_props = Prop.search_count(dom)
            if 'alter3d.ai.briefing' in self.env and user.has_group('alter3d_security.group_alter3d_owner'):
                briefings_cnt = self.env['alter3d.ai.briefing'].sudo().search_count([('company_id', '=', cid)])
            return {
                'primary_value': str(draft_props),
                'primary_label': 'Brouillons en attente' if is_fr else 'Pending AI Draft Proposals',
                'status': 'warning' if draft_props > 0 else 'healthy',
                'items': [
                    {'label': 'Validation humaine' if is_fr else 'Draft Proposals (Human Gate)', 'value': str(draft_props)},
                    {'label': 'Briefings enregistrés' if is_fr else 'Owner Briefings Logged', 'value': str(briefings_cnt)},
                    {'label': 'Mode d’exécution' if is_fr else 'Execution Mode', 'value': 'Brouillon sécurisé' if is_fr else 'Draft-Only Safe'},
                ],
            }

        if widget_key == 'ops_system_health':
            HC = self.env['alter3d.system.health.check'].sudo()
            Bkp = self.env['alter3d.backup.run'].sudo()
            latest_hc = HC.search([('company_id', '=', cid), ('state', '=', 'completed')], order='checked_at desc, id desc', limit=1)
            latest_bkp = Bkp.search([
                ('company_id', '=', cid),
                ('backup_tier', '=', 'online_db_pgdump'),
                ('state', 'in', ('completed', 'verified_restored')),
            ], order='completed_at desc, id desc', limit=1)
            status_txt = latest_hc.overall_status.upper() if latest_hc else 'OK'
            return {
                'primary_value': status_txt,
                'primary_label': 'Intégrité Audit & ACL' if is_fr else 'Audit Chain & ACL Integrity',
                'status': latest_hc.overall_status if latest_hc and latest_hc.overall_status in ('healthy', 'warning', 'critical') else 'healthy',
                'items': [
                    {'label': 'Entrées audit vérifiées' if is_fr else 'Audit Entries Verified', 'value': str(latest_hc.audit_entries_verified if latest_hc else 0)},
                    {'label': 'Modèles ACL contrôlés' if is_fr else 'Models ACL Scanned', 'value': str(latest_hc.models_scanned_count if latest_hc else 0)},
                    {'label': 'Dernier pg_dump' if is_fr else 'Latest Online pg_dump', 'value': latest_bkp.name if latest_bkp else ('En attente' if is_fr else 'Pending Run')},
                ],
            }

        return {'primary_value': '0', 'primary_label': meta['title_fr'] if is_fr else meta['title'], 'items': [], 'status': 'healthy'}

    @api.private
    def _compute_financial_widget_metrics(self, widget_key, cid, is_fr=False):
        """Compute DZD financial/cost metrics STRICTLY after _can_user_access_financial_widgets() passes."""
        if not self._can_user_access_financial_widgets():
            raise AccessError(_('Financial metrics strictly restricted to Operational Owners and Finance.'))

        if widget_key == 'fin_cash_custody':
            Journal = self.env['account.journal'].sudo()
            MoveLine = self.env['account.move.line'].sudo()
            liq_journals = Journal.search([('company_id', '=', cid), ('type', 'in', ('cash', 'bank'))])
            liq_accounts = liq_journals.mapped('default_account_id').filtered(lambda a: a)
            net_liq = 0.0
            if liq_accounts:
                lines = MoveLine.search([
                    ('company_id', '=', cid),
                    ('account_id', 'in', liq_accounts.ids),
                    ('parent_state', '=', 'posted'),
                ])
                net_liq = round(sum(float(l.debit or 0.0) - float(l.credit or 0.0) for l in lines), 2)
            verified_pays = sum(
                float(p.amount or 0.0)
                for p in self.env['alter3d.sale.payment'].sudo().search([
                    ('company_id', '=', cid),
                    ('state', '=', 'verified'),
                ])
            )
            return {
                'primary_value': f'{net_liq:,.2f} DA',
                'primary_numeric': net_liq,
                'primary_label': 'Liquidités comptabilisées (Espèces/CCP/Banque)' if is_fr else 'Posted Custody Liquidity (Cash/CCP/Bank)',
                'status': 'healthy',
                'items': [
                    {'label': 'Journaux actifs' if is_fr else 'Custody Journals Active', 'value': str(len(liq_journals))},
                    {'label': 'Encaissements vérifiés' if is_fr else 'Verified Sale Receipts', 'value': f'{verified_pays:,.2f} DA'},
                    {'label': 'Régime fiscal' if is_fr else 'Fiscal Default', 'value': self.company_id.alter3d_fiscal_mode},
                ],
            }

        if widget_key == 'fin_dual_margin_pro05':
            orders = self.env['sale.order'].sudo().search([
                ('company_id', '=', cid),
                ('state', 'in', ('sale', 'done')),
            ])
            offbooks = round(sum(float(o.alter3d_margin_preview_offbooks or 0.0) for o in orders), 2)
            official_tva = round(sum(float(o.alter3d_margin_preview_official_tva or 0.0) for o in orders), 2)
            revenue = round(sum(float(o.amount_untaxed or 0.0) for o in orders), 2)
            return {
                'primary_value': f'{offbooks:,.2f} DA',
                'primary_numeric': offbooks,
                'primary_label': 'Marge Bon Simplifié (0% TVA)' if is_fr else 'Off-Books Margin (0% TVA Bon Simplifié)',
                'status': 'warning' if official_tva < 0 else 'healthy',
                'items': [
                    {'label': 'Chiffre d’affaires confirmé' if is_fr else 'Confirmed Revenue', 'value': f'{revenue:,.2f} DA'},
                    {'label': 'Marge 0% TVA' if is_fr else 'Off-Books Margin (0% TVA)', 'value': f'{offbooks:,.2f} DA'},
                    {'label': 'Marge 19% TVA + Timbre' if is_fr else 'Official 19% TVA + Timbre', 'value': f'{official_tva:,.2f} DA'},
                ],
            }

        if widget_key == 'fin_receivables_po_gates':
            orders = self.env['sale.order'].sudo().search([
                ('company_id', '=', cid),
                ('state', 'in', ('sale', 'done')),
            ])
            bal_due = round(sum(float(o.alter3d_balance_due or 0.0) for o in orders), 2)
            big_pos = self.env['purchase.order'].sudo().search_count([
                ('company_id', '=', cid),
                ('amount_total', '>=', 100000.0),
                ('state', 'in', ('draft', 'sent', 'to approve')),
            ])
            alerts = 0
            if 'alter3d.owner.alert' in self.env:
                alerts = self.env['alter3d.owner.alert'].sudo().search_count([('company_id', '=', cid)])
            return {
                'primary_value': f'{bal_due:,.2f} DA',
                'primary_numeric': bal_due,
                'primary_label': 'Solde clients à encaisser' if is_fr else 'Open Customer Balance Due',
                'status': 'warning' if big_pos > 0 else 'healthy',
                'items': [
                    {'label': 'Achats >=100k DA en attente' if is_fr else 'Pending >=100k DA POs', 'value': str(big_pos)},
                    {'label': 'Alertes direction' if is_fr else 'Owner Escalations', 'value': str(alerts)},
                    {'label': 'Commandes confirmées' if is_fr else 'Confirmed Orders', 'value': str(len(orders))},
                ],
            }

        if widget_key == 'fin_consolidated_companies':
            Share = self.env['alter3d.company.shareholding'].sudo()
            PartnerOp = self.env['alter3d.partner.operation'].sudo()
            OwnEvt = self.env['alter3d.ownership.event'].sudo()

            shares = Share.search([('company_id', '=', cid)], order='share_pct desc, id asc')
            approved_ops = PartnerOp.search([('company_id', '=', cid), ('state', '=', 'approved')])
            draft_ops_cnt = PartnerOp.search_count([('company_id', '=', cid), ('state', '=', 'draft')])
            approved_total = round(sum(float(op.amount or 0.0) for op in approved_ops), 2)
            events_cnt = OwnEvt.search_count([('company_id', '=', cid)])

            if shares:
                split_str = ' / '.join(f'{s.share_pct:.0f}%' for s in shares[:2])
                founder_lbl = ' · '.join(f'{s.founder_name} {s.share_pct:.0f}%' for s in shares[:2])
                equity_items = [
                    {'label': s.founder_name, 'value': f'{s.share_pct:.1f}%'}
                    for s in shares[:2]
                ]
            else:
                cf1 = getattr(self.company_id, 'alter3d_cofounder_1_name', None) or 'Chamil AMINE'
                cf2 = getattr(self.company_id, 'alter3d_cofounder_2_name', None) or 'Cherouat Chahine'
                split_str = '50% / 50%'
                founder_lbl = f'{cf1} 50% · {cf2} 50% (Alter 3D Print)'
                equity_items = [
                    {'label': cf1, 'value': '50.0%'},
                    {'label': cf2, 'value': '50.0%'},
                ]

            equity_items.extend([
                {'label': 'Opérations approuvées' if is_fr else 'Approved Partner Ops', 'value': f'{len(approved_ops)} ({approved_total:,.2f} DA)'},
                {'label': 'En attente de validation' if is_fr else 'Pending Approvals', 'value': str(draft_ops_cnt)},
                {'label': 'Événements gouvernance' if is_fr else 'Ownership Governance Events', 'value': str(events_cnt)},
            ])
            return {
                'primary_value': split_str,
                'primary_label': founder_lbl,
                'status': 'warning' if draft_ops_cnt > 0 else 'healthy',
                'items': equity_items,
            }

        return {'primary_value': '0.00 DA', 'primary_label': 'Indicateur financier' if is_fr else 'Financial Metric', 'items': [], 'status': 'healthy'}

    @api.private
    def _build_overview_pilot_payload(self, cid, can_fin, can_wa, can_sync, is_fr=False):
        """Build Overview summary payload (production periods, KPIs, P1S+A1 fleet, Print queue) strictly company/role scoped."""
        user = self.env.user
        is_owner = user.has_group('alter3d_security.group_alter3d_owner')
        is_mgr = user.has_group('alter3d_security.group_alter3d_manager')
        is_sales = user.has_group('alter3d_security.group_alter3d_sales')
        is_shipping = user.has_group('alter3d_security.group_alter3d_shipping')
        is_op_only = (
            user.has_group('alter3d_security.group_alter3d_printer_operator')
            and not (is_owner or is_mgr or is_sales or can_fin)
        )
        can_view_sales_kpi = bool(can_fin or is_sales)
        can_create_quotation = bool(is_owner or is_mgr or is_sales)
        can_view_customer_pii = bool(is_owner or is_mgr or is_sales or can_fin or is_shipping)
        can_accept_qc_role = bool(
            is_owner
            or is_mgr
            or user.has_group('alter3d_security.group_alter3d_production')
            or user.has_group('alter3d_security.group_alter3d_printer_operator')
        )

        primary_nav = self._build_shell_nav_routes(can_fin, can_wa, is_fr=is_fr)
        quotation_action = (
            self._resolve_sidebar_action(xmlid='sale.action_quotations_with_onboarding', model_name='sale.order')
            if can_create_quotation
            else None
        )

        PJ = self.env['alter3d.print.job'].sudo()
        MJ = self.env['alter3d.mold.job'].sudo()
        Spool = self.env['alter3d.filament.spool'].sudo()
        Shp = self.env['alter3d.shipment'].sudo()
        today = fields.Date.context_today(self)

        production_periods, qc_summary = self._build_production_filament_periods(cid, is_fr=is_fr)

        # Role-safe KPI tiles (strict zero DZD leakage for workshop-only roles!)
        active_prints = PJ.search_count([
            ('company_id', '=', cid),
            ('state', 'in', ('design_approved', 'queued', 'printing', 'post_processing', 'qc_pending')),
        ])
        active_molds = MJ.search_count([
            ('company_id', '=', cid),
            ('state', 'in', ('draft', 'master_ready', 'in_production', 'curing', 'qc_pending')),
        ])
        open_spools = Spool.search([('company_id', '=', cid), ('state', '=', 'active')])
        open_kg = round(sum(float(s.remaining_grams or 0.0) for s in open_spools) / 1000.0, 2)
        pending_ship = Shp.search_count([
            ('company_id', '=', cid),
            ('state', 'in', ('draft', 'booked', 'in_transit', 'booking_unknown')),
        ])

        if can_view_sales_kpi:
            confirmed_orders = self.env['sale.order'].sudo().search([
                ('company_id', '=', cid),
                ('state', 'in', ('sale', 'done')),
            ])
            company_currency = self.company_id.currency_id or self.env.ref('base.DZD')
            sales_total_company_ccy = 0.0
            for order in confirmed_orders:
                amt = float(order.amount_untaxed or 0.0)
                if order.currency_id and company_currency and order.currency_id.id != company_currency.id:
                    order_date = fields.Date.to_date(order.date_order) if order.date_order else today
                    amt = float(
                        order.currency_id._convert(
                            amt,
                            company_currency,
                            self.company_id,
                            order_date,
                        )
                    )
                sales_total_company_ccy += amt
            confirmed_sales_val = int(round(sales_total_company_ccy))
            ord_cnt = len(confirmed_orders)
            primary_kpi = {
                'key': 'confirmed_sales',
                'label': 'Ventes' if is_fr else 'Sales',
                'subtitle': (
                    f'{ord_cnt} commande(s)'
                    if is_fr
                    else (f'{ord_cnt} order' if ord_cnt == 1 else f'{ord_cnt} orders')
                ),
                'value': confirmed_sales_val,
                'decimals': 0,
                'kind': 'money',
                'unit': company_currency.name if company_currency else 'DZD',
                'icon': 'doc',
                'action_xmlid': 'sale.action_orders',
                'is_currency': True,
            }
        else:
            completed_prints = PJ.search_count([
                ('company_id', '=', cid),
                ('state', 'in', ('ready', 'delivered')),
            ])
            completed_molds = MJ.search_count([
                ('company_id', '=', cid),
                ('state', '=', 'completed'),
            ])
            primary_kpi = {
                'key': 'completed_jobs',
                'label': 'Terminés' if is_fr else 'Completed',
                'subtitle': 'Impressions et moules prêts' if is_fr else 'Completed workshop jobs',
                'value': completed_prints + completed_molds,
                'decimals': 0,
                'kind': 'number',
                'unit': '',
                'icon': 'doc',
                'action_xmlid': 'alter3d_print_engine.action_alter3d_print_job',
                'is_currency': False,
            }

        kpis = {
            'can_view_sales_kpi': can_view_sales_kpi,
            'primary': primary_kpi,
            'active_jobs': {
                'key': 'active_jobs',
                'label': 'Tâches' if is_fr else 'Jobs',
                'subtitle': 'Impressions et moules' if is_fr else 'Prints & molds',
                'value': active_prints + active_molds,
                'decimals': 0,
                'kind': 'number',
                'unit': '',
                'icon': 'printer',
                'action_xmlid': 'alter3d_print_engine.action_alter3d_print_job',
            },
            'dispatch': {
                'key': 'dispatch',
                'label': 'Expéditions' if is_fr else 'Dispatch',
                'subtitle': 'À suivre' if is_fr else 'Ready for review',
                'value': pending_ship,
                'decimals': 0,
                'kind': 'number',
                'unit': '',
                'icon': 'truck',
                'action_xmlid': (
                    'alter3d_shipping.action_alter3d_shipments'
                    if not is_op_only
                    else 'alter3d_print_engine.action_alter3d_print_job'
                ),
            },
            'open_filament': {
                'key': 'open_filament',
                'label': 'Filament',
                'subtitle': 'Stock ouvert atelier' if is_fr else 'Open workshop stock',
                'value': open_kg,
                'decimals': 2,
                'kind': 'kg',
                'unit': 'kg',
                'icon': 'spool',
                'action_xmlid': 'alter3d_filament.action_alter3d_filament_spool',
            },
        }

        # Merged upper Printer fleet (P1S first, A1 second!)
        units, printing_cnt, _maint_cnt = self._build_printer_fleet_units(cid, is_fr=is_fr)
        fleet_summary = {
            'fleet_count': len(units),
            'printing_count': printing_cnt,
            'can_sync': can_sync,
            'units': units,
            'primary': units[0] if len(units) >= 1 else None,
            'secondary': units[1] if len(units) >= 2 else None,
            'workshop_action_xmlid': 'alter3d_printer_hub.action_alter3d_printer',
        }

        # Live Print Queue rows mapped to StatusMark states (BD-10b safe customer display!)
        queue_jobs = PJ.search(
            [('company_id', '=', cid), ('state', 'not in', ('cancelled', 'delivered'))],
            order='priority desc, id desc',
            limit=24,
        )
        state_rank = {
            'printing': 0,
            'qc_pending': 1,
            'post_processing': 2,
            'queued': 3,
            'design_approved': 4,
            'ready': 5,
            'draft': 6,
            'failed': 7,
        }
        queue_jobs = sorted(queue_jobs, key=lambda j: (state_rank.get(j.state, 9), -int(j.priority or 0), -j.id))[:10]

        slot_by_job = {}
        if queue_jobs and 'alter3d.printer.queue.slot' in self.env:
            slots = self.env['alter3d.printer.queue.slot'].sudo().search(
                [('company_id', '=', cid), ('job_id', 'in', [j.id for j in queue_jobs])],
                order='id desc',
            )
            for sl in slots:
                if sl.job_id.id not in slot_by_job or sl.state == 'active':
                    slot_by_job[sl.job_id.id] = sl

        print_queue = []
        for j in queue_jobs:
            sl = slot_by_job.get(j.id)
            prt = sl.printer_id if sl and sl.printer_id else False
            first_part = j.part_ids.sorted(key=lambda p: (p.sequence, p.id))[:1]
            title = (
                first_part.name
                if first_part and first_part.name
                else (
                    j.order_ref_code
                    if j.order_ref_code and j.order_ref_code not in ('INTERNAL', 'CUSTOMER')
                    else j.name
                )
            )
            printer_name = prt.name if prt else ('Non assignée' if is_fr else 'Unassigned')
            if j.state == 'printing':
                sm_status = 'running'
                sm_label = 'En cours' if is_fr else 'Printing'
                pct_val = float(prt.last_progress_pct or 0.0) if prt else 0.0
                sm_progress = round(min(1.0, max(0.0, pct_val / 100.0)), 3) if pct_val > 0 else None
                eta_mins = int(prt.remaining_minutes or 0) if prt else int(round(float(j.estimated_print_hours or 0.0) * 60))
                eta_str = self._format_remaining_label(eta_mins) if eta_mins > 0 else '—'
            elif j.state == 'qc_pending':
                sm_status = 'running'
                sm_label = 'Contrôle QC' if is_fr else 'QC pending'
                sm_progress = 0.96
                eta_str = '—'
            elif j.state == 'post_processing':
                sm_status = 'running'
                sm_label = 'Post-trait.' if is_fr else 'Post-proc'
                sm_progress = 0.85
                eta_mins = int(round(float(j.estimated_postproc_hours or 0.0) * 60))
                eta_str = self._format_remaining_label(eta_mins) if eta_mins > 0 else '—'
            elif j.state == 'ready':
                sm_status = 'done'
                sm_label = 'Prêt' if is_fr else 'Ready'
                sm_progress = 1.0
                eta_str = 'Prêt' if is_fr else 'Ready'
            elif j.state == 'failed':
                sm_status = 'failed'
                sm_label = 'Échec' if is_fr else 'Failed'
                sm_progress = None
                eta_str = '—'
            else:
                sm_status = 'pending'
                sm_label = (
                    ('Brouillon' if is_fr else 'Draft')
                    if j.state == 'draft'
                    else ('En attente' if is_fr else 'Queued')
                )
                sm_progress = None
                eta_mins = int(round(float(j.estimated_print_hours or 0.0) * 60))
                eta_str = self._format_remaining_label(eta_mins) if eta_mins > 0 else '—'

            customer_display = (
                (j.partner_id.name if j.partner_id else (j.order_ref_code or ('Atelier' if is_fr else 'Workshop')))
                if can_view_customer_pii
                else (j.order_ref_code or ('Atelier' if is_fr else 'Workshop'))
            )
            has_succeeded_att = any(att.state == 'succeeded' for att in j.attempt_ids)
            latest_qc = j.qc_check_ids.sorted(key=lambda q: q.id, reverse=True)[:1]
            has_qc_fail = bool(latest_qc and latest_qc.result == 'fail')
            can_accept_qc = bool(
                can_accept_qc_role
                and j.state in ('post_processing', 'qc_pending')
                and has_succeeded_att
                and not has_qc_fail
            )
            filament_bucket = self._resolve_job_filament_bucket(j, is_fr=is_fr)
            if getattr(j, 'image_128', False):
                piece_thumbnail_url = f'/web/image/alter3d.print.job/{j.id}/image_128'
            elif prt and j.state == 'printing' and (
                getattr(prt, 'active_job_thumbnail', False) or getattr(prt, 'active_job_thumbnail_128', False)
            ):
                piece_thumbnail_url = f'/web/image/alter3d.printer/{prt.id}/active_job_thumbnail_128'
            else:
                piece_thumbnail_url = ''
            print_queue.append({
                'id': j.id,
                'ref': j.name,
                'title': title,
                'customer': customer_display,
                'printer_id': prt.id if prt else 0,
                'printer': printer_name,
                'raw_state': j.state,
                'status': sm_status,
                'label': sm_label,
                'progress': sm_progress,
                'eta': eta_str,
                'material': filament_bucket['label'] if not filament_bucket['is_unassigned'] else (j.required_material or 'PLA'),
                'nozzle': j.required_nozzle_mm or '0.4',
                'piece_thumbnail_url': piece_thumbnail_url,
                'has_succeeded_attempt': has_succeeded_att,
                'has_qc_fail': has_qc_fail,
                'can_accept_qc': can_accept_qc,
            })

        return {
            'primary_nav': primary_nav,
            'can_create_quotation': can_create_quotation,
            'quotation_action': quotation_action,
            'production_periods': production_periods,
            'qc_summary': qc_summary,
            'kpis': kpis,
            'fleet': fleet_summary,
            'print_queue': print_queue,
        }

    def get_my_workspace_payload(self):
        """Return serialized OWL 2 workspace state, live adjustable widget cards, shell metadata, and role catalog."""
        self.ensure_one()
        self._assert_personal_owner()

        user_lang = self._resolve_user_lang()
        is_fr = user_lang == 'fr_FR'

        can_fin = self._can_user_access_financial_widgets()
        can_wa = self._can_user_access_whatsapp_widgets()
        can_sync = self._can_user_sync_printers()
        prof = self.role_profile_id or self.env['alter3d.role.workspace.profile'].resolve_profile_for_user(self.user_id)

        quick_actions = []
        kept_menus = []
        if prof:
            try:
                raw_qa = json.loads(prof.quick_actions_json or '[]')
                for qa in raw_qa:
                    lbl = qa.get('label', '')
                    quick_actions.append({
                        'label': QUICK_ACTION_FR_MAP.get(lbl, lbl) if is_fr else lbl,
                        'action': qa.get('action', ''),
                    })
            except ValueError:
                quick_actions = []
            try:
                kept_menus = json.loads(prof.visible_menus_json or '[]')
            except ValueError:
                kept_menus = []

        overview_pilot = self._build_overview_pilot_payload(
            self.company_id.id,
            can_fin,
            can_wa,
            can_sync,
            is_fr=is_fr,
        )

        # Order pinned widgets first while preserving user's relative sequence order
        all_widgets = self.sudo().widget_ids.sorted(key=lambda w: (0 if w.is_pinned else 1, w.sequence, w.id))
        visible_cards = []
        hidden_widgets = []
        customizer_items = []
        present_keys = set()

        for w in all_widgets:
            if w.widget_key in LEGACY_DEPRECATED_WIDGET_KEYS:
                continue
            meta = WIDGET_CATALOG.get(w.widget_key)
            if not meta:
                continue
            if meta['category'] == 'financial' and not can_fin:
                continue
            if w.widget_key in WHATSAPP_WIDGET_KEYS and not can_wa:
                continue
            present_keys.add(w.widget_key)

            # Dynamic role-safe title for ops_kpi_primary (Completed jobs for workshop vs Confirmed sales for commercial)
            if w.widget_key == 'ops_kpi_primary':
                card_title = overview_pilot['kpis']['primary']['label']
                card_subtitle = overview_pilot['kpis']['primary'].get('subtitle', '')
                card_action = overview_pilot['kpis']['primary'].get('action_xmlid', meta['action_xmlid'])
            else:
                card_title = meta['title_fr'] if is_fr else meta['title']
                card_subtitle = meta['subtitle_fr'] if is_fr else meta['subtitle']
                card_action = meta['action_xmlid']

            comp_cfg = self._parse_component_config(w.component_config_json)
            item_summary = {
                'id': w.id,
                'widget_key': w.widget_key,
                'title': card_title,
                'subtitle': card_subtitle,
                'category': meta['category'],
                'sequence': w.sequence,
                'width_mode': w.width_mode,
                'height_mode': w.height_mode or 'auto',
                'custom_cols': int(w.custom_cols or 0),
                'custom_col_start': int(w.custom_col_start or 0),
                'custom_row_start': int(w.custom_row_start or 0),
                'custom_height_px': int(w.custom_height_px or 0),
                'component_config': comp_cfg,
                'is_visible': bool(w.is_visible),
                'is_collapsed': bool(w.is_collapsed),
                'is_pinned': bool(w.is_pinned),
            }
            customizer_items.append(item_summary)

            if not w.is_visible:
                hidden_widgets.append(item_summary)
            else:
                metrics = self._compute_live_widget_metrics(
                    w.widget_key,
                    quick_actions=quick_actions,
                    prof=prof,
                    is_fr=is_fr,
                    overview_pilot=overview_pilot,
                    can_fin=can_fin,
                )
                visible_cards.append({
                    'id': w.id,
                    'widget_key': w.widget_key,
                    'title': card_title,
                    'subtitle': card_subtitle,
                    'category': meta['category'],
                    'icon': meta['icon'],
                    'action_xmlid': card_action,
                    'sequence': w.sequence,
                    'width_mode': w.width_mode,
                    'height_mode': w.height_mode or 'auto',
                    'custom_cols': int(w.custom_cols or 0),
                    'custom_col_start': int(w.custom_col_start or 0),
                    'custom_row_start': int(w.custom_row_start or 0),
                    'custom_height_px': int(w.custom_height_px or 0),
                    'component_config': comp_cfg,
                    'is_visible': True,
                    'is_collapsed': bool(w.is_collapsed),
                    'is_pinned': bool(w.is_pinned),
                    'metrics': metrics,
                })

        available_to_pin = []
        for wkey, meta in WIDGET_CATALOG.items():
            if wkey in present_keys or wkey in LEGACY_DEPRECATED_WIDGET_KEYS:
                continue
            if meta['category'] == 'financial' and not can_fin:
                continue
            if wkey in WHATSAPP_WIDGET_KEYS and not can_wa:
                continue
            title = (
                overview_pilot['kpis']['primary']['label']
                if wkey == 'ops_kpi_primary'
                else (meta['title_fr'] if is_fr else meta['title'])
            )
            available_to_pin.append({
                'widget_key': wkey,
                'title': title,
                'subtitle': meta['subtitle_fr'] if is_fr else meta['subtitle'],
                'category': meta['category'],
                'default_width': meta['default_width'],
                'default_height': meta.get('default_height', 'auto'),
                'icon': meta['icon'],
            })

        is_layl_co = any(k in (self.company_id.name or '').lower() for k in ('layl', 'candle'))
        if is_layl_co:
            slogan = (
                (getattr(self.company_id, 'alter3d_brand_slogan_fr', None) or 'Nuit et cire.')
                if is_fr
                else (getattr(self.company_id, 'alter3d_brand_slogan', None) or 'Night and wax.')
            )
        elif is_fr:
            slogan = getattr(self.company_id, 'alter3d_brand_slogan_fr', None) or 'Vous l’imaginez. On le fabrique.'
        else:
            slogan = getattr(self.company_id, 'alter3d_brand_slogan', None) or 'A different way to make it.'
        raw_role_title = prof.name if prof else 'Alter 3D Print Staff'
        theme_mode = self._effective_theme_mode()
        wa_unread = self._compute_wa_unread_count(self.company_id.id) if can_wa else 0

        return {
            'dashboard_id': self.id,
            'user_name': self.env.user.name,
            'user_lang': user_lang,
            'is_french': is_fr,
            'company_id': self.company_id.id,
            'company_name': self.company_id.name,
            'brand_slogan': slogan,
            'fiscal_mode': self.company_id.alter3d_fiscal_mode,
            'role_title': ROLE_TITLE_FR_MAP.get(raw_role_title, raw_role_title) if is_fr else raw_role_title,
            'role_focus': prof.primary_focus if prof else '',
            'can_view_financial': can_fin,
            'can_view_whatsapp': can_wa,
            'can_sync_printers': can_sync,
            'wa_unread_count': wa_unread,
            'density': self.density,
            'animation_level': self.animation_level,
            'spiritual_display_mode': self.spiritual_display_mode or 'full_ayah',
            'spiritual_interval_min': int(self.spiritual_interval_min or 5),
            'ui_theme_mode': theme_mode,
            'theme_mode': theme_mode,
            'theme_preview': self.theme_preview,
            'theme_options': [{'key': k, 'label': lbl} for k, lbl in UI_THEME_MODE_SELECTION],
            'nav_routes': overview_pilot['primary_nav'],
            'launcher_categories': self._build_launcher_categories(can_fin, can_wa, is_fr=is_fr),
            'sidebar_groups': self._build_sidebar_groups(can_fin, can_wa, is_fr=is_fr),
            'mini_stats': self._build_mini_stats(self.company_id.id, can_fin, is_fr=is_fr),
            'overview_pilot': overview_pilot,
            'quick_actions': quick_actions,
            'team_recipients': self._build_team_recipients(self.company_id.id, is_fr=is_fr),
            'kept_menus': kept_menus,
            'visible_cards': visible_cards,
            'hidden_widgets': hidden_widgets,
            'customizer_items': customizer_items,
            'available_to_pin': available_to_pin,
        }

    @api.model
    def rpc_load_my_workspace(self):
        """Single OWL 2 entry point bootstrapping & returning the logged-in user's workspace."""
        dash = self.action_get_or_bootstrap_my_dashboard()
        return dash.get_my_workspace_payload()

    @api.model
    def rpc_load_mobile_bundle(self):
        """Return live RBAC-scoped workspace, profile, WhatsApp, clients, quotes, spools, and shipments for mobile_app."""
        dash = self.action_get_or_bootstrap_my_dashboard()
        ws = dash.get_my_workspace_payload()
        cid = dash.company_id.id
        user = self.env.user
        is_fr = ws.get('is_french', False)
        can_wa = dash._can_user_access_whatsapp_widgets()
        can_fin = dash._can_user_access_financial_widgets()
        can_cust_pii = bool(
            can_fin
            or can_wa
            or user.has_group('alter3d_security.group_alter3d_owner')
            or user.has_group('alter3d_security.group_alter3d_manager')
            or user.has_group('alter3d_security.group_alter3d_sales')
            or user.has_group('alter3d_security.group_alter3d_shipping')
        )

        profile = {}
        try:
            profile = self.env['res.users'].alter3d_get_my_profile()
        except Exception:
            profile = {
                'display_name': user.name,
                'role_label': ws.get('role_title') or 'Alter 3D Print',
                'email': user.email or '',
                'has_custom_image': False,
            }

        wa_state = {'can_view_whatsapp': False, 'whatsapp_data': {}, 'unread_count': 0}
        if can_wa:
            wa_state = self.rpc_get_whatsapp_web_state(sync_live=False)

        clients = []
        if can_cust_pii:
            try:
                Partner = self.env['res.partner'].with_company(cid)
                partners = Partner.search([
                    ('company_id', '=', cid),
                    ('alter3d_partner_role', '=', 'customer'),
                ], order='write_date desc, id desc', limit=24)
                for p in partners:
                    initials = ''.join(ch[0].upper() for ch in (p.name or 'C').split()[:2]) or 'CL'
                    ticket = None
                    if hasattr(Partner, 'alter3d_get_launch_ticket_summary'):
                        try:
                            ticket = Partner.alter3d_get_launch_ticket_summary(p.id)
                        except Exception:
                            ticket = None
                    wilaya_lbl = p.city or (p.state_id.name if p.state_id else '') or 'Algérie'
                    ord_cnt = self.env['sale.order'].with_company(cid).search_count([
                        ('company_id', '=', cid),
                        ('partner_id', '=', p.id),
                        ('state', '!=', 'cancel'),
                    ]) if user.has_group('sales_team.group_sale_salesman') else 0
                    clients.append({
                        'id': f'p-{p.id}',
                        'partnerId': p.id,
                        'initials': initials,
                        'name': p.name,
                        'phone': format_wa_phone_display(p.alter3d_wa_phone or p.phone or ''),
                        'wilaya': wilaya_lbl,
                        'orders': ord_cnt,
                        'totalDa': '',
                        'launchTicket': ticket if isinstance(ticket, dict) and ticket.get('has_ticket') else None,
                    })
            except AccessError:
                clients = []

        quotes = []
        if can_fin or user.has_group('alter3d_security.group_alter3d_sales') or user.has_group('alter3d_security.group_alter3d_manager'):
            try:
                so_recs = self.env['sale.order'].with_company(cid).search([
                    ('company_id', '=', cid),
                    ('state', '!=', 'cancel'),
                ], order='id desc', limit=15)
                for so in so_recs:
                    quotes.append({
                        'id': so.name,
                        'resId': so.id,
                        'client': so.partner_id.name if so.partner_id else '',
                        'amountDa': f'{float(so.amount_total or 0.0):,.0f} DA',
                        'stateEn': so.state.capitalize(),
                        'stateFr': {
                            'draft': 'Brouillon',
                            'sent': 'Envoyé',
                            'sale': 'Confirmé',
                            'done': 'Terminé',
                        }.get(so.state, so.state),
                    })
            except AccessError:
                quotes = []

        spools = []
        try:
            Spool = self.env['alter3d.filament.spool'].with_company(cid)
            for sp in Spool.search([('company_id', '=', cid), ('state', '=', 'active')], order='id desc', limit=20):
                spools.append({
                    'id': sp.name,
                    'polymer': f'{sp.material_type or "PLA"} {sp.color_name or ""}'.strip(),
                    'weightG': f'{int(round(float(sp.remaining_grams or 0.0)))} g',
                    'location': sp.drybox_code or (sp.location_id.display_name if sp.location_id else '') or ('Atelier' if is_fr else 'Workshop'),
                    'color': self._sanitize_hex(sp.color_hex or '', fallback=MATERIAL_COLORS.get(sp.material_type or '', '#6D98D2')),
                })
        except AccessError:
            spools = []

        shipments = []
        if can_cust_pii:
            try:
                Shp = self.env['alter3d.shipment'].with_company(cid)
                for sh in Shp.search([('company_id', '=', cid)], order='id desc', limit=20):
                    w_name = sh.wilaya_id.name if getattr(sh, 'wilaya_id', False) else (getattr(sh, 'destination_city', '') or '16 Alger')
                    shipments.append({
                        'id': sh.tracking_number or sh.name,
                        'client': sh.partner_id.name if sh.partner_id else 'Client',
                        'wilaya': w_name,
                        'statusEn': sh.state.replace('_', ' ').title(),
                        'statusFr': {
                            'draft': 'Brouillon',
                            'booked': 'Prêt expédition',
                            'in_transit': 'En transit',
                            'delivered': 'Livré',
                            'returned': 'Retourné',
                        }.get(sh.state, sh.state),
                        'cod': f'{float(getattr(sh, "cod_expected_dzd", 0.0) or 0.0):,.0f} DA',
                    })
            except AccessError:
                shipments = []

        is_owner = user.has_group('alter3d_security.group_alter3d_owner')
        is_mgr = user.has_group('alter3d_security.group_alter3d_manager')
        is_sales = user.has_group('alter3d_security.group_alter3d_sales')
        is_shipping = user.has_group('alter3d_security.group_alter3d_shipping')
        is_op_only = (
            user.has_group('alter3d_security.group_alter3d_printer_operator')
            and not (is_owner or is_mgr or is_sales or can_fin)
        )
        can_purchasing = bool(not is_op_only and any(user.has_group(g) for g in PURCHASING_GROUPS))

        purchases = []
        if can_purchasing and 'purchase.order' in self.env:
            try:
                PO = self.env['purchase.order'].with_company(cid)
                for po in PO.search([('company_id', '=', cid)], order='id desc', limit=16):
                    po_date = fields.Date.to_date(po.date_order) if getattr(po, 'date_order', False) else False
                    purchases.append({
                        'id': po.name,
                        'resId': po.id,
                        'supplier': po.partner_id.name if po.partner_id else '',
                        'amountDa': (
                            f'{float(po.amount_total or 0.0):,.0f} DA'
                            if (can_fin or user.has_group('alter3d_security.group_alter3d_purchasing'))
                            else ''
                        ),
                        'state': po.state,
                        'stateEn': {
                            'draft': 'RFQ',
                            'sent': 'RFQ Sent',
                            'to approve': 'To Approve',
                            'purchase': 'Purchase Order',
                            'done': 'Locked',
                            'cancel': 'Cancelled',
                        }.get(po.state, po.state),
                        'stateFr': {
                            'draft': 'Demande de prix',
                            'sent': 'Envoyée',
                            'to approve': 'À approuver',
                            'purchase': 'Bon de commande',
                            'done': 'Verrouillé',
                            'cancel': 'Annulé',
                        }.get(po.state, po.state),
                        'receptionCount': int(getattr(po, 'alter3d_reception_count', 0) or 0),
                        'date': str(po_date or ''),
                    })
            except AccessError:
                purchases = []

        expenses = []
        expense_categories = []
        custody_journals = []
        three_caisses = None
        if can_fin:
            if 'alter3d.expense.category' in self.env:
                try:
                    for cat in self.env['alter3d.expense.category'].search([('active', '=', True)], order='sequence asc, id asc'):
                        expense_categories.append({
                            'id': cat.id,
                            'code': cat.code,
                            'name': cat.name,
                            'defaultSpreadMonths': str(cat.default_spread_months or '1'),
                            'defaultDescription': cat.default_description or cat.name,
                        })
                except Exception:
                    expense_categories = []
            try:
                j_recs = self.env['account.journal'].sudo().search([
                    ('company_id', '=', cid),
                    ('alter3d_custody_type', 'in', ('cash_main', 'petty_cash', 'ccp', 'baridimob', 'bank')),
                ], order='id asc')
                for j in j_recs:
                    custody_journals.append({
                        'id': j.id,
                        'name': j.name,
                        'custodyType': getattr(j, 'alter3d_custody_type', '') or '',
                    })
            except Exception:
                custody_journals = []
            if 'alter3d.petty.cash.expense' in self.env:
                try:
                    Exp = self.env['alter3d.petty.cash.expense'].with_company(cid)
                    for ex in Exp.search([('company_id', '=', cid)], order='date desc, id desc', limit=20):
                        cat_rec = getattr(ex, 'category_id', False)
                        spread_val = str(getattr(ex, 'spread_months', '1') or '1')
                        smoothed_val = float(getattr(ex, 'monthly_smoothed_amount_dzd', ex.amount) or 0.0)
                        expenses.append({
                            'id': ex.name,
                            'resId': ex.id,
                            'category': cat_rec.name if cat_rec else ('Petite caisse' if is_fr else 'Petty cash'),
                            'description': ex.description or '',
                            'amountDa': f'{float(ex.amount or 0.0):,.0f} DA',
                            'smoothedDa': f'{smoothed_val:,.0f} DA/m',
                            'spreadMonths': spread_val,
                            'journal': ex.journal_id.name if ex.journal_id else '',
                            'state': ex.state,
                            'hasReceipt': bool(getattr(ex, 'receipt_attachment_id', False)),
                            'date': str(ex.date or ''),
                        })
                except AccessError:
                    expenses = []
            if 'alter3d.kpi.snapshot' in self.env:
                try:
                    today_d = fields.Date.context_today(self)
                    Snap = self.env['alter3d.kpi.snapshot'].with_company(cid)
                    fin_bi = Snap._compute_financial_bi_payload(
                        [cid],
                        today_d.replace(day=1),
                        today_d,
                        today_d,
                    )
                    configured_reinvest = getattr(dash.company_id, 'alter3d_caisse2_reinvest_pct', None)
                    reinvest_pct = 35.0 if configured_reinvest is None else float(configured_reinvest)
                    three_caisses = {
                        'verified_collected_dzd': float(fin_bi.get('verified_payments_collected_dzd') or 0.0),
                        'caisse1_total_untouchable_dzd': float(fin_bi.get('caisse1_total_untouchable_dzd') or 0.0),
                        'caisse1_filament_cost_dzd': float(fin_bi.get('caisse1_filament_cost_dzd') or 0.0),
                        'caisse1_electricity_sonelgaz_dzd': float(fin_bi.get('caisse1_electricity_sonelgaz_dzd') or 0.0),
                        'caisse1_wear_and_scrap_dzd': float(fin_bi.get('caisse1_wear_and_scrap_dzd') or 0.0),
                        'smoothed_fixed_expenses_dzd': float(fin_bi.get('smoothed_fixed_expenses_dzd') or 0.0),
                        'fayda_safya_net_profit_dzd': float(fin_bi.get('fayda_safya_net_profit_dzd') or 0.0),
                        'caisse2_reinvestment_dzd': float(fin_bi.get('caisse2_reinvestment_dzd') or 0.0),
                        'caisse3_dividends_total_dzd': float(fin_bi.get('caisse3_dividends_total_dzd') or 0.0),
                        'caisse3_amine_share_dzd': float(fin_bi.get('caisse3_amine_share_dzd') or 0.0),
                        'caisse3_chahine_share_dzd': float(fin_bi.get('caisse3_chahine_share_dzd') or 0.0),
                        'reinvest_pct': reinvest_pct,
                        'dividends_pct': round(100.0 - reinvest_pct, 2),
                    }
                except Exception:
                    three_caisses = None

        bons_livraison = []
        if (
            'alter3d.bon.livraison' in self.env
            and not is_op_only
            and (can_fin or is_owner or is_mgr or is_sales or is_shipping)
        ):
            try:
                BL = self.env['alter3d.bon.livraison'].with_company(cid)
                for bl in BL.search([('company_id', '=', cid)], order='id desc', limit=20):
                    pay_gate = getattr(bl, 'payment_gate_state', 'pending') or 'pending'
                    hand_gate = getattr(bl, 'handover_gate_state', 'pending') or 'pending'
                    bons_livraison.append({
                        'id': bl.name,
                        'resId': bl.id,
                        'client': bl.partner_id.name if getattr(bl, 'partner_id', False) else '',
                        'saleOrder': bl.sale_order_id.name if getattr(bl, 'sale_order_id', False) else '',
                        'state': bl.state,
                        'paymentGateState': pay_gate,
                        'handoverGateState': hand_gate,
                        'canApprovePayment': bool(can_fin and bl.state == 'waiting_gates' and pay_gate == 'pending'),
                        'canValidateHandover': bool(bl.state == 'waiting_gates' and hand_gate != 'validated'),
                        'canConfirmBl': bool(bl.state == 'waiting_gates' and pay_gate != 'pending' and hand_gate == 'validated'),
                    })
            except AccessError:
                bons_livraison = []

        return {
            'workspace': ws,
            'profile': profile,
            'whatsapp': wa_state,
            'clients': clients,
            'quotes': quotes,
            'spools': spools,
            'shipments': shipments,
            'can_purchasing': can_purchasing,
            'purchases': purchases,
            'expenses': expenses,
            'expense_categories': expense_categories,
            'custody_journals': custody_journals,
            'bons_livraison': bons_livraison,
            'three_caisses': three_caisses,
        }

    @api.model
    def rpc_get_whatsapp_web_state(self, sync_live=True):
        """Return full WhatsApp Web state (syncing Evolution lines when live and not in test mode)."""
        dash = self.action_get_or_bootstrap_my_dashboard()
        can_wa = self._can_user_access_whatsapp_widgets()
        if not can_wa:
            return {'can_view_whatsapp': False, 'whatsapp_data': {}, 'unread_count': 0}
        cid = dash.company_id.id
        is_fr = dash._resolve_user_lang() == 'fr_FR'
        if sync_live and not odoo.tools.config.get('test_enable'):
            self.env['alter3d.whatsapp.session'].sudo()._sync_live_from_evolution(cid, throttle_sec=8)
        wa_data = dash._build_wa_inbox_data(cid, is_fr=is_fr, sync_live=False)
        unread = self._compute_wa_unread_count(cid)
        return {
            'can_view_whatsapp': True,
            'whatsapp_data': wa_data,
            'unread_count': unread,
        }

    @api.model
    def rpc_retry_whatsapp_media_download(self, message_id):
        """On-demand RBAC/company-scoped media/voice download from Evolution API for a single message."""
        if not self._can_user_access_whatsapp_widgets():
            raise AccessError(_('WhatsApp access denied.'))
        if isinstance(message_id, bool):
            raise ValidationError(_('Invalid WhatsApp message identifier.'))
        try:
            mid = int(message_id or 0)
        except (TypeError, ValueError):
            raise ValidationError(_('Invalid WhatsApp message identifier.')) from None
        if mid <= 0:
            raise ValidationError(_('Invalid WhatsApp message identifier.'))

        dash = self.action_get_or_bootstrap_my_dashboard()
        cid = dash.company_id.id
        msg = self.env['alter3d.whatsapp.message'].with_company(cid).browse(mid)
        if not msg.exists():
            raise ValidationError(_('WhatsApp message not found.'))
        msg.check_access('read')
        msg_sudo = msg.sudo()
        if msg_sudo.company_id.id != cid:
            raise AccessError(_('Cross-company WhatsApp media download is forbidden.'))

        att = msg_sudo.document_attachment_id
        if att and not att.public:
            return {
                'ok': True,
                'already_cached': True,
                'expired_or_unavailable': False,
                'media_url': f'/alter3d/whatsapp/media/{msg.id}',
                'media_download_url': f'/alter3d/whatsapp/media/{msg.id}?download=1',
            }

        sess = msg_sudo.session_id.sudo()
        if (
            not sess
            or sess.company_id.id != cid
            or sess.transport_mode != 'live'
            or not sess.live_authorized
            or odoo.tools.config.get('test_enable')
        ):
            return {
                'ok': False,
                'expired_or_unavailable': True,
                'media_url': '',
                'media_download_url': '',
            }

        now_mono = time.monotonic()
        retry_key = (cid, msg.id)
        with _LIVE_SYNC_LOCK:
            last_try = _WA_MANUAL_MEDIA_RETRY_TS.get(retry_key, 0.0)
            if (now_mono - last_try) < _WA_MANUAL_MEDIA_RETRY_COOLDOWN:
                return {
                    'ok': False,
                    'rate_limited': True,
                    'expired_or_unavailable': True,
                    'media_url': '',
                    'media_download_url': '',
                }
            _WA_MANUAL_MEDIA_RETRY_TS[retry_key] = now_mono

        sess._clear_media_backfill_cooldown(cid, msg.id)
        attached = False
        for key_cand in sess._build_evolution_media_key_candidates(msg_sudo):
            attached = sess._fetch_and_attach_live_media(
                msg_sudo,
                key_cand,
                declared_mime=msg_sudo.media_mimetype or '',
                declared_filename=msg_sudo.media_filename or '',
                declared_caption=msg_sudo.media_caption or '',
            )
            if attached:
                break
        if attached:
            return {
                'ok': True,
                'already_cached': False,
                'expired_or_unavailable': False,
                'media_url': f'/alter3d/whatsapp/media/{msg.id}',
                'media_download_url': f'/alter3d/whatsapp/media/{msg.id}?download=1',
            }
        return {
            'ok': False,
            'already_cached': False,
            'expired_or_unavailable': True,
            'media_url': '',
            'media_download_url': '',
        }

    @api.model
    def rpc_get_whatsapp_qr(self, session_id):
        """Fetch live pairing QR/status for an owned WhatsApp line session."""
        if not self._can_user_access_whatsapp_widgets():
            raise AccessError(_('WhatsApp access denied.'))
        user = self.env.user
        is_admin = user.has_group('alter3d_security.group_alter3d_owner') or user.has_group('base.group_system')
        dash = self.action_get_or_bootstrap_my_dashboard()
        parsed_sid = self._parse_wa_session_id(session_id)
        sess = self.env['alter3d.whatsapp.session'].sudo().browse(parsed_sid or 0)
        if not sess.exists() or sess.company_id.id != dash.company_id.id:
            raise ValidationError(_('WhatsApp session not found in your company.'))
        self.env['alter3d.whatsapp.session']._assert_session_visible_to_user(sess, user=user)
        if not is_admin and sess.session_state == 'connected':
            return {
                'session_id': sess.id,
                'name': sess.name,
                'state': sess.session_state,
                'phone_display': format_wa_phone_display(sess.sender_phone or ''),
                'base64': '',
                'pairingCode': '',
                'message': _('Connected and syncing live.'),
            }
        return sess._get_live_qr_payload()

    @api.model
    def _build_team_recipients(self, cid, is_fr=False):
        """Return RBAC/company-scoped Discuss memo recipients shared by Web and Mobile."""
        recipients = [
            {
                'key': 'general',
                'label': 'Équipe (#general)' if is_fr else 'All Team (#general)',
                'en': 'All Team (#general)',
                'fr': 'Équipe (#general)',
            },
            {
                'key': 'assistant',
                'label': 'Assistant ERP' if is_fr else 'ERP Assistant',
                'en': 'ERP Assistant',
                'fr': 'Assistant ERP',
            },
        ]
        try:
            teammates = self.env['res.users'].sudo().search([
                ('share', '=', False),
                ('active', '=', True),
                ('id', '!=', self.env.uid),
                ('company_ids', 'in', [cid]),
            ], order='id asc', limit=8)
            for tm in teammates:
                recipients.append({
                    'key': f'user:{tm.id}',
                    'label': tm.name,
                    'en': tm.name,
                    'fr': tm.name,
                })
        except Exception:
            pass
        return recipients

    @api.model
    def rpc_send_team_voice_memo(self, recipient_key='general', preset_key='', text='', duration_sec=0):
        """Send a team instruction / voice memo directly into Odoo Discuss for staff or Assistant."""
        dash = self.action_get_or_bootstrap_my_dashboard()
        if not isinstance(text, str):
            raise ValidationError(_('Enter or dictate a team memo before sending.'))
        if recipient_key is not None and not isinstance(recipient_key, str):
            raise ValidationError(_('Invalid team memo recipient. Select #general or an active team member.'))
        clean_text = text.strip()
        if not clean_text:
            raise ValidationError(_('Enter or dictate a team memo before sending.'))
        safe_body = clean_text[:1200]
        dur = max(0, int(duration_sec or 0))
        tag_prefix = f'[Voice Note {dur}s] ' if dur > 0 else '[Team Memo] '
        full_body = f'{tag_prefix}{safe_body}'
        target = (recipient_key or 'general').strip()
        Channel = self.env['discuss.channel'].sudo()
        delivered_to = ''

        if target.startswith('user:'):
            raw_uid = target.split(':', 1)[1].strip()
            if (
                not raw_uid
                or len(raw_uid) > 12
                or not (raw_uid.isascii() and raw_uid.isdigit())
                or int(raw_uid) <= 0
            ):
                raise ValidationError(_('Selected team member was not found.'))
            uid = int(raw_uid)
            target_user = self.env['res.users'].sudo().browse(uid)
            if (
                not target_user.exists()
                or not target_user.active
                or target_user.share
                or not target_user.partner_id
            ):
                raise ValidationError(_('Selected team member was not found.'))
            if dash.company_id.id not in target_user.company_ids.ids:
                raise AccessError(_('Cannot send team memos to a user outside the active company.'))
            my_partner_id = self.env.user.partner_id.id
            target_pids = {my_partner_id, target_user.partner_id.id}
            chan = False
            for candidate in Channel.search([
                ('channel_type', '=', 'chat'),
                ('channel_member_ids.partner_id', '=', my_partner_id),
            ], limit=100):
                pids = set(candidate.channel_member_ids.mapped('partner_id').ids)
                if pids == target_pids:
                    chan = candidate
                    break
            if not chan:
                chan = Channel.create({
                    'name': f'{self.env.user.name}, {target_user.name}',
                    'channel_type': 'chat',
                    'channel_member_ids': [(0, 0, {'partner_id': pid}) for pid in sorted(target_pids)],
                })
            chan.with_user(self.env.user).message_post(
                body=full_body,
                message_type='comment',
                subtype_xmlid='mail.mt_comment',
            )
            delivered_to = target_user.name
        elif target != 'general':
            raise ValidationError(_('Invalid team memo recipient. Select #general or an active team member.'))
        else:
            chan = Channel.search([('channel_type', '=', 'channel'), ('name', '=', 'general')], limit=1)
            if not chan:
                chan = Channel.create({
                    'name': 'general',
                    'channel_type': 'channel',
                    'group_public_id': self.env.ref('base.group_user').id,
                })
            chan.with_user(self.env.user).check_access('read')
            if self.env.user.partner_id.id not in chan.channel_member_ids.mapped('partner_id').ids:
                chan.add_members(self.env.user.partner_id.ids)
            chan.with_user(self.env.user).message_post(
                body=full_body,
                message_type='comment',
                subtype_xmlid='mail.mt_comment',
            )
            delivered_to = f'#{chan.name}'

        return {
            'ok': True,
            'delivered_to': delivered_to,
            'body': full_body,
        }


class Alter3dDashboardWidget(models.Model):
    """Phase 19A individual widget card on alter3d.user.dashboard with strict financial, WhatsApp & owner gates."""

    _name = 'alter3d.dashboard.widget'
    _description = 'ALTER3D Adjustable Dashboard Widget'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
    ]
    _check_company_auto = True
    _order = 'is_pinned desc, sequence asc, id asc'

    dashboard_id = fields.Many2one(
        'alter3d.user.dashboard',
        string='Dashboard',
        required=True,
        index=True,
        ondelete='cascade',
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        related='dashboard_id.company_id',
        store=True,
        readonly=True,
        index=True,
    )
    user_id = fields.Many2one(
        'res.users',
        string='Owner User',
        related='dashboard_id.user_id',
        store=True,
        readonly=True,
        index=True,
    )
    sequence = fields.Integer(string='Sequence', required=True, default=10)
    widget_key = fields.Selection(
        selection=WIDGET_SELECTION,
        string='Widget Type',
        required=True,
        index=True,
    )
    title = fields.Char(string='Widget Title', compute='_compute_widget_meta', store=True)
    widget_category = fields.Selection(
        selection=[
            ('operational', 'Operational (Zero Cost/Margin)'),
            ('financial', 'Financial & Cost (Owner / Finance Only)'),
        ],
        string='Security Category',
        compute='_compute_widget_meta',
        store=True,
        index=True,
    )
    width_mode = fields.Selection(
        selection=[
            ('quarter', '25% (3/12)'),
            ('small', '33% (4/12)'),
            ('golden_minor', '38% φ (5/12)'),
            ('medium', '50% (6/12)'),
            ('golden_major', '62% φ (7/12)'),
            ('wide', '67% (8/12)'),
            ('three_quarter', '75% (9/12)'),
            ('full', '100% (12/12)'),
        ],
        string='Card Width',
        required=True,
        default='medium',
    )
    height_mode = fields.Selection(
        selection=[
            ('auto', 'Auto'),
            ('short', 'Short'),
            ('compact', 'Compact'),
            ('medium', 'Medium'),
            ('golden', 'Golden Ratio φ'),
            ('tall', 'Tall'),
        ],
        string='Card Height',
        required=True,
        default='auto',
    )
    custom_cols = fields.Integer(string='Custom Grid Columns (2-12)', default=0)
    custom_col_start = fields.Integer(string='Custom Grid Column Start (1-12)', default=0)
    custom_row_start = fields.Integer(string='Custom Grid Row Start (1-600)', default=0)
    custom_height_px = fields.Integer(string='Custom Height (px)', default=0)
    component_config_json = fields.Text(string='Component Sizing & Style Overrides (JSON)', default='{}')
    is_visible = fields.Boolean(string='Visible on Home Grid', default=True)
    is_collapsed = fields.Boolean(string='Collapsed', default=False)
    is_pinned = fields.Boolean(string='Pinned', default=False)

    _dashboard_widget_uniq = models.Constraint(
        'unique(dashboard_id, widget_key)',
        'Each widget can only appear once on a user dashboard.',
    )

    @api.constrains('custom_cols', 'custom_col_start', 'custom_row_start', 'custom_height_px')
    def _check_custom_dimensions(self):
        for rec in self:
            c = int(rec.custom_cols or 0)
            if c != 0 and not (2 <= c <= 12):
                raise ValidationError(_('custom_cols must be 0 or between 2 and 12.'))
            cs = int(rec.custom_col_start or 0)
            if cs != 0 and not (1 <= cs <= 12):
                raise ValidationError(_('custom_col_start must be 0 or between 1 and 12.'))
            rs = int(rec.custom_row_start or 0)
            if rs != 0 and not (1 <= rs <= 600):
                raise ValidationError(_('custom_row_start must be 0 or between 1 and 600.'))
            h = int(rec.custom_height_px or 0)
            if h != 0 and not (80 <= h <= 2400):
                raise ValidationError(_('custom_height_px must be 0 or between 80 and 2400.'))

    @api.depends('widget_key')
    def _compute_widget_meta(self):
        for rec in self:
            meta = WIDGET_CATALOG.get(rec.widget_key) or {}
            rec.title = meta.get('title') or rec.widget_key or 'Widget'
            rec.widget_category = meta.get('category') or 'operational'

    @api.model
    @api.private
    def _can_access_financial(self, user=None):
        return self.env['alter3d.user.dashboard']._can_user_access_financial_widgets(user=user)

    @api.model
    @api.private
    def _can_access_whatsapp(self, user=None):
        return self.env['alter3d.user.dashboard']._can_user_access_whatsapp_widgets(user=user)

    @api.model
    @api.private
    def _check_domain_no_financial_probe(self, domain):
        if not domain or self.env.su:
            return
        can_fin = self._can_access_financial()
        can_wa = self._can_access_whatsapp()
        if can_fin and can_wa:
            return
        stack = list(domain) if isinstance(domain, (list, tuple)) else [domain]
        while stack:
            item = stack.pop()
            if hasattr(item, 'iter_conditions'):
                for cond in item.iter_conditions():
                    fexpr = getattr(cond, 'field_expr', '') or ''
                    val = getattr(cond, 'value', None)
                    if not can_fin and fexpr.startswith('widget_category') and (val == 'financial' or (isinstance(val, (list, tuple)) and 'financial' in val)):
                        raise AccessError(_('Access denied: searching financial dashboard widgets is forbidden.'))
                    if fexpr.startswith('widget_key'):
                        vals_set = set(val) if isinstance(val, (list, tuple, set)) else {val}
                        if not can_fin and (vals_set & FINANCIAL_WIDGET_KEYS):
                            raise AccessError(_('Access denied: searching financial dashboard widgets is forbidden.'))
                        if not can_wa and (vals_set & WHATSAPP_WIDGET_KEYS):
                            raise AccessError(_('Access denied: searching WhatsApp dashboard widgets is forbidden for your role.'))
            elif isinstance(item, (list, tuple)):
                if len(item) >= 3 and isinstance(item[0], str):
                    fname, op, val = item[0], item[1], item[2]
                    if not can_fin and fname == 'widget_category' and op in ('=', 'in') and (val == 'financial' or (isinstance(val, (list, tuple)) and 'financial' in val)):
                        raise AccessError(_('Access denied: searching financial dashboard widgets is forbidden.'))
                    if fname == 'widget_key' and op in ('=', 'in'):
                        vals_set = set(val) if isinstance(val, (list, tuple, set)) else {val}
                        if not can_fin and (vals_set & FINANCIAL_WIDGET_KEYS):
                            raise AccessError(_('Access denied: searching financial dashboard widgets is forbidden.'))
                        if not can_wa and (vals_set & WHATSAPP_WIDGET_KEYS):
                            raise AccessError(_('Access denied: searching WhatsApp dashboard widgets is forbidden for your role.'))
                else:
                    stack.extend(item)

    @api.model_create_multi
    def create(self, vals_list):
        Dashboard = self.env['alter3d.user.dashboard'].sudo()
        for vals in vals_list:
            dash_id = vals.get('dashboard_id')
            dash = Dashboard.browse(int(dash_id)) if dash_id else Dashboard.browse()
            if not dash.exists():
                raise ValidationError(_('A valid personal dashboard is required.'))

            if not self.env.su and self.env.uid != SUPERUSER_ID:
                if dash.user_id.id != self.env.uid:
                    raise AccessError(_(
                        'Phase 19A Access Denied: Cannot add or pin widgets onto another user\'s dashboard.'
                    ))
                if dash.company_id.id not in self.env.user.company_ids.ids or dash.company_id.id not in self.env.companies.ids:
                    raise AccessError(_('Cross-company dashboard widget creation is forbidden.'))

            wkey = vals.get('widget_key')
            raw_cat = vals.get('widget_category')
            if raw_cat == 'financial' and not self._can_access_financial():
                raise AccessError(_('Financial dashboard widgets are restricted to Operational Owners and Finance.'))

            if wkey in LEGACY_DEPRECATED_WIDGET_KEYS:
                raise ValidationError(_(
                    'The legacy duplicate fleet widget has been consolidated into the upper Printer fleet card.'
                ))
            if wkey not in WIDGET_CATALOG:
                if isinstance(wkey, str) and wkey.startswith('fin_'):
                    raise AccessError(_('Financial dashboard widgets are restricted to Operational Owners and Finance.'))
                raise ValidationError(_('Invalid dashboard widget key: %s') % wkey)

            auth_cat = WIDGET_CATALOG[wkey]['category']
            if auth_cat == 'financial':
                if not self._can_access_financial() or not self._can_access_financial(dash.user_id):
                    raise AccessError(_(
                        'Phase 19A Security Refusal: Non-Owner / non-Finance users can NEVER add or pin financial/cost widgets.'
                    ))
            if wkey in WHATSAPP_WIDGET_KEYS:
                if not self._can_access_whatsapp() or not self._can_access_whatsapp(dash.user_id):
                    raise AccessError(_(
                        'WhatsApp Inbox dashboard widget is strictly restricted to Owner, Manager, Sales, and Shipping roles.'
                    ))
            vals.pop('widget_category', None)
            vals.pop('title', None)

        return super().create(vals_list)

    @api.model
    @api.private
    def _alter3d_assert_widget_access(self):
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return
        is_owner = self.env.user.has_group('alter3d_security.group_alter3d_owner')
        can_fin = self._can_access_financial()
        can_wa = self._can_access_whatsapp()
        for rec in self.sudo():
            if not is_owner and rec.user_id.id != self.env.uid:
                raise AccessError(_('Phase 19A Access Denied: Cannot read another user\'s dashboard widgets.'))
            if not can_fin and (rec.widget_category == 'financial' or rec.widget_key in FINANCIAL_WIDGET_KEYS):
                raise AccessError(_(
                    'Phase 19A Security Refusal: Reading financial/cost dashboard widgets is forbidden for your role.'
                ))
            if not can_wa and rec.widget_key in WHATSAPP_WIDGET_KEYS:
                raise AccessError(_(
                    'WhatsApp Inbox dashboard widget is strictly restricted to customer-facing roles.'
                ))

    @api.model
    @api.private
    def _alter3d_scope_widget_domain(self, domain):
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return domain
        self._check_domain_no_financial_probe(domain)
        extra = []
        if not self.env.user.has_group('alter3d_security.group_alter3d_owner'):
            extra.append(('user_id', '=', self.env.uid))
        if not self._can_access_financial():
            extra.append(('widget_category', '!=', 'financial'))
        if not self._can_access_whatsapp():
            extra.append(('widget_key', 'not in', list(WHATSAPP_WIDGET_KEYS)))
        if not extra:
            return domain
        if domain and isinstance(domain, Domain):
            return Domain(extra) & domain
        return extra + list(domain or [])

    def _read_format(self, fnames, load='_classic_read'):
        self._alter3d_assert_widget_access()
        return super()._read_format(fnames, load=load)

    def read(self, fields=None, load='_classic_read'):
        self._alter3d_assert_widget_access()
        return super().read(fields=fields, load=load)

    def export_data(self, fields_to_export):
        self._alter3d_assert_widget_access()
        return super().export_data(fields_to_export)

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None, *, active_test=True, bypass_access=False):
        if not bypass_access:
            domain = self._alter3d_scope_widget_domain(domain)
        return super()._search(
            domain, offset=offset, limit=limit, order=order, active_test=active_test, bypass_access=bypass_access
        )

    @api.model
    def _read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        domain = self._alter3d_scope_widget_domain(domain)
        return super()._read_group(
            domain, groupby=groupby, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.model
    def formatted_read_group(self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None):
        domain = self._alter3d_scope_widget_domain(domain)
        return super().formatted_read_group(
            domain, groupby=groupby, aggregates=aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.model
    def formatted_read_grouping_sets(
        self, domain, grouping_sets=(), aggregates=(), *, having=(), offset=0, limit=None, order=None
    ):
        domain = self._alter3d_scope_widget_domain(domain)
        return super().formatted_read_grouping_sets(
            domain,
            grouping_sets=grouping_sets,
            aggregates=aggregates,
            having=having,
            offset=offset,
            limit=limit,
            order=order,
        )

    def write(self, vals):
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            if 'dashboard_id' in vals:
                raise AccessError(_('Cannot move a widget to another dashboard.'))
            can_fin = self._can_access_financial()
            can_wa = self._can_access_whatsapp()
            if vals.get('widget_category') == 'financial' and not can_fin:
                raise AccessError(_('Financial dashboard widgets are restricted to Operational Owners and Finance.'))
            if 'widget_key' in vals:
                new_key = vals['widget_key']
                if new_key in LEGACY_DEPRECATED_WIDGET_KEYS or new_key not in WIDGET_CATALOG:
                    raise ValidationError(_('Invalid widget key: %s') % new_key)
                if WIDGET_CATALOG[new_key]['category'] == 'financial' and not can_fin:
                    raise AccessError(_('Cannot switch a widget to a financial/cost widget without Owner/Finance role.'))
                if new_key in WHATSAPP_WIDGET_KEYS and not can_wa:
                    raise AccessError(_('Cannot switch a widget to the WhatsApp Inbox without a customer-facing role.'))

            for rec in self.sudo():
                if rec.dashboard_id.user_id.id != self.env.uid:
                    raise AccessError(_('Cannot modify widgets belonging to another user\'s dashboard.'))
                if not can_fin and (rec.widget_category == 'financial' or rec.widget_key in FINANCIAL_WIDGET_KEYS):
                    raise AccessError(_('Financial dashboard widgets are restricted to Operational Owners and Finance.'))
                if not can_wa and rec.widget_key in WHATSAPP_WIDGET_KEYS:
                    raise AccessError(_('WhatsApp Inbox dashboard widget is restricted to customer-facing roles.'))

        vals = dict(vals)
        vals.pop('widget_category', None)
        vals.pop('title', None)
        return super().write(vals)

    def copy(self, default=None):
        raise AccessError(_('Dashboard widgets cannot be duplicated directly.'))

    def unlink(self):
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            for rec in self.sudo():
                if rec.dashboard_id.user_id.id != self.env.uid:
                    raise AccessError(_('Cannot delete widgets from another user\'s dashboard.'))
        return super().unlink()
