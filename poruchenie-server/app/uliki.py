"""Находит в документах то, что нужно для вывода: веса и места по строкам, загрузку одного контейнера, ставки с датами и маршрутами, сроки словами."""
import re
from datetime import date

from check import MONTHS, to_date
from strany import low

PLACES = r'мест|мешк|кип|рулон|пач[ек]|пакет|паллет|поддон|короб|ящик|бочк|бочек|бэг|барабан|канистр|связ[ок]|\bctns?\b|cartons|cases|packages|\bpkgs?\b|pallets|\bbags\b|drums|rolls|bales|crates'
NET, GROSS, TARE = r'нетто|\bn\.? ?w\b|\bnet\b', r'брутто|\bg\.? ?w\b|\bgross\b', r'\bтара|\bтары|\bтаре|собственн\w+ (вес|масс)|\btare\b'
KINDS = {'net_kg': NET, 'gross_kg': GROSS, 'places': PLACES, 'tare_kg': TARE}
WITH_BOX = r'(с|вместе с|включая|с учетом)\s+(тар|контейнер)|incl\w* (tare|container)'
TONS = r'(?<![а-яa-z])(т|тн|тонн\w*|mt|tons?|tonnes?)(?![а-яa-z])'
NUMBER = r'\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d+)?|\d{1,3}(?:,\d{3})+(?:\.\d+)?(?!\d)|\d+(?:[.,]\d+)?'
EACH = r'кажд(ый|ом|ого|ая|ой)|\bодно(м|го)\s+(\S+\s+)?контейнер|\b(в|на|за) (1 |один )?контейнер[е ]|\bпо (?=\d)|\bper (container|cntr|unit)|/ ?(конт|cntr)'
BOX = re.compile(r'[A-ZАВСЕНКМОРТХУ]{3}[UJZ][ -]?\d{6}[ -]?\d')
DAYS = r'(?:сут|дн|ден|day)'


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


def tables(docs):
    """Таблицы с весом, местами и тарой по строкам: [{file, line, rows, boxes, sums, same}]. Строки «итого» не складываются."""
    out = []
    for name, text in docs:
        head, table = None, None
        for line in [*text.split('\n'), '']:
            cells = _cells(line)
            kinds = [next((k for k, rx in KINDS.items() if re.search(rx, low(c)) and not re.search(WITH_BOX, low(c))), None) for c in cells]
            if len(cells) > 1 and any(kinds) and not re.search(r'\d', re.sub(r'(20|40|45)(?=\D|$)', '', line)):
                head, table = (kinds, cells), None
                continue
            if head and len(cells) == len(head[0]) and not re.match(r'\W*(итог|всего|total|сумма)', low(' '.join(cells)).strip()):
                values = {}
                for kind, title, c in zip(*head, cells):
                    if kind and kind not in values and re.fullmatch(NUMBER, c.strip()):
                        unit = low(title)
                        n = amount(c, bool(re.search(TONS, unit)))
                        values[kind] = n * 1000 if kind != 'places' and n < 60 and not re.search(TONS + r'|кг|kg', unit) else n
                if values:
                    if not table:
                        table = {'file': name, 'line': ' | '.join(head[1]), 'rows': [], 'boxes': 0}
                        out.append(table)
                    table['rows'].append(values)
                    table['boxes'] += bool(BOX.search(line))
                    continue
            if cells and head and not re.match(r'\W*(итог|всего|total|сумма)', low(' '.join(cells)).strip()):
                head = None
            elif not cells:
                head = None
    for t in out:
        every = [k for k in KINDS if all(k in r for r in t['rows'])]
        t['sums'] = {k: amount(str(round(sum(r[k] for r in t['rows']), 3))) for k in every if k != 'tare_kg'}
        t['same'] = {k: t['rows'][0][k] for k in every if len({r[k] for r in t['rows']}) == 1}
    return out


def loads(docs):
    """Загрузка одного контейнера, если она названа словами: {поле: (число, файл, строка)}. with_box: вес вместе с тарой."""
    out = {}
    for name, text in docs:
        for line in text.split('\n'):
            t = low(line)
            if not re.search(EACH, t) or re.search(r'мешк\w* по|(?<!до)ставк|стоимост|руб', t) and not re.search(NET + '|' + GROSS, t):
                continue
            kinds = [(m, kind) for kind, rx in (('net_kg', NET), ('gross_kg', GROSS), ('tare_kg', TARE)) for m in re.finditer(rx, t)]
            weight = rf'(?<![\d.,])({NUMBER})\s*(кг|kgs?|{TONS})'
            ahead = kinds and re.search(weight + r'\.?\s*$', t[:min(kinds, key=lambda x: x[0].start())[0].start()])  # «26 тонн нетто, 27 тонн брутто»: число стоит перед словом
            for m, kind in kinds:
                w = re.search(weight + r'\.?\s*$', t[:m.start()]) if ahead else re.match(rf'[^\d|;]{{0,45}}?{weight}', t[m.end():])
                if w:
                    between = '' if ahead else m[0] + w[0][:w.start(1)]
                    key = 'with_box' if kind == 'gross_kg' and re.search(WITH_BOX, between) else kind
                    out.setdefault(key, (amount(w[1], not w[2].startswith('к')), name, line))
            if m := re.search(rf'(\d[\d ]*)\s*(\w+\s+)?({PLACES})', t):
                out.setdefault('places', (amount(m[1].strip()), name, line))
    return out


def transit(docs):
    """(от, до, файл, строка): сколько суток груз в пути"""
    for name, text in docs:
        for line in text.split('\n'):
            t = low(line)
            m = re.search(rf'(?:транзит\w*|в пути|срок\w* (?:доставки|перевозки|транспортировки)|врем\w+ в пути|transit)[^\n.;|]{{0,50}}?(\d{{1,3}})(?:\s*[-–—]\s*(\d{{1,3}}))?\s*(?:календарн\w+ |рабоч\w+ )?{DAYS}', t) \
                or re.search(rf'(\d{{1,3}})(?:\s*[-–—]\s*(\d{{1,3}}))?\s*(?:календарн\w+ )?{DAYS}\w*\s+(?:в пути|транзит)', t)
            if m:
                return int(m[1]), int(m[2] or m[1]), name, line
    return None


def paragraphs(text):
    """PDF режет предложение на строки. Здесь оно снова одно, чтобы «каждый контейнер» и его вес оказались рядом."""
    out = []
    for line in text.split('\n'):
        last = out[-1] if out else ''
        if len(last) > 45 and ' | ' not in last + line and (re.search(r'(^|\s)(г|ул|д|пр|пер|наб|обл|пос|стр|корп|офис|им)\.$|[,-]$', last) or re.search(r'[^.;:!?]$', last) and re.match(r'[а-яёa-z0-9(«"]', line)):
            out[-1] = last + ('' if last.endswith('-') else ' ') + line
        else:
            out.append(line)
    return '\n'.join(out)


SUM = rf'(?<![\d№/.-])({NUMBER})(?![\d/]|\s*(?:%|кг|т\b|сут|дн|шт|фут|мест))'
SIZE = r'(20|40|45)\s*(?:-?\s*(?:ти|х)?\s*фут|ф\b|hc|hq|dc|dv|gp|ft|[\'’])|(?:на|за|контейнера?|конт\.?) (20|40|45)(?=\D)'
DEAD = r'прежн|не применя|утрат|отмен|ранее|прекращ|простой|простоя|хранени|штраф|пен[яи]'
HEADING = re.compile(r'^\W*(договор|дополнительное соглашение|доп\. ?соглашение|приложение|протокол|спецификация|соглашение|заявка|счет)\b[^\n]{0,120}?\bот\s+(\d{1,2}\.\d{1,2}\.\d{4})', re.I)


def feet(text):
    return {a or b for a, b in re.findall(SIZE, low(text))}


def rates(docs):
    """Все ставки из документов с условиями: [{sum, file, line, date, title, sizes, empty, dead, text}]. Дата и название берутся из заголовка договора, приложения или соглашения."""
    out = []
    for name, text in docs:
        title, when, column, route = '', None, None, ''
        for line in text.split('\n'):
            t, cells = low(line), _cells(line)
            if m := HEADING.match(t):
                title, when, route = re.split(r'\s+к договору|\s+о ставк', line.strip())[0][:120], to_date(m[2]), ''
            if not cells and re.search('маршрут', t):
                route = line
            if len(cells) > 1 and any(re.search('(?<!до)ставк|стоимост|цена|тариф', low(c)) for c in cells) and not re.search(r'\d{4}', re.sub(' ', '', line)):
                column = next(i for i, c in enumerate(cells) if re.search('(?<!до)ставк|стоимост|цена|тариф', low(c)))
                continue
            item = lambda n, s, about, sizes, empty, dead: {'sum': n, 'file': name, 'line': line, 'date': when, 'title': title, 'sizes': sizes, 'empty': empty, 'dead': dead, 'about': about + ' ' + (route if 'маршрут' not in t else '')}
            if column is not None and len(cells) > column:
                if re.fullmatch(NUMBER + r'(\s*(руб\w*\.?|₽))?', cells[column]) and amount(re.match(NUMBER, cells[column])[0]) >= 5000:
                    out.append(item(amount(re.match(NUMBER, cells[column])[0]), line, line, feet(line), 'порожн' in t, False))
                continue
            column = None if cells or not line.strip() else column
            if not re.search(r'(?<!до)ставк|стоимост|вознагражд|цена|тариф|руб', t) or not re.search(r'руб|₽', t):
                continue
            for part in re.split(r'(?<=[.;])\s+(?=[А-ЯЁA-Z\d])', line):
                p, before = low(part), 0
                hits = [m for m in re.finditer(SUM, p) if amount(m[1]) >= 5000 and not re.search(r'(№|от|до|с) ?$', p[:m.start()]) and not re.match(r'\d{4}$', m[1]) or re.match(r'\s*(руб|₽)', p[m.end():])]
                sizes, empty = set(), None
                for i, m in enumerate(hits):
                    end = hits[i + 1].start() if i + 1 < len(hits) else len(p)
                    head, tail = p[before:m.start()], p[m.end():end]
                    sizes = feet(head) or sizes or feet(tail)
                    empty = True if 'порожн' in head else False if re.search('груж|гружен', head) else empty
                    dead = bool(re.search(DEAD, head[-60:]) or re.search('не применя|утрачива|отмен', tail[:60]))
                    out.append(item(amount(m[1]), part, part, sizes or feet(p), empty, dead))
                    before = m.end()
    return out


COUNT = {w: n for n, words in enumerate(('один одного', 'два двух две', 'три трех', 'четыре четырех', 'пять пяти', 'шесть шести', 'семь семи', 'восемь восьми', 'девять девяти', 'десять десяти',
                                         'одиннадцать', 'двенадцать двенадцати'), 1) for w in words.split()}
SOME = r'(\d{1,3}|' + '|'.join(COUNT) + ')'


def boxes(docs):
    """Сколько контейнеров, если это сказано словами или как «4х40HC»: (число, файл, строка) или None, когда в документах названы разные числа."""
    out = {}
    for name, text in docs:
        about = re.search('контейнер', low(text))
        for line in text.split('\n'):
            t = low(line)
            if re.search('(?<!до)ставк|стоимост|руб', t):
                continue
            for m in [*re.finditer(rf'(?<![\w№./-]){SOME}\s*(?:шт\.?\s*)?[xх×*]\s*(?:20|40|45)(?!\d)', t),
                      *re.finditer(rf'(?<![\w№./-]){SOME}\s*(?:\([^)]*\)\s*)?(?:(?:-?(?:ти|х)\s*)?(?:20|40|45)[\s-]*(?:ф\w*|hc|hq)?\s*)?(?:порожн\w+\s+|груж\w+\s+)?контейнер', t),
                      *(re.finditer(rf'количеств\w*[^\d|]{{0,30}}\|?\s*{SOME}\s*(?:единиц|ед\b|шт)', t) if about else ())]:
                if re.search(r'№\s*$', t[:m.start()]):
                    continue
                n = int(m[1]) if m[1].isdigit() else COUNT[m[1]]
                if n > 1 or not re.search(r'(за|в|на|с|для|вес|тара)\s*$', t[:m.start()]) and not re.search(EACH, t):
                    out.setdefault(n, (n, name, line))
    return next(iter(out.values())) if len(out) == 1 else None


def packages(docs):
    """Сколько мест во всей партии, если это сказано словами: «250 рулонов»."""
    out = {}
    for name, text in docs:
        for line in text.split('\n'):
            t = low(line)
            if re.search(EACH + '|(?<!до)ставк|руб', t):
                continue
            for m in re.finditer(rf'(?<![\d.,/-])(\d{{1,3}}(?: \d{{3}})+|\d+)\s+(?!кг|т\b)(?:[а-яa-z]+\s+)?(?:{PLACES})', t):
                out.setdefault(amount(m[1]), (amount(m[1]), name, line))
    return next(iter(out.values())) if len(out) == 1 else None


MONTH = r'(январ|феврал|март|апрел|ма[йяе]|июн|июл|август|сентябр|октябр|ноябр|декабр)[а-я]*'
YEAR = r'(?:\s*(\d{4})(?!\d))?'
TO = r'\s*(?:г\w*\.?\s*)?(?:по|до|[-–—])\s*'
NUMERIC = r'(\d{1,2})[./](\d{1,2})(?:[./](\d{4}|\d{2}))?(?!\d|[./]\d)'
PERIODS = [  # в скобках: какие группы это день, месяц, год начала и конца
    (re.compile(NUMERIC + TO + NUMERIC), (1, 2, 3, 4, 5, 6)),
    (re.compile(r'(\d{4})-(\d{2})-(\d{2})\s*(?:to|по|[-–—])\s*(\d{4})-(\d{2})-(\d{2})'), (3, 2, 1, 6, 5, 4)),
    (re.compile(rf'(\d{{1,2}})\s*[-–—]\s*{NUMERIC}'), (1, 3, 4, 2, 3, 4)),
    (re.compile(rf'(\d{{1,2}})\s+{MONTH}{YEAR}{TO}(\d{{1,2}})\s+{MONTH}{YEAR}'), (1, 2, 3, 4, 5, 6)),
    (re.compile(rf'(\d{{1,2}}){TO}(\d{{1,2}})\s+{MONTH}{YEAR}'), (1, 3, 4, 2, 3, 4)),
    (re.compile(rf'{MONTH}{YEAR}[^.;|\d]{{0,20}}(\d{{1,2}}){TO}(\d{{1,2}})\s+числ'), (3, 1, 2, 4, 1, 2)),
    (re.compile(rf'(\d{{1,2}})\s+{MONTH}{YEAR}'), (1, 2, 3, 1, 2, 3)),
    (re.compile(r'(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)'), (3, 2, 1, 3, 2, 1)),
    (re.compile(NUMERIC), (1, 2, 3, 1, 2, 3))]
READY = r'готов|отгруз|погруз|вывоз|вывез|подач|загрузк|забра|отправк|ready|loading|shipment'
ARRIVE = r'достав|прибы|привез|deliver|arriv'


def written(text):
    """Дата самого документа: по ней видно год, если в тексте только день и месяц."""
    m = re.search(r'\b(?:от|дата|date|dated)\b\W{0,4}(\d{1,2}\.\d{1,2}\.\d{4}|\d{4}-\d{2}-\d{2})', low(text))
    return to_date(m[1]) if m else None


def _parts(line):
    """Предложения, а в таблице пары «название | значение»."""
    t = re.sub(r'(?<=\d)\s*(г|года?)\.', ' г', low(line))
    out = ['']
    for cell in t.split(' | '):
        if re.search(r'\d', out[-1]) and not re.search(r'\d', cell):
            out.append('')
        out[-1] += ' | ' * bool(out[-1]) + cell
    return [x for part in out for x in re.split(r'(?:(?<=[а-яa-z»)])|(?<=\d{4}))[.;]\s+', part)]


def _about(part, words):
    """В одном предложении бывает и срок готовности, и срок доставки. Остаётся только кусок с датами, который относится к нужному слову."""
    marks = sorted([(m.start(), m.end(), rx) for rx in (READY, ARRIVE) for m in re.finditer(rx, part)])
    if words not in (READY, ARRIVE) or len({rx for *_, rx in marks}) < 2:
        return part
    dated = lambda s: any(rx.search(s) for rx, _ in PERIODS)
    out, before = [], dated(part[:marks[0][0]])  # «10 марта вывоз, 25 марта прибытие»: дата стоит перед словом
    for i, (start, end, rx) in enumerate(marks):
        if rx == words:
            piece = part[marks[i - 1][1] if i else 0:start] if before else part[start:next((s for s, _, other in marks[i + 1:] if other != rx), len(part))]
            out += [piece] if dated(piece) else []
    return out[0] if out else ''


def periods(docs, words):
    """Сроки рядом с нужными словами: [(с, по, файл, строка, взят ли год из даты документа)]. «до 5 марта» это (None, дата)."""
    out = []
    for name, text in docs:
        when = written(text)
        for line in text.split('\n'):
            for part in _parts(line):
                if not re.search(words, part) or re.search('(?<!до)ставк|руб', part) or not (part := _about(part, words)):
                    continue
                for rx, groups in PERIODS:
                    m = next((m for m in rx.finditer(part) if not re.search(r'(\bот|№\s*\S*)\s*$', part[:m.start()])), None)
                    if m:
                        break
                else:
                    continue
                days, guessed = [], False
                for d, mon, y in (groups[:3], groups[3:]):
                    month = int(m[mon]) if m[mon].isdigit() else next(i for i, x in enumerate(MONTHS, 1) if m[mon].startswith(x))
                    year = m[y] or m[groups[5]]
                    guessed = guessed or not year
                    try:
                        if year:
                            days.append(date(int(year) + (2000 if len(year) == 2 else 0), month, int(m[d])))
                        elif when:
                            day = date(when.year, month, int(m[d]))
                            days.append(day if (when - day).days < 60 else day.replace(year=when.year + 1))
                    except ValueError:
                        pass
                if len(days) == 2 and days[0] <= days[1]:
                    limit = days[0] == days[1] and re.search(r'(\bдо|не позднее|не позже|\bк)\W*$', part[:m.start()])
                    out.append((None if limit else days[0], days[1], name, line, guessed))
    return out


STATION = r"[А-ЯЁA-Z][\w'’.]*(?:[ -][А-ЯЁA-Z][\w'’]*|-\d{1,2}(?!\d))*(?:\s*\([^)]{1,20}\))?"
CHAIN = re.compile(rf'{STATION}(?:\s+[-–—]\s+{STATION})+')


def routes(docs):
    """Маршруты, записанные станциями через тире: [([станции], файл, строка)]"""
    out = []
    for name, text in docs:
        table = False
        for line in text.split('\n'):
            table = bool(_cells(line)) and (table or 'маршрут' in low(line))
            if table or re.search('маршрут|route', low(line)):
                for m in CHAIN.finditer(line):
                    out.append(([re.sub('^(?:Маршрут\\w*|По|От)\\s+', '', x).strip(' .') for x in re.split(r'\s+[-–—]\s+', m[0])], name, line))
    return out


FORM = r'(?:ООО|АО|ПАО|ЗАО|ОАО|ТОО|ИП|ОсОО|ЧП|ГУП|ФГУП|МУП)'
END = re.compile(r',? (?:именуем\w+|в лице|действующ\w+)|\s\(далее|\s\||;|\.\s+(?=[А-ЯЁA-Z])(?<!\bг\. )(?<!\bул\. )(?<!\bпр\. )(?<!\bпер\. )(?<!\bпос\. )(?<!\bст\. )(?<!\bд\. )(?<!\bобл\. )(?<!\bнаб\. )(?<!\bим\. )')
ADDRESS = re.compile(r',?\s*(?:(?:юр\w*\.? |почт\w* |факт\w* )?адрес|место нахождения)\b|,\s*(?=\d{6}\b)|,\s*(?=(?:г|обл|респ|пос|с)\. )|,\s*(?=[А-ЯЁ][а-яё]+(?:ская|ский|кая) (?:обл|край))', re.I)


def company(docs, name):
    """Реквизиты компании одной строкой, как в документе: (текст, файл, строка). Самая полная из найденных записей."""
    key = re.sub(r'[^а-яa-z0-9]', '', re.sub(rf'^\W*{FORM}\b', '', name.split(', ИНН')[0].split(', БИН')[0]).lower().replace('ё', 'е'))
    best = None
    for file, text in docs if len(key) > 3 else ():
        for line in text.split('\n'):
            bare = [(i, c) for i, c in enumerate(line.lower().replace('ё', 'е')) if re.match('[а-яa-z0-9]', c)]
            at = ''.join(c for _, c in bare).find(key)
            if at < 0:
                continue
            start, last = bare[at][0], bare[at + len(key) - 1][0]
            if form := re.search(rf'{FORM}\s*[«"“]?\s*$', line[:start]):
                start = form.start()
            tail = line[last + 1:]
            cut = END.search(tail)
            whole = line[start:last + 1] + (tail[:cut.start()] if cut else tail)[:400]
            whole = whole.strip().rstrip('.,;: ')
            score = sum(bool(re.search(rx, whole, re.I)) for rx in (r'ИНН|БИН|УНП', 'КПП', 'ОГРН', 'адрес|\\b\\d{6}\\b|\\bг\\. |ул\\. '))
            if score and (not best or score > best[0]):
                best = score, whole, file, line
    return best and best[1:]


LABELS = (('sender_name', r'(грузо)?отправитель( груза)?$|^shipper|^seller'), ('receiver_name', r'(грузо)?получатель( груза)?$|^consignee|^buyer'),
          ('sender_address', r'адрес( грузо)? ?отправителя|адрес (погрузки|приема)'), ('receiver_address', r'адрес( грузо)? ?получателя'),
          ('destination', r'пункт назначения|адрес (доставки|выгрузки|назначения)|куда доставить|место доставки'), ('cargo', r'(наименование )?груза?( .{0,20})?$|^description of goods'),
          ('route', r'маршрут( следования)?$'), ('origin', r'(страна )?происхождени[ея]( груза)?$|^country of origin'))


def labels(docs):
    """Подписанные ячейки таблиц и строки «Груз: …»: {поле: (значение, файл, строка)}. Если в документах несколько разных значений, поле пропускается."""
    out = {}
    for file, text in docs:
        lines = text.split('\n')
        for line, after in zip(lines, [*lines[1:], '']):
            cells = _cells(line) or [x.strip() for x in line.split(':', 1)]
            if len(cells) > 2 and len(_cells(after)) == len(cells) and not re.search(r'\d', line):  # заголовок таблицы
                continue
            who = ''
            for label, value in zip(cells, cells[1:]):
                t = low(label).strip(' :*')
                key = next((k for k, rx in LABELS if len(t) < 45 and re.search(rx, t)), None)
                if not key and who and re.fullmatch(r'(юр\w*\.? )?адрес', t):
                    key = who + '_address'
                if key in ('sender_name', 'receiver_name'):
                    who = key.split('_')[0]
                if key and value and len(value) < 300 and not re.search('|'.join(rx for _, rx in LABELS), low(value).strip(' :')):
                    out.setdefault(key, {}).setdefault(re.sub(r'\W', '', low(value)), (value.rstrip('. '), file, line))
    return {k: next(iter(v.values())) for k, v in out.items() if len(v) == 1}
