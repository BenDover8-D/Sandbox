"""Достаёт текст из файлов. Всё происходит в памяти этого компьютера, на диск документы не пишутся. Сканы читает Tesseract."""
import bisect
import concurrent.futures
import io
import os
import re
import statistics
import subprocess
import unicodedata
import zipfile
import zlib

import docx
import openpyxl
import pdfplumber
import pypdfium2
import xlrd
from docx.table import Table
from docx.text.paragraph import Paragraph
from PIL import Image, ImageOps

import ramki
import stolbcy

IMAGES = ('.jpg', '.jpeg', '.png', '.tif', '.tiff', '.bmp')
SUPPORTED = ('.pdf', '.docx', '.xlsx', '.xlsm', '.xls', '.txt', '.csv') + IMAGES
MAX_FILE, MAX_UNZIPPED, MAX_ZIPPED = 50 * 1024 * 1024, 200 * 1024 * 1024, 200  # размер одного файла, всех вместе и сколько файлов может быть в архиве
MAX_SCAN_PAGES = 40
WORKERS = max(1, (os.cpu_count() or 4) // 2)  # столько страниц распознаётся сразу, остальной процессор остаётся другим программам
Image.MAX_IMAGE_PIXELS = 120_000_000
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


JUNK = {**dict.fromkeys((0xad, 0x200b, 0x200c, 0x200d, 0x200e, 0x200f, 0x2060, 0xfeff)), **{c: ' ' for c in (*range(9), *range(14, 32), *range(127, 160), 0x3000)},
        **dict.fromkeys((0xb, 0xc, 0xd, 0x85, 0x2028, 0x2029), '\n'), **{c: chr(c - 0xfee0) for c in range(0xff01, 0xff5f)}}  # широкие китайские цифры и двоеточия становятся обычными
CODES = re.compile(r'\(cid:\d+\)|[\ue000-\uf8ff\ufffd]')


class ReadError(Exception):
    """Текст ошибки показывается сотруднику."""


def file_name(name):
    return ''.join(ch for ch in os.path.basename(name.replace('\\', '/')) if ch not in '<>"\r\n')[:150] or 'файл'


def _zip_name(i):
    """Русские имена в архиве записывают по-разному: Windows без пометки в кодировке 866, Mac без пометки в UTF-8, 7-Zip с пометкой."""
    name = i.filename
    if not i.flag_bits & 0x800:
        try:
            raw = name.encode('cp437')
            try:
                name = raw.decode('utf-8')
            except UnicodeDecodeError:
                name = raw.decode('cp866')
                if re.search('[\u2500-\u259f]', name):  # рамок в русских именах не бывает: значит, кодировка Windows-1251 или китайская
                    name = raw.decode('cp1251', errors='replace')
                    if not re.fullmatch('[\\x20-\\x7eА-яЁё№«»–—]+', name):
                        name = raw.decode('gb18030', errors='replace')
        except UnicodeEncodeError:
            pass
    return unicodedata.normalize('NFC', name.replace('\\', '/'))


def unpack(name, data):
    """([(имя, содержимое, папка внутри архива)], [что пропущено и почему]). Обычный файл возвращается как есть. Архив раскрывается только в памяти."""
    ext = os.path.splitext(name)[1].lower()
    if ext in ('.rar', '.7z', '.tar', '.gz', '.tgz'):
        raise ReadError(f'архивы {ext} программа не открывает. Сделайте обычный архив ZIP или пришлите сами файлы.')
    if ext != '.zip':
        return [(file_name(name), data, '')], []
    files, bad, left = [], [], MAX_UNZIPPED

    def walk(data, where, depth):
        nonlocal left
        try:
            z = zipfile.ZipFile(io.BytesIO(data))
        except (zipfile.BadZipFile, ValueError, OSError) as e:
            raise ReadError('архив не открывается, возможно, он повреждён.') from e
        for i in z.infolist():
            path = [x for x in _zip_name(i).split('/') if x not in ('', '.', '..')]
            if i.is_dir() or not path or '__MACOSX' in path or re.match(r'\.|~\$|(thumbs\.db|desktop\.ini)$', path[-1], re.I):
                continue  # папки и служебные файлы Windows, Mac и Office
            if i.flag_bits & 1:
                raise ReadError('архив закрыт паролем. Распакуйте его у себя и пришлите файлы или архив без пароля.')
            if len(files) + len(bad) >= MAX_ZIPPED:
                raise ReadError(f'в архиве больше {MAX_ZIPPED} файлов. Разделите его на части.')
            title, folder = file_name(path[-1]), [*where, *path[:-1]]
            try:
                with z.open(i) as f:  # размер в архиве может быть указан неверно, поэтому считается то, что распаковалось на самом деле
                    got = f.read(min(MAX_FILE, left) + 1)
            except (NotImplementedError, zipfile.BadZipFile, zlib.error, EOFError, OSError, RuntimeError):
                bad.append(f'{title}: не распаковывается')
                continue
            left -= len(got)
            if left < 0:
                raise ReadError(f'в архиве больше {MAX_UNZIPPED // 1024 ** 2} МБ файлов. Разделите его на части.')
            if len(got) > MAX_FILE:
                bad.append(f'{title}: файл больше {MAX_FILE // 1024 ** 2} МБ')
            elif title.lower().endswith('.zip'):
                if depth:
                    try:
                        walk(got, [*folder, os.path.splitext(title)[0]], depth - 1)
                    except ReadError as e:
                        if left < 0 or len(files) + len(bad) >= MAX_ZIPPED:
                            raise
                        bad.append(f'{title}: {e}')
                else:
                    bad.append(f'{title}: архив внутри архива слишком глубоко')
            else:
                files.append((title, got, ' / '.join(folder)[-150:]))
    walk(data, [], 2)
    if not files and not bad:
        raise ReadError('архив пустой.')
    return files, bad


def clean(text):
    """Убирает знаки, которых не видно: они мешают находить номера и портят файл Excel."""
    text = text.replace('\r\n', '\n').translate(JUNK).encode('utf-8', 'ignore').decode()
    return CODES.sub(' ', re.sub(r'(?![0-9])\d', lambda m: str(unicodedata.decimal(m[0])), text))


def _tesseract():
    """(программа, её окружение): своя, если лежит рядом, иначе установленная в системе."""
    own = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tesseract')
    exe, env = os.path.join(own, 'tesseract.exe' if os.name == 'nt' else 'tesseract'), {**os.environ, 'OMP_THREAD_LIMIT': '1'}
    return (exe, {**env, 'TESSDATA_PREFIX': os.path.join(own, 'tessdata')}) if os.path.exists(exe) else ('tesseract', env)


def _tsv(image):
    """Слова с картинки по строкам: [(верх, низ, [(слово, слева, справа)])]"""
    page = io.BytesIO()
    image.save(page, 'PNG', compress_level=1)
    exe, env = _tesseract()
    try:
        r = subprocess.run([exe, 'stdin', 'stdout', '-l', 'rus+eng', '--psm', '6', '-c', 'tessedit_create_tsv=1'], input=page.getvalue(), capture_output=True,
                           timeout=240, creationflags=NO_WINDOW, env=env)
    except FileNotFoundError:
        raise ReadError('программа для чтения сканов не установлена.')
    except subprocess.TimeoutExpired:
        raise ReadError('скан распознаётся слишком долго.')
    if r.returncode:
        raise ReadError('скан не удалось распознать.')
    lines = {}
    for row in r.stdout.decode('utf-8', errors='replace').split('\n')[1:]:
        c = row.split('\t')
        if len(c) > 11 and c[11].strip():
            x, y, w, h = map(int, c[6:10])
            lines.setdefault(tuple(map(int, c[1:5])), []).append((c[11].strip(), x, x + w, y, y + h))
    return [(statistics.median(w[3] for w in row), statistics.median(w[4] for w in row), sorted((w[:3] for w in row), key=lambda w: w[1])) for _, row in sorted(lines.items())]


def ocr(image):
    """Страница скана для stolbcy.join: строки слов, таблицы, размер шрифта"""
    image = ImageOps.exif_transpose(image).convert('L')
    if max(image.size) < 1800:  # мелкие фото читаются лучше после увеличения
        k = 1800 / max(image.size)
        image = image.resize((int(image.width * k), int(image.height * k)))
    image, tables, pictures = ramki.read(image)
    cells = []
    for sheet, starts in ramki.column(pictures):
        texts = [[] for _ in starts]
        for top, bottom, words in _tsv(sheet):
            texts[max(0, bisect.bisect(starts, (top + bottom) / 2) - 1)].append(' '.join(w[0] for w in words))
        cells += texts
    lines = _tsv(image)
    em = 1.4 * statistics.median([b - a for a, b, _ in lines] or [30])
    return lines, [(top, [[[] if c is None else cells[c] for c in row] for row in rows]) for top, *_, rows in tables], em


def _broken(text):
    """В этом PDF вместо букв номера знаков или пустые квадраты: прочитать его можно только как картинку."""
    codes = len(CODES.findall(text))
    return codes > 5 and codes > len(re.findall(r'\w', CODES.sub('', text))) / 4


def _russian(text):
    """Старые программы пишут в PDF русский текст так, что он читается как «Äîãîâîð»."""
    strange = len(re.findall('[À-ÿ]', text))
    return ''.join(bytes([ord(c)]).decode('cp1251', 'replace') if 127 < ord(c) < 256 else c for c in text) if strange > 20 and strange > len(re.findall('[a-zA-Zа-яА-Я]', text)) else text


def _page(page):
    """Страница PDF для stolbcy.join. Таблицы в рамках читаются по ячейкам, остальное складывается из слов."""
    words = page.extract_words(x_tolerance=1.5)
    if not words:
        return [], [], 10
    em, tables = statistics.median(w['bottom'] - w['top'] for w in words), []
    if 5 < len(page.edges) < 5000:
        for t in page.find_tables():
            if max(len(r.cells) for r in t.rows) > 1 and sum(map(bool, t.cells)) > 1:
                tables.append((t.bbox, [[_russian(c or '').split('\n') for c in row] for row in t.extract(x_tolerance=1.5)]))
    inside = lambda w, box: box[0] <= (w['x0'] + w['x1']) / 2 <= box[2] and box[1] <= (w['top'] + w['bottom']) / 2 <= box[3]
    rest = [(w['text'], w['x0'], w['x1'], w['top'], w['bottom']) for w in words if not any(inside(w, box) for box, _ in tables)]
    return stolbcy.lines(rest, em), [(box[1], rows) for box, rows in tables], em


def _pdf(data):
    pages, scans = [], []
    pictures = pypdfium2.PdfDocument(data)
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf, concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
            for i, page in enumerate(pdf.pages):
                seen, scan = _page(page), None
                text = _russian(stolbcy.join([seen]))
                empty, broken = len(text.strip()) < 30 and bool(page.images), _broken(text)
                stamped = len(text) < 600 and any(x['width'] * x['height'] > page.width * page.height / 2 for x in page.images)  # скан, поверх которого есть только штамп
                if (empty or broken) and len(scans) == MAX_SCAN_PAGES:
                    raise ReadError(f'в файле больше {MAX_SCAN_PAGES} страниц-сканов. Оставьте только нужные.')
                if (empty or broken or stamped) and len(scans) < MAX_SCAN_PAGES:
                    if len(scans) >= WORKERS:  # не больше нескольких картинок в памяти сразу
                        scans[-WORKERS].exception()
                    scan = pool.submit(ocr, pictures[i].render(scale=300 / 72).to_pil().convert('L'))
                    scans.append(scan)
                pages.append((seen, len(text), scan, empty or broken))
                page.close()
            read = [(seen, long, scan and scan.result(), sure) for seen, long, scan, sure in pages]
    finally:
        pictures.close()
    pages = [(scan, True) if scan and (sure or len(stolbcy.join([scan])) > 1.3 * long) else (seen, False) for seen, long, scan, sure in read]
    return _russian(stolbcy.join([x for x, _ in pages])), any(x for _, x in pages)


def _pictures(data):
    """Скан, вставленный картинкой в Word или Excel."""
    out = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for n in [n for n in z.namelist() if '/media/' in n and n.lower().endswith(IMAGES)][:MAX_SCAN_PAGES]:
            with Image.open(io.BytesIO(z.read(n))) as image:
                if min(image.size) > 400:  # мельче бывают только логотипы и печати
                    out.append(ocr(image))
    return stolbcy.join(out)


def _words(cell):
    """Абзацы ячейки Word. Перенос строки и табуляция внутри абзаца тоже разделяют слова."""
    out = ['']
    for t in cell.iter():
        tag = t.tag.rsplit('}', 1)[-1] if isinstance(t.tag, str) else ''
        if tag == 'p':
            out.append('')
        out[-1] += (t.text or '') if tag == 't' else ' ' if tag in ('br', 'cr', 'tab') else ''
    return out


def _docx(data):
    d, out = docx.Document(io.BytesIO(data)), []
    for section in d.sections:
        out += [p.text for p in section.header.paragraphs]
    for block in d.iter_inner_content():
        if isinstance(block, Paragraph):
            out.append(block.text)
        elif isinstance(block, Table):
            rows = []
            for row in block.rows:
                cells = [c._tc for c in row.cells]  # объединённые ячейки повторяются
                rows.append([[] if i and tc is cells[i - 1] else _words(tc) for i, tc in enumerate(cells)])
            out += stolbcy.table(rows)
    return '\n'.join(out)


def _cell(v):
    if v is None:
        return ''
    if hasattr(v, 'strftime'):
        return v.strftime('%d.%m.%Y')
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _rows(rows):
    """Строки листа Excel. Столбцы, пустые на всём листе, пропускаются, остальные стоят на своих местах: по ним видно, к какому заголовку относится число."""
    rows = [r for r in rows if any(r)]
    used = [i for i in range(max(map(len, rows), default=0)) if any(i < len(r) and r[i].strip() for r in rows)]
    return [' | '.join(r[i] if i < len(r) else '' for i in used).rstrip(' |') for r in rows]


def _xlsx(data):
    wb, out = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True), []
    for ws in wb:
        out.append(f'Лист «{ws.title}»')
        out += _rows([_cell(v) for v in row] for row in ws.iter_rows(values_only=True))
    return '\n'.join(out)


def _xls(data):
    wb, out = xlrd.open_workbook(file_contents=data), []
    for ws in wb.sheets():
        out.append(f'Лист «{ws.name}»')
        out += _rows([_cell(xlrd.xldate_as_datetime(c.value, wb.datemode) if c.ctype == xlrd.XL_CELL_DATE else c.value)
                      for c in ws.row(r)] for r in range(ws.nrows))
    return '\n'.join(out)


def _plain(data):
    try:
        return data.decode('utf-8-sig')
    except UnicodeDecodeError:
        return data.decode('cp1251', errors='replace')


def read(name, data):
    """Возвращает (текст, был ли скан)."""
    ext, scan = os.path.splitext(name)[1].lower(), False
    if len(data) > MAX_FILE:
        raise ReadError(f'файл больше {MAX_FILE // 1024 ** 2} МБ.')
    if ext == '.doc':
        raise ReadError('старый формат Word. Откройте файл в Word и сохраните как .docx или PDF.')
    if ext not in SUPPORTED:
        raise ReadError('такой формат программа не читает. Подойдут PDF, Word (.docx), Excel, фото или архив ZIP с ними.')
    try:
        if ext in ('.docx', '.xlsx', '.xlsm'):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED:
                    raise ReadError('файл слишком большой.')
        if ext in IMAGES:
            text, scan = stolbcy.join([ocr(Image.open(io.BytesIO(data)))]), True
        elif ext == '.pdf':
            text, scan = _pdf(data)
        else:
            text = {'.docx': _docx, '.xlsx': _xlsx, '.xlsm': _xlsx, '.xls': _xls, '.txt': _plain, '.csv': _plain}[ext](data)
            if ext in ('.docx', '.xlsx', '.xlsm') and len(re.sub(r'(?m)^Лист «.*»$|\W', '', text)) < 30 and (seen := _pictures(data)).strip():
                text, scan = text + '\n' + seen, True
    except ReadError:
        raise
    except Exception as e:
        raise ReadError('файл не открывается. Возможно, он повреждён или защищён паролем.') from e
    text = re.sub(r'[ \t\u00a0]{3,}', '  ', clean(text))
    text = re.sub(r'\n\s*\n+', '\n', text).strip()
    if not text:
        raise ReadError('в файле не нашлось текста.')
    return text, scan
