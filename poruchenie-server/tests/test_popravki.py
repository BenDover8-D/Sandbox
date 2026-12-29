"""Список договоров в боте: один договор это одна строка, замечания словами, исправленный файл вместо списка. Всё вымышлено."""
import io
import time

import docx
import openpyxl
import pytest

from test_bot import ANNA, bot, chat  # noqa: F401
import dogovor
import popravki
import shapka
import spisok

US = 'ООО «НЛТ-Транс»'


def word(*lines, table=()):
    d, out = docx.Document(), io.BytesIO()
    for x in lines:
        d.add_paragraph(x)
    if table:
        t = d.add_table(0, len(table[0]))
        for row in table:
            for c, v in zip(t.add_row().cells, row):
                c.text = v
    d.save(out)
    return out.getvalue()


def deal(name, what='соль пищевую', date='«02» января 2000 г.'):
    return word('ДОГОВОР ПОСТАВКИ', f'г. Москва {date}', f'{name}, именуемое в дальнейшем «Поставщик», и {US}, именуемое в дальнейшем «Покупатель», заключили договор.',
                f'1. Поставщик обязуется передать Покупателю {what} (далее Товар).', '2. Договор действует до 31.12.2027.')


def sheet(name, date='18.12.2026'):
    return word('Лист согласования', f'Внутренний документ "Договор № Б/Н от {date}" {name}', table=[
        ('Должность', 'Подразделение', 'ФИО', 'Результат', 'Дата', 'Комментарий'), ('Менеджер по комплаенс', 'АУП', 'Пробный А.', 'Согласовано', '19.12.2026 9:05', ''),
        ('Юрисконсульт', 'Юридический отдел', 'Тестова Б.', 'Согласовано', '19.12.2026 10:05', '')])


def ai(partner, date='', **more):
    """ИИ, который называет контрагентом то, что ему скажут, и отвечает на замечания по словарю."""
    def ask(model, system, user, fields, progress, cancelled, *a):
        if 'deistviya' in fields:
            return more['remark'](user)
        if 'predmet' in fields:
            return {'predmet': more.get('what', '')}
        return {'kind': 'договор', 'partner': partner(user) if callable(partner) else partner, 'number': '', 'date': date, 'title': 'Договор поставки', 'term': 'до 31.12.2027'}
    return ask


@pytest.fixture
def here(chat, monkeypatch):  # noqa: F811
    app, tg, path = chat
    app.set_company('Нлт')  # в настройке одно короткое слово
    return app, tg, path, lambda f: monkeypatch.setattr(app.engine, 'ask', f)


def add(tg, *files):
    for f in files:
        tg.write(ANNA, file=f)
    tg.write(ANNA, bot.LIST)


def rows(app):
    app.contracts.reload()
    return {str(x['no']): x for x in app.contracts.table.rows.values()}


def test_our_company_by_short_name():
    assert all(shapka.ours(x, 'Нлт') for x in (US, 'НЛТ Транс', 'ООО "НЛТ-ТРАНС"')) and not shapka.ours('ООО «Транс-НЛТ-Юг»', 'Нлт') and not shapka.ours('ООО «Нлтова»', 'Нлт')
    assert shapka.ours('KTM-Trans LLC', 'ООО «КТМ-Транс»') and not shapka.ours('ООО «Другая»', '')


def test_contract_and_sheet_are_one_row(here):
    app, tg, path, ask = here
    ask(ai(US, '02.01.2000', what='соли пищевой'))
    add(tg, ('лист.docx', sheet('ООО "Солёный Берег Тест"')), ('договор.docx', deal('ООО «Солёный Берег Тест»')))
    row = tg.wait(ANNA, 'Новая строка № 6')
    for x in ('ООО «Солёный Берег Тест»', 'Договор поставки соли пищевой', '18.12.2026', 'до 31.12.2027', 'согласован', 'договор.docx, лист.docx'):
        assert x in row['text'], x
    assert 'НЛТ' not in row['text'] and '2000' not in row['text'] and 'Пусто' not in row['text']
    time.sleep(.3)
    assert sum('Новая строка' in m['text'] for m in tg.sent) == 1


def test_no_row_without_partner(here):
    app, tg, path, ask = here
    ask(ai('', '11.12.2026'))
    add(tg, ('скан.docx', word('ДОГОВОР ПОСТАВКИ', 'г. Москва 11.12.2026', f'{US} именуемое Покупатель', 'Договор действует до 31.12.2027.')))
    row = tg.wait(ANNA, 'Контрагента в документах не нашёл')
    assert list(row['buttons']) == ['Не записывать']
    tg.write(ANNA, 'Контрагент: ООО «Берег Тест»')
    assert 'Записать в список' in tg.wait(ANNA, lambda m: 'ООО «Берег Тест»' in m['text'] and m['buttons'])['buttons']


def test_remarks_in_plain_words(here):
    """То, что было у пользователя: лишняя пустая строка и недозаполненная. «Убери 7 строку и заполни 6 полностью»."""
    app, tg, path, ask = here
    old = path.read_bytes()
    new, _ = spisok.edit(old, 0, {'partner': 'ООО «Берег Тест»', 'number': 'б/н', 'date': '02.01.2000', 'title': 'Договор поставки'})
    new, _ = spisok.edit(new, 0, {'partner': 'НЛТ-Транс'})
    path.write_bytes(new)
    good, spare = path.parent / 'Договоры' / 'ООО Берег Тест, без номера от 02.01.2000', path.parent / 'Договоры' / 'НЛТ-Транс, без номера'
    good.mkdir(parents=True)
    spare.mkdir()
    (good / 'договор.docx').write_bytes(deal('ООО «Берег Тест»'))
    (spare / 'лист.docx').write_bytes(sheet('ООО "Берег Тест"', '11.12.2026'))
    app.contracts.reload()
    ask(ai('ООО «Берег Тест»', what='соли пищевой'))
    tg.write(ANNA, bot.GET)
    tg.wait(ANNA, 'Договоров в списке: 7')
    before = path.read_bytes()
    tg.write(ANNA, 'Убери 7 строку и заполни 6 полностью')
    done = tg.wait(ANNA, 'Извините, это моя ошибка')
    got = rows(app)
    assert '7' not in got and {k: got['6'][k] for k in ('partner', 'date', 'term', 'founding', 'in_do', 'added', 'status', 'sent', 'sheet')} == {
        'partner': 'ООО «Берег Тест»', 'date': '11.12.2026', 'term': 'до 31.12.2027', 'founding': 'да', 'in_do': '+', 'added': '+', 'status': 'согласован', 'sent': '+', 'sheet': '+'}
    assert 'строка № 7 удалена' in done['text'] and tg.wait(ANNA, 'Договоров в списке: 6')['data'] == path.read_bytes()
    assert sorted(x.name for x in good.iterdir()) == ['договор.docx', 'лист.docx']
    tg.press(ANNA, done, bot.UNDO)
    tg.wait(ANNA, 'Вернул список как было')
    assert path.read_bytes() == before


def test_one_and_the_same_contract(here):
    """Одну строку записал, вторую нет, потом сказал, что это один договор."""
    app, tg, path, ask = here
    ask(ai('ООО «Берег Тест»', '11.12.2026', what='соли пищевой'))
    add(tg, ('договор.docx', deal('ООО «Берег Тест»', date='11.12.2026')), ('лист.docx', sheet('ООО "Совсем Иное Тест"')))
    tg.wait(ANNA, 'Строк получилось несколько')
    a, b = (tg.wait(ANNA, lambda m, n=n: m['buttons'] and n in m['text'] and 'Новая строка' in m['text']) for n in ('Берег', 'Иное'))
    tg.press(ANNA, a, 'Записать в список')
    assert 'Ещё пусто' in tg.wait(ANNA, '✅ Добавлена строка № 6')['text']
    tg.press(ANNA, b, 'Не записывать')
    tg.wait(ANNA, 'Не записано')
    tg.write(ANNA, 'Это один и тот же договор который надо заполнить')
    tg.wait(ANNA, 'Извините, это моя ошибка')
    x = rows(app)['6']
    assert x['partner'] == 'ООО «Берег Тест»' and x['status'] == 'согласован' and x['sent'] == '+' and len(rows(app)) == 6


def test_sheet_sent_later_completes_the_row(here):
    app, tg, path, ask = here
    ask(ai('ООО «Берег Тест»', '11.12.2026'))
    add(tg, ('договор.docx', deal('ООО «Берег Тест»', date='11.12.2026')))
    tg.press(ANNA, tg.wait(ANNA, 'Новая строка № 6'), 'Записать в список')
    tg.wait(ANNA, 'Пришлите лист согласования из 1С')
    add(tg, ('лист.docx', sheet('ООО "Берег Тест"')))
    tg.press(ANNA, tg.wait(ANNA, 'Дополнит строку № 6'), 'Дополнить строку в списке')
    tg.wait(ANNA, '✅ Дополнена строка № 6')
    assert rows(app)['6']['status'] == 'согласован' and rows(app)['6']['date'] == '11.12.2026' and len(rows(app)) == 6


def test_corrected_list_replaces_ours_and_teaches(here):
    app, tg, path, ask = here
    new, _ = spisok.edit(path.read_bytes(), 0, {'partner': 'АО «Чужой Экспедитор»', 'number': 'б/н', 'title': 'Договор поставки'})
    new, _ = spisok.edit(new, 0, {'title': 'Приложение'})
    path.write_bytes(new)
    app.contracts.reload()
    fixed, row = spisok.edit(spisok.cut(new, 9), 8, {'partner': 'ООО «Берег Тест»', 'date': '11.12.2026', 'title': 'Договор поставки соли', 'in_do': '+', 'status': 'согласован'})
    wb = openpyxl.load_workbook(io.BytesIO(fixed))  # человек пересохранил файл
    out = io.BytesIO()
    wb.save(out)
    tg.write(ANNA, file=('Список договоров.xlsx', new))
    tg.wait(ANNA, 'такой же')
    tg.write(ANNA, file=('Список договоров.xlsx', out.getvalue()))
    ask_ = tg.wait(ANNA, 'Поставить его вместо текущего?')
    assert '«АО «Чужой Экспедитор»» → «ООО «Берег Тест»»' in ask_['text'] and 'строки № 7 больше не будет' in ask_['text'] and path.read_bytes() == new
    tg.press(ANNA, ask_, 'Поставить вместо текущего')
    done = tg.wait(ANNA, 'теперь это и есть список, договоров: 6')
    assert path.read_bytes() == out.getvalue() and 'АО «Чужой Экспедитор» контрагентом не ставлю' in done['text']
    kinds = {(x['kind'], x.get('key')) for x in app.memory.rows}
    assert kinds == {('never', None), ('usual', 'in_do'), ('same', 'title')}
    ask(ai('АО «Чужой Экспедитор»', '18.12.2026'))  # ИИ ошибся так же, программа больше не ошибается
    add(tg, ('ещё.docx', word('ДОГОВОР ПОСТАВКИ', 'г. Москва 18.12.2026', 'ООО «Новая Гавань Тест» и АО «Чужой Экспедитор» заключили договор', 'Договор действует до 31.12.2027.')))
    row = tg.wait(ANNA, 'ООО «Новая Гавань Тест»')
    assert 'Чужой' not in row['text'] and 'так вы исправили раньше' in row['text']
    tg.press(ANNA, done, bot.UNDO)
    tg.wait(ANNA, 'Вернул список как было')
    assert path.read_bytes() == new and not app.memory.rows


def test_correction_by_ai_and_invented_value(here):
    app, tg, path, ask = here
    act = lambda **x: {'chto': popravki.SET, 'stroka': '4', 'vtoraya': '', 'pole': '', 'znachenie': '', **x}
    ask(ai('', remark=lambda user: {'vid': popravki.FIX, 'deistviya': [act(pole='date', znachenie='10.09.2026'), act(pole='term', znachenie='до 31.12.2030')]}))
    tg.write(ANNA, bot.GET)
    tg.wait(ANNA, 'Договоров в списке: 5')
    tg.write(ANNA, 'у контейнер-проба дата 10 сентября, и срок неверный')
    assert '«09.09.2026» → «10.09.2026»' in tg.wait(ANNA, 'Извините, это моя ошибка')['text'] and rows(app)['4']['term'] == 'до 31.12.2027'
    tg.wait(ANNA, 'Срок действия договора: сейчас «до 31.12.2027». Что там должно быть?')
    tg.write(ANNA, 'до 31.12.2028')
    tg.wait(ANNA, '«до 31.12.2027» → «до 31.12.2028»')
    tg.write(ANNA, 'убери 44 строку')
    tg.wait(ANNA, 'Строки № 44 в списке нет')
    assert rows(app)['4']['term'] == 'до 31.12.2028' and len(rows(app)) == 5


def test_order_talk_is_not_about_the_list(here):
    app, tg, path, ask = here
    ask(ai('', remark=lambda user: {'vid': popravki.OTHER, 'deistviya': []}))
    tg.write(ANNA, bot.GET)
    tg.wait(ANNA, 'Договоров в списке: 5')
    tg.write(ANNA, 'Заявка: везём соль из Твери в Алматы, 3 контейнера')
    tg.wait(ANNA, 'Записал как уточнение к поручению')


def test_files_in_one_message(here):
    app, tg, path, ask = here
    for n in 'абв':
        tg.write(ANNA, file=(f'{n}.docx', deal('ООО «Берег Тест»')), group='7')
    assert '3. в.docx' in tg.wait(ANNA, 'Прочитал, документов: 3')['text']
    time.sleep(.3)
    assert not any('ошибка' in m['text'] for m in tg.sent)


def test_rows_are_cut_and_compared():
    from test_spisok import LIST, raw
    data = raw(LIST)
    old = spisok.Table(data)
    new = spisok.Table(spisok.cut(data, 5))
    assert [x['no'] for x in new.rows.values()] == ['1', '2', '4', '5'] and list(new.rows) == [3, 4, 5, 6] and new.next_no == 6
    assert spisok.pairs(old, new) == ([], [5], []) and spisok.pairs(new, old) == ([], [], [5]) and spisok.pairs(old, old) == ([], [], [])


@pytest.mark.parametrize('text,want', [
    ('Убери 15 строку и заполни 14 полностью', [('удалить', '15'), ('дополнить', '14')]), ('удалите строки 15 и 16', [('удалить', '15'), ('удалить', '16')]), ('15 строка лишняя', [('удалить', '15')]),
    ('Заполни, пожалуйста', None), ('убери из 14 строки дату', None), ('строка 14 дата неверная', None)])
def test_simple_requests_need_no_ai(text, want):
    assert popravki.quick(text) == want


ROWS = [('4', {'partner': 'АО «Контейнер-Проба»'}), ('5', {'partner': 'ООО «Ртутный Кот»'}), ('6', {'partner': 'Demo Lotus Freight Ltd'}), ('7', {'partner': ''})]


@pytest.mark.parametrize('text,want', [
    ('в 5 строке дата 11.12.2026', ['5']), ('у ртутного кота срок другой', ['5']), ('у лотуса номер 5', ['6']), ('в пятой строке ошибка', ['5']), ('последняя строка не нужна', ['7']), ('почему 5 не заполнена? заполни', ['5']),
    ('дата 5 декабря', []), ('в 44 строке дата не та', ['?44']), ('контейнер-пробу уже согласовали', ['4']), ('строки 5 и 6 перепутаны', ['5', '6']), ('контрагент не наш', [])])
def test_which_row_is_meant(text, want):
    assert popravki.about(text, ROWS) == want


def test_wrong_row_from_ai_changes_nothing_else():
    class Engine:
        def ask(self, *a):
            return {'vid': 'правка', 'deistviya': [{'chto': 'изменить', 'stroka': '7', 'vtoraya': '', 'pole': 'date', 'znachenie': '11.12.2026'}]}
    assert popravki.read(Engine(), None, 'в 5 строке дата 11.12.2026', ROWS, '7') == ('правка', [('изменить', '5', 'date', '11.12.2026')], [])
    assert popravki.read(Engine(), None, 'дата 11.12.2026', ROWS, '')[2] == [('', '')]


@pytest.mark.parametrize('key,new,text,ok', [
    ('date', '11.12.2026', 'дата 11 декабря', True), ('date', '11.12.2026', 'дата от 11.12', True), ('date', '11.12.2026', 'дата неверная', False), ('partner', 'ООО «Берег Тест»', 'это берег тест', True),
    ('partner', 'ООО «Берег Тест»', 'контрагент не тот', False), ('status', 'согласован', 'уже согласовали', True), ('number', '15-А', 'номер 15-а', True), ('sent', '+', 'юристу отправлено, поставь плюс', True),
    ('term', 'до 31.12.2028', 'срок неправильный', False)])
def test_only_what_was_said(key, new, text, ok):
    assert popravki.said(key, new, text) is ok


def test_old_date_is_not_the_contract_date():
    text = 'ДОГОВОР ПОСТАВКИ\nг. Москва 02.01.2000\nООО «Берег Тест» и ООО «Наша Тест»\nДоговор действует до 31.12.2027.'
    f = dogovor.checked({'partner': 'ООО «Берег Тест»', 'number': '', 'date': '02.01.2000', 'title': 'Договор поставки', 'term': 'до 31.12.2027'}, text, 'ООО «Наша Тест»')
    assert f['date']['value'] == '' and '02.01.2000' in f['date']['note']
