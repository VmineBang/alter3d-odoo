from contextlib import contextmanager
import re

from odoo import SUPERUSER_ID, _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


_INTERNAL_PARTNER_TOKEN = object()


@contextmanager
def _internal_partner_creation_scope(cr):
    """Server-only cursor scope replacing client-forgeable partner context keys."""
    prev_depth = getattr(cr, '_alter3d_internal_partner_depth', 0)
    prev_token = getattr(cr, '_alter3d_internal_partner_token', None)
    cr._alter3d_internal_partner_depth = prev_depth + 1
    cr._alter3d_internal_partner_token = _INTERNAL_PARTNER_TOKEN
    try:
        yield
    finally:
        cr._alter3d_internal_partner_depth = prev_depth
        cr._alter3d_internal_partner_token = prev_token


def _in_internal_partner_creation_scope(env):
    return (
        getattr(env.cr, '_alter3d_internal_partner_depth', 0) > 0
        and getattr(env.cr, '_alter3d_internal_partner_token', None) is _INTERNAL_PARTNER_TOKEN
    )


_FIRST_SOURCE_SELECTION = [
    ('walk_in', 'Walk-In / Counter'),
    ('whatsapp', 'WhatsApp'),
    ('instagram', 'Instagram'),
    ('facebook', 'Facebook'),
    ('tiktok', 'TikTok'),
    ('phone', 'Phone Call'),
    ('referral', 'Referral'),
    ('b2b_outreach', 'B2B Outreach'),
    ('website', 'Website'),
    ('other', 'Other'),
]

_PHONE_DUP_TAG_SELECTION = [
    ('family', 'Secondary Contact'),
    ('same_company', 'Same Company'),
    ('shared_phone', 'Shared Line'),
]

_PARTNER_ROLE_SELECTION = [
    ('customer', 'Customer'),
    ('supplier', 'Supplier'),
    ('contact', 'Contact / Address'),
    ('internal', 'Internal / System'),
]

_CLIENT_PROFILE_SELECTION = [
    ('private', 'Particulier'),
    ('company', 'Société / Entreprise'),
    ('online_shop', 'Boutique en ligne'),
]

_LEGAL_UPPERCASE_ACRONYMS = frozenset({
    'SARL', 'EURL', 'SPA', 'SNC', 'ETS', 'EPIC', 'EPE',
})

_AR_TASHKEEL_RE = re.compile(r'[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640]')
_AR_SCRIPT_RE = re.compile(r'[\u0600-\u06FF]')

# Multi-word Algerian compound given names & patronymics
_DZ_AR_COMPOUND_MAP = {
    'عبد الرحمان': 'Abderrahmane',
    'عبد الرحمن': 'Abderrahmane',
    'عبد الله': 'Abdellah',
    'عبد القادر': 'Abdelkader',
    'عبد العزيز': 'Abdelaziz',
    'عبد الحميد': 'Abdelhamid',
    'عبد الحفيظ': 'Abdelhafid',
    'عبد المالك': 'Abdelmalek',
    'عبد المجيد': 'Abdelmadjid',
    'عبد الكريم': 'Abdelkrim',
    'عبد الرزاق': 'Abderrezak',
    'عبد الرؤوف': 'Abderraouf',
    'عبد النور': 'Abdennour',
    'عبد الحق': 'Abdelhak',
    'عبد الحكيم': 'Abdelhakim',
    'عبد الحليم': 'Abdelhalim',
    'عبد الغني': 'Abdelghani',
    'عبد الفتاح': 'Abdelfettah',
    'عبد اللطيف': 'Abdellatif',
    'عبد المؤمن': 'Abdelmoumen',
    'عبد الصمد': 'Abdessamed',
    'عبد السلام': 'Abdesselam',
    'عبد الوهاب': 'Abdelwahab',
    'بن علي': 'Benali',
    'بن عيسى': 'Benaissa',
    'بن يحيى': 'Benyahia',
    'بن موسى': 'Benmoussa',
    'بن احمد': 'Benahmed',
    'بن عمر': 'Benamar',
    'بن محمد': 'Benmohamed',
    'بن قاسم': 'Benkacem',
    'بن يوسف': 'Benyoucef',
    'بن زيان': 'Benziane',
    'بن سعيد': 'Bensaid',
    'بن الشيخ': 'Bencheikh',
    'بن تومي': 'Bentoumi',
    'بن براهيم': 'Benbrahim',
    'بن خدة': 'Benkhedda',
    'بن بلة': 'Benbella',
    'بن مهيدي': 'Benmhidi',
    'بن باديس': 'Benbadis',
    'بن ناصر': 'Bennacer',
    'بن عودة': 'Benaouda',
    'ايت احمد': 'Ait Ahmed',
    'ايت علي': 'Ait Ali',
    'ايت منصور': 'Ait Mansour',
    'اولاد علي': 'Ouled Ali',
    'سيدي محمد': 'Sidi Mohamed',
    'صلاح الدين': 'Salah Eddine',
    'نور الدين': 'Noureddine',
    'علاء الدين': 'Alaeddine',
    'سيف الدين': 'Seifeddine',
    'حسام الدين': 'Houssem Eddine',
    'تقي الدين': 'Takieddine',
    'عماد الدين': 'Imad Eddine',
    'خير الدين': 'Kheireddine',
    'شمس الدين': 'Chemseddine',
    'بدر الدين': 'Badreddine',
    'زين الدين': 'Zineddine',
    'نصر الدين': 'Nasreddine',
    'عز الدين': 'Azzeddine',
    'جمال الدين': 'Djamel Eddine',
    'فاطمة الزهراء': 'Fatima Zohra',
    'نور الهدى': 'Nour El Houda',
    'هبة الرحمان': 'Hibat Errahmane',
}

# 185+ Algerian first & last names mapped to standard Algerian civil-state French spelling
_DZ_AR_SINGLE_NAME_RAW = {
    'محمد': 'Mohamed',
    'أمين': 'Amine',
    'امين': 'Amine',
    'شامل': 'Chamil',
    'شاهين': 'Chahine',
    'شروات': 'Cherouat',
    'ياسين': 'Yacine',
    'يوسف': 'Youcef',
    'عبدالرحمان': 'Abderrahmane',
    'عبدالرحمن': 'Abderrahmane',
    'عبدالله': 'Abdellah',
    'عبدالقادر': 'Abdelkader',
    'عبدالعزيز': 'Abdelaziz',
    'عبدالحميد': 'Abdelhamid',
    'عبدالمالك': 'Abdelmalek',
    'عبدالنور': 'Abdennour',
    'عبدالرؤوف': 'Abderraouf',
    'عبدالصمد': 'Abdessamed',
    'عبدالوهاب': 'Abdelwahab',
    'خالد': 'Khaled',
    'بلال': 'Bilal',
    'أيوب': 'Ayoub',
    'ايوب': 'Ayoub',
    'سفيان': 'Sofiane',
    'وليد': 'Walid',
    'كريم': 'Karim',
    'مهدي': 'Mehdi',
    'حمزة': 'Hamza',
    'إسلام': 'Islam',
    'اسلام': 'Islam',
    'فاطمة': 'Fatima',
    'الزهراء': 'Zohra',
    'زهراء': 'Zohra',
    'زهرة': 'Zohra',
    'ياسمين': 'Yasmine',
    'ياسمينة': 'Yasmina',
    'مريم': 'Meriem',
    'سارة': 'Sara',
    'ساره': 'Sara',
    'بنعلي': 'Benali',
    'بوزيد': 'Bouzid',
    'منصوري': 'Mansouri',
    'منصور': 'Mansour',
    'سعيدي': 'Saidi',
    'سعيد': 'Said',
    'سعدي': 'Saadi',
    'حداد': 'Haddad',
    'عيساوي': 'Aissaoui',
    'عيسى': 'Aissa',
    'شريف': 'Cherif',
    'الشريف': 'Cherif',
    'شريفي': 'Cherifi',
    'بوضياف': 'Boudiaf',
    'بلقاسم': 'Belkacem',
    'بلقاسمي': 'Belkacemi',
    'أحمد': 'Ahmed',
    'احمد': 'Ahmed',
    'مراد': 'Mourad',
    'كمال': 'Kamel',
    'جمال': 'Djamel',
    'رشيد': 'Rachid',
    'فريد': 'Farid',
    'سمير': 'Samir',
    'نبيل': 'Nabil',
    'توفيق': 'Toufik',
    'رفيق': 'Rafik',
    'طارق': 'Tarek',
    'فيصل': 'Faycal',
    'لخضر': 'Lakhdar',
    'مختار': 'Mokhtar',
    'مختاري': 'Mokhtari',
    'مصطفى': 'Mustapha',
    'إبراهيم': 'Brahim',
    'ابراهيم': 'Brahim',
    'براهيم': 'Brahim',
    'إسماعيل': 'Ismail',
    'اسماعيل': 'Ismail',
    'سليمان': 'Slimane',
    'سليماني': 'Slimani',
    'عثمان': 'Othmane',
    'عثماني': 'Othmani',
    'عمر': 'Omar',
    'عماري': 'Amari',
    'علي': 'Ali',
    'علاوي': 'Allaoui',
    'حسن': 'Hassan',
    'حسان': 'Hassane',
    'حسين': 'Houcine',
    'حسني': 'Hassani',
    'رضا': 'Reda',
    'رياض': 'Riad',
    'رمزي': 'Ramzi',
    'زكرياء': 'Zakaria',
    'زكريا': 'Zakaria',
    'صهيب': 'Souhaib',
    'أنس': 'Anes',
    'انس': 'Anes',
    'إلياس': 'Ilyes',
    'الياس': 'Ilyes',
    'آدم': 'Adem',
    'ادم': 'Adem',
    'ريان': 'Rayan',
    'وسيم': 'Wassim',
    'نسيم': 'Nassim',
    'حكيم': 'Hakim',
    'سليم': 'Salim',
    'سالمي': 'Salmi',
    'حليم': 'Halim',
    'ندير': 'Nadir',
    'بشير': 'Bachir',
    'منير': 'Mounir',
    'زبير': 'Zoubir',
    'زهير': 'Zouhir',
    'قدور': 'Kaddour',
    'قادري': 'Kadri',
    'ميلود': 'Miloud',
    'جلول': 'Djelloul',
    'رابح': 'Rabah',
    'صالح': 'Salah',
    'صالحي': 'Salhi',
    'فاتح': 'Fateh',
    'فؤاد': 'Fouad',
    'معاذ': 'Mouad',
    'أسامة': 'Oussama',
    'اسامة': 'Oussama',
    'لقمان': 'Lokmane',
    'مروان': 'Merouane',
    'رضوان': 'Redouane',
    'عدلان': 'Adlane',
    'عماد': 'Imad',
    'زياد': 'Ziad',
    'جواد': 'Djawad',
    'عقبة': 'Okba',
    'طاهر': 'Tahar',
    'طاهري': 'Tahri',
    'عاشور': 'Achour',
    'عاشوري': 'Achouri',
    'محفوظ': 'Mahfoud',
    'مسعود': 'Messaoud',
    'مسعودي': 'Messaoudi',
    'عمران': 'Imrane',
    'عمراوي': 'Amraoui',
    'يدير': 'Idir',
    'أمازيغ': 'Amazigh',
    'مقران': 'Mokrane',
    'أرزقي': 'Arezki',
    'ارزقي': 'Arezki',
    'عميروش': 'Amirouche',
    'خديجة': 'Khadidja',
    'عائشة': 'Aicha',
    'سميرة': 'Samira',
    'نبيلة': 'Nabila',
    'جميلة': 'Djamila',
    'فضيلة': 'Fadila',
    'وسيلة': 'Wassila',
    'دليلة': 'Dalila',
    'حسيبة': 'Hassiba',
    'صليحة': 'Saliha',
    'فتيحة': 'Fatiha',
    'مليكة': 'Malika',
    'زكية': 'Zakia',
    'سليمة': 'Salima',
    'حليمة': 'Halima',
    'كريمة': 'Karima',
    'نعيمة': 'Naima',
    'غنية': 'Ghania',
    'ثريا': 'Soraya',
    'صبرينة': 'Sabrina',
    'نسرين': 'Nesrine',
    'نريمان': 'Narimane',
    'إيمان': 'Imane',
    'ايمان': 'Imane',
    'إيناس': 'Ines',
    'ايناس': 'Ines',
    'أمل': 'Amel',
    'امل': 'Amel',
    'آمال': 'Amel',
    'منال': 'Manel',
    'نهال': 'Nihel',
    'نوال': 'Nawal',
    'سهام': 'Sihem',
    'إلهام': 'Ilhem',
    'الهام': 'Ilhem',
    'إكرام': 'Ikram',
    'اكرام': 'Ikram',
    'أحلام': 'Ahlem',
    'احلام': 'Ahlem',
    'أسماء': 'Asma',
    'اسماء': 'Asma',
    'شيماء': 'Chaima',
    'صفاء': 'Safa',
    'مروة': 'Maroua',
    'هاجر': 'Hadjer',
    'هدى': 'Houda',
    'ندى': 'Nada',
    'سلمى': 'Salma',
    'ليلى': 'Leila',
    'لينة': 'Lina',
    'لينا': 'Lina',
    'رانيا': 'Rania',
    'كنزة': 'Kenza',
    'كهينة': 'Kahina',
    'تينهينان': 'Tinhinane',
    'سعاد': 'Souad',
    'وداد': 'Widad',
    'حنان': 'Hanane',
    'جنان': 'Djinane',
    'بشرى': 'Bouchra',
    'يسرى': 'Yousra',
    'أمينة': 'Amina',
    'امينة': 'Amina',
    'يمينة': 'Yamina',
    'سمية': 'Soumia',
    'رقية': 'Rokia',
    'حفصة': 'Hafsa',
    'زينب': 'Zineb',
    'كلثوم': 'Keltoum',
    'وردة': 'Ouarda',
    'سهيلة': 'Souhila',
    'آسيا': 'Assia',
    'اسيا': 'Assia',
    'دنيا': 'Dounia',
    'سيرين': 'Sirine',
    'ماريا': 'Maria',
    'حورية': 'Houria',
    'فوزية': 'Fouzia',
    'بومدين': 'Boumediene',
    'بوقرة': 'Bougherra',
    'بوزيان': 'Bouziane',
    'بوعلام': 'Boualem',
    'بوشامة': 'Bouchama',
    'بوحفص': 'Bouhafs',
    'بومعزة': 'Boumaaza',
    'بودربالة': 'Bouderbala',
    'بوخاري': 'Boukhari',
    'بوعزيز': 'Bouaziz',
    'بلعيد': 'Belaid',
    'بلحاج': 'Belhadj',
    'بلعربي': 'Belarbi',
    'بلعباس': 'Belabbas',
    'بلخير': 'Belkheir',
    'زروقي': 'Zerrouki',
    'زروال': 'Zeroual',
    'مزيان': 'Meziane',
    'محرز': 'Mahrez',
    'بلايلي': 'Belaili',
    'بونجاح': 'Bounedjah',
    'رحماني': 'Rahmani',
    'حماني': 'Hamani',
    'مباركي': 'Mebarki',
    'مخلوفي': 'Makhloufi',
    'خليفي': 'Khelifi',
    'يحياوي': 'Yahiaoui',
    'يحيى': 'Yahia',
    'موسى': 'Moussa',
    'موساوي': 'Moussaoui',
    'ناصري': 'Nasri',
    'ناصر': 'Nacer',
    'حمزاوي': 'Hamzaoui',
    'زواوي': 'Zouaoui',
    'صحراوي': 'Sahraoui',
    'لعريبي': 'Laribi',
    'العربي': 'Larbi',
    'لعربي': 'Larbi',
    'شيخ': 'Cheikh',
    'الشيخ': 'Cheikh',
    'حاج': 'Hadj',
    'الحاج': 'Hadj',
    'خوجة': 'Khodja',
    'قاسمي': 'Kacemi',
    'مداني': 'Madani',
    'تومي': 'Toumi',
    'هاشمي': 'Hachemi',
    'غزالي': 'Ghazali',
    'عباسي': 'Abbassi',
    'إدريسي': 'Idrissi',
    'ادريسي': 'Idrissi',
    'إدريس': 'Idriss',
    'طيبي': 'Taibi',
    'مرابط': 'Merabet',
    'مرابطي': 'Merabti',
    'زيتوني': 'Zitouni',
    'بختي': 'Bakhti',
    'فرحات': 'Ferhat',
    'فرحاتي': 'Ferhati',
    'سعداوي': 'Saadaoui',
    'خلفاوي': 'Khelfaoui',
}


def _normalize_ar_lookup_token(token):
    if not token:
        return ''
    cleaned = _AR_TASHKEEL_RE.sub('', token.strip())
    cleaned = (
        cleaned
        .replace('أ', 'ا')
        .replace('إ', 'ا')
        .replace('آ', 'ا')
        .replace('ٱ', 'ا')
        .replace('ـ', '')
    )
    return cleaned


_DZ_AR_SINGLE_NAME_NORM = {
    _normalize_ar_lookup_token(k): v for k, v in _DZ_AR_SINGLE_NAME_RAW.items()
}
_DZ_AR_COMPOUND_NORM = {
    ' '.join(_normalize_ar_lookup_token(p) for p in k.split()): v
    for k, v in _DZ_AR_COMPOUND_MAP.items()
}

_AR_PHONETIC_CHAR_MAP = {
    'ش': 'ch',
    'خ': 'kh',
    'غ': 'gh',
    'ق': 'k',
    'ع': 'a',
    'ج': 'dj',
    'ث': 'th',
    'ذ': 'dh',
    'ظ': 'dh',
    'ض': 'd',
    'ط': 't',
    'ص': 's',
    'ح': 'h',
    'ه': 'h',
    'ة': 'a',
    'ف': 'f',
    'ب': 'b',
    'ت': 't',
    'د': 'd',
    'ر': 'r',
    'ز': 'z',
    'س': 's',
    'ك': 'k',
    'ل': 'l',
    'م': 'm',
    'ن': 'n',
    'و': 'ou',
    'ي': 'i',
    'ى': 'a',
    'ا': 'a',
    'أ': 'a',
    'إ': 'i',
    'آ': 'a',
    'ٱ': 'a',
    'ؤ': 'ou',
    'ئ': 'i',
    'ء': '',
}


def _phonetic_ar_word_to_dz_french(ar_word):
    word = _AR_TASHKEEL_RE.sub('', (ar_word or '').strip())
    if not word:
        return ''
    norm = _normalize_ar_lookup_token(word)
    if norm in _DZ_AR_SINGLE_NAME_NORM:
        return _DZ_AR_SINGLE_NAME_NORM[norm]
    if word.startswith('ال') and len(word) > 2:
        stem = word[2:]
        stem_norm = _normalize_ar_lookup_token(stem)
        if stem_norm in _DZ_AR_SINGLE_NAME_NORM:
            return _DZ_AR_SINGLE_NAME_NORM[stem_norm]
        return f'El {_phonetic_ar_word_to_dz_french(stem)}'
    out = []
    length = len(word)
    for idx, ch in enumerate(word):
        if ch == 'و' and idx == 0 and length > 1:
            out.append('w')
        elif ch == 'ي' and idx == 0 and length > 1:
            out.append('y')
        elif ch == 'ي' and idx == length - 1 and idx > 0 and word[idx - 1] == 'و':
            out.append('i')
        elif ch in _AR_PHONETIC_CHAR_MAP:
            out.append(_AR_PHONETIC_CHAR_MAP[ch])
        else:
            out.append(ch)
    latin = ''.join(out)
    latin = re.sub(r'a{2,}', 'a', latin)
    latin = re.sub(r'i{2,}', 'i', latin)
    latin = re.sub(r'(?:ou){2,}', 'ou', latin)
    return latin


def _title_case_french_token(token):
    if not token:
        return ''
    alpha_clean = re.sub(r'[^A-Za-z]', '', token).upper()
    if alpha_clean in _LEGAL_UPPERCASE_ACRONYMS and len(alpha_clean) == len(token.strip('.')):
        return alpha_clean
    parts = re.split(r"([\-'])", token)
    formatted = []
    for part in parts:
        if part in ('-', "'"):
            formatted.append(part)
            continue
        if not part:
            continue
        up = part.upper()
        if up in _LEGAL_UPPERCASE_ACRONYMS:
            formatted.append(up)
        else:
            formatted.append(part[0].upper() + part[1:].lower())
    return ''.join(formatted)


def transliterate_dz_name_to_french_title(raw_text):
    """Convert Algerian Arabic or mixed/Latin name input to clean French Title Case."""
    if not raw_text or not isinstance(raw_text, str):
        return ''
    cleaned = re.sub(r'[\x00-\x1f\x7f]', ' ', raw_text)
    cleaned = _AR_TASHKEEL_RE.sub('', cleaned)
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    if not cleaned:
        return ''

    raw_tokens = cleaned.split(' ')
    norm_tokens = [_normalize_ar_lookup_token(tok) for tok in raw_tokens]
    result_words = []
    idx = 0
    total = len(raw_tokens)
    while idx < total:
        if idx + 1 < total:
            pair_key = f'{norm_tokens[idx]} {norm_tokens[idx + 1]}'
            if pair_key in _DZ_AR_COMPOUND_NORM:
                result_words.extend(_DZ_AR_COMPOUND_NORM[pair_key].split(' '))
                idx += 2
                continue
        tok = raw_tokens[idx]
        norm_tok = norm_tokens[idx]
        if norm_tok in _DZ_AR_SINGLE_NAME_NORM:
            result_words.extend(_DZ_AR_SINGLE_NAME_NORM[norm_tok].split(' '))
        elif _AR_SCRIPT_RE.search(tok):
            result_words.extend(_phonetic_ar_word_to_dz_french(tok).split(' '))
        else:
            result_words.append(tok)
        idx += 1

    titled = [_title_case_french_token(w) for w in result_words if w]
    return re.sub(r'\s+', ' ', ' '.join(titled)).strip()


class ResCompany(models.Model):
    _inherit = 'res.company'

    @api.model_create_multi
    def create(self, vals_list):
        with _internal_partner_creation_scope(self.env.cr):
            return super().create(vals_list)


class ResUsers(models.Model):
    _inherit = 'res.users'

    @api.model_create_multi
    def create(self, vals_list):
        with _internal_partner_creation_scope(self.env.cr):
            return super().create(vals_list)


class ResPartner(models.Model):
    """Phase 2: Company-isolated Customers, Suppliers, Contacts & Addresses (OD-02, R-03..R-05, R-14)."""

    _inherit = 'res.partner'
    _check_company_auto = True

    alter3d_partner_role = fields.Selection(
        selection=_PARTNER_ROLE_SELECTION,
        string='ALTER3D Partner Role',
        required=True,
        default='customer',
        index=True,
        tracking=True,
        help='OD-02: Strict separation between Customer and Supplier records per company.',
    )
    alter3d_phone_normalized = fields.Char(
        string='Normalized Phone',
        compute='_compute_alter3d_phone_normalized',
        store=True,
        index=True,
        copy=False,
    )
    alter3d_phone_dup_tag = fields.Selection(
        selection=_PHONE_DUP_TAG_SELECTION,
        string='Duplicate Phone Relationship',
        tracking=True,
        copy=False,
    )
    alter3d_phone_dup_tagged_by = fields.Many2one(
        'res.users',
        string='Phone Tag Recorded By',
        readonly=True,
        copy=False,
    )
    alter3d_phone_dup_tagged_at = fields.Datetime(
        string='Phone Tag Recorded At',
        readonly=True,
        copy=False,
    )
    alter3d_has_phone_duplicate = fields.Boolean(
        string='Has Duplicate Phone',
        compute='_compute_phone_duplicate_warning',
    )
    alter3d_duplicate_phone_partner_id = fields.Many2one(
        'res.partner',
        string='Matching Phone Customer',
        compute='_compute_phone_duplicate_warning',
    )
    alter3d_phone_warning = fields.Char(
        string='Phone Warning',
        compute='_compute_phone_duplicate_warning',
    )
    alter3d_supplier_name_warning = fields.Char(
        string='Supplier Name Warning',
        compute='_compute_supplier_name_warning',
    )
    alter3d_first_source = fields.Selection(
        selection=_FIRST_SOURCE_SELECTION,
        string='First Acquisition Source',
        tracking=True,
    )
    alter3d_name_ar = fields.Char(
        string='Nom en arabe (origine)',
        copy=False,
        tracking=True,
    )
    alter3d_client_profile = fields.Selection(
        selection=_CLIENT_PROFILE_SELECTION,
        string='Profil client',
        default='private',
        tracking=True,
    )
    alter3d_rc = fields.Char(string='RC (Registre Commerce)', copy=False)
    alter3d_nif = fields.Char(string='NIF (Tax ID)', copy=False)
    alter3d_nis = fields.Char(string='NIS', copy=False)
    alter3d_ai = fields.Char(string="Article d'Imposition (AI)", copy=False)
    alter3d_vat_normalized = fields.Char(
        string='Normalized Tax ID / NIF',
        compute='_compute_alter3d_vat_normalized',
        store=True,
        index=True,
        copy=False,
    )
    alter3d_is_trusted_b2b = fields.Boolean(
        string='Trusted B2B Client',
        default=False,
        tracking=True,
    )
    alter3d_credit_limit_dzd = fields.Monetary(
        string='Credit Limit (DZD)',
        currency_field='currency_id',
        default=0.0,
        tracking=True,
    )
    alter3d_credit_hold = fields.Boolean(
        string='Credit Hold',
        default=False,
        tracking=True,
    )
    alter3d_transaction_count = fields.Integer(
        string='Transaction Count',
        compute='_compute_alter3d_has_transactions',
    )
    alter3d_has_transactions = fields.Boolean(
        string='Locked by Transactions',
        compute='_compute_alter3d_has_transactions',
    )
    alter3d_avatar_initials = fields.Char(
        string='Initials',
        compute='_compute_alter3d_kanban_summary',
    )
    alter3d_next_activity_summary = fields.Char(
        string='Next Activity',
        compute='_compute_alter3d_kanban_summary',
    )

    @api.depends('name', 'display_name')
    def _compute_alter3d_kanban_summary(self):
        user = self.env.user
        can_see_partner_activity = bool(
            self.env.su
            or (
                user
                and (
                    user.has_group('alter3d_security.group_alter3d_owner')
                    or user.has_group('alter3d_security.group_alter3d_manager')
                    or user.has_group('alter3d_security.group_alter3d_sales')
                    or user.has_group('alter3d_security.group_alter3d_finance')
                )
            )
        )
        for partner in self:
            raw_name = (partner.name or partner.display_name or '').strip()
            clean_words = [
                w for w in re.split(r'[\s\-_/]+', re.sub(r'\(.*?\)', '', raw_name))
                if w and w[0].isalnum()
            ]
            if len(clean_words) >= 2:
                initials = (clean_words[0][0] + clean_words[1][0]).upper()
            elif len(clean_words) == 1:
                initials = clean_words[0][:2].upper()
            else:
                initials = 'A'
            partner.alter3d_avatar_initials = initials
            act_summary = False
            if can_see_partner_activity and 'activity_ids' in partner._fields:
                try:
                    own_acts = partner.activity_ids.filtered(lambda a: a.user_id == user)
                    if own_acts:
                        first_act = own_acts[0]
                        act_summary = (
                            first_act.summary
                            or (first_act.activity_type_id.name if first_act.activity_type_id else False)
                            or _('Follow up')
                        )
                except AccessError:
                    act_summary = False
            partner.alter3d_next_activity_summary = act_summary

    @api.model
    @api.private
    def _normalize_dz_phone(self, phone_str):
        """Normalize Algerian/international phone strings for duplicate comparison."""
        if not phone_str or not isinstance(phone_str, str):
            return False
        raw = phone_str.strip()
        if not raw:
            return False
        digits = re.sub(r'\D', '', raw)
        if not digits:
            return False
        if digits.startswith('00213') and len(digits) >= 14:
            digits = '0' + digits[5:]
        elif digits.startswith('213') and len(digits) == 12:
            digits = '0' + digits[3:]
        elif len(digits) == 9 and digits[0] in ('5', '6', '7'):
            digits = '0' + digits
        return digits

    @api.model
    @api.private
    def _normalize_tax_id(self, value):
        """Normalize NIF/VAT alphanumeric strings for per-company uniqueness."""
        if not value or not isinstance(value, str):
            return False
        cleaned = re.sub(r'[^A-Za-z0-9]', '', value).upper()
        if not cleaned or cleaned == '/':
            return False
        return cleaned

    @api.depends('phone')
    def _compute_alter3d_phone_normalized(self):
        for partner in self:
            partner.alter3d_phone_normalized = self._normalize_dz_phone(partner.phone)

    @api.depends('vat', 'alter3d_nif')
    def _compute_alter3d_vat_normalized(self):
        for partner in self:
            partner.alter3d_vat_normalized = (
                self._normalize_tax_id(partner.alter3d_nif)
                or self._normalize_tax_id(partner.vat)
            )

    @api.depends('alter3d_phone_normalized', 'phone', 'company_id', 'alter3d_partner_role', 'parent_id')
    def _compute_phone_duplicate_warning(self):
        Partner = self.env['res.partner']
        for partner in self:
            partner.alter3d_has_phone_duplicate = False
            partner.alter3d_duplicate_phone_partner_id = False
            partner.alter3d_phone_warning = False

            norm = partner.alter3d_phone_normalized or self._normalize_dz_phone(partner.phone)
            eff_role = partner._get_effective_commercial_role()
            company = partner.company_id or partner.parent_id.company_id
            if not norm or not company or eff_role != 'customer':
                continue

            domain = [
                ('company_id', '=', company.id),
                ('alter3d_phone_normalized', '=', norm),
                ('alter3d_partner_role', 'in', ('customer', 'contact')),
                ('active', '=', True),
            ]
            origin_id = partner._origin.id if partner._origin else partner.id
            if isinstance(origin_id, int):
                domain.append(('id', '!=', origin_id))
            matches = Partner.sudo().search(domain, order='id asc')
            customer_matches = matches.filtered(lambda m: m._get_effective_commercial_role() == 'customer')
            if not customer_matches:
                continue

            match = customer_matches[0]
            partner.alter3d_has_phone_duplicate = True
            # V-D8 / RC-4: Only reveal matching customer identity if current user can read it.
            readable_match = Partner.search([('id', '=', match.id)], limit=1)
            if readable_match:
                partner.alter3d_duplicate_phone_partner_id = readable_match.id
                match_company = Partner.search(
                    [('id', '=', readable_match.parent_id.id)], limit=1
                ) if readable_match.parent_id else Partner.browse()
                if match_company:
                    partner.alter3d_phone_warning = _(
                        'Phone number already used by %(name)s (%(company)s).'
                    ) % {'name': readable_match.name or readable_match.display_name, 'company': match_company.name}
                else:
                    partner.alter3d_phone_warning = _(
                        'Phone number already used by %(name)s.'
                    ) % {'name': readable_match.name or readable_match.display_name}
            else:
                partner.alter3d_phone_warning = _(
                    'Phone number already used in this company. Choose a relationship tag.'
                )

    @api.depends('name', 'company_id', 'alter3d_partner_role')
    def _compute_supplier_name_warning(self):
        for partner in self:
            partner.alter3d_supplier_name_warning = False
            if partner.alter3d_partner_role != 'supplier' or not partner.name or not partner.company_id:
                continue
            domain = [
                ('company_id', '=', partner.company_id.id),
                ('alter3d_partner_role', '=', 'supplier'),
                ('name', '=ilike', partner.name.strip()),
            ]
            origin_id = partner._origin.id if partner._origin else partner.id
            if isinstance(origin_id, int):
                domain.append(('id', '!=', origin_id))
            dup = self.env['res.partner'].search(domain, limit=1)
            if dup:
                partner.alter3d_supplier_name_warning = _(
                    '⚠️ Another supplier in this company shares the name "%(name)s".'
                ) % {'name': dup.display_name}

    @api.private
    def _get_effective_commercial_role(self):
        """Resolve effective OD-02 role for a partner or child contact/address."""
        self.ensure_one()
        cur = self.sudo()
        seen = set()
        while cur and cur.id not in seen:
            seen.add(cur.id)
            if cur.alter3d_partner_role in ('customer', 'supplier', 'internal'):
                return cur.alter3d_partner_role
            if cur.parent_id:
                cur = cur.parent_id
            else:
                break
        if self.sudo().supplier_rank > 0 and self.sudo().customer_rank == 0:
            return 'supplier'
        return 'customer'

    @api.model
    @api.private
    def _get_transaction_check_specs(self):
        """Extensible list of (model_name, partner_field) checked for R-05 lock."""
        return [
            ('sale.order', 'partner_id'),
            ('purchase.order', 'partner_id'),
            ('account.move', 'partner_id'),
            ('stock.picking', 'partner_id'),
        ]

    @api.private
    def _count_partner_transactions(self):
        """Return number of persisted commercial/stock/accounting transactions for R-05."""
        self.ensure_one()
        partner_ids = [self.id] + self.sudo().child_ids.ids
        total = 0
        for model_name, field_name in self._get_transaction_check_specs():
            if model_name not in self.env:
                continue
            Model = self.env[model_name].sudo()
            domain = [(field_name, 'in', partner_ids)]
            if model_name == 'account.move':
                domain.append(('move_type', '!=', 'entry'))
            total += Model.search_count(domain)
        if 'stock.move' in self.env:
            total += self.env['stock.move'].sudo().search_count([
                ('partner_id', 'in', partner_ids),
            ])
        if 'stock.quant' in self.env:
            total += self.env['stock.quant'].sudo().search_count([
                ('owner_id', 'in', partner_ids),
            ])
        return total

    @api.private
    def _has_business_transactions(self):
        self.ensure_one()
        return self._count_partner_transactions() > 0

    def _compute_alter3d_has_transactions(self):
        for partner in self:
            if not isinstance(partner.id, int):
                partner.alter3d_transaction_count = 0
                partner.alter3d_has_transactions = False
                continue
            cnt = partner._count_partner_transactions()
            partner.alter3d_transaction_count = cnt
            partner.alter3d_has_transactions = cnt > 0

    @api.model
    @api.private
    def _is_system_actor(self):
        if self.env.su or self.env.uid == SUPERUSER_ID:
            return True
        return self.env.user.has_group('base.group_system')

    @api.model
    @api.private
    def _infer_partner_role_from_vals(self, vals):
        ctx = self.env.context
        if _in_internal_partner_creation_scope(self.env):
            return 'internal'
        if (
            self.env.su
            and 'alter3d_partner_role' not in vals
            and vals.get('company_id') is False
            and not vals.get('supplier_rank')
            and not vals.get('customer_rank')
            and not vals.get('parent_id')
        ):
            return 'internal'
        if vals.get('alter3d_partner_role'):
            return vals['alter3d_partner_role']
        if vals.get('parent_id'):
            return 'contact'
        if ctx.get('default_alter3d_partner_role'):
            return ctx['default_alter3d_partner_role']
        if ctx.get('res_partner_search_mode') == 'supplier' or (vals.get('supplier_rank') or 0) > 0:
            return 'supplier'
        if ctx.get('res_partner_search_mode') == 'customer' or (vals.get('customer_rank') or 0) > 0:
            return 'customer'
        if vals.get('partner_share') is False:
            return 'internal'
        if self.env.user.has_group('alter3d_security.group_alter3d_purchasing') and not self.env.user.has_group('alter3d_security.group_alter3d_sales'):
            return 'supplier'
        return 'customer'

    @api.private
    def _assert_partner_role_access(self, operation, target_role=None, company_id=None):
        """OD-02: Enforce strict role separation between Sales (Customers) and Purchasing (Suppliers)."""
        if self._is_system_actor():
            return True
        user = self.env.user
        role = target_role or self._get_effective_commercial_role()

        if company_id:
            if company_id not in user.company_ids.ids or company_id not in self.env.companies.ids:
                raise AccessError(_('Partner owning company is outside your granted companies.'))

        if role == 'internal':
            # Users may update only non-security self profile fields on their own user partner.
            if operation == 'write' and len(self) == 1 and self.id == user.partner_id.id:
                return True
            raise AccessError(_('Only system administrators may create or modify internal system partners.'))

        if user.has_group('alter3d_security.group_alter3d_owner') or user.has_group('alter3d_security.group_alter3d_manager'):
            return True

        if role == 'customer':
            if user.has_group('alter3d_security.group_alter3d_sales'):
                return True
            if operation == 'read' and (
                user.has_group('alter3d_security.group_alter3d_finance')
                or user.has_group('alter3d_security.group_alter3d_shipping')
                or user.has_group('alter3d_security.group_alter3d_reporting')
            ):
                return True
            raise AccessError(_('OD-02: Your role does not have %(op)s access to Customer records.') % {'op': operation})

        if role == 'supplier':
            if user.has_group('alter3d_security.group_alter3d_purchasing'):
                return True
            if operation == 'read' and (
                user.has_group('alter3d_security.group_alter3d_finance')
                or user.has_group('alter3d_security.group_alter3d_warehouse')
                or user.has_group('alter3d_security.group_alter3d_partner')
                or user.has_group('alter3d_security.group_alter3d_reporting')
            ):
                return True
            raise AccessError(_('OD-02: Your role does not have %(op)s access to Supplier records.') % {'op': operation})

        raise AccessError(_('Access denied for partner role operation.'))

    @api.constrains('company_id', 'parent_id', 'alter3d_partner_role', 'customer_rank', 'supplier_rank', 'alter3d_vat_normalized')
    def _check_alter3d_partner_constraints(self):
        if not self.env.registry.ready:
            return
        for partner in self.sudo():
            if partner.alter3d_partner_role == 'internal':
                continue
            if not partner.company_id:
                raise ValidationError(_('Owning company is mandatory for all Customer, Supplier, and Contact records (R-04).'))
            if partner.parent_id:
                if not partner.parent_id.company_id or partner.parent_id.company_id.id != partner.company_id.id:
                    raise ValidationError(_(
                        'R-04: Contact/Address owning company must match its parent record company.'
                    ))
                parent_role = partner.parent_id._get_effective_commercial_role()
                if partner.alter3d_partner_role in ('customer', 'supplier') and partner.alter3d_partner_role != parent_role:
                    raise ValidationError(_(
                        'OD-02: Child contact role cannot conflict with its parent commercial partner role.'
                    ))
            if partner.alter3d_partner_role == 'customer' and partner.supplier_rank > 0:
                raise ValidationError(_('OD-02: A Customer record cannot also act as a Supplier. Create a separate Supplier record.'))
            if partner.alter3d_partner_role == 'supplier' and partner.customer_rank > 0:
                raise ValidationError(_('OD-02: A Supplier record cannot also act as a Customer. Create a separate Customer record.'))
            if partner.alter3d_credit_limit_dzd < 0:
                raise ValidationError(_('B2B Credit Limit cannot be negative.'))

            # PD-3: Unique normalized tax ID per company for Suppliers.
            if partner.alter3d_partner_role == 'supplier' and partner.alter3d_vat_normalized:
                dup_sup = self.env['res.partner'].sudo().search_count([
                    ('company_id', '=', partner.company_id.id),
                    ('alter3d_partner_role', '=', 'supplier'),
                    ('alter3d_vat_normalized', '=', partner.alter3d_vat_normalized),
                    ('id', '!=', partner.id),
                ])
                if dup_sup:
                    raise ValidationError(_(
                        'PD-3: A Supplier with the same normalized Tax ID / NIF already exists in this company.'
                    ))

    @api.model_create_multi
    def create(self, vals_list):
        seq_sudo = self.env['ir.sequence'].sudo()
        is_install = not self.env.registry.ready
        prepared = []
        for vals in vals_list:
            v = dict(vals)
            role = self._infer_partner_role_from_vals(v)
            v['alter3d_partner_role'] = role

            if role != 'internal':
                if 'company_id' in v and not v['company_id']:
                    raise ValidationError(_('Owning company is mandatory for Customer, Supplier, and Contact records (R-04).'))
                if v.get('parent_id') and 'company_id' not in v:
                    parent = self.env['res.partner'].sudo().browse(v['parent_id'])
                    if not parent.company_id:
                        raise ValidationError(_('Parent partner must have an owning company.'))
                    v['company_id'] = parent.company_id.id
                elif not v.get('company_id'):
                    v['company_id'] = self.env.company.id
                if not v.get('company_id'):
                    raise ValidationError(_('Owning company is mandatory for Customer, Supplier, and Contact records.'))

                eff_role = role
                if role == 'contact' and v.get('parent_id'):
                    eff_role = self.env['res.partner'].sudo().browse(v['parent_id'])._get_effective_commercial_role()

                if not is_install:
                    self._assert_partner_role_access('create', target_role=eff_role, company_id=v['company_id'])

                # Enforce B2B credit limit modification rules on create
                if (v.get('alter3d_is_trusted_b2b') or (v.get('alter3d_credit_limit_dzd') or 0.0) > 0.0) and not self._is_system_actor():
                    user = self.env.user
                    if not (
                        user.has_group('alter3d_security.group_alter3d_owner')
                        or user.has_group('alter3d_security.group_alter3d_manager')
                        or user.has_group('alter3d_security.group_alter3d_finance')
                    ):
                        raise AccessError(_('R-14: Only Owner, Manager, or Finance can configure Trusted B2B credit limits.'))

                if eff_role == 'customer' and role == 'customer':
                    if (v.get('supplier_rank') or 0) > 0:
                        raise ValidationError(_('OD-02: Cannot mix supplier_rank onto a Customer record.'))
                    v.setdefault('customer_rank', 1)
                    v['supplier_rank'] = 0
                elif eff_role == 'supplier' and role == 'supplier':
                    if (v.get('customer_rank') or 0) > 0:
                        raise ValidationError(_('OD-02: Cannot mix customer_rank onto a Supplier record.'))
                    v.setdefault('supplier_rank', 1)
                    v['customer_rank'] = 0

                if role in ('customer', 'supplier') and not v.get('ref'):
                    seq_code = 'alter3d.customer.ref' if role == 'customer' else 'alter3d.supplier.ref'
                    next_num = seq_sudo.next_by_code(seq_code) or '0001'
                    prefix = 'CUST' if role == 'customer' else 'SUP'
                    v['ref'] = f"{prefix}-{v['company_id']}-{next_num}"

                if v.get('alter3d_phone_dup_tag'):
                    v['alter3d_phone_dup_tagged_by'] = self.env.uid
                    v['alter3d_phone_dup_tagged_at'] = fields.Datetime.now()
            else:
                if not is_install and not self._is_system_actor() and not _in_internal_partner_creation_scope(self.env):
                    raise AccessError(_('Only system administrators may create internal system partners.'))

            prepared.append(v)

        records = super().create(prepared)
        records._check_unique_company_ref()

        if not is_install:
            for rec in records:
                if rec.alter3d_partner_role in ('customer', 'contact') and rec.alter3d_phone_dup_tag:
                    rec._log_phone_dup_tag_audit(rec.alter3d_phone_dup_tag)
        return records

    def write(self, vals):
        is_install = not self.env.registry.ready
        if not is_install and not self._is_system_actor():
            for rec in self:
                target_company_id = vals.get('company_id') or rec.company_id.id
                rec._assert_partner_role_access('write', company_id=target_company_id if rec.alter3d_partner_role != 'internal' else None)

                # R-05: Lock company_id, ref, and role once any transaction exists.
                if rec.alter3d_partner_role != 'internal' and rec._has_business_transactions():
                    if 'company_id' in vals and vals['company_id'] != rec.company_id.id:
                        raise ValidationError(_('R-05: Company is permanently locked once this partner has transactions.'))
                    if 'ref' in vals and (vals['ref'] or '') != (rec.ref or ''):
                        raise ValidationError(_('R-05: Internal reference code is permanently locked once this partner has transactions.'))
                    if 'alter3d_partner_role' in vals and vals['alter3d_partner_role'] != rec.alter3d_partner_role:
                        raise ValidationError(_('R-05: Partner role cannot change once transactions exist.'))

                # R-14: Guard B2B credit fields & Owner-only hold release
                if any(f in vals for f in ('alter3d_is_trusted_b2b', 'alter3d_credit_limit_dzd')):
                    user = self.env.user
                    if not (
                        user.has_group('alter3d_security.group_alter3d_owner')
                        or user.has_group('alter3d_security.group_alter3d_manager')
                        or user.has_group('alter3d_security.group_alter3d_finance')
                    ):
                        raise AccessError(_('R-14: Only Owner, Manager, or Finance can modify B2B trust/credit limit.'))
                if 'alter3d_credit_hold' in vals and vals['alter3d_credit_hold'] is False and rec.alter3d_credit_hold:
                    self.env['alter3d.security.settings']._assert_operational_owner(rec.company_id)

        if 'alter3d_partner_role' in vals and vals['alter3d_partner_role'] == 'internal' and not is_install and not self._is_system_actor():
            raise AccessError(_('Only system administrators may assign internal partner role.'))

        # Keep rank consistent when role changes on 0-tx draft
        write_vals = dict(vals)
        if write_vals.get('alter3d_partner_role') == 'customer':
            write_vals.setdefault('customer_rank', 1)
            write_vals['supplier_rank'] = 0
        elif write_vals.get('alter3d_partner_role') == 'supplier':
            write_vals.setdefault('supplier_rank', 1)
            write_vals['customer_rank'] = 0
        if write_vals.get('alter3d_phone_dup_tag'):
            write_vals['alter3d_phone_dup_tagged_by'] = self.env.uid
            write_vals['alter3d_phone_dup_tagged_at'] = fields.Datetime.now()

        res = super().write(write_vals)
        self._check_unique_company_ref()

        if not is_install and write_vals.get('alter3d_phone_dup_tag'):
            for rec in self:
                if rec._get_effective_commercial_role() == 'customer':
                    rec._log_phone_dup_tag_audit(write_vals['alter3d_phone_dup_tag'])
        return res

    def unlink(self):
        if not self._is_system_actor():
            for rec in self:
                rec._assert_partner_role_access('unlink', company_id=rec.company_id.id if rec.alter3d_partner_role != 'internal' else None)
                if rec.alter3d_partner_role == 'internal':
                    raise AccessError(_('Internal system partners cannot be deleted.'))
                if rec._has_business_transactions():
                    raise ValidationError(_(
                        'R-05: Cannot delete "%(name)s" because transactions already exist. Archive instead.'
                    ) % {'name': rec.display_name})
        else:
            for rec in self:
                if rec.alter3d_partner_role != 'internal' and rec._has_business_transactions():
                    raise ValidationError(_(
                        'R-05: Cannot delete "%(name)s" because transactions already exist.'
                    ) % {'name': rec.display_name})
        return super().unlink()

    def copy_data(self, default=None):
        default = dict(default or {})
        vals_list = super().copy_data(default=default)
        seq_sudo = self.env['ir.sequence'].sudo()
        for partner, vals in zip(self, vals_list):
            if partner.alter3d_partner_role in ('customer', 'supplier') and 'ref' not in default:
                co_id = default.get('company_id') or partner.company_id.id or self.env.company.id
                seq_code = 'alter3d.customer.ref' if partner.alter3d_partner_role == 'customer' else 'alter3d.supplier.ref'
                prefix = 'CUST' if partner.alter3d_partner_role == 'customer' else 'SUP'
                vals['ref'] = f'{prefix}-{co_id}-{seq_sudo.next_by_code(seq_code) or "COPY"}'
            if 'alter3d_credit_hold' not in default:
                vals['alter3d_credit_hold'] = False
            if 'alter3d_phone_dup_tag' not in default:
                vals['alter3d_phone_dup_tag'] = False
        return vals_list

    @api.model
    def load(self, fields_list, data):
        """R-07: Enforce company scoping and role gates during native dry-run/CSV/XLSX imports."""
        if not self._is_system_actor():
            user = self.env.user
            if not (
                user.has_group('alter3d_security.group_alter3d_owner')
                or user.has_group('alter3d_security.group_alter3d_manager')
            ):
                raise AccessError(_('R-07: Only Operational Owners or Managers may run bulk partner imports.'))
            has_company_col = any(f.split('/')[0].split(':')[0] in ('company_id', 'parent_id') for f in fields_list)
            if not has_company_col and len(self.env.companies) != 1:
                raise ValidationError(_('R-07: Bulk import requires an explicit company_id column or a single active company.'))
        return super().load(fields_list, data)

    @api.private
    def _check_unique_company_ref(self):
        for partner in self.sudo():
            if partner.alter3d_partner_role not in ('customer', 'supplier') or not partner.ref or not partner.company_id:
                continue
            dup = self.env['res.partner'].sudo().search_count([
                ('company_id', '=', partner.company_id.id),
                ('alter3d_partner_role', 'in', ('customer', 'supplier')),
                ('ref', '=', partner.ref),
                ('id', '!=', partner.id),
            ])
            if dup:
                raise ValidationError(_(
                    'Partner internal reference "%(ref)s" must be unique per owning company.'
                ) % {'ref': partner.ref})

    @api.private
    def _log_phone_dup_tag_audit(self, tag):
        """RC-4 safe audit entry for R-03 phone duplicate relationship tagging (zero raw phones)."""
        self.ensure_one()
        if not self.company_id:
            return
        self.env['alter3d.audit.log'].log_event(
            company=self.company_id,
            event_code='CUSTOMER_PHONE_DUP_TAGGED',
            summary=f'Duplicate phone relationship tagged as {tag}',
            res_model='res.partner',
            res_id=self.id,
            details={
                'partner_id': self.id,
                'relationship_tag': tag,
                'has_duplicate': bool(self.alter3d_has_phone_duplicate),
            },
        )

    @api.private
    def _apply_phone_dup_tag(self, tag):
        for rec in self:
            if rec._get_effective_commercial_role() != 'customer':
                raise ValidationError(_('Duplicate phone relationship tags apply only to Customer records.'))
            rec.write({'alter3d_phone_dup_tag': tag})
        return True

    def action_tag_phone_family(self):
        return self._apply_phone_dup_tag('family')

    def action_tag_phone_same_company(self):
        return self._apply_phone_dup_tag('same_company')

    def action_tag_phone_shared_phone(self):
        return self._apply_phone_dup_tag('shared_phone')

    def action_release_credit_hold(self):
        """R-14: 1-click Operational Owner release of B2B credit hold."""
        settings_model = self.env['alter3d.security.settings']
        for rec in self:
            settings_model._assert_operational_owner(rec.company_id)
            rec.write({'alter3d_credit_hold': False})
            self.env['alter3d.audit.log'].log_event(
                company=rec.company_id,
                event_code='B2B_CREDIT_HOLD_RELEASED',
                summary='B2B customer credit hold released by Operational Owner',
                res_model='res.partner',
                res_id=rec.id,
                details={
                    'partner_id': rec.id,
                    'credit_limit_dzd': float(rec.alter3d_credit_limit_dzd or 0.0),
                },
            )
        return True

    @api.model
    def transliterate_dz_name(self, raw_text):
        return transliterate_dz_name_to_french_title(raw_text)

    @api.model
    @api.private
    def _bootstrap_existing_internal_partners(self):
        """Mark existing company/user/root partners as internal on install/upgrade."""
        companies = self.env['res.company'].sudo().search([])
        users = self.env['res.users'].sudo().with_context(active_test=False).search([])
        internal_ids = set(companies.mapped('partner_id').ids) | set(users.mapped('partner_id').ids)
        root_partner = self.env.ref('base.partner_root', raise_if_not_found=False)
        if root_partner:
            internal_ids.add(root_partner.id)
        if internal_ids:
            self.sudo().browse(sorted(internal_ids)).write({
                'alter3d_partner_role': 'internal',
            })
        return True
