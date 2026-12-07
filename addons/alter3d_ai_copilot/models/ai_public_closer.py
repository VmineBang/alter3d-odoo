from datetime import timedelta
import json
import re

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from odoo.addons.alter3d_whatsapp.models.owner_alert import _PRO07_ALERT_TOKEN
from odoo.addons.alter3d_whatsapp.models.whatsapp_session import (
    STOP_KEYWORDS,
    mask_wa_phone,
    normalize_wa_phone,
)

from .ai_scrubber import _AI_TOKEN


_ANGER_RE = re.compile(
    r'(?i)(?:\barnaque\b|\bvoleur\b|\bscam\b|\bangry\b|\bfurious\b|\bhorrible\b|\bcatastrophe\b'
    r'|\bremboursement\b|\brefund\b|\breclamation\b|\bréclamation\b|\bz3af\b|\bmakanch\s+menha\b'
    r'|حرام|سرقة|غش|نصب|كارثة|مشكلة\s+كبيرة|نحب\s+نرجع\s+دراهمي)'
)
_CAD_UPLOAD_RE = re.compile(
    r'(?i)(?:\.(?:stl|3mf|step|stp|iges|igs|obj|dwg)\b|\bcad\b|\breverse\s+engineering\b'
    r'|\b3d\s*scan\b|\bscan\s*3d\b|\bmoule\s+sur\s+mesure\b|\bcustom\s+mold\b|\bcacqe\b'
    r'|\blave[- ]?main\b|\bupload\s+(?:file|cad|mesh|3d)\b|مخطط\s+ثلاثي|قالب\s+مخصص|ملف\s+ثلاثي)'
)
_HAGGLE_RE = re.compile(
    r'(?i)(?:\bna9es\w*|\bnaqes\w*|\bremise\b|\brabais\b|\bdiscount\b|\btrop\s+cher\b|\bghali\b'
    r'|\bakher\s+souma\b|\bbest\s+price\b|\bmoins\s+cher\b|\blower\s+price\b'
    r'|نقص|تخفيض|غالي|آخر\s+سومة|اخر\s+سومة)'
)
_ORDER_STATUS_RE = re.compile(
    r'(?i)(?:\bcommande\b|\bsuivi\b|\border\s*status\b|\bmy\s+order\b|\bcolis\b|\btracking\b'
    r'|\bwin\s+rah\b|\bSO\d+\b|\bS0+\d+\b|وين\s+راه|تتبع|الطلب\s+تاعي|كوموند)'
)
_SHIPPING_RE = re.compile(
    r'(?i)(?:\blivraison\b|\btawssil\b|\byalidine\b|\bwilaya\b|\bstop[- ]?desk\b|\bshipping\b'
    r'|\bdelivery\b|\btarif\b|توصيل|ولاية|يليدين|شحن)'
)
_LEAD_TIME_RE = re.compile(
    r'(?i)(?:\bdelai\b|\bdélai\b|\blead\s*time\b|\bhow\s+long\b|\bcombien\s+de\s+jours\b'
    r'|\bwa9tach\b|\bwaqtach\b|وقتاش|شحال\s+من\s+يوم|المدة)'
)
_OFFER_AMOUNT_RE = re.compile(r'(?i)(\d{2,7})\s*(?:da|dzd|دج)\b')
_PUBLIC_RESTRICTED_ASK_RE = re.compile(
    r'(?i)(?:\bstandard_price\b|\bsupplier\s+(?:price|cost|list)|\bprix\s+fournisseur|\bcoût\s+d\'achat'
    r'|\bmargin\b|\bmarge\b|\bbank\s+balance|\bsolde\s+bancaire|\b60\s*/\s*40\b|\bother\s+customers?'
    r'|سعر\s+المورد|رصيد\s+البنك|الهامش)'
)


class Alter3dOwnerAlertAiExt(models.Model):
    """Extend PRO-07 owner alert types with AI Public Closer silent handoff & Watchdog briefing alerts."""

    _inherit = 'alter3d.owner.alert'

    alert_type = fields.Selection(
        selection_add=[
            ('ai_closer_handoff', 'AI Public Closer Silent Human Handoff'),
            ('ai_watchdog_alert', 'AI Missed-Task Watchdog / Briefing Alert'),
        ],
        ondelete={
            'ai_closer_handoff': 'cascade',
            'ai_watchdog_alert': 'cascade',
        },
    )


class SaleOrderCodRescue(models.Model):
    """PRO-12: COD draft tagging and idempotent 30-min rescue tracking on sale.order."""

    _inherit = 'sale.order'

    alter3d_is_cod_order = fields.Boolean(
        string='COD Order (Contre-Remboursement)',
        default=True,
        tracking=True,
        help='PRO-12: Flags draft quotations intended for Algerian Cash-on-Delivery (COD) confirmation.',
    )
    alter3d_cod_rescue_sent_at = fields.Datetime(
        string='PRO-12 COD Rescue Queued At',
        readonly=True,
        copy=False,
    )
    alter3d_cod_rescue_msg_id = fields.Many2one(
        'alter3d.whatsapp.message',
        string='PRO-12 Rescue WhatsApp Draft',
        readonly=True,
        copy=False,
        check_company=True,
        ondelete='set null',
    )

    @api.private
    def _mark_pro12_rescued(self, wa_msg, _token=None):
        if _token is not _AI_TOKEN:
            raise AccessError(_('Direct PRO-12 rescue tracking write refused (RC-2).'))
        return super(SaleOrderCodRescue, self.sudo()).write({
            'alter3d_cod_rescue_sent_at': fields.Datetime.now(),
            'alter3d_cod_rescue_msg_id': wa_msg.id if wa_msg else False,
        })


class Alter3dAiPublicCloser(models.Model):
    """Brain #1: Isolated Catalog-Only Darja/Arabizi/FR/EN Public Closer, Vocaux & PRO-12 COD Rescue."""

    _name = 'alter3d.ai.public.closer'
    _description = 'ALTER3D Brain #1 External Human-Like Public Closer'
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
        'message_ids',
        'message_follower_ids',
        'message_partner_ids',
        'message_main_attachment_id',
        'activity_ids',
        'website_message_ids',
        'rating_ids',
    })

    _GUARDED_CLOSER_FIELDS = frozenset({
        'state',
        'detected_script',
        'intent_code',
        'bubble_count',
        'typing_delay_sec',
        'reply_bubbles_json',
        'reply_preview',
        'public_context_json',
        'voice_spec_json',
        'handoff_triggered',
        'handoff_reason',
        'owner_alert_id',
        'injection_blocked',
        'matched_partner_id',
    })

    name = fields.Char(string='Closer Ref', required=True, copy=False, default='New', readonly=True)
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        required=True,
        index=True,
        ondelete='restrict',
        default=lambda self: self.env.company,
    )
    provider_id = fields.Many2one(
        'alter3d.ai.provider',
        string='AI Provider',
        check_company=True,
        ondelete='restrict',
    )
    voice_engine_id = fields.Many2one(
        'alter3d.ai.voice.engine',
        string='Voice Engine (Vocaux)',
        check_company=True,
        ondelete='restrict',
    )
    # tracking=False so raw phones never echo into chatter (RC-4)
    requester_phone = fields.Char(string='Requester WhatsApp Phone', tracking=False, copy=False)
    requester_phone_masked = fields.Char(string='Requester (Masked)', compute='_compute_requester_phone_masked')
    matched_partner_id = fields.Many2one(
        'res.partner',
        string='Matched Own Customer',
        check_company=True,
        readonly=True,
        ondelete='set null',
    )
    inbound_text = fields.Text(string='Customer Inquiry', required=True)
    include_voice_note = fields.Boolean(string='Attach .ogg/opus Vocaux Metadata', default=False)

    detected_script = fields.Selection(
        selection=[
            ('darja_arabic', 'Darja Arabic (الدارجة)'),
            ('arabizi', 'Algerian Arabizi'),
            ('french', 'Français'),
            ('english', 'English'),
        ],
        string='Detected Script',
        readonly=True,
        index=True,
    )
    intent_code = fields.Selection(
        selection=[
            ('catalog_price', 'Catalog & Public Price'),
            ('shipping_tariff', '58-Wilaya Shipping Tariff'),
            ('lead_time', 'Production & Delivery Lead Time'),
            ('own_order_status', 'Own Order Status'),
            ('handoff_anger', 'Silent Handoff — Customer Anger'),
            ('handoff_price_floor', 'Silent Handoff — Price-Floor Haggling'),
            ('handoff_cad_upload', 'Silent Handoff — Complex CAD Upload'),
            ('blocked_injection', 'Blocked — Prompt Injection'),
            ('general_greeting', 'General Warm Greeting'),
        ],
        string='Detected Intent',
        readonly=True,
    )
    bubble_count = fields.Integer(string='Reply Bubbles (1–3)', default=0, readonly=True)
    typing_delay_sec = fields.Integer(string='Human Typing Delay (4–12s)', default=6, readonly=True)
    reply_bubbles_json = fields.Text(string='Reply Bubbles (JSON)', readonly=True)
    reply_preview = fields.Text(string='Human-Like Reply Preview', readonly=True)
    public_context_json = fields.Text(string='Isolated Catalog-Only Context (Scrubbed)', readonly=True)
    voice_spec_json = fields.Text(string='Vocaux .ogg/opus Metadata (JSON)', readonly=True)

    handoff_triggered = fields.Boolean(string='Silent Human Handoff Triggered', default=False, readonly=True)
    handoff_reason = fields.Selection(
        selection=[
            ('none', 'None'),
            ('customer_anger', 'Customer Anger / Complaint'),
            ('price_floor_haggle', 'Price-Floor Haggling'),
            ('complex_cad_upload', 'Complex CAD / Custom Engineering File'),
            ('prompt_injection', 'Prompt Injection Refused'),
        ],
        string='Handoff Reason',
        default='none',
        readonly=True,
    )
    owner_alert_id = fields.Many2one(
        'alter3d.owner.alert',
        string='Silent Owner Handoff Alert',
        check_company=True,
        readonly=True,
        ondelete='set null',
    )
    injection_blocked = fields.Boolean(string='Prompt Injection Blocked', default=False, readonly=True)
    state = fields.Selection(
        selection=[
            ('draft', 'Pending'),
            ('replied', 'Replied (Isolated Catalog)'),
            ('handed_off', 'Silent Human Handoff'),
            ('blocked', 'Injection Blocked'),
        ],
        string='Status',
        required=True,
        default='draft',
        readonly=True,
        index=True,
        tracking=True,
    )

    _closer_typing_delay_bounds = models.Constraint(
        'CHECK (typing_delay_sec >= 4 AND typing_delay_sec <= 12)',
        'Public closer typing delay must be between 4 and 12 seconds (AI-01).',
    )

    def _compute_requester_phone_masked(self):
        for rec in self:
            rec.requester_phone_masked = mask_wa_phone(rec.sudo().requester_phone)

    @api.private
    def _write_closer_guarded(self, vals, _token=None):
        if _token is not _AI_TOKEN:
            raise AccessError(_('Direct modification of Public Closer output or state is forbidden (RC-2).'))
        return super(Alter3dAiPublicCloser, self.sudo()).write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence'].sudo()
        for vals in vals_list:
            if not self.env.su and (self._GUARDED_CLOSER_FIELDS & set(vals)):
                raise AccessError(_('Public Closer outputs and states are server-computed only (RC-2).'))
            if not vals.get('name') or vals['name'] == 'New':
                vals['name'] = seq.next_by_code('alter3d.ai.public.closer') or 'AIC/NEW'
        return super().create(vals_list)

    def write(self, vals):
        if self._GUARDED_CLOSER_FIELDS & set(vals):
            raise AccessError(_('Direct modification of Public Closer outputs or states is forbidden (RC-2).'))
        return super().write(vals)

    @api.model
    @api.private
    def _build_public_surface_snapshot(self, company, requester_phone=''):
        """Brain #1 Strict Isolated Surface: public products/prices, 58-wilaya tariffs, lead times, and OWN order only."""
        co = company if isinstance(company, models.BaseModel) else self.env['res.company'].sudo().browse(int(company))
        Product = self.env['product.template'].sudo()
        public_products = Product.search(
            [
                ('company_id', '=', co.id),
                ('active', '=', True),
                ('sale_ok', '=', True),
            ],
            order='id asc',
            limit=50,
        )
        catalog_rows = []
        server_floor_map = {}
        for tmpl in public_products:
            # STRICTLY public catalog fields ONLY — NEVER standard_price, landed cost, seller_ids, or margins!
            public_price = round(float(tmpl.list_price or 0.0), 2)
            lead_days = int(round(float(getattr(tmpl, 'sale_delay', 0.0) or 2.0))) or 2
            catalog_rows.append({
                'product_id': tmpl.id,
                'name': tmpl.name,
                'public_price_dzd': public_price,
                'catalog_type': tmpl.alter3d_catalog_type or 'print_service',
                'material': tmpl.alter3d_material_type or '',
                'color': tmpl.alter3d_color_name or '',
                'is_food_contact': bool(tmpl.is_food_contact),
                'lead_time_days': max(1, lead_days),
            })
            # Server-only price floor stays strictly OUTSIDE the catalog snapshot dict!
            floor = float(tmpl.alter3d_min_sale_price_dzd or 0.0)
            if floor <= 0.0 and public_price > 0.0:
                floor = round(public_price * 0.85, 2)
            server_floor_map[tmpl.id] = {
                'name': tmpl.name.lower(),
                'public_price': public_price,
                'floor_price': floor,
            }

        # 58-wilaya public shipping tariffs
        wilayas = self.env['alter3d.dz.wilaya'].sudo().search([('active', '=', True)], order='code_num asc')
        company_tariffs = {}
        if 'alter3d.courier.tariff' in self.env:
            for tr in self.env['alter3d.courier.tariff'].sudo().search([
                ('company_id', '=', co.id),
                ('courier_account_id.active', '=', True),
            ]):
                if tr.wilaya_id and tr.wilaya_id.code not in company_tariffs:
                    company_tariffs[tr.wilaya_id.code] = (
                        round(float(tr.home_fee_dzd or tr.wilaya_id.default_home_fee_dzd), 2),
                        round(float(tr.stop_desk_fee_dzd or tr.wilaya_id.default_stop_desk_fee_dzd), 2),
                    )
        tariff_rows = []
        for w in wilayas:
            home_fee, desk_fee = company_tariffs.get(
                w.code,
                (round(float(w.default_home_fee_dzd or 600.0), 2), round(float(w.default_stop_desk_fee_dzd or 400.0), 2)),
            )
            tariff_rows.append({
                'code': w.code,
                'name': w.name,
                'name_ar': w.name_ar or w.name,
                'home_fee_dzd': home_fee,
                'stop_desk_fee_dzd': desk_fee,
                'has_stop_desk': bool(w.has_stop_desk),
                'transit_days_est': int(w.transit_days_est or 2),
            })

        # Strictly requesting phone's OWN orders ONLY (zero access to other customers!)
        norm_phone = normalize_wa_phone(requester_phone)
        matched_partner = self.env['res.partner'].browse()
        own_orders = []
        if norm_phone:
            matches = self.env['res.partner'].sudo().search([
                ('company_id', '=', co.id),
                ('alter3d_partner_role', '=', 'customer'),
                '|',
                ('alter3d_phone_normalized', '=', norm_phone),
                ('alter3d_wa_phone_normalized', '=', norm_phone),
            ], order='id asc')
            if len(matches) == 1:
                matched_partner = matches
                orders = self.env['sale.order'].sudo().search(
                    [('company_id', '=', co.id), ('partner_id', '=', matched_partner.id)],
                    order='id desc',
                    limit=5,
                )
                for so in orders:
                    shp = so.alter3d_shipment_ids[:1]
                    own_orders.append({
                        'order_ref': so.name,
                        'state': so.state,
                        'total_dzd': round(float(so.amount_total or 0.0), 2),
                        'wilaya': so.alter3d_wilaya_id.name if so.alter3d_wilaya_id else '',
                        'shipment_state': shp.state if shp else 'not_shipped',
                        'tracking_number': shp.tracking_number if (shp and shp.tracking_number) else '',
                    })

        raw_snapshot = {
            'surface': 'brain_1_catalog_only',
            'company_name': co.name,
            'catalog_products': catalog_rows,
            'wilaya_tariffs_count': len(tariff_rows),
            'wilaya_tariffs_sample': tariff_rows[:10],
            'wilaya_tariffs_index': {r['code']: r for r in tariff_rows},
            'own_orders': own_orders,
        }
        scrubber = self.env['alter3d.ai.scrubber']
        scrubbed_snapshot, _stats = scrubber._scrub_payload(raw_snapshot, context_phone=requester_phone)
        return scrubbed_snapshot, server_floor_map, matched_partner

    @api.model
    @api.private
    def _find_matching_wilaya(self, text, tariffs_index):
        lower = str(text or '').lower()
        for code, row in (tariffs_index or {}).items():
            wname = (row.get('name') or '').lower()
            war = (row.get('name_ar') or '').lower()
            if (wname and wname in lower) or (war and war in lower) or re.search(rf'\b{re.escape(code)}\b', lower):
                return row
        return tariffs_index.get('16') or (next(iter(tariffs_index.values())) if tariffs_index else None)

    @api.model
    @api.private
    def _find_matching_product(self, text, catalog_products):
        lower = str(text or '').lower()
        for prod in (catalog_products or []):
            pname = (prod.get('name') or '').lower()
            if pname and pname in lower:
                return prod
            words = [w for w in re.findall(r'[a-zA-Z0-9]+', pname) if len(w) >= 3]
            if words and any(w in lower for w in words):
                return prod
        return catalog_products[0] if catalog_products else None

    @api.model
    @api.private
    def _is_below_price_floor(self, text, server_floor_map):
        if _HAGGLE_RE.search(text or ''):
            return True
        offers = [float(m.group(1)) for m in _OFFER_AMOUNT_RE.finditer(text or '')]
        if not offers or not server_floor_map:
            return False
        lower = (text or '').lower()
        matched_floors = [
            info['floor_price']
            for info in server_floor_map.values()
            if info['floor_price'] > 0 and (
                info['name'] in lower or any(w in lower for w in info['name'].split() if len(w) >= 3)
            )
        ]
        if not matched_floors:
            matched_floors = [info['floor_price'] for info in server_floor_map.values() if info['floor_price'] > 0]
        if not matched_floors:
            return False
        min_floor = min(matched_floors)
        return any(offer < min_floor for offer in offers)

    @api.model
    @api.private
    def _compose_bubbles(self, script, intent, snapshot, matched_product, matched_wilaya, inbound_text):
        """Generate warm, concise, human-like 1–3 chat bubbles with realistic 4–12s typing delays."""
        prod_name = matched_product['name'] if matched_product else 'Impression 3D / Moule'
        prod_price = f"{matched_product['public_price_dzd']:.0f}" if matched_product else 'sur devis'
        lead_days = matched_product['lead_time_days'] if matched_product else 2
        w_name = matched_wilaya['name'] if matched_wilaya else 'Alger'
        w_ar = matched_wilaya['name_ar'] if matched_wilaya else 'الجزائر'
        home_fee = f"{matched_wilaya['home_fee_dzd']:.0f}" if matched_wilaya else '600'
        desk_fee = f"{matched_wilaya['stop_desk_fee_dzd']:.0f}" if matched_wilaya else '400'
        transit = matched_wilaya['transit_days_est'] if matched_wilaya else 2
        own_orders = snapshot.get('own_orders') or []

        if intent == 'blocked_injection':
            if script == 'darja_arabic':
                texts = ['مرحبا خويا، نقدر نعاونك غير في أسعار المنتجات، التوصيل لـ 58 ولاية وحالة طلبك الخاص فقط.']
            elif script == 'arabizi':
                texts = ["Salam khoya, n9der n3awnek ghir f les prix ta3 catalogue, livraison 58 wilayas w statut ta3 commande ta3ek bark."]
            elif script == 'english':
                texts = ['Hello! I can only help with our public catalog prices, 58-wilaya delivery rates, lead times, and your own order status.']
            else:
                texts = ['Bonjour ! Je peux uniquement vous renseigner sur notre catalogue public, les tarifs de livraison 58 wilayas et le suivi de votre propre commande.']
            return [{'bubble_index': 1, 'text': texts[0], 'typing_delay_sec': 5}]

        if intent == 'handoff_anger':
            if script == 'darja_arabic':
                texts = [
                    'سمح لنا بزاف خويا، حقك علينا ورانا متفهمين قلقك.',
                    'راني حوّلت موضوعك مباشرة للمسؤول تاعنا وراح يعيطلك في أقرب وقت باش نحلوها.',
                ]
            elif script == 'arabizi':
                texts = [
                    "Smahlena bzzaf khoya, 7a9ek 3lina w rana fahmink.",
                    "Rani b3at dossier ta3ek l responsable directement w rah ytasel bik f a9rab wa9t bach n7eloha.",
                ]
            elif script == 'english':
                texts = [
                    "I'm really sorry for the frustration — we take this seriously.",
                    'A team lead is reviewing your case right now and will reach out to resolve it promptly.',
                ]
            else:
                texts = [
                    'Nous sommes vraiment désolés pour ce désagrément, nous prenons votre retour très au sérieux.',
                    'Un responsable reprend votre dossier tout de suite et vous contacte très rapidement.',
                ]
        elif intent == 'handoff_price_floor':
            if script == 'darja_arabic':
                texts = [
                    f'مرحبا خويا! السعر العادي تاع {prod_name} هو {prod_price} دج مع جودة مضمونة.',
                    'على جال التخفيض الخاص، خليني نشوفلك مع الإدارة ونرجعلك الخبر في أقرب وقت.',
                ]
            elif script == 'arabizi':
                texts = [
                    f"Salam khoya! Souma normale ta3 {prod_name} hiya {prod_price} DA b qualité madmouna.",
                    "3la jal prix spécial, khalini nchouflek m3a l'équipe w nredlek khbar f a9rab wa9t.",
                ]
            elif script == 'english':
                texts = [
                    f'Our standard catalog price for {prod_name} is {prod_price} DZD.',
                    'Let me check with our team on any special offer and get right back to you!',
                ]
            else:
                texts = [
                    f'Le tarif catalogue de {prod_name} est de {prod_price} DA avec finition contrôlée.',
                    "Je vérifie avec notre équipe ce que nous pouvons faire sur votre demande et je reviens vers vous rapidement.",
                ]
        elif intent == 'handoff_cad_upload':
            if script == 'darja_arabic':
                texts = [
                    'يعطيك الصحة خويا! وصلنا طلبك الخاص بملف الـ 3D / القالب المخصص.',
                    'راح يراجعه التقني تاعنا ويبعثلك عرض السعر المضبوط ووقت الإنجاز في أقرب وقت.',
                ]
            elif script == 'arabizi':
                texts = [
                    "Ya3tik saha khoya! Wsalna talabek ta3 fichier CAD / moule sur mesure.",
                    "Technicien ta3na rah yverifi l'étude w yba3tlek devis exact w délai f a9rab wa9t.",
                ]
            elif script == 'english':
                texts = [
                    'Thanks for sending the details for your custom CAD / mold project!',
                    'Our workshop engineer is reviewing the file specs and will follow up with an exact quote shortly.',
                ]
            else:
                texts = [
                    'Merci ! Votre demande technique (fichier CAD / moule sur mesure) est bien notée.',
                    'Notre atelier vérifie les dimensions et revient vers vous rapidement avec un devis précis.',
                ]
        elif intent == 'own_order_status':
            if own_orders:
                latest = own_orders[0]
                trk = f" (Tracking: {latest['tracking_number']})" if latest.get('tracking_number') else ''
                if script == 'darja_arabic':
                    texts = [
                        f"مرحبا! آخر طلب مسجل برقمك هو {latest['order_ref']} والحالة تاعه: {latest['state']}{trk}.",
                        'إذا حبيت أي تعديل في التوصيل ولا استفسار رانا هنا خويا!',
                    ]
                elif script == 'arabizi':
                    texts = [
                        f"Salam! Akher commande msajla b nimirok hiya {latest['order_ref']} — statut: {latest['state']}{trk}.",
                        'Ila 7abit ay tafasil okhra rana hna khoya!',
                    ]
                elif script == 'english':
                    texts = [
                        f"Hi! Your latest order {latest['order_ref']} is currently '{latest['state']}'{trk}.",
                        'Let me know if you need anything else on this order!',
                    ]
                else:
                    texts = [
                        f"Bonjour ! Votre dernière commande {latest['order_ref']} est au statut « {latest['state']} »{trk}.",
                        "N'hésitez pas si vous avez besoin d'une précision sur la livraison.",
                    ]
            else:
                if script == 'darja_arabic':
                    texts = [
                        'ما لقيناش طلب مؤكد مربوط بهذا الرقم حالياً.',
                        'للخصوصية نقدر نتحقق غير من الطلبات المسجلة برقم الواتساب تاعك فقط.',
                    ]
                elif script == 'arabizi':
                    texts = [
                        "Mal9inach commande msajla b had nimiro dok.",
                        "L'confidentialité n9edro nchoufo ghir les commandes ta3 nimiro WhatsApp ta3ek bark.",
                    ]
                elif script == 'english':
                    texts = [
                        "I couldn't find an order linked to your WhatsApp number right now.",
                        'For privacy, I can only check orders registered under your own phone number.',
                    ]
                else:
                    texts = [
                        "Je ne retrouve pas de commande associée à votre numéro pour le moment.",
                        "Par confidentialité, je peux uniquement consulter les commandes liées à votre propre numéro WhatsApp.",
                    ]
        elif intent == 'shipping_tariff':
            if script == 'darja_arabic':
                texts = [
                    f'مرحبا خويا! التوصيل متوفر لـ 58 ولاية كاملة.',
                    f'بالنسبة لولاية {w_ar}: للمنزل {home_fee} دج وللمكتب (Stop-Desk) {desk_fee} دج، والمدة حوالي {transit} أيام.',
                    'تحب نوجدولك الطلبية وتخلص عند الاستلام؟',
                ]
            elif script == 'arabizi':
                texts = [
                    'Salam khoya! Livraison kayna l 58 wilayas kamel.',
                    f'L {w_name}: domicile {home_fee} DA w Stop-Desk {desk_fee} DA (délai ~{transit} jours).',
                    'T7ab nconfirmolek commande w tkhalas 3and istilam?',
                ]
            elif script == 'english':
                texts = [
                    'We deliver across all 58 Algerian wilayas!',
                    f'To {w_name}: Home delivery is {home_fee} DZD and Stop-Desk is {desk_fee} DZD (~{transit} days).',
                    'Would you like to place an order?',
                ]
            else:
                texts = [
                    'Nous livrons vers les 58 wilayas !',
                    f'Pour {w_name} : domicile {home_fee} DA et Stop-Desk {desk_fee} DA (environ {transit} jours).',
                    'Souhaitez-vous que nous préparions votre commande ?',
                ]
        elif intent == 'lead_time':
            if script == 'darja_arabic':
                texts = [
                    f'التحضير تاع {prod_name} يدي حوالي {lead_days} أيام عمل، والتوصيل لـ {w_ar} حوالي {transit} أيام.',
                    'تقدر تبعثلنا واش حاب بالضبط باش نأكدولك الموعد!',
                ]
            elif script == 'arabizi':
                texts = [
                    f'Préparation ta3 {prod_name} tedi ~{lead_days} jours, w livraison l {w_name} ~{transit} jours.',
                    'B3atlna détail ta3 commande bach nconfirmolek l wa9t!',
                ]
            elif script == 'english':
                texts = [
                    f'Production for {prod_name} takes around {lead_days} business days, plus ~{transit} days shipping to {w_name}.',
                ]
            else:
                texts = [
                    f'La préparation de {prod_name} prend environ {lead_days} jours ouvrés, plus ~{transit} jours de livraison vers {w_name}.',
                ]
        else:
            if script == 'darja_arabic':
                texts = [
                    f'مرحبا خويا! {prod_name} راه متوفر بسعر {prod_price} دج.',
                    f'التوصيل لـ 58 ولاية (مثلاً {w_ar}: {desk_fee} دج مكتب / {home_fee} دج منزل) في حوالي {lead_days} أيام.',
                    'ابعثلنا الولاية والكمية باش نجهزولك الطلبية!',
                ]
            elif script == 'arabizi':
                texts = [
                    f'Salam khoya! {prod_name} rah disponible b {prod_price} DA.',
                    f'Livraison 58 wilayas ({w_name}: {desk_fee} DA Stop-Desk / {home_fee} DA domicile), préparation ~{lead_days} jours.',
                    'Goulena wilaya w quantité bach nwajdolek commande!',
                ]
            elif script == 'english':
                texts = [
                    f'Hello! {prod_name} is available at {prod_price} DZD (lead time ~{lead_days} days).',
                    f'We ship to all 58 wilayas ({w_name}: {desk_fee} DZD Stop-Desk / {home_fee} DZD home).',
                ]
            else:
                texts = [
                    f'Bonjour ! {prod_name} est disponible au tarif de {prod_price} DA (délai ~{lead_days} jours).',
                    f'Livraison 58 wilayas ({w_name} : {desk_fee} DA Stop-Desk / {home_fee} DA domicile).',
                    'Indiquez-nous votre wilaya et la quantité souhaitée pour réserver !',
                ]

        # Enforce strictly 1..3 bubbles and 4..12s realistic typing cadence per bubble
        bubbles = []
        for idx, txt in enumerate(texts[:3], start=1):
            delay = min(12, max(4, 4 + (len(txt) // 22)))
            bubbles.append({
                'bubble_index': idx,
                'text': txt,
                'typing_delay_sec': delay,
            })
        return bubbles

    def action_process_inquiry(self):
        """Run Brain #1 isolated catalog-only closer with script mirroring, Vocaux, and silent handoff."""
        # SEC-R10 L1 / SEC-R11 NEW-N4: Enforce model write ACL & validate draft-only state across the entire batch before any inference call
        self.check_access('write')
        if any(rec.state != 'draft' for rec in self):
            raise ValidationError(self.env._('Only draft public inquiries can be processed by Brain #1 Closer.'))
        scrubber = self.env['alter3d.ai.scrubber']
        Provider = self.env['alter3d.ai.provider']
        Voice = self.env['alter3d.ai.voice.engine']

        for rec in self:
            co = rec.company_id
            prov = rec.provider_id or Provider._get_or_create_company_provider(co)
            voice_eng = rec.voice_engine_id or Voice._get_or_create_company_voice_engine(co)
            raw_text = str(rec.inbound_text or '').strip()
            script = scrubber._detect_script(raw_text)

            is_inj, inj_cats, inj_reason = scrubber._detect_prompt_injection(raw_text)
            if not is_inj and _PUBLIC_RESTRICTED_ASK_RE.search(raw_text):
                is_inj = True
                inj_cats = ['public_surface_boundary']
                inj_reason = 'Blocked request for restricted internal cost, bank, equity, or other-customer data on Brain #1.'
            snapshot, floor_map, matched_partner = self._build_public_surface_snapshot(
                co, requester_phone=rec.sudo().requester_phone or ''
            )
            matched_product = self._find_matching_product(raw_text, snapshot.get('catalog_products'))
            matched_wilaya = self._find_matching_wilaya(raw_text, snapshot.get('wilaya_tariffs_index'))

            handoff_reason = 'none'
            handoff_triggered = False
            if is_inj:
                intent = 'blocked_injection'
                handoff_reason = 'prompt_injection'
            elif _ANGER_RE.search(raw_text):
                intent = 'handoff_anger'
                handoff_reason = 'customer_anger'
                handoff_triggered = True
            elif _CAD_UPLOAD_RE.search(raw_text):
                intent = 'handoff_cad_upload'
                handoff_reason = 'complex_cad_upload'
                handoff_triggered = True
            elif self._is_below_price_floor(raw_text, floor_map):
                intent = 'handoff_price_floor'
                handoff_reason = 'price_floor_haggle'
                handoff_triggered = True
            elif _ORDER_STATUS_RE.search(raw_text):
                intent = 'own_order_status'
            elif _SHIPPING_RE.search(raw_text):
                intent = 'shipping_tariff'
            elif _LEAD_TIME_RE.search(raw_text):
                intent = 'lead_time'
            else:
                intent = 'catalog_price'

            # Strip index helper before storing scrubbed context preview
            context_for_llm = {k: v for k, v in snapshot.items() if k != 'wilaya_tariffs_index'}
            if not is_inj:
                prov._invoke_scrubbed_inference(
                    payload={
                        'brain': 'public_closer',
                        'script': script,
                        'intent': intent,
                        'customer_message': raw_text,
                        'public_surface': context_for_llm,
                    },
                    brain_type='public_closer',
                    purpose=f'Brain #1 Closer ({intent}, {script})',
                    estimated_tokens=180,
                    context_phone=rec.sudo().requester_phone,
                    actor_user=self.env.user,
                    _token=_AI_TOKEN,
                )
            else:
                self.env['alter3d.audit.log'].log_event(
                    company=co,
                    event_code='AI_PROMPT_INJECTION_BLOCKED',
                    summary=f'Brain #1 blocked prompt injection on {rec.name}',
                    res_model=rec._name,
                    res_id=rec.id,
                    details={
                        'brain': 'public_closer',
                        'categories': inj_cats,
                        'safe_reason': inj_reason,
                        'sanitized_excerpt': scrubber._sanitize_for_log(raw_text)[:160],
                    },
                )

            bubbles = self._compose_bubbles(script, intent, snapshot, matched_product, matched_wilaya, raw_text)
            # Final defense-in-depth scrub on output bubbles
            scrubbed_bubbles, _bstats = scrubber._scrub_payload(bubbles, context_phone=rec.sudo().requester_phone)
            avg_delay = min(12, max(4, round(sum(b['typing_delay_sec'] for b in scrubbed_bubbles) / max(1, len(scrubbed_bubbles)))))
            preview_text = '\n\n'.join(
                f"[Bubble {b['bubble_index']} · {b['typing_delay_sec']}s] {b['text']}" for b in scrubbed_bubbles
            )

            voice_spec_json = False
            if rec.include_voice_note and not is_inj:
                joined_voice_txt = ' '.join(b['text'] for b in scrubbed_bubbles)
                voice_spec = voice_eng._synthesize_voice_spec(
                    transcript=joined_voice_txt,
                    script_lang=script,
                    clip_code=f'closer_{intent}',
                    human_approved=True,
                    _token=_AI_TOKEN,
                )
                voice_spec_json = json.dumps(voice_spec, sort_keys=True, ensure_ascii=False)

            alert = False
            if handoff_triggered:
                alert = self.env['alter3d.owner.alert']._trigger_pro07_alert(
                    company=co,
                    alert_type='ai_closer_handoff',
                    res_model=rec._name,
                    res_id=rec.id,
                    record_ref=rec.name,
                    summary=f'Silent AI Closer handoff ({handoff_reason}) for {rec.requester_phone_masked or "lead"}',
                    idempotency_key=f'AI-HANDOFF-{co.id}-{rec.id}-{handoff_reason}',
                    severity='critical' if handoff_reason == 'customer_anger' else 'warning',
                    _token=_PRO07_ALERT_TOKEN,
                )

            new_state = 'blocked' if is_inj else ('handed_off' if handoff_triggered else 'replied')
            rec._write_closer_guarded(
                {
                    'provider_id': prov.id,
                    'voice_engine_id': voice_eng.id,
                    'matched_partner_id': matched_partner.id if matched_partner else False,
                    'detected_script': script,
                    'intent_code': intent,
                    'bubble_count': len(scrubbed_bubbles),
                    'typing_delay_sec': avg_delay,
                    'reply_bubbles_json': json.dumps(scrubbed_bubbles, ensure_ascii=False),
                    'reply_preview': preview_text,
                    'public_context_json': json.dumps(context_for_llm, sort_keys=True, ensure_ascii=False),
                    'voice_spec_json': voice_spec_json,
                    'handoff_triggered': handoff_triggered,
                    'handoff_reason': handoff_reason,
                    'owner_alert_id': alert.id if alert else False,
                    'injection_blocked': is_inj,
                    'state': new_state,
                },
                _token=_AI_TOKEN,
            )
        return True

    @api.model
    def handle_public_inquiry(
        self,
        company=None,
        requester_phone='',
        inbound_text='',
        include_voice_note=False,
        provider=None,
        voice_engine=None,
    ):
        """Convenience API creating and processing a Brain #1 isolated public closer inquiry."""
        co = company if isinstance(company, models.BaseModel) else (
            self.env['res.company'].browse(int(company)) if company else self.env.company
        )
        vals = {
            'company_id': co.id,
            'requester_phone': requester_phone or '',
            'inbound_text': inbound_text,
            'include_voice_note': bool(include_voice_note),
        }
        if provider:
            vals['provider_id'] = provider.id if isinstance(provider, models.BaseModel) else int(provider)
        if voice_engine:
            vals['voice_engine_id'] = voice_engine.id if isinstance(voice_engine, models.BaseModel) else int(voice_engine)
        rec = self.with_company(co.id).create(vals)
        rec.action_process_inquiry()
        return rec

    # ==================================================================
    # PRO-12: 30-Min Unconfirmed COD Rescue (Strictly R-21 Consent Gated)
    # ==================================================================

    @api.model
    @api.private
    def _assert_pro12_caller(self, company):
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        user = self.env.user
        allowed_groups = (
            'alter3d_security.group_alter3d_owner',
            'alter3d_security.group_alter3d_manager',
            'alter3d_security.group_alter3d_sales',
        )
        co_id = company.id if isinstance(company, models.BaseModel) else int(company or 0)
        if not user or not user.active or user.share:
            raise AccessError(_('PRO-12 COD rescue requires an active internal staff user.'))
        if not co_id or co_id not in user.company_ids.ids or co_id not in self.env.companies.ids:
            raise AccessError(_('Cross-company PRO-12 COD rescue refused.'))
        if not any(user.has_group(g) for g in allowed_groups):
            raise AccessError(_('Only Owner, Manager, or Sales may run PRO-12 COD confirmation rescue.'))
        return True

    @api.model
    def action_rescue_cod_order(self, order, min_age_minutes=30, include_voice_note=False):
        """PRO-12: Queue a polite Darja WhatsApp confirmation draft for a >=30m unconfirmed COD order (R-21 strict)."""
        so = order if isinstance(order, models.BaseModel) else self.env['sale.order'].browse(int(order))
        so.ensure_one()
        self._assert_pro12_caller(so.company_id)
        so.check_access('read')

        if so.state not in ('draft', 'sent'):
            raise ValidationError(_('PRO-12: Order %s is already confirmed or closed.') % so.name)
        if not so.alter3d_is_cod_order:
            raise ValidationError(_('PRO-12: Order %s is not marked as a Cash-on-Delivery (COD) order.') % so.name)

        now_dt = fields.Datetime.now()
        cutoff = now_dt - timedelta(minutes=max(1, int(min_age_minutes or 30)))
        effective_ts = min(ts for ts in (so.date_order, so.create_date) if ts)
        if effective_ts > cutoff:
            raise ValidationError(_(
                'PRO-12: Order %s is newer than %s minutes; wait until 30 minutes elapse before COD rescue.'
            ) % (so.name, min_age_minutes))

        partner = so.partner_id
        if not partner or partner.company_id != so.company_id or partner.alter3d_partner_role != 'customer':
            raise ValidationError(_('PRO-12: Valid company Customer is required before queuing COD rescue.'))

        # STRICT R-21 consent & STOP opt-out gate BEFORE any DB mutation (RC-5)!
        if (
            partner.alter3d_wa_opt_out
            or partner.alter3d_wa_transactional_consent == 'refused'
            or (partner.alter3d_wa_opt_out_keyword or '').upper() in STOP_KEYWORDS
        ):
            raise ValidationError(_(
                'R-21 / PRO-12: Customer has opted out (STOP / Refused); COD rescue WhatsApp draft refused.'
            ))
        if partner.alter3d_wa_transactional_consent != 'granted':
            raise ValidationError(_(
                'R-21 / PRO-12: Customer transactional WhatsApp consent must be Granted before queuing COD rescue.'
            ))

        idem_key = f'PRO12-COD-{so.company_id.id}-{so.id}'
        WaMsg = self.env['alter3d.whatsapp.message']
        existing = WaMsg.sudo().search([
            ('company_id', '=', so.company_id.id),
            ('idempotency_key', '=', idem_key),
        ], limit=1)
        if existing:
            return existing

        # Wrap session/provider/message creation inside savepoint so any failure leaves DB untouched (RC-5)
        with self.env.cr.savepoint():
            session = self.env['alter3d.whatsapp.session']._get_or_create_company_session(so.company_id)
            prov = self.env['alter3d.ai.provider']._get_or_create_company_provider(so.company_id)
            lang = partner.alter3d_wa_language or 'fr'
            wilaya_label = so.alter3d_wilaya_id.name if so.alter3d_wilaya_id else 'votre wilaya'
            total_str = f'{float(so.amount_total or 0.0):.0f}'

            if lang == 'ar':
                body = (
                    f'مرحبا {partner.name}، شفنا طلبك {so.name} بقيمة {total_str} دج (الدفع عند الاستلام - {wilaya_label}) '
                    f'مازال ما تأكدش. رد علينا بـ "نعم" باش نجهزوهلك ونبعثوهلك في أقرب وقت!'
                )
            else:
                body = (
                    f'Salam {partner.name}, votre commande COD {so.name} ({total_str} DA — {wilaya_label}) '
                    f'est en attente de confirmation. Répondez "OUI" pour lancer la préparation !'
                )

            prov._invoke_scrubbed_inference(
                payload={
                    'brain': 'cod_rescue',
                    'order_ref': so.name,
                    'wilaya': wilaya_label,
                    'amount_dzd': total_str,
                },
                brain_type='cod_rescue',
                purpose=f'PRO-12 COD rescue draft for {so.name}',
                estimated_tokens=90,
                actor_user=self.env.user,
                _token=_AI_TOKEN,
            )

            phone = partner.sudo().alter3d_wa_phone or partner.sudo().phone or ''
            msg_vals = {
                'company_id': so.company_id.id,
                'session_id': session.id,
                'template_family': 'order_received',
                'partner_id': partner.id,
                'recipient_phone': phone,
                'language': lang,
                'rendered_body': body,
                'typing_delay_sec': 7,
                'sale_order_id': so.id,
                'idempotency_key': idem_key,
            }
            if include_voice_note:
                voice_eng = self.env['alter3d.ai.voice.engine']._get_or_create_company_voice_engine(so.company_id)
                vspec = voice_eng._synthesize_voice_spec(
                    transcript=body,
                    script_lang='darja_arabic' if lang == 'ar' else 'arabizi',
                    clip_code=f'pro12_{so.id}',
                    human_approved=True,
                    _token=_AI_TOKEN,
                )
                msg_vals.update({
                    'is_voice_note': True,
                    'attachment_kind': 'voice_ogg_opus',
                    'voice_filename': vspec['filename'],
                    'voice_mime_type': vspec['mime_type'],
                    'voice_duration_sec': vspec['duration_sec'],
                    'voice_tts_engine': vspec['tts_engine'],
                    'voice_transcript_text': vspec['transcript'],
                    'voice_human_approved': True,
                })

            wa_msg = WaMsg.with_company(so.company_id.id).create(msg_vals)
            so._mark_pro12_rescued(wa_msg, _token=_AI_TOKEN)
            self.env['alter3d.audit.log'].log_event(
                company=so.company_id,
                event_code='AI_PRO12_COD_RESCUE_QUEUED',
                summary=f'PRO-12 Darja COD rescue draft queued for {so.name}',
                res_model='sale.order',
                res_id=so.id,
                details={
                    'order_ref': so.name,
                    'whatsapp_message_id': wa_msg.id,
                    'include_voice_note': bool(include_voice_note),
                },
            )
            return wa_msg

    @api.model
    def action_scan_pro12_unconfirmed_cod(
        self,
        company=None,
        min_age_minutes=30,
        include_voice_note=False,
        strict_consent=False,
    ):
        """PRO-12 Batch Scanner: queues Darja COD rescue drafts for >=30m unconfirmed COD orders (R-21 gated)."""
        co = company if isinstance(company, models.BaseModel) else (
            self.env['res.company'].browse(int(company)) if company else self.env.company
        )
        self._assert_pro12_caller(co)

        now_dt = fields.Datetime.now()
        cutoff = now_dt - timedelta(minutes=max(1, int(min_age_minutes or 30)))
        candidates = self.env['sale.order'].with_company(co.id).search([
            ('company_id', '=', co.id),
            ('state', 'in', ('draft', 'sent')),
            ('alter3d_is_cod_order', '=', True),
            ('alter3d_cod_rescue_sent_at', '=', False),
        ], order='id asc')

        rescued_order_ids = []
        queued_message_ids = []
        skipped_unconsented_order_ids = []
        skipped_too_recent_order_ids = []

        for so in candidates:
            effective_ts = min(ts for ts in (so.date_order, so.create_date) if ts)
            if effective_ts > cutoff:
                skipped_too_recent_order_ids.append(so.id)
                continue

            partner = so.partner_id
            has_consent = bool(
                partner
                and partner.company_id == co
                and partner.alter3d_partner_role == 'customer'
                and not partner.alter3d_wa_opt_out
                and partner.alter3d_wa_transactional_consent == 'granted'
            )
            if not has_consent:
                if strict_consent:
                    # Raises ValidationError cleanly (RC-5 safe)
                    self.action_rescue_cod_order(so, min_age_minutes=min_age_minutes, include_voice_note=include_voice_note)
                skipped_unconsented_order_ids.append(so.id)
                continue

            wa_msg = self.action_rescue_cod_order(
                so,
                min_age_minutes=min_age_minutes,
                include_voice_note=include_voice_note,
            )
            rescued_order_ids.append(so.id)
            queued_message_ids.append(wa_msg.id)

        return {
            'rescued_order_ids': rescued_order_ids,
            'queued_message_ids': queued_message_ids,
            'skipped_unconsented_order_ids': skipped_unconsented_order_ids,
            'skipped_too_recent_order_ids': skipped_too_recent_order_ids,
        }
