"""Собирает файл Excel с готовым поручением."""
import io
import re

import openpyxl
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

from check import COUNTRIES, to_number
from fields import COUNTRY, FIELDS, NUMBERS

HEAD, WARN = PatternFill('solid', fgColor='DCE6F1'), PatternFill('solid', fgColor='FFF2CC')
LINE = Border(*[Side(style='thin', color='BFBFBF')] * 4)


def file_name(values, title=''):
    """Имя файла без расширения. Если номера ещё нет, поручения пачки различаются по заявкам."""
    number = re.sub(r'[^\w-]+', '_', values.get('number') or '')
    return f'Поручение {number}' if number else re.sub(r'[<>:"/\\|?*\x00-\x1f]+', '_', f'Поручение, {title}').strip(' .')[:120] if title else 'Поручение'


def fixed(empty):
    """Чего в документах обычно нет: берётся по образцу прежних поручений."""
    return [('Опасный груз', 'в составе груза отсутствует опасный груз'),
            ('Изъятые из оборота предметы', 'отсутствуют'),
            ('Груз, подлежащий учёту в госсистеме', 'отсутствует'),
            ('Уведомления сторон', 'о прибытии груза не уведомлять (согласовано с заказчиком)'),
            ('Упаковка и маркировка', 'отсутствует'),
            ('Перегрузка груза', 'запрещена'),
            ('Контейнеры предоставляет', 'клиент' if empty else 'экспедитор')]


def _put(ws, row, col, v, fill=None, bold=False):
    c = ws.cell(row, col)
    c.value = ILLEGAL_CHARACTERS_RE.sub(' ', v) if isinstance(v, str) else v
    if isinstance(v, str):
        c.data_type = 's'  # текст из документа не должен стать формулой
    c.alignment, c.border, c.font = Alignment(wrap_text=True, vertical='top'), LINE, Font(name='Arial', size=10, bold=bold)
    if fill:
        c.fill = fill
    return c


def source(f, v):
    """Откуда взято значение: по этому столбцу человек видит, что проверить в первую очередь."""
    if not v:
        return ''
    if f['value'] != v:
        return 'исправлено человеком'
    mark = {'ok': 'из документа', 'thought': 'додумано', 'past': 'из прошлых поручений', 'check': 'проверить'}[f['status']]
    return mark + (f': {f["note"]}' if f['note'] else f': {f["file"]}' if f['file'] else '')


def excel(values, numbers, remarks, found=None):
    """found: поля, как их заполнила программа, с пометками."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Поручение'
    for col, width in zip('ABC', (36, 80, 44) if found else (36, 90)):
        ws.column_dimensions[col].width = width
    ws['A1'] = 'Поручение экспедитору (черновик, проверить перед подписанием)'
    ws['A1'].font = Font(name='Arial', size=13, bold=True)
    row, section = 3, None
    for key, (sec, name, _) in FIELDS.items():
        if sec != section:
            section = sec
            _put(ws, row, 1, sec, HEAD, True)
            _put(ws, row, 2, None, HEAD)
            if found:
                _put(ws, row, 3, 'Откуда' if row == 3 else None, HEAD, True)
            row += 1
        v = str(values.get(key) or '').strip()
        if found:
            _put(ws, row, 3, source(found[key], v), WARN if v and found[key]['value'] == v and found[key]['status'] == 'check' else None)
        if v and key in COUNTRY and v.lower() in COUNTRIES:
            v = f'{v} ({COUNTRIES[v.lower()]})'
        number = to_number(v) if key in NUMBERS and v else None
        _put(ws, row, 1, name)
        c = _put(ws, row, 2, number if number is not None else v or 'НЕ ЗАПОЛНЕНО', None if v else WARN)
        if number is not None:
            c.number_format, c.alignment = '#,##0.##' if isinstance(number, float) else '#,##0', Alignment(horizontal='left', vertical='top')
        row += 1
    _put(ws, row, 1, 'Подставлено по образцу, проверьте', HEAD, True)
    _put(ws, row, 2, None, HEAD)
    for name, v in fixed(str(values.get('empty') or '').lower().startswith('да')):
        row += 1
        _put(ws, row, 1, name)
        _put(ws, row, 2, v)
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight, ws.sheet_properties.pageSetUpPr.fitToPage = 1, 0, True

    ws = wb.create_sheet('Контейнеры')
    for col, (t, w) in enumerate((('№', 6), ('Номер контейнера', 24), ('Вес груза, кг', 18)), 1):
        _put(ws, 1, col, t, HEAD, True)
        ws.column_dimensions['ABC'[col - 1]].width = w
    for i, c in enumerate(numbers, 1):
        kg = to_number(c.get('cargo_kg') or '')
        for col, v in enumerate((i, c['number'], kg), 1):
            _put(ws, i + 1, col, v)

    ws = wb.create_sheet('Что проверить')
    ws.column_dimensions['A'].width = 120
    for i, r in enumerate(remarks or ['Замечаний у программы нет. Поручение всё равно должен проверить человек.'], 1):
        _put(ws, i, 1, r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
