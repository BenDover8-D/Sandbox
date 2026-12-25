"""Складывает слова страницы в текст: абзацы по строкам, таблицы и столбцы по ячейкам через « | ». Координаты слов дают PDF и распознавание сканов, готовые таблицы дают Word и рамки в PDF."""
import re
import statistics

OWNER = r'\b(?:инн|бин|кпп|унп|огрн|р/с|р/сч[её]т|к/с|бик|банк|иик|iban|swift|bin|inn|iin|account|bank|адрес|address)\b'
LATIN, CYRILLIC = re.compile('[A-Za-z]'), re.compile('[А-Яа-яЁё]')


def _whole(lines):
    """Ячейка одной строкой. В узком столбце слово может оборваться без дефиса: «Направлени» и на новой строке «е»."""
    return re.sub(r'(?<=[а-яёa-z\d]-) \n(?=[а-яёa-zА-ЯЁA-Z\d])|(?<=[а-яё]{4}) \n(?=(?:[аейыьюяё]|[иоу](?=$|[,.;)])|[аеиоуыя][ийеяюмхв]|ов)(?![а-яё]))', '', ' \n'.join(lines)).replace('\n', '')


def _torn(a, b, wide, room, longest):
    """Слово длиннее самой ячейки и оборвано без дефиса: «Номенклат» и «ура», «85015200» и «00». wide: ширина строки a, room: сколько места в ячейке."""
    if not a or not b or len(a.split()[-1] + b.split()[0]) < longest or wide * (1 + 0.9 / len(a)) < room:
        return False
    x, y = a[-1], b[0]
    return x.islower() and y.islower() or x.isdigit() and y.isdigit() or bool(re.search(r'\d[.,/-]$', a) and y.isdigit() or x.isdigit() and re.match(r'[.,/-]\d', b)) or (
        x.isupper() and y.isupper() and a.split()[-1].isupper() and not re.match(r'\w[а-яёa-z]', b))


def mended(lines, room):
    """Строки ячейки, в которых оборванные слова снова целые. lines: [(текст, ширина)]"""
    out, longest = [], max((len(t) for t, _ in lines), default=0)
    for i, (text, _) in enumerate(lines):
        if i and _torn(lines[i - 1][0], text, lines[i - 1][1], room, longest):
            out[-1] += text
        else:
            out.append(text)
    return out


def _both(left, right):
    """Рядом стоят реквизиты двух сторон или один текст на двух языках: читать надо по столбцам, а не по строкам."""
    if min(len(set(re.findall(OWNER, ' '.join(x).lower()))) for x in (left, right)) > 1:
        return True
    ru, en = ([len(rx.findall(' '.join(x))) for x in (left, right)] for rx in (CYRILLIC, LATIN))
    rows = [(a, b) for a, b in zip(left, right) if a and b]
    long = len(rows) > 3 and min(statistics.mean(len(x[i]) for x in rows) for i in (0, 1)) > 18
    return long and (ru[0] > 5 * en[0] and en[1] > 5 * ru[1] or en[0] > 5 * ru[0] and ru[1] > 5 * en[1])


def table(rows):
    """Таблица текстом. rows: [[ячейка]], ячейка это список строк."""
    rows, out, i = [[[x for x in map(str.strip, c) if x] for c in r] for r in rows], [], 0
    rows = [r for r in rows if any(r)]
    while i < len(rows):
        j = i
        while j < len(rows) and sum(map(bool, rows[j])) < 3 and len(rows[j]) == len(rows[i]):
            j += 1
        used = [c for c in range(len(rows[i])) if any(r[c] for r in rows[i:j])]
        if j > i and len(used) == 2 and _both(*([' '.join(r[c]) for r in rows[i:j]] for c in used)) and (j - i > 2 or max(len(c) for r in rows[i:j] for c in r) > 2):
            out += [x for c in used for r in rows[i:j] for x in r[c]]
            i = j
            continue
        out.append(' | '.join(map(_whole, rows[i])).rstrip(' |'))
        i += 1
    return out


def _cut(words, gutters):
    """Слова строки по столбцам"""
    cells = [[] for _ in range(len(gutters) + 1)]
    for w in words:
        cells[sum((w[1] + w[2]) / 2 > (a + b) / 2 for a, b in gutters)].append(w[0])
    return [' '.join(c) for c in cells]


def _free(words, a, b):
    """Самое широкое пустое место строки внутри отрезка"""
    edges = [float('-inf'), *(x for w in words for x in w[1:3]), float('inf')]
    gaps = [(max(a, x), min(b, y)) for x, y in zip(edges[::2], edges[1::2])]
    return max(gaps, key=lambda g: g[1] - g[0])


def _block(lines, start, em):
    """Соседние строки, у которых промежутки стоят друг под другом: (сколько строк, промежутки)"""
    ruled = lambda words: any(w[0] == '|' for w in words)  # рамку таблицы распознавание само пишет чертой
    wide = lambda words: [(x[2], y[1]) for x, y in zip(words, words[1:]) if y[1] - x[2] > 1.1 * em]
    gutters, end = [] if ruled(lines[start][2]) else wide(lines[start][2]), start + 1
    while gutters and end < len(lines) and lines[end][0] - lines[end - 1][0] < 3 * em and not ruled(lines[end][2]):
        words, left = lines[end][2], []
        for a, b in gutters:
            x, y = _free(words, a, b)
            if y - x < 0.45 * em:
                return end - start, gutters
            left.append((x, y))
        for a, b in wide(words):
            if not any(x < b and a < y for x, y in left):
                spans = [_free(w, a, b) for *_, w in lines[start:end]]
                a, b = max(x for x, _ in spans), min(y for _, y in spans)
                if b - a < 0.45 * em:
                    return end - start, gutters
                left.append((a, b))
        gutters, end = sorted(left), end + 1
    return end - start, gutters


def page(lines, em):
    """Текст страницы. lines: [(верх, низ, [(слово, слева, справа)])] сверху вниз, em: размер шрифта."""
    out, i = [], 0
    while i < len(lines):
        n, gutters = _block(lines, i, em)
        block = lines[i:i + n]
        inside = lambda g, words: words[0][1] < g[0] + 0.1 and words[-1][2] > g[1] - 0.1
        gutters = [g for g in gutters if sum(inside(g, w) for *_, w in block) > 1]
        i += n
        if not gutters:
            out += [' '.join(w[0] for w in words) for *_, words in block]
            continue
        rows, pitch = [], [b[0] - a[0] for a, b in zip(block, block[1:])]
        loose = len(gutters) < 3 and sum(p > 1.25 * min(pitch) for p in pitch) > 1  # между строками таблицы место есть, а внутри ячейки нет
        for k, (*_, words) in enumerate(block):
            cells = _cut(words, gutters)
            near = k and pitch[k - 1] <= 1.1 * min(pitch)
            if rows and near and (loose or not cells[0] and not all(re.fullmatch(r'[\d\s.,-]*', c) for c in cells)):
                for c, x in zip(rows[-1], cells):
                    c += [x]
            else:
                rows.append([[c] for c in cells])
        lone = [[[x] for x in _cut(words, gutters)] for *_, words in block]
        out += table(lone if len(gutters) == 1 and _both(*([r[c][0] for r in lone] for c in (0, 1))) else rows)
    return out


def lines(words, em):
    """Слова PDF по строкам. words: [(слово, слева, справа, верх, низ)]"""
    out = []
    for text, x0, x1, top, bottom in sorted(words, key=lambda w: (w[3] + w[4]) / 2):
        middle = (top + bottom) / 2
        if out and middle - out[-1][0] < 0.45 * em:
            out[-1][1].append((text, x0, x1))
        else:
            out.append([middle, [(text, x0, x1)]])
    return [(m - em / 2, m + em / 2, sorted(row, key=lambda w: w[1])) for m, row in out]


def join(pages):
    """Текст документа. pages: [(строки, [(верх, строки таблицы)], размер шрифта)]. Абзац, таблица и реквизиты в два столбца могут продолжаться на следующей странице."""
    out, run, rows, size = [], [], [], 0

    def close():
        nonlocal run, rows
        out.extend(page(run, size) or table(rows))
        run, rows = [], []

    for number, (lines, tables, em) in enumerate(pages, 1):
        own = [k for k in {0, len(lines) - 1} if lines and len(pages) > 1 and re.fullmatch(rf'\W*(?:стр\w*\W*|page )?(?:{number}|{number - 1})\W*(?:(?:из|of)? ?{len(pages)}\W*)?', ' '.join(w[0] for w in lines[k][2]).lower())]
        items = sorted([(x[0], 0, x) for k, x in enumerate(lines) if k not in own] + [(top, 1, x) for top, x in tables], key=lambda x: x[:2])  # номер страницы не текст
        shift = None
        if run and not 0.85 < em / size < 1.15:
            close()
        size = size if run else em
        for top, kind, x in items:
            if kind:
                if run or rows and len(rows[0]) != len(x[0]):
                    close()
                rows = rows + x
            else:
                if rows:
                    close()
                    size = em
                if shift is None:
                    shift = run[-1][1] + (0.9 if x[2][0][0][:1].isupper() else 0.3) * em - x[0] if run else 0  # с большой буквы начинается новая строка таблицы
                run.append((x[0] + shift, x[1] + shift, x[2]))
    close()
    return '\n'.join(out)
