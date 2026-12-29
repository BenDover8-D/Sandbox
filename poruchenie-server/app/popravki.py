"""Замечания к «Списку договоров» обычными словами: «убери 15 строку и заполни 14 полностью», «в 14 дата 12.10.2026», «это один и тот же договор». Простые просьбы разбирает программа,
остальные ИИ, но записывается только то, что человек действительно написал. Здесь же то, чему программа научилась на исправлениях списка."""
import datetime
import re

import dogovor
import shapka
from check import squash, to_date
from spisok import number_key, similar, words
from strany import low

SET, DELETE, FILL, JOIN = 'изменить', 'удалить', 'дополнить', 'объединить'
FIX, RIGHT, OTHER = 'правка', 'верно', 'другое'
FLAGS = ('in_do', 'added', 'sent', 'sheet')
# как сотрудник может назвать столбец
COLUMN = (('in_do', '^наличие|1сдо'), ('added', '^добавлениев|^добавленв'), ('founding', 'учредительн'), ('sheet', '^лист|листасогл'), ('sent', '^направл'), ('notes', '^примечани'),
          ('status', '^статус'), ('term', '^срок'), ('date', '^дата'), ('number', '^номер'), ('title', '^наименованиедог|^названи|^договор$'), ('partner', '^контрагент|контрагента$|^компания'))
NAMES = {'partner': 'контрагент, вторая сторона договора', 'number': 'номер договора', 'date': 'дата договора', 'title': 'наименование договора', 'term': 'срок действия договора',
         'founding': 'учредительные документы, «да» или «нет»', 'in_do': 'есть ли контрагент в 1С ДО, «+»', 'added': 'добавлен ли договор в 1С ДО, «+»', 'status': 'статус: согласован, на согласовании или не согласован',
         'sent': 'направлены ли итоги согласования юристу, «+»', 'sheet': 'лежит ли лист согласования в папке, «+»', 'notes': 'примечания'}
ABOUT = re.compile(r'(?i)строк\w*\s*(?:№|номер)?\s*\d|\d\s*-?\s*[а-я]{0,3}\s+строк|спис\w*\s+договор|в\s+спис|строк[аиу]\b.{0,30}(?:лишн|пуст|не нужн|нов)')  # точно о списке, даже если перед этим говорили о поручении
SOUNDS = re.compile(r'(?i)строк|спис|контрагент|договор|согласован|учредительн|примечани|\b1с\b|юрист|комплаенс|срок|дат[аыу]\b|номер')
SAME = re.compile(r'(?i)(?:один|1)\s+и\s+тот\s+же|одно\s+и\s+то\s+же|одна\s+и\s+та\s+же|один\s+(?:и\s+этот\s+)?договор|одна\s+строка|(?:объедин|соедини|сведи)\w*|дубл')
N = r'(?:№\s*|номер\s*)?(\d+)(?:\s*-?\s*(?:ую|ю|й|я|ая|ой|ей))?'
MANY = r'(?:№\s*|номер\w*\s*)?(\d+(?:\s*-?\s*(?:ую|ю|й|я))?(?:\s*(?:,|и)\s*№?\s*\d+(?:\s*-?\s*(?:ую|ю|й|я))?)*)'
REMOVE = r'(?:убери(?:те)?|убрать|удали(?:те)?|удалить|сотри(?:те)?|стереть|вычеркни(?:те)?|убираем|удаляем)'
COMPLETE = r'(?:за|до)полни(?:те|ть)?|допиши(?:те)?|доделай(?:те)?'
WHOLE = r'(?:\s+(?:полностью|целиком|до\s+конца|как\s+надо|всю|правильно|нормально))?'
START = r'^\W*(?:(?:и|а|пожалуйста|нет|теперь|надо|нужно|просто)[\s,]+)*'
QUICK = ((DELETE, re.compile(rf'(?i){START}{REMOVE}\s+(?:из\s+списка\s+)?(?:строк\w*\s+)?{MANY}(?:\s+строк\w*)?(?:\s+из\s+списка)?(?:\s*,?\s*пожалуйста)?\W*$')),
         (DELETE, re.compile(rf'(?i){START}строк\w*\s+{MANY}\s+(?:лишн\w+|не\s+нужн\w+|{REMOVE})\W*$')),
         (DELETE, re.compile(rf'(?i){START}{MANY}\s+строк\w*\s+(?:лишн\w+|не\s+нужн\w+|{REMOVE})\W*$')),
         (FILL, re.compile(rf'(?i){START}(?:{COMPLETE})\s+(?:строк\w*\s+)?{MANY}(?:\s+строк\w*)?{WHOLE}(?:\s*,?\s*пожалуйста)?\W*$')))
ALL = re.compile(rf'(?i){START}(?:(?:в|по)\s+)?(?:строк\w*\s+)?(?:{N}\s+)?(?:строк\w*\s*)?[,:\s–—-]*(?:там\s+|по\s+(?:нему|ней)\s+|у\s+(?:него|неё)\s+)?(?:договор\s+)?(?:уже\s+)?вс[её]\s+(?:уже\s+)?(?:согласован\w*|есть|готово|подписан\w*)(?:\s*,?\s*(?:и\s+)?вс[её]\s+(?:есть|согласован\w*))?\W*$')
DONE = {'founding': 'да', 'in_do': '+', 'added': '+', 'status': 'согласован', 'sent': '+', 'sheet': '+'}

NTH = {w: n for n, w in enumerate('перв втор трет четв пят шест седьм восьм девят десят одиннадц двенадц тринадц четырнадц пятнадц шестнадц семнадц восемнадц девятнадц двадцат'.split(), 1)}

PROMPT = '''Ты помощник делопроизводителя. Программа ведёт таблицу «Список договоров». Сотрудник посмотрел на неё и написал сообщение. Определи, что нужно сделать с таблицей.
vid:
- «правка»: сотрудник говорит, что в таблице что-то неверно, лишнее, пропущено или должно быть другим.
- «верно»: сотрудник говорит, что всё правильно, или просто благодарит.
- «другое»: сообщение не о списке договоров, например заявка на перевозку или вопрос о другом.
deistviya: только при «правка», по одной записи на каждое изменение.
- chto: «изменить», если в столбце должно стоять другое; «удалить», если строка лишняя; «дополнить», если строку просят заполнить, но не говорят, что писать; «объединить», если две строки это один договор.
- stroka: номер строки «№». Если сотрудник назвал не номер, а компанию, возьми номер строки этой компании. {focus}
- vtoraya: только при «объединить»: номер второй, лишней строки. Иначе пусто.
- pole: код столбца, только при «изменить». Иначе пусто.
- znachenie: что должно стоять в столбце, только при «изменить». Бери его из сообщения. Если правильное значение не названо, оставь пустым и ничего не придумывай.
Даты пиши ДД.ММ.ГГГГ. Сегодня {today}.

Столбцы:
{columns}

Строки таблицы:
{rows}'''


def split(text):
    return [x for x in re.split(rf'[\n;]+|\.\s+|,\s*(?=(?:а\s+|и\s+)?(?:{REMOVE}|{COMPLETE})\b)|\s+(?:и|а)\s+(?=(?:{REMOVE}|{COMPLETE})\b)', text, flags=re.I) if x and x.strip(' .,!')]


def about(text, rows):
    """Какие строки человек назвал: номером, по порядку («пятая строка», «последняя») или по контрагенту. Это программа определяет сама: ИИ путает номера."""
    known, t, out = [str(no) for no, _ in rows], low(text), []
    bare = re.sub(r'\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?|\d{1,2}\s+(?:январ|феврал|март|апрел|ма[йя]|июн|июл|август|сентябр|октябр|ноябр|декабр)\w*(?:\s+\d{4})?', lambda m: '*' * len(m[0]), t)  # даты это не номера строк
    end = r'(?:\s*-?\s*(?:ую|ю|й|я|ая|ой|ей|м|ом))?'
    for m in re.finditer(rf'(?<![\w/*-])строк\w*\W{{0,3}}(?:номер\s*|№\s*)?(\d+(?:\s*(?:,|и)\s*\d+)*)(?![\w/*-])|(?<![\w/*-])(\d+(?:{end}\s*(?:,|и)\s*\d+)*){end}\s+строк|(?:^|[\s,])(?:в|во|из|у|по|и|оставь|объедини|соедини|сведи)\s+(?:№\s*)?(\d+)(?=[\s,.!?]|$)(?!\s*(?:контейн|вагон|тонн|кг|руб|мест|шт))|(?:^|[\s,.])(?:№|номер)\s*(\d+)\W*$|(?<![\w/*-])(\d+){end}\s+(?:не\s+)?(?:заполн|дополн|пуст|лишн)', bare):
        if not m[4] or 'строк' in t:  # «номер 5» это чаще номер договора
            out += re.findall(r'\d+', next(filter(None, m.groups())))
    for m in re.finditer(r'(?:([а-яё]+)\s+строк|строк\w*\s+([а-яё]+))', t):
        word = m[1] or m[2]
        if n := next((n for w, n in sorted(NTH.items(), key=lambda x: -len(x[0])) if word.startswith(w)), None):
            out.append(str(n))
        elif word.startswith('последн') and known:
            out.append(known[-1])
    lost, out = [n for n in out if n not in known], [n for n in out if n in known]
    if lost and not out and re.search('строк', t):
        return ['?' + lost[0]]
    if not out:
        said = re.findall(r'[a-zа-я]{3,}', t + ' ' + t.translate(dogovor.TRANSLIT))
        stems = {str(no): {w[:max(4, min(5, len(w) - 1))] for w in words(row.get('partner', '').replace('-', ' ')) if len(w) > 3} for no, row in rows}
        every = [s for some in stems.values() for s in some]
        hits = {no: sum(any(w.startswith(s) for w in said) for s in some if every.count(s) == 1) for no, some in stems.items()}
        best = max(hits.values(), default=0)
        out = [no for no, n in hits.items() if n and n == best]
    return list(dict.fromkeys(out))


def quick(text, focus=''):
    """Просьбы, которые понятны и без ИИ: [(что, номер строки, …)] или None."""
    out = []
    if SAME.search(text) and len(some := about(text, [(n, {}) for n in re.findall(r'\d+', text)])) == 2:
        left = re.search(r'(?i)остав\w*\D{0,12}(\d+)', text)
        keep = left[1] if left and left[1] in some else some[0]
        return [(JOIN, keep, next(n for n in some if n != keep))]
    if (m := ALL.match(text)) and (m[1] or focus):
        return [(SET, m[1] or focus, k, v) for k, v in DONE.items()]
    for part in split(text):
        hit = next(((what, m) for what, rx in QUICK if (m := rx.match(part))), None)
        if not hit:
            return None
        out += [(hit[0], n) for n in re.findall(r'\d+', hit[1][1])]
    return out or None


def lines(text):
    """«Номер: 15-А», каждое поле с новой строки: {столбец: значение} или None."""
    out = {}
    for line in filter(str.strip, text.split('\n')):
        head, colon, value = line.partition(':')
        key = next((k for k, rx in COLUMN if colon and re.search(rx, squash(head))), None)
        if not key:
            return None
        out[key] = value.strip()
    return out or None


def value(key, raw, today=None):
    """Значение, как его пишут в списке. None: так записать нельзя."""
    raw = ' '.join(str(raw).split()).strip(' .;')
    if squash(raw) in ('пусто', 'ничего', 'пустое', 'убрать', 'убери'):
        return ''
    if not raw:
        return None
    if key == 'date':
        day = to_date(raw) or next((d for _, _, d in shapka.days(low(raw))), None)
        if not day and (m := next(iter(shapka.days(low(f'{raw} {(today or datetime.date.today()).year} года'))), None)):
            day = m[2]
        return f'{day:%d.%m.%Y}' if day else '-' if raw in '-–—' else None
    if key == 'status':
        verdict = dogovor.verdict(raw)
        return {'на согласовании': raw}.get(low(raw)) or (dogovor.STATUS[verdict] if verdict != 'wait' else 'на согласовании' if 'соглас' in low(raw) else None)
    if key == 'founding':
        return 'нет' if re.search(r'(?i)\b(?:нет|не|отсутств\w*)\b', raw) else 'да'
    if key in FLAGS:
        return '' if re.search(r'(?i)^\W*(?:нет|не)\b', raw) or raw in '-–—' else '+'
    if key == 'number':
        return re.sub(r'^\s*(?:№|N[o.]?(?![\w-]))\s*', '', raw) if number_key(raw) else 'б/н'
    if key == 'partner':
        raw = dogovor.tidy('partner', raw)
        if m := re.fullmatch(r'(?i)(ооо|ао|пао|оао|зао|тоо|чп)\s+([^«»"“”]+)', raw):
            raw = f'{m[1].upper()} «{m[2][:1].upper()}{m[2][1:]}»'
        return raw
    if key in ('title', 'term'):
        if key == 'term' and (day := re.fullmatch(r'(?i)(?:до|по)?\s*(\d{1,2}\.\d{1,2}\.\d{4})', raw)):
            return f'до {to_date(day[1]):%d.%m.%Y}' if to_date(day[1]) else None
        return dogovor.tidy(key, raw)
    return raw


def said(key, new, text, rows=()):
    """Действительно ли человек это написал. Иначе ИИ это придумал."""
    t = low(text)
    if key in FLAGS or key == 'founding':
        return bool(re.search(r'\bвс[её]\b|\+|плюс|\bда\b|\bесть\b|\bнет\b|добавл|направл|согласова|положи|лежит|имеется|получен', t))
    if key == 'status':
        return 'соглас' in t or 'отказ' in t or 'отклон' in t
    if key == 'date':
        day = to_date(new)
        return new in ('', '-') or bool(day) and (any(d == day for _, _, d in shapka.days(t)) or value('date', text, day) == new or
                                                 str(day.day) in [str(int(x)) for x in re.findall(r'\d{1,2}', t)] and any(d.month == day.month and d.day == day.day for _, _, d in shapka.days(re.sub(r'(\d{1,2}[./]\d{1,2})(?![./\d])|(\d{1,2}\s+[а-я]{3,9})(?!\s*\d{4})', lambda m: f'{m[0]}{"." if m[1] else " "}{day.year}', t))))
    if new == '':
        return True
    if key == 'number' and new == 'б/н':
        return bool(re.search(r'б/н|без\s+номера|нет\s+номера|номера\s+нет', t))
    have = squash(text)
    some = words(new) if key == 'partner' else re.findall(r'[а-яёa-z]{4,}|\d{2,}', low(new)) or [squash(new)]
    return squash(new) in have or bool(some) and sum(squash(w)[:5] in have for w in some) >= .7 * len(some) or any(r.get(key) == new for no, r in rows if re.search(rf'(?<!\d){re.escape(str(no))}(?!\d)', text))


def read(engine, model, text, rows, focus='', cancelled=lambda: False):
    """Что человек написал о списке: (вид, [(изменить, №, столбец, значение), (удалить, №), (дополнить, №), (объединить, №, №)], [(№, столбец)], о которых нужно спросить). rows: [(№, строка)]."""
    known = {str(no): row for no, row in rows}
    near = [x for x in rows if str(x[0]) == focus or re.search(rf'(?<!\d){re.escape(str(x[0]))}(?!\d)', text) or any(len(w) > 3 and w[:5] in squash(text) for w in words(x[1].get('partner', '')))]
    shown = [x for x in rows if x in near or x in rows[-15:]][-40:]
    table = '\n'.join(f'№ {no}: ' + '; '.join(f'{k}: {" ".join(row[k].split())[:90] or "пусто"}' for k in NAMES if k in row and (k != 'notes' or row[k])) for no, row in shown)
    fields = {'vid': {'type': 'string', 'enum': [FIX, RIGHT, OTHER]},
              'deistviya': {'type': 'array', 'maxItems': 12, 'items': {'type': 'object', 'additionalProperties': False, 'required': ['chto', 'stroka', 'vtoraya', 'pole', 'znachenie'], 'properties': {
                  'chto': {'type': 'string', 'enum': [SET, DELETE, FILL, JOIN]}, 'stroka': {'type': 'string'}, 'vtoraya': {'type': 'string'}, 'pole': {'type': 'string', 'enum': ['', *NAMES]}, 'znachenie': {'type': 'string'}}}}}
    a = engine.ask(model, PROMPT.format(columns='\n'.join(f'- {k}: {v}' for k, v in NAMES.items()), rows=table or 'пока пусто', today=f'{datetime.date.today():%d.%m.%Y}',
                                        focus=f'Если строка никак не названа, это строка № {focus}.' if focus else ''), f'Сообщение сотрудника:\n{text}', fields, lambda *x: None, cancelled)
    if a.get('vid') != FIX:
        return (RIGHT if a.get('vid') == RIGHT else OTHER), [], []
    ops, ask = [], []
    named = about(text, rows) or ([focus] if focus in known else [])
    if not named or named[0] not in known:
        return FIX, [], [(named[0] if named else '', '')]
    column = any(re.search(rx.lstrip('^'), squash(w)) for w in re.findall(r'\w+', low(text)) for k, rx in (('notes', 'примечани'), ('date', '^дат'), ('term', '^срок'), ('number', '^номер'), ('status', '^статус')))
    for x in a.get('deistviya') or []:
        what, no, second, key, raw = (str(x.get(k) or '').strip(' №') for k in ('chto', 'stroka', 'vtoraya', 'pole', 'znachenie')) if isinstance(x, dict) else [''] * 5
        if no not in named:
            if len(named) > 1:  # строк названо несколько, а ИИ говорит о другой
                continue
            no = named[0]
        if what == DELETE and re.search(rf'(?i){REMOVE}|лишн|не\s+нужн|убра|удал', text) and (re.search(r'(?i)строк|запис', text) or not column):
            ops.append((DELETE, no))
        elif what == JOIN and second in named and second != no:
            ops.append((JOIN, no, second))
        elif what == FILL:
            ops.append((FILL, no))
        elif what == SET and key in NAMES:
            new = value(key, raw) if raw else None
            if new is not None and said(key, new, text, rows):
                if new != known[no].get(key, ''):
                    ops.append((SET, no, key, new))
            elif not any(o[:3] == (SET, no, key) for o in ops):
                ask.append((no, key))
    if len(named) == 1 and known[named[0]].get('notes') and re.search(rf'(?i)примечани\w*\W.{{0,15}}(?:{REMOVE}|очисти)|(?:{REMOVE}|очисти)\W.{{0,15}}примечани', text) and not any(o[2:3] == ('notes',) for o in ops):
        ops.append((SET, named[0], 'notes', ''))
        ask = [x for x in ask if x[1] != 'notes']
    return FIX, list(dict.fromkeys(ops)), [x for x in dict.fromkeys(ask) if not any(o[:3] == (SET, *x) for o in ops)]


# ---------- чему программа научилась

def learn(lessons, was, now, table=None, alts=None):
    """Уроки из исправления строки: was это то, что записала программа, now то, что поставил человек. Согласования не запоминаются: у каждого договора они свои."""
    new = []
    old, good = was.get('partner', ''), now.get('partner', '')
    changed = {k for k in now if k in was and (squash(was[k]) != squash(now[k]) or not was[k] and now[k])}
    if 'partner' in changed and old and good:
        if similar(old, good):
            new.append({'kind': 'name', 'was': old, 'now': good})
        elif not any(similar(x['partner'], old) for x in (table.rows.values() if table else ())):
            new.append({'kind': 'never', 'was': old})
    for k in ('title', 'term'):
        if k in changed and was[k] and now[k]:
            new.append({'kind': 'same', 'key': k, 'was': was[k], 'now': now[k], 'who': good})
    for k in ('in_do', 'added'):
        if k in changed and not was[k] and now[k]:
            new.append({'kind': 'usual', 'key': k, 'now': now[k]})
    for k in ('number', 'date', 'title'):
        from_ = [s for s, v in ((alts or {}).get(k) or {}).items() if v and squash(v) == squash(now.get(k, ''))]
        if k in changed and len(from_) == 1:
            new.append({'kind': 'source', 'key': k, 'from': from_[0]})
    fresh = [x for x in new if x not in lessons]
    lessons = [x for x in lessons if not (x['kind'] in ('same', 'name', 'source', 'usual') and any(x['kind'] == y['kind'] and all(x.get(k) == y.get(k) for k in ('key', 'was', 'who')) for y in fresh))]
    return (lessons + fresh)[-500:], fresh


def never(lessons):
    """Компании, о которых человек сказал, что это не контрагент."""
    return ';'.join(x['was'] for x in lessons if x['kind'] == 'never')


def source(lessons, key):
    return next((x['from'] for x in reversed(lessons) if x['kind'] == 'source' and x['key'] == key), '')


def apply(lessons, found):
    """Ставит в новую строку то, на что человек уже исправлял такое же. Всегда с пометкой."""
    put = lambda k, v: found.__setitem__(k, {'line': '', **found.get(k, {}), 'value': v, 'status': 'check', 'note': 'так вы исправили раньше, сверьте'})
    for x in lessons:
        have = found.get(x.get('key') or 'partner', {}).get('value', '')
        if x['kind'] == 'name' and have and have != x['now'] and squash(have) == squash(x['was']):
            put('partner', x['now'])
        elif x['kind'] == 'same' and squash(have) == squash(x['was']) and similar(x['who'], found['partner']['value']):
            put(x['key'], x['now'])
        elif x['kind'] == 'usual' and not have and found['partner']['value']:
            put(x['key'], x['now'])


def told(x, titles):
    title = titles.get(x.get('key'), x.get('key', ''))
    return {'name': lambda: f'контрагента «{x["was"]}» пишу так: {x["now"]}', 'never': lambda: f'{x["was"]} контрагентом не ставлю',
            'same': lambda: f'{title}: вместо «{x["was"][:80]}» у {x["who"]} пишу «{x["now"][:80]}»', 'usual': lambda: f'{title}: если пусто, ставлю «{x["now"]}»',
            'source': lambda: f'{title}: беру из {"листа согласования" if x["from"] == "sheet" else "договора"}, если они расходятся'}[x['kind']]()
