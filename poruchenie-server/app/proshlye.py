"""Читает прошлые поручения из Контура: печатную форму PDF и файл XML. ИИ для этого не нужен, вид у них постоянный."""
import collections
import hashlib
import io
import re
import xml.etree.ElementTree as ET

import pdfplumber

import strany
import uliki
from check import squash
from reader import ReadError

NOT = 'это не поручение экспедитору из Контура. Нужны печатная форма PDF или файл XML.'
UUID = r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}'


def _land(code, name=''):
    return strany.TITLES.get(code) or name.strip().capitalize()


def _clean(address):
    """Адрес без страны и служебных отметок."""
    address = re.sub(rf'идентификатор ГАР:?\s*{UUID},?\s*', '', address, flags=re.I)
    address = re.sub(r'^\W*[А-ЯЁа-яёA-Za-z][^,(]{1,40}\(\d{3}\)\s*,?\s*', '', address)
    return re.sub(r'\s*\(\d\d\)(?=,)|(,\s*(нет|-))+\s*$', '', address).strip(' ,;')


def _party(s):
    """Сторона из печатной формы: (название с реквизитами, адрес, страна, ИНН)"""
    head, _, address = s.partition('адрес:')
    land = re.search(r'([А-ЯЁA-Z][^,(]{1,40}?)\s*\((\d{3})\)', address) or re.search(r'([А-ЯЁA-Z][^,(]{1,40}?)\s*\((\d{3})\)', head)
    head = re.sub(r',?\s*иные сведения:\s*[^,]*', '', re.sub(r',\s*[^,(]{2,40}\(\d{3}\)\W*$', '', head))
    inn = re.search(r'ИНН\W{0,3}(\d{12}|\d{10})', head)
    where = _land(land[2], land[1]) if land else (strany.country(address) or strany.country(head) or ('',))[0]
    return head.strip(' ,'), _clean(address), where, inn[1] if inn else ''


def _name(s):
    return re.split(r',\s*(?:ИНН|КПП|ОГРН|БИН|УНП|ОКПО)\b', s)[0].strip()


def _done(v):
    """Общее для обоих видов: то, что в поручении записано внутри других полей."""
    v['forwarder_name'], cargo = _name(v['forwarder_details']), v['cargo'].lower()
    v['service'] = re.sub(r'^Транспортно-экспедиционные услуги\.\s*', '', v['service'])
    if hit := next((x for x in uliki.rates([('', v['service'])]) if not x['dead']), None):
        v['rate'] = str(hit['sum'])
    if not v.get('gng') and (m := re.search(r'ГНГ\W{0,3}(\d{8})', v['cargo'])):
        v['gng'] = m[1]
    v['empty'] = 'Да' if v.get('empty') == 'Да' or 'порожн' in cargo and 'контейнер' in cargo else 'Нет'
    v = {k: ' '.join(str(x).split()) for k, x in v.items()}
    if not v['number'] or not v['date'] or not v['forwarder_name']:
        raise ReadError(NOT)
    return v


def from_pdf(data):
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            if 'поручение экспедитору' not in (pdf.pages[0].extract_text(x_tolerance=1.5) or '').lower()[:400]:
                raise ReadError(NOT)
            lines, tables, middle = [], [], pdf.pages[0].width / 2
            for page in pdf.pages[:80]:
                rows = []
                for w in sorted(page.extract_words(x_tolerance=1.5), key=lambda w: w['top']):
                    if w['top'] > page.height - 92:  # отметка оператора ЭДО внизу страницы
                        continue
                    if not rows or w['top'] - rows[-1][0]['top'] > 3:
                        rows.append([])
                    rows[-1].append(w)
                lines += [sorted(r, key=lambda w: w['x0']) for r in rows]
                tables += [t.extract(x_tolerance=1.5) for t in page.find_tables()]
    except ReadError:
        raise
    except Exception as e:
        raise ReadError('файл повреждён или закрыт паролем.') from e
    join = lambda words: re.sub(r'(?<=[А-яЁёA-z])- (?=[А-ЯЁA-Z])', '-', ' '.join(w['text'] for w in words))
    text = [join(x) for x in lines]
    at = lambda rx, start=0: next((i for i in range(start, len(text)) if re.match(rx, text[i])), len(text))

    def block(head, end):
        """Текст после подписи до следующей подписи."""
        a = at(head)
        return re.sub(rf'^(?:{head})\s*', '', ' '.join(text[a:at(end, a + 1)]))

    def columns(head, end):
        a = at(head)
        part = [w for x in lines[a + 1:at(end, a + 1)] for w in x]
        return join(w for w in part if w['x0'] < middle), join(w for w in part if w['x0'] >= middle)
    client, forwarder = columns('Клиент Экспедитор$', 'Сведения о грузе')
    sender, receiver = (_party(x) for x in columns('Грузоотправитель Грузополучатель$', 'Готовность груза|Адрес при[её]ма'))
    top = ' '.join(text[1:at('Клиент Экспедитор$')])
    number = re.match(r'(\d\d\.\d\d\.\d{4})\s+(\S.*?)\s+(?=Договор|Контракт|Соглашение)', top)
    contract = re.search(r'((?:Договор|Контракт|Соглашение)[^№]*?)\s*№\s*№?\s*(\S.*?)\s+от\s+(\d\d\.\d\d\.\d{4})', top)
    title = contract and re.sub(r'^(.{8,}?)\s+\1$', r'\1', contract[1])  # подпись поля и само название часто совпадают
    ready = re.search(r'Готовность груза к отгрузке:\s*(\S+)(?:\s*-\s*(\d\S+))?', ' '.join(text))
    delivery = re.search(r'Доставка груза:\s*(\d\S+)(?:\s*-\s*(\d\S+))?', ' '.join(text))
    total = re.search(r'Грузовых мест партии груза:\s*(\d[\d ]*?)\s+(?=\D).*?нетто:\s*([\d ,.]+?)\s*кг.*?брутто:\s*([\d ,.]+?)\s*кг', ' '.join(text))
    (client, client_address, *_), (forwarder, forwarder_address, _, inn) = _party(client), _party(forwarder)
    v = {'number': number[2] if number else '', 'date': number[1] if number else '', 'client': f'{client}, адрес: {client_address}'.rstrip(' ,:') if client_address else client,
         'forwarder_details': f'{forwarder}, адрес: {forwarder_address}' if forwarder_address else forwarder, 'forwarder_inn': inn,
         'contract': f'{title} № {contract[2]} от {contract[3]}' if contract else '', 'sender_name': sender[0], 'sender_address': sender[1], 'sender_country': sender[2], 'sender_inn': sender[3],
         'receiver_name': receiver[0], 'receiver_address': receiver[1], 'receiver_country': receiver[2], 'route': block('Маршрут следования груза', 'Особые условия|Описание груза'),
         'destination': _clean(block('Адрес пункта назначения', 'Уведомления сторон|Сведения о транспорте')),
         'service': re.sub(r',\s*\d+(\s*Штука.*)?\s*$', '', block('Сведения о транспортно-экспедиционных услугах', 'Дополнительная информация|Регистрационный номер|Экспедитор исполняет|Подписи сторон')),
         'cargo': '', 'gng': '', 'tnved': '', 'origin': ''}
    for a, b, m in (('ready_from', 'ready_to', ready), ('delivery_from', 'delivery_to', delivery)):
        if m:
            v[a], v[b] = m[1], m[2] or m[1]
    if total:
        v.update(places=re.sub(r'\D', '', total[1]), net_kg=str(uliki.amount(total[2])), gross_kg=str(uliki.amount(total[3])))
    rows, tare = {}, collections.Counter()
    for t in tables:
        head = next((r for r in t if any(r)), [])
        column = lambda rx: next((i for i, c in enumerate(head) if re.search(rx, ' '.join((c or '').split()), re.I)), None)
        for r in t[t.index(head) + 1:] if head else ():
            cell = lambda i: ' '.join((r[i] or '').split()) if i is not None else ''
            if re.match('Наименование', head[0] or '') and cell(0) and not v['cargo']:
                v['cargo'], origin = cell(0), re.search(r'([^(]+)\((\d{3})\)', cell(column('происхождени')))
                v['origin'] = _land(origin[2], origin[1]) if origin else ''
                v['tnved'] = cell(column('ТН ВЭД')) if re.fullmatch(r'\d{4,10}', cell(column('ТН ВЭД'))) else ''
            elif (kg := column('Вес тары')) is not None and cell(0).isdigit():
                found = uliki.BOX.search(cell(column('Идентифика')))
                rows[int(cell(0))] = re.sub(r'[\s-]', '', found[0]) if found else ''
                if re.fullmatch(uliki.NUMBER, cell(kg)):
                    tare[str(uliki.amount(cell(kg)))] += 1
    if tare:
        v['tare_kg'] = tare.most_common(1)[0][0]
    pieces = re.search(r',\s*(\d+)\s*Штука', ' '.join(text))
    v['containers'] = str(len(rows) or pieces and pieces[1] or '')
    if m := re.search(r'\bGL-[\w/-]+', ' '.join(text)):
        v['registry_number'] = m[0]
    return _done(v)


def from_xml(data):
    if b'<!DOCTYPE' in data[:4000] or b'<!ENTITY' in data:
        raise ReadError(NOT)
    try:
        order = ET.fromstring(data).find('Документ/СодИнфКлнт')
    except ET.ParseError as e:
        raise ReadError('файл XML повреждён.') from e
    load = order.find('СвГруз') if order is not None else None
    if load is None:
        raise ReadError(NOT)
    get = lambda x, *names: next((x.get(n) for n in names if x is not None and x.get(n)), '')

    def address(x):
        """Адрес в любом из трёх видов: (текст, код страны)"""
        if x is None:
            return '', ''
        if (plain := x.find('.//АдрИнф')) is not None:
            return _clean(get(plain, 'АдрТекст')), get(plain, 'КодСтр')
        parts = [y for z in x.iter() for k, y in [*((k, y) for k, y in z.attrib.items() if k not in ('ИдНом', 'КодРегион', 'ВидКод', 'ГЛНМеста', 'Широта', 'Долгота')), ('', z.text or '')]
                 if y.strip(' -') and z.tag != 'Регион']
        return ', '.join(dict.fromkeys(' '.join(y.split()) for y in parts)), '643'

    def party(x):
        """(название с реквизитами, адрес, страна, ИНН)"""
        where, code = address(x.find('Адрес') if x is not None else None)
        who = next(iter(x.find('ИдСв')), None) if x is not None and x.find('ИдСв') is not None else None
        if who is None:
            return '', where, _land(code), ''
        name, inn, person = get(who, 'НаимОрг', 'Наим'), get(who, 'ИННЮЛ', 'ИННФЛ'), who.find('ФИО')
        if not name and person is not None:
            name = 'ИП ' * (who.tag == 'СвИП') + ' '.join(person.get(k, '') for k in ('Фамилия', 'Имя', 'Отчество')).strip()
        parts = [name, *(f'{t} {y}' for t, y in (('ИНН', inn), ('КПП', get(who, 'КПП')), ('ОГРН', get(who, 'ОГРН', 'ОГРНИП')), ('БИН', get(who, 'Идентиф'))) if y)]
        code = get(who, 'КодСтр') or ('643' if inn else code)
        return ', '.join(parts), where, _land(code, get(who, 'НаимСтран')), inn
    client, forwarder, sender, receiver = (party(x) for x in (order.find('СвКлнт'), order.find('СвЭксп'), load.find('СвГО'), load.find('СвГП')))
    goods, contract, weight = load.find('ОпГруз'), order.find('ДогТрЭксп'), load.find('ВесГрузПарт')
    boxes, services = load.findall('СвКонтейн'), load.findall('СвУсл')
    full = lambda x: f'{x[0]}, адрес: {x[1]}' if x[1] else x[0]
    tare = collections.Counter(get(x, 'ВесТара') for x in boxes if get(x, 'ВесТара')).most_common(1)
    v = {'number': get(order, 'НомДок'), 'date': get(order, 'ДатаДок'), 'client': full(client), 'forwarder_details': full(forwarder), 'forwarder_inn': forwarder[3],
         'contract': f'{get(contract, "РеквНаимДок")} № {get(contract, "РеквНомерДок")} от {get(contract, "РеквДатаДок")}' if contract is not None else '',
         'sender_name': sender[0], 'sender_address': sender[1], 'sender_country': sender[2], 'sender_inn': sender[3], 'receiver_name': receiver[0], 'receiver_address': receiver[1],
         'receiver_country': receiver[2], 'route': get(load, 'МаршСлГруз'), 'destination': address(load.find('АдрПунктНазн'))[0], 'ready_from': get(load, 'ДатОтгрС'), 'ready_to': get(load, 'ДатОтгрПо'),
         'delivery_from': get(load, 'ДатДостГрС'), 'delivery_to': get(load, 'ДатДостГрПо'), 'delivery_days': get(load.find('УказКлнт'), 'СрокДостГр'), 'cargo': get(goods, 'НаимГруз'), 'tnved': get(goods, 'КодТовНом'),
         'gng': (goods.findtext('КодГрузГНГ') or '') if goods is not None else '', 'origin': '', 'places': get(load, 'КолМестПарт') or get(goods, 'КолМестГр'),
         'empty': 'Да' if get(load, 'ПрзПрвз') == '2' else '', 'containers': str(len(boxes) or '') or get(services[0] if services else None, 'КолУсл'), 'tare_kg': tare[0][0] if tare else '',
         'service': ' '.join(get(x, k) for x in services for k in ('НаимУсл', 'ХарактУсл') if get(x, k))}
    if goods is not None and (x := goods.find('СвСтрПроисх')) is not None:
        v['origin'] = _land(get(x, 'КодСтр'), get(x, 'НаимСтран'))
    weight = weight if weight is not None else goods.find('ВесГруз') if goods is not None else None
    v['net_kg'], v['gross_kg'] = get(weight, 'ВесНетто'), get(weight, 'ВесБрутто')
    return _done(v)


def read(data):
    """(номер для памяти, поля поручения)"""
    if data[:1024].lstrip(b'\xef\xbb\xbf \r\n').startswith(b'<'):
        v = from_xml(data)
    elif b'%PDF' in data[:1024]:
        v = from_pdf(data)
    else:
        raise ReadError(NOT)
    return hashlib.sha256('|'.join(squash(v.get(k, '')) for k in ('number', 'date', 'forwarder_inn', 'forwarder_name')).encode()).hexdigest()[:16], v


def sample(name, data):
    """То же, если среди документов прислали готовое поручение из Контура: его берут за основу, а не читают как заявку. Иначе None."""
    if name.lower().endswith('.xml'):
        return read(data)
    try:
        return read(data) if b'%PDF' in data[:1024] else None
    except ReadError:
        return None
