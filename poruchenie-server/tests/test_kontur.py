import json
import os
import stat
import sys
import time

import pytest
from lxml import etree

from test_app import ROOT, load, main
from test_bot import ANNA, bot, chat  # noqa: F401
from test_epe import WHO, order

sys.path.insert(0, os.path.join(ROOT, 'tools'))
import kontur  # noqa: E402
import lozhnyj_kontur  # noqa: E402


@pytest.fixture
def fake(monkeypatch, tmp_path):
    k = lozhnyj_kontur.Kontur()
    monkeypatch.setattr(kontur, 'API', k.url)
    monkeypatch.setattr(kontur, 'LOGIN', k.url)
    monkeypatch.setenv('PORUCHENIE_DATA', str(tmp_path))
    yield k
    k.server.shutdown()


def until(test, seconds=10):
    stop = time.time() + seconds
    while not test():
        assert time.time() < stop
        time.sleep(0.05)


def connected(fake):
    k = kontur.Kontur()
    fake.answer = ''
    k.connect(fake.client, fake.secret)
    until(lambda: not k.ask)
    assert not k.problem, k.problem
    return k


def make(k, place=None, **more):
    return k.draft({} if place is None else place, order('b', **more), [], WHO, '4', '0.7')


def test_connect_once_and_stay_connected(fake, tmp_path):
    k = kontur.Kontur()
    with pytest.raises(kontur.KonturError, match='не узнал ключ'):
        k.connect(fake.client, 'другой')
    k.connect(' proba ', fake.secret)
    assert k.state()['ask'] == {'url': fake.url + '/device?user-code=BDWPHQPK', 'code': 'BDWPHQPK'} and not k.on
    time.sleep(0.5)
    assert k.ask  # человек ещё не нажал «Разрешить»
    fake.answer = ''
    until(lambda: k.on and not k.ask)
    assert k.state()['org']['inn'] == '9900001010' and fake.secret not in json.dumps(k.state()) and fake.access not in json.dumps(k.state())
    file = tmp_path / 'kontur.json'
    assert os.name == 'nt' or stat.S_IMODE(file.stat().st_mode) == 0o600
    again = kontur.Kontur()  # программу закрыли и открыли, вход остался
    assert again.on
    again.until = 0  # прошло полсуток: доступ обновляется сам, и новый ключ обновления сохраняется
    old = fake.refresh
    assert make(again)['org'] and fake.refresh != old and json.loads(file.read_text())['refresh'] == fake.refresh
    fake.access = 'отозван'
    assert make(again)['org']  # доступ отозвали раньше срока
    fake.access = fake.refresh = 'отозван'
    with pytest.raises(kontur.KonturError, match='войти заново'):
        make(again)
    assert not again.on and again.state()['key']
    again.connect()  # ключ уже сохранён, вписывать его ещё раз не нужно
    until(lambda: again.on and not again.ask)
    again.disconnect()
    assert not again.on and not any(json.loads(file.read_text()).values())


def test_refusal_and_choice_of_organization(fake):
    k = kontur.Kontur()
    fake.answer = 'access_denied'
    k.connect(fake.client, fake.secret)
    until(lambda: not k.ask)
    assert 'не разрешили' in k.problem and not k.on
    fake.mine.append(lozhnyj_kontur.org('ООО «Проба»', '9900004040', '990001044', IsTest=True))
    k = connected(fake)
    assert not k.on and [o['test'] for o in k.state()['orgs']] == [False, True]
    k.choose(k.orgs[1]['box'])
    r = make(k)
    assert k.on and 'ООО «Проба»' in r['notes'][0] and r['to'] == ''  # из тестового ящика настоящему экспедитору ничего не адресуется
    x = etree.fromstring(fake.live[0]['xml'])
    assert x.xpath('string(//СвКлнт//@ИННЮЛ)') == '9900004040' and fake.live[0]['to'] is None


def test_draft_is_created_and_replaced(fake):
    k, place = connected(fake), {}
    r = make(k, place)
    assert not r['stop'] and not r['again'] and r['org'] == 'ООО «Наша Логистика Тест»' and r['to'] == 'АО «Магистраль-Тест»'
    d, = fake.live
    assert d['from'] == fake.mine[0]['Boxes'][0]['BoxId'] and d['to'] == fake.others[0]['Boxes'][0]['BoxId'] and not d['problems']
    name = etree.fromstring(d['xml']).get('ИдФайл')
    assert name.startswith(f'ON_POREXPKLT_{fake.others[0]["FnsParticipantId"]}_{fake.mine[0]["FnsParticipantId"]}_0_')
    assert make(k, place, net_kg='78000')['again']  # исправили и нажали ещё раз: черновик один, новый
    d, = fake.live
    assert 'ВесНетто="78000"' in d['xml'].decode() and len(fake.drafts) == 2
    d['gone'] = True  # человек исправил черновик в Контуре, его правки не затираются
    with pytest.raises(kontur.KonturError, match='не тронула'):
        make(k, place)
    assert not make(k, place)['again'] and len(fake.live) == 1


def test_client_is_checked(fake):
    k = connected(fake)
    with pytest.raises(kontur.KonturError, match='клиент с ИНН 9900009090'):
        make(k, client='ООО «Чужая», ИНН 9900009090, КПП 990001099')
    assert not fake.drafts
    make(k, client='ООО «Наша Логистика Тест»')  # свой ИНН известен точно, он берётся из Контура
    assert 'ИННЮЛ="9900001010"' in fake.live[0]['xml'].decode()


def test_draft_with_gaps(fake):
    k, place = connected(fake), {}
    r = make(k, place, number='', net_kg='', contract='', forwarder_details='', forwarder_inn='', tnved='12')
    assert {'Номер поручения', 'Вес нетто, кг', 'Договор с экспедитором', 'Код ТН ВЭД «12» не подходит'} <= set(r['stop'])
    d, = fake.live
    x = etree.fromstring(d['xml'])
    assert d['problems'] and not d['to'] and not x.xpath('//@НомДок | //@ВесНетто | //ДогТрЭксп | //@КодТовНом') and x.xpath('string(//@ВесБрутто)')
    assert make(k, place)['stop'] == [] and not fake.live[0]['problems']  # всё дописали здесь, Контур проверит формат


def test_forwarder_box(fake):
    k = connected(fake)
    fake.others[0].update(Sociability='CounteragentsOnly')
    r = make(k)
    assert r['to'] == '' and any('только от контрагентов' in n for n in r['notes']) and any('Выберите получателя' in n for n in r['notes'])
    fake.others[:] = [lozhnyj_kontur.org('Старый ящик', '9900002021', '990001022', DisconnectionFromOperatorDate='01.01.2026'),
                      lozhnyj_kontur.org('Не готов', '9900002021', '990001022', ReadyForEpdStatus='NotReady'), lozhnyj_kontur.org('Готов', '9900002021', '990001022')]
    r = make(k)
    assert r['to'] == 'Готов' and any('Ящиков у экспедитора 2' in n for n in r['notes'])
    fake.others[:] = [lozhnyj_kontur.org('Другой КПП', '9900002021', '990001099', ReadyForEpdStatus='UndefinedEpdStatus')]
    r = make(k)
    assert r['to'] == 'Другой КПП' and any('уточните у экспедитора' in n for n in r['notes'])


def test_errors_are_explained(fake):
    k = connected(fake)
    find = '/GetOrganizationsByInnKpp'
    for code, text in ((402, 'не оплачен'), (403, 'право создавать документы'), (500, 'ошибкой 500')):
        fake.fail = [(code, '<b>Причина</b>', {})]
        with pytest.raises(kontur.KonturError, match=text):
            make(k)
    fake.calls.clear()
    fake.fail = [(429, '', {'Retry_After': '1'}), (400, 'Неверный ИНН', {}), (400, 'Неверный ИНН', {}), (204, '', {'Retry_After': '1'})]
    assert make(k)['to'] == '' and [c for c, _ in fake.calls] == [find, find, find, '/V3/PostMessage', '/V3/PostMessage'] and len(fake.live) == 1
    fake.server.shutdown()
    fake.server.server_close()
    with pytest.raises(kontur.KonturError, match='нет связи'):
        make(k)


def test_draft_from_chat(fake, chat, monkeypatch):  # noqa: F811
    app, tg, _ = chat
    app.kontur = connected(fake)
    want, files, _ = load('b')
    monkeypatch.setattr(app.engine, 'extract', lambda *a: want['fields'])
    tg.write(ANNA, file=next(iter(files.items())))
    tg.wait(ANNA, 'документов: 1')
    tg.write(ANNA, bot.FILL)
    text = tg.wait(ANNA, 'создан в Контуре')['text']  # черновик появляется сам, кнопку нажимать не нужно
    assert '• Номер поручения\n' in text and 'Номер поручения: 35\nПодписывает: Иванов' in text and 'раздел «Черновики»' in text and len(fake.live) == 1
    tg.write(ANNA, 'Номер поручения: 35\nПодписывает: Петров Пётр Петрович')  # исправление обновляет тот же черновик
    text = tg.wait(ANNA, 'Черновик поручения № 35 в Контуре обновлён')['text']
    d, = fake.live
    assert 'Не хватает' not in text and not d['problems'] and 'НомДок="35"' in d['xml'].decode() and len(fake.drafts) == 2
    d['gone'] = True  # в Контуре его уже исправили
    tg.write(ANNA, 'Вес нетто: 78000')
    tg.press(ANNA, tg.wait(ANNA, 'программа его не тронула') and tg.wait(ANNA, 'Документы я забыл'), bot.DRAFT)
    tg.wait(ANNA, 'Черновик поручения № 35 создан в Контуре')
    assert len(fake.live) == 1


def test_page_talks_to_kontur(fake, monkeypatch):
    app = main.App()
    app.kontur = connected(fake)
    place = {}
    app.orders = [{'id': 'x', 'state': 'ready', 'result': None, 'edit': None, 'place': place}]
    assert app.state()['kontur']['on'] and not app.state()['draft']
    assert not app.draft(place, order('b'), [], WHO, '5')['stop'] and app.signer == WHO and app.state()['draft']
    app.reset()
    assert not app.state()['draft']
    assert 'ВидТС="5"' in fake.live[0]['xml'].decode()
