"""Выводит недостающие поля из того, что уже известно, как это делает опытный сотрудник: страну по городу, вес и места по строкам выгрузки, срок по числу суток в пути, действующую ставку из нескольких.
Каждый вывод получает пометку «додумано» и короткое основание. ИНН, коды, ставки и номера контейнеров программа не выдумывает: их берут только из документов и прошлых поручений."""
import itertools
import re
from datetime import timedelta

import sroki
import uliki
from check import date_in, misread, squash, to_date, to_number
from strany import COUNTRIES, country, low
from uliki import amount, human

THOUGHT = 'thought'


def put(found, key, value, why, status=THOUGHT, place=('', '')):
    found[key] = {'value': str(value), 'status': status, 'file': place[0], 'line': place[1].strip()[:300], 'note': why}


# ИИ не может это знать, если этого нет в документах
STRICT = ('forwarder_inn', 'sender_inn', 'gng', 'tnved', 'registry_number', 'tare_kg', 'rate')


def stations(route):
    out = [s for s in re.split(r'\s+[-–—]\s+|\s*[–—]\s*', route) if s.strip()]
    if len(out) == 1:  # «Тучково-Железорудная-Достык» без пробелов
        out = re.split(r'(?<!Санкт)(?<!Улан)(?<!Нур)(?<!Алма)(?<!Усть)-(?=[А-ЯЁA-Z])', route)
    return out


def same(a, b):
    """Одна станция или город: «Костанай» и «Костанай-Главный»."""
    a, b = squash(a), squash(b)
    return bool(a and b) and (a[:6] == b[:6] or a in b or b in a)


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

    _codes(found, docs, value, sure, literal)
    _sides(found, docs, value, sure, literal)
    _cargo(found, docs, numbers, value, number, sure, literal)
    _places(found, value, sure)
    _money(found, docs, value, number, sure)
    line = low(found['rate']['line'])
    if value('rate') and (m := re.search(r'\busd\b|\$|доллар\w*|\bcny\b|\brmb\b|юан\w*|\beur\b|€|\bевро\b|тенге|\bkzt\b', line)) and not re.search('руб|₽', line):
        found['rate'].update(status='check', note=f'в документе ставка не в рублях, а «{m[0]}»: пересчитайте')
    _dates(found, docs, value, day, sure)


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
            if k == 'route' and not before[k]['value']:  # договор может быть о другом маршруте
                found[k] = before[k]
            elif found[k] is not before[k] and found[k]['file'] in names:
                found[k].update(status=THOUGHT, note=(found[k]['note'] + '. ' if found[k]['note'] else '') + 'Взято из сохранённого договора, проверьте, что условия не изменились')


def _codes(found, docs, value, sure, literal):
    """Коды груза: ИИ путает ТН ВЭД, ГНГ и ЕТСНГ, а в документах они подписаны"""
    signed, names = uliki.codes(docs), {'tnved': 'ТН ВЭД', 'gng': 'ГНГ', 'etsng': 'ЕТСНГ'}
    for key in ('tnved', 'gng'):
        other = next((names[k] for k in signed if k != key and value(key) in signed[k] and value(key) not in signed[key]), None)
        if len(signed[key]) == 1 and value(key) not in signed[key]:
            code, place = next(iter(signed[key].items()))
            literal(key, code, place)
        elif value(key) in signed[key] and not sure(key):
            literal(key, value(key), signed[key][value(key)])
        elif value(key) and other and not signed[key]:
            put(found, key, '', f'{value(key)} это код {other}, а код {names[key]} в документах не назван', 'missing')


def _sides(found, docs, value, sure, literal):
    """Реквизиты сторон, номер договора и реестра: целиком и дословно, как в документе. ИИ их часто сокращает."""
    for key, (text, *place) in uliki.labels(docs).items():
        if not value(key):
            literal(key, text, place)
        elif not sure(key) and squash(text) != squash(value(key)) and key != 'cargo':
            put(found, key, text, 'так подписано в документе', place=place)
    for key, (text, *place) in uliki.sides(docs).items():
        if not value(key):
            literal(key, text, place)
    for key, name in (('client', value('client')), ('forwarder_details', value('forwarder_name') or value('forwarder_details'))):
        full = uliki.company(docs, name.split(',')[0])
        if full and squash(full[0]) != squash(value(key)) and (not sure(key) or squash(value(key)) in squash(full[0])):
            literal(key, full[0], full[1:])
    for who in ('sender', 'receiver'):
        name, address = f'{who}_name', f'{who}_address'
        full = uliki.company(docs, value(name).split(',')[0]) or (value(name), found[name]['file'], found[name]['line'])
        cut = uliki.ADDRESS.search(full[0])
        head, rest = (full[0][:cut.start()], full[0][cut.end():].strip(' :,')) if cut else (full[0], '')
        if value(name) and squash(head) != squash(value(name)) and (squash(value(name)) in squash(head) or rest and squash(value(name)) in squash(full[0])):
            literal(name, head, full[1:])
        if rest and not value(address):
            literal(address, rest, full[1:])
    ours = [t for _, t in docs if value('forwarder_name') and squash(re.sub(rf'^{uliki.FORM}\\b', '', value('forwarder_name'))) in squash(t)]
    for key, rx in (('forwarder_inn', r'ИНН\W{0,3}(\d{12}|\d{10})\b'), ('sender_inn', r'ИНН\W{0,3}(\d{12}|\d{10})\b')):
        side = 'forwarder_details' if key == 'forwarder_inn' else 'sender_name'
        if not value(key) and (m := re.search(rx, value(side))) and sure(side):
            literal(key, m[1], (found[side]['file'], found[side]['line']))
    for key, rx in (('registry_number', r'\b(GL-[\d-]+/\d+)'), ('contract', r'(Договор[^\n|]{0,60}?№\s*\S+\s+от\s+\d{1,2}\.\d{1,2}\.\d{4})')):
        hits = {m[1]: (n, line) for n, t in docs if t in ours for line in t.split('\n') for m in re.finditer(rx, line)}
        if (not value(key) or not sure(key)) and len(hits) == 1:
            literal(key, *next(iter(hits.items())))


def _cargo(found, docs, numbers, value, number, sure, literal):
    """Контейнеры, места, веса"""
    def settle(key, n, why, place, wrong=()):
        """Ставит посчитанное. Если в документе прямо названо другое число, оно остаётся, но с пометкой."""
        now = number(key)
        if now == n:
            if not sure(key):
                put(found, key, n, why, place=place)
        elif now is None or not sure(key) or now in wrong:
            put(found, key, n, why, place=place)
        else:
            found[key].update(status='check', note=f'в документе {human(now)}, а {why} получается {human(n)}: сверьте')

    news = sroki.corrections(docs)
    many, (one, piece), late = uliki.tables(docs), uliki.loads(docs), uliki.loads(news)  # сказанное в поправке важнее заявки, новые поправки впереди
    one, piece = one | late[0], piece | late[1]
    boxed = [t for t in many if t['boxes']]
    if numbers and number('containers') != len(numbers) and not sure('containers'):
        put(found, 'containers', len(numbers), 'посчитаны номера контейнеров в документах')
    elif numbers and number('containers') == len(numbers) and not sure('containers'):
        found['containers'].update(status='ok', note='столько же номеров контейнеров в документах')
    elif not numbers and (said := next((n for x in news if (n := uliki.boxes([x]))), None) or not sure('containers') and uliki.boxes(docs)):
        literal('containers', said[0], said[1:])
    count = number('containers')

    said = uliki.empty(docs)
    if said and said[0] != value('empty') and (not value('empty') or said[2]):
        put(found, 'empty', said[0], '', 'ok', said[1])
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
    if (whole := uliki.packages(docs)) and 'places' not in one and (not sure('places') or number('places') == count != whole[0]):
        literal('places', whole[0], whole[1:])
    traps = {x for x in (tare, tare and count and tare * count) if x}  # вес тары вместо веса груза: частая ошибка и людей, и ИИ
    for key, unit in (('places', ''), ('net_kg', ' кг'), ('gross_kg', ' кг')):
        ways, named = [], lambda x: x[key][1:]
        for t in [*boxed, *many]:
            if key in t['sums']:
                ways.append((t['sums'][key], f'сумма по строкам, их {len(t["rows"])}' if len(t['rows']) > 1 else 'из таблицы', (t['file'], t['line'])))
        if key in one and count:
            ways.insert(0 if key in late[0] else len(ways), (amount(str(one[key][0] * count)), f'{human(one[key][0])}{unit} в одном контейнере × {human(count)}', named(one)))
        if key in piece and number('places') and (sure('places') or found['places']['status'] == THOUGHT):
            ways.insert(0 if key in late[1] else len(ways), (amount(str(round(piece[key][0] * number('places'), 3))), f'{human(piece[key][0])} кг одно место × {human(number("places"))}', named(piece)))
        if key == 'gross_kg' and 'with_box' in one and count and tare and key not in one:
            n, *place = one['with_box']
            ways.append(((n - tare) * count, f'({human(n)} кг с контейнером минус тара {human(tare)} кг) × {human(count)}', place))
        if key != 'places' and 'cargo_kg' in one and count and not {'net_kg', 'gross_kg'} & set(one):
            ways.append((one['cargo_kg'][0] * count, f'{human(one["cargo_kg"][0])} кг в одном контейнере × {human(count)}, нетто это или брутто, не сказано', one['cargo_kg'][1:]))
        wrong = {*(traps if key != 'places' else {count}), *(t['same'].get(key) for t in many if len(t['rows']) > 1), *([one[key][0]] if key in one and (count or 0) > 1 else []),
                 *([piece[key][0], piece[key][0] * (count or 1)] if key in piece else []), *([one['with_box'][0], one['with_box'][0] * (count or 1)] if 'with_box' in one else [])}
        if key in late[0] or key in late[1]:  # прежнее число из заявки уже не действует
            wrong.add(number(key))
        elif ways:
            ways = [w for w in ways if w[0] == number(key)] or ways  # ИИ выбрал одно из посчитанного
        if ways:
            settle(key, *ways[0], wrong)
        elif key != 'places' and number(key) in wrong:
            found[key].update(status='check', note='похоже на вес самих контейнеров, а нужен вес груза')
    each, whole = piece.get('net_kg', (0,))[0], number('net_kg')
    if each and whole and not sure('places') and found['places']['status'] != THOUGHT and whole % each == 0 and whole / each > (count or 0):
        put(found, 'places', amount(str(whole / each)), f'{human(whole)} кг / {human(each)} кг одно место', place=piece['net_kg'][1:])


def _places(found, value, sure):
    """Страны, происхождение, пункт назначения, код ГНГ"""
    way = stations(value('route'))
    for who, title in (('sender', 'грузоотправителя'), ('receiver', 'грузополучателя')):
        key, name, address = f'{who}_country', value(f'{who}_name'), value(f'{who}_address')
        end = way[0 if who == 'sender' else -1] if way else ''
        place = country(address) or country(name)
        if not place and end and not value(key) and (place := country(end)):
            place = place[0], f'по станции: {end}'
        if place and value(key) != place[0]:
            put(found, key, place[0], place[1] + (f'. В документе стоит «{value(key)}», но адрес {title} в другой стране' if value(key) else ''))
        elif place and not sure(key):
            put(found, key, *place)
    if value('origin') and low(value('origin')) not in COUNTRIES and (place := country(value('origin'))):  # «Республика Хакасия», «Wuhan, China»
        put(found, 'origin', *place, place=(found['origin']['file'], found['origin']['line']))
    if (not value('origin') or found['origin']['status'] == 'check' and not found['origin']['file']) and value('sender_country') and value('empty') != 'Да':
        put(found, 'origin', value('sender_country'), 'в документах не названа, взята страна грузоотправителя')
    if not value('destination'):
        if value('receiver_address'):
            put(found, 'destination', value('receiver_address'), 'отдельно не указан, поставлен адрес грузополучателя')
        elif way:
            put(found, 'destination', way[-1], 'отдельно не указан, поставлена последняя станция маршрута')
    if len(value('tnved')) >= 6 and sure('tnved') and not sure('gng'):
        put(found, 'gng', value('tnved')[:6] + '00', 'первые 6 цифр как у ТН ВЭД, последние две 00: сверьте по справочнику')


def _money(found, docs, value, number, sure):
    """Маршрут, ставка и услуга экспедитора"""
    ways, (start, finish) = uliki.routes(docs), uliki.ends(docs)
    now, meets = stations(value('route')), lambda way, places, i: any(same(way[i], x) for x in places)
    if now and not meets(now, finish, -1):  # ИИ списал первую строку тарифа, а в заявке другая станция назначения или получатель в другой стране
        abroad, land = value('receiver_country'), lambda way: (country(way[-1]) or [''])[0]
        better = [w for w in ways if meets(w[0], finish, -1) and (not start or meets(w[0], start, 0))] if finish else \
            [w for w in ways if same(w[0][0], now[0]) and land(w[0]) == abroad] if abroad and land(now) not in ('', abroad) and not any(squash(now[-1]) in squash(t) for n, t in docs if n not in {w[1] for w in ways}) else []
        if better and len({squash(''.join(w[0])) for w in better}) == 1:
            put(found, 'route', ' - '.join(better[0][0]), 'по станции назначения в заявке' if finish else f'получатель в другой стране: {abroad}', THOUGHT, better[0][1:])
            now = better[0][0]
    got = rate(found, docs)
    fits = [w for w in ways if (not now or len(w[0]) >= len(now) + sure('route') and same(w[0][0], now[0]) and same(w[0][-1], now[-1]))]
    if not fits and not sure('route'):  # ИИ назвал город вместо станции
        fits = [w for w in ways if same(w[0][-1], now[-1]) or same(w[0][0], now[0])]
    if got and len({squash(''.join(w[0])) for w in fits}) > 1:
        fits = [w for w in fits if squash(''.join(w[0])) in squash(got[0]['about'])] or fits
    if (not now or len(now) == 2 or not sure('route')) and len({squash(''.join(w[0])) for w in fits}) == 1:
        put(found, 'route', ' - '.join(fits[0][0]), '', 'ok', fits[0][1:])
    if not got:
        alive = [r for r in uliki.rates(docs) if r['sum'] == number('rate')]
        if alive and all(r['dead'] for r in alive):
            found['rate'].update(status='check', note='похоже, что эта ставка уже не действует')
        return
    r, why = got
    place = r['file'], r['line']
    if number('rate') != r['sum'] or not sure('rate'):
        put(found, 'rate', r['sum'], f'выбрана из нескольких: {why}' + (f' ({r["title"]})' if r['title'] else ''), *([THOUGHT] if why else ['ok']), place=place)
        if not why:
            found['rate']['note'] = ''
    if str(r['sum']) not in re.sub(r'[ \u00a0\u202f]', '', value('service')) or len(re.findall('[а-яa-z]{3,}', low(value('service')))) < 4:
        lines, clean = dict(docs)[r['file']].split('\n'), lambda x: re.sub(r'^\W*\d{1,2}(\.\d{1,2})*[.)]\s+', '', x.replace(' | ', ' ')).strip()
        at = lines.index(r['line'])
        part = lambda some: list(itertools.takewhile(lambda x: not uliki.HEADING.match(low(x)), some))
        more = r.get('given') and f'Включено: {r["given"]}.' or next((clean(x) for x in [*part(lines[at + 1:]), *part(reversed(lines[:at]))] if re.search(r'включ|вход[ия]т|в том числе', low(x)) and not re.search('реестр|именуем', low(x)) and not re.fullmatch(r'.*\|\W*(включ\w*|входит|услови\w*)\W*', low(x))), '')
        if ' | ' in r['line'] or ';' in r['line']:  # ставка из таблицы, а условия отдельным абзацем
            size = f' {min(r["sizes"])} футов' if len(r['sizes']) == 1 else ''
            tax = {True: ', с НДС', False: ', без НДС'}.get(r['tax'], '')
            put(found, 'service', f'Ставка {human(r["sum"])} рублей за контейнер{size}{tax}. {more}'.strip(), 'ставка из таблицы и условия из того же документа', place=place)
        elif re.search(r'включ|вход[ия]т|в том числе', low(r['line'])) or not more:
            put(found, 'service', clean(r['line']), '', 'ok', place)
        else:
            put(found, 'service', f'{clean(r["line"])} {more}', '', 'ok', place)


def _dates(found, docs, value, day, sure):
    """Готовность и доставка"""
    news = sroki.corrections(docs)  # сказанное в поправке важнее заявки
    days = sroki.transit(news) or sroki.transit(docs)
    for a, b, words in (('ready_from', 'ready_to', sroki.READY), ('delivery_from', 'delivery_to', sroki.ARRIVE)):
        said = [sroki.periods(x, words) for x in (*([n] for n in news), docs)]
        if spans := next((x for x in said if len({s[:2] for s in x}) == 1), ()):
            first, last, file, line, guessed = spans[0]
            on_line = lambda k: day(k) and date_in(day(k), line) and date_in(day(k), sroki.latest(sroki.plain(line)))  # но не «вместо 22-го»
            for key, d in ((a, first), (b, last)):
                if d and day(key) != d and not on_line(key):
                    put(found, key, d.strftime('%d.%m.%Y'), 'год взят по дате документа' if guessed else '', THOUGHT if guessed else 'ok', (file, line))
        for x, y in ((a, b), (b, a)):
            if value(x) and not value(y) and not (days and a == 'delivery_from'):
                put(found, y, value(x), 'в документах названа одна дата')
    if days and day('ready_from'):
        first, last = day('ready_from'), day('ready_to') or day('ready_from')
        span = f'{days[0]}–{days[1]}' if days[0] != days[1] else str(days[0])
        for key, d in (('delivery_from', first + timedelta(days[0])), ('delivery_to', last + timedelta(days[1]))):
            if not sure(key):
                put(found, key, d.strftime('%d.%m.%Y'), f'груз готов {(first if key.endswith("from") else last).strftime("%d.%m.%Y")}, в пути {span} дней', place=days[2:])


def rate(found, docs):
    """Ставка экспедитора, которая действует для этой перевозки: (запись из rates, почему) или None. Смотрит только документы с экспедитором."""
    value = lambda k: found[k]['value']
    ours = [squash(x) for x in (value('forwarder_inn'), re.sub(r'\b(ООО|АО|ПАО|ТОО)\b', '', value('forwarder_name')), next(iter(re.findall(r'№\s*(\S+)', value('contract'))), '')) if len(squash(x)) > 3]
    if not ours:
        return None
    names, ready = {n for n, t in docs if any(x in squash(t) for x in ours)}, to_date(value('ready_from')) if value('ready_from') else None
    some = [r for r in uliki.rates(docs) if r['file'] in names and not r['dead'] and r['sum'] < 5_000_000]
    now = to_number(value('rate')) if value('rate') else None
    boxes = {s for n, t in docs if n not in names for s in uliki.feet(t)} or uliki.feet(value('cargo') + ' ' + value('containers'))
    way = [squash(s)[:6] for s in stations(value('route')) if len(squash(s)) > 3]
    why = []
    for reason, fits in (('размер контейнера', lambda r: not boxes or not r['sizes'] or r['sizes'] & boxes), ('порожние или гружёные', lambda r: r['empty'] is None or r['empty'] == (value('empty') == 'Да')),
                         ('срок действия', lambda r: not ready or not r['span'] or (r['span'][0] or ready) <= ready <= (r['span'][1] or ready)),
                         ('маршрут', lambda r: not way or not re.search(r'\s[-–—]\s', r['about']) or 0 <= squash(r['about']).find(way[0]) < squash(r['about']).rfind(way[-1]))):
        left = [r for r in some if fits(r)]
        if left and len(left) < len(some):
            some, why = left, [*why, reason]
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
    return (some[0], ', '.join(why)) if some and len({r['sum'] for r in some}) == 1 else None
