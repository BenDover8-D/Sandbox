"""Список договоров: читает таблицу Excel, ищет строку договора, добавляет или дополняет её и раскладывает файлы по папкам договоров.
В таблице меняются только нужные ячейки."""
import datetime
import io
import os
import re
import sys
import textwrap
import zipfile
from collections import Counter

import openpyxl
from lxml import etree

import llm
from check import LOOKALIKE, squash, to_date

if os.name == 'nt':
    import _winapi
    import msvcrt
else:
    import fcntl

# столбец узнаётся по заголовку (без пробелов и знаков), поэтому может стоять где угодно
COLUMNS = {'no': '^пп$', 'partner': 'наименованиеконтрагента', 'number': 'номердоговора', 'date': 'датадоговора', 'title': 'наименованиедоговора',
           'term': 'срокдействия', 'founding': 'учредительныхдокументов', 'in_do': 'наличиеконтрагентав1с', 'added': 'добавлениев1с',
           'status': 'статуссогласования', 'sent': 'направлениеитогов', 'sheet': 'листасогласования', 'notes': 'примечани'}
NEEDED = ('partner', 'number', 'date', 'title', 'term', 'status')
FORMS = set('ооо оао зао пао ао тоо ип чп гк llc llp ltd co corp inc limited company gmbh jsc компания общество с ограниченной ответственностью '
            'акционерное публичное закрытое открытое товарищество индивидуальный предприниматель'.split())
COPIES = 30
UNPRINTABLE = re.compile('[^\t\n\u0020-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]')  # таких знаков в файле Excel быть не может
NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
REL = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'


PRIVACY = ('Система не дала программе доступ к файлу. Если появился вопрос о доступе к папке, нажмите «Разрешить» и попробуйте ещё раз. '
           'Иначе включите доступ в «Системных настройках», раздел «Конфиденциальность и безопасность», «Файлы и папки».')


class ListError(Exception):
    """Текст ошибки показывается сотруднику."""


def text_of(v):
    if v is None:
        return ''
    if isinstance(v, datetime.datetime):
        return v.strftime('%d.%m.%Y')
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


class Table:
    """Таблица договоров в файле: где заголовок, какие столбцы, какие строки заняты."""

    def __init__(self, data):
        try:
            wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
        except Exception as e:
            raise ListError('Список не открывается. Нужен файл .xlsx без пароля.') from e
        for ws in wb.worksheets:
            for r in range(1, min(ws.max_row, 15) + 1):
                heads = {c.column: squash(text_of(c.value)) for c in ws[r] if c.value}
                cols = {k: next((c for c, h in heads.items() if re.search(rx, h)), None) for k, rx in COLUMNS.items()}
                if all(cols[k] for k in NEEDED):
                    self.sheet, self.head, self.cols = ws.title, r, {k: c for k, c in cols.items() if c}
                    self.titles = {k: ' '.join(text_of(ws.cell(r, c).value).split()) for k, c in self.cols.items()}
                    break
            else:
                continue
            break
        else:
            raise ListError('Не узнаю таблицу: нужны столбцы «Наименование контрагента», «Номер договора», «Дата договора», '
                            '«Наименование договора», «Срок действия договора», «Статус согласования».')
        self.rows = {}
        for r in range(self.head + 1, ws.max_row + 1):
            row = {k: text_of(ws.cell(r, c).value) for k, c in self.cols.items()}
            if row['partner'] or row['number'] or row['title']:
                self.rows[r] = row
        self.next_row = max(self.rows, default=self.head) + 1
        self.next_no = max([int(x['no']) for x in self.rows.values() if re.fullmatch('[0-9]{1,9}', x.get('no', ''))], default=0) + 1
        if any(c.value not in (None, '') for c in ws[self.next_row]):
            raise ListError(f'Под таблицей, в строке {self.next_row}, есть другая запись, поэтому непонятно, куда добавлять договор.')


def is_list(name, data):
    if name.lower().endswith(('.xlsx', '.xlsm')):
        try:
            return bool(Table(data))
        except ListError:
            pass
    return False


def number_key(s):
    return '' if squash(str(s)) in ('бн', 'безномера') else squash(str(s).upper().translate(LOOKALIKE))


def words(name):
    return [w for w in (squash(x) for x in re.split(r'[\s«»"“”.,()]+', name)) if w and w not in FORMS]


def similar(a, b):
    """Одна и та же компания? В листе согласования название бывает обрезано, поэтому сравниваются и начала слов."""
    a, b = sorted((words(a), words(b)), key=len)
    same = sum(any(x == y or min(len(x), len(y)) > 3 and (x.startswith(y) or y.startswith(x)) for y in b) for x in a)
    return bool(a) and same / len(a) >= 0.6


def same_contract(a, b):
    """a и b: словари с partner, number, date"""
    na, nb, da, db = number_key(a['number']), number_key(b['number']), to_date(a['date']), to_date(b['date'])
    company = similar(a['partner'], b['partner'])
    if na and nb:
        return na == nb and (company or da == db and da is not None or not a['partner'] or not b['partner'])
    return company and da is not None and da == db


def label(table, row):
    """Как назвать строку человеку: по столбцу «№ п/п», а если его нет, по номеру строки в Excel."""
    return table.rows.get(row, {}).get('no') or row


def match(table, found):
    """(номер строки или 0, подсказка человеку, похожая строка или 0)"""
    hits = [r for r, x in table.rows.items() if same_contract(x, found)]
    if hits:
        return hits[0], '' if len(hits) == 1 else 'Похожих строк несколько: № ' + ', '.join(str(label(table, r)) for r in hits) + '. Проверьте, та ли выбрана.', 0
    # тот же контрагент, у обоих договоров нет номера, а строка заполнена не до конца: это и есть та строка, в ней бывает неверная дата
    half = [r for r, x in table.rows.items() if similar(x['partner'], found['partner']) and not number_key(x['number']) and not number_key(found['number']) and not x.get('status')]
    if len(half) == 1:
        return half[0], f'Строка № {label(table, half[0])} с этим контрагентом заполнена не до конца, дополню её. Если договор другой, нажмите кнопку ниже.', 0
    near = [r for r, x in table.rows.items() if number_key(found['number']) and number_key(x['number']) == number_key(found['number'])]
    if near:
        return 0, f'Договор с таким номером уже есть в строке № {label(table, near[0])}, но контрагент другой.', near[0]
    near = [r for r, x in table.rows.items() if similar(x['partner'], found['partner'])]
    return (0, f'В списке уже есть договор с этим контрагентом, строка № {label(table, near[0])}. Если это он, выберите эту строку.', near[0]) if near else (0, '', 0)


def folder(root, values):
    """Папка договора: та, что уже есть, или путь для новой."""
    clean = lambda s: ' '.join(re.sub(r'[\\/:*?<>|]', '-', re.sub('["«»“”]', '', UNPRINTABLE.sub('', s))).split())
    number, day = values.get('number', ''), to_date(values.get('date', ''))
    name = clean(values.get('partner') or 'Контрагент не указан')[:80].strip(' .') + ', ' + (clean(number)[:50] if number_key(number) else 'без номера')
    name = (name + (f' от {day:%d.%m.%Y}' if day else '')).strip(' .')
    if not os.path.isdir(os.path.join(root, name)) and os.path.isdir(root):
        for old in sorted(os.listdir(root)):  # название могли потом уточнить, а папка уже есть
            m = re.fullmatch(r'(.+), (.+?)(?: от (\d\d\.\d\d\.\d{4}))?', old)
            if m and os.path.isdir(os.path.join(root, old)) and same_contract(
                    {'partner': m[1], 'number': m[2], 'date': m[3] or ''}, {'date': '', 'number': '', 'partner': '', **values}):
                return os.path.join(root, old)
    return os.path.join(root, name)


def saved(root, partner, number=''):
    """Папки договоров с этой компанией, новые первыми. Если номер договора известен и такая папка есть, только она. Без названия ищет по одному номеру."""
    out = []
    for name in os.listdir(root) if root and os.path.isdir(root) else ():
        m = re.fullmatch(r'(.+), (.+?)(?: от (\d\d\.\d\d\.\d{4}))?', name)
        if m and (similar(m[1], partner) if partner else number) and os.path.isdir(os.path.join(root, name)):
            out.append((to_date(m[3] or '') or datetime.date.min, number_key(m[2]), os.path.join(root, name)))
    named = [x for x in out if number and x[1] == number_key(number)]
    return [path for *_, path in sorted(named or (out if partner else ()), reverse=True)[:3]]


def keep(root, values, files, to=''):
    """Кладёт файлы в папку договора. Ничего не перезаписывает: такой же файл пропускает, другой с тем же именем получает номер. to: папка этого договора, если она уже есть."""
    try:
        to = to if to and os.path.isdir(to) else folder(root, {k: v for k, v in values.items() if v})
        os.makedirs(to, exist_ok=True)
        for name, data in files:
            base, ext = os.path.splitext(re.sub(r'[\\/:*?"<>|]', '-', UNPRINTABLE.sub('', name)).strip(' .') or 'документ')
            for n in range(1, 1000):
                path = os.path.join(to, base[:90].strip() + (f' ({n})' if n > 1 else '') + ext)
                if not os.path.exists(path):
                    with open(path + '.part', 'wb') as f:  # недописанный файл не должен выглядеть готовым
                        f.write(data)
                    os.replace(path + '.part', path)
                    break
                with open(path, 'rb') as f:
                    if f.read() == data:
                        break
    except OSError as e:
        raise ListError(f'Не удалось сохранить файлы в папку «{root}». Строка в список не записана. ' + (
            PRIVACY if isinstance(e, PermissionError) and sys.platform == 'darwin' else
            'Проверьте, что папка доступна и на диске есть место, или выберите другую.')) from e
    return to


def _parts(z, sheet):
    """(путь к листу внутри файла, отсчёт дат с 1904 года)"""
    book = etree.fromstring(z.read('xl/workbook.xml'))
    rid = next(s.get(REL + 'id') for s in book.iter(NS + 'sheet') if s.get('name') == sheet)
    rels = etree.fromstring(z.read('xl/_rels/workbook.xml.rels'))
    target = next(r.get('Target') for r in rels if r.get('Id') == rid)
    pr = book.find(NS + 'workbookPr')
    return target.lstrip('/') if target.startswith('/') else 'xl/' + target, pr is not None and pr.get('date1904') in ('1', 'true')


def _col(ref):
    return openpyxl.utils.column_index_from_string(re.match('[A-Z]+', ref)[0])


def _put(row, col, value, style):
    ref = openpyxl.utils.get_column_letter(col) + row.get('r')
    cells = {_col(c.get('r')): c for c in row}
    c = cells.get(col)
    if c is None:
        c = etree.Element(NS + 'c', r=ref)
        row.insert(sum(k < col for k in cells), c)
    if style is not None:
        c.set('s', style)
    for child in list(c):
        c.remove(child)
    c.attrib.pop('t', None)
    if isinstance(value, int):
        etree.SubElement(c, NS + 'v').text = str(value)
    elif value:  # текст не может стать формулой
        c.set('t', 'inlineStr')
        t = etree.SubElement(etree.SubElement(c, NS + 'is'), NS + 't')
        t.text = value
        t.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')


def edit(data, row, values):
    """Новое содержимое файла. row: номер строки или 0 (добавить); values: {код столбца: текст}. Возвращает (файл, номер строки)."""
    table = Table(data)
    new, target = not row, row or table.next_row
    before = table.rows.get(target, {})
    values = {k: UNPRINTABLE.sub('', str(v)).strip()[:5000] for k, v in values.items() if k in table.cols and k != 'no'}
    if d := to_date(values.get('date', '')):
        values['date'] = d.strftime('%d.%m.%Y')
    if new and 'no' in table.cols:
        values['no'] = str(table.next_no)
    values = {k: v for k, v in values.items() if v != before.get(k, '')}
    src = zipfile.ZipFile(io.BytesIO(data))
    part, base1904 = _parts(src, table.sheet)
    root = etree.fromstring(src.read(part))
    lock = root.find(NS + 'sheetProtection')
    if lock is not None and lock.get('sheet') in ('1', 'true'):
        raise ListError('Лист защищён от изменений. Снять защиту может тот, кто её поставил.')
    body = root.find(NS + 'sheetData')
    lines = {int(r.get('r')): r for r in body}
    line = lines.get(target)
    if line is None:
        line = etree.Element(NS + 'row', r=str(target))
        body.insert(sum(r < target for r in lines), line)
    styles = {k: {True: Counter(), False: Counter()} for k in table.cols}  # самое частое оформление столбца, отдельно для чисел и текста
    for r in table.rows:
        cells = {_col(c.get('r')): c for c in lines[r]}
        for k, c in table.cols.items():
            if c in cells:
                styles[k][cells[c].get('t') is None and cells[c].find(NS + 'v') is not None][cells[c].get('s')] += 1
    widths = {i: float(c.get('width')) for c in root.iter(NS + 'col') for i in range(int(c.get('min')), min(int(c.get('max')), 60) + 1)}
    height = 1
    for k, c in table.cols.items():
        if k not in values and not new:
            continue
        v, d = values.get(k, ''), to_date(values.get(k, '')) if k == 'date' else None
        if d:
            v = (d - datetime.date(1899, 12, 30)).days - (1462 if base1904 else 0)
        elif k == 'no':
            v = int(v)
        usual = styles[k][isinstance(v, int)] or styles[k][not isinstance(v, int)]
        _put(line, c, v, usual.most_common(1)[0][0] if usual and (new or d) else None)
        if isinstance(v, str):
            wide = max(4, int(widths.get(c, 9)) - 1)
            height = max(height, sum(max(1, len(textwrap.wrap(p, wide))) for p in v.split('\n')))
    if new or 15 * height > float(line.get('ht') or 15):
        line.set('ht', str(min(409, 15 * height)))
        line.attrib.pop('customHeight', None)
    size = root.find(NS + 'dimension')
    if size is not None and ':' in size.get('ref'):
        a, b = size.get('ref').split(':')
        if int(re.sub(r'\D', '', b)) < target:
            size.set('ref', f'{a}:{re.sub(r"[0-9]", "", b)}{target}')
    out = _pack(src, part, root)
    _compare(data, out, table, target, values)
    return out, target


def cut(data, row):
    """Файл без одной строки договора: строки под ней поднимаются. Номера «№ п/п» остаются прежними, по ним люди узнают договоры."""
    table = Table(data)
    src = zipfile.ZipFile(io.BytesIO(data))
    part, _ = _parts(src, table.sheet)
    root = etree.fromstring(src.read(part))
    lock, body = root.find(NS + 'sheetProtection'), root.find(NS + 'sheetData')
    if lock is not None and lock.get('sheet') in ('1', 'true'):
        raise ListError('Лист защищён от изменений. Снять защиту может тот, кто её поставил.')
    merged = [m for m in root.iter(NS + 'mergeCell') if max(map(int, re.findall('[0-9]+', m.get('ref')))) >= row]
    if merged or any(root.find('.//' + NS + t) is not None for t in ('f', 'tableParts', 'legacyDrawing', 'drawing', 'hyperlink')):
        raise ListError('В файле есть формулы, примечания, ссылки или объединённые ячейки, поэтому удалить строку сам не могу. Удалите её в Excel и пришлите мне файл сюда, я поставлю его вместо текущего.')
    for line in list(body):
        n = int(line.get('r'))
        if n == row:
            body.remove(line)
        elif n > row:
            line.set('r', str(n - 1))
            for c in line:
                c.set('r', re.sub('[0-9]+', str(n - 1), c.get('r')))
    out = _pack(src, part, root)
    want = [x for r, x in table.rows.items() if r != row]
    try:
        fine = list(Table(out).rows.values()) == want if want else True
    except ListError:
        fine = False
    if not fine:
        raise ListError('Не получилось аккуратно удалить строку, список не изменён. Удалите её в Excel и пришлите мне файл сюда.')
    return out


def _pack(src, part, root):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        for i in src.infolist():
            z.writestr(i, etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True) if i.filename == part else src.read(i), i.compress_type)
    return out.getvalue()


def pairs(old, new):
    """Что изменил человек в своём файле: ([(строка была, строка стала)], [удалённые], [новые]). Строки узнаются по договору, потом по номеру и контрагенту."""
    a, b, out = dict(old.rows), dict(new.rows), []

    def take(test):
        for r, x in list(a.items()):
            hits = [q for q, y in b.items() if test(x, y)]
            if len(hits) == 1 and sum(test(z, b[hits[0]]) for z in a.values()) == 1:
                out.append((r, hits[0]))
                del a[r], b[hits[0]]
    same = lambda *keys: lambda x, y: all(x.get(k, '') == y.get(k, '') for k in keys)
    take(lambda x, y: x == y)
    take(lambda x, y: same('no')(x, y) and (same_contract(x, y) or similar(x['partner'], y['partner'])))
    take(same_contract)
    take(lambda x, y: similar(x['partner'], y['partner']))
    take(lambda x, y: bool(number_key(x['number'])) and number_key(x['number']) == number_key(y['number']))
    take(lambda x, y: same('no')(x, y) and bool(x['partner']))
    if len(a) == len(b) == 1 or len([r for r, x in a.items() if x['partner']]) == len(b) == 1:  # осталась одна строка здесь и одна там
        r = next((r for r, x in a.items() if x['partner']), next(iter(a)))
        q = next(iter(b))
        out.append((r, q))
        del a[r], b[q]
    return sorted((p for p in out if old.rows[p[0]] != new.rows[p[1]]), key=lambda p: p[1]), sorted(a), sorted(b)


def _compare(old, new, table, target, values):
    """Перечитывает готовый файл: нужное записано, остальное не изменилось."""
    a, b = (openpyxl.load_workbook(io.BytesIO(x)) for x in (old, new))
    mine = {(table.sheet, target, table.cols[k]): v for k, v in values.items()}
    ok = a.sheetnames == b.sheetnames
    for wa, wb in zip(a.worksheets, b.worksheets):
        for r in range(1, max(wa.max_row, wb.max_row) + 1):
            for c in range(1, max(wa.max_column, wb.max_column) + 1):
                got, key = wb.cell(r, c).value, (wa.title, r, c)
                ok &= text_of(got).split() == mine[key].split() if key in mine else got == wa.cell(r, c).value
    if not ok:
        raise ListError('Файл устроен необычно, программа не смогла записать строку без потерь. Файл не изменён.')


def holder(path):
    """Кто открыл файл в Excel: имя записано в служебном файле ~$… рядом. None: такого файла нет."""
    try:
        with open(os.path.join(os.path.dirname(path), '~$' + os.path.basename(path)), 'rb') as f:
            raw = f.read(200)
    except OSError:
        return None
    for at in (54, 55):
        n = int.from_bytes(raw[at:at + 2], 'little')
        name = raw[at + 2:at + 2 + 2 * n].decode('utf-16-le', 'replace')
        if 0 < n <= 52 and name.isprintable() and '\ufffd' not in name:
            return name.strip()
    return raw[1:1 + raw[0]].decode('cp1251', 'replace').strip() if raw else ''


def _busy(path):
    who = holder(path)
    return ListError('Список сейчас открыт' + (f' у сотрудника: {who}' if who else ' в Excel или его записывает другой сотрудник') +
                     '. Закройте файл и нажмите кнопку ещё раз, ничего не пропадёт.')


def _open(path):
    """Открывает файл так, чтобы никто другой не мог писать в него одновременно."""
    if os.name != 'nt':
        if holder(path) is not None:
            raise _busy(path)
        f = open(path, 'r+b')
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            raise _busy(path)
        return f
    try:  # чтение и запись; другим разрешено только читать
        h = _winapi.CreateFile(path, 0xC0000000, 1, 0, 3, 0x80, 0)
    except OSError as e:
        if e.winerror in (32, 33):
            raise _busy(path) from e
        raise
    return os.fdopen(msvcrt.open_osfhandle(h, os.O_RDWR | os.O_BINARY), 'r+b')


def load(path):
    try:
        with open(path, 'rb') as f:
            return f.read()
    except OSError as e:
        raise ListError(f'Не удалось открыть список: {path}. ' + (PRIVACY if isinstance(e, PermissionError) and sys.platform == 'darwin' else
                                                                 'Проверьте, что файл на месте и у вас есть к нему доступ.')) from e


def save(path, row, values, check):
    """Записывает строку. check(таблица) вызывается на свежем содержимом файла и может отказаться. Возвращает (номер строки, где копия)."""
    def make(old):
        check(Table(old))
        return edit(old, row, values)
    return change(path, make)


def change(path, make):
    """Меняет файл списка: make(прежнее содержимое) возвращает (новое содержимое, что угодно). Прежнее остаётся в копиях. Возвращает (что угодно, где копия)."""
    try:
        with _open(path) as f:
            old = f.read()
            new, target = make(old)
            folder = os.path.join(llm.data_dir(), 'kopii')
            os.makedirs(folder, exist_ok=True)
            name, ext = os.path.splitext(os.path.basename(path))
            copy = os.path.join(folder, f'{name} {datetime.datetime.now():%Y-%m-%d %H-%M-%S}{ext}')
            while os.path.exists(copy):
                copy = f'{os.path.splitext(copy)[0]}+{ext}'
            with open(copy, 'xb') as c:
                c.write(old)
            try:
                _write(f, new)
            except OSError:
                _write(f, old)
                raise
    except PermissionError as e:
        raise ListError(PRIVACY if sys.platform == 'darwin' else 'Нет права изменять этот файл. Попросите доступ на запись у администратора.') from e
    except OSError as e:
        raise ListError(f'Не удалось записать список: {e.strerror or type(e).__name__}.') from e
    for p in sorted(os.listdir(folder), key=lambda n: os.path.getmtime(os.path.join(folder, n)))[:-COPIES]:
        os.remove(os.path.join(folder, p))
    return target, copy


def _write(f, data):
    f.seek(0)
    f.write(data)
    f.truncate()
    f.flush()
    os.fsync(f.fileno())
