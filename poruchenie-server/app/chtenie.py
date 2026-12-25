"""Быстрое чтение файлов для поиска: таблицы по ячейкам не нужны, важны слова. Поручения читает reader.py, он точнее и медленнее."""
import io
import os
import subprocess

import pdfplumber
import pypdfium2
from PIL import Image, ImageOps

import reader
from reader import ReadError

PAGES, EXACT, SCANS = 60, 8, 4  # столько страниц файла идёт в поиск и столько страниц скана распознаётся: заголовок, стороны и суммы стоят в начале
LOW = getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0) | reader.NO_WINDOW
BIG = 100 * 1024 * 1024


class Scan(Exception):
    """Текста в файле нет, его надо распознавать."""


def see(image):
    """Текст с картинки, одним проходом и с пониженным приоритетом."""
    image = ImageOps.exif_transpose(image).convert('L')
    if max(image.size) > 2600:
        image.thumbnail((2600, 2600))
    page = io.BytesIO()
    image.save(page, 'PNG', compress_level=1)
    exe, env = reader._tesseract()
    nice = {} if os.name == 'nt' else {'preexec_fn': lambda: os.nice(10)}
    for angle in ('1', '0'):  # 1: сначала узнать, не лежит ли лист боком; без файла osd это не выйдет
        try:
            r = subprocess.run([exe, 'stdin', 'stdout', '-l', 'rus+eng+chi_sim', '--psm', angle.replace('0', '3')], input=page.getvalue(), capture_output=True, timeout=120, creationflags=LOW, env=env, **nice)
        except FileNotFoundError:
            raise ReadError('программа для чтения сканов не установлена.')
        except subprocess.TimeoutExpired:
            raise ReadError('скан распознаётся слишком долго.')
        if not r.returncode and r.stdout.strip():
            break
    return r.stdout.decode('utf-8', errors='replace')


def _pdf(data, scans):
    pdf, out, blind = pypdfium2.PdfDocument(data), [], []
    try:
        with pdfplumber.open(io.BytesIO(data)) as exact:  # pypdfium2 быстрее, но в файлах из Word путает порядок слов, поэтому начало читается точно
            for i in range(min(len(pdf), PAGES)):
                text = ''
                if i < EXACT:
                    text = exact.pages[i].extract_text(x_tolerance=1.5) or ''
                    exact.pages[i].close()
                text = text or pdf[i].get_textpage().get_text_bounded()
                if len(text.strip()) < 30 or reader._broken(text):
                    blind.append(i)
                else:
                    out.append((i, reader._russian(text)))
        if blind and not scans and (not out or blind[0] == 0):
            raise Scan
        if scans:
            out += [(i, see(pdf[i].render(scale=220 / 72).to_pil())) for i in blind[:SCANS]]
        return '\n'.join(t for _, t in sorted(out))
    finally:
        pdf.close()


def read(path, scans=False):
    """Текст файла. Scan: это скан, а распознавать пока не просили."""
    ext = os.path.splitext(path)[1].lower()
    if ext not in (*reader.SUPPORTED, *reader.MAIL, '.zip'):
        raise ReadError('такой формат программа не читает.')
    if os.path.getsize(path) > BIG:
        raise ReadError('файл слишком большой.')
    if ext in reader.IMAGES and not scans:
        raise Scan
    with open(path, 'rb') as f:
        data = f.read()
    try:
        if ext in reader.IMAGES:
            text = see(Image.open(io.BytesIO(data)))
        elif ext == '.pdf':
            text = _pdf(data, scans)
        elif ext in reader.MAIL or ext == '.zip':
            text = ''
            for name, got, _ in reader.unpack(os.path.basename(path), data)[0][:30]:
                text += f'\n{name}\n'
                if os.path.splitext(name)[1].lower() in reader.OFFICE:
                    text += reader.read(name, got)[0]
                elif name.lower().endswith('.pdf'):
                    try:
                        text += _pdf(got, scans)
                    except Scan:
                        pass
        else:
            text = reader.read(os.path.basename(path), data)[0]
    except (Scan, ReadError):
        raise
    except Exception as e:
        raise ReadError('файл не открывается. Возможно, он повреждён или защищён паролем.') from e
    text = reader.clean(text).strip()
    if not text:
        raise ReadError('в файле не нашлось текста.')
    return text
