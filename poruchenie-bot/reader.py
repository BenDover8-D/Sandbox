"""Достаёт текст из присланных файлов."""
import base64
import io
import json
import os
import re
import subprocess
import tempfile
import time
import zipfile

import docx
import httpx
import openpyxl
import xlrd
from docx.table import Table
from docx.text.paragraph import Paragraph

OCR = 'https://ai.api.cloud.yandex.net/ocr/v1'
IMAGES = {'.jpg': 'JPEG', '.jpeg': 'JPEG', '.png': 'PNG'}
SUPPORTED = ['.pdf', '.docx', '.doc', '.xlsx', '.xlsm', '.xls', '.txt', '.csv', *IMAGES]
MAX_UNZIPPED = 200 * 1024 * 1024


class ReadError(Exception):
    """Текст ошибки показывается сотруднику."""


def yandex_headers():
    key, folder = os.environ.get('YANDEX_API_KEY'), os.environ.get('YANDEX_FOLDER_ID')
    if not key or not folder:
        raise ReadError('ИИ ещё не подключён, поэтому сканы и фото прочитать нельзя.')
    return {'Authorization': f'Api-Key {key}', 'x-folder-id': folder, 'OpenAI-Project': folder,
            'x-data-logging-enabled': 'false'}


def _annotation_text(page):
    result = page.get('result', page)
    ann = result.get('textAnnotation') or result.get('text_annotation') or {}
    return ann.get('fullText') or ann.get('full_text') or ''


def _json_pages(body):
    """Ответ приходит одним JSON или по одному JSON на строку (страницу)."""
    decoder, pos, pages = json.JSONDecoder(), 0, []
    body = body.strip()
    while pos < len(body):
        page, pos = decoder.raw_decode(body, pos)
        pages.append(page)
        while pos < len(body) and body[pos].isspace():
            pos += 1
    return pages


def ocr(data, mime):
    if len(data) > 10 * 1024 * 1024:
        raise ReadError('скан больше 10 МБ, разделите его на части.')
    body = {'mimeType': mime, 'languageCodes': ['*'], 'model': 'page',
            'content': base64.b64encode(data).decode()}
    headers = yandex_headers()
    with httpx.Client(timeout=90, headers=headers) as http:
        if mime != 'application/pdf':
            r = http.post(f'{OCR}/recognizeText', json=body)
            r.raise_for_status()
            pages = _json_pages(r.text)
        else:
            r = http.post(f'{OCR}/recognizeTextAsync', json=body)
            r.raise_for_status()
            op = r.json()['id']
            for _ in range(90):
                time.sleep(2)
                r = http.get(f'{OCR}/getRecognition', params={'operationId': op})
                if r.status_code == 200 and r.text.strip():
                    break
                if r.status_code not in (200, 404):  # 404: ещё не готово
                    r.raise_for_status()
            else:
                raise ReadError('скан распознаётся слишком долго, попробуйте ещё раз.')
            pages = _json_pages(r.text)
    return '\n'.join(_annotation_text(p) for p in pages)


def _pdf(data):
    # pdftotext восстанавливает порядок слов по их месту на странице; библиотеки на Python его путали.
    raw = subprocess.run(['pdftotext', '-layout', '-', '-'], input=data, check=True, capture_output=True, timeout=60).stdout
    pages = [re.sub(r' {3,}', '  ', p) for p in raw.decode('utf-8', errors='replace').split('\f')[:-1]]
    # Хотя бы одна страница без текста: вероятно, скан. Распознаём весь файл.
    if any(len(p.strip()) < 30 for p in pages):
        try:
            return ocr(data, 'application/pdf')
        except ReadError:
            if not any(p.strip() for p in pages):
                raise
            raise ReadError('в PDF есть страницы-сканы, без ИИ их не прочитать.')
    return '\n'.join(pages)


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
                texts = [''.join(t.text or '' for t in tc.iter() if t.tag.endswith('}t')) for tc in cells]
                out.append(' | '.join(texts))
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
        rows = []
        for r in range(ws.nrows):
            rows.append([_cell(xlrd.xldate_as_datetime(c.value, wb.datemode) if c.ctype == xlrd.XL_CELL_DATE
                               else c.value) for c in ws.row(r)])
        out += _rows(rows)
    return '\n'.join(out)


def soffice(path, fmt, outdir):
    with tempfile.TemporaryDirectory() as profile:
        subprocess.run(['soffice', f'-env:UserInstallation=file://{profile}', '--headless', '--convert-to', fmt,
                        '--outdir', outdir, path], check=True, capture_output=True, timeout=180)


def _doc(data):
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, 'in.doc')
        with open(src, 'wb') as f:
            f.write(data)
        os.mkdir(os.path.join(d, 'out'))
        soffice(src, 'docx', os.path.join(d, 'out'))
        with open(os.path.join(d, 'out', 'in.docx'), 'rb') as f:
            return _docx(f.read())


def _plain(data):
    try:
        return data.decode('utf-8-sig')
    except UnicodeDecodeError:
        return data.decode('cp1251', errors='replace')


def read(name, data):
    ext = os.path.splitext(name)[1].lower()
    if ext not in SUPPORTED:
        raise ReadError('такой формат я не читаю. Подойдут PDF, Word, Excel, фото JPG или PNG.')
    try:
        if ext in ('.docx', '.xlsx', '.xlsm'):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED:
                    raise ReadError('файл слишком большой.')
        if ext in IMAGES:
            text = ocr(data, IMAGES[ext])
        else:
            text = {'.pdf': _pdf, '.docx': _docx, '.doc': _doc, '.xlsx': _xlsx, '.xlsm': _xlsx, '.xls': _xls,
                    '.txt': _plain, '.csv': _plain}[ext](data)
    except (ReadError, httpx.HTTPError):
        raise
    except Exception as e:
        raise ReadError('файл не открывается. Возможно, он повреждён или защищён паролем.') from e
    if not text.strip():
        raise ReadError('в файле не нашлось текста.')
    return text
