"""Находит в документах то, что нужно для вывода: веса и места по строкам, загрузку одного контейнера, ставки с датами и маршрутами. Сроки словами разбирает sroki.py."""
import re

import sroki
from check import to_date
from sroki import COUNT, latest
from strany import low

PLACES = r'(?<!в)мест|мешк|кип|рулон|пач[ек]|пакет|паллет|поддон|короб|ящик|бочк|бочек|бэг|барабан|канистр|связ[ок]|\bctns?\b|cartons|cases|packages|\bpkgs?\b|pallets|\bbags\b|drums|rolls|bales|crates'
NET, GROSS, TARE = r'нетто|\bn\.? ?w\b|\bnet\b', r'брутто|\bg\.? ?w\b|\bgross\b', r'\bтара|\bтары|\bтаре|собственн\w+ (вес|масс)|\btare\b'
KINDS = {'net_kg': NET, 'gross_kg': GROSS, 'places': PLACES, 'tare_kg': TARE}
WITH_BOX = r'(с|вместе с|включая|с учетом)\s+(тар|контейнер)|incl\w* (tare|container)'
TONS = r'(?<![а-яa-z])(т|тн|тонн\w*|mt|tons?|tonnes?)(?![а-яa-z])'
NUMBER = r'\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d+)?|\d{1,3}(?:,\d{3})+(?:\.\d+)?(?!\d)|\d+(?:[.,]\d+)?'
PIECE = rf'(?<![а-яa-z-])(?:[а-яa-z]+-)?(?:{PLACES})[а-яa-z]*'  # «биг-бэгов», «пачки», «cartons»
INTEGER = r'\d{1,3}(?:[ \u00a0\u202f,]\d{3})+(?!\d)|\d+'
EACH = (r'(?:кажд\w+|\bодн(?:ого|ом|ин)|\b1|\bза|\bна|\bв|\bper|\beach)\s+(?:[а-яa-z]+\s+)?(?:контейнер(?:а|е|у|ом)?|конт\b|ктк|cntr|container|unit)(?![а-яa-z])|загрузк\w*\s+(?:[а-я]+\s+)?контейнера(?![а-я])'
        rf'|кажд\w+(?=\s+\d)|\bпо\s+(?=(?:{INTEGER})\s+(?:[а-яa-z]+\s+)?{PIECE})|/\s?(?:конт|ктк|cntr|container)|\beach\b(?=\s*[:,\d])')  # то, что относится к одному контейнеру
BOX = re.compile(r'[A-ZАВСЕНКМОРТХУ]{3}[UJZ][ -]?\d{6}[ -]?\d')


def amount(text, tons=False):
    """Число из текста. Тонны переводятся в килограммы."""
    s = re.sub(r'[ \u00a0\u202f]', '', text)
    if re.fullmatch(r'\d{1,3}(,\d{3})+(\.\d+)?', s) and not (tons and s.count(',') == 1 and '.' not in s):
        s = s.replace(',', '')
    v = min(float(s.replace(',', '.')) * (1000 if tons else 1), 1e15)  # длинная строка цифр это не вес
    return int(round(v)) if abs(v - round(v)) < 1e-6 else round(v, 3)


def human(n):
    return f'{n:,}'.replace(',', ' ').replace('.', ',')


def _cells(line):
    for sep in (' | ', ';', '\t'):
        if sep in line:
            return [c.strip() for c in line.split(sep.strip() if sep == ' | ' else sep)]
    return []


def ours(docs):
    """В выгрузке из 1С бывают строки сразу по нескольким заявкам. Остаются строки той заявки, о которой говорят остальные документы."""
    key, out = lambda x: re.sub(r'\W', '', x), []
    for name, text in docs:
        lines, column, width, rows = text.split('\n'), None, 0, {}
        for i, line in enumerate(lines):
            cells = _cells(line)
            if len(cells) > 2 and not re.search(r'\d{3}', line) and (at := [j for j, c in enumerate(cells) if re.search('заявк|заказ(?!чик)|order|booking', low(c))]):
                column, width = at[0], len(cells)
            elif column is not None and len(cells) == width and re.search(r'\d', cells[column]):
                rows[i] = key(re.sub(r'^\W*(заявка|заказ\w*|order)\W*|\s+от\s.*', '', low(cells[column])))
        if len(set(rows.values())) > 1:
            rest = low('\n'.join([t for n, t in docs if n != name] + [x for i, x in enumerate(lines) if i not in rows]))
            named = {key(x) for x in re.findall(r'(?:заявк\w*|заказ(?!чик)\w*|поручени\w*|order|booking|№)\W{0,15}([\w/-]*\d[\w/-]*)', rest)} & set(rows.values())
            if len(named) == 1:
                text = '\n'.join(x for i, x in enumerate(lines) if (rows[i] in named if i in rows else not TOTAL.match(low(x))))
        out.append((name, text))
    return out


TOTAL = re.compile(r'\W*(итог|всего|total|сумма|grand total|合计)')


def tables(docs):
    """Таблицы с весом, местами и тарой по строкам: [{file, line, rows, boxes, sums, same}]. Если под таблицей есть «итого», суммы берутся оттуда."""
    out = []
    for name, text in docs:
        head, table, idle = None, None, 0
        for line in [*text.split('\n'), '', '', '']:
            cells = _cells(line)
            kinds = [next((k for k, rx in KINDS.items() if re.search(rx, low(c)) and not re.search(WITH_BOX, low(c))), None) for c in cells]
            if len(cells) > 1 and any(kinds) and not re.search(r'\d', re.sub(r'(20|40|45)(?=\D|$)', '', line)):
                head, table, idle = (kinds, cells), None, 0
                continue
            total = TOTAL.match(low(' '.join(cells)).strip())
            if head and len(cells) == len(head[0]):
                values = {}
                for kind, title, c in zip(*head, cells):
                    if kind and kind not in values and re.fullmatch(NUMBER, c.strip()):
                        unit = low(title)
                        n = amount(c, bool(re.search(TONS, unit)))
                        values[kind] = n * 1000 if kind != 'places' and n < 60 and not re.search(TONS + r'|кг|kg', unit) else n
                if values and total:
                    if table:
                        table['total'] = values
                    continue
                if values:
                    if not table:
                        table = {'file': name, 'line': ' | '.join(head[1]), 'rows': [], 'boxes': 0, 'total': {}}
                        out.append(table)
                    table['rows'].append(values)
                    table['boxes'] += bool(BOX.search(line))
                    idle = 0
                    continue
            if cells and head and not total:
                head = None
            elif not cells:  # «600x600» под строкой таблицы это продолжение ячейки
                idle += 1
                head = head if table and idle < 3 and len(line) < 40 else None
    for t in out:
        every = [k for k in KINDS if all(k in r for r in t['rows'])]
        t['sums'] = {k: amount(str(round(sum(r[k] for r in t['rows']), 3))) for k in every} | {k: n for k, n in t['total'].items() if any(k in r for r in t['rows'])}
        t['same'] = {k: t['rows'][0][k] for k in every if len({r[k] for r in t['rows']}) == 1}
    return out


ONE = rf'(?:(?:\bодн(?:ого|ой|ом|а|ин)|кажд\w+|\b1|\bза|\bв|\bper|\beach|\bsingle)\s+(?:[а-яa-z]+\s+)?|(?:вес|масс[аы]|нетто|брутто)\s+(?=[а-я-]+(?:а|и|ы)(?![а-я])))(?!контейнер|мест назнач|место){PIECE}'
WEIGHT = rf'(?<![\d.,])({NUMBER})\s*(кг|kgs?|{TONS})(?![а-яa-z])'
WHOLE = r'\bвсего\b|\bитого\b|\bобщ(?:ий|его|ая|ей|ее)\b|парти[ияюе]|\btotal\b|\bвсех\b|\bвсей\b'
LIMIT = r'(?<![а-яa-z])(?:не более|не свыше|не больше|не должен|не должна|максим\w*|до|свыше|более|больше|менее|грузопод\w+|max\w*|предел\w*|превы\w+)(?![а-яa-z])\W*(?:[а-яa-z]+\W+){0,2}$'
WORDS = (('net_kg', NET), ('gross_kg', GROSS), ('tare_kg', TARE))


def _kg(m):
    return amount(m[1], bool(re.fullmatch(TONS, m[2])))


def _phrases(line):
    """Предложения строки. Единица из названия переходит к числу: «Нетто одной связки, кг | 2500» это 2500 кг, «25 800 / 26 200 кг» это 25 800 кг и 26 200 кг."""
    cells = _cells(line)
    for i, (label, x) in enumerate(zip(cells, cells[1:]), 1):
        if re.fullmatch(rf'(?:{NUMBER})(?:\s*/\s*(?:{NUMBER}))?', x) and (unit := re.search(rf'(кг|kgs?|{TONS})\W*$', low(label))):
            cells[i] = ' / '.join(f'{n.strip()} {unit[1]}' for n in x.split('/'))
    t = latest(low(' | '.join(cells) or line))
    t = re.sub(rf'({NUMBER})(?=\s*/\s*(?:{NUMBER})\s*(кг|kgs?|{TONS})(?![а-яa-z]))', r'\1 \2', t)
    t = re.sub(r'(\b[ng])\. ?w\.?', r'\1w', t)
    return re.split(r'(?<=[а-яa-z»)])[.;!]\s+', t)


def loads(docs):
    """Загрузка одного контейнера и вес одного места, если они названы словами: ({поле: (число, файл, строка)}, то же для одного места).
    with_box: вес вместе с тарой, cargo_kg: вес груза, про который не сказано, нетто это или брутто."""
    box, place = {}, {}
    for name, text in docs:
        near = ''  # о чём говорила фраза раньше: «В каждом контейнере 18 мешков. Нетто 20 т»
        for line in text.split('\n'):
            for t in _phrases(line):
                words = sorted((m.start(), m.end(), kind) for kind, rx in WORDS for m in re.finditer(rx, t))
                if not words and re.search(r'\bставк|стоимост|руб|штраф|просто[йяе]\b', t):
                    continue
                marks = sorted([(m.start(), m.end(), 'место') for m in re.finditer(ONE, t)] + [(m.start(), m.end(), 'контейнер') for m in re.finditer(EACH, t)])
                keep = lambda into, key, m, n=None: into.setdefault(key, (_kg(m) if n is None else n, name, line))
                numbers, by_piece = list(re.finditer(WEIGHT, t)), set()
                for m in re.finditer(rf'{PIECE}\s+по\s+{WEIGHT}(\s*(?:{GROSS}))?', t):  # «мука в мешках по 50 кг»
                    keep(place, 'gross_kg' if m.group(m.re.groups) else 'net_kg', re.search(WEIGHT, m[0]))
                    by_piece.add(m.end())
                after = lambda m: next((k for a, _, k in words if a >= m.end() and re.fullmatch(r'\.?\s*', t[m.end():a])), None)
                ahead = bool(numbers and words and numbers[0].end() <= words[0][0] and after(numbers[0]))  # «26 тонн нетто, 27 тонн брутто»: число стоит перед словом
                for i, m in enumerate(numbers):
                    if any(m.start() < end <= m.end() + 12 for end in by_piece) or re.search(LIMIT, t[:m.start()]):
                        continue
                    if ahead:
                        kind = after(m)
                    elif len(words) == len(numbers) and words and words[-1][0] < numbers[0].start():  # «нетто / брутто 25 800 / 26 200 кг»
                        kind = words[i][2]
                    else:
                        since = numbers[i - 1].end() if i else 0
                        a, b, kind = next((w for w in reversed(words) if since <= w[0] < m.start()), (0, 0, None))
                        if kind and (';' in t[b:m.start()] or t[b:m.start()].count('|') > 1 or m.start() - b > 60):
                            kind = None
                    before = [x for x in marks if x[0] < m.start()]
                    owner = before[-1][2] if before else marks[0][2] if marks else near if kind and not re.search(WHOLE, t) else ''
                    if before and re.search(WHOLE, t[before[-1][1]:m.start()]):
                        continue
                    n = _kg(m)
                    if kind == 'tare_kg':
                        if 1400 <= n <= 7000 and not (before and owner == 'место'):
                            keep(box, kind, m)
                    elif re.search(WITH_BOX, t[max(0, m.start() - 60):m.start()] + '|' + t[m.end():m.end() + 25]) and 'без ' not in t[max(0, m.start() - 30):m.end() + 12]:
                        if owner == 'контейнер':
                            keep(box, 'with_box', m)
                    elif owner == 'место':
                        keep(place, kind or 'net_kg', m)
                    elif owner and kind:
                        keep(box, kind, m)
                    elif owner and 1000 <= n <= 35000 and re.search(r'вес|масс|груз|тонн|\bпо\b|weight|load', t[:m.end()]):
                        keep(box, 'cargo_kg', m)
                boxed = [x for x in marks if x[2] == 'контейнер']
                if boxed and (m := re.search(rf'(?<![\d.,/-])({INTEGER})\s*(?!кг|т\b)(?:[а-яa-z]+\s+)?{PIECE}', t) or re.search(rf'{PIECE}[^|\d]{{0,40}}[|:]\s*({INTEGER})(?!\s*(?:кг|т\b)|[.,]\d)', t)):
                    if not re.search(WHOLE, t[max(0, m.start() - 20):m.start()]):
                        box.setdefault('places', (amount(m[1]), name, line))
                near = marks[-1][2] if marks else near if words else ''
    return box, place


def paragraphs(text, kind='pdf'):
    """PDF режет предложение на строки. Здесь оно снова одно, чтобы «каждый контейнер» и его вес оказались рядом. В письме (kind='mail') строки соединяются, только если они явно обрезаны по ширине."""
    out, lines, ends = [], text.split('\n'), 0
    plain = sorted(len(x) for x in lines if ' | ' not in x)
    wide = plain[int(len(plain) * 0.85)] if len(plain) > 7 else 0  # обычная длина полной строки
    for line in lines:
        last = out[-1] if out else ''
        fits = not 45 < wide < 130 or not wide * 0.8 < ends < wide * 1.5 or ends + len(line.split(' ')[0]) + 1 <= wide * 0.95  # следующее слово поместилось бы, значит строку закончили нарочно
        open_ = re.search(r'[^.;:!?|]$', last)
        cut = kind == 'pdf' and re.search(r'(^|\s)(г|ул|д|пр|пер|наб|обл|пос|стр|корп|офис|им)\.$|[,-]$', last)
        soft = open_ and re.match(r'[а-яёa-z0-9(«"]', line) and (kind == 'pdf' or not fits)
        full = open_ and not fits and re.match(r'[А-ЯЁA-Z№]', line) and not re.match(r'\W*[А-ЯЁA-Z][^|:]{1,45}:|[А-ЯЁA-Z\W\d]{6,}$', line) and not HEADING.match(low(line)) and not HEADING.match(low(last))
        name = kind == 'pdf' and last.count('«') > last.count('»') and re.match('[^«]*»', line)  # «Наша Логистика» разрезано посреди названия
        if (len(last) > 45 and (cut or soft or full) or name) and ' | ' not in last + line:
            out[-1] = last + ('' if last.endswith('-') else ' ') + line
        else:
            out.append(line)
        ends = len(line)
    return '\n'.join(out)


def joined(docs):
    """Документы с целыми предложениями. В Word и Excel абзацы и ячейки и так целые."""
    kind = lambda name: 'solid' if re.search(r'\.(docx?|rtf|odt|xlsx?|xlsm|csv)$', name.lower()) else 'mail' if re.search(r'\.(txt|eml|msg|html?)$', name.lower()) else 'pdf'
    return [(name, text if kind(name) == 'solid' else paragraphs(text, kind(name))) for name, text in docs]


SUM = rf'(?<![\d№/.-])({NUMBER})(?![\d/]|\s*(?:%|кг|т\b|сут|дн|шт|фут|мест))'
SIZE = r'(20|40|45)\s*(?:-?\s*(?:ти|х)?\s*фут|ф\b|hc|hq|dc|dv|gp|ft|[\'’])|(?:на|за|контейнера?|конт\.?) (20|40|45)(?=\D)'
PRICE, MONEY = r'\bставк|стоимост|вознагражд|\bцен[аыуе]\b|тариф|\bprice\b|\brates?\b', r'руб|₽|\brub\b|\brur\b'
DEAD = r'прежн|не применя|утрат|отмен|ранее|прекращ|хранени|вместо'
EXTRA = r'дополнительн\w+ (?:услуг|работ|расход|сбор|оплат)|дополнительно\b|предоплат|аванс'  # всё, что платят сверх ставки или частями
PART = r'(?:стоимост\w*|цен\w+) (?:\w+ )?(?:груза|товара)|объявленн|страхов|в том числе|из них|из которых'  # сумма внутри другой суммы или цена самого груза
FINE = r'\bпрост(?:ой|оя|ое|оев)\b|штраф|\bпен[яи]\b|неустойк|сверхнорматив'  # суммы за нарушения, а не за перевозку
HEADING = re.compile(r'^\W*(договор|дополнительное соглашение|доп\. ?соглашение|приложение|протокол|спецификация|соглашение|заявка|счет)\b[^\n]{0,120}?\bот\s+(\d{1,2}\.\d{1,2}\.\d{4})', re.I)


def feet(text):
    return {a or b for a, b in re.findall(SIZE, low(text))}


def _state(t):
    """О порожнем контейнере речь (True), о гружёном (False) или не сказано (None)."""
    return True if 'порожн' in t else False if re.search(r'груж[её]?н|с грузом|\bloaded\b|\bladen\b', t) else None


def _columns(cells, titled):
    """Столбцы таблицы, где стоит цена: [(номер, размеры, порожний ли, с НДС ли)]. titled: про ставки сказано строкой над таблицей."""
    out, priced = [], any(re.search(PRICE, low(c)) for c in cells)
    if re.search(f'{EXTRA}|{FINE}', low(' | '.join(cells))):
        return []
    for i, c in enumerate(map(low, cells)):
        tax = re.search(r'\bндс\b|\bvat\b', c)
        if tax and not re.search(r'\bбез\b|\bс\b|вкл|учет|excl|incl', c):  # столбец самого налога
            continue
        if re.search(PRICE, c) and not re.search('услови|включ|валют|срок', c) or (priced or titled) and (tax or re.fullmatch(rf'\W*(?:контейнер\w*\W*)?(?:за\s+)?(?:{SIZE})\w*\W*(?:руб\w*\W*)?', c) or re.fullmatch(r'\W*(?:контейнер\w*\s+)?(?:порожн|гружен)\w*(?:\s+контейнер\w*)?\W*(?:руб\w*\W*)?', c)):
            out.append((i, feet(c), _state(c), None if not tax else not re.search(r'\bбез\b|excl', c)))
    return out


def rates(docs):
    """Все ставки из документов с условиями: [{sum, file, line, date, title, sizes, empty, dead, about, span, tax}]. Дата и название берутся из заголовка договора, приложения или соглашения.
    span: за какие отправки ставка действует, tax: сумма с НДС (True), без него (False) или не сказано (None)."""
    out = []
    for name, text in docs:
        title, when, columns, width, route, named, valid, given = '', None, [], 0, '', -9, None, None
        written = sroki.written(text)
        for number, line in enumerate(text.split('\n')):
            t, cells = low(line), _cells(line)
            if m := HEADING.match(t):
                title, when, route, valid = re.split(r'\s+к договору|\s+о ставк', line.strip())[0][:120], to_date(m[2]), '', None
            if not cells and re.search('маршрут', t):
                route = line
            if not cells and re.search(PRICE, t):
                named = number
            day = when or written
            item = lambda n, s, about, sizes, empty, dead, tax=None, near='': {'sum': n, 'file': name, 'line': line, 'date': when, 'title': title, 'sizes': sizes, 'empty': empty, 'dead': dead, 'tax': tax,
                                                                     'about': about + ' ' + (route if 'маршрут' not in t else ''), 'span': sroki.span(near, day) or sroki.span(s, day) or valid}
            if len(cells) > 1 and not re.search(r'\d{4}', re.sub(r'\s', '', line)) and (fresh := _columns(cells, number - named < 4)):
                columns, width = fresh, len(cells)
                given = next((i for i, c in enumerate(cells) if re.search('включ|вход[ия]т|услови|состав', low(c))), None)
                continue
            if columns and len(cells) == width:
                for i, sizes, empty, tax in columns:
                    if (m := re.fullmatch(rf'({NUMBER})(?:\s*(?:{MONEY})[^\d]*)?', low(cells[i]))) and amount(m[1]) >= 5000:
                        out.append(item(amount(m[1]), line, line, sizes or feet(line), empty if empty is not None else bool(_state(t)), False, tax) | {'given': cells[given] if given is not None and given != i else ''})
                continue
            columns = [] if cells or not line.strip() else columns
            if not re.search(PRICE + '|руб', t) or not re.search(MONEY, t):
                if re.search(r'\bставк|цен[аы]|стоимост|услови', t) and re.search('действ|применя|период|отправ', t) and not re.search('договор', t) and (d := sroki.span(line, day)):  # срок действия отдельной фразой
                    valid = d
                    for r in out:
                        if (r['file'], r['title'], r['span']) == (name, title, None):
                            r['span'] = d
                continue
            for part in re.split(r'(?<=[.;])\s+(?=[А-ЯЁA-Z\d])', line):
                p, before = low(part), 0
                rub = lambda m: amount(m[1], bool(re.match(r'\s*тыс', p[m.end():])))
                hits = [m for m in re.finditer(SUM, p) if rub(m) >= 5000 and not re.search(r'(№|от|до|с) ?$', p[:m.start()]) and not re.match(r'\d{4}$', m[1]) or re.match(rf'\s*(?:{MONEY})', p[m.end():])]
                ends = [m.start() for m in hits[1:]] + [len(p)]
                behind = len(hits) > 1 and not feet(p[:hits[0].start()]) and _state(p[:hits[0].start()]) is None  # «371 400 рублей за 40HC, 289 000 рублей за 20DC»: условие стоит после суммы
                sizes, empty = set(), None
                for m, end in zip(hits, ends):
                    head, tail = p[before:m.start()], p[m.end():end]
                    if behind:
                        sizes, empty = feet(tail) or sizes, _state(tail) if _state(tail) is not None else empty
                    else:
                        sizes, empty = feet(head) or sizes or feet(tail), _state(head) if _state(head) is not None else empty
                    dead = bool(re.search(DEAD, head[-60:]) or re.search('не применя|утрачива|отмен', tail[:60]) or re.search(f'{FINE}|{EXTRA}', p[:m.start()]) or re.search(PART, head) or re.match(rf'\s*(?:{MONEY})[^.,;]{{0,20}}\s(?:в|за)\s+(?:кажд\w+\s+)?сут', tail))
                    out.append(item(rub(m), part, part, sizes or feet(p), empty, dead, near=head if len(hits) > 1 else ''))
                    before = m.end()
    return out


SOME = r'(?<![\w№./,-])(?<!\d )(\d{1,3}|' + '|'.join(sorted(COUNT, key=len, reverse=True)) + r')(?!(?![xх]\s?(?:20|40|45))[\w./]|,\d|\s\d{3}(?!\d)|-\d)(?:\s*\([^)\d]*\))?'
FEET = r"(?:20|40|45)(?:\s*['’](?:\s?(?:hc|hq|dc|dv|gp)\b)?|\s*-?\s*(?:ти|х)?\s*фут\w*\.?|\s*ф\b\.?|\s?(?:hc|hq|dc|dv|gp|ft|pw|rf)\b)"
NOT_BOXES = rf'(?!\s*(?:-?(?:ти|х)\s*)?(?:фут|ф\b|hc|hq|dc|dv|gp|ft|кг|kg|т\b|тонн|%|сут|дн|час|руб|₽|x\s?\d|[а-я]*(?:январ|феврал|март|апрел|ма[йя]\b|июн|июл|август|сентябр|октябр|ноябр|декабр))|\s+(?:[а-я]+\s+)?{PIECE})'


def boxes(docs):
    """Сколько контейнеров, если это сказано словами или как «4х40HC»: (число, файл, строка) или None, когда в документах названы разные числа."""
    out = {}
    many = rf'{SOME}\s*(?:шт\.?\s*)?'
    word = r'(?:(?:порожн|груж|морск|стандартн|универсальн|крупнотоннажн|собственн|наш)\w*\s+)*'
    forms = [re.compile(x) for x in (
        rf'{many}[xх×*]\s*(?:20|40|45)(?!\d)', rf'{FEET}\s*[xх×*]\s*{SOME}', rf'{many}{word}(?:{FEET}\s*)?{word}контейнер(?!\w*\s+(?:в|за)\s+(?:месяц|год|недел|сутк|квартал))', rf'{many}{FEET}',
        rf'{FEET}\s*(?:контейнер\w*)?\W{{0,4}}{SOME}\s*шт', rf'контейнер(?:ов|ы|а)?\s*(?:{FEET}\s*)?(?:[:|=–—(-]\s*)?(?:(?:теперь|будет|нужно|всего|станет|стало|потребуется|едет)\s+){{0,2}}{SOME}{NOT_BOXES}',
        rf'контейнер[^.;|]{{0,40}}?[\s,|]{SOME}\s*шт', rf'(?:кол|qty|quantity|number|no\.? of|числ|сколько)[^|:\d]{{0,30}}контейнер[^|:\d]{{0,25}}[|:]\W*(?:{FEET}\W*)?{SOME}{NOT_BOXES}')]
    for name, text in docs:
        kind, about = False, re.search('контейнер|ктк|container', low(text))
        for line in text.split('\n'):
            t = re.sub(r'(?<![а-яa-z])(?:ктк|конт|cntrs?|containers?)(?![а-яa-z])\.?', 'контейнер', low(line))
            t = re.sub(r'сорокафутов\w*', '40 футов', re.sub(r'двадцатифутов\w*', '20 футов', t))
            t = re.sub(r'(?<![а-яa-z])(?:единиц\w*|ед|штук\w*|units?(?: of)?|pcs)(?![а-яa-z])\.?', 'шт', t)
            t = re.sub(rf'(?:\bвместо|\bа не|instead of)\s+(?:[а-яa-z]+\s+){{0,2}}{SOME}(?![а-я\d])', ' ', latest(t))
            last, kind = kind, bool(re.match(r'\W*(?:\d{1,2}[.)]\s*)?(?:тип|вид|размер|типоразмер)\w*\s+контейнер[^|:]*[|:]', t))  # «Тип контейнера | 40HC», строкой ниже «Количество | 4»
            if re.search(r'\bставк|стоимост|руб', t):
                continue
            found = [m for rx in forms for m in rx.finditer(t)]
            if m := re.match(rf'\W*(?:\d{{1,2}}[.)]\s*)?(?:количество|кол-во|qty|quantity)\s*[|:]\s*{SOME}\s*(?:шт)?\W*$', t) if last else re.search(rf'количеств\w*[^\d|]{{0,30}}\|?\s*{SOME}\s*шт', t) if about else None:
                found.append(m)
            for m in found:
                n = int(m[1]) if m[1].isdigit() else COUNT[m[1]]
                if re.search(r'№\s*$|(?:не менее|не более|от|до|более|свыше|минимум|максимум|около)\s*$', t[:m.start()]) or n > 200:
                    continue
                if n > 1 or n and not re.search(r'(за|в|на|с|для|вес|тара)\s*$', t[:m.start()]) and not re.search(EACH, t):
                    out.setdefault(n, (n, name, line))
    return next(iter(out.values())) if len(out) == 1 else None


def packages(docs):
    """Сколько мест во всей партии, если это сказано словами: «250 рулонов», «Всего мест: 96»."""
    out, pieces = {}, {}
    for name, text in docs:
        for line in text.split('\n'):
            t = latest(low(line))
            if re.search(EACH + r'|\bставк|руб', t):
                continue
            for m in re.finditer(rf'(?<![\d.,/-])({INTEGER})\s*(?:шт\b|штук|pcs\b)', t) if re.search('груз|товар|нетто|брутто|количеств|goods|cargo', t) and not re.search('контейнер|container', t) else ():
                pieces.setdefault(amount(m[1]), (amount(m[1]), name, line))
            for m in [*re.finditer(rf'(?<![\d.,/-])({INTEGER})\s+(?!кг|т\b)(?:[а-яa-z]+\s+)?{PIECE}(?!\s+по\s+\d)', t), *re.finditer(rf'(?:количество|кол-во|число|всего|итого|no\.? of|number of|qty\.? of|quantity of|total)\s+(?:[а-яa-z]+\s+)?{PIECE}[^|\d:]{{0,20}}[|:]?\s*({INTEGER})(?!\s*(?:кг|т\b)|[.,/]\d)', t),
                      *re.finditer(rf'{PIECE}\s+(?:всего|итого|в партии)\W{{0,3}}({INTEGER})(?!\s*(?:кг|т\b)|[.,/]\d)', t)]:
                out.setdefault(amount(m[1]), (amount(m[1]), name, line))
    out = out or pieces  # «3 270 шт.», если мешков и коробок нигде нет
    return next(iter(out.values())) if len(out) == 1 else None


def empty(docs):
    """Везут порожние контейнеры или груз: ('Да' | 'Нет', (файл, строка), точно ли) или None. В договоре и тарифах порожние упоминаются всегда, поэтому решают письма и заявки."""
    asks = [(n, t) for n, t in docs if not re.search(r'именуем|(?m:^\W*(?:договор|приложение|дополнительное соглашение|протокол|спецификация|тариф)\b)', low(t))]
    if not any('порожн' in low(t) for _, t in docs):
        return 'Нет', ('', ''), False
    goods = next(((n, x) for n, t in asks for x in t.split('\n') if re.search(r'вэд|\bhs\b|нетто|\bn\.?w\b', low(x)) and re.search(r'\d{4}', re.sub(r'\s', '', x))), None)
    hollow = next(((n, x) for n, t in asks for x in t.split('\n') if re.search(r'порожн\w+\s+(?:\S+\s+){0,3}?(?:контейнер|парк|кти?к|кцт)|контейнер\w*\s+порожн|порожний\s+(?:парк|рейс|пробег)', low(x)) and not re.search('после выгрузк|после разгрузк|включ|возврат порожн.{0,60}(?:терминал|сток|депо|линии)', low(x))), None)
    if goods and not hollow:
        return 'Нет', ('', ''), True
    return ('Да', hollow, not goods) if hollow else None


CODES = (('tnved', r'[тt][нh]\W{0,3}вэд|\bh\.?s\.?(?:\W{0,2}code)?\b|\bcn\W?code|\bhts\b|commodity code|tariff code|код товара|海关编码|编码'), ('gng', r'\bгнг\b|\bnhm\b'), ('etsng', r'\bетснг\b'))


def codes(docs):
    """Коды груза, подписанные в документах: {'tnved' | 'gng' | 'etsng': {код: (файл, строка)}}"""
    out = {k: {} for k, _ in CODES}
    digits = r'(?<![\d.,/-])(?:\d{4}[ .]?\d{2}[ .]?\d{3}[ .]?\d|\d{4}[ .]?\d{2}[ .]?\d{2}[ .]?\d{2}|\d{4}[ .]?\d{2}[ .]?\d{2}|\d{4}[ .]?\d{2}|\d{5})(?![\d/-]|[.,]\d)'
    for name, text in docs:
        column, label = None, ''
        for line in text.split('\n'):
            t, cells = low(line), _cells(line)
            marks = sorted((m.start(), k) for k, rx in CODES for m in re.finditer(rx, t))
            found = [(m.start(), re.sub(r'\D', '', m[0])) for m in re.finditer(digits, t)]
            if marks and not found:  # подпись стоит в заголовке таблицы или строкой выше
                column, label = next((i for i, c in enumerate(cells) if re.search(dict(CODES)[marks[0][1]], low(c))), None) if len(cells) > 2 else None, marks[0][1]
                continue
            if column is not None and len(cells) > column and re.fullmatch(digits, cells[column]):
                out[label].setdefault(re.sub(r'\D', '', cells[column]), (name, line))
            elif not marks and label and column is None and len(found) == 1 and len(found[0][1]) >= 8 and re.fullmatch(r'[^\d]{0,40}' + digits + r'\W*', t):
                out[label].setdefault(found[0][1], (name, line))
            for at, code in found if marks else ():
                before = [k for a, k in marks if a < at]
                if len(before) > 1 and len(before) == len(found):  # «ЕТСНГ / ГНГ | 091069 / 44071200»
                    kind = before[found.index((at, code))]
                elif len(before) > 1 and len(found) > 1 and marks[1][0] < found[0][0]:
                    kind = {10: 'tnved', 8: 'gng' if 'gng' in before else 'tnved', 6: 'etsng', 5: 'etsng'}[len(code)]
                else:
                    kind = before[-1] if before else None
                if kind and (len(code) > 6 or kind == 'etsng' or kind == 'tnved' and len(code) == 6):
                    out[kind].setdefault(code, (name, line))
            if not marks:
                label = '' if column is None else label
                column = column if cells else None
                for m in re.finditer(r'\bкод\w*\W{1,3}(\d{10})(?!\d)', t):
                    out['tnved'].setdefault(m[1], (name, line))
    return out


STATION = r"[А-ЯЁA-Z][\w'’.]*(?:[ -][А-ЯЁA-Z][\w'’]*|-\d{1,2}(?!\d))*(?:\s*\([^)]{1,20}\))?"
CHAIN = re.compile(rf'{STATION}(?:\s+[-–—]\s+{STATION})+')


def routes(docs):
    """Маршруты, записанные станциями через тире: [([станции], файл, строка)]"""
    out = []
    for name, text in docs:
        table, ends, width = False, None, 0
        for line in text.split('\n'):
            t, cells = low(line), _cells(line)
            table = bool(cells) and (table or bool(re.search('маршрут|направлени|route', t)))
            titles = [low(c) for c in cells]
            if len(cells) > 2 and not re.search(r'\d{3}', t) and (a := next((i for i, c in enumerate(titles) if re.search('отправлен|погрузк|откуда|departure|origin', c)), None)) is not None \
                    and (b := next((i for i, c in enumerate(titles) if i > a and re.search('назначен|выгрузк|куда|доставк|destination|arrival', c)), None)):
                ends, width = (a, b), len(cells)  # «Станция отправления | Погранпереход | Станция назначения»: маршрут по столбцам
                continue
            if ends and len(cells) == width and all(re.match('[А-ЯЁA-Z]', x) for x in cells[ends[0]:ends[1] + 1]):
                out.append((cells[ends[0]:ends[1] + 1], name, line))
                continue
            ends = ends if cells else None
            if table or re.search('маршрут|направлени|route|сообщени', t) or re.search(PRICE, t) and re.search(MONEY, t):
                for m in CHAIN.finditer(line):
                    out.append(([re.sub('^(?:Маршрут\\w*|По|От)\\s+', '', x).strip(' .') for x in re.split(r'\s+[-–—]\s+', m[0])], name, line))
    return out


PLACE = r'(?:станци[яи]|ст|порт|пункт|терминал|место|город|жд станция|ж/д станция)\.?\s+'
ENDS = (  # подпись ячейки или слова прямо перед названием станции
    (re.compile(rf'{PLACE}(?:отправлени|погрузк|отгрузк|загрузк|при[её]м)\w*(?: груза| контейнер\w*)?$|^откуда$|^(?:port|place|station|terminal|city|point) of (?:loading|departure|receipt|origin|shipment)$|^pol$|^(?:loading|departure|origin)(?: (?:rail )?(?:station|port|terminal))?$|^from$|^отправление$'), 0),
    (re.compile(rf'{PLACE}(?:назначени|выгрузк|прибыти|доставк|разгрузк)\w*(?: груза| контейнер\w*)?$|^куда$|^(?:port|place|station|terminal|city|point) of (?:discharge|destination|delivery|arrival|unloading)$|^pod$|^(?:final )?destination(?: (?:rail )?(?:station|port|terminal))?$|^to$|^назначение$'), 1))
SAID = [(re.compile(rf'(?:{a})\W{{1,3}}({STATION})'), n) for a, n in (
    (r'[Сс]танци[яи] (?:отправления|погрузки)|[Пп]орт (?:погрузки|отправления)|[Сс]о? станции|[Оо]т станции|[Сс]о? ст\.|[Оо]т ст\.', 0),
    (r'[Сс]танци[яи] (?:назначения|выгрузки)|[Пп]орт (?:назначения|выгрузки)|(?:до|на) станци[июя]|(?:до|на) ст\.|в порт', 1))]


def ends(docs):
    """Откуда и куда едет груз по заявке: ([станции отправления], [станции назначения]). Тарифы и договоры не в счёт."""
    out = [], []
    for name, text in docs:
        if re.search(r'именуем|(?m:^\W*(?:договор|приложение|дополнительное соглашение|протокол|спецификация|тариф)\b)', low(text)):
            continue
        for line in text.split('\n'):
            cells = _cells(line) or [x.strip() for x in line.split(':', 1)]
            for label, value in zip(cells, cells[1:]):
                t = re.sub(r'\s*\([^)]*\)\W*$|,.*$|^\W*\d{1,2}[.)]\s*', '', low(label)).strip(' :*')
                if (n := next((n for rx, n in ENDS if len(t) < 45 and rx.search(t)), None)) is not None and re.match('[А-ЯЁA-Z]', value) and len(value) < 60:
                    out[n].append(value.strip(' .'))
            out[0].extend(m[1] for rx, n in SAID if n == 0 for m in rx.finditer(line))
            out[1].extend(m[1] for rx, n in SAID if n == 1 for m in rx.finditer(line))
    return tuple(list(dict.fromkeys(x)) for x in out)


FORM = r'(?:ООО|АО|ПАО|ЗАО|ОАО|ТОО|ИП|ОсОО|ЧП|ГУП|ФГУП|МУП)'
END = re.compile(r'(?<=[»"”])\s+(?=[а-яё])(?!адрес|юр|почт|факт|инн|кпп|бин|огрн|г\.)|,? (?:именуем\w+|в лице|действующ\w+)|\s\(далее|\s\||;|\.\s+(?=[А-ЯЁA-Z])(?<!\bг\. )(?<!\bул\. )(?<!\bпр\. )(?<!\bпер\. )(?<!\bпос\. )(?<!\bст\. )(?<!\bд\. )(?<!\bобл\. )(?<!\bнаб\. )(?<!\bим\. )')
ADDRESS = re.compile(r',?\s*(?:(?:юр\w*\.? |почт\w* |факт\w* )?адрес|место нахождения)\b|,\s*(?=\d{6}\b)|,\s*(?=(?:г|обл|респ|пос|с)\. )|,\s*(?=[А-ЯЁ][а-яё]+(?:ская|ский|кая) (?:обл|край))'
                     r'|(?<=[»"”]),\s*(?!\W*(?:ИНН|БИН|КПП|УНП|ОГРН|ltd|llc)\b)(?=\S)|(?:(?<=ltd)|(?<=llc)|(?<=inc)|(?<=llp)|(?<=jsc)|(?<=gmbh)|(?<=corp)|(?<=limited)|(?<=b\.v)|(?<=s\.a)|(?<=sp\. z o\.o))\.?,\s*(?!\W*(?:ltd|llc|inc|limited)\b)(?=\S)', re.I)


def contract(text):
    """Как договор называет себя сам: («Договор транспортной экспедиции № ТЭО-27/045 от 14.04.2027», номер, строка) или None. Дата часто стоит на соседней строке рядом с городом."""
    lines = text.split('\n')[:25]
    for i, line in enumerate(lines):
        m = re.search(r'((?:договор|контракт|соглашение)(?![а-я])[^№\n|]{0,60}?)\s*(?:№|\bn\b|\bno\b\.?)\s*([\w/.-]*\d[\w/-]*)', line, re.I)
        if m:
            near = sroki.plain('\n'.join([line[m.end():], *lines[i + 1:i + 4]]))
            d = re.search(rf'(?<![\d.])(\d{{1,2}})[./](\d{{1,2}})[./](\d{{4}})(?!\d)|(?<!\d)(\d{{1,2}})\s+{sroki.MONTH}\s+(\d{{4}})', near)
            day = d and to_date(f'{d[1]}.{d[2]}.{d[3]}' if d[1] else f'{d[4]}.{sroki._month(d[5])}.{d[6]}')
            title = ' '.join(m[1].split())
            return f'{title.capitalize() if title.isupper() else title[:1].upper() + title[1:]} № {m[2]}' + (f' от {day:%d.%m.%Y}' if day else ''), m[2], line
    return None


STOP = re.compile(r'р/с|расч[её]тн|к/с|корр\.|\bбик\b|\bбанк|swift|\biban\b|\bиик\b|\bтел\b|факс|e-?mail|@|подпис|\bм\.\s?п\b|директор|в лице|_{3}|^\W*(?:экспедитор|клиент|заказчик|исполнитель|forwarder|client|customer)\b|именуем', re.I)


LONG = (('ПАО', 'публичное акционерное общество'), ('ЗАО', 'закрытое акционерное общество'), ('ОАО', 'открытое акционерное общество'), ('АО', '(?:непубличное )?акционерное общество'),
        ('ООО', 'общество с ограниченной ответственностью'), ('ТОО', 'товарищество с ограниченной ответственностью'), ('ИП', 'индивидуальный предприниматель'))
ALIAS = re.compile(r'([»"”]?)\s*,?\s*(?:\(|далее|в дальнейшем|именуем)[^«"“)\n|]{0,40}(?:[«"“]\w+[»"”])?\)?(?=\s*,?\s*(?:ИНН|БИН|УНП|ОГРН|КПП|(?:юр\w* )?адрес|место нах|\d{6}\b))', re.I)  # «(далее – Клиент), ИНН …»


def _short(text):
    """«Общество с ограниченной ответственностью «Клён»» → «ООО «Клён»»"""
    for short, rx in LONG:
        text = re.sub(rf'^{rx}(?=\s)', short, text, flags=re.I)
    return text


def _column(lines, number, at):
    """Реквизиты в таблице, где у каждой компании свой столбец: «ИНН / КПП | 9900001010 / 990001011 | …»."""
    out, cells = [], _cells(lines[number])
    for line in lines[number + 1:number + 9]:
        row = _cells(line)
        if len(row) != len(cells) or re.search(rf'\b{FORM}\s*[«"“]', row[at]) or re.search(r'отправител|получател|клиент|заказчик|экспедитор', low(row[0])):  # началась другая компания
            break
        label, x = row[0] if at else '', row[at]
        if x and re.search(r'\b(ИНН|БИН|УНП|КПП|ОГРН)\b', label):
            names, numbers = re.findall(r'\b(?:ИНН|БИН|УНП|КПП|ОГРН)\b', label), re.findall(r'\d{8,15}', x)
            out += [x] if re.search(r'\b(ИНН|БИН|УНП|КПП|ОГРН)\b', x) else [f'{a} {b}' for a, b in zip(names, numbers)]
        elif x and (re.match(r'\W*(?:\d{1,2}[.)]\s*)?(?:(?:юр\w*|фактич\w*)\.?\s+)?(?:адрес|место нахождения)\s*(?:\(.*\))?\W*$', low(label)) or re.search(r'\b(ИНН|БИН|УНП|КПП|ОГРН)\b', x)):
            out.append(x)
        elif len(cells) < 3 and out:
            break
    return ', ' + ', '.join(out) if out else ''


def _below(lines):
    """Реквизиты столбиком под названием компании: ИНН, КПП и адрес одной строкой. Дальше идут банк и подписи."""
    out = ''
    for line in lines:
        stop = STOP.search(line)
        piece = (line[:stop.start()] if stop else line).strip(' ;|')
        if not piece or re.search(rf'\b{FORM}\s*[«"“]', piece):
            break
        out += ('' if out.endswith('-') else ' ' if re.search(r'(,|\b(г|ул|д|пр|пер|наб|обл|пос|стр|корп|оф)\.)$', out) else ', ') + piece
        if stop:
            break
    return out if re.search(r'\b(ИНН|БИН|УНП)\b', out[:60]) else ''


def company(docs, name):
    """Реквизиты компании одной строкой, как в документе: (текст, файл, строка). Самая полная из найденных записей."""
    key = re.sub(r'[^а-яa-z0-9]', '', re.sub(rf'^\W*{FORM}\b', '', name.split(', ИНН')[0].split(', БИН')[0]).lower().replace('ё', 'е'))
    best = None
    for file, text in docs if len(key) > 3 else ():
        lines = text.split('\n')
        for number, line in enumerate(lines):
            bare = [(i, c) for i, c in enumerate(line.lower().replace('ё', 'е')) if re.match('[а-яa-z0-9]', c)]
            at = ''.join(c for _, c in bare).find(key)
            if at < 0:
                continue
            start, last = bare[at][0], bare[at + len(key) - 1][0]
            if form := re.search(rf'(?:{FORM}|(?i:{"|".join(x for _, x in LONG)}))\s*[«"“]?\s*$', line[:start]):
                start = form.start()
            tail = line[last + 1:]
            if alias := ALIAS.match(tail):
                tail = alias[1] + tail[alias.end():]
            inside = re.match(r'[»"”]?\s*\(((?:\d{6}|(?:г|обл|респ|пос|с|ул)\.|ИНН|БИН|УНП)[^()\n]{5,200})\)', tail)  # «ООО «Клён» (г. Тверь, ул. Мира, д. 1), получает …»
            tail = f'{tail[:1] if tail[0] in "»”" else ""}, {inside[1]}' if inside else tail
            cut = None if inside else END.search(tail)
            whole = line[start:last + 1] + (tail[:cut.start()] if cut else tail)[:400]
            whole = _short(whole.strip().rstrip('.,;: '))
            cells = _cells(line)
            at = next((i for i, c in enumerate(cells) if key in re.sub(r'[^а-яa-z0-9]', '', c.lower().replace('ё', 'е'))), None)
            if at is not None and not re.search(r'\b(ИНН|БИН|УНП)\b', whole) and (more := _column(lines, number, at)):
                whole = line = whole + more.rstrip('.,;: ')
            elif not cut and len(tail) < 12 and (more := _below(lines[number + 1:number + 7])):
                whole = line = whole + more.rstrip('.,;: ')
            score = sum(bool(re.search(rx, whole, re.I)) for rx in (r'ИНН|БИН|УНП', 'КПП', 'ОГРН', 'адрес|\\b\\d{6}\\b|\\bг\\. |ул\\. '))
            if score and (not best or score > best[0]):
                best = score, whole, file, line
    return best and best[1:]


NAMED = rf'({FORM}\s*[«"“][^»"”\n]{{2,60}}[»"”]|[A-Z][\w\'’&.-]*(?:,? [A-Z(&][\w\'’&.()-]*){{0,8}},? (?:Co\.?,? ?Ltd|Ltd|LLC|Inc|Corp|GmbH|Limited|JSC|LLP)\b\.?)'
SENDS = r'\b(?:[Оо]тправля(?:ет|ют)|[Оо]тправител\w*(?: груза)?(?: будет| выступает| это)?|[Пп]оставщик\w*|(?:забрать|забира\w+|вывезти|вывоз\w*)(?: \w+)? (?:у|от|со склада|с завода|с фабрики)|груз\w* от)\s*[-–—:]?\s+'
GETS = r'\b(?:[Пп]олуча(?:ет|ют)|[Пп]олучател\w*(?: груза)?(?: будет| выступает| это)?|[Пп]окупател\w*|в адрес)\s*[-–—:]?\s+'


def sides(docs):
    """Отправитель и получатель из обычной фразы: «груз отправляет ООО «Клён», получает ТОО «Степь»»: {поле: (название, файл, строка)}"""
    out = {}
    for key, rx in (('sender_name', SENDS), ('receiver_name', GETS)):
        hits = {re.sub(r'\W', '', low(m[1])): (m[1], name, line) for name, text in docs for line in text.split('\n') if ' | ' not in line for m in re.finditer(rx + NAMED, line)}
        if len(hits) == 1:
            out[key] = next(iter(hits.values()))
    return out


LABELS = (('sender_name', r'^(грузо)?отправитель( груза)?$|^shipper|^seller|^consignor'), ('receiver_name', r'^(?:новый |другой )?(грузо)?получатель( груза)?(?: (?:на этот раз|в этот раз|теперь|сейчас|другой|новый|изменился|меняется|сменился|такой|следующий))*$|^consignee|^buyer'),
          ('sender_address', r'адрес( грузо)? ?отправителя|адрес (погрузки|приема)'), ('receiver_address', r'адрес( грузо)? ?получателя'),
          ('destination', r'пункт назначения|адрес (доставки|выгрузки|назначения)|куда доставить|место доставки'), ('cargo', r'^(наименование )?груза?( .{0,20})?$|^description of goods|^commodity$|^cargo$'),
          ('route', r'^маршрут( следования)?$'), ('origin', r'(страна )?происхождени[ея]( груза)?$|^country of origin'))


def labels(docs):
    """Подписанные ячейки таблиц и строки «Груз: …»: {поле: (значение, файл, строка)}. Если в документах несколько разных значений, поле пропускается."""
    out, digits = {}, lambda x: len(re.findall(r'\d', x))
    for file, text in docs:
        lines, who, age = text.split('\n'), '', 0  # «Адрес: …» строкой ниже относится к тому же отправителю или получателю
        for line, after in zip(lines, [*lines[1:], '']):
            who, age = who if age < 3 else '', age + 1
            cells = _cells(line) or [x.strip() for x in line.split(':', 1)]
            if len(cells) > 2 and len(_cells(after)) == len(cells) and (digits(line) < digits(after) or not digits(line)):  # заголовок таблицы
                continue
            if len(cells) == 2 and not cells[1] and after and not _cells(after) and ':' not in after:  # «Получатель другой:», а он сам на следующей строке
                cells[1], line = after.strip(), f'{line} {after}'
            for label, value in zip(cells, cells[1:]):
                t = re.sub(r'\s*\([^)]*\)\W*$|,\s*(?:его |её |код|адрес|инн|бин|наименован|address)[^|]*$', '', low(label)).strip(' :*')
                t = re.sub(r'^\d{1,2}[.)]\s*', '', t) if ' | ' in line else re.split(r'[,.;)]\s+(?:но |а |и )?', t)[-1]  # «всё как в тот раз, но получатель другой: …»
                key = next((k for k, rx in LABELS if len(t) < 45 and re.search(rx, t)), None)
                if not key and who and re.fullmatch(r'(?:(?:юр\w*|фактическ\w*|почтов\w*)\.? )?адрес|(?:company |full )?add(?:ress|\.)?', t):
                    key = who + '_address'
                if key in ('sender_name', 'receiver_name'):
                    who, age = key.split('_')[0], 0
                elif re.match('клиент|заказчик|экспедитор|исполнитель|плательщик|перевозчик|банк|терминал|станци|агент|склад|notify|carrier|forwarder|client|agent|bank|port', t):
                    who = ''
                if key and value and len(value) < 300 and not re.search('|'.join(rx for _, rx in LABELS), low(value).strip(' :')):
                    out.setdefault(key, {}).setdefault(re.sub(r'\W', '', low(value)), (value.rstrip('. '), file, line))
    return {k: next(iter(v.values())) for k, v in out.items() if len(v) == 1}
