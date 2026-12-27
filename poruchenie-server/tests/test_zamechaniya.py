"""Замечания своими словами и час молчания: ошибка исправляется и запоминается, молчание не считается проверкой."""
import json
import time

import pytest

from test_app import load
from test_bot import ANNA, BORIS, chat  # noqa: F401
from test_uchyoba import answer, fill, issue, letter, memory  # noqa: F401
import bot
import pamyat
import uchyoba
import zamechaniya


def says(monkeypatch, app, *pravki, vid='ошибка'):
    """Что ответит ИИ на замечание."""
    asked = []
    monkeypatch.setattr(app.engine, 'ask', lambda model, system, user, *a: asked.append((system, user)) or {'vid': vid, 'pravki': [{'pole': k, 'znachenie': v} for k, v in pravki]})
    return asked


@pytest.fixture
def done(chat, monkeypatch):  # noqa: F811
    """Поручение, которое бот только что выдал."""
    app, tg, _ = chat
    want, files, _ = load('b')
    monkeypatch.setattr(app.engine, 'extract', lambda *a: want['fields'])
    for f in files.items():
        tg.write(ANNA, file=f, group='g')
    tg.wait(ANNA, f'документов: {len(files)}')
    tg.write(ANNA, bot.FILL)
    last = tg.wait(ANNA, 'Документы я забыл')
    assert until(lambda: app.bot.issued.items)
    return app, tg, last


def until(check):
    for _ in range(200):
        if check():
            return True
        time.sleep(0.05)
    return False


def test_bot_apologizes_corrects_and_learns(done, monkeypatch):
    app, tg, last = done
    o = next(iter(app.bot.chats[ANNA].orders.values()))
    before = o['values']['net_kg']
    asked = says(monkeypatch, app, ('net_kg', '77 000'), ('gross_kg', '99999'))
    tg.sent.clear()
    tg.write(ANNA, 'вес нетто неправильный, должно быть 77 000 кг, и брутто не тот', reply=last['id'])
    text = tg.wait(ANNA, 'Извините, это моя ошибка')['text']
    assert f'Вес нетто, кг: {before} → 77000' in text and 'Запомнил на будущее' in text
    assert 'net_kg: Вес нетто, кг. Сейчас: ' + before in asked[0][0] and 'брутто не тот' in asked[0][1]
    q = tg.wait(ANNA, 'Каким должно быть')  # значения 99999 нигде нет, ИИ его придумал
    assert q['text'].startswith('Вес брутто, кг: сейчас') and o['values']['gross_kg'] != '99999'
    tg.write(ANNA, 'не знаю')
    tg.wait(ANNA, 'не подходит, нужно число')
    tg.write(ANNA, 'должно быть 80,5 т')
    tg.wait(ANNA, '→ 80500')
    assert tg.wait(ANNA, 'Исправленное поручение')['file'].endswith('.xlsx')
    assert app.memory.past()[-1]['net_kg'] == '77000' and app.memory.past()[-1]['gross_kg'] == '80500' and 'quiet' not in app.memory.past()[-1]
    assert {f['key'] for f in app.memory.fixes} == {'net_kg', 'gross_kg'}


def test_number_from_documents_needs_a_hint_or_yes(done, monkeypatch):
    """«Вес неверный» не говорит, какой верный: число из документов ИИ может только предложить."""
    docs = [('з.txt', 'Вес брутто, кг | 63 000\nВес брутто с поддонами, кг | 64 680')]
    app, tg, last = done
    o = next(iter(app.bot.chats[ANNA].orders.values()))
    o.update(places=uchyoba.places(docs))
    says(monkeypatch, app, ('gross_kg', '64680'))
    assert zamechaniya.read(app.engine, {}, 'брутто с поддонами берите', o)[1:] == ({'gross_kg': '64680'}, {})
    tg.write(ANNA, 'вес брутто неверный', reply=last['id'])
    assert 'есть ещё 64680, строка «вес брутто с поддонами»' in tg.wait(ANNA, 'Каким должно быть')['text']
    tg.write(ANNA, 'Да')
    tg.wait(ANNA, '→ 64680')


@pytest.mark.parametrize('said, ai, want', [('нетто 60,4 тонны', '60.4', '60400'), ('нетто 60,4', '60.4', '60400'), ('нетто 60,4 т', '60400', '60400'), ('нетто 60 400 кг', '60 400', '60400'), ('нетто 60 400', '61000', None)])
def test_tons_and_kilos(said, ai, want):
    class Engine:
        def ask(self, *a):
            return {'vid': 'ошибка', 'pravki': [{'pole': 'net_kg', 'znachenie': ai}]}
    kind, change, ask = zamechaniya.read(Engine(), {}, said, {'values': {'net_kg': '61200'}, 'places': None})
    assert change.get('net_kg') == want and (want or 'net_kg' in ask)


def test_correction_can_be_undone(done, monkeypatch):
    app, tg, last = done
    o = next(iter(app.bot.chats[ANNA].orders.values()))
    before = dict(o['values'])
    says(monkeypatch, app, ('containers', '5'))
    tg.write(ANNA, 'нужно 5 контейнеров')  # не ответ на поручение: может быть и новой перевозкой
    m = tg.wait(ANNA, 'Извините')
    assert set(m['buttons']) == {bot.UNDO, bot.ANEW} and o['values']['containers'] == '5'
    tg.press(ANNA, m, bot.ANEW)
    tg.wait(ANNA, 'вернул прежнее поручение')
    assert o['values'] == before and not app.memory.orders and not app.memory.fixes and app.bot.chats[ANNA].docs[0]['text'] == 'нужно 5 контейнеров' and o['state'] == 'wait'
    tg.press(ANNA, m, bot.UNDO)
    assert until(lambda: any('отменить уже нельзя' in x for x in tg.alerts))


def test_silence_is_success_but_not_a_check(done, monkeypatch):
    app, tg, last = done
    o = next(iter(app.bot.chats[ANNA].orders.values()))
    app.bot.issued.items[o['id']]['found']['places']['status'] = 'check'
    assert not app.memory.orders and o['values']['places']
    monkeypatch.setattr(bot, 'SILENCE', 0)
    tg.wait(ANNA, 'записал как выполненное')
    assert app.memory.state()['quiet'] == 1 and not app.memory.fixes and not app.memory.scores and 'places' not in app.memory.past()[0] and app.memory.past()[0]['net_kg']
    assert len([m for m in tg.sent if 'записал как' in m['text']]) == 1
    # на другой день, после перезапуска программы
    app.bot.chats.clear()
    app.bot.issued = zamechaniya.Issued()
    says(monkeypatch, app, ('cargo', 'бумага газетная'))
    tg.write(ANNA, 'груз неверный, там бумага газетная', reply=last['id'])
    tg.wait(ANNA, 'Извините')
    assert until(lambda: app.memory.state()['quiet'] == 0 and app.memory.past()[0]['cargo'] == 'бумага газетная')
    assert [f['now'] for f in app.memory.fixes] == ['бумага газетная']
    saved = json.dumps(list(app.bot.issued.items.values()), ensure_ascii=False)
    assert all(not f['line'] for x in app.bot.issued.items.values() for f in x['found'].values()) and '"places"' not in saved.replace('"places": {"value"', '').replace('"places": "', '')


def test_old_order_by_number_without_reply(done, monkeypatch):
    app, tg, last = done
    app.bot.chats[ANNA].orders.popitem()[1]['values'].update(number='77')
    x = next(iter(app.bot.issued.items.values()))
    x['values']['number'] = '77'
    app.bot.chats.clear()
    says(monkeypatch, app, ('places', '12'))
    tg.write(ANNA, 'в поручении 77 ошибка: мест 12')
    assert 'в поручении № 77' in tg.wait(ANNA, 'Извините')['text']
    tg.write(BORIS, 'ошибка, мест должно быть 12', reply=last['id'])  # чужое поручение ему не видно
    tg.wait(BORIS, 'Записал как уточнение')


def test_thanks_and_sides(done, monkeypatch):
    app, tg, last = done
    says(monkeypatch, app, vid='верно')
    tg.write(ANNA, 'спасибо, всё хорошо')
    tg.wait(ANNA, 'всё верно')
    assert app.memory.state() | {'last': 0} == {'orders': 1, 'fixes': 0, 'last': 0, 'quiet': 0}
    says(monkeypatch, app, vid='другое')
    tg.write(ANNA, 'Завтра новая перевозка из Тобольска')
    tg.wait(ANNA, 'Записал как уточнение')
    tg.write(ANNA, 'абракадабра', reply=last['id'])
    tg.wait(ANNA, 'Не понял, что исправить')
    tg.write(ANNA, 'клиент и экспедитор перепутаны', reply=last['id'])
    tg.wait(ANNA, 'Извините, перепутал стороны')
    tg.wait(ANNA, 'Поменял')


def test_quiet_order_is_a_weak_sample(memory):  # noqa: F811
    docs = letter()
    found = fill(memory, docs, answer())
    values = {**{k: f['value'] for k, f in found.items()}, 'route': 'Тверь - Алматы'}
    memory.silent('1', {**values, 'number': '5', 'date': '01.03.2028'}, found)
    assert memory.state()['quiet'] == 1
    import um
    new = [('Письмо.txt', 'Нужна такая же перевозка: ООО «Кирпич Тест», ТОО «Дом Тест», кирпич керамический, 2 контейнера')]
    f, numbers, base = um.first({'sender_name': 'ООО «Кирпич Тест»', 'cargo': 'кирпич керамический'}, new, memory.past(), memory)
    f = um.last(f, numbers, base, new, memory.past(), memory)['fields']
    assert f['rate']['value'] == '90000' and f['rate']['status'] == 'check' and 'никто не подтвердил' in f['rate']['note']
    memory.add('2', {**values, 'number': '6', 'date': '01.02.2028', 'rate': '80000'}, found, docs)  # проверенное человеком важнее, хоть и старше
    assert pamyat.similar(found, docs, memory.past())[0]['number'] == '6'
    memory.silent('3', {**values, 'number': '6', 'date': '01.02.2028'}, found)  # молчание не заменяет проверенное
    assert memory.state() | {'last': 0} == {'orders': 2, 'fixes': memory.state()['fixes'], 'last': 0, 'quiet': 1}
    other = pamyat.Memory()
    other.clear()
    assert other.join(memory.orders, memory.fixes) == 2 and other.state()['quiet'] == 1


def test_remark_without_a_rule_reminds(memory):  # noqa: F811
    """Верного числа в документах нет: программа не знает, откуда его брать, но в похожей перевозке просит сверить. Дважды зря напомнила и забыла."""
    docs = letter()
    found = fill(memory, docs, answer())
    values = issue(memory, '1', found, docs, places='61')
    assert not memory.fixes
    memory.tell('1', ['places', 'number'], 'мест 61, считайте с добором', values)
    assert [f['key'] for f in memory.fixes] == ['places'] and 'считайте с добором' in memory.learned()['lessons'][0]['text']
    issue(memory, '1', found, docs, places='61')  # файл забрали ещё раз: замечание не пропало
    for n in '23':
        now = fill(memory, docs, answer())
        assert now['places']['value'] == '50' and now['places']['status'] == 'check' and 'считайте с добором' in now['places']['note']
        issue(memory, n, now, docs)
    assert not memory.fixes and fill(memory, docs, answer())['places']['status'] == 'ok'
    memory.tell('1', ['places'], 'мест 61', values)
    memory.undo('1')
    assert not memory.fixes and '1' not in [o['id'] for o in memory.orders]


@pytest.mark.parametrize('key, raw, want', [('net_kg', 'должно быть 43 500 кг', '43500'), ('net_kg', '43,5 тонны', '43500'), ('net_kg', '1534,567 т', '1534567'), ('rate', 'надо 90 000 руб.', '90000'), ('ready_from', 'правильно 05.02.2028', '05.02.2028'),
                                            ('places', 'не помню', None), ('cargo', 'Должен быть кирпич', 'кирпич'), ('rate', 'пусто', ''), ('gross_kg', 'это 12 или 13', None)])
def test_value(key, raw, want):
    assert zamechaniya.value(key, raw) == want


def test_admin_takes_what_was_learned(done, monkeypatch, tmp_path):
    """Админ далеко от компьютера: забирает память в чат без договоров и выключает бота, а на новом компьютере замечания к старым поручениям работают дальше."""
    import io
    import main
    import perenos
    import zipfile
    app, tg, last = done
    app.memory.add('7', {'number': '7', 'date': '01.01.2028', 'forwarder_name': 'АО «Тест»'})
    app.bot.let(BORIS, 'manager')
    tg.write(BORIS, bot.STAFF)
    tg.wait(BORIS, 'Сотрудниками управляет только админ')
    tg.write(ANNA, bot.STAFF)
    m = tg.wait(ANNA, 'Нажмите на человека')
    tg.press(ANNA, m, '💾 Прислать выученное файлом')
    file = tg.wait(ANNA, lambda m: (m['file'] or '').endswith('.zip'))
    with zipfile.ZipFile(io.BytesIO(file['data'])) as z:
        assert z.namelist() == ['perenos.json'] and tg.token not in z.read('perenos.json').decode()
    tg.write(BORIS, press=(m, 'a:0:w'))
    assert until(lambda: any('только админ' in x for x in tg.alerts))
    tg.press(ANNA, m, '⏻ Выключить бота здесь')
    assert until(lambda: 'Да, выключить' in m['buttons']) and app.bot.on
    tg.press(ANNA, m, 'Да, выключить')
    assert until(lambda: not app.bot.on) and app.bot.token
    path = tmp_path / 'выученное.zip'
    path.write_bytes(file['data'])
    (tmp_path / 'new').mkdir()
    monkeypatch.setenv('PORUCHENIE_DATA', str(tmp_path / 'new'))
    new = main.App()
    r = perenos.load(new, str(path))
    assert r['orders'] == 1 and not r['list'] and new.bot.role(ANNA) == 'admin' and [x['chat'] for x in new.bot.issued.items.values()] == [ANNA]
    monkeypatch.setattr(new.engine, 'ask', lambda *a: {'vid': 'ошибка', 'pravki': [{'pole': 'places', 'znachenie': '12'}]})
    new.bot.turn_on(tg.token)
    tg.sent.clear()
    tg.write(ANNA, 'мест должно быть 12', reply=last['id'])
    tg.wait(ANNA, '→ 12')
    new.bot.stop()
