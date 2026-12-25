"""Документ, снятый телефоном: программа находит лист на столе, выпрямляет его и убирает тени. Все данные вымышленные."""
import io
import shutil

import pytest
from PIL import Image, ImageChops, ImageDraw

from test_slova import font
import foto
import reader

LINES = ['ЗАЯВКА № 12 от 14.05.2027', 'Грузоотправитель: ООО «Кирпич Тулы Тест»', 'Адрес: 300000, г. Тула, ул. Кирпичная-Тестовая, 14', 'Контейнеры: 5 x 20DC, поддонов 90', 'Вес нетто 117 000 кг, вес брутто 119 250 кг',
         'Станция назначения: Талдыкорган']


def page(lines=LINES, size=(1240, 1754)):
    im = Image.new('L', size, 255)
    draw = ImageDraw.Draw(im)
    for i, x in enumerate(lines):
        draw.text((130, 160 + 62 * i), x, 0, font(27))
    return im


def photo(im, quad, size=(1400, 1900), desk=70):
    """Лист лежит на тёмном столе углами в точках quad, сверху вниз на него ложится тень."""
    w, h = im.size
    rows = []
    for (x, y), (u, v) in zip(quad, ((0, 0), (w, 0), (w, h), (0, h))):
        rows += [[x, y, 1, 0, 0, 0, -u * x, -u * y, u], [0, 0, 0, x, y, 1, -v * x, -v * y, v]]
    k = foto._solve(rows)
    lay = lambda x, rest: x.transform(size, Image.Transform.PERSPECTIVE, k, Image.Resampling.BICUBIC, fillcolor=rest)
    shot = Image.composite(lay(im, 255), Image.new('L', size, desk), lay(Image.new('L', im.size, 255), 0))
    shade = Image.new('L', (1, 8))
    shade.putdata([250, 245, 235, 220, 200, 180, 165, 150])
    return ImageChops.multiply(shot, shade.resize(size, Image.Resampling.BICUBIC))


QUAD = [(92, 60), (1290, 95), (1320, 1830), (60, 1790)]


def test_corners_of_a_sheet():
    found = foto.corners(photo(page(), QUAD))
    assert all(abs(a - x) < 14 and abs(b - y) < 14 for (a, b), (x, y) in zip(found, QUAD)), found


@pytest.mark.skipif(not shutil.which('tesseract'), reason='нет Tesseract')
def test_photo_reads_like_a_scan():
    out = io.BytesIO()
    shot = photo(page(), QUAD)
    shot.thumbnail((1280, 1280))  # так снимок ужимает Telegram
    shot.save(out, 'JPEG', quality=85)
    assert [x for x in reader.read('фото.jpg', out.getvalue())[0].split('\n') if x.strip()] == LINES


def test_light_becomes_even():
    shot = photo(page([]), QUAD)
    seen = foto.sheet(shot, 1800).histogram()
    assert sum(seen[:200]) < 0.01 * sum(seen)


def test_scan_stays_as_it_is():
    im = page()
    assert foto.sheet(im, 3000) is im


def test_dark_letterhead_is_not_the_desk():
    im = page()
    ImageDraw.Draw(im).rectangle((0, 0, 1240, 120), fill=60)
    assert foto.corners(im) is None and foto.sheet(im, 3000).size == im.size


def test_no_sheet_at_all():
    """Чёрный или пустой снимок не ломает чтение."""
    for shade in (0, 128, 255):
        assert foto.sheet(Image.new('L', (900, 700), shade), 1800).size == (900, 700)
