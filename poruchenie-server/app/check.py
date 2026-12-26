"""Сверяет ответ ИИ с документами. Место в документе ищет программа, а не ИИ, поэтому оно не бывает выдуманным."""
import re
from datetime import date

import opechatki
import tovary
from fields import COUNTRY, DATES, DIGITS, FIELDS, NAMES, NUMBERS
from strany import COUNTRIES, LETTERS, RUB, TITLES, country, low, named

MONTHS = ['январ', 'феврал', 'март', 'апрел', 'ма', 'июн', 'июл', 'август', 'сентябр', 'октябр', 'ноябр', 'декабр']
# слова, рядом с которыми число действительно означает это поле
NEAR = {'places': r'(?<!в)мест|кип|рулон|пакет|паллет|поддон|короб|ящик|боч|бэг|мешк|ctns|cartons|cases|packages|pkgs|pallets', 'net_kg': r'нетто|n\.? ?w\b|\bnet\b|без (?:уч[её]та )?упаковк',
        'gross_kg': r'брутто|g\.? ?w\b|\bgross\b|(?:с уч[её]том|вместе с|с) упаковк', 'containers': r'контейнер|сороков|двадцатк|количество|кол-во|\d\s?[xх×*]\s?(20|40|45)|container', 'tare_kg': r'тар[аы]|собственн\w+ (вес|масс)|\btare\b', 'rate': r'ставк|стоимост|руб|цена'}


_LABELS = [(re.compile(rf'(?i)(?<!\w)(?:{a})(?=(?:\s*(?:no\.?|№|number|code))?[^\w\n]{{0,5}}(?:{b})(?!\d))'), c) for a, b, c in (
    (r'[iи][nнh][nнh](?=\s*/\s*[kк][pпр][pпр])', r'/\s*\w{3}[^\w\n]{0,5}\d{10}', 'ИНН'), (r'(?<=ИНН/)[kк][pпр][pпр]|(?<=ИНН / )[kк][pпр][pпр]', r'\d{10}\s*/\s*\d{9}', 'КПП'),
    (r'[iи][nнh][nнh]', r'\d{12}|\d{10}', 'ИНН'), (r'[kк][pпр][pпр]', r'\d{9}', 'КПП'), ('ogrnip', r'\d{15}', 'ОГРНИП'), ('ogrn', r'\d{13}', 'ОГРН'),
    ('bin', r'\d{12}', 'БИН'), ('unp', r'\d{9}', 'УНП'), ('okpo', r'\d{8}|\d{10}', 'ОКПО'))]


def labels(text):
    """«INN 9900103037» в инвойсе это ИНН. Меняется только подпись, после которой стоит номер нужной длины."""
    for rx, russian in _LABELS:
        text = rx.sub(russian, text)
    return text


NUMERALS = {w: n for n, words in (
    (1, 'один одна одно одного одной одному одном одним одну'), (2, 'два две двух двум двумя'), (3, 'три трех трем тремя'), (4, 'четыре четырех четырем'), (5, 'пять пяти пятью'), (6, 'шесть шести шестью'), (7, 'семь семи семью'),
    (8, 'восемь восьми'), (9, 'девять девяти'), (10, 'десять десяти'), (11, 'одиннадцать одиннадцати'), (12, 'двенадцать двенадцати'), (13, 'тринадцать тринадцати'), (14, 'четырнадцать четырнадцати'), (15, 'пятнадцать пятнадцати'),
    (16, 'шестнадцать шестнадцати'), (17, 'семнадцать семнадцати'), (18, 'восемнадцать восемнадцати'), (19, 'девятнадцать девятнадцати'), (20, 'двадцать двадцати'), (30, 'тридцать тридцати'), (40, 'сорок сорока'), (50, 'пятьдесят пятидесяти'),
    (60, 'шестьдесят шестидесяти'), (70, 'семьдесят семидесяти'), (80, 'восемьдесят восьмидесяти'), (90, 'девяносто девяноста'), (100, 'сто ста'), (200, 'двести двухсот'), (300, 'триста трехсот'), (400, 'четыреста четырехсот'),
    (500, 'пятьсот пятисот'), (600, 'шестьсот шестисот'), (700, 'семьсот семисот'), (800, 'восемьсот восьмисот'), (900, 'девятьсот девятисот')) for w in words.split()}
THINGS = r'(?:(?:[а-я]+(?:ых|их|ые|ие|ым|им|ой|ую|ая)\s+)?(?:мест|меш(?:к|ок)|рулон|пал+ет|поддон|короб|ящик|боч(?:к|ек)|барабан|биг-?\s?бэг|пач(?:к|ек)|пакет|кип(?!р)|связ(?:к|ок)|бухт|бобин|канистр|шт\b|штук|единиц|контейнер|ктк\b|сороков|двадцат(?:ок|к))|тонн|т\b|кг\b|килограмм)'
_WORDS = re.compile(rf'(?<![а-яa-z\d-])((?:(?:{"|".join(sorted(NUMERALS, key=len, reverse=True))}|тысяч[аиу]?)\s+)+)(?={THINGS})')


_HALF = re.compile(rf'(?<![а-яa-z\d-])((?:(?:{"|".join(sorted(NUMERALS, key=len, reverse=True))})\s+)+|\d+\s+)с\s+половиной\s+(?={THINGS})')


def digits(t):
    """«двадцать две паллеты по полторы тонны» это «22 паллеты по 1,5 тонны». «В одном контейнере», «одной связки» остаются словами: там сказано, чьё число. t: строка маленькими буквами"""
    def number(m):
        total = part = 0
        for w in m[1].split():
            total, part = (total + (part or 1) * 1000, 0) if w.startswith('тысяч') else (total, part + NUMERALS[w])
        return m[0] if total + part == 1 and not re.match(r'тонн|т\b|кг|килограмм', t[m.end():]) else f'{total + part} '
    t = re.sub(rf'(?<![\d.,])(\d{{1,3}}(?:[.,]\d)?)\s*(?:тыс(?:\b\.?|яч[аи]?))\s*(?={THINGS})', lambda m: f'{round(float(m[1].replace(",", ".")) * 1000)} ', t)
    t = re.sub(r'(?<![а-я])по (?=тонне\b)', 'по 1 ', t)
    t = _HALF.sub(lambda m: f'{sum(int(w) if w.isdigit() else NUMERALS[w] for w in m[1].split())},5 ', t)  # «двадцать четыре с половиной тонны»
    t = re.sub(r'(?<![а-я])пол-?\s?(?=тонны)', '0,5 ', re.sub(r'(?<![а-я])полтор[аы]\s+(?=тонн|т\b)|(?<![а-я])полутора\s+(?=тонн)', '1,5 ', t))
    return _WORDS.sub(number, t)


def squash(s):
    return re.sub(r'[\W_]+', '', s.lower().replace('ё', 'е'))


def to_date(s):
    m = re.fullmatch(r'(\d{1,2})[./-](\d{1,2})[./-](\d{4})', s.strip())
    try:
        d = date(int(m[3]), int(m[2]), int(m[1])) if m else date.fromisoformat(s.strip())
        return d if 1900 <= d.year < 3000 else None
    except ValueError:
        return None


def to_number(s):
    s = re.sub(r'(?i)\s*(кг|руб(лей|\.)?|шт\.?|₽)\s*$', '', str(s).strip())
    s = re.sub(r'[\s\u00a0\u202f]', '', s)
    if re.fullmatch(r'\d{1,3}(,\d{3})+(\.\d+)?', s) and not re.fullmatch(r'\d+,\d{3}', s):
        s = s.replace(',', '')
    s = s.replace(',', '.')
    if not re.fullmatch(r'\d{1,15}(\.\d+)?', s):  # длиннее бывают только номера счетов
        return None
    v = float(s)
    return int(v) if v.is_integer() else v


def numbers_in(text):
    found = set()
    for m in re.finditer(r'(?<![\d.,])(?:\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?:[.,]\d+)?(?!\d)', text):
        n = to_number(m[0])
        if n is not None:
            found.add(float(n))
        for part in re.split(r'[ \u00a0\u202f]', m[0]):  # «5 100 000»: 5 мест и 100 000 кг
            if part.isdigit():
                found.add(float(part))
    for m in re.finditer(r'(?<![\d.,/-])[1-9]\d{0,2}(?:,\d{3})+(?![\d,])|(?<![\d.,/-])[1-9]\d{0,2}(?:\.\d{3})+(?![\d.])', text):  # «14,880 KGS» по-английски это 14 880, бывает и «14.880 кг»
        found.add(float(re.sub('[.,]', '', m[0])))
    return found


def number_in(n, text):
    """Есть ли число в строке, в том числе в тоннах или тысячах рублей: 26 500 как «26,5 т»."""
    return float(n) in numbers_in(text) or n >= 1000 and n / 1000 in numbers_in(text) and bool(re.search(r'(?<![а-яa-z])(т|t|тн|тонн\w*|тыс\w*|mt|tons?|tonnes?)(?![а-яa-z])', text, re.I))


def date_in(d, text):
    t = text.lower()
    for m in re.finditer(r'(\d{1,2})[./-](\d{1,2})(?:[./-](\d{2,4}))?', t):
        if (int(m[1]), int(m[2])) == (d.day, d.month) and (not m[3] or int(m[3]) % 100 == d.year % 100):
            return True
    return d.isoformat() in t or bool(re.search(rf'(?<!\d)0?{d.day}(?!\d)', t) and MONTHS[d.month - 1] in t)


def date_of_paper(d, line):
    """Дата в строке это дата самого документа, а не срок перевозки."""
    t = re.sub(rf'(?:\bот|№\s*\S+|\b(?:дата|date|dated|sent|отправлено|когда)\b(?:\s*(?:документа|письма|заявки|договора|составления))?\s*[:|]?)\s*[«"]?\s*0?{d.day}[»"]?(?:[./-]0?{d.month}|\s+{MONTHS[d.month - 1]}[а-я]*)[./\s-]*(?:{d.year}|{d.year % 100:02})?', ' ', line.lower())
    return t != line.lower() and not date_in(d, t)


MISREAD = str.maketrans('OОоoQDЗзБбlI|!ВSТ', '00000033661111857')


THING = {'places': r'\s*(?:кг|kgs?\b|тн?\b|тонн|руб|₽|м3|м³|куб)', 'rate': rf'\s*(?:кг|kgs?\b|тн?\b|тонн|м3|м³|куб|{NEAR["places"]})'}  # числа с такими словами к этому полю не относятся


def torn(key, value, docs):
    """ИИ иногда обрывает число: «2» вместо «2 230 кг». Возвращает целое число из строки, где стоит нужное слово: (число, файл, строка) или None."""
    near, hits = NEAR[key] + (r'|\d\s*(?:шт|pcs)' if key == 'places' else ''), {}
    for name, text in docs if value.isdigit() and len(value) < 4 else ():
        for line in re.sub(r'(?<=\d)\n(?=\d{3}(?!\d))', ' ', text).split('\n'):  # число бывает разорвано концом строки
            if re.search(near, line, re.I):
                whole = re.findall(r'(?<![\d.,])(?:\d{1,3}(?:[ \u00a0\u202f,]\d{3})+|\d+)(?!\d)', line)
                if value in whole:
                    return None
                alien = [re.sub(r'\D', '', m[1]) for m in re.finditer(r'(?<![\d.,])(\d{1,3}(?:[ \u00a0\u202f,]\d{3})+)(?=(.{0,12}))', line) if re.match(THING.get(key, rf'\s*(?:руб|₽|м3|м³|куб|{NEAR["places"]})'), m[2], re.I)]  # 34 места это не начало «34 100 кг»
                hits.update({re.sub(r'\D', '', x): (name, line) for x in whole if re.match(value + r'\D', x) and re.sub(r'\D', '', x) not in alien})
    return (int(next(iter(hits))), *next(iter(hits.values()))) if len(hits) == 1 else None


def misread(value, docs):
    """Похожее число в скане, где распознавание спутало один-два знака: (файл, строка) или None."""
    n = len(value)
    for name, text in docs if value.isdigit() and n > 3 else ():
        for line in text.split('\n'):
            s = re.sub(r'(?<=\d)[ \u00a0](?=\d)', '', line.translate(MISREAD))
            for m in re.finditer(rf'(?<!\d)\d{{{n}}}(?!\d)', s):
                if sum(a != b for a, b in zip(m[0], value)) <= (1 if n < 9 else 2):
                    return name, line
    return None


def _slip(a, b):
    """Одна неверная, лишняя, пропущенная или переставленная буква. Другое окончание («фанера», «фанеру») это не ошибка."""
    if len(a) == len(b):
        off = [i for i in range(len(a)) if a[i] != b[i]]
        return len(off) == 1 and (off[0] < len(a) - 1 or not {a[-1], b[-1]} & set('аеиоуыэюяйьaeiouy')) or len(off) == 2 and off[1] == off[0] + 1 < len(a) - 1 and a[off[0]] == b[off[1]] and a[off[1]] == b[off[0]]
    a, b = sorted((a, b), key=len)
    return len(b) - len(a) == 1 and any(b[:i] + b[i + 1:] == a for i in range(1, len(b) - 1))


def spelled(value, docs):
    """ИИ ошибся в букве: «кирпир огнеупорный, код 6902209900». Значение, как оно написано в документе, или None."""
    text = ' '.join(t for _, t in docs)
    words, out = {low(w): w for w in re.findall('[А-ЯЁа-яёA-Za-z-]{5,}', text)}, value
    for w in re.findall('[А-ЯЁа-яёA-Za-z-]{5,}', value) if len(value.split()) > 1 else ():
        if low(w) not in words:
            near = [x for x in words if x[0] == low(w)[0] and _slip(low(w), x)]
            if len(near) != 1 or country(w) and not country(near[0]):  # «Воронеж» у ИИ, а в скане «Воронех»: ошибся не ИИ
                return None
            out = out.replace(w, near[0].capitalize() if w[1:].islower() and w[0].isupper() else near[0] if w.islower() else words[near[0]])
    return out if out != value and squash(out) in squash(text) else None


def locate(key, value, docs):
    """(файл, строка, уверенно ли) или None. docs: [(имя, текст)]"""
    if key == 'empty':
        for n, t in docs:
            for line in t.split('\n'):
                if re.search(r'порожн', line, re.I):
                    return n, line, value == 'Да'
        return None if value == 'Да' else (docs[0][0], 'слова «порожние» в документах нет', True)
    if key in COUNTRY:
        code = COUNTRIES.get(value.lower())
        hits = [(n, line) for n, t in docs for line in t.split('\n') if (code in named(line) if code else squash(value)[:6] in squash(line))]
        near = {'sender_country': r'отправител|погрузк|поставщик|seller|shipper|sender', 'receiver_country': r'получател|consignee|buyer|receiver', 'origin': r'происхожд|origin|made in'}[key]
        sure = [h for h in hits if re.search(near, h[1], re.I)]
        return (*sure[0], True) if sure else (*hits[0], False) if hits else None
    weak = None
    for n, t in docs:
        for line in t.split('\n'):
            if key in DATES:
                ok = date_in(to_date(value), line)
                if ok and key not in ('date', 'number') and date_of_paper(to_date(value), line):  # «Приложение № 8 от 01.10.2027», «Дата: 01.10.2027»
                    weak, ok = weak or (n, line, False), False
            elif key in NUMBERS:
                ok = number_in(to_number(value), line) or number_in(to_number(value), digits(low(line)))
                tail = key == 'places' and re.fullmatch(r'\d{3}', value) and not re.search(rf'(?<![\d.,])(?<!\d[ \u00a0\u202f]){value}(?!\d)', line)  # «500» из «1 500 мешков»
                if ok and (tail or not re.search(NEAR[key], line, re.I)):
                    weak, ok = weak or (n, line, False), False
            elif key in DIGITS:
                ok = value in re.sub(r'(?<=\d)[ \u00a0](?=\d)', '', line) or key in ('tnved', 'gng') and value in re.sub(r'(?<=\d)[ \u00a0.](?=\d)', '', line)  # «8429.51.99»
            else:
                ok = squash(value) in squash(line)
            if ok:
                return n, line, True
    if weak or key in DATES + NUMBERS + DIGITS:
        return weak
    words = [squash(w) for w in value.split() if squash(w)]
    for n, t in docs:  # длинное значение могло быть разбито на строки или собрано из нескольких мест одного файла
        whole = squash(t)
        if squash(value) in whole or words and all(w in whole for w in words):
            line = max(t.split('\n'), key=lambda x: sum(w in squash(x) for w in words))
            return n, line, squash(value) in whole
    return None


def normal(key, raw):
    """Приводит значение к виду для поручения. None: записать нельзя."""
    raw = ' '.join(str(raw).split())
    if key in DATES:
        d = to_date(raw)
        return d.strftime('%d.%m.%Y') if d else None
    if key in NUMBERS:
        n = to_number(raw)
        return None if n is None else str(n)
    if key in DIGITS:
        return re.sub(r'\D', '', raw) or None
    if key == 'empty':
        return 'Да' if raw.lower().startswith('да') else 'Нет'
    if key in COUNTRY:
        return TITLES.get(COUNTRIES.get(low(raw).replace('.', '').strip()) or LETTERS.get(raw.strip(' .').upper()), raw)  # «PRC», «CN»
    if raw.count('«') > raw.count('»'):  # ИИ иногда закрывает «кавычку другим знаком"
        raw = re.sub(r'(«[^»"]*)"', r'\1»', raw)
    return raw


def fields(answer, docs):
    """{код: {value, status, file, line, note}}; status: ok, check, missing"""
    out = {}
    for key in FIELDS:
        raw = str(answer.get(key) or '').strip()
        if not raw or squash(raw) in ('', 'нет', 'пусто', 'неуказано', 'ненайдено') and key != 'empty':
            out[key] = {'value': '', 'status': 'missing', 'file': '', 'line': '', 'note': ''}
            continue
        value = normal(key, raw)
        if value is None:
            out[key] = {'value': '', 'status': 'missing', 'file': '', 'line': '', 'note': f'ИИ ответил «{raw[:80]}», это не подходит'}
            continue
        if key in ('places', 'net_kg', 'gross_kg', 'tare_kg', 'rate') and (full := torn(key, value, docs)):
            value = str(full[0])
        place = locate(key, value, docs)
        if not place and key not in DATES + NUMBERS + DIGITS + COUNTRY + ('empty',) and (right := spelled(value, docs)):
            place = locate(key, right, docs)
            if key == 'cargo' and any(x != y and not tovary.known(y) and (tovary.known(x) or opechatki.odd(y) and not opechatki.odd(x)) for x, y in zip(re.findall(r'[^\W\d_]+', value), re.findall(r'[^\W\d_]+', right))):  # «ткпнь полиэфирная» в письме это опечатка, а ИИ написал верно
                out[key] = {'value': value, 'status': 'check', 'file': place[0] if place else '', 'line': place[1].strip()[:300] if place else '', 'note': f'в документе написано «{right[:80]}»: сверьте'}
                continue
            value = right
        if key in ('number', 'date') and not (place and re.search('поручени', place[1], re.I)):
            # номер и дату заявки или договора ИИ принимает за номер и дату поручения
            out[key] = {'value': '', 'status': 'missing', 'file': '', 'line': '', 'note': 'в документах не указано, впишите сами'}
            continue
        if key == 'rate' and place and other_rates(value, docs):
            place = (*place[:2], False)
        note = 'в документах есть и другие ставки, сверьте' if key == 'rate' else 'похожее место есть, сверьте'
        if key == 'receiver_address' and place and re.search('доставить|доставк|назначени', place[1], re.I) and not re.search('получател', place[1], re.I):
            place, note = (*place[:2], False), 'похоже на пункт назначения, сверьте с адресом получателя'
        if place:
            file, line, sure = place
            out[key] = {'value': value, 'status': 'ok' if sure else 'check', 'file': file, 'line': line.strip()[:300], 'note': '' if sure else note}
        else:
            out[key] = {'value': value, 'status': 'check', 'file': '', 'line': '', 'note': 'в документах такого нет, сверьте обязательно'}
    if not out['sender_country']['value'] and out['sender_inn']['status'] == 'ok' and len(out['sender_inn']['value']) == 10:
        out['sender_country'] = {**out['sender_inn'], 'value': 'Россия', 'status': 'check', 'note': 'в документах страна не названа, определена по ИНН из 10 цифр'}
    return out


def container_ok(s):
    abc = '0123456789A?BCDEFGHIJK?LMNOPQRSTU?VWXYZ'
    return bool(re.fullmatch(r'[A-Z]{4}[0-9]{7}', s)) and sum(abc.index(c) * 2 ** i for i, c in enumerate(s[:10])) % 11 % 10 == int(s[10])


LOOKALIKE = str.maketrans('АВСЕНКМОРТХУ', 'ABCEHKMOPTXY')


def containers(docs):
    """Номера ищет программа, без ИИ: 4 буквы и 7 цифр."""
    out = {}
    for _, text in docs:
        for line in text.split('\n'):
            found = list(re.finditer(r'(?<![A-ZА-Я])([A-ZАВСЕНКМОРТХУ]{3}[UJZ])[ -]?(\d{6})[ -]?(\d)(?!\d)', line))
            for m in found:
                if re.search(r'(?:коносамент|накладн|смгс|букинг|брон[ьи]|booking|waybill|bill of lading|\bb/?l)\w*\W{0,4}(?:№|no\b\.?|number)?\W{0,4}$', line[:m.start()].lower()):  # «Коносамент № MEDU1234567» это не контейнер
                    continue
                number = m[1].translate(LOOKALIKE) + m[2] + m[3]
                rest = line[m.end():]
                kg = [n for n in (to_number(x) for x in re.findall(r'\d{1,3}(?:[ \u00a0]\d{3})+|\d+(?:[.,]\d+)?', rest))
                      if n and 500 <= n <= 40000]
                weight = str(kg[0]) if len(found) == 1 and len(kg) == 1 else ''
                if not out.get(number):
                    out[number] = weight
    return [{'number': n, 'cargo_kg': w} for n, w in out.items()]


def inn_ok(s):
    def digit(k):
        return sum(a * int(b) for a, b in zip(k, s)) % 11 % 10
    if not re.fullmatch('[0-9]+', s):
        return False
    if len(s) == 10:
        return digit([2, 4, 10, 3, 5, 9, 4, 6, 8]) == int(s[9])
    if len(s) == 12:
        return digit([7, 2, 4, 10, 3, 5, 9, 4, 6, 8]) == int(s[10]) and digit([3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8]) == int(s[11])
    return False


def remarks(values, numbers):
    """Логические проверки уже заполненного поручения. values: {код: строка}"""
    out = []
    v = {k: str(values.get(k) or '').strip() for k in FIELDS}
    n = {k: to_number(v[k]) if v[k] else None for k in NUMBERS}
    d = {k: to_date(v[k]) if v[k] else None for k in DATES}
    out += [f'{NAMES[k]}: «{v[k]}» не похоже на число' for k in NUMBERS if v[k] and n[k] is None]
    out += [f'{NAMES[k]}: «{v[k]}» не похоже на дату' for k in DATES if v[k] and d[k] is None]
    for a, b, text in (('ready_from', 'ready_to', 'Готовность груза: первая дата позже второй'),
                       ('delivery_from', 'delivery_to', 'Доставка: первая дата позже второй'),
                       ('ready_to', 'delivery_from', 'Доставка начинается раньше, чем груз готов')):
        if d[a] and d[b] and d[a] > d[b]:
            out.append(text)
    if n['net_kg'] and n['gross_kg'] and n['net_kg'] > n['gross_kg']:
        out.append('Вес нетто больше веса брутто')
    if v['gng'] and v['tnved'] and v['gng'][:6] != v['tnved'][:6]:
        out.append(f'Коды ГНГ {v["gng"]} и ТН ВЭД {v["tnved"]} расходятся в первых 6 знаках')
    for who, title in (('sender', 'Грузоотправитель'), ('receiver', 'Грузополучатель')):
        real = country(v[f'{who}_address'])
        if real and v[f'{who}_country'] and COUNTRIES.get(v[f'{who}_country'].lower()) != COUNTRIES[real[0].lower()]:
            out.append(f'{title}: страна не совпадает с адресом')
    if v['forwarder_inn'] and not inn_ok(v['forwarder_inn']):
        out.append('ИНН экспедитора: контрольная цифра не сходится')
    if v['sender_inn'] and COUNTRIES.get(v['sender_country'].lower()) == '643' and not inn_ok(v['sender_inn']):
        out.append('ИНН грузоотправителя: контрольная цифра не сходится')
    bad = [c['number'] for c in numbers if not container_ok(c['number'])]
    if bad:
        out.append('Номера контейнеров с ошибкой в контрольной цифре: ' + ', '.join(bad[:10]) + (f' и ещё {len(bad) - 10}' if len(bad) > 10 else ''))
    if numbers and n['containers'] and len(numbers) != n['containers']:
        out.append(f'Номеров контейнеров найдено {len(numbers)}, а в поручении указано {v["containers"]}')
    kg = [to_number(c['cargo_kg']) for c in numbers if c.get('cargo_kg')]
    if numbers and len(kg) == len(numbers) and all(kg) and (n['net_kg'] or n['gross_kg']):
        if sum(kg) not in (n['net_kg'], n['gross_kg']):
            out.append(f'Сумма весов по контейнерам {sum(kg):,.0f} кг не равна весу партии'.replace(',', ' '))
    return out


def other_rates(value, docs):
    """Другие суммы рядом со словом «ставка» или «стоимость»: частая ошибка это ставка заказчика вместо ставки экспедитора."""
    mine, found = to_number(value) if value else None, []
    for name, text in docs:
        for line in text.split('\n'):
            if not re.search(r'ставк|стоимост', line, re.I) or not re.search(RUB, low(line)):
                continue
            for x in re.findall(r'\d{1,3}(?:[ \u00a0]\d{3})+(?!\d)|(?<![\d./-])\d{4,7}(?![\d./-])', line):
                n = to_number(x)
                if n and n != mine and 5000 <= n < 10_000_000 and (n, name) not in found:
                    found.append((n, name))
    if mine is None or not found:
        return []
    return ['Ставка: в документах есть и другие суммы: ' + ', '.join(f'{n:,} руб. ({f})'.replace(',', ' ', 1) if n < 1e6 else f'{n} руб. ({f})'
                                                                     for n, f in found[:4]) + '. Проверьте, что взята ставка экспедитора']
