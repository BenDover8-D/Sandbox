"""Как поиск понимает слова, номера, суммы и даты: одно и то же, записанное по-разному, получает один ключ.
«ООО "Евросиб"» и «Evrosib LLC», «12 марта 2026» и «12.03.26», «1 250 000,00» и «1250000» должны найтись друг по другу."""
import re

import kitai

CYR = dict(zip('абвгдеёжзийклмнопрстуфхцчшщъыьэюя', 'a b v g d e e Z z i i k l m n o p r s t u f h c C S S  i  e iu ia'.split(' ')))
ENDS = re.compile(r'(?<=...)(?:иями|ями|ами|иях|ого|его|ому|ему|ыми|ими|ым|им|ах|ях|ая|яя|ое|ее|ые|ие|ый|ий|ой|ей|ую|юю|ом|ем|ам|ям|ов|ев|ия|ии|ию|ью|[ьаяоеыиую])$')
MONTHS = 'янв фев мар апр ма[йяе] июн июл авг сен окт ноя дек'.split()
MONTH = re.compile('|'.join(f'(?P<m{i}>{m}[а-я]*)' for i, m in enumerate(MONTHS, 1)))
DAY = re.compile(r'(?<![\d.])(\d{1,2})[./-](\d{1,2})[./-]((?:20)?\d\d)(?![\d.]\d)|(?<!\d)(20\d\d)-(\d\d)-(\d\d)(?!\d)')
WORDY = re.compile(r'(?<!\d)(\d{1,2})[»"“”]?\s+(' + '|'.join(f'{m}[а-я]*' for m in MONTHS) + r')\s+(20\d\d)')
MONTHLY = re.compile(r'(?<![а-я])(' + '|'.join(f'{m}[а-я]*' for m in MONTHS) + r')(?:\s+(20\d\d))?(?![а-я])')
SUM = re.compile(r'(?<![\d.,/-])(\d{1,3}(?:[ \u00a0\u202f\'’]\d{3})+|\d{1,3}(?:,\d{3}){2,}|\d{1,3}(?:,\d{3})+(?=\.\d\d(?!\d))|\d+)(?:[.,=-](\d\d)(?!\d))?(?![\d/-])')
CODE = re.compile(r'(?=[a-zа-я/\-_.]*\d)[a-zа-я\d]+(?:[/\-_.][a-zа-я\d]+)*')
BOX = re.compile(r'(?<![a-z])([a-z]{3}[ujz])[ -]?(\d{6})[ -]?(\d)(?!\d)')
STOP = set('''и в во на от о об по за с со к у до из для или а но же ли бы не ни это этот эта эти тот та те мне нам нас мы я он она они который которая которые где есть был была были быть
найди найдите найти ищу нужен нужна нужно нужны покажи покажите открой откройте документ документы файл файлы пожалуйста какой какая какие там тут что как чтобы наш наша наши
г год года году ооо оао зао пао ао ип тоо ltd llc co inc company limited gmbh the of and for to from no number n номер № руб рублей тенге usd eur cny kzt rub долларов'''.split())


def sound(word):
    """Слово, записанное кириллицей или латиницей, одним способом: по звучанию."""
    if re.search('[а-я]', word):
        w = ENDS.sub('', word)
        w = w.replace('чж', 'ж').replace('цз', 'ц').replace('дж', 'ц')
        w = ''.join(CYR.get(c, c) for c in w)
    else:
        w = re.sub(r"['’`]", '', word)
        w = re.sub(r'(?<=...)(?:yaya|aya|oye|ogo|oy|ey|iy|ij|yy|yj)$', '', w)  # Lesnoy Ruchey, Severnaya: окончания снимаются так же, как в русских словах
        for a, b in (('shch', 'S'), ('sch', 'S'), ('sh', 'S'), ('zh', 'Z'), ('ch', 'C'), ('kh', 'h'), ('ph', 'f'), ('ck', 'k'), ('ts', 'c'), ('tz', 'c')):
            w = w.replace(a, {'c': '\1'}.get(b, b))
        w = re.sub(r'^x(?=[iu])', 's', w).replace('x', 'ks')
        w = re.sub(r'q(?=[iu])', '\1', w).replace('q', 'k')
        w = re.sub(r'c(?=[eiy])', 's', w).replace('c', 'k').replace('j', '\1').replace('\1', 'c')
        w = re.sub(r'ade$', 'eid', w)
        w = re.sub(r'(?<=...)(?:(?<![aeiouy])[aeiouy]|(?<=o)u)$', '', w).replace('w', 'v').replace('eu', 'ev').replace('ou', 'u') if w != 'eu' else w
        w = w.replace('ya', 'ia').replace('yu', 'iu').replace('ye', 'e').replace('y', 'i')
    w = w.replace('ng', 'n').replace('ai', 'ei').replace('zhou', 'zu').replace('Zou', 'Zu')
    return re.sub(r'(.)\1+', r'\1', w).translate({83: 'x', 67: 'q', 90: 'j'})  # ш, ч и ж одной буквой: x, q и j после замен выше не остаётся


def _year(y):
    return int(y) + 2000 if len(y) == 2 else int(y)


def dates(low):
    """Все полные даты в тексте: (год, месяц, день)."""
    out = []
    for m in DAY.finditer(low):
        d, mo, y = (m[1], m[2], m[3]) if m[1] else (m[6], m[5], m[4])
        out.append((_year(y), int(mo), int(d)))
    for m in kitai.YMD.finditer(low):
        if m[3]:
            out.append((int(m[1]), int(m[2]), int(m[3])))
    for m in WORDY.finditer(low):
        out.append((int(m[3]), int(MONTH.match(m[2]).lastgroup[1:]), int(m[1])))
    return [x for x in out if 1 <= x[1] <= 12 and 1 <= x[2] <= 31 and 2000 <= x[0] <= 2099]


def glue(code):
    """Номер документа без разделителей; кириллица и похожая на неё латиница не различаются: «ТЭО-45/26» и «TЭO 45/26»."""
    return re.sub(r'[^\da-z]', '', code.translate(str.maketrans('авекмнорстухэ', 'abekmhopctyxe')).translate(str.maketrans({c: v for c, v in CYR.items() if len(v) == 1}))).lstrip('0')


def keys(text, query=False):
    """Ключи текста по порядку. В запросе ещё и месяц без дня: «за март 2026»."""
    text = kitai.simple(text)
    low, out = text.lower().replace('ё', 'е'), ['h' + p for p in kitai.pairs(text)] if kitai.has(text) else []
    for y, m, d in dates(low):
        out += [f'd{y}{m:02}{d:02}', f'm{y}{m:02}']
    rest = kitai.YMD.sub(' ', WORDY.sub(' ', DAY.sub(' ', low)))
    if query:
        for m in MONTHLY.finditer(rest):
            out.append(f'm{m[2] or ""}{int(MONTH.match(m[1]).lastgroup[1:]):02}')
        rest = MONTHLY.sub(' ', rest)
    for m in BOX.finditer(rest):
        out.append('b' + m[1] + m[2] + m[3])
    rest = BOX.sub(' ', rest)
    for m in SUM.finditer(rest):
        if whole := re.sub(r'\D', '', m[1]).lstrip('0'):
            out.append('n' + whole)
    rest = SUM.sub(' ', rest)
    for m in CODE.finditer(rest):
        g = glue(m[0])
        if g:
            out.append('n' + g)
        parts = re.findall(r'\d+|[a-zа-я]{3,}', m[0])
        if g and (d := ''.join(p for p in parts if p.isdigit()).lstrip('0')) != g and sum(map(str.isdigit, parts)) > 1:
            out.append('n' + d)
        if len(parts) > 1:
            out += ['n' + p.lstrip('0') if p.isdigit() else 'w' + sound(p) for p in parts if p.lstrip('0')]
    out += ['w' + k for w in re.findall(r"[a-zа-я]+(?:['’][a-z]+)?", CODE.sub(' ', rest)) if len(w) > 1 and w not in STOP and (k := sound(w))]
    return out


def far(a, b, most):
    """Сколько букв надо поправить, чтобы из одного слова вышло другое; больше most не считается."""
    if abs(len(a) - len(b)) > most:
        return most + 1
    prev2, prev = None, list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            c = min(prev[j] + 1, cur[-1] + 1, prev[j - 1] + (x != y))
            if prev2 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                c = min(c, prev2[j - 2] + 1)
            cur.append(c)
        if min(cur) > most:
            return most + 1
        prev2, prev = prev, cur
    return prev[-1]
