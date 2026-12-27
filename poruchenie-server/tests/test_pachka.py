import io
import json
import threading
import time
import urllib.parse
import zipfile

import openpyxl
import pytest

from test_app import load, main, server  # noqa: F401
from test_bot import ANNA, bot, chat  # noqa: F401

import pachka
import pamyat
import um
from fields import FIELDS

OUR = 'ООО «Наша Логистика Тест»'
BOX = ['TSTU0000014', 'TSTU0000035', 'TSTU0000040', 'TSTU1234505', 'TSTU1234510']
A = '''Заявка № 118 от 14.01.2027
Заказчик: ООО «Северный Лес Тест», ИНН 9900001001
Просим организовать перевозку: целлюлоза, 3 контейнера 40 футов
Погрузка: г. Новодвинск, склад 5
Выгрузка: г. Сиань, терминал Demo Port'''
B = '''Заявка № 121 от 16.01.2027
Заказчик: ООО «Уральский Картон Тест», ИНН 9900001002
Просим отправить: картон, 2 контейнера 40 футов
Погрузка: г. Пермь
Выгрузка: г. Чунцин'''
DEAL = '''ДОГОВОР № МТ-204
транспортной экспедиции от 10.12.2026
АО «Магистраль-Тест», ИНН 9900002021, именуемое в дальнейшем «Экспедитор», и ООО «Наша Логистика Тест», именуемое в дальнейшем «Клиент», заключили договор.'''
EXPORT = 'Заявка | Контейнер | Вес груза, кг\n' + '\n'.join(f'{no} | {box} | 26000' for no, box in zip(('118', '118', '118', '121', '121'), BOX))


def docs(*items):
    return [{'name': n, 'folder': folder[0] if folder else '', 'text': t, 'past': None} for n, t, *folder in items]


def where(plan):
    """{номер перевозки: имена её документов}"""
    return [[n for n, _ in u['docs']] for u in plan['units']]


def test_documents_are_laid_out():
    plan = pachka.split(docs(('выгрузка.xlsx', EXPORT), ('договор.pdf', DEAL), ('а.docx', A), ('б.docx', B), ('Письмо.txt', 'Добрый день! Груз примут на складе до 18:00.')), OUR)
    assert [u['title'] for u in plan['units']] == ['Заявка № 118 от 14.01.2027', 'Заявка № 121 от 16.01.2027'] and plan['loose'] == ['Письмо.txt'] and not plan['extra']
    assert where(plan) == [['а.docx', 'выгрузка.xlsx', 'договор.pdf'], ['б.docx', 'выгрузка.xlsx', 'договор.pdf']]
    first, second = (dict(u['docs'])['выгрузка.xlsx'] for u in plan['units'])  # каждой перевозке только её строки
    assert BOX[0] in first and BOX[3] not in first and BOX[3] in second and BOX[0] not in second and second.startswith('Заявка | Контейнер')


def test_other_orders_in_the_export():
    plan = pachka.split(docs(('выгрузка.xlsx', EXPORT + '\n125 | TSTU1234526 | 27000'), ('а.docx', A), ('б.docx', B)), OUR)
    assert plan['extra'] == ['125'] and not plan['loose'] and all('TSTU1234526' not in t for u in plan['units'] for _, t in u['docs'])


def test_folders_are_shipments():
    plan = pachka.split(docs(('заявка.txt', A, 'Январь / Лес'), ('список.txt', '\n'.join(BOX[3:]), 'Январь / Лес'), ('заявка (2).txt', B, 'Январь / Картон'), ('список (2).txt', '\n'.join(BOX[:3]), 'Январь / Картон')), OUR)
    assert where(plan) == [['заявка.txt', 'список.txt'], ['заявка (2).txt', 'список (2).txt']]  # папка важнее числа контейнеров
    kinds = pachka.split(docs(('заявка.txt', A, 'Заявки'), ('список.txt', '\n'.join(BOX[:3]), 'Контейнеры'), ('заявка (2).txt', B, 'Заявки'), ('список (2).txt', '\n'.join(BOX[3:]), 'Контейнеры')), OUR)
    assert where(kinds) == [['заявка.txt', 'список.txt'], ['заявка (2).txt', 'список (2).txt']]  # папки по видам документов ничего не значат, списки разошлись по числу контейнеров


def test_one_shipment_stays_whole():
    one = docs(('а.docx', A), ('договор.pdf', DEAL), ('Письмо.txt', 'Добрый день! Груз примут на складе до 18:00.'), ('список.txt', '\n'.join(BOX)))
    assert where(pachka.split(one, OUR)) == [[x['name'] for x in one]] and pachka.split([], OUR) == {'units': [], 'loose': [], 'extra': [], 'deals': []}
    again = pachka.split(docs(('а.docx', A), ('изменение.docx', 'Изменение к заявке № 118 от 14.01.2027\nПросим отправить 4 контейнера вместо 3')), OUR)
    assert len(again['units']) == 1
    for s in ('a', 'b', 'c'):
        want, _, texts = load(s)
        assert where(pachka.split(docs(*texts), want['company'])) == [[n for n, _ in texts]]


def test_person_decides():
    items = docs(('а.docx', A), ('б.docx', B), ('Письмо.txt', 'Добрый день! Груз примут на складе до 18:00.'))
    put = lambda to: where(pachka.split(items, OUR, {'Письмо.txt': to}))
    assert put('б.docx') == [['а.docx'], ['б.docx', 'Письмо.txt']] and put(pachka.ALL) == [['а.docx', 'Письмо.txt'], ['б.docx', 'Письмо.txt']]
    assert put(pachka.NOBODY) == [['а.docx'], ['б.docx']] and put(pachka.NEW) == [['а.docx'], ['б.docx'], ['Письмо.txt']]
    assert where(pachka.split(items, OUR, {'б.docx': 'а.docx'})) == [['а.docx', 'б.docx', 'Письмо.txt']]  # вторая заявка оказалась о той же перевозке
    assert where(pachka.whole(items)) == [['а.docx', 'б.docx', 'Письмо.txt']]


def test_requests_in_one_file():
    plan = pachka.split(docs(('Заявки.xlsx', f'Лист «118»\n{A}\nЛист «121»\n{B}'), ('выгрузка.xlsx', EXPORT)), OUR)
    assert [u['key'] for u in plan['units']] == ['Заявки.xlsx#1', 'Заявки.xlsx#2'] and all(len(u['docs']) == 2 for u in plan['units'])
    assert 'целлюлоза' in plan['units'][0]['docs'][0][1] and 'картон' not in plan['units'][0]['docs'][0][1]


def test_blank_form_is_not_a_shipment():
    form = 'ЗАЯВКА № ____ от «__» ________ 20__ г.\nОтправитель: ____________\nПолучатель: ____________\nГруз: ____________\nКонтейнеров: ______\nПогрузка: ____________\nВыгрузка: ____________'
    assert pachka.kind(form) == 'бумага' and pachka.kind(A) == 'заявка' and len(pachka.split(docs(('а.docx', A), ('Форма заявки.docx', form)), OUR)['units']) == 1


def test_two_forwarders():
    """В одной перевозке договоры с двумя экспедиторами: программа просит проверить, какой нужен. Договор с заказчиком не считается."""
    other = DEAL.replace('МТ-204', 'СЭ-12').replace('Магистраль-Тест', 'Северный Экспресс Тест')
    customer = 'ДОГОВОР № 7\nООО «Наша Логистика Тест», именуемое в дальнейшем «Экспедитор», и ООО «Северный Лес Тест», именуемое в дальнейшем «Клиент», заключили договор.'
    note = lambda *deals: [x for x in um.remarks(None, {}, [], [('а.docx', A), *deals], OUR) if 'разными экспедиторами' in x]
    assert not note(('1.pdf', DEAL), ('Приложение.pdf', 'Приложение № 3 к договору № МТ-204\nСтавка 70 000 руб.'), ('2.pdf', customer))
    assert note(('1.pdf', DEAL), ('2.pdf', customer), ('3.pdf', other)) == ['В документах договоры с разными экспедиторами: 1.pdf, 3.pdf. Проверьте, по какому из них эта перевозка.']


OTHER = DEAL.replace('МТ-204', 'СЭ-12').replace('Магистраль-Тест', 'Северный Экспресс Тест').replace('9900002021', '9900002022')
RATES = 'Приложение № 1 к договору № %s\nМаршрут | Ставка, руб.\n%s | 70 000'
LAST = {'number': '34', 'date': '27.11.2026', 'forwarder_name': 'ООО «Прежний Тест»', 'sender_name': 'ООО «Уральский Картон Тест»', 'cargo': 'картон', 'route': 'Пермь - Чунцин'}


def test_which_forwarder():
    """Договоры с двумя экспедиторами в пачке: чужой договор к перевозке не прикладывается."""
    def deals(*items, **more):
        plan = pachka.split(docs(('а.docx', A), ('б.docx', B), ('1.pdf', DEAL), ('2.pdf', OTHER), *items), OUR, **more)
        assert [d['title'] for d in plan['deals']] == ['№ МТ-204, Магистраль-Тест', '№ СЭ-12, Северный Экспресс Тест'] and not plan['loose']
        return [(u['deal'], u['ask'], u['note']) for u in plan['units']]
    ask = ('', True, 'По документам не видно, с каким экспедитором эта перевозка. Договор не выбран: впишите экспедитора, договор и ставку сами.')
    assert deals() == [ask, ask]
    rates = ('3.pdf', RATES % ('МТ-204', 'Новодвинск - Сиань')), ('4.pdf', RATES % ('СЭ-12', 'Пермь - Chongqing'))
    assert deals(*rates) == [('mt204', False, ''), ('cэ12', False, '')]  # ставка на тот же маршрут, по-русски или по-английски
    one, two = deals(('3.pdf', RATES % ('МТ-204', 'Новодвинск - Маньчжурия')))
    assert one[:2] == ('mt204', False) and 'только в нём есть маршрут через Новодвинск' in one[2] and two == ask  # один общий город: берёт, но просит проверить
    one, two = deals(past=[LAST])
    assert one == ask and two[:2] == ('', False) and two[2].endswith('Взял того же, что в похожем прошлом поручении: ООО «Прежний Тест».')
    assert deals(past=[{**LAST, 'forwarder_name': 'ООО «Северный Экспресс Тест»'}])[1][0] == 'cэ12'
    one, two = deals(deals={'а.docx': 'cэ12', 'б.docx': pachka.NOBODY})  # решил человек
    assert one == ('cэ12', False, '') and two == ('', False, 'Договор с экспедитором не выбран: впишите экспедитора, договор и ставку сами.')
    plan = pachka.split(docs(('а.docx', A), ('б.docx', B), ('1.pdf', DEAL), ('старый.pdf', DEAL.replace('МТ-204', 'МТ-100'))), OUR)
    assert all(len(u['docs']) == 3 and not u['ask'] for u in plan['units']) and not plan['deals']  # старый и новый договор с одним экспедитором
    again = docs(('а.docx', A), ('б.docx', B + '\nВсё как в прошлый раз.'), ('1.pdf', DEAL))
    assert where(pachka.split(again, OUR)) == [['а.docx', '1.pdf'], ['б.docx', '1.pdf']] and where(pachka.split(again, OUR, past=[LAST])) == [['а.docx', '1.pdf'], ['б.docx']]


def test_doubt_is_marked():
    """Экспедитор, выбранный по косвенной примете, помечается «проверить», а вписанный человеком замечание убирает."""
    found = lambda: {k: {'value': '', 'status': 'missing', 'note': '', 'file': '', 'line': ''} for k in FIELDS} | {
        'forwarder_name': {'value': 'АО «Магистраль-Тест»', 'status': 'ok', 'note': '', 'file': '1.pdf', 'line': ''}, 'cargo': {'value': 'картон', 'status': 'ok', 'note': '', 'file': '', 'line': ''}}
    last = lambda note, *papers, base=None: um.last(found(), [], base, [('а.docx', A), *papers], company=OUR, note=note)
    r = last('Сомнение.')
    assert r['fields']['forwarder_name']['status'] == 'check' and r['fields']['cargo']['status'] == 'ok' and r['remarks'][0] == 'Сомнение.'
    values = {k: f['value'] for k, f in r['fields'].items()}
    assert um.remarks(r['fields'], values, [], [], OUR, r['notes'])[0] == 'Сомнение.' and 'Сомнение.' not in um.remarks(r['fields'], {**values, 'forwarder_name': 'ООО «Другой Тест»'}, [], [], OUR, r['notes'])
    status = lambda *a, **k: last('', *a, **k)['fields']['forwarder_name']['status']
    assert status(('1.pdf', DEAL)) == 'ok' and status(('1.pdf', DEAL), ('2.pdf', OTHER)) == 'check'
    assert status(('1.pdf', DEAL), ('2.pdf', OTHER), ('3.pdf', RATES % ('МТ-204', 'Новодвинск - Сиань'))) == 'ok'
    wrong = last('', ('1.pdf', DEAL), ('2.pdf', OTHER), ('3.pdf', RATES % ('СЭ-12', 'Новодвинск - Сиань')))['fields']['forwarder_name']
    assert wrong['status'] == 'check' and 'подходит договор № СЭ-12' in wrong['note']
    assert 'Похожая перевозка раньше шла с другим экспедитором: ООО «Прежний Тест», поручение № 34 от 27.11.2026.' in last('', base=(LAST, 'груз'))['remarks']


def test_strange_document_does_not_stop_the_program(monkeypatch):
    monkeypatch.setattr(pachka, 'signs', lambda *a: 1 / 0)
    plan = pachka.lay(docs(('а.docx', A), ('б.docx', B)), OUR, {'б.docx': pachka.NOBODY})
    assert where(plan) == [['а.docx']] and 'не получилось (ZeroDivisionError)' in plan['broken']


def test_numbers_do_not_repeat():
    """Номера поручений одному экспедитору в пачке идут подряд, занятый номер не повторяется."""
    past = [{'number': '34', 'date': '27.11.2026', 'forwarder_name': 'АО «Магистраль-Тест»'}, {'number': '9', 'date': '20.12.2026', 'forwarder_name': 'ООО «Другой Тест»'}]

    def number(name, batch):
        found = {k: {'value': '', 'status': 'missing', 'note': '', 'file': '', 'line': ''} for k in FIELDS} | {'forwarder_name': {'value': name, 'status': 'ok', 'note': '', 'file': '', 'line': ''}}
        pamyat.rest(found, None, past, batch=batch)
        return found['number']['value'], found['number']['note']
    mine = lambda n: {'number': n, 'date': '24.12.2026', 'forwarder_name': 'Магистраль-Тест'}
    assert number('АО «Магистраль-Тест»', [])[0] == '35' and number('АО «Магистраль-Тест»', [mine('35'), mine('37')])[0] == '36'
    assert number('ООО «Другой Тест»', [mine('10')])[0] == '10' and number('ООО «Новый Тест»', [])[0] == ''
    assert 'и после номеров этой пачки' in number('АО «Магистраль-Тест»', [mine('35')])[1]


@pytest.fixture
def ai(monkeypatch):
    """ИИ, который отвечает по содержанию документов. go: пока не разрешат, он думает. bad: на какой заявке он ломается."""
    x = type('AI', (), {'go': threading.Event(), 'asked': [], 'bad': set()})()
    x.go.set()

    def extract(model, docs, company, progress, cancelled, *more):
        text = '\n'.join(t for _, t in docs)
        if more:
            return {}
        x.asked.append([n for n, _ in docs])
        while not x.go.wait(0.02):
            if cancelled():
                raise main.llm.AIError('Остановлено.')
        if any(b in text for b in x.bad):
            raise main.llm.AIError('ИИ ответил непонятно.')
        return {'cargo': 'картон' if 'картон' in text else 'целлюлоза', 'forwarder_name': 'АО «Магистраль-Тест»' if 'Магистраль' in text else ''}
    x.extract = extract
    return x


@pytest.fixture
def page(server, monkeypatch, ai):  # noqa: F811
    app, call = server
    monkeypatch.setattr(app.engine, 'extract', ai.extract)
    app.set_company(OUR)
    app.memory.add('old', {'number': '34', 'date': '27.11.2026', 'forwarder_name': 'АО «Магистраль-Тест»'})
    post = lambda path, body=None: json.loads(call('POST', path, body or {})[1] or b'null')
    state = lambda id='': json.loads(call('GET', f'/api/state?o={id}')[1])
    for n, t in (('а.txt', A), ('б.txt', B), ('договор.txt', DEAL), ('выгрузка.csv', EXPORT.replace(' | ', ';'))):
        assert call('POST', '/api/file', t.encode(), {'X-Name': urllib.parse.quote(n)})[0] == 200

    def wait(test=lambda s: not s['job'], id=''):
        for _ in range(200):
            if test(s := state(id)):
                return s
            time.sleep(0.03)
        raise AssertionError(s)
    return app, call, post, wait


def test_batch_on_the_page(page, ai):
    app, call, post, wait = page
    s = wait()
    assert [u['title'] for u in s['plan']['units']] == ['Заявка № 118 от 14.01.2027', 'Заявка № 121 от 16.01.2027'] and s['plan']['todo'] == 2
    assert s['plan']['where'] == {'а.txt': [0], 'б.txt': [1], 'договор.txt': [0, 1], 'выгрузка.csv': [0, 1]} and not s['orders']
    post('/api/fill')
    s = wait(lambda s: not s['job'] and s['orders'])
    one, two = s['orders']
    assert [o['state'] for o in (one, two)] == ['ready'] * 2 and [o['number'] for o in (one, two)] == ['35', '36'] and s['open'] == one['id'] and s['plan']['todo'] == 0
    assert ai.asked == [['а.txt', 'выгрузка.csv', 'договор.txt'], ['б.txt', 'выгрузка.csv', 'договор.txt']] and s['result']['fields']['cargo']['value'] == 'целлюлоза'
    assert [c['number'] for c in s['result']['containers']] == BOX[:3]
    # исправление первого остаётся, пока человек смотрит второе
    values = {k: f['value'] for k, f in s['result']['fields'].items()}
    assert isinstance(post('/api/remarks', {'order': one['id'], 'values': {**values, 'cargo': 'бумага'}, 'containers': []}), list)
    s = wait(id=two['id'])
    assert s['open'] == two['id'] and s['result']['fields']['cargo']['value'] == 'картон' and not s['edit'] and wait()['edit']['values']['cargo'] == 'бумага'
    # второе читается ещё раз, первое остаётся
    app.orders[1]['place']['draft'] = 'есть'
    post('/api/fill', {'order': two['id']})
    s = wait(lambda s: not s['job'], two['id'])
    assert len(ai.asked) == 3 and [o['id'] for o in s['orders']] == [one['id'], two['id']] and s['orders'][1]['number'] == '36' and s['draft'] and wait()['edit']
    status, data = call('POST', '/api/bundle', {})
    z = zipfile.ZipFile(io.BytesIO(data))
    assert status == 200 and z.namelist() == ['Поручение 35.xlsx', 'Поручение 36.xlsx']
    rows = {r[0].value: r[1].value for r in openpyxl.load_workbook(io.BytesIO(z.read('Поручение 35.xlsx'))).active.iter_rows(min_row=3)}
    assert rows['Наименование груза'] == 'бумага' and [p['number'] for p in app.memory.past()] == ['34', '35', '36'] and all(o['issued'] for o in wait()['orders']) and wait()['forget'] == 10
    post('/api/reset')
    assert not wait()['orders'] and not wait()['plan']['units']


def test_only_opened_orders_are_remembered(page):
    app, call, post, wait = page
    post('/api/fill')
    while app.job or not app.orders:
        time.sleep(0.02)
    app.orders[0]['seen'] = True
    app.bundle()
    assert [p['number'] for p in app.memory.past()] == ['34', '35']


def test_person_moves_documents(page, ai):
    app, call, post, wait = page
    post('/api/where', {'name': 'выгрузка.csv', 'to': 'б.txt'})
    assert wait()['plan']['where']['выгрузка.csv'] == [1] and wait()['plan']['chosen'] == {'выгрузка.csv': 'б.txt'}
    post('/api/fill')
    wait(lambda s: not s['job'] and s['orders'])
    post('/api/where', {'name': 'выгрузка.csv', 'to': ''})
    assert wait()['plan']['todo'] == 2  # состав обоих изменился
    post('/api/single', {'on': True})
    s = wait()
    assert s['plan']['single'] and len(s['plan']['units']) == 1 and not s['plan']['chosen']
    post('/api/fill')
    s = wait(lambda s: not s['job'] and s['result'] and not s['orders'])
    assert len(ai.asked[-1]) == 4
    post('/api/single', {'on': False})
    post('/api/remove', {'name': 'б.txt'})
    assert len(wait()['plan']['units']) == 1


def test_person_chooses_the_contract(page, ai):
    app, call, post, wait = page
    assert not wait()['plan']['deals'] and call('POST', '/api/file', OTHER.encode(), {'X-Name': urllib.parse.quote('другой.txt')})[0] == 200
    s = wait()['plan']
    assert [(u['deal'], u['ask']) for u in s['units']] == [('', True)] * 2 and s['where']['договор.txt'] == [] and not s['loose'] and [d['docs'] for d in s['deals']] == [['договор.txt'], ['другой.txt']]
    post('/api/deal', {'order': 'а.txt', 'to': 'mt204'})
    post('/api/fill')
    s = wait(lambda s: not s['job'] and s['orders'])
    assert [(u['deal'], u['ask']) for u in s['plan']['units']] == [('mt204', False), ('', True)] and s['plan']['agreed'] == {'а.txt': 'mt204'} and s['plan']['todo'] == 0
    assert ai.asked == [['а.txt', 'выгрузка.csv', 'договор.txt'], ['б.txt', 'выгрузка.csv']] and not any('экспедитор' in x for x in s['result']['remarks'])
    two = wait(id=s['orders'][1]['id'])['result']
    assert 'Договор не выбран' in two['remarks'][0] and 'Договор не выбран' in post('/api/remarks', {'order': s['orders'][1]['id'], 'values': {}, 'containers': []})[0]
    post('/api/deal', {'order': 'б.txt', 'to': 'cэ12'})
    assert wait()['plan']['todo'] == 1  # заново нужно только второе
    post('/api/deal', {'order': 'б.txt', 'to': ''})
    assert wait()['plan']['todo'] == 0
    post('/api/single', {'on': False})
    assert not wait()['plan']['agreed']


def test_one_bad_order_does_not_stop_the_batch(page, ai):
    app, call, post, wait = page
    ai.bad = {'№ 118'}
    post('/api/fill')
    s = wait(lambda s: not s['job'] and s['orders'])
    assert [o['state'] for o in s['orders']] == ['error', 'ready'] and 'непонятно' in s['orders'][0]['error'] and s['open'] == s['orders'][1]['id'] and not s['error'] and s['plan']['todo'] == 1
    ai.bad = set()
    post('/api/fill')
    s = wait(lambda s: not s['job'] and s['orders'][0]['state'] == 'ready')
    assert len(ai.asked) == 3 and [o['number'] for o in s['orders']] == ['36', '35']  # второе уже заняло номер 35
    ai.go.clear()
    post('/api/fill', {'order': s['orders'][0]['id']})
    wait(lambda s: s['job'])
    post('/api/cancel')
    s = wait()
    assert [o['state'] for o in s['orders']] == ['wait', 'ready'] and s['error'] == 'Остановлено.'


def send(tg, *names):
    group = f'g{tg.number()}'
    for n, t in {'а.txt': A, 'б.txt': B, 'договор.txt': DEAL, 'выгрузка.csv': EXPORT.replace(' | ', ';'), 'Письмо.txt': 'Добрый день! Груз примут на складе до 18:00.', 'другой.txt': OTHER}.items():
        if n in (names or ('а.txt', 'б.txt', 'договор.txt', 'выгрузка.csv', 'Письмо.txt')):
            tg.write(ANNA, file=(n, t.encode()), group=group)
    tg.wait(ANNA, f'документов: {len(names) or 5}')


@pytest.fixture
def talk(chat, monkeypatch, ai):  # noqa: F811
    app, tg, _ = chat
    monkeypatch.setattr(app.engine, 'extract', ai.extract)
    app.set_company(OUR)
    return app, tg


def test_batch_in_chat(talk, ai):
    app, tg = talk
    send(tg)
    tg.write(ANNA, bot.FILL)
    ask = tg.wait(ANNA, 'поручений будет 2')
    assert '1. Заявка № 118 от 14.01.2027: а.txt, выгрузка.csv, договор.txt\n2. Заявка № 121' in ask['text'] and 'относится «Письмо.txt»' in ask['text']
    assert list(ask['buttons']) == ['1', '2', 'Отдельное поручение', 'Ко всем', 'Не нужен', 'Это одна перевозка']
    old = dict(ask, buttons=dict(ask['buttons']))
    tg.press(ANNA, old, '2')
    tg.wait(ANNA, 'Начинаю, пришлю каждое отдельно')
    tg.press(ANNA, old, '1')  # второе нажатие уже ничего не меняет
    done = tg.wait(ANNA, 'Готово, поручений: 2 из 2')
    assert ai.asked == [['а.txt', 'выгрузка.csv', 'договор.txt'], ['б.txt', 'Письмо.txt', 'выгрузка.csv', 'договор.txt']] and 'Ответьте на файл' in done['text']
    one, two = (tg.wait(ANNA, lambda m, i=i: m['file'] and m['text'].startswith(f'{i} из 2.')) for i in (1, 2))
    assert one['file'] == 'Поручение, Заявка № 118 от 14.01.2027.xlsx' and 'Не нашёл:' in one['text'] and list(two['buttons']) == ['XML для Контура', bot.SWAP, 'Всё верно, запомнить']
    tg.write(ANNA, 'Вес нетто, кг: 78000')
    tg.wait(ANNA, 'Поручений несколько')
    tg.write(ANNA, 'Номер поручения: 40\nВес нетто, кг: 78000', reply=two['id'])
    fixed = tg.wait(ANNA, 'Исправил, Заявка № 121')
    assert [p['number'] for p in app.memory.past()] == ['40']
    tg.write(ANNA, 'Номер поручения: 41', reply=fixed['id'])  # можно ответить и на это сообщение
    tg.press(ANNA, two, 'Всё верно, запомнить')
    tg.wait(ANNA, 'Запомнил, Заявка № 121')
    assert [p['number'] for p in app.memory.past()] == ['41'] and not app.bot.chats[ANNA].pack['docs']
    tg.press(ANNA, old, 'Это одна перевозка')
    for _ in range(100):
        if tg.alerts[-1:] != ['']:
            break
        time.sleep(0.03)
    assert 'уже забыл' in tg.alerts[-1]


def test_wrong_layout_in_chat(talk, ai):
    """Пока ИИ читает пачку, человек говорит, что это одна перевозка."""
    app, tg = talk
    send(tg, 'а.txt', 'б.txt')
    ai.go.clear()
    tg.write(ANNA, bot.FILL)
    ask = tg.wait(ANNA, 'Начинаю')
    while not ai.asked:
        time.sleep(0.02)
    assert app.bot.state()['busy'] == 1
    tg.press(ANNA, ask, 'Это одна перевозка')
    while len(ai.asked) < 2:
        time.sleep(0.02)
    ai.go.set()
    tg.wait(ANNA, 'Документы я забыл')
    assert ai.asked == [['а.txt'], ['а.txt', 'б.txt']] and not any('Готово, поручений' in m['text'] for m in tg.sent) and len([m for m in tg.sent if m['file']]) == 1
    tg.write(ANNA, 'Вес нетто, кг: 78000')  # поручение одно, отвечать на него не нужно
    tg.wait(ANNA, 'Исправил.')


def test_batch_is_stopped_or_repeated(talk, ai):
    app, tg = talk
    send(tg, 'а.txt', 'б.txt')
    ai.bad = {'№ 118'}
    tg.write(ANNA, bot.FILL)
    m = tg.wait(ANNA, 'Готово, поручений: 1 из 2')
    assert 'Не получилось:\n1. Заявка № 118 от 14.01.2027: ИИ ответил непонятно.' in m['text']
    ai.bad = set()
    tg.press(ANNA, m, 'Попробовать ещё раз')
    tg.wait(ANNA, 'Готово, поручений: 2 из 2')
    assert ai.asked == [['а.txt'], ['б.txt'], ['а.txt']]
    tg.sent.clear()
    send(tg, 'а.txt', 'б.txt')
    ai.go.clear()
    tg.write(ANNA, bot.FILL)
    while len(ai.asked) < 4:
        time.sleep(0.02)
    tg.write(ANNA, bot.RESET)
    tg.wait(ANNA, 'Забыл всё')
    ai.go.set()
    time.sleep(0.5)
    assert len(ai.asked) == 4 and not any(m['file'] or 'Готово, поручений' in m['text'] for m in tg.sent) and not app.bot.state()['busy']


def test_question_is_answered_with_more_documents(talk, ai):
    app, tg = talk
    send(tg, 'а.txt', 'б.txt', 'Письмо.txt')
    tg.write(ANNA, bot.FILL)
    tg.wait(ANNA, 'относится «Письмо.txt»')
    tg.write(ANNA, file=('договор.txt', DEAL.encode()))
    tg.wait(ANNA, 'документов: 4')
    tg.write(ANNA, bot.FILL)
    tg.wait(ANNA, lambda m: 'относится «Письмо.txt»' in m['text'] and 'договор.txt' in m['text'])
    tg.write(ANNA, '1')  # номер можно и написать
    tg.wait(ANNA, 'Готово, поручений: 2 из 2')
    assert ai.asked == [['а.txt', 'Письмо.txt', 'договор.txt'], ['б.txt', 'договор.txt']]


def test_remark_goes_to_every_order(talk, ai):
    app, tg = talk
    send(tg, 'а.txt', 'б.txt')
    tg.write(ANNA, 'Груз без пломб')
    tg.write(ANNA, bot.FILL)
    tg.wait(ANNA, 'Готово, поручений: 2 из 2')
    assert all('Уточнение сотрудника 3' in names for names in ai.asked)


def test_contract_is_asked_in_chat(talk, ai):
    app, tg = talk
    send(tg, 'а.txt', 'б.txt', 'договор.txt', 'другой.txt')
    tg.write(ANNA, bot.FILL)
    ask = tg.wait(ANNA, 'по какому договору пойдёт перевозка 1')
    assert '1. № МТ-204, Магистраль-Тест\n2. № СЭ-12, Северный Экспресс Тест' in ask['text'] and list(ask['buttons']) == ['1', '2', 'Всем таким 1', 'Всем таким 2', 'Не знаю, оставь пустым', 'Это одна перевозка']
    tg.write(ANNA, '2')  # номер можно и написать
    ask = tg.wait(ANNA, 'по какому договору пойдёт перевозка 2')
    assert 'другой.txt' in ask['text'] and list(ask['buttons']) == ['1', '2', 'Не знаю, оставь пустым', 'Это одна перевозка']
    tg.press(ANNA, ask, 'Не знаю, оставь пустым')
    tg.wait(ANNA, 'Готово, поручений: 2 из 2')
    assert ai.asked == [['а.txt', 'другой.txt'], ['б.txt']] and 'Договор с экспедитором не выбран' in tg.wait(ANNA, lambda m: m['file'] and m['text'].startswith('2 из 2'))['text']
    ai.asked.clear()
    send(tg, 'а.txt', 'б.txt', 'договор.txt', 'другой.txt')
    tg.sent.clear()
    tg.write(ANNA, bot.FILL)
    tg.press(ANNA, tg.wait(ANNA, 'по какому договору'), 'Всем таким 1')
    tg.wait(ANNA, 'Готово, поручений: 2 из 2')
    assert ai.asked == [['а.txt', 'договор.txt'], ['б.txt', 'договор.txt']]


def test_lost_connection(talk, ai, monkeypatch):
    """Связь с Telegram пропала, пока ИИ читал документы: поручения приходят, когда она вернулась."""
    app, tg = talk
    monkeypatch.setattr(bot, 'PAUSES', (0.05,) * 5)
    send(tg, 'а.txt', 'б.txt')
    tg.lost = {'sendDocument': 3}
    tg.write(ANNA, bot.FILL)
    tg.wait(ANNA, 'Готово, поручений: 2 из 2')
    assert ai.asked == [['а.txt'], ['б.txt']] and len([m for m in tg.sent if m['file']]) == 2
    ai.asked.clear()
    send(tg, 'а.txt', 'б.txt')
    tg.lost = {'sendDocument': 6}  # не вернулась и через двадцать минут
    tg.write(ANNA, bot.FILL)
    tg.wait(ANNA, 'ошибка 0')
    tg.sent.clear()
    tg.write(ANNA, bot.FILL)  # продолжает с того же места, первое поручение заново не читает
    tg.wait(ANNA, 'Готово, поручений: 2 из 2')
    assert ai.asked == [['а.txt'], ['б.txt']] and [m['text'][:7] for m in tg.sent if m['file']] == ['1 из 2.', '2 из 2.']


def test_unfinished_orders_wait_for_new_documents(talk, ai):
    app, tg = talk
    send(tg, 'а.txt', 'б.txt')
    ai.bad = {'№ 118'}
    tg.write(ANNA, bot.FILL)
    tg.wait(ANNA, 'Готово, поручений: 1 из 2')
    ai.bad = set()
    tg.write(ANNA, file=('договор.txt', DEAL.encode()))
    tg.wait(ANNA, 'документов: 2')
    tg.write(ANNA, bot.FILL)
    tg.wait(ANNA, 'Документы я забыл')
    assert ai.asked == [['а.txt'], ['б.txt'], ['а.txt', 'договор.txt']]


def test_old_buttons_and_replies(talk, ai):
    app, tg = talk
    send(tg, 'а.txt', 'б.txt')
    tg.write(ANNA, bot.FILL)
    tg.wait(ANNA, 'Готово, поручений: 2 из 2')
    file = tg.wait(ANNA, lambda m: m['file'])
    tg.refuse = {'answerCallbackQuery': (400, 'Bad Request: query is too old')}  # нажатие ждало, пока бот был занят
    tg.press(ANNA, file, 'Всё верно, запомнить')
    tg.wait(ANNA, 'Запомнил')
    tg.write(ANNA, bot.RESET)
    tg.wait(ANNA, 'Забыл всё')
    tg.write(ANNA, 'Вес нетто, кг: 78000', reply=file['id'])
    tg.wait(ANNA, 'Исправил')  # выданное поручение бот помнит и после «Начать заново»
    tg.write(ANNA, 'Вес нетто, кг: 78000', reply=99999)
    tg.wait(ANNA, 'Это поручение я уже забыл')
    assert not app.bot.chats[ANNA].docs


def test_follow_up_letter_joins_its_request():
    ask = {'name': 'Заявка на плитку.txt', 'folder': '', 'past': None, 'text': 'Тема: Заявка на плитку\nПросим организовать перевозку.\nГрузоотправитель: ООО «Керамика Волги Тест», ИНН 9900082820, г. Самара\nГрузополучатель: ТОО «Астана Плитка Тест», г. Астана\n'
           'Груз: плитка керамическая, 2 контейнера 20 футов, нетто 43 200 кг\nМаршрут: Безымянка – Петропавловск – Сороковая. Погрузка 6 апреля.'}
    other = {'name': 'б.txt', 'folder': '', 'past': None, 'text': A}
    for text in ('Тема: Re Заявка на плитку\nПогрузка переносится с 6 на 11 апреля, остальное без изменений.', 'Тема: RE: Заявка на плитку\nПросим вместо 6 апреля погрузить 11 апреля.', 'Тема: Уточнение\nПросим уточнить дату: погрузка переносится на 11 апреля.'):
        late = {'name': 'Re Заявка на плитку.txt' if 'Re ' in text else 'письмо.txt', 'folder': '', 'past': None, 'text': text}
        for docs in ([ask, late], [late, ask]):
            assert [sorted(n for n, _ in u['docs']) for u in pachka.lay(docs, OUR)['units']] == [sorted((ask['name'], late['name']))], text
    late['text'], late['name'] = 'Тема: Re: Заявка на плитку\nПогрузка переносится на 11 апреля.', 'в.txt'
    units = pachka.lay([other, late, ask], OUR)['units']
    assert len(units) == 2 and next(u for u in units if any(n == ask['name'] for n, _ in u['docs']))['docs'][-1][0] == 'в.txt'
