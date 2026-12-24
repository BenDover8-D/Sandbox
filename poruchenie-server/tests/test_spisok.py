import io
import json
import os
import shutil
import time
import urllib.parse
import zipfile

import openpyxl
import pytest

from test_app import ROOT, llm, main, reader, server  # noqa: F401
import dogovor
import spisok

P = os.path.join(ROOT, 'primer', 'spisok')
WANT = json.load(open(os.path.join(P, 'otvet.json'), encoding='utf-8'))
raw = lambda n: open(os.path.join(P, n), 'rb').read()
LIST = 'Список договоров.xlsx'
NEW = {'partner': 'АО «Магистраль-Тест»', 'number': 'МТ-118/26', 'date': '14.12.2026', 'title': 'Договор транспортной экспедиции',
       'term': '31.12.2027 с автопролонгацией на год', 'founding': 'да', 'in_do': '+', 'added': '+', 'status': 'согласован', 'sent': '', 'sheet': '', 'notes': ''}


def cells(data):
    ws = openpyxl.load_workbook(io.BytesIO(data)).active
    return {c.coordinate: c.value for row in ws.iter_rows() for c in row if c.value is not None}


def test_new_row_changes_nothing_else():
    old = raw(LIST)
    new, row = spisok.edit(old, 0, NEW)
    a, b = zipfile.ZipFile(io.BytesIO(old)), zipfile.ZipFile(io.BytesIO(new))
    assert [n for n in a.namelist() if a.read(n) != b.read(n)] == ['xl/worksheets/sheet1.xml'] and a.namelist() == b.namelist()
    was, now = cells(old), cells(new)
    added = {k: v for k, v in now.items() if k not in was}
    assert row == 8 and {k: now[k] for k in was} == was
    assert added.pop('D8').strftime('%d.%m.%Y') == '14.12.2026' and added.pop('A8') == 6
    assert added == {'B8': NEW['partner'], 'C8': NEW['number'], 'E8': NEW['title'], 'F8': NEW['term'], 'G8': 'да', 'H8': '+', 'I8': '+', 'J8': 'согласован'}
    ws = openpyxl.load_workbook(io.BytesIO(new)).active
    for c in 'ABCDEFGHIJKLM':
        assert ws[f'{c}8']._style == ws[f'{c}7']._style, c
    assert ws.row_dimensions[8].height >= 45
    again, row = spisok.edit(new, 0, {**NEW, 'number': '2'})
    assert row == 9 and cells(again)['A9'] == 7


def test_update_touches_only_given_cells():
    old = raw(LIST)
    new, _ = spisok.edit(old, 6, {**spisok.Table(old).rows[6], 'status': 'не согласован', 'notes': WANT['refusal']})
    was, now = cells(old), cells(new)
    assert {k: v for k, v in now.items() if was.get(k) != v} == {'J6': 'не согласован', 'M6': WANT['refusal']}


def test_text_from_document_never_becomes_formula():
    new, _ = spisok.edit(raw(LIST), 0, {**NEW, 'partner': '=HYPERLINK("http://x")', 'notes': '+1\x07'})
    ws = openpyxl.load_workbook(io.BytesIO(new)).active
    assert ws['B8'].data_type == ws['M8'].data_type == 's' and ws['M8'].value == '+1'


@pytest.mark.parametrize('partner,number,date,row', [
    ('АО Контейнер-Пр', 'КП-77/26', '09.09.2026', 6), ('Контейнер-Проба', 'KП 77/26', '', 6), ('Склад Условный', 'б/н', '-', 0),
    ('АО «Контейнер-Проба»', 'КП-78/26', '09.09.2026', 0), ('ООО «Другая»', 'КП-77/26', '01.01.2026', 0)])
def test_which_row(partner, number, date, row):
    got, hint, near = spisok.match(spisok.Table(raw(LIST)), {'partner': partner, 'number': number, 'date': date})
    assert got == row and (row or hint and f'№ {near - 2}' in hint)  # человеку называется номер из первого столбца


@pytest.mark.parametrize('name', WANT['sheets'])
def test_approval_sheet(name):
    text, _ = reader.read(name, raw(name))
    assert dogovor.is_sheet(text)
    found, people = dogovor.sheet(name, raw(name), text)
    v = {k: x['value'] for k, x in found.items()}
    assert v['status'] == WANT['sheets'][name] and v['added'] == v['in_do'] == '+'
    assert not {'sheet', 'term'} & set(v), 'этого в листе нет'
    assert v['founding'] == 'да' and v['sent'] == ('' if name[0] == '3' else '+')  # комплаенс согласовал везде, юрист отказал в третьем листе
    lawyer = next(p for p in people if p['post'] == 'Юрисконсульт')
    if name[0] == '1':
        assert (v['number'], v['date'], len(people), lawyer['comment']) == ('МТ-118/26', '14.12.2026', 3, 'Замечаний нет') and 'notes' not in v
    elif name[0] == '2':
        assert found['partner']['status'] == 'check' and 'обрезано' in found['partner']['note'] and 'notes' not in v
        assert lawyer['cut'] and len(lawyer['comment']) > 600 and WANT['lawyer'].startswith(lawyer['comment'][:600])
        assert people[2]['comment'].endswith('китайские юани') and not people[3]['comment']
    elif name[0] == '5':
        assert (v['number'], v['date'], len(people)) == ('SZ/2026-15', '16.12.2026', 4) and 'notes' not in v
    else:
        assert v['notes'] == WANT['refusal'] and len(people) == 3


def rows_sheet(*people, partner='ООО Проба'):
    data, wb = io.BytesIO(), openpyxl.Workbook()
    for x in [['Лист согласования'], [f'Договор №5 от 01.02.2026 {partner}'], ['Должность', 'Подразделение', 'ФИО', 'Результат', 'Дата', 'Комментарий'], *people]:
        wb.active.append(x)
    wb.save(data)
    text, _ = reader.read('l.xlsx', data.getvalue())
    return dogovor.sheet('l.xlsx', data.getvalue(), text, WANT['company'])


@pytest.mark.parametrize('people,founding,sent,status', [
    ([('Менеджер по комплаенс', 'АУП', 'Согласовано'), ('Юрисконсульт', 'Отдел', 'Согласовано с замечаниями')], 'да', '+', 'согласован'),
    ([('Комплаенс-менеджер', 'Юридический отдел', 'Согласовано'), ('Юрист', 'Отдел', 'На согласовании')], 'да', '', 'на согласовании'),
    ([('Менеджер по комплаенс', 'АУП', 'Не согласовано'), ('Начальник отдела', 'Юридический отдел', 'Согласовано')], '', '+', 'не согласован'),
    ([('Юрисконсульт', 'Отдел', 'Согласовано'), ('Начальник отдела', 'Юридический отдел', '')], '', '', 'на согласовании'),
    ([('Главный бухгалтер', 'Бухгалтерия', 'Согласовано')], '', '', 'согласован')])
def test_who_agreed_fills_the_row(people, founding, sent, status):
    found, _ = rows_sheet(*[[post, dept, f'Тестов {i}', result, '02.02.2026 9:05' if result else '', ''] for i, (post, dept, result) in enumerate(people)])
    assert (found['founding']['value'], found['sent']['value'], found['status']['value']) == (founding, sent, status)
    assert all(found[k]['note'] for k in ('founding', 'sent')) and ('notes' in found) == (status == 'не согласован')


CN, EN = '深圳示例供应链有限公司', 'Shenzhen Demo Example Supply Chain Co., Ltd'


@pytest.mark.parametrize('text,want', [
    (f'{CN} ({EN}), далее Экспедитор, и ООО «Наша Логистика Тест», далее Клиент', EN),
    (f'CONTRACT No. 5\n{CN}\n{EN.upper()}\nand\nOur Logistics Test LLC\nBank: Demo Example Bank Co., Ltd', EN.upper()),
    (f'{CN}\nРеквизиты\nNasha-Logistika-Test Ltd\nПолучатель: Shenzhen Example\nImport and Export (HK) Limited', 'Shenzhen Example Import and Export (HK) Limited'),
    (f'Our Logistics Test LLC, the Client, and Shenzhen Example Co., Ltd ({CN}), the Forwarder', 'Shenzhen Example Co., Ltd'), (f'{CN}, Forwarder', CN)])
def test_latin_name_instead_of_chinese(text, want):
    answer = {'kind': 'договор', 'partner': CN, 'number': '5', 'date': '', 'title': 'Договор', 'term': ''}
    f = dogovor.checked(answer, text, WANT['company'])['partner']
    assert f['value'] == want and f['status'] == 'check' and f['note']
    assert dogovor.tidy('partner', f'{CN} ({EN})') == dogovor.tidy('partner', f'{EN}（{CN}）') == EN
    person = ['Юрисконсульт', 'Отдел', 'Тестов', 'Согласовано', '02.02.2026 9:05', f'Уточнить реквизиты {EN}, оплата в Demo Example Bank Ltd']
    f = rows_sheet(person, partner=CN)[0]['partner']
    assert f['value'] == EN and f['status'] == 'check' and rows_sheet(person[:5], partner=CN)[0]['partner']['value'] == CN


def test_long_latin_text_is_fast():
    start = time.time()
    for text in ('THE FORWARDER SHALL ARRANGE CARRIAGE OF THE GOODS ' * 1000, 'Ab.Cd.Ef.' * 5000, 'A  ' * 20000):
        dogovor.latin(text, WANT['company'], CN)
    assert time.time() - start < 10


def test_last_decision_counts():
    row = lambda who, what, when: ['Юрист', '', who, what, when, 'причина']
    found, people = rows_sheet(row('Иванов', 'Не согласовано', '02.02.2026 9:05'), row('Петров', 'Согласовано', '02.02.2026 10:00'), row('Иванов', 'Согласовано', '02.02.2026 10:05'))
    assert found['status']['value'] == 'согласован' and found['status']['status'] == 'check' and 'notes' not in found and len(people) == 3


@pytest.mark.parametrize('name', WANT['contracts'])
def test_right_contract_answer_is_confirmed(name):
    text, _ = reader.read(name, raw(name))
    part, w = dogovor.excerpt(text), WANT['contracts'][name]
    assert len(part) < 11500 and ('31.12.2027' in part or '31 декабря 2027' in part or 'исполнения' in part)
    f = dogovor.checked({**w, 'kind': 'договор'}, text, WANT['company'])
    assert {k: x['value'] for k, x in f.items()} == w
    # на что программа просит взглянуть: в русско-английском договоре название перемешано с английским, в скане нет номера
    assert {k for k, x in f.items() if x['status'] != 'ok'} == {'1': set(), '2': {'title'}, '4': {'number'}, '5': set()}[name[0]], f


@pytest.mark.parametrize('name,answer,want,unsure', [  # так отвечали модели
    ('1-dogovor.docx', {'partner': 'Акционерное общество «Магистраль-Тест»', 'title': 'договор транспортной экспедиции',
                        'term': '31.12.2027 с автопролонгацией на каждый следующий календарный год'}, {}, set()),
    ('2-dogovor-ru-en.pdf', {'partner': 'Demo Rail Chongqing Supply Chain Co., Ltd (КНР)', 'term': '31.12.2027 с автопролонгацией до полного исполнения обязательств'},
     {}, {'title', 'term'}),
    ('1-dogovor.docx', {'title': 'ДОГОВОР ТРАНСПОРТНОЙ ЭКСПЕДИЦИИ', 'term': 'до 31.12.2027 с автоматической пролонгацией на 1 (один) год'}, {}, set()),
    ('4-dogovor-skan.pdf', {'partner': 'ИП Образцова М. Т.', 'term': 'до полного исполнения Сторонами своих обязательств'}, {'partner': 'ИП Образцова М. Т.'}, {'number'})])
def test_answer_is_brought_to_list_style(name, answer, want, unsure):
    text, _ = reader.read(name, raw(name))
    f = dogovor.checked({**WANT['contracts'][name], 'kind': 'договор', **answer}, text, WANT['company'])
    assert {k: x['value'] for k, x in f.items()} == {**WANT['contracts'][name], **want} and {k for k, x in f.items() if x['status'] != 'ok'} == unsure, f


def test_invented_contract_values_are_flagged():
    text, _ = reader.read('1-dogovor.docx', raw('1-dogovor.docx'))
    f = dogovor.checked({'kind': 'договор', 'partner': WANT['company'], 'number': '77', 'date': '11.01.2026', 'title': 'Договор аренды', 'term': 'до 31.12.2028'},
                        text, WANT['company'])
    assert {k: x['status'] for k, x in f.items()} == dict.fromkeys(('partner', 'number', 'date', 'title', 'term'), 'check'), f


def test_contract_folder(tmp_path):
    root, v = str(tmp_path / 'Договоры'), {'partner': 'АО «Магистраль-Тест»', 'number': 'МТ-118/26', 'date': '14.12.2026'}
    one = spisok.keep(root, v, [('Договор: МТ/118.docx', b'1')])
    assert os.path.relpath(one, root) == 'АО Магистраль-Тест, МТ-118-26 от 14.12.2026' and os.listdir(one) == ['Договор- МТ-118.docx']
    # лист согласования пришёл позже, компания и номер в нём записаны иначе: папка та же
    assert spisok.keep(root, {'partner': 'МАГИСТРАЛЬ-ТЕСТ АО', 'number': 'MT 118/26', 'date': ''}, [('лист.pdf', b'2')]) == one
    spisok.keep(root, v, [('лист.pdf', b'2'), ('лист.pdf', b'3')])  # такой же файл не повторяется, другой не затирает прежний
    assert {n: open(os.path.join(one, n), 'rb').read() for n in os.listdir(one)} == {'Договор- МТ-118.docx': b'1', 'лист.pdf': b'2', 'лист (2).pdf': b'3'}
    ip = {'partner': 'ИП Образцова', 'number': 'б/н', 'date': '20.12.2026'}
    two = [spisok.keep(root, x, [('д.pdf', b'1')]) for x in ({**v, 'number': 'МТ-119/26'}, ip, {**ip, 'date': '21.12.2026'}, {**ip, 'partner': 'О' * 300})]
    assert len({one, *two}) == 5 and os.path.basename(two[1]) == 'ИП Образцова, без номера от 20.12.2026' and len(os.path.basename(two[3])) < 120
    (tmp_path / 'файл').write_bytes(b'')
    with pytest.raises(spisok.ListError, match='не записана'):
        spisok.keep(str(tmp_path / 'файл'), v, [('д.pdf', b'1')])


def test_whole_path(server, monkeypatch, tmp_path):  # noqa: F811
    app, call = server
    path = tmp_path / LIST
    shutil.copyfile(os.path.join(P, LIST), path)
    state = lambda: json.loads(call('GET', '/api/state')[1])['list']
    add = lambda n: call('POST', '/api/list/add', raw(n), {'X-Name': urllib.parse.quote(n)})
    monkeypatch.setattr(app.engine, 'ask', lambda model, system, user, fields, progress, cancelled: {**WANT['contracts'][
        next(n for n in WANT['contracts'] if n in user)], 'kind': 'договор'})
    app.set_company(WANT['company'])
    assert call('GET', '/api/list/file')[0] == 409
    assert call('POST', '/api/list/path', {'path': str(tmp_path / 'нет.xlsx')})[0] == 409
    assert call('POST', '/api/list/path', {'path': f'"{path}"'})[0] == 200
    assert add('1-dogovor.docx')[0] == 200
    while state()['now']:
        time.sleep(0.05)
    assert add('1-list-soglasovaniya.pdf')[0] == 200 and add('3-list-ne-soglasovan.pdf')[0] == 200
    one, two = state()['items']  # договор и его лист согласования сошлись в одну строку
    assert one['files'] == ['1-dogovor.docx', '1-list-soglasovaniya.pdf'] and one['row'] == 0 and two['row'] == 6
    v = {k: x['value'] for k, x in one['found'].items()}
    assert v == {**WANT['contracts']['1-dogovor.docx'], 'added': '+', 'in_do': '+', 'status': 'согласован', 'sheet': '+', 'founding': 'да', 'sent': '+'}
    write = lambda x, values, **kw: call('POST', '/api/list/write', {'id': x['id'], 'row': x['row'], 'values': values, 'seen': state()['rows'].get(str(x['row'])),
                                                                    'force': False, **kw})
    status, body = write(two, {}, seen={'no': '4'})
    assert status == 409 and 'кто-то изменил' in body.decode()
    lock = tmp_path / f'~${LIST}'  # список открыт в Excel у другого сотрудника
    lock.write_bytes(b'\x0c' + 'Иванов Пётр'.encode('cp1251').ljust(53) + (11).to_bytes(2, 'little') + 'Иванов Пётр'.encode('utf-16-le').ljust(110, b'\0'))
    before = path.read_bytes()
    status, body = write(one, v)
    assert status == 409 and 'Иванов Пётр' in body.decode() and path.read_bytes() == before and len(state()['items']) == 2
    lock.unlink()
    assert not (tmp_path / 'Договоры').exists()  # пока строка не записана, файлы не сохраняются
    assert write(one, v)[0] == 200
    folder = tmp_path / 'Договоры' / 'АО Магистраль-Тест, МТ-118-26 от 14.12.2026'
    assert state()['last']['folder'] == str(folder) and {n: (folder / n).read_bytes() for n in os.listdir(folder)} == {n: raw(n) for n in one['files']}
    (tmp_path / 'Другая').mkdir()
    assert call('POST', '/api/list/folder', {'path': str(tmp_path / 'нет')})[0] == 409
    assert call('POST', '/api/list/folder', {'path': str(tmp_path / 'Другая')})[0] == 200
    assert write(two, {'status': 'не согласован', 'notes': two['found']['notes']['value'], 'number': ''})[0] == 200
    s = state()
    assert os.path.dirname(s['last']['folder']) == str(tmp_path / 'Другая') and os.listdir(s['last']['folder']) == ['3-list-ne-soglasovan.pdf']
    assert not s['items'] and s['rows']['8']['partner'] == 'АО «Магистраль-Тест»' and s['rows']['6']['notes'] == WANT['refusal'] and s['next_no'] == 7
    assert call('GET', '/api/list/file')[1] == path.read_bytes()
    assert open(s['last']['copy'], 'rb').read() != before and before in [open(tmp_path / 'kopii' / n, 'rb').read() for n in os.listdir(tmp_path / 'kopii')]
    add('1-list-soglasovaniya.pdf')  # тот же лист ещё раз: предлагается уже записанная строка, а не вторая такая же
    x = state()['items'][0]
    assert x['row'] == 8 and write({**x, 'row': 0}, v)[0] == 409
    call('POST', '/api/list/skip', {'id': x['id']})
    assert not state()['items'] and add(LIST)[0] == 422
    assert not app.contracts.raw  # что не записано, забывается
    again = main.App().contracts
    assert again.path == str(path) and again.folder == str(tmp_path / 'Другая')  # пути запоминаются


def test_old_row_is_completed(server, monkeypatch, tmp_path):  # noqa: F811
    """Строку добавили прежней версией: название иероглифами, статус «с замечаниями», два столбца пустые. Те же документы ещё раз её исправляют."""
    app, call = server
    path, w = tmp_path / LIST, WANT['contracts']['5-dogovor-ru-cn.pdf']
    path.write_bytes(spisok.edit(raw(LIST), 0, {**w, 'partner': CN, 'status': 'согласован с замечаниями', 'added': '+', 'in_do': '+', 'sheet': '+'})[0])
    monkeypatch.setattr(app.engine, 'ask', lambda *a: {**w, 'partner': CN, 'kind': 'договор'})
    app.set_company(WANT['company'])
    app.contracts.set_path(str(path))
    for n in ('5-list-soglasovaniya.pdf', '5-dogovor-ru-cn.pdf'):
        assert call('POST', '/api/list/add', raw(n), {'X-Name': urllib.parse.quote(n)})[0] == 200
    while app.contracts.now:
        time.sleep(0.05)
    [x] = app.contracts.items
    plan = {k: (value, mark) for k, _, value, mark, _ in app.contracts.plan(x, x['row'], {})}
    assert x['row'] == 8 and plan == {**{k: (v, 'kept') for k, v in w.items()}, 'partner': (EN, 'check'), 'founding': ('да', 'ok'), 'sent': ('+', 'ok'),
                                      'status': ('согласован', 'ok'), 'added': ('+', 'kept'), 'in_do': ('+', 'kept'), 'sheet': ('+', 'kept'), 'notes': ('', 'missing')}
    app.contracts.write(x['id'], 8, {k: v for k, (v, _) in plan.items()}, app.contracts.table.rows[8], False)
    row = app.contracts.table.rows[8]
    assert (row['partner'], row['status'], row['founding'], row['sent'], row['notes']) == (EN, 'согласован', 'да', '+', '') and len(app.contracts.table.rows) == 6
