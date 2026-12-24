"""Сроки: когда груз готов, когда его ждут, сколько суток он в пути. Понимает «19–21 июля», «первая декада сентября», «до конца месяца мая», «June 7-9, 2027», «2027/8/3»."""
import calendar
import re
from datetime import date

from check import MONTHS, to_date
from strany import low

READY = r'готов|отгру[зж]|погру[зж]|грузи[мтл]|грузить|вывоз|вывез|подач|подад|загру[зж]к|загрузим|загружа|забра|забир|забер|отправк|отправля|отправим|отправлени|отда(?:ть|ст|дут|дим)|ready|loading|shipment|pick ?-?up|\betd\b'
ARRIVE = r'(?<!пре)достав|прибы|привез|привоз|приед|придет|срок\w* поставки|поставить|груз нужен|нуж[а-я]* (?:[а-я]+ ){0,3}(?:до|к) (?=\d|конц|начал)|успеть|deliver|arriv|\beta\b'
DAYS = r'(?:сут|дн|ден|day)'
MONTH = r'(январ|феврал|март|апрел|ма[йяе]|июн|июл|август|сентябр|октябр|ноябр|декабр)[а-я]*'
YEAR = r'(?:\s*(\d{4})(?!\d))?'
TO = r'\s*(?:г\w*\.?\s*)?(?:по|до|[-–—])\s*'
NUMERIC = r'(\d{1,2})[./](\d{1,2})(?:[./](\d{4}|\d{2}))?(?!\d|[./]\d)'
PERIODS = [  # в скобках: какие группы это день, месяц, год начала и конца
    (re.compile(NUMERIC + TO + NUMERIC), (1, 2, 3, 4, 5, 6)),
    (re.compile(rf'(\d{{1,2}})\s*[-–—]\s*{NUMERIC}'), (1, 3, 4, 2, 3, 4)),
    (re.compile(rf'(\d{{1,2}})\s+{MONTH}{YEAR}{TO}(\d{{1,2}})\s+{MONTH}{YEAR}'), (1, 2, 3, 4, 5, 6)),
    (re.compile(rf'(\d{{1,2}}){TO}(\d{{1,2}})\s+{MONTH}{YEAR}'), (1, 3, 4, 2, 3, 4)),
    (re.compile(rf'{MONTH}{YEAR}[^.;|\d]{{0,20}}(\d{{1,2}}){TO}(\d{{1,2}})\s+числ'), (3, 1, 2, 4, 1, 2)),
    (re.compile(rf'(\d{{1,2}})\s+{MONTH}{YEAR}'), (1, 2, 3, 1, 2, 3)),
    (re.compile(NUMERIC), (1, 2, 3, 1, 2, 3))]
CASES = 'января февраля марта апреля мая июня июля августа сентября октября ноября декабря'.split()
ENGLISH = r'\b(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\b\.?'
TH = r'(?:st|nd|rd|th)?'
PARTS = (  # часть месяца: первый и последний день, 0 это конец месяца
    (r'(?:перв\w+|1-?[яй]?|i) декад\w*', 1, 10), (r'(?:втор\w+|2-?[яй]?|ii) декад\w*', 11, 20), (r'(?:трет\w+|последн\w+|3-?[яй]?|iii) декад\w*', 21, 0), (r'перв\w+ половин\w*', 1, 15), (r'втор\w+ половин\w*', 16, 0),
    (r'перв\w+ недел\w*', 1, 7), (r'последн\w+ недел\w*', -6, 0), (r'начал[оеау]', 1, 10), (r'середин\w*', 11, 20), (r'кон(?:ец|це|ца|цу)', 21, 0), (r'течени[еи]', 1, 0))
FIX = re.compile(r'поправк|уточнен|уточняем|перенос|перенест|сдвига|изменил|изменени[яе] (?:к|по|в) (?:заяв|пись)|исправ|вместо|теперь|а не \d|correction|revised|instead of')


def _month(word):
    return next(i for i, x in enumerate(MONTHS, 1) if word.startswith(x))


def plain(text):
    """Даты, записанные по-разному, приводятся к виду «7-9 июня 2027» или «03.08.2027». Буквы становятся строчными."""
    t = low(text)
    t = re.sub(r'(?<!\d)(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})(?!\d)日?', lambda m: f'{int(m[3]):02}.{int(m[2]):02}.{m[1]}' if 1990 < int(m[1]) < 2100 and 0 < int(m[2]) < 13 else m[0], t)
    t = re.sub(r'[«"“](\d{1,2})[»"”](?=\s+[а-я])|(?<!\d)(\d{1,2})-?(?:го|ого|е|ое|му|ому)\b(?=\s+(?:по|до|[а-я]{3,8}\b))', lambda m: m[1] or m[2], t)
    if re.search(ENGLISH, t):
        ru = lambda word: CASES['jan feb mar apr may jun jul aug sep oct nov dec'.split().index(word[:3])]
        year = lambda y: f' {y if len(y) == 4 else "20" + y}' if y else ''
        t = re.sub(rf'(?<!\d)(\d{{1,2}}){TH}\s*(?:[-–—]|to|and|till)\s*(\d{{1,2}}){TH}[\s-]+(?:of\s+)?{ENGLISH},?(?:[\s-]*(\d{{4}})(?!\d))?', lambda m: f'{m[1]}-{m[2]} {ru(m[3])}{year(m[4])}', t)
        t = re.sub(rf'(?<!\d)(\d{{1,2}}){TH}[\s-]+(?:of\s+)?{ENGLISH},?(?:[\s-]*(\d{{4}}|\d{{2}})(?![\d:]))?', lambda m: f'{m[1]} {ru(m[2])}{year(m[3])}', t)
        t = re.sub(rf'{ENGLISH}\s*(\d{{1,2}}){TH}(?:\s*(?:[-–—]|to|and|till)\s*(\d{{1,2}}){TH})?(?!\d),?(?:\s*(\d{{4}})(?!\d))?', lambda m: f'{m[2]}{"-" + m[3] if m[3] else ""} {ru(m[1])}{year(m[4])}', t)
    if 'числ' not in t:
        for rx, first, last in PARTS:
            def days(m, first=first, last=last):
                end = calendar.monthrange(int(m[3] or 2027), _month(m[2]))[1]
                a, b = (first if first > 0 else end + first), last or end
                return (f'до {1 if "начал" in m[0] else 15 if "середин" in m[0] else b} {CASES[_month(m[2]) - 1]}' if m[1] else f'{a}-{b} {CASES[_month(m[2]) - 1]}') + (f' {m[3]}' if m[3] else '')
            t = re.sub(rf'(?<![а-яa-z\d])((?:до|к|не позднее|не позже)\s+)?(?:{rx})\s+(?:месяца\s+)?{MONTH}{YEAR}', days, t)
    return t


def written(text):
    """Дата самого документа: по ней видно год, если в тексте только день и месяц."""
    out = []
    for line in plain(text[:3000]).split('\n')[:25]:
        for m in re.finditer(rf'(?<![\d.,/])(?:{NUMERIC}|(\d{{1,2}})\s+{MONTH}\s*(\d{{4}}))(?!\d)', line):
            before = line[max(0, m.start() - 80):m.start()]
            if (m[3] or m[6]) and not re.search(r'договор|contract|устав|доверенност|agreement', before):
                try:
                    day = date(int(m[3]) + (2000 if len(m[3]) == 2 else 0), int(m[2]), int(m[1])) if m[3] else date(int(m[6]), _month(m[5]), int(m[4]))
                except ValueError:
                    continue
                named = re.search(r'\b(?:от|дата|date|dated|когда|отправлено|sent)\b\W{0,4}$', before)
                if named or not re.search(f'{READY}|{ARRIVE}|действ|до |по ', line):
                    out.append((not named, day))
    return min(out, key=lambda x: x[0])[1] if out else None


def _pieces(line):
    """Предложения, а в таблице пары «название | значение»."""
    line = re.sub(r'^\W*(?:\d|1\d)(?:\.\d){1,3}\.?(?=\s+[^\W\d])|^\W*(?:\d|1\d)(?:\.\d{1,2}){1,3}\.(?=\s+[^\W\d])', '', line)  # «2.4. Клиент обязан» это номер пункта, а не дата
    t = re.sub(r'(?<=\d)\s*(г|года?)\.', ' г', plain(line))
    out = ['']
    for cell in t.split(' | '):
        if re.search(r'\d', out[-1]) and not re.search(r'\d', cell):
            out.append('')
        out[-1] += ' | ' * bool(out[-1]) + cell
    return [x for part in out for x in re.split(r'(?:(?<=[а-яa-z»)])|(?<=\d{4}))[.;!]\s+', part)]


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
            for part in _pieces(line):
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
                    month = int(m[mon]) if m[mon].isdigit() else _month(m[mon])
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
                    limit = days[0] == days[1] and re.search(r'(\bдо|не позднее|не позже|\bк|\bby|until|before|later than)\W*$', part[:m.start()])
                    out.append((None if limit else days[0], days[1], name, line, guessed))
    return out


def transit(docs):
    """(от, до, файл, строка): сколько суток груз в пути"""
    for name, text in docs:
        for line in text.split('\n'):
            t = low(line)
            m = re.search(rf'(?:транзит\w*|в пути|срок\w* (?:доставки|перевозки|транспортировки)|врем\w+ в пути|transit)[^\n.;|]{{0,50}}?(\d{{1,3}})(?:\s*[-–—]\s*(\d{{1,3}}))?\s*(?:\([^)]*\)\s*)?(?:календарн\w+ |рабоч\w+ )?{DAYS}', t) \
                or re.search(rf'(\d{{1,3}})(?:\s*[-–—]\s*(\d{{1,3}}))?\s*(?:календарн\w+ )?{DAYS}\w*\s+(?:в пути|транзит)', t)
            if m:
                return int(m[1]), int(m[2] or m[1]), name, line
    return None


def corrections(docs):
    """Поправки к заявке: [(имя, текст)]. Это часть переписки после слов «поправка», «уточнение», «вместо». Сказанное в них важнее того, что было раньше."""
    out = []
    for name, text in docs:
        lines = text.split('\n')
        at = next((i for i, x in enumerate(lines) if FIX.search(low(x))), None)
        if at is not None and not re.search(r'именуем|предмет договора|реквизиты|(?m:^\W*(?:договор|приложение|дополнительное соглашение|протокол|спецификация)\b)', low(text)):
            when = written(text)
            out.append((when or date.min, name, (f'Дата: {when:%d.%m.%Y}\n' if when else '') + '\n'.join(lines[at:])))
    return [(name, text) for _, name, text in sorted(out, key=lambda x: x[0], reverse=True)]


def span(text, when=None):
    """За какие дни действует условие: «для отправок с 01.06 по 31.08.2027», «на сентябрь 2027», «до 31.12.2027» → (с, по) или None. when: дата документа, по ней виден год."""
    t = plain(text)

    def day(d, mon, y):
        mon = int(mon) if mon.isdigit() else _month(mon)
        try:
            if y:
                return date(int(y) + (2000 if len(y) == 2 else 0), mon, int(d))
            return when and (x if (when - (x := date(when.year, mon, int(d)))).days < 60 else x.replace(year=when.year + 1))
        except ValueError:
            return None
    one = rf'(\d{{1,2}})(?:\s+(?={MONTH})|[./](?=\d))(\d{{1,2}}|[а-я]+)(?:[./\s]+(\d{{4}}|\d{{2}}(?![\d.])))?(?!\d)'
    if m := re.search(rf'\bс\s+{one}(?:\s*г\w*\.?)?\s*(?:по|до|[-–—])\s*{one}', t):
        g = [x for x in m.groups()]
        d1, m1, y1, d2, m2, y2 = [x for i, x in enumerate(g) if i not in (1, 5)]
        a, b = day(d1, m1, y1 or y2), day(d2, m2, y2 or y1)
        return (a, b) if a and b and a <= b else None
    if m := re.search(rf'\b(с|после|от даты|начиная с|до|по|не позднее)\s+{one}', t):
        d = day(m[2], m[4], m[5])
        return d and ((None, d) if m[1] in ('до', 'по', 'не позднее') else (d, None))
    if m := re.search(rf'(?:\b(?:на|в|во|за)|отправо?к\w*|отгрузо?к\w*|период\w*|месяц\w*)\s+{MONTH}{YEAR}', t):
        mon = _month(m[1])
        y = int(m[2]) if m[2] else when and (when.year + (mon < when.month - 2))
        return y and (date(y, mon, 1), date(y, mon, calendar.monthrange(y, mon)[1]))
    return None
