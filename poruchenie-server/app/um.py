"""Заполняет поручение, как опытный сотрудник. ИИ списывает данные из документов, программа проверяет их и выводит недостающее, берёт остальное из похожего прошлого поручения,
а потом ИИ второй раз смотрит на то, что осталось пустым или сомнительным, и пишет к каждому выводу основание."""
import ast
import json
import re

import check
import kitai
import pachka
import pamyat
import uliki
import vyvod
from fields import DATES, FIELDS, NAMES, NUMBERS, OWN
from strany import low
from sroki import ARRIVE, OTHER, READY, periods, written
from uliki import COUNT, FORM, joined, ours
from vesa import GROSS, NET

# поле: (есть ли о чём спрашивать, как рассуждает опытный сотрудник)
TIPS = {
    'forwarder_name': (r'экспедитор', 'компания, с которой у нас договор транспортной экспедиции и которой мы платим; не наша компания и не заказчик'),
    'forwarder_details': (r'экспедитор', 'название, ИНН, КПП и адрес этой же компании'),
    'forwarder_inn': (r'экспедитор[\s\S]*инн|инн[\s\S]*экспедитор', 'только из документов'),
    'contract': (r'договор', 'договор между нами и экспедитором, а не договор с заказчиком'),
    'sender_name': (FORM.lower() + r'|\b(ltd|co|llc|inc)\b|отправител', 'кто отдаёт груз. В письме это обычно сам автор письма или его поставщик'),
    'sender_inn': (r'инн', 'только из документов'),
    'sender_country': (r'', 'по адресу или городу отправителя'),
    'sender_address': (r'адрес|ул\.|улиц|г\.|street|road|склад|погрузк', 'где забирают груз: склад, терминал, адрес погрузки'),
    'receiver_name': (FORM.lower() + r'|\b(ltd|co|llc|inc)\b|получател', 'кому везут груз'),
    'receiver_country': (r'', 'по адресу или городу получателя'),
    'receiver_address': (r'адрес|ул\.|улиц|г\.|street|road|склад', 'адрес того, кому везут'),
    'route': (r'станц|маршрут|из |в |до ', 'станции отправления, погранперехода и назначения через « - »; если станции не названы, города отправления и назначения'),
    'ready_from': (READY + '|числ', 'первый день, когда груз готов, его грузят, отгружают, подают или вывозят. Год, если он не назван, возьми из даты документа'),
    'ready_to': (READY + '|числ', 'последний день готовности или погрузки; если день один, повтори его'),
    'delivery_from': (ARRIVE + '|суток|дней|срок', 'первый день доставки. Если назван срок в сутках, прибавь его к дню готовности'),
    'delivery_to': (ARRIVE + '|суток|дней|срок', 'последний день доставки; «до 5 марта» это 5 марта'),
    'cargo': (r'груз|товар|везти|отправ|порожн|goods|cargo', 'что везут, в именительном падеже; если везут пустые контейнеры, так и напиши: Порожние контейнеры'),
    'gng': (r'гнг', 'только из документов'),
    'tnved': (r'тн ?вэд|hs ?code|код товара', 'только из документов'),
    'origin': (r'происхожд|origin|made in|производ', 'где произведён груз; если не сказано, страна отправителя'),
    'places': (r'(?<!в)мест|кип|рулон|пакет|пал+ет|короб|ящик|мешк|боч|бэг|биг|ctns|cartons|cases|pkgs|шт', 'сколько всего мешков, рулонов, пакетов, ящиков; если названо на один контейнер, умножь на число контейнеров; число контейнеров сюда не пиши'),
    'net_kg': (r'нетто|вес|масс|тонн|\bт\b|кг|n\.?w|net', 'чистый вес всего груза в килограммах без тары; вес на один контейнер умножь на число контейнеров'),
    'gross_kg': (r'брутто|вес|масс|тонн|\bт\b|кг|g\.?w|gross', 'вес всего груза с упаковкой в килограммах, без веса самих контейнеров'),
    'containers': (r'контейнер|40|20|hc', 'сколько контейнеров едет'),
    'tare_kg': (r'\bтар[аыеу]\b|собственн\w+ (вес|масс)|tare', 'вес одного пустого контейнера в килограммах'),
    'rate': (r'ставк|стоимост|руб', 'сколько мы платим экспедитору за один контейнер; бери последнее соглашение, маршрут и размер контейнера этой перевозки'),
    'service': (r'ставк|включ|услуг', 'абзац о ставке экспедитора и о том, что в неё включено'),
}
PAYEE = ('forwarder_name', 'forwarder_details', 'forwarder_inn', 'contract', 'rate', 'service')  # всё, что зависит от выбора экспедитора
ASK = '''Программа проверила твой ответ и поправила его, как показано выше. Часть полей осталась пустой или вызывает сомнение. Теперь работай как опытный сотрудник отдела перевозок: перечитай документы и выведи эти поля из того, что в них сказано другими словами. Считать и делать выводы теперь можно, но только из документов.

По каждому полю сначала напиши основание, потом значение:
osnovanie: короткая цитата из документа или расчёт, до 15 слов;
znachenie: само значение. Для чисел можно записать действие, например 3*21000.
Если в документах нет ничего, из чего это следует, оставь обе строки пустыми. Компании, ИНН, коды и суммы, которых нет в документах, не придумывай.

Поля:
{fields}'''


def doubts(found, docs):
    """Каждое значение само по себе возможно, а вместе они не вяжутся: опытный сотрудник такое перечитывает. ИИ смотрит на эти поля ещё раз,
    и если он подтвердил значение, пометка снимается. docs: уже собранные uliki.joined"""
    v = {k: f['value'] for k, f in found.items()}
    n = {k: check.to_number(v[k]) if v[k] else None for k in ('places', 'net_kg', 'gross_kg', 'containers')}
    d = {k: check.to_date(v[k]) if v[k] else None for k in ('ready_from', 'ready_to', 'delivery_from', 'delivery_to')}

    def doubt(why, *keys):
        for k in keys:
            if v[k] and found[k]['status'] != 'check':
                found[k].update(was=(found[k]['status'], found[k]['note']), status='check', note=why)

    for k in ('cargo', 'service', 'route', 'destination', 'origin'):
        if kitai.has(v[k]):
            doubt('осталось по-китайски, нужно по-русски', k)

    count, loaded = n['containers'] or 0, v['empty'] != 'Да'
    batch = uliki.weights(docs)[2] if count > 1 and loaded else {}
    for k in ('net_kg', 'gross_kg'):
        said = n[k] and (batch.get(k, {}).get(n[k]) or batch.get('cargo_kg', {}).get(n[k]))
        if said and not said[3] and 3000 <= n[k] <= 31000 and not re.search(rf'(?:{NET}|{GROSS}|вес|масс|weight)[^|:\d]{{0,40}}[|:][^|:\d]{{0,12}}\d', low(said[2])) and '×' not in found[k]['note'] and 'сумма' not in found[k]['note']:
            doubt(f'контейнеров {count}, а сказано ли это про всю партию или про один контейнер, неясно', k)
        if loaded and count and (n[k] or 0) / count > 32500:
            doubt(f'на один контейнер выходит {vyvod.human(round(n[k] / count))} кг, столько в него не грузят', k)
    if n['net_kg'] and n['gross_kg'] and n['net_kg'] > n['gross_kg']:
        doubt('вес нетто получился больше веса брутто', 'net_kg', 'gross_kg')
    if count > 1 and loaded and n['places'] == count and found['places']['status'] != 'ok':
        doubt('мест столько же, сколько контейнеров: похоже, это число контейнеров', 'places')
    for a, b, why in (('ready_from', 'ready_to', 'первый день готовности позже последнего'), ('delivery_from', 'delivery_to', 'первый день доставки позже последнего'),
                      ('ready_from', 'delivery_to', 'груз доставят раньше, чем он готов')):
        if d[a] and d[b] and d[a] > d[b]:
            doubt(why, a, b)
    if d['ready_from'] and d['delivery_to'] and (d['delivery_to'] - d['ready_from']).days > 150:
        doubt('от готовности груза до доставки больше пяти месяцев', 'ready_from', 'ready_to', 'delivery_from', 'delivery_to')
    core = {k: pamyat.core(v[k].split(',')[0]) for k in ('sender_name', 'receiver_name', 'forwarder_name')}
    if core['sender_name'] and core['sender_name'] == core['receiver_name']:
        doubt('отправитель и получатель одинаковые', 'sender_name', 'receiver_name')
    along = lambda k: (k, k.replace('name', 'address'), k.replace('name', 'country'), *(['sender_inn'] if k == 'sender_name' else []))  # вместе с названием неверны адрес, страна и ИНН
    for k in ('sender_name', 'receiver_name'):
        if core[k] and core[k] == pamyat.core(v['client'].split(',')[0]) and not re.search('отправител|получател|shipper|consign', low(found[k]['line'])):
            doubt('это наша компания, она заказывает перевозку, а груз обычно отдаёт и получает другая', *along(k))
        if core[k] and core[k] == core['forwarder_name'] and not re.search('отправител|получател|shipper|consign', low(found[k]['line'])):
            doubt('это экспедитор, которому пишется поручение', *along(k))
    if v['rate'] and found['rate']['status'] == 'check' and v['rate'] in re.sub(r'\D', '', v['service']):
        doubt('ставка под вопросом', 'service')
    way, land = vyvod.stations(v['route']), vyvod.stop
    first, last = (land(way[0]), land(way[-1])) if len(way) > 1 else ('', '')
    s, r = v['sender_country'], v['receiver_country']
    if s and r and s != r and (first, last) == (r, s):
        doubt('путь ведёт из страны получателя в страну отправителя: не перепутаны ли они', *along('sender_name'), *along('receiver_name'))
    if len(vyvod.stations(v['route'])) == 1:
        doubt('названа одна станция, а нужен путь от отправления до назначения', 'route')


def questions(found, docs):
    """О чём спросить второй раз: {поле: в чём сомнение}"""
    text, out = low(' '.join(t for _, t in docs)), {}
    abroad = found['sender_country']['value'] not in ('', 'Россия')
    for k, (about, _) in TIPS.items():
        f = found[k]
        if f['value'] and (f['status'] != 'check' or f.get('quiet')) or not re.search(about, text) or k == 'sender_inn' and abroad:
            continue
        out[k] = f['value'] and (f['note'] or 'значение не нашлось в документах')
    return out


def _count(text, known):
    """Число из ответа ИИ. Действие вроде «3*21000» считает программа, и только если все числа в нём взяты из документов."""
    s = re.sub(r'(?<=\d)[ \u00a0\u202f](?=\d{3}(?!\d))', '', re.sub(r'(?i)\s*(кг|шт|мест\w*|руб\w*|контейнер\w*)\.?', '', text)).replace('×', '*').replace('х', '*').replace('x', '*').replace(',', '.').split('=')[0].strip()
    if re.fullmatch(r'\d+(\.\d+)?', s):
        return s
    if not re.fullmatch(r'[\d.\s*+/()-]{3,60}', s):
        return None

    def value(x):
        if isinstance(x, ast.BinOp) and type(x.op) in (ast.Add, ast.Sub, ast.Mult, ast.Div):
            a, b = value(x.left), value(x.right)
            return a + b if isinstance(x.op, ast.Add) else a - b if isinstance(x.op, ast.Sub) else a * b if isinstance(x.op, ast.Mult) else a / b
        if isinstance(x, ast.Constant) and (float(x.value) in known or x.value == 1000 or x.value / 1000 in known):
            return x.value
        raise ValueError
    try:
        n = value(ast.parse(s, mode='eval').body)
    except (ValueError, SyntaxError, ZeroDivisionError):
        return None
    return str(vyvod.amount(str(round(n, 3)))) if n > 0 else None


def _quoted(why, docs):
    """Строка документа, на которую ИИ сослался: (файл, строка, дата документа) или None"""
    words = lambda s: {check.squash(w) for w in re.findall(r'[\w.,-]{3,}', s)} - {''}
    said, best = words(why), (0, None)
    for name, text in docs if len(said) > 1 else ():
        for line in text.split('\n'):
            mine = words(line)
            both = len(said & mine)
            score = both > 1 and max(both / len(said), both / len(mine))
            if score > best[0]:
                best = score, (name, line, written(text))
    return best[1] if best[0] >= 0.7 else None


def _dated(k, value, why, docs, found):
    """Срок по словам, на которые сослался ИИ: он находит нужное место, а «третью декаду октября» в числа переводит программа. (дата, место) или None"""
    mine, other = (ARRIVE, READY) if k.startswith('delivery') else (READY, ARRIVE)
    hit = _quoted(why, docs)
    if hit and (re.search(mine, low(hit[1])) or not re.search(other, low(hit[1]))):
        name, line, when = hit
        text = (f'Дата: {when:%d.%m.%Y}\n' if when else '') + line
        spans = {s[:2] for s in periods([(name, text)], mine if re.search(mine, low(line)) else '') if s[3] == line}
        if len(spans) == 1:
            first, last = next(iter(spans))
            return (last if k.endswith('_to') or not first else first), (name, line)
    if k.startswith('delivery') and (day := check.to_date(value)):  # ИИ сам прибавил срок в пути к дню готовности
        waits = {int(m[1]) * (7 if m[2] == 'нед' else 1) for _, t in docs for x in low(t).split('\n') if not re.search(OTHER, x)
                 for m in re.finditer(r'(?<!\d)(\d{1,3})\W{0,2}(?:[а-я]{1,12} )?(сут|дн|нед|day)', x) if re.search(rf'(?<!\d){m[1]}(?!\d)', why)}
        for x in ('ready_from', 'ready_to'):
            if (ready := check.to_date(found[x]['value'])) and (day - ready).days in waits:
                return day, hit[:2] if hit else ('', '')
    return None


def merge(found, answer, docs):
    """Второй ответ ИИ. Берётся то, что подтверждается документами: само значение, цитата или расчёт."""
    text = ' '.join(t for _, t in docs)
    known, whole, text_docs = check.numbers_in(text), check.squash(text), joined(docs)
    known |= {COUNT[w] for w in re.findall('[а-я]+', low(text)) if w in COUNT} | {check.to_number(found['containers']['value'] or 'x')}  # «три контейнера» словами
    for k, x in answer.items():
        x = x if isinstance(x, dict) else {'znachenie': x}  # модель без схемы ответа иногда пишет только значение
        raw, why = str(x.get('znachenie') or '').strip(), ' '.join(str(x.get('osnovanie') or '').split())[:200]
        computed = raw and k in NUMBERS and _count(raw, known)
        value = check.normal(k, computed or raw) if raw else None
        if value and 'was' in found[k] and check.squash(value) == check.squash(found[k]['value']):  # ИИ перечитал и подтвердил
            found[k]['status'], found[k]['note'] = found[k].pop('was')
        if not value or check.squash(value) in ('', 'нет', 'пусто', 'неуказано', check.squash(found[k]['value'])):
            continue
        place = check.locate(k, value, docs)
        if k in vyvod.STRICT and not place or k == 'service' and any(n >= 1000 and n not in known for n in check.numbers_in(value)):  # суммы, которых в документах нет
            continue
        boxes = check.to_number(found['containers']['value'] or 'x')
        if k in ('net_kg', 'gross_kg') and boxes and found['empty']['value'] != 'Да' and (check.to_number(value) or 0) > boxes * vyvod.HEAVY:  # ИИ умножил вес партии на число контейнеров
            continue
        if k in ('ready_from', 'ready_to', 'delivery_from', 'delivery_to'):  # срок вывоза ИИ иногда повторяет как срок доставки, и наоборот
            mine, other = (ARRIVE, READY) if k.startswith('delivery') else (READY, ARRIVE)
            days = lambda rx: {d for span in periods(text_docs, rx) for d in span[:2] if d}
            if check.to_date(value) in days(other) - days(mine):
                continue
            if exact := _dated(k, value, why, docs, found):
                if exact[0].strftime('%d.%m.%Y') != found[k]['value'] or found[k]['status'] == 'check':
                    vyvod.put(found, k, exact[0].strftime('%d.%m.%Y'), why, vyvod.THOUGHT, exact[1])
                continue
            if not place and check.to_date(value) not in days(''):  # даты, которых в документах нет ни прямо, ни расчётом
                continue
        words = [check.squash(w) for w in re.findall(r'[\w.,-]{4,}', why)]
        proved = place or computed and computed != raw or words and sum(w in whole for w in words) >= 0.6 * len(words)
        if found[k]['value'] and not proved:
            continue
        note = why if proved else 'ИИ предположил это сам, в документах основания не видно' + (f': {why}' if why else '')
        vyvod.put(found, k, value, note or 'ИИ нашёл со второго раза', vyvod.THOUGHT if proved else 'check', place[:2] if place else ('', ''))
        loose = k == 'places' and computed != raw and not any((p := check.locate(k, n, docs)) and p[2] for n in re.findall(r'\d+', raw.split('=')[0]) if n != found['containers']['value'])  # «2*4», а двух мест в документах нет
        if not (place and place[2]) and not (computed and computed != raw) or loose or k == 'places' and value == found['containers']['value']:
            found[k]['guess'] = True  # рассуждение ИИ слабее того, что было в прошлом поручении


FORWARDER = re.compile(r'^\W*Экспедитор(?:у|ская компания)?\s*[:|–—-]\s*((?:ООО|АО|ПАО|ТОО|ИП|СП)\s*[«"“][^»"”\n]{2,60}[»"”])', re.M | re.I)


def parties(found, docs, company):
    """Клиент в поручении это всегда наша компания, экспедитор это другая сторона договора, по которому мы клиент. ИИ их путает, а в договоре это написано прямо."""
    ours, whole = pachka.known(company), joined(docs)
    names = [x.strip() for x in uliki.names(company).split(';') if x.strip()]  # в документах названия уже приведены к одному виду
    if full := next((x for n in names if (x := uliki.company(whole, n.split(',')[0]))), None):
        vyvod.put(found, 'client', full[0], '', 'ok', full[1:])
    elif len(names) == 1 and not found['client']['value']:
        vyvod.put(found, 'client', names[0], 'из настроек программы', 'ok')
    deals = {f['who']: f for f in pachka.families([(n, t) for n, t in docs if pachka.kind(t, n) == 'договор'], ours) if f['ours'] and f['ours'] not in pachka.SELLERS and f['who']}
    name = pamyat.core(found['forwarder_name']['value'])
    if name and (any(o in name or name in o for o in ours if len(o) > 3) or any(name in pamyat.core(x[0].split(',')[0]) for some in (uliki.labels(whole), uliki.sides(whole)) for k, x in some.items() if k in ('sender_name', 'receiver_name'))):  # мы заказчик, а не экспедитор, и сам себе он груз не везёт
        for k in ('forwarder_name', 'forwarder_details', 'forwarder_inn'):
            if name in pamyat.core(found[k]['value']) or name in check.squash(found[k]['line']):
                found[k] = {'value': '', 'status': 'missing', 'file': '', 'line': '', 'note': ''}
        name = ''
    f = next(iter(deals.values())) if len(deals) == 1 else deals.get(name) or deals and pachka.payees(docs, company)[1]
    if f and name != f['who']:
        if full := uliki.company(whole, f['name']):
            mine = {n for n, _ in f['docs']}
            for k in PAYEE:  # остальное про чужую компанию тоже неверно, кроме цены и договора из документов этого экспедитора
                if not (k in ('contract', 'rate', 'service') and found[k]['file'] in mine):
                    found[k] = {'value': '', 'status': 'missing', 'file': '', 'line': '', 'note': ''}
            vyvod.put(found, 'forwarder_name', re.split(r',\s*(?:ИНН|БИН|КПП|УНП|ОГРН|адрес|\d{6})', full[0])[0], '', 'ok', full[1:])
            vyvod.put(found, 'forwarder_details', full[0], '', 'ok', full[1:])
        elif not name and f['name'] and (place := next(((n, x) for n, t in f['docs'] for x in t.split('\n') if f['name'] in x), None)):  # в договоре только название, без ИНН и адреса
            vyvod.put(found, 'forwarder_name', f['name'], '', 'ok', place)
    if not found['forwarder_name']['value']:  # «Экспедитор: ООО «Волна»» в самой заявке
        said = {pamyat.core(m[1]): (m[1], (n, m[0].strip())) for n, t in docs for m in FORWARDER.finditer(t)}
        said = [x for k, x in said.items() if not any(o in k or k in o for o in ours)]
        if len(said) == 1:
            vyvod.put(found, 'forwarder_name', said[0][0], '', 'ok', said[0][1])
    for k in ('number', 'date'):
        if found[k]['value'] and any(n == found[k]['file'] and pachka.to_us(t, ours) for n, t in whole):
            found[k] = {'value': '', 'status': 'missing', 'file': '', 'line': '', 'note': f'в документах есть поручение № {found[k]["value"]}, но его прислал нам заказчик' if k == 'number' else ''}
    said = f and next(((n, x) for n, t in f['docs'] if pachka.PARTIES.search(low(t)) and (x := uliki.contract(t))), None)
    if said and (check.squash(said[1][1]) not in check.squash(found['contract']['value']) or not re.search(r'\bот\b.*\d{4}', found['contract']['value'])):
        vyvod.put(found, 'contract', said[1][0], '', 'ok', (said[0], said[1][2]))


def first(answer, docs, past=(), memory=None, samples=(), library=None, company=''):
    """Поля после первого ответа ИИ: проверка по документам, выводы программы, похожее прошлое поручение, сохранённый договор."""
    found, numbers = check.fields(answer, docs), check.containers(docs)
    if company:
        parties(found, docs, company)
    if found['number']['value'] and pamyat.earlier(found['number']['value'], docs):
        found['number'] = {'value': '', 'status': 'missing', 'file': '', 'line': '', 'note': f'№ {found["number"]["value"]} это прошлое поручение'}
    vyvod.complete(found, docs, numbers)
    base = pamyat.similar(found, docs, samples or past) or samples and (samples[-1], 'вы прислали его вместе с документами')
    if base:
        pamyat.take(found, base)
        vyvod.complete(found, docs, numbers)
    if library and found['forwarder_name']['value']:
        number = re.search(r'№\s*(\S+)', found['contract']['value'])
        if saved := library(found['forwarder_name']['value'], number[1] if number else ''):
            vyvod.from_contract(found, docs, saved)
    if memory:
        memory.correct(found, docs, last=False)
    return found, numbers, base


def last(found, numbers, base, docs, past=(), memory=None, batch=(), company='', note=''):
    unsure = {k: (f['value'], f['note']) for k, f in found.items() if 'was' in f}  # ИИ перечитал, но сомнение не снял
    vyvod.complete(found, docs, numbers)
    for k, (value, why) in unsure.items():
        if found[k]['value'] == value:
            found[k].update(status='check', note=why)
        found[k].pop('was', None)
    pamyat.rest(found, base, past, batch=batch)
    pamyat.doubt(found, base)
    if (cargo := found['cargo'])['status'] == 'check' and cargo['note'].startswith('в документах такого нет') and (own := kitai.goods(docs)):
        cargo['note'] = f'переведено с китайского: {own}, сверьте'
    if memory:
        memory.correct(found, docs)
    name, (deals, deal) = found['forwarder_name']['value'], pachka.payees(docs, company) if company else ([], None)
    fits = deal and pamyat.core(name) in (deal['who'], *(x.split(' ', 1)[1] for x in deal['signs'] if x.startswith('имя ')))
    doubt = 'с каким экспедитором эта перевозка, прямо не сказано' if note or deals and not deal else f'по документам подходит договор {deal["title"]}' if deal and not fits else ''
    for k in PAYEE if doubt else ():
        if found[k]['value'] and found[k]['status'] in ('ok', vyvod.THOUGHT):
            found[k].update(status='check', note='. '.join(filter(None, (doubt, found[k]['note']))))
    old = base and base[0].get('forwarder_name', '')
    notes = [x for x in (note, name and old and pamyat.core(old) != pamyat.core(name) and f'Похожая перевозка раньше шла с другим экспедитором: {old}, {pamyat.title(base[0])}.') if x]
    return {'fields': found, 'containers': numbers, 'notes': notes, 'remarks': remarks(found, {k: f['value'] for k, f in found.items()}, numbers, docs, company, notes),
            'base': f'{pamyat.title(base[0])} ({base[1]})' if base else ''}


def remarks(found, values, numbers, docs, company='', notes=()):
    """Что проверить в поручении. notes: сомнения в экспедиторе, они уходят, когда человек вписал другого. О других ставках программа не напоминает, если сама выбрала действующую и человек её не менял."""
    deals = pachka.payees(docs, company)[0] if company else []
    same = lambda k: found and check.squash(found[k]['value']) == check.squash(values.get(k) or '')
    chosen = found and found['rate']['status'] in ('ok', vyvod.THOUGHT) and found['rate']['value'] == values.get('rate')
    return [*(notes if same('forwarder_name') else ()), *([f'В документах договоры с разными экспедиторами: {", ".join(deals)}. Проверьте, по какому из них эта перевозка.'] if deals else []),
            *([] if chosen else check.other_rates(values.get('rate'), docs)), *check.remarks(values, numbers)]


def fill(engine, model, docs, company, progress, cancelled, past=(), memory=None, log=None, samples=(), library=None, batch=(), note=''):
    """Готовое поручение. past: поля прошлых поручений, memory: ещё и исправления человека, samples: поручения, которые прислали за образец,
    library: сохранённые договоры по названию экспедитора, batch: поля поручений, которые уже готовы в этой же пачке, note: почему в экспедиторе можно сомневаться. log: сюда складываются ответы ИИ для экзамена."""
    log = {} if log is None else log
    docs, past = ours(docs), memory.past() if memory else past
    log['answer'] = answer = engine.extract(model, docs, company, progress, cancelled) if docs else {}
    found, numbers, base = first(answer, docs, past, memory, samples, library, company)
    if docs:
        doubts(found, joined(docs))
    if asked := docs and questions(found, joined(docs)):
        listed = '\n'.join(f'- {k}: {NAMES[k]}. ' + (f'Сейчас «{found[k]["value"]}», сомнение: {why}. ' if why else '') + TIPS[k][1] for k, why in asked.items())
        part = {'type': 'object', 'additionalProperties': False, 'required': ['osnovanie', 'znachenie'], 'properties': {'osnovanie': {'type': 'string'}, 'znachenie': {'type': 'string'}}}
        now = json.dumps({k: found[k]['value'] for k in FIELDS if k not in OWN}, ensure_ascii=False)
        log['asked'], log['second'] = asked, engine.extract(model, docs, company, lambda stage, share: progress('ИИ додумывает недостающее', share), cancelled,
                                                            {k: part for k in asked}, [now, ASK.format(fields=listed)])
        merge(found, log['second'], docs)
    return last(found, numbers, base, docs, past, memory, batch, company, note)


def rules(answer, docs, company='', past=(), second=None):
    """То же по сохранённым ответам ИИ, без самого ИИ."""
    docs = ours(docs)
    found, numbers, base = first(answer, docs, past, company=company)
    if docs:
        doubts(found, joined(docs))
    if second:
        asked = questions(found, joined(docs))
        merge(found, {k: x for k, x in second.items() if k in asked}, docs)
    return last(found, numbers, base, docs, past)
