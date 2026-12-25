"""Таблицы в рамках на сканах. Рядом с линиями рамки Tesseract теряет слова и целые строки, поэтому программа сама находит линии, стирает их и складывает ячейки одну под другой: так они читаются без потерь."""
import math

from pdfplumber import table
from PIL import Image, ImageChops, ImageDraw

LONG, TALL = 64, 48  # такой длины линия бывает только у рамки или подчёркивания: штрихи букв короче (точек на странице высотой 3300)


def _strokes(dark, step, down, k):
    """Сплошные тёмные отрезки длиной step, по обе стороны от которых бумага чистая: {(номер половины отрезка вдоль, точка поперёк)}. У строки мелкого текста с одной стороны стоят буквы."""
    out, half, sides = set(), step // 2, [(round(a * k), round(b * k)) for a, b in ((6, 9), (9, 6))]
    page = (dark.transpose(Image.Transpose.TRANSPOSE) if down else dark)
    page = ImageChops.lighter(page, ImageChops.offset(page, 0, 1))  # тонкая линия с небольшим наклоном переходит с одного ряда точек на соседний
    w, h = page.size
    for shift in (0, half):
        strip = page.crop((shift, 0, w, h)).reduce((step, 1))
        data, across = strip.tobytes(), strip.width
        clean = lambda x, y: not 0 <= y < h or data[y * across + x] < 64
        for y in range(h):
            row = data[y * across:(y + 1) * across]
            if max(row) > 230:
                out |= {(2 * x + bool(shift), y) for x, v in enumerate(row) if v > 230 and any(clean(x, y - a) and clean(x, y + b) for a, b in sides)}
        if len(out) > 60000:  # тёмная фотография, а не бумага с таблицей
            return set()
    return out


def _lines(dark, step, down, k):
    """Линии: [[(номер половины отрезка, середина, толщина)]]"""
    left, out = _strokes(dark, step, down, k), []
    while left:
        near, line = [left.pop()], {}
        while near:
            i, y = near.pop()
            line.setdefault(i, []).append(y)
            for p in [(i + a, y + b) for a in (-1, 0, 1) for b in (-2, -1, 0, 1, 2)]:
                if p in left:
                    left.remove(p)
                    near.append(p)
        spots = [(i, sum(ys) / len(ys), max(ys) - min(ys) + 1) for i, ys in sorted(line.items())]
        if len(spots) > 3 and sorted(s[2] for s in spots)[len(spots) // 2] < 14:
            out.append(spots)
    return out


def _paper(image):
    """Яркость самой бумаги: её на странице больше всего"""
    seen = image.histogram()
    return max(range(128, 256), key=seen.__getitem__)


def _dark(image):
    edge = _paper(image) - 60
    return image.point([255 if v < edge else 0 for v in range(256)])


def read(image):
    """(страница без линий и таблиц, [(верх, низ, слева, справа, [[номер ячейки или None]])], [картинки ячеек]). Перекошенный скан заодно выравнивается."""
    paper, k = _paper(image), min(1, max(0.5, max(image.size) / 3300))
    across, along = (round(x * k / 4) * 4 for x in (LONG, TALL))
    if paper < 250:  # серая бумага становится белой: из её крапинок Tesseract складывает лишние знаки и тратит на них минуты
        image = image.point([min(255, v * 255 // (paper - 30)) for v in range(256)])
    for last in (False, True):
        dark = _dark(image)
        flat, tall = _lines(dark, across, False, k), _lines(dark, along, True, k)
        long = [x for x in flat if len(x) > 16]
        slope = sorted((x[-1][1] - x[0][1]) / ((x[-1][0] - x[0][0]) * across / 2) for x in long)[len(long) // 2] if long else 0
        if last or abs(slope) < 0.0015:
            break
        image = image.rotate(math.degrees(math.atan(slope)), Image.Resampling.BICUBIC, fillcolor=255)
    if not flat and not tall:
        return image, [], []
    image, edges = image.copy(), []
    pen = ImageDraw.Draw(image)
    for lines, step, down in ((flat, across, False), (tall, along, True)):
        for spots in lines:
            for i, y, thick in spots:
                a, b = (i - (i == spots[0][0])) * step // 2 - 2, (i + 2 + (i == spots[-1][0])) * step // 2 + 2
                c, d = y - thick / 2 - 1.5, y + thick / 2 + 1.5
                pen.rectangle((c, a, d, b) if down else (a, c, b, d), fill=255)
            a, b, y = spots[0][0] * step // 2, (spots[-1][0] + 2) * step // 2, sum(s[1] for s in spots) / len(spots)
            box = (y, a, y, b) if down else (a, y, b, y)
            edges.append({'orientation': 'v' if down else 'h', **dict(zip(('x0', 'top', 'x1', 'bottom'), box)), 'width': box[2] - box[0], 'height': box[3] - box[1]})
    edges = table.merge_edges(edges, 12 * k, 12 * k, 40 * k, 40 * k)
    cells = [c for c in table.intersections_to_cells(table.edges_to_intersections(edges, 30 * k, 30 * k)) if min(c[2] - c[0], c[3] - c[1]) > 25 * k] if len(edges) < 400 else []
    tables, pictures = [], []
    for group in table.cells_to_tables(cells):
        tops, lefts = sorted({c[1] for c in group}), sorted({c[0] for c in group})
        if len(lefts) < 2:
            continue
        rows = [[None] * len(lefts) for _ in tops]
        for x0, y0, x1, y1 in sorted(group, key=lambda c: (c[1], c[0])):
            cell = image.crop((int(x0 + 4 * k), int(y0 + 4 * k), int(x1 - 3 * k), int(y1 - 3 * k)))
            ink = _dark(cell).getbbox() if min(cell.size) > 8 else None
            if ink and max(ink[2] - ink[0], ink[3] - ink[1]) > 8:
                rows[tops.index(y0)][lefts.index(x0)] = len(pictures)
                pictures.append(cell)
        tables.append((min(tops), max(c[3] for c in group), min(lefts), max(c[2] for c in group), rows))
    for top, bottom, left, right, _ in tables:
        pen.rectangle((left, top, right, bottom), fill=255)
    return image, tables, pictures


GAP = 36  # поле вокруг каждой ячейки


def column(pictures, gap=GAP, limit=30000):
    """Ячейки одна под другой: [(картинка, [где по высоте начинается каждая ячейка])]"""
    out, part, high = [], [], 0
    for p in [*pictures, None]:
        if part and (p is None or high + p.height + gap > limit):
            sheet, y, starts = Image.new('L', (max(x.width for x in part) + 2 * gap, high + gap), 255), gap, []
            for x in part:
                sheet.paste(x, (gap, y))
                starts.append(y - gap // 2)
                y += x.height + gap
            out.append((sheet, starts))
            part, high = [], 0
        if p:
            part.append(p)
            high += p.height + gap
    return out
