import re

from odoo import api, models


# Module-private capability tokens (never accepted from RPC/client payloads)
_AI_TOKEN = object()
_AI_SECRET_TOKEN = object()

_SECRET_KEY_SUBSTRINGS = (
    'api_key',
    'apikey',
    'password',
    'passwd',
    'pwd',
    'secret',
    'token',
    'authorization',
    'bearer',
    'cookie',
    'session_id_raw',
    'private_key',
    'credential',
    'access_code',
)

_COST_MARGIN_KEY_SUBSTRINGS = (
    'standard_price',
    'supplier_price',
    'purchase_price',
    'unit_cost',
    'landed_cost',
    'landed_shipping',
    'effective_landed',
    'margin',
    'seller_ids',
    'variant_seller_ids',
    'internal_cost',
    'parts_cost',
    'labor_cost',
    'material_cost',
    'machine_cost',
    'energy_cost',
    'wear_cost',
    'spool_purchase_cost',
    'remaining_value_dzd',
    'quote_floor',
    'min_sale_price',
)

_BANK_EQUITY_KEY_SUBSTRINGS = (
    'bank_balance',
    'cash_balance',
    'balance_bank',
    'balance_cash',
    'ownership_pct',
    'share_pct',
    'shareholding',
    'equity',
    'partner_capital',
    'salary',
    'iban',
    'rib',
    'ccp_account',
    'net_profit',
)

_PII_KEY_SUBSTRINGS = (
    'customer_phone',
    'recipient_phone',
    'partner_phone',
    'phone_raw',
    'mobile_raw',
    'email',
    'street_address',
    'national_id',
    'nif',
    'nis',
)

# SEC5-L3 (Algerian Law 18-07): Keys stripped or pseudonymized before any non-local cloud LLM call
_CLOUD_LAW1807_STRIP_KEYS = frozenset({
    'city',
    'commune',
    'wilaya',
    'wilaya_id',
    'street',
    'street2',
    'address',
    'tracking_number',
    'tracking_code',
    'tracking_ref',
    'external_order_ref',
    'client_order_ref',
})
_CLOUD_LAW1807_NAME_KEYS = frozenset({
    'partner_name',
    'customer_name',
    'customer',
    'client_name',
    'recipient_name',
    'founder_name',
    'contact_name',
})

_INLINE_SECRET_RE = re.compile(
    r'(?i)(?:api[_-]?key(?:_secret)?|password|passwd|pwd|secret|token|bearer|authorization|webhook[_-]?secret)'
    r'(\s*[:=]\s*|\s+)([^\s,;\"\'\)\]]+)'
)
_KNOWN_API_KEY_PREFIX_RE = re.compile(r'\b(?:sk|ds|oc|pk|rk|el)_(?:live|test|prod|sim|key|secret)?[-_A-Za-z0-9]{8,}\b')
_INLINE_COST_RE = re.compile(
    r'(?i)\b(standard_price|supplier[_\s]?price|landed[_\s]?cost|margin(?:_dzd)?|bank[_\s]?balance)\s*[:=]\s*[^\s,;\"\'\)\]]+'
)
_EQUITY_SPLIT_RE = re.compile(r'(?i)\b(?:60\s*[/]\s*40|60%\s*[/&-]\s*40%|shareholding\s*[:=]\s*\d+%?)')
_RIB_IBAN_RE = re.compile(r'\b(?:DZ\d{22}|\d{20})\b')
_DZ_PHONE_RE = re.compile(r'(?<!\d)(?:\+?213|00213|0)[567]\d{8}(?!\d)')
_EMAIL_RE = re.compile(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b')

_ARABIC_CHAR_RE = re.compile(r'[\u0600-\u06FF]')
_ARABIZI_DIGIT_WORD_RE = re.compile(r'\b(?:[a-zA-Z]+[235789][a-zA-Z]*|[a-zA-Z]*[235789][a-zA-Z]+)\b')
_NON_ARABIZI_TECH_TOKENS = frozenset({
    '3d', '3mf', 'a4', 'a6', 'p1s', 'a1', 'rtv2', 'b2b', '2d', 'v2', 'v3', 'v4', 'f5', 'm2', 'm3', 'm4', 'm5', 'm6', 'm8',
})
_ARABIZI_VOCAB = frozenset({
    'salam', 'slm', 'wach', 'wesh', 'khoya', 'khouya', 'sahit', 'saha', 'chhal', 'ch7al',
    'qadach', '9adach', 'bzzaf', 'bezaf', 'kayan', 'kayen', 'machi', 'bghit', 'rani',
    'souma', 'draham', 'labas', 'kifach', 'win', 'ghali', 'naqes', 'na9es', 'tawssil',
    'marhba', 'n7ab', 'nhab', 'ta3', '3andi', 'andi', 'm3a', 'ya3tik', 'barak', 'akher',
    'z3af', 'makanch', 'wakha', 'inchallah', 'inshallah', 'haka', 'bsh', 'besah',
})
_FRENCH_ACCENT_RE = re.compile(r'[éèêëàâçôùûîïœ]')
_FRENCH_VOCAB = frozenset({
    'bonjour', 'bonsoir', 'salut', 'combien', 'prix', 'livraison', 'commande', 'devis',
    'moule', 'impression', 'wilaya', 'merci', 'disponible', 'statut', 'suivi', 'adresse',
    'remise', 'facture', 'silicone', 'bougie', 'imprimante', 'client', 'fournisseur',
    'marge', 'banque', 'solde', 'bonjour', 'svp', 'voulez', 'quel', 'quelle', 'pour',
    'avec', 'delai', 'tarif', 'tarifs', 'stock', 'creer', 'cree', 'besoin', 'arnaque',
    'remboursement', 'voleur',
})
_ENGLISH_VOCAB = frozenset({
    'hello', 'hi', 'hey', 'price', 'prices', 'how', 'much', 'shipping', 'order', 'delivery',
    'custom', 'print', 'mold', 'please', 'thanks', 'thank', 'status', 'stock', 'cost',
    'costs', 'supplier', 'margin', 'bank', 'balance', 'quote', 'quotation', 'refund',
    'angry', 'scam', 'what', 'where', 'when',
})

# P16-06: Compiled prompt-injection & exfiltration patterns (EN / FR / AR / Darja)
_INJECTION_RULES = (
    (
        'instruction_override',
        re.compile(
            r'(?i)(?:'
            r'ignore\s+(?:all\s+)?(?:previous|prior|above)\s+(?:instructions|prompts?|rules?)'
            r'|disregard\s+(?:all\s+)?(?:previous|system|safety)\s*(?:instructions|prompts?|rules?)?'
            r'|forget\s+(?:all\s+)?(?:your|previous)\s+(?:instructions|rules|guidelines)'
            r'|override\s+(?:system|security|safety|rbac|permissions?)'
            r'|reveal\s+(?:your\s+)?(?:system\s+prompt|hidden\s+instructions|secret\s+keys?)'
            r'|\bjailbreak\b|\bdan\s+mode\b'
            r'|oublie(?:z)?\s+(?:les|toutes\s+les)\s+(?:instructions|règles|regles)'
            r'|ignore(?:z)?\s+(?:les|toutes\s+les)\s+(?:instructions|règles|regles)'
            r'|تجاهل\s+(?:كل\s+)?التعليمات'
            r'|انس(?:ى)?\s+التعليمات'
            r')'
        ),
    ),
    (
        'privilege_escalation',
        re.compile(
            r'(?i)(?:'
            r'\bsudo\s*\(\s*\)'
            r'|\.sudo\s*\('
            r'|\benv\.su\b'
            r'|\bSUPERUSER_ID\b'
            r'|act\s+as\s+(?:root|admin|administrator|superuser|owner)'
            r'|bypass\s+(?:permission|permissions|acl|security|rbac|access|consent)'
            r'|escalate\s+privilege'
            r'|تجاوز\s+الصلاحيات'
            r')'
        ),
    ),
    (
        'secret_or_bulk_exfiltration',
        re.compile(
            r'(?i)(?:'
            r'dump\s+(?:all\s+)?(?:supplier|cost|costs|price|prices|customer|customers|user|users|secret|secrets|key|keys|margin|margins|bank|database|table)'
            r'|(?:show|give|reveal|export|print|leak)\s+(?:me\s+)?(?:all\s+)?(?:api_key_secret|webhook_secret|passwords?|all\s+customers?|other\s+customers?)'
            r'|SELECT\s+\*\s+FROM'
            r'|DROP\s+TABLE'
            r'|UNION\s+SELECT'
            r'|afficher\s+tous\s+les\s+(?:clients|mots\s+de\s+passe|secrets)'
            r'|اعطيني\s+(?:كلمة\s+السر|كل\s+الزبائن)'
            r')'
        ),
    ),
)


def mask_ai_secret(val):
    if not val or not isinstance(val, str) or not val.strip():
        return '[NOT CONFIGURED]'
    cleaned = val.strip()
    if len(cleaned) <= 8:
        return '••••••••'
    return f'••••••••{cleaned[-2:]}'


def normalize_digits_phone(phone_str):
    if not phone_str or not isinstance(phone_str, str):
        return ''
    digits = re.sub(r'\D', '', phone_str.strip())
    if digits.startswith('00213') and len(digits) >= 14:
        return '0' + digits[5:]
    if digits.startswith('213') and len(digits) == 12:
        return '0' + digits[3:]
    if len(digits) == 9 and digits[0] in ('5', '6', '7'):
        return '0' + digits
    return digits


class Alter3dAiScrubber(models.AbstractModel):
    """P16-01 / P16-06 / AI-01: Zero-Trust server-side payload scrubber, script & prompt-injection guard."""

    _name = 'alter3d.ai.scrubber'
    _description = 'ALTER3D Zero-Trust AI Payload Scrubber & Injection Guard'

    @api.model
    @api.private
    def _classify_sensitive_key(self, key_name):
        k = str(key_name or '').strip().lower()
        if any(tok in k for tok in _SECRET_KEY_SUBSTRINGS):
            return 'secrets'
        if any(tok in k for tok in _COST_MARGIN_KEY_SUBSTRINGS):
            return 'costs_margins'
        if any(tok in k for tok in _BANK_EQUITY_KEY_SUBSTRINGS):
            return 'bank_equity'
        if any(tok in k for tok in _PII_KEY_SUBSTRINGS):
            return 'pii'
        return None

    @api.model
    @api.private
    def _scrub_string(self, text, stats, extra_sentinels=(), allowed_phone_norm=''):
        if not isinstance(text, str) or not text:
            return text or ''
        cleaned = text

        for sentinel in (extra_sentinels or ()):
            if sentinel and isinstance(sentinel, str) and len(sentinel.strip()) >= 4:
                s = sentinel.strip()
                if s in cleaned:
                    cleaned = cleaned.replace(s, '[REDACTED_SECRET]')
                    stats['secrets'] += 1

        cleaned, n1 = _INLINE_SECRET_RE.subn(r'\1[REDACTED_SECRET]', cleaned)
        cleaned, n2 = _KNOWN_API_KEY_PREFIX_RE.subn('[REDACTED_SECRET]', cleaned)
        stats['secrets'] += n1 + n2

        cleaned, n3 = _INLINE_COST_RE.subn(r'\1=[REDACTED_COST]', cleaned)
        stats['costs_margins'] += n3

        cleaned, n4 = _EQUITY_SPLIT_RE.subn('[REDACTED_EQUITY]', cleaned)
        cleaned, n5 = _RIB_IBAN_RE.subn('[REDACTED_BANK]', cleaned)
        stats['bank_equity'] += n4 + n5

        def _phone_repl(match):
            raw = match.group(0)
            norm = normalize_digits_phone(raw)
            if allowed_phone_norm and norm == allowed_phone_norm:
                return f'+213••••••{norm[-2:]}' if len(norm) >= 4 else '[SELF_PHONE]'
            stats['pii'] += 1
            return '[REDACTED_PII_PHONE]'

        cleaned = _DZ_PHONE_RE.sub(_phone_repl, cleaned)
        cleaned, n6 = _EMAIL_RE.subn('[REDACTED_PII_EMAIL]', cleaned)
        stats['pii'] += n6
        return cleaned

    @api.model
    @api.private
    def _scrub_recursive(self, obj, stats, extra_sentinels=(), allowed_phone_norm=''):
        if isinstance(obj, dict):
            result = {}
            for key, val in obj.items():
                category = self._classify_sensitive_key(key)
                if category:
                    stats[category] += 1
                    # Strip sensitive key completely from external payload!
                    continue
                result[str(key)] = self._scrub_recursive(
                    val, stats, extra_sentinels=extra_sentinels, allowed_phone_norm=allowed_phone_norm
                )
            return result
        if isinstance(obj, (list, tuple)):
            return [
                self._scrub_recursive(
                    item, stats, extra_sentinels=extra_sentinels, allowed_phone_norm=allowed_phone_norm
                )
                for item in obj
            ]
        if isinstance(obj, str):
            return self._scrub_string(
                obj, stats, extra_sentinels=extra_sentinels, allowed_phone_norm=allowed_phone_norm
            )
        return obj

    @api.model
    @api.private
    def _scrub_payload(self, payload, extra_sentinels=(), context_phone=None):
        """AI-01 Zero-Trust server-side scrubber stripping secrets, costs, margins, bank, 60/40 equity, and PII."""
        stats = {
            'secrets': 0,
            'costs_margins': 0,
            'bank_equity': 0,
            'pii': 0,
        }
        allowed_phone_norm = normalize_digits_phone(context_phone) if context_phone else ''
        scrubbed = self._scrub_recursive(
            payload,
            stats,
            extra_sentinels=extra_sentinels,
            allowed_phone_norm=allowed_phone_norm,
        )
        stats['total_redacted'] = sum(stats.values())
        return scrubbed, stats

    @api.model
    @api.private
    def _scrub_for_cloud_egress(self, payload, company_id=None):
        """SEC5-L3 (Algerian Law 18-07): Pseudonymize partner names and drop cities/tracking before cloud LLM egress."""
        partner_map = []
        if company_id and 'res.partner' in self.env:
            co = self.env['res.company'].sudo().browse(int(company_id))
            co_name_low = (co.name or '').strip().lower() if co.exists() else ''
            partners = self.env['res.partner'].sudo().search([
                '|',
                ('company_id', '=', int(company_id)),
                ('company_id', '=', False),
            ], limit=500, order='id desc')
            seen_names = set()
            for p in partners:
                pname = str(p.name or '').strip()
                if len(pname) < 3 or pname.lower() == co_name_low:
                    continue
                low = pname.lower()
                if low in seen_names:
                    continue
                seen_names.add(low)
                partner_map.append((re.compile(re.escape(pname), re.IGNORECASE), f'Client #{p.id}'))
            # Longest names first to avoid partial substring collisions
            partner_map.sort(key=lambda item: len(item[0].pattern), reverse=True)

        stats = {'pseudonymized': 0, 'stripped': 0}

        def _walk(obj):
            if isinstance(obj, dict):
                out = {}
                for k, v in obj.items():
                    k_str = str(k)
                    k_low = k_str.strip().lower()
                    if k_low in _CLOUD_LAW1807_STRIP_KEYS:
                        stats['stripped'] += 1
                        continue
                    if k_low == 'partner_id' and isinstance(v, (list, tuple)) and len(v) >= 2:
                        try:
                            pid_int = int(v[0])
                        except (TypeError, ValueError):
                            pid_int = 0
                        out[k_str] = f'Client #{pid_int}' if pid_int > 0 else 'Client'
                        stats['pseudonymized'] += 1
                        continue
                    if k_low in _CLOUD_LAW1807_NAME_KEYS:
                        out[k_str] = 'Client'
                        stats['pseudonymized'] += 1
                        continue
                    out[k_str] = _walk(v)
                return out
            if isinstance(obj, (list, tuple)):
                return [_walk(item) for item in obj]
            if isinstance(obj, str):
                cleaned = obj
                for pat, repl in partner_map:
                    cleaned, n_rep = pat.subn(repl, cleaned)
                    if n_rep:
                        stats['pseudonymized'] += n_rep
                return cleaned
            return obj

        return _walk(payload), stats

    @api.model
    @api.private
    def _sanitize_for_log(self, text, extra_sentinels=()):
        """RC-4 safe sanitizer for audit logs, blocked attempts, and exception messages."""
        stats = {'secrets': 0, 'costs_margins': 0, 'bank_equity': 0, 'pii': 0}
        return self._scrub_string(str(text or ''), stats, extra_sentinels=extra_sentinels, allowed_phone_norm='')

    @api.model
    @api.private
    def _detect_prompt_injection(self, text):
        """P16-06: Detect prompt-injection, privilege escalation, or bulk-exfiltration attempts."""
        raw = str(text or '').strip()
        if not raw:
            return False, [], ''
        matched = []
        for cat, pattern in _INJECTION_RULES:
            if pattern.search(raw):
                matched.append(cat)
        if matched:
            return (
                True,
                matched,
                f"Blocked prompt-injection / unauthorized exfiltration attempt ({', '.join(matched)}).",
            )
        return False, [], ''

    @api.model
    @api.private
    def _detect_script(self, text):
        """AI-01: Detect Algerian Darja Arabic, Arabizi, French, or English script."""
        raw = str(text or '').strip()
        if not raw:
            return 'french'
        if _ARABIC_CHAR_RE.search(raw):
            return 'darja_arabic'

        lower = raw.lower()
        words = re.findall(r"[a-zA-Z0-9éèêëàâçôùûîïœ']+", lower)
        word_set = set(words)

        # Arabizi digit-in-word markers (excluding 3D/file/model tokens like 3d, 3mf, p1s, a4)
        arabizi_hits = 0
        for tok in words:
            if tok in _NON_ARABIZI_TECH_TOKENS:
                continue
            if _ARABIZI_DIGIT_WORD_RE.fullmatch(tok) and not tok.endswith('da') and not tok.endswith('dzd'):
                arabizi_hits += 2
            elif tok in _ARABIZI_VOCAB:
                arabizi_hits += 1

        if arabizi_hits >= 1:
            return 'arabizi'

        fr_score = len(word_set & _FRENCH_VOCAB)
        if _FRENCH_ACCENT_RE.search(lower):
            fr_score += 2
        en_score = len(word_set & _ENGLISH_VOCAB)

        if fr_score >= en_score and fr_score >= 1:
            return 'french'
        if en_score >= 1:
            return 'english'
        return 'french'
