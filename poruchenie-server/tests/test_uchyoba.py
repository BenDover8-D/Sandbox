"""Учёба на исправлениях: повторная правка становится твёрдой, случайная не портит другие поручения, отменённая забывается."""
import json

import pytest

from test_app import server  # noqa: F401
import pamyat
import uchyoba
import um
from fields import FIELDS

US = 'ООО «Наша Логистика Тест»'
FORWARDER = 'АО «Рельсы Плюс Тест»'


def letter(sender='ООО «Кирпич Тест»', receiver='ТОО «Дом Тест»', cargo='кирпич керамический', net='40 000', gross='42 000', pallets='43 500', places='50', day='14.03.2028'):
    return [('Заявка.txt', f'Заявка от 01.03.2028\nГрузоотправитель: {sender}\nГрузополучатель: {receiver}\nГруз: {cargo}\nКонтейнеры: 2 х 20DC\nКоличество мест: {places}\nВес нетто, кг: {net}\n'
                            f'Вес брутто, кг: {gross}\nВес брутто с поддонами, кг: {pallets}\nДата готовности: {day}\nСтавка: 90 000 рублей')]


def answer(**more):
    return {'client': US, 'forwarder_name': FORWARDER, 'sender_name': 'ООО «Кирпич Тест»', 'receiver_name': 'ТОО «Дом Тест»', 'cargo': 'кирпич керамический', 'containers': '2', 'places': '50',
            'net_kg': '40000', 'gross_kg': '42000', 'ready_from': '14.03.2028', 'ready_to': '14.03.2028', 'rate': '90000', **more}


@pytest.fixture
def memory(monkeypatch, tmp_path):
    monkeypatch.setenv('PORUCHENIE_DATA', str(tmp_path))
    return pamyat.Memory()


def fill(memory, docs, given):
    """Как программа: ответ ИИ, правила и память о правках, но без прошлых поручений."""
    found, numbers, base = um.first(given, docs, (), memory, company=US)
    return um.last(found, numbers, base, docs, (), memory, company=US)['fields']


def issue(memory, id, found, docs, **fixed):
    values = {**{k: f['value'] for k, f in found.items()}, 'number': id, **fixed}
    memory.add(id, values, found, docs)
    return values


def test_number_from_the_right_line(memory):
    """Человек берёт брутто с поддонами. После первого раза программа подсказывает, после второго берёт сама."""
    docs = letter()
    issue(memory, '1', fill(memory, docs, answer()), docs, gross_kg='43500')
    assert [f['good'] for f in memory.fixes] == ['вес брутто с поддонами']
    docs = letter(net='30 000', gross='31 000', pallets='32 200', places='40')
    found = fill(memory, docs, answer(net_kg='30000', gross_kg='31000', places='40'))
    assert found['gross_kg']['value'] == '31000' and found['gross_kg']['status'] == 'check' and '32200' in found['gross_kg']['note']
    issue(memory, '2', found, docs, gross_kg='32200')
    docs = letter(net='20 000', gross='20 500', pallets='21 700', places='30')
    found = fill(memory, docs, answer(net_kg='20000', gross_kg='20500', places='30'))
    assert found['gross_kg']['value'] == '21700' and found['gross_kg']['status'] == pamyat.PAST
    assert found['net_kg']['value'] == '20000' and found['places']['value'] == '30'
    right = fill(memory, docs, answer(net_kg='20000', gross_kg='21700', places='30'))
    assert right['gross_kg']['value'] == '21700' and right['gross_kg']['status'] == 'ok'  # ИИ и сам взял верно


def test_ignored_hint_is_forgotten(memory):
    docs = letter()
    issue(memory, '1', fill(memory, docs, answer()), docs, gross_kg='43500')
    docs = letter(gross='31 000', pallets='32 200')
    found = fill(memory, docs, answer(gross_kg='31000'))
    issue(memory, '2', found, docs)  # человек оставил 31 000: первая правка была случайной
    assert not memory.fixes and fill(memory, docs, answer(gross_kg='31000'))['gross_kg']['status'] == 'ok'


def test_wrong_fix_is_undone(memory):
    docs = letter()
    issue(memory, '1', fill(memory, docs, answer()), docs, sender_name='ООО «Кирпичный Дом Тест»')
    found = fill(memory, docs, answer())
    assert found['sender_name']['value'] == 'ООО «Кирпич Тест»' and found['sender_name']['status'] == 'check' and 'Кирпичный Дом' in found['sender_name']['note']  # в заявке прямо написано «Кирпич»
    issue(memory, '2', found, docs)  # человек не послушал подсказку
    assert not memory.fixes and fill(memory, docs, answer())['sender_name']['value'] == 'ООО «Кирпич Тест»'


def test_replaced_value_can_be_returned(memory):
    docs, given = letter(), answer(sender_address='Пермь, Кирпичная-Тестовая 5')
    issue(memory, '1', fill(memory, docs, given), docs, sender_address='г. Пермь, а/я 7')
    found = fill(memory, docs, given)
    assert found['sender_address']['value'] == 'г. Пермь, а/я 7' and found['sender_address']['status'] == 'check' and 'один раз' in found['sender_address']['note']
    issue(memory, '2', found, docs, sender_address='Пермь, Кирпичная-Тестовая 5')
    assert not memory.fixes and fill(memory, docs, given)['sender_address']['value'] == 'Пермь, Кирпичная-Тестовая 5'


def test_repeated_name_becomes_firm(memory):
    docs = letter()
    for n in '12':
        issue(memory, n, fill(memory, docs, answer()), docs, sender_name='ООО «Кирпичный Дом Тест»')
    found = fill(memory, docs, answer())
    assert found['sender_name']['value'] == 'ООО «Кирпичный Дом Тест»' and found['sender_name']['status'] == pamyat.PAST


def test_one_fix_does_not_touch_other_shipments(memory):
    """Правка маршрута и отправителя у одного клиента не меняет чужие поручения с теми же словами."""
    docs = letter()
    issue(memory, '1', fill(memory, docs, answer(route='Чусовская - Алматы-1')), docs, route='Чусовская - Озинки - Алматы-1', gng='69041000')
    other = letter(sender='АО «Черепица Тест»', receiver='ТОО «Крыша Тест»', cargo='черепица')
    given = answer(sender_name='АО «Черепица Тест»', receiver_name='ТОО «Крыша Тест»', cargo='черепица', route='Чусовская - Алматы-1')
    assert fill(memory, other, given)['route']['value'] == 'Чусовская - Алматы-1'
    assert 'Озинки' in fill(memory, docs, answer(route='Чусовская - Алматы-1'))['route']['value']


def test_kept_fix_becomes_firm_once_per_order(memory):
    docs = letter()
    given = answer(sender_address='г. Пермь, ул. Кирпичная-Тестовая, 5')
    right = '614000, г. Пермь, ул. Кирпичная-Тестовая, 5'
    first = fill(memory, docs, given)
    for _ in range(3):  # Excel, XML и черновик одного поручения
        issue(memory, '1', first, docs, sender_address=right)
    assert len(memory.fixes) == 1 and not uchyoba.firm(memory.fixes[0])
    found = fill(memory, docs, given)
    assert found['sender_address']['value'] == right and found['sender_address']['status'] == 'check'
    issue(memory, '2', found, docs)
    assert uchyoba.firm(memory.fixes[0]) and fill(memory, docs, given)['sender_address']['status'] == pamyat.PAST
    again = pamyat.Memory()
    assert again.fixes == memory.fixes and again.join([], memory.fixes) == 0 and len(again.fixes) == 1


def table(*rows):
    return [('Приложение 1.txt', 'Приложение № 1 от 01.02.2028\nМаршрут | Ставка с НДС | Ставка без НДС\n' + '\n'.join(rows))]


def test_rate_column():
    """Ставку без НДС человек берёт из соседнего столбца той же строки, а столбцы по размеру контейнера привычкой не считаются."""
    docs = table('Чусовская – Алматы-1 | 108 000 | 90 000', 'Чусовская – Сороковая | 96 000 | 80 000')
    assert uchyoba.lesson('rate', '108000', '90000', docs) == {'good': 'ставка без ндс', 'bad': 'ставка с ндс', 'row': True}
    assert uchyoba.lesson('rate', '108000', '80000', docs) is None  # другая строка это другой маршрут
    sizes = [(n, t.replace('Ставка с НДС', '20 футов').replace('Ставка без НДС', '40 футов')) for n, t in docs]
    assert uchyoba.lesson('rate', '108000', '90000', sizes) is None
    assert uchyoba.lesson('gross_kg', '100', '777', docs) is None  # такого числа в документах нет


def test_dates_and_tons(memory):
    docs = [('Письмо.txt', 'Дата: 01.03.2028\nГрузоотправитель: ООО «Кирпич Тест»\nПогрузка 14 марта, контейнеры подадут 16 марта.\nВес брутто 42 т, брутто с тарой 46,4 т')]
    assert uchyoba.lesson('gross_kg', '42000', '46400', docs) == {'good': 'брутто с тарой', 'bad': 'вес брутто', 'row': False}
    assert uchyoba.lesson('ready_from', '14.03.2028', '16.03.2028', docs) == {'good': 'контейнеры подадут', 'bad': 'погрузка', 'row': False}


def test_score_and_list(memory):
    docs = letter()
    found = fill(memory, docs, answer())
    issue(memory, '1', found, docs)
    seen = memory.learned()
    assert seen['share'] == 100 and not seen['lessons']
    issue(memory, '2', fill(memory, docs, answer()), docs, gross_kg='43500', receiver_name='ТОО "ДОМ ТЕСТ"')  # оформление названия ошибкой не считается
    seen = memory.learned()
    assert 90 < seen['share'] < 100 and seen['often'] == [FIELDS['gross_kg'][1]] and seen['silent'] == 1 and seen['count'] == 2
    lesson = next(x for x in seen['lessons'] if 'брутто с поддонами' in x['text'])
    memory.forget(lesson['uid'])
    assert not any('брутто с поддонами' in x['text'] for x in memory.learned()['lessons'])
    memory.clear()
    assert memory.learned()['count'] == 0


def test_page(server):  # noqa: F811
    app, call = server
    docs = letter()
    found = um.rules(answer(), docs, US)['fields']
    app.orders = [{'id': 'a', 'title': '', 'docs': docs, 'note': '', 'state': 'ready', 'result': {'fields': found, 'containers': [], 'remarks': [], 'notes': []}, 'error': '', 'place': {}, 'issued': False, 'edit': None}]
    values = {**{k: f['value'] for k, f in found.items()}, 'number': '7', 'gross_kg': '43500'}
    assert call('POST', '/api/issue', {'order': 'a', 'values': values, 'containers': [], 'remarks': []})[0] == 200
    got = json.loads(call('POST', '/api/memory/learned')[1])
    assert got['count'] == 1 and any('поддонами' in x['text'] for x in got['lessons'])
    left = json.loads(call('POST', '/api/memory/forget', {'uid': got['lessons'][0]['uid']})[1])
    assert len(left['lessons']) == len(got['lessons']) - 1
