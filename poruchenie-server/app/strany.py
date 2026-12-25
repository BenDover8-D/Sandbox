"""Страны: названия, коды ОКСМ и как узнать страну по адресу, когда она в нём не названа."""
import difflib
import os
import re

COUNTRIES = {'россия': '643', 'российская федерация': '643', 'рф': '643', 'russia': '643', 'russian federation': '643',
             'китай': '156', 'кнр': '156', 'китайская народная республика': '156', 'china': '156', 'prc': '156', 'pr china': '156',
             'казахстан': '398', 'республика казахстан': '398', 'рк': '398', 'kazakhstan': '398', 'беларусь': '112', 'республика беларусь': '112', 'белоруссия': '112', 'belarus': '112',
             'узбекистан': '860', 'республика узбекистан': '860', 'uzbekistan': '860', 'кыргызстан': '417', 'киргизия': '417', 'kyrgyzstan': '417', 'монголия': '496', 'mongolia': '496',
             'таджикистан': '762', 'tajikistan': '762', 'туркменистан': '795', 'туркмения': '795', 'turkmenistan': '795', 'азербайджан': '031', 'azerbaijan': '031',
             'грузия': '268', 'georgia': '268', 'армения': '051', 'armenia': '051', 'турция': '792', 'turkey': '792', 'turkiye': '792', 'вьетнам': '704', 'vietnam': '704',
             'республика корея': '410', 'южная корея': '410', 'korea': '410', 'south korea': '410', 'япония': '392', 'japan': '392', 'германия': '276', 'germany': '276',
             'польша': '616', 'poland': '616', 'латвия': '428', 'latvia': '428', 'литва': '440', 'lithuania': '440', 'эстония': '233', 'estonia': '233', 'финляндия': '246', 'finland': '246',
             'корея': '410', 'republic of korea': '410', 'кндр': '408', 'индия': '356', 'india': '356', 'иран': '364', 'iran': '364', 'оаэ': '784', 'объединенные арабские эмираты': '784', 'uae': '784',
             'united arab emirates': '784', 'пакистан': '586', 'pakistan': '586', 'афганистан': '004', 'afghanistan': '004', 'индонезия': '360', 'indonesia': '360', 'малайзия': '458', 'malaysia': '458',
             'таиланд': '764', 'thailand': '764', 'сингапур': '702', 'singapore': '702', 'тайвань': '158', 'taiwan': '158', 'израиль': '376', 'israel': '376', 'египет': '818', 'egypt': '818',
             'италия': '380', 'italy': '380', 'франция': '250', 'france': '250', 'испания': '724', 'spain': '724', 'португалия': '620', 'portugal': '620', 'нидерланды': '528', 'голландия': '528', 'netherlands': '528',
             'бельгия': '056', 'belgium': '056', 'чехия': '203', 'czech republic': '203', 'czechia': '203', 'словакия': '703', 'slovakia': '703', 'венгрия': '348', 'hungary': '348', 'румыния': '642', 'romania': '642',
             'болгария': '100', 'bulgaria': '100', 'сербия': '688', 'serbia': '688', 'словения': '705', 'slovenia': '705', 'хорватия': '191', 'croatia': '191', 'греция': '300', 'greece': '300', 'австрия': '040', 'austria': '040',
             'швейцария': '756', 'switzerland': '756', 'швеция': '752', 'sweden': '752', 'норвегия': '578', 'norway': '578', 'дания': '208', 'denmark': '208', 'великобритания': '826', 'united kingdom': '826', 'great britain': '826',
             'сша': '840', 'usa': '840', 'united states': '840', 'канада': '124', 'canada': '124', 'мексика': '484', 'mexico': '484', 'бразилия': '076', 'brazil': '076', 'молдова': '498', 'moldova': '498', 'украина': '804', 'ukraine': '804',
             'саудовская аравия': '682', 'saudi arabia': '682', 'юар': '710', 'south africa': '710', 'австралия': '036', 'australia': '036'}
LETTERS = dict(zip('RU CN KZ BY UZ KG MN TJ TM AZ GE AM TR VN KR JP DE PL LV LT EE FI KP IN IR AE PK AF ID MY TH SG TW IL EG IT FR ES PT NL BE CZ SK HU RO BG RS SI HR GR AT CH SE NO DK GB US CA MX BR MD UA SA ZA AU'.split(),
                   '643 156 398 112 860 417 496 762 795 031 268 051 792 704 410 392 276 616 428 440 233 246 408 356 364 784 586 004 360 458 764 702 158 376 818 380 250 724 620 528 056 203 703 348 642 100 688 705 191 300 040 756 752 578 208 826 840 124 484 076 498 804 682 710 036'.split()))
TITLES = {}
for _name, _code in COUNTRIES.items():
    TITLES.setdefault(_code, _name[0].upper() + _name[1:])
TITLES['410'], TITLES['784'], TITLES['528'], TITLES['840'], TITLES['408'], TITLES['710'], TITLES['682'] = 'Республика Корея', 'Объединенные Арабские Эмираты', 'Нидерланды', 'США', 'КНДР', 'ЮАР', 'Саудовская Аравия'
STREET = re.compile(r'\b(?:ул|улица|пр|просп|проспект|пр-т|пер|переулок|ш|шоссе|бул|бульвар|б-р|наб|набережная|пл|площадь|проезд|туп|тупик)\b\.?\s+.*', re.I)
ROAD = re.compile(r'\b(?:street|str|st|road|rd|avenue|ave|lane|highway|hwy|boulevard|blvd|quay|bay|embankment)\b\.?', re.I)


def _forms(name):
    """«Китай» в любом падеже: Китая, Китаю. Глагол «грузит» при этом не Грузия."""
    if name.isascii() or len(name) < 5 or ' ' in name:
        return re.escape(name)
    if name[-1] == 'я':  # но не «индий» и «германий»
        return name[:-1] + '(?:я|ю|и|е|ей)'
    stem = re.sub('[айь]$', '', name)
    return stem + ('(?:[аяйьюиуе]|ей|ем|ой)' if stem != name else '(?:а|у|е|ом)?')


NAMED = {code: re.compile(r'(?<![a-zа-я])(?:' + '|'.join(_forms(n) for n, c in COUNTRIES.items() if c == code and n != 'рк') + r')(?![a-zа-я])') for code in TITLES}
# признаки страны в реквизитах
SIGNS = [('643', r'\b(инн|inn)\W{0,3}(\d{12}|\d{10})\b|\bкпп\W{0,3}\d{9}\b|\bогрн\b', 'по ИНН и КПП'), ('398', r'\b(бин|bin|иин)\W{0,3}\d{12}\b|\bтоо\b|\bтов\. с огр', 'по БИН или форме ТОО'),
         ('112', r'\bунп\W{0,3}\d{9}\b', 'по УНП'), ('417', r'\bосоо\b', 'по форме ОсОО'), ('156', r'[\u4e00-\u9fff]{4}', 'адрес написан иероглифами'), ('496', r'\bххк\b', 'по форме ХХК')]


RUB = r'(?:(?<![а-яa-z])руб(?!ер|ан|ил|аш)|₽)'  # рубли, но не трубы, рубероид и рубашки


NTH = r'(?:перв|втор|трет|четверт|пят|шест|седьм|восьм)(?:ый|ой|ий|ом|ем|ьем)'
ITEM = rf'\W*(?:(?:контейнер|ктк)\s*(?:№|#)?\s*\d{{1,2}}|(?:\d{{1,2}}(?:\s*-?\s*(?:й|ый|ой|ий))?|{NTH})\s+(?:контейнер|ктк))\s*(?:\([^)]*\)\s*)?[:.)–—,|-]'  # «1-й контейнер: …», «Контейнер № 2: …» это строка списка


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
ABROAD = dict(x.split('=') for x in ('haiphong=хайфон hanoi=ханой hochiminh=хошимин danang=дананг moscow=москва stpetersburg=санктпетербург saintpetersburg=санктпетербург busan=пусан pusan=пусан istanbul=стамбул tashkent=ташкент '
                                     'warsaw=варшава hamburg=гамбург duisburg=дуйсбург manzhouli=маньчжурия erenhot=эрэнхот erlian=эрлянь altynkol=алтынколь khorgos=хоргос horgos=хоргос alashankou=алашанькоу hongkong=гонконг bishkek=бишкек '
                                     'mumbai=мумбаи nhavasheva=наваш chennai=ченнаи laemchabang=лаемчабанг bangkok=бангкок jebelali=джебельали dubai=дубай').split())
LETTER = dict(zip('абвгдеёжзийклмнопрстуфхцчшщъыьэюя', 'a b v g d e e zh z i i k l m n o p r s t u f h c ch sh sh - i - e iu ia'.split()))


def alike(a, b):
    """Одно ли это место, если одно название латиницей, а другое по-русски: Selyatino и Селятино, Haiphong и Хайфон"""
    a, b = (re.sub(r'[\W_]+', '', re.sub(r'\(.*?\)', '', low(x))) for x in (a, b))
    if b.isascii():
        a, b = b, a
    if not a.isascii() or b.isascii() or min(len(a), len(b)) < 3:
        return False
    if known := CHINA.get(a) or ABROAD.get(a):
        return b.startswith(re.sub('[аеиойыьэюя-]+$', '', known.replace('-', ''))[:7])
    plain_ = lambda s: re.sub(r'(.)\1', r'\1', re.sub('y|j', 'i', s.replace('kh', 'h').replace('ts', 'c').replace('shch', 'sh').replace('ya', 'ia').replace('yu', 'iu').replace('ye', 'e').replace('ck', 'k').replace('x', 'ks')))
    a, b = plain_(a), plain_(''.join(LETTER.get(c, c) for c in b).replace('-', ''))
    return a[0] == b[0] and difflib.SequenceMatcher(None, a, b).ratio() >= 0.84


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
    for a, b in (('петропавловск-камчатский', 'камчатский край'), ('внутренняя монголия', 'китай'), ('внутренней монголии', 'китай'), ('inner mongolia', 'china'), ('p.r. china', 'china'), ("people's republic of china", 'china'), ('p.r.c.', 'prc'), ('p.r.c', 'prc')):
        text = text.replace(a, b)
    return text


def named(text):
    """Коды стран, которые в тексте названы прямо, по порядку."""
    text = plain(text)
    found = [(rx.search(text), c) for c, rx in NAMED.items()]
    return [c for _, c in sorted((m.start(), c) for m, c in found if m)]


# станции, по названию которых город не угадать: начало и конец маршрута по ним видны, а в адресах и названиях компаний это обычные слова
STOPS = {w: land for land, words in (('Россия', 'инская чемской силикатная придача блочная белый-раст тучково предпортовая лужская угловая мыс-астафьева камышта лена лена-восточная илецк илецк-1 аксарайская аксарайская-2 локоть красное кулунда озинки'),
                                     ('Казахстан', 'защита тобол кзыл-жар жинишке алтынколь достык')) for w in words.split()}


def stop(name):
    """Страна станции: «Инская» это Новосибирск, «Защита» это Усть-Каменогорск. '' если неизвестна"""
    word = re.sub(r'\s+', '-', re.sub(r'\s*\(.*|\s+(?:эксп|имп)\w*\.?$', '', low(name)).strip(' .'))
    return STOPS.get(word) or (country(name) or [''])[0]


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
