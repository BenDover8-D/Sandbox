"""Как программа выводит недостающее: правила, память о прошлых поручениях, второй вопрос к ИИ."""
import json
import os
import stat
import urllib.parse
from datetime import date

import pytest

from test_app import ROOT, load, server  # noqa: F401
import check
import epe
import fields
import pamyat
import proshlye
import reader
import strany
import um
import vyvod

PAST = os.path.join(ROOT, 'primer', 'proshlye')
raw = lambda name: open(os.path.join(PAST, name), 'rb').read()
CONTRACT = ('Договор транспортной экспедиции № МТ-204 от 18.05.2026\nООО «Наша Логистика Тест», ИНН 9900001010, КПП 990001011, адрес: 000001, г. Москва, ул. Примерная, д. 10, именуемое «Клиент», '
            'и АО «Магистраль-Тест», ИНН 9900002021, КПП 990001022, адрес: 000002, г. Санкт-Петербург, пр. Учебный, д. 7, именуемое «Экспедитор», заключили договор.\n'
            '2. Экспедитор включён в реестр уведомлений, номер записи GL-0001-00001-01/00000001.\n'
            '3. Ставка Экспедитора за контейнер 40 футов по маршруту Новодвинск - Достык - Сиань составляет 69 000 рублей, НДС 0%. В ставку включены платформа и тариф.')


def rules(answer, *docs, **more):
    return um.rules(answer, [(f'{i}.txt', t) for i, t in enumerate(docs)], **more)


def got(r, *keys):
    return {k: r['fields'][k]['value'] for k in keys}


def why(r, key):
    return r['fields'][key]['status'], r['fields'][key]['note']


@pytest.mark.parametrize('text,land', [
    ('г. Новодвинск, ул. Фабричная, д. 1', 'Россия'), ('Алматинская область, г. Талгар', 'Казахстан'), ("No. 88 Demo Street, Xi'an", 'Китай'), ('115191, г. Москва, ул. Минская, д. 5', 'Россия'),
    ('ТОО «Степь», БИН 000000000000', 'Казахстан'), ('Внутренняя Монголия, г. Эрэн-Хото', 'Китай'), ('Склад № 5', None), ('поставщик грузит из Минска', 'Беларусь')])
def test_country_by_address(text, land):
    assert (strany.country(text) or (None,))[0] == land


def test_weight_and_places_are_counted():
    r = rules({'containers': '3', 'cargo': 'Картон', 'net_kg': '26000'}, 'Груз: картон, 3 контейнера 40 футов.\nВ каждом контейнере 26 тонн нетто, 26 520 кг брутто, 104 кипы.')
    assert got(r, 'net_kg', 'gross_kg', 'places') == {'net_kg': '78000', 'gross_kg': '79560', 'places': '312'}
    assert why(r, 'net_kg') == ('thought', '26 000 кг в одном контейнере × 3')
    r = rules({'containers': '2', 'empty': 'Да', 'cargo': 'Порожние контейнеры', 'tare_kg': '3800'}, 'Возврат порожних контейнеров, 2 шт. Тара контейнера 3 800 кг.')
    assert got(r, 'net_kg', 'gross_kg', 'places') == {'net_kg': '7600', 'gross_kg': '7600', 'places': '2'}


def test_weight_of_boxes_is_not_weight_of_cargo():
    """Так ошибались и люди: вместо веса груза стоит число контейнеров × тара."""
    r = rules({'containers': '2', 'cargo': 'Каучук', 'net_kg': '7400', 'gross_kg': '7400', 'tare_kg': '3700'}, 'Каучук, 2 контейнера. Тара контейнера 3 700 кг. Вес 7 400 кг.')
    assert why(r, 'net_kg') == ('check', 'похоже на вес самих контейнеров, а нужен вес груза')


@pytest.mark.parametrize('text,ready,delivery', [
    ('Дата: 20.12.2026. Груз готов с 28 декабря по 3 января, доставить до 5 февраля.', ('28.12.2026', '03.01.2027'), ('', '05.02.2027')),
    ('Груз готов к отгрузке 10.01.2027. Срок доставки 18-20 суток.', ('10.01.2027', '10.01.2027'), ('28.01.2027', '30.01.2027'))])
def test_dates_in_words(text, ready, delivery):
    r = rules({}, text)
    assert tuple(got(r, 'ready_from', 'ready_to').values()) == ready and r['fields']['delivery_to']['value'] == delivery[1]


def test_valid_rate_is_chosen():
    more = ('Дополнительное соглашение № 2 от 01.11.2026 к договору № МТ-204 с АО «Магистраль-Тест»\nС 01.11.2026 ставка Экспедитора за контейнер 40 футов по маршруту Новодвинск - Достык - Сиань составляет '
            '71 500 рублей. Прежняя ставка 69 000 рублей не применяется.')
    r = rules({'forwarder_name': 'АО «Магистраль-Тест»', 'rate': '69000', 'containers': '2', 'route': 'Новодвинск - Достык - Сиань'}, CONTRACT, more, 'Заявка: 2 контейнера 40 футов')
    assert got(r, 'rate', 'forwarder_inn', 'registry_number') == {'rate': '71500', 'forwarder_inn': '9900002021', 'registry_number': 'GL-0001-00001-01/00000001'}
    assert 'последнее соглашение' in why(r, 'rate')[1] and '71 500' in r['fields']['service']['value']


def test_nothing_is_invented():
    r = rules({'forwarder_name': 'АО «Магистраль-Тест»', 'forwarder_inn': '7700000000', 'gng': '47032100', 'tnved': '4703210000', 'rate': '50000', 'tare_kg': '3900', 'registry_number': 'GL-1'},
              'Экспедитор АО «Магистраль-Тест». Груз: целлюлоза')
    assert not any(got(r, 'forwarder_inn', 'gng', 'tnved', 'rate', 'tare_kg', 'registry_number').values()) and 'в документах этого нет' in why(r, 'forwarder_inn')[1]


class Ai:
    """Вместо модели: первый и второй ответ."""
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def extract(self, model, docs, company, progress, cancelled, fields=None, more=()):
        self.calls.append((docs, fields, more))
        return self.answers.pop(0)


def test_second_question():
    text = 'Письмо от 11.01.2027\nВезём три сорокафутовых, как обычно под завязку: по 21 т. Вывоз с 5 по 10 марта 2027. Отправитель ООО «Комбинат-Тест», получатель Demo Co., Ltd, г. Сиань.'
    say = lambda z, o: {'znachenie': z, 'osnovanie': o}
    ai = Ai({'sender_name': 'ООО «Комбинат-Тест»', 'receiver_name': 'Demo Co., Ltd', 'containers': '3'},
            {'net_kg': say('3*21000', 'три сорокафутовых по 21 т'), 'gross_kg': say('3*22000', 'обычно тяжелее'), 'forwarder_name': say('АО «Выдумка»', 'обычно работаем с ними'),
             'delivery_from': say('05.03.2027', 'Вывоз с 5 по 10 марта 2027'), 'cargo': say('Картон', 'похоже на картон')})
    r = um.fill(ai, None, [('письмо.txt', text)], 'ООО «Наша»', lambda *a: None, lambda: False)
    (_, _, first), (_, asked, more) = ai.calls
    assert not first and {'net_kg', 'cargo'} <= set(asked) and 'sender_name' not in asked and '3*21000' in more[1] and json.loads(more[0])['containers'] == '3'
    assert r['fields']['net_kg'] == {'value': '63000', 'status': 'thought', 'file': '', 'line': '', 'note': 'три сорокафутовых по 21 т'}
    assert not any(got(r, 'gross_kg', 'delivery_from').values())  # числа 22000 в документах нет, а срок вывоза это не срок доставки
    assert r['fields']['cargo']['status'] == 'check' and 'основания не видно' in r['fields']['cargo']['note']


def old(**more):
    return {**proshlye.read(raw('Поручение 41.pdf'))[1], **more}


def test_past_order_from_pdf():
    v = old()
    assert v['number'] == '41' and v['contract'] == 'Договор транспортной экспедиции № МТ-204 от 18.05.2026' and v['route'] == 'Новодвинск-Тестовая - Достык (эксп.) - Сиань'
    assert (v['net_kg'], v['places'], v['containers'], v['tare_kg'], v['rate'], v['empty'], v['origin']) == ('364000', '1456', '14', '3800', '69000', 'Нет', 'Россия')
    assert v['sender_name'] == 'ООО "Северный Картон Тест", ИНН: 9900003032, КПП: 990001033' and v['receiver_country'] == 'Китай' and v['receiver_address'] == "No. 88 Demo Street, Xi'an, Shaanxi"
    assert v['registry_number'] == 'GL-0001-00001-01/00000001' and v['destination'] == 'г. Сиань, терминал Demo Port, 5' and v['forwarder_name'] == 'АО "Магистраль-Тест"'
    v = proshlye.read(raw('Поручение 17 порожние.pdf'))[1]
    assert (v['empty'], v['rate'], v['containers'], v['tnved'], v['sender_country']) == ('Да', '41300', '6', '', 'Россия')


def test_past_order_from_xml():
    v = old(service='Ставка 69 000 рублей за контейнер, НДС 0%.')
    boxes = check.containers([('a', ' '.join(f'TSTU{n:06}{d}' for n in range(500, 598, 7) for d in range(10) if check.container_ok(f'TSTU{n:06}{d}')))])
    r = epe.build(v, boxes, 'Примеров Пример Примерович')
    id, back = proshlye.read(r['xml'])
    assert id == proshlye.read(raw('Поручение 41.pdf'))[0]  # одно и то же поручение из двух файлов не запомнится дважды
    same = {k: (v[k], back.get(k)) for k in v if check.squash(v[k]) != check.squash(back.get(k, ''))}
    assert set(same) <= {'client', 'forwarder_details', 'sender_name', 'registry_number'}, same
    for bad in (b'<a/>', b'<!DOCTYPE x [<!ENTITY a "b">]><x>&a;</x>', b'<broken', b'%PDF-1.4', b'text'):
        with pytest.raises(reader.ReadError):
            proshlye.read(bad)


def test_similar_transport():
    past = [old(), proshlye.read(raw('Поручение 17 порожние.pdf'))[1]]
    text = 'Письмо от 11.01.2027\nНужно снова отправить целлюлозу в Сиань для Demo Paper Import Co., Ltd, всё как в прошлый раз. 3 контейнера 40 футов, готовность 25 января.'
    r = rules({'receiver_name': 'Demo Paper Import Co., Ltd', 'containers': '3'}, text, past=past)
    assert r['base'].startswith('поручение № 41 от 20.11.2026') and got(r, 'forwarder_inn', 'contract', 'gng', 'rate', 'sender_inn', 'route') == {
        'forwarder_inn': '9900002021', 'contract': 'Договор транспортной экспедиции № МТ-204 от 18.05.2026', 'gng': '47032100', 'rate': '69000', 'sender_inn': '9900003032',
        'route': 'Новодвинск-Тестовая - Достык (эксп.) - Сиань'}
    assert got(r, 'number', 'containers', 'net_kg', 'places', 'ready_from') == {'number': '42', 'containers': '3', 'net_kg': '78000', 'places': '312', 'ready_from': '25.01.2027'}
    assert why(r, 'number') == ('past', 'следующий после последнего этому экспедитору, поручение № 41 от 20.11.2026') and 'Проверьте, что она ещё действует' in why(r, 'rate')[1]
    other = rules({'receiver_name': 'Another Trading Co., Ltd', 'cargo': 'Станки'}, 'Просим отвезти станки в Алматы для Another Trading Co., Ltd', past=past)
    assert not other['base'] and not other['fields']['rate']['value'] and not other['fields']['forwarder_name']['value']


def test_wrong_country_of_past_order_is_corrected():
    r = rules({'containers': '1'}, 'Как в прошлый раз: Demo Paper Import, целлюлоза, 1 контейнер', past=[old(receiver_country='Казахстан')])
    assert r['fields']['receiver_country']['value'] == 'Китай'


def test_saved_contract():
    asked = []
    library = lambda name, number: asked.append((name, number)) or [('АО Магистраль-Тест, МТ-204: договор.docx', CONTRACT)]
    ai = Ai({'forwarder_name': 'АО «Магистраль-Тест»', 'route': 'Новодвинск - Сиань', 'containers': '2'}, {})
    r = um.fill(ai, None, [('заявка.txt', 'Экспедитор АО «Магистраль-Тест». Новодвинск - Сиань, 2 контейнера 40 футов.')], '', lambda *a: None, lambda: False, library=library)
    assert asked == [('АО «Магистраль-Тест»', '')] and got(r, 'forwarder_inn', 'contract', 'registry_number', 'rate') == {
        'forwarder_inn': '9900002021', 'contract': 'Договор транспортной экспедиции № МТ-204 от 18.05.2026', 'registry_number': 'GL-0001-00001-01/00000001', 'rate': '69000'}
    assert why(r, 'forwarder_inn') == ('ok', 'из сохранённого договора') and 'условия не изменились' in why(r, 'rate')[1] and ai.calls[0][0] == [('заявка.txt', ai.calls[0][0][0][1])]


def test_memory(monkeypatch, tmp_path):
    monkeypatch.setenv('PORUCHENIE_DATA', str(tmp_path))
    m, v = pamyat.Memory(), old()
    m.add('1', v, before={**v, 'forwarder_name': 'Магистраль', 'gng': '47032900'})
    m.add('1', {**v, 'net_kg': '1'})  # то же поручение ещё раз
    m.add('2', v)  # и оно же под другим номером
    m = pamyat.Memory()
    assert m.state() == {'orders': 1, 'fixes': 2, 'last': 'поручение № 41 от 20.11.2026', 'quiet': 0} and (os.name == 'nt' or stat.S_IMODE(os.stat(m.path).st_mode) == 0o600)
    found = check.fields({'gng': '47032900', 'cargo': 'Целлюлоза'}, [('x', 'Целлюлоза, ГНГ 47032900')])
    m.correct(found)
    assert found['gng']['value'] == '47032100' and found['gng']['status'] == 'check' and 'так вы исправили' in found['gng']['note']
    m.clear()
    assert pamyat.Memory().state() == {'orders': 0, 'fixes': 0, 'last': None, 'quiet': 0}


def test_memory_on_the_page(server, monkeypatch):  # noqa: F811
    app, call = server
    send = lambda path, name, data: json.loads(call('POST', path, data, {'X-Name': urllib.parse.quote(name)})[1])
    assert send('/api/memory/add', 'Поручение 41.pdf', raw('Поручение 41.pdf')) == {'added': 1, 'bad': []}
    assert send('/api/memory/add', 'x.pdf', b'%PDF-1.4') == {'added': 0, 'bad': ['x.pdf: файл повреждён или закрыт паролем.']}
    want, files, _ = load('b')
    ai = Ai(want['fields'], {}, {})
    monkeypatch.setattr(app.engine, 'extract', ai.extract)
    for n, d in {**files, 'Поручение 17 порожние.pdf': raw('Поручение 17 порожние.pdf')}.items():
        send('/api/file', n, d)
    state = lambda: json.loads(call('GET', '/api/state')[1])
    assert [x['past'] for x in state()['docs']] == [False] * len(files) + [True] and state()['memory']['orders'] == 2
    call('POST', '/api/fill')
    while not (s := state())['result'] and not s['error']:
        pass
    values = {k: f['value'] for k, f in s['result']['fields'].items()}
    assert len(ai.calls[0][0]) == len(files) and s['result']['base'].startswith('поручение № 17') and values['forwarder_inn'] == want['fields']['forwarder_inn']  # документы важнее образца
    call('POST', '/api/excel', {'values': {**values, 'number': '42', 'tare_kg': '3900', 'gng': '47032900'}, 'containers': [], 'remarks': []})
    assert state()['memory'] == {'orders': 3, 'fixes': 1, 'last': f'поручение № 42 от {date.today():%d.%m.%Y}', 'quiet': 0}
    call('POST', '/api/memory/clear', {})
    assert state()['memory']['orders'] == 0


def test_every_field_can_be_asked():
    assert set(um.TIPS) <= set(fields.FIELDS) and vyvod.THOUGHT == 'thought'


def test_place_on_the_way_named_apart_from_the_route():
    import uliki  # noqa: F401
    empty = lambda **more: {k: {'value': more.get(k, ''), 'status': 'ok' if k in more else 'missing', 'file': '', 'line': '', 'note': ''} for k in fields.FIELDS}
    ask = lambda text: [('Заявка.txt', text)]
    for text, way in (
            ('Дальше через порт Владивосток железной дорогой до станции Новки-1.', 'Хайфон - Владивосток - Новки-1'), ('Везём через Находку.', 'Хайфон - Находка - Новки-1'),
            ('Отправка через погранпереход Забайкальск', 'Хайфон - Забайкальск - Новки-1'), ('Просим не через Владивосток.', 'Хайфон - Новки-1'), ('Через Китай не возим.', 'Хайфон - Новки-1'),
            ('Можно через Владивосток или Находку.', 'Хайфон - Новки-1'), ('В прошлый раз возили через Владивосток.', 'Хайфон - Новки-1'), ('Через неделю позвоним. Через Ивана Тестова передадим.', 'Хайфон - Новки-1')):
        found = empty(route='Хайфон - Новки-1')
        vyvod._through(found, ask(text), lambda k: found[k]['value'])
        assert found['route']['value'] == way, text
    found = empty(route='Хайфон - Восточный - Новки-1')
    vyvod._through(found, ask('через порт Владивосток'), lambda k: found[k]['value'])
    assert found['route']['value'] == 'Хайфон - Восточный - Новки-1'


def test_two_goods_in_one_request_are_summed():
    import uliki
    text = 'Груз: 1) шкафы, 140 мест, нетто 6 300 кг, брутто 6 860 кг;\n2) столы, 95 мест, нетто 2 850 кг, брутто 3 135 кг'
    assert uliki.tables([('Заявка', text)])[0]['sums'] == {'places': 235, 'net_kg': 9150, 'gross_kg': 9995}


def test_details_of_another_company_are_not_joined():
    import uliki
    text = 'PACKING LIST\nFrom: | Guangzhou Demo Lighting Factory, 7 Sample Town, Nansha District, Guangzhou\nTo: | OOO "Svetoch Test", ИНН 9900024240, 9 Testovaya st., Samara, Russia'
    assert uliki.company([('Packing list.xlsx', text)], 'Guangzhou Demo Lighting Factory')[0].endswith('Guangzhou')
