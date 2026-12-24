"""Сверяет ответ ИИ с документами, заполняет таблицу и собирает список замечаний."""
import os
import re
import tempfile
from datetime import date, datetime, timedelta, timezone

import openpyxl

from ai import NAMES
from reader import soffice

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(HERE, 'shablon.xlsx')
NF = 'НЕ НАЙДЕНО'
DATES = ['date', 'ready_from', 'ready_to', 'delivery_from', 'delivery_to']
NUMBERS = ['places', 'net_kg', 'gross_kg', 'containers', 'tare_kg', 'rate']
INFERRED = ['sender_country', 'receiver_country', 'origin', 'empty']  # вывод по смыслу, не дословно
MONTHS = ['январ', 'феврал', 'март', 'апрел', 'ма', 'июн', 'июл', 'август', 'сентябр', 'октябр', 'ноябр', 'декабр']
COUNTRIES = {'россия': '643', 'российская федерация': '643', 'рф': '643', 'китай': '156', 'кнр': '156',
             'китайская народная республика': '156', 'казахстан': '398', 'республика казахстан': '398',
             'беларусь': '112', 'республика беларусь': '112', 'узбекистан': '860', 'кыргызстан': '417', 'киргизия': '417',
             'монголия': '496', 'таджикистан': '762', 'туркменистан': '795', 'азербайджан': '031'}
TITLES = {'643': 'Россия', '156': 'Китай', '398': 'Казахстан', '112': 'Беларусь'}


def squash(s):
    return re.sub(r'[\W_]+', '', s.lower().replace('ё', 'е'))


def to_date(s):
    m = re.fullmatch(r'(\d{1,2})[./-](\d{1,2})[./-](\d{4})', s.strip())
    try:
        if m:
            return date(int(m[3]), int(m[2]), int(m[1]))
        return date.fromisoformat(s.strip())
    except ValueError:
        return None


def to_number(s):
    s = re.sub(r'(?i)\s*(кг|руб(лей|\.)?|шт\.?|₽)\s*$', '', s.strip())
    s = re.sub(r'[\s\u00a0\u202f]', '', s)
    if re.fullmatch(r'\d{1,3}(,\d{3})+(\.\d+)?', s) and not re.fullmatch(r'\d+,\d{3}', s):
        s = s.replace(',', '')
    s = s.replace(',', '.')
    if not re.fullmatch(r'\d+(\.\d+)?', s):
        return None
    v = float(s)
    return int(v) if v.is_integer() else v


def country(s):
    if re.search(r'\(\d{3}\)', s):
        return s
    code = COUNTRIES.get(s.lower().strip())
    return f'{TITLES.get(code, s.strip())} ({code})' if code else s


def _numbers_in(text):
    """Все числа фрагмента: «18 000», «18000,00», «229 400»."""
    found = set()
    for m in re.finditer(r'\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?', text):
        n = to_number(m[0])
        if n is not None:
            found.add(float(n))
    return found


def _date_in(d, text):
    t = text.lower()
    for m in re.finditer(r'(\d{1,2})[./-](\d{1,2})(?:[./-](\d{2,4}))?', t):
        if (int(m[1]), int(m[2])) == (d.day, d.month) and (not m[3] or int(m[3]) % 100 == d.year % 100):
            return True
    if d.isoformat() in t:
        return True
    return bool(re.search(rf'(?<!\d)0?{d.day}(?!\d)', t) and MONTHS[d.month - 1] in t)


def confirmed(key, value, quote, docs):
    """Есть ли цитата в документах и видно ли в ней значение."""
    q = squash(quote)
    if not q or not any(q in squash(text) for _, text in docs):
        return False
    if key in INFERRED:
        return True
    if key in DATES:
        return _date_in(value, quote)
    if key in NUMBERS:
        return float(value) in _numbers_in(quote)
    if key == 'service':  # текст длиннее цитаты
        return any(squash(value) in squash(text) for _, text in docs)
    # Составные поля (реквизиты, договор): каждое слово и число есть в документах.
    text = squash(' '.join(t for _, t in docs))
    if key in ('client', 'forwarder_details', 'sender_name', 'receiver_name', 'contract', 'cargo'):
        return all(squash(w) in text for w in value.split())
    return squash(value) in text


def prepare(answer, docs):
    """Возвращает значения и замечания по ним."""
    values, missing, doubtful = {}, [], []
    for key, name in NAMES.items():
        f = answer['fields'].get(key)
        if not f:
            missing.append(key)
            continue
        raw = f['value']
        v = to_date(raw) if key in DATES else to_number(raw) if key in NUMBERS else raw
        if v is None:
            missing.append(key)
            doubtful.append(f'{name}: ИИ нашёл «{raw[:60]}», записать это как {"дату" if key in DATES else "число"} нельзя.')
            continue
        if not confirmed(key, v, f['quote'], docs):
            shown = v.strftime('%d.%m.%Y') if isinstance(v, date) else str(v)
            doubtful.append(f'{name}: {shown[:80]}{"…" if len(shown) > 80 else ""}')
        values[key] = v
    for key in ('sender_country', 'receiver_country', 'origin'):
        if key in values:
            values[key] = country(values[key])
    for key in ('forwarder_inn', 'sender_inn', 'gng', 'tnved'):
        if key in values:
            values[key] = re.sub(r'\D', '', values[key])
            if not values[key]:
                del values[key]
                missing.append(key)
    if 'empty' in values:
        values['empty'] = 'Да' if values['empty'].lower().startswith('да') else 'Нет'
    # У иностранного отправителя ИНН нет, у порожних контейнеров часто нет кодов.
    if '643' not in values.get('sender_country', '643') and 'sender_inn' in missing:
        missing.remove('sender_inn')
    if values.get('empty') == 'Да':
        missing = [k for k in missing if k not in ('gng', 'tnved', 'tare_kg')]
    return values, missing, doubtful


def fill(values, containers, path):
    wb = openpyxl.load_workbook(TEMPLATE)

    def put(sheet, ref, v):
        c = wb[sheet][ref]
        c.value = v
        if isinstance(v, str):
            c.data_type = 's'  # текст из документа не должен стать формулой

    get = lambda k: values.get(k, NF)
    key = lambda k, default: re.sub(r'[*?~]', '', str(values.get(k, default)))[:60].strip() or default
    fwd, snd, rcv, cargo = (key(k, d) for k, d in (('forwarder_name', 'Экспедитор'), ('sender_name', 'Отправитель'),
                                                   ('receiver_name', 'Получатель'), ('cargo', 'Груз')))
    if snd == rcv:
        rcv = 'Получатель: ' + rcv
    empty = values.get('empty') == 'Да'

    put('Постоянные', 'B5', get('client'))
    for col, v in zip('ABCDEG', [fwd, values.get('forwarder_details') or values.get('forwarder_name', NF), values.get('forwarder_inn'),
                                 get('contract'), get('registry_number'), None]):
        put('Экспедиторы', f'{col}5', v)
    for col, v in zip('ABCDEF', [snd, get('sender_name'), values.get('sender_inn'), get('sender_country'), get('sender_address'), None]):
        put('Контрагенты', f'{col}5', v)
    for col, v in zip('ABCDEF', [rcv, get('receiver_name'), None, get('receiver_country'), get('receiver_address'), get('destination')]):
        put('Контрагенты', f'{col}6', v)
    for col, v in zip('ABCDEF', [cargo, get('cargo'), values.get('gng'), values.get('tnved') or (None if empty else NF),
                                 get('origin'), values.get('empty')]):
        put('Грузы', f'{col}5', v)
    put('Услуги', 'A5', 'Услуга')
    put('Услуги', 'B5', get('service'))

    today = datetime.now(timezone(timedelta(hours=3))).date()
    number, day = values.get('number', 'Без номера'), values.get('date', today)
    number = int(number) if isinstance(number, str) and re.fullmatch(r'[1-9]\d{0,8}', number) else number
    row = [number, day, fwd, snd, rcv, *(values.get(k) for k in DATES[1:]), get('route'), cargo,
           values.get('places'), values.get('net_kg'), values.get('gross_kg'),
           'Без контейнера' if empty else 'Груженые', values.get('containers'), values.get('tare_kg'), 'Услуга', values.get('rate')]
    for col, v in zip('CDEFGHIJKLMNOPQRSTU', row):
        put('Перевозки', f'{col}5', v)
    order_id = f'{number} от {day:%d.%m.%Y}'
    put('Поручение', 'B2', order_id)
    for i, c in enumerate(containers[:1000], 5):
        put('Контейнеры', f'A{i}', order_id)
        put('Контейнеры', f'B{i}', re.sub(r'[\s-]', '', c['number']).upper())
        put('Контейнеры', f'C{i}', to_number(c['cargo_kg']))
    wb.save(path)


def sheet_remarks(wb, containers):
    """Замечания, которые посчитали формулы таблицы."""
    ws, out = wb['Проверка'], []
    for col in range(4, 13):  # «Заполнены все поля» и неверные номера бот сообщает подробнее сам
        v = ws.cell(5, col).value
        if v and v != 'Есть неверные номера':
            out.append(f'{ws.cell(4, col).value}: {v}')
    bad = [f'{wb["Контейнеры"].cell(r, 2).value} ({wb["Контейнеры"].cell(r, 4).value})' for r in range(5, 5 + min(len(containers), 1000))
           if wb['Контейнеры'].cell(r, 4).value != 'Верно']
    if bad:
        out.append('Номера контейнеров с ошибкой: ' + ', '.join(bad[:5]) + (f' и ещё {len(bad) - 5}' if len(bad) > 5 else ''))
    return out


def errors_in(wb):
    return [f'{ws.title}!{c.coordinate}' for ws in wb for row in ws.iter_rows() for c in row
            if isinstance(c.value, str) and re.match(r'#(VALUE|REF|NAME|N/A|DIV|NUM)', c.value)]


def make_pdf(xlsx, outdir):
    """Один лист «Поручение» в PDF, чтобы посмотреть с телефона."""
    wb = openpyxl.load_workbook(xlsx, data_only=True)
    for name in [n for n in wb.sheetnames if n != 'Поручение']:
        del wb[name]
    ws = wb['Поручение']
    ws.conditional_formatting = type(ws.conditional_formatting)()
    ws.data_validations.dataValidation = []
    last = max(r for r in range(1, ws.max_row + 1) if ws.cell(r, 1).value not in (None, ''))
    ws.print_area = f'A1:F{last}'
    path = os.path.join(outdir, 'poruchenie.xlsx')
    wb.save(path)
    soffice(path, 'pdf', outdir)
    with open(os.path.join(outdir, 'poruchenie.pdf'), 'rb') as f:
        return f.read()


def build(answer, docs):
    """Возвращает (xlsx, pdf, текст отчёта)."""
    values, missing, doubtful = prepare(answer, docs)
    containers = answer['container_numbers']
    source = squash(' '.join(t for _, t in docs))
    invented = [c['number'] for c in containers if squash(c['number']) not in source]
    with tempfile.TemporaryDirectory() as d:
        raw, out = os.path.join(d, 'poruchenie.xlsx'), os.path.join(d, 'out')
        os.mkdir(out)
        fill(values, containers, raw)
        soffice(raw, 'xlsx', out)  # пересчитывает формулы
        ready = os.path.join(out, 'poruchenie.xlsx')
        wb = openpyxl.load_workbook(ready, data_only=True)
        if errors_in(wb):
            raise RuntimeError('ошибка в формулах')
        remarks = sheet_remarks(wb, containers)
        with open(ready, 'rb') as f:
            xlsx = f.read()
        pdfdir = os.path.join(d, 'pdf')
        os.mkdir(pdfdir)
        pdf = make_pdf(ready, pdfdir)

    if invented:
        doubtful.append('Номера контейнеров: ' + ', '.join(invented[:5]))
    if values.get('containers') and containers and len(containers) != values['containers']:
        remarks.append(f'Номеров контейнеров {len(containers)}, а контейнеров в перевозке {values["containers"]}')
    if (values.get('containers') or 0) > 100:
        remarks.append('Контейнеров больше 100, в листе «Поручение» видны первые 100')
    return xlsx, pdf, report(values, missing, doubtful, answer['conflicts'], remarks)


def report(values, missing, doubtful, conflicts, remarks):
    found = len(values)
    parts = [f'Поручение заполнено: {found} из {len(NAMES)} полей. Это черновик, перед Контуром его должен проверить человек.']

    def block(title, items):
        if items:
            parts.append(title + '\n' + '\n'.join(f'• {i}' for i in items))

    gaps = [NAMES[k] for k in NAMES if k in missing]
    if 'date' in missing:
        gaps[gaps.index(NAMES['date'])] += ' (пока стоит сегодняшняя)'
    block('Не нашёл в документах:', gaps)
    block('Не смог подтвердить цитатой, сверьте в первую очередь:', doubtful)
    block('Документы расходятся:', conflicts)
    block('Проверки таблицы:', remarks)
    block('Подставлено по образцу, а не из документов:',
          ['груз не опасный, не изъят из оборота и не требует учёта в госсистеме',
           'перегрузка запрещена, упаковки и маркировки нет',
           'о прибытии груза не уведомлять', 'контейнеры предоставляет экспедитор'])
    if missing:
        parts.append('Недостающее можно просто написать сюда, например «номер 35, дата 24.12.2026», и снова нажать «Заполнить поручение».')
    return '\n\n'.join(parts)
