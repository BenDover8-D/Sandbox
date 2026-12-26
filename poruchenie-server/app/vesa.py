"""Веса, места и контейнеры, сказанные словами: «в каждом контейнере 22 паллеты по 1 200 кг», «всего 66 мест, нетто 77,4 т». Главное здесь понять, чьё число: одного места, одного контейнера или всей партии."""
import re

from check import digits
from sroki import COUNT, latest
from strany import NTH, RUB, low

PLACES = (r'(?<!в)(?!(?<=на )месте)мест(?!н|о[а-я])|меш(?:к|ок)|кип(?!р|я)|рулон|пач[ек]|пакет|пал+ет|поддон|короб|упаковок|\bкарт(?:онов|оны)?\b\.?(?! \d)|ящик|боч(?:к|ек)|бэг|барабан|канистр|связ[ок]|бухт|бобин|\bкор\b|\bпал\b'
          r'|\bctns?\b|\bplts?\b|cartons|cases|packages|\bpkgs?\b|pallets|\bbags\b|drums|\brolls\b|bales|crates|bundles|\bcoils\b')
NET = r'нетто|\bn\.? ?w\b|\bnet\b|чист\w+ (?:вес|масс)\w*|(?:вес|масс)\w* чист\w+|\bчистый(?=\W{0,3}\d)|без (?:учета )?упаковк\w*(?=\W{0,3}(?:кг|т|тонн\w*)?\W{0,4}\d)'
GROSS, TARE = r'брутто|\bg\.? ?w\b|\bgross\b|\b(?:с учетом|вместе с|с) (?:(?:тар\w+ и )?упаковк\w*(?: и тар\w+)?|тар\w+ и упаковк\w*|обвязк\w*|пал+ет(?:ами|ой)|поддон(?:ами|ом)|мешк(?:ами|ом)|коробк(?:ами|ой)|ящик(?:ами|ом)|в[её]др(?:ами|ом)|бочк(?:ами|ой)|грузом)(?=\W{0,3}(?:кг|т|тонн\w*)?\W{0,4}\d)', r'\bтара|(?<!учетом )(?<!учета )(?<!включая )(?<!без )\bтары|\bтаре|собственн\w+ (вес|масс)|\btare\b'
KINDS = {'net_kg': NET, 'gross_kg': GROSS, 'places': PLACES, 'tare_kg': TARE}
WITH_BOX = r'(с|вместе с|включая|с учетом)\s+(тар(?!\w* и упаковк)|(?:вес\w* )?контейнер)|контейнер\w*\s+с\s+груз|гружен\w+\s+контейнер|\bvgm\b|incl\w* (tare|container)'
TONS = r'(?<![а-яa-z])(т|t|тн|тонн\w*|mt|tons?|tonnes?)(?![а-яa-z])'
NUMBER = r'\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d+)?|\d{1,3}(?:,\d{3})+(?:\.\d+)?(?!\d)|\d+(?:[.,]\d+)?'
INTEGER = r'\d{1,3}(?:[ \u00a0\u202f,]\d{3})+(?!\d)|\d+'
PIECE = rf'(?<![а-яa-z-])(?:[а-яa-z]+-)?(?:{PLACES})[а-яa-z]*'  # «биг-бэгов», «пачки», «cartons»
SINGLE = r'(?:мешок|рулон|пал+ета|поддон|коробка|ящик|бочка|барабан|биг-бэг|пачка|пакет|кипа|связка|бухта|бобина|канистра|pallet|bag|carton|drum|roll|bale|crate|bundle|coil)'
PLURAL = r'(?:мешки|рулоны|пал+еты|поддоны|коробки|ящики|бочки|барабаны|биг-бэги|пачки|пакеты|кипы|связки|бухты|бобины|канистры|bags|cartons|pallets|drums|rolls|bales|crates|bundles|coils)'
MONEY = r'\bставк|стоимост|' + RUB
WEIGHT = rf'(?<![\d.,])({NUMBER})\s*(кг|kgs?|{TONS})(?![а-яa-z])'
SOME_BOXES = rf'(?:все|всех|оба|обоих|(?:[2-9]|\d\d+)|{"|".join(w for w, n in COUNT.items() if n > 1)})'
BOX_WORD = r'(?:контейнер(?:а|е|у|ом)?|конт|ктк|cntr|container|unit)(?![а-яa-z])'
FOOT = r"(?:20|40|45)\s*(?:-?\s*(?:ти|х)?\s*фут\w*\.?|hc|hq|dc|dv|gp|ft|['’])"
# то, что относится к одному контейнеру
EACH = (rf'(?:кажд\w+(?:\s+из(?:\s+[а-я]+)?)?|\bодн(?:ого|ом|ин)|\b1|\bза|\bна|\bв|\bper|\beach)\s+(?!{SOME_BOXES}\s)(?:[а-яa-z]+\s+)?(?:{FOOT}\s*)?{BOX_WORD}|кажд\w+\s+из\s+(?:[а-я\d]+\s+)?(?:{FOOT}\s*)?контейнер\w*'
        rf'|загрузк\w*\s+(?:[а-я]+\s+)?контейнера?(?![а-я])|загрузк\w*\s+кажд\w+|(?:вес|масс[аы]|нетто|брутто)\s+(?:груза\s+)?контейнера?(?![а-я])'
        rf'|кажд\w+(?=\s+(?:по\s+)?\d)|\bв кажд(?:ый|ом|ую|ой)(?=\s*(?:[.,;:)|]|$))|\bв кажд(?:ый|ом|ую|ой)(?=(?:\s+(?:груз|загру|став|клад|вход|помещ|влез|уклад|размещ|паку|вез|идет|едет|поедет|будет|пойдет|примерно|около|ровно|строго)[а-я]*){{1,3}}\s+(?:по\s+)?\d)'
        rf'|контейнер\w*(?:\s+{FOOT})?\s*,?\s+по(?=\s+\d)(?!\s+(?:20|40|45)\s*-?\s*(?:ти|х)?\s*(?:фут|ф\b))|\bпо\s+(?=(?:{INTEGER})\s+(?:[а-яa-z]+\s+)?{PIECE})|/\s?(?:конт|ктк|cntr|container)|\beach\b(?=\s*[:,\d])')
ONE = (rf'(?:(?:\bодн(?:ого|ой|ом|а|ин)|кажд\w+|\b1|\bза|\bв|\bper|\beach|\bsingle)\s+(?:[а-яa-z]+\s+)?|(?:вес|масс[аы]|нетто|брутто)\s+(?=[а-я-]+(?:а|и|ы)(?![а-я])))(?!контейнер|мест назнач|место){PIECE}'
       rf'|(?:\bодно|\bодного|\b1|кажд\w+|\bper|\beach)\s+(?:грузов\w+\s+)?(?:мест[оа]|package|bag|pallet|carton|drum)\b|(?:\bодн(?:ой|ого|а)|кажд(?:ой|ая|ого|ый|ое)|(?:вес|масс[аы]|нетто|брутто)\s+1|\bper|\beach)\s+(?:единиц\w*|штук\w*|шт\b|издели\w*|pieces?\b|pcs?\b)|(?:вес|масс[аы]|нетто|брутто)\s+(?:единицы|штуки|изделия)\b|(?<!\d )(?<!\d)(?<![а-яa-z-]){SINGLE}(?![а-яa-z])(?=\s*(?:(?:весит|весом|массой|вес|по|это|[—–:=-])\s*)*(?:(?:{NET}|{GROSS})\W*)?\d)')
WHOLE = r'\bвсего\b|\bитого\b|\bобщ(?:ий|его|ая|ее|ей(?= сложн))\b|\bсуммарн\w*|\bсовокупн\w*|\bв сумме\b|парти[ияюе]\b|\btotal\b|\bвсех\b|\bвсей\b'
LIMIT = r'(?<![а-яa-z])(?:не более|не свыше|не больше|не должен|не должна|максим\w*|до|свыше|более|больше|менее|грузопод\w+|max\w*|предел\w*|превы\w+)(?![а-яa-z])\W*(?:[а-яa-z]+\W+){0,2}$'
WORDS = (('net_kg', NET), ('gross_kg', GROSS), ('tare_kg', TARE))
SENTENCE = re.compile(r'(?:(?<=[а-яёa-z)»:,] \d)|(?<=[а-яёa-z)»:,] \d\d)|(?<=\d{3}))[.!]\s+(?=[А-ЯЁA-Z][а-яёa-z]{2,})|(?<=[а-яёa-z]{4})(?<!конт)[.!]\s+(?!\|)|(?<=[а-яёa-zА-ЯЁA-Z»)])(?<!\b[NnGgНБ])[.!]\s+(?=[«"(]?[А-ЯЁA-Z])|(?<=[а-яёa-zА-ЯЁA-Z»)\d]);\s+')  # но не после «шт.» и «No.»


def amount(text, tons=False):
    """Число из текста. Тонны переводятся в килограммы."""
    s = re.sub(r'[ \u00a0\u202f]', '', text)
    if re.fullmatch(r'\d{1,3}(,\d{3})+(\.\d+)?', s) and not (tons and s.count(',') == 1 and '.' not in s):
        s = s.replace(',', '')
    v = min(float(s.replace(',', '.')) * (1000 if tons else 1), 1e15)  # длинная строка цифр это не вес
    return int(round(v)) if abs(v - round(v)) < 1e-6 else round(v, 3)


def _cells(line):
    for sep in (' | ', ';', '\t'):
        if sep in line:
            return [c.strip() for c in line.split(sep.strip() if sep == ' | ' else sep)]
    return []


VALUE = re.compile(r'(?:(?:объявленн|страхов)\w+\s+)?(?:стоимост\w*|цен[аы])\s+(?:груза|товара|партии)\W{0,3}(?:составляет\s+)?\d[\d\s.,]*(?:млн\.?|тыс\.?)?\s*(?:руб\w*\.?|₽|usd|\$|eur\w*|долл\w*|юан\w*|тенге)?')  # цена самого груза, а не перевозки


CAR = r'(?:(?:(?:легков|нов|грузов|подержанн|бортов|седельн)\w+\s+)+(?:авто(?:мобил\w*|машин\w*)?|машин\w*|тягач\w*)|(?:электромобил|мотоцикл|квадроцикл|снегоход|трактор|погрузчик|экскаватор|бульдозер|комбайн)(?:а|ов|ей|я|и|ы)?)(?![а-я])'


def soft(t):
    """«Мягкий контейнер», «МКР» это большой мешок, а не контейнер. «Сороковка» и «к-р» это контейнер."""
    t = re.sub(r'(?<![а-я])к[оа]нт(?:е|э|еи|эй|ей|й)н?е?р(?=[а-я]{0,3}(?![а-я]))', 'контейнер', t)  # «контенер», «кантейнер»
    if not re.search(r'подад|подач|подать|водител|пропуск|забер|забир|под погрузку|номер машин|рейс', t):  # машины как груз: каждая это одно место
        t = re.sub(rf'(?<=\d ){CAR}|(?<=\d )авто(?:мобил|машин)[а-я]*(?=[^.;]*\bпо\s+\d+\s+в\s+(?:кажд\w+\s+)?контейнер)', 'мест', t)
        t = re.sub(r'(кажд\w+|одн(?:ого|ой)|вес|масса)\s+(?:(?:легков|нов|грузов)\w+\s+)?(?:авто(?:мобил\w*|машин\w*)|электромобил\w*|мотоцикл\w*|трактор\w*|погрузчик\w*|экскаватор\w*|машин[аы])(?![а-я])', r'\1 места', t)
    t = re.sub(r'\bпо\s+(\d{1,4})\s+(?=в\s+(?:(?:кажд|одн)\w+\s+)?контейнер)', r'по \1 мест ', t)  # «по 3 в контейнере»
    t = VALUE.sub(' ', re.sub(r'\(\s*в\s+(кг|т|тонн\w*|килограмм\w*)\.?\s*\)', r'(\1)', t))  # «Масса (в кг)»
    t = re.sub(r'(?<![а-яa-z])ктк(?![а-яa-z])', 'контейнер', t)
    t = re.sub(r'(?<![а-я])к(?:онт)?-р(а|е|у|ов|ы|ах|ом|ами|ам)?(?![а-я])', lambda m: 'контейнер' + (m[1] or ''), t)
    t = re.sub(r'сорокафутов\w*', '40 футов', re.sub(r'двадцатифутов\w*', '20 футов', re.sub(r'(?<=\d)(\s*)килограмм\w*', r'\1кг', digits(t))))
    t = re.sub(r'(?<![а-я])(?:сороков(?:к|ок)|двадцат(?:к|ок))(?:а|и|у|ой|е|ок|ами|ах)?(?![а-я])', lambda m: 'контейнера' + (' 40 футов' if m[0][0] == 'с' else ' 20 футов'), t)
    return re.sub(r'мягк\w*\s+(?:специализированн\w*\s+)?контейнер\w*(?:\s+разов\w*)?(?:\s*\(\s*(?:мкр|биг-?\s?бэг\w*|big-?\s?bag\w*)\s*\))?|(?<![а-яa-z])мкр(?![а-яa-z])|(?<![a-z])(?:big|jumbo)[ -]?bags?(?![a-z])|(?<![a-z])fibcs?(?![a-z])', 'биг-бэг', t)


def _unit(n, unit):
    """Единица, названная один раз на два числа: «нетто 19,2 т, брутто 19,84». Большое число рядом с тоннами это уже килограммы."""
    return ('кг' if n >= 500 else unit) if re.fullmatch(TONS, unit) else unit if n >= 1000 else ''


def _kg(m):
    if re.fullmatch(r'[1-9]\d{0,2}(?:\.\d{3})+', m[1]) and not re.fullmatch(TONS, m[2]):  # «77.400 кг» это 77 400
        return int(m[1].replace('.', ''))
    return amount(m[1], bool(re.fullmatch(TONS, m[2])))


KG = r'(?:кг|kgs?|(?<![а-яa-z])(?:т|t|тн|тонн\w*|mt|tons?|tonnes?)(?![а-яa-z]))'


def _pairs(t):
    """«25800/26400 кг (нетто/брутто)», «масса (нетто/брутто), т: 72,5/74,24», «мест/вес брутто: 310/18 200 кг», «25 т + 25 т»: каждое число получает своё слово и свою единицу."""
    a, b, k, l = rf'(?P<a>{NUMBER})\s*(?P<ua>{KG})?', rf'(?P<b>{NUMBER})\s*(?P<ub>{KG})?', rf'(?P<k>{NET}|{GROSS})', rf'(?P<l>{NET}|{GROSS})'
    t = re.sub(rf'{a}\s*/\s*{b}\W{{0,3}}{k}\s*/\s*{l}', lambda m: f'{m["k"]} {m["a"]} {m["ua"] or m["ub"] or ""}, {m["l"]} {m["b"]} {m["ub"] or m["ua"] or ""}', t)

    def twin(m):
        unit = m['ub'] or m['ua'] or next(iter(re.findall(rf',\s*({KG})', m['gap'])), '') or ('кг' if amount(m['b']) >= 500 else 'т')
        return f'{m["gap"]}{m["k"]} {m["a"]} {m["ua"] or unit}, {m["l"]} {m["b"]} {m["ub"] or unit}'
    t = re.sub(rf'{k}\s*/\s*{l}\)?(?P<gap>[^\d|/]{{0,60}}?[|:]?\s*){a}\s*/\s*{b}', twin, t)
    t = re.sub(rf'(?P<x>{PIECE}[^/|:\d]{{0,30}}?)\s*/\s*(?P<y>[^/|:\d]{{0,30}}(?:{NET}|{GROSS}|\bвес|\bмасс)[^/|:\d]{{0,20}}?)\s*[|:]\s*(?P<n>{INTEGER})\s*/\s*(?P<w>{NUMBER}\s*{KG})', r'\g<x>: \g<n>, \g<y>: \g<w>', t)
    if not re.search(rf'{NET}|{GROSS}', t) and (m := re.search(rf'(?:\bвес|\bмасс|weight)[а-яa-z]*(?:\s+груза)?\W{{0,3}}{a}\s*/\s*{b}', t)) and (m['ua'] or m['ub']):
        x, y = amount(m['a']), amount(m['b'])
        if 1 < max(x, y) / max(min(x, y), 1) < 1.3:
            t = f'{t[:m.start("a")]}{"нетто" if x < y else "брутто"} {m["a"]} {m["ua"] or m["ub"]}, {"брутто" if x < y else "нетто"} {m["b"]} {m["ub"] or m["ua"]}{t[m.end():]}'
    if m := re.search(rf'(?<![\d.,])(?:{NUMBER})\s*{KG}(?:\s*\+\s*(?:{NUMBER})\s*{KG})+', t):
        total = sum(amount(x[1], bool(re.fullmatch(TONS, x[2]))) for x in re.finditer(rf'({NUMBER})\s*({KG})', m[0]))
        t = f'{t[:m.start()]}всего {amount(str(round(total, 3)))} кг{t[m.end():]}'
    return t


def _phrases(line):
    """Предложения строки маленькими буквами. Единица из названия переходит к числу: «Нетто одной связки, кг | 2500» это 2500 кг, «25 800 / 26 200 кг» это 25 800 кг и 26 200 кг."""
    cells, out, bare = _cells(line), [], rf'(?<![\d.,])({NUMBER})(?!\s*(?:кг|kgs?|{TONS}|м|%|шт|мест|[xх×*]|\d))'
    for i, (label, x) in enumerate(zip(cells, cells[1:]), 1):
        if re.fullmatch(rf'(?:{NUMBER})(?:\s*/\s*(?:{NUMBER}))?', x) and (unit := re.search(rf'(кг|kgs?|{TONS})\W*$', low(label))):
            cells[i] = ' / '.join(f'{n.strip()} {unit[1]}' for n in x.split('/'))
    for t in SENTENCE.split(' | '.join(cells) or line):
        t = re.sub(r'\b([ng])\s?[./]\s?w\b\.?', r'\1w', soft(latest(low(t))))
        t = re.sub(rf'({PIECE})\s+of\s+(?=(?:{NUMBER})\s*(?:{KG}))', r'\1 по ', t)  # «20 big bags of 1.2 mt net»
        t = re.sub(rf'(?<=\d)\s*\((?![^)]*(?:{NET}|{GROSS}))[а-яa-z][а-яa-z\s-]{{2,90}}\)(?=\s*(?:кг|kg|т\b|тонн|mt\b|шт|контейнер|ктк|{PIECE}))', '', t)  # «77 400 (семьдесят семь тысяч четыреста) кг»
        t = re.sub(r'(?<=\bв )1(?= (?:контейнер|ктк|конт\b))|(?<=\bна )1(?= (?:контейнер|ктк|конт\b))|(?<=\bза )1(?= (?:контейнер|ктк|конт\b))', 'одном', t)
        t = re.sub(rf'(\b(?:вес|масса)(?: груза| партии| брутто| нетто)?\s*[:|–—-]?\s*)({INTEGER})(?=\s*(?:[,;|)]|$))(?!\s*,\s*\d)', lambda m: f'{m[1]}{m[2]} кг' if 1000 <= amount(m[2]) <= 999999 else m[0], t)  # «вес 21400, мест 412»
        t = re.sub(rf'((?:\b(?:вес|масса)|{NET}|{GROSS})[^\d|:;,()]{{0,40}}?)\s*(?:\)\s*)?(?:\(\s*(?P<u>{KG})\s*\)|,\s*(?P<v>{KG}))\s*(?P<s>[:|–—-]?)\s*(?P<n>{NUMBER})(?=\s*(?:[,;|)]|$))(?!\s*,\s*\d)', lambda m: f'{m[1]} {m["s"]} {m["n"]} {m["u"] or m["v"]}', t)  # «масса (кг): 21840»
        t = re.sub(rf'(?<![\d.,])((?:{NUMBER})\s*{KG})\s*\(?\s*(без|с)\s+(?:(?:учета|учетом|весом)\s+)?(?:упаковк\w*|поддон\w*|пал+ет\w*|мешк\w*|ящик\w*|обвязк\w*|в[её]др\w*|бочк\w*|тарой и упаковк\w*)(?![\w\s]{{0,3}}\d)\)?', lambda m: f'{"нетто" if m[2] == "без" else "брутто"} {m[1]}', t) if re.search(r'\bбез (?:учета )?(?:упаковк|поддон|пал+ет|мешк|ящик|обвязк|в[её]д|боч)', t) or re.search(NET, t) and not re.search(GROSS, t) else t
        t = _pairs(t)
        if one := re.search(r'\b(?:per|each|one|a)\s+unit\b', t):  # «Weight per unit: 1 790 kg» это вес одной машины, а «per unit 26 400 kg» вес одного контейнера
            t = t[:one.start()] + ('в одном контейнере' if (w := re.search(WEIGHT, t)) and _kg(w) >= 10000 else 'одной штуки') + t[one.end():]
        if unit := re.search(rf'(?:{NET}|{GROSS}|вес|масс)[^\d|]*,\s*(кг|kgs?|{TONS})\s*[:|]|(?:{NUMBER})\s*(кг|kgs?|{TONS})(?![а-яa-z])|\((кг|kgs?|{TONS})\)\W*$', t):  # единица названа один раз: «нетто 77400, брутто 79200 кг», «вес, т: 26,1 (нетто)»
            unit = next(x for x in unit.groups() if x and re.fullmatch(rf'кг|kgs?|{TONS}', x))
            give = lambda m: f'{m[1]}{m[2]} {_unit(amount(m[2]), unit)}'
            t = re.sub(rf'((?:{NET}|{GROSS})(?:,\s*{KG}\s*[:|])?[^\d|;,]{{0,15}}?)(?<![\d.,])({NUMBER})(?=\s*(?:[,(|]|и\s|$|(?!кг|kg|т|t|м|m|шт|%)[^\W\d]{{1,2}}\W*(?:$|\|)))(?!\s*,\s*\d)', give, t)
            t = re.sub(rf'(){bare}(?=\s*\(?\s*(?:{NET}|{GROSS})(?![^\d|;,]{{0,15}}\d))', give, t)
        elif re.search(rf'{NET}|{GROSS}', t) and not re.search(MONEY, t):  # «нетто 24 300, брутто 25 200» совсем без единиц: тысячи это килограммы
            number_first, word_first = re.search(rf'{bare}\s*\(?\s*(?:{NET}|{GROSS})', t), re.search(rf'(?:{NET}|{GROSS})\W{{0,4}}\d', t)
            if number_first and word_first and number_first.start() < word_first.start():  # «23 800 нетто / 24 200 брутто»
                t = re.sub(rf'{bare}(?=\s*\(?\s*(?:{NET}|{GROSS}))', lambda m: f'{m[1]} кг' if 1000 <= amount(m[1]) <= 999999 else m[0], t)
            else:
                t = re.sub(rf'((?:{NET}|{GROSS})\W{{0,4}})({NUMBER})(?!\s*%|\s?\d|[.,]\d)', lambda m: f'{m[1]}{m[2]} кг' if 1000 <= amount(m[2]) <= 999999 else m[0], t)
                t = re.sub(rf'{bare}(?=\s*\(?\s*(?:{NET}|{GROSS})(?![^\d|;,]{{0,15}}\d))', lambda m: f'{m[1]} кг' if 1000 <= amount(m[1]) <= 999999 else m[0], t)
        t = re.sub(rf'({NUMBER})(?=\s*/\s*(?:{NUMBER})\s*(кг|kgs?|{TONS})(?![а-яa-z]))', r'\1 \2', t)
        out.append(t)
    return out


def _marks(t):
    """Слова, по которым видно, чьё число: [(начало, конец, 'место' | 'контейнер' | 'все', только ли вперёд, где кончается своя скобка)]"""
    out = [(m.start(), m.end(), 'все', False) for m in re.finditer(WHOLE, t)]
    out += [(m.start(), m.end(), 'место', False) for m in re.finditer(ONE, t)]
    out += [(m.start(), m.end(), 'контейнер', bool(re.search(r'\bпо\s*$', m[0]))) for m in re.finditer(EACH, t)
            if not re.search(r'\bтар[аы]\s+$|собственн\w+ (?:вес|масс)\w*\s+$', t[:m.start()]) and not (m[0].strip() == 'по' and re.search(rf'{PIECE}\s*$', t[:m.start()]))]  # «тара одного контейнера» говорит только о таре
    for i, x in enumerate(out):
        if x[2] == 'контейнер' and re.fullmatch(r'кажд\w+\s*', t[x[0]:x[1]]) and not re.search(r'(?:\bв|загрузк\w*)\s+$', t[:x[0]]):
            nouns = [(m.start(), 'место') for m in re.finditer(PIECE, t[:x[0]])] + [(m.start(), 'контейнер') for m in re.finditer('контейнер|ктк', t[:x[0]])]
            out[i] = (*x[:2], max(nouns)[1] if nouns else x[2], x[3])
    out += [(m.start(), m.end(), 'на все', False) for m in re.finditer(rf'(?:\bна|\bв|\bза|\bдля|\bin|\bfor)\s+{SOME_BOXES}\s+(?:[а-яa-z]+\s+)?(?:{FOOT}\s*)?(?:контейнер|ктк|container)|(?:\bна|\bза|\bпо)\s+(?:всю|весь|всей|всему)\s+(?:парти|груз|объем|перевоз|заказ|отправк)\w*', t)]
    shut = [(m.start(), m.end()) for m in re.finditer(r'\([^()]*\d[^()]*\)', t)]  # «36 ящиков (по 18 в контейнере)»: сказанное в скобках с числом относится только к нему
    return sorted((*x, next((s for s in shut if s[0] < x[0] < s[1]), None)) for x in out)


OWN = rf'[^,;|]*?\d[\d \u00a0.,]*\s*(?:{PIECE}|{KG}|шт)'


def _owner(t, start, end, marks, near=''):
    """Чьё число, стоящее в t[start:end]"""
    marks = [x for x in marks if not x[4] or x[4][0] < start < x[4][1]]
    before = [x for x in marks if x[0] < start and x[2] != 'на все']
    for x in marks:  # «25 800 кг нетто в каждом контейнере»
        between = r'[\s()/]*' if x[2] == 'все' else r'[\s()./]*' if before else r'[\s(),./]*'
        if ',' in t[end:x[0]] and re.match(OWN, t[x[1]:]):  # «3 600 мешков, в контейнер входит 720 мешков»: слово начинает новую часть со своим числом
            continue
        if x[0] >= end and not x[3] and re.fullmatch(rf'{between}(?:(?:{NET}|{GROSS}|net|gross|груза?|веса?|и){between}){{0,2}}', t[end:x[0]]):
            return 'все' if x[2] == 'на все' else x[2]
    if before:
        return '' if before[-1][2] == 'контейнер' and re.search(r'(?<!\d )(?:контейнер(?:ов|ы)|ктк)\W{1,3}\d|\d\s+(?:контейнер|ктк)', t[before[-1][1]:start]) else before[-1][2]
    for x in marks:  # «25 800 кг нетто, 26 400 кг брутто, 22 паллеты в каждом контейнере»
        if x[0] >= end and not x[3] and x[2] != 'место':
            clause = t[max(t.rfind(',', 0, x[0]), t.rfind('(', 0, x[0])) + 1:x[0]]
            if x[2] == 'на все':
                return 'все'
            if re.fullmatch(r'\W*(?:[иа]\s+)?', clause) and re.match(OWN, t[x[1]:]):
                break
            if not re.match(r'\s*(?:и\s+)?по\s+\d', clause) and x[2] == 'контейнер':
                return 'контейнер'
            break
    return near


EVERY = re.compile(rf'(?<![\d.,])(?<!\d )(\d{{1,2}})\s+(?:[а-яa-z]+\s+)?{PIECE}[^\d:(–—-]{{0,25}}[:(–—-]\s*(?P<row>(?:{NUMBER})\s*(?:{KG})?(?:\s*(?:,|;|\+|и)\s*(?:{NUMBER})\s*(?:{KG})?)*\s*(?:,|;|\+|и)\s*(?:{NUMBER})\s*{KG})')


def loads(docs):
    """Загрузка одного контейнера и вес одного места, если они названы словами: ({поле: (число, файл, строка)}, то же для одного места)."""
    return weights(docs)[:2]


def weights(docs):
    """(загрузка одного контейнера, вес одного места, вес всей партии). with_box: вес вместе с тарой, cargo_kg: вес груза, про который не сказано, нетто это или брутто.
    Вес партии: {поле: {число: (число, файл, строка, сказано ли прямо, что это вся партия)}}"""
    box, place, batch = {}, {}, {}
    for name, text in docs:
        near, packed = '', False  # о чём говорила фраза раньше: «В каждом контейнере 18 мешков. Нетто 20 т»
        for line in text.split('\n'):
            for t in _phrases(line):
                words = sorted((m.start(), m.end(), kind) for kind, rx in WORDS for m in re.finditer(rx, t))
                if not words and re.search(MONEY + r'|штраф|просто[йяе]\b', t):
                    continue
                marks = _marks(t)
                keep = lambda into, key, m, n=None: into.setdefault(key, (_kg(m) if n is None else n, name, line))
                if (m := EVERY.search(t)) and (some := re.findall(rf'({NUMBER})\s*({KG})?', m['row'])) and len(some) == int(m[1]) > 1:  # «3 места: 1 200 кг, 3 400 кг и 2 100 кг брутто»
                    unit = next(u for _, u in reversed(some) if u)
                    kind = 'gross_kg' if re.search(GROSS, t) else 'net_kg' if re.search(NET, t) else 'cargo_kg'
                    total = amount(str(round(sum(_kg(re.match(WEIGHT, f'{x} {u or unit}')) for x, u in some), 3)))
                    batch.setdefault(kind, {})[total] = (total, name, line, True)
                    t = t[:m.start('row')] + '|' + t[m.end('row'):]
                    words, marks = sorted((m.start(), m.end(), kind) for kind, rx in WORDS for m in re.finditer(rx, t)), _marks(t)
                numbers, by_piece, single, spans = list(re.finditer(WEIGHT, t)), set(), 0, []
                for m in re.finditer(rf'{PIECE}\s+(?:(?:весом|массой|вес|нетто|брутто|фасовк\w+)\s+){{0,2}}по\s+(?:(?:{NET}|{GROSS})\s+)?{WEIGHT}(\s*(?:{GROSS}))?', t):  # «мука в мешках по 50 кг»
                    keep(place, 'gross_kg' if m.group(m.re.groups) or re.search(GROSS, m[0]) else 'net_kg', re.search(WEIGHT, m[0]))
                    by_piece.add(m.end())
                    single = _kg(re.search(WEIGHT, m[0]))
                if (m := re.search(rf'({INTEGER})\s+{PIECE}\s+по\s+{WEIGHT}', t)) and re.search(INSIDE, t[:m.start()]):  # «на паллете 60 коробок по 8 кг нетто»: паллета весит 480 кг
                    place.pop('net_kg', None)
                    single = amount(m[1]) * _kg(re.search(WEIGHT, m[0][m[0].rindex('по'):]))
                    keep(place, 'net_kg', None, amount(str(round(single, 3))))
                if m := not single and re.search(rf'(?<!\d )(?<!\d)(?<![а-яa-z-]){PLURAL}\s+(?:по\s+)?{WEIGHT}', t):  # «мука, мешки 50 кг, 1040 мешков»
                    if _kg(x := re.search(WEIGHT, m[0])) <= 3000:
                        keep(place, 'net_kg', x)
                        by_piece.add(m.end())
                        single = _kg(x)
                for m in re.finditer(r'(?<!в )(?<!на )(?<!за )кажд(?:ый|ая|ое)(?=\s*(?:[).,;|]|$))', t):  # «нетто 250 кг, брутто 268 кг каждый»
                    since = t.rfind('(', 0, m.start()) + 1
                    nouns = [(x.start(), 'место') for x in re.finditer(PIECE, t[:m.start()])] + [(x.start(), 'контейнер') for x in re.finditer(r'контейнер|ктк', t[:m.start()])]
                    if nouns:
                        spans.append((since if since else max(nouns)[0], m.start(), max(nouns)[1]))
                spans += [(m.start(1), m.end(1), 'место') for m in re.finditer(rf'(?<!\d )(?<!\d){PIECE}\s*\(([^()]*\d[^()]*)\)', t) if (w := re.search(WEIGHT, m[1])) and _kg(w) <= 3000 and not re.search(r'\d\s+[а-я-]*\s*$', t[:m.start()])]
                after = lambda m: next((k for a, b, k in words if a >= m.end() and re.fullmatch(r'[.\s(]*', t[m.end():a]) and not re.match(r'[\s:=–—-]*\d', t[b:])), None)
                ahead = bool(numbers and words and numbers[0].end() <= words[0][0] and after(numbers[0]))  # «26 тонн нетто, 27 тонн брутто»: число стоит перед словом
                for i, m in enumerate(numbers):
                    if any(m.start() < end <= m.end() + 12 for end in by_piece) or re.search(LIMIT, t[:m.start()]):
                        continue
                    if ahead:
                        between = [w for w in words if i and numbers[i - 1].end() <= w[0] < m.start()][bool(i and after(numbers[i - 1])):]  # «24 т нетто, брутто контейнера 24,3 т»
                        kind = after(m) or between and between[-1][2] or None
                    elif len(words) == len(numbers) and words and words[-1][0] < numbers[0].start():  # «нетто / брутто 25 800 / 26 200 кг»
                        kind = words[i][2]
                    else:
                        since = numbers[i - 1].end() if i else 0
                        a, b, kind = next((w for w in reversed(words) if since <= w[0] < m.start()), (0, 0, None))
                        if kind and (';' in t[b:m.start()] or t[b:m.start()].count('|') > 1 or m.start() - b > 60):
                            kind = None
                    n, sign = _kg(m), re.search(rf'({PIECE}|контейнер\w*|ктк)(?:\s+[xх]|\s*[×*])\s*$|=\s*$', t[:m.start()])
                    if n <= 60 and re.search(r'(?:вес|масса)\s+(?:сам\w+\s+|одн\w+\s+|кажд\w+\s+|пуст\w+\s+)?(?:поддон|пал+ет)\w*\W{0,4}$|(?:поддон|пал+ет)\w*\s+(?:сам\w*\s+)?(?:вес[ия]т|тянет|весом|массой|по)?\s*[:=–—-]?\s*$', t[:m.start()]) and not re.search(PIECE + r'[^,;|]*$', re.sub(r'(?:поддон|пал+ет)\w*[^,;|]*$', '', t[:m.start()])):  # столько весит пустой поддон, а не груз на нём
                        place.setdefault('own', (n, name, line))
                        continue
                    owner = sign and ('все' if not sign[1] else 'контейнер' if re.match('контейнер|ктк', sign[1]) else 'место') or next((who for a, b, who in spans if a <= m.start() < b), None) or _owner(t, m.start(), m.end(), marks, near if kind and not re.search(WHOLE, t) else '')
                    if owner == 'все' and re.search(rf'{PIECE}\s+общ(?:им|ей)\s+(?:вес|масс)\w+\W*$', t[:m.start()]):
                        owner = next((x[2] for x in reversed(marks) if x[0] < m.start() and x[2] != 'все'), owner)
                    if single and owner in ('', 'контейнер') and 0.8 < n / single < 1.25 or owner == 'контейнер' and n < 300 and by_piece:  # «в мешках по 800 кг нетто, 802 кг брутто»
                        owner = 'место'
                    elif owner == 'контейнер' and (n < 300 or n > 32500 and kind != 'tare_kg'):  # столько в один контейнер не положить
                        owner = ''
                    if owner == 'место' and packed and n > 3000 and not any(x[2] == 'место' for x in marks):
                        owner = ''
                    if owner == 'место' and (n > 30500 or n > 3000 and (lots := [x for x in marks if x[2] == 'место' and x[0] < m.start()]) and re.search(r'[ая]х$', t[lots[-1][0]:lots[-1][1]])):  # «ткань в рулонах, 1 344 рулона, нетто 24 192 кг»: рулон столько не весит
                        owner = ''
                    then = re.search(WITH_BOX, t[m.end():m.end() + 25])
                    if then and re.search(r'[,;|]', t[m.end():m.end() + then.start()]) and re.match(r'[^\d;|]{0,45}\d', t[m.end() + then.end():]):  # «нетто 25 200 кг на контейнер, VGM каждого контейнера 29 460 кг»: VGM относится к следующему числу
                        then = None
                    whole, boxed_ = owner == 'все', bool(then or re.search(WITH_BOX, t[max(0, m.start() - 60, numbers[i - 1].end() if i else 0):m.start()])) and 'без ' not in t[max(0, m.start() - 30):m.end() + 12]
                    if boxed_ and kind != 'tare_kg' and (whole or not owner) and n > (3000 if re.search(r'\bvgm\b|контейнер|container', t) else 32500):
                        batch.setdefault('with_box', {}).setdefault(n, (n, name, line, whole))
                    elif kind in ('net_kg', 'gross_kg') and (whole or not owner) and n >= 100:
                        old = batch.setdefault(kind, {}).get(n)
                        batch[kind][n] = old if old and old[3] else (n, name, line, whole)
                    elif not kind and (whole or not owner) and n >= 1000 and not boxed_ and (whole or re.search(r'(?:\bвес(?:а|ом|ит|ят)?|\bмасс[аы]|weight|тоннаж)(?![а-яa-z])[^\d]{0,40}$|\d\s*(?:мест\w*|шт\.?|м3|м³|куб\w*)\W{1,3}$|^\W*$|перевез\w*\s*$|(?:груз|достав|отправ)\w*\W{1,3}$', t[:m.start()]) or re.fullmatch(TONS, m[2]) and re.fullmatch(r'[^\d|]{0,45}', t[:m.start()])):
                        batch.setdefault('cargo_kg', {}).setdefault(n, (n, name, line, whole))
                    if whole:
                        continue
                    if kind == 'tare_kg':
                        if 1400 <= n <= 7000 and owner != 'место':
                            keep(box, kind, m)
                    elif boxed_:
                        if owner == 'контейнер':
                            keep(box, 'with_box', m)
                    elif owner == 'место':
                        keep(place, kind or 'net_kg', m)
                    elif owner and kind:
                        keep(box, kind, m)
                    elif owner and 1000 <= n <= 35000 and re.search(rf'вес|масс|груз|тонн|\bпо\b|weight|load|{PIECE}', t[:m.end()]):
                        keep(box, 'cargo_kg', m)
                for m in re.finditer(rf'(?<![\d.,])(?:{NUMBER})\s*(?:{KG})?(?:\s*(?:,|;|и|and|&)\s*(?:{NUMBER})\s*(?:{KG})?)+', t):  # «25,1 т, 25,4 т и 24,9 т брутто»: столько же весов, сколько контейнеров
                    if unit := re.search(KG, m[0]):
                        some = [amount(x, bool(re.fullmatch(TONS, unit[0]))) for x in re.findall(rf'(?<![\d.,])(?:{NUMBER})', m[0])]
                        near_ = re.search(rf'(?P<g>{GROSS})|(?P<n>{NET})', t[m.end():m.end() + 14]) or next(iter(list(re.finditer(rf'(?P<g>{GROSS})|(?P<n>{NET})', t[:m.start()]))[-1:]), None)
                        if len(some) > 1 and all(500 <= x <= 32500 for x in some) and max(some) < 2 * min(some):
                            batch.setdefault('row', {}).setdefault((('gross_kg' if near_['g'] else 'net_kg') if near_ else 'cargo_kg', len(some)), (amount(str(round(sum(some), 3))), name, line, False))
                for n, owner in _counts(t, marks):
                    if owner == 'контейнер':
                        box.setdefault('places', (n, name, line))
                open_ = [x for x in marks if not x[4] and x[2] != 'на все']
                packed = bool(re.search(r'[ая]х\W*$', t[open_[-1][0]:open_[-1][1]])) if open_ else packed
                near = '' if not numbers and re.search(r'\d\s*(?:м3|м³|куб)', t) else ('' if open_[-1][2] == 'все' else open_[-1][2]) if open_ else near if words else ''  # «объём одного контейнера 68 м3» говорит только об объёме
    if (own := place.pop('own', None)) and 'net_kg' in place and 'gross_kg' not in place and place['net_kg'][0] >= 100:  # «на каждой 950 кг плитки, сама паллета весит 25 кг»
        place['gross_kg'] = (amount(str(round(place['net_kg'][0] + own[0], 3))), *own[1:])
    return box, place, batch


INSIDE = r'(?:\bна|\bв)\s+(?:(?:кажд|одн)\w+\s+)?(?:пал+ет|поддон|короб|ящик)[а-я]*\s+(?:по\s+)?$'  # «на паллете 60 коробок»: коробки внутри места
NOT_COUNT = r'(?!\s*(?:кг|kg|т\b|тонн|м3|м³|фут|hc|dc|%|мм|см|м\b|экз|руб|из\b|контейнер|ктк|конт\b|container|cntr)|[.,/ \u00a0\u202f]?\d|\s*[xх×*]\s*\d)'


def _counts(t, marks):
    """Сколько мест названо во фразе и чьи они: [(число, 'контейнер' | 'все' | '')]. «48 паллет по 30 коробок»: 30 это коробки одной паллеты, они не считаются."""
    out, taken = [], []
    marks = [x for x in marks if x[2] != 'место']
    word = r'(?!кг|т\b|по\b|на\b|в\b|и\b|с\b|из\b)(?:[а-яa-z]+\s+)?'
    for rx in (rf'(?<![\d.,/№а-яa-z-])(?<!\d )({INTEGER})\s+{word}{PIECE}(?!\s*(?:№|назначени))', rf'(?<![\d.,/№-])(?<!\d )({INTEGER})\s*(?:шт\b|pcs\b)(?=[^|]{{0,3}}\s*(?:на|в|per)\s+(?:кажд|один|одн|1\s|контейнер|ктк|cont))',
               rf'\bпо\s+({INTEGER})(?=\s+(?:шт\.?\s+)?(?:на|в)\s+(?:кажд\w+\s+|один\s+|одном\s+|1\s+)?(?:контейнер|ктк))',
               rf'{PIECE}[^|\d:;№]{{0,45}}[|:]\s*({INTEGER})\s*(?:шт\b)?{NOT_COUNT}(?!\s+{word}{PIECE})',
               rf'(?:мест|упаковк|packages|packing)[^|\d:;№]{{0,30}}[|:]\s*{PIECE}\s*[,–—-]\s*({INTEGER}){NOT_COUNT}',  # «Упаковка, количество мест | кипы, 640»
               rf'{PIECE}(?:\s*\([^)\d]*\))?(?:,\s*(?:шт\w*\.?|всего|итого|ед\w*\.?))?[^|\d.;,()№]{{0,40}}?\s*(?:[|:=–—-]\s*)?(?<!\d )({INTEGER})\s*(?:шт\b)?{NOT_COUNT}(?!\s+{word}{PIECE})'):
        for m in re.finditer(rx, t):
            a, b = m.span(1)
            if any(a < y and x < b for x, y in taken) or not 0 < (n := amount(m[1])) <= 10 ** 6 or re.search(INSIDE, t[:a]):  # 9405110090 это код товара
                continue
            taken.append((a, b))
            if re.match(r'\s*(?:[а-яa-z]+\s+)?(?:на|в)\s+(?:(?:кажд|одн)\w+\s+)?(?:коробе|коробке|ящике|пал+ете|поддоне|мешке|упаковке|пачке|месте)(?![а-я])', t[m.end():] if rx.startswith('(?<') else t[b:]):
                continue
            if re.search(r'(?<![а-я])(?:до|не более|не больше|не свыше|максимум|макс\.?|max\.?|up to)\s+$', t[:a]):  # «в контейнер войдёт до 26 паллет» это предел
                continue
            if re.search(r'(?<!состоит )(?<!состоящая )(?<!состоящей )(?<!состоящую )\bиз\s+$', t[:a]) and re.search(r'\d', t[b:]):  # «из 60 пачек готовы 48»
                continue
            if (kit := re.search(r'(?<!в )(?<!на )\bкажд(?:ый|ая|ое)\s+(?!контейнер|ктк|вагон|платформ)([а-я-]{4,})(?:\s+[а-я]+){0,3}\s+(?:в|на|из)\s+$', t[:a])):  # «4 комплекта, каждый комплект упакован в 3 ящика»: ящиков всего 12
                if not re.match(PIECE, kit[1]) and (sets := re.search(rf'(?<![\d.,/№-])(?<!\d )({INTEGER})\s+(?:[а-я]+\s+){{0,2}}{kit[1][:5]}', t[:kit.start()])):
                    out.append((amount(sets[1]) * n, 'все'))
                continue
            by = bool(re.search(r'\bпо\s+$', t[:a]))
            if by and out and _owner(t, a, b, marks) != 'контейнер' and re.fullmatch(rf'\s*[а-я-]*\s*{PIECE}\s+по\s+', t[taken[-2][1]:a] if len(taken) > 1 else ''):
                out.append((out[-1][0] * n, out[-1][1]))  # мест может быть и 48 паллет, и 1 440 коробок
            owner = 'контейнер' if re.search(r'(?:контейнер\w*|ктк|\d\s?фут\w*|\dhc|\ddc)(?:\s+[xх]|\s*[×*])\s*$', t[:a]) else _owner(t, a, m.end() if b < m.end() and rx.startswith('(?<') else b, marks)
            if by and owner != 'контейнер' or re.search(r'(?:место|places?|№)\s*$', t[:a]):
                continue
            out.append((n, owner))
    return out


def packages(docs, spare=None):
    """Сколько мест во всей партии, если это сказано словами: «250 рулонов», «Всего мест: 96». {число: (число, файл, строка)}; «36 паллет, 1 080 коробок» это два числа.
    spare: сюда попадают числа, которые местами не считаются: {коробок на паллетах или часть общего числа: (сколько мест на самом деле, это часть или нет)}."""
    out, pieces, whole, spare = {}, {}, set(), {} if spare is None else spare
    for name, text in docs:
        near, single = '', re.search(r'(?:одн(?:ой|ого|а)|вес|масса|нетто|брутто) (?:штук|единиц|издели)|(?:штук|единиц)\w*,? кажд(?:ая|ый|ое) (?:по |весит |весом )?\d|\b(?:per|each) (?:piece|unit|pc)\b', low(text))  # вес назван за штуку, значит и «12 штук» это места
        for line, t in ((x, t) for x in text.split('\n') for t in _phrases(x)):
            if re.search(r'\bставк|' + RUB, t):
                continue
            t = re.sub(r'(?<=[\s:;,])\d{1,2}\)\s+(?=\d)', '', t)  # «3 места: 1) 7 200 кг 2) 4 150 кг»
            marks = _marks(t)
            for m in re.finditer(rf'(?<![\d.,/а-яa-z-])({INTEGER})\s+(?:(?!в\b|на\b)[а-яa-z]+\s+)?{PIECE}\s+по\s+{WEIGHT}', t):  # «66 паллет по 1 200 кг»: в один контейнер столько не войдёт, значит это вся партия
                if amount(m[1]) * _kg(re.search(WEIGHT, m[0][m[0].rindex('по'):])) > 30500:
                    out.setdefault(amount(m[1]), (amount(m[1]), name, line))
            counted = [x for x in _counts(t, marks) if x[1] != 'контейнер']
            for n, owner in counted:
                out.setdefault(n, (n, name, line))
            if len(counted) == 1 and counted[0][1] == 'все':
                whole.add(counted[0][0])
            for m in re.finditer(rf'(?<![\d.,/№-])(?<!\d )({INTEGER})\s+(?:[а-яa-z]+\s+)?{PIECE}\s+(?:на|в|on|in)\s+({INTEGER})\s+(?:[а-яa-z]+\s+)?{PIECE}', t):  # «1 836 коробок на 68 паллетах»: мест 68
                if amount(m[1]) > amount(m[2]):
                    spare[amount(m[1])] = amount(m[2]), False
            for m in re.finditer(rf'(?<![\d.,/№-])(?<!\d )({INTEGER})\s*(?:pcs|pieces|шт\w*\.?|единиц\w*|units?|sets?|пар[аы]?|комплект\w*)\s+(?:в|на|in|on)\s+({INTEGER})\s+(?:[а-яa-z]+\s+)?{PIECE}', t):
                if amount(m[1]) > amount(m[2]):
                    spare[amount(m[1])] = amount(m[2]), False
            if single and (m := re.match(rf'\W*(?:units?|pieces|quantity|количество|кол-во)[^\d|:]{{0,20}}[:|]\s*({INTEGER})\W*$', t)):
                pieces.setdefault(amount(m[1]), (amount(m[1]), name, line))
            for m in re.finditer(rf'(?<![\d.,/-])({INTEGER})\s*(?:шт\b|штук|единиц|pcs\b)', t) if re.search(rf'груз|товар|нетто|брутто|количеств|goods|cargo|{PIECE}', t) or single else ():
                if not re.search(r'(?:контейнер|container|ктк|тип)[^,;]{0,40}$', t[:m.start()]) and (re.match(r'\W{0,3}(?:в|на)\s+\d+\s', t[m.end():]) or not re.match(r'[^,;]{0,25}(?:контейнер|container|ктк)|[^,;]{0,12}(?:20|40|45)', t[m.end():])):  # «2 550 шт. в 3 контейнерах 40HC»
                    pieces.setdefault(amount(m[1]), (amount(m[1]), name, line))
    if len(out) > 1 and len(whole) == 1 and (n := next(iter(whole))) == max(out) and sum(out) - n <= n:
        spare.update({x: (n, True) for x in out if x != n})
    if total := next((n for n in out if len(out) > 2 and n * 2 == sum(out)), None):  # «Мест: 24 (18 паллет и 6 ящиков)»
        spare.update({n: (total, True) for n in out if n != total})
    return {n: x for n, x in out.items() if n not in spare or spare[n][0] not in out} or pieces  # «3 270 шт.», если мешков и коробок нигде нет


def listed(docs):
    """«Контейнер 1: 14 мест, 11 200 кг» строка за строкой или «первый 14 паллет, 11 200 кг, второй 12 паллет, 9 600 кг»: [(файл, первая строка, [{поле: число}], сколько это контейнеров)]. Это та же таблица."""
    out = []
    for name, text in docs:
        lines = text.split('\n')
        found = [(x, m[1]) for x in lines if x.count(' | ') < 2 and (m := re.match(r'\W*(?:(?:контейнер|ктк|конт\.|container|cntr)\s*(?:№|no\.?|#)?\s*(?:\d{1,2}|[a-z]{4}\s?\d{7})|(?:\d{1,2}(?:\s*-?\s*(?:й|ый|ой|ий))?|' + NTH + r')\s+(?:контейнер|ктк)|(?:\d{1,2}[.)]\s*)?[a-z]{3}u\s?\d{7}(?=\s+[а-яa-z(]|\W))\s*(?:\([^)]*\)\s*)?(?:[:.)–—,|-]|(?<=\d)\s)\s*(.*\d.*)', low(x)))]
        boxes = len(found) > 1
        if not boxes:  # «1) 20 мест, 25 000 кг нетто», «2) …»
            found = [(x, m[1]) for x in lines if ' | ' not in x and (m := re.match(rf'\W*(?:(?:груз\w*|товар\w*|cargo|goods)\W+)?\d{{1,2}}[.)]\s+(?=.*{PIECE})(?=.*{WEIGHT})(.*)', low(x)))]
            found = [(x, re.sub(r'^\W*(?:(?:груз\w*|товар\w*|cargo|goods)\W+)?\d{1,2}[.)]\s+', '', low(x))) for x, _ in found]
        if len(found) < 2:
            boxes, found = True, next(([(x, re.split(r'[,;.]\s*(?:и\s+)?(?:общ|всего|итого|в сумме)', part)[0]) for part in parts[1:]] for x in lines if len(parts := re.split(rf'(?<![а-я])(?:во?\s+)?{NTH}(?:\s+контейнер\w*)?\W+', low(x))) > 2 and all(re.search(r'\d', p) for p in parts[1:])), [])
        rows = []
        for _, x in found:
            _, _, batch = weights([(name, x)])
            row = {k: next(iter(v)) for k, v in batch.items() if k in ('net_kg', 'gross_kg') and len(v) == 1}
            if len(many := packages([(name, x)])) == 1:
                row['places'] = next(iter(many))
            if tare := re.search(rf'\bтар[аы]\W+(?:[а-я]+\W+){{0,2}}?{WEIGHT}', x):  # «TSTU1234567 тара 3 900 кг»
                row['tare_kg'] = _kg(tare)
            rows.append(row)
        if len(rows) > 1 and (common := [k for k in rows[0] if all(k in r for r in rows)]):
            out.append((name, found[0][0], [{k: r[k] for k in common} for r in rows], len(rows) if boxes else 0))
    return out
