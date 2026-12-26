"""XML электронного поручения экспедитору для Контура: первый титул, файл ON_POREXPKLT версии 5.01.
Формат: приказ ФНС России от 28.04.2026 № ЕД-1-26/277@, приложение № 1. Таблицы 5.1–5.49 из приказа лежат в epe.txt: по ним файл собирается и проверяется."""
import os
import re
import uuid
from datetime import datetime
from xml.sax.saxutils import escape, quoteattr

import adresa
import gotovyj
from check import COUNTRIES, container_ok, inn_ok, labels, numbers_in, to_date, to_number
from fields import NAMES
from output import fixed

TRANSPORT = {'4': 'Железнодорожный', '1': 'Автомобильный', '5': 'Морской', '3': 'Воздушный', '2': 'Внутренний водный'}
NONE = 'Отсутствует'
# краткие названия по ОКСМ
OKSM = {'643': 'РОССИЯ', '156': 'КИТАЙ', '398': 'КАЗАХСТАН', '112': 'БЕЛАРУСЬ', '860': 'УЗБЕКИСТАН', '417': 'КИРГИЗИЯ', '496': 'МОНГОЛИЯ', '762': 'ТАДЖИКИСТАН',
        '795': 'ТУРКМЕНИСТАН', '031': 'АЗЕРБАЙДЖАН', '004': 'АФГАНИСТАН', '036': 'АВСТРАЛИЯ', '040': 'АВСТРИЯ', '050': 'БАНГЛАДЕШ', '051': 'АРМЕНИЯ', '056': 'БЕЛЬГИЯ',
        '076': 'БРАЗИЛИЯ', '100': 'БОЛГАРИЯ', '124': 'КАНАДА', '158': 'ТАЙВАНЬ (КИТАЙ)', '203': 'ЧЕХИЯ', '208': 'ДАНИЯ', '233': 'ЭСТОНИЯ', '246': 'ФИНЛЯНДИЯ',
        '250': 'ФРАНЦИЯ', '268': 'ГРУЗИЯ', '276': 'ГЕРМАНИЯ', '344': 'ГОНКОНГ', '348': 'ВЕНГРИЯ', '356': 'ИНДИЯ', '360': 'ИНДОНЕЗИЯ', '364': 'ИРАН (ИСЛАМСКАЯ РЕСПУБЛИКА)',
        '380': 'ИТАЛИЯ', '392': 'ЯПОНИЯ', '410': 'КОРЕЯ, РЕСПУБЛИКА', '428': 'ЛАТВИЯ', '440': 'ЛИТВА', '458': 'МАЛАЙЗИЯ', '498': 'МОЛДОВА, РЕСПУБЛИКА', '528': 'НИДЕРЛАНДЫ',
        '586': 'ПАКИСТАН', '616': 'ПОЛЬША', '642': 'РУМЫНИЯ', '688': 'СЕРБИЯ', '702': 'СИНГАПУР', '703': 'СЛОВАКИЯ', '704': 'ВЬЕТНАМ', '724': 'ИСПАНИЯ', '752': 'ШВЕЦИЯ',
        '756': 'ШВЕЙЦАРИЯ', '764': 'ТАИЛАНД', '784': 'ОБЪЕДИНЕННЫЕ АРАБСКИЕ ЭМИРАТЫ', '792': 'ТУРЦИЯ', '840': 'СОЕДИНЕННЫЕ ШТАТЫ',
        '191': 'ХОРВАТИЯ', '300': 'ГРЕЦИЯ', '376': 'ИЗРАИЛЬ', '408': 'КОРЕЯ, НАРОДНО-ДЕМОКРАТИЧЕСКАЯ РЕСПУБЛИКА', '484': 'МЕКСИКА', '578': 'НОРВЕГИЯ', '620': 'ПОРТУГАЛИЯ', '682': 'САУДОВСКАЯ АРАВИЯ',
        '705': 'СЛОВЕНИЯ', '710': 'ЮЖНАЯ АФРИКА', '804': 'УКРАИНА', '818': 'ЕГИПЕТ', '826': 'СОЕДИНЕННОЕ КОРОЛЕВСТВО'}


def _tables():
    """{номер таблицы: {код элемента: (вид, формат, признак, таблица состава, допустимые значения)}}, порядок как в приказе."""
    out, now = {}, None
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'epe.txt'), encoding='utf-8') as f:
        for line in f:
            if line[0] != ' ':
                now = out.setdefault(line.split()[0], {})
                continue
            line, _, values = line.strip().partition(' =')
            code, kind, *rest = line.split()
            form = rest.pop(0) if kind != 'С' else ''
            now[code] = kind, form, rest[0], rest[1] if len(rest) > 1 else '', values.split('|') if values else []
    return out


FORMAT = _tables()
# где из нескольких элементов нужен ровно один
ONE_OF = {'5.19': ('СвИП', 'СвЮЛУч', 'СвИнНеУч', 'СвФЛУч'), '5.26': ('ИННЮЛ', 'ИННФЛ', 'ДаннИно', 'НаимОИВ'), '5.34': ('АдрРФ', 'АдрГАР', 'АдрИнф')}
# (таблица, элемент): когда он нужен и когда разрешён, по столбцу «Дополнительная информация»
_box = lambda x: x.get('ПрзПрвз') in ('1', '2')
NEEDED = {('5.3', 'СопрДок'): lambda x: x.get('ДокГруз') == '1', ('5.3', 'УИД_ПорЭксп'): lambda x: 'ИспрФО' in x, ('5.3', 'ИдИсхФайл'): lambda x: 'ИспрФО' in x,
          ('5.2', 'ОснДовОргСост'): lambda x: 'НаимЭкСубСост' in x, ('5.4', 'СвУведСторон'): lambda x: x.get('ПрУведСторон') == '1', ('5.4', 'СвКонтейн'): _box,
          ('5.5', 'ИноеУвед'): lambda x: x.get('Сторона') == '3', ('5.9', 'Объем'): lambda x: x.get('УказОбъем') == '1', ('5.9', 'КодТовНом'): lambda x: x.get('НалКодТовНом') == '1',
          ('5.9', 'ИнфУпГруз'): lambda x: x.get('НалУпак') == '1', ('5.9', 'СвОпаснГруз'): lambda x: x.get('ПрзОпаснГруз') == '1', ('5.9', 'СвГосСист'): lambda x: x.get('УчГосСист') == '1',
          ('5.12', 'ВесТара'): lambda x: x.get('ПредКонтейн') == '1', ('5.12', 'КолПломб'): lambda x: 'НомПломб' in x, ('5.12', 'НомПломб'): lambda x: 'КолПломб' in x,
          ('5.16', 'НаимЕдИзм'): lambda x: 'ОКЕИ_Усл' in x, ('5.22', 'ИныеСвед'): lambda x: 'ФИО' not in x, ('5.22', 'ФИО'): lambda x: 'ИННФЛ' not in x and 'ИныеСвед' not in x,
          ('5.27', 'Идентиф'): lambda x: 'ИныеСвед' not in x, ('5.27', 'ИныеСвед'): lambda x: 'Идентиф' not in x, ('5.31', 'НаимГосСистИное'): lambda x: x.get('НаимГосСист') == '99',
          ('5.35', 'ИныеСвед'): lambda x: not all(k in x for k in ('Город', 'НаселПункт', 'Улица', 'Дом')), ('5.36', 'МуниципРайон'): lambda x: x.get('Регион') != '99',
          ('5.42', 'СвДоверЭл'): lambda x: x.get('СпосПодтПолном') == '3', ('5.42', 'СвДоверБум'): lambda x: x.get('СпосПодтПолном') == '5',
          ('5.45', 'ИнКонт'): lambda x: 'Тлф' not in x and 'ЭлПочта' not in x}
ONLY = {k: NEEDED[k] for k in (('5.3', 'СопрДок'), ('5.4', 'СвУведСторон'), ('5.4', 'СвКонтейн'), ('5.9', 'КодТовНом'), ('5.9', 'ИнфУпГруз'), ('5.9', 'СвОпаснГруз'),
                               ('5.9', 'СвГосСист'), ('5.31', 'НаимГосСистИное'), ('5.42', 'СвДоверЭл'), ('5.42', 'СвДоверБум'))}
ONLY[('5.6', 'ТипКузов')] = lambda x: x.get('ВидТС') in ('1', '4')
SHAPE = {'ИННЮЛ': r'(?!00)\d{10}', 'ИННФЛ': r'(?!00)\d{12}', 'КПП': r'(?!00)\d{4}[0-9A-Z]{2}\d{3}', 'ОГРН': r'\d{13}', 'ОГРНИП': r'\d{15}', 'КодСтр': r'\d{3}', 'БИК': r'\d{9}',
         'КодТовНом': r'\d{4,10}', 'ВрИнфКлнт': r'\d\d:\d\d:\d\d', 'ВрОтгр': r'\d\d:\d\d-\d\d:\d\d[+-]\d\d:\d\d', 'ВрДостГр': r'\d\d:\d\d-\d\d:\d\d[+-]\d\d:\d\d'}


def errors(data, table='5.1', path=()):
    """Всё, что в готовых данных не сходится с таблицами приказа: [(путь к элементу, значение, что не так)]."""
    rules, out = FORMAT[table], [((*path, k), '', 'нет в формате') for k in data if k not in FORMAT[table]]
    choice = ONE_OF.get(table, ())
    if choice and sum(k in data for k in choice) != 1:
        out.append((path, '', 'нужен один элемент из ' + ', '.join(choice)))
    for code, (kind, form, sign, ref, values) in rules.items():
        got, here = data.get(code), (*path, code)
        if got is None or got == []:
            if code not in choice and NEEDED.get((table, code), lambda x: sign.startswith('О'))(data):
                out.append((here, '', 'обязательно'))
            continue
        if (table, code) in ONLY and not ONLY[table, code](data):
            out.append((here, '', 'здесь лишнее'))
        if isinstance(got, list) and 'М' not in sign and len(got) > 1:
            out.append((here, '', 'допускается только один раз'))
        for x in got if isinstance(got, list) else [got]:
            if kind == 'С':
                out += errors(x, ref, here)
                continue
            m = re.fullmatch(r'([TN])\((=?)(\d+)(?:([-.])(\d*))?\)', form)
            if m[1] == 'N':
                whole, frac = int(m[3]), int(m[5] or 0)
                n = re.fullmatch(r'-?(\d+)(?:\.(\d+))?', x)
                ok = n and len(n[1]) + len(n[2] or '') <= whole and len(n[2] or '') <= frac
            else:
                ok = int(m[3]) <= len(x) <= (int(m[3]) if m[2] else int(m[5])) and x == x.strip()
            shape = r'(0[1-9]|[12]\d|3[01])\.(0[1-9]|1[0-2])\.\d{4}' if code.startswith('Дат') or code == 'РеквДатаДок' else SHAPE.get(code)
            if not ok or values and x not in values or shape and not re.fullmatch(shape, x):
                out.append((here, x, f'формат {form}' + (f', значения {", ".join(values)}' if values else '')))
    return out


# как назвать элемент человеку
PLACE = {'СвКлнт': 'Клиент', 'СвЭксп': NAMES['forwarder_details'], 'СвГО': NAMES['sender_name'], 'СвГП': NAMES['receiver_name'], 'ДогТрЭксп': NAMES['contract'],
         'СвУсл': NAMES['service'], 'ПодпИнфКлнт': 'Кто подписывает'}
WHAT = {'ИННЮЛ': 'ИНН', 'ИННФЛ': 'ИНН', 'НаимОрг': 'название', 'Наим': 'название', 'РеквНомерДок': 'номер', 'РеквНаимДок': 'название', 'НомДок': NAMES['number'],
        'КолМестГр': NAMES['places'], 'КолМестПарт': NAMES['places'], 'ВесНетто': NAMES['net_kg'], 'ВесБрутто': NAMES['gross_kg'], 'ВесТара': NAMES['tare_kg'],
        'КодТовНом': NAMES['tnved'], 'КодГрузГНГ': NAMES['gng'], 'НомКонтейн': 'Количество контейнеров, не больше 999', 'КолУсл': NAMES['containers']}


def human(path, value, why):
    title = ': '.join(x for x in (next((PLACE[k] for k in path if k in PLACE), ''), WHAT.get(path[-1], path[-1])) if x)
    return title + (f' «{value[:60]}» не подходит' if value else f' ({why})')


def text(data):
    """Записывает данные в том порядке, в каком элементы стоят в приказе."""
    def put(name, x, table, pad):
        rules = FORMAT[table]
        attrs = ''.join(f' {k}={quoteattr(x[k])}' for k, r in rules.items() if r[0] == 'А' and k in x)
        inner = []
        for k, r in rules.items():
            if r[0] != 'А' and k in x:
                for v in x[k] if isinstance(x[k], list) else [x[k]]:
                    inner.append(put(k, v, r[3], pad + '  ') if r[0] == 'С' else f'{pad}  <{k}>{escape(v)}</{k}>\n')
        return f'{pad}<{name}{attrs}>\n{"".join(inner)}{pad}</{name}>\n' if inner else f'{pad}<{name}{attrs}/>\n'
    return ('<?xml version="1.0" encoding="UTF-8"?>\n' + put('Файл', data, '5.1', '')).encode()


def clean(s, n=1000):
    return ' '.join(re.sub(r'[\x00-\x1f\x7f\ufffe\uffff\ud800-\udfff]', ' ', str(s or '')).split())[:n].strip()


def country(s):
    """Код и название по ОКСМ. Незнакомую страну можно вписать с кодом: «Кения (404)»."""
    s = clean(s)
    if m := re.search(r'\((\d{3})\)', s):
        return m[1], OKSM.get(m[1]) or s[:m.start()].strip().upper()
    code = COUNTRIES.get(s.lower()) or next((c for c, name in OKSM.items() if len(s) > 3 and s.upper() in (name, re.split(r' \(|,', name)[0])), None)
    return (code, OKSM[code]) if code else None


CODES = r'(?:ИНН|КПП|ОГРН(?:ИП)?|БИН|УНП|ОКПО)'


def split_party(s):
    """«ООО «Ромашка», ИНН …, КПП …, ОГРН …, адрес: …» по частям. Слова «адрес» может и не быть."""
    s, out = labels(clean(s, 5000)), {}
    if m := re.search(r'ИНН\s*/\s*КПП\D{0,4}(\d{12}|\d{10})\s*/\s*(\d{9})', s):
        out.update(inn=m[1], kpp=m[2])
    for k, rx in (('inn', r'ИНН\D{0,4}(\d{12}|\d{10})'), ('kpp', r'КПП\D{0,4}(\d{9})'), ('ogrn', r'ОГРН(?:ИП)?\D{0,4}(\d{15}|\d{13})'), ('other', r'(?:БИН|УНП)\D{0,4}(\d{9,12})')):
        if k not in out and (m := re.search(rx + r'(?!\d)', s)):
            out[k] = m[1]
    first = re.search(rf'[,;(]*\s*\b{CODES}\b', s)
    name, rest = (s[:first.start()], s[first.start():]) if first else (s, '')
    rest = re.sub(rf'{CODES}(?:\s*/\s*{CODES})?\W{{0,4}}\d*(?:\s*/\s*\d+)?', '', rest)
    where = r'(?:(?:юридический|почтовый|фактический|юр\.?)\s+)?адрес\w*(?:\s+места\s+нахождения)?\s*:?\s+'
    if m := re.search(rf'[,;.]?\s*{where}', name, re.I):
        name, rest = name[:m.start()], name[m.end():]
    elif m := re.fullmatch(r'(.*?[»"”])\s*,\s*(\d{6}\b.*|(?:Россия|РФ|г\.).*)', name):  # адрес стоит между названием и ИНН
        name, rest = m[1], m[2]
    rest = re.sub(where, '', rest, flags=re.I).strip(' ,;.()')
    out['address'] = re.sub(r'^(?:Россия|Российская Федерация|РФ)\s*(?:\(643\))?\s*,\s*', '', rest)
    out['name'] = name.strip(' ,;')
    return out


def split_contract(s):
    """«Договор транспортной экспедиции № 5 от 01.02.2026»: название, номер, дата."""
    m = re.fullmatch(r'(.*?)\s*(?:№\s*)+(.+?)\s+от\s+(\d{1,2}[./]\d{1,2}[./]\d{4})(?:\s*г\.?)?', clean(s))
    return (m[1].strip(' ,') or 'Договор транспортной экспедиции', m[2].strip(' ,'), to_date(m[3])) if m and to_date(m[3]) else None


def full_name(s):
    words = re.sub(r'(?i)^(ИП|индивидуальный предприниматель)\s+', '', clean(s)).split()
    return dict(zip(('Фамилия', 'Имя', 'Отчество'), (*words[:2], ' '.join(words[2:])))) if len(words) > 1 and not re.search(r'[\d.]', ''.join(words)) else None


def build(values, numbers, signer='', transport='4', ids=None, version='', now=None, gaps=False, base=None, unsigned=False):
    """Собирает файл. ids: {ИНН: идентификатор в ЭДО}. Возвращает name и xml, stop: чего не хватает (тогда файла нет), notes: что программа подставила сама.
    base: (готовый файл, поля из него, контейнеры из него): всё, что с тех пор не меняли, остаётся в файле как было. unsigned: можно без подписанта, как в черновике Контура.
    gaps: собрать файл с пропусками, для черновика, который допишут в Контуре. Тогда stop это список пропусков."""
    v, stop, notes, now, known = {k: clean(x, 5000) for k, x in values.items()}, [], [], now or datetime.now(), ids or {}

    def need(k):
        if not v.get(k):
            stop.append(NAMES[k])
        return v.get(k, '')

    def day(k, must=True):
        d = to_date(v[k]) if v.get(k) else None
        if not d and (must or v.get(k)):
            stop.append(NAMES[k] + (f' «{v[k]}» не подходит, нужно ДД.ММ.ГГГГ' if v.get(k) else ''))
        return d and d.strftime('%d.%m.%Y')

    def number(k, must=True):
        n = to_number(v[k]) if v.get(k) else None
        if n is None and (must or v.get(k)):
            stop.append(NAMES[k] + (f' «{v[k]}» не подходит, нужно число' if v.get(k) else ''))
        return None if n is None else str(n)

    def land(k):
        c = country(v.get(k))
        if not c:
            stop.append(NAMES[k] + (f': программа не знает кода страны «{v[k]}», впишите его в скобках, например «Кения (404)»' if v.get(k) else ''))
        return c or ('', '')

    def address(where, s):
        return {'АдрИнф': {'КодСтр': where[0], 'НаимСтр': where[1], 'АдрТекст': clean(s)}}

    def party(k, where, addr=''):
        """Сторона поручения: российская организация или предприниматель с ИНН, иностранная компания."""
        p, title = split_party(need(k)), PLACE.get({'client': 'СвКлнт'}.get(k), NAMES[k])
        addr = addr or p['address']
        if not v.get(k) or not where[0]:
            return {}
        if not p['name']:
            stop.append(f'{title}: название')
        if where[0] != '643':
            ident = {'СвИнНеУч': {'ИдСтат': 'ИО', 'КодСтр': where[0], 'НаимСтран': where[1], 'Наим': clean(p['name']), **({'Идентиф': p['other']} if 'other' in p else {'ИныеСвед': 'нет'})}}
        else:
            inn = p.get('inn') or v.get({'forwarder_details': 'forwarder_inn', 'sender_name': 'sender_inn'}.get(k), '')
            if len(inn) not in (10, 12):
                stop.append(f'{title}: ИНН')
            elif not inn_ok(inn):
                notes.append(f'{title}: в ИНН {inn} не сходится контрольная цифра, проверьте его.')
            if len(inn) == 12:
                who = full_name(p['name'])
                if not who:
                    stop.append(f'{title}: фамилия и имя предпринимателя')
                ident = {'СвИП': {'ИННФЛ': inn, 'ОГРНИП': p['ogrn'] if len(p.get('ogrn', '')) == 15 else '', 'ФИО': who}}
            else:
                ident = {'СвЮЛУч': {'НаимОрг': clean(p['name']), 'ИННЮЛ': inn, 'КПП': p.get('kpp'), 'ОГРН': p['ogrn'] if len(p.get('ogrn', '')) == 13 else ''}}
        ours = adresa.split(addr) if addr and where[0] == '643' else None
        return {'ИдСв': ident, 'Адрес': {'АдрРФ': ours} if ours else address(where, addr) if addr else None}

    if not v.get('date'):
        v['date'] = f'{now:%d.%m.%Y}'
        notes.append('Даты поручения в документах нет, поставлена сегодняшняя.')
    order_number, order_date = need('number'), day('date')
    russia = ('643', OKSM['643'])
    home = lambda k: next((land for size, land in ((12, ('398', OKSM['398'])), (9, ('112', OKSM['112']))) if 'inn' not in (p := split_party(v.get(k, ''))) and len(p.get('other', '')) == size), russia)
    client, forwarder = party('client', home('client')), party('forwarder_details', home('forwarder_details'))  # «ТОО …, БИН …» это компания из Казахстана
    if foreign := [split_party(v[k])['name'] for k in ('client', 'forwarder_details') if home(k) != russia]:
        notes.append(f'Компания не из России: {", ".join(foreign)}. Проверьте, что она подключена к вашему Контуру, иначе поручение ей не отправить.')
    contract = split_contract(need('contract'))
    if v.get('contract') and not contract:
        stop.append(NAMES['contract'] + ': нужны номер и дата, например «Договор транспортной экспедиции № 5 от 01.02.2026»')
    from_land, to_land = land('sender_country'), land('receiver_country')
    sender, receiver = party('sender_name', from_land, v.get('sender_address')), party('receiver_name', to_land, v.get('receiver_address'))
    ready, delivery = (day('ready_from'), day('ready_to')), (day('delivery_from', False), day('delivery_to', False))
    cargo, origin, empty = need('cargo'), land('origin'), v.get('empty', '').lower().startswith('да')
    places, weight, tare = number('places'), {'ВесНетто': number('net_kg'), 'ВесБрутто': number('gross_kg')}, number('tare_kg', False)
    count = max(int(to_number(v.get('containers') or '0') or 0), len(numbers))
    if count > 999:  # больше не вмещает формат
        stop.append(f'{NAMES["containers"]}: {count} это слишком много, проверьте')
        count = len(numbers)
    if empty:
        if not count:
            stop.append(NAMES['containers'])
        if not cargo.lower().startswith('порожний контейнер'):
            cargo = 'Порожний контейнер. ' + cargo
        if count and not tare:
            stop.append(NAMES['tare_kg'])
        notes.append('Груз это порожние контейнеры, поэтому в файле стоит «контейнер порожний как груз», контейнеры даёт клиент.')
    goods = {'НаимГруз': clean(cargo), 'КолМестГр': places, 'ПрзОпаснГруз': '0', 'ПрзИзъятВещ': '0', 'УказОбъем': '0', 'ЗапрПерегруз': '1', 'УчГосСист': '0', 'НалУпак': '0',
             'НалКодТовНом': '1' if v.get('tnved') else '0', 'КодТовНом': v.get('tnved'), 'КодГрузГНГ': [v['gng']] if v.get('gng') else [], 'Марк': [NONE],
             'КодГрузЕТСНГ': [m[1]] if (m := re.search(r'ЕТСНГ\D{0,5}(\d{5,6})(?!\d)', cargo)) else [], 'СвСтрПроисх': [{'КодСтр': origin[0], 'НаимСтран': origin[1]}], 'ВесГруз': weight,
             'НомКонтейн': [str(i + 1) for i in range(count)]}  # груз лежит во всех контейнерах поручения
    kg, boxes, whole = [to_number(c.get('cargo_kg') or '') for c in numbers], [], to_number(v.get('gross_kg') or '')
    exact = len(numbers) == count and all(kg) and str(sum(kg)) == weight['ВесБрутто']  # иначе неизвестно, нетто это или брутто
    if not exact and not any(kg) and not empty and count and whole and not whole % count:
        kg, exact = [whole // count] * count, True
        notes.append(f'Вес груза в каждом контейнере посчитан поровну: {kg[0]} кг.')
    for i in range(count):
        n = re.sub(r'[\s-]', '', numbers[i]['number']).upper() if i < len(numbers) else ''
        boxes.append({'НомКонтейн': str(i + 1), 'ИспКонтейн': '1' if empty else '2', 'ПредКонтейн': '1' if empty else '2', 'СумВесГруз': str(kg[i]) if exact else '', 'ВесТара': tare,
                      'ИдКонтейнМежд' if re.fullmatch(r'[A-Z]{4}\d{7}', n) else 'ИдКонтейнНест': n})
        if n and not container_ok(n):
            notes.append(f'Номер контейнера {n}: не сходится контрольная цифра, проверьте его.')
    if v.get('destination'):
        target = {'АдрВыдГруз': {'Адрес': address(to_land, v['destination'])}}
    else:
        target = {'МестоВыд': '1', 'АдрВыдГруз': {'Адрес': address(to_land, need('receiver_address'))}}
        notes.append('Пункт назначения отдельно не указан, поставлен адрес грузополучателя.')
    if not any(delivery):
        notes.append('Даты доставки не указаны, Контур может попросить их вписать.')
    rate, service = to_number(v.get('rate') or ''), v.get('service', '')
    if rate and float(rate) not in numbers_in(service):  # отдельного места для ставки в формате нет, только текст услуги
        if re.search(r'\d\s*(?:тыс\w*\.?\s*)?(?:руб|₽)', service, re.I):
            stop.append(f'{NAMES["service"]}: в тексте другая сумма, а в поле «{NAMES["rate"]}» стоит {v["rate"]}. Исправьте то, что неверно')
        else:
            service = f'Ставка экспедитора {v["rate"]} руб. за контейнер. {service}'.strip()
            notes.append(f'Ставка {v["rate"]} руб. вписана в текст услуги: отдельного поля для неё в электронном поручении нет.')
    if service and not service.lower().startswith('транспортно-экспедиционные услуги'):
        service = 'Транспортно-экспедиционные услуги. ' + service
    if len(service) > 3000:
        stop.append(f'{NAMES["service"]}: текст длиннее 3000 знаков, в формат он не помещается, сократите')
    load = {'ПрУведСторон': '0', 'ДатОтгрС': ready[0], 'ДатОтгрПо': ready[1], 'ДатДостГрС': delivery[0], 'ДатДостГрПо': delivery[1], 'ПрзПрвз': ('2' if empty else '1') if count else '0',
            'НомПартГруз': '1', 'КолМестПарт': places, 'МаршСлГруз': clean(v.get('route')), 'СвГП': receiver, 'СвГО': sender, 'СвТС': [{'ВидТС': transport}],
            'УказКлнт': {'УкНормПрвз': NONE, 'Отмет': NONE, 'СрокДостГр': number('delivery_days', False)}, 'ВесГрузПарт': weight, 'ОпГруз': [goods], 'СвКонтейн': boxes,
            'АдрГруз': {'МестоПрием': '1', 'АдрПриемГруз': {'Адрес': address(from_land, need('sender_address'))}}, 'АдрПунктНазн': target,
            'СвУсл': [{'НаимУсл': service[:2000].strip(), 'ХарактУсл': service[2000:].strip(), **({'ОКЕИ_Усл': '796', 'НаимЕдИзм': 'Штука', 'КолУсл': str(count)} if count else {})}] if service else []}
    who = full_name(signer)
    if not who and unsigned and not clean(signer):
        notes.append('Кто подписывает, не вписано: в черновиках, которые выгружает сам Контур, этого тоже нет. Если при загрузке Контур попросит подписанта, впишите его здесь и скачайте файл ещё раз.')
    elif not who:
        stop.append('Кто подписывает: фамилия, имя и отчество полностью')
    if stop and not gaps:
        return {'name': '', 'xml': None, 'stop': list(dict.fromkeys(stop)), 'notes': []}

    def member(who):
        """Идентификатор участника в ЭДО. Пока он неизвестен, стоит временный: код оператора (Контур), ИНН и КПП."""
        ident = next(iter(who.get('ИдСв', {}).values()), {})
        inn = ident.get('ИННЮЛ') or ident.get('ИННФЛ') or ''
        return re.sub(r'[^\w@.-]', '', known.get(inn) or '') or '-'.join(x for x in ('2BM', inn, ident.get('КПП')) if x)
    name = f'ON_POREXPKLT_{member(forwarder)}_{member(client)}_0_{now:%Y%m%d}_{uuid.uuid4()}'
    data = _full({'ИдФайл': name, 'ВерсПрог': f'Поручение экспедитору {version}'.strip(), 'ВерсФорм': '5.01', 'Документ': {
        'КНД': '1110486', 'НаимДок': 'электронное поручение экспедитору, информация клиента', 'ДатИнфКлнт': f'{now:%d.%m.%Y}', 'ВрИнфКлнт': f'{now:%H:%M:%S}',
        'СодИнфКлнт': {'СодОпер': 'представление электронного поручения экспедитору', 'НомДок': order_number, 'ДатаДок': order_date, 'ДокГруз': '0', 'СвГруз': [load],
                       'СвКлнт': client, 'СвЭксп': forwarder, 'ДогТрЭксп': contract and {'РеквНаимДок': contract[0], 'РеквНомерДок': contract[1], 'РеквДатаДок': contract[2].strftime('%d.%m.%Y')}},
        'ПодпИнфКлнт': {'СпосПодтПолном': '2', 'ФИО': who}}})  # доверенность Контур приложит при подписании
    if base:
        old = gotovyj.tree(base[0])['Документ']['СодИнфКлнт']
        was = build(base[1], base[2], signer, next((x['ВидТС'] for x in old['СвГруз'][0].get('СвТС', []) if x.get('ВидТС') in TRANSPORT), '4'), {}, version, now, gaps=True)
        data['Документ']['СодИнфКлнт'] = _full(gotovyj.keep(old, was['data']['Документ']['СодИнфКлнт'], data['Документ']['СодИнфКлнт']))
        notes = [x for x in notes if x.startswith(('Номер контейнера', 'Кто подписывает')) or 'контрольная цифра' in x] + ['Всё, чего вы не меняли, осталось в файле как было.']
    if not who and unsigned:
        data['Документ'].pop('ПодпИнфКлнт', None)
    bad = [x for x in errors(data) if not (unsigned and not who and 'ПодпИнфКлнт' in x[0])]
    if bad and not gaps:
        return {'name': '', 'xml': None, 'stop': list(dict.fromkeys(human(*x) for x in bad)), 'notes': []}
    for path, value, why in bad:
        if value:  # неподходящее значение в черновик не идёт, его впишут в Контуре
            _drop(data, path, value)
            stop.append(human(path, value, why))
    if not base:
        notes.append('Подставлено по образцу ваших поручений: ' + '; '.join(f'{a.lower()}: {b}' for a, b in fixed(empty)) + f'; транспорт: {TRANSPORT[transport].lower()}.')
    if ids is None:
        notes.append('Идентификаторы участников в ЭДО не вписаны, в имени файла стоят временные.')
    elif base and (lost := [clean(x['ИдСв'].get('СвЮЛУч', {}).get('НаимОрг') or 'предприниматель') for x in (client, forwarder) if x.get('ИдСв') and not any(y in known for y in next(iter(x['ИдСв'].values())).values() if isinstance(y, str))]):
        notes.append(f'Идентификатор в ЭДО неизвестен, в имени файла стоит временный: {", ".join(dict.fromkeys(lost))}.')
    return {'name': name, 'data': data, 'xml': text(_full(data)), 'stop': list(dict.fromkeys(stop)), 'notes': notes}


def _drop(x, path, value):
    for y in x if isinstance(x, list) else [x]:
        if len(path) > 1:
            _drop(y.get(path[0], []), path[1:], value)
        elif isinstance(y.get(path[0]), list):
            y[path[0]] = [z for z in y[path[0]] if z != value]
        elif y.get(path[0]) == value:
            del y[path[0]]


def _full(x):
    """Убирает незаполненное: пустых атрибутов и элементов в файле быть не должно."""
    if isinstance(x, dict):
        return {k: y for k, y in ((k, _full(y)) for k, y in x.items()) if y not in (None, '', {}, [])}
    return [_full(y) for y in x] if isinstance(x, list) else x
