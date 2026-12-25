"""Находит в документах то, что нужно для вывода: веса и места по строкам, загрузку одного контейнера, ставки с датами и маршрутами. Сроки словами разбирает sroki.py."""
import re

import sroki
from check import squash, to_date
from sroki import COUNT, latest
from strany import ITEM, RUB, country, low
from vesa import EACH, INTEGER, KINDS, NUMBER, PIECE, TONS, WEIGHT, WITH_BOX, _cells, _kg, amount, listed, loads, packages, soft, weights

BOX = re.compile(r'[A-ZАВСЕНКМОРТХУ]{3}[UJZ][ -]?\d{6}[ -]?\d')


def human(n):
    return f'{n:,}'.replace(',', ' ').replace('.', ',')


BOXED = re.compile(r'(?m)(^|\|)([ \t]*)\d{1,2}[.)]?[ \t]+(?=[А-ЯЁA-Z][^|:\n]{2,60}:)')  # «17 Кол-во мест: 780» в накладной: 17 это номер графы


BOX_OFF, BOX_ON = r'(?:[☐□◻⬜❏❑]|\[ ?\])', r'(?:[☒☑✓✔✅■◼⊠]|\[ ?[xхvXХV+] ?\])'


def ticked(text):
    """В бланке с галочками остаётся только отмеченное: «☐ порожний ☒ гружёный» значит гружёный. Если не отмечено ничего, строка не меняется."""
    if not re.search(BOX_ON, text) or not re.search(BOX_OFF, text):
        return text
    out, block = [], []

    def one(line):
        parts = re.split(f'({BOX_OFF}|{BOX_ON})', line)
        if len(parts) < 5 or not re.search(BOX_ON, line):
            return line
        head, marks, words = parts[0], parts[1::2], parts[2::2]
        if re.search(r'\w', head) and not re.search(r'\w', words[-1]):  # «порожний ☐ гружёный ☒»: подпись стоит перед галочкой
            title = re.match(r'(.*:\s*)?(.*)', head, re.S)
            head, words = title[1] or '', [title[2], *words[:-1]]
        for mark, x in zip(marks, words):
            x = re.sub(r'^\s*\|', '', x)
            head += x if re.fullmatch(BOX_ON, mark) else ' ' + re.sub(r'^[^,;|]*', '', x)
        return re.sub(r'(?:\s*\|)+\s*$', '', re.sub(r'\s+', ' ', head)).strip()

    def flush():
        some = any(re.search(BOX_ON, x) for x in block)
        out.extend(re.sub(rf'\s*(?:\|\s*)?{BOX_ON}\s*(?:\|\s*)?', ' ', x).strip() for x in block if re.search(BOX_ON, x)) if some and len(block) > 1 else out.extend(block)
        block.clear()

    for line in text.split('\n'):
        if len(re.findall(f'{BOX_OFF}|{BOX_ON}', line)) == 1 and not re.search('[■◼]', line):  # каждая галочка на своей строке, а квадратиками отмечают и простые списки
            block.append(line)
            continue
        flush()
        out.append(one(line))
    flush()
    return '\n'.join(out)


GONE = re.compile(r'(?<![\w-])(?:[Рр]ейсы?|[Оо]тправк[уа]|[Пп]арти[юя]|[Пп]еревозк[уа]|[Зз]аявк[уа]|[Зз]аказ|(?:[Пп]ерв|[Вв]тор|[Тт]рет|[Чч]етв[её]рт)[а-яё]+\s+(?:рейс|отправк[уа]|парти[юя]|перевозк[уа]|заявк[уа]|заказ))(?![а-яё])(?:\s*№?\s*\d{1,3}(?!\d))?(?:\s*\([^)\n]*\)|\s+(?:на|от|в|из|до)\s+(?:(?!контейнер)[^,.:;()\n]){1,30}){0,3}'
                  r'\s*(?:[-–—]\s*)?(?:мы\s+|уже\s+|пока\s+|придётся\s+|нужно\s+|просим\s+){0,2}(?:отмен(?:яем|яется|или|ена|ён|ен|ить|им)|аннулиру[а-я]+|аннулирован[а-я]*|снимаем|не\s+(?:поедет|едет|состоится|нуж(?:ен|на)))(?![а-яё])')


def tidy(name, text):
    """Одно и то же пишут по-разному: «402.000 руб.», «402'000 р.», двойные пробелы, пустая строка через одну. Дальше и программа, и ИИ видят один вид."""
    t = re.sub('[\u00a0\u202f\u2007\u2009]', ' ', text)
    t = re.sub(r'(?m)^([^|\t\n:]{2,60}:[^|\t\n:]*[^|\t\n:;,\s]) {2,}(?=[А-ЯЁA-Z][^|\t\n:]{2,40}:)', r'\1; ', t)  # «Вес нетто, кг: 18 400   Вес брутто, кг: 19 900» на одной строке бланка
    t = re.sub(r'(?<![^\W\d_])(?=[OОoо\d]*\d)[OОoо\d]+(?![^\W\d_])', lambda m: re.sub('[OОoо]', '0', m[0]), t)  # в сканах «17 6OO кг», «O5.1O.2027»
    t = re.sub(r"(?<![^\W_])([24])[OОoо](?=\s?(?:HC|HQ|DC|DV|GP|НС|фут|['’]))", r'\g<1>0', re.sub(r'(?<=\d )[OО]{3}(?=\s*(?:кг|kg|т\b|тн\b|руб|шт|мест|короб|меш|пал))', '000', t))
    t = re.sub(r"(?<=\d)['’`](?=\d{3}(?!\d))", ' ', t)
    t = re.sub(r'(?<![\d.,])([1-9]\d{0,2}(?:\.\d{3})+),(\d{1,3})(?![\d.,]*\d)', lambda m: f'{m[1].replace(".", " ")},{m[2]}', t)  # «21.350,00» пишут в Европе и Вьетнаме
    dotted, spaced = r'(?<![\d.,/-])[1-9]\d{0,2}(?:\.\d{3})+(?![\d/]|[.,]\d)', lambda m: m[0].replace('.', ' ')
    t = re.sub(dotted + rf'(?=\s*(?:руб|₽|р\.|kgs?\b|кг|шт|usd|eur|cny|тенге|\$|€|{PIECE}))', spaced, t, flags=re.I)
    t = re.sub(rf'(?<![\d.,/-])[1-9]\d{{0,2}}(?:,\d{{3}})+(?![\d/]|[.,]\d)(?=\s*(?:руб|₽|р\.|usd|eur|cny|тенге|\$|€|{PIECE}))', lambda m: m[0].replace(',', ' '), t, flags=re.I)  # «402,000 руб.»
    if deal(t) or not name.lower().endswith(('.xlsx', '.xls', '.csv')) and not re.search(r'(?<![а-яa-z])(?:т|тн|тонн\w*|mt|tons?)(?![а-яa-z.])', low(t)):  # «31.160» в столбце «вес, т» это тонны
        t = re.sub(dotted, spaced, t)
    if deal(t) and re.search(comma := r'(?<![\d.,/-])[1-9]\d{%s}(?:,\d{3})+(?![\d/]|[.,]\d|\s*(?:т|тн|тонн\w*)\b)' % 2, t):  # «438,000» в столбце цен
        t = re.sub(comma.replace('{2}', '{0,2}', 1), lambda m: m[0].replace(',', ' '), t)
    t = re.sub(r'((?<=\d)|(?<=\d) ?\([а-яё ]+\)) ?р\.(?=[\s,;/)|]|$)', r'\1 руб.', re.sub(r'(?<=\d) ?т\. ?р\.', ' тыс. руб.', t))
    t = re.sub(r'(?<=\S) {2,}(?=\S)', ' ', t)
    t = re.sub(r'(?<![а-яёa-z«"“-])(?<!ООО )(?<!АО )ктк(?![а-яёa-z»"”-])', 'контейнер', t, flags=re.I)  # но не компания «КТК Транс»
    t = re.sub(r'(?<=[а-яё]) (?:N|n|No\.?|Nr\.?) ?(?=\d|[А-ЯA-Z]{1,6}[-/]?\d)', ' № ', t)  # «Заявка N 1207»
    lines = t.split('\n')
    for mark, few in (r'(?<=\S)\t+(?=\S)', 1), (r';(?! |$)', 2):  # таблица, вставленная из Excel или из выгрузки с «;»
        count = [len(re.findall(mark, x)) for x in lines]
        lines = [re.sub(mark, ' | ', x) if n >= few and n in count[max(0, i - 1):i] + count[i + 1:i + 2] else x for i, (x, n) in enumerate(zip(lines, count))]
    t = '\n'.join(lines)
    if not deal(t):  # «Рейс 1 (дверные блоки, 2х40HC, 15 июня) отменяем»: сказанное о нём больше не нужно
        t = GONE.sub('', t)
    if len(lines) > 6 and sum(not x.strip() for x in lines) > 0.4 * len(lines):  # пустая строка после каждой
        t = '\n'.join(x for x in lines if x.strip())
    return ticked(t)


def asked(text):
    """В чате вопрос и ответ на него одной строкой: «Когда грузим? — 17 и 18 февраля»"""
    out = []
    for line in text.split('\n'):
        said = sroki.STAMP.match(line)
        if said and out and sroki.STAMP.match(out[-1]) and out[-1].rstrip().endswith('?') and '? — ' not in out[-1]:
            out[-1] = f'{out[-1].rstrip()} — {re.sub(r"^[^:?]{2,40}:", "", line[said.end():]).strip()}'
        else:
            out.append(line)
    return '\n'.join(out)


def ours(docs):
    """В выгрузке из 1С бывают строки сразу по нескольким заявкам. Остаются строки той заявки, о которой говорят остальные документы."""
    key, out = lambda x: re.sub(r'\W', '', x), []
    docs = [(name, tidy(name, text)) for name, text in docs]
    for name, text in docs:
        if len(BOXED.findall(text)) > 3 and not deal(text):
            text = BOXED.sub(r'\1\2', text)
        text = asked(text)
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
            kind = lambda cells: [next((k for k, rx in KINDS.items() if re.search(rx, low(c)) and not re.search(WITH_BOX, low(c))), None) for c in cells]
            if len(cells) > 1 and any(kind(cells)) and not re.search(r'\d', re.sub(r'(20|40|45)(?=\D|$)|(?<=м)[23]\b', '', line)):  # «Объём, м3» это ещё шапка
                if head and not table and idle == 0 and len(cells) <= len(head[1]) and not cells[0]:
                    cells = _heads(head[1], cells)
                head, table, idle = (kind(cells), cells), None, 0
                continue
            total = TOTAL.match(low(' '.join(cells)).strip())
            cells = _row(cells, len(head[0]), None) or cells if head and len(cells) > 2 else cells
            if head and len(cells) == len(head[0]):
                values = {}
                for kind, title, c in zip(*head, cells):
                    if kind and kind not in values and re.fullmatch(NUMBER, c.strip()):
                        unit = low(title)
                        n = amount(c, bool(re.search(TONS, unit)))
                        if n > (10 ** 6 if kind == 'places' else 5 * 10 ** 7):  # это код товара, а не количество
                            continue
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
    out += [{'file': name, 'line': line, 'rows': rows, 'boxes': count, 'total': {}} for name, line, rows, count in listed(docs)]
    for t in out:
        every = [k for k in KINDS if all(k in r for r in t['rows'])]
        t['sums'] = {k: amount(str(round(sum(r[k] for r in t['rows']), 3))) for k in every} | {k: n for k, n in t['total'].items() if any(k in r for r in t['rows'])}
        t['same'] = {k: t['rows'][0][k] for k in every if len({r[k] for r in t['rows']}) == 1}
    return out


# на этих словах предложение не кончается: «получатель ООО», а название на следующей строке
HANGING = r'(?:[,(-]|\b(?:[Вв]|[Нн]а|[Сс]о?|[Ии]з|[Оо]т|[Дд]о|[Пп]о|[Кк]о?|[Уу]|[Зз]а|[Дд]ля|[Ии]|или|а|но|через|[Сс]танци\w+|[Гг]ород\w*|[Пп]орт\w*|ООО|АО|ТОО|ПАО|ЗАО|[Кк]омпани\w+|[Фф]ирм\w+|[Зз]авод\w*' \
          r'|[Оо]тправител\w*|[Пп]олучател\w*|[Ээ]кспедитор\w*|[Кк]лиент\w*|[Дд]оговор\w*|наш\w*|the|of|to|from|at|in|for|and|by|with))$'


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
        label = kind == 'mail' and re.match(r'[^\W\d][^\s.:;,|()–—]*(?:\s+[^\s.:;,|()–—]+){0,3}\s*(?::|\s[–—-]\s)\s*\S', line) and not re.search(HANGING, last)  # «код груза – 081066» в письме начинает новую строку и с маленькой буквы
        soft = open_ and re.match(r'(?!\d{1,2}[.)]\s)[а-яёa-z0-9(«"]', line) and (kind == 'pdf' or not fits and not label)  # «2) 20 мест» это новый пункт
        full = open_ and not fits and (kind == 'pdf' or re.search(HANGING, last)) and re.match(r'[А-ЯЁA-Z№]', line) and not re.match(r'\W*[А-ЯЁA-Z][^|:]{1,45}:|[А-ЯЁA-Z\W\d]{6,}$', line) and not HEADING.match(low(line)) and not HEADING.match(low(last))
        name = kind == 'pdf' and last.count('«') > last.count('»') and re.match('[^«]*»', line)  # «Наша Логистика» разрезано посреди названия
        if (len(last) > 45 and (cut or soft or full) or name) and ' | ' not in last + line and not re.match(ITEM, low(line)):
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
PRICE, MONEY = r'\bставк|стоимост|вознагражд|\bцен[аыуе]\b|тариф|\bprice\b|\brates?\b', RUB + r'|\brub\b|\brur\b'
FOREIGN = r'\busd\b|\$|доллар|\bcny\b|\brmb\b|юан|\beur\b|€|\bевро\b|тенге|\bkzt\b'
DEAD = r'прежн|не применя|утрат|отмен|ранее|прекращ|хранени|вместо'
EXTRA = r'дополнительн\w+ (?:услуг|работ|расход|сбор|оплат)|дополнительно\b|предоплат|аванс'  # всё, что платят сверх ставки или частями
SMALL = r'уведомл|оповещ|пломб|креплени|взвешив|перетарк|оформлени|раскредит|хранени|доставк\w* документ|сертификат'  # мелкие услуги рядом со ставкой: «уведомление о прибытии 5 000 рублей»
PART = r'(?:стоимост\w*|цен\w+) (?:\w+ )?(?:груза|товара)|объявленн|страхов|в том числе|из них|из которых'  # сумма внутри другой суммы или цена самого груза
CHEAPER = r'(?:(?<!со )(?<!учетом )\bскидк|надбавк|наценк|доплат|бонус|компенсац)\w*(?:\s+(?!ставк|тариф|стоимост)[а-я]+){0,3}\s*[-–—:]?\s*$'  # «скидка 2 000 рублей с контейнера»: это не ставка
FINE = r'\bпрост(?:ой|оя|ое|оев)\b|штраф|\bпен[яи]\b|неустойк|сверхнорматив|\bза (?:отказ|отмен|срыв|непредъявлен)'  # суммы за нарушения, а не за перевозку
HEADING = re.compile(r'^\W*(договор|дополнительное соглашение|доп\. ?соглашение|приложение|протокол|спецификация|соглашение|заявка|счет)\b[^\n]{0,120}?\bот\s+(\d{1,2}\.\d{1,2}\.\d{4})', re.I)


def feet(text):
    return {a or b for a, b in re.findall(SIZE, soft(low(text)))}  # «контейнеры двадцатки» тоже размер


def _state(t):
    """О порожнем контейнере речь (True), о гружёном (False) или не сказано (None)."""
    return True if 'порожн' in t else False if re.search(r'груж[её]?н|с грузом|\bloaded\b|\bladen\b', t) else None


def _row(cells, width, above):
    """Строка таблицы на всю ширину или None. Excel не пишет пустые ячейки в конце строки, а объединённая ячейка стоит только в первой из своих строк."""
    if not 2 <= len(cells) <= width or width - len(cells) > 2:
        return None
    first = next((i for i, c in enumerate(cells) if c), 0)
    return [*(above or cells)[:first], *cells[first:], *[''] * (width - len(cells))]


def _heads(top, sub):
    """Шапка в две строки одной строкой: «Вес, кг» над «нетто» и «брутто». Пустая ячейка справа от объединённой относится к ней же."""
    out, over = [], ''
    for h, c in zip(top, [*sub, *[''] * (len(top) - len(sub))]):
        over = h or over
        out.append(f'{over} {c}' if c else h)
    return out


def _columns(cells, titled):
    """Столбцы таблицы, где стоит цена: [(номер, размеры, порожний ли, с НДС ли)]. titled: про ставки сказано строкой над таблицей."""
    out, priced = [], any(re.search(PRICE, low(c)) or re.search(RUB, low(c)) and (feet(c) or re.search('контейнер|порожн|гружен', low(c))) for c in cells)
    if re.search(f'{EXTRA}|{FINE}', low(' | '.join(cells))):
        return []
    for i, c in enumerate(map(low, cells)):
        tax = re.search(r'\bндс\b|\bvat\b', c)
        if tax and not re.search(r'\bбез\b|\bс\b|вкл|учет|excl|incl', c):  # столбец самого налога
            continue
        if re.search(PRICE, c) and not re.search('услови|включ|валют|срок', c) or (priced or titled) and (tax or re.fullmatch(rf'\W*(?:контейнер\w*\W*)?(?:за\s+)?(?:{SIZE})\w*\W*(?:руб\w*\W*)?', c) or (feet(c) or _state(c) is not None) and re.fullmatch(rf'(?:\W*(?:контейнер\w*|порожн\w*|гружен\w*|за|в|футов\w*|руб\w*|(?:{SIZE})\w*))+\W*', c)):
            out.append((i, feet(c), _state(c), None if not tax else not re.search(r'\bбез\b|excl', c), cold(c)))
    return out


def plainly(line):
    """Строка, где названия компаний закрыты той же длиной: «Ставка Плюс» и «Контейнер Сервис» не должны путать"""
    return sroki.NAMES.sub(lambda m: m[1] + '«' + '#' * (len(m[0]) - len(m[1]) - 2) + '»', line)


def owner(t):
    """Чей контейнер: экспедитора (coc), клиента или отправителя (soc) или не сказано (None)"""
    of = r'контейнер\w*\s+(?:[^\s:;,]+\s+){0,3}?\(?'
    gives = r'контейнер\w*\s+(?:да[её]т|дадут|предоставля\w+|предоставит|обеспечива\w+|обеспечит|подбер[её]т|пода[её]т)\s+(?:сам\w*\s+)?'
    ours = re.search(rf'{gives}(?:экспедитор|исполнител|перевозчик|оператор|лини)|\bcoc\b|{of}(?:экспедитора|исполнителя|перевозчика|оператора|линии)\b|(?<![а-я])ваш\w*\s+контейнер|контейнер\w*\s+ваш', t)
    theirs = re.search(rf'{gives}(?:клиент|заказчик|(?:грузо)?отправител|грузовладел)|\bsoc\b|{of}(?:клиента|заказчика|(?:грузо)?отправителя|грузовладельца)\b|(?<![а-я])(?:наш|сво|собственн)\w*\s+контейнер|контейнер\w*\s+(?:наш|сво|собственн)', t)
    return None if bool(ours) == bool(theirs) else 'coc' if ours else 'soc'


def risky(t):
    """Опасный груз (True), обычный (False) или не сказано (None): у экспедитора это разные ставки"""
    if re.search(r'не\s?опасн|\bобычн|генеральн\w* груз|non-?\s?(?:dg|hazard|danger)', t):
        return False
    return True if re.search(r'\bопасн\w* груз|груз\w* (?:[а-я]+ )?опасн|класс\w* опасност|\bопасн\w*\W{0,3}\d|\b(?:un|оон)\W{0,3}\d{4}\b|\bdg\b|dangerous|hazard|\bclass\s?[1-9]\b', t) else None


def cold(t):
    """Рефрижераторный контейнер (True), обычный сухой (False) или не сказано (None): и это разные ставки"""
    if re.search(r'\bсух(?:ой|ие|их|ого|ом)\b|(?<![а-я])универсальн|\bdry\b|\bне\s?реф', t):
        return False
    return True if re.search(r'(?<![а-я])реф(?!ер[ае]|орм|лек)|\breefer|\b(?:20|40|45)\s?r[fhe]\b|температурн\w* режим|режим\w*\W{1,3}(?:минус|[-–+]?\s?\d)', t) else None


def liquid(t):
    """Наливной груз во флекситанке: ставка для него бывает своя"""
    return bool(re.search(r'флекси|flexi|(?<![а-я])налив(?:н|ом)', t))


def load(t):
    """Для какого веса в контейнере ставка: «до 24 тонн» это (0, 24), «свыше 24 тонн» это (24, 99), не сказано: None"""
    n = r'(\d{2}(?:[.,]\d+)?)\s*(?:т\b|тн\b|тонн)'
    more, less = re.search(rf'(?:\bот|свыше|более|больше|тяжелее)\s+{n}', t), re.search(rf'(?:\bдо|не более|не свыше|не тяжелее|менее|легче)\s+{n}', t)
    more = None if more and re.search(r'\bне\s*$', t[:more.start()]) else more
    return (float(more[1].replace(',', '.')) - (more[0].startswith('от')) * .001 if more else 0, float(less[1].replace(',', '.')) if less else 99) if more or less else None


def rates(docs):
    """Все ставки из документов с условиями: [{sum, file, line, date, title, sizes, empty, dead, about, span, tax}]. Дата и название берутся из заголовка договора, приложения или соглашения.
    span: за какие отправки ставка действует, tax: сумма с НДС (True), без него (False) или не сказано (None)."""
    out = []
    for name, text in docs:
        title, when, columns, width, route, named, valid, given, above, top, over = '', None, [], 0, '', -9, None, None, None, (-9, []), ''
        written = sroki.written(text)
        for number, line in enumerate(text.split('\n')):
            t, cells = low(plainly(line)), _cells(line)
            if m := HEADING.match(t):
                title, when, route, valid = re.split(r'\s+к договору|\s+о ставк', line.strip())[0][:120], to_date(m[2]), '', None
            if not cells and re.search('маршрут', t):
                route = line
            if not cells and re.search(PRICE, t):
                named = number
                if t.rstrip().endswith(':'):  # «Ставки, руб. за контейнер 40HC:», а ниже строки «станция – станция: сумма»
                    over = '' if re.search(FOREIGN, t) and not re.search(MONEY, t) else line
            day = when or written
            item = lambda n, s, about, sizes, empty, dead, tax=None, near='': {'sum': n, 'file': name, 'line': line, 'date': when, 'title': title, 'sizes': sizes, 'empty': empty, 'dead': dead, 'tax': tax,
                                                                     'about': about + ' ' + (route if 'маршрут' not in t else ''), 'span': sroki.span(near, day) or sroki.span(s, day) or valid, 'whose': near and owner(low(near)) or owner(low(about)) or owner(low(over)), 'risky': risky(low(near or about)), 'cold': cold(low(near or about)), 'liquid': liquid(low(near or about)), 'load': load(low(near or about)), 'many': False}
            if top[0] == number - 1 and 1 < len(cells) <= width and not cells[0] and not re.search(r'\d{4}', re.sub(r'\s', '', line)):
                cells = _heads(top[1], cells)
            if len(cells) > 1 and not re.search(r'\d{4}', re.sub(r'\s', '', line)) and (fresh := _columns(cells, number - named < 4)):
                columns, width, above, top = fresh, len(cells), None, (number, cells)
                given = next((i for i, c in enumerate(cells) if re.search('включ|вход[ия]т|услови|состав', low(c))), None)
                about = given is not None and not re.search('включ|вход[ия]т', low(cells[given]))
                continue
            if columns and (row := _row(cells, width, above)):
                above, whole = row, ' | '.join(row)
                for i, sizes, empty, tax, chill in columns:
                    if (m := re.fullmatch(rf'({NUMBER})(?:\s*(?:{MONEY})[^\d]*)?', low(row[i]))) and amount(m[1]) >= 5000:
                        out.append(item(amount(m[1]), whole, whole, sizes or feet(whole), empty if empty is not None else bool(_state(low(whole))), False, tax) | {'given': row[given] if given is not None and given != i and not (about and not re.search('включ|вход[ия]т|тариф|платформ|охран|предоставл|экспедир|оформл', low(row[given]))) else ''} | ({} if chill is None else {'cold': chill}))
                continue
            columns = [] if cells or not line.strip() else columns
            if over and not cells and (m := ROW.match(line)) and amount(low(m['sum'])) >= 5000:
                o = low(over)
                out.append(item(amount(low(m['sum'])), line, line, feet(line) or feet(over), _state(t) if _state(t) is not None else _state(o), bool(re.search(f'{DEAD}|{FINE}|{EXTRA}', o)),
                                None if 'ндс' not in o else not re.search(r'без (?:учета )?ндс', o), over) | {'many': True})
                continue
            if not re.search(PRICE + '|' + RUB, t) or not re.search(MONEY, t):
                if re.search(r'\bставк|цен[аы]|стоимост|услови', t) and re.search('действ|применя|период|отправ', t) and not re.search('договор', t) and (d := sroki.span(line, day)):  # срок действия отдельной фразой
                    valid = d
                    for r in out:
                        if (r['file'], r['title'], r['span']) == (name, title, None):
                            r['span'] = d
                continue
            for part in re.split(r'(?<=[.;])\s+(?=[А-ЯЁA-Z\d])', line):
                p, before = re.sub(INDEX + r'|№\W{0,3}\d+', lambda m: '#' * len(m[0]), low(plainly(part))), 0  # не деньги
                rub = lambda m: amount(m[1], bool(re.match(r'\s*тыс', p[m.end():])))
                moved = re.search(rf'\b(?:со?|вместо)\s+{SUM}(?:\s*(?:{MONEY})[а-я]*\.?)?(?=\s*,?\s+(?:на|до|теперь|будет)\s+{SUM})', p) if re.search('меня|измен|повы[шс]|сни[жз]|увелич|уменьш|индекс|теперь|вместо', p) else None
                if moved:  # старая сумма больше не действует
                    p = p[:moved.start()] + '#' * len(moved[0]) + p[moved.end():]
                hits = [m for m in re.finditer(SUM, p) if rub(m) >= 5000 and not re.search(r'(№|от|до|с) ?$', p[:m.start()]) and not re.match(r'\d{4}$', m[1]) or re.match(rf'\s*(?:{MONEY})', p[m.end():])]
                ends = [m.start() for m in hits[1:]] + [len(p)]
                behind = len(hits) > 1 and not feet(p[:hits[0].start()]) and _state(p[:hits[0].start()]) is None  # «371 400 рублей за 40HC, 289 000 рублей за 20DC»: условие стоит после суммы
                chains = [m.start() for m in CHAIN.finditer(part)] if len(hits) > 1 else []  # «А – Б 187 500 рублей, А – В 201 300 рублей»: у каждой суммы свой путь
                own = lambda m, end: part if len(chains) < 2 else part[before:m.end()] if chains[0] < hits[0].start() else part[m.start():end]
                sizes, empty = set(), None
                for m, end in zip(hits, ends):
                    head, tail = p[before:m.start()], p[m.end():end]
                    if behind:
                        sizes, empty = feet(tail) or sizes, _state(tail) if _state(tail) is not None else empty
                    else:
                        sizes, empty = feet(head) or sizes or feet(tail), _state(head) if _state(head) is not None else empty
                    dead = bool(re.search(DEAD, head[-60:]) or re.search('не применя|утрачива|отмен', tail[:60]) or re.search(f'{FINE}|{EXTRA}', p[:m.start()]) or before and rub(m) < rub(hits[0]) and re.search(SMALL, head[-60:]) or re.search(PART, head) or re.search(CHEAPER, head) or re.match(rf'\s*(?:{MONEY})[а-я]*\.?[^.,;]{{0,20}}(?:\s(?:в|за)\s+(?:кажд\w+\s+|один\s+|1\s+)?|\s*/\s*)(?:сут|день|teu\b|тэу\b|дфэ\b)', tail))
                    out.append(item(rub(m), part, own(m, end), sizes or feet(p) or feet(over), empty, dead, near=head if len(hits) > 1 else '') | {'many': len(chains) > 1} | ({'date': written, 'title': f'письмо от {written:%d.%m.%Y}'} if moved and written and not when else {}))
                    before = m.end()
    return out


SOME = r'(?<![\w№./,-])(?<!\d )(\d{1,3}|' + '|'.join(sorted(COUNT, key=len, reverse=True)) + r')(?!(?![xх]\s?(?:20|40|45))[\w/]|[.,]\d|\s\d{3}(?!\d)|-\d)(?:\s*\([^)\d]*\))?'
FEET = r"(?:20|40|45)(?:\s*['’](?:\s?(?:hc|hq|dc|dv|gp)\b)?|\s*-?\s*(?:ти|х)?\s*фут\w*\.?|\s*ф\b\.?|\s?(?:hc|hq|dc|dv|gp|ft|pw|rf|fr|ot|nor)\b)"
NOT_BOXES = rf'(?!\s*(?:-?(?:ти|х)\s*)?(?:фут|ф\b|hc|hq|dc|dv|gp|ft|кг|kg|т\b|тонн|%|сут|дн|час|руб|₽|x\s?\d|м3|м³|м2|куб|литр|экз|[а-я]*(?:январ|феврал|март|апрел|ма[йя]\b|июн|июл|август|сентябр|октябр|ноябр|декабр))|\s+(?:[а-я]+\s+)?{PIECE})'


REMOVED = r'\bсним|отмен[яи]|отказ|\bубира|\bубер|\bубра|исключ|\bминус\b|вычерк|не нуж[енн]|не поед|не ед[еу]т|аннулир'
LOTS = r'(?:парти|отправк|отправлени|платформ|вагон|рейс|этап|состав|поезд|сцепк)[а-я]*'  # «две партии по 2 контейнера»
SECTION = r'(?:труб|профил|угол[ок]|швеллер|балк|брус|доск|плит|лист|сечени|размер|кабел|полос|квадрат|сет[кч]|рейк|раскладк|формат)[а-я]*\W{1,3}(?:[а-я]+\W{1,2}){0,3}$'


def boxes(docs):
    """Сколько контейнеров, если это сказано словами или как «4х40HC»: (число, файл, строка) или None, когда в документах названы разные числа."""
    out = {}
    many = rf'{SOME}\s*(?:шт\.?\s*)?'
    for name, text in docs:  # заказ из 1С: «Перевозка груза в контейнере 40HC | 3 | конт | 312 000,00»
        goods = []
        for line in text.split('\n') if not deal(text) else ():
            cells = _cells(line)
            if (at := next((i for i, c in enumerate(cells) if i > 1 and re.fullmatch(rf'(?:конт\w*|ктк|cntrs?|containers?)\.?(?:\s*{FEET})?', low(c)) and re.fullmatch(r'\d{1,3}(?:[.,]0+)?', cells[i - 1])), None)):
                goods.append((int(float(cells[at - 1].replace(',', '.'))), name, line))
        if len(goods) > 1 and not any(re.search(r'перевоз|услуг|тариф|охран|экспедир|предоставл|оформл|фрахт|доставк|погруз|хранени|сбор', low(x[2])) for x in goods):  # «Печенье | 2 | конт. 40HC», «Вафли | 1 | конт. 40HC»: разный груз, всего три
            goods = [(sum(x[0] for x in goods), *goods[0][1:])]
        for x in goods:
            out.setdefault(x[0], x)
    word = r'(?:(?:порожн|груж|морск|стандартн|универсальн|крупнотоннажн|собственн|наш)\w*\s+)*'
    forms = [re.compile(x) for x in (
        rf'{many}[xх×*]\s*(?:20|40|45)(?!\d)', rf'{FEET}\s*[xх×*]\s*{SOME}', rf'{many}{word}(?:{FEET}\s*)?{word}контейнер(?!\w*\s+(?:в|за)\s+(?:месяц|год|недел|сутк|квартал|день|смен))', rf'{many}{FEET}',
        rf'{FEET}\s*(?:контейнер\w*)?\W{{0,4}}{SOME}\s*шт', rf'контейнер(?:ов|ы|а)?\s*(?:{FEET}\s*)?(?:[:|=–—(-]\s*)?(?:(?:теперь|будет|нужно|всего|станет|стало|потребуется|едет)\s+){{0,2}}{SOME}{NOT_BOXES}',
        rf'контейнер[^.;|\d]{{0,30}}(?:{FEET})?[^.;|\d]{{0,35}}?[\s,|]{SOME}\s*шт(?!\W{{0,3}}(?:в|на) (?:кажд\w+ )?контейнер)', rf'контейнер[а-я]*\s*(?:\([^)]*\)\s*)?(?:,?\s*(?:шт|колич\w*|кол-во|amount|quantity|qty|count)\w*\.?\s*)?[|:]\s*{SOME}{NOT_BOXES}', rf'(?:кол|qty|quantity|number|no\.? of|числ|сколько)[^|:\d]{{0,30}}контейнер[^|:\d]{{0,25}}[|:]\W*(?:{FEET}\W*)?{SOME}{NOT_BOXES}')]
    for name, text in docs:
        kind, about = False, re.search('контейнер|ктк|container', low(text))
        for line in (x for part in text.split('\n') for x in re.split(r'(?:(?<=[а-яёa-zA-Z\d»)][а-яёa-zA-Z\d»)][.;!])|(?<=\s\d[.;!]))\s+(?=[А-ЯЁA-Z][а-яёa-z])' if re.search(r'\bставк|стоимост|' + RUB, low(part)) else r'(?<=[.;])\s+(?=[А-ЯЁA-Z][^\W\d][\w ,-]{1,40}:)', part)):
            t = re.sub(r'(?<![а-яa-z])(?:ктк|конт|cntrs?|containers?)(?![а-яa-z])\.?', 'контейнер', soft(low(line)))
            t = re.sub(r'(?<![а-яa-z])(?:единиц\w*|ед|штук\w*|units?(?: of)?|pcs)(?![а-яa-z])\.?', 'шт', t)
            t = re.sub(rf'(?:\bвместо|\bа не|instead of)\s+(?:[а-яa-z]+\s+){{0,2}}{SOME}(?![а-я\d])', ' ', latest(t))
            last, kind = kind, bool(re.match(rf'\W*(?:\d{{1,2}}[.)]\s*)?(?:тип|вид|размер|типоразмер)\w*(?:\s+контейнер[^|:]*[|:]|\s*[|:]\s*{FEET})', t))  # «Тип контейнера | 40HC», строкой ниже «Количество | 4»
            if re.search(RUB, t) or re.search(r'\bставк|стоимост', t) and (deal(text) or re.search(r'\d{2,3}\s?\d{3}(?!\d)', t)):  # но не «просим дать ставку и принять 4 контейнера»
                continue
            if (lots := re.search(rf'{SOME}\s+(?:[а-я]+\s+)?{LOTS}(?![^;]*(?:в (?:день|сутки|неделю|месяц)|недельн))[^;|]{{0,60}}?\bпо\s+{SOME}\s+(?:[а-я]+\s+)?(?:контейнер|{FEET})', t)):  # «3 платформы, на каждой по 2 контейнера»
                a, b = (int(x) if x.isdigit() else COUNT[x] for x in lots.groups()[:2])
                out.setdefault(a * b, (a * b, name, line))
                continue
            found = [m for rx in forms for m in rx.finditer(t)] + (list(re.finditer(rf'(?:едут|поедут|оста[её]тся|остаются|останется|останутся|отправляем|вез[её]м)\s+(?:только\s+|всего\s+)?{SOME}(?=\s*(?:[.,;!)]|$))', t)) if 'контейнер' in t else [])
            if m := re.match(rf'\W*(?:\d{{1,2}}[.)]\s*)?(?:количество|кол-во|qty|quantity)(?:\W{{1,3}}шт)?\W{{0,2}}[|:]\s*{SOME}\s*(?:шт)?\W*$', t) if last else re.search(rf'количеств\w*[^\d|]{{0,30}}\|?\s*{SOME}\s*шт', t) if about else None:
                found.append(m)
            for m in found:
                n = int(m[1]) if m[1].isdigit() else COUNT[m[1]]
                if re.search(r'№\s*$|(?:не менее|не более|от|до|более|свыше|минимум|максимум|около)\s*$', t[:m.start()]) or n > 200:
                    continue
                if re.fullmatch(r'\d{1,3}\s*[xх×*]\s*(?:20|40|45)', m[0]) and (re.match(r'\s*(?:[xх×*]\s*\d|мм|см|м\b)', t[m.end():]) or re.search(SECTION, t[:m.start()])
                                                                                or n >= 20 and 'контейнер' not in t and not re.match(r"\s*(?:hc|hq|dc|dv|gp|фут|ф\b|['’])", t[m.end():])):
                    continue  # «труба профильная 40х20х2», «уголок 45х45»: это размер товара
                if m[0].startswith('контейнер') and (re.fullmatch(r'контейнер[а-я]*\s*', t[m.start():m.start(1)]) and n in (20, 40, 45) or re.fullmatch(r'контейнер\s*', t[m.start():m.start(1)]) and re.match(r'\s*[:.)–—|]\s*\S', t[m.end(1):]) or re.search(rf'(?:{PIECE}|\bвес|\bмасс|нетто|брутто|загрузк|груза)[^.;,|]{{0,30}}$|(?:в|на|за)\s+(?:одн\w+|кажд\w+|1)\s*(?:\([^)]*\)\s*)?$', t[:m.start()])):
                    continue  # «контейнер 40, нетто …», «контейнер 2: 14 мест», «мест в одном контейнере: 18»
                if re.search(REMOVED, re.split(r'[.,;]', t[:m.start()])[-1] + m[0] + re.split(r'[.,;]', t[m.end():])[0]):  # «один контейнер снимаем, едут три»
                    continue
                if n > 1 or n and not re.search(r'(за|в|на|с|для|вес|тара)\s*$', t[:m.start()]) and not re.search(EACH, t) and not re.search(r'одн(?:ого|ому|ом|ой)\b', m[0]):
                    out.setdefault(n, (n, name, line))
    if len(out) > 1:
        out.pop(1, None)  # «1 контейнер» рядом с другим числом это пример расчёта на один контейнер
    if not out and len(rows := listed(docs)) == 1 and rows[0][3]:  # «Контейнер 1: …», «Контейнер 2: …»
        return rows[0][3], *rows[0][:2]
    for name, text in docs if not out else ():  # в столбце стоят размеры «40HC», а в строке «Итого» под ними число контейнеров
        sized = []
        for line in text.split('\n') if not deal(text) else ():
            cells = _cells(line)
            if cells and re.match(r'\W*(?:итого|всего|total)', low(cells[0])):
                if any(re.fullmatch(r'\d{1,3}', c) and int(c) == len(sized) and all(len(x) > i and re.fullmatch(rf'\W*{FEET}\W*', low(x[i])) for x in sized) for i, c in enumerate(cells) if i):
                    return len(sized), name, line
                sized = []
            elif len(cells) > 2:
                sized = [*sized, cells] if any(re.fullmatch(rf'\W*{FEET}\W*', low(c)) for c in cells) else []
    for name, text in docs if not out else ():  # столбец «Кол-во контейнеров», а числа строками ниже
        at, total, row = None, 0, ''
        for line in text.split('\n') if not deal(text) else ():
            cells = _cells(line)
            if at is not None and len(cells) > at and re.fullmatch(r'\d{1,3}(?:[.,]0+)?', cells[at]) and not re.match(r'\W*(?:итого|всего|total)', low(cells[0])):
                total, row = total + int(float(cells[at].replace(',', '.'))), row or line
            elif total:
                break
            else:
                at = next((i for i, c in enumerate(cells) if BOX_COLUMN.match(low(c))), None) if len(cells) > 2 and not re.search(r'\d', line) else None
        if total:
            out.setdefault(total, (total, name, row))
    return next(iter(out.values())) if len(out) == 1 else None


BOX_COLUMN = re.compile(r'\W*(?:(?:кол|qty|quantity|number|no\.? of|числ)[^|:\d]{0,30}(?:контейнер|ктк|container|cntr)|(?:контейнер|ктк|container|cntr)\w*\W{0,3}(?:шт|кол|qty|pcs))')


def fewer(docs):
    """«Из пяти контейнеров два отменяем», «один контейнер снимаем»: (сколько было или None, сколько убрали, файл, строка) или None."""
    number = lambda x: int(x) if x.isdigit() else COUNT[x]
    for name, text in docs:
        for line in re.split(r'\n|(?<=[а-яёa-z\d»)][а-яёa-z\d»)])[.;!]\s+', text) if not deal(text) else ():
            t = re.sub(r'(?<![а-яa-z])(?:ктк|конт)(?![а-яa-z])\.?', 'контейнер', soft(low(line)))
            for part in re.split(r'[,:]\s+', t) if 'контейнер' in t else ():
                if not re.search(REMOVED, part) or re.search(PIECE + r'|\bвес|нетто|брутто', part):
                    continue
                part = re.sub(rf'(?<=\s){FEET}', ' ', part)
                if pair := re.search(rf'\bиз\s+(?:[а-я]+\s+)?{SOME}(?:\s+[а-я]+){{0,3}}?\s+{SOME}|{SOME}(?:\s+[а-я]+){{0,3}}?\s+из\s+(?:[а-я]+\s+)?{SOME}', part):
                    was, gone = (number(x) for x in ((pair[1], pair[2]) if pair[1] else (pair[4], pair[3])))
                    if 0 < gone < was:
                        return was, gone, name, line
                elif 'контейнер' in part and len(some := re.findall(SOME, part)) == 1:
                    return None, number(some[0]), name, line
    return None


BOX_KIND = re.compile(rf'{SOME}\s*(?:шт\.?\s*)?(?:[xх×*]\s*|контейнер\w*\s*(?:по\s*)?)?(?P<feet>20|40|45)\s*[\'’]?\s?(?P<kind>hc|hq|dc|dv|gp|rf|ot|фут\w*)(?![а-яa-z])')


def mixed(docs):
    """В одной заявке контейнеры двух видов: «кирпич, 2х20DC, 26 паллет, и кровля, 1х40HC, 30 паллет» → {поле: (сумма, слагаемые, файл, строка)}. Места и веса складываются, если их столько же, сколько видов."""
    for name, text in docs:
        lines = text.split('\n')
        rows = []
        for i, line in enumerate(lines if not deal(text) else ()):
            t = latest(soft(low(line)))
            hits = [] if re.search(r'\bставк|стоимост|или|либо|вместо|\bor\b|' + RUB, t) else [(int(m[1]) if m[1].isdigit() else COUNT[m[1]], m['feet'], 'hc' if m['kind'] in ('hc', 'hq') else m['kind'] if m['kind'] in ('rf', 'ot') else '') for m in BOX_KIND.finditer(t)]
            if hits:
                rows = rows + [(i, line, hits)] if rows and i - rows[-1][0] == 1 else rows if sum(len(x) for *_, x in rows) > 1 else [(i, line, hits)]
        hits = [x for *_, some in rows for x in some]
        if len(hits) < 2 or len({x[1:] for x in hits}) != len(hits):  # каждый вид назван один раз
            continue
        part = '\n'.join(line for _, line, _ in rows)
        out = {'containers': (sum(x[0] for x in hits), [x[0] for x in hits], name, rows[0][1])}
        t = latest(soft(low(part)))
        for key, rx in (('places', rf'({INTEGER})\s*(?:[а-я]+\s+)?{PIECE}'), ('net_kg', rf'(?:{KINDS["net_kg"]})\D{{0,12}}?({NUMBER})\s*({TONS}|кг|kg)'), ('gross_kg', rf'(?:{KINDS["gross_kg"]})\D{{0,12}}?({NUMBER})\s*({TONS}|кг|kg)')):
            some = [amount(m[1]) * (1 if key == 'places' or re.match('кг|kg', m[2]) else 1000) for m in re.finditer(rx, t)]
            if len(some) == len(hits):
                out[key] = (amount(str(round(sum(some), 3))), some, name, rows[0][1])
        return out
    return {}


def single(docs):
    """«Сборный груз в одном контейнере», «1 контейнер 40HC, 412 мест»: место, где назван один контейнер. Годится, только если о других контейнерах нигде не сказано."""
    for name, text in docs:
        if not deal(text):
            for line in text.split('\n'):
                t = low(line)
                if re.search(r'(?:(?<![\w№./,-])1|\bодин|\bодном|\bодним)\s+(?:[а-я]+\s+)?(?:(?:20|40|45)\S*\s+(?:футов\w*\s+)?)?(?:контейнер(?!ов)|ктк|container)|контейнер[^.;|\d]{0,12}(?:(?:20|40|45)\s?(?:hc|hq|dc|dv|фут\w*)\s+)?один\b|(?<![\d.,/-])1\s*[xх×*]\s*(?:20|40|45)', t) \
                        and not re.search(r'\bсут|\bдн|\bчас|загрузк|' + RUB, t):
                    return name, line
    return None


def limit(docs):
    """Больше скольких тонн в контейнер не грузить: «в контейнер не более 26 тонн». {'cargo_kg': (вес, файл, строка)}. Общие слова договора не считаются."""
    top = rf'(?:не\s+(?:более|больше|свыше)|максимум|максимально|макс\.?|до)\s+{WEIGHT}'
    for name, text in docs:
        for line in text.split('\n') if not deal(text) else ():
            if m := re.search(rf'(?:контейнер|ктк|фут\w*)[а-я]*(?:\s*(?:20|40|45)\s?[a-z]{{0,4}})?[^.;|\d]{{0,30}}{top}|{top}\s+(?:груза\s+)?(?:в|на)\s+(?:один\s+|кажд\w+\s+|1\s+)?(?:контейнер|ктк)', soft(low(line))):
                kg = _kg(re.search(WEIGHT, m[0][re.search(top, m[0]).start():]))
                if kg and 5000 <= kg <= 32500:
                    return {'cargo_kg': (kg, name, line)}
    return {}


DEAL = r'\W*(?:договор(?!\W{0,3}заявк|\s*[|:])|(?:коммерческое|ценовое) предложение|приложение|дополнительное соглашение|протокол|спецификация|тариф)\b'  # договор, приложение или тариф, а не заявка


def deal(text):
    """Договор, приложение или тариф, а не заявка. «Договор № 5 от…» отдельной строкой посреди письма это ссылка на договор."""
    t = low(text)
    if re.search('именуем', t):
        return True
    lines = [x for x in t.split('\n') if x.strip()]
    at = next((i for i, x in enumerate(lines) if re.match(DEAL, x)), None)
    asks = next((i for i, x in enumerate(lines) if re.match(r'\W*(?:заявк|запрос|заказ|поручени|перевозка\s+(?:груза\s+)?(?:№\s*)?\d|письмо|просьба|инструкци|отгрузочн|request|booking|shipping|order|re:|fw|тема|кому:|от:)', x)), None)
    return at is not None and (asks is None or at < asks) and at < 12


def empty(docs):
    """Везут порожние контейнеры или груз: ('Да' | 'Нет', (файл, строка), точно ли) или None. В договоре и тарифах порожние упоминаются всегда, поэтому решают письма и заявки."""
    asks = [(n, t) for n, t in docs if not deal(t)]
    form = [((n, x), bool(re.match('порожн|пуст', m[1]))) for n, t in asks for x in t.split('\n') if (m := re.search(r'(?:контейнер\w*|состояни\w*|статус\w*|груж[её]н\w*\s*(?:/|или)\s*порожн\w*|порожн\w*\s*(?:/|или)\s*груж[её]н\w*)\s*(?:\([^)]*\)\s*)?[:|–—-]\s*(порожн\w*|пуст(?:ой|ые)|груж[её]н\w*)\b(?!\s*(?:/|или))', low(x)))]
    if form and len({x for _, x in form}) == 1:  # бланк: «Состояние контейнеров: порожние», «Порожний/гружёный: гружёный»
        return ('Да' if form[0][1] else 'Нет'), form[0][0], True
    if not any('порожн' in low(t) for _, t in docs):
        return 'Нет', ('', ''), False
    goods = next(((n, x) for n, t in asks for x in t.split('\n') if re.search(r'вэд|\bhs\b|нетто|\bn\.?w\b', low(x)) and re.search(r'\d{4}', re.sub(r'\s', '', x))), None)
    hollow = next(((n, x) for n, t in asks for x in t.split('\n') if not re.search(r'порожн\w*\s*(?:/|или)\s*груж|груж[её]н\w*\s*(?:/|или)\s*порожн', low(x)) and re.search(r'порожн\w+\s+(?:\S+\s+){0,3}?(?:контейнер|парк|кти?к|кцт)|контейнер\w*\s+порожн|порожний\s+(?:парк|рейс|пробег)', low(x)) and not re.search(r'после выгрузк|после разгрузк|включ|возврат\w* порожн|порожн\w*(?: контейнер\w*)?(?: нам)?(?: сейчас)? не\b|(?:\bне|кроме|без) порожн|прибыти\w* порожн|(?:подач\w*|подать|выдач\w*|завоз\w*) порожн', low(x))), None)
    if goods and not hollow:
        return 'Нет', ('', ''), True
    if not hollow and not goods:  # «Просим организовать возврат порожних контейнеров», а груза нет
        hollow = next(((n, x) for n, t in asks for x in t.split('\n') if re.search(r'(?:прос\w+|организ\w+|заявк\w+|нужно|надо|необходимо)\s+(?:[а-я]+\s+){0,3}(?:возврат|вывоз|перевоз|отправ|верн|вывез)\w*\s+(?:[а-я\d]+\s+){0,2}порожн', low(x)) or re.search(r'^\W*(?:возврат|возвраща|вывоз|вывез|перегон|отправ|перевоз|подсыл)\w*\s+(?:[а-я\d]+\s+){0,2}порожн', low(x)) and not re.search(r'за сч[её]т|включ|вход[ия]т|в течени|не позднее|обяз|бесплатн|груз\w*\s*[:|]', low(x))), None)
    return ('Да', hollow, not goods) if hollow else None


CODES = (('tnved', r'[тt][нh]\W{0,3}вэд|\bh\.?s\.?(?:\W{0,2}code)?\b|\bcn\W?code|\bhts\b|commodity code|tariff code|код товара|海关编码|编码'), ('gng', r'\bгнг\b|\bnhm\b'), ('etsng', r'\bетснг\b'))


INDEX = r'(?<![а-яa-z])(?:инн|кпп|бин|бик|огрн|окпо|унп|р/с|к/с|тел\w*|факс|моб\w*)\W{0,3}\+?\d[\d ()-]*|(?<=,\s)\d{6}(?=,)|(?<!\d)\d{6}(?=,\s*(?:г\.|гор|росси|рф\b|обл|респ|казахстан|[а-я]+(?:ая|ий) обл|[а-я]+ край))'  # реквизиты, телефон и почтовый индекс, а не код и не сумма


def codes(docs):
    """Коды груза, подписанные в документах: {'tnved' | 'gng' | 'etsng': {код: (файл, строка)}}"""
    out = {k: {} for k, _ in CODES}
    digits = r'(?<![\d.,/-])(?:\d{4}[ .]?\d{2}[ .]?\d{3}[ .]?\d|\d{4}[ .]?\d{2}[ .]?\d{2}[ .]?\d{2}|\d{4}[ .]?\d{2}[ .]?\d{2}|\d{4}[ .]?\d{2}|\d{5})(?![\d/-]|[.,]\d)'
    near = digits.replace(',/-', ',-').replace('\\d/-', '\\d-')  # «47032100/431056» без пробелов
    for name, text in docs:
        column, label = None, ''
        for line in text.split('\n'):
            t, cells = re.sub(INDEX + r'|(?<![a-zа-я])[a-zа-я]{3}[ujz][ -]?\d{6}(?:[ -]?\d)?(?!\d)', lambda m: '#' * len(m[0]), low(line)), _cells(line)
            if pair := re.search(rf'(?<![а-яa-z])((?:[а-яa-z.]+\s)?[а-яa-z.]+)\s*/\s*((?:[а-яa-z.]+\s)?[а-яa-z.]+)[^\d/]{{0,20}}?[|:]?\s*({near})\s*/\s*({near})', t):  # «Код ГНГ / ЕТСНГ | 47032100 / 431056»; в скане вместо ГНГ бывает «THI»
                kinds, some = [next((k for k, rx in CODES if re.search(rx, pair[i])), '') for i in (1, 2)], [re.sub(r'\D', '', pair[i]) for i in (3, 4)]
                if any(kinds):
                    for kind, other, code in zip(kinds, kinds[::-1], some):
                        kind = kind or {8: 'gng' if other != 'gng' else 'tnved', 10: 'tnved', 6: 'etsng'}.get(len(code), '')
                        if kind and kind != other:
                            out[kind].setdefault(code, (name, line))
                    continue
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
                if kind and (len(code) > 6 or kind == 'etsng' or kind == 'tnved' and len(code) == 6 and at - max(a for a, k in marks if a < at) < 60):
                    out[kind].setdefault(code, (name, line))
            if not marks:
                label = '' if column is None else label
                column = column if cells else None
                for m in re.finditer(r'\bкод\w*\W{1,3}(?:[а-я]+\W{1,3}){0,3}(\d{10})(?!\d)', t):
                    out['tnved'].setdefault(m[1], (name, line))
    return out


STATION = r"[А-ЯЁA-Z](?:[\w'’]|\.(?!\s+[А-ЯЁA-Z][а-яёa-z]))*(?:[ -][А-ЯЁA-Z][\w'’]*|-\d{1,2}(?!\d))*(?:\s*\([^)]{1,20}\))?"
KIND = r'(?:(?<![А-ЯЁа-яёA-Za-z])(?:[Мм]орск\w+ |[Жж]/?[Дд] |[Пп]огран\w* )?(?:[Сс]танци[яи]|[Сс]т|[Пп]орт|[Пп]ункт|[Тт]ерминал|[Гг]ород|[Гг]|[Пп]ос|[Пп]гт|[Пп](?=\.)|[Пп]огранпереход|[Пп]ереход)(?:\.\s*|\s+))?'
CHAIN = re.compile(rf'{KIND}{STATION}(?:\s+[-–—]\s+{KIND}{STATION})+')


ROW = re.compile(rf'^[\s\d.)•*–—-]*{CHAIN.pattern}\s*[:;,–—-]?\s*(?P<sum>{NUMBER})\s*(?:(?:руб|₽)[^\d]{{0,40}})?$')


def station(x):
    """Название станции без «ст.», сетевого кода, пометки «(экспорт)» и начала следующего предложения."""
    x = re.sub(WAY_NOTE, '', x)
    if inner := re.fullmatch(r'\W*[А-ЯЁA-Z][^()\d]{1,40}\(\s*(?:ж/?д\.?\s*)?ст(?:анция|\.)\s*([^()]{3,40}?)\s*\)\W*', x):  # «Воронеж (ст. Придача)»
        x = inner[1]
    x = re.sub(r'(?<=[а-яёa-z]{4})\.\s.*$|\s*\(\s*(?:код\W*)?\d{4,6}\s*\)|(?<=\S)\s+(?:Ставк|Стоимост|Цен[аы]|Тариф|Контейнер|Срок|Экспедитор|Клиент|Заказчик|Отправител|Получател|Дат[аы]|Количеств|Погрузк|Маршрут|Вознагражд|Услуг)[а-я]*(?![а-я]).*$', '', x)
    return re.sub(rf'^\W*{KIND}(?:(?:Маршрут\w*|Направлени\w*|Путь|По|От|Из|До|Rout(?:e|ing)|Rail|From)\s+)?{KIND}', '', x).strip(' .')


WAY_NOTE = r'\s*\((?:экспорт|импорт|транзит|туда|обратно|export|import|transit|eastbound|westbound)[^)]*\)'


def root(x):
    """По чему станцию узнают в обычной фразе: «Новодвинск-Тестовая» это «в Новодвинске». Возвращает образец для поиска."""
    parts = re.split(r'[\s-]+', re.sub(r'\s*\(.*', '', low(station(x)))) + ['']
    first, second = parts[:2]
    stem = lambda w: re.escape(re.sub('[аеиойыьэюя]+$', '', w)[:7])
    return rf'(?<![а-яa-z]){re.escape(first)}[ -]?{stem(second)}' if second and re.fullmatch('санкт|улан|нур|алма|усть|[а-я]{1,3}', first) else rf'(?<![а-яa-z]){stem(first)}'


def routes(docs):
    """Маршруты, записанные станциями через тире: [([станции], файл, строка)]"""
    out = []
    for name, text in docs:
        table, ends, width, above = False, None, 0, None
        for line in text.split('\n'):
            t, cells = low(line), _cells(line)
            table = bool(cells) and (table or bool(re.search('маршрут|направлени|route', t)))
            titles = [low(c) for c in cells]
            if len(cells) > 2 and not re.search(r'\d{3}', t) and (a := next((i for i, c in enumerate(titles) if re.search('отправлен|погрузк|откуда|departure|origin', c)), None)) is not None \
                    and (b := next((i for i, c in enumerate(titles) if i > a and re.search('назначен|выгрузк|куда|доставк|destination|arrival', c)), None)):
                ends, width, above = (a, b), len(cells), None  # «Станция отправления | Погранпереход | Станция назначения»: маршрут по столбцам
                continue
            if ends and (row := _row(cells, width, above)) and all(re.match('[А-ЯЁA-Z]', x) for x in row[ends[0]:ends[1] + 1]):
                above = row
                out.append((row[ends[0]:ends[1] + 1], name, line))
                continue
            ends = ends if cells else None
            if table or re.search('маршрут|направлени|route|сообщени', t) or re.search(f'{PRICE}|{RUB}', t) and re.search(MONEY, t) or re.search(PRICE, t) and t.rstrip().endswith(':') or ROW.match(line):
                for m in CHAIN.finditer(line):
                    out.append(([station(x) for x in re.split(r'\s+[-–—]\s+', m[0])], name, line))
    known = [w[0] for w in out]
    here = lambda x, i: any(squash(x)[:6] == squash(w[i])[:6] for w in known) or country(x)
    for name, text in docs:  # «Клещиха – Достык, 2 контейнера 40HC»: путь без подписи, но обе станции знакомы
        for line in text.split('\n') if not deal(text) else ():
            for m in CHAIN.finditer(line) if (name, line) not in {w[1:] for w in out} else ():
                way = [station(x) for x in re.split(r'\s+[-–—]\s+', m[0])]
                if here(way[0], 0) and here(way[-1], -1):
                    out.append((way, name, line))
    return out


PLACE = r'(?:станци[яи]|ст|порт|пункт|терминал|место|город|жд станция|ж/д станция)\.?\s+'
ENDS = (  # подпись ячейки или слова прямо перед названием станции
    (re.compile(rf'{PLACE}(?:отправлени|погрузк|отгрузк|загрузк|при[её]м)\w*(?: груза| контейнер\w*)?$|^откуда$|^(?:port|place|station|terminal|city|point) of (?:loading|departure|receipt|origin|shipment)$|^pol$|^(?:loading|departure|origin)(?: (?:rail )?(?:station|port|terminal))?$|^from$|^отправление$'), 0),
    (re.compile(rf'{PLACE}(?:назначени|выгрузк|прибыти|доставк|разгрузк)\w*(?: груза| контейнер\w*)?$|^куда$|^(?:port|place|station|terminal|city|point) of (?:discharge|destination|delivery|arrival|unloading)$|^pod$|^(?:final )?destination(?: (?:rail )?(?:station|port|terminal))?$|^to$|^назначение$'), 1))
SAID = [(re.compile(rf'(?:{a})\W{{1,3}}({STATION})'), n) for a, n in (
    (r'(?:[Сс]танци[яи]|[Сс]т\.) (?:отправления|погрузки)|[Пп]орт (?:погрузки|отправления)|[Сс]о? станции|[Оо]т станции|[Сс]о? ст\.|[Оо]т ст\.', 0),
    (r'(?:[Сс]танци[яи]|[Сс]т\.) (?:назначения|выгрузки)|[Пп]орт (?:назначения|выгрузки)|(?:до|на) станци[июя]|(?:до|на) ст\.|в порт', 1))]


def ends(docs):
    """Откуда и куда едет груз по заявке: ([станции отправления], [станции назначения]). Тарифы и договоры не в счёт."""
    out = [], []
    for name, text in docs:
        if deal(text):
            continue
        for line in text.split('\n'):
            cells = _cells(line) or [x.strip() for x in line.split(':', 1)]
            for label, value in zip(cells, cells[1:]):
                t = re.sub(r'\s*\([^)]*\)\W*$|,.*$|^\W*\d{1,2}[.)]\s*', '', low(label)).strip(' :*')
                if (n := next((n for rx, n in ENDS if len(t) < 45 and rx.search(t)), None)) is not None and re.match(rf'{KIND}[А-ЯЁA-Z]', value) and len(value) < 60 and not re.search(rf'\b{FORM}\b|[«"“]|(?i:\b(?:co|ltd|llc|inc|corp|gmbh|jsc|llp)\b)', value):
                    out[n].append(value.strip(' .'))
            for rx, n in SAID:
                for m in rx.finditer(line):  # «погрузка на станции Маргилан» это откуда, а «везти на станцию Маргилан» куда
                    if re.match(NAMED, line[m.start(1):]):  # подпись соседней графы: «Станция отправления | Demo Tissue Co., Ltd»
                        continue
                    here = n and re.match('на (?:станции|ст)', m[0]) and re.search(r'(?:погруз|загруз|отгруз|затар|грузи|забра|забир|вывоз|вывез|готов|находи|сто[ия]т)[а-я]*(?:\s+[а-я\d.–-]+){0,4}\W{0,3}$', low(line[:m.start()]))
                    out[0 if here else n].append(m[1].strip(' .'))
    gone = [m[1] or m[2] for name, text in docs if not deal(text) for line in text.split('\n') if 'станци' in low(line) for m in re.finditer(rf'(?:вместо|а не)\s+(?:(?:станции|станцию|ст\.)\s+)?({STATION})|меня[а-я]*\s+со?\s+(?:(?:станции|ст\.)\s+)?({STATION})(?=\s+на\s)', line)]
    left = [[x for x in some if not any(low(station(x)).split()[0][:6] == low(station(g)).split()[0][:6] for g in gone)] for some in out]
    return tuple(list(dict.fromkeys(new or old)) for new, old in zip(left, out))


FORM = r'(?:ООО|АО|ПАО|ЗАО|ОАО|ТОО|ИП|ОсОО|ЧП|ГУП|ФГУП|МУП)'
END = re.compile(r',\s+(?=(?:грузо)?(?:получатель|отправитель|получает|отправляет)\s|в каждом|(?:погрузка|загрузка|отгрузка|готовность|путь|маршрут|нетто|брутто|крайний срок)\s)|(?<=[»"”])\s+(?=[а-яё])(?!адрес|юр|почт|факт|инн|кпп|бин|огрн|г\.)|,? (?:именуем\w+|в лице|действующ\w+)|\s\(далее|\s\||;|\.\s+(?=[А-ЯЁA-Z])(?<!\bг\. )(?<!\bул\. )(?<!\bпр\. )(?<!\bпер\. )(?<!\bпос\. )(?<!\bст\. )(?<!\bд\. )(?<!\bобл\. )(?<!\bнаб\. )(?<!\bим\. )(?<!\bс\. )(?<!\bп\. )(?<!\bрп\. )(?<!\bпгт\. )(?<!\bш\. )(?<!\bпл\. )(?<!\bстр\. )(?<!\bкорп\. )')
ADDRESS = re.compile(r',?\s*(?:(?:юр\w*\.? |почт\w* |факт\w* )?адрес|место нахождения)\b|,\s*(?=\d{6}\b)|,\s*(?=(?:г|обл|респ|пос|с)\. )|,\s*(?=[А-ЯЁ][а-яё]+(?:ская|ский|кая) (?:обл|край))'
                     r'|(?<=[»"”])[,:]\s*(?!\W*(?:ИНН|БИН|КПП|УНП|ОГРН|ltd|llc)\b)(?=\S)|(?:(?<=ltd)|(?<=llc)|(?<=inc)|(?<=llp)|(?<=jsc)|(?<=gmbh)|(?<=corp)|(?<=limited)|(?<=b\.v)|(?<=s\.a)|(?<=sp\. z o\.o))\.?,\s*(?!\W*(?:ltd|llc|inc|limited)\b)(?=\S)', re.I)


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
    for line in lines[:6]:  # самого договора нет, а в приложении он назван: «к договору транспортной экспедиции № МТ-17 от 10.10.2027»
        if (m := re.search(r'\bк\s+договору((?:\s+[а-яё]+){0,6})\s*(?:№|\bn\b|\bno\b\.?)\s*([\w/.-]*\d[\w/-]*)\s+от\s+(\d{1,2}\.\d{1,2}\.\d{4}|\d{1,2}\s+[а-я]+\s+\d{4})', line, re.I)) and (d := re.search(r'\d{1,2}\.\d{1,2}\.\d{4}', sroki.plain(m[3])) or re.search(rf'(\d{{1,2}})\s+{sroki.MONTH}\s+(\d{{4}})', low(m[3]))):
            day = to_date(d[0]) if '.' in d[0] else to_date(f'{d[1]}.{sroki._month(d[2])}.{d[3]}')
            if day:
                return f'Договор{low(m[1])} № {m[2]} от {day:%d.%m.%Y}', m[2], line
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
            inside = re.match(r'[»"”]?\s*\(((?:\d{6}|(?:г|обл|респ|пос|с|ул)\.|[А-ЯЁ][\w-]+\s+(?:обл|край|респ|р-н|район)|[Рр]еспублика|ИНН|БИН|УНП)[^()\n]{5,200})\)', tail)  # «ООО «Клён» (г. Тверь, ул. Мира, д. 1), получает …»
            if not inside and (alias := ALIAS.match(tail)):
                tail = alias[1] + tail[alias.end():]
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
            score = sum(bool(re.search(rx, whole, re.I)) for rx in (r'ИНН|БИН|УНП', 'КПП', 'ОГРН', 'адрес|\\b\\d{6}\\b|\\bг\\. |ул\\. |\\b(?:road|street|avenue|district|building|zone)\\b'))
            if score and (not best or score > best[0]):
                best = score, whole, file, line
    return best and best[1:]


NAMED = rf'({FORM}\s*[«"“][^»"”\n]{{2,60}}[»"”]|[A-Z][\w\'’&.-]*(?:,? [A-Z(&][\w\'’&.()-]*){{0,8}},? (?:Co\.?,? ?Ltd|Ltd|LLC|Inc|Corp|GmbH|Limited|JSC|LLP)\b\.?)'
OWN = r'(?:(?:СП|наш\w*|их|его|сам\w*|компания|фирма|завод\w*|фабрик\w*|комбинат\w*|производител\w*)\s+){0,2}'
SELF = r'(?:\s+(?:теперь|сейчас|на этот раз|в этот раз))?(?:\s+(?:другой|новый|изменился|меняется|сменился|поменялся|такой)(?:\s*,?\s*(?:теперь|сейчас)(?:\s+(?:это|будет))?)?)?(?:\s+(?:ставьте|поставьте|укажите|указывайте|указать|пишите|впишите|писать|будем|являемся))?(?:\s+(?:мы|сами|нас|нашу (?:компанию|фирму)),?)?'  # «Отправителем ставьте нас: ООО …», «получаем мы: ООО …»
SENDS = r'\b(?:(?:[Оо]тправля|[Оо]тгружа)ем|[Сс]да[её]т (?:порожни[ех] )?контейнеры|[Гг]рузи[тм]|[Оо]тправля(?:ет|ют)|[Оо]тпуска(?:ет|ют)|[Оо]тгружа(?:ет|ют)|[Пп]рода(?:ёт|ет|ют)|[Оо]тпр\b\.?|[Гг]/?[Оо]\b|(?:[Гг]рузо)?[Оо]тправител\w*(?: груза)?(?: будет| выступает| это)?|[Пп]оставщик\w*|(?:забрать|забира\w+|забер\w+|бер[её]м|взять|вывезти|вывоз\w*)(?: \w+)? (?:у|от|со склада|с завода|с фабрики)|груз\w* от)' + SELF + r'(?:\s+(?:груз|товар|его|их|вс[её]))?\s*[-–—:]?\s+'
GETS = r'\b(?:[Пп]олучаем|(?<!будет )[Пп]ринимает (?:их|порожни[ех]|контейнеры)|(?:[Пп]олуча|[Пп]окупа|[Зз]акупа|[Пп]риобрета)(?:ет|ют)|[Пп]олуч\b\.?|[Гг]/?[Пп]\b|(?:[Гг]рузо)?[Пп]олучател\w*(?: груза)?(?: будет| выступает| это)?|[Пп]окупател\w*|в адрес|(?:вез[её]м|доставить|отвезти|привезти|доставка)(?: груз| товар)? на (?:объект|склад)|[Пп]арти\w*[^.;\n]{0,40}?\sв\s+[А-ЯЁ][а-яё-]+\s+для)' + SELF + r'(?:\s+(?:груз|товар|его|их|вс[её]))?\s*[-–—:]?\s+'


def sides(docs):
    """Отправитель и получатель из обычной фразы: «груз отправляет ООО «Клён», получает ТОО «Степь»»: {поле: (название, файл, строка)}"""
    out = {}
    for key, rx in (('sender_name', SENDS), ('receiver_name', GETS)):
        after = [rf'{NAMED}(?:\s*\([^)\n]*\))?,?\s+(?:отправляет|отгружает|поставляет|отпускает|прода[её]т|производит|изготавливает|сда[её]т)\b(?!\s+(?:вам\s+)?(?:заявк|письм|документ|договор|сч[её]т|скан|копи|запрос))',
                 r'\b(?:[Пп]окупа|[Зз]акупа|[Пп]риобрета)(?:ет|ют|ем)\b[^.;\n]{0,80}?\sу\s+' + OWN + NAMED] if key == 'sender_name' else [rf'{NAMED}(?:\s*\([^)\n]*\))?,?\s+(?:получает|покупает|закупает|приобретает)\b(?!\s+' + OWN + NAMED + ')']
        hits = {re.sub(r'\W', '', low(m[1])): (m[1], name, line) for name, text in docs for line in text.split('\n') if ' | ' not in line for r in (rx + OWN + NAMED, *after) for m in re.finditer(r, line)}
        if len(hits) > 1 and len(fresh := {k: x for k, x in hits.items() if re.search(r'теперь|друг(?:ой|ая|ое)|\bнов(?:ый|ая)|измен|смен|на этот раз|вместо', low(x[2]))}) == 1:  # «получатель теперь другой: …», а прежний в письме ниже
            hits = fresh
        if len(hits) == 1:
            out[key] = next(iter(hits.values()))
    pairs = {(m[1], m[2]): (name, line) for name, text in docs for line in text.split('\n') if ' | ' not in line  # «ООО «Клён» отгружает ТОО «Степь» фанеру»
             for m in re.finditer(rf'{NAMED}(?:\s*\([^)\n]*\))?,?\s+(?:отправляет|отгружает|поставляет|отпускает|прода[её]т)\s+(?:в адрес\s+)?{OWN}{NAMED}', line)}
    for (a, b), place in pairs.items() if len(pairs) == 1 else ():
        out.setdefault('sender_name', (a, *place))
        out.setdefault('receiver_name', (b, *place))
    return out


def hosts(docs):
    """Чей склад назван местом погрузки и кому груз едет: «поставить под погрузку на склад ООО «Клён»», «Везём в Казахстан: ТОО «Степь»». {поле: (название, файл, строка)}"""
    out = {}
    for name, text in docs:
        for line in text.split('\n') if not deal(text) else ():
            for part in re.split(r'(?<=[а-яёa-z»\d)][а-яёa-z»\d)][а-яёa-z»\d)][.;!])\s+(?=[А-ЯЁA-Z][а-яёa-z]{2})', line) if ' | ' not in line else ():
                names = list(re.finditer(NAMED, part))
                if len({re.sub(r'\W', '', low(m[1])) for m in names}) != 1:
                    continue
                t = low(part[:names[0].start()])
                load, unload = re.search(r'\b(?:погрузк|загрузк|забор|забрать|забер|вывоз|вывезти|loading|pick-?\s?up)', t), re.search(r'\b(?:выгрузк|разгрузк|выгрузить|достав|вез[её]м|повез[её]м|везти|привезти|unloading|delivery|deliver)', t)
                if load and (not unload or re.search(r'\b(?:под|на) (?:погрузк|загрузк)', t)) or unload and not load:
                    out.setdefault('sender_name' if load else 'receiver_name', {}).setdefault(re.sub(r'\W', '', low(names[0][1])), (names[0][1], name, line))
    out = {k: next(iter(v.items())) for k, v in out.items() if len(v) == 1}
    return {k: v for k, (_, v) in out.items()} if len({x for x, _ in out.values()}) == len(out) else {}


def depot(docs):
    """Куда сдать порожние и чьи они: «владелец China Box Leasing, сдать их надо в депо Shanghai Yard»: ((название, файл, строка) депо или None, [названия владельцев])"""
    find = lambda rx, who=NAMED: {re.sub(r'\W', '', low(m[1])): (m[1], name, line) for name, text in docs if not deal(text) for line in text.split('\n') for m in re.finditer(rx + r'\s*[-–—:]?\s*' + who, line)}
    yards = find(r'\b(?:[Сс]да(?:ть|[её]м|[её]тся|ют|ча|вать)|[Вв]ерн(?:уть|[её]м|ите)|[Вв]озвра(?:т|ща|ти)[а-я]*|[Пп]ривезти|[Дд]остав[а-я]*)\b[^.;|«»"\n]{0,40}?\b(?:депо|терминал[а-я]*|сток[а-я]*|площадк[а-я]*|depot|yard)')
    return next(iter(yards.values())) if len(yards) == 1 else None, [x[0] for x in find(r'\b(?:[Вв]ладел[а-я]+|[Сс]обственник[а-я]*|[Пп]ринадлеж[а-я]+|[Ll]essor|[Oo]wner)(?:\s+(?:контейнер[а-я]*|порожн[а-я]*|их|это|компани[а-я]*))?', rf'({NAMED[1:-1]}|[A-Z][\w&-]*(?: [A-Z][\w&-]*){{1,6}})').values()]


TITLE = r'^(?:полное )?(?:наименование|название|реквизиты)\b[^|]{0,40}?(?:грузо)?'  # «Наименование и почтовый адрес грузоотправителя»
LABELS = (('sender_name', TITLE + r'отправителя|^сдающая сторона$|^сда[её]т(?: (?:контейнер|порожн|груз)\w*)*$|^кто (?:отправляет|отдает|грузит)|(?:он|она) же (?:грузо)?отправитель$|^(грузо)?отправитель( груза)?$|^shipper|^seller|^consignor'), ('receiver_name', TITLE + r'получателя|^принимающая сторона$|^принимает(?: (?:контейнер|порожн|груз)\w*)*$|^кто (?:получает|принимает)|(?:он|она) же (?:грузо)?получатель$|^(?:новый |другой )?(грузо)?получатель( груза)?(?: (?:на этот раз|в этот раз|теперь|сейчас|другой|новый|изменился|меняется|сменился|такой|следующий))*$|^consignee|^buyer'),
          ('sender_address', r'адрес( грузо)? ?отправителя|адрес (погрузки|приема)'), ('receiver_address', r'адрес( грузо)? ?получателя'),
          ('destination', r'пункт назначения|адрес (доставки|выгрузки|назначения)|куда доставить|место доставки|^place of (?:delivery|destination)$|^final destination$|^delivery address$'), ('cargo', r'^(наименование )?груза?( .{0,20})?$|^description of goods|^commodity$|^cargo$'),
          ('route', r'^маршрут( следования)?$'), ('origin', r'(страна )?происхождени[ея]( груза)?$|^country of origin'))


def _labelled(line):
    """Абзац из нескольких подписей «Shipper: …, Consignee: …» по частям. Обычная строка остаётся целой."""
    if ' | ' in line or '\t' in line:
        return [line]
    return re.split(r'(?<=[.;,»"”])\s+(?=[А-ЯЁA-Z][^\s:|,.;]*(?: [^\s:|,.;]+){0,3}:\s)', line)


def labels(docs):
    """Подписанные ячейки таблиц и строки «Груз: …»: {поле: (значение, файл, строка)}. Если в документах несколько разных значений, поле пропускается."""
    out, digits = {}, lambda x: len(re.findall(r'\d', x))
    for file, text in docs:
        lines, who, age = text.split('\n'), '', 0  # «Адрес: …» строкой ниже относится к тому же отправителю или получателю
        for line, after, last in ((x, y if i == n else '', i) for x, y in zip(lines, [*lines[1:], '']) for n in [len(_labelled(x)) - 1] for i in range(n + 1)):
            whole, line = line, _labelled(line)[last]  # «Shipper: …, Consignee: …» в одном абзаце
            who, age = who if age < 3 else '', age + (not last)
            cells = (_cells(line) if line == whole else []) or [x.strip(' ,;') for x in line.split(':', 1)]
            if len(cells) > 2 and len(_cells(after)) == len(cells) and (digits(line) < digits(after) or not digits(line)):  # заголовок таблицы
                continue
            after = _labelled(after)[0]
            if len(cells) == 2 and not cells[1] and after and not _cells(after) and ':' not in after:  # «Получатель другой:», а он сам на следующей строке
                cells[1], line = after.strip(), f'{line} {after}'
            for label, value in zip(cells, cells[1:]):
                t = re.sub(r'^[\u3400-\u9fff\s/:：]+(?=[a-zа-я])|\s*\([^)]*\)\W*$|,\s*(?:его |её |код|адрес|инн|бин|наименован|address)[^|]*$', '', low(label)).strip(' :*')
                t = re.sub(r'^\d{1,2}[.)]\s*', '', t) if ' | ' in line else re.split(r'[,.;)]\s+(?:но |а |и )?', t)[-1]  # «всё как в тот раз, но получатель другой: …»
                if '(' in t:  # «Отправитель (наименование предприятия), код отправителя, ОКПО»
                    t = re.sub(r'\s*\([^)]*\)', '', t).split(',')[0].strip()
                if t in ('from', 'to') and re.search(r'packing list|invoice', low(text[:400])) and '@' not in value and re.match(OWN + rf'(?:{NAMED}|[A-Z][\w ]+(?:Factory|Company|Trading|Industry)\b|OOO\b)', value):
                    t = 'shipper' if t == 'from' else 'consignee'
                key = next((k for k, rx in LABELS if len(t) < (90 if re.match(TITLE, t) else 45) and re.search(rx, t)), None)
                if not key and ' / ' in t and len(both := {k for x in t.split(' / ') for k, rx in LABELS if len(x) < 45 and re.search(rx, x.strip())}) == 1:
                    key = both.pop()
                if not key and who and re.fullmatch(r'(?:(?:юр\w*|фактическ\w*|почтов\w*)\.? )?адрес|(?:company |full )?add(?:ress|\.)?', t):
                    key = who + '_address'
                if key in ('sender_name', 'receiver_name'):
                    who, age = key.split('_')[0], 0
                elif re.match('клиент|заказчик|экспедитор|исполнитель|плательщик|перевозчик|банк|терминал|станци|агент|склад|notify|carrier|forwarder|client|agent|bank|port', t):
                    who = ''
                if key and value and len(value) < 300 and not (key.endswith('_name') and re.match(r'\W*(?:(?:он|она|они|тот|та|те) же\b|(?:как (?:выше|раньше|обычно)|см\.? .{0,20}|мы|same(?: as .{0,20})?)\W*$)', low(value))) and not re.search('|'.join(rx for _, rx in LABELS), low(value).strip(' :')) and not (key == 'route' and (re.search(PRICE + '|' + RUB, low(value)) or re.match(rf'\W*{FEET}', low(value)))):
                    ends = [m.start() for m in END.finditer(value) if not re.match(r'\.\s+(?:ltd|limited|kg|inc)\b', value[m.start():], re.I)] if line != whole and key.endswith('_name') else []
                    value = value[:ends[0]] if ends else value
                    out.setdefault(key, {}).setdefault(re.sub(r'\W', '', low(value)), (value.rstrip('. '), file, whole if line in whole else line))
    return {k: next(iter(v.values())) for k, v in out.items() if len(v) == 1}
