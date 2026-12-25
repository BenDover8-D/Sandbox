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
