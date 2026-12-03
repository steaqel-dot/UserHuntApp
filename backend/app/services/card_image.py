"""Share card PNG (1200x630) rendered with Pillow; served from MEDIA_DIR/cards."""

from __future__ import annotations

import hashlib
import os
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from app.config import get_settings

WIDTH, HEIGHT = 1200, 630
ACCENT = (22, 141, 226)
TEXT = (12, 24, 37)
MUTED = (133, 146, 163)
STATUS_COLORS = {
    'free': ((232, 247, 239), (24, 160, 88)),
    'fragment_available': ((240, 238, 254), (106, 92, 240)),
    'fragment_sold': ((238, 242, 246), (106, 92, 240)),
    'taken': ((238, 242, 246), (74, 88, 104)),
    'invalid': ((238, 242, 246), (133, 146, 163)),
    'fragment_unknown': ((255, 245, 224), (217, 138, 0)),
    'error': ((253, 236, 236), (229, 72, 77)),
    None: ((238, 242, 246), (133, 146, 163)),
}
LABELS = {
    'ru': {'free': 'Свободен', 'taken': 'Занят', 'invalid': 'Недоступен', 'fragment_available': 'Продаётся на Fragment',
           'fragment_sold': 'Продан на Fragment', 'fragment_unknown': 'Fragment: нет данных', 'error': 'Ошибка проверки',
           None: 'Не проверен', 'checked': 'Проверено', 'price': 'Цена'},
    'en': {'free': 'Available', 'taken': 'Taken', 'invalid': 'Unavailable', 'fragment_available': 'For sale on Fragment',
           'fragment_sold': 'Sold on Fragment', 'fragment_unknown': 'Fragment: no data', 'error': 'Check failed',
           None: 'Not checked', 'checked': 'Checked', 'price': 'Price'},
}

_FONT_DIRS = ['/usr/share/fonts/truetype/dejavu', '/usr/share/fonts/dejavu', '/usr/share/fonts/TTF']


def status_label(status: str | None, lang: str) -> str:
    return LABELS.get(lang, LABELS['en']).get(status, status or '')


def _font(size: int, bold: bool = True):
    name = 'DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf'
    for d in _FONT_DIRS:
        p = os.path.join(d, name)
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default(size=size)


def _fit(draw: ImageDraw.ImageDraw, text: str, max_w: int, start: int) -> ImageFont.FreeTypeFont:
    size = start
    while size > 40:
        f = _font(size)
        if draw.textlength(text, font=f) <= max_w:
            return f
        size -= 6
    return _font(size)


def render(card: dict, lang: str) -> str:
    """Renders (or reuses) the card image. Returns the path relative to MEDIA_DIR."""
    s = get_settings()
    frag = card.get('fragment') or {}
    checked = card.get('checked_at')
    checked_s = checked.strftime('%Y-%m-%d %H:%M UTC') if isinstance(checked, datetime) else (checked or '')
    sig = f"{card['username']}|{card['status']}|{card['rare_score']}|{frag.get('price_ton')}|{checked_s}|{lang}"
    name = f"{card['username']}-{hashlib.sha1(sig.encode()).hexdigest()[:12]}.png"
    rel = f'cards/{name}'
    out = Path(s.media_dir) / rel
    if out.exists():
        return rel
    out.parent.mkdir(parents=True, exist_ok=True)

    img = Image.new('RGB', (WIDTH, HEIGHT), (255, 255, 255))
    d = ImageDraw.Draw(img)
    # soft blue corner
    d.ellipse((WIDTH - 360, -260, WIDTH + 260, 360), fill=(238, 246, 253))
    d.rounded_rectangle((0, 0, WIDTH - 1, HEIGHT - 1), radius=0, outline=(231, 236, 242), width=2)

    # brand
    d.rounded_rectangle((64, 56, 112, 104), radius=14, fill=ACCENT)
    d.text((88, 80), 'U', font=_font(30), fill='white', anchor='mm')
    d.text((128, 80), 'UserHunt', font=_font(32), fill=TEXT, anchor='lm')

    # username
    uname = '@' + card['username']
    f = _fit(d, uname, 760, 112)
    d.text((64, 250), '@', font=f, fill=ACCENT, anchor='ls')
    d.text((64 + d.textlength('@', font=f), 250), card['username'], font=f, fill=TEXT, anchor='ls')

    # status pill
    st = card.get('status')
    bg, fg = STATUS_COLORS.get(st, STATUS_COLORS[None])
    label = status_label(st, lang)
    pf = _font(34)
    w = int(d.textlength(label, font=pf)) + 72
    d.rounded_rectangle((64, 300, 64 + w, 364), radius=32, fill=bg)
    d.ellipse((92, 324, 108, 340), fill=fg)
    d.text((124, 332), label, font=pf, fill=fg, anchor='lm')

    # details
    y = 440
    small = _font(28, bold=False)
    if frag.get('price_ton'):
        price = f"{int(float(frag['price_ton'])):,}".replace(',', ' ') + ' TON'
        d.text((64, y), f"{LABELS.get(lang, LABELS['en'])['price']}: {price}", font=_font(32), fill=TEXT)
        y += 56
    if checked_s:
        d.text((64, y), f"{LABELS.get(lang, LABELS['en'])['checked']}: {checked_s}", font=small, fill=MUTED)
    d.text((64, HEIGHT - 70), f't.me/{s.bot_username}', font=small, fill=MUTED)

    # rare score ring
    cx, cy, r = 980, 330, 130
    score = int(card['rare_score'])
    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(238, 242, 246), width=22)
    ring = (106, 92, 240) if score >= 80 else ACCENT if score >= 60 else (24, 160, 88) if score >= 35 else MUTED
    d.arc((cx - r, cy - r, cx + r, cy + r), start=-90, end=-90 + 360 * score / 100, fill=ring, width=22)
    d.text((cx, cy - 8), str(score), font=_font(96), fill=ring, anchor='mm')
    d.text((cx, cy + 62), 'Rare Score', font=_font(26, bold=False), fill=MUTED, anchor='mm')

    tmp = out.with_suffix('.tmp')
    img.save(tmp, 'PNG', optimize=True)
    tmp.replace(out)
    return rel
