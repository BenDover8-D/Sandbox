"""Страны: названия, коды ОКСМ и как узнать страну по адресу, когда она в нём не названа."""
import os
import re

COUNTRIES = {'россия': '643', 'российская федерация': '643', 'рф': '643', 'russia': '643', 'russian federation': '643',
             'китай': '156', 'кнр': '156', 'китайская народная республика': '156', 'china': '156', 'prc': '156', 'pr china': '156',
             'казахстан': '398', 'республика казахстан': '398', 'рк': '398', 'kazakhstan': '398', 'беларусь': '112', 'республика беларусь': '112', 'белоруссия': '112', 'belarus': '112',
             'узбекистан': '860', 'республика узбекистан': '860', 'uzbekistan': '860', 'кыргызстан': '417', 'киргизия': '417', 'kyrgyzstan': '417', 'монголия': '496', 'mongolia': '496',
             'таджикистан': '762', 'tajikistan': '762', 'туркменистан': '795', 'туркмения': '795', 'turkmenistan': '795', 'азербайджан': '031', 'azerbaijan': '031',
             'грузия': '268', 'georgia': '268', 'армения': '051', 'armenia': '051', 'турция': '792', 'turkey': '792', 'turkiye': '792', 'вьетнам': '704', 'vietnam': '704',
             'республика корея': '410', 'южная корея': '410', 'korea': '410', 'south korea': '410', 'япония': '392', 'japan': '392', 'германия': '276', 'germany': '276',
             'польша': '616', 'poland': '616', 'латвия': '428', 'latvia': '428', 'литва': '440', 'lithuania': '440', 'эстония': '233', 'estonia': '233', 'финляндия': '246', 'finland': '246'}
TITLES = {}
for _name, _code in COUNTRIES.items():
    TITLES.setdefault(_code, _name[0].upper() + _name[1:])
TITLES['410'] = 'Республика Корея'
STREET = re.compile(r'\b(?:ул|улица|пр|просп|проспект|пр-т|пер|переулок|ш|шоссе|бул|бульвар|б-р|наб|набережная|пл|площадь|проезд|туп|тупик)\b\.?\s+.*', re.I)
ROAD = re.compile(r'\b(?:street|str|st|road|rd|avenue|ave|lane|highway|hwy|boulevard|blvd|quay|bay|embankment)\b\.?', re.I)


def _forms(name):
    """«Китай» в любом падеже: Китая, Китаю. Глагол «грузит» при этом не Грузия."""
    if name.isascii() or len(name) < 5 or ' ' in name:
        return re.escape(name)
    stem = re.sub('[аяйь]$', '', name)
    return stem + ('(?:[аяйьюиуе]|ей|ем|ой)' if stem != name else '(?:а|у|е|ом)?')


NAMED = {code: re.compile(r'(?<![a-zа-я])(?:' + '|'.join(_forms(n) for n, c in COUNTRIES.items() if c == code and n != 'рк') + r')(?![a-zа-я])') for code in TITLES}
# признаки страны в реквизитах
SIGNS = [('643', r'\b(инн|inn)\W{0,3}(\d{12}|\d{10})\b|\bкпп\W{0,3}\d{9}\b|\bогрн\b', 'по ИНН и КПП'), ('398', r'\b(бин|bin|иин)\W{0,3}\d{12}\b|\bтоо\b|\bтов\. с огр', 'по БИН или форме ТОО'),
         ('112', r'\bунп\W{0,3}\d{9}\b', 'по УНП'), ('417', r'\bосоо\b', 'по форме ОсОО'), ('156', r'[\u4e00-\u9fff]{4}', 'адрес написан иероглифами'), ('496', r'\bххк\b', 'по форме ХХК')]


def low(s):
    return s.lower().replace('ё', 'е')


def _cities():
    exact, stems, china = {}, {}, []
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'goroda.txt'), encoding='utf-8') as f:
        for line in f:
            if line.strip() and line[0] != '#':
                country, _, names = line.partition(':')
                if country == 'Китай':
                    china.append(names.split())
                for n in names.split():
                    if len(n) <= 4 or n.isascii() or n.endswith(('ская', 'цкая')):
                        exact[n] = country
                    else:
                        stems[re.sub('[аеиойыьэюя]$', '', n)] = (country, n)
    return exact, stems, dict(zip(china[1], china[0]))


EXACT, STEMS, CHINA = _cities()  # CHINA: латинское название города к русскому


def addresses(text):
    """Текст без названий улиц: «ул. Минская» бывает и в Москве."""
    out = []
    for part in re.split(r'([,;\n])', text):
        part, last = STREET.sub(' ', part), None
        for last in ROAD.finditer(part):
            pass
        out.append(' ' + part[last.end():] if last else part)
    return ''.join(out)


def cities(text):
    """Знакомые города по порядку: (страна, слово в тексте, название)."""
    text = addresses(low(text).replace("xi'an", 'xian').replace("xi’an", 'xian').replace('hong kong', 'hongkong').replace('ho chi minh', 'hanoi'))
    for w in re.findall('[a-zа-я]+(?:-[a-zа-я]+)*', text):
        for part in dict.fromkeys((w, *w.split('-'))):
            if part in EXACT and not part.endswith(('ская', 'цкая')):
                yield EXACT[part], part, part
            if re.search('(ск|цк)(ий|ая|ое|ие|ого|ой|ую|ом)$', part):
                continue
            for cut in range(min(3, max(0, len(part) - 4)) + 1):
                found = STEMS.get(part[:len(part) - cut])
                if found and len(part) <= len(found[1]) + 2:
                    yield found[0], part, found[1]
                    break


def city(text):
    """(страна, слово) по первой знакомой области или городу."""
    t = addresses(low(text))
    if m := re.search(r'([а-я]+[сц]к)(ая|ой|ую) обл|[а-я]+ский край\b', t):
        if not m[1] or m[1] + 'ая' in EXACT:
            return EXACT[m[1] + 'ая'] if m[1] else 'Россия', m[0] + ('асть' if m[1] else '')
    return next(((c, w) for c, w, _ in cities(text)), None)


def plain(text):
    text = low(text)
    for a, b in (('внутренняя монголия', 'китай'), ('внутренней монголии', 'китай'), ('inner mongolia', 'china'), ('p.r. china', 'china'), ("people's republic of china", 'china'), ('p.r.c.', 'prc'), ('p.r.c', 'prc')):
        text = text.replace(a, b)
    return text


def named(text):
    """Коды стран, которые в тексте названы прямо, по порядку."""
    text = plain(text)
    found = [(rx.search(text), c) for c, rx in NAMED.items()]
    return [c for _, c in sorted((m.start(), c) for m, c in found if m)]


def country(text):
    """(страна, почему) или None"""
    text = plain(text)
    if codes := named(addresses(text)):
        return TITLES[codes[0]], 'названа в адресе'
    if place := city(text):
        return TITLES[COUNTRIES[place[0].lower()]], 'по адресу: ' + place[1][0].upper() + place[1][1:]
    for code, rx, why in SIGNS:
        if re.search(rx, text):
            return TITLES[code], why
    return None
