"""Достаёт текст из файлов. Всё происходит в памяти этого компьютера, на диск документы не пишутся. Сканы читает Tesseract."""
import bisect
import collections
import concurrent.futures
import io
import os
import re
import statistics
import subprocess
import unicodedata
import zipfile
import zlib

import openpyxl
from openpyxl.cell.rich_text import CellRichText, TextBlock
import pdfplumber
import pypdfium2
import xlrd
from PIL import Image, ImageOps

import bukvy
import check
import formaty
import foto
import kitai
import ramki
import stolbcy

IMAGES = ('.jpg', '.jpeg', '.jfif', '.png', '.tif', '.tiff', '.bmp', '.webp')
OFFICE = ('.docx', '.docm', '.doc', '.rtf', '.xlsx', '.xlsm', '.xls', '.txt', '.csv', '.htm', '.html')
MAIL = ('.eml', '.msg', '.mht', '.mhtml')
SUPPORTED = ('.pdf',) + OFFICE + IMAGES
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
    name = ''.join(ch for ch in os.path.basename(name.replace('\\', '/')) if ch not in '<>"\r\n')
    stem, ext = os.path.splitext(name)
    stem, ext = (stem, ext) if len(ext) < 12 else (name, '')
    return stem[:(230 if name.isascii() else 150) - len(ext)] + ext or 'файл'  # имена файлов Контура длинные, а без .xml их не узнать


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


def _logo(name, data):
    """Картинка из подписи письма: логотип, значок, полоска."""
    if not name.lower().endswith(('.gif', *IMAGES)):
        return False
    try:
        with Image.open(io.BytesIO(data)) as image:
            return min(image.size) <= 400
    except Exception:
        return name.lower().endswith('.gif')


def unpack(name, data):
    """([(имя, содержимое, папка внутри архива)], [что пропущено и почему]). Обычный файл возвращается как есть. Архив раскрывается только в памяти.
    Письмо .eml или .msg раскрывается так же: его текст и каждое вложение становятся отдельными документами."""
    ext = os.path.splitext(name)[1].lower()
    if ext in ('.rar', '.7z', '.tar', '.gz', '.tgz'):
        raise ReadError(f'архивы {ext} программа не открывает. Сделайте обычный архив ZIP или пришлите сами файлы.')
    if ext not in ('.zip', *MAIL):
        return [(file_name(name), data, '')], []
    files, bad, left = [], [], MAX_UNZIPPED

    def take(title, got, folder, depth):
        nonlocal left
        left -= len(got)
        if left < 0:
            raise ReadError(f'в архиве больше {MAX_UNZIPPED // 1024 ** 2} МБ файлов. Разделите его на части.')
        if len(got) > MAX_FILE:
            bad.append(f'{title}: файл больше {MAX_FILE // 1024 ** 2} МБ')
        elif title.lower().endswith(('.zip', *MAIL)):
            if not depth:
                bad.append(f'{title}: архив внутри архива слишком глубоко')
                return
            try:
                if title.lower().endswith('.zip'):
                    walk(got, [*folder, os.path.splitext(title)[0]], depth - 1)
                else:
                    post(title, got, folder, depth - 1)
            except ReadError as e:
                if left < 0 or len(files) + len(bad) >= MAX_ZIPPED:
                    raise
                bad.append(f'{title}: {e}')
        else:
            files.append((title, got, ' / '.join(folder)[-150:]))

    def post(title, data, folder, depth):
        try:
            text, inside = formaty.mail(title, data)
        except Exception as e:
            raise ReadError('письмо не открывается, возможно, оно повреждено.') from e
        if text.strip():
            files.append((os.path.splitext(title)[0] + '.txt', text.encode('utf-8', 'ignore'), ' / '.join(folder)[-150:]))
        for n, got in inside:
            n = file_name(n)
            if n.lower() == 'winmail.dat':
                bad.append(f'{n}: вложения спрятаны внутри, попросите прислать их ещё раз обычным письмом')
            elif got and not n.lower().endswith(('.p7s', '.ics', '.vcf', '.asc')) and not _logo(n, got):
                if len(files) + len(bad) >= MAX_ZIPPED:
                    raise ReadError(f'в письме больше {MAX_ZIPPED} файлов.')
                take(n, got, folder, depth)

    def walk(data, where, depth):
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
            take(title, got, folder, depth)
    if ext == '.zip':
        walk(data, [], 2)
    else:
        post(file_name(name), data, [], 2)
    if not files and not bad:
        raise ReadError('архив пустой.' if ext == '.zip' else 'в письме нет ни текста, ни вложений.')
    return files, bad


def clean(text):
    """Убирает знаки, которых не видно: они мешают находить номера и портят файл Excel."""
    text = text.replace('\r\n', '\n').translate(JUNK).encode('utf-8', 'ignore').decode()
    return check.labels(kitai.glued(CODES.sub(' ', re.sub(r'(?![0-9])\d', lambda m: str(unicodedata.decimal(m[0])), text))))


def _tesseract():
    """(программа, её окружение): своя, если лежит рядом, иначе установленная в системе."""
    own = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tesseract')
    exe, env = os.path.join(own, 'tesseract.exe' if os.name == 'nt' else 'tesseract'), {**os.environ, 'OMP_THREAD_LIMIT': '1'}
    return (exe, {**env, 'TESSDATA_PREFIX': os.path.join(own, 'tessdata')}) if os.path.exists(exe) else ('tesseract', env)


def _tsv(image, sure, lang='rus+eng'):
    """Слова с картинки по строкам: [(верх, низ, [(слово, слева, справа)])]. sure: сюда добавляется по каждому слову, уверенно ли оно прочитано."""
    page = io.BytesIO()
    image.save(page, 'PNG', compress_level=1)
    exe, env = _tesseract()
    try:
        read = lambda lang: subprocess.run([exe, 'stdin', 'stdout', '-l', lang, '--psm', '6', '-c', 'tessedit_create_tsv=1'], input=page.getvalue(), capture_output=True,
                                           timeout=240, creationflags=NO_WINDOW, env=env)
        r = read(lang)
        only = [c for row in read('chi_sim').stdout.decode('utf-8', errors='replace').split('\n')[1:] if len(c := row.split('\t')) > 11 and c[11].strip()] if lang.startswith('chi_sim+') else []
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
            if only and len(c[11].strip()) < 7 and re.fullmatch(r'[^\W\d_]+[:：]?', c[11].strip()) and not kitai.has(c[11]):  # «发货人» среди русского текста читается как «ЗАЛ»
                same = [o for o in only if x - 3 <= int(o[6]) and int(o[6]) + int(o[8]) / 2 <= x + w + 3 and y - h / 2 <= int(o[7]) + int(o[9]) / 2 <= y + 1.5 * h]
                same = [o for o in same if o[11].strip() not in ':：']
                if sum(len(o[11].strip()) for o in same) > 1 and all(kitai.has(o[11]) and float(o[10]) > 50 for o in same):
                    c[11], c[10] = ''.join(o[11].strip() for o in same) + ':' * (c[11].strip()[-1] in ':：'), str(min(float(o[10]) for o in same))
            lines.setdefault(tuple(map(int, c[1:5])), []).append((c[11].strip(), x, x + w, y, y + h))
            sure.append(Seen((len(c[11].strip()) > 3 or kitai.has(c[11])) and float(c[10]) > 70, float(c[10]) < 60, kitai.has(c[11]) and float(c[10]) > 70))
    return [(statistics.median(w[3] for w in row), statistics.median(w[4] for w in row), sorted((w[:3] for w in row), key=lambda w: w[1])) for _, row in sorted(lines.items())]


Seen = collections.namedtuple('Seen', 'sure weak han')  # о каждом слове скана: прочитано уверенно, прочитано плохо, это уверенно прочитанные иероглифы


def ocr(image):
    """Страница скана для stolbcy.join: строки слов, таблицы, размер шрифта"""
    image = foto.sheet(ImageOps.exif_transpose(image).convert('L'), 3000)
    if max(image.size) < 1800:  # мелкие фото читаются лучше после увеличения
        k = 1800 / max(image.size)
        image = image.resize((int(image.width * k), int(image.height * k)))
    page, sure = _page_words(image)
    if doubt := sum(w.weak for w in sure) > max(5, 0.12 * len(sure)):  # похоже на другой язык: в одном скане бывают и русский, и китайский
        page, sure = max((page, sure), _chinese(image), key=lambda x: (sum(w.han for w in x[1]) > 5, x[1] is sure))
    for angle in (180, 90, 270):  # лист могли положить в сканер боком или вверх ногами: тогда уверенно прочитанных слов почти нет
        if sum(w.sure for w in sure) > max(3, 0.15 * len(sure)):
            break
        other, words = (_chinese if doubt else _page_words)(image.rotate(angle, expand=True))
        page, sure = (other, words) if sum(w.sure for w in words) > sum(w.sure for w in sure) + 3 else (page, sure)
    return page


def _chinese(image):
    try:
        return _page_words(image, 'chi_sim+rus+eng')
    except ReadError:  # китайского словаря рядом с программой нет: остаётся то, что прочиталось по-русски
        return _page_words(image)


def _page_words(image, lang='rus+eng'):
    image, tables, pictures = ramki.read(image)
    cells, sure = [], []
    for sheet, starts in ramki.column(pictures):
        texts = [[] for _ in starts]
        for top, bottom, words in _tsv(sheet, sure, lang):
            texts[max(0, bisect.bisect(starts, (top + bottom) / 2) - 1)].append((' '.join(w[0] for w in words), words[0][1] - ramki.GAP, words[-1][2] - ramki.GAP))
        cells += texts
    pad = min((x[1] for c in cells for x in c), default=0)
    cells = [stolbcy.mended([(t, b - a) for t, a, b in c], p.width - 2 * max(0, pad)) for c, p in zip(cells, pictures)]
    lines = _tsv(image, sure, lang)
    em = 1.4 * statistics.median([b - a for a, b, _ in lines] or [30])
    return (lines, [(top, [[[] if c is None else cells[c] for c in row] for row in rows]) for top, *_, rows in tables], em), sure


def _broken(text):
    """В этом PDF вместо букв номера знаков или пустые квадраты: прочитать его можно только как картинку."""
    codes = len(CODES.findall(text))
    return codes > 5 and codes > len(re.findall(r'\w', CODES.sub('', text))) / 4


def _russian(text):
    """Старые программы пишут в PDF русский текст так, что он читается как «Äîãîâîð»."""
    strange = len(re.findall('[À-ÿ]', text))
    return ''.join(bytes([ord(c)]).decode('cp1251', 'replace') if 127 < ord(c) < 256 else c for c in text) if strange > 20 and strange > len(re.findall('[a-zA-Zа-яА-Я]', text)) else text


def _mended(page, t, texts):
    """Слова, оборванные в узких ячейках, снова целые."""
    torn = lambda c: len(c) > 1 and any(a.strip() and b.strip() and len(a.split()[-1] + b.split()[0]) >= max(map(len, c)) for a, b in zip(c, c[1:]))
    if not any(torn(c) for row in texts for c in row):
        return texts
    pad = min((min(w['x0'] for w in inside) - box[0] for r in t.rows for box in r.cells if box and (inside := [w for w in page.extract_words(x_tolerance=1.5) if box[0] <= w['x0'] < box[2] and box[1] <= w['top'] < box[3]])), default=0) if len(texts) * len(texts[0]) < 200 else 5
    for r, row in zip(t.rows, texts):
        for i, (box, c) in enumerate(zip(r.cells, row)):
            if box and torn(c):
                seen = page.crop(box, strict=False).extract_text_lines(x_tolerance=1.5, strip=True, return_chars=False)
                if [x['text'] for x in seen] == [x.strip() for x in c if x.strip()]:
                    row[i] = stolbcy.mended([(x['text'], x['x1'] - x['x0']) for x in seen], box[2] - box[0] - 2 * max(0, pad))
    return texts


def _page(page):
    """Страница PDF для stolbcy.join. Таблицы в рамках читаются по ячейкам, остальное складывается из слов."""
    words = page.extract_words(x_tolerance=1.5)
    if not words:
        return [], [], 10
    em, tables = statistics.median(w['bottom'] - w['top'] for w in words), []
    if 4 < len(page.edges) < 5000:
        for t in page.find_tables():
            if max(len(r.cells) for r in t.rows) > 1 and sum(map(bool, t.cells)) > 1:
                texts = [[_russian(c or '').split('\n') for c in row] for row in t.extract(x_tolerance=1.5)]
                tables.append((t.bbox, _mended(page, t, texts)))
    inside = lambda w, box: box[0] <= (w['x0'] + w['x1']) / 2 <= box[2] and box[1] <= (w['top'] + w['bottom']) / 2 <= box[3]
    rest = [(w['text'], w['x0'], w['x1'], w['top'], w['bottom']) for w in words if not any(inside(w, box) for box, _ in tables)]
    return stolbcy.lines(rest, em), [(box[1], rows) for box, rows in tables], em


def _flat(data):
    """Заполненные поля формы PDF и надписи, добавленные поверх страницы, становятся её обычным текстом."""
    pdf, raw = pypdfium2.PdfDocument(data), pypdfium2.raw
    try:
        def written(page):
            for i in range(raw.FPDFPage_GetAnnotCount(page)):
                note = raw.FPDFPage_GetAnnot(page, i)
                try:
                    if raw.FPDFAnnot_GetSubtype(note) in (raw.FPDF_ANNOT_WIDGET, raw.FPDF_ANNOT_FREETEXT):
                        return True
                finally:
                    raw.FPDFPage_CloseAnnot(note)
            return False
        pages = [i for i in range(len(pdf)) if written(pdf[i])]
        if not pages:
            return data
        pdf.init_forms()
        for i in pages:
            page = pdf[i]
            page.flatten()
            page.close()
        out = io.BytesIO()
        pdf.save(out)
        return out.getvalue()
    except Exception:  # лучше прочитать файл без полей, чем не прочитать совсем
        return data
    finally:
        pdf.close()


def _pdf(data):
    pages, scans, data = [], [], _flat(data)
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


def _docx(data):
    return formaty.word(data)


def _sheets(sheets):
    out = []
    for name, lines in sheets:
        if lines := formaty.rows([[formaty.cell(v) for v in row] for row in lines]):
            out += [f'Лист «{name}»', *lines]
    return '\n'.join(out)


def _kept(c):
    """Значение ячейки без зачёркнутого: зачёркнутое человек отменил."""
    if c.value is None or c.font.strike:
        return None
    return ''.join(str(x) for x in c.value if not (isinstance(x, TextBlock) and x.font.strike)) if isinstance(c.value, CellRichText) else c.value


def _xlsx(data):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            struck = any(b'<strike' in z.read(n) for n in z.namelist() if n.lower().endswith(('/styles.xml', '/sharedstrings.xml')))
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True, rich_text=struck)
        pages = [ws for ws in wb.worksheets if ws.sheet_state == 'visible'] or wb.worksheets  # скрытые листы человек не видит, там бывают старые данные
        for ws in pages:
            ws.reset_dimensions()  # размер листа в файле бывает записан неверно, и тогда строки теряются
        if struck:
            text = _sheets((ws.title, [[_kept(c) for c in row] for row in ws.iter_rows()]) for ws in pages)
        else:
            text = _sheets((ws.title, list(ws.iter_rows(values_only=True))) for ws in pages)
    except Exception:
        text = _sheets(formaty.sheets(data))
    try:
        return '\n'.join([text, *formaty.drawn(data)])
    except Exception:  # рисунок повреждён, а ячейки прочитаны
        return text


def _xls(data):
    wb, struck = xlrd.open_workbook(file_contents=data, logfile=io.StringIO()), set()
    try:
        if formaty.struck(data):
            wb = xlrd.open_workbook(file_contents=data, logfile=io.StringIO(), formatting_info=True)
            struck = {i for i, f in enumerate(wb.font_list) if f and f.struck_out}
    except Exception:  # оформление записано с ошибкой, а сами значения читаются
        pass
    pages = [ws for ws in wb.sheets() if not ws.visibility] or wb.sheets()
    when = lambda x: x.time() if x.year < 1900 else x  # в ячейке только время
    value = lambda c: when(xlrd.xldate_as_datetime(c.value, wb.datemode)) if c.ctype == xlrd.XL_CELL_DATE else '' if c.ctype == xlrd.XL_CELL_ERROR else c.value

    def kept(ws, r, i, c):
        own = c.value != '' and wb.xf_list[c.xf_index].font_index
        runs = ws.rich_text_runlist_map.get((r, i)) or ()
        if runs and isinstance(c.value, str):
            edges = [(0, own), *runs, (len(c.value), 0)]
            return ''.join(c.value[a:b] for (a, font), (b, _) in zip(edges, edges[1:]) if font not in struck)
        return '' if own in struck and c.value != '' else value(c)

    return _sheets((ws.name, [[kept(ws, r, i, c) if struck else value(c) for i, c in enumerate(ws.row(r))] for r in range(ws.nrows)]) for ws in pages)


def _office(ext, data):
    """Содержимое важнее расширения: «договор.doc» бывает и новым Word, и RTF, и веб-страницей, а «отчёт.xls» из 1С бывает .xlsx."""
    if data.startswith(formaty.ZIP):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED:
                raise ReadError('файл слишком большой.')
            sheet = any(n.lower().startswith('xl/') or n.lower().startswith('xl\\') for n in z.namelist())
        return _xlsx(data) if sheet else _docx(data)
    if data.startswith(formaty.OLE):
        return _xls(data) if ext.startswith('.xl') else formaty.doc(data)
    if data.lstrip().startswith(formaty.RTF):
        return formaty.rtf(data)
    if re.match(rb'\s*(?:\xef\xbb\xbf)?\s*<', data) or re.search(rb'<(?:html|table|body)\b', data[:4000], re.I):
        return formaty.page(data)
    if ext not in ('.txt', '.csv', '.htm', '.html') and (ext not in ('.doc', '.xls') or len(data) < 40 or data.count(0)):
        raise ValueError('неизвестное содержимое')
    text = formaty.decode(data)
    return formaty.table(text) if ext in ('.csv', '.xls') else text


def read(name, data):
    """Возвращает (текст, был ли скан)."""
    ext, scan = os.path.splitext(name)[1].lower(), False
    if len(data) > MAX_FILE:
        raise ReadError(f'файл больше {MAX_FILE // 1024 ** 2} МБ.')
    if ext in ('.heic', '.heif'):
        raise ReadError('снимок iPhone в формате HEIC. Пришлите его в Telegram как фото, а не файлом, или сохраните как JPEG.')
    if ext not in SUPPORTED:
        raise ReadError('такой формат программа не читает. Подойдут PDF, Word, Excel, письма (.eml, .msg), фото или архив ZIP с ними.')
    try:
        if ext in IMAGES:
            text, scan = stolbcy.join([ocr(Image.open(io.BytesIO(data)))]), True
        elif ext == '.pdf':
            text, scan = _pdf(data)
        else:
            text = _office(ext, data)
            if data.startswith(formaty.ZIP) and len(re.sub(r'(?m)^Лист «.*»$|\W', '', text)) < 30 and (seen := _pictures(data)).strip():
                text, scan = text + '\n' + seen, True
    except ReadError:
        raise
    except formaty.Locked as e:
        raise ReadError('файл закрыт паролем. Снимите пароль и пришлите ещё раз.') from e
    except Exception as e:
        raise ReadError('файл не открывается. Возможно, он повреждён или защищён паролем.') from e
    text = re.sub(r'[ \t\u00a0]{3,}', '  ', clean(formaty.signs(bukvy.scanned(text) if scan else text)))
    text = re.sub(r'\n\s*\n+', '\n', text).strip()
    if not text:
        raise ReadError('в файле не нашлось текста.')
    return text, scan
