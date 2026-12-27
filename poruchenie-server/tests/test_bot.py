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

    def silent(*a):
        raise main.llm.AIError('ИИ не ответил.')
    monkeypatch.setattr(app.engine, 'ask', silent)
    app.set_company(WANT['company'])
    path = tmp_path / LIST
    shutil.copyfile(os.path.join(P, LIST), path)
    app.contracts.set_path(str(path))
    monkeypatch.setattr(bot, 'WAIT', 0)
    app.bot.people, app.bot.roles = {ANNA: 'Анна', BORIS: 'Борис'}, {ANNA: 'admin', BORIS: 'admin'}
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
    text = tg.wait(ANNA, 'Не нашёл в документах: номер поручения')['text']  # спрашивает по одному, но ответить можно и сразу на всё
    assert 'дата' not in text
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
    tg.sent.clear()
    tg.press(ANNA, done, 'XML для Контура')  # документы забыты, а выданное поручение ещё можно получить
    assert 'ВесНетто="77000"' in tg.wait(ANNA, lambda m: (m['file'] or '').endswith('.xml'))['data'].decode()
    tg.write(ANNA, press=(done, 'x:00000000'))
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
    app.bot.allow(333, '', 'manager')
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


def test_questions_one_by_one(chat, monkeypatch):
    app, tg, _ = chat
    want, files, _ = load('b')
    monkeypatch.setattr(app.engine, 'extract', lambda *a: want['fields'])
    tg.write(ANNA, file=next(iter(files.items())))
    tg.wait(ANNA, 'документов: 1')
    tg.write(ANNA, bot.FILL)
    done = tg.wait(ANNA, 'Документы я забыл')
    assert 'Клиент (заказчик): ООО «Наша Логистика Тест»' in done['text'] and list(done['buttons']) == ['XML для Контура', bot.SWAP, bot.RIGHT]
    ask = tg.wait(ANNA, 'Не нашёл в документах: номер')
    assert list(ask['buttons']) == [bot.SKIP]
    next(iter(app.bot.chats[ANNA].orders.values()))['values']['cargo'] = ''
    tg.write(ANNA, 'спасибо')
    tg.wait(ANNA, 'Нужен номер')
    tg.write(ANNA, '35')
    tg.wait(ANNA, 'наименование груза')
    tg.write(ANNA, 'Картон тарный')
    tg.wait(ANNA, 'Вопросов больше нет')
    assert not ask['buttons'] and 'Ответ: 35' in ask['text']
    tg.press(ANNA, done, 'XML для Контура')
    tg.wait(ANNA, 'Кто подписывает поручение?')
    tg.write(ANNA, 'Петров Пётр Петрович')
    xml = tg.wait(ANNA, lambda m: (m['file'] or '').endswith('.xml'))['data'].decode()
    assert 'НомДок="35"' in xml and 'Фамилия="Петров"' in xml


def test_finished_file_for_partner(chat):
    """Готовое поручение в XML и договор: стороны меняются без ИИ, вопросы по одному, ответы запоминаются."""
    from test_partner import COLUMNS, FILE, US
    app, tg, _ = chat
    app.set_company(US)
    monkey = {'Договор.txt': COLUMNS.encode(), 'Поручение.xml': FILE}
    for n, d in monkey.items():
        tg.write(ANNA, file=(n, d), group='g1')
    assert f'нажмите «{bot.PARTNER}»' in tg.wait(ANNA, 'документов: 2')['text']
    tg.write(ANNA, bot.PARTNER)
    assert 'Клиент (заказчик): ПАО «Полимер Тест»\nЭкспедитор: ООО "Наша Логистика Тест"' in tg.wait(ANNA, 'взял из готового файла')['text']
    ask = tg.wait(ANNA, 'Вес партии')
    tg.press(ANNA, ask, '64 500 кг')
    tg.press(ANNA, tg.wait(ANNA, 'похоже на опечатку'), 'Исправить')
    tg.press(ANNA, tg.wait(ANNA, 'Договор продлён?'), 'Да, продлён')
    tg.wait(ANNA, 'идентификатор в ЭДО')
    tg.write(ANNA, '2BM-1234567890-1')
    tg.wait(ANNA, 'Не похоже на идентификатор')
    tg.write(ANNA, '2BM-9900083831-990001033-202001010000000000001')
    file = tg.wait(ANNA, lambda m: (m['file'] or '').endswith('.xml'))
    assert file['file'] in tg.wait(ANNA, 'Telegram сократил имя файла')['text']
    xml = file['data'].decode()
    assert '_2BM-9900083831-990001033-202001010000000000001_0_' in file['file'] and 'ВесБрутто="64500"' in xml and 'ПодпИнфКлнт' not in xml
    assert xml.index('9900083831', xml.index('<СвКлнт')) < xml.index('<СвЭксп') and 'Отправьте файл партнёру' in tg.wait(ANNA, 'Проверьте в файле')['text']
    tg.write(ANNA, press=(ask, 'q:' + next(iter(app.bot.chats[ANNA].orders)) + ':0'))  # старый вопрос второй раз не срабатывает
    tg.sent.clear()
    for n, d in monkey.items():
        tg.write(ANNA, file=(n, d), group='g2')
    tg.write(ANNA, bot.FILL)  # по договору видно, что экспедитор мы: кнопка не важна
    tg.press(ANNA, tg.wait(ANNA, 'Вес партии'), bot.ENOUGH)
    assert 'ВесБрутто="11700"' in tg.wait(ANNA, lambda m: (m['file'] or '').endswith('.xml'))['data'].decode() and any('уже ответили' in x for x in tg.alerts)
    assert not app.memory.fixes


def test_order_for_partner_from_documents(chat, monkeypatch):
    from test_partner import AI, ASK, US
    app, tg, _ = chat
    app.set_company(US)
    monkeypatch.setattr(app.engine, 'extract', lambda model, docs, company, *a, **k: dict(AI) if len(a) < 4 else {})
    tg.write(ANNA, file=('Заявка.txt', ASK.encode()))
    tg.wait(ANNA, 'документов: 1')
    tg.write(ANNA, 'Заказчик: ООО «Другой Партнёр Тест», ИНН 9900083831')
    tg.wait(ANNA, 'Записал')
    tg.write(ANNA, bot.PARTNER)
    done = tg.wait(ANNA, 'Документы я забыл')
    assert 'Клиент (заказчик): ООО «Другой Партнёр Тест»\nЭкспедитор: ООО «Наша Логистика Тест»' in done['text'] and list(done['buttons'])[0] == bot.FOR
    tg.wait(ANNA, 'нет реквизитов экспедитора')
    tg.write(ANNA, 'ООО «Наша Логистика Тест», ИНН 9900001010, КПП 990001011, адрес: 000001, г. Москва, ул. Примерная, д. 10')
    tg.wait(ANNA, 'номер поручения')
    tg.press(ANNA, done, bot.SWAP)
    back = tg.wait(ANNA, 'Поменял')
    assert 'Клиент (заказчик): ООО «Наша Логистика Тест»\nЭкспедитор: ООО «Другой Партнёр Тест»' in back['text'] and list(back['buttons'])[0] == bot.XML
    tg.write(ANNA, bot.PARTNER)  # документов уже нет, но поручение готово: нужен файл для партнёра
    tg.wait(ANNA, lambda m: m['id'] > back['id'] and 'Клиент (заказчик): ООО «Другой' in m['text'])
    tg.wait(ANNA, lambda m: m['id'] > back['id'] and 'номер поручения' in m['text'])
    tg.write(ANNA, 'Номер поручения: 12\nДата поручения: 02.03.2028')
    tg.press(ANNA, tg.wait(ANNA, 'идентификатор в ЭДО'), 'Не знаю, поставить временный')
    xml = tg.wait(ANNA, lambda m: (m['file'] or '').endswith('.xml'))['data'].decode()
    assert 'НомДок="12"' in xml and 'ПодпИнфКлнт' not in xml and not app.memory.fixes
    tg.write(ANNA, file=('Заявка.txt', ASK.encode()))  # свои реквизиты второй раз не спрашивает
    tg.wait(ANNA, 'документов: 1')
    tg.write(ANNA, 'Заказчик: ООО «Другой Партнёр Тест», ИНН 9900083831')
    tg.sent.clear()
    tg.write(ANNA, bot.PARTNER)
    tg.wait(ANNA, 'идентификатор в ЭДО')
    assert not any('нет реквизитов экспедитора' in m['text'] for m in tg.sent)


def test_partner_from_our_own_request(chat, monkeypatch):
    """В пачке договор и с заказчиком, и с нашим экспедитором. Файл для партнёра: клиент в нём наш заказчик. Без договора с заказчиком стороны просто меняются."""
    app, tg, _ = chat
    want, files, _ = load('b')
    monkeypatch.setattr(app.engine, 'extract', lambda *a: want['fields'])
    for n, d in files.items():
        tg.write(ANNA, file=(n, d), group='g1')
    tg.wait(ANNA, f'документов: {len(files)}')
    tg.write(ANNA, bot.PARTNER)
    done = tg.wait(ANNA, 'Документы я забыл')
    assert 'Клиент (заказчик): ООО «Северный Картон Тест»\nЭкспедитор: ООО «Наша Логистика Тест»' in done['text'] and list(done['buttons'])[0] == bot.FOR
    tg.wait(ANNA, 'номер поручения')
    tg.write(ANNA, bot.RESET)
    tg.wait(ANNA, 'Забыл всё')
    tg.sent.clear()
    name = next(n for n in files if n.startswith('3-'))
    tg.write(ANNA, file=(name, files[name]))
    tg.wait(ANNA, 'документов: 1')
    tg.write(ANNA, bot.PARTNER)
    assert 'Клиент (заказчик): АО «Магистраль-Тест»\nЭкспедитор: ООО «Наша Логистика Тест»' in tg.wait(ANNA, 'Документы я забыл')['text']


def test_accountant_finds_documents(chat, tmp_path, monkeypatch):
    app, tg, path = chat
    share, closed = tmp_path / 'share', tmp_path / 'closed'
    share.mkdir(), closed.mkdir()
    for folder, n, text in ((share, 'scan1.txt', 'АКТ № 7 от 05.10.2026\nИсполнитель: ООО «Дельта Трейд Тест»\nхранение контейнеров, услуги оказаны полностью и в срок'), (share, 'x2.txt', 'АКТ № 9 от 05.11.2026\nИсполнитель: ООО «Дельта Трейд Тест»\nперевозка контейнеров, услуги оказаны полностью и в срок'),
                            (closed, 'secret.txt', 'АКТ № 8 от 07.10.2026\nИсполнитель: ООО «Дельта Трейд Тест»\nзакрытая папка, услуги оказаны полностью и в срок')):
        (folder / n).write_text(text, encoding='utf-8')
    for folder in (share, closed):
        app.search.add(str(folder))
    stop = time.time() + 15
    while app.search.state()['read'] < 3 and time.time() < stop:
        time.sleep(0.05)
    app.bot.let(ANNA, 'manager')
    app.bot.let(BORIS, 'manager', True)
    tg.write(BORIS, '/start')
    assert bot.FIND not in tg.wait(BORIS, 'Пришлите документы')['text'] and app.bot.state()['people'][1]['role'] == 'manager'  # поиска у менеджера нет
    app.bot.let(BORIS, 'lawyer')
    tg.wait(BORIS, 'какой документ нужен')
    tg.write(BORIS, 'акт дельта трейд')
    tg.wait(BORIS, 'ещё не отмечены')
    app.search.share(str(share), 'accountant', True)
    tg.sent.clear()
    tg.write(BORIS, 'акт дельта трейд')
    tg.wait(BORIS, 'ещё не отмечены')  # папка открыта бухгалтеру, а не юристу
    app.search.share(str(share), 'lawyer', True)
    monkeypatch.setattr(app.engine, 'ask', lambda *a: {'ru': 'Дельта Трейд', 'en': '', 'sound': '', 'words': ''})
    tg.write(BORIS, 'акт дельта трейд 05.10.2026')
    listed = tg.wait(BORIS, 'Вот что нашлось')
    assert 'scan1.txt' in listed['text'] and 'secret' not in listed['text'] and list(listed['buttons']) == ['1', '2']
    tg.press(BORIS, listed, '1')
    assert 'АКТ № 7' in tg.wait(BORIS, lambda m: m['file'])['data'].decode()
    tg.write(BORIS, 'акт Triangle Commerce за ноябрь')
    other = tg.wait(BORIS, 'может называться «Дельта Трейд»')
    assert '№ 9' in other['text'] and '№ 7' not in other['text'] and 'secret' not in other['text']
    tg.write(BORIS, 'все акты дельта трейд')
    assert tg.wait(BORIS, 'Подходящих документов: 2')['text'].index('№ 9') < tg.wait(BORIS, 'Подходящих документов: 2')['text'].index('№ 7')
    hidden = next(x['id'] for x in app.search.index.find('закрытая папка', 5) if 'secret' in x['name'])
    tg.sent.clear()
    tg.write(BORIS, press=(listed, f'f:{hidden}'))  # номер чужого файла не поможет
    tg.wait(BORIS, 'в поиске уже нет')
    for other in (bot.GET, bot.FILL):  # список договоров и поручения бухгалтеру не отдаются
        tg.write(BORIS, other)
    tg.write(BORIS, file=('а.txt', b'1'))
    tg.wait(BORIS, 'включён поиск документов')
    tg.write(ANNA, press=(listed, f'f:{hidden}'))  # у Анны поиска нет
    time.sleep(0.5)
    assert bot.CLOSED['find'] in tg.alerts and not any(m['file'] for m in tg.sent)
    app.bot.let(ANNA, 'accountant')
    tg.write(ANNA, bot.FIND)
    tg.write(ANNA, 'акт дельта трейд')
    tg.wait(ANNA, 'Вот что нашлось')
    tg.write(ANNA, file=('а.txt', 'Груз: бумага'.encode()))
    tg.wait(ANNA, 'документов: 1')
    tg.write(ANNA, 'это уточнение')
    tg.wait(ANNA, 'Записал')
    app.search.remove(str(share))
    assert not app.search.shared and main.App().bot.roles == {BORIS: 'lawyer', ANNA: 'accountant'}


def test_contract_list_only_for_clerk_and_admin(chat, tmp_path):
    app, tg, path = chat
    app.bot.let(BORIS, 'manager', True)
    menu = tg.wait(BORIS, 'Доступ изменился')
    names = lambda role: [r[0]['text'] for r in bot.keys(bot.ROLES[role][1])['keyboard']]
    assert 'менеджер контейнеров' in menu['text'] and bot.LIST not in menu['text'] and bot.GET not in menu['text'] and bot.FILL in menu['text']
    assert names('manager') == [bot.FILL, bot.PARTNER, bot.RESET] and names('clerk') == [bot.LIST, bot.GET, bot.RESET] and names('accountant') == [bot.FIND, bot.FILL, bot.PARTNER, bot.RESET]
    assert names('lawyer') == [bot.FIND] and [r[0]['text'] for r in bot.keys(app.bot.may(ANNA))['keyboard']] == [bot.FIND, bot.FILL, bot.PARTNER, bot.LIST, bot.GET, bot.RESET, bot.STAFF] and 'keyboard' not in bot.keys(set())
    tg.write(BORIS, file=('Договор.txt', 'ДОГОВОР № 5'.encode()))
    tg.wait(BORIS, 'документов: 1')
    before = path.read_bytes()
    for text, why in ((bot.LIST, 'list'), (bot.GET, 'get'), ('пополнить список договоров', 'list'), ('список', 'get')):  # старая кнопка и то же словами
        tg.sent.clear()
        tg.write(BORIS, text)
        tg.wait(BORIS, bot.CLOSED[why])
    tg.write(BORIS, press=(menu, 'w:1'))
    alert(tg, bot.CLOSED['list'])
    assert not any(m['file'] for m in tg.sent) and path.read_bytes() == before
    app.search.add(str(path.parent))
    app.search.share(str(path.parent), 'accountant', True)  # сам файл списка поиском тоже не достать
    stop = time.time() + 15
    while not app.search.state()['read'] and time.time() < stop:
        time.sleep(0.05)
    book = next(i for i, p in app.search.index.db.execute('SELECT id, path FROM files') if p == str(path))
    app.bot.let(BORIS, 'accountant')
    tg.sent.clear()
    tg.write(BORIS, press=(menu, f'f:{book}'))
    tg.wait(BORIS, bot.CLOSED['get'])
    app.bot.let(BORIS, 'clerk')
    tg.wait(BORIS, 'делопроизводитель')
    tg.sent.clear()
    tg.write(BORIS, bot.GET)
    assert tg.wait(BORIS, lambda m: m['file'])['data'] == before
    for text, why in ((bot.FILL, 'order'), (bot.PARTNER, 'order'), (bot.FIND, 'find')):
        tg.write(BORIS, text)
        tg.wait(BORIS, bot.CLOSED[why])
    for data, why in (('x:1', 'order'), ('q:1:s', 'order'), ('b:1:r:0', 'order'), (f'f:{book}', 'find')):
        tg.alerts.clear()
        tg.write(BORIS, press=(menu, data))
        alert(tg, bot.CLOSED[why])


def alert(tg, text):
    stop = time.time() + 5
    while text not in tg.alerts and time.time() < stop:
        time.sleep(0.05)
    assert text in tg.alerts


def test_admin_gives_functions_to_one_person(chat, tmp_path, monkeypatch):
    app, tg, path = chat
    app.bot.let(BORIS, 'manager', True)
    for name in ('Счета', 'Кадры'):
        (tmp_path / name).mkdir()
        app.search.add(str(tmp_path / name))
    names = lambda: [r[0]['text'] for r in bot.keys(app.bot.may(BORIS))['keyboard']]
    tg.write(BORIS, bot.STAFF)  # не админ
    tg.wait(BORIS, bot.CLOSED['staff'])
    tg.write(ANNA, bot.STAFF)
    menu = tg.wait(ANNA, 'Сотрудники.')
    tg.write(BORIS, press=(menu, f'a:{BORIS}:f:list:1'))
    alert(tg, bot.CLOSED['staff'])
    assert 'list' not in app.bot.may(BORIS)

    def press(data, done):
        tg.write(ANNA, press=(menu, data))
        stop = time.time() + 5
        while not done() and time.time() < stop:
            time.sleep(0.02)
        assert done(), data
    press(f'a:{BORIS}:f:get:1', lambda: 'get' in app.bot.may(BORIS))
    tg.write(BORIS, bot.GET)
    assert tg.wait(BORIS, lambda m: m['file'])['data'] == path.read_bytes()
    press(f'a:{BORIS}:f:find:1', lambda: 'find' in app.bot.may(BORIS))
    assert not app.bot.folders(BORIS) and names() == [bot.FIND, bot.FILL, bot.PARTNER, bot.GET, bot.RESET]
    press(f'a:{BORIS}:d:{bot.mark(str(tmp_path / "Счета"))}:1', lambda: app.bot.folders(BORIS) == [str(tmp_path / 'Счета')])
    assert main.App().bot.may(BORIS) == {'order', 'get', 'find'} and main.App().bot.folders(BORIS) == [str(tmp_path / 'Счета')]
    press(f'a:{BORIS}:f:order:0', lambda: 'order' not in app.bot.may(BORIS))  # действует сразу
    tg.write(BORIS, bot.FILL)
    tg.wait(BORIS, bot.CLOSED['order'])
    app.search.remove(str(tmp_path / 'Счета'))
    app.bot.closed_folder(str(tmp_path / 'Счета'))
    app.search.add(str(tmp_path / 'Счета'))
    assert not app.bot.folders(BORIS)
    tg.alerts.clear()
    for data in (f'a:{ANNA}:f:order:0', f'a:{ANNA}:u:1', f'a:{ANNA}:r:clerk'):  # себя админ не отключит
        tg.write(ANNA, press=(menu, data))
    stop = time.time() + 5
    while len(tg.alerts) < 3 and time.time() < stop:
        time.sleep(0.02)
    assert len(tg.alerts) == 3 and app.bot.may(ANNA) == {*bot.WHAT, 'staff'}
    press(f'a:{BORIS}:r:lawyer', lambda: app.bot.may(BORIS) == {'find'} and BORIS not in app.bot.own)  # вид сбрасывает отдельные изменения
    tg.write(777, 'пустите')
    stop = time.time() + 5
    while 777 not in app.bot.asks and time.time() < stop:
        time.sleep(0.02)
    press('a:777:r:clerk', lambda: app.bot.may(777) == {'list', 'get'})
    press(f'a:{BORIS}:u:1', lambda: BORIS not in app.bot.people)
    assert not app.bot.may(BORIS)


def test_one_admin_and_old_settings(tmp_path, monkeypatch):
    monkeypatch.setenv('PORUCHENIE_DATA', str(tmp_path))
    for saved, want in (({'people': {'1': 'А'}}, {1: 'admin'}), ({'people': {'1': 'А', '2': 'Б', '3': 'В'}, 'rights': {'2': 'find', '3': 'all'}}, {1: 'manager', 2: 'lawyer', 3: 'accountant'})):
        (tmp_path / 'bot.json').write_text(json.dumps(saved), encoding='utf-8')
        b = main.App().bot
        assert b.roles == want
    b.let(1, 'admin')
    for bad in ((2, 'admin'), (2, ''), (9, 'clerk'), (1, 'clerk')):
        with pytest.raises(bot.BotError):
            b.let(*bad)
    with pytest.raises(bot.BotError):
        b.allow(4, 'Г', '')
    assert 4 not in b.people and main.App().bot.roles == {1: 'admin', 2: 'lawyer', 3: 'accountant'}
    b.join({'5': 'Д', '6': 'Е', '1': 'Чужой'}, {'5': 'admin', '6': 'clerk', '1': 'clerk'}, {'6': {'get': False, 'чужое': True}, '1': {'find': False}})
    assert b.may(6) == {'list'} and b.may(1) == {*bot.WHAT, 'staff'}
    assert b.roles == {1: 'admin', 2: 'lawyer', 3: 'accountant', 5: 'manager', 6: 'clerk'} and b.people[1] == 'А'
    (tmp_path / 'share').mkdir()
    (tmp_path / 'poisk.json').write_text(json.dumps({'folders': [str(tmp_path / 'share')], 'telegram': [str(tmp_path / 'share')]}), encoding='utf-8')
    s = main.App().search
    assert all(s.folders(r) == [str(tmp_path / 'share')] for r in ('accountant', 'lawyer', 'admin')) and not s.folders('manager') and not s.folders('clerk')
    s.share(str(tmp_path / 'share'), 'lawyer', False)
    assert not s.folders('lawyer') and s.folders('admin')


def test_strange_failure_does_not_silence_the_bot(chat, monkeypatch):
    app, tg, _ = chat
    was, broken = app.bot._update, []

    def update(t, u):
        if not broken:
            broken.append(u)
            raise RuntimeError('слова из документа')
        return was(t, u)
    monkeypatch.setattr(app.bot, '_update', update)
    tg.write(ANNA, 'раз')
    tg.write(ANNA, '/start')
    assert tg.wait(ANNA, 'Пришлите документы') and broken
    assert 'RuntimeError' in bot.zhurnal.read() and 'слова' not in bot.zhurnal.read()
