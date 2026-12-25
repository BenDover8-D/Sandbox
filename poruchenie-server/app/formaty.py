"""Форматы, которые присылают на самом деле: Word с правками и полями форм, старый .doc, RTF, Excel из 1С, письма .eml и .msg, веб-страницы.
Каждая функция получает содержимое файла и возвращает текст: абзацы строками, таблицы через « | »."""
import codecs
import csv
import datetime
import email
import email.policy
import email.utils
import io
import os
import posixpath
import re
import struct
import zipfile
from html.parser import HTMLParser

from lxml import etree
from openpyxl.styles.numbers import BUILTIN_FORMATS, is_date_format
from openpyxl.utils.datetime import CALENDAR_MAC_1904, CALENDAR_WINDOWS_1900, from_excel
from xlrd.compdoc import CompDoc

import stolbcy

OLE, ZIP, RTF = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1', b'PK\x03\x04', b'{\\rt'


class Locked(Exception):
    """Файл закрыт паролем."""


def decode(data):
    """Текст в любой из кодировок, которые встречаются: UTF-8, UTF-16 из Блокнота, Windows-1251, DOS-866 из старых программ, KOI8."""
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode('utf-16', 'replace')
    if len(data) > 7 and data[1:400:2].count(0) > len(data[1:400:2]) * 0.6:
        return data.decode('utf-16-le', 'replace')
    try:
        return data.decode('utf-8-sig')
    except UnicodeDecodeError:
        usual = lambda t: len(re.findall('[оеаинтсрвл]', t)) - 3 * len(re.findall('[\u2500-\u25ff\ufffd]', t))
        return max((data.decode(x, 'replace') for x in ('cp1251', 'cp866', 'koi8-r')), key=usual)


# Значки шрифтов Wingdings и Symbol: галочки в бланках и стрелка, в которую Word сам превращает «-->»
WINGDINGS = {0x6f: '☐', 0x71: '☐', 0x72: '☐', 0xa8: '☐', 0x78: '☒', 0xfd: '☒', 0xfe: '☒', 0xfc: '✓', 0xe0: '→', 0xe8: '→', 0xf0: '→', 0x6e: '■', 0xa7: '•', 0xd8: '•', 0x9f: '•', 0x76: '•'}
WINGDINGS2 = {0x50: '✓', 0x51: '☒', 0x52: '☒', 0x53: '☒', 0x54: '☒', 0xa3: '☐', 0x2a: '☐'}
SYMBOL = {0xb4: '×', 0xb0: '°', 0xb1: '±', 0xb7: '•', 0xae: '→', 0xde: '→'}


def symbol(code, font=''):
    """Знак по его номеру в шрифте со значками. Если шрифт неизвестен, подходит самый частый смысл номера."""
    code, font = code & 0xff, font.lower()
    if 'symbol' in font:
        return SYMBOL.get(code) or (chr(code) if 0x20 < code < 0x40 else ' ')
    return (WINGDINGS2 if 'wingdings 2' in font else WINGDINGS if 'wingdings' in font else {**SYMBOL, **WINGDINGS2, **WINGDINGS}).get(code, ' ')


def signs(text):
    """Те же значки, если от них остались только номера: «\uf0fe порожний». Стрелка из Outlook приходит буквой «à»."""
    text = re.sub('[\uf020-\uf0ff]', lambda m: symbol(ord(m[0])).replace('•', ' '), text)
    text = re.sub(r'(?<!\S)[þýü](?=\s*[А-ЯЁа-яё])', '☒', re.sub(r'(?<!\S)¨(?=\s*[А-ЯЁа-яё])', '☐', text)) if re.search(r'(?<!\S)¨(?=\s*[А-ЯЁа-яё])', text) else text
    return text if re.search('[éèêçœ]', text) else re.sub(r'(?<=\S )à(?= \S)', '→', text)


class Paper:
    """Собирает текст из абзацев и таблиц, пока файл читается подряд."""

    def __init__(self):
        self.out, self.rows, self.cells, self.words, self.now = [], [], [], [], ''

    def text(self, s):
        self.now += s

    def par(self, inside=False):
        """Конец абзаца. inside: он внутри ячейки таблицы."""
        if inside:
            self.words += self.now.split('\n')
        else:
            self.table()
            self.out += self.now.split('\n')
        self.now = ''

    def cell(self):
        self.words += self.now.split('\n')
        self.cells.append(self.words)
        self.words, self.now = [], ''

    def row(self, edges=(), joined=()):
        """Конец строки таблицы. edges: границы ячеек на странице, joined: номера ячеек, которые продолжают ячейку над ними."""
        if self.now.strip() or any(x.strip() for x in self.words):
            self.cell()
        self.rows.append((self.cells, edges, joined))
        self.cells, self.words, self.now = [], [], ''

    def table(self):
        if self.cells:
            self.rows.append((self.cells, (), ()))
        rows = [r for r, *_ in self.rows]
        if all(len(edges) == len(r) + 1 for r, edges, _ in self.rows):  # объединённые ячейки занимают несколько столбцов
            marks = sorted({x for _, edges, _ in self.rows for x in edges})
            marks = [x for i, x in enumerate(marks) if not i or x - marks[i - 1] > 40]
            place = lambda x: max(i for i, m in enumerate(marks) if m <= x + 40)
            rows, above = [], {}
            for r, edges, joined in self.rows:
                line = [[] for _ in marks[1:]]
                for i, words in enumerate(r):
                    at = min(place(edges[i]), len(line) - 1)
                    line[at] = above[at] = above.get(at, []) if i in joined else words
                rows.append(line)
        wide = max(map(len, rows), default=0)
        self.out += stolbcy.table([[*r, *([] for _ in range(wide - len(r)))] for r in rows])
        self.out += self.words
        self.rows, self.cells, self.words = [], [], []

    def finish(self):
        self.table()
        self.out += self.now.split('\n') if self.now.strip() else []
        self.now = ''
        return '\n'.join(self.out)


# ---------- Word .docx, .docm ----------

WRAP = {'sdt', 'sdtContent', 'ins', 'moveTo', 'customXml', 'smartTag', 'body', 'hdr', 'ftr', 'footnotes', 'endnotes', 'footnote', 'endnote'}  # обёртки, внутри которых обычные абзацы и таблицы
GONE = {'del', 'moveFrom', 'Fallback', 'pPr', 'rPr', 'sdtPr', 'sdtEndPr', 'txbxContent'}  # удалено правкой, повтор для старых программ или само оформление


def _tag(x):
    return x.tag.rsplit('}', 1)[-1] if isinstance(x.tag, str) else ''


def _attr(x, name, usual=''):
    return next((v for k, v in x.attrib.items() if k.rsplit('}', 1)[-1] == name), usual) if x is not None else usual


def _child(x, *path):
    for name in path:
        x = next((y for y in x if _tag(y) == name), None) if x is not None else None
    return x


def _on(look, *names):
    """Включено ли свойство: <w:strike/> да, <w:strike w:val="0"/> нет."""
    return any((x := _child(look, n)) is not None and _attr(x, 'val', '1') not in ('0', 'false', 'off', 'none') for n in names)


def _form(x):
    """Галочка или список старого бланка Word: текста у них нет, есть только состояние."""
    if (box := _child(x, 'ffData', 'checkBox')) is not None:
        on = _child(box, 'checked') if _child(box, 'checked') is not None else _child(box, 'default')
        return '☒ ' if on is not None and _attr(on, 'val', '1') not in ('0', 'false', 'off') else '☐ '
    if (box := _child(x, 'ffData', 'ddList')) is not None:
        some, now = [_attr(y, 'val') for y in box if _tag(y) == 'listEntry'], next((_attr(y, 'val') for n in ('result', 'default') if (y := _child(box, n)) is not None), '0')
        return some[int(now)] if now.isdigit() and int(now) < len(some) else ''
    return ''


def _said(node, font=''):
    """Абзац целиком: вместе с вставленными правками, полями форм, ссылками и «умными» метками дат и городов. Зачёркнутое и скрытое не читается."""
    out = ''
    for x in node:
        tag = _tag(x)
        if tag == 't':
            out += ''.join(symbol(ord(c), font) if c > ' ' else c for c in x.text or '') if font else x.text or ''
        elif tag == 'sym':
            out += symbol(int(_attr(x, 'char', '20') or '20', 16), _attr(x, 'font'))
        elif tag == 'fldChar':
            out += _form(x)
        elif tag == 'r':
            look = _child(x, 'rPr')
            if not _on(look, 'strike', 'dstrike', 'vanish'):
                own = _attr(_child(look, 'rFonts'), 'ascii').lower()
                out += _said(x, own if own.startswith('wingdings') or own == 'symbol' else '')
        elif tag in ('br', 'cr'):
            out += '\n'
        elif tag == 'tab':
            out += '\t'
        elif tag == 'noBreakHyphen':
            out += '-'
        elif tag not in GONE:
            out += _said(x, font)
    return out


def _shown(x, top):
    """Не удалено правкой и не повтор."""
    return not any(_tag(a) in ('Fallback', 'moveFrom', 'del') for a in _above(x, top))


def _above(x, top):
    x = x.getparent()
    while x is not None and x is not top:
        yield x
        x = x.getparent()


def _inside(node, want):
    for x in node:
        if _tag(x) == want:
            yield x
        elif _tag(x) in WRAP:
            yield from _inside(x, want)


def _grid(tbl):
    """Строки таблицы, ячейка это список абзацев. Текст ячейки, объединённой по вертикали, стоит в каждой её строке."""
    rows, above = [], {}
    for tr in _inside(tbl, 'tr'):
        look = _child(tr, 'trPr')
        if _child(look, 'del') is not None:
            continue
        row = [[] for _ in range(int(_attr(_child(look, 'gridBefore'), 'val', '0') or 0))]
        for tc in _inside(tr, 'tc'):
            look, at = _child(tc, 'tcPr'), len(row)
            merge = _child(look, 'vMerge')
            if merge is not None and _attr(merge, 'val') != 'restart':
                words = above.get(at, [])
            else:
                words = [re.sub(r'[\n\t]', ' ', _said(p)) for p in tc.iter() if _tag(p) == 'p' and _shown(p, tc)]
            above[at] = words
            row += [words, *([] for _ in range(int(_attr(_child(look, 'gridSpan'), 'val', '1') or 1) - 1))]
        rows.append(row)
    return rows


def _blocks(node):
    out = []
    for x in node:
        tag = _tag(x)
        if tag == 'p':
            out.append(_said(x))
            for box in x.iter():  # надпись поверх страницы
                if _tag(box) == 'txbxContent' and _shown(box, x):
                    out += _blocks(box)
        elif tag == 'tbl':
            rows = _grid(x)
            wide = max(map(len, rows), default=0)
            out += stolbcy.table([[*r, *([] for _ in range(wide - len(r)))] for r in rows])
        elif tag in WRAP and _attr(x, 'type') not in ('separator', 'continuationSeparator', 'continuationNotice'):
            out += _blocks(x)
    return out


def _parts(z):
    """Чтение частей файла Office: программы вроде 1С пишут их имена то с большой, то с маленькой буквы."""
    names = {n.replace('\\', '/').lstrip('/').lower(): n for n in z.namelist()}
    return names, lambda n: etree.fromstring(z.read(names[n.lower()]), etree.XMLParser(resolve_entities=False, huge_tree=True, recover=True))


def _links(names, read, part):
    """{id: (вид связи, часть)}"""
    rels = posixpath.join(posixpath.dirname(part), '_rels', posixpath.basename(part) + '.rels')
    if rels.lower() not in names:
        return {}
    full = lambda t: t.lstrip('/') if t.startswith('/') else posixpath.normpath(posixpath.join(posixpath.dirname(part), t))
    return {_attr(x, 'Id'): (_attr(x, 'Type').rsplit('/', 1)[-1], full(_attr(x, 'Target'))) for x in read(rels) if _attr(x, 'TargetMode') != 'External'}


def word(data):
    """Word .docx: сначала колонтитулы (там бывают бланк и реквизиты), потом текст, сноски и нижние колонтитулы."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names, read = _parts(z)
        main = next((p for kind, p in _links(names, read, '').values() if kind == 'officeDocument'), 'word/document.xml')
        links = [x for x in _links(names, read, main).values() if x[1].lower() in names]
        edge = lambda kind: [*dict.fromkeys(x for k, p in links if k == kind for x in _blocks(read(p)) if x.strip())]
        body = [line for x in _blocks(read(main)) for line in x.split('\n')]
        return '\n'.join([*edge('header'), *body, *edge('footnotes'), *edge('endnotes'), *edge('footer')])


# ---------- Excel ----------

def cell(v):
    """Значение ячейки Excel так, как его видит человек."""
    if v is None:
        return ''
    if isinstance(v, bool):
        return 'Да' if v else 'Нет'
    if isinstance(v, datetime.time):
        return v.strftime('%H:%M')
    if isinstance(v, (datetime.datetime, datetime.date)):
        return f'{v.day:02}.{v.month:02}.{v.year}'
    if isinstance(v, float):
        v = round(v, 6)  # в формулах бывает 20340.000000000004
        return str(int(v)) if v.is_integer() else str(v)
    return str(v)


def rows(lines):
    """Строки листа Excel. Столбцы, пустые на всём листе, пропускаются, остальные стоят на своих местах: по ним видно, к какому заголовку относится число."""
    lines = [r for r in lines if any(r)]
    used = [i for i in range(max(map(len, lines), default=0)) if any(i < len(r) and r[i].strip() for r in lines)]
    out = []
    for r in lines:
        r = [r[i] if i < len(r) else '' for i in used]
        if sum(map(bool, r)) == 1:  # длинный текст в одной ячейке читается по строкам
            out += next(filter(None, r)).split('\n')
        else:
            out.append(' | '.join(re.sub(r'\s*\n\s*', ' ', x.strip()) for x in r).rstrip(' |'))
    return out


def drawn(data):
    """Надписи и галочки, лежащие поверх ячеек Excel."""
    out = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names, read = _parts(z)
        for low in sorted(names):
            if re.fullmatch(r'xl/drawings/drawing\d*\.xml', low):
                for x in read(low).iter():
                    if _tag(x) == 'sp' and (body := _child(x, 'txBody')) is not None and _attr(_child(x, 'nvSpPr', 'cNvPr'), 'hidden') != '1':
                        out += [' '.join(''.join(t.text or '' for t in p.iter() if _tag(t) == 't') for p in body if _tag(p) == 'p')]
            elif re.fullmatch(r'xl/drawings/vmldrawing\d*\.vml', low):
                for x in read(low).iter():
                    look = _child(x, 'ClientData')
                    if look is not None and _attr(look, 'ObjectType') in ('Checkbox', 'Radio'):
                        label = ' '.join(' '.join(_child(x, 'textbox').itertext()).split()) if _child(x, 'textbox') is not None else ''
                        on = _child(look, 'Checked')
                        out.append(f'{"☒" if on is not None and (on.text or "0").strip() == "1" else "☐"} {label}')
    return [x.strip() for x in out if re.search(r'\w', x)]


def struck(data):
    """Есть ли в старом .xls зачёркнутый шрифт."""
    ole, i = CompDoc(data, logfile=io.StringIO()), 0
    b = ole.get_named_stream('Workbook') or ole.get_named_stream('Book') or b''
    while i + 4 <= len(b):
        kind, size = struct.unpack_from('<HH', b, i)
        if kind == 0x31 and size > 4 and b[i + 6] & 8:
            return True
        if kind == 0x0A:
            return False
        i += 4 + size
    return False


def sheets(data):
    """Листы .xlsx без openpyxl: он отказывается от файлов, где 1С и другие программы чуть отступили от формата. [(название, [[значение]])]"""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names, read = _parts(z)
        main = next((p for kind, p in _links(names, read, '').values() if kind == 'officeDocument'), 'xl/workbook.xml')
        book, links = read(main), _links(names, read, main)
        part = lambda kind: next((read(p) for k, p in links.values() if k == kind and p.lower() in names), ())
        said = lambda x: ''.join(t.text or '' for t in x.iter() if _tag(t) == 't' and not any(_tag(a) == 'rPh' or _tag(a) == 'r' and _on(_child(a, 'rPr'), 'strike') for a in _above(t, x)))
        words, style = [said(x) for x in part('sharedStrings') if _tag(x) == 'si'], part('styles')
        kids = lambda x, name: [] if x is None or not len(x) or (found := _child(x, name)) is None else list(found)
        custom = {_attr(x, 'numFmtId'): _attr(x, 'formatCode') for x in kids(style, 'numFmts')}
        dated = [is_date_format(custom.get(n := _attr(x, 'numFmtId'), BUILTIN_FORMATS.get(int(n or 0), ''))) or 26 < int(n or 0) < 37 for x in kids(style, 'cellXfs')]
        fonts = [_on(x, 'strike') for x in kids(style, 'fonts')]
        gone = {i for i, x in enumerate(kids(style, 'cellXfs')) if int(_attr(x, 'fontId', '0') or 0) < len(fonts) and fonts[int(_attr(x, 'fontId', '0') or 0)]}  # зачёркнутое человек отменил
        epoch, out = CALENDAR_MAC_1904 if _attr(_child(book, 'workbookPr'), 'date1904') in ('1', 'true') else CALENDAR_WINDOWS_1900, []
        for s in kids(book, 'sheets'):
            where = links.get(next((v for k, v in s.attrib.items() if k.endswith('}id')), ''), ('', ''))[1]
            if where.lower() not in names:
                continue
            table = []
            for tr in (x for x in read(where).iter() if _tag(x) == 'row'):
                line = []
                for c in tr:
                    ref, kind, v = re.match('[A-Z]*', _attr(c, 'r'))[0], _attr(c, 't', 'n'), _child(c, 'v')
                    at = sum((ord(ch) - 64) * 26 ** i for i, ch in enumerate(reversed(ref))) - 1 if ref else len(line)
                    raw = v.text or '' if v is not None else ''
                    if kind == 'inlineStr':
                        value = said(c)
                    elif kind == 's':
                        value = words[int(raw)] if raw.strip().isdigit() and int(raw) < len(words) else ''
                    elif kind in ('n', 'b') and raw.strip():
                        value = float(raw) if kind == 'n' else raw.strip() == '1'
                        look = int(_attr(c, 's', '0') or 0)
                        if kind == 'n' and look < len(dated) and dated[look]:
                            value = from_excel(value, epoch)
                    else:
                        value = '' if kind == 'e' else raw
                    line += [None] * (at + 1 - len(line))
                    line[at] = None if int(_attr(c, 's', '0') or 0) in gone else value
                table.append(line)
            out.append((_attr(s, 'name'), _attr(s, 'state', 'visible') == 'visible', table))
    seen = [x for x in out if x[1]] or out
    return [(name, table) for name, _, table in seen]


def table(text):
    """Выгрузка .csv: разделитель может быть любым, а в кавычках бывают переводы строк."""
    lines = [x for x in text.split('\n') if x.strip()]
    for mark in ';\t|,':
        if sum(mark in x for x in lines) > (0.9 if mark == ',' else 0.5) * len(lines):
            return '\n'.join(rows([[c.strip() for c in r] for r in csv.reader(io.StringIO(text), delimiter=mark)]))
    return text


# ---------- старый Word .doc ----------

def _sprms(b):
    """Свойства абзаца или букв: {код: значение}"""
    i, out = 0, {}
    while i + 2 < len(b):
        code = b[i] | b[i + 1] << 8
        i += 2
        if code == 0xD608:
            size = int.from_bytes(b[i:i + 2], 'little') + 1
        else:
            size = (1, 1, 2, 4, 2, 2, b[i] + 1, 3)[code >> 13]
        out[code] = b[i:i + size]
        i += size
    return out


def _looks(main, bins, wide, more=b''):
    """Участки файла с одинаковыми свойствами: [(начало, конец, свойства)]. wide: сколько байт занимает ссылка на свойства."""
    out, n = [], (len(bins) - 4) // 8
    for page in struct.unpack_from(f'<{n}I', bins, 4 * (n + 1)) if n > 0 else ():
        b = main[(page & 0x3fffff) * 512:][:512]
        if len(b) < 512:
            continue
        ends = struct.unpack_from(f'<{b[511] + 1}I', b)
        for i in range(b[511]):
            at, props = b[4 * (b[511] + 1) + i * wide] * 2, b''
            if at and wide == 1:
                props = b[at + 1:at + 1 + b[at]]
            elif at:
                props = b[at + 2:at + 2 + 2 * b[at + 1]][2:] if not b[at] else b[at + 1:at + 2 * b[at]][2:]
            props = _sprms(props)
            for code in (0x6645, 0x6646):  # у широких таблиц свойства лежат отдельно
                if code in props and len(props[code]) == 4 and (far := int.from_bytes(props[code], 'little')) + 2 < len(more):
                    props |= _sprms(more[far + 2:far + 2 + int.from_bytes(more[far:far + 2], 'little')])
            out.append((ends[i], ends[i + 1], props))
    return sorted(out, key=lambda x: x[0])


def _find(looks, at):
    a, b = 0, len(looks)
    while a < b:
        m = (a + b) // 2
        a, b = (m + 1, b) if looks[m][1] <= at else (a, m)
    return looks[a][2] if a < len(looks) and looks[a][0] <= at else {}


def _choice(b):
    """Галочка или список старого бланка в .doc: состояние лежит в отдельном потоке файла."""
    if len(b) < 82 or b[4:6] != b'\x44\0' or b[68:72] != b'\xff\xff\xff\xff':
        return ''
    kind, now, i = b[72] & 3, b[72] >> 2 & 31, 78
    if kind == 0:
        return ''
    i += 2 + 2 * int.from_bytes(b[i:i + 2], 'little') + 2  # имя поля
    now = int.from_bytes(b[i:i + 2], 'little') if now == 25 else now
    if kind == 1:
        return '☒ ' if now else '☐ '
    i += 2
    for _ in range(5):  # формат, справка, подсказка и два макроса
        i += 2 + 2 * int.from_bytes(b[i:i + 2], 'little') + 2
    some, i = int.from_bytes(b[i + 2:i + 4], 'little') if b[i:i + 2] == b'\xff\xff' else 0, i + 6
    for n in range(some):
        size = int.from_bytes(b[i:i + 2], 'little')
        if n == now:
            return b[i + 2:i + 2 + 2 * size].decode('utf-16-le', 'replace')
        i += 2 + 2 * size
    return ''


def doc(data):
    """Word 97–2003, а заодно Word 6 и 95."""
    ole = CompDoc(data, logfile=io.StringIO())
    main = ole.get_named_stream('WordDocument')
    if not main:
        raise Locked if ole.get_named_stream('EncryptedPackage') else ValueError('в файле нет документа Word')
    version, flags = struct.unpack_from('<H', main, 2)[0], struct.unpack_from('<H', main, 10)[0]
    if flags & 0x100:
        raise Locked
    if version < 193:
        a, b = struct.unpack_from('<II', main, 24)
        return re.sub('[\x00-\x08\x0e-\x1f]', '', main[a:b].decode('cp1251', 'replace').replace('\x07\x07', '\n').replace('\x07', ' | ').replace('\r', '\n').replace('\x0b', '\n').replace('\x0c', '\n'))
    side = ole.get_named_stream('1Table' if flags & 0x200 else '0Table') or b''
    piece = lambda at: (lambda fc, size: side[fc:fc + size])(*struct.unpack_from('<II', main, at))
    clx, i, chars = piece(0x1A2), 0, []
    while i < len(clx) and clx[i] == 1:
        i += 3 + int.from_bytes(clx[i + 1:i + 3], 'little')
    plc = clx[i + 5:i + 5 + int.from_bytes(clx[i + 1:i + 5], 'little')]
    n = (len(plc) - 4) // 12
    ends = struct.unpack_from(f'<{n + 1}I', plc)
    for k in range(n):  # текст лежит кусками, в каждом своя кодировка
        fc, size = struct.unpack_from('<I', plc, 4 * (n + 1) + 8 * k + 2)[0], ends[k + 1] - ends[k]
        if fc & 0x40000000:
            at = (fc & 0x3fffffff) // 2
            chars += [(c, at + j) for j, c in enumerate(main[at:at + size].decode('cp1252', 'replace'))]
        else:
            text = main[fc:fc + 2 * size].decode('utf-16-le', 'surrogatepass')
            chars += [(c, fc + 2 * j) for j, c in enumerate(text)]
    more = ole.get_named_stream('Data') or b''
    blocks, letters = _looks(main, piece(0x102), 13, more), _looks(main, piece(0xFA), 1)
    body, notes, heads, _, remarks, ending, boxes = struct.unpack_from('<7i', main, 0x4C)

    def part(a, b):
        paper, hidden = Paper(), []
        for c, at in chars[a:b]:
            if c in '\x13\x14\x15':  # поле: код между первым и вторым знаком не виден, виден результат
                hidden = hidden + [True] if c == '\x13' else hidden[:-1] + [False] if c == '\x14' else hidden[:-1]
            elif any(hidden):
                if c == '\x01' and len(far := _find(letters, at).get(0x6A03, b'')) == 4:
                    paper.text(_choice(more[int.from_bytes(far, 'little'):]))
            elif c in '\r\x07\x0c':
                look = _find(blocks, at)
                inside, last = look.get(0x2416, b'\0')[0], look.get(0x2417, b'\0')[0]
                if c == '\x07' and last:
                    form = look.get(0xD608, b'')
                    many = form[2] if len(form) > 2 else 0
                    full = len(form) >= 5 + 2 * many
                    paper.row(struct.unpack_from(f'<{many + 1}h', form, 3) if full else (),
                              {j for j in range(many) if 6 + 2 * many + 20 * j < len(form) and form[5 + 2 * many + 20 * j] >> 5 & 3 == 1} if full else ())
                else:
                    paper.cell() if c == '\x07' else paper.par(bool(inside))
            elif c == '\x0b':
                paper.text('\n')
            elif c in '\t\x1e':
                paper.text('\t' if c == '\t' else '-')
            elif c >= ' ':
                look = _find(letters, at)
                if not any(look.get(k, b'\0')[:1] == b'\1' for k in (0x0800, 0x083C, 0x0837, 0x2A53)):  # удалено правкой, скрыто, зачёркнуто
                    paper.text(symbol(int.from_bytes(look[0x6A09][2:4], 'little')) if len(look.get(0x6A09, b'')) == 4 and look.get(0x0855, b'\1')[:1] == b'\1' else c)
        return paper.finish()

    once = lambda text: '\n'.join(dict.fromkeys(x for x in text.split('\n') if x.strip()))
    start = body + notes
    after = start + heads + remarks + ending
    return '\n'.join([once(part(start, start + heads)), part(0, body), once(part(body, start)), once(part(after, after + boxes))])


# ---------- RTF ----------

SKIP = {b'fonttbl', b'colortbl', b'stylesheet', b'info', b'pict', b'object', b'themedata', b'colorschememapping', b'latentstyles', b'datastore', b'listtable', b'listoverridetable', b'rsidtbl',
        b'generator', b'xmlnstbl', b'fldinst', b'pntext', b'listtext', b'nonshppict', b'filetbl', b'revtbl', b'mmathPr', b'htmltag', b'pnseclvl', b'shprslt', b'sp'}
SIGNS = {b'line': '\n', b'tab': '\t', b'emdash': '—', b'endash': '–', b'lquote': '‘', b'rquote': '’', b'ldblquote': '“', b'rdblquote': '”', b'bullet': '•', b'emspace': ' ', b'enspace': ' '}
SETS = {2: 'symbol', 204: 'cp1251', 238: 'cp1250', 161: 'cp1253', 162: 'cp1254', 186: 'cp1257', 134: 'gb18030', 128: 'cp932', 136: 'cp950', 129: 'cp949'}
TOKEN = re.compile(rb"\\([a-zA-Z]{1,32})(-?\d{1,10})? ?|\\'([0-9a-fA-F]{2})|\\(.)|([{}])|[\r\n]+|([^\\{}\r\n]+)", re.S)


def rtf(data):
    data = re.sub(rb'\{\\\*\\fldinst\s*(?P<own>\{(?:\\[a-z]+-?\d*\s*)*)?\s*SYMBOL\s+(\d+)\s+\\\\f\s*"([^"{}]*)"[^{}]*(?(own)\}\s*\}|\})', lambda m: b'{\\u%d?}' % ord(symbol(int(m[2]), m[3].decode('latin-1'))), data)
    paper, stack, fonts, page, raw, skip_next, edges, joined = Paper(), [], {}, 'cp1251', b'', 0, [0], set()
    now = {'skip': False, 'uc': 1, 'font': None, 'inside': False, 'fonts': False, 'gone': False, 'item': False}
    code = lambda: fonts.get(now['font']) or page
    form = {}  # галочка или список старого бланка

    def flush():
        nonlocal raw
        if raw:
            paper.text(''.join(symbol(b) if b > 32 else ' ' for b in raw) if code() == 'symbol' else raw.decode(code(), 'replace'))
            raw = b''

    for m in TOKEN.finditer(data):
        word, number, byte, sign, brace, text = m.groups()
        number = int(number) if number else None
        if byte is None and not (text and not now['skip'] and not skip_next):
            flush()
        if brace == b'{':
            stack.append(dict(now))
        elif brace:
            now = stack.pop() if stack else now
        elif word:
            if word == b'bin':
                continue
            if skip_next and word != b'u':
                skip_next = 0
            if word == b'shptxt':  # надпись поверх страницы
                now['skip'] = False
                paper.text('\n')
            elif word in SKIP:
                now['skip'], now['fonts'] = True, word == b'fonttbl'
            elif word == b'ansicpg' and number:
                page = {10000: 'mac-roman', 10007: 'mac-cyrillic', 936: 'gb18030'}.get(number) or (f'cp{number}' if number in (437, 850, 852, 866, 874, 932, 949, 950, *range(1250, 1259)) and number != 1252 else 'cp1251')
            elif word == b'f':
                now['font'] = number
            elif word == b'fcharset' and now['fonts']:
                fonts[now['font']] = SETS.get(number)
            elif word in (b'fftype', b'ffres', b'ffdefres'):
                form[word] = number or 0
            elif word == b'ffl':
                now['item'] = True
                form.setdefault('some', []).append(b'')
            elif word == b'fldrslt':
                some, at = form.get('some', []), form.get(b'ffdefres', 0) if form.get(b'ffres', 25) == 25 else form[b'ffres']
                paper.text({1: '☒ ' if at else '☐ ', 2: some[at].decode(page, 'replace').strip() if at < len(some) else ''}.get(form.get(b'fftype'), ''))
                form.clear()
            elif word == b'uc':
                now['uc'] = number or 0
            elif word in (b'deleted', b'htmlrtf', b'strike', b'striked', b'v'):  # удалено правкой, зачёркнуто или скрыто
                now['gone'] = number != 0
            elif word == b'plain':
                now['gone'] = False
            elif now['skip'] or now['gone']:
                continue
            elif word == b'u' and number is not None:
                paper.text(chr(number % 65536))
                skip_next = now['uc']
            elif word in (b'par', b'sect', b'page'):
                paper.par(now['inside'])
            elif word == b'pard':
                now['inside'] = False
            elif word == b'intbl':
                now['inside'] = True
            elif word == b'cell':
                paper.cell()
            elif word == b'row':
                paper.row(edges, joined)
            elif word == b'trowd':
                edges, joined = [0], set()
            elif word == b'trleft':
                edges[0] = number or 0
            elif word == b'clvmrg':
                joined.add(len(edges) - 1)
            elif word == b'cellx':
                edges = [*edges, number or 0]
            elif word in SIGNS:
                paper.text(SIGNS[word])
        elif byte is not None:
            if skip_next:
                skip_next -= 1
            elif now['item']:
                form['some'][-1] += bytes.fromhex(byte.decode())
            elif not now['skip'] and not now['gone']:
                raw += bytes.fromhex(byte.decode())
        elif sign:
            if sign == b'*':
                now['skip'] = True
            elif not now['skip'] and not now['gone']:
                paper.text({b'~': ' ', b'_': '-', b'-': '', b'\n': '\n', b'\r': '\n'}.get(sign, sign.decode('latin-1')))
        elif text and now['item']:
            form['some'][-1] += text
        elif text and not now['skip'] and not now['gone']:
            text, skip_next = text[skip_next:], max(0, skip_next - len(text))
            raw += text
    flush()
    return paper.finish().encode('utf-16', 'surrogatepass').decode('utf-16', 'replace')


# ---------- веб-страницы и письма ----------

class _Html(HTMLParser):
    LINE = {'p', 'div', 'br', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'hr', 'ul', 'ol', 'title', 'blockquote', 'section', 'header', 'footer', 'pre'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.paper, self.off, self.depth, self.quote, self.span, self.hold, self.gone = Paper(), 0, 0, 0, (1, 1), {}, None

    def end(self):
        if self.paper.now.strip() or self.paper.words:
            self.paper.now = ('> ' if self.quote and self.paper.now.strip() and not self.depth else '') + self.paper.now.strip()
            self.paper.par(self.depth > 0) if self.paper.now else None
        self.paper.now = ''

    def fill(self):
        """Ячейки, которые спустились сюда из строк выше."""
        while (at := len(self.paper.cells)) in self.hold:
            words, left = self.hold.pop(at)
            self.paper.cells.append(words)
            if left > 1:
                self.hold[at] = (words, left - 1)

    def cell(self):
        self.end()
        self.fill()
        at, (wide, high) = len(self.paper.cells), self.span
        self.paper.cell()
        if high > 1:
            self.hold[at] = (self.paper.cells[at], high - 1)
        self.paper.cells += [[] for _ in range(wide - 1)]
        self.span = 1, 1

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if self.gone and tag == self.gone[0]:
            self.gone = None if tag in ('p', 'li', 'td', 'th', 'tr') else [tag, self.gone[1] + 1]  # <p> часто не закрывают
        if not self.gone and tag not in ('br', 'hr', 'img', 'input', 'meta', 'link', 'col') and (tag in ('s', 'strike', 'del') or re.search(r'line-through|display\s*:\s*none|mso-hide\s*:\s*all', (attrs.get('style') or '').lower())):
            self.gone = [tag, 1]  # зачёркнуто или не видно
        if tag == 'input' and (attrs.get('type') or '').lower() in ('checkbox', 'radio'):
            self.paper.text('☒ ' if 'checked' in attrs else '☐ ')
        if tag in ('script', 'style', 'head') and tag != 'title':
            self.off += tag != 'head'
        elif tag == 'table':
            if self.depth:
                self.end()
            else:
                self.end()
                self.paper.table()
                self.hold = {}
            self.depth += 1
        elif tag == 'tr' and self.depth == 1 and (self.paper.cells or self.paper.words):
            self.end()
            self.paper.row()
        elif tag in ('td', 'th') and self.depth == 1:
            if self.paper.words or self.paper.now.strip():
                self.cell()
            size = lambda k: max(1, min(100, int(re.match(r'\d*', attrs.get(k) or '1')[0] or 1)))
            self.span = size('colspan'), size('rowspan')
        elif tag in self.LINE:
            self.end()
            self.quote += tag == 'blockquote'

    def handle_endtag(self, tag):
        if self.gone and tag == self.gone[0]:
            self.gone = [tag, self.gone[1] - 1] if self.gone[1] > 1 else None
        if tag in ('script', 'style'):
            self.off = max(0, self.off - 1)
        elif tag in ('td', 'th') and self.depth == 1:
            self.cell()
        elif tag in ('td', 'th', 'tr') and self.depth > 1:
            self.end()
        elif tag == 'tr' and self.depth == 1:
            self.fill()
            if self.paper.cells:
                self.paper.row()
        elif tag == 'table' and self.depth:
            if self.depth == 1 and self.paper.cells and (self.paper.words or self.paper.now.strip()):
                self.cell()
            self.end()
            self.depth -= 1
            if not self.depth:
                self.paper.table()
        elif tag in self.LINE:
            self.end()
            self.quote = max(0, self.quote - (tag == 'blockquote'))

    def handle_data(self, s):
        if not self.off and not self.gone:
            self.paper.text(re.sub(r'\s+', ' ', s))


def page(data):
    """Веб-страница: отчёты и таблицы из 1С с расширением .xls или .doc часто сохранены именно так."""
    if isinstance(data, bytes):
        named = re.search(rb'charset\s*=\s*["\']?\s*([\w-]+)', data[:4000])
        try:
            data = data.decode(named[1].decode() if named else 'utf-8-sig')
        except (LookupError, UnicodeDecodeError):
            data = decode(data)
    h = _Html()
    h.feed(data)
    h.close()
    h.end()
    return h.paper.finish()


def _letter(sender, to, when, about, body):
    head = [f'{k}: {v}' for k, v in (('От', sender), ('Кому', to), ('Дата', f'{when:%d.%m.%Y %H:%M}' if when else ''), ('Тема', about)) if v]
    return '\n'.join([*head, '', body.strip()]).strip()


def _plain(s):
    """Русские буквы в заголовке письма без пометки о кодировке."""
    try:
        return decode(s.encode('ascii', 'surrogateescape')) if s and re.search('[\udc80-\udcff]', s) else s or ''
    except UnicodeEncodeError:
        return s


def eml(data):
    """Письмо из почты: (текст письма, [(имя вложения, содержимое)])"""
    m = email.message_from_bytes(data, policy=email.policy.default)

    def said(part):
        raw = part.get_payload(decode=True) or b''
        try:
            text = raw.decode(part.get_content_charset() or 'utf-8')
        except (LookupError, UnicodeDecodeError):
            text = decode(raw)
        return page(text) if part.get_content_type() == 'text/html' else text.replace('\r\n', '\n')

    body, files = m.get_body(('plain', 'html')), []
    text = said(body) if body is not None else ''
    if len(text.strip()) < 3 and (rich := m.get_body(('html',))) is not None:
        text = said(rich)

    def walk(part):
        for x in part.iter_parts() if part.is_multipart() and part.get_content_type() != 'message/rfc822' else ():
            name = _plain(x.get_filename())
            if x.get_content_type() == 'message/rfc822':
                inner = x.get_payload(0) if x.is_multipart() else None
                if inner is not None:
                    files.append(((name or _plain(str(inner.get('subject') or '')) or 'Письмо') + ('' if name.lower().endswith('.eml') else '.eml'), inner.as_bytes()))
            elif x.is_multipart():
                walk(x)
            elif name:
                files.append((name, x.get_payload(decode=True) or b''))
    walk(m)
    try:
        when = email.utils.parsedate_to_datetime(str(m.get('date')))
    except (TypeError, ValueError):
        when = None
    return _letter(_plain(str(m.get('from') or '')), _plain(str(m.get('to') or '')), when, _plain(str(m.get('subject') or '')), text), files


def _unpacked(b):
    """Сжатый RTF из Outlook."""
    size, kind = struct.unpack_from('<I', b, 4)[0], b[8:12]
    if kind != b'LZFu':
        return b[16:16 + size]
    book = bytearray(br'{\rtf1\ansi\mac\deff0\deftab720{\fonttbl;}{\f0\fnil \froman \fswiss \fmodern \fscript \fdecor MS Sans SerifSymbolArialTimes New RomanCourier{\colortbl\red0\green0\blue0' + b'\r\n' + br'\par \pard\plain\f0\fs20\b\i\u\tab\tx').ljust(4096, b'\0')
    at, i, out = 207, 16, bytearray()

    def put(c):
        nonlocal at
        out.append(c)
        book[at % 4096] = c
        at += 1
    while i < len(b) and len(out) < size:
        marks, i = b[i], i + 1
        for bit in range(8):
            if marks >> bit & 1:
                if i + 1 >= len(b):
                    return bytes(out)
                pair, i = b[i] << 8 | b[i + 1], i + 2
                if pair >> 4 == at % 4096:
                    return bytes(out)
                for k in range((pair & 15) + 2):
                    put(book[((pair >> 4) + k) % 4096])
            elif i < len(b):
                put(b[i])
                i += 1
    return bytes(out)


def msg(data):
    """Письмо, сохранённое из Outlook: (текст письма, [(имя вложения, содержимое)])"""
    ole = CompDoc(data, logfile=io.StringIO())

    def folder(path):
        """Что лежит в папке письма: {имя: номер записи}"""
        at = 0
        for name in path:
            at = next(i for i in ole.dirlist[at].children if ole.dirlist[i].name == name)
        return {ole.dirlist[i].name: i for i in ole.dirlist[at].children}

    def stream(path):
        try:
            return ole.get_named_stream('/'.join(path)) or b''
        except Exception:  # пустой поток xlrd считает повреждённым
            return b''

    def letter(path, skip):
        have = folder(path)

        def prop(tag, where=(), have=have):
            for kind, read in (('001F', lambda b: b.decode('utf-16-le', 'replace')), ('001E', decode)):
                if (name := f'__substg1.0_{tag}{kind}') in have:
                    return read(stream([*path, *where, name])).rstrip('\0')
            return ''

        text = prop('1000')
        if not text.strip():
            rich = stream([*path, '__substg1.0_10130102']) or prop('1013')
            packed = stream([*path, '__substg1.0_10090102'])
            text = page(rich) if rich else rtf(_unpacked(packed)) if packed else ''
        when, props = None, stream([*path, '__properties_version1.0'])[skip:]
        for i in range(0, len(props) - 15, 16):
            kind, tag, _, value = struct.unpack_from('<HHIq', props, i)
            if kind == 0x40 and tag in (0x39, 0xE06) and value > 0 and (tag == 0x39 or not when):
                when = (datetime.datetime(1601, 1, 1, tzinfo=datetime.timezone.utc) + datetime.timedelta(microseconds=value // 10)).astimezone()
        files = []
        for name in sorted(x for x in have if x.startswith('__attach')):
            inner = folder([*path, name])
            title = prop('3707', [name], inner) or prop('3704', [name], inner) or prop('3001', [name], inner) or 'вложение'
            if '__substg1.0_3701000D' in inner:
                more, others = letter([*path, name, '__substg1.0_3701000D'], 24)
                files += [(title + '.txt', more.encode()), *others]
            elif '__substg1.0_37010102' in inner:
                files.append((title, stream([*path, name, '__substg1.0_37010102'])))
        return _letter(prop('0C1A') or prop('0042'), prop('0E04'), when, prop('0037'), text.replace('\r\n', '\n')), files
    return letter([], 32)


def mail(name, data):
    """(текст письма, вложения) или None, если это не письмо."""
    ext = os.path.splitext(name)[1].lower()
    if ext == '.msg' and data.startswith(OLE):
        return msg(data)
    return eml(data) if ext in ('.eml', '.mht', '.mhtml') or ext == '.msg' else None
