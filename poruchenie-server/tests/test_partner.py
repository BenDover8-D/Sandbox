"""Обратный случай: заказчик партнёр, экспедитор мы. XML готовится от имени партнёра."""
import json
import time

import pytest

from test_app import server  # noqa: F401
from test_epe import read
import partner

US = 'ООО «Наша Логистика Тест»'
US_FULL = 'ООО «Наша Логистика Тест», ИНН 9900001010, КПП 990001011, адрес: 000001, г. Москва, ул. Примерная, д. 10'
THEM = 'АО «Кирпичный Завод Тест»'
THEM_FULL = 'АО «Кирпичный Завод Тест», ИНН 9900083831, КПП 990001033, адрес: 614000, г. Пермь, ул. Заводская-Тестовая, 5'
DEAL = f'Договор транспортной экспедиции № КЗ-15 от 12.01.2028\n{THEM_FULL}, именуемое в дальнейшем «Клиент», и {US_FULL}, именуемое в дальнейшем «Экспедитор», заключили настоящий договор.\n' \
       'Ставка Чусовская – Озинки – Алматы-1, контейнер 20 футов: 118 000 рублей. В ставку включены железнодорожный тариф, контейнер и платформа.'
ASK = 'ЗАЯВКА № 4 от 01.03.2028 к договору № КЗ-15 от 12.01.2028\nГрузоотправитель: ' + THEM + ', ИНН 9900083831\nАдрес отправителя: 614000, г. Пермь, ул. Заводская-Тестовая, 5\nГрузополучатель: ТОО «Дом Тест», БИН 990240000018\n' \
      'Адрес получателя: г. Алматы, ул. Садовая-Тестовая, 7\nГруз: кирпич керамический, ТН ВЭД 6904100000, страна происхождения Россия\nКонтейнеры: 2 х 20DC\nКоличество мест: 50\nВес нетто, кг: 40 000\nВес брутто, кг: 42 000\n' \
      'Маршрут: Чусовская – Озинки – Алматы-1\nДата готовности: 14.03.2028'
AI = {'client': US_FULL, 'forwarder_name': THEM, 'forwarder_details': THEM_FULL, 'forwarder_inn': '9900083831', 'contract': 'Договор транспортной экспедиции № КЗ-15 от 12.01.2028', 'sender_name': THEM, 'sender_inn': '9900083831',
      'sender_country': 'Россия', 'sender_address': '614000, г. Пермь, ул. Заводская-Тестовая, 5', 'receiver_name': 'ТОО «Дом Тест», БИН 990240000018', 'receiver_country': 'Казахстан', 'receiver_address': 'г. Алматы, ул. Садовая-Тестовая, 7',
      'route': 'Чусовская - Озинки - Алматы-1', 'ready_from': '14.03.2028', 'ready_to': '14.03.2028', 'cargo': 'кирпич керамический', 'tnved': '6904100000', 'origin': 'Россия', 'empty': 'Нет', 'places': '50', 'net_kg': '40000',
      'gross_kg': '42000', 'containers': '2', 'rate': '118000', 'service': 'Ставка Чусовская – Озинки – Алматы-1, контейнер 20 футов: 118 000 рублей. В ставку включены железнодорожный тариф, контейнер и платформа.'}


def test_client_from_contract_or_request():
    assert partner.client([('Договор.docx', DEAL), ('Заявка.docx', ASK)], US) == THEM
    assert partner.client([('Заявка.docx', 'Заявка № 1 от 01.03.2028\nЗаказчик: ООО «Волна Тест», ИНН 9900001028\nЭкспедитор: ' + US)], US) == 'ООО «Волна Тест»'
    for docs in ([('Заявка.docx', 'Груз: кирпич')], [('Заявка.docx', 'Заказчик: ' + US)]):
        with pytest.raises(partner.Unknown):
            partner.client(docs, US)


def ready(app, monkeypatch, name=''):
    app.company, app.partner, asked = US, name, []
    monkeypatch.setattr(app.engine, 'model', lambda: {'title': 'проба', 'path': 'x'})
    monkeypatch.setattr(app.engine, 'extract', lambda model, docs, company, *a, **k: asked.append(company) or (dict(AI) if len(asked) == 1 else {}))
    app.docs = [{'no': i, 'name': n, 'folder': '', 'text': t, 'scan': False, 'past': None} for i, (n, t) in enumerate((('Договор.docx', DEAL), ('Заявка.docx', ASK)))]
    app.fill()
    for _ in range(200):
        if not app.job:
            break
        time.sleep(.05)
    assert not app.error, app.error
    return app.order(), asked


def test_partner_xml(server, monkeypatch):  # noqa: F811
    app, call = server
    app.memory.add('наше', {'client': US_FULL, 'forwarder_name': 'АО «Магистраль-Тест»', 'contract': 'Договор № МТ-204 от 18.05.2026', 'sender_name': THEM, 'receiver_name': 'ТОО «Дом Тест»', 'cargo': 'кирпич керамический', 'number': '70',
                            'route': 'Чусовская - Озинки - Алматы-1', 'registry_number': 'GL-1', 'rate': '90000'})
    o, asked = ready(app, monkeypatch)
    f = {k: x['value'] for k, x in o['result']['fields'].items()}
    assert asked[0] == o['result']['partner'] == THEM  # ИИ перепутал стороны, программа поставила их по договору
    assert 'Кирпичный Завод' in f['client'] and '9900083831' in f['client'] and 'Наша Логистика' in f['forwarder_details'] and f['forwarder_inn'] == '9900001010'
    assert 'КЗ-15' in f['contract'] and f['rate'] == '118000' and f['registry_number'] != 'GL-1' and f['number'] != '71'
    body = {'order': o['id'], 'values': {**f, 'number': '12', 'date': '02.03.2028'}, 'containers': [], 'remarks': [], 'signer': '', 'transport': '4'}
    r = json.loads(call('POST', '/api/xml', body)[1])
    assert r['xml'] and 'ПодпИнфКлнт' not in r['xml'] and any(x.startswith('Кто подписывает') for x in r['notes'])  # подписанта партнёра в документах нет: его впишет сам партнёр
    r = json.loads(call('POST', '/api/xml', {**body, 'signer': 'Иванов'})[1])
    assert not r['xml'] and any('Кто подписывает' in x for x in r['stop'])
    r = json.loads(call('POST', '/api/xml', {**body, 'signer': 'Иванов Иван Иванович'})[1])
    tree = read({**r, 'xml': r['xml'].encode()} if r['xml'] else r)
    tree = tree[0] if isinstance(tree, tuple) else tree
    assert tree.find('.//СвКлнт//СвЮЛУч').get('ИННЮЛ') == '9900083831' and tree.find('.//СвЭксп//СвЮЛУч').get('ИННЮЛ') == '9900001010'
    assert app.signer == ''  # нашего подписанта не меняет
    assert call('POST', '/api/draft', {**body, 'signer': 'Иванов Иван Иванович'})[0] == 409
    wrong = json.loads(call('POST', '/api/xml', {**body, 'signer': 'Иванов Иван Иванович', 'values': {**body['values'], 'client': US_FULL}})[1])
    assert not wrong['xml'] and 'партнёр' in wrong['stop'][0]
    ours, theirs = partner.View(app.memory, US), partner.View(app.memory, US, THEM)
    assert [p['number'] for p in ours.past()] == ['70'] and [p['number'] for p in theirs.past()] == ['12']


def test_missing_requisites_are_named(server, monkeypatch):  # noqa: F811
    app, call = server
    o, _ = ready(app, monkeypatch, THEM)
    f = {k: x['value'] for k, x in o['result']['fields'].items()}
    r = json.loads(call('POST', '/api/xml', {'order': o['id'], 'values': {**f, 'client': THEM, 'number': '1'}, 'containers': [], 'remarks': [], 'signer': 'Иванов Иван Иванович', 'transport': '4'})[1])
    assert not r['xml'] and r['stop'] == ['Клиент: ИНН']


def test_switch(server):  # noqa: F811
    app, call = server
    call('POST', '/api/partner', {'who': 'партнёр', 'name': ' ООО  «Волна» '})
    assert app.partner == 'ООО «Волна»' and app.state()['partner'] == 'ООО «Волна»'
    call('POST', '/api/partner', {'who': 'мы', 'name': 'x'})
    assert app.partner is False
    call('POST', '/api/partner', {'who': '', 'name': 'x'})
    assert app.partner is None


# ---------- готовый XML, в котором нужно поменять стороны

COLUMNS = '''ДОГОВОР ТРАНСПОРТНО-ЭКСПЕДИЦИОННОГО ОБСЛУЖИВАНИЯ
Публичное акционерное общество «Полимер Тест» (ПАО «Полимер Тест») (далее "КОМПАНИЯ"), и Общество с ограниченной ответственностью «Наша Логистика Тест» (далее "КОНТРАГЕНТ") заключили настоящий договор.
КОНТРАГЕНТ обязуется оказать транспортно-экспедиционные услуги.
Окончание действия ДОГОВОРА:
31.12.2026 После этой даты ДОГОВОР продолжает действие только в отношении обязательств, возникших до этой даты.
КОМПАНИЯ
ПАО «ПОЛИМЕР ТЕСТ»
ОГРН/Регистрационный номер 1029900000013
ИНН/VAT номер 9900083831
[Образцов Пётр, руководитель закупок]
[Почтовый адрес: 420000, г. Казань, ул. Почтовая-Тестовая, 80]
[Адрес регистрации - РФ, 625000, г. Тюмень, ул. Полимерная-Тестовая, 6
Адрес электронной почты: info@polimer-test.example
КОНТРАГЕНТ
ООО «Наша Логистика Тест»
ОГРН 1029900000024
ИНН 9900001010
[Адрес регистрации: 000001, г. Москва, ул. Примерная, д. 10]'''
OURS = '<ИдСв><СвЮЛУч НаимОрг="ООО &quot;Наша Логистика Тест&quot;" ИННЮЛ="9900001010" КПП="990001011"/></ИдСв><Адрес><АдрРФ КодРегион="77" НаимРегион="г. Москва" Улица="Примерная" Дом="д 10" ИныеСвед="-"/></Адрес>'
CHINA = '<Адрес><АдрИнф КодСтр="156" НаимСтр="Китай" АдрТекст="Unit 5, Test Road, Shanghai"/></Адрес>'
FILE = f'''<?xml version="1.0" encoding="windows-1251"?><Файл ИдФайл="ON_POREXPKLT_2BM-9900001010-990001011-202001010000000000000_2BM-9900001010-990001011-202001010000000000000_0_20281116_00000000-5555-4666-8777-888888888888" ВерсПрог="Diadoc 1.0" ВерсФорм="5.01">
<Документ КНД="1110486" НаимДок="электронное поручение экспедитору, информация клиента" ДатИнфКлнт="16.11.2028" ВрИнфКлнт="10:00:00"><СодИнфКлнт СодОпер="представление электронного поручения экспедитору" НомДок="Т-5" ДатаДок="16.11.2028" ДокГруз="0">
<СвГруз ПрУведСторон="0" ДатОтгрС="20.11.2028" ДатОтгрПо="20.11.2028" ПрзПрвз="1" НомПартГруз="1" КолМестПарт="3" МаршСлГруз="Безымянка-Озинки 9эксп. - Достык(эксп) - Синьчжу (000002)">
<СвГП><ИдСв><СвИнНеУч ИдСтат="ИО" КодСтр="156" НаимСтран="Китай" Наим="Demo Polymer Trading Co., Ltd" ИныеСвед="-"/></ИдСв>{CHINA}</СвГП>
<СвГО><ИдСв><СвЮЛУч НаимОрг="ООО &quot;Завод Тест&quot;" ИННЮЛ="9900082820" КПП="990001033"/></ИдСв><Адрес><АдрГАР ИдНом="00000000-1111-4222-8333-444444444444" Индекс="000003"><Регион>77</Регион><НаимРегион>г. Москва</НаимРегион><МуниципРайон ВидКод="3" Наим="округ Тестовый"/><ЭлУлДорСети Тип="ул." Наим="Тестовая"/><Здание Тип="д" Номер="7"/></АдрГАР></Адрес></СвГО>
<СвТС ВидТС="4"/><УказКлнт УкНормПрвз="нет" Отмет="нет" СрокДостГр="32"/><ВесГрузПарт ВесНетто="11700" ВесБрутто="11700" КолПалл="0" ВесТар="0"/>
<ОпГруз НаимГруз="Соль пищевая 25010091" КолМестГр="3" ПрзОпаснГруз="0" ПрзИзъятВещ="0" УказОбъем="0" УчГосСист="0" НалУпак="0" НалКодТовНом="0" ЗапрПерегруз="1"><Марк>Отсутствует</Марк><СвСтрПроисх КодСтр="643" НаимСтран="Россия"/><ВесГруз ВесНетто="11700" ВесБрутто="11700"/></ОпГруз>
{''.join(f'<СвКонтейн НомКонтейн="{i}" ПредКонтейн="2" ИспКонтейн="2" СумВесГруз="21500" ВесТара="3900"/>' for i in (1, 2, 3))}
<АдрГруз><АдрПриемГруз><Адрес><АдрИнф КодСтр="643" НаимСтр="Россия" АдрТекст="Безымянка (000001)"/></Адрес></АдрПриемГруз></АдрГруз><СвУсл НаимУсл="Транспортно-экспедиционные услуги." ХарактУсл="17-05" КолУсл="3"/>
<АдрПунктНазн><АдрВыдГруз>{CHINA}</АдрВыдГруз></АдрПунктНазн></СвГруз><СвКлнт>{OURS}</СвКлнт><СвЭксп>{OURS}</СвЭксп>
<ДогТрЭксп РеквНаимДок="Договор обслуживания" РеквНомерДок="№ПЛ.77" РеквДатаДок="05.02.2027"/></СодИнфКлнт></Документ></Файл>'''.encode('cp1251')


def swap(app, call, **more):
    o = app.order()
    f = {k: x['value'] for k, x in o['result']['fields'].items()}
    return o, json.loads(call('POST', '/api/xml', {'order': o['id'], 'values': {**f, **more}, 'containers': o['result']['containers'], 'remarks': [], 'signer': 'Иванов Иван Иванович', 'transport': '4'})[1])


def test_finished_file_becomes_partners(server):  # noqa: F811
    from lxml import etree
    app, call = server
    app.company = US  # кто заказчик, человек не выбирал: обе стороны в файле мы, значит, заказчик партнёр
    app.add('Поручение.xml', FILE)
    app.fill()  # модели нет и не нужно: всё уже есть в файле
    o = app.order()
    assert o['result']['fields']['client']['value'] == '' and 'ПЛ.77' in o['result']['fields']['client']['note']  # договора нет, о заказчике не гадаем
    assert 'Кто заказчик по договору № ПЛ.77' in app.state()['asks'][0]['text']
    app.docs.append({'no': 9, 'name': 'Договор.docx', 'folder': '', 'text': COLUMNS, 'scan': False, 'past': None})
    app.fill()
    o, r = swap(app, call)
    assert o['result']['partner'] == 'ПАО «Полимер Тест»' and not r['stop'], r['stop']
    said = ' '.join(o['result']['remarks'])
    assert 'Синьчжу' in said and 'порядковые от 1 до 3' in said
    assert [q['id'] for q in app.state()['asks']] == ['вес', 'маршрут', 'срок', 'идентификатор']
    old, new = etree.fromstring(FILE).find('Документ/СодИнфКлнт'), read({**r, 'xml': r['xml'].encode()}).find('Документ/СодИнфКлнт')
    who, us = new.find('СвКлнт/ИдСв/СвЮЛУч'), new.find('СвЭксп/ИдСв/СвЮЛУч')
    assert dict(who.attrib) == {'НаимОрг': 'ПАО «Полимер Тест»', 'ИННЮЛ': '9900083831', 'ОГРН': '1029900000013'} and us.get('ИННЮЛ') == '9900001010'
    assert dict(new.find('СвКлнт/Адрес/АдрРФ').attrib) == {'Индекс': '625000', 'КодРегион': '72', 'НаимРегион': 'Тюменская область', 'Город': 'г. Тюмень', 'Улица': 'ул. Полимерная-Тестовая', 'Дом': '6', 'ИныеСвед': '-'}
    flat = lambda x: [(y.tag, sorted(y.attrib.items()), (y.text or '').strip()) for y in x.iter()]
    for path in ('СвГруз', 'СвЭксп', 'ДогТрЭксп'):  # всё остальное осталось дословно
        assert flat(old.find(path)) == flat(new.find(path)), path
    assert r['name'].startswith('ON_POREXPKLT_2BM-9900001010-990001011-202001010000000000000_2BM-9900083831_0_') and any('ПАО «Полимер Тест»' in x for x in r['notes'])
    assert not app.memory.fixes  # правка готового файла не ошибка ИИ


def test_finished_file_edits_and_memory(server):  # noqa: F811
    app, call = server
    app.company, app.partner = US, False
    app.add('Поручение.xml', FILE)
    app.fill()
    assert any('одна и та же компания' in x for x in app.order()['result']['remarks'])
    _, r = swap(app, call, gross_kg='64500', net_kg='64500', tare_kg='3800')  # правим вес, остальное не трогаем
    load = read({**r, 'xml': r['xml'].encode()}).find('.//СвГруз')
    assert load.find('ВесГрузПарт').get('ВесБрутто') == '64500' and {x.get('СумВесГруз') + ' ' + x.get('ВесТара') for x in load.findall('СвКонтейн')} == {'21500 3800'} and load.find('СвГО/Адрес/АдрГАР') is not None
    assert not partner.View(app.memory, US).past()  # поручение, где экспедитор мы, не образец для наших
    app.memory.add('старое', {'number': '5', 'date': '01.09.2028', 'client': 'ПАО «Полимер Тест», ИНН 9900083831, адрес: г. Тюмень', 'forwarder_details': US_FULL, 'forwarder_inn': '9900001010', 'contract': 'Договор № ПЛ.77 от 05.02.2027'})
    app.partner = ''
    app.fill()  # заказчик известен по прошлому поручению с тем же договором
    assert app.order()['result']['fields']['client']['value'].startswith('ПАО «Полимер Тест», ИНН 9900083831')


def test_sides_are_exchanged(server):  # noqa: F811
    app, call = server
    app.company, app.partner = US, ''
    theirs = OURS.replace('ООО &quot;Наша Логистика Тест&quot;', 'АО &quot;Кирпичный Завод Тест&quot;').replace('9900001010', '9900083831')
    app.add('Поручение.xml', FILE.decode('cp1251').replace(f'<СвЭксп>{OURS}', f'<СвЭксп>{theirs}').encode('cp1251'))
    app.fill()
    _, r = swap(app, call)
    tree = read({**r, 'xml': r['xml'].encode()})
    assert tree.find('.//СвКлнт//СвЮЛУч').get('ИННЮЛ') == '9900083831' and tree.find('.//СвЭксп//СвЮЛУч').get('ИННЮЛ') == '9900001010'


def test_questions_one_by_one_and_remembered(server):  # noqa: F811
    app, call = server
    app.company = US

    def start():
        app.reset()
        app.add('Поручение.xml', FILE)
        app.docs.append({'no': 9, 'name': 'Договор.docx', 'folder': '', 'text': COLUMNS, 'scan': False, 'past': None})
        app.fill()
        return app.order()['id']
    id = start()
    say = lambda q, reply: call('POST', '/api/answer', {'order': id, 'question': q, 'reply': reply})
    left = lambda: [q['id'] for q in app.state()['asks']]
    now = lambda k: app.state()['edit']['values'][k]
    assert app.state()['asks'][0]['options'] == ['64 500 кг', '11 700 кг'] and '3 по 3 900 кг' in app.state()['asks'][0]['text']
    say('вес', 0)
    assert left() == ['маршрут', 'срок', 'идентификатор'] and now('gross_kg') == now('net_kg') == '64500'
    say('маршрут', 0)
    assert now('route') == 'Безымянка-Озинки (эксп.) - Достык (эксп.) - Синьчжу (000002)'
    say('срок', 0)
    status, body = say('идентификатор', '2BM-1234567890-1')
    assert status == 422 and '2BM-9900083831' in json.loads(body)['error'] and left() == ['идентификатор']
    assert say('идентификатор', '2BM-9900083831-990001033-202001010000000000001')[0] == 200 and not left()
    v = app.state()['edit']['values']
    r = json.loads(call('POST', '/api/xml', {'order': id, 'values': v, 'containers': [], 'remarks': [], 'signer': '', 'transport': '4'})[1])
    assert '_2BM-9900083831-990001033-202001010000000000001_0_' in r['name'] and not any('временный' in x for x in r['notes'])
    assert 'ВесБрутто="64500"' in r['xml'] and 'ВесБрутто="11700"' not in r['xml']
    id = start()
    assert left() == ['вес', 'маршрут']  # о продлении и об идентификаторе больше не спрашивает
    assert type(app.memory)().facts == app.memory.facts and app.memory.facts['prolonged']


def test_missing_customer_is_asked(server):  # noqa: F811
    app, call = server
    app.company = US
    app.add('Поручение.xml', FILE.replace('ДатОтгрПо="20.11.2028" '.encode('cp1251'), b''))
    app.fill()
    say = lambda q, reply: call('POST', '/api/answer', {'order': '', 'question': q, 'reply': reply})
    assert say('поле client', 'ПАО «Полимер Тест»')[0] == 422
    assert say('поле client', 'ПАО «Полимер Тест», ИНН 9900083831')[0] == 200
    asks = {q['id']: q for q in app.state()['asks']}
    assert 'поле client' not in asks and 'груз готов к отгрузке по' in asks['поле ready_to']['text'] and asks['поле ready_to']['hint'] == 'ДД.ММ.ГГГГ'


def test_customer_is_seen_from_the_contract():
    assert partner.sells([('Договор.docx', DEAL), ('Заявка.docx', ASK)], US)
    assert not partner.sells([('Договор.docx', DEAL.replace('«Клиент»', '«X»').replace('«Экспедитор»', '«Клиент»').replace('«X»', '«Экспедитор»'))], US) and not partner.sells([('Заявка.docx', ASK)], US)


def test_requisites_never_come_from_the_other_side():
    table = f'Договор № 5 от 01.02.2027\n | Клиент | Экспедитор\nНаименование | АО «Кирпичный Завод Тест» | ООО «Наша Логистика Тест»\nИНН / КПП | 9900083831 / 990001033 | 9900001010 / 990001011\nАдрес | 614000, г. Пермь, ул. Заводская-Тестовая, 5 | 000001, г. Москва'
    assert partner.requisites([('д', table)], 'Кирпичный Завод Тест') == THEM_FULL
    plain = 'АО «Кирпичный Завод Тест» (Клиент) и ООО «Наша Логистика Тест», ИНН 9900001010, адрес: г. Москва'
    assert partner.requisites([('д', plain)], 'Кирпичный Завод Тест') == ''  # чужой ИНН хуже пустого поля
    wrapped = 'АО «Кирпичный Завод Тест», ИНН 9900083831, КПП 990001033, адрес: 614000, г.\nПермь, ул. Заводская-Тестовая, 5, именуемое в дальнейшем «Клиент», и ООО «Наша Логистика Тест»'
    assert partner.requisites([('д', wrapped)], 'Кирпичный Завод Тест') == THEM_FULL


def test_swap_button_on_a_ready_order(server, monkeypatch):  # noqa: F811
    app, call = server
    o, _ = ready(app, monkeypatch)
    now = lambda: {k: app.state()['edit']['values'][k] for k in ('client', 'forwarder_name', 'forwarder_inn')}
    route = o['result']['fields']['route']['value']
    assert o['result']['partner'] == THEM
    call('POST', '/api/swap', {'order': o['id']})
    assert 'Наша Логистика' in now()['client'] and now()['forwarder_name'] == THEM and now()['forwarder_inn'] == '9900083831' and app.order()['result']['partner'] is None
    call('POST', '/api/swap', {'order': o['id']})
    assert '9900083831' in now()['client'] and now()['forwarder_name'] == 'ООО «Наша Логистика Тест»' and now()['forwarder_inn'] == '9900001010' and app.order()['result']['partner'] == THEM
    v = app.state()['edit']['values']
    r = json.loads(call('POST', '/api/xml', {'order': o['id'], 'values': {**v, 'number': '3'}, 'containers': [], 'remarks': [], 'signer': 'Иванов Иван Иванович', 'transport': '4'})[1])
    assert read({**r, 'xml': r['xml'].encode()}).find('.//СвКлнт//СвЮЛУч').get('ИННЮЛ') == '9900083831' and v['route'] == route
    assert not any(f['key'] in ('client', 'forwarder_name', 'forwarder_inn', 'forwarder_details') for f in app.memory.fixes)


def test_swap_when_both_sides_are_us(server):  # noqa: F811
    app, call = server
    app.company, app.partner = US, False
    app.add('Поручение.xml', FILE)
    app.docs.append({'no': 9, 'name': 'Договор.docx', 'folder': '', 'text': COLUMNS, 'scan': False, 'past': None})
    app.fill()
    assert app.order()['result']['partner'] is None
    call('POST', '/api/swap', {'order': ''})
    v = app.state()['edit']['values']
    assert v['client'].startswith('ПАО «Полимер Тест», ИНН 9900083831') and 'Наша Логистика' in v['forwarder_details'] and app.order()['result']['partner'] == 'ПАО «Полимер Тест»'


def test_unknown_tax_number_is_asked_once(server, monkeypatch):  # noqa: F811
    app, call = server
    app.company = US
    import um
    import voprosy
    from test_epe import order
    v = order('b', receiver_country='Россия', receiver_name='ООО «Степной Склад Тест»', receiver_address='г. Ковров, ул. Лесная-Тестовая, 1')
    monkeypatch.setattr(um, 'fill', lambda *a, **k: {'fields': {k: {'value': v.get(k, ''), 'status': 'ok', 'note': '', 'file': '', 'line': ''} for k in um.FIELDS}})
    found = lambda: {k: f['value'] for k, f in app.infer({'title': 'ИИ'}, [], None, None)['fields'].items()}
    ask = lambda: next((q for q in voprosy.ask({'result': {}}, found(), [], app.memory.facts) if q['id'].startswith('инн')), None)
    q = ask()
    assert q['id'] == 'инн receiver_name' and 'Степной Склад Тест' in q['text'] and 'ИНН' in q['text']
    for bad in ('9900103038', '12345', 'не знаю'):
        with pytest.raises(voprosy.Wrong):
            voprosy.answer(q, bad, found())
    change, fact = voprosy.answer(q, 'ИНН 9900103037', found())
    assert change == {'receiver_name': 'ООО «Степной Склад Тест», ИНН 9900103037'}
    app.memory.note(fact)
    assert found()['receiver_name'] == 'ООО «Степной Склад Тест», ИНН 9900103037' and not ask()
    assert type(app.memory)().inn('ООО "Степной Склад Тест"') == '9900103037' and app.memory.inn('ООО «Другой Склад Тест»') == ''
