"""Regenerate all article figures + cover for the metadata article."""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

BG = (246, 244, 238)
INK = (30, 32, 36)
MUTED = (110, 112, 118)
ACCENT = (232, 178, 20)
ACCENT_DK = (180, 132, 0)
RED = (198, 61, 55)
GREEN = (52, 140, 82)
BOX = (255, 255, 255)
LINE = (196, 194, 186)


def _f(size, bold=False):
    return ImageFont.truetype(FONT_B if bold else FONT, size)


def canvas(w, h):
    im = Image.new("RGB", (w, h), BG)
    return im, ImageDraw.Draw(im)


def wrap(draw, text, font, maxw):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if draw.textlength(t, font=font) <= maxw:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def box(d, x, y, w, h, text, fill=BOX, outline=LINE, tcol=INK, bold=False,
        size=22, radius=12, pad=10):
    d.rounded_rectangle([x, y, x + w, y + h], radius=radius, fill=fill, outline=outline, width=2)
    f = _f(size, bold)
    lines = []
    for part in text.split("\n"):
        lines.extend(wrap(d, part, f, w - 2 * pad))
    heights = [d.textbbox((0, 0), ln, font=f)[3] - d.textbbox((0, 0), ln, font=f)[1] for ln in lines]
    total = sum(heights) + (len(lines) - 1) * 6
    cy = y + (h - total) / 2
    for ln, hh in zip(lines, heights):
        bb = d.textbbox((0, 0), ln, font=f)
        d.text((x + (w - (bb[2] - bb[0])) / 2, cy), ln, font=f, fill=tcol)
        cy += hh + 6


def arrow(d, x1, y1, x2, y2, col=MUTED, w=3):
    d.line([x1, y1, x2, y2], fill=col, width=w)
    a = math.atan2(y2 - y1, x2 - x1)
    for s in (-1, 1):
        d.line([x2, y2, x2 - 12 * math.cos(a + s * 0.5), y2 - 12 * math.sin(a + s * 0.5)],
               fill=col, width=w)


def title(d, text, w):
    f = _f(30, True)
    bb = d.textbbox((0, 0), text, font=f)
    d.text(((w - (bb[2] - bb[0])) / 2, 24), text, font=f, fill=INK)


# --------------------------------------------------------------------------- #
def fig_cover():
    W, H = 1200, 630
    im, d = canvas(W, H)
    d.rectangle([0, 0, 18, H], fill=ACCENT)
    lines = wrap(d, "Подмена метаданных как способ маскировки ИИ-контента", _f(54), W - 170)
    y = 120
    for ln in lines:
        d.text((70, y), ln, font=_f(54, True), fill=INK)
        y += 66
    d.text((70, y + 24), "EXIF  ·  XMP  ·  IPTC  ·  C2PA  ·  MakerNote  ·  IFD1",
           font=_f(31), fill=ACCENT_DK)
    d.text((70, H - 70), "Жёлтый Веб", font=_f(29), fill=MUTED)
    return im


def fig_tagorder():
    im, d = canvas(1200, 560)
    title(d, "Порядок тегов: где палит ExifTool", 1200)
    cols = [
        ("Донор (камера)", ["010f Make", "0110 Model", "0112 Orientation",
                            "0131 Software", "0132 ModifyDate", "8769 ExifIFD",
                            "8825 GPS"], GREEN),
        ("exiftool\n-tagsFromFile", ["010f Make", "0110 Model", "0112 Orientation",
                                     "011a XRes", "0131 Software", "0132 ModifyDate",
                                     "XMPToolkit"], RED),
        ("наш сплайс", ["010f Make", "0110 Model", "0112 Orientation",
                        "0131 Software", "0132 ModifyDate", "8769 ExifIFD",
                        "8825 GPS"], GREEN),
    ]
    x = 40
    for name, tags, col in cols:
        box(d, x, 100, 350, 60, name, fill=ACCENT if col == GREEN else BOX,
            outline=col, bold=True, size=20)
        y = 180
        for t in tags:
            box(d, x, y, 350, 34, t, fill=BOX, outline=LINE, size=17, radius=6)
            y += 40
        x += 380
    d.text((40, 512), "exiftool пересобирает IFD и добавляет свои теги; сплайс оставляет порядок донора",
           font=_f(19), fill=MUTED)
    return im


def fig_segments():
    im, d = canvas(1200, 460)
    title(d, "Порядок сегментов JPEG: было / стало", 1200)

    def row(y, label, segs):
        d.text((40, y + 26), label, font=_f(21, True), fill=INK)
        x = 250
        for name, col in segs:
            w = max(90, 12 * len(name) + 24)
            box(d, x, y, w, 66, name, fill=col, size=17)
            x += w + 12

    row(104, "Исходник PNG", [("IHDR", BOX), ("IDAT", BOX), ("IEND", BOX)])
    row(220, "После metafix", [("APP1\nexif", ACCENT), ("APP1\nxmp", ACCENT),
                               ("APP2\nicc", ACCENT), ("DQT", BOX), ("SOF", BOX),
                               ("DHT", BOX), ("SOS", BOX)])
    d.text((250, 330), "APPn берём у донора в его порядке, кодирование - наше",
           font=_f(19), fill=MUTED)
    d.text((250, 362), "C2PA (APP11) выбрасываем в любом случае", font=_f(19), fill=RED)
    return im


def fig_thumbnail():
    im, d = canvas(1200, 430)
    title(d, "Вшитое превью IFD1", 1200)
    box(d, 90, 120, 380, 230, "", fill=(214, 60, 52), outline=LINE)
    d.text((112, 132), "наша картинка\n1024x1024", font=_f(20, True), fill=(255, 255, 255))
    box(d, 730, 120, 380, 230, "", fill=(104, 104, 100), outline=LINE)
    d.text((752, 132), "превью донора\n320x240", font=_f(20, True), fill=(255, 255, 255))
    box(d, 505, 190, 170, 84, "exiftool -b\n-ThumbnailImage", fill=ACCENT, size=16)
    d.text((90, 372), "Слева донорское превью чужого кадра, справа - после регенерации",
           font=_f(19), fill=MUTED)
    return im


def fig_pipeline():
    im, d = canvas(1200, 420)
    title(d, "Pipeline: чистка, перенос, проверка", 1200)
    steps = ["Свои фото\n(доноры)", "harvest\nпул + LRU", "clean\nснять метаданные",
             "run\nвживить EXIF донора", "verify\n9 проверок"]
    x, w, h, y = 40, 200, 120, 180
    for i, t in enumerate(steps):
        box(d, x, y, w, h, t, fill=ACCENT if i in (1, 3) else BOX, bold=(i in (1, 3)))
        if i < len(steps) - 1:
            arrow(d, x + w + 6, y + h // 2, x + w + 46, y + h // 2)
        x += w + 52
    d.text((40, 330), "Один донор на картинку, ротация пула, пертурбация полей на каждый файл",
           font=_f(20), fill=MUTED)
    return im


def fig_makernote():
    im, d = canvas(1200, 520)
    title(d, "MakerNote: четыре группы по структуре", 1200)
    cols = [
        ("1. Открытый IFD", ["Apple", "Canon", "Samsung", "старые Nikon"], GREEN),
        ("2. Свой контейнер", ["Motorola  MOT", "Sony  SONY DSC", "HTC  htcI",
                               "Pixel  HDRP", "realme  JSON"], ACCENT_DK),
        ("3. Шифрование", ["Nikon", "часть Sony"], RED),
        ("4. Блока нет", ["Xiaomi", "Huawei", "OnePlus", "старые iPhone"], MUTED),
    ]
    x, w = 32, 276
    for head, items, col in cols:
        box(d, x, 100, w, 62, head, fill=BOX, outline=col, bold=True, size=19)
        y = 176
        for it in items:
            box(d, x, y, w, 40, it, fill=BOX, outline=LINE, size=17, radius=8)
            y += 46
        x += w + 20
    d.text((32, 470), "Читается и правится только первая группа; остальные переносим как есть",
           font=_f(19), fill=MUTED)
    return im


def fig_c2pa():
    im, d = canvas(1200, 430)
    title(d, "C2PA: три состояния манифеста", 1200)
    box(d, 60, 110, 300, 110, "Well-Formed\nманифест разбирается", fill=BOX, size=19)
    box(d, 450, 110, 300, 110, "Valid\nподпись и хэш верны", fill=ACCENT, size=19, bold=True)
    box(d, 840, 110, 300, 110, "Trusted\nсертификат в trust store", fill=(226, 240, 228),
        outline=GREEN, size=19, bold=True)
    arrow(d, 366, 165, 444, 165)
    arrow(d, 756, 165, 834, 165)
    d.text((60, 270), "Один и тот же файл в разных валидаторах: у одного Valid, у другого Trusted.",
           font=_f(19), fill=INK)
    d.text((60, 300), "Разница только в списке доверия, который использует проверяющий.",
           font=_f(19), fill=MUTED)
    d.text((60, 350), "Подпись подтверждает целостность и автора ключа. Правдивость снимка она не доказывает.",
           font=_f(18), fill=MUTED)
    return im


if __name__ == "__main__":
    fig_cover().save(OUT / "cover.png")
    fig_tagorder().save(OUT / "fig-tagorder.png")
    fig_segments().save(OUT / "fig-segments.png")
    fig_thumbnail().save(OUT / "fig-thumbnail.png")
    fig_pipeline().save(OUT / "fig-pipeline.png")
    fig_makernote().save(OUT / "fig-makernote.png")
    fig_c2pa().save(OUT / "fig-c2pa.png")
    print("written:", *(p.name for p in sorted(OUT.glob("*.png"))))
