"""Достаёт текст из файлов. Всё происходит на этом компьютере, сканы читает Tesseract."""
import io
import os
import re
import subprocess
import tempfile
import zipfile

import docx
import openpyxl
import pdfplumber
import pypdfium2
import xlrd
from docx.table import Table
from docx.text.paragraph import Paragraph
from PIL import Image, ImageOps

IMAGES = ('.jpg', '.jpeg', '.png', '.tif', '.tiff', '.bmp')
SUPPORTED = ('.pdf', '.docx', '.xlsx', '.xlsm', '.xls', '.txt', '.csv') + IMAGES
MAX_UNZIPPED = 200 * 1024 * 1024
MAX_SCAN_PAGES = 40
Image.MAX_IMAGE_PIXELS = 120_000_000
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


class ReadError(Exception):
    """Текст ошибки показывается сотруднику."""


def _tesseract():
    """(программа, её окружение): своя, если лежит рядом, иначе установленная в системе."""
    own = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tesseract')
    exe, env = os.path.join(own, 'tesseract.exe' if os.name == 'nt' else 'tesseract'), {**os.environ, 'OMP_THREAD_LIMIT': '2'}
    return (exe, {**env, 'TESSDATA_PREFIX': os.path.join(own, 'tessdata')}) if os.path.exists(exe) else ('tesseract', env)


def ocr(image):
    image = ImageOps.exif_transpose(image).convert('L')
    if max(image.size) < 1800:  # мелкие фото читаются лучше после увеличения
        k = 1800 / max(image.size)
        image = image.resize((int(image.width * k), int(image.height * k)))
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, 'page.png')
        image.save(path)
        exe, env = _tesseract()
        try:
            r = subprocess.run([exe, path, 'stdout', '-l', 'rus+eng', '--psm', '6'], capture_output=True,
                               timeout=240, creationflags=NO_WINDOW, env=env)
        except FileNotFoundError:
            raise ReadError('программа для чтения сканов не установлена.')
        except subprocess.TimeoutExpired:
            raise ReadError('скан распознаётся слишком долго.')
    if r.returncode:
        raise ReadError('скан не удалось распознать.')
    return r.stdout.decode('utf-8', errors='replace')


def _pdf(data):
    pages, scans = [], 0
    pictures = pypdfium2.PdfDocument(data)
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            for i, page in enumerate(pdf.pages):
                text = page.extract_text(x_tolerance=1.5) or ''
                if len(text.strip()) < 30 and page.images:
                    scans += 1
                    if scans > MAX_SCAN_PAGES:
                        raise ReadError(f'в файле больше {MAX_SCAN_PAGES} страниц-сканов. Оставьте только нужные.')
                    text = ocr(pictures[i].render(scale=300 / 72).to_pil())
                pages.append(text)
                page.close()
    finally:
        pictures.close()
    return '\n'.join(pages), scans > 0


def _docx(data):
    d, out = docx.Document(io.BytesIO(data)), []
    for section in d.sections:
        out += [p.text for p in section.header.paragraphs]
    for block in d.iter_inner_content():
        if isinstance(block, Paragraph):
            out.append(block.text)
        elif isinstance(block, Table):
            for row in block.rows:
                cells = []
                for c in row.cells:  # объединённые ячейки повторяются
                    if not cells or cells[-1] is not c._tc:
                        cells.append(c._tc)
                out.append(' | '.join(''.join(t.text or '' for t in tc.iter() if t.tag.endswith('}t')) for tc in cells))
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
    return [' | '.join(r).strip(' |') for r in rows if any(r)]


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
    if ext == '.doc':
        raise ReadError('старый формат Word. Откройте файл в Word и сохраните как .docx или PDF.')
    if ext not in SUPPORTED:
        raise ReadError('такой формат программа не читает. Подойдут PDF, Word (.docx), Excel или фото.')
    try:
        if ext in ('.docx', '.xlsx', '.xlsm'):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED:
                    raise ReadError('файл слишком большой.')
        if ext in IMAGES:
            text, scan = ocr(Image.open(io.BytesIO(data))), True
        elif ext == '.pdf':
            text, scan = _pdf(data)
        else:
            text = {'.docx': _docx, '.xlsx': _xlsx, '.xlsm': _xlsx, '.xls': _xls, '.txt': _plain, '.csv': _plain}[ext](data)
    except ReadError:
        raise
    except Exception as e:
        raise ReadError('файл не открывается. Возможно, он повреждён или защищён паролем.') from e
    text = re.sub(r'[ \t\u00a0]{3,}', '  ', text)
    text = re.sub(r'\n\s*\n+', '\n', text).strip()
    if not text:
        raise ReadError('в файле не нашлось текста.')
    return text, scan
