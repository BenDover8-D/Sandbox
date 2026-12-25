"""Файлы, какими они приходят на самом деле: старый Word, RTF, правки и поля форм, письма с вложениями, выгрузки 1С, заполненные PDF, сканы боком. Всё вымышлено."""
import datetime
import glob
import io
import os
import re
import sys
import zipfile
from email.message import EmailMessage

import openpyxl
import pytest
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'app'))
import formaty
import reader

FILES = os.path.join(HERE, 'formaty')


def data(name):
    with open(os.path.join(FILES, name), 'rb') as f:
        return f.read()


def text(name, as_=''):
    return reader.read(as_ or name, data(name))[0]


@pytest.mark.parametrize('name', ['pravki.docx', 'pravki.doc', 'pravki.rtf'])
def test_word_is_read_whole(name):
    """Номер в поле формы, дата и город в «умных» метках, вставленная правка, надпись поверх страницы и бланк с реквизитами: ничего не теряется, удалённое не читается."""
    lines = text(name).split('\n')
    for line in ('Заявка № 77 от 14.04.2028 к договору № МТ-5 от 01.02.2028', 'Погрузка 12 мая 2028 г., г. Уфа', 'Экспедитор: ООО «Волна Тест»', 'Срочно! 3 контейнера 40HC',
                 'ООО «Бланк Тест» | ИНН 9900012345', 'Адрес: 450000, г. Уфа, ул. Бланковая, 1', '1 | 100 | 21 000 | 21 500', '2 | 110 | 22 000 | 22 600', 'Всего |  | 43 000 | 44 100',
                 'Грузоотправитель | Адрес | г. Уфа, ул. Мира, 5', 'Итого без-НДС'):
        assert lines.count(line) == 1, (line, lines)


def test_content_matters_more_than_extension():
    """«Договор.doc» бывает новым Word или RTF, «отчёт.xls» из 1С бывает .xlsx или веб-страницей."""
    assert text('pravki.docx', 'a.doc') == text('pravki.docx') and text('pravki.rtf', 'a.doc') == text('pravki.rtf') and text('list.xlsx', 'a.xls') == text('list.xlsx')
    page = '<html><meta charset="windows-1251"><table><tr><td rowspan=2>Заявка<td>Мест<td>Нетто, кг<tr><td>5<td>1200</table></html>'.encode('cp1251')
    assert reader.read('a.xls', page)[0] == 'Заявка | Мест | Нетто, кг\nЗаявка | 5 | 1200'


def renamed(source, change):
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(source)) as z, zipfile.ZipFile(out, 'w') as w:
        for i in z.infolist():
            name, body = change(i.filename, z.read(i))
            w.writestr(name, body)
    return out.getvalue()


def test_excel():
    """Время без даты, перенос строки в ячейке, хвосты дробей; скрытый лист человек не видит, поэтому программа его не читает."""
    want = text('list.xlsx')
    assert 'Погрузка | 05.03.2028 | время | 08:30' in want and '1 | Станок токарный | 5 | 1200.5 | 1300 | 0.25' in want and 'Старая заявка' not in want
    assert text('list.xls') == want
    small = renamed(data('list.xlsx'), lambda n, b: (n, re.sub(rb'<dimension ref="[^"]*"', b'<dimension ref="A1"', b)))
    from_1c = renamed(data('list.xlsx'), lambda n, b: (n.replace('sharedStrings', 'SharedStrings'), b))  # так пишет 1С, и openpyxl такой файл не открывает
    with pytest.raises(KeyError):
        openpyxl.load_workbook(io.BytesIO(from_1c))
    assert reader.read('a.xlsx', small)[0] == want and reader.read('a.xlsx', from_1c)[0] == want


def test_own_excel_reader_agrees_with_openpyxl():
    for path in glob.glob(os.path.join(os.path.dirname(HERE), 'primer', '**', '*.xlsx'), recursive=True):
        with open(path, 'rb') as f:
            body = f.read()
        assert reader._sheets(formaty.sheets(body)) == reader._xlsx(body), path


@pytest.mark.parametrize('body, want', [
    ('Мест: 5'.encode('utf-16'), 'Мест: 5'), ('Нетто всего 20 тонн'.encode('cp866'), 'Нетто всего 20 тонн'), ('Нетто всего 20 тонн'.encode('cp1251'), 'Нетто всего 20 тонн'), ('Груз: чай'.encode(), 'Груз: чай')])
def test_text_in_any_encoding(body, want):
    assert reader.read('a.txt', body)[0] == want


@pytest.mark.parametrize('page', [b'1251', b'1252', b'10000', b'99999'])
def test_rtf_with_strange_code_page(page):
    body = b'{\\rtf1\\ansi\\ansicpg' + page + b'{\\fonttbl{\\f0\\fcharset204 Arial;}}\\f0 ' + ''.join(f"\\'{x:02x}" for x in 'Груз: чай'.encode('cp1251')).encode() + b'\\par \\u1052?\\u1077?\\u1089?\\u1090?: 5}'
    assert reader.read('a.rtf', body)[0] == 'Груз: чай\nМест: 5'


@pytest.mark.parametrize('name', ['blank.docx', 'blank.doc'])
def test_old_form_with_ticks_and_struck_text(name):
    """Галочки трёх видов, выпадающий список, стрелка из «-->», знак умножения из шрифта Symbol, зачёркнутое и скрытое."""
    assert text(name).split('\n') == ['Заявка на перевозку № 21 от 05.06.2028', 'Состояние: ☐ порожний ☒ гружёный', 'Опасный груз: ☐ да ☒ нет', 'Тип контейнера: 40HC, количество 4 шт.',
                                      'Маршрут: Ворсино → Чэнду', 'Груз готов 15.06.2028', 'Вес брутто  22 400 кг', 'Количество: 4 × 40HC']


def test_rtf_ticks():
    body = rb'{\rtf1\ansi\ansicpg1251{\fonttbl{\f0\fcharset204 Arial;}{\f14\fcharset2 Wingdings;}}\f0 ' + 'Порожний '.encode('cp1251') + \
        rb'{\field{\*\fldinst {\fs20 FORMCHECKBOX {\*\formfield{\fftype1\ffres1\fftypetxt0\ffhps20{\*\ffname A}\ffdefres0}}}}{\fldrslt }}' + 'да, '.encode('cp1251') + \
        rb'{\field{\*\fldinst {\fs20 FORMCHECKBOX {\*\formfield{\fftype1\ffres25\ffdefres0}}}}{\fldrslt }}' + 'нет, тип '.encode('cp1251') + \
        rb'{\field{\*\fldinst {FORMDROPDOWN {\*\formfield{\fftype2\ffres1{\*\ffl 20DC}{\*\ffl 40HC}}}}}{\fldrslt }}\par{\field{\*\fldinst SYMBOL 254 \\f "Wingdings" \\s 12}{\fldrslt\f14\fs24}} ' + \
        "груз {\\strike старый} {\\f14\\'fe} новый".encode('cp1251') + rb'\par}'
    assert [' '.join(x.split()) for x in reader.read('a.rtf', body)[0].split('\n')] == ['Порожний ☒ да, ☐ нет, тип 40HC', '☒ груз ☒ новый']


def test_html_struck_ticks_and_arrow():
    body = '''<html><body><p>Груз готов <s>10.06.2028</s> 15.06.2028<p style="display:none">прежний текст<p>Вес <span style="color:red;text-decoration:line-through">21 000 <span>кг</span></span> 22 400 кг</p>
        <div><input type=checkbox> порожний <input type="checkbox" checked> гружёный</div><p>Ворсино <span style="font-family:Wingdings">à</span> Чэнду</p></body></html>'''
    assert [' '.join(x.split()) for x in reader.read('a.html', body.encode())[0].split('\n')] == ['Груз готов 15.06.2028', 'Вес 22 400 кг', '☐ порожний ☒ гружёный', 'Ворсино → Чэнду']


@pytest.mark.parametrize('name', ['zacherk.xlsx', 'zacherk.xls'])
def test_struck_cells_of_excel(name):
    lines = text(name).split('\n')
    assert 'TSTU1234565 | 20 | 21000' in lines and not any('TSTU7654321' in x or '10.06.2028' in x for x in lines), lines
    assert any(x.split() == ['Готов', '15.06.2028'] for x in lines), lines


def test_notes_and_ticks_over_excel_cells():
    draw = '<x:wsDr xmlns:x="http://x" xmlns:a="http://a"><x:twoCellAnchor><x:sp><x:nvSpPr><x:cNvPr id="2" name="TextBox 1"/></x:nvSpPr><x:txBody><a:p><a:r><a:t>Погрузка не позднее </a:t></a:r><a:r><a:t>20.06.2028</a:t></a:r></a:p></x:txBody></x:sp></x:twoCellAnchor></x:wsDr>'
    tick = '<v:shape><v:textbox><div><font>{}</font></div></v:textbox><x:ClientData ObjectType="Checkbox"><x:Checked>{}</x:Checked></x:ClientData></v:shape>'
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data('list.xlsx'))) as src, zipfile.ZipFile(out, 'w') as z:
        for n in src.namelist():
            z.writestr(n, src.read(n))
        z.writestr('xl/drawings/drawing1.xml', draw)
        z.writestr('xl/drawings/vmlDrawing1.vml', '<xml xmlns:v="urn:v" xmlns:x="urn:x">' + tick.format('порожний', 0) + tick.format('гружёный', 1) + '</xml>')
    got = reader.read('a.xlsx', out.getvalue())[0]
    assert got == text('list.xlsx') + '\nПогрузка не позднее 20.06.2028\n☐ порожний\n☒ гружёный'


def test_csv():
    assert reader.read('a.csv', 'Контейнер;Мест;"Груз; примечание"\nTSTU0000014;5;"Чай ""Цейлон""\nв пачках"'.encode('cp1251'))[0] == 'Контейнер | Мест | Груз; примечание\nTSTU0000014 | 5 | Чай "Цейлон" в пачках'


def test_filled_pdf_form():
    seen = text('forma.pdf')
    assert 'Demo Furniture Co., Ltd' in seen and '2 x 40HC' in seen and '46900' in seen


def test_outlook_letter():
    files, bad = reader.unpack('Заявка на Ташкент.msg', data('pismo.msg'))
    assert [x[0] for x in files] == ['Заявка на Ташкент.txt', 'Заявка 77.docx'] and not bad
    letter = reader.read(*files[0][:2])[0]
    assert 'Тема: Заявка на Ташкент' in letter and '2 контейнера 40HC, погрузка 5 июня' in letter and re.search(r'Дата: 31\.05\.2028', letter)
    assert reader.read(*files[1][:2])[0] == text('pravki.docx')


def letter():
    m = EmailMessage()
    m['From'], m['Subject'], m['Date'] = 'Анна Тестова <anna@example.com>', 'Заявка, Уфа – Ташкент', 'Wed, 31 May 2028 09:12:00 +0300'
    m.set_content('Просим 2 контейнера 40HC.\n')
    m.add_alternative('<p>Просим 2 контейнера 40HC.</p>', subtype='html')
    m.add_attachment(data('list.xlsx'), maintype='application', subtype='octet-stream', filename='Заявка 5.xlsx')
    logo = io.BytesIO()
    Image.new('RGB', (200, 60)).save(logo, 'PNG')
    m.add_attachment(logo.getvalue(), maintype='image', subtype='png', filename='image001.png')
    old = EmailMessage()
    old['Subject'] = 'Прежняя ставка'
    old.set_content('Ставка 100 000 руб.')
    m.add_attachment(old)
    return m.as_bytes()


def test_letter_with_attachments():
    """Письмо раскрывается как архив: текст, вложения и пересланное письмо, логотип из подписи пропускается."""
    files, bad = reader.unpack('Письмо.eml', letter())
    assert [x[0] for x in files] == ['Письмо.txt', 'Заявка 5.xlsx', 'Прежняя ставка.txt'] and not bad
    assert reader.read(*files[0][:2])[0].split('\n')[-1] == 'Просим 2 контейнера 40HC.' and 'Дата: 31.05.2028 09:12' in reader.read(*files[0][:2])[0]
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        z.writestr('Уфа/Письмо.eml', letter())
    assert [(x[0], x[2]) for x in reader.unpack('a.zip', out.getvalue())[0]] == [('Письмо.txt', 'Уфа'), ('Заявка 5.xlsx', 'Уфа'), ('Прежняя ставка.txt', 'Уфа')]


def test_html_letter_keeps_quotes_apart():
    raw = 'From: a@example.com\r\nSubject: =?windows-1251?B?x+D/4urg?=\r\nContent-Type: text/html; charset="windows-1251"\r\n\r\n'.encode() + '<div>Груз: чай</div><blockquote>Груз: кофе</blockquote>'.encode('cp1251')
    (name, body, _), = reader.unpack('a.eml', raw)[0]
    assert reader.read(name, body)[0].split('\n')[-3:] == ['Тема: Заявка', 'Груз: чай', '> Груз: кофе']


@pytest.mark.parametrize('name, why', [('a.msg', 'письмо'), ('a.eml', 'письме нет')])
def test_broken_letter(name, why):
    with pytest.raises(reader.ReadError, match=why):
        reader.unpack(name, b'' if name == 'a.eml' else formaty.OLE + b'1')


def test_iphone_photo():
    with pytest.raises(reader.ReadError, match='как фото'):
        reader.read('IMG_0001.HEIC', b'1')


@pytest.mark.parametrize('angle', [90, 180, 270])
def test_scan_on_its_side(angle):
    path = os.path.join(os.path.dirname(HERE), 'primer', 'ekzamen', 'w1', 'Заявка 1207.jpg')
    out = io.BytesIO()
    Image.open(path).rotate(angle, expand=True).save(out, 'JPEG', quality=95)
    seen = reader.read('скан.jpg', out.getvalue())[0]
    assert 'Заявка № 1207 от 09.08.2027' in seen and 'Отправитель: АО «Пермская Бумага Тест»' in seen


def test_table_of_one_row_in_pdf():
    """Тариф одной строкой в рамке: число не смешивается с соседней ячейкой."""
    assert 'Силикатная – Забайкальск – Чэнсян, 40 футов | гружёный 232 000 рублей, порожний 74 000 рублей.' in text('odna_stroka.pdf').split('\n')


def test_words_broken_inside_narrow_cells_of_pdf():
    head, row = (next(x for x in text('uzkie_yachejki.pdf').split('\n') if x.startswith(y)) for y in ('№ п/п', '1 | '))
    assert head.count(' | ') == row.count(' | ') == 14 and 'Дата погрузки | Грузоотправитель' in head
    assert '| 07.06.2027 |' in row and 'Стекло листовое | 36 | 72,5 | 74,3 | 3 |' in row and 'ул. Стекольная-Тестовая, 2' in row
