"""Creator-grade high-DPI RGBA motion graphics renderer (V1.8).

Renders modern broadcast / YouTube creator graphics (inspired by radial-glow dark-glass
editorial aesthetics) using Pillow + NumPy with real radial gradients, Gaussian neon text
glow, rounded frosted-glass cards, soft multi-layer drop shadows, and split-screen
numbered lists.

Each rendered RGBA PNG is wrapped inside native Kdenlive ``<kdenlivetitle>`` XML via
``<item type="QGraphicsPixmapItem">``, so every graphic remains natively editable in
Kdenlive, animates smoothly via MLT ``qtblend`` keyframes, and renders identically across
both Kdenlive's Project Monitor and headless ``melt`` exports.

SPDX-License-Identifier: GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
"""

from __future__ import annotations

import re
import textwrap
from pathlib import Path
from xml.sax import saxutils

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

# Canvas working resolution for fast (~60 ms/card) crisp rendering; scaled cleanly by QGraphicsPixmapItem transform.
_CANVAS_W = 1920
_CANVAS_H = 1080

_FONT_CANDIDATES_HEAVY: list[tuple[str, int]] = [
    ("/System/Library/Fonts/Avenir Next.ttc", 8),  # Avenir Next Heavy
    ("/System/Library/Fonts/Avenir Next.ttc", 0),  # Avenir Next Bold
    ("/System/Library/Fonts/HelveticaNeue.ttc", 1),  # Helvetica Neue Bold
    ("/System/Library/Fonts/Supplemental/Arial Black.ttf", 0),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
    ("/usr/share/fonts/TTF/DejaVuSans-Bold.ttf", 0),
]
_FONT_CANDIDATES_BOLD: list[tuple[str, int]] = [
    ("/System/Library/Fonts/Avenir Next.ttc", 0),  # Avenir Next Bold
    ("/System/Library/Fonts/Avenir Next.ttc", 2),  # Avenir Next Demi Bold
    ("/System/Library/Fonts/HelveticaNeue.ttc", 1),  # Helvetica Neue Bold
    ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 0),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
    ("/usr/share/fonts/TTF/DejaVuSans-Bold.ttf", 0),
]
_FONT_CANDIDATES_MEDIUM: list[tuple[str, int]] = [
    ("/System/Library/Fonts/Avenir Next.ttc", 2),  # Avenir Next Demi Bold
    ("/System/Library/Fonts/HelveticaNeue.ttc", 10),  # Helvetica Neue Medium
    ("/System/Library/Fonts/HelveticaNeue.ttc", 0),  # Helvetica Neue Regular
    ("/System/Library/Fonts/Supplemental/Arial.ttf", 0),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 0),
    ("/usr/share/fonts/TTF/DejaVuSans.ttf", 0),
]


def _load_font(weight: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    table = (
        _FONT_CANDIDATES_HEAVY
        if weight == "heavy"
        else (_FONT_CANDIDATES_BOLD if weight == "bold" else _FONT_CANDIDATES_MEDIUM)
    )
    for path_str, idx in table:
        if Path(path_str).is_file():
            try:
                return ImageFont.truetype(path_str, max(12, int(size)), index=idx)
            except OSError:
                continue
    return ImageFont.load_default()


def _trim_words(text: str, max_chars: int) -> str:
    """Trim text cleanly on a word boundary so headlines never chop mid-word."""
    cleaned = re.sub(r"\s+", " ", str(text or "").strip())
    if len(cleaned) <= max_chars:
        return cleaned
    words = cleaned.split()
    out: list[str] = []
    for w in words:
        cand = " ".join([*out, w])
        if len(cand) > max_chars and out:
            break
        out.append(w)
    return " ".join(out) if out else cleaned[:max_chars]


def _fit_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    weight: str,
    max_size: int,
    min_size: int,
    max_width: int,
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Select the largest font size in [min_size, max_size] whose rendered width fits ``max_width``."""
    for sz in range(max_size, min_size - 1, -2):
        f = _load_font(weight, sz)
        b = draw.textbbox((0, 0), text, font=f)
        if (b[2] - b[0]) <= max_width:
            return f
    return _load_font(weight, min_size)


def _split_long_opening_title(title: str, subtitle: str) -> tuple[str, str]:
    """Split a long opening title cleanly into headline + subtitle instead of truncating."""
    t = re.sub(r"\s+", " ", str(title or "").strip())
    s = re.sub(r"\s+", " ", str(subtitle or "").strip())
    if s or len(t) <= 26:
        return t, s
    for sep in (": ", " — ", " - ", " | "):
        if sep in t:
            left, right = t.split(sep, 1)
            if len(left.strip()) >= 6 and len(right.strip()) >= 4:
                return left.strip(), right.strip()
    m = re.search(r"\s+(without|with|for|vs\.?|using|from|into)\s+", t, re.IGNORECASE)
    if m and m.start() >= 8 and len(t) - m.start() >= 6:
        return t[: m.start()].strip(), t[m.start() :].strip()
    return t, s
def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    cleaned = (hex_color or "").strip().lstrip("#")
    if len(cleaned) != 6:
        return (56, 148, 255)
    try:
        return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))
    except ValueError:
        return (56, 148, 255)


def _vibrant_accent(hex_color: str) -> tuple[int, int, int]:
    """Lift dark/muted learned accents (e.g. #183868) into a luminous neon-editorial accent."""
    r, g, b = _hex_to_rgb(hex_color)
    mx = max(r, g, b, 1)
    # Push dominant hue toward vibrant creator glow (~235 peak channel) while keeping hue identity
    if mx < 210:
        scale = 235.0 / mx
        r, g, b = (min(255, round(c * scale)) for c in (r, g, b))
    # Prevent washed-out grey if all channels are near-equal
    luma = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0
    if luma < 0.38:
        r, g, b = (min(255, c + 36) for c in (r, g, b))
    return (int(r), int(g), int(b))


def _radial_glow_backdrop(w: int, h: int, accent: tuple[int, int, int], *, opaque: bool = True) -> Image.Image:
    """Smooth deep-black to subtle-accent radial glow canvas (NumPy vectorized)."""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    nx = (xx - w * 0.50) / (w * 0.52)
    ny = (yy - h * 0.48) / (h * 0.56)
    dist_c = np.sqrt(nx * nx + ny * ny)
    glow_c = np.exp(-2.1 * dist_c * dist_c)

    # Secondary soft corner ambient glow (bottom-right, matching dark-blue editorial depth)
    nx2 = (xx - w * 0.86) / (w * 0.45)
    ny2 = (yy - h * 0.85) / (h * 0.45)
    glow_br = np.exp(-2.6 * (nx2 * nx2 + ny2 * ny2))

    # Subtle top-left cool haze
    nx3 = (xx - w * 0.14) / (w * 0.45)
    ny3 = (yy - h * 0.15) / (h * 0.45)
    glow_tl = np.exp(-2.8 * (nx3 * nx3 + ny3 * ny3))

    ar, ag, ab = accent
    base_r, base_g, base_b = 7.0, 10.0, 18.0
    r = np.clip(base_r + ar * (0.24 * glow_c + 0.22 * glow_br + 0.10 * glow_tl), 0, 255)
    g = np.clip(base_g + ag * (0.24 * glow_c + 0.22 * glow_br + 0.10 * glow_tl), 0, 255)
    b = np.clip(base_b + ab * (0.28 * glow_c + 0.26 * glow_br + 0.12 * glow_tl), 0, 255)
    a = np.full((h, w), 255.0 if opaque else 242.0, dtype=np.float32)
    rgba = np.stack([r, g, b, a], axis=-1).astype(np.uint8)
    return Image.fromarray(rgba, mode="RGBA")


def _draw_glow_text(
    canvas: Image.Image,
    xy: tuple[float, float],
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    *,
    fill: tuple[int, int, int, int] = (255, 255, 255, 255),
    glow_rgb: tuple[int, int, int] = (64, 156, 255),
    glow_radius: int = 18,
    glow_alpha: int = 150,
    anchor: str = "la",
) -> Image.Image:
    """Draw crisp typography with a multi-pass soft neon glow underneath."""
    glow_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow_layer)
    gd.text(xy, text, font=font, fill=(glow_rgb[0], glow_rgb[1], glow_rgb[2], glow_alpha), anchor=anchor)
    if glow_radius > 0:
        glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(glow_radius))
    out = Image.alpha_composite(canvas, glow_layer)

    # Subtle dark drop-shadow for razor contrast
    sh_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh_layer)
    sd.text((xy[0], xy[1] + 4), text, font=font, fill=(0, 0, 0, 145), anchor=anchor)
    sh_layer = sh_layer.filter(ImageFilter.GaussianBlur(6))
    out = Image.alpha_composite(out, sh_layer)

    td = ImageDraw.Draw(out)
    td.text(xy, text, font=font, fill=fill, anchor=anchor)
    return out


def _draw_glass_panel(
    canvas: Image.Image,
    box: tuple[int, int, int, int],
    *,
    radius: int = 24,
    accent: tuple[int, int, int] = (64, 156, 255),
    fill_alpha: int = 224,
    border_alpha: int = 135,
    glow_alpha: int = 70,
) -> Image.Image:
    """Draw a sleek rounded frosted dark-glass card with soft ambient shadow & subtle accent glow."""
    x0, y0, x1, y1 = box
    # 1. Soft dark drop shadow + subtle accent halo
    shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle([x0 - 4, y0 + 10, x1 + 4, y1 + 20], radius=radius + 4, fill=(0, 0, 0, 165))
    shadow = shadow.filter(ImageFilter.GaussianBlur(22))
    out = Image.alpha_composite(canvas, shadow)

    halo = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    hd = ImageDraw.Draw(halo)
    hd.rounded_rectangle([x0 - 3, y0 - 3, x1 + 3, y1 + 3], radius=radius + 3, outline=(accent[0], accent[1], accent[2], glow_alpha), width=6)
    halo = halo.filter(ImageFilter.GaussianBlur(14))
    out = Image.alpha_composite(out, halo)

    # 2. Frosted dark glass body with subtle top-to-bottom sheen gradient
    pw, ph = max(1, x1 - x0), max(1, y1 - y0)
    grad = np.linspace(0.0, 1.0, ph, dtype=np.float32)[:, None]
    ar, ag, ab = accent
    r = np.clip(16.0 + (1.0 - grad) * (10.0 + ar * 0.08), 0, 255)
    g = np.clip(20.0 + (1.0 - grad) * (12.0 + ag * 0.08), 0, 255)
    b = np.clip(30.0 + (1.0 - grad) * (16.0 + ab * 0.12), 0, 255)
    a = np.full((ph, pw), float(fill_alpha), dtype=np.float32)
    panel_arr = np.stack([np.broadcast_to(r, (ph, pw)), np.broadcast_to(g, (ph, pw)), np.broadcast_to(b, (ph, pw)), a], axis=-1).astype(np.uint8)
    panel_img = Image.fromarray(panel_arr, mode="RGBA")

    mask = Image.new("L", (pw, ph), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, pw - 1, ph - 1], radius=radius, fill=255)
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    layer.paste(panel_img, (x0, y0), mask)
    out = Image.alpha_composite(out, layer)

    # 3. Crisp luminous 2px border
    border = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    bd = ImageDraw.Draw(border)
    bd.rounded_rectangle([x0, y0, x1, y1], radius=radius, outline=(min(255, ar + 55), min(255, ag + 55), min(255, ab + 55), border_alpha), width=2)
    out = Image.alpha_composite(out, border)
    return out


def render_fullscreen_hero_png(
    *,
    title: str,
    subtitle: str = "",
    accent_hex: str = "#183868",
    out_path: Path,
) -> Path:
    """Full-screen glowing editorial hero card inspired by high-retention dark-glow YouTube explainers."""
    w, h = _CANVAS_W, _CANVAS_H
    accent = _vibrant_accent(accent_hex)
    canvas = _radial_glow_backdrop(w, h, accent, opaque=True)

    # Subtle luminous orbital ring motif in the background (very delicate alpha)
    ring = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    rd = ImageDraw.Draw(ring)
    cx, cy = w // 2, h // 2
    for rx, ry, al in ((620, 410, 28), (780, 520, 16)):
        rd.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], outline=(accent[0], accent[1], accent[2], al), width=2)
    canvas = Image.alpha_composite(canvas, ring)

    # Centered glowing eyebrow kicker pill
    kicker = str(subtitle or "KEY POINT").strip().upper()[:24]
    k_font = _load_font("bold", 26)
    kb = ImageDraw.Draw(canvas).textbbox((0, 0), kicker, font=k_font)
    kw, kh = kb[2] - kb[0], kb[3] - kb[1]
    pill_w = kw + 56
    pill_h = kh + 26
    px0 = cx - pill_w // 2
    py0 = 300
    canvas = _draw_glass_panel(canvas, (px0, py0, px0 + pill_w, py0 + pill_h), radius=pill_h // 2, accent=accent, fill_alpha=155, border_alpha=190, glow_alpha=110)
    canvas = _draw_glow_text(
        canvas,
        (cx, py0 + pill_h // 2),
        kicker,
        k_font,
        fill=(min(255, accent[0] + 95), min(255, accent[1] + 95), min(255, accent[2] + 95), 255),
        glow_rgb=accent,
        glow_radius=8,
        glow_alpha=120,
        anchor="mm",
    )

    # Huge bold centered display headline with neon glow
    clean_title = str(title or "").strip().upper()
    wrapped = textwrap.wrap(clean_title, width=18)[:3] or [clean_title]
    font_sz = 112 if len(wrapped) <= 2 and max(len(x) for x in wrapped) <= 16 else (92 if len(wrapped) <= 2 else 78)
    h_font = _load_font("heavy", font_sz)
    line_step = round(font_sz * 1.18)
    total_h = len(wrapped) * line_step
    y_start = max(435, cy - total_h // 2 + 42)
    for i, line in enumerate(wrapped):
        # First/last emphasis line gets subtle ice-blue luminous tint; others pure crisp white
        is_accent_line = len(wrapped) >= 2 and i == len(wrapped) - 1
        fill = (205, 232, 255, 255) if is_accent_line else (255, 255, 255, 255)
        canvas = _draw_glow_text(
            canvas,
            (cx, y_start + i * line_step),
            line,
            h_font,
            fill=fill,
            glow_rgb=accent,
            glow_radius=24,
            glow_alpha=175 if is_accent_line else 125,
            anchor="mm",
        )

    # Sleek glowing accent rule below headline
    rule_y = min(h - 190, y_start + (len(wrapped) - 1) * line_step + round(font_sz * 0.85))
    rule = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    rld = ImageDraw.Draw(rule)
    rld.rounded_rectangle([cx - 110, rule_y, cx + 110, rule_y + 6], radius=3, fill=(accent[0], accent[1], accent[2], 235))
    rule_glow = rule.filter(ImageFilter.GaussianBlur(10))
    canvas = Image.alpha_composite(canvas, rule_glow)
    canvas = Image.alpha_composite(canvas, rule)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, format="PNG", optimize=True)
    return out_path


def render_split_list_png(
    *,
    header: str,
    items: list[str],
    accent_hex: str = "#183868",
    out_path: Path,
) -> Path:
    """Floating right-side frosted-glass numbered list card (keeps centered speaker & bottom captions 100% clear)."""
    w, h = _CANVAS_W, _CANVAS_H
    accent = _vibrant_accent(accent_hex)
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))

    clean_items = [re.sub(r"^\d+[.)]\s*", "", str(x).strip()) for x in items if str(x).strip()][:5]
    n_items = max(1, len(clean_items))

    # Sleek floating right-side glass sidebar well clear of a centered talking head (x >= 1220) and bottom captions (y <= 870)
    x0, x1 = 1220, 1852
    row_step = 104 if n_items <= 4 else 92
    card_h = min(770, 168 + n_items * row_step + 28)
    y0 = max(76, (h - 140 - card_h) // 2)
    y1 = y0 + card_h

    canvas = _draw_glass_panel(canvas, (x0, y0, x1, y1), radius=28, accent=accent, fill_alpha=232, border_alpha=155, glow_alpha=105)

    # Top glowing accent bar inside header
    cx = (x0 + x1) // 2
    hdr = str(header or "KEY POINTS").strip().upper()[:22]
    h_font = _load_font("heavy", 46 if len(hdr) <= 14 else 38)
    canvas = _draw_glow_text(
        canvas,
        (cx, y0 + 62),
        hdr,
        h_font,
        fill=(min(255, accent[0] + 80), min(255, accent[1] + 95), min(255, accent[2] + 115), 255),
        glow_rgb=accent,
        glow_radius=14,
        glow_alpha=170,
        anchor="mm",
    )
    div = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(div).rounded_rectangle([x0 + 40, y0 + 106, x1 - 40, y0 + 110], radius=2, fill=(accent[0], accent[1], accent[2], 170))
    canvas = Image.alpha_composite(canvas, div.filter(ImageFilter.GaussianBlur(4)))
    canvas = Image.alpha_composite(canvas, div)

    num_font = _load_font("heavy", 28)
    row_y0 = y0 + 158
    for idx, txt in enumerate(clean_items, start=1):
        ry = row_y0 + (idx - 1) * row_step
        canvas = _draw_glass_panel(
            canvas,
            (x0 + 32, ry - 32, x1 - 32, ry + 38),
            radius=16,
            accent=accent,
            fill_alpha=150,
            border_alpha=80,
            glow_alpha=35,
        )
        bx0, by0 = x0 + 48, ry - 20
        badge = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(badge).rounded_rectangle([bx0, by0, bx0 + 44, by0 + 44], radius=12, fill=(accent[0], accent[1], accent[2], 240))
        canvas = Image.alpha_composite(canvas, badge.filter(ImageFilter.GaussianBlur(8)))
        canvas = Image.alpha_composite(canvas, badge)
        canvas = _draw_glow_text(canvas, (bx0 + 22, by0 + 22), str(idx), num_font, fill=(255, 255, 255, 255), glow_rgb=accent, glow_radius=3, glow_alpha=80, anchor="mm")
        item_txt = _trim_words(txt, 26)
        row_font = _fit_font(ImageDraw.Draw(canvas), item_txt, "bold", 34 if n_items <= 4 else 30, 22, (x1 - 32) - (bx0 + 62) - 16)
        canvas = _draw_glow_text(
            canvas,
            (bx0 + 62, by0 + 22),
            item_txt,
            row_font,
            fill=(248, 251, 255, 255),
            glow_rgb=accent,
            glow_radius=5,
            glow_alpha=60,
            anchor="lm",
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, format="PNG", optimize=True)
    return out_path


def render_glass_callout_png(
    *,
    title: str,
    badge: str = "KEY POINT",
    subtitle: str = "",
    position: str = "top_right",
    accent_hex: str = "#183868",
    out_path: Path,
) -> Path:
    """Floating frosted dark-glass callout / topic pill with soft shadow & glowing accent badge."""
    w, h = _CANVAS_W, _CANVAS_H
    accent = _vibrant_accent(accent_hex)
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))

    title_str = _trim_words(title, 38)
    badge_str = _trim_words(badge, 18).upper()
    sub_str = _trim_words(subtitle, 44)

    probe = ImageDraw.Draw(canvas)
    t_font = _fit_font(probe, title_str, "bold", 40, 28, 720)
    b_font = _load_font("heavy", 20)
    s_font = _fit_font(probe, sub_str, "medium", 26, 20, 720) if sub_str else _load_font("medium", 26)
    tb = probe.textbbox((0, 0), title_str, font=t_font)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    sw = probe.textbbox((0, 0), sub_str, font=s_font)[2] if sub_str else 0
    bw = (probe.textbbox((0, 0), badge_str, font=b_font)[2] + 36) if badge_str else 0

    card_w = min(820, max(400, max(tw, sw, bw) + 96))
    card_h = 166 if (badge_str and sub_str) else (142 if (badge_str or sub_str) else 108)
    mx, my = 84, 74
    if position == "top_left":
        x0, y0 = mx, my
    elif position == "bottom_left":
        x0, y0 = mx, h - my - card_h - 110
    elif position == "bottom_right":
        x0, y0 = w - mx - card_w, h - my - card_h - 110
    elif position == "top_center":
        x0, y0 = (w - card_w) // 2, my
    else:  # top_right
        x0, y0 = w - mx - card_w, my

    canvas = _draw_glass_panel(canvas, (x0, y0, x0 + card_w, y0 + card_h), radius=24, accent=accent, fill_alpha=224, border_alpha=150, glow_alpha=95)

    # Left luminous vertical accent pill inside card
    bar = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(bar).rounded_rectangle([x0 + 18, y0 + 22, x0 + 26, y0 + card_h - 22], radius=4, fill=(accent[0], accent[1], accent[2], 255))
    canvas = Image.alpha_composite(canvas, bar.filter(ImageFilter.GaussianBlur(6)))
    canvas = Image.alpha_composite(canvas, bar)

    tx = x0 + 48
    cur_y = y0 + 24
    if badge_str:
        pill_h = 34
        pill_w = min(card_w - 80, bw)
        bp = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(bp).rounded_rectangle([tx, cur_y, tx + pill_w, cur_y + pill_h], radius=10, fill=(accent[0], accent[1], accent[2], 225))
        canvas = Image.alpha_composite(canvas, bp.filter(ImageFilter.GaussianBlur(6)))
        canvas = Image.alpha_composite(canvas, bp)
        canvas = _draw_glow_text(canvas, (tx + pill_w // 2, cur_y + pill_h // 2), badge_str, b_font, fill=(255, 255, 255, 255), glow_rgb=accent, glow_radius=3, glow_alpha=60, anchor="mm")
        cur_y += pill_h + 18

    canvas = _draw_glow_text(canvas, (tx, cur_y), title_str, t_font, fill=(255, 255, 255, 255), glow_rgb=accent, glow_radius=8, glow_alpha=75, anchor="la")
    if sub_str:
        canvas = _draw_glow_text(
            canvas,
            (tx, cur_y + th + 14),
            sub_str,
            s_font,
            fill=(min(255, accent[0] + 95), min(255, accent[1] + 95), min(255, accent[2] + 95), 245),
            glow_rgb=accent,
            glow_radius=4,
            glow_alpha=50,
            anchor="la",
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, format="PNG", optimize=True)
    return out_path


def render_opening_title_png(
    *,
    title: str,
    subtitle: str = "",
    accent_hex: str = "#183868",
    out_path: Path,
) -> Path:
    """Sleek floating upper-band opening title with subtle top gradient vignette & glowing display type."""
    w, h = _CANVAS_W, _CANVAS_H
    accent = _vibrant_accent(accent_hex)
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))

    # Subtle top atmospheric fade (zero boxy rectangle!)
    vig_h = 310
    grad = np.linspace(1.0, 0.0, vig_h, dtype=np.float32)[:, None] ** 1.6
    arr = np.zeros((vig_h, w, 4), dtype=np.uint8)
    arr[:, :, 0] = 6
    arr[:, :, 1] = 10
    arr[:, :, 2] = 20
    arr[:, :, 3] = np.clip(grad * 190.0, 0, 255).astype(np.uint8)
    canvas.alpha_composite(Image.fromarray(arr, mode="RGBA"), (0, 0))

    cx = w // 2
    main_t, sub_t = _split_long_opening_title(title, subtitle)
    t_str = _trim_words(main_t, 44).upper()
    probe = ImageDraw.Draw(canvas)
    t_font = _fit_font(probe, t_str, "heavy", 64 if len(t_str) <= 24 else 56, 36, w - 220)
    canvas = _draw_glow_text(canvas, (cx, 104), t_str, t_font, fill=(255, 255, 255, 255), glow_rgb=accent, glow_radius=18, glow_alpha=175, anchor="mm")

    # Sleek glowing accent underline
    rule = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(rule).rounded_rectangle([cx - 120, 148, cx + 120, 154], radius=3, fill=(accent[0], accent[1], accent[2], 240))
    canvas = Image.alpha_composite(canvas, rule.filter(ImageFilter.GaussianBlur(8)))
    canvas = Image.alpha_composite(canvas, rule)

    if sub_t:
        s_str = _trim_words(sub_t, 52).upper()
        s_font = _fit_font(probe, s_str, "bold", 28, 20, w - 280)
        canvas = _draw_glow_text(
            canvas,
            (cx, 188),
            s_str,
            s_font,
            fill=(min(255, accent[0] + 100), min(255, accent[1] + 100), min(255, accent[2] + 100), 245),
            glow_rgb=accent,
            glow_radius=6,
            glow_alpha=100,
            anchor="mm",
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, format="PNG", optimize=True)
    return out_path


def wrap_png_as_kdenlivetitle(
    png_path: Path | str,
    *,
    width: int,
    height: int,
    duration_frames: int,
) -> str:
    """Wrap a rendered 1920x1080 RGBA PNG inside a native Kdenlive ``kdenlivetitle`` XML producer."""
    sx = float(width) / float(_CANVAS_W)
    sy = float(height) / float(_CANVAS_H)
    esc_url = saxutils.escape(str(Path(png_path).resolve()))
    out_f = max(0, int(duration_frames) - 1)
    return (
        f'<kdenlivetitle LC_NUMERIC="C" duration="{int(duration_frames)}" '
        f'out="{out_f}" width="{int(width)}" height="{int(height)}">'
        f'<item type="QGraphicsPixmapItem" z-index="0">'
        f'<position x="0" y="0"><transform>{sx:.6f},0,0,0,{sy:.6f},0,0,0,1</transform></position>'
        f'<content url="{esc_url}"/>'
        f"</item>"
        f"</kdenlivetitle>"
    )


__all__ = [
    "render_fullscreen_hero_png",
    "render_glass_callout_png",
    "render_opening_title_png",
    "render_split_list_png",
    "wrap_png_as_kdenlivetitle",
]
