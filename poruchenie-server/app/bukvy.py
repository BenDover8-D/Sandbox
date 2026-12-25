"""Похожие буквы. Распознавание, а иногда и люди путают алфавиты: «OOO» латиницей вместо «ООО», «Cтавка» с латинской «C», «40НС» кириллицей вместо «40HC», «kr» вместо «кг». Здесь каждое слово снова на одном языке."""
import difflib
import itertools
import re

import check
import strany

EN, RU = 'ABCEHKMOPTXYaceopxy', 'АВСЕНКМОРТХУасеорху'
TO_RU, TO_EN = str.maketrans(EN, RU), str.maketrans(RU, EN)
WORD = re.compile('[A-Za-zА-Яа-яЁё]+')
FORMS = {'ООО', 'АО', 'ОАО', 'ТОО', 'СООО', 'ОсОО'}
KNOWN = FORMS | set('ВЕС МАССА МЕСТ МЕСТО МЕСТА НЕТТО НОМЕР СТАВКА СТРАНА МАРКА ТАРА ТЕМА АКТ НА ОТ ВСЕ ВСЕГО КОМУ ТН РФ МОСКВА РОСТОВ'.split())  # слова из похожих букв; CEMEX, CAT и COC к ним не относятся


def _kind(word):
    """ru или en, если буквы слова есть только в одном алфавите. both, если смешаны разные, и пусто, если все буквы бывают в обоих."""
    ru, en = any(c > 'z' and c not in RU for c in word), any(c <= 'z' and c not in EN for c in word)
    return 'both' if ru and en else 'ru' if ru else 'en' if en else ''


def _line(line, scan, usual):
    if not re.search('[A-Za-z]', line) or not scan and not re.search('[А-Яа-яЁё]', line):
        return line
    found = [(m.start(), m.end(), m[0], _kind(m[0])) for m in WORD.finditer(line)]
    out, at = [], 0
    for i, (a, b, word, kind) in enumerate(found):
        if not kind and word not in 'xXхХ' and not (line[a - 1:a].isdigit() or re.match(r'[-/]?\d', line[b:])):  # «40HC» и «МТ-204» разбираются отдельно
            left = next((k for *_, k in reversed(found[max(0, i - 3):i]) if k in ('ru', 'en')), '')
            right = next((k for *_, k in found[i + 1:i + 4] if k in ('ru', 'en')), '')
            near = {left, right} - {''} or {usual}
            loud = len(word) > 1 and word.isupper() and word.translate(TO_RU) not in KNOWN
            if near == {'ru'} and (scan and not loud or word.translate(TO_RU) in FORMS or len(word) < 3 and word.islower()):
                kind = 'ru'
            elif near == {'en'} and scan:
                kind = 'en'
            elif scan and word.translate(TO_RU) in FORMS and re.match(r'\s?[«"“][А-ЯЁ]', line[b:]):
                kind = 'ru'
        out += [line[at:a], word.translate(TO_RU) if kind == 'ru' else word.translate(TO_EN) if kind == 'en' else word]
        at = b
    return ''.join(out) + line[at:]


def words(text, scan=False):
    ru, en = len(re.findall('[А-Яа-яЁё]', text)), len(re.findall('[A-Za-z]', text))
    return '\n'.join(_line(x, scan, 'ru' if ru > 2 * en else 'en' if en > 2 * ru else '') for x in text.split('\n'))


# как распознавание портит номера договоров: «T30-27/045» вместо «ТЭО-27/045»
NUMBER = re.compile(r'(?<=№)\s*[\w/.-]*[^\W\d_][\w/.-]*')
PARTS = [(re.compile(r'(?<![^\W_])' + a + r'(?![^\W_])'), b) for a, b in (
    (r'[TТГ][3ЗЭ9][0OОQ]', 'ТЭО'), (r'[TТ][3ЗЭ](?=[-/])', 'ТЭ'), (r'[CС][3Э](?=[-/])', 'СЭ'), (r'[39ЗЭ][KК][CС]', 'ЭКС'))]


def _number(m):
    s = m[0]
    for rx, whole in PARTS:
        s = rx.sub(whole, s)
    return WORD.sub(lambda w: w[0] if _kind(w[0]) in ('en', 'both') else w[0].translate(TO_RU), s)


# в скане после этих знаков или рядом с ними другого слова не бывает
SEEN = [(re.compile(a), b) for a, b in (
    (r'(?<!\d)(20|40|45)(\s?)[HН][CС](?!\w)', r'\1\2HC'), (r'(?<!\d)([24])00[CС](?!\w)', r'\g<1>0DC'), (r'(?<!\d)([24])[OО](?=(?:RF|HC|HQ|DC|OT)(?!\w))', r'\g<1>0'),
    (r'(?<=\d)(\s?)(?:[kк][rTtгГт]|K[rTtгГт]|К[тТ])(?!\w)', r'\1кг'), (r'(?<=[а-яё],\s)(?:[kк][rTt]|K[rTt])(?!\w)', 'кг'),
    (r'(?<=\bCo)(\W{0,3})(?:Ца|Цд|Lta|Lid|Lt4|Ltа)(?!\w)', r'\1Ltd'), (r'(?<=\bСо)(\W{0,3})(?:Ца|Цд)(?!\w)', r'\1Ltd'),
    (r'(?<!\w)yn(?=\.\s?[А-ЯЁ\d])', 'ул'), (r'(?<!\w)nep(?=\.\s?[А-ЯЁ\d,|])', 'пер'), (r'(?<!\w)np(?=\.\s?[А-ЯЁ])', 'пр'), (r'(?<!\w)[oо]бn(?=\.)', 'обл'),
    (r'(?<!\w)r(?=\.\s?[А-ЯЁ])', 'г'), (r'(?<=\d{4} )r(?=\.)', 'г'), (r'(?<!\w)3[aа](?=\s+(?:20|40|45|1|один|одну|каждый|контейнер|конт|ед|шт|груз))', 'за'),
    (r'(?<!\w)(?:[WMИ][HН][HН]|[HН][HН][HН])(?=\W{0,3}\d{10}(?:\d\d)?(?!\d))', 'ИНН'), (r'(?<!\w)[KК](?:[ПИНH][ПИНH]|I?I?I?I)(?=\W{0,3}\d{9}(?!\d))', 'КПП'),
    (r'(?<=[a-z] )ап(?= [A-Z])', 'an'), (r'(?<!\w)Tema(?=:)', 'Тема'), (r'(?<!\w)Macca(?!\w)', 'Масса'))]
BOX = re.compile(r'(?<!\w)([A-ZА-Я]{3}[UJZ])\s?(\d(?:\s?\d){6})(?!\s?\d)')


# номер контейнера, в котором цифры и буквы приняты друг за друга: «15TU4102014», «TSTU41O2014»
FIGURE = str.maketrans('OОoоDQIliZЗзAАSsбGTBВg', '0000001112334455667889')
LETTER = {'0': 'OUDQ', '1': 'TIL', '2': 'Z', '4': 'A', '5': 'S', '6': 'G', '7': 'T', '8': 'B'}
LIKE_BOX = re.compile(r'(?<!\w)([A-ZА-Я\d]{3})([UJZ0VИЦ])\s?([\dOОoоDQIliZЗзAАSsбGTBВg]{7})(?!\w)')
NUMBERS = [(re.compile(a, re.M), b) for a, b in (
    (r'(?<![\d;])(\d{1,3}(?: \d{3})?);(\d{1,3})(?![\d;])', r'\1,\2'),  # «119;25»
    (r'(?<=\| )(\d{1,3})[,;] (\d{1,3})(?= \||$)', r'\1,\2'),  # «74, 3» в ячейке
    (r'(?<!\d)(\d\d)\. ?(\d\d)\. ?(20\d\d)(?!\d)', r'\1.\2.\3'))]


def boxes(text):
    """Испорченный номер контейнера исправляется, только если сходится контрольная цифра."""
    seen = {m[0][:4] for m in re.finditer(r'(?<!\w)[A-Z]{3}[UJZ]\d{7}(?!\d)', text) if check.container_ok(m[0])}

    def whole(m):
        head, tail = m[1].translate(TO_EN), m[3].translate(FIGURE)
        if sum(c.isdigit() for c in m[3]) < 5 or check.container_ok(head + m[2] + m[3]):
            return m[0]
        ways = [''.join(w) + ('U' if m[2] in '0VИЦ' else m[2]) + tail for w in itertools.product(*(LETTER.get(c, c) for c in head))]
        good = [w for w in ways if check.container_ok(w)]
        near = [w for w in good if w[:4] in seen]
        guessed = sum(c.isdigit() for c in m[1] + m[2])
        return near[0] if len(near) == 1 else good[0] if len(good) == 1 and guessed < 2 else m[0]
    return LIKE_BOX.sub(whole, text)


def mended(mine, theirs):
    """ИИ прочёл слово, которое распознавание испортило: «Воронеж» вместо «Воронех», «Ип» вместо «Un». Остальные слова те же."""
    a, b = re.findall(r'\w+', mine), re.findall(r'\w+', theirs)
    odd = [(x, y) for x, y in zip(a, b) if x.lower() != y.lower()]
    town = lambda x, y: strany.country(x) and not strany.country(y) and difflib.SequenceMatcher(None, x.lower(), y.lower()).ratio() > 0.7
    alien = lambda x, y: _kind(x) == 'ru' and re.search('[A-Za-z]', y) and (len(y) < 4 or re.search('[À-ÿ]', y)) and not strany.alike(x, y) and re.search('[А-Яа-яЁё]{3}', theirs)  # «Un» и «Becénas» среди русских слов
    return len(a) == len(b) and 0 < len(odd) < 3 and all(abs(len(x) - len(y)) < 3 and (town(x, y) or alien(x, y)) for x, y in odd)


def scanned(text):
    """Текст скана: алфавиты и слова, которые распознавание путает чаще всего."""
    for rx, whole in SEEN:
        text = rx.sub(whole, text)

    def box(m):
        s = m[1].translate(TO_EN) + re.sub(r'\s', '', m[2])
        return s if check.container_ok(s) else m[0]
    for rx, whole in NUMBERS:
        text = rx.sub(whole, text)
    return words(NUMBER.sub(_number, boxes(BOX.sub(box, text))), True)
