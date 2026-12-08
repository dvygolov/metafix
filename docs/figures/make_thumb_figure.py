"""Figure «Вшитое превью IFD1»: метаданные от донора, превью — чужое.

1200x630, реальные фото: source/cat.png (донор) и source/rich.png (наша картинка).
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(__file__).resolve().parent
SRC = OUT / "source"

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
MONO_B = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"

BG = (246, 244, 238)
INK = (30, 32, 36)
MUTED = (110, 112, 118)
ACCENT = (232, 178, 20)
ACCENT_DK = (170, 124, 0)
RED = (198, 61, 55)
RED_SOFT = (250, 234, 232)
BOX = (255, 255, 255)
LINE = (214, 211, 202)

W, H = 1200, 630


def _f(size, bold=False):
    return ImageFont.truetype(FONT_B if bold else FONT, size)


def _m(size, bold=False):
    return ImageFont.truetype(MONO_B if bold else MONO, size)


# --------------------------------------------------------------------------- #
# primitives
# --------------------------------------------------------------------------- #
def canvas(w=W, h=H):
    im = Image.new("RGB", (w, h), BG)
    return im, ImageDraw.Draw(im)


def soft_shadow(im, rects, radius=20, blur=14, dy=6, strength=46):
    """rects: [(x0, y0, x1, y1)] — мягкая тень под карточками."""
    layer = Image.new("L", im.size, 0)
    ld = ImageDraw.Draw(layer)
    for (x0, y0, x1, y1) in rects:
        ld.rounded_rectangle([x0, y0 + dy, x1, y1 + dy], radius=radius,
                             fill=strength)
    layer = layer.filter(ImageFilter.GaussianBlur(blur))
    shade = Image.new("RGB", im.size, (78, 70, 56))
    im.paste(shade, (0, 0), layer)


def rounded_image(im, src_img, x, y, w, h, radius=14):
    """Вставить фото со скруглёнными углами."""
    photo = src_img.resize((w, h), Image.LANCZOS)
    ss = 4
    mask = Image.new("L", (w * ss, h * ss), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, w * ss - 1, h * ss - 1], radius=radius * ss, fill=255)
    mask = mask.resize((w, h), Image.LANCZOS)
    im.paste(photo, (x, y), mask)


def text_c(d, cx, y, s, font, fill):
    bb = d.textbbox((0, 0), s, font=font)
    d.text((cx - (bb[2] - bb[0]) / 2 - bb[0], y - bb[1]), s, font=font, fill=fill)
    return bb[3] - bb[1]


def arrow_right(d, x1, x2, y, col=ACCENT, w=6, head=18):
    d.line([x1, y, x2 - head + 2, y], fill=col, width=w)
    d.polygon([(x2, y), (x2 - head, y - head * 0.72), (x2 - head, y + head * 0.72)],
              fill=col)


def chip(d, x, y, parts, font, pad_x=14, pad_y=8, fill=BOX, outline=LINE,
         radius=9, width=2, gap=0):
    """Плашка по ширине текста. parts = [(text, color), ...]."""
    tw = sum(d.textlength(t, font=font) for t, _ in parts) + gap * (len(parts) - 1)
    h = font.size + 2 * pad_y + 2
    d.rounded_rectangle([x, y, x + tw + 2 * pad_x, y + h], radius=radius,
                        fill=fill, outline=outline, width=width)
    cx = x + pad_x
    for t, col in parts:
        d.text((cx, y + pad_y), t, font=font, fill=col)
        cx += d.textlength(t, font=font) + gap
    return tw + 2 * pad_x, h


# --------------------------------------------------------------------------- #
def build():
    im, d = canvas()
    cat = Image.open(SRC / "cat.png").convert("RGB")
    rich = Image.open(SRC / "rich.png").convert("RGB")
    # в донорском исходнике у правого края обрезанные ярлыки EXIF/IPTC — убираем
    cat = cat.crop((0, 0, 300, 300))

    # ---- геометрия карточек ------------------------------------------------
    CARD_W, PAD, PHOTO = 300, 12, 264
    CARD_H = PHOTO + 2 * PAD          # 288
    CARD_Y = 82
    LX = 96                            # левая карточка
    RX = W - 96 - CARD_W               # правая карточка
    CARD_B = CARD_Y + CARD_H

    # ---- заголовок ---------------------------------------------------------
    text_c(d, W / 2, 18, "Вшитое превью IFD1", _f(33, True), INK)

    # ---- тени --------------------------------------------------------------
    soft_shadow(im, [(LX, CARD_Y, LX + CARD_W, CARD_B),
                     (RX, CARD_Y, RX + CARD_W, CARD_B)])

    # ---- карточки ----------------------------------------------------------
    for x, photo in ((LX, cat), (RX, rich)):
        d.rounded_rectangle([x, CARD_Y, x + CARD_W, CARD_B], radius=20,
                            fill=BOX, outline=LINE, width=2)
        rounded_image(im, photo, x + PAD, CARD_Y + PAD, PHOTO, PHOTO, radius=13)

    def inset(card_x, preview, red=False):
        size, margin, x_off = 92, 10, 0
        ix = card_x + PAD + PHOTO - size - margin
        iy = CARD_Y + PAD + margin
        if red:
            d.rounded_rectangle([ix - 5, iy - 5, ix + size + 5, iy + size + 5],
                                radius=14, fill=RED)
        # белая рамка + котик
        d.rounded_rectangle([ix - 3, iy - 3, ix + size + 3, iy + size + 3],
                            radius=11, fill=BOX)
        rounded_image(im, preview, ix, iy, size, size, radius=9)
        return ix, iy

    # превью донора — он же кадр в карточке
    li = inset(LX, cat)
    ri = inset(RX, cat, red=True)

    # подписи под карточками
    CY = CARD_B + 15
    d.text((LX + PAD + 2, CY), "донор: кадр и его превью", font=_f(19), fill=INK)
    fcap = _f(19)
    d.text((RX + PAD + 2, CY), "наша картинка: превью ", font=fcap, fill=INK)
    x_after = RX + PAD + 2 + d.textlength("наша картинка: превью ", font=fcap)
    d.text((x_after, CY), "чужое", font=_f(19, True), fill=RED)

    # ---- стрелка -----------------------------------------------------------
    mid = LX + CARD_W + ((RX - LX - CARD_W) / 2)
    arrow_y = CARD_Y + PHOTO // 2 + PAD   # центр фото
    fml = _f(17)
    text_c(d, mid, arrow_y - 54, "перенос", fml, MUTED)
    text_c(d, mid, arrow_y - 32, "метаданных", fml, MUTED)
    arrow_right(d, LX + CARD_W + 22, RX - 22, arrow_y)

    # пояснение под стрелкой
    text_c(d, mid, arrow_y + 38, "IFD1 переносится", _f(16), MUTED)
    text_c(d, mid, arrow_y + 59, "байт-в-байт", _f(16), MUTED)

    # ---- блок метаданных ---------------------------------------------------
    BX0, BX1, BY = 96, W - 96, 424
    BH = 150
    soft_shadow(im, [(BX0, BY, BX1, BY + BH)], radius=18, blur=11, dy=4, strength=30)
    d.rounded_rectangle([BX0, BY, BX1, BY + BH], radius=18, fill=BOX,
                        outline=LINE, width=2)
    d.rounded_rectangle([BX0, BY + 24, BX0 + 5, BY + BH - 24], radius=3, fill=ACCENT)

    tx = BX0 + 34
    d.text((tx, BY + 16), "EXIF — как у донора", font=_f(15, True), fill=ACCENT_DK)

    # строка полей, моно: подписи — серым, значения — жирным
    fm, fmb = _m(20), _m(20, True)
    parts = [("Make: ", fm, MUTED), ("Apple", fmb, INK),
             ("Model: ", fm, MUTED), ("iPhone 15 Pro", fmb, INK),
             ("Software: ", fm, MUTED), ("18.6.2", fmb, INK)]
    x = tx - 2
    fy = BY + 46
    for t, fnt, col in parts:
        d.text((x, fy), t, font=fnt, fill=col)
        x += d.textlength(t, font=fnt)
        if t.startswith(("Apple", "iPhone")):
            x += 34

    d.text((tx, BY + 82), "даты, GPS, MakerNote — как у донора",
           font=_f(17), fill=MUTED)

    chip(d, tx - 4, BY + BH - 42, [("превью", RED), (": котик из донора", RED)],
         _f(17, True), pad_x=13, pad_y=5, fill=RED_SOFT, outline=RED, width=2)

    # ---- нижняя подпись ----------------------------------------------------
    d.text((96, 596), "Поля совпадают с донором, а превью показывает чужой кадр",
           font=_f(19), fill=INK)

    return im


if __name__ == "__main__":
    img = build()
    path = OUT / "fig-thumbnail.png"
    img.save(path)
    print("written:", path, img.size)
