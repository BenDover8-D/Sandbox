"""Документ, снятый телефоном: лист лежит на столе под углом, свет неровный. Программа находит края листа, выпрямляет его и убирает тени, чтобы распознавание видело обычный скан."""
from PIL import Image, ImageFilter, ImageMath

CELL = 8  # края и свет ищутся на копии, уменьшенной во столько раз
STEP = 1.3  # во столько раз бумага светлее стола у самого края


def _light(image):
    """Яркость бумаги в каждом месте листа: буквы и линии исчезают, остаются свет и тень."""
    return image.reduce(CELL).filter(ImageFilter.MaxFilter(5))


def _fit(points):
    """Прямая y = a + b * x через большинство точек: (a, b, доля точек на ней). Случайные точки не мешают."""
    best = (0, 0, 0)
    pairs = [(points[i], points[j]) for i in range(0, len(points), max(1, len(points) // 24)) for j in range(i + max(4, len(points) // 4), len(points), max(1, len(points) // 24))]
    for (x1, y1), (x2, y2) in pairs:
        b = (y2 - y1) / (x2 - x1)
        a = y1 - b * x1
        near = [(x, y) for x, y in points if abs(y - a - b * x) < 1.2]
        if abs(b) < 0.25 and len(near) > best[2]:
            best = (a, b, len(near))
    a, b, count = best
    near = [(x, y) for x, y in points if abs(y - a - b * x) < 1.2]
    if len(near) > 2:
        mx, my = sum(x for x, _ in near) / len(near), sum(y for _, y in near) / len(near)
        b = sum((x - mx) * (y - my) for x, y in near) / (sum((x - mx) ** 2 for x, _ in near) or 1)
        a = my - b * mx
    return a, b, count


def _side(rows, width):
    """Левый край листа: в каждом ряду первое место, где после тёмного стола начинается светлая бумага. None, если края не видно."""
    points = []
    for y, row in enumerate(rows):
        for x in range(2, int(width * 0.45)):
            dark, bright = max(row[max(0, x - 3):x]), min(row[x + 1:x + 4])
            if bright > STEP * dark + 4 and bright > 1.1 * max(row[:x]):  # стол тёмный до самого края снимка, а под тёмной шапкой бланка бумага светлая с обеих сторон
                points.append((y, x + 2.2))  # сглаживание сдвинуло край наружу
                break
    if len(points) < 0.35 * len(rows):
        return None
    a, b, count = _fit(points)
    return (a, b) if count > 0.6 * len(points) and count > 0.3 * len(rows) else None


def corners(image):
    """Углы листа на снимке по часовой стрелке от левого верхнего или None, если лист занимает весь снимок."""
    small = image.reduce(CELL).filter(ImageFilter.MedianFilter(3)).filter(ImageFilter.MaxFilter(3))
    w, h = small.size
    data = small.tobytes()
    rows = [data[y * w:(y + 1) * w] for y in range(h)]
    columns = [bytes(data[x::w]) for x in range(w)]
    left, right = _side(rows, w), _side([r[::-1] for r in rows], w)
    top, bottom = _side(columns, h), _side([c[::-1] for c in columns], h)
    if sum(x is not None for x in (left, right, top, bottom)) < 2:  # одна сторона это скорее цветная шапка бланка, чем край стола
        return None
    right, bottom = right and (w - right[0], -right[1]), bottom and (h - bottom[0], -bottom[1])
    left, right, top, bottom = left or (0, 0), right or (w, 0), top or (0, 0), bottom or (h, 0)

    def meet(side, level):
        """Точка, где боковой край x = a + b * y встречает верхний или нижний y = c + d * x"""
        (a, b), (c, d) = side, level
        x = (a + b * c) / (1 - b * d)
        return x, c + d * x
    quad = [meet(left, top), meet(right, top), meet(right, bottom), meet(left, bottom)]
    area = abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(quad, quad[1:] + quad[:1]))) / 2
    return [(x * image.width / w, y * image.height / h) for x, y in quad] if area > 0.2 * w * h else None


def _solve(rows):
    n = len(rows)
    for i in range(n):
        p = max(range(i, n), key=lambda r: abs(rows[r][i]))
        rows[i], rows[p] = rows[p], rows[i]
        rows[i] = [x / rows[i][i] for x in rows[i]]
        for r in range(n):
            if r != i:
                rows[r] = [a - rows[r][i] * b for a, b in zip(rows[r], rows[i])]
    return [r[n] for r in rows]


def straight(image, quad, size):
    """Лист с углами quad становится прямоугольником."""
    w, h = size
    rows = []
    for (x, y), (u, v) in zip(((0, 0), (w, 0), (w, h), (0, h)), quad):
        rows += [[x, y, 1, 0, 0, 0, -u * x, -u * y, u], [0, 0, 0, x, y, 1, -v * x, -v * y, v]]
    return image.transform((w, h), Image.Transform.PERSPECTIVE, _solve(rows), Image.Resampling.BICUBIC, fillcolor=255)


def flat(image):
    """Ровный свет: бумага белая и под тенью, без зернистости."""
    light = _light(image).filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.GaussianBlur(4))
    least = 0.4 * sorted(light.tobytes())[-light.width * light.height // 20]  # темнее бумага и в тени не бывает: это заливка, и белые буквы на ней должны остаться белыми
    light = light.point([max(v, round(least)) for v in range(256)]).resize(image.size, Image.Resampling.BICUBIC)
    return ImageMath.lambda_eval(lambda x: x['convert'](x['min'](x['a'] * 285 / (x['b'] + 1), 255), 'L'), a=image, b=light)


def uneven(image):
    """Свет на листе неровный: это снимок, а не скан."""
    levels = sorted(_light(image).reduce(4).tobytes())
    return levels[len(levels) // 20] < 0.86 * levels[-len(levels) // 20 - 1]


def sheet(image, side):
    """Снимок листа как скан: длинная сторона side точек. Обычный скан возвращается без изменений."""
    if min(image.size) < 300 or not uneven(image):
        return image
    if max(image.size) > side:
        image.thumbnail((side, side), Image.Resampling.LANCZOS)
    if quad := corners(image):
        length = lambda a, b: ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5
        w, h = max(length(quad[0], quad[1]), length(quad[3], quad[2])), max(length(quad[0], quad[3]), length(quad[1], quad[2]))
        k = side / max(w, h)
        image = straight(image, quad, (round(w * k), round(h * k)))
        cut = round(0.012 * side)  # у самого края остаётся полоска стола, а текста там не бывает
        image = image.crop((cut, cut, image.width - cut, image.height - cut))
    return flat(image)
