import base64
import io
import math

from PIL import Image, ImageDraw, ImageFont


FILAMENT_BRAND_SELECTION = [
    ('bambu_lab', 'Bambu Lab'),
    ('sunlu', 'SUNLU'),
    ('esun', 'eSUN'),
    ('polymaker', 'Polymaker'),
    ('creality', 'Creality'),
    ('elegoo', 'Elegoo'),
    ('anycubic', 'Anycubic'),
    ('prusament', 'Prusament'),
    ('eryone', 'Eryone'),
    ('jayo', 'Jayo'),
    ('kingroon', 'Kingroon'),
    ('generic_local', 'Générique / Local'),
    ('unknown', 'Sans marque'),
]

FILAMENT_BRAND_URLS = {
    'bambu_lab': 'https://eu.store.bambulab.com/collections/bambu-lab-3d-printer-filament',
    'sunlu': 'https://www.sunlu.com/collections/filament',
    'esun': 'https://www.esun3d.com/products/',
    'polymaker': 'https://polymaker.com/',
    'creality': 'https://www.creality.com/collections/3d-printer-filaments',
    'elegoo': 'https://www.elegoo.com/collections/3d-printer-filament',
    'anycubic': 'https://www.anycubic.com/collections/3d-printer-filament',
    'prusament': 'https://www.prusa3d.com/category/prusament/',
    'eryone': 'https://eryone3d.com/',
    'jayo': 'https://www.jayo3d.com/',
    'kingroon': 'https://kingroon.com/collections/3d-printer-filament',
    'generic_local': '',
    'unknown': '',
}

_BRAND_STYLES = {
    'bambu_lab': {
        'label': 'BAMBU LAB',
        'flange': (48, 53, 62),
        'rim': (32, 36, 44),
        'accent': (0, 174, 66),
        'text': (248, 250, 252),
        'pattern': 'bambu_rfid',
    },
    'sunlu': {
        'label': 'SUNLU',
        'flange': (32, 35, 42),
        'rim': (20, 22, 28),
        'accent': (245, 158, 11),
        'text': (255, 255, 255),
        'pattern': 'slots',
    },
    'esun': {
        'label': 'eSUN',
        'flange': (72, 82, 96),
        'rim': (52, 60, 72),
        'accent': (14, 165, 233),
        'text': (248, 250, 252),
        'pattern': 'translucent',
    },
    'polymaker': {
        'label': 'POLYMAKER',
        'flange': (184, 146, 102),
        'rim': (146, 110, 72),
        'accent': (13, 148, 136),
        'text': (255, 255, 255),
        'pattern': 'cardboard',
    },
    'creality': {
        'label': 'CREALITY',
        'flange': (42, 46, 54),
        'rim': (26, 30, 36),
        'accent': (34, 197, 94),
        'text': (248, 250, 252),
        'pattern': 'slots',
    },
    'elegoo': {
        'label': 'ELEGOO',
        'flange': (52, 56, 65),
        'rim': (34, 38, 45),
        'accent': (56, 189, 248),
        'text': (248, 250, 252),
        'pattern': 'cardboard',
    },
    'anycubic': {
        'label': 'ANYCUBIC',
        'flange': (40, 45, 56),
        'rim': (26, 30, 38),
        'accent': (59, 130, 246),
        'text': (248, 250, 252),
        'pattern': 'slots',
    },
    'prusament': {
        'label': 'PRUSAMENT',
        'flange': (38, 41, 48),
        'rim': (24, 26, 32),
        'accent': (249, 115, 22),
        'text': (255, 255, 255),
        'pattern': 'hex',
    },
    'eryone': {
        'label': 'ERYONE',
        'flange': (56, 58, 66),
        'rim': (38, 40, 48),
        'accent': (217, 119, 6),
        'text': (248, 250, 252),
        'pattern': 'slots',
    },
    'jayo': {
        'label': 'JAYO',
        'flange': (36, 38, 46),
        'rim': (22, 24, 30),
        'accent': (220, 38, 38),
        'text': (255, 255, 255),
        'pattern': 'slots',
    },
    'kingroon': {
        'label': 'KINGROON',
        'flange': (48, 54, 66),
        'rim': (30, 36, 46),
        'accent': (234, 88, 12),
        'text': (255, 255, 255),
        'pattern': 'slots',
    },
    'generic_local': {
        'label': None,
        'flange': (62, 68, 78),
        'rim': (42, 46, 54),
        'accent': (100, 116, 139),
        'text': (248, 250, 252),
        'pattern': 'unbranded',
    },
    'unknown': {
        'label': None,
        'flange': (62, 68, 78),
        'rim': (42, 46, 54),
        'accent': (100, 116, 139),
        'text': (248, 250, 252),
        'pattern': 'unbranded',
    },
}


def normalize_filament_hex(color_hex, default='#222222'):
    raw = str(color_hex or '').strip().lstrip('#')
    if len(raw) >= 6:
        try:
            int(raw[:6], 16)
            return f'#{raw[:6].upper()}'
        except ValueError:
            pass
    return default


def _hex_to_rgb(color_hex):
    norm = normalize_filament_hex(color_hex)
    return (int(norm[1:3], 16), int(norm[3:5], 16), int(norm[5:7], 16))


def _clamp_rgb(r, g, b):
    return (max(0, min(255, int(r))), max(0, min(255, int(g))), max(0, min(255, int(b))))


def _blend_rgb(c1, c2, t):
    u = max(0.0, min(1.0, float(t)))
    return _clamp_rgb(
        c1[0] * (1.0 - u) + c2[0] * u,
        c1[1] * (1.0 - u) + c2[1] * u,
        c1[2] * (1.0 - u) + c2[2] * u,
    )


def _draw_ellipse_band_highlight(draw, cx, cy, rx, ry, filament_rgb, is_brillant):
    """Draw individual filament strand rings & specular/matte finish highlight across coil cross-section."""
    base_dark = _blend_rgb(filament_rgb, (16, 18, 24), 0.35)
    highlight = _blend_rgb(filament_rgb, (255, 255, 255), 0.62 if is_brillant else 0.24)
    # Visible wound strands around the exposed coil body
    steps = 18
    for idx in range(steps):
        t = idx / float(steps - 1)
        x_off = -34 + int(t * 76)
        y_off = 14 - int(t * 32)
        shade = 0.55 + 0.45 * math.sin(t * math.pi)
        strand_col = _blend_rgb(base_dark, filament_rgb, shade)
        draw.ellipse(
            (cx + x_off - rx, cy + y_off - ry, cx + x_off + rx, cy + y_off + ry),
            fill=strand_col,
        )
    # Top-left finish sheen arc
    sheen_w = 18 if is_brillant else 28
    draw.arc(
        (cx - 24 - rx + 10, cy + 10 - ry + 10, cx + 38 + rx - 10, cy - 12 + ry - 10),
        start=205,
        end=268,
        fill=highlight,
        width=sheen_w,
    )
    if is_brillant:
        spec = _blend_rgb(filament_rgb, (255, 255, 255), 0.85)
        draw.arc(
            (cx - 12 - rx + 18, cy + 5 - ry + 18, cx + 26 + rx - 18, cy - 8 + ry - 18),
            start=216,
            end=255,
            fill=spec,
            width=7,
        )


def render_filament_spool_png_b64(brand_code, color_hex, finish='matte', material='PLA'):
    """Render a crisp 512x512 studio 3D filament spool PNG (zero text/logo for generic/unknown)."""
    bcode = brand_code if brand_code in _BRAND_STYLES else 'generic_local'
    style = _BRAND_STYLES[bcode]
    fil_rgb = _hex_to_rgb(color_hex)
    is_brillant = (finish or 'matte') == 'brillant'

    # Render at 1024x1024 and downsample with LANCZOS for crisp anti-aliased edges
    sz = 1024
    img = Image.new('RGB', (sz, sz), (246, 248, 252))
    draw = ImageDraw.Draw(img)

    # Studio framing border & soft floor shadow ellipse
    draw.rectangle((0, 0, sz - 1, sz - 1), outline=(224, 229, 238), width=4)
    draw.ellipse((150, 770, 890, 916), fill=(224, 230, 240))
    draw.ellipse((210, 795, 830, 892), fill=(210, 218, 230))

    cx, cy = 512, 488
    dx, dy = 66, 26
    rx_f, ry_f = 264, 356
    rx_c, ry_c = 228, 306

    flange_col = style['flange']
    rim_col = style['rim']
    if style['pattern'] == 'translucent':
        flange_col = _blend_rgb(flange_col, fil_rgb, 0.16)

    # 1. Back flange (slightly darker shaded depth)
    bx, by = cx + dx, cy - dy
    back_rim = _blend_rgb(rim_col, (12, 14, 18), 0.25)
    draw.ellipse((bx - rx_f - 10, by - ry_f, bx + rx_f + 10, by + ry_f), fill=back_rim)
    draw.ellipse((bx - rx_f, by - ry_f, bx + rx_f, by + ry_f), fill=_blend_rgb(flange_col, (16, 18, 24), 0.18))

    # 2. Wound 3D filament coil with winding grooves + matte/brillant specular
    _draw_ellipse_band_highlight(draw, cx, cy, rx_c, ry_c, fil_rgb, is_brillant=is_brillant)
    # Subtle coil texture lines on exposed front edge
    for ring_off in range(-28, 32, 8):
        draw.arc(
            (cx - ring_off - rx_c + 4, cy + ring_off // 2 - ry_c + 4, cx - ring_off + rx_c - 4, cy + ring_off // 2 + ry_c - 4),
            start=290,
            end=70,
            fill=_blend_rgb(fil_rgb, (16, 18, 22), 0.28),
            width=2,
        )

    # 3. Front flange (3D rim bevel + face)
    fx, fy = cx - dx, cy + dy
    draw.ellipse((fx - rx_f - 14, fy - ry_f, fx + rx_f + 14, fy + ry_f), fill=rim_col)
    draw.ellipse((fx - rx_f, fy - ry_f, fx + rx_f, fy + ry_f), fill=flange_col)
    draw.ellipse((fx - rx_f + 6, fy - ry_f + 6, fx + rx_f - 6, fy + ry_f - 6), outline=_blend_rgb(flange_col, (255, 255, 255), 0.14), width=3)

    # 4. Brand-specific flange perforations revealing true filament color underneath
    pat = style['pattern']
    if pat == 'hex':
        for ang_deg in range(0, 360, 45):
            rad = math.radians(ang_deg)
            hx = fx + int(math.cos(rad) * 165)
            hy = fy + int(math.sin(rad) * 224)
            pts = [
                (hx + int(math.cos(math.radians(a)) * 28), hy + int(math.sin(math.radians(a)) * 36))
                for a in range(0, 360, 60)
            ]
            draw.polygon(pts, fill=fil_rgb, outline=rim_col)
    elif pat in ('slots', 'bambu_rfid'):
        for ang_deg in (20, 110, 200, 290):
            rad = math.radians(ang_deg)
            sx = fx + int(math.cos(rad) * 168)
            sy = fy + int(math.sin(rad) * 226)
            draw.ellipse((sx - 24, sy - 32, sx + 24, sy + 32), fill=fil_rgb, outline=rim_col, width=3)

    # Loose filament strand tip clipped neatly at flange rim
    draw.line([(fx + 170, fy - 120), (fx + 216, fy - 148)], fill=fil_rgb, width=9)

    # 5. Center hub + arbor hole showing inner filament coil wall
    hub_rx, hub_ry = 112, 150
    hub_col = _blend_rgb(flange_col, (22, 26, 34), 0.25)
    draw.ellipse((fx - hub_rx, fy - hub_ry, fx + hub_rx, fy + hub_ry), fill=hub_col, outline=style['accent'] if pat != 'unbranded' else rim_col, width=8)
    arbor_rx, arbor_ry = 68, 92
    draw.ellipse((fx - arbor_rx, fy - arbor_ry, fx + arbor_rx, fy + arbor_ry), fill=(216, 222, 232), outline=(148, 163, 184), width=4)
    # Inner arbor cylinder depth cue
    draw.arc((fx - arbor_rx + 8, fy - arbor_ry + 4, fx + arbor_rx + 28, fy + arbor_ry - 4), start=110, end=250, fill=(100, 116, 139), width=14)

    # 6. Brand badge (STRICTLY omitted for generic_local / unknown -> zero text/logo!)
    label = style.get('label')
    if label:
        try:
            font_brand = ImageFont.load_default(size=30)
            font_mat = ImageFont.load_default(size=22)
        except TypeError:
            font_brand = ImageFont.load_default()
            font_mat = font_brand

        # Brand pill placed cleanly on lower-front flange face
        badge_w = max(210, len(label) * 22 + 44)
        bx0 = fx - badge_w // 2
        by0 = fy + 162
        draw.rounded_rectangle((bx0, by0, bx0 + badge_w, by0 + 54), radius=14, fill=style['accent'], outline=(255, 255, 255), width=3)
        tb = draw.textbbox((0, 0), label, font=font_brand)
        tw = tb[2] - tb[0]
        th = tb[3] - tb[1]
        draw.text((fx - tw // 2, by0 + (54 - th) // 2 - 2), label, fill=style['text'], font=font_brand)

        # Bambu RFID subtle top tag / material pill
        if pat == 'bambu_rfid':
            draw.rounded_rectangle((fx - 46, fy - 224, fx + 46, fy - 186), radius=8, fill=(248, 250, 252), outline=style['accent'], width=3)
            draw.text((fx - 28, fy - 216), 'RFID', fill=(22, 28, 38), font=font_mat)
        mat_txt = str(material or 'PLA').strip()[:8]
        if mat_txt:
            mb = draw.textbbox((0, 0), mat_txt, font=font_mat)
            mw = mb[2] - mb[0]
            draw.rounded_rectangle((fx - mw // 2 - 18, fy - 172, fx + mw // 2 + 18, fy - 134), radius=8, fill=(24, 28, 36), outline=(226, 232, 240), width=2)
            draw.text((fx - mw // 2, fy - 165), mat_txt, fill=(248, 250, 252), font=font_mat)

    out_img = img.resize((512, 512), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out_img.save(buf, format='PNG', optimize=True)
    return base64.b64encode(buf.getvalue()).decode('ascii')
