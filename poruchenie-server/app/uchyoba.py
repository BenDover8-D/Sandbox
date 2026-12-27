"""Учёба на исправлениях человека. Программа помнит, что на что исправили, у каких сторон и из какой строки документа взято верное число.
Одна правка действует только в похожей перевозке и всегда с пометкой «сверьте», число после одной правки только подсказывается. Когда человек исправил то же самое
ещё раз или оставил подставленное, правка становится твёрдой. Отменённая человеком правка забывается. Лежит всё в памяти программы, на этом компьютере."""
import re
import secrets

from check import squash, to_date, to_number
from strany import low

WEIGHTS = ('net_kg', 'gross_kg', 'tare_kg')
COUNTS = ('places', *WEIGHTS, 'rate')
DATES = ('ready_from', 'ready_to', 'delivery_from', 'delivery_to')
PARTIES = ('sender_name', 'receiver_name', 'forwarder_name')
FIRM = 2  # столько поручений должны подтвердить правку, чтобы она действовала без вопросов
LIMIT = 1000
UNITS = ('кг', 'т', 'тн', 'тонн', 'тонны', 'шт', 'руб', 'рублей', 'kg', 'kgs', 'pcs', 'rub')
NUMBER = re.compile(r'(?<![\w.,/-])(\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)(?![\d/-])(\s*(?:т\b|тн\b|тонн))?')
MONTHS = 'январ феврал март апрел ма июн июл август сентябр октябр ноябр декабр'.split()
DAY = re.compile(rf'(?<![\d.])(\d{{1,2}})(?:[./](\d{{1,2}})(?!\d)|\s+({"|".join(MONTHS)})[а-я]*)')
SIZE = re.compile(r'\b(?:20|40|45)\b|фут|\bhc\b|\bdc\b|\bgp\b|hq|порожн|груж|опасн', re.I)  # такие столбцы выбирают по контейнеру, а не по привычке


def amount(fix):
    """Сколько поручений за правку и против неё."""
    return (4 if 'said' in fix else 1) * len(fix.get('ids', ['?'])) - 2 * len(fix.get('no', []))  # замечание словами забывается, когда напомнило зря дважды


firm = lambda fix: 'said' not in fix and amount(fix) >= FIRM


def context(fields):
    """Чьё это поручение: по этому узнаётся похожая перевозка."""
    from pamyat import core, stems
    return {**{k: core(fields.get(k, '')) for k in PARTIES}, 'cargo': sorted(set(stems(fields.get('cargo', ''))))[:4]}


def near(fix, now):
    """Та же ли это обстановка, в которой человек исправил."""
    from pamyat import GROUPS
    if 'who' not in fix or len(fix['who']) > 2 and len({w['sender_name'] for w in fix['who']}) > 1:  # правка из прежних версий или одинаковая у разных отправителей
        return True
    key = fix['key']
    main = next((m for m, keys in GROUPS.items() if key in keys), '')

    def alike(who):
        same = lambda k: len(now[k]) > 2 and now[k] == who[k]
        cargo = bool(set(now['cargo']) & set(who['cargo']))
        if key == 'client':
            return True
        if main in PARTIES and key != main:
            return same(main)
        if main == 'cargo':
            return cargo or key in ('cargo', 'origin') and same('sender_name')
        if key == 'rate':
            return same('forwarder_name')
        return any(same(k) for k in PARTIES[:2] if k != key) or key == 'sender_name' and cargo
    return any(map(alike, fix['who']))


def norm(text):
    return ' '.join(w for w in re.findall('[a-zа-я]+', low(text)) if w not in UNITS)


def _label(lines, i, start):
    """Как подписано число в этом месте: (подпись строки, подпись столбца). В тексте это слова перед числом."""
    line = lines[i]
    if '|' in line:
        cells, c = line.split('|'), line[:start].count('|')
        row = next((norm(x) for x in cells[:c] if len(norm(x)) > 2), '')
        for up in range(i - 1, max(-1, i - 40), -1):
            if lines[up].count('|') != line.count('|'):
                break
            if len(norm(head := lines[up].split('|')[c])) > 2 and not re.search(r'\d{3}', head):
                return row, norm(head), head
        return row, '', cells[0]
    before = line[:start]
    part = re.split(r'[.;,()]\s|\s[-–—]\s', before)[-1]
    part = part if len(norm(part)) > 3 else before
    return ' '.join(norm(part).split()[-4:]), '', part


def places(docs):
    """Все числа и даты документов с подписями. Самих документов здесь нет: бот их забывает, а по подписям ещё можно понять, откуда человек взял верное число."""
    out = {'числа': [], 'даты': []}
    for name, text in docs:
        lines = text.split('\n')
        for i, line in enumerate(lines):
            listed = '|' in line and bool(re.search(r'\d', line.split('|')[0]))  # строки с номерами контейнеров не повторяются
            for m in NUMBER.finditer(line):
                if (value := to_number(m[1])) is not None:
                    row, col, head = _label(lines, i, m.start())
                    out['числа'].append((value, bool(m[2]), row, col, name, line, i, head, listed))
            for m in DAY.finditer(low(line)):
                month = int(m[2]) if m[2] else next(n for n, x in enumerate(MONTHS, 1) if m[3] == x)
                row, col, head = _label(lines, i, m.start())
                out['даты'].append(((int(m[1]), month), False, row, col, name, line, i, head, listed))
    return out


def spots(key, docs):
    """Числа или даты для этого поля: (значение, подпись строки, подпись столбца, файл, строка, номер строки, подпись как есть, строка с номером ли)."""
    docs = docs if isinstance(docs, dict) else places(docs)
    return [(x[0] * 1000 if x[1] and key in WEIGHTS else x[0], *x[2:]) for x in docs['даты' if key in DATES else 'числа']]


def _value(key, text):
    if key in DATES:
        d = to_date(text or '')
        return d and (d.day, d.month)
    return to_number(text) if text else None


def lesson(key, was, now, docs):
    """Из какой строки или столбца человек взял верное число и откуда брала программа: {good, bad, row} или None, если по документам этого не видно."""
    was, now, all_ = _value(key, was), _value(key, now), spots(key, docs)
    good, bad = ([x for x in all_ if v is not None and x[0] == v] for v in (now, was))
    if len({x[1:3] for x in good}) != 1 or not any(good[0][1:3]):
        return None  # числа в документах нет, это сумма, или оно стоит в разных местах
    for b in bad:
        for g in good:
            if b[3] == g[3] and b[5] == g[5] and b[1] == g[1] and b[2] and g[2] and b[2] != g[2]:  # та же строка таблицы, другой столбец
                return None if key == 'rate' and SIZE.search(b[6] + g[6]) else {'good': g[2], 'bad': b[2], 'row': True}
    if key == 'rate' or good[0][7]:
        return None  # строки таблицы ставок это маршруты
    good, bad = ' / '.join(filter(None, good[0][1:3])), ' / '.join(filter(None, bad[0][1:3])) if bad else ''
    return {'good': good, 'bad': bad, 'row': False} if good != bad else None


def _other(fix, value, docs):
    """Что стоит в документах там, откуда человек брал верное число: (значение, файл, строка) или None."""
    all_ = spots(fix['key'], docs)
    where = lambda x: x[2] if fix['row'] else ' / '.join(filter(None, x[1:3]))
    mine = [x for x in all_ if x[0] == value]
    if value is not None and fix['bad'] and not any(where(x) == fix['bad'] for x in mine):
        return None  # программа взяла число не оттуда, где ошиблась в прошлый раз
    if fix['row']:
        lines = {(x[3], x[5]) for x in mine if where(x) == fix['bad']}
        there = [x for x in all_ if where(x) == fix['good'] and (x[3], x[5]) in lines]
    else:
        there = [x for x in all_ if where(x) == fix['good']]
    return (there[0][0], there[0][3], there[0][4]) if len({x[0] for x in there}) == 1 else None


def apply(fixes, found, docs=(), last=True):
    """Ставит то, чему научил человек. last=False: до второго вопроса к ИИ, тогда действуют только твёрдые правки."""
    from pamyat import PAST
    from vyvod import put
    now = context({k: f['value'] for k, f in found.items()})
    done, seen = set(), None
    for fix in sorted(fixes, key=lambda f: (firm(f), 'said' not in f, f.get('ids', ['?'])[-1:] != ['?']), reverse=True):
        key, field = fix['key'], found[fix['key']]
        if key in done or not (firm(fix) or last) or not near(fix, now):
            continue
        if 'said' in fix:
            if last:
                doubt = field['status'] == 'check' and field['note'] and field['note'] + '; '
                field.update(status='check' if field['value'] else field['status'], note=f'{doubt or ""}в прошлый раз было замечание «{fix["said"]}», {fix["from"]}: сверьте', fix=fix['uid'], hint=True)
                done.add(key)
        elif 'good' not in fix:
            if not field['value'] or squash(field['value']) != squash(fix['was']):
                continue
            if fix.get('who') and _named(fix, docs):
                found[key].update(status='check', note=f'в прошлый раз вы исправили это на «{fix["now"][:90]}», {fix["from"]}: сверьте', fix=fix['uid'], hint=True)
                done.add(key)
                continue
            if firm(fix) or 'who' not in fix:
                put(found, key, fix['now'], f'так вы исправили, {fix["from"]}', PAST)
            else:
                put(found, key, fix['now'], f'так вы исправили один раз, {fix["from"]}, а программа взяла «{field["value"][:60]}». Сверьте', 'check')
            found[key]['fix'] = fix['uid'] if 'uid' in fix else ''
            done.add(key)
        elif docs and last:
            seen = seen or places(docs)
            if not (there := _other(fix, _value(key, field['value']), seen)):
                continue
            value, file, line = there
            if value == _value(key, field['value']):
                continue
            text = f'{value[0]:02}.{value[1]:02}.{(to_date(field["value"] or "") or to_date(found["ready_from"]["value"] or found["delivery_to"]["value"] or "") or _today()).year}' if key in DATES else f'{value:g}' if value < 1e6 else str(int(value))
            if firm(fix) or not field['value']:
                put(found, key, text, f'взято из строки «{fix["good"]}», так вы исправляли, {fix["from"]}', PAST if firm(fix) else 'check', (file, line))
                found[key]['fix'] = fix['uid']
            else:
                found[key].update(status='check', note=f'в прошлый раз вы брали это из строки «{fix["good"]}», {fix["from"]}. Там {text}: сверьте', fix=fix['uid'], hint=True)
            done.add(key)


def _today():
    from datetime import date
    return date.today()


def _named(fix, docs):
    """Прежнее значение в этих документах написано прямо, а исправленного в них нет: одна правка его не вытесняет, программа только подсказывает."""
    if firm(fix):
        return False
    text = squash(' '.join(t for _, t in docs))
    return bool(text) and len(squash(fix['was'])) > 3 and squash(fix['was']) in text and squash(fix['now']) not in text and fix['key'] in ('sender_name', 'receiver_name', 'forwarder_name', 'client', 'cargo', 'route')


def without(fixes, id, said=False):
    """Правки без этого поручения. said: забыть и замечания, написанные к нему словами."""
    out = []
    for f in fixes:
        if 'ids' in f:
            f = {**f, 'ids': [x for x in f['ids'] if x != id or 'said' in f and not said], 'no': [x for x in f.get('no', []) if x != id]}
        if f.get('ids', ['?']):
            out.append(f)
    return out


def tell(fixes, id, keys, text, values, title):
    """Замечание словами к полям, для которых из правки правила не вышло. Верное значение оно не подставляет, только напоминает сверить."""
    import sverka
    text, out = ' '.join(text.split())[:200], [f for f in fixes if not ('said' in f and f['key'] in keys and f.get('ids') == [id])]
    known = {f['key'] for f in out if id in f.get('ids', [])}
    return out + [{'key': k, 'said': text, 'client': values.get('client', ''), 'from': title, 'ids': [id], 'no': [], 'who': [context(values)], 'uid': secrets.token_hex(4)}
                  for k in keys if k not in known and k not in sverka.OUR_OWN]


def learn(fixes, id, values, before, docs, stable, title):
    """Новый список правок после того, как человек проверил поручение. before: поля программы, как она их показала. id: одно поручение забирают несколько раз."""
    out = without(fixes, id)  # это же поручение могли забрать раньше, с другими правками
    who = context(values)
    where = {f['uid']: f for f in out if 'uid' in f}

    def add(key, **what):
        same = next((f for f in out if f['key'] == key and squash(f.get('client') or values.get('client', '')) == squash(values.get('client', '')) and all(squash(str(f.get(k, ''))) == squash(str(v)) for k, v in what.items())), None)
        if same:
            same.update(ids=[*same.get('ids', []), id][-20:], who=[w for w in same.get('who', []) if w != who][-4:] + [who], uid=same.get('uid') or secrets.token_hex(4))
        else:
            out.append({'key': key, **what, 'client': values.get('client', ''), 'from': title, 'ids': [id], 'no': [], 'who': [who], 'uid': secrets.token_hex(4)})

    def against(f):
        f['no'] = [*f.get('no', []), id]

    for key, field in before.items():
        field = field if isinstance(field, dict) else {'value': field}
        was, now, used = field['value'], values.get(key, ''), where.get(field.get('fix'))
        kept = squash(was) == squash(now)
        if key not in stable and key not in COUNTS + DATES and not (used and 'said' in used):
            continue
        if used:
            if kept is bool(field.get('hint')):  # отменил подставленное или не послушал подсказку
                against(used)
            elif kept or 'said' in used:
                used.update(ids=[*used.get('ids', []), id][-20:], who=[w for w in used.get('who', []) if w != who][-4:] + [who])
        if kept or not now or used and squash(now) == squash(used.get('was', '')):
            continue
        if key in stable:
            if source := used.get('was', '') if used else was:
                for f in out:  # то же самое раньше исправляли по-другому: верна последняя правка
                    if f is not used and 'was' in f and f['key'] == key and squash(f['was']) == squash(source) and squash(f['now']) != squash(now) and near(f, who):
                        against(f)
                add(key, was=source, now=now)
        elif docs and (what := lesson(key, was, now, docs)):
            add(key, **what)
    return [f for f in out if amount(f) > 0][-LIMIT:]


def told(fix, names):
    """Правка словами, для списка на странице."""
    n, name = len(fix.get('ids', ['?'])), names[fix['key']]
    what = f'{name}: напоминать о замечании «{fix["said"]}»' if 'said' in fix else f'{name}: брать из «{fix["good"]}»' + (f', а не из «{fix["bad"]}»' if fix['bad'] else '') if 'good' in fix else f'{name}: «{fix["was"][:90]}» исправлять на «{fix["now"][:90]}»'
    return {'uid': fix.get('uid', ''), 'text': what, 'firm': firm(fix) or 'who' not in fix, 'times': n, 'from': fix['from']}


def score(values, before):
    """Сколько полей человек оставил как есть: {all, changed, silent}. Оформление не считается, свой номер и дату поручения документы не знают."""
    import sverka
    from fields import FIELDS
    fields = {k: f if isinstance(f, dict) else {'value': f, 'status': 'ok'} for k, f in before.items()}
    keys = [k for k in FIELDS if k in fields and k not in sverka.OUR_OWN and (fields[k]['value'] or values.get(k))]
    changed = [k for k in keys if not (fields[k]['value'] and values.get(k) and sverka.agrees(k, fields[k]['value'], values[k]))]
    return {'all': len(keys), 'changed': changed, 'silent': [k for k in changed if fields[k]['value'] and fields[k]['status'] == 'ok']}
