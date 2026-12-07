import base64
import pathlib
import re
import unicodedata
import xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

try:
    from markupsafe import Markup
except ImportError:  # pragma: no cover - fallback outside Odoo/Jinja runtime
    class Markup(str):
        pass


SVG_NS = 'http://www.w3.org/2000/svg'
XLINK_NS = 'http://www.w3.org/1999/xlink'
ET.register_namespace('', SVG_NS)
ET.register_namespace('xlink', XLINK_NS)

BRAND_DIR = pathlib.Path(__file__).resolve().parent.parent / 'static' / 'brand'
FONTS_DIR = BRAND_DIR / 'fonts'
FONT_PATH = FONTS_DIR / 'Montserrat-Variable.ttf'

BRAND_PRIMARY_HEX = '#166FFF'
BRAND_INK_HEX = '#111318'
BRAND_TINT_HEX = '#F3F6FA'

LAYL_PRIMARY_HEX = '#221E1B'
LAYL_TINT_HEX = '#F6F0E6'

_COBALT_PRIMARY_HEXES = frozenset({'#166FFF', '#124A9B', '#155ED5', '#AE040F'})
_COBALT_TINT_HEXES = frozenset({'#F3F6FA', '#EAF1FF', '#F8EBEC', '#F3F4F5'})

_ROWS_PER_PAGE = 5

_FIELD_ALIASES = {
    'montant-lettres': 'ttc-en-lettres',
}

_FINAL_PAGE_ONLY_FIELDS = frozenset({
    'montant-total-ht',
    'montant-remise',
    'montant-frais',
    'montant-taxes',
    'montant-ttc',
    'montant-acompte',
    'montant-du-reste',
    'taxes-nature',
    'ttc-en-lettres',
    'observation-1',
    'observation-2',
    'observation-3',
    'observation-controle',
})

_URL_REF_RE = re.compile(r'url\(#([^)]+)\)')
_HEX_RE = re.compile(r'^#[0-9A-Fa-f]{6}$')
_FONT_CSS_CACHE = None

_FR_UNITS = (
    'zéro', 'un', 'deux', 'trois', 'quatre', 'cinq', 'six', 'sept', 'huit', 'neuf',
    'dix', 'onze', 'douze', 'treize', 'quatorze', 'quinze', 'seize',
    'dix-sept', 'dix-huit', 'dix-neuf',
)
_FR_TENS = (
    '', 'dix', 'vingt', 'trente', 'quarante', 'cinquante', 'soixante',
    'soixante', 'quatre-vingt', 'quatre-vingt',
)


def _to_decimal(value):
    if value is None or value == '':
        return Decimal('0')
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return Decimal('0')


def format_dzd(amount):
    """Format an amount in Algerian DZD with space thousands separator and comma decimals (e.g. 12 450,00)."""
    dec = _to_decimal(amount).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    sign = '-' if dec < 0 else ''
    dec = abs(dec)
    int_part, frac_part = f'{dec:.2f}'.split('.')
    grouped = f'{int(int_part):,}'.replace(',', ' ')
    return f'{sign}{grouped},{frac_part}'


def format_qty(qty):
    """Format quantities cleanly in French style (2 -> '2', 2.5 -> '2,5', 1250.25 -> '1 250,25')."""
    dec = _to_decimal(qty).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    if dec == dec.to_integral_value():
        return f'{int(dec):,}'.replace(',', ' ')
    formatted = f'{dec:.2f}'.rstrip('0').rstrip('.')
    int_str, frac_str = formatted.split('.')
    grouped = f'{int(int_str):,}'.replace(',', ' ')
    return f'{grouped},{frac_str}'


def _fr_below_100(n, plural_80=True):
    if n < 20:
        return _FR_UNITS[n]
    tens = n // 10
    rem = n % 10
    if tens in (7, 9):
        base = _FR_TENS[tens]
        sub = 10 + rem
        if tens == 7 and rem == 1:
            return f'{base} et onze'
        return f'{base}-{_FR_UNITS[sub]}'
    if tens == 8:
        if rem == 0:
            return 'quatre-vingts' if plural_80 else 'quatre-vingt'
        return f'quatre-vingt-{_FR_UNITS[rem]}'
    base = _FR_TENS[tens]
    if rem == 0:
        return base
    if rem == 1:
        return f'{base} et un'
    return f'{base}-{_FR_UNITS[rem]}'


def _fr_below_1000(n, plural_end=True):
    hundreds = n // 100
    rem = n % 100
    parts = []
    if hundreds == 1:
        parts.append('cent')
    elif hundreds > 1:
        parts.append(f'{_FR_UNITS[hundreds]} cents' if (rem == 0 and plural_end) else f'{_FR_UNITS[hundreds]} cent')
    if rem > 0 or not parts:
        parts.append(_fr_below_100(rem, plural_80=plural_end))
    return ' '.join(parts)


def _fr_integer_words(n):
    if n == 0:
        return 'zéro'
    parts = []
    billions = n // 1_000_000_000
    rem = n % 1_000_000_000
    if billions:
        if billions == 1:
            parts.append('un milliard')
        else:
            parts.append(f'{_fr_below_1000(billions, plural_end=True)} milliards')

    millions = rem // 1_000_000
    rem = rem % 1_000_000
    if millions:
        if millions == 1:
            parts.append('un million')
        else:
            parts.append(f'{_fr_below_1000(millions, plural_end=True)} millions')

    thousands = rem // 1_000
    rem = rem % 1_000
    if thousands:
        if thousands == 1:
            parts.append('mille')
        else:
            parts.append(f'{_fr_below_1000(thousands, plural_end=False)} mille')

    if rem:
        parts.append(_fr_below_1000(rem, plural_end=True))

    return ' '.join(parts)


def amount_to_french_dinars(amount):
    """Convert a numeric DZD amount to standard French words (e.g. 'Douze mille quatre cent cinquante dinars algériens')."""
    dec = _to_decimal(amount).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    negative = dec < 0
    dec = abs(dec)
    dinars = int(dec)
    centimes = int((dec - Decimal(dinars)) * 100)

    dinar_words = _fr_integer_words(dinars)
    if dinars in (0, 1):
        unit_label = 'dinar algérien'
    elif dinars >= 1_000_000 and dinars % 1_000_000 == 0:
        unit_label = 'de dinars algériens'
    else:
        unit_label = 'dinars algériens'

    phrase = f'{dinar_words} {unit_label}'
    if centimes > 0:
        cent_words = _fr_integer_words(centimes)
        cent_unit = 'centime' if centimes == 1 else 'centimes'
        phrase = f'{phrase} et {cent_words} {cent_unit}'
    if negative:
        phrase = f'moins {phrase}'
    return phrase[0].upper() + phrase[1:]


def _norm_key(text):
    raw = unicodedata.normalize('NFKD', str(text or ''))
    stripped = ''.join(ch for ch in raw if not unicodedata.combining(ch))
    return re.sub(r'\s+', ' ', stripped).strip().lower()


def _estimate_text_width(text, font_size):
    width = 0.0
    for ch in text:
        if ch in ' iIlj1.,:;|!\'':
            width += 0.30
        elif ch in 'MW@#%&':
            width += 0.84
        elif ch.isupper():
            width += 0.66
        else:
            width += 0.56
    return width * font_size


def _fit_text_to_width(text, max_width, font_size):
    clean = re.sub(r'\s+', ' ', str(text or '')).strip()
    if not clean or not max_width or max_width <= 0:
        return clean
    if _estimate_text_width(clean, font_size) <= max_width:
        return clean
    ellipsis = '…'
    ellipsis_w = _estimate_text_width(ellipsis, font_size)
    budget = max_width - ellipsis_w
    if budget <= 0:
        return ellipsis
    acc = []
    used = 0.0
    for ch in clean:
        cw = _estimate_text_width(ch, font_size)
        if used + cw > budget:
            break
        acc.append(ch)
        used += cw
    return ''.join(acc).rstrip() + ellipsis


def _get_montserrat_font_face_css():
    """Build @font-face declarations for Geist & Montserrat so browsers and wkhtmltopdf (QtWebKit) render true weights."""
    global _FONT_CSS_CACHE
    if _FONT_CSS_CACHE is None:
        static_specs = (
            ('Montserrat-Regular.ttf', ('300', '400')),
            ('Montserrat-Medium.ttf', ('450', '500')),
            ('Montserrat-SemiBold.ttf', ('550', '600', '650')),
            ('Montserrat-Bold.ttf', ('700', '800', '900')),
        )
        rules = []
        geist_woff2 = BRAND_DIR.parent.parent / 'alter3d_workspace_ui' / 'static' / 'src' / 'fonts' / 'geist-latin.woff2'
        geist_woff2_src = ''
        if geist_woff2.is_file():
            g_b64 = base64.b64encode(geist_woff2.read_bytes()).decode('ascii').replace('TVA', 'T%56A')
            geist_woff2_src = f"url('data:font/woff2;base64,{g_b64}') format('woff2'),"

        for filename, weights in static_specs:
            fpath = FONTS_DIR / filename
            if fpath.is_file():
                b64 = base64.b64encode(fpath.read_bytes()).decode('ascii').replace('TVA', 'T%56A')
                for w in weights:
                    rules.append(
                        "@font-face{"
                        "font-family:'Geist';"
                        f"src:{geist_woff2_src}url('data:font/ttf;base64,{b64}') format('truetype');"
                        f"font-weight:{w};font-style:normal;}}"
                        "@font-face{"
                        "font-family:'Montserrat';"
                        f"src:{geist_woff2_src}url('data:font/ttf;base64,{b64}') format('truetype');"
                        f"font-weight:{w};font-style:normal;}}"
                    )
        if rules:
            rules.append("svg,text,tspan{font-family:'Geist','Montserrat',Arial,sans-serif;}")
            _FONT_CSS_CACHE = ''.join(rules)
        elif FONT_PATH.is_file():
            b64 = base64.b64encode(FONT_PATH.read_bytes()).decode('ascii').replace('TVA', 'T%56A')
            _FONT_CSS_CACHE = (
                "@font-face{"
                "font-family:'Geist';"
                f"src:{geist_woff2_src}url('data:font/ttf;base64,{b64}') format('truetype');"
                "font-weight:100 900;font-style:normal;}"
                "@font-face{"
                "font-family:'Montserrat';"
                f"src:{geist_woff2_src}url('data:font/ttf;base64,{b64}') format('truetype');"
                "font-weight:100 900;font-style:normal;}"
                "svg,text,tspan{font-family:'Geist','Montserrat',Arial,sans-serif;}"
            )
        else:
            _FONT_CSS_CACHE = ''
    return _FONT_CSS_CACHE


def _is_layl_company(company):
    if company is None:
        return False
    name_low = (getattr(company, 'name', None) or '').lower()
    return 'layl' in name_low or 'candle' in name_low


def _infer_doc_family(template_name, custom_doc_title=None, doc_family=None):
    if doc_family:
        return doc_family
    title_up = (custom_doc_title or '').strip().upper()
    if template_name == 'facture-proforma.svg':
        return 'proforma'
    if template_name == 'facture.svg':
        if 'REÇU' in title_up or 'RECU' in title_up:
            return 'payment_receipt'
        if 'SIMPLIFI' in title_up:
            return 'bon_simplifie'
        return 'facture'
    if template_name == 'etat-de-sortie.svg':
        return 'etat_sortie'
    if template_name == 'bon-de-reception.svg':
        return 'bon_reception'
    if template_name == 'fabrication-sheet.svg':
        return 'fabrication_sheet'
    if template_name == 'part-label.svg':
        return 'part_label'
    if 'DEMANDE DE PRIX' in title_up:
        return 'rfq'
    if 'BON DE COMMANDE' in title_up:
        return 'purchase_order'
    return 'devis'


def _resolve_company_customizer_dict(company, doc_family):
    if company is None or not doc_family or not hasattr(company, 'env'):
        return {}
    if 'alter3d.document.customizer' not in company.env:
        return {}
    return company.env['alter3d.document.customizer']._get_customizer_dict(company, doc_family)


def _extract_record_overrides(doc_record):
    if doc_record is None:
        return {}
    out = {}
    for fname in (
        'doc_custom_title',
        'doc_custom_subtitle',
        'doc_custom_payment_note',
        'doc_custom_bank_line',
        'doc_custom_obs_1',
        'doc_custom_obs_2',
        'doc_custom_left_sig',
        'doc_custom_right_sig',
    ):
        val = getattr(doc_record, fname, None)
        if val and str(val).strip():
            out[fname] = str(val).strip()
    return out


def _extract_company_header_values(company):
    if company is None:
        return {
            'brand_name': 'ALTER 3D PRINT',
            'tagline': '',
            'phone1': '',
            'phone2': '',
            'email1': 'contact@alter3dprint.com',
            'email2': '',
            'website': 'alter3dprint.com',
            'country': 'Algérie',
        }
    is_layl = _is_layl_company(company)
    default_name = 'LAYL' if is_layl else 'ALTER 3D PRINT'
    default_site = 'layl.dz' if is_layl else 'alter3dprint.com'
    default_email = 'contact@layl.dz' if is_layl else 'contact@alter3dprint.com'
    name = (getattr(company, 'name', None) or default_name).strip()
    tagline = (getattr(company, 'alter3d_brand_tagline_fr', None) or '').strip()
    phone1 = (getattr(company, 'alter3d_contact_phone_1', None) or getattr(company, 'phone', None) or '').strip()
    phone2 = (getattr(company, 'alter3d_contact_phone_2', None) or '').strip()
    email1 = (getattr(company, 'alter3d_contact_email_1', None) or getattr(company, 'email', None) or default_email).strip()
    email2 = (getattr(company, 'alter3d_contact_email_2', None) or '').strip()
    website_raw = (getattr(company, 'website', None) or '').strip()
    website = re.sub(r'^https?://', '', website_raw, flags=re.IGNORECASE).rstrip('/') or default_site
    country_obj = getattr(company, 'country_id', None)
    country = (getattr(country_obj, 'name', None) or 'Algérie').strip()
    return {
        'brand_name': name,
        'tagline': tagline,
        'phone1': phone1,
        'phone2': phone2,
        'email1': email1,
        'email2': email2,
        'website': website,
        'country': country,
    }


def _apply_company_header(
    root,
    company,
    custom_doc_title=None,
    custom_doc_category=None,
    customizer=None,
    rec_overrides=None,
    eff_family=None,
):
    vals = _extract_company_header_values(company)
    cust = customizer or {}
    rov = rec_overrides or {}
    is_bl = (eff_family == 'bon_livraison')

    tagline = cust.get('header_tagline_override') or vals['tagline']
    phone1 = cust.get('header_phone_1_override') or vals['phone1']
    email1 = cust.get('header_email_1_override') or vals['email1']
    phone2 = cust.get('header_phone_2_override') or vals['phone2']
    email2 = cust.get('header_email_2_override') or vals['email2']
    website = cust.get('header_website_override') or vals['website']
    country = cust.get('header_country_override') or vals['country']
    bottom_left = cust.get('bottom_left_footer') or vals['brand_name'].upper()
    bottom_right = cust.get('bottom_right_footer') or website

    coord_map = {
        ('592', '79'): phone1,
        ('990', '79'): email1,
        ('592', '116'): phone2,
        ('990', '116'): email2,
        ('592', '153'): website,
        ('990', '153'): country,
        ('60', '1450'): bottom_left,
        ('990', '1450'): bottom_right,
    }
    if tagline:
        coord_map[('60', '165')] = tagline
    if not phone1 and not email1:
        coord_map[('568', '79')] = ''
    if not phone2 and not email2:
        coord_map[('568', '116')] = ''

    if is_bl:
        # Strict non-fiscal Algerian Bon de Livraison: ZERO fiscal IDs (RC/NIF/NIS/AI) & ZERO TVA/HT/TTC labels
        title_tag = f'{{{SVG_NS}}}title'
        for t_el in root.iter(title_tag):
            t_el.text = 'Alter 3D Print — Bon de Livraison'
        coord_map.update({
            ('60', '296'): 'BON N°',
            ('280', '296'): 'DATE BL',
            ('498', '296'): 'COMMANDE RÉF.',
            ('730', '296'): 'STATUT RÈGLEMENT',
            ('89', '382'): 'ATELIER / ÉMETTEUR',
            ('575', '382'): 'CLIENT / DESTINATAIRE',
            ('60', '406'): 'ATELIER / RAISON SOCIALE',
            ('60.0', '480'): '',
            ('60', '480'): '',
            ('292.0', '480'): '',
            ('292', '480'): '',
            ('60.0', '517'): '',
            ('60', '517'): '',
            ('292.0', '517'): '',
            ('292', '517'): '',
            ('60.0', '554'): '',
            ('60', '554'): '',
            ('292.0', '554'): '',
            ('292', '554'): '',
            ('546', '480'): 'ACTIVITÉ / RÉFÉRENCE',
            ('546.0', '480'): 'ACTIVITÉ / RÉFÉRENCE',
            ('546.0', '517'): '',
            ('546', '517'): '',
            ('778.0', '517'): '',
            ('778', '517'): '',
            ('546.0', '554'): '',
            ('546', '554'): '',
            ('778.0', '554'): '',
            ('778', '554'): '',
            ('60', '961'): 'CONDITIONS DE LIVRAISON',
            ('60', '988'): 'MODALITÉ DE REMISE',
            ('60', '1033'): 'RÉCEPTIONNAIRE',
            ('60', '1078'): 'DÉTAIL DES RÈGLEMENTS',
            ('548', '964'): 'TOTAL (DA)',
            ('548', '1034'): 'Frais / livraison',
            ('548', '1069'): 'DÉJÀ RÉGLÉ',
            ('561', '1116'): 'RESTE À PAYER (DA)',
            ('548', '1157'): 'Total commandé (DA)',
            ('60', '1191'): 'STATUT & ÉCHÉANCIER DE PAIEMENT',
            ('60', '1240'): 'MONTANT TOTAL EN LETTRES · DINARS ALGÉRIENS',
        })

    if cust.get('seller_box_title') and not is_bl:
        coord_map[('89', '382')] = cust['seller_box_title']
    if cust.get('buyer_box_title') and not is_bl:
        coord_map[('575', '382')] = cust['buyer_box_title']

    left_sig = rov.get('doc_custom_left_sig') or ('Signature & Cachet Client' if is_bl else cust.get('left_signature_title'))
    left_hint = 'Reçu conforme le :' if is_bl else cust.get('left_signature_hint')
    right_sig = rov.get('doc_custom_right_sig') or ('Cachet & Signature Atelier' if is_bl else cust.get('right_signature_title'))
    right_hint = 'Alter 3D Print — Atelier' if is_bl else cust.get('right_signature_hint')

    default_family_titles = {
        'devis': 'DEVIS',
        'proforma': 'FACTURE PROFORMA',
        'facture': 'FACTURE',
        'bon_simplifie': 'BON SIMPLIFIÉ',
        'payment_receipt': 'REÇU DE PAIEMENT',
        'etat_sortie': 'ÉTAT DE SORTIE',
        'bon_reception': 'BON DE RÉCEPTION',
        'purchase_order': 'BON DE COMMANDE',
        'rfq': 'DEMANDE DE PRIX',
    }
    default_family_cats = {
        'devis': 'DOCUMENT COMMERCIAL',
        'proforma': 'DOCUMENT COMMERCIAL',
        'facture': 'DOCUMENT COMMERCIAL',
        'bon_simplifie': 'DOCUMENT NON FISCAL',
        'payment_receipt': 'QUITTANCE RÈGLEMENT CLIENT',
        'etat_sortie': 'MOUVEMENT DE STOCK',
        'bon_reception': 'MOUVEMENT DE STOCK',
        'purchase_order': 'APPROVISIONNEMENT FOURNISSEUR',
        'rfq': 'APPROVISIONNEMENT FOURNISSEUR',
    }
    fam = cust.get('doc_family') or ''
    cust_title = cust.get('custom_doc_title')
    cust_cat = cust.get('custom_doc_category')
    title_is_customized = bool(cust_title and cust_title != default_family_titles.get(fam))
    cat_is_customized = bool(cust_cat and cust_cat != default_family_cats.get(fam))

    eff_title = (
        rov.get('doc_custom_title')
        or (cust_title if title_is_customized else (custom_doc_title or cust_title))
    )
    eff_category = (
        rov.get('doc_custom_subtitle')
        or (cust_cat if cat_is_customized else (custom_doc_category or cust_cat))
    )

    text_tag = f'{{{SVG_NS}}}text'
    col_elems = []
    for elem in root.iter(text_tag):
        if 'data-field' in elem.attrib:
            continue
        x_val = elem.attrib.get('x', '')
        y_val = elem.attrib.get('y', '')
        key = (x_val, y_val)
        if y_val == '620':
            col_elems.append(elem)
        if key in coord_map:
            new_val = coord_map[key]
            font_size = float(elem.attrib.get('font-size', '13') or '13')
            max_w = 360.0 if key == ('60', '165') else (220.0 if key[0] == '592' else 280.0)
            elem.text = _fit_text_to_width(new_val, max_w, font_size)
            continue
        if x_val == '60' and y_val in ('1317', '1318', '1324') and left_sig:
            fs = float(elem.attrib.get('font-size', '12') or '12')
            elem.text = _fit_text_to_width(left_sig, 420.0, fs)
            continue
        if x_val == '60' and y_val in ('1398', '1405') and left_hint:
            fs = float(elem.attrib.get('font-size', '13.2') or '13.2')
            elem.text = _fit_text_to_width(left_hint, 420.0, fs)
            continue
        if x_val == '548' and y_val in ('1317', '1318', '1324') and right_sig:
            fs = float(elem.attrib.get('font-size', '12') or '12')
            elem.text = _fit_text_to_width(right_sig, 420.0, fs)
            continue
        if x_val == '548' and y_val in ('1398', '1405') and right_hint:
            fs = float(elem.attrib.get('font-size', '13.2') or '13.2')
            elem.text = _fit_text_to_width(right_hint, 420.0, fs)
            continue
        if eff_title and y_val in ('224', '225', '226', '246', '247', '248') and float(elem.attrib.get('font-size', '0') or '0') >= 24:
            fs = float(elem.attrib.get('font-size', '30') or '30')
            elem.text = _fit_text_to_width(eff_title, 540.0, fs)
        elif eff_category and x_val == '60' and y_val in ('218', '219', '220', '221', '238', '239', '240'):
            elem.text = _fit_text_to_width(eff_category, 220.0, 13.0)

    if col_elems and is_bl:
        bl_col_labels = {
            1: 'RÉF.',
            2: 'DÉSIGNATION',
            3: 'UNITÉ',
            4: 'QTÉ',
            5: 'PRIX UNIT. (DA)',
            6: '',
            7: 'MONTANT (DA)',
        }
        col_elems_sorted = sorted(col_elems, key=lambda el: float(el.attrib.get('x', '0') or '0'))
        for idx, col_el in enumerate(col_elems_sorted, start=1):
            if idx in bl_col_labels:
                fs = float(col_el.attrib.get('font-size', '12.5') or '12.5')
                col_el.text = _fit_text_to_width(bl_col_labels[idx], 180.0, fs)
    elif col_elems and cust:
        col_elems_sorted = sorted(col_elems, key=lambda el: float(el.attrib.get('x', '0') or '0'))
        for idx, col_el in enumerate(col_elems_sorted, start=1):
            lbl = cust.get(f'col_{idx}_label')
            if lbl:
                fs = float(col_el.attrib.get('font-size', '12.5') or '12.5')
                col_el.text = _fit_text_to_width(lbl, 180.0, fs)


def _replace_defs_font_css(root):
    """Replace embedded variable-font @font-face inside <defs><style> with static Montserrat weights for wkhtmltopdf."""
    css = _get_montserrat_font_face_css()
    if not css:
        return
    defs_tag = f'{{{SVG_NS}}}defs'
    style_tag = f'{{{SVG_NS}}}style'
    defs = root.find(defs_tag)
    if defs is None:
        defs = ET.Element(defs_tag)
        insert_idx = 1 if len(root) > 0 and root[0].tag == f'{{{SVG_NS}}}title' else 0
        root.insert(insert_idx, defs)
    existing_styles = list(defs.findall(style_tag))
    if existing_styles:
        existing_styles[0].text = css
        for extra in existing_styles[1:]:
            defs.remove(extra)
    else:
        style_el = ET.SubElement(defs, style_tag)
        style_el.text = css


def _expand_hatch_pattern_for_wkhtmltopdf(root, primary_hex=BRAND_PRIMARY_HEX, tint_hex=BRAND_TINT_HEX):
    """Keep <pattern id='hatch'> in <defs> while adding explicit clipped diagonal strokes so QtWebKit renders them."""
    defs_tag = f'{{{SVG_NS}}}defs'
    rect_tag = f'{{{SVG_NS}}}rect'
    clip_tag = f'{{{SVG_NS}}}clipPath'
    g_tag = f'{{{SVG_NS}}}g'
    line_tag = f'{{{SVG_NS}}}line'

    defs = root.find(defs_tag)
    if defs is None:
        return
    parent_map = {child: parent for parent in root.iter() for child in parent}
    hatch_idx = 0
    for rect in list(root.iter(rect_tag)):
        fill_val = rect.attrib.get('fill', '')
        if 'hatch' not in fill_val:
            continue
        parent = parent_map.get(rect)
        if parent is None:
            continue
        try:
            rx = float(rect.attrib.get('x', '0'))
            ry = float(rect.attrib.get('y', '0'))
            rw = float(rect.attrib.get('width', '0'))
            rh = float(rect.attrib.get('height', '0'))
        except ValueError:
            continue
        if rw <= 0 or rh <= 0:
            continue

        hatch_idx += 1
        clip_id = f'hatch_wk_clip_{hatch_idx}'
        clip_el = ET.SubElement(defs, clip_tag, {'id': clip_id})
        ET.SubElement(clip_el, rect_tag, {
            'x': f'{rx:.2f}',
            'y': f'{ry:.2f}',
            'width': f'{rw:.2f}',
            'height': f'{rh:.2f}',
        })

        grp = ET.Element(g_tag, {'clip-path': f'url(#{clip_id})', 'data-hatch-vector': fill_val})
        ET.SubElement(grp, rect_tag, {
            'x': f'{rx:.2f}',
            'y': f'{ry:.2f}',
            'width': f'{rw:.2f}',
            'height': f'{rh:.2f}',
            'fill': tint_hex,
        })
        step = 9.0
        span = rw + rh
        offset = -rh
        while offset <= span:
            ET.SubElement(grp, line_tag, {
                'x1': f'{rx + offset:.2f}',
                'y1': f'{ry + rh:.2f}',
                'x2': f'{rx + offset + rh:.2f}',
                'y2': f'{ry:.2f}',
                'stroke': primary_hex,
                'stroke-width': '1.0',
                'stroke-opacity': '0.24',
            })
            offset += step

        idx = list(parent).index(rect)
        parent.insert(idx + 1, grp)


def _apply_layl_palette_if_needed(root, company, accent_hex_override=None):
    """Apply optional custom accent_hex_override or adapt 01-cobalt accents to Layl Night & Wax."""
    clean_override = (accent_hex_override or '').strip().upper()
    has_custom_accent = bool(clean_override and _HEX_RE.match(clean_override) and clean_override != BRAND_PRIMARY_HEX)

    if has_custom_accent:
        for elem in root.iter():
            for attr in ('fill', 'stroke'):
                val = elem.attrib.get(attr, '').upper()
                if val in _COBALT_PRIMARY_HEXES:
                    elem.attrib[attr] = clean_override
        return clean_override, BRAND_TINT_HEX

    if not _is_layl_company(company):
        return BRAND_PRIMARY_HEX, BRAND_TINT_HEX

    for elem in root.iter():
        for attr in ('fill', 'stroke'):
            val = elem.attrib.get(attr, '').upper()
            if val in _COBALT_PRIMARY_HEXES:
                elem.attrib[attr] = LAYL_PRIMARY_HEX
            elif val in _COBALT_TINT_HEXES:
                elem.attrib[attr] = LAYL_TINT_HEX
    return LAYL_PRIMARY_HEX, LAYL_TINT_HEX


def _normalize_svg_viewport(root):
    """Make <svg> fill 100% of its exact millimeter container in wkhtmltopdf without shrinking."""
    root.attrib['width'] = '100%'
    root.attrib['height'] = '100%'
    root.attrib['preserveAspectRatio'] = 'xMidYMid meet'
    existing_style = root.attrib.get('style', '').strip()
    base_style = 'display:block;width:100%;height:100%;'
    if existing_style and existing_style != 'display:block;':
        root.attrib['style'] = f'{base_style}{existing_style}'.rstrip(';')
    else:
        root.attrib['style'] = base_style


def _prefix_defs_ids(root, prefix):
    """Namespace <defs> IDs per page so multiple inline SVGs never collide on patterns/gradients/clips."""
    defs_tag = f'{{{SVG_NS}}}defs'
    renamed = {}
    for defs in root.iter(defs_tag):
        for elem in defs.iter():
            old_id = elem.attrib.get('id')
            if old_id:
                new_id = f'{prefix}{old_id}'
                renamed[old_id] = new_id
                elem.attrib['id'] = new_id
    if not renamed:
        return
    href_keys = ('href', f'{{{XLINK_NS}}}href')
    for elem in root.iter():
        for attr, val in list(elem.attrib.items()):
            if not val:
                continue
            if attr in href_keys and val.startswith('#'):
                target = val[1:]
                if target in renamed:
                    elem.attrib[attr] = f'#{renamed[target]}'
            elif 'url(#' in val:
                elem.attrib[attr] = _URL_REF_RE.sub(
                    lambda m: f'url(#{renamed.get(m.group(1), m.group(1))})',
                    val,
                )


def _apply_choice_checkmark(root, active_choice, primary_hex=BRAND_PRIMARY_HEX):
    rect_tag = f'{{{SVG_NS}}}rect'
    path_tag = f'{{{SVG_NS}}}path'
    target_norm = _norm_key(active_choice) if active_choice is not None else ''
    if target_norm in ('1', '2', '3'):
        target_norm = f'case-{target_norm}'

    parent_map = {child: parent for parent in root.iter() for child in parent}
    for rect in list(root.iter(rect_tag)):
        choice_label = rect.attrib.get('data-choice')
        rect_id = rect.attrib.get('id', '')
        if not choice_label and not rect_id.startswith('case-'):
            continue
        is_match = bool(target_norm) and (
            _norm_key(rect_id) == target_norm
            or _norm_key(choice_label) == target_norm
        )
        if is_match:
            rect.attrib['fill'] = primary_hex
            rect.attrib['stroke'] = primary_hex
            x = float(rect.attrib.get('x', '0'))
            y = float(rect.attrib.get('y', '0'))
            w = float(rect.attrib.get('width', '20'))
            h = float(rect.attrib.get('height', '20'))
            check_d = (
                f'M {x + w * 0.22:.2f} {y + h * 0.52:.2f} '
                f'L {x + w * 0.43:.2f} {y + h * 0.74:.2f} '
                f'L {x + w * 0.80:.2f} {y + h * 0.28:.2f}'
            )
            parent = parent_map.get(rect)
            if parent is not None:
                check = ET.Element(
                    path_tag,
                    {
                        'd': check_d,
                        'fill': 'none',
                        'stroke': '#FFFFFF',
                        'stroke-width': '2.4',
                        'stroke-linecap': 'round',
                        'stroke-linejoin': 'round',
                        'data-checkmark-for': rect_id or choice_label or 'choice',
                    },
                )
                idx = list(parent).index(rect)
                parent.insert(idx + 1, check)
        else:
            rect.attrib['fill'] = '#FFFFFF'


def _normalize_fields_dict(raw_fields):
    out = {}
    for k, v in (raw_fields or {}).items():
        if not k:
            continue
        target_key = _FIELD_ALIASES.get(k, k)
        out[target_key] = '' if v is None else str(v)
    return out


def _render_single_a4_page(
    template_bytes,
    field_values,
    company=None,
    active_choice=None,
    page_prefix='p1_',
    custom_doc_title=None,
    custom_doc_category=None,
    customizer=None,
    rec_overrides=None,
    eff_family=None,
):
    root = ET.fromstring(template_bytes)
    _replace_defs_font_css(root)
    accent_override = (customizer or {}).get('accent_hex_override')
    primary_hex, tint_hex = _apply_layl_palette_if_needed(
        root, company, accent_hex_override=accent_override
    )
    _expand_hatch_pattern_for_wkhtmltopdf(root, primary_hex=primary_hex, tint_hex=tint_hex)
    _apply_company_header(
        root,
        company,
        custom_doc_title=custom_doc_title,
        custom_doc_category=custom_doc_category,
        customizer=customizer,
        rec_overrides=rec_overrides,
        eff_family=eff_family,
    )

    text_tag = f'{{{SVG_NS}}}text'
    seen_fields = set()
    for elem in root.iter(text_tag):
        fname = elem.attrib.get('data-field')
        if not fname:
            continue
        if eff_family == 'bon_livraison':
            elem.attrib.pop('data-label', None)
        seen_fields.add(fname)
        raw_val = field_values.get(fname, '')
        font_size = float(elem.attrib.get('font-size', '13') or '13')
        data_w = elem.attrib.get('data-width')
        max_w = float(data_w) if data_w else None
        if fname == 'document-numero' and max_w and raw_val:
            est_w = _estimate_text_width(raw_val, font_size)
            if est_w > max_w:
                scaled_fs = max(10.5, font_size * (max_w / est_w) * 0.96)
                elem.attrib['font-size'] = f'{scaled_fs:.1f}'
                font_size = scaled_fs
        elem.text = _fit_text_to_width(raw_val, max_w, font_size)

    due_banner = (field_values.get('montant-du-reste') or '').strip()
    if 'montant-du-reste' not in seen_fields and due_banner:
        due_el = ET.SubElement(root, text_tag, {
            'x': '548',
            'y': '1182',
            'font-size': '11.8',
            'fill': BRAND_INK_HEX,
            'font-weight': '700',
            'text-anchor': 'start',
            'letter-spacing': '0',
            'id': 'montant-du-reste',
            'data-field': 'montant-du-reste',
            'data-left': '548',
            'data-width': '442',
        })
        due_el.text = _fit_text_to_width(due_banner, 442.0, 11.8)

    # Inject observation-1 / observation-2 fallback text nodes on templates (e.g. devis.svg)
    # that do not carry dedicated <text data-field="observation-*"> placeholders.
    obs1_val = (field_values.get('observation-1') or '').strip()
    if 'observation-1' not in seen_fields and obs1_val and obs1_val != '—':
        obs1_el = ET.SubElement(root, text_tag, {
            'x': '60',
            'y': '1283',
            'font-size': '13.2',
            'fill': '#4E565F',
            'font-weight': '400',
            'text-anchor': 'start',
            'letter-spacing': '0',
            'id': 'observation-1',
            'data-field': 'observation-1',
            'data-left': '60',
            'data-width': '930',
        })
        obs1_el.text = _fit_text_to_width(obs1_val, 930.0, 13.2)

    extra_obs_parts = []
    for obs_key in ('observation-2', 'observation-3'):
        obs_v = (field_values.get(obs_key) or '').strip()
        if obs_key not in seen_fields and obs_v and obs_v != '—':
            extra_obs_parts.append(obs_v)
    if extra_obs_parts:
        combined_obs = ' · '.join(extra_obs_parts)
        obs2_el = ET.SubElement(root, text_tag, {
            'x': '60',
            'y': '1414',
            'font-size': '12.5',
            'fill': '#4E565F',
            'font-weight': '400',
            'text-anchor': 'start',
            'letter-spacing': '0',
            'id': 'observation-2',
            'data-field': 'observation-2',
            'data-left': '60',
            'data-width': '930',
        })
        obs2_el.text = _fit_text_to_width(combined_obs, 930.0, 12.5)

    _apply_choice_checkmark(root, active_choice, primary_hex=primary_hex)
    _prefix_defs_ids(root, page_prefix)
    _normalize_svg_viewport(root)
    return ET.tostring(root, encoding='unicode')


def render_brand_svg_pages(
    template_name,
    header_fields=None,
    lines=None,
    company=None,
    active_choice=None,
    totals_fields=None,
    footer_fields=None,
    page_size_mm=(210, 297),
    rows_per_page=_ROWS_PER_PAGE,
    extra_meta_html='',
    page_id_prefix='a3d_',
    custom_doc_title=None,
    custom_doc_category=None,
    doc_family=None,
    doc_record=None,
):
    """Render an official 01-cobalt Brand SVG template (A4 210x297mm or A6 105x148mm) with multi-page pagination."""
    svg_path = BRAND_DIR / template_name
    if not svg_path.is_file():
        raise FileNotFoundError(f'Brand SVG template not found: {svg_path}')
    template_bytes = svg_path.read_bytes()

    eff_family = _infer_doc_family(template_name, custom_doc_title=custom_doc_title, doc_family=doc_family)
    customizer = {} if eff_family == 'bon_livraison' else _resolve_company_customizer_dict(company, eff_family)
    rec_overrides = _extract_record_overrides(doc_record)

    base_header = _normalize_fields_dict(header_fields)
    base_totals = _normalize_fields_dict(totals_fields)
    base_footer = _normalize_fields_dict(footer_fields)

    # Apply company customizer -> per-document overrides on footer & totals
    if customizer.get('default_payment_mode'):
        if eff_family in ('etat_sortie', 'bon_reception'):
            base_header['transporteur'] = customizer['default_payment_mode']
        else:
            base_footer['mode-reglement'] = customizer['default_payment_mode']
    if customizer.get('default_delivery_delay'):
        if 'date-reglement' in base_footer or eff_family in ('facture', 'bon_simplifie', 'payment_receipt'):
            base_footer['date-reglement'] = customizer['default_delivery_delay']
        else:
            base_footer['delai-livraison'] = customizer['default_delivery_delay']
    if customizer.get('default_bank_ccp_info'):
        if eff_family in ('etat_sortie', 'bon_reception'):
            base_header['projet'] = customizer['default_bank_ccp_info']
        else:
            base_footer['coordonnees-paiement'] = customizer['default_bank_ccp_info']
    if customizer.get('default_tax_exemption_note'):
        base_totals['taxes-nature'] = customizer['default_tax_exemption_note']
    if customizer.get('default_observation_1'):
        base_totals['observation-1'] = customizer['default_observation_1']
    if customizer.get('default_observation_2'):
        base_totals['observation-2'] = customizer['default_observation_2']
    if customizer.get('default_observation_3'):
        base_totals['observation-3'] = customizer['default_observation_3']

    if rec_overrides.get('doc_custom_payment_note'):
        if eff_family in ('etat_sortie', 'bon_reception'):
            base_header['transporteur'] = rec_overrides['doc_custom_payment_note']
        else:
            base_footer['mode-reglement'] = rec_overrides['doc_custom_payment_note']
    if rec_overrides.get('doc_custom_bank_line'):
        if eff_family in ('etat_sortie', 'bon_reception'):
            base_header['projet'] = rec_overrides['doc_custom_bank_line']
        else:
            base_footer['coordonnees-paiement'] = rec_overrides['doc_custom_bank_line']
    if rec_overrides.get('doc_custom_obs_1'):
        base_totals['observation-1'] = rec_overrides['doc_custom_obs_1']
    if rec_overrides.get('doc_custom_obs_2'):
        base_totals['observation-2'] = rec_overrides['doc_custom_obs_2']

    line_list = list(lines or [])
    if not line_list:
        chunks = [[]]
    else:
        chunks = [line_list[i:i + rows_per_page] for i in range(0, len(line_list), rows_per_page)]

    total_pages = len(chunks)
    w_mm, h_mm = page_size_mm
    rendered_divs = []

    for page_idx, chunk in enumerate(chunks, start=1):
        is_last = (page_idx == total_pages)
        page_fields = dict(base_header)
        page_fields.update(base_footer)

        if total_pages > 1:
            doc_num = page_fields.get('document-numero', '').strip()
            page_tag = f'(Page {page_idx}/{total_pages})'
            page_fields['document-numero'] = f'{doc_num} {page_tag}'.strip()

        if is_last:
            page_fields.update(base_totals)
        else:
            for final_key in _FINAL_PAGE_ONLY_FIELDS:
                page_fields[final_key] = ''
            page_fields['observation-1'] = f'Suite page {page_idx + 1}/{total_pages} — Récapitulatif en dernière page'

        for row_idx, row in enumerate(chunk, start=1):
            for col_key, col_val in (row or {}).items():
                if not col_key:
                    continue
                if col_key.startswith('ligne-'):
                    full_key = col_key
                else:
                    full_key = f'ligne-{row_idx}-{col_key}'
                page_fields[full_key] = '' if col_val is None else str(col_val)

        svg_str = _render_single_a4_page(
            template_bytes=template_bytes,
            field_values=page_fields,
            company=company,
            active_choice=active_choice if is_last else None,
            page_prefix=f'{page_id_prefix}p{page_idx}_',
            custom_doc_title=custom_doc_title,
            custom_doc_category=custom_doc_category,
            customizer=customizer,
            rec_overrides=rec_overrides,
            eff_family=eff_family,
        )
        break_css = 'always' if not is_last else 'auto'
        scale_css = _resolve_company_scale_css(company, page_size_mm, is_thermal=False)
        rendered_divs.append(
            f'<div class="alter3d-brand-svg-page" '
            f'style="width:{w_mm}mm;height:{h_mm}mm;margin:0;padding:0;overflow:hidden;page-break-after:{break_css};{scale_css}">'
            f'{svg_str}</div>'
        )

    prefix_meta = str(extra_meta_html or '')
    return Markup(prefix_meta + ''.join(rendered_divs))


def _resolve_company_scale_css(company, page_size_mm, is_thermal=False):
    """Apply optional per-company printer calibration scale (%) at render time without global mutation."""
    if company is None or not hasattr(company, 'env') or 'alter3d.printer.calibration' not in company.env:
        return ''
    target = 'thermal' if is_thermal else ('a6' if tuple(page_size_mm) == (105, 148) else 'a4')
    scale_pct = company.env['alter3d.printer.calibration']._get_company_scale_pct(company, target=target)
    if abs(scale_pct - 100.0) < 0.01:
        return ''
    factor = round(scale_pct / 100.0, 4)
    return f'zoom:{factor};'


def _replace_outlined_group_with_text(root, aria_label, text_value, text_attrib, max_width):
    g_tag = f'{{{SVG_NS}}}g'
    text_tag = f'{{{SVG_NS}}}text'
    parent_map = {child: parent for parent in root.iter() for child in parent}
    font_size = float(text_attrib.get('font-size', '20'))
    fitted = _fit_text_to_width(text_value, max_width, font_size)
    for elem in list(root.iter(g_tag)):
        if elem.attrib.get('aria-label') == aria_label:
            parent = parent_map.get(elem)
            if parent is None:
                continue
            idx = list(parent).index(elem)
            parent.remove(elem)
            txt = ET.Element(text_tag, dict(text_attrib))
            txt.text = fitted
            parent.insert(idx, txt)
            return True
    return False


def _fmt_mm(val):
    dec = _to_decimal(val)
    if dec == dec.to_integral_value():
        return str(int(dec))
    return f'{float(dec):.1f}'.rstrip('0').rstrip('.')


def render_part_label_svg(
    part_title,
    part_ref,
    material,
    revision,
    spec_line='',
    company=None,
    page_id_prefix='lbl_',
    label_size_mm=(90, 50),
    extra_overlay_html='',
    doc_record=None,
):
    """Render official 01-cobalt Part Label SVG (default 90x50mm, adjustable to Xprinter roll size)."""
    svg_path = BRAND_DIR / 'part-label.svg'
    if not svg_path.is_file():
        raise FileNotFoundError(f'Brand Part Label SVG not found: {svg_path}')
    root = ET.fromstring(svg_path.read_bytes())
    _replace_defs_font_css(root)

    customizer = _resolve_company_customizer_dict(company, 'part_label')
    rec_overrides = _extract_record_overrides(doc_record)
    _apply_layl_palette_if_needed(
        root, company, accent_hex_override=customizer.get('accent_hex_override')
    )

    eff_spec = (
        rec_overrides.get('doc_custom_obs_1')
        or rec_overrides.get('doc_custom_subtitle')
        or customizer.get('default_observation_1')
        or customizer.get('custom_doc_category')
        or spec_line
        or 'WORKSHOP SPECIFICATION'
    )
    eff_banner_title = rec_overrides.get('doc_custom_title') or customizer.get('custom_doc_title')
    if eff_banner_title and eff_banner_title != 'PART LABEL':
        _replace_outlined_group_with_text(
            root,
            'PART LABEL',
            eff_banner_title,
            {
                'x': '847', 'y': '70',
                'text-anchor': 'end',
                'font-family': 'Montserrat, Arial, sans-serif',
                'font-size': '17', 'font-weight': '700',
                'fill': BRAND_INK_HEX,
                'data-field': 'part-banner-title',
            },
            450.0,
        )
    for col_idx, orig_lbl, x_coord in (
        (1, 'PART REF.', '53'),
        (2, 'MATERIAL', '325'),
        (3, 'REV.', '621'),
    ):
        c_lbl = customizer.get(f'col_{col_idx}_label')
        if c_lbl and c_lbl != orig_lbl:
            _replace_outlined_group_with_text(
                root,
                orig_lbl,
                c_lbl,
                {
                    'x': x_coord, 'y': '321',
                    'font-family': 'Montserrat, Arial, sans-serif',
                    'font-size': '15', 'font-weight': '600',
                    'fill': BRAND_INK_HEX,
                },
                240.0,
            )

    replacements = (
        (
            'Mounting bracket',
            part_title or 'Part',
            {
                'x': '53', 'y': '234',
                'font-family': 'Montserrat, Arial, sans-serif',
                'font-size': '44', 'font-weight': '700',
                'fill': BRAND_INK_HEX,
                'data-field': 'part-title',
            },
            794.0,
        ),
        (
            'ALT-001',
            part_ref or '-',
            {
                'x': '53', 'y': '373',
                'font-family': 'Montserrat, Arial, sans-serif',
                'font-size': '26', 'font-weight': '600',
                'fill': BRAND_INK_HEX,
                'data-field': 'part-ref',
            },
            255.0,
        ),
        (
            'PETG',
            material or '-',
            {
                'x': '325', 'y': '373',
                'font-family': 'Montserrat, Arial, sans-serif',
                'font-size': '26', 'font-weight': '600',
                'fill': BRAND_INK_HEX,
                'data-field': 'part-material',
            },
            280.0,
        ),
        (
            'A',
            revision or '-',
            {
                'x': '621', 'y': '373',
                'font-family': 'Montserrat, Arial, sans-serif',
                'font-size': '26', 'font-weight': '600',
                'fill': BRAND_INK_HEX,
                'data-field': 'part-revision',
            },
            226.0,
        ),
        (
            'SAMPLE SPECIFICATION',
            eff_spec,
            {
                'x': '53', 'y': '455',
                'font-family': 'Montserrat, Arial, sans-serif',
                'font-size': '15', 'font-weight': '600',
                'fill': '#4E565F',
                'letter-spacing': '0.8',
                'data-field': 'part-spec',
            },
            794.0,
        ),
    )
    for label, val, attrs, max_w in replacements:
        _replace_outlined_group_with_text(root, label, val, attrs, max_w)

    _prefix_defs_ids(root, page_id_prefix)
    _normalize_svg_viewport(root)
    svg_str = ET.tostring(root, encoding='unicode')
    w_str = _fmt_mm(label_size_mm[0])
    h_str = _fmt_mm(label_size_mm[1])
    scale_css = _resolve_company_scale_css(company, label_size_mm, is_thermal=True)
    overlay = str(extra_overlay_html or '')
    return Markup(
        f'<div class="alter3d-brand-svg-page alter3d-part-label-page" '
        f'style="position:relative;width:{w_str}mm;height:{h_str}mm;margin:0;padding:0;overflow:hidden;page-break-after:auto;{scale_css}">'
        f'{svg_str}{overlay}</div>'
    )


def render_fabrication_sheet_svg(
    part_title,
    ref_code,
    material_spec,
    revision_state,
    subtitle='FICHE DE FABRICATION ATELIER',
    notes_lines=None,
    company=None,
    page_id_prefix='fab_',
    doc_record=None,
):
    """Render official 01-cobalt A4 Fabrication Sheet SVG with dynamic workshop specs (shop-floor safe)."""
    svg_path = BRAND_DIR / 'fabrication-sheet.svg'
    if not svg_path.is_file():
        raise FileNotFoundError(f'Brand Fabrication Sheet SVG not found: {svg_path}')
    root = ET.fromstring(svg_path.read_bytes())
    _replace_defs_font_css(root)

    customizer = _resolve_company_customizer_dict(company, 'fabrication_sheet')
    rec_overrides = _extract_record_overrides(doc_record)
    primary_hex, _tint = _apply_layl_palette_if_needed(
        root, company, accent_hex_override=customizer.get('accent_hex_override')
    )

    eff_title = rec_overrides.get('doc_custom_title') or customizer.get('custom_doc_title')
    if eff_title and eff_title != 'Fabrication sheet':
        _replace_outlined_group_with_text(
            root,
            'Fabrication sheet',
            eff_title,
            {
                'x': '58', 'y': '254',
                'font-family': 'Montserrat, Arial, sans-serif',
                'font-size': '48', 'font-weight': '700',
                'fill': '#22252B',
                'data-field': 'sheet-main-title',
            },
            718.0,
        )

    for col_idx, orig_lbl, y_coord in (
        (1, 'PART', '394'),
        (2, 'REFERENCE', '490'),
        (3, 'MATERIAL', '586'),
        (4, 'REVISION', '682'),
        (5, 'NOTES', '799'),
    ):
        c_lbl = customizer.get(f'col_{col_idx}_label')
        if c_lbl and c_lbl != orig_lbl:
            _replace_outlined_group_with_text(
                root,
                orig_lbl,
                c_lbl,
                {
                    'x': '62', 'y': y_coord,
                    'font-family': 'Montserrat, Arial, sans-serif',
                    'font-size': '15', 'font-weight': '600',
                    'fill': '#22252B',
                },
                220.0,
            )

    if customizer.get('bottom_left_footer') and customizer['bottom_left_footer'] != 'ALTER 3D PRINT':
        _replace_outlined_group_with_text(
            root,
            'ALTER 3D PRINT',
            customizer['bottom_left_footer'],
            {
                'x': '62', 'y': '1123',
                'font-family': 'Montserrat, Arial, sans-serif',
                'font-size': '14', 'font-weight': '600',
                'fill': '#22252B',
            },
            420.0,
        )

    eff_subtitle = (
        rec_overrides.get('doc_custom_subtitle')
        or customizer.get('custom_doc_category')
        or subtitle
        or 'WORKSHOP RECORD'
    )

    replacements = (
        (
            'SAMPLE WORKSHOP RECORD',
            eff_subtitle,
            {
                'x': '62', 'y': '302',
                'font-family': 'Montserrat, Arial, sans-serif',
                'font-size': '16', 'font-weight': '600',
                'fill': primary_hex,
                'letter-spacing': '1.0',
                'data-field': 'sheet-subtitle',
            },
            714.0,
        ),
        (
            'Mounting bracket',
            part_title or 'Workshop Part',
            {
                'x': '301', 'y': '394',
                'font-family': 'Montserrat, Arial, sans-serif',
                'font-size': '22', 'font-weight': '700',
                'fill': '#22252B',
                'data-field': 'sheet-part',
            },
            475.0,
        ),
        (
            'ALT-001',
            ref_code or '-',
            {
                'x': '301', 'y': '490',
                'font-family': 'Montserrat, Arial, sans-serif',
                'font-size': '22', 'font-weight': '600',
                'fill': '#22252B',
                'data-field': 'sheet-reference',
            },
            475.0,
        ),
        (
            'PETG',
            material_spec or '-',
            {
                'x': '301', 'y': '586',
                'font-family': 'Montserrat, Arial, sans-serif',
                'font-size': '22', 'font-weight': '600',
                'fill': '#22252B',
                'data-field': 'sheet-material',
            },
            475.0,
        ),
        (
            'A',
            revision_state or '-',
            {
                'x': '301', 'y': '682',
                'font-family': 'Montserrat, Arial, sans-serif',
                'font-size': '22', 'font-weight': '600',
                'fill': '#22252B',
                'data-field': 'sheet-revision',
            },
            475.0,
        ),
    )
    for label, val, attrs, max_w in replacements:
        _replace_outlined_group_with_text(root, label, val, attrs, max_w)

    eff_notes = list(notes_lines or ['', '', ''])
    while len(eff_notes) < 3:
        eff_notes.append('')
    for idx in range(3):
        c_obs = customizer.get(f'default_observation_{idx + 1}')
        if c_obs:
            eff_notes[idx] = c_obs
    if rec_overrides.get('doc_custom_obs_1'):
        eff_notes[0] = rec_overrides['doc_custom_obs_1']
    if rec_overrides.get('doc_custom_obs_2'):
        eff_notes[1] = rec_overrides['doc_custom_obs_2']

    text_tag = f'{{{SVG_NS}}}text'
    note_y_positions = ('846', '910', '974')
    for idx, y_pos in enumerate(note_y_positions):
        note_text = _fit_text_to_width(eff_notes[idx], 714.0, 15.0) if idx < len(eff_notes) else ''
        if note_text:
            note_el = ET.SubElement(
                root,
                text_tag,
                {
                    'x': '62',
                    'y': y_pos,
                    'font-family': 'Montserrat, Arial, sans-serif',
                    'font-size': '15',
                    'font-weight': '500',
                    'fill': '#22252B',
                    'data-field': f'sheet-note-{idx + 1}',
                },
            )
            note_el.text = note_text

    _prefix_defs_ids(root, page_id_prefix)
    _normalize_svg_viewport(root)
    svg_str = ET.tostring(root, encoding='unicode')
    return Markup(
        '<div class="alter3d-brand-svg-page alter3d-fabrication-sheet-page" '
        'style="width:210mm;height:297mm;margin:0;padding:0;overflow:hidden;page-break-after:auto;">'
        f'{svg_str}</div>'
    )


def render_business_cards_svg(company=None, page_id_prefix='bc_'):
    """Render official 02-cobalt-matte 90x51.43mm Co-Founders Business Cards (front & back)."""
    card_paths = (
        BRAND_DIR / 'business-cards' / 'chamil-amine' / 'front.svg',
        BRAND_DIR / 'business-cards' / 'chamil-amine' / 'back.svg',
        BRAND_DIR / 'business-cards' / 'cherouat-chahine' / 'front.svg',
        BRAND_DIR / 'business-cards' / 'cherouat-chahine' / 'back.svg',
    )
    divs = []
    total = len(card_paths)
    for idx, cpath in enumerate(card_paths, start=1):
        if not cpath.is_file():
            raise FileNotFoundError(f'Business card SVG not found: {cpath}')
        root = ET.fromstring(cpath.read_bytes())
        _replace_defs_font_css(root)
        _prefix_defs_ids(root, f'{page_id_prefix}c{idx}_')
        _normalize_svg_viewport(root)
        svg_str = ET.tostring(root, encoding='unicode')
        break_css = 'always' if idx < total else 'auto'
        divs.append(
            f'<div class="alter3d-brand-svg-page alter3d-business-card-page" '
            f'style="width:90mm;height:51.43mm;margin:0;padding:0;overflow:hidden;page-break-after:{break_css};">'
            f'{svg_str}</div>'
        )
    return Markup(''.join(divs))
