"""Выводит недостающие поля из того, что уже известно, как это делает опытный сотрудник: страну по городу, вес и места по строкам выгрузки, срок по числу суток в пути, действующую ставку из нескольких.
Каждый вывод получает пометку «додумано» и короткое основание. ИНН, коды, ставки и номера контейнеров программа не выдумывает: их берут только из документов и прошлых поручений."""
import itertools
import re
from datetime import timedelta
from math import ceil

import bukvy
import sroki
import uliki
from check import NUMERALS, date_in, misread, normal, numbers_in, squash, to_date, to_number
from strany import COUNTRIES, RUB, alike, country, low, stop
from uliki import amount, human

THOUGHT = 'thought'


def put(found, key, value, why, status=THOUGHT, place=('', '')):
    found[key] = {'value': str(value), 'status': status, 'file': place[0], 'line': place[1].strip()[:300], 'note': why}


BEFORE = r'\bраньше\b|\bранее\b|прошл|прежн|\bдо этого\b|обычно воз'  # рассказ о других перевозках
# ИИ не может это знать, если этого нет в документах
CURRENCY = r'\busd\b|\$|доллар\w*|\bcny\b|\brmb\b|юан\w*|\beur\b|€|\bевро\b|тенге|\bkzt\b'
BARE = r'(?:восточн|сортировочн|товарн|главн|пассажирск|южн|северн|западн|центральн)\w*'  # «Восточный» без города это половина названия станции
STRICT = ('forwarder_inn', 'sender_inn', 'gng', 'tnved', 'registry_number', 'tare_kg', 'rate')


def stations(route):
    out = [s for s in re.split(r'\s+[-–—]\s+|\s*[–—]\s*', re.sub(uliki.WAY_NOTE, '', route)) if s.strip()]
    if len(out) == 1:  # «Тучково-Железорудная-Достык» без пробелов
        out = re.split(r'(?<!Санкт)(?<!Улан)(?<!Нур)(?<!Алма)(?<!Усть)-(?=[А-ЯЁA-Z])', route)
    return out


def same(a, b):
    """Одна станция или город: «Костанай» и «Костанай-Главный», «Selyatino» и «Селятино»."""
    if alike(a, b):
        return True
    a, b = squash(a), squash(b)
    return bool(a and b) and (a[:6] == b[:6] or a in b or b in a)


def elsewhere(line, way, ways=()):
    """Строка тарифа называет маршрут, и это не путь way: обе станции пути должны быть в ней по порядку. ways: пути из uliki.routes, они бывают и по столбцам."""
    ends, text = [squash(s)[:6] for s in way if len(squash(s)) > 2], squash(line)
    here = [w[0] for w in ways if len(w[0]) > 2 and w[2].strip(' |') in line and same(w[0][0], way[0]) and same(w[0][-1], way[-1])] if len(way) > 2 else []
    if len(way) > 2 and not here:  # в строке два предложения с разными путями, а сумма стоит в одном из них
        here = [w for m in uliki.CHAIN.finditer(line) if len(w := [uliki.station(x) or x for x in re.split(r'\s+[-–—]\s+', m[0])]) > 2 and same(w[0], way[0]) and same(w[-1], way[-1])]
    if here and not any(all(any(same(x, y) for y in chain[1:-1]) for x in way[1:-1]) for chain in here):  # концы те же, а граница другая: через Забайкальск, а не через Достык
        return True
    return bool(ends and (re.search(r'\s[-–—]\s|[а-яё][–—][А-ЯЁ]', line) or any(w[2].strip(' |') in line for w in ways))) and not 0 <= text.find(ends[0]) < text.rfind(ends[-1])


def complete(found, docs, numbers):
    """Дополняет и поправляет поля прямо в found. docs: [(имя, текст)], numbers: контейнеры, найденные программой."""
    docs = uliki.joined(docs)
    value = lambda k: found[k]['value']
    number = lambda k: to_number(value(k)) if value(k) else None
    day = lambda k: to_date(value(k)) if value(k) else None
    sure = lambda k: found[k]['status'] == 'ok'
    literal = lambda key, n, place: put(found, key, n, '', 'ok', place)

    if len(value('gng')) == 10:  # вместо ГНГ списан ТН ВЭД
        if not value('tnved'):
            found['tnved'] = found['gng']
        put(found, 'gng', '', '', 'missing')
    for key in STRICT:
        if value(key) and found[key]['status'] == 'check' and not found[key]['file']:
            if place := misread(value(key), docs):
                put(found, key, value(key), 'в скане это место распознано неточно, сверьте по знакам', 'check', place)
            else:
                put(found, key, '', f'ИИ назвал «{value(key)}», но в документах этого нет', 'missing')

    read = {k: value(k) for k in ('sender_name', 'sender_address', 'receiver_name', 'receiver_address', 'route')}
    _codes(found, docs, value, sure, literal)
    _sides(found, docs, value, sure, literal)
    first = {k: (value(k), number(k)) for k in WHOLE}
    _cargo(found, docs, numbers, value, number, sure, literal)
    _newer(found, docs, first, number)
    _places(found, value, sure)
    _money(found, docs, value, number, sure)
    _through(found, docs, value)
    _stray(found, docs, value, number)
    for key, mine in read.items():
        if mine and bukvy.mended(mine, value(key)):
            found[key].update(value=mine, status='check', note=f'в скане «{value(key)}», похоже на ошибку распознавания: сверьте')
    line = low(found['rate']['line'])
    if value('rate') and (m := re.search(CURRENCY, line)) and not re.search(RUB, line):
        found['rate'].update(status='check', note=f'в документе ставка не в рублях, а «{m[0]}»: пересчитайте')
    _dates(found, docs, value, day, sure)


WHOLE = {'places': uliki.PIECE + r'|\bмест', 'net_kg': r'нетто|\bnet\b', 'gross_kg': r'брутто|\bgross\b'}

WORDY = re.compile(rf'(?<![а-яa-z\d-])({"|".join(sorted(NUMERALS, key=len, reverse=True))})(?=\s*(?:[.,;!)]|$))')  # «поддонов получилось тридцать шесть.»


def _newer(found, docs, first, number):
    """В ответном письме места или вес уже другие. Если новое число назвал ИИ, программа ему не мешает, а если его нет ни у кого, поле помечается."""
    for name, text in sroki.corrections(docs, replies=r'нетто|брутто|\bвес|\bмасс|\bмест|' + uliki.PIECE):
        for line in re.split(r'\n|(?<=[а-яёa-z\d»)][а-яёa-z\d»)])[.;!]\s+', text):
            t = uliki.latest(uliki.soft(WORDY.sub(r'\1 мест', low(line))))
            if re.search(rf'{uliki.EACH}|{uliki.PAST}|\bодн[аоиу]|кажд|остальн|из них|\bтар[аыу]\b', t):
                continue
            for key, words in WHOLE.items():
                now, said = number(key), set()
                if not now or found[key]['file'] == name:
                    continue
                if key == 'places':
                    if re.search(words, uliki.soft(low(line))):
                        said = {uliki.amount(m[1]) for m in re.finditer(rf'(?<![\w.,/№-])(?<!\d )({uliki.INTEGER})(?=\s+(?:[а-яa-z]+\s+)?{uliki.PIECE}|\s*(?:мест\w*\s*)?(?:[.,;!)]|$))', t)}
                else:
                    for m in re.finditer(rf'(?:{words})[^\d|;]{{0,40}}?({uliki.NUMBER})\s*({uliki.TONS}|кг|kg)?', t):
                        said.add(uliki.amount(m[1], True) * 1000 if m[2] and not re.match('к|k', m[2]) else uliki.amount(m[1]))
                said = {x for x in said if x and 0.3 * now < x < 3 * now}
                if not said or now in said:
                    continue
                if first[key][1] in said:
                    found[key].update(value=first[key][0], status='ok', note='', file=name, line=line.strip()[:300])
                elif found[key]['status'] != 'check' and (key != 'places' or re.search(uliki.NEWLY + r'|получил|набрал|едут|отправ|груз', f'{low(line)} {t}')):
                    found[key].update(status='check', note=f'в письме названо другое число, {human(min(said))}: сверьте', file=name, line=line.strip()[:300])


def from_contract(found, docs, saved):
    """Чего нет в присланных документах, берётся из договора с этим экспедитором, который уже лежит в папке программы: реквизиты, номер в реестре, ставка с условиями."""
    docs, saved = uliki.joined(docs), uliki.joined(saved)
    names, value = {n for n, _ in saved}, lambda k: found[k]['value']
    number = lambda k: to_number(value(k)) if value(k) else None
    sure = lambda k: found[k]['status'] == 'ok'
    open_ = lambda k: not value(k) or found[k]['status'] == 'check'
    take = lambda key, n, place: put(found, key, n, 'из сохранённого договора', 'ok', place)
    for key, name in (('client', value('client')), ('forwarder_details', value('forwarder_name'))):
        full = uliki.company(saved, name.split(',')[0])
        if full and (open_(key) or not re.search(r'ИНН|БИН', value(key))):
            take(key, full[0], full[1:])
    for key, rx in (('contract', r'(Договор[^\n|]{0,60}?№\s*\S+\s+от\s+\d{1,2}\.\d{1,2}\.\d{4})'), ('registry_number', r'\b(GL-[\w-]+/\d+)'), ('forwarder_inn', None)):
        if key == 'forwarder_inn':
            m = re.search(r'ИНН\W{0,3}(\d{12}|\d{10})\b', value('forwarder_details'))
            hit = m and (m, found['forwarder_details']['file'], found['forwarder_details']['line'])
        else:
            hit = next(((m, n, line) for n, t in saved for line in t.split('\n') if (m := re.search(rx, line))), None)
        if hit and open_(key):
            take(key, hit[0][1], hit[1:])
    if open_('rate'):
        before = {k: found[k] for k in ('rate', 'service', 'route')}
        _money(found, docs + saved, value, number, sure)
        for k in before:
            if k == 'route' and not before[k]['value'] and found[k].get('guess'):  # договор может быть о другом маршруте
                found[k] = before[k]
            elif found[k] is not before[k] and found[k]['file'] in names:
                found[k].update(status=THOUGHT, note=(found[k]['note'] + '. ' if found[k]['note'] else '') + 'Взято из сохранённого договора, проверьте, что условия не изменились')


def _codes(found, docs, value, sure, literal):
    """Коды груза: ИИ путает ТН ВЭД, ГНГ и ЕТСНГ, а в документах они подписаны"""
    signed, names = uliki.codes(docs), {'tnved': 'ТН ВЭД', 'gng': 'ГНГ', 'etsng': 'ЕТСНГ'}
    for key in ('tnved', 'gng'):
        if len(signed[key]) > 1:  # «код правильный 6303921000, прошлый не берите»
            signed[key] = next((x for n in sroki.corrections(docs) if len(x := uliki.codes([n])[key]) == 1), signed[key])
        other = next((names[k] for k in signed if k != key and value(key) in signed[k] and value(key) not in signed[key]), None)
        if len(signed[key]) == 1 and value(key) not in signed[key]:
            code, place = next(iter(signed[key].items()))
            literal(key, code, place)
        elif value(key) in signed[key] and not sure(key):
            literal(key, value(key), signed[key][value(key)])
        elif value(key) and other and not signed[key]:
            put(found, key, '', f'{value(key)} это код {other}, а код {names[key]} в документах не назван', 'missing')


def _native(docs, name):
    """«OOO Ufa Nasos Test» в инвойсе и ООО «Уфа Насос Тест» в письме это одна компания, в поручение идёт русское название: (название с ИНН, [файл, строка]) или None"""
    bare = re.sub(r'\b(?:OOO|LLC|JSC|AO|PAO|ZAO|TOO|LLP|Ltd|Co)\b\.?|["«»“”]', ' ', name.split(',')[0]).strip()
    if not bare.isascii() or not re.match(r'\W*(?:OOO|LLC|JSC|AO|PAO|ZAO|TOO|LLP)\b', name):
        return None
    twin = next((m[0] for _, t in docs for m in re.finditer(rf'{uliki.FORM}\s*[«"“]([^»"”\n]{{2,60}})[»"”]', t) if alike(m[1], bare)), None)
    full = twin and uliki.company(docs, twin)
    return full and (full[0], list(full[1:]))


def _swapped(found, docs, value, literal):
    """ИИ поставил в поручение нас самих или экспедитора, перепутал отправителя с получателем или депо с владельцем порожних, а в документах стороны названы прямо."""
    other, core = {'sender_name': 'receiver_name', 'receiver_name': 'sender_name'}, lambda x: squash(re.sub(rf'^\W*(?:СП\s+)?{uliki.FORM}\b', '', re.split(r', (?:ИНН|БИН)', x)[0]))
    named = uliki.sides(docs)
    signed = {k: x for k, x in uliki.labels(docs).items() if k in other and len(core(x[0])) > 3}
    fresh = {k: x for k, x in named.items() if k in signed and x[2] != signed[k][2] and re.search(r'теперь|измен|смен|помен|нов(?:ый|ая)\b|друг(?:ой|ая)\b|вместо', low(x[2]))}  # «получатель изменился, теперь это ТОО «Степь»», а подпись «Получатель: …» стоит в старом письме
    said = {**named, **signed, **fresh}
    alike = lambda a, b: bool(a and b) and (a in b or b in a)
    aside = [core(value(k).split(',')[0]) for k in ('client', 'forwarder_name')]
    hosts = {k: x for k, x in uliki.hosts(docs).items() if k not in said and not any(alike(core(x[0]), y) for y in [*aside, *(core(z[0]) for z in said.values())])}  # чей склад и кому груз едет
    said |= {k: x for k, x in hosts.items() if value(k)}
    alien, now = lambda x: any(alike(x, y) for y in aside), {k: core(value(k)) for k in other}
    owned = lambda k, name: len(squash(value(k))) > 5 and bool(full := uliki.company(docs, value(name).split(',')[0])) and squash(value(k)) in squash(full[0])  # адрес стоит в реквизитах этой компании
    beside = lambda k, name: bool(value(k)) and core(value(name).split(',')[0])[:12] in squash(found[k]['line'])
    way, land = stations(value('route')), lambda x: (country(x) or [''])[0]
    lands = [stop(way[0]), stop(way[-1])] if len(way) > 1 else ['', '']
    live = [land(value(f'{x}_address')) or land(value(f'{x}_name')) or value(f'{x}_country') for x in ('sender', 'receiver')]
    turned = all(lands) and lands[0] != lands[1] and live == lands[::-1] and not any(now[k] and alike(now[k], core(x[0])) for k, x in said.items()) \
        and any(same(w[0][0], way[0]) and same(w[0][-1], way[-1]) for w in uliki.routes(docs))  # груз едет из России в Китай, а отправителем стоит китайская компания
    if turned or any(now[k] and now[other[k]] and alike(now[other[k]], core(x[0])) and not alike(now[k], core(x[0])) and not alien(now[k]) for k, x in said.items()):  # названный получатель стоит отправителем
        right = not any(owned(f'{a}_address', f'{a}_name') for a in ('sender', 'receiver')) and any(beside(f'{a}_address', f'{b}_name') and not beside(f'{a}_address', f'{a}_name') for a, b in (('sender', 'receiver'), ('receiver', 'sender')))  # перепутаны одни названия
        for k in ['name'] if right else ['name', 'address', 'country']:
            found[f'sender_{k}'], found[f'receiver_{k}'] = found[f'receiver_{k}'], found[f'sender_{k}']
        put(found, 'sender_inn', '', '', 'missing')
        now = {k: core(value(k)) for k in other}
    yard = uliki.depot(docs) if value('empty') == 'Да' else (None, [])
    if yard[0] and (now['receiver_name'] in ('', *map(core, yard[1])) or alien(now['receiver_name'])):
        said['receiver_name'], wrong = yard[0], ['receiver_name']
    else:
        wrong = [k for k in said if now[k] and not alike(now[k], core(said[k][0])) and (alien(now[k]) or now[k] == now[other[k]] or other[k] in said and alike(now[k], core(said[other[k]][0])) or k in fresh and alike(now[k], core(signed[k][0])))]
    for k, x in said.items():  # отправитель и получатель одинаковые, а названа эта компания только получателем
        if other[k] not in said and now[k] and now[k] == now[other[k]] and alike(now[k], core(x[0])):
            for y in ('name', 'address', 'country'):
                y = other[k].replace('name', y)
                if y.endswith('name') or core(x[0])[:12] in squash(found[y]['line']) or y.endswith('country') and found[y]['status'] != 'ok':
                    put(found, y, '', '', 'missing')
    for key in wrong:
        for k in (key.replace('name', 'address'), key.replace('name', 'country'), *(['sender_inn'] if key == 'sender_name' else [])):  # адрес, страна и ИНН были от другой компании
            if core(said[key][0])[:12] not in squash(found[k]['line']):
                put(found, k, '', '', 'missing')
    for key, (text, *place) in said.items():
        if key in wrong or not value(key):
            literal(key, *(_native(docs, text) or (text, place)))


def _sides(found, docs, value, sure, literal):
    """Реквизиты сторон, номер договора и реестра: целиком и дословно, как в документе. ИИ их часто сокращает."""
    _swapped(found, docs, value, literal)
    for key, (text, *place) in uliki.labels(docs).items():
        text = normal(key, text) or text  # «Страна происхождения: КНР»
        if not value(key):
            literal(key, text, place)
        elif not sure(key) and squash(text) != squash(value(key)) and key != 'cargo':
            put(found, key, text, 'так подписано в документе', place=place)
    for key, name in (('client', value('client')), ('forwarder_details', value('forwarder_name') or value('forwarder_details'))):
        full = uliki.company(docs, name.split(',')[0])
        if full and squash(full[0]) != squash(value(key)) and (not sure(key) or squash(value(key)) in squash(full[0])):
            literal(key, full[0], full[1:])
    for who in ('sender', 'receiver'):
        name, address = f'{who}_name', f'{who}_address'
        full = uliki.company(docs, value(name).split(',')[0]) or (value(name), found[name]['file'], found[name]['line'])
        cut = uliki.ADDRESS.search(full[0])
        head, rest = (full[0][:cut.start()], full[0][cut.end():].strip(' :,')) if cut else (full[0], '')
        if rest and (early := re.match(r'(.{3,80}?(?:[»"”]|\b(?:ХХК|ХК|Co\.?,? ?Ltd|Ltd|LLC|JSC|LLP|Inc|GmbH)\b\.?))\s*,\s*(?=[^,]*,\s*(?:ул|пр|просп|мкр)\b)(?!ИНН|БИН|INN|BIN|КПП)(.+)', head)):  # «Дэмо Трейд ХХК, Сонгинохайрхан, ул. Туршилт 4, г. Улан-Батор»
            head, rest = early[1], f'{early[2]}, {rest}'
        rest = re.sub(r'^(?:\W*(?:ИНН|INN|БИН|BIN|КПП|KPP|TIN|ОГРН|OGRN|УНП|VAT|USCC)\b(?:\s*/\s*[A-ZА-Я]+)?\W*\d[\d/ ]{7,}\W+)+', '', rest)  # «INN 9900059596, 142000, Moscow region»
        if value(name) and squash(head) != squash(value(name)) and (squash(value(name)) in squash(head) or rest and squash(value(name)) in squash(full[0])):
            literal(name, head, full[1:])
        if rest and (not value(address) or found[address]['status'] == 'check' and not found[address]['file']):  # ИИ перевёл адрес, а надо списать
            literal(address, rest, full[1:])
    ours = [t for _, t in docs if value('forwarder_name') and squash(re.sub(rf'^{uliki.FORM}\b', '', value('forwarder_name'))) in squash(t)]
    for key, rx in (('forwarder_inn', r'ИНН\W{0,3}(\d{12}|\d{10})\b'), ('sender_inn', r'ИНН\W{0,3}(\d{12}|\d{10})\b')):
        side = 'forwarder_details' if key == 'forwarder_inn' else 'sender_name'
        if not value(key) and (m := re.search(rx, value(side))) and sure(side):
            literal(key, m[1], (found[side]['file'], found[side]['line']))
    for key, rx in (('registry_number', r'\b(GL-[\d-]+/\d+)'), ('contract', r'(Договор[^\n|]{0,60}?№\s*\S+\s+от\s+\d{1,2}\.\d{1,2}\.\d{4})')):
        hits = {m[1]: (n, line) for n, t in docs if t in ours for line in t.split('\n') for m in re.finditer(rx, line)}
        if (not value(key) or not sure(key)) and len(hits) == 1:
            literal(key, *next(iter(hits.items())))


def counted(n, docs, count, deep=False):
    """Получается ли вес из чисел документа: одно на другое, одно на число контейнеров или сумма весов контейнеров, стоящих подряд."""
    text = '\n'.join(t for _, t in docs)
    known = {x for y in numbers_in(text) | {count or 1} for x in (y, y * 1000 if y < 100 else y)}
    if n in known or any(b > 1 and b == int(b) and n / b in known for b in known if b <= 5000):
        return True
    if deep and any(b > 1 and b == int(b) and n % b == 0 and n / b / c in known for b in known if b <= 5000 for c in known if 1 < c <= 5000 and c == int(c)):  # паллеты × коробки × кг
        return True
    row = [amount(m[0]) for m in re.finditer(uliki.NUMBER, text)]
    row = [x * 1000 if x < 40 and x != int(x) else x for x in row]
    row = [x for x in row if 300 <= x <= 40000]
    if count and count > 1 and any(abs(sum(row[i::step][:count]) - n) < 1 for step in range(1, 6) for i in range(len(row))):
        return True
    return any(any(abs(sum(row[i::step][:many]) - n) < 1 for i in range(len(row) - (many - 1) * step)) for step in range(1, 5) for many in range(2, min(12, (len(row) - 1) // step + 1) + 1))  # «шторы 1 800 кг, карнизы 5 400 кг, крючки 640 кг»: сумма по товарам


HEAVY = 32500  # больше груза, кг, в один контейнер не положить


def _split(one, piece, batch, whole):
    """Число контейнеров не названо, но сказано, сколько всего груза и сколько входит в один: (число, расчёт, файл, строка, ровно ли делится) или None"""
    out = []
    if 'places' in one and one['places'][0] > 1:
        out += [(n, one['places'][0], 'мест', *place) for n, *place in whole.values() if n > one['places'][0]]
        for k, x in piece.items():
            out += [(n, one['places'][0] * x[0], 'кг', *place) for some in (k, 'cargo_kg') for n, *place, _ in batch.get(some, {}).values()]
    for k in ('net_kg', 'gross_kg', 'cargo_kg'):
        if k in one:
            out += [(n, one[k][0], 'кг', *place) for some in ({k, 'cargo_kg'} if k != 'cargo_kg' else ('net_kg', 'gross_kg', k)) for n, *place, _ in batch.get(some, {}).values()]
    exact = {round(n / m): (round(n / m), f'{human(n)} {what} / {human(m)} {what} в одном контейнере', *place, True) for n, m, what, *place in out if 1.5 < n / m <= 200 and abs(n / m - round(n / m)) < 0.005}
    rough = {ceil(n / m): (ceil(n / m), f'{human(n)} {what} / {human(m)} {what} в одном контейнере, последний неполный: сверьте', *place, False) for n, m, what, *place in out if 1.05 < n / m <= 200}
    return next(iter(exact.values())) if len(exact) == 1 else next(iter(rough.values())) if not exact and len(rough) == 1 else None


def _cargo(found, docs, numbers, value, number, sure, literal):
    """Контейнеры, места, веса"""
    def settle(key, n, why, place, wrong=()):
        """Ставит посчитанное. Если в документе прямо названо другое число, оно остаётся, но с пометкой."""
        now, count = number(key), number('containers')
        if key != 'places' and now and count and n and now not in wrong and 1.9 * n <= now <= HEAVY * count and value('empty') != 'Да' and counted(now, docs, count, True):
            return  # ИИ насчитал в несколько раз больше, и это выходит из документов: программа, скорее всего, взяла вес одного места или контейнера
        if now == n:
            if not sure(key):
                put(found, key, n, why, place=place)
        elif now is None or not sure(key) or now in wrong:
            put(found, key, n, why, place=place)
        else:
            found[key].update(status='check', note=f'в документе {human(now)}, а {why} получается {human(n)}: сверьте')

    news = sroki.corrections(docs, replies='контейнер|ктк|container')
    mixed = next((x for d in ([[n] for n in news] or []) + [docs] if (x := uliki.mixed(d))), {})
    given = {k: number(k) for k in mixed}
    many, (one, piece, batch), late = uliki.tables(docs), uliki.weights(docs), uliki.loads(news)  # сказанное в поправке важнее заявки, новые поправки впереди
    one, piece = one | late[0], piece | late[1]
    boxed = [t for t in many if t['boxes']]
    lone = None if (told := uliki.boxes(docs)) and told[0] > 1 and re.search(r'\b(?:всего|итого|общ\w+|total)\b', low(told[2])) else uliki.single(docs)  # «… 1 контейнер … Всего 3 контейнера»
    per = r'\b(?:в|на|за|для)\s+(?:один|одном|одного|1)\s+(?:[а-я]+\s+)?(?:(?:20|40|45)\S*\s+(?:фут\w*\s+)?)?(?:контейнер\w*|ктк)\W{0,3}(?:[|:–—-]|\d|по\s|\w+\s+(?:по\s+)?\d)'  # «в одном контейнере 20 биг-бэгов» говорит о каждом, а не о том, что он один
    firm = lambda: sure('containers') and (number('containers') != 1 or lone and not re.search(per, low(lone[1])))  # единица есть почти в любом тексте: «за 1 контейнер»
    amends = sroki.corrections(docs)
    named = [(x, n) for x in news if (n := uliki.boxes([x], True))]
    told = next((n for x, n in named if x in amends or number('containers') in (None, n[0]) or re.search(uliki.NEWLY, low(n[2])) and not re.search(uliki.PAST, low(n[2]))), None)  # новое число контейнеров
    hint = next((n for _, n in named if n[0] > 1 and not re.search(uliki.PAST, low(n[2]))), None)
    had = (uliki.boxes([(n, t) for n, t in docs if n not in {x[0] for x in news}]) or [0])[0]
    if numbers and number('containers') != len(numbers) and not firm():
        put(found, 'containers', len(numbers), 'посчитаны номера контейнеров в документах')
    elif numbers and number('containers') == len(numbers) and not sure('containers'):
        found['containers'].update(status='ok', note='столько же номеров контейнеров в документах')
    elif not numbers and mixed:
        literal('containers', mixed['containers'][0], mixed['containers'][2:])
    elif not numbers and (gone := uliki.fewer(docs)) and not uliki.boxes([(n, t) for n, t in docs if n == gone[2]]) and (was := gone[0] or (uliki.boxes([(n, t) for n, t in docs if n != gone[2]]) or [0])[0]) > gone[1]:
        if number('containers') != was - gone[1]:  # «из пяти контейнеров два отменяем»
            put(found, 'containers', was - gone[1], f'было {was}, из них {gone[1]} отменили', place=gone[2:])
    elif not numbers and (more := uliki.changed(news, had)) and (was := more[0]) + more[1] > 0:
        if number('containers') != was + more[1]:
            put(found, 'containers', was + more[1], f'было {was}, ' + (f'добавили {more[1]}' if more[1] > 0 else f'убрали {-more[1]}'), place=more[2:])
        else:
            found['containers'].update(status='ok', note='', file=more[2], line=more[3])
    elif not numbers and not told and hint and number('containers') and hint[0] != number('containers'):  # в ответе названо другое число, но не сказано, что это всё
        found['containers'].update(status='check', note=f'в письме названо другое число контейнеров, {hint[0]}: сверьте', file=hint[1], line=hint[2])
    elif not numbers and not told and (said := uliki.boxes(docs)) and said[0] != number('containers') and (place := uliki.spoken(news, number('containers'))):
        found['containers'].update(status='ok', note='', file=place[0], line=place[1])
    elif not numbers and (said := told or not firm() and uliki.boxes(docs)):
        literal('containers', said[0], said[1:])
    elif not numbers and not value('containers') and (said := uliki.single(docs)):
        put(found, 'containers', 1, 'назван один контейнер, о других в документах не сказано: сверьте', 'check', said)
    if not numbers and not boxed and not uliki.boxes(docs) and (not lone or re.search(r'\b(?:в|на)\s+(?:один|1)\s', low(lone[1]))) and (n := _split(one, piece, batch, uliki.packages(docs)) or _split(uliki.limit(docs), {}, batch, {})):
        # «156 тонн, в контейнер по 26 биг-бэгов по тонне», «90 рулонов, в один контейнер грузим 18»: значит, контейнеров шесть и пять
        if n[-1] and ((number('containers') or 1) == 1 or not sure('containers')):
            put(found, 'containers', n[0], n[1], place=n[2:4])
        elif not n[-1] and (number('containers') or 1) in (1, n[0]):
            put(found, 'containers', n[0], n[1], 'check', n[2:4])
            one = {k: x for k, x in one.items() if k not in ('places', 'net_kg', 'gross_kg', 'cargo_kg')}  # столько в полном, а последний неполный
        elif n[-1] and number('containers') != n[0]:
            found['containers'].update(status='check', note=f'{n[1]}: выходит {n[0]}, сверьте')
    count = number('containers')

    said = uliki.empty(docs, value('cargo'))
    if said and said[0] != value('empty') and (not value('empty') or said[2]):
        put(found, 'empty', said[0], '', 'ok', said[1])
    elif said and said[2] and not sure('empty'):  # «похожее место есть, сверьте» здесь лишнее: груз в заявке назван
        found['empty'].update(status='ok', note='', file=said[1][0], line=said[1][1])
    elif value('empty') == 'Да' and not re.search(r'порожн|пуст(?:ой|ые|ых|ым)|empty', low(' '.join([t for _, t in docs if not uliki.deal(t)] or [t for _, t in docs]))):
        put(found, 'empty', 'Нет', 'о порожних контейнерах в документах нет ни слова')
    if value('empty') == 'Да' and (not value('cargo') or re.search('контейнер|container', low(value('cargo'))) and not re.search('порожн|пуст|empty', low(value('cargo')))):
        for name, line in ((n, x) for n, t in docs for x in t.split('\n')):
            if m := re.search(r'порожн\w+\s+(?:\w+\s+)?контейнер\w*(?:\s+(\d\d)[\s-]*фут)?', low(line)):
                literal('cargo', 'Порожние контейнеры' + (f' {m[1]} футов' if m[1] else ''), (name, line))
                break

    if t := next((t for t in many if 'tare_kg' in t['same']), None):
        each = t['same']['tare_kg']
        if number('tare_kg') == each:
            found['tare_kg'].update(status='ok', file=t['file'], line=t['line'], note='')
        elif not sure('tare_kg'):
            put(found, 'tare_kg', each, f'одинаковая во всех строках файла {t["file"]}', place=(t['file'], t['line']))
    elif 'tare_kg' in one and not sure('tare_kg') and number('tare_kg') != one['tare_kg'][0]:
        literal('tare_kg', one['tare_kg'][0], one['tare_kg'][1:])
    elif value('empty') == 'Да' and not value('tare_kg') and (own := next((one[k] for k in ('cargo_kg', 'gross_kg', 'net_kg') if k in one and 1500 <= one[k][0] <= 8000), None)):  # «порожние контейнеры, вес каждого 3 940 кг»
        put(found, 'tare_kg', own[0], 'вес одного порожнего контейнера', place=own[1:])
    if (tare := number('tare_kg')) and not 1500 <= tare <= 8000:  # пустой контейнер весит от двух до пяти тонн, другое число ИИ взял из чужого столбца
        if 1.5 <= tare <= 8:
            found['tare_kg']['value'] = str(amount(str(round(tare * 1000, 3))))
        else:
            put(found, 'tare_kg', '', '', 'missing')
        tare = number('tare_kg')

    if value('empty') == 'Да':
        if count:
            settle('places', count, 'порожние контейнеры, мест столько же, сколько контейнеров', ('', ''), {tare})
            weighed = next((t for t in many if 'tare_kg' in t['sums'] and len(t['rows']) == count), None)  # тара бывает разной
            for key in ('net_kg', 'gross_kg') if tare or weighed else ():
                if weighed:
                    settle(key, weighed['sums']['tare_kg'], 'порожние контейнеры, вес это сумма их тары', (weighed['file'], weighed['line']), {tare, tare and tare * count})
                else:
                    settle(key, tare * count, f'порожние контейнеры, вес это их тара: {human(tare)} кг × {human(count)}', ('', ''), {tare})
        return
    whole = uliki.packages(docs, spare := {})
    if number('places') in spare and (n := spare[number('places')])[0] in whole:
        if n[1]:  # «Мест: 24 (18 паллет и 6 ящиков)», а ИИ взял 18
            literal('places', n[0], whole[n[0]][1:])
        else:
            found['places'].update(status='check', note=f'в документах они стоят на {human(n[0])} паллетах или в упаковках: местом обычно считают паллету', quiet=True)
    if len(anew := next((x for n in news if (x := {k: p for k, p in uliki.packages([n]).items() if not re.search(r'\bещ[её]\b|добав|дополнит|\bплюс|минус|убира|из них|из которых|остальн|забраков|\bбрак|\bуже на\b', low(p[2]))})), {})) == 1 and number('places') not in anew:  # «везём 5 контейнеров, мешков 2 200»
        n, *place = next(iter(anew.values()))
        literal('places', n, place)
        whole = anew
    if any('places' in t['sums'] for t in [*boxed, *many]):  # в таблице есть столбец мест: «Поддоны деревянные | 441520» это груз и его код
        whole = {n: x for n, x in whole.items() if ' | ' not in x[2]}
    if whole and 'places' not in one and (not sure('places') or number('places') == count):
        n, *place = whole.get(number('places')) or next(iter(whole.values()))
        if len(whole) == 1:
            literal('places', n, place)
        elif number('places') not in whole:
            put(found, 'places', n, f'в документах названо и {", и ".join(human(x) for x in list(whole)[:3])} мест: сверьте', 'check', place)
    if number('places') and number('places') not in whole and (n := whole.get(number('places') * (count or 1))):  # «120 биг-бэгов», а ИИ посчитал их на один контейнер
        literal('places', n[0], n[1:])
    traps = {x for x in (tare, tare and count and tare * count) if x}  # вес тары вместо веса груза: частая ошибка и людей, и ИИ
    for key, unit in (('places', ''), ('net_kg', ' кг'), ('gross_kg', ' кг')):
        ways, named = [], lambda x: x[key][1:]
        for t in [*boxed, *many]:
            if key in t['sums']:
                ways.append((t['sums'][key], f'сумма по строкам, их {len(t["rows"])}' if len(t['rows']) > 1 else 'из таблицы', (t['file'], t['line'])))
        if key in one and count and not (key != 'places' and (times := number(key) and number(key) / count / one[key][0]) and times > 1 and times in numbers_in(one[key][2])):  # «по 24 места в контейнере, вес 1 050 кг», а ИИ умножил и на 24: это вес места
            ways.insert(0 if key in late[0] else len(ways), (amount(str(one[key][0] * count)), f'{human(one[key][0])}{unit} в одном контейнере × {human(count)}', named(one)))
        if key in piece and number('places') and (sure('places') or found['places']['status'] == THOUGHT):
            ways.insert(0 if key in late[1] else len(ways), (amount(str(round(piece[key][0] * number('places'), 3))), f'{human(piece[key][0])} кг одно место × {human(number("places"))}', named(piece)))
        if key == 'gross_kg' and 'with_box' in one and count and tare and key not in one:
            n, *place = one['with_box']
            ways.append(((n - tare) * count, f'({human(n)} кг с контейнером минус тара {human(tare)} кг) × {human(count)}', place))
        if key != 'places' and 'cargo_kg' in one and count and not {'net_kg', 'gross_kg'} & set(one) and not (key == 'gross_kg' and len(batch.get(key, {})) == 1):  # «брутто 53,3 т, грузим в два контейнера по 26 тонн»
            ways.append((one['cargo_kg'][0] * count, f'{human(one["cargo_kg"][0])} кг в одном контейнере × {human(count)}, нетто это или брутто, не сказано', one['cargo_kg'][1:]))
        wrong = {*(traps if key != 'places' else {count}), *(t['same'].get(key) for t in many if len(t['rows']) > 1), *([one[key][0]] if key in one and (count or 0) > 1 else []),
                 *([piece[key][0], piece[key][0] * (count or 1)] if key in piece else []), *([one['with_box'][0], one['with_box'][0] * (count or 1)] if 'with_box' in one else [])}
        if key != 'places':  # ИИ записал одно и то же число и в нетто, и в брутто, а в документах оба подписаны
            rival = 'gross_kg' if key == 'net_kg' else 'net_kg'
            signed = lambda k: {*batch.get(k, {}), *(t['sums'][k] for t in many if k in t['sums']), *([one[k][0] * (count or 1)] if k in one else []), *([round(piece[k][0] * number('places'), 3)] if k in piece and number('places') else [])}
            if signed(key) and number(key) in signed(rival) - signed(key):
                wrong.add(number(key))
        if key == 'places':  # 9405110090 это код товара, а не места
            ways = [w for w in ways if w[0] <= 10 ** 6]
        if key != 'places' and count and value('empty') != 'Да':  # больше 30 т в контейнер не положить: значит, множитель чужой
            ways = [w for w in ways if w[0] / count <= HEAVY]
        if key != 'places' and not ways and count and (total := batch.get('row', {}).get((key, count))):
            ways.append((total[0], f'сумма весов {human(count)} контейнеров', total[1:3]))
        if key == 'gross_kg' and count and tare and not ways and len(only := list(batch.get('with_box', {}).values())) == 1:
            whole = only[0][0] > 32500 or count == 1  # больше в один контейнер не положить
            ways.append((only[0][0] - tare * count if whole else (only[0][0] - tare) * count, f'{human(only[0][0])} кг с контейнерами минус тара {human(tare)} кг × {human(count)}' if whole else f'({human(only[0][0])} кг с контейнером минус тара {human(tare)} кг) × {human(count)}', only[0][1:3]))
        fresh = next((x for n in news if (x := [*(b := uliki.weights([n])[2]).get(key, {}).values(), *([] if key != 'net_kg' or 'net_kg' in b or 'gross_kg' in b else b.get('cargo_kg', {}).values())])), []) if key != 'places' else []
        if len(fresh) == 1 and key not in late[0] and key not in late[1] and (fresh[0][3] or (count or 1) == 1 or fresh[0][0] > 30500 or counted(fresh[0][0], news, count)) and fresh[0][0] <= HEAVY * (count or 1):  # «меняем: нетто 150 тонн»
            literal(key, fresh[0][0], fresh[0][1:3])
            continue
        told = list(batch.get(key, {}).values())
        heavy = list(batch.get('gross_kg', {}))
        if key == 'net_kg' and not ways and not told and len(heavy) == 1 and 'net_kg' not in one and len(only := [x for n, x in batch.get('cargo_kg', {}).items() if 0.8 * heavy[0] < n < heavy[0]]) == 1 and not sure(key):  # «рис 130 тонн, вес брутто 130,6 т»
            put(found, key, only[0][0], 'вес груза без слова «нетто», а брутто названо отдельно', place=only[0][1:3])
            continue
        if key != 'places' and not ways and not value(key) and not {'net_kg', 'gross_kg'} & {*one, *batch, *(piece if key == 'gross_kg' else {k for k in piece if k == 'gross_kg'})} and len(only := list(batch.get('cargo_kg', {}).values())) == 1:
            put(found, key, only[0][0], 'вес груза, а нетто это или брутто, не сказано', place=only[0][1:3])
            continue
        firm = [x for x in told if x[3]] or (told if not ways else [])  # «общий вес нетто 77 400 кг» или просто «нетто 77 400 кг»
        if key not in late[0] and key not in late[1] and len(firm) == 1 and (not sure(key) or number(key) in wrong or number(key) * (count or 1) == firm[0][0]):
            n, *place, strong = firm[0]
            other = number('gross_kg' if key == 'net_kg' else 'net_kg')
            if count and n > HEAVY * count and (less := next((x for k in (10, 100, 1000) if (x := amount(str(n / k))) <= HEAVY * count and (x == number(key) or other and 0.7 < min(x, other) / max(x, other) and (x <= other) == (key == 'net_kg'))), None)):  # в скане пропала запятая: «1170» вместо «117,0»
                put(found, key, less, f'в документе {human(n)} кг, столько в контейнеры не положить: похоже, при распознавании пропала запятая, сверьте', 'check', place)
                continue
            if strong or (count or 1) == 1 or n > 30500 or number(key) == n:
                literal(key, n, place)
                continue
            if not value(key):
                put(found, key, n, 'не сказано, вся это партия или один контейнер', 'check', place)
                continue
        if key in late[0] or key in late[1]:  # прежнее число из заявки уже не действует
            wrong.add(number(key))
        elif ways:
            ways = [w for w in ways if w[0] == number(key)] or ways  # ИИ выбрал одно из посчитанного
        if ways:
            settle(key, *ways[0], wrong)
        elif key != 'places' and number(key) in wrong:
            found[key].update(status='check', note='похоже на вес самих контейнеров, а нужен вес груза')
    for key in ('net_kg', 'gross_kg'):
        if value(key) and found[key]['status'] == 'check' and not found[key]['file'] and not counted(number(key), docs, count, key != 'places'):
            put(found, key, '', f'ИИ назвал «{value(key)}», но в документах этого нет и расчётом не получается', 'missing')
    for key, (n, parts, *place) in mixed.items():  # «кирпич, 2х20DC, 26 паллет, и кровля, 1х40HC, 30 паллет»: нужна вся перевозка
        if key != 'containers' and (given[key] in (None, n, *parts) or number(key) != given[key]):
            put(found, key, n, 'два вида контейнеров в одной заявке: ' + ' + '.join(human(x) for x in parts), place=place)
    each, whole = piece.get('net_kg', (0,))[0], number('net_kg')
    if not mixed and each and whole and not sure('places') and found['places']['status'] != THOUGHT and whole % each == 0 and whole / each > (count or 0):
        put(found, 'places', amount(str(whole / each)), f'{human(whole)} кг / {human(each)} кг одно место', place=piece['net_kg'][1:])


def _places(found, value, sure):
    """Страны, происхождение, пункт назначения, код ГНГ"""
    way = stations(value('route'))
    for who, title in (('sender', 'грузоотправителя'), ('receiver', 'грузополучателя')):
        key, name, address = f'{who}_country', value(f'{who}_name'), value(f'{who}_address')
        end = way[0 if who == 'sender' else -1] if way else ''
        place = country(address) or country(name)
        if not place and end and not value(key) and stop(end):
            place = stop(end), f'по станции: {end}'
        if place and value(key) != place[0]:
            put(found, key, place[0], place[1] + (f'. В документе стоит «{value(key)}», но адрес {title} в другой стране' if value(key) else ''))
        elif place and not sure(key):
            put(found, key, *place)
        if place and value(key) == place[0] and found[key]['status'] == THOUGHT and address and {found[f'{who}_address']['status'], found[f'{who}_name']['status']} == {'check'}:
            found[key].update(status='check', note=f'{place[1]}, а сам адрес под вопросом')
    if value('origin') and low(value('origin')) not in COUNTRIES and (place := country(value('origin'))):  # «Республика Хакасия», «Wuhan, China»
        put(found, 'origin', *place, place=(found['origin']['file'], found['origin']['line']))
    if (not value('origin') or found['origin']['status'] == 'check' and not found['origin']['file']) and value('sender_country') and value('empty') != 'Да':
        put(found, 'origin', value('sender_country'), 'в документах не названа, взята страна грузоотправителя', 'check' if found['sender_country']['status'] == 'check' else THOUGHT)
    if not value('destination'):
        if value('receiver_address'):
            put(found, 'destination', value('receiver_address'), 'отдельно не указан, поставлен адрес грузополучателя')
        elif way:
            put(found, 'destination', way[-1], 'отдельно не указан, поставлена последняя станция маршрута')
    if len(value('tnved')) >= 6 and sure('tnved') and not sure('gng'):
        put(found, 'gng', value('tnved')[:8].ljust(8, '0'), 'первые 8 цифр кода ТН ВЭД: сверьте по справочнику ГНГ')


def _money(found, docs, value, number, sure):
    """Маршрут, ставка и услуга экспедитора"""
    ways, (start, finish) = uliki.routes(docs), uliki.ends(docs)
    again = found['route']['status'] == 'past'  # путь взят из похожего поручения: тарифы на другие пути к нему не относятся
    now, meets = stations(value('route')), lambda way, places, i: any(same(way[i], y) for x in places for y in {x, x.split(',')[0]})
    bare = lambda x: squash(re.sub(r'(?<![а-я])(?:порт|станция|ст\.?)\s+', '', low(x)))
    if len(now) > 1 and (twin := next((w for w in ways if bare(' '.join(w[0])) == bare(value('route')) and [bare(x) for x in w[0]] != [bare(x) for x in now]), None)):  # «Находка-Восточная» это одна станция
        put(found, 'route', ' - '.join(twin[0]), '', 'ok', twin[1:])
        now = twin[0]
    payee, priced = squash(re.sub(rf'^{uliki.FORM}\b', '', value('forwarder_name'))), {r['file'] for r in uliki.rates(docs)}
    deals, only = {n for n, t in docs if uliki.deal(t) or n in priced and len(payee) > 3 and payee in squash(t[:250]) and not re.match(r'\W*(?:поручение|заявка|заказ)', low(t))}, lambda some: some if len({squash(''.join(w[0])) for w in some}) == 1 else []
    asks = [low(x) for n, t in docs if n not in deals for x in re.split(r'\n|(?<=[а-я]{3}[.;])\s', t) if not re.search(BEFORE, low(x))]
    said = only([w for w in ways if w[1] not in deals and not re.search(uliki.PRICE, low(w[2])) and not {low(s) for s in w[0]} <= set(COUNTRIES)])  # путь, записанный в самой заявке
    if changes := [] if again else uliki.moved(docs):  # «вместо Шымкента везём в Тараз»: прежний путь из заявки больше не нужен
        hit = lambda s, i: any(re.search(uliki.root(s), low(x[i])) for x in changes)
        gone, here = lambda s: hit(s, 0) and not hit(s, 1), lambda s: hit(s, 1)
        fresh = [w for w in ways if w[1] in deals and any(here(s) for s in w[0]) and not any(gone(s) for s in w[0])]
        if any(gone(s) for w in said for s in w[0]):
            said, start, finish = [], *([s for s in some if not gone(s)] for some in (start, finish))
        if any(gone(s) for s in now):
            rows = [w for w in fresh if len(w[0]) == len(now) and all(same(a, b) or gone(b) and here(a) for a, b in zip(w[0], now))]
            if only(rows):
                put(found, 'route', ' - '.join(rows[0][0]), 'в письме путь изменён', THOUGHT, changes[0][2:])
                now = rows[0][0]
            else:
                found['route'].update(status='check', note=f'в письме путь изменён: {changes[0][3].strip()[:120]}')
        if any(here(s) for s in now):
            start, finish = start or now[:1], finish or now[-1:]
    latin = {w for t in asks for w in re.findall('[a-z]{4,}', t)}
    heard = lambda x: any(re.search(uliki.root(x), t) for t in asks) or any(alike(w, x) for w in latin)
    loud = lambda x: any(re.search(uliki.root(x), low(t)) for n, t in docs if n not in deals)  # и «идём через Достык, как в прошлый раз»
    if now and all(x.isascii() for x in now):  # в букинге станции латиницей, а в тарифе экспедитора по-русски
        ours = [w for w in ways if w[1] in deals and len(w[0]) == len(now) and not any(x.isascii() for x in w[0]) and all(same(a, b) for a, b in zip(w[0], now))]
        if only(ours):
            put(found, 'route', ' - '.join(ours[0][0]), '', 'ok', ours[0][1:])
            now = ours[0][0]
    whole = {low(s) for w in ways if w[1] in deals for s in w[0]}  # порт Восточный так и называется
    if full := [next((s for w in sorted(ways, key=lambda w: w[1] not in deals) for s in w[0] if re.search(rf'-{re.escape(low(x))}$', low(s))), x) if re.fullmatch(BARE, low(x)) and low(x) not in whole else x for x in now]:
        if full != now:
            found['route']['value'], now = ' - '.join(full), full
    if len(now) > 2 and not again:
        twins = [w for w in ways if w[1] in deals and len(w[0]) > 2 and same(w[0][0], now[0]) and same(w[0][-1], now[-1])]
        via = [w for w in twins if all(loud(x) for x in w[0][1:-1])]
        if only(via) and not all(loud(x) for x in now[1:-1]):  # ИИ взял путь через другую границу
            put(found, 'route', ' - '.join(via[0][0]), 'через станцию, названную в заявке', THOUGHT, via[0][1:])
            now = via[0][0]
    if said and not finish:
        start, finish = start or said[0][0][:1], said[0][0][-1:]
    elif not finish and not (now and heard(now[-1])):  # «отправить картон из Новодвинска в Сямынь»: станции узнаются по тарифам
        rows = [w for w in ways if w[1] in deals and heard(w[0][-1])]
        rows = [w for w in rows if heard(w[0][0])] or rows
        if len({squash(w[0][-1]) for w in rows}) == 1 and (not now or now[-1:] and any(squash(''.join(w[0])) == squash(''.join(now)) for w in ways if w[1] in deals)):
            start, finish = start or ([rows[0][0][0]] if heard(rows[0][0][0]) else []), [rows[0][0][-1]]
    if now and not (start or finish) and not heard(now[0]) and not heard(now[-1]) and any(squash(''.join(w[0])) == squash(''.join(now)) for w in ways if w[1] in deals):
        found['route']['guess'] = True  # ИИ списал маршрут из договора, а в заявке его нет: похожее прошлое поручение надёжнее
    for k in ('rate', 'service') if again else ():
        if value(k) and found[k]['status'] != 'past' and elsewhere(found[k]['line'], now, ways):
            put(found, k, '', '', 'missing')
    if now and not meets(now, finish, -1):  # ИИ списал первую строку тарифа, а в заявке другая станция назначения или получатель в другой стране
        abroad, land = value('receiver_country'), lambda way: stop(way[-1])
        better = [w for w in ways if meets(w[0], finish, -1) and (not start or meets(w[0], start, 0))] if finish else \
            [w for w in ways if same(w[0][0], now[0]) and land(w[0]) == abroad] if abroad and land(now) not in ('', abroad) and not any(squash(now[-1]) in squash(t) for n, t in docs if n not in {w[1] for w in ways}) else []
        better = [w for w in better if w[1] in deals] or better
        if len(better) > 1 and not only(better):  # до той же станции есть два пути: через названную границу, а если её не назвали, через ту же, что у ИИ
            better = [w for w in better if len(w[0]) > 2 and all(heard(x) for x in w[0][1:-1])] or [w for w in better if [squash(x) for x in w[0][1:-1]] == [squash(x) for x in now[1:-1]]]
        if only(better):
            put(found, 'route', ' - '.join(better[0][0]), 'по станции назначения в заявке' if finish else f'получатель в другой стране: {abroad}', THOUGHT, better[0][1:])
            now = better[0][0]
    if len(now) > 1 and not finish and not again and (home := low(value('receiver_address'))) and found['receiver_address']['status'] == 'ok' and not re.search(uliki.root(now[-1]), home):  # получатель в Оше, а путь ИИ до Бишкека
        better = [w for w in ways if w[1] in deals and re.search(uliki.root(w[0][-1]), home) and same(w[0][0], now[0])]
        if only(better):
            put(found, 'route', ' - '.join(better[0][0]), 'по адресу грузополучателя', THOUGHT, better[0][1:])
            now = better[0][0]
    whole = any(re.search(r'\bвсю перевозку|\bвесь путь|под ключ|от двери|door[- ]to[- ]door|мультимодальн', x) for x in asks)
    if len(now) > 1 and start and not meets(now, start, 0) and (whole or not heard(now[0]) and not any(same(now[0], y) for x in finish for y in {x, x.split(',')[0]})):  # в заявке груз едет из другого места
        better = [w for w in ways if w[1] in deals and meets(w[0], start, 0) and (meets(w[0], finish, -1) if finish else same(w[0][-1], now[-1]))]
        if only(better):
            put(found, 'route', ' - '.join(better[0][0]), 'по месту отправления в заявке', THOUGHT, better[0][1:])
            now = better[0][0]
    if len(now) > 1 and not again and value('sender_country') != value('receiver_country') and [stop(now[i]) for i in (-1, 0)] == [value('sender_country'), value('receiver_country')]:  # ИИ взял обратный путь
        better = [w for w in ways if w[1] in deals and same(w[0][0], now[-1]) and same(w[0][-1], now[0])]
        if only(better) and 'check' not in {found[k]['status'] for k in ('sender_name', 'receiver_name')}:
            put(found, 'route', ' - '.join(better[0][0]), f'груз едет из страны отправителя: {value("sender_country")}', THOUGHT, better[0][1:])
            now = better[0][0]
    got = rate(found, docs, ways)
    asked = [w for w in ways if not finish or meets(w[0], finish, -1)]  # в тарифе бывает другая станция назначения, а начало пути бывает морским
    asked = [w for w in asked if w[1] in deals and meets(w[0], start, 0)] or [w for w in asked if w[1] in deals] or asked
    fits = [w for w in (asked if not now else ways) if (not now or len(w[0]) >= len(now) + sure('route') and same(w[0][0], now[0]) and same(w[0][-1], now[-1]))]
    if not fits and now and not sure('route') and not again:  # ИИ назвал город вместо станции
        fits = [w for w in asked if same(w[0][-1], now[-1]) or same(w[0][0], now[0])]
    if len({squash(''.join(w[0])) for w in fits}) > 1 and only(via := [w for w in fits if len(w[0]) > 2 and all(loud(x) for x in w[0][1:-1])]):
        fits = via
    if got and len({squash(''.join(w[0])) for w in fits}) > 1:
        fits = [w for w in fits if squash(''.join(w[0])) in squash(got[0]['about'])] or fits
    if (not now or len(now) == 2 or not sure('route')) and len({squash(''.join(w[0])) for w in fits}) == 1:
        put(found, 'route', ' - '.join(fits[0][0]), *(('', 'ok') if now or start or finish else ('в заявке маршрут не назван, взят из договора с экспедитором', THOUGHT)), fits[0][1:])
        if not (now or start or finish):
            found['route']['guess'] = True
    elif not now and len(start) == len(finish) == 1:
        put(found, 'route', f'{uliki.station(start[0])} - {uliki.station(finish[0])}', 'по станциям в заявке')
    elif not now and said:
        put(found, 'route', ' - '.join(said[0][0]), '', 'ok', said[0][1:])
    elif len(now) > 1 and ' - '.join(clean := [uliki.station(x) or x for x in now]) != value('route'):  # «ст. Ворсино (184408) – ст. Чэнду»
        found['route']['value'] = ' - '.join(clean)
    now = stations(value('route'))
    middle = lambda way: [squash(x) for x in way[1:-1]]
    if len(now) > 1 and not again and not said and found['route']['status'] != 'check' and not any(loud(x) for x in now[1:-1]):  # до той же станции в тарифе два пути, а в заявке не сказано, каким везти
        twins = {' - '.join(w[0]) for w in ways if w[1] in deals and same(w[0][-1], now[-1]) and same(w[0][0], now[0]) and middle(w[0]) and middle(w[0]) != middle(now)}
        if twins:
            found['route'].update(status='check', note=f'в тарифе есть и другой путь: {sorted(twins)[0]}. В заявке не сказано, каким везти', quiet=True)
    if len(now) > 2 and not again and found['route']['status'] != 'check':
        both = {' - '.join(w[0]) for w in ways if w[1] in deals and same(w[0][-1], now[-1]) and same(w[0][0], now[0]) and middle(w[0]) and middle(w[0]) != middle(now)
                and any(re.search(r'\bили\b|\bлибо\b|\bлюб(?:ой|ая|ую|ым|ое)\b|на выбор|\bor\b|\beither\b', t) and all(re.search(uliki.root(x), t) for x in (*w[0][1:-1], *now[1:-1])) for t in asks)}
        tail = {' - '.join(w[0]) for w in ways if w[1] in deals and 1 < len(w[0]) < len(now) and same(w[0][-1], now[-1]) and same(w[0][0], now[-len(w[0])])
                and any(re.search(rf'(?:\bот|\bиз|\bсо?|\bfrom)\s+(?:(?:порта|станции|города|г\.|порт|the|port|of)\s+){{0,2}}(?:{uliki.root(w[0][0])})[^.;]{{0,45}}\b(?:просим|прошу|просьба|нужно|надо|вез[её]те|повез|отвез|довез|вывез|забра|забер|please|need)', t) for t in asks)}
        if both:  # «переход любой, Достык или Алтынколь»
            found['route'].update(status='check', note=f'в заявке разрешён и другой путь: {sorted(both)[0]}. Сверьте, каким везти', quiet=True)
        elif tail:  # «до Владивостока везём сами, от Владивостока просим вас»
            found['route'].update(status='check', note=f'в заявке просят везти от станции {sorted(tail)[0].split(" - ")[0]}, такой путь в тарифе тоже есть: сверьте', quiet=True)
    got = rate(found, docs, ways, several := [])
    if several and not again and found['rate']['status'] == 'ok':
        found['rate'].update(status='check', note=f'для этой перевозки в документах есть и другая ставка, {human(several[0])}: сверьте')
    if not got:
        alive = [r for r in uliki.rates(docs) if r['sum'] == number('rate')]
        if alive and all(r['dead'] for r in alive):
            found['rate'].update(status='check', note='похоже, что эта ставка уже не действует')
        alive = [r for r in alive if not r['dead'] and r['file'] in {*deals, found['rate']['file']}]
        if again or not alive:
            return _priced(found, value, number)
    r, why = got or (alive[0], '')
    place = r['file'], r['line']
    mine = [w for w in ways if w[2].strip(' |') in r['line']]
    if mine and len(now) > 1 and not again and not said and sure('route') and not any(same(w[0][0], now[0]) or same(w[0][-1], now[-1]) for w in mine):
        found['route'].update(status='check', note=f'ставка {human(r["sum"])} в документах стоит на пути «{" - ".join(mine[0][0])}»: сверьте')
    if got and (number('rate') != r['sum'] or not sure('rate')):
        put(found, 'rate', r['sum'], f'выбрана из нескольких: {why}' + (f' ({r["title"]})' if r['title'] else ''), *([THOUGHT] if why else ['ok']), place=place)
        if not why:
            found['rate']['note'] = ''
    if hollow(value('service')):
        put(found, 'service', '', '', 'missing')
    if (bare := str(r['sum']) not in re.sub(r'[ \u00a0\u202f]', '', value('service')) or len(re.findall('[а-яa-z]{3,}', low(value('service')))) < 4) or not re.search(INCLUDES, low(value('service'))):
        lines, clean = dict(docs)[r['file']].split('\n'), lambda x: re.sub(r'^\W*\d{1,2}(\.\d{1,2})*[.)]\s+', '', x.replace(' | ', ' ')).strip()
        at = lines.index(r['line'])
        part = lambda some: list(itertools.takewhile(lambda x: not uliki.HEADING.match(low(x)), some))
        told = value('service') if len(re.findall('[а-яa-z]{3,}', low(value('service')))) > 3 and not re.search(r'\d[\d \u00a0\u202f]{3,}', value('service')) else ''  # ИИ списал, что входит, но без самой ставки
        more = r.get('given') and f'Включено: {r["given"]}.' or sure('service') and found['service']['file'] in {*deals, r['file']} and told or next((clean(x) for x in [*part(lines[at + 1:]), *part(reversed(lines[:at]))] if re.search(r'включ|вход[ия]т|в том числе|учтен|ставк\w* (?:сквозн|под ключ)|\bв (?:стоимост|цен|ставк)\w*\s+[^.\d]{0,30}(?:тариф|платформ|контейнер|перевозк)', low(x)) and not re.search('реестр|именуем', low(x)) and not re.fullmatch(r'.*\|\W*(включ\w*|входит|услови\w*)\W*', low(x))), '')
        more = more or told
        if not bare:  # ставка в услуге есть, а что в неё входит, не списано
            if more and squash(more) not in squash(value('service')):
                found['service']['value'] = f'{value("service").rstrip(" .;")}. {more}'
        elif ' | ' in r['line'] or ';' in r['line'] or r['many'] and not re.search(INCLUDES, low(r['line'])) or more and more == told:  # ставка из таблицы, а условия отдельным абзацем
            size = f' {min(r["sizes"])} футов' if len(r['sizes']) == 1 else ''
            tax = {True: ', с НДС', False: ', без НДС'}.get(r['tax'], '')
            put(found, 'service', f'Ставка {human(r["sum"])} рублей за контейнер{size}{tax}. {more}'.strip(), 'ставка из таблицы и условия из того же документа', place=place)
        elif re.search(r'включ|вход[ия]т|в том числе|учтен', low(r['line'])) or not more:
            put(found, 'service', clean(r['line']), '', 'ok', place)
        else:
            put(found, 'service', f'{clean(r["line"])} {more}', '', 'ok', place)


def hollow(text):
    """«Ставки согласуются в приложениях к договору»: об услуге и цене здесь ничего нет"""
    parts = [x for x in re.split(r'(?<=[а-яa-z»)])\.\s*', low(text)) if x.strip()]
    empty = r'(?:ставк|стоимост|цен[аыу]|вознагражд|размер|услов)[^.]*(?:соглас(?:ов|у)|определ|устан[ао]вл|указ[аы]|фиксир|привод|отража)[^.]*(?:приложени|соглашени|заявк|поручени|протокол|договор|сторон)|вознагражд[^.]*не (?:выделя|указыва)'
    return bool(parts) and all(re.search(empty, x) and not re.search(r'включ|вход[ия]т|\d{4}', x) for x in parts)


def _stray(found, docs, value, number):
    """Последняя проверка ставки: сумма стоит только в строках другого маршрута, другого размера или у той же перевозки в документах есть и другая сумма. Такая ставка молча не проходит."""
    n, way = number('rate'), stations(value('route'))
    if n and found['rate']['status'] == 'ok' and len(way) > 1:
        ends, near, far, here = [squash(x)[:6] for x in (way[0], way[-1])], [], [], ''
        for name, text in docs:
            here = ''
            for line in text.split('\n') if uliki.deal(text) else ():
                if uliki.CHAIN.search(line) or ends[0] in squash(line) or any(re.search('[а-яё]{4}', low(c)) and not uliki.feet(c) and not re.search('контейнер|руб', low(c)) for c in (line.split(' | ')[:-1])):
                    here = squash(line)
                sums = {uliki.amount(m) for m in re.findall(uliki.SUM, low(line)) if re.fullmatch(r'[\d \u00a0\u202f.,]+', m)}
                if n in sums and here:
                    (near if 0 <= here.find(ends[0]) < here.rfind(ends[1]) else far).append(line)
        if far and not near:
            found['rate'].update(status='check', note='в документах эта сумма стоит у другого маршрута: сверьте')
    told = {uliki.amount(m) for m in re.findall(r'\d[\d \u00a0\u202f]*\d', value('service')) if uliki.amount(m) >= 5000}
    if told and found['service']['status'] == 'ok' and (found['rate']['status'] in ('check', 'missing') or number('rate') not in told):
        found['service'].update(status='check', note='в тексте стоит ставка, а она под вопросом: сверьте' if number('rate') in told else 'сумма в тексте не совпадает со ставкой: сверьте')
    elif told and found['service']['status'] == 'ok' and found['rate']['status'] == THOUGHT:
        found['service']['status'] = THOUGHT


THROUGH = re.compile(r'(?<![Нн]е )\b[Чч]ерез\s+(?:(?:морской\s+)?порт\s+|станци\w+\s+|(?:погран\w*|пограничн\w+)\s*(?:переход|пункт|станци\w+)?\s+|переход\s+)?([А-ЯЁ][а-яё]+(?:-[А-ЯЁа-яё][а-яё]*)*)')


def _through(found, docs, value):
    """«Дальше через порт Владивосток железной дорогой»: в заявке путь из двух станций, а место, через которое везти, названо отдельно."""
    now = stations(value('route'))
    if len(now) != 2 or found['route']['status'] in ('past', 'check'):
        return
    seen = {}
    for name, text in docs:
        for line in text.split('\n') if not uliki.deal(text) else ():
            for m in THROUGH.finditer(line) if not re.search(BEFORE + r'|\bили\b|\bлибо\b', low(line)) else ():
                place = next((x for x in (re.sub('у$', 'а', m[1]), re.sub('ю$', 'я', m[1]), m[1]) if stop(x)), '')
                if place and low(place) not in COUNTRIES and not any(same(place, x) for x in now):
                    seen.setdefault(place, (name, line))
    if len(seen) == 1:
        place, where = next(iter(seen.items()))
        put(found, 'route', f'{now[0]} - {place} - {now[1]}', f'в заявке сказано везти через {place}', place=where)


def _priced(found, value, number):
    """В услуге перечислено, что входит, а самой ставки нет: она дописывается впереди"""
    if hollow(value('service')):
        put(found, 'service', '', '', 'missing')
    n, text, line = number('rate'), value('service'), low(found['rate']['line'])
    if n and text and found['service']['status'] != 'past' and not re.search(r'\d[\d \u00a0\u202f]{3,}', text) and (re.search(RUB, line) or not re.search(CURRENCY, line)):
        found['service']['value'] = f'Ставка {human(n)} рублей за контейнер. {text}'


INCLUDES = r'включ|вход[ия]т|в том числе|учтен|тариф|платформ'


def _dates(found, docs, value, day, sure):
    """Готовность и доставка"""
    news = sroki.corrections(docs, replies=f'{sroki.READY}|{sroki.ARRIVE}')  # сказанное в поправке важнее заявки
    asks = [(n, t) for n, t in docs if not uliki.deal(t)]  # а сказанное в заявке важнее сроков действия тарифа
    days = sroki.transit(news) or sroki.transit(docs)
    way = stations(value('route'))
    names = lambda line, x: re.search(uliki.root(x), low(line)) or any(alike(w, x) for w in re.findall('[A-Za-z]{4,}', line))
    loads, comes = ({d for s in sroki.periods(asks, words) for d in s[:2] if d} for words in (sroki.READY, sroki.ARRIVE))
    heads = [uliki.HEADING.match(low(x)) for _, t in docs for x in t.split('\n')[:12]]
    titles = {*(sroki.written(t) for _, t in docs), *(to_date(m[2]) for m in heads if m)} - {None}  # даты писем, заявок и приложений
    for key in ('ready_from', 'ready_to', 'delivery_from', 'delivery_to'):
        now = day(key)
        same_day = {(d, s[2], s[3]) for words in ('', sroki.READY, sroki.ARRIVE) for s in sroki.periods(asks, words) for d in s[:2] if now and d and (d.day, d.month) == (now.day, now.month)}
        if now and same_day and len({x[0] for x in same_day}) == 1 and (d := min(same_day))[0] != now:  # день верный, а год ИИ взял не тот
            put(found, key, f'{d[0]:%d.%m.%Y}', 'год взят по дате документа', place=d[1:])
        elif now and sure(key) and key.startswith('ready') and now not in loads and now in titles and not sroki.stated(asks, now):
            found[key].update(status='check', note='это дата самого документа, а о погрузке в этот день не сказано: сверьте')
        elif now and now in (comes - loads if key.startswith('ready') else loads - comes) and sure(key):
            found[key].update(status='check', note='в документах это срок доставки' if key.startswith('ready') else 'в документах это день погрузки, а не доставки')
    for a, b, words in (('ready_from', 'ready_to', sroki.READY), ('delivery_from', 'delivery_to', sroki.ARRIVE)):
        said = [sroki.periods(x, words) for x in (*([n] for n in news), asks, docs)]
        if words == sroki.ARRIVE and len(way) > 2:  # «ETA Vladivostok: 20 Dec» это прибытие в порт по пути, а не к получателю
            final = lambda x: [s for s in x if names(s[3], way[-1]) or not any(names(s[3], m) for m in way[1:-1])]
            said = [final(x) or x for x in said]
        others = {d for s in sroki.periods(asks, sroki.ARRIVE if words == sroki.READY else sroki.READY) for d in s[:2] if d}
        if words == sroki.READY and not any(said) and not loads | comes and len(bare := [s for s in sroki.periods(asks, sroki.DAYS) if s[0] and s[0] < s[1]]) == 1:
            said = [*([] for _ in news), bare]
        at = next((i for i, x in enumerate(said) if len({s[:2] for s in x}) == 1), None)
        if at is not None:
            first, last, file, line, guessed = said[at][0]
            where = [news[at]] if at < len(news) else asks
            when = next((sroki.written(t) for n, t in where if n == file), None)
            on_line = lambda k: day(k) and (day(k).day, day(k).month) in sroki.named(sroki._which(line, when))  # но не «5 контейнеров с 19 по 21 июля» и не «вместо 22-го»
            spot = lambda d: (file, line) if (d.day, d.month) in sroki.named(sroki._which(line, when)) else (sroki.stated(where, d) or (file, line))  # крайний срок бывает и в другой строке
            if first and first < last and day(a) == day(b) and day(a) in (first, last):  # «погрузка 14–18 февраля», а ИИ списал один день
                for key, d in ((a, first), (b, last)):
                    put(found, key, d.strftime('%d.%m.%Y'), 'год взят по дате документа' if guessed else '', THOUGHT if guessed else 'ok', spot(d))
            for key, d in ((a, first), (b, last)):
                if not d and day(key) in others - {last}:  # вместо срока доставки ИИ повторил день погрузки
                    d = last
                if d and day(key) != d and (not on_line(key) or day(key) in others - {first, last}):
                    if day(key) and day(key) not in others and (seen := sroki.stated(where, day(key))) and seen[1] != line:  # ИИ прочитал срок в другой строке, спорить с ним программа не берётся
                        found[key].update(status='check', note=f'в документах названо ещё и {d:%d.%m.%Y}: сверьте', file=seen[0], line=seen[1])
                        continue
                    put(found, key, d.strftime('%d.%m.%Y'), 'год взят по дате документа' if guessed else '', THOUGHT if guessed else 'ok', spot(d))
        else:
            named = [s for some in said[len(news):] for s in some]
            spans = {s[:2]: s for s in named if s[0] and s[0] < s[1] and day(a) in s[:2]}
            if day(a) and day(a) == day(b) and len(spans) == 1 and not any(s[1] == day(a) and s[0] in (None, day(a)) for s in named):  # «Загрузка: 16.03 – 18.03», а ИИ списал один день, и отдельно этот день нигде не назван
                (first, last), s = next(iter(spans.items()))
                for key, d in ((a, first), (b, last)):
                    if day(key) != d:
                        put(found, key, d.strftime('%d.%m.%Y'), f'в документах срок с {first:%d.%m.%Y} по {last:%d.%m.%Y}, а ИИ взял один день: сверьте', 'check', s[2:4])
            for x, y in ((a, b), (b, a)):  # ИИ поставил один и тот же срок и в готовность, и в доставку
                if value(x) and day(x) not in others and day(y) in others:
                    put(found, y, value(x), 'в документах названа одна дата')
        if a == 'ready_from' and day(a) and day(b) in (None, day(a)) and (long := sroki.lasts(news) or sroki.lasts(asks)):
            put(found, b, sroki.last_day(day(a), *long[:2]).strftime('%d.%m.%Y'), f'погрузка с {day(a):%d.%m.%Y}, она займёт {long[0]} {"рабочих " * long[1]}дн.', place=long[2:])
        for x, y in ((a, b), (b, a)):
            if value(x) and not value(y) and not (days and a == 'delivery_from'):
                put(found, y, value(x), 'в документах названа одна дата')
    if days:
        put(found, 'delivery_days', str(days[1]), f'в документах {days[0]}–{days[1]} суток, взят больший срок' if days[0] != days[1] else '', THOUGHT if days[0] != days[1] else 'ok', days[2:])
    if days and day('ready_from'):
        first, last = day('ready_from'), day('ready_to') or day('ready_from')
        span = f'{days[0]}–{days[1]}' if days[0] != days[1] else str(days[0])
        for key, d in (('delivery_from', first + timedelta(days[0])), ('delivery_to', last + timedelta(days[1]))):
            if not sure(key):
                put(found, key, d.strftime('%d.%m.%Y'), f'груз готов {(first if key.endswith("from") else last).strftime("%d.%m.%Y")}, в пути {span} дней', place=days[2:])


def rate(found, docs, ways=(), several=None):
    """Ставка экспедитора, которая действует для этой перевозки: (запись из rates, почему) или None. Смотрит только документы с экспедитором."""
    value = lambda k: found[k]['value']
    number, day = (re.findall(r'№\s*(\S+)(?:\s+от\s+(\S+))?', value('contract')) or [('', '')])[0]
    if len(squash(number)) <= 3 and day:  # короткий номер «СТ-5» ищется вместе с датой
        number = f'{number} от {day}'
    ours = [squash(x) for x in (value('forwarder_inn'), re.sub(r'\b(ООО|АО|ПАО|ТОО)\b', '', value('forwarder_name')), number) if len(squash(x)) > 3]
    if not ours:
        return None
    names, ready = {n for n, t in docs if any(x in squash(t) for x in ours)}, to_date(value('ready_from')) if value('ready_from') else None
    some = [r for r in uliki.rates(docs) if r['file'] in names and not r['dead'] and r['sum'] < 5_000_000]
    now = to_number(value('rate')) if value('rate') else None
    boxes = {s for n, t in docs if n not in names for s in uliki.feet(t)} or uliki.feet(value('cargo') + ' ' + value('containers'))
    if not boxes and len(asked := {s for n, t in docs if n in names and not uliki.deal(t) and not any(r['file'] == n for r in some) for s in uliki.feet(t)}) == 1:
        boxes = asked  # экспедитор назван и в самой заявке
    for _, t in sroki.corrections([(n, t) for n, t in docs if n not in names]):  # «контейнер нужен 40HC, а не 20 футов»: старый размер больше не нужен
        if len(boxes) > 1 and len(new := uliki.feet(re.sub(rf'(?:,\s*)?(?:\bа\s+не|\bвместо)\s+(?:[а-я]+\s+){{0,2}}{uliki.FEET}', ' ', low(t)))) == 1 and re.search(rf'(?:\bа\s+не|\bвместо)\s+(?:[а-я]+\s+){{0,2}}{uliki.FEET}|меня[а-я]+[^.;]{{0,40}}{uliki.FEET}', low(t)):
            boxes = new
            break
    way, why, whose = stations(value('route')), [], {uliki.owner(low(t)) for n, t in docs if n not in names} - {None}
    count = to_number(value('containers')) if value('containers') else None
    heavy = next((to_number(value(k)) / count / 1000 for k in ('gross_kg', 'net_kg') if value(k) and count), None) if value('empty') != 'Да' else None
    risky = {uliki.risky(low(x)) for n, t in docs if n not in names for x in t.split('\n')} - {None}
    chilled = any(uliki.cold(low(x)) for n, t in docs if n not in names and not uliki.deal(t) for x in t.split('\n'))
    poured = any(uliki.liquid(low(x)) for n, t in docs if n not in names and not uliki.deal(t) for x in t.split('\n')) or uliki.liquid(low(value('cargo')))
    for reason, fits in (('размер контейнера', lambda r: not boxes or not r['sizes'] or r['sizes'] & boxes), ('порожние или гружёные', lambda r: r['empty'] is None or r['empty'] == (value('empty') == 'Да')),
                         ('срок действия', lambda r: not ready or not r['span'] or (r['span'][0] or ready) <= ready <= (r['span'][1] or ready)),
                         ('чей контейнер', lambda r: len(whose) != 1 or r['whose'] in (None, *whose)), ('опасный груз', lambda r: len(risky) != 1 or bool(r['risky']) == (True in risky)),
                         ('рефрижератор или сухой', lambda r: bool(r['cold']) == chilled), ('флекситанк', lambda r: r['liquid'] == poured),
                         ('вес груза', lambda r: not heavy or not r['load'] or r['load'][0] < heavy <= r['load'][1]), ('маршрут', lambda r: not elsewhere(r['about'], way, ways))):
        left = [r for r in some if fits(r)]
        if reason == 'маршрут' and not left and found['route']['status'] == 'past':  # остались тарифы на другие пути
            return None
        if left and len(left) < len(some):
            some, why = left, [*why, reason]
    goods = {w[:6] for w in re.findall('[а-яёa-z]{5,}', low(value('cargo')))}
    if len({r['sum'] for r in some}) > 1 and (left := [r for r in some if r['label'] and any(re.search(rf'(?<![а-яёa-z]){re.escape(w)}', low(r['label'])) for w in goods)]) and len({r['sum'] for r in left}) == 1 and all(r['line'] == left[0]['line'] for r in some):  # «40HC: 265 000 рублей; автомобили на креплениях: 291 000 рублей»
        some, why = left, [*why, 'название груза']
    exact = [r for r in some if any((w[2].strip(' |') in r['line'] or w[2].strip(' |') in r['about']) and same(w[0][0], way[0]) and same(w[0][-1], way[-1]) for w in ways)] if len(way) > 1 and len({r['sum'] for r in some}) > 1 else []
    if exact and len(exact) < len(some):  # «Циндао – Владивосток – Лагерная» и «Владивосток – Лагерная»: нужна та, что начинается там же
        some, why = exact, [*why, 'маршрут'] if 'маршрут' not in why else why
    for reason, when in (('последнее соглашение', lambda r: r['date']), ('последний срок', lambda r: r['span'] and r['span'][0])):
        dates = [when(r) for r in some if when(r)]
        if dates and len({r['sum'] for r in some}) > 1:
            left = [r for r in some if when(r) == max(dates)]
            some, why = left, [*why, reason] if len(left) < len(some) else why
    sums, count = {r['sum'] for r in some}, to_number(value('containers')) if value('containers') else None
    some = [r for r in some if r['sum'] == sum(sums) / 2] if len(sums) > 2 and sum(sums) / 2 in sums else some  # «тариф, платформа, вознаграждение, итого»
    some = [r for r in some if r['sum'] / count not in sums] if count and count > 1 else some  # сумма за всю партию, а нужна за один контейнер
    if len({r['sum'] for r in some}) > 1 and {r['tax'] for r in some} == {True, False}:  # одна цена, записанная без НДС и с НДС
        some = [r for r in some if r['sum'] == now] or [r for r in some if r['tax']]
    if several is not None and now in {r['sum'] for r in some}:
        several.extend(sorted({r['sum'] for r in some} - {now}))
    return (some[0], ', '.join(why)) if some and len({r['sum'] for r in some}) == 1 else None
