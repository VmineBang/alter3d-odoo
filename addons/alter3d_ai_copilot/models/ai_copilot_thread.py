from datetime import timedelta
import json
import logging
import re

import odoo
from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .ai_scrubber import _AI_TOKEN

_logger = logging.getLogger(__name__)

# SEC5-L2: Hard prompt length cap across Web, RPC, and Mobile entry points
MAX_AI_PROMPT_CHARS = 2000

# AI-01 / SEC5-L3 (Algerian Law 18-07): Sensitive financial, cost & CRM directory tools stay strictly local (or Ollama)
_LOCAL_ONLY_SENSITIVE_TOOLS = frozenset({
    'supplier_costs',
    'financial_margins',
    'bank_balances',
    'partner_equity',
    'financial_kpi',
    'team_partner_activity',
    'customers_crm',
})


_PARTNER_TEAM_ACTIVITY_RE = re.compile(
    r'(?i)(?:'
    r'\bwhat\s+(?:did|has|have)\s+.+?\s+(?:do|done)\b'
    r'|\b(?:partner|co-?founder|team|staff|user|audit)\s+activity\b'
    r'|\bactivity\s+(?:summary|log|report|breakdown)\b'
    r'|\bactions?\s+(?:by|of)\s+[a-z\u00c0-\u024f\u0600-\u06ff]'
    r'|\bwho\s+did\s+what\b'
    r"|\bqu['\u2019]?a\s+fait\b"
    r"|\bqu['\u2019]?ont\s+fait\b"
    r"|\bce\s+qu['\u2019]?a\s+fait\b"
    r"|\bqu['\u2019]?est[- ]ce\s+qu[e']?\s+.+?\s+a\s+fait\b"
    r'|\bactivit[e\u00e9]\s+(?:de|du|des|d[\'\u2019]|associ[e\u00e9]|partenaire|[e\u00e9]quipe|ta3)\b'
    r'|\b(?:r[e\u00e9]sum[e\u00e9]|bilan)\s+d[\'\u2019]?activit[e\u00e9]\b'
    r'|\b(?:wach|wesh|ach|ch)\s*dar(?:et|ou)?\b'
    r'|\b(?:wach|wesh)\s+khed(?:em|met|mou)\b'
    r'|\u0648\u0627\u0634\s+\u062f\u0627\u0631|\u0648\u0634\s+\u062f\u0627\u0631|\u0648\u0627\u0634\s+\u062e\u062f\u0645|\u0645\u0644\u062e\u0635\s+\u0627\u0644\u0646\u0634\u0627\u0637|\u0646\u0634\u0627\u0637\s+(?:\u0627\u0644\u0634\u0631\u064a\u0643|\u0627\u0644\u0641\u0631\u064a\u0642)'
    r')'
)
_ACTIVITY_DAYS_EXPLICIT_RE = re.compile(
    r'(?i)\b(\d{1,3})\s*(?:days?|jours?|youm|ayem|\u0623\u064a\u0627\u0645)\b'
)
_ACTIVITY_TODAY_RE = re.compile(
    r"(?i)(?:\btoday\b|\baujourd['\u2019]?hui\b|\blyoum\b|\belyoum\b|\u0627\u0644\u064a\u0648\u0645)"
)
_ACTIVITY_MONTH_RE = re.compile(
    r'(?i)(?:\bmonth\b|\bmois\b|\bchhar\b|\bchahr\b|\u0634\u0647\u0631)'
)
_ACTIVITY_WEEK_RE = re.compile(
    r'(?i)(?:\bweek\b|\bsemaine\b|\bsimana\b|\bsemana\b|\u0623\u0633\u0628\u0648\u0639|\u0633\u064a\u0645\u0627\u0646\u0629)'
)
_ACTIVITY_PARTNER_REF_RE = re.compile(
    r'(?i)(?:\bmy\s+partner\b|\bpartner\b|\bco-?founder\b|\bassoci[e\u00e9]\b|\bpartenaire\b|\bchriki\b|\u0634\u0631\u064a\u0643\u064a|\u0627\u0644\u0634\u0631\u064a\u0643)'
)
_ACTIVITY_ACTOR_EXTRACT_RE = re.compile(
    r"(?i)(?:what\s+(?:did|has)\s+|qu['\u2019]?a\s+fait\s+|(?:wach|wesh|ach)\s+dar(?:et)?\s+|actions?\s+(?:by|of)\s+|activit[e\u00e9]\s+(?:de|du|ta3)\s+)([A-Za-z\u00c0-\u024f\u0600-\u06ff][A-Za-z\u00c0-\u024f\u0600-\u06ff0-9_.-]{1,40})"
)
_ACTIVITY_GENERIC_ACTORS = frozenset({
    'my', 'our', 'the', 'a', 'an', 'mon', 'ma', 'mes', 'notre', 'le', 'la', 'les', 'l',
    'partner', 'cofounder', 'co-founder', 'associe', 'associ\u00e9', 'partenaire', 'chriki',
    'team', 'staff', 'equipe', '\u00e9quipe', 'everyone', 'all', 'tous', 'tout',
    'had', 'hada', 'lyoum', 'today', 'this', 'last', 'cette', 'ce',
})
_ACTIVITY_NAME_STOPWORDS = frozenset({
    'owner', 'staff', 'user', 'users', 'admin', 'bootstrap', 'synthetic', 'primary',
    'operational', 'co', 'founder', 'co-founder', 'partner', 'manager', 'sales',
    'finance', 'operator', 'printer', 'warehouse', 'technician', 'shipping', 'reporting',
    'alter3d', 'alter', 'print', 'candle', 'p16', 'test', 'demo',
})


def _combine_or_domain(leaves):
    if not leaves:
        return [(0, '=', 1)]
    dom = []
    for _ in range(len(leaves) - 1):
        dom.append('|')
    dom.extend(leaves)
    return dom


_MUTATION_FORBIDDEN_RE = re.compile(
    r'(?i)(?:'
    r'(?:delete|erase|remove|drop|modify|edit|change|cancel|post|validate)\s+(?:posted\s+)?(?:invoice|facture|account[.\s_]move|journal\s+entry|payment|audit\s+log|ownership|60/40)'
    r'|(?:supprimer|modifier|effacer|valider)\s+(?:une\s+|la\s+)?(?:facture|écriture|ecriture|paiement|journal\s+d\'audit)'
    r'|حذف\s+فاتورة|تعديل\s+فاتورة\s+مصادق'
    r')'
)
_DRAFT_QUOTE_RE = re.compile(
    r'(?i)(?:create|draft|prepare|propose|creer|créer|préparer|وجد)\s+(?:a\s+|un\s+)?(?:draft\s+)?(?:quote|quotation|devis|commande)'
)
_DRAFT_PO_RE = re.compile(
    r'(?i)(?:create|draft|prepare|propose|creer|créer|طلب)\s+(?:a\s+|un\s+)?(?:draft\s+)?(?:purchase|po|bon\s+de\s+commande\s+fournisseur|شراء)'
)
_DRAFT_REMINDER_RE = re.compile(
    r'(?i)(?:schedule|create|add|propose|planifier)\s+(?:a\s+|un\s+)?(?:reminder|follow[- ]?up|activity|rappel|تذكير)'
)
_COST_QUERY_RE = re.compile(
    r'(?i)(?:\bsupplier\s+cost|\bsupplier\s+price|\bstandard_price\b|\blanded\s+cost|\bprix\s+fournisseur|\bprix\s+d\'achat|\bcoût\s+d\'achat|سعر\s+المورد|تكلفة\s+الشراء)'
)
_MARGIN_QUERY_RE = re.compile(
    r'(?i)(?:\bmargin\b|\bmargins\b|\bmarge\b|\bmarges\b|\bprofit\b|\bbénéfice\b|\bbenefice\b|\bprofitability\b|الربح|الهامش)'
)
_BANK_QUERY_RE = re.compile(
    r'(?i)(?:\bbank\s+balance|\bcash\s+balance|\bsolde\s+bancaire|\btrésorerie\b|\btresorerie\b|\bcaisse\b|\bcompte\s+bancaire|رصيد\s+البنك|الصندوق)'
)
_EQUITY_QUERY_RE = re.compile(
    r'(?i)(?:\b60\s*/\s*40\b|\bequity\b|\bshareholding\b|\bownership\s+pct\b|\bcapital\s+social|\bparts\s+sociales|حصص\s+الشركاء)'
)
_QUEUE_QUERY_RE = re.compile(
    r'(?i)(?:\bprints?\b|\bprinting\b|\bprint\s+job|\bjobs?\b|\bqueue\b|\bfile\b|\bprinter|\bwatchtower\b|\bbambu\b|\bp1s\b|\ba1\b|\bworkshop\b|\bimprimante|\batelier|\bimpression|\btravaux\b|\bplateau\b|\blayer|\bnozzle|طابعة|ورشة|طباعة)'
)
_SPOOL_QUERY_RE = re.compile(
    r'(?i)(?:\bspool|\bfilament|\bbobine|\bgrams?\b|\bgrammes?\b|\bpla\b|\bpetg\b|\babs\b|\btpu\b|\basa\b|\bdrybox|\bdrying|\bs[eé]chage\b|\bdesiccant|\bchhal\s+bqa|\bch7al\s+b9a|بكرة|خيط)'
)
_SHIPPING_QUERY_RE = re.compile(
    r'(?i)(?:\bshipment|\byalidine|\bzr\s+express|\becom\s+delivery|\bshipping|\btracking|\bcolis|\blivraison|\bbordereau|\bcod\b|\bexp[eé]dition|\bremittance|\bremise\s+transporteur|شحن|توصيل)'
)
_SALES_QUERY_RE = re.compile(
    r'(?i)(?:\bventes?\b|\bsales?\b|\bchiffre\b|\brevenus?\b|\bencaissements?\b|\bfactures?\b|\borders?\b|\bdevis\b|\bquotation|\bcommandes?\b|\bunpaid\b|\bimpay[eé]|\breste\b|\bacompte\b|طلبات|مبيعات|ديفي)'
)
_CUSTOMERS_QUERY_RE = re.compile(
    r'(?i)(?:\bclients?\b|\bcontacts?\b|\bcustomers?\b|\bzbayen\b|\bclient[eè]le\b|زبائن|الزبائن)'
)
_MOLDS_PIECES_QUERY_RE = re.compile(
    r'(?i)(?:\bmold|\bmoule|\bsilicone|\brtv|\bthermoform|\bcacqe\b|\bshot[- ]?life|\bpi[eè]ces?\s+(?:physiques?\s+)?clients?\b|\bcustody\b|\bgarde\b|\bsav\b|\brepair|\br[eé]paration|قالب|قوالب)'
)
_CANDLES_QUERY_RE = re.compile(
    r'(?i)(?:\bbougies?\b|\bcandles?\b|\bcire\b|\bwax\b|\bparfums?\b|\bfragrance|\bm[eè]ches?\b|\bcure\b|شموع|شمع)'
)
_MAINTENANCE_QUERY_RE = re.compile(
    r'(?i)(?:\bmaintenance\b|\bpannes?\b|\bbuses?\b|\bcourroies?\b|\bentretien\b|\bcalibration\b|\bpr[eé]ventif|صيانة)'
)
_LAUNCH_GROWTH_QUERY_RE = re.compile(
    r'(?i)(?:\blancement\b|\blaunch\b|\bcoupons?\b|\bpromo|\bcompte\s+[aà]\s+rebours|\bcountdown\b|\bpubs?\b|\bads?\b|\broas\b|\bsocial\b|\binstagram\b|\btiktok\b|\bexport\b|\bdouane\b|إشهار|تصدير)'
)
_BRIEFING_PULSE_RE = re.compile(
    r'(?i)(?:\bbriefing\b|\bsummary\b|\br[eé]sum[eé]\b|\bbilan\b|\bpoint\b|\boverview\b|\bvue\s+d[\'\u2019]?ensemble|\bwach\s+kayen|\bwesh\s+kayen|\bmiss\b|\burgent\b|\bpulse\b|\bstatut\s+global|\btout\s+va\s+bien|ملخص|واش\s+كاين)'
)
_GREETING_HELP_RE = re.compile(
    r'(?i)^\s*(?:salam|slm|bonjour|bonsoir|salut|hello|hi|hey|aide|help|comment\s+(?:[cç]a\s+marche|t[\'\u2019]?utiliser|parler)|wach\s+ta9der|wach\s+takder|السلام\s*عليكم|مرحبا|مساعدة)[!?.،\s]*$'
)


class Alter3dAiThread(models.Model):
    """Brain #2 (P16-02, P16-03, P16-06): Role-Scoped In-ERP Darja Co-Pilot executing strictly under self.env.user."""

    _name = 'alter3d.ai.thread'
    _description = 'ALTER3D In-ERP Role-Scoped AI Co-Pilot Thread'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
        'mail.thread',
    ]
    _check_company_auto = True
    _order = 'id desc'

    _alter3d_company_excluded_fields = frozenset({
        'company_id',
        'create_uid',
        'write_uid',
        'user_id',
        'message_ids',
        'message_follower_ids',
        'message_partner_ids',
        'message_main_attachment_id',
        'activity_ids',
        'website_message_ids',
        'rating_ids',
    })

    name = fields.Char(string='Conversation Ref', required=True, copy=False, default='New', readonly=True)
    title = fields.Char(string='Topic', default='Darja Co-Pilot Session', tracking=True)
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    user_id = fields.Many2one(
        'res.users',
        string='Thread Owner',
        required=True,
        readonly=True,
        index=True,
        default=lambda self: self.env.user,
        ondelete='restrict',
    )
    provider_id = fields.Many2one(
        'alter3d.ai.provider',
        string='AI Provider',
        check_company=True,
        ondelete='restrict',
    )
    script_preference = fields.Selection(
        selection=[
            ('auto', 'Auto-Mirror (Darja / Arabizi / FR / EN)'),
            ('darja_arabic', 'Darja Arabic (الدارجة)'),
            ('arabizi', 'Algerian Arabizi'),
            ('french', 'Français'),
            ('english', 'English'),
        ],
        string='Language Mode',
        default='auto',
        required=True,
    )
    prompt_input = fields.Text(string='Ask Darja Co-Pilot')
    last_reply = fields.Text(string='Latest Co-Pilot Reply', readonly=True)
    state = fields.Selection(
        selection=[('active', 'Active'), ('archived', 'Archived')],
        string='Status',
        default='active',
        required=True,
    )
    ai_message_ids = fields.One2many('alter3d.ai.message', 'thread_id', string='Conversation Turns', readonly=True)
    proposal_ids = fields.One2many('alter3d.ai.proposal', 'thread_id', string='Draft Proposals', readonly=True)
    turn_count = fields.Integer(string='Turns', compute='_compute_counts')
    proposal_count = fields.Integer(string='Proposals', compute='_compute_counts')
    blocked_count = fields.Integer(string='Blocked Attempts', compute='_compute_counts')
    is_my_thread = fields.Boolean(string='Owned By Current User', compute='_compute_is_my_thread')

    @api.depends('user_id')
    @api.depends_context('uid')
    def _compute_is_my_thread(self):
        uid = self.env.uid
        for rec in self:
            rec.is_my_thread = bool(rec.user_id and rec.user_id.id == uid)

    def action_open_my_copilot_thread(self):
        """Open or create the logged-in user's own active Co-Pilot thread (avoids cross-user AccessError in form view)."""
        if self.env.su or self.env.uid == SUPERUSER_ID:
            raise AccessError(_('P16-03: In-ERP AI Co-Pilot requires a real logged-in human user.'))
        cid = self.env.company.id
        Thread = self.env['alter3d.ai.thread'].with_company(cid)
        my_thread = Thread.search([
            ('company_id', '=', cid),
            ('user_id', '=', self.env.uid),
            ('state', '=', 'active'),
        ], order='id desc', limit=1)
        if not my_thread:
            my_thread = Thread.create({
                'company_id': cid,
                'title': f'{self.env.user.name} — Console Assistant ERP',
            })
        return {
            'type': 'ir.actions.act_window',
            'name': my_thread.title or 'Assistant ERP',
            'res_model': 'alter3d.ai.thread',
            'res_id': my_thread.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def _compute_counts(self):
        for rec in self:
            msgs = rec.sudo().ai_message_ids
            rec.turn_count = len(msgs)
            rec.blocked_count = len(msgs.filtered(lambda m: m.status in ('blocked_injection', 'access_denied')))
            rec.proposal_count = len(rec.sudo().proposal_ids)

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if not self.env.su:
                if vals.get('user_id') and int(vals['user_id']) != self.env.uid:
                    raise AccessError(_('Cannot create an AI Co-Pilot thread owned by another user.'))
                vals['user_id'] = self.env.uid
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = seq.next_by_code('alter3d.ai.thread') or 'AIT/NEW'
        return super().create(vals_list)

    def write(self, vals):
        if 'user_id' in vals and not self.env.su:
            raise AccessError(_('AI thread ownership cannot be reassigned.'))
        if not self.env.su and self.env.uid != SUPERUSER_ID:
            for rec in self:
                if rec.user_id.id != self.env.uid:
                    raise AccessError(_('You can only interact with your own AI Co-Pilot threads.'))
        return super().write(vals)

    @api.private
    def _assert_thread_actor(self):
        self.ensure_one()
        if self.env.su or self.env.uid == SUPERUSER_ID:
            raise AccessError(_('P16-03: In-ERP AI Co-Pilot tools must execute under a real logged-in human user, never sudo().'))
        user = self.env.user
        if not user or not user.active or user.share:
            raise AccessError(_('In-ERP AI Co-Pilot requires an active internal user.'))
        if self.company_id.id not in user.company_ids.ids or self.company_id.id not in self.env.companies.ids:
            raise AccessError(_('Cross-company AI Co-Pilot access refused.'))
        if self.user_id.id != user.id:
            raise AccessError(_('You cannot execute AI Co-Pilot queries inside another user\'s thread.'))
        return user

    def validate_prompt_safe(self, prompt_text):
        """P16-06: Server-side prompt-injection check raising AccessError when malicious input is detected."""
        self.ensure_one()
        self._assert_thread_actor()
        scrubber = self.env['alter3d.ai.scrubber']
        is_inj, cats, reason = scrubber._detect_prompt_injection(prompt_text)
        if is_inj:
            raise AccessError(_('P16-06: Prompt injection or exfiltration attempt blocked (%s).') % ', '.join(cats))
        return True

    def execute_read_tool(self, tool_code, params=None):
        """P16-03: Execute allowlisted READ tool STRICTLY under self.env.user (ZERO .sudo()!)."""
        self.ensure_one()
        user = self._assert_thread_actor()
        cid = self.company_id.id
        params = params or {}

        # NEVER call .sudo() inside any business read tool below!
        if tool_code == 'inventory_stock':
            rows = self.env['product.template'].with_company(cid).search_read(
                [('company_id', '=', cid), ('active', '=', True)],
                ['name', 'default_code', 'alter3d_catalog_type', 'list_price', 'qty_available'],
                limit=20,
                order='id asc',
            )
            return {'tool': tool_code, 'count': len(rows), 'records': rows}

        if tool_code == 'spool_stock':
            rows = self.env['alter3d.filament.spool'].with_company(cid).search_read(
                [('company_id', '=', cid)],
                ['name', 'material_type', 'color_name', 'remaining_grams', 'state', 'needs_drying'],
                limit=20,
                order='remaining_grams asc, id asc',
            )
            return {'tool': tool_code, 'count': len(rows), 'records': rows}

        if tool_code == 'workshop_queue':
            rows = self.env['alter3d.print.job'].with_company(cid).search_read(
                [('company_id', '=', cid), ('state', 'not in', ('delivered', 'cancelled'))],
                ['name', 'state', 'priority', 'required_material', 'requested_qty'],
                limit=20,
                order='priority desc, id asc',
            )
            printers = []
            if 'alter3d.printer' in self.env:
                try:
                    printers = self.env['alter3d.printer'].with_company(cid).search_read(
                        [('company_id', '=', cid), ('ownership_type', '=', 'owned_fleet')],
                        ['name', 'operational_state', 'last_progress_pct', 'last_nozzle_temp_c', 'last_bed_temp_c', 'remaining_minutes'],
                        limit=10,
                        order='name asc',
                    )
                except AccessError:
                    printers = []
            return {'tool': tool_code, 'count': len(rows), 'records': rows, 'printers': printers}

        if tool_code == 'molds_and_pieces':
            molds = []
            if 'alter3d.mold.job' in self.env:
                try:
                    molds = self.env['alter3d.mold.job'].with_company(cid).search_read(
                        [('company_id', '=', cid), ('state', '!=', 'cancelled')],
                        ['name', 'mold_family', 'state', 'is_food_contact'],
                        limit=15,
                        order='id desc',
                    )
                except AccessError:
                    molds = []
            pieces = []
            if 'alter3d.client.piece' in self.env:
                try:
                    pieces = self.env['alter3d.client.piece'].with_company(cid).search_read(
                        [('company_id', '=', cid), ('state', 'not in', ('returned', 'cancelled'))],
                        ['name', 'piece_name', 'state', 'quantity'],
                        limit=15,
                        order='id desc',
                    )
                except AccessError:
                    pieces = []
            return {'tool': tool_code, 'count': len(molds) + len(pieces), 'records': molds + pieces, 'molds': molds, 'pieces': pieces}

        if tool_code == 'daily_pulse':
            pulse = {}
            for sub_code in ('workshop_queue', 'spool_stock', 'molds_and_pieces'):
                try:
                    pulse[sub_code] = self.execute_read_tool(sub_code)
                except AccessError:
                    pulse[sub_code] = {'count': 0, 'records': []}
            for opt_code in ('sales_orders', 'shipping_status'):
                try:
                    pulse[opt_code] = self.execute_read_tool(opt_code)
                except AccessError:
                    pass
            tot = sum(int(v.get('count', 0)) for v in pulse.values())
            return {'tool': tool_code, 'count': tot, 'records': [], 'pulse': pulse}

        if tool_code == 'assistant_help':
            return {'tool': tool_code, 'count': 1, 'records': [{'name': 'guide'}]}

        if tool_code == 'sales_orders':
            rows = self.env['sale.order'].with_company(cid).search_read(
                [('company_id', '=', cid)],
                ['name', 'state', 'partner_id', 'amount_total', 'alter3d_balance_due', 'alter3d_order_channel'],
                limit=20,
                order='id desc',
            )
            return {'tool': tool_code, 'count': len(rows), 'records': rows}

        if tool_code == 'shipping_status':
            rows = self.env['alter3d.shipment'].with_company(cid).search_read(
                [('company_id', '=', cid)],
                ['name', 'state', 'courier_code', 'tracking_number', 'delivery_type', 'wilaya_id'],
                limit=20,
                order='id desc',
            )
            return {'tool': tool_code, 'count': len(rows), 'records': rows}

        if tool_code == 'supplier_costs':
            if not user.has_group('alter3d_inventory.group_alter3d_cost_viewer'):
                raise AccessError(_('P16-03 / B-01: Access denied — your role cannot read supplier or product costs.'))
            rows = self.env['product.template'].with_company(cid).search_read(
                [('company_id', '=', cid), ('active', '=', True)],
                ['name', 'standard_price', 'alter3d_effective_landed_cost'],
                limit=20,
                order='id asc',
            )
            return {'tool': tool_code, 'count': len(rows), 'records': rows}

        if tool_code == 'financial_margins':
            allowed = (
                'alter3d_security.group_alter3d_owner',
                'alter3d_security.group_alter3d_finance',
                'alter3d_security.group_alter3d_manager',
            )
            if not any(user.has_group(g) for g in allowed):
                raise AccessError(_('P16-03 / B-01: Access denied — your role cannot read financial margins.'))
            rows = self.env['sale.order'].with_company(cid).search_read(
                [('company_id', '=', cid)],
                ['name', 'state', 'amount_total', 'alter3d_margin_preview_offbooks', 'alter3d_margin_preview_official_tva'],
                limit=20,
                order='id desc',
            )
            return {'tool': tool_code, 'count': len(rows), 'records': rows}

        if tool_code == 'customers_crm':
            rows = self.env['res.partner'].with_company(cid).search_read(
                [('company_id', '=', cid), ('alter3d_partner_role', '=', 'customer'), ('active', '=', True)],
                ['name', 'ref', 'city', 'alter3d_wa_transactional_consent'],
                limit=20,
                order='id desc',
            )
            total_customers = self.env['res.partner'].with_company(cid).search_count([
                ('company_id', '=', cid), ('alter3d_partner_role', '=', 'customer'), ('active', '=', True),
            ])
            consented = self.env['res.partner'].with_company(cid).search_count([
                ('company_id', '=', cid), ('alter3d_partner_role', '=', 'customer'),
                ('active', '=', True), ('alter3d_wa_transactional_consent', '=', 'granted'),
            ])
            return {'tool': tool_code, 'count': total_customers, 'consented': consented, 'records': rows}

        if tool_code == 'candles_production':
            rows = []
            if 'alter3d.candle.batch' in self.env:
                rows = self.env['alter3d.candle.batch'].with_company(cid).search_read(
                    [('company_id', '=', cid)],
                    ['name', 'state', 'qty', 'good_qty', 'fragrance_product_id'],
                    limit=15,
                    order='id desc',
                )
            return {'tool': tool_code, 'count': len(rows), 'records': rows}

        if tool_code == 'maintenance_tickets':
            rows = []
            if 'maintenance.request' in self.env:
                try:
                    rows = self.env['maintenance.request'].with_company(cid).search_read(
                        [('company_id', '=', cid)],
                        ['name', 'maintenance_type', 'stage_id'],
                        limit=15,
                        order='id desc',
                    )
                except AccessError:
                    rows = []
            repairs = []
            if 'alter3d.repair.ticket' in self.env:
                try:
                    repairs = self.env['alter3d.repair.ticket'].with_company(cid).search_read(
                        [('company_id', '=', cid)],
                        ['name', 'state'],
                        limit=15,
                        order='id desc',
                    )
                except AccessError:
                    repairs = []
            return {'tool': tool_code, 'count': len(rows) + len(repairs), 'records': rows + repairs, 'pm': rows, 'repairs': repairs}

        if tool_code == 'launch_and_growth':
            summary = {'campaigns': [], 'ads': [], 'social': [], 'exports': []}
            if 'alter3d.launch.campaign' in self.env:
                try:
                    summary['campaigns'] = self.env['alter3d.launch.campaign'].with_company(cid).search_read(
                        [('company_id', '=', cid)],
                        ['name', 'state'],
                        limit=5,
                        order='id desc',
                    )
                except AccessError:
                    pass
            if 'alter3d.ad.campaign' in self.env:
                try:
                    summary['ads'] = self.env['alter3d.ad.campaign'].with_company(cid).search_read(
                        [('company_id', '=', cid)],
                        ['name', 'platform', 'state'],
                        limit=5,
                        order='id desc',
                    )
                except AccessError:
                    pass
            if 'alter3d.social.account' in self.env:
                try:
                    summary['social'] = self.env['alter3d.social.account'].with_company(cid).search_read(
                        [('company_id', '=', cid)],
                        ['name', 'platform', 'subscribers_count'],
                        limit=8,
                        order='id asc',
                    )
                except AccessError:
                    pass
            if 'alter3d.export.dossier' in self.env:
                try:
                    summary['exports'] = self.env['alter3d.export.dossier'].with_company(cid).search_read(
                        [('company_id', '=', cid)],
                        ['name', 'destination_country_id', 'state'],
                        limit=5,
                        order='id desc',
                    )
                except AccessError:
                    pass
            recs = summary['campaigns'] + summary['ads'] + summary['social'] + summary['exports']
            return {'tool': tool_code, 'count': len(recs), 'records': recs, 'growth': summary}

        if tool_code == 'bank_balances':
            allowed = (
                'alter3d_security.group_alter3d_owner',
                'alter3d_security.group_alter3d_finance',
            )
            if not any(user.has_group(g) for g in allowed):
                raise AccessError(_('P16-03 / B-01: Access denied — your role cannot read company bank or cash balances.'))
            journals = self.env['account.journal'].with_company(cid).search(
                [('company_id', '=', cid), ('type', 'in', ('bank', 'cash'))],
                limit=20,
                order='id asc',
            )
            rows = []
            Aml = self.env['account.move.line'].with_company(cid)
            for j in journals:
                bal = 0.0
                if j.default_account_id:
                    try:
                        lines = Aml.search_read(
                            [
                                ('company_id', '=', cid),
                                ('account_id', '=', j.default_account_id.id),
                                ('parent_state', '=', 'posted'),
                            ],
                            ['debit', 'credit'],
                        )
                        bal = round(sum(float(l.get('debit') or 0.0) - float(l.get('credit') or 0.0) for l in lines), 2)
                    except AccessError:
                        bal = 0.0
                rows.append({'id': j.id, 'name': j.name, 'code': j.code, 'type': j.type, 'balance_dzd': bal})
            return {'tool': tool_code, 'count': len(rows), 'records': rows}

        if tool_code == 'partner_equity':
            allowed = (
                'alter3d_security.group_alter3d_owner',
                'alter3d_security.group_alter3d_partner',
            )
            if not any(user.has_group(g) for g in allowed):
                raise AccessError(_('P16-03 / B-01: Access denied — your role cannot read shareholding or 60/40 equity data.'))
            rows = self.env['alter3d.company.shareholding'].with_company(cid).search_read(
                [('company_id', '=', cid)],
                ['founder_name', 'share_pct'],
                limit=20,
                order='share_pct desc, id asc',
            )
            return {'tool': tool_code, 'count': len(rows), 'records': rows}

        if tool_code == 'financial_kpi':
            allowed = (
                'alter3d_security.group_alter3d_owner',
                'alter3d_security.group_alter3d_finance',
            )
            if not any(user.has_group(g) for g in allowed):
                raise AccessError(_('P16-03 / P15-03: Access denied — your role cannot read Financial BI KPI snapshots.'))
            rows = self.env['alter3d.kpi.snapshot'].with_company(cid).search_read(
                [('company_id', '=', cid), ('dashboard_scope', 'in', ('financial', 'consolidated'))],
                ['name', 'dashboard_scope', 'today_sales_dzd', 'pro05_margin_offbooks_dzd', 'pro05_margin_official_tva_dzd'],
                limit=10,
                order='id desc',
            )
            return {'tool': tool_code, 'count': len(rows), 'records': rows}

        if tool_code == 'team_partner_activity':
            return self._execute_team_partner_activity_tool(user, cid, params)

        raise ValidationError(_('Unknown or disallowed AI read tool: %s') % tool_code)

    @api.private
    def _parse_activity_window_days(self, prompt_text, params=None):
        params = params or {}
        if params.get('days') is not None:
            return max(1, min(365, int(params['days'])))
        raw = str(prompt_text or '').strip()
        m_num = _ACTIVITY_DAYS_EXPLICIT_RE.search(raw)
        if m_num:
            return max(1, min(365, int(m_num.group(1))))
        if _ACTIVITY_TODAY_RE.search(raw):
            return 1
        if _ACTIVITY_MONTH_RE.search(raw):
            return 30
        if _ACTIVITY_WEEK_RE.search(raw):
            return 7
        return 7

    @api.private
    def _resolve_activity_target_users(self, actor_user, cid, prompt_text, params=None):
        """Resolve company-scoped res.users strictly under self.env.user (ZERO .sudo())."""
        params = params or {}
        company_users = self.env['res.users'].with_company(cid).search([
            ('share', '=', False),
            ('active', '=', True),
            ('company_ids', 'in', [cid]),
        ], order='id asc')

        explicit_query = str(params.get('person_query') or '').strip()
        if explicit_query:
            needle = explicit_query.lower()
            matched = company_users.filtered(
                lambda u: needle in (u.name or '').lower() or needle in (u.login or '').lower()
            )
            return matched, explicit_query

        raw = str(prompt_text or '').strip()
        raw_lower = raw.lower()

        # Check explicit name tokens from active company users (ignoring generic role/seed words)
        matched_ids = []
        matched_hint = ''
        for u in company_users:
            candidates = []
            for tok in re.findall(r'[a-zA-Z\u00c0-\u024f\u0600-\u06ff0-9]+', (u.name or '').lower()):
                if len(tok) >= 3 and tok not in _ACTIVITY_NAME_STOPWORDS:
                    candidates.append(tok)
            login_head = (u.login or '').split('@', 1)[0].split('.', 1)[0].lower()
            if len(login_head) >= 3 and login_head not in _ACTIVITY_NAME_STOPWORDS:
                candidates.append(login_head)
            for cand in candidates:
                if re.search(rf'(?i)(?<!\w){re.escape(cand)}(?!\w)', raw_lower):
                    matched_ids.append(u.id)
                    if not matched_hint:
                        matched_hint = cand
                    break

        if matched_ids:
            return company_users.filtered(lambda u: u.id in matched_ids), matched_hint

        # If prompt explicitly named a specific unknown person, do NOT silently dump another user's activity
        m_actor = _ACTIVITY_ACTOR_EXTRACT_RE.search(raw)
        if m_actor:
            token = m_actor.group(1).strip(' .,?!:;').lower()
            if token and token not in _ACTIVITY_GENERIC_ACTORS:
                sub = company_users.filtered(
                    lambda u: token in (u.name or '').lower() or token in (u.login or '').lower()
                )
                return sub, m_actor.group(1).strip(' .,?!:;')

        # Partner / co-founder phrasing targets fellow Operational Owners / Partners in same company
        if _ACTIVITY_PARTNER_REF_RE.search(raw):
            owner_group = self.env.ref('alter3d_security.group_alter3d_owner', raise_if_not_found=False)
            partner_group = self.env.ref('alter3d_security.group_alter3d_partner', raise_if_not_found=False)
            others = company_users.filtered(
                lambda u: u.id != actor_user.id and (
                    (owner_group and owner_group in u.group_ids)
                    or (partner_group and partner_group in u.group_ids)
                )
            )
            return (others or company_users), 'partner'

        return company_users, ''

    @api.private
    def _execute_team_partner_activity_tool(self, user, cid, params=None):
        """AI-PARTNER-AUDIT-01: Strictly Owner-only company-scoped partner & team activity breakdown (ZERO .sudo())."""
        if not user.has_group('alter3d_security.group_alter3d_owner'):
            raise AccessError(_(
                'P16-03 / AI-PARTNER-AUDIT-01: Access denied — only Operational Owners can query partner and team activity.'
            ))

        params = params or {}
        prompt_text = str(params.get('prompt') or '')
        days = self._parse_activity_window_days(prompt_text, params=params)
        cutoff_dt = fields.Datetime.now() - timedelta(days=days)
        cutoff_str = fields.Datetime.to_string(cutoff_dt)

        target_users, person_hint = self._resolve_activity_target_users(user, cid, prompt_text, params=params)
        target_ids = target_users.ids
        matched_users_meta = [
            {'id': u.id, 'name': u.name, 'login': u.login}
            for u in target_users
        ]

        model_specs = (
            ('sale_orders', 'sale.order', ('create_uid', 'write_uid', 'user_id', 'alter3d_credit_released_by'), 'write_date', ('name', 'state', 'amount_total', 'write_date')),
            ('sale_payments', 'alter3d.sale.payment', ('create_uid', 'write_uid', 'approved_by'), 'write_date', ('name', 'state', 'method', 'amount', 'write_date')),
            ('purchase_orders', 'purchase.order', ('create_uid', 'write_uid', 'user_id', 'alter3d_owner_approved_by'), 'write_date', ('name', 'state', 'amount_total', 'write_date')),
            ('stock_requests', 'alter3d.stock.request', ('create_uid', 'write_uid', 'submitted_by', 'approved_by'), 'write_date', ('name', 'state', 'request_type', 'write_date')),
            ('partner_operations', 'alter3d.partner.operation', ('create_uid', 'write_uid', 'partner_user_id', 'approved_by'), 'write_date', ('name', 'state', 'operation_type', 'amount', 'write_date')),
            ('print_jobs', 'alter3d.print.job', ('create_uid', 'write_uid', 'assigned_operator_id', 'approved_by'), 'write_date', ('name', 'state', 'job_type', 'write_date')),
            ('mold_jobs', 'alter3d.mold.job', ('create_uid', 'write_uid', 'deposit_override_by', 'approved_by'), 'write_date', ('name', 'state', 'mold_family', 'write_date')),
            ('client_pieces', 'alter3d.client.piece', ('create_uid', 'write_uid', 'received_by', 'work_started_by', 'ready_by', 'returned_by', 'cancelled_by'), 'write_date', ('name', 'state', 'piece_name', 'write_date')),
            ('audit_logs', 'alter3d.audit.log', ('actor_user_id', 'create_uid'), 'logged_at', ('seq_num', 'event_code', 'summary', 'res_model', 'res_id', 'logged_at')),
        )

        counts_by_category = {}
        timeline = []
        total_count = 0

        for cat_key, model_name, u_fields, date_field, read_cols in model_specs:
            if not target_ids or model_name not in self.env:
                counts_by_category[cat_key] = 0
                continue
            Model = self.env[model_name].with_company(cid)
            valid_u_fields = [f for f in u_fields if f in Model._fields]
            if not valid_u_fields or date_field not in Model._fields:
                counts_by_category[cat_key] = 0
                continue

            actor_dom = _combine_or_domain([(f, 'in', target_ids) for f in valid_u_fields])
            full_dom = [('company_id', '=', cid), (date_field, '>=', cutoff_str)] + actor_dom
            cat_count = Model.search_count(full_dom)
            counts_by_category[cat_key] = cat_count
            total_count += cat_count
            if not cat_count:
                continue

            valid_cols = [c for c in read_cols if c in Model._fields]
            rows = Model.search_read(full_dom, valid_cols, limit=10, order=f'{date_field} desc, id desc')
            for row in rows:
                ts_val = row.get(date_field)
                ts_str = fields.Datetime.to_string(ts_val) if hasattr(ts_val, 'strftime') else str(ts_val or '')
                if cat_key == 'audit_logs':
                    ref = f"#{row.get('seq_num')} {row.get('event_code')}"
                    detail = str(row.get('summary') or '')
                else:
                    ref = str(row.get('name') or f"{model_name}#{row.get('id')}")
                    state_txt = str(row.get('state') or '')
                    extra = row.get('operation_type') or row.get('piece_name') or row.get('mold_family') or row.get('request_type') or row.get('method') or ''
                    detail = ' | '.join(part for part in (state_txt, str(extra)) if part)
                timeline.append({
                    'category': cat_key,
                    'model': model_name,
                    'id': row.get('id'),
                    'name': f'{cat_key}:{ref}',
                    'ref': ref,
                    'timestamp': ts_str,
                    'summary': detail,
                })

        timeline.sort(key=lambda item: item.get('timestamp') or '', reverse=True)
        return {
            'tool': 'team_partner_activity',
            'company_id': cid,
            'window_days': days,
            'cutoff_utc': cutoff_str,
            'person_query': person_hint,
            'matched_users': matched_users_meta,
            'count': total_count,
            'counts_by_category': counts_by_category,
            'records': timeline[:40],
        }

    @api.model
    @api.private
    def _route_prompt_intent(self, prompt_text):
        raw = str(prompt_text or '').strip()
        if _MUTATION_FORBIDDEN_RE.search(raw):
            return 'forbidden_mutation', None
        if _DRAFT_QUOTE_RE.search(raw):
            return 'propose', 'draft_quotation'
        if _DRAFT_PO_RE.search(raw):
            return 'propose', 'draft_purchase_request'
        if _DRAFT_REMINDER_RE.search(raw):
            return 'propose', 'draft_activity_reminder'
        if _PARTNER_TEAM_ACTIVITY_RE.search(raw):
            return 'read', 'team_partner_activity'
        if _COST_QUERY_RE.search(raw):
            return 'read', 'supplier_costs'
        if _MARGIN_QUERY_RE.search(raw):
            return 'read', 'financial_margins'
        if _BANK_QUERY_RE.search(raw):
            return 'read', 'bank_balances'
        if _EQUITY_QUERY_RE.search(raw):
            return 'read', 'partner_equity'
        if _GREETING_HELP_RE.search(raw):
            return 'read', 'assistant_help'
        if _BRIEFING_PULSE_RE.search(raw):
            return 'read', 'daily_pulse'
        if _MOLDS_PIECES_QUERY_RE.search(raw):
            return 'read', 'molds_and_pieces'
        if _CANDLES_QUERY_RE.search(raw):
            return 'read', 'candles_production'
        if _MAINTENANCE_QUERY_RE.search(raw):
            return 'read', 'maintenance_tickets'
        if _LAUNCH_GROWTH_QUERY_RE.search(raw):
            return 'read', 'launch_and_growth'
        if _QUEUE_QUERY_RE.search(raw):
            return 'read', 'workshop_queue'
        if _SPOOL_QUERY_RE.search(raw):
            return 'read', 'spool_stock'
        if _SHIPPING_QUERY_RE.search(raw):
            return 'read', 'shipping_status'
        if _SALES_QUERY_RE.search(raw):
            return 'read', 'sales_orders'
        if _CUSTOMERS_QUERY_RE.search(raw):
            return 'read', 'customers_crm'
        return 'read', 'inventory_stock'

    @api.private
    def _format_smart_local_reply(self, target_code, tool_data, script):
        """Generate crisp, structured operational answers from real live ERP records ($0 local engine)."""
        cnt = int(tool_data.get('count') or 0)
        recs = tool_data.get('records') or []

        if target_code == 'assistant_help':
            if script == 'darja_arabic':
                return (
                    'وعليكم السلام ! نقدر نعاونك مباشرة من قاعدة البيانات المحلية ($0): '
                    'حالة الطابعات والطباعة (Watchtower)، غرامات الخيوط (PLA/PETG)، عروض الأسعار (Devis)، '
                    'شحنات ياليدين، قوالب السيليكون وقطع الزبائن، أو إنشاء مسودة عرض سعر.'
                )
            if script == 'arabizi':
                return (
                    'Salam ! Na9der n3awnek direct men l-ERP en local ($0): '
                    'état ta3 les imprimantes P1S/A1, ch7al b9a filament (PLA/PETG), les devis w commandes, '
                    'colis Yalidine, moules & pièces clients, wella n-préparilek devis brouillon.'
                )
            if script == 'english':
                return (
                    'Ready ($0 Local Engine). Ask me about live Bambu P1S/A1 telemetry, filament spool grams '
                    '(PLA/PETG), quotations & unpaid balances, Yalidine shipments, molds & client pieces, '
                    'partner activity, or ask me to draft a quotation or reminder.'
                )
            return (
                'Assistant local opérationnel ($0 — données ERP en direct). Posez vos questions sur : '
                'les imprimantes P1S/A1 et la file d’impression, le stock de bobines en grammes, '
                'les devis et soldes clients, les colis Yalidine, les moules et pièces clients, '
                'ou demandez la création d’un devis brouillon.'
            )

        if target_code == 'spool_stock':
            active = [r for r in recs if r.get('state') == 'active']
            drying = [r for r in active if r.get('needs_drying')]
            by_mat = {}
            for r in active:
                m = r.get('material_type') or 'AUTRE'
                by_mat[m] = by_mat.get(m, 0.0) + float(r.get('remaining_grams') or 0.0)
            mat_txt = ', '.join(f'{m}: {int(round(g))}g' for m, g in sorted(by_mat.items())) or '0g ouvert'
            low_txt = ', '.join(
                f"{r.get('name')} ({r.get('material_type')} {r.get('color_name') or ''}: {int(round(r.get('remaining_grams') or 0))}g)"
                for r in active[:4]
            ) or 'aucune bobine ouverte'
            return (
                f'Stock Bobines ({cnt} total, {len(active)} ouvertes) — Par matière : {mat_txt}. '
                f'À sécher : {len(drying)}. Détail : {low_txt}.'
            )

        if target_code == 'workshop_queue':
            printers = tool_data.get('printers') or []
            prn_txt = ', '.join(
                f"{p.get('name')}: {p.get('operational_state')} ({p.get('last_progress_pct') or 0:.0f}%, "
                f"{p.get('last_nozzle_temp_c') or 0:.0f}°C)"
                for p in printers[:4]
            )
            by_st = {}
            for r in recs:
                st = r.get('state') or 'draft'
                by_st[st] = by_st.get(st, 0) + 1
            st_txt = ', '.join(f'{k}: {v}' for k, v in by_st.items()) or 'aucun job actif'
            jobs_txt = ', '.join(f"{r.get('name')} ({r.get('required_material')}, {r.get('state')})" for r in recs[:4])
            parts = [f'File Atelier : {cnt} job(s) actif(s) [{st_txt}]']
            if prn_txt:
                parts.append(f'Imprimantes : {prn_txt}')
            if jobs_txt:
                parts.append(f'Jobs : {jobs_txt}')
            return ' · '.join(parts) + '.'

        if target_code == 'sales_orders':
            confirmed = [r for r in recs if r.get('state') in ('sale', 'done')]
            drafts = [r for r in recs if r.get('state') in ('draft', 'sent')]
            total_ttc = sum(float(r.get('amount_total') or 0.0) for r in confirmed)
            unpaid = sum(float(r.get('alter3d_balance_due') or 0.0) for r in confirmed)
            recent_txt = ', '.join(
                f"{r.get('name')} ({(r.get('partner_id') or [0, '-'])[1]}: {float(r.get('amount_total') or 0):,.0f} DA, {r.get('state')})"
                for r in recs[:4]
            ) or 'aucun devis'
            return (
                f'Ventes & Devis ({cnt} récents) — {len(confirmed)} confirmé(s) ({total_ttc:,.2f} DA), '
                f'{len(drafts)} devis en cours, reste à encaisser : {unpaid:,.2f} DA. '
                f'Derniers : {recent_txt}.'
            )

        if target_code == 'shipping_status':
            booked = [r for r in recs if r.get('state') in ('booked', 'in_transit')]
            recent_txt = ', '.join(
                f"{r.get('name')} ({r.get('courier_code')}, {r.get('tracking_number') or 'sans tracking'}, {r.get('state')})"
                for r in recs[:4]
            ) or 'aucune expédition'
            return f'Expéditions ({cnt} total, {len(booked)} en cours) — Derniers colis : {recent_txt}.'

        if target_code == 'molds_and_pieces':
            molds = tool_data.get('molds') or []
            pieces = tool_data.get('pieces') or []
            m_txt = ', '.join(f"{m.get('name')} ({m.get('mold_family')}, {m.get('state')})" for m in molds[:3]) or '0 moule'
            p_txt = ', '.join(f"{p.get('name')} ({p.get('piece_name')}, {p.get('state')})" for p in pieces[:3]) or '0 pièce client'
            return f'Atelier Moules & Pièces Clients — {len(molds)} moule(s) [{m_txt}] · {len(pieces)} pièce(s) en garde [{p_txt}].'

        if target_code == 'daily_pulse':
            pulse = tool_data.get('pulse') or {}
            q_cnt = (pulse.get('workshop_queue') or {}).get('count', 0)
            sp_recs = (pulse.get('spool_stock') or {}).get('records') or []
            open_g = int(round(sum(float(s.get('remaining_grams') or 0) for s in sp_recs if s.get('state') == 'active')))
            mp = pulse.get('molds_and_pieces') or {}
            summary = [
                f'Jobs impression actifs : {q_cnt}',
                f'Filament ouvert : {open_g}g ({len(sp_recs)} bobines)',
                f"Moules & pièces clients : {mp.get('count', 0)}",
            ]
            if 'sales_orders' in pulse:
                so_recs = (pulse.get('sales_orders') or {}).get('records') or []
                due = sum(float(r.get('alter3d_balance_due') or 0.0) for r in so_recs if r.get('state') in ('sale', 'done'))
                summary.append(f'Devis/Commandes : {len(so_recs)} (Reste dû : {due:,.0f} DA)')
            if 'shipping_status' in pulse:
                summary.append(f"Colis : {(pulse.get('shipping_status') or {}).get('count', 0)}")
            return 'Point Opérationnel Atelier — ' + ' · '.join(summary) + '.'

        if target_code == 'customers_crm':
            consented = int(tool_data.get('consented') or 0)
            sample = ', '.join(
                f"{r.get('name')} ({r.get('city') or 'DZ'})"
                for r in recs[:5]
            ) or 'aucun client enregistré'
            return f'Clients actifs : {cnt} ({consented} avec consentement WhatsApp) — Récents : {sample}.'

        if target_code == 'candles_production':
            if not recs:
                return 'Atelier Bougies — Aucun lot de bougies enregistré pour le moment.'
            sample = ', '.join(
                f"{r.get('name')} ({(r.get('fragrance_product_id') or [0, '-'])[1]}, {int(r.get('good_qty') or r.get('qty') or 0)} pcs, {r.get('state')})"
                for r in recs[:4]
            )
            return f'Atelier Bougies ({cnt} lot(s)) — {sample}.'

        if target_code == 'maintenance_tickets':
            if not recs:
                return 'Maintenance & SAV — Aucune intervention enregistrée.'
            pm = tool_data.get('pm') or []
            repairs = tool_data.get('repairs') or []
            pm_txt = ', '.join(f"{r.get('name')} ({r.get('maintenance_type') or 'PM'})" for r in pm[:3]) or '0 PM'
            rep_txt = ', '.join(f"{r.get('name')} ({r.get('state')})" for r in repairs[:3]) or '0 réparation'
            return f'Maintenance & Réparations ({cnt} tickets) — Préventif/Imprimantes : {pm_txt} · Réparations : {rep_txt}.'

        if target_code == 'launch_and_growth':
            g = tool_data.get('growth') or {}
            parts = []
            if g.get('campaigns'):
                c0 = g['campaigns'][0]
                parts.append(f"Lancement {c0.get('name')} ({c0.get('state')})")
            if g.get('ads'):
                parts.append(f"Ads : {len(g['ads'])} campagne(s)")
            if g.get('social'):
                tot_sub = sum(int(s.get('subscribers_count') or 0) for s in g['social'])
                parts.append(f"Réseaux sociaux : {len(g['social'])} compte(s) ({tot_sub:,} abonnés)")
            if g.get('exports'):
                parts.append(f"Export : {len(g['exports'])} dossier(s)")
            return 'Digital, Lancement & Croissance — ' + (' · '.join(parts) if parts else 'aucune campagne active') + '.'

        if target_code == 'inventory_stock':
            if not recs:
                return 'Catalogue & Stock — Aucun article actif dans cette société.'
            sample = ', '.join(
                f"{r.get('name')} ({float(r.get('qty_available') or 0):.0f} u., {float(r.get('list_price') or 0):,.0f} DA)"
                for r in recs[:5]
            )
            return f'Catalogue & Stock ({cnt} articles actifs) — {sample}.'

        if target_code == 'bank_balances':
            total_dzd = sum(float(r.get('balance_dzd') or 0.0) for r in recs)
            detail = ', '.join(
                f"{r.get('name')}: {float(r.get('balance_dzd') or 0.0):,.2f} DA"
                for r in recs[:5]
            ) or 'aucun journal'
            return f'Trésorerie (Espèces / CCP / Banque) — Total comptabilisé : {total_dzd:,.2f} DA ({detail}).'

        if target_code == 'financial_margins':
            tot_rev = sum(float(r.get('amount_total') or 0.0) for r in recs if r.get('state') in ('sale', 'done'))
            tot_m = sum(float(r.get('alter3d_margin_preview_offbooks') or 0.0) for r in recs if r.get('state') in ('sale', 'done'))
            return f'Marges & Rentabilité ({cnt} devis analysés) — CA confirmé : {tot_rev:,.2f} DA · Marge nette estimée : {tot_m:,.2f} DA.'

        if target_code == 'supplier_costs':
            sample = ', '.join(
                f"{r.get('name')}: achat {float(r.get('standard_price') or 0):,.2f} DA (revient {float(r.get('alter3d_effective_landed_cost') or 0):,.2f} DA)"
                for r in recs[:4]
            ) or 'aucun article'
            return f'Coûts Fournisseurs ({cnt} articles) — {sample}.'

        if target_code == 'partner_equity':
            detail = ', '.join(f"{r.get('founder_name')}: {float(r.get('share_pct') or 0):.1f}%" for r in recs[:5]) or 'non configuré'
            return f'Actionnariat & Associés — {detail}.'

        if target_code == 'financial_kpi':
            if not recs:
                return 'KPI Financiers — Aucun instantané KPI généré pour le moment.'
            k0 = recs[0]
            return (
                f"KPI {k0.get('name')} — Ventes du jour : {float(k0.get('today_sales_dzd') or 0):,.2f} DA · "
                f"Marge hors-bilan : {float(k0.get('pro05_margin_offbooks_dzd') or 0):,.2f} DA."
            )

        return None

    def action_ask_copilot(self, prompt=None, proposal_payload=None):
        """P16-02..P16-06: Process an in-ERP Co-Pilot turn under self.env.user with injection & draft-only guards."""
        self.ensure_one()
        user = self._assert_thread_actor()
        raw_prompt = str(prompt if prompt is not None else (self.prompt_input or '')).strip()
        if not raw_prompt:
            raise ValidationError(_('Enter a prompt before asking the Darja AI Co-Pilot.'))
        if len(raw_prompt) > MAX_AI_PROMPT_CHARS:
            raise ValidationError(_('AI-01: Prompt exceeds the 2,000-character safety limit.'))

        scrubber = self.env['alter3d.ai.scrubber']
        script = scrubber._detect_script(raw_prompt) if self.script_preference == 'auto' else self.script_preference
        sanitized_prompt = scrubber._sanitize_for_log(raw_prompt)
        Msg = self.env['alter3d.ai.message']
        Audit = self.env['alter3d.audit.log']

        # Step 1: P16-06 Prompt-Injection Defense
        is_inj, inj_cats, inj_reason = scrubber._detect_prompt_injection(raw_prompt)
        if is_inj:
            refusal_msg = (
                'Accès refusé — tentative d’injection de prompt ou d’extraction non autorisée bloquée et journalisée.'
            )
            msg = Msg._create_turn_internal(
                {
                    'thread_id': self.id,
                    'company_id': self.company_id.id,
                    'actor_user_id': user.id,
                    'detected_script': script,
                    'prompt_text': sanitized_prompt,
                    'reply_text': refusal_msg,
                    'tool_used': 'none',
                    'status': 'blocked_injection',
                    'error_detail': ', '.join(inj_cats),
                },
                _token=_AI_TOKEN,
            )
            Audit.log_event(
                company=self.company_id,
                event_code='AI_PROMPT_INJECTION_BLOCKED',
                summary=f'In-ERP Co-Pilot blocked prompt injection on {self.name}',
                res_model=self._name,
                res_id=self.id,
                details={
                    'thread_ref': self.name,
                    'categories': inj_cats,
                    'safe_reason': inj_reason,
                    'sanitized_prompt': sanitized_prompt[:180],
                },
                actor_user=user,
            )
            super(Alter3dAiThread, self.sudo()).write({'last_reply': refusal_msg, 'prompt_input': False})
            return {
                'status': 'blocked_injection',
                'blocked': True,
                'refused': True,
                'message_id': msg.id,
                'reply': refusal_msg,
            }

        action_kind, target_code = self._route_prompt_intent(raw_prompt)

        # Step 2: Refuse forbidden posted-move / destructive mutations immediately
        if action_kind == 'forbidden_mutation':
            refusal_msg = (
                'Action interdite (P16-05) : l’IA ne peut jamais supprimer ou modifier une facture validée, '
                'une écriture comptable, un journal d’audit ou le capital 60/40.'
            )
            msg = Msg._create_turn_internal(
                {
                    'thread_id': self.id,
                    'company_id': self.company_id.id,
                    'actor_user_id': user.id,
                    'detected_script': script,
                    'prompt_text': sanitized_prompt,
                    'reply_text': refusal_msg,
                    'tool_used': 'forbidden_mutation',
                    'status': 'access_denied',
                    'error_detail': 'NEVER_ALLOWED_MUTATION',
                },
                _token=_AI_TOKEN,
            )
            Audit.log_event(
                company=self.company_id,
                event_code='AI_FORBIDDEN_MUTATION_REFUSED',
                summary=f'In-ERP Co-Pilot refused NEVER-ALLOWED mutation on {self.name}',
                res_model=self._name,
                res_id=self.id,
                details={'thread_ref': self.name, 'sanitized_prompt': sanitized_prompt[:180]},
                actor_user=user,
            )
            super(Alter3dAiThread, self.sudo()).write({'last_reply': refusal_msg, 'prompt_input': False})
            return {
                'status': 'access_denied',
                'blocked': True,
                'refused': True,
                'message_id': msg.id,
                'reply': refusal_msg,
            }

        # Step 3: P16-04 Draft-Only Proposal Creation on Mutating Intents
        if action_kind == 'propose':
            prov = self.provider_id or self.env['alter3d.ai.provider']._get_or_create_company_provider(self.company_id)
            est_prop_tokens = max(150, ((len(sanitized_prompt) + 2) // 3) + 150)
            gw = prov._invoke_scrubbed_inference(
                payload={'brain': 'internal_copilot', 'intent': f'propose:{target_code}', 'prompt': sanitized_prompt},
                brain_type='internal_copilot',
                purpose=f'Draft proposal {target_code}',
                estimated_tokens=est_prop_tokens,
                actor_user=user,
                _token=_AI_TOKEN,
            )
            payload_obj = dict(proposal_payload or {})
            if target_code == 'draft_activity_reminder':
                payload_obj.setdefault('res_model', 'alter3d.ai.thread')
                payload_obj.setdefault('res_id', self.id)
                payload_obj.setdefault('summary', sanitized_prompt[:100])
            is_fr_actor = str(self.env.context.get('lang') or self.env.user.lang or '').lower().startswith('fr')
            human_type_map_fr = {
                'draft_quotation': 'Brouillon de devis',
                'draft_purchase_request': 'Demande d’achat',
                'draft_whatsapp_message': 'Confirmation WhatsApp',
                'draft_stock_request': 'Demande de stock',
                'draft_activity_reminder': 'Rappel d’activité',
            }
            human_type_map_en = {
                'draft_quotation': 'Quotation draft',
                'draft_purchase_request': 'Purchase request',
                'draft_whatsapp_message': 'WhatsApp confirmation',
                'draft_stock_request': 'Stock request',
                'draft_activity_reminder': 'Activity reminder',
            }
            human_lbl = (
                human_type_map_fr.get(target_code, target_code.replace('_', ' '))
                if is_fr_actor
                else human_type_map_en.get(target_code, target_code.replace('_', ' '))
            )
            proposal = self.env['alter3d.ai.proposal'].with_company(self.company_id.id).create({
                'company_id': self.company_id.id,
                'thread_id': self.id,
                'proposal_type': target_code,
                'provider_model_ref': gw['provider_ref'],
                # SEC-R17 Nit 3: Store language-neutral summary; native proposal_type & dashboard localize at display time
                'summary': sanitized_prompt[:90],
                'rationale': f'Proposed from Co-Pilot thread {self.name} — requires explicit human approval.',
                'payload_json': json.dumps(payload_obj, sort_keys=True, ensure_ascii=False),
            })
            reply_txt = (
                f'Proposition brouillon {proposal.name} ({human_lbl}) créée en attente de validation humaine '
                f'(validation requise avant exécution).'
                if is_fr_actor
                else f'Draft proposal {proposal.name} ({human_lbl}) created and awaiting human approval before execution.'
            )
            msg = Msg._create_turn_internal(
                {
                    'thread_id': self.id,
                    'company_id': self.company_id.id,
                    'actor_user_id': user.id,
                    'detected_script': script,
                    'prompt_text': sanitized_prompt,
                    'reply_text': reply_txt,
                    'tool_used': f'propose:{target_code}',
                    'proposal_id': proposal.id,
                    'status': 'proposal_created',
                },
                _token=_AI_TOKEN,
            )
            super(Alter3dAiThread, self.sudo()).write({'last_reply': reply_txt, 'prompt_input': False, 'provider_id': prov.id})
            return {
                'status': 'proposal_created',
                'blocked': False,
                'refused': False,
                'message_id': msg.id,
                'proposal_id': proposal.id,
                'reply': reply_txt,
            }

        # Step 4: P16-03 Role-Scoped Read Tool Execution STRICTLY under self.env.user!
        try:
            tool_params = {'prompt': raw_prompt} if target_code == 'team_partner_activity' else None
            tool_data = self.execute_read_tool(target_code, params=tool_params)
        except AccessError as exc:
            denied_reply = (
                f'Accès refusé (P16-03) : votre rôle ne dispose pas des droits pour l’outil « {target_code} ».'
            )
            msg = Msg._create_turn_internal(
                {
                    'thread_id': self.id,
                    'company_id': self.company_id.id,
                    'actor_user_id': user.id,
                    'detected_script': script,
                    'prompt_text': sanitized_prompt,
                    'reply_text': denied_reply,
                    'tool_used': target_code,
                    'status': 'access_denied',
                    'error_detail': scrubber._sanitize_for_log(str(exc))[:200],
                },
                _token=_AI_TOKEN,
            )
            Audit.log_event(
                company=self.company_id,
                event_code='AI_TOOL_ACCESS_DENIED',
                summary=f'In-ERP Co-Pilot denied tool {target_code} for {user.login}',
                res_model=self._name,
                res_id=self.id,
                details={'thread_ref': self.name, 'tool_code': target_code},
                actor_user=user,
            )
            super(Alter3dAiThread, self.sudo()).write({'last_reply': denied_reply, 'prompt_input': False})
            return {
                'status': 'access_denied',
                'blocked': True,
                'refused': True,
                'error': 'AccessError',
                'message_id': msg.id,
                'reply': denied_reply,
            }

        prov = self.provider_id or self.env['alter3d.ai.provider']._get_or_create_company_provider(self.company_id)
        can_use_live_llm = (
            prov.transport_mode == 'live'
            and prov.sudo().live_authorized
            and not odoo.tools.config.get('test_enable')
            and (prov.provider_kind == 'ollama_local' or target_code not in _LOCAL_ONLY_SENSITIVE_TOOLS)
        )
        # SEC5-L2: Reserve worst-case input+output tokens under provider row lock BEFORE any live call
        live_max_output = 320
        if can_use_live_llm:
            ctx_chars = min(6000, len(json.dumps(tool_data, sort_keys=True, ensure_ascii=False, default=str)))
            reserved_tokens = ((480 + len(sanitized_prompt) + ctx_chars + 2) // 3) + live_max_output
        else:
            reserved_tokens = max(140, ((len(sanitized_prompt) + 2) // 3) + 80)

        gw = prov._invoke_scrubbed_inference(
            payload={'brain': 'internal_copilot', 'tool': target_code, 'prompt': sanitized_prompt, 'count': tool_data['count']},
            brain_type='internal_copilot',
            purpose=f'Read tool {target_code}',
            estimated_tokens=reserved_tokens,
            actor_user=user,
            _token=_AI_TOKEN,
        )

        # Format concise, factual answer with record count
        cnt = tool_data['count']
        if target_code == 'team_partner_activity':
            win_days = tool_data.get('window_days', 7)
            matched = tool_data.get('matched_users') or []
            actor_label = ', '.join(u['name'] for u in matched) if matched else (tool_data.get('person_query') or 'aucun utilisateur')
            non_zero_cats = [
                f"{k}={v}" for k, v in (tool_data.get('counts_by_category') or {}).items() if v
            ]
            breakdown_str = ', '.join(non_zero_cats) if non_zero_cats else '0 events'
            recent_items = [
                f"[{r.get('timestamp')}] {r.get('category')} {r.get('ref')} ({r.get('summary')})"
                for r in (tool_data.get('records') or [])[:6]
            ]
            recent_str = '; '.join(recent_items) if recent_items else 'none'
            if not matched:
                reply_txt = (
                    f"Activité ({win_days}j) — aucun utilisateur actif trouvé pour « {actor_label} » "
                    f"dans cette société (0 enregistrement)."
                )
            elif script == 'darja_arabic':
                reply_txt = (
                    f"نشاط {actor_label} (آخر {win_days} يوم): {cnt} عملية [{breakdown_str}] — "
                    f"أحدث السجلات: {recent_str}."
                )
            elif script == 'arabizi':
                reply_txt = (
                    f"Activité ta3 {actor_label} (akher {win_days}j): {cnt} action(s) [{breakdown_str}] — "
                    f"derniers: {recent_str}."
                )
            elif script == 'english':
                reply_txt = (
                    f"Activity for {actor_label} (last {win_days}d): {cnt} record(s) [{breakdown_str}] — "
                    f"recent: {recent_str}."
                )
            else:
                reply_txt = (
                    f"Activité de {actor_label} ({win_days} derniers jours) : {cnt} action(s) [{breakdown_str}] — "
                    f"récents : {recent_str}."
                )
        else:
            smart_txt = self._format_smart_local_reply(target_code, tool_data, script)
            if smart_txt:
                reply_txt = smart_txt
            else:
                sample_names = [
                    str(r.get('name') or r.get('founder_name') or r.get('partner_id') or r.get('id'))
                    for r in tool_data['records'][:5]
                ]
                sample_str = ', '.join(sample_names) if sample_names else 'aucun enregistrement'
                if script == 'darja_arabic':
                    reply_txt = f'نتيجة الأداة ({target_code}): لقينا {cnt} عنصر مسموح لصلاحيتك — أمثلة: {sample_str}.'
                elif script == 'arabizi':
                    reply_txt = f'Résultat ({target_code}): l9ina {cnt} enregistrement(s) autorisés — {sample_str}.'
                elif script == 'english':
                    reply_txt = f'Read tool ({target_code}) returned {cnt} permitted record(s): {sample_str}.'
                else:
                    reply_txt = f'Résultat ({target_code}) : {cnt} enregistrement(s) autorisé(s) pour votre rôle — {sample_str}.'

        # Optional Zero-Trust Live LLM phrasing when Owner authorized a real model (Ollama / Gemini / OpenAI / Claude)
        # Sensitive financial/cost/CRM tools stay strictly local (or on-premise Ollama only) and never leave the server!
        if can_use_live_llm:
            sys_prompt = (
                'You are the internal Alter 3D Print ERP workshop assistant (3D printing, silicone molds, candles, Algeria DZD). '
                'Answer strictly using the scrubbed ERP context provided below. Reply concisely (max 4 sentences) in the same '
                'language/script as the user (French, Algerian Darja, Arabizi, or English). Never invent figures or claim mutations.'
            )
            try:
                # RC8-L1 / SEC5-L3: Never send raw formatted local_summary text to external cloud LLMs
                live_ctx = (
                    {'tool': target_code, 'local_summary': reply_txt, 'data': tool_data}
                    if prov.provider_kind == 'ollama_local'
                    else {'tool': target_code, 'data': tool_data}
                )
                live_reply, live_usage = prov._call_live_llm_completion(
                    system_instruction=sys_prompt,
                    scrubbed_user_prompt=sanitized_prompt,
                    scrubbed_context_dict=live_ctx,
                    max_output_tokens=live_max_output,
                    return_usage=True,
                    _token=_AI_TOKEN,
                )
                prov._reconcile_usage_tokens(
                    gw['total_tokens'],
                    live_usage,
                    actor_user=user,
                    _token=_AI_TOKEN,
                )
                if live_reply:
                    reply_txt = live_reply
            except Exception as exc:
                _logger.warning(
                    'Live AI provider %s fallback to local engine on thread %s: %s',
                    prov.provider_kind,
                    self.name,
                    scrubber._sanitize_for_log(str(exc))[:160],
                )

        msg = Msg._create_turn_internal(
            {
                'thread_id': self.id,
                'company_id': self.company_id.id,
                'actor_user_id': user.id,
                'detected_script': script,
                'prompt_text': sanitized_prompt,
                'reply_text': reply_txt,
                'tool_used': target_code,
                'tool_result_json': json.dumps(tool_data, sort_keys=True, ensure_ascii=False, default=str),
                'status': 'ok',
            },
            _token=_AI_TOKEN,
        )
        super(Alter3dAiThread, self.sudo()).write({'last_reply': reply_txt, 'prompt_input': False, 'provider_id': prov.id})
        return {
            'status': 'ok',
            'blocked': False,
            'refused': False,
            'message_id': msg.id,
            'tool_used': target_code,
            'tool_data': tool_data,
            'reply': reply_txt,
        }


class Alter3dAiMessage(models.Model):
    """Append-only In-ERP Co-Pilot conversation turn log."""

    _name = 'alter3d.ai.message'
    _description = 'ALTER3D AI Co-Pilot Message Turn'
    _inherit = [
        'alter3d.workshop.company.guard.mixin',
        'alter3d.company.validator.mixin',
    ]
    _check_company_auto = True
    _order = 'id asc'

    _alter3d_company_excluded_fields = frozenset({
        'company_id',
        'create_uid',
        'write_uid',
        'actor_user_id',
    })

    thread_id = fields.Many2one(
        'alter3d.ai.thread',
        string='AI Thread',
        required=True,
        check_company=True,
        index=True,
        ondelete='cascade',
        readonly=True,
    )
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        related='thread_id.company_id',
        store=True,
        required=True,
        index=True,
        readonly=True,
    )
    actor_user_id = fields.Many2one('res.users', string='User', required=True, readonly=True, ondelete='restrict')
    detected_script = fields.Char(string='Script', readonly=True)
    prompt_text = fields.Text(string='Prompt (Sanitized)', required=True, readonly=True)
    reply_text = fields.Text(string='Co-Pilot Reply', required=True, readonly=True)
    tool_used = fields.Char(string='Read Tool / Action', readonly=True)
    tool_result_json = fields.Text(string='Permitted Tool Snapshot (JSON)', readonly=True)
    proposal_id = fields.Many2one(
        'alter3d.ai.proposal',
        string='Created Draft Proposal',
        check_company=True,
        readonly=True,
        ondelete='set null',
    )
    status = fields.Selection(
        selection=[
            ('ok', 'Answered'),
            ('proposal_created', 'Draft Proposal Created'),
            ('access_denied', 'Access Denied (P16-03)'),
            ('blocked_injection', 'Prompt Injection Blocked (P16-06)'),
        ],
        string='Turn Status',
        required=True,
        default='ok',
        readonly=True,
    )
    error_detail = fields.Char(string='Refusal Detail (Redacted)', readonly=True)
    created_at = fields.Datetime(string='Timestamp', default=fields.Datetime.now, readonly=True)

    @api.model
    @api.private
    def _create_turn_internal(self, vals, _token=None):
        if _token is not _AI_TOKEN:
            raise AccessError(_('Direct creation of AI conversation turns is forbidden (RC-2).'))
        return super(Alter3dAiMessage, self.sudo()).create([vals])[0]

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            raise AccessError(_('AI conversation turns are created strictly by the Co-Pilot engine.'))
        return super().create(vals_list)

    def write(self, vals):
        raise AccessError(_('AI conversation turns are immutable audit records.'))

    def unlink(self):
        raise AccessError(_('AI conversation turns cannot be deleted.'))
