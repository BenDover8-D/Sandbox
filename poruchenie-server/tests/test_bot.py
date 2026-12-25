import io
import json
import os
import shutil
import stat
import sys
import threading
import time

import openpyxl
import pytest

from test_app import ROOT, archive, load, main
from test_spisok import LIST, P, WANT, raw

sys.path.insert(0, os.path.join(ROOT, 'tools'))
import bot  # noqa: E402
import lozhnyj_telegram  # noqa: E402

ANNA, BORIS = 111111, 222222


@pytest.fixture
def chat(monkeypatch, tmp_path):
    tg = lozhnyj_telegram.Telegram()
    monkeypatch.setattr(bot, 'API', tg.url)
    monkeypatch.setenv('PORUCHENIE_DATA', str(tmp_path))
    monkeypatch.setattr(main.llm, 'find_model', lambda: {'title': 'x'})
    app = main.App()
    app.set_company(WANT['company'])
    path = tmp_path / LIST
    shutil.copyfile(os.path.join(P, LIST), path)
    app.contracts.set_path(str(path))
    app.bot.people = {ANNA: 'Анна', BORIS: 'Борис'}
    app.bot.turn_on(tg.token)
    yield app, tg, path
    app.bot.stop()
    tg.server.shutdown()


def test_order_in_chat(chat, monkeypatch):
    app, tg, _ = chat
    want, files, _ = load('b')
    asked = []
    monkeypatch.setattr(app.engine, 'extract', lambda model, docs, *a: asked.append([n for n, _ in docs]) or want['fields'])
    tg.write(ANNA, '/start')
    assert bot.FILL in tg.wait(ANNA, 'Пришлите документы')['text']
    tg.write(ANNA, bot.FILL)
    tg.wait(ANNA, 'Сначала пришлите')
    for n, d in files.items():
        tg.write(ANNA, file=(n, d), group='g1')
    tg.wait(ANNA, f'документов: {len(files)}')
    assert len([m for m in tg.sent if 'Прочитал' in m['text']]) == 1  # один ответ на пачку файлов
    tg.write(ANNA, 'Поручение № 35 от 24.12.2026')
    tg.write(ANNA, bot.FILL)
    text = tg.wait(ANNA, 'Документы я забыл')['text']
    assert '• Страна грузоотправителя: Россия\n   по адресу: Архангельская область' in text.split('Додумал сам:')[1] and 'пункта назначения' in text and asked == [[*files, f'Уточнение сотрудника {len(files) + 1}']]
    ws = openpyxl.load_workbook(io.BytesIO(tg.wait(ANNA, lambda m: m['file'])['data'])).active
    assert any('Магистраль-Тест' in str(c.value) for r in ws for c in r) and not app.bot.chats[ANNA].docs


def test_archive_in_chat(chat, monkeypatch):
    app, tg, _ = chat
    want, files, _ = load('b')
    monkeypatch.setattr(app.engine, 'extract', lambda *a: want['fields'])
    zipped = archive({('Заявка 118/' + n).encode('cp866'): d for n, d in files.items()} | {'акт.doc'.encode('cp866'): b'1'})
    tg.write(ANNA, file=('Перевозка.zip', zipped))
    text = tg.wait(ANNA, f'документов: {len(files)}')['text']
    assert text.count('папка «Заявка 118»') == len(files) and 'Не прочитал:\n• акт.doc: файл не открывается' in text
    tg.write(ANNA, bot.FILL)
    tg.wait(ANNA, 'Документы я забыл')
    tg.write(ANNA, file=('x.zip', archive({b'x.txt': b'1'}, flag=1)))
    tg.wait(ANNA, 'закрыт паролем')
    tg.write(ANNA, file=('большой.zip', bytes(bot.MAX_FILE + 1)))
    assert 'Разделите архив на части или загрузите прямо в программу' in tg.wait(ANNA, 'больше 20 МБ')['text']


def test_order_goes_to_kontur(chat, monkeypatch):
    app, tg, _ = chat
    want, files, _ = load('b')
    monkeypatch.setattr(app.engine, 'extract', lambda *a: want['fields'])
    tg.write(ANNA, file=next(iter(files.items())))
    tg.wait(ANNA, 'документов: 1')
    tg.write(ANNA, bot.FILL)
    done = tg.wait(ANNA, 'Документы я забыл')
    tg.press(ANNA, done, 'XML для Контура')
    assert all(x in tg.wait(ANNA, 'Не хватает')['text'] for x in ('• Номер поручения\n', '• Кто подписывает', 'Номер поручения: 35\nПодписывает: Иванов'))
    tg.write(ANNA, 'Номер поручения: 35\nДата поручения: 24.12.2026\n\nПодписывает: Петров Пётр Петрович')
    file = tg.wait(ANNA, lambda m: (m['file'] or '').endswith('.xml'))
    assert file['file'].startswith('ON_POREXPKLT_') and 'НомДок="35"' in file['data'].decode() and 'Фамилия="Петров"' in file['data'].decode()
    assert 'подписывает Петров Пётр Петрович' in file['text'] and 'Загрузить XML' in tg.wait(ANNA, 'Проверьте в файле')['text']
    tg.sent.clear()
    tg.write(ANNA, 'Вес нетто: 77 000 кг')  # после первого файла исправление сразу даёт новый
    assert 'ВесНетто="77000"' in tg.wait(ANNA, lambda m: m['file'])['data'].decode()
    tg.write(ANNA, 'Груз: бумага')
    tg.wait(ANNA, 'Не понял, что исправить')
    tg.write(ANNA, 'Дата поручения: завтра')
    tg.wait(ANNA, 'не подходит, нужна дата')
    tg.write(ANNA, bot.RESET)
    tg.wait(ANNA, 'Забыл всё')
    tg.press(ANNA, done, 'XML для Контура')
    for _ in range(100):
        if any(tg.alerts):
            break
        time.sleep(0.05)
    assert 'уже забыл' in tg.alerts[-1]


def test_excel_with_corrections(chat, monkeypatch):
    app, tg, _ = chat
    want, files, _ = load('b')
    monkeypatch.setattr(app.engine, 'extract', lambda *a: want['fields'])
    tg.write(ANNA, file=next(iter(files.items())))
    tg.wait(ANNA, 'документов: 1')
    tg.write(ANNA, bot.FILL)
    tg.wait(ANNA, 'Документы я забыл')
    tg.sent.clear()
    tg.write(ANNA, 'Номер поручения: 35/А')
    tg.press(ANNA, tg.wait(ANNA, 'Исправил'), 'Excel с исправлениями')
    file = tg.wait(ANNA, lambda m: m['file'])
    rows = {r[0].value: [c.value for c in r[1:]] for r in openpyxl.load_workbook(io.BytesIO(file['data'])).active.iter_rows(min_row=3)}
    assert file['file'] == 'Поручение 35_А.xlsx' and rows['Номер поручения'] == ['35/А', 'исправлено человеком'] and app.memory.past()[0]['number'] == '35/А'


def test_past_order_is_the_base(chat, monkeypatch):
    """Прислали прошлое поручение и короткое письмо: стороны, договор и коды берутся из поручения."""
    app, tg, _ = chat
    asked = []
    monkeypatch.setattr(app.engine, 'extract', lambda model, docs, *a: asked.append(docs) or {'containers': '2'} if len(a) < 4 else {})
    with open(os.path.join(ROOT, 'primer', 'proshlye', 'Поручение 41.pdf'), 'rb') as f:
        tg.write(ANNA, file=('Поручение 41.pdf', f.read()))
    tg.wait(ANNA, 'прошлое поручение, возьму его за основу')
    tg.write(ANNA, 'Такая же перевозка, 2 контейнера, груз готов 25.01.2027')
    tg.write(ANNA, bot.FILL)
    done = tg.wait(ANNA, 'Документы я забыл')
    assert 'Взял из прошлого раза, похожее поручение № 41 от 20.11.2026' in done['text'] and '• ИНН экспедитора: 9900002021' in done['text'] and '• Вес нетто, кг: 52000' in done['text']
    assert len(asked[0]) == 1 and asked[0][0][1].startswith('Такая же')
    tg.press(ANNA, done, 'Всё верно, запомнить')
    tg.wait(ANNA, 'Запомнил')
    assert [p['number'] for p in app.memory.past()] == ['41', '42']


def test_contract_in_chat(chat, monkeypatch):
    app, tg, path = chat
    monkeypatch.setattr(app.engine, 'ask', lambda model, system, user, fields, progress, cancelled: {**WANT['contracts']['1-dogovor.docx'], 'kind': 'договор'})
    for n in ('1-list-soglasovaniya.pdf', '1-dogovor.docx'):
        tg.write(ANNA, file=(n, raw(n)))
    tg.write(ANNA, bot.LIST)
    row = tg.wait(ANNA, 'Новая строка № 6')
    assert 'АО «Магистраль-Тест»' in row['text'] and 'согласован' in row['text'] and '1-dogovor.docx' in row['text'] and list(row['buttons']) == ['Записать в список', 'Не записывать']
    before = path.read_bytes()
    tg.write(ANNA, 'спасибо')
    tg.wait(ANNA, 'Не понял')
    tg.write(ANNA, 'Номер: МТ-119/26\nСтатус: одобрено')
    tg.wait(ANNA, 'Статус может быть таким')
    tg.write(ANNA, 'Номер: МТ-119/26\nСрок действия: до 31.12.2028')
    new = tg.wait(ANNA, lambda m: 'МТ-119/26' in m['text'] and m['buttons'])
    assert 'до 31.12.2028' in new['text'] and not row['buttons'] and path.read_bytes() == before and not (path.parent / 'Договоры').exists()
    tg.press(ANNA, new, 'Записать в список')
    done = tg.wait(ANNA, '✅ Добавлена строка № 6')
    assert done['id'] == new['id'] and app.contracts.table.rows[8]['number'] == 'МТ-119/26' and app.contracts.table.rows[8]['sheet'] == '+'
    assert sorted(os.listdir(path.parent / 'Договоры' / 'АО Магистраль-Тест, МТ-119-26 от 14.12.2026')) == ['1-dogovor.docx', '1-list-soglasovaniya.pdf']
    tg.write(ANNA, press=(new, 'w:1'))  # второе нажатие ничего не меняет
    time.sleep(0.5)
    assert tg.alerts[-1].startswith('Эта строка уже записана') and len(app.contracts.table.rows) == 6
    tg.write(ANNA, bot.GET)
    got = tg.wait(ANNA, 'Договоров в списке: 6')
    assert got['file'] == LIST and got['data'] == path.read_bytes()


def test_existing_row_is_completed(chat):
    app, tg, path = chat
    tg.write(ANNA, file=('3.pdf', raw('3-list-ne-soglasovan.pdf')))
    tg.write(ANNA, bot.LIST)
    row = tg.wait(ANNA, 'Дополнит строку № 4')
    assert 'Вернуть контрагенту' in row['text'] and 'Это другой договор, нужна новая строка' in row['buttons']
    tg.press(ANNA, row, 'Это другой договор, нужна новая строка')
    tg.wait(ANNA, 'Новая строка № 6')
    tg.press(ANNA, row, 'Это строка № 4, дополнить её')
    tg.wait(ANNA, 'Дополнит строку № 4')
    tg.write(BORIS, file=('тот же.pdf', raw('3-list-ne-soglasovan.pdf')))
    tg.write(BORIS, bot.LIST)
    his = tg.wait(BORIS, 'Дополнит строку № 4')
    tg.press(ANNA, row, 'Дополнить строку в списке')
    tg.wait(ANNA, '✅ Дополнена строка № 4')
    tg.press(BORIS, his, 'Дополнить строку в списке')  # строку уже изменила Анна: Борис видит свежую и решает заново
    tg.wait(BORIS, 'кто-то изменил')
    again = tg.wait(BORIS, 'Дополнит строку № 4')
    assert again['id'] != his['id']
    tg.press(BORIS, again, 'Не записывать')
    tg.wait(BORIS, 'Не записано')
    assert app.contracts.table.rows[6]['status'] == 'не согласован' and not app.bot.chats[BORIS].rows.raw


def test_strangers_get_no_answer(chat):
    app, tg, path = chat
    tg.write(333, '/start')
    tg.write(ANNA, '/start', chat='group')
    tg.write(333, bot.GET)
    tg.write(BORIS, '/start')
    tg.wait(BORIS, 'Пришлите документы')
    assert {m['chat'] for m in tg.sent} == {BORIS} and app.bot.state()['asks'] == [{'id': 333, 'name': 'Сотрудник 333'}]
    app.bot.allow(333, '')
    tg.wait(333, 'Вам открыли доступ')
    app.bot.remove(BORIS)
    count = len(tg.sent)
    tg.write(BORIS, bot.GET)
    tg.write(333, 'привет')
    tg.wait(333, 'Записал')
    assert len(tg.sent) == count + 1 and main.App().bot.people == {ANNA: 'Анна', 333: 'Сотрудник 333'}


def test_everyone_waits_for_own_turn(chat, monkeypatch):
    app, tg, _ = chat
    want, files, _ = load('b')
    go, asked = threading.Event(), []
    monkeypatch.setattr(app.engine, 'extract', lambda model, docs, *a: {} if len(a) > 3 else asked.append([n for n, _ in docs]) or go.wait(10) and want['fields'])
    (a, da), (b, db) = list(files.items())[:2]
    tg.write(ANNA, file=(a, da))
    tg.write(ANNA, bot.FILL)
    tg.wait(ANNA, 'Заполняю')
    tg.write(BORIS, file=(b, db))
    tg.write(BORIS, bot.FILL)
    tg.wait(BORIS, 'в очереди: 1')
    assert asked == [[a]]
    go.set()
    tg.wait(ANNA, 'Документы я забыл')
    tg.wait(BORIS, 'Документы я забыл')
    assert asked == [[a], [b]]  # каждому только по его документам


def test_old_documents_are_forgotten(chat, monkeypatch):
    app, tg, _ = chat
    tg.write(ANNA, 'заметка')
    tg.wait(ANNA, 'Записал')
    monkeypatch.setattr(bot, 'FORGET_SECONDS', 0)
    tg.wait(ANNA, 'я забыл')
    assert not app.bot.chats


def test_token(chat, tmp_path):
    app, tg, _ = chat
    assert tg.token not in json.dumps(app.state()) and json.load(open(tmp_path / 'bot.json'))['token'] == tg.token
    assert os.name == 'nt' or stat.S_IMODE(os.stat(tmp_path / 'bot.json').st_mode) == 0o600
    for wrong, text in (('абв', 'не похоже на токен'), ('1' * 9 + ':' + 'B' * 35, 'не принял токен')):
        with pytest.raises(bot.BotError, match=text):
            app.bot.turn_on(wrong)
    tg.webhook = 'https://example.org/hook'
    with pytest.raises(bot.BotError, match='другой сервер'):
        app.bot.turn_on('')
    tg.fail = 409, "Conflict: can't use getUpdates method while webhook is active"
    stop = time.time() + 10
    while not app.bot.state()['problem'] and time.time() < stop:
        time.sleep(0.1)
    assert 'другой сервер' in app.bot.state()['problem'] and app.bot.on
    tg.fail = 401, 'Unauthorized'
    while app.bot.on and time.time() < stop:
        time.sleep(0.1)
    assert not app.bot.on and 'новый из @BotFather' in app.bot.state()['problem']
    tg.fail, tg.webhook = None, ''
    app.bot.turn_on('')
    assert app.bot.on and main.App().bot.on
    app.bot.turn_off(True)
    assert not app.bot.state()['token'] and tg.token not in open(tmp_path / 'bot.json').read()
