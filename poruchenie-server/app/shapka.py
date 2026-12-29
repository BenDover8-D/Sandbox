"""Договор без ИИ: номер, дата, срок действия и вторая сторона, как они записаны в самом тексте. По ним проверяется ответ ИИ для «Списка договоров»."""
import re
from datetime import date

import sroki
from check import LOOKALIKE, squash
from pamyat import core
from spisok import number_key, similar
from strany import low

TOP = 3000  # номер, дата и стороны стоят в начале
TENS = {'двадцать': 20, 'тридцать': 30}
FIRST = {w[:-3] if w.endswith('ого') else w[:-3]: n for w, n in sroki.ORDINALS.items() if w.endswith(('ого', 'его'))}
NTH = '|'.join(sorted(FIRST, key=len, reverse=True))
RU, EN = sroki.MONTH, sroki.ENGLISH
Q = r'[«"“„»”\s_]*'
DATES = [(re.compile(rx), order) for rx, order in (  # в order: какая группа день, месяц, год
    (r'(?<![\d./-])(\d{1,2})\s?\.\s?(\d{1,2})\s?\.\s?(\d{4}|\d{2})(?!\d|\.\d)', (1, 2, 3)),
    (r'(?<![\d./-])(\d{1,2})[/-](\d{1,2})[/-](\d{4})(?!\d)', (1, 2, 3)),
    (r'(?<![\d./-])((?:19|20)\d\d)\s?[-./年]\s?(\d{1,2})\s?[-./月]\s?(\d{1,2})(?!\d)', (3, 2, 1)),
    (rf'(?<!\d)(\d{{1,2}}){Q}(?:-?(?:го|ого|е|ое))?[\s_]*{RU}[\s,_]*(\d{{4}})(?!\d)', (1, 2, 3)),
    (rf'(?<!\d)(\d{{1,2}})(?:st|nd|rd|th)?[\s-]+(?:day\s+)?(?:of\s+)?{EN}[\s,-]*(\d{{4}})(?!\d)', (1, 2, 3)),
    (rf'{EN}\s*(\d{{1,2}})(?:st|nd|rd|th)?\s*,?\s*(\d{{4}})(?!\d)', (2, 1, 3)))]
WORDED = re.compile(rf'(?<![а-я])(?:(двадцать|тридцать)\s+)?({NTH})(?:ое|ого|ье|ьего|его)\s+{RU}\s+две\s+тысячи\s+(?:(двадцать|тридцать)\s+)?({NTH})(?:ого|ьего|его)')
DEAL = r'(?:договор|контракт|соглашени[ея]|оферт[аы]|contract|agreement|合同|协议)'
POWER = r'доверенност|\bдов\.|устав|приказ|паспорт|лицензи|свидетельств|выдан|(?<!генеральный )полис|сертификат|рожден|attorney|charter|passport|articles of association|by-?laws|授权'
STAMP = r'регистрац|входящ|исходящ|\bвх\b|\bисх\b|утвержд|редакц|верси|распечат|согласован|сканирован|получен'  # отметки на бумаге, а не дата договора
OTHER = r'(?:\bк|\bпо|\bto|\bunder|дополнени\w+ к|изменени\w+ к)\s+(?:настоящ\w+\s+|the\s+|this\s+)?(?:договору|контракту|соглашению|contract|agreement)'
TILL = re.compile(r'(?:(?<![а-я])(?:до|по)|не позднее|\buntil|\btill|\bto|\bthrough|\bup to|不迟于|至|到|(?:окончани|истечени|истека)\w*[^.;\d]{0,40}|срок\w*\s+действия(?:\s+(?:договор|контракт|соглашени)\w*)?(?=\W*$)|expir\w+(?: date)?[^.;\d]{0,20}|\bend(?:s|ing)?(?: date)?(?: on)?)[\W_]{0,8}(?:24[:.]00\W{0,3}(?:часов\W{0,3})?)?$')
FROM = re.compile(r'(?:(?<![а-я])(?:с|со|начиная с)|\bfrom|\beffective(?: as of| from| on)?|\bsince|\bas of|вступает в силу|начал\w*(?: действия)?|自)[\W_]{0,8}$')
ABOUT = re.compile(r'срок|действ|в силе|вступа|valid|force|effect|term\b|termin|пролонг|продл|окончани|expir|период страхован|有效|期限')
RATES = re.compile(r'ставк|тариф|\bцен[аыу]|скидк|\brates?\b|\bprices?\b|оплат|payment|гаранти|приложени[ея] (?:№\s*\S+\s+)?действ')
AUTO = re.compile(r'(?:автоматическ\w*|automatically)(?:[\s|:,—–-]+\w+){0,4}?[\s|:,—–-]+(?:продл|пролонг|extend|renew|prolong|на|for)|автоматическ\w*[^;]{0,90}?\bпролонгац|automatic\b[^;]{0,90}?\b(?:extension|renewal|prolongation)|(?:продл|пролонг|extend|renew|prolong|extension|renewal)\w*(?:[\s|:,—–-]+(?!не\b|not\b)\w+){0,4}?[\s|:,—–-]+(?:автоматическ|automatic)|автопролонг|автопродл|auto-?(?:renew|extend)|'
                  r'(?:счита|призна)\w*(?:\s+\w+){0,2}?\s+(?:продл|пролонг)|(?:продлева|пролонгиру|продлит|пролонгируе)\w*ся(?:[\s,]+(?!не\b)\w+){0,5}?\s+(?:на|ежегодно|кажд)|ежегодно\s+(?:продл|пролонг)|(?:срок\w*|договор\w*|контракт\w*|соглашени\w*)(?:\s+\w+){0,4}?\s+(?:продл|пролонг)\w*\s+на|'
                  r'shall be (?:extended|renewed|prolonged) for|自动(?:延长|延期|续|顺延|展期)')
MAYBE = re.compile(r'мо(?:жет|гут) быть\s+(?:\w+\s+){0,2}(?:продл|пролонг)|(?<![а-я])не\s+(?:подлежит\s+|предусм\w+\s+)?(?:продл|пролонг)|(?:продлени|пролонгаци)\w*[^.;\n]{0,40}\s+не\s+(?:предусм|допуска|производ)|без\s+(?:права\s+)?(?:автоматическ\w+\s+)?(?:пролонг|продл)|по\s+(?:взаимному\s+|письменному\s+)?соглашению\s+(?:сторон|обеих)|'
                   r'(?:путем|оформля\w+)[^.;\n]{0,40}(?:дополнительн|соглашени)|\bmay be (?:extended|renewed)|\bnot be (?:automatically )?(?:extended|renewed)|no automatic')
ENDLESS = re.compile(r'(?:неопредел[её]?нн?ый|неограниченный)\s+срок|бессрочн|без ограничения срока|срок\w*(?: действия)?(?:\s+\w+){0,3}\s+не (?:ограничен|установлен)|indefinite|unlimited (?:period|term)|无固定期限')
NUMBER = re.compile(r'(?:№|#|\bn[oоeе°º]?(?![^\W\d_])|\bn(?=[а-я]{1,5}[-/]?\d)|\bnumber\b|\bnr\b|编号|\bномер(?: договора| контракта)?\b)[\s.:：|°º]{0,5}(?=[^\s|]*\d|\d|[\w/-]{1,6}\s?[-–—/]\s?\d)([\w][\w./\\–—-]*(?:\s?[-–—/]\s?(?!от\b|на\b|г\b|и\b|to\b|of\b|and\b)(?:\d[\w./-]*|\w{1,4})(?!\w))*)')
NOT_DEAL = re.compile(rf'(?:{POWER}|приложени|спецификаци|протокол|\bакт[а-я]?\b|annex|appendix|регистрац|вход|исход|\bвх\b|\bисх\b|счет|\bр/с|\bк/с|account|\bтел\b|телефон|офис|квартир|\bкв\b|\bстр\b|\bлист\b|page|вагон|контейнер|\bпункт|участ|\bинн\b|\bбин\b|\bогрн|\bкпп\b|\bбик\b)(?:(?!{DEAL})[^;|\n]){{0,45}}$')


def _day(d, m, y):
    try:
        d = date(int(y) + (2000 if len(str(y)) < 3 else 0), int(m), int(d))
        return d if 1990 < d.year < 2100 else None
    except ValueError:
        return None


def _month(word):
    return int(word) if word.isdigit() else sroki._month(word) if re.match('[а-я]', word) else 'jan feb mar apr may jun jul aug sep oct nov dec'.split().index(word[:3]) + 1


def days(t):
    """Все даты с годом в тексте из строчных букв: [(начало, конец, дата)]."""
    out = []
    for rx, order in DATES:
        out += [(m.start(), m.end(), d) for m in rx.finditer(t) if (d := _day(m[order[0]], _month(m[order[1]]), m[order[2]]))]
    for m in WORDED.finditer(t):
        n = lambda ten, one: TENS.get(ten, 0) + FIRST[one]
        if d := _day(n(m[1], m[2]), sroki._month(m[3]), 2000 + n(m[4], m[5])):
            out.append((m.start(), m.end(), d))
    found = []
    for x in sorted(out, key=lambda x: (x[0], -x[1])):
        if not found or x[0] >= found[-1][1]:
            found.append(x)
    return found


def roles(t):
    """[(начало, дата, роль)]: power это дата доверенности или устава, other это другой договор, end и start это срок, head это дата самого документа."""
    out, last = [], 0
    for a, b, d in days(t):
        before = t[max(last, a - 120):a]
        line = t[t.rfind('\n', 0, a) + 1:a] + t[b:].split('\n', 1)[0]
        role = 'power' if re.search(rf'(?:{POWER})(?:(?!именуем|заключил|сторон|{DEAL})[^;]){{0,70}}$', t[max(0, a - 120):a]) else 'stamp' if re.search(STAMP, line) and not re.search(DEAL, line) else 'other' if re.search(OTHER + r'[^;]{0,110}\b(?:от|dated|of)[\W_]{0,6}$', before) else \
            'end' if TILL.search(before) else 'start' if FROM.search(before) else 'head'
        out.append((a, d, role))
        last = b
    return out


def dates(t):
    """Дата самого договора: (возможные, лучшая или None). Лучшая стоит после номера, после слова «дата» или рядом с городом."""
    found = [(a, d) for a, d, role in roles(t) if role == 'head']
    top = [x for x in found if x[0] < TOP]
    best = [d for a, d in top if re.search(r'(?:\bот|\bdated|\bдата\w*[^.;\n]{0,25}|\bdate\w*(?: of [a-z ]{3,20})?|日期)\W{0,5}$', t[max(0, a - 45):a]) or re.search(r'(?:^|\n)[^\n]{0,60}(?:\bг\.|\bгород|\bс\.|\bпос\.)[^\n]{0,60}$|(?:^|\n)\W*$', t[max(0, a - 130):a])] or [d for _, d in top]
    if not best and found and len({d for _, d in found[-2:]}) == 1:  # дата стоит только у подписей
        best = [found[-1][1]]
    return {d for _, d in found}, best[0] if best else None


def numbers(raw):
    """Номер договора: (возможные, лучший или ''). Номера доверенностей, счетов и другого договора не подходят."""
    t, good, rest = low(raw), [], []
    for m in NUMBER.finditer(t[:TOP + 200]):
        before, value = t[max(0, m.start() - 130):m.start()], raw[m.start(1):m.end(1)].strip(' .,-–—/')
        if NOT_DEAL.search(before) or not re.search(r'\d', value):
            continue
        if re.search(OTHER + r'[^;]{0,110}$', before):
            rest.append(value)
        elif re.search(DEAL + r'(?!\w*у\b)[^;|]{0,125}$', before) or re.search(r'(?:^|\n)\W*$', before) or '编号' in m[0] or re.match(r'номер (?:договора|контракта)', m[0]):
            good.append(value)
        else:
            rest.append(value)
    if not good and (m := re.search(r'(?:^|\n)\W*' + DEAL + r'\s+((?=\S*\d)[\w./-]+)', t[:TOP])):  # «ДОГОВОР 118/26»
        good.append(raw[m.start(1):m.end(1)].strip(' .,-/'))
    return good + rest, good[0] if good else ''


def alien(value, raw):
    """Номер в тексте есть, но только у доверенности, счёта, ИНН или другого договора."""
    t, found = low(raw), False
    for m in re.finditer(r'(?<![\w])' + r'\W{0,3}'.join(map(re.escape, re.findall(r'\w+', low(value)))) + r'(?!\w)', t):
        before = t[max(0, m.start() - 130):m.start()]
        if not (NOT_DEAL.search(before) or re.search(OTHER + r'[^;]{0,110}$', before)):
            return False
        found = True
    return found


def bare(raw):
    """Начало договора без номеров, дат и города: остаётся его название."""
    t = raw[:TOP]
    for m in sorted([(m.start(), m.end()) for m in NUMBER.finditer(low(t))] + [(a, b) for a, b, _ in days(low(t))], reverse=True):
        t = t[:m[0]] + ' ' + t[m[1]:]
    return re.sub(r'(?:\b[Гг](?:ород|ОРОД)?\.?\s*|\b[Сс]\.\s*)[А-ЯЁ][А-ЯЁа-яё-]+(?:\s[А-ЯЁ][а-яё]+)?|\b(?i:от)\b(?=\s*(?:(?i:года?)|[Гг]\.|\s))|(?<=\s)[Гг](?:(?i:ода)|\.)?(?=\s)|-\s*\n\s*', ' ', t).replace('- ', '')


def smudged(value, best):
    """Номер в скане прочитан с ошибкой: «К7-2026/118» вместо «KZ-2026/118». Другие цифры это уже другой номер."""
    a, b = number_key(value), number_key(best)
    off = [(x, y) for x, y in zip(a, b) if x != y]
    return len(a) == len(b) and 0 < len(off) <= 2 and not any(x.isdigit() and y.isdigit() for x, y in off) and len(a) > 3


def ends(t):
    """До каких дат действует договор, по порядку."""
    return _ends(t) or ' | ' in t and _ends(columns(t)) or []


def _ends(t):
    out = []
    for a, d, role in roles(t):
        near = t[max(0, a - 220):a]
        cut = max((m.end() for m in re.finditer(r'[а-яa-z)»]{3}[.;]\s|\n\s*\n|\n\d{1,2}\.', near)), default=0)
        if role == 'end' and ABOUT.search(near[cut:]) and not RATES.search(near[cut:]) and d not in out:
            out.append(d)
    return out


def _clauses(t):
    """Предложения: строки PDF обрываются где попало, поэтому перенос строки это ещё не конец."""
    return [' '.join(x.split()) for x in re.split(r'(?<=[а-яa-z»"”)\d]{2})[.;](?=\s)|\n\s*\n|\n(?=\s*\d{1,2}(?:\.\d{1,2})*[.)]\s)|\n(?=[^\n|]{2,40}\|)', t)]


def columns(t):
    """Договор на двух языках в две колонки: сначала вся левая, потом вся правая."""
    out, left, right = [], [], []
    for line in [*t.split('\n'), '']:
        if line.count(' | ') == 1:
            a, b = line.split(' | ')
            left.append(a)
            right.append(b)
        else:
            out += [*left, *right, line]
            left, right = [], []
    return '\n'.join(out)


def extended(t):
    """Продлевается ли договор сам: («с автопролонгацией на год», предложение) или None."""
    for x in _clauses(t) + (_clauses(columns(t)) if ' | ' in t else []):
        if (m := AUTO.search(x)) and not MAYBE.search(x):
            near = x[max(0, m.start() - 60):m.end() + 160]
            year = re.search(r'\bгод\b|\bгода\b|ежегодн|календарн|\byear|annual|一年', near)
            same = re.search(r'(?:тот же|такой же|аналогичн\w+|прежний|the same)\s+(?:срок|период|term|period)', near)
            many = re.search(r'на\s+(?:каждые\s+)?(\d+|два|две|три|шесть)\s*(?:\([а-я]+\)\s*)?(год|лет|месяц\w*)', near)
            return 'с автопролонгацией' + (' на тот же срок' if same else f' на {many[1]} {many[2]}' if many and many[1] != '1' else ' на год' if year else ''), x
    return None


FORMS = r'(?:СП ООО|ООО|АО|ПАО|САО|ЗАО|ОАО|ТОО|ОсОО|ЧП|ГУП|ФГУП|МУП|УП)'
QUOTED = r'(?:«[^»]{2,90}»|"[^"]{2,90}"|“[^”]{2,90}”)'
PERSON = r'\bИП\s+[А-ЯЁ][а-яё-]+\s+(?:[А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]+|[А-ЯЁ]\.\s?[А-ЯЁ]\.?)'


def ours(name, company):
    """Это наша компания? Название бывает и латиницей, буквами по звучанию или похожими на вид. В настройке бывает и одно короткое слово: «Нлт» это и «НЛТ-Транс»."""
    import dogovor  # здесь, а не наверху: dogovor сам пользуется этим файлом
    from spisok import words
    parts = words(name.replace('-', ' '))
    for c in company.split(';'):
        if not (mine := words(c)):
            continue
        twin = re.sub(r'\b[АВСЕНКМОРТХУ]{2,5}\b', lambda m: m[0].translate(LOOKALIKE), c)
        if any(similar(name, x) for x in (c, c.lower().translate(dogovor.TRANSLIT), twin.lower().translate(dogovor.TRANSLIT))) or len(mine) == 1 and 1 < len(mine[0]) < 5 and mine[0] in parts[:1]:
            return True
    return False


def partners(raw, company, wide=False):
    """Названия второй стороны из начала договора, без нашей компании и банков. Второе название той же компании в скобках пропускается.
    wide: искать и там, где стоят реквизиты, и названия без кавычек или с кавычками, которые прочитаны с ошибкой."""
    import dogovor
    raw = raw[:TOP] + (' ' + raw[max(TOP, len(raw) - TOP):] if wide else '')
    text, out, last, second = dogovor.tidy('partner', ' '.join(raw.split())), {}, 0, set()
    if wide:
        text = re.sub(rf"\b({FORMS})\s*(?:<<|,,|''|[«\"“”„‘'»<*])+\s*([^«»\"“”„<>*,;()]{{2,60}}?)\s*(?:>>|''|[«\"“”„’'»>*])+", r'\1 «\2»', text)
        text = re.sub(rf'\b({FORMS})\s+((?:[А-ЯЁA-Z][\w-]+\s+){{0,3}}[А-ЯЁA-Z][\w-]+)(?=\s*(?:,|\(|именуем|в лице|ИНН|$))', r'\1 «\2»', text)
    text = re.sub(rf'({QUOTED})\s*,?\s*({FORMS})(?![\w-])(?!\s*[«"“])', r'\2 \1', text)  # «СтальКонтейнер», ООО
    for m in re.finditer(rf'\b{FORMS}\s*{QUOTED}|{PERSON}', text):
        alias, last = re.fullmatch(r'\s*\(?\s*(?:сокращ\w+\s*[–—-]?\s*)?', text[last:m.start()]) and last, m.end()
        surname = re.match(r'ИП\s+([\w-]+)', m[0])
        if alias:
            second.add(core(m[0]))
        elif core(m[0]) not in second and not re.search(r'(?i)\bбанк', m[0]) and not ours(m[0], company) and not (surname and any(x.startswith(f'ИП {surname[1]} ') for x in out.values())):
            out.setdefault(core(m[0]), m[0])
    if not out:
        for m in dogovor.LATIN.finditer(text):
            name = dogovor.ROLE.sub('', m[0]).strip(' ,')
            if core(name) and not re.search(r'(?i)\bbank', name) and not ours(name, company):
                out.setdefault(core(name), name)
    return list(out.values())
