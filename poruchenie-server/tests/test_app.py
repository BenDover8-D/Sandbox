import ctypes
import http.client
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import zipfile
from pathlib import Path

import docx
import openpyxl
import pypdfium2
import pypdfium2.raw
import pytest
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'app'))
import check  # noqa: E402
import epe  # noqa: E402
import llm  # noqa: E402
import main  # noqa: E402
import output  # noqa: E402
import reader  # noqa: E402
import uliki  # noqa: E402


def load(s):
    p = os.path.join(ROOT, 'primer', s)
    want = json.load(open(os.path.join(p, 'otvet.json'), encoding='utf-8'))
    files = {n: open(os.path.join(p, n), 'rb').read() for n in sorted(os.listdir(p)) if n != 'otvet.json'}
    return want, files, [(n, reader.read(n, d)[0]) for n, d in files.items()]


@pytest.mark.parametrize('s', ['a', 'b'])
def test_right_answer_is_confirmed(s):
    want, _, docs = load(s)
    f = check.fields(want['fields'], docs)
    unsure = {k for k, x in f.items() if k in want['fields'] and x['status'] != 'ok'}
    # комплект b: страна отправителя прямо не названа, тара стоит в таблице без подписи в той же строке
    assert unsure == ({'rate'} if s == 'a' else {'rate', 'tare_kg', 'sender_country'}), {k: f[k] for k in unsure}
    assert all(x['status'] == 'missing' for k, x in f.items() if k not in want['fields'])


def test_invented_values_are_flagged():
    _, _, docs = load('b')
    f = check.fields({'rate': '72500', 'route': 'Москва-Пекин', 'ready_from': '01.03.2027', 'forwarder_inn': '1234567890',
                      'empty': 'Да', 'net_kg': '79560', 'number': 'нет', 'date': 'скоро'}, docs)
    assert {k: f[k]['status'] for k in ('rate', 'route', 'ready_from', 'forwarder_inn', 'empty', 'net_kg', 'number', 'date')} == {
        'rate': 'check', 'route': 'check', 'ready_from': 'check', 'forwarder_inn': 'check', 'empty': 'check', 'net_kg': 'check',
        'number': 'missing', 'date': 'missing'}


def test_order_number_is_not_taken_from_request():
    _, _, docs = load('b')
    f = check.fields({'number': '118', 'date': '14.01.2027', 'forwarder_name': 'АО «Магистраль-Тест"'}, docs)
    assert not f['number']['value'] and not f['date']['value'] and f['forwarder_name']['value'] == 'АО «Магистраль-Тест»'
    f = check.fields({'number': '35', 'date': '15.01.2027'}, docs + [('x', 'Поручение № 35 от 15.01.2027')])
    assert f['number']['status'] == f['date']['status'] == 'ok'
    assert check.fields({'origin': 'Российская Федерация'}, docs)['origin'] == {
        'value': 'Россия', 'status': 'ok', 'file': '1-zayavka-zakazchika.docx', 'note': '', 'line': 'Страна происхождения | Российская Федерация'}


def test_place_of_delivery_is_not_receiver_address():
    want, _, docs = load('c')
    f = check.fields({**want['fields'], 'receiver_address': 'г. Сиань, терминал Demo Port, 5'}, docs)  # так ошиблась настоящая модель
    assert f['receiver_address']['status'] == 'check' and 'пункт назначения' in f['receiver_address']['note']
    assert check.fields(want['fields'], docs)['receiver_address']['status'] == 'ok'


def test_customer_rate_warning():
    want, _, docs = load('b')
    text = ' '.join(check.other_rates(want['fields']['rate'], docs))
    assert '95 000' in text and '1 500' not in text


def test_containers_and_remarks():
    want, _, docs = load('a')
    c = check.containers(docs)
    assert len(c) == 5 and c[0] == {'number': 'TSTU0000014', 'cargo_kg': '20000'}
    text = ' '.join(check.remarks(want['fields'], c))
    for part in ('TSTU0000057', 'первых 6 знаках', 'страна не совпадает'):
        assert part in text
    assert 'не равна весу' not in text


@pytest.mark.parametrize('s,n', [('18 000', 18000), ('18000,00', 18000), ('229 400 кг', 229400), ('3,7', 3.7),
                                 ('1,234,567', 1234567), ('50 614 руб.', 50614), ('около 5', None)])
def test_numbers(s, n):
    assert check.to_number(s) == n


def test_excel_is_safe():
    data = output.excel({'route': '=HYPERLINK("http://x")', 'net_kg': '100 000', 'origin': 'Россия'},
                        [{'number': 'TSTU0000014', 'cargo_kg': '20000'}], ['=1+1'])
    wb = openpyxl.load_workbook(io.BytesIO(data))
    rows = {r[0].value: r[1] for r in wb['Поручение'].iter_rows(min_row=3)}
    assert rows['Маршрут'].data_type == 's' and rows['Вес нетто, кг'].value == 100000
    assert rows['Страна происхождения груза'].value == 'Россия (643)' and rows['Номер поручения'].value == 'НЕ ЗАПОЛНЕНО'
    assert wb['Что проверить']['A1'].data_type == 's' and wb['Контейнеры']['C2'].value == 20000


def test_bad_files():
    for name, data in (('a.exe', b'1'), ('a.doc', b'1'), ('a.pdf', b'broken'), ('a.docx', b'broken'), ('a.txt', b' '), ('a.jpg', b'x')):
        with pytest.raises(reader.ReadError):
            reader.read(name, data)


def scan(stamp=''):
    """Скан одной страницей PDF. stamp: текст поверх картинки, как его ставят программы электронного документооборота."""
    out = io.BytesIO()
    Image.open(os.path.join(ROOT, 'primer', 'b', '4-prilozhenie-stavka-skan.jpg')).convert('RGB').save(out, 'PDF', resolution=150)
    if stamp:
        pdf, raw = pypdfium2.PdfDocument(out.getvalue()), pypdfium2.raw
        page = pdf[0]
        text, letters = raw.FPDFPageObj_NewTextObj(pdf, b'Helvetica', 9), ctypes.create_string_buffer((stamp + '\0').encode('utf-16-le'))
        raw.FPDFText_SetText(text, ctypes.cast(letters, ctypes.POINTER(raw.FPDF_WCHAR)))
        raw.FPDFPageObj_Transform(text, 1, 0, 0, 1, 40, 20)
        raw.FPDFPage_InsertObject(page, text)
        raw.FPDFPage_GenerateContent(page)
        out = io.BytesIO()
        pdf.save(out)
    return out.getvalue()


seen_as = lambda text: ([(0, 10, [(text, 0, 100)])], [], 10)  # одна строка на странице


def test_scan_with_a_stamp(monkeypatch):
    """Штамп на скане это текст, но читать нужно картинку. То же, если вместо букв в PDF номера знаков."""
    stamp = 'Signed in Diadoc 24.12.2026 14:05 page 1 of 1, document id 0f8fad5b-d9cb-469f-a165-70867728950e'
    text, seen = reader.read('скан.pdf', scan(stamp))
    assert seen and 'ставк' in text.lower() and len(text) > 300
    monkeypatch.setattr(reader, 'ocr', lambda image: seen_as('коротко'))
    assert reader.read('скан.pdf', scan(stamp)) == (stamp, False)  # картинка на всю страницу, но прочесть на ней больше нечего
    monkeypatch.setattr(reader, '_page', lambda page: seen_as('(cid:12)(cid:7)' * 20 + ' 2026'))
    assert reader.read('скан.pdf', scan(stamp)) == ('коротко', True)


def test_picture_inside_word():
    word, picture = docx.Document(), io.BytesIO()
    Image.new('L', (900, 1200), 255).save(picture, 'PNG')
    word.add_picture(picture)
    out = io.BytesIO()
    word.save(out)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(reader, 'ocr', lambda image: seen_as(f'Заявка со снимка {image.width}'))
        assert reader.read('а.docx', out.getvalue()) == ('Заявка со снимка 900', True)


def test_unseen_characters():
    """Знаки, которых не видно, широкие китайские цифры и испорченная кодировка не мешают находить номера."""
    text = 'TS\u00adTU\u200b0000014\x0cВес：７８０００ кг\x00 \uf0b7 ٣ места\r\nконец'
    assert reader.read('а.txt', text.encode())[0] == 'TSTU0000014\nВес:78000 кг  3 места\nконец'
    assert reader._russian('Договор перевозки груза № 15'.encode('cp1251').decode('latin-1')) == 'Договор перевозки груза № 15'.replace('№', '№') and reader._russian('Café Malaszewicze, 12') == 'Café Malaszewicze, 12'


def test_absurd_values():
    """Нелепые значения из испорченных документов дают замечание, а не внутреннюю ошибку."""
    assert not check.inn_ok('99000О2021') and not check.inn_ok('٩٩٠٠٠٠٢٠٢١') and not check.container_ok('TSTU٠٠٠٠٠١٤') and check.to_number('1' * 400) is None and uliki.amount('1' * 400) == 10 ** 15 and check.to_date('01.01.0001') is None
    data = output.excel({'cargo': 'бумага\x0b в рулонах\x00', 'net_kg': '1' * 400}, [{'number': 'x\x07', 'cargo_kg': ''}], ['\x1f'])
    assert openpyxl.load_workbook(io.BytesIO(data))['Контейнеры']['B2'].value == 'x '
    stop = epe.build({'containers': '100000000', 'empty': 'Да', 'cargo': 'Порожние контейнеры'}, [])['stop']
    assert any('100000000 это слишком много' in x for x in stop)


@pytest.fixture
def server(monkeypatch, tmp_path):
    monkeypatch.setenv('PORUCHENIE_DATA', str(tmp_path))
    monkeypatch.setattr(llm, 'find_model', lambda: {'title': 'проба', 'path': 'x'})
    app = main.Handler.app = main.App()
    s = main.http.server.ThreadingHTTPServer(('127.0.0.1', 0), main.Handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def call(method, path, body=None, headers=None, key=True):
        c = http.client.HTTPConnection('127.0.0.1', s.server_port)
        h = {'X-Poruchenie': '1', **({'Cookie': f'k{s.server_port}={app.token}'} if key else {}), **(headers or {})}
        c.request(method, path, body if isinstance(body, bytes) or body is None else json.dumps(body).encode(), h)
        r = c.getresponse()
        return r.status, r.read()
    yield app, call
    s.shutdown()


def archive(files, flag=0):
    """ZIP с именами в тех байтах, как их пишет Windows или Mac: {имя в байтах: содержимое}"""
    out, names = io.BytesIO(), {f'n{i:03}'.ljust(len(n), '_'): n for i, n in enumerate(files)}
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for fake, n in names.items():
            z.writestr(fake, files[n])
    data = out.getvalue()
    for fake, n in names.items():
        data = data.replace(fake.encode(), n)
    if flag:
        for mark, at in ((b'PK\x03\x04', 6), (b'PK\x01\x02', 8)):
            data = b''.join(x if i == 0 else mark + x[:at - 4] + bytes([x[at - 4] | flag]) + x[at - 3:] for i, x in enumerate(data.split(mark)))
    return data


def test_archives():
    text = 'Заявка № 5'.encode()
    windows = {'Перевозка 1/Заявка.txt'.encode('cp866'): text, 'Договор.txt'.encode('cp866'): text, '合同.txt'.encode('gb18030'): text, 'Перевозка 1/Thumbs.db'.encode('cp866'): b'1',
               'Счёт № 7.txt'.encode('cp1251'): text}
    assert reader.unpack('Документы.ZIP', archive(windows)) == ([('Заявка.txt', text, 'Перевозка 1'), ('Договор.txt', text, ''), ('合同.txt', text, ''), ('Счёт № 7.txt', text, '')], [])
    mac = {'Й/Ёлка й.txt'.encode(): text, 'Перевозка/'.encode(): b'', '__MACOSX/Й/._Ёлка.txt'.encode(): b'1', '.DS_Store'.encode(): b'1', '~$заявка.docx'.encode(): b'1'}
    assert reader.unpack('a.zip', archive(mac)) == ([('Ёлка й.txt', text, 'Й')], [])
    evil = {b'../../etc/x.txt': text, b'C:\\Windows\\y.txt': text, b'/abs/z.txt': text}  # пути за пределы папки
    assert [x[::2] for x in reader.unpack('a.zip', archive(evil))[0]] == [('x.txt', 'etc'), ('y.txt', 'C: / Windows'), ('z.txt', 'abs')]
    inner = archive({'Счёт.txt'.encode('cp866'): text})
    assert reader.unpack('a.zip', archive({'Папка/Вложенный.zip'.encode('cp866'): inner})) == ([('Счёт.txt', text, 'Папка / Вложенный')], [])
    deep = inner
    for _ in range(3):
        deep = archive({b'x.zip': deep, b'ok.txt': text})
    files, bad = reader.unpack('a.zip', deep)
    assert len(files) == 3 and bad == ['x.zip: архив внутри архива слишком глубоко']
    assert reader.unpack('Акт.pdf', b'1') == ([('Акт.pdf', b'1', '')], [])


def test_bad_archives(monkeypatch):
    for name, data, why in (('a.zip', archive({b'x.txt': b'1'}, flag=1), 'закрыт паролем'), ('a.zip', b'PK', 'повреждён'), ('a.zip', archive({b'.DS_Store': b'1'}), 'пустой'),
                            ('a.rar', b'Rar!', 'обычный архив ZIP')):
        with pytest.raises(reader.ReadError, match=why):
            reader.unpack(name, data)
    monkeypatch.setattr(reader, 'MAX_FILE', 1 << 20)
    monkeypatch.setattr(reader, 'MAX_UNZIPPED', 3 << 20)
    big = bytes(9 << 20)
    assert reader.unpack('a.zip', archive({b'big.txt': big, b'ok.txt': b'1'})) == ([('ok.txt', b'1', '')], ['big.txt: файл больше 1 МБ'])
    with pytest.raises(reader.ReadError, match='больше 3 МБ'):
        reader.unpack('a.zip', archive({b'%d.txt' % i: big[:1 << 20] for i in range(4)}))
    monkeypatch.setattr(reader, 'MAX_ZIPPED', 5)
    with pytest.raises(reader.ReadError, match='больше 5 файлов'):
        reader.unpack('a.zip', archive({b'%d.txt' % i: b'1' for i in range(6)}))


def test_archive_on_the_page(server):
    app, call = server
    send = lambda path, name, data: call('POST', path, data, {'X-Name': urllib.parse.quote(name)})
    _, files, _ = load('b')
    status, answer = send('/api/file', 'Перевозка.zip', archive({('Заявка 118/' + n).encode('cp866'): d for n, d in files.items()} | {'акт.doc'.encode('cp866'): b'1'}))
    assert status == 200 and json.loads(answer)['bad'] == ['акт.doc: файл не открывается. Возможно, он повреждён или защищён паролем.']
    docs = json.loads(call('GET', '/api/state')[1])['docs']
    assert [x['name'] for x in docs] == list(files) and {x['folder'] for x in docs} == {'Заявка 118'}
    status, answer = send('/api/file', 'x.zip', archive({b'x.txt': b'1'}, flag=1))
    assert status == 422 and 'паролем' in json.loads(answer)['error']


def test_strangers_are_refused(server):
    app, call = server
    assert call('GET', '/api/state', key=False)[0] == 403
    assert call('GET', '/?k=wrong', key=False)[0] == 403
    assert call('GET', '/api/state', headers={'Host': 'evil.example'})[0] == 403
    assert call('POST', '/api/reset', {}, headers={'X-Poruchenie': ''})[0] == 403
    assert call('GET', f'/?k={app.token}', key=False)[0] == 303


def test_second_click_does_not_open_second_copy(tmp_path):
    env = {**os.environ, 'PORUCHENIE_DATA': str(tmp_path)}
    run = lambda: subprocess.Popen([sys.executable, os.path.join(ROOT, 'app', 'main.py'), '--no-browser'], env=env)
    copies, stop = [run() for _ in range(4)], time.time() + 30
    try:
        while sum(p.poll() is None for p in copies) > 1 and time.time() < stop:
            time.sleep(0.1)
        assert sorted(p.poll() is None for p in copies) == [False, False, False, True]
        url = json.load(open(tmp_path / 'zapushcheno.json'))['url']
        port, key = urllib.parse.urlsplit(url).port, url.rpartition('=')[2]
        c = http.client.HTTPConnection('127.0.0.1', port)
        c.request('POST', '/api/quit', b'{}', {'Cookie': f'k{port}={key}', 'X-Poruchenie': '1'})
        copies.append(run())  # нажали на значок, пока программа закрывается: должна открыться заново
        c.getresponse()
        while time.time() < stop and not (sum(p.poll() is None for p in copies) == 1 and copies[-1].poll() is None
                                          and main.working_url(str(tmp_path / 'zapushcheno.json'))):
            time.sleep(0.1)
        assert copies[-1].poll() is None and main.working_url(str(tmp_path / 'zapushcheno.json')) != url
    finally:
        for p in copies:
            p.kill()


def test_whole_path(server, monkeypatch):
    app, call = server
    want, files, _ = load('a')
    monkeypatch.setattr(app.engine, 'extract', lambda model, docs, company, progress, cancelled: {**want['fields'], '_': company})
    for n, d in files.items():
        assert call('POST', '/api/file', d, {'X-Name': urllib.parse.quote(n)})[0] == 200
    status, body = call('POST', '/api/file', b'1', {'X-Name': 'a.exe'})
    assert status == 422 and 'формат' in body.decode()
    call('POST', '/api/company', {'company': 'ООО «Образец-Транс»'})
    call('POST', '/api/fill')
    for _ in range(50):
        state = json.loads(call('GET', '/api/state')[1])
        if state['result'] or state['error']:
            break
        time.sleep(0.1)
    r = state['result']
    rate = r['fields']['rate']
    assert (rate['value'], rate['status'], rate['file']) == ('20000', 'thought', '2-dogovor.pdf') and 'последнее соглашение' in rate['note'] and rate['line'].startswith('Стоимость услуг составляет 20 000 рублей')
    status, x = call('POST', '/api/excel', {'values': {k: f['value'] for k, f in r['fields'].items()}, 'containers': r['containers'], 'remarks': r['remarks']})
    book = openpyxl.load_workbook(io.BytesIO(x))
    assert status == 200 and book.sheetnames == ['Поручение', 'Контейнеры', 'Что проверить']
    source = {r[0].value: r[2].value for r in book['Поручение'].iter_rows(min_row=3)}
    assert source['Ставка экспедитора за контейнер, руб.'].startswith('додумано: выбрана из нескольких') and source['Экспедитор'] == 'из документа: 1-zayavka.docx' and not source['Номер поручения']
    app.forget()
    state = json.loads(call('GET', '/api/state')[1])
    assert state['forget'] == 10 and state['result'] and state['docs']
    app.issued -= main.FORGET_SECONDS + 1  # после выдачи прошло время: документы и ответ забыты
    app.forget()
    state = json.loads(call('GET', '/api/state')[1])
    assert not state['docs'] and not state['result'] and not state['forget']


def test_xml_for_kontur(server):
    app, call = server
    want, *_ = load('b')
    ask = lambda **more: json.loads(call('POST', '/api/xml', {'values': {**want['fields'], **more}, 'containers': [], 'signer': ' Петров  Пётр ', 'transport': '4'})[1])
    assert ask() == {'name': '', 'xml': None, 'notes': [], 'stop': ['Номер поручения']} and not app.issued
    r = ask(number='35', date='24.12.2026')
    assert r['name'].startswith('ON_POREXPKLT_') and 'ВерсПрог="Поручение экспедитору ' + main.VERSION in r['xml'] and app.issued
    assert main.App().signer == 'Петров Пётр'  # запоминается до следующего раза


def test_broken_download_is_refused(monkeypatch, tmp_path):
    monkeypatch.setenv('PORUCHENIE_DATA', str(tmp_path))
    src = tmp_path / 'src.bin'
    src.write_bytes(b'12345')
    d = llm.Download()
    m = {'file': 'm.gguf', 'size': 5, 'sha256': '0' * 64, 'url': src.as_uri()}
    d.start(m)
    while d.active:
        time.sleep(0.05)
    assert 'с ошибкой' in d.error and not os.listdir(tmp_path / 'models')


FAKE_AI = """#!{python}
import http.server, os, sys
mark = os.path.join(os.path.dirname(__file__), 'upal')
if not os.path.exists(mark) or {always}:
    open(mark, 'w').close()
    os.kill(os.getpid(), 4)  # так закрывается ИИ, которому не хватило команд процессора
class H(http.server.BaseHTTPRequestHandler):
    log_message = lambda *a: None
    def do_GET(self):
        self.send_response(200); self.end_headers()
http.server.HTTPServer(('127.0.0.1', int(sys.argv[sys.argv.index('--port') + 1])), H).serve_forever()
"""


@pytest.mark.parametrize('always', [False, True])
def test_ai_that_dies_at_start(always, monkeypatch, tmp_path):
    exe = tmp_path / 'llama-server'
    exe.write_text(FAKE_AI.format(python=sys.executable, always=always))
    exe.chmod(0o755)
    monkeypatch.setenv('LLAMA_SERVER', str(exe))
    monkeypatch.setenv('PORUCHENIE_DATA', str(tmp_path / 'data'))
    engine = llm.Engine()
    if always:
        with pytest.raises(llm.AIError, match=r'не запустился \(код -4\)'):
            engine.start({'path': 'x'})
        assert (tmp_path / 'data' / 'ii.log').read_text().count('закрылся при запуске, код -4') == 2
    else:  # со второго раза запустился
        engine.start({'path': 'x'})
        assert engine.proc
        engine.stop()


def test_simple_copy_of_ai(monkeypatch, tmp_path):
    monkeypatch.setenv('PORUCHENIE_DATA', str(tmp_path / 'data'))
    for n in ('llama-server.exe', 'llama.dll', 'ggml-cpu-x64.dll', 'ggml-cpu-haswell.dll', 'ggml-cpu-icelake.dll', 'ggml-cpu-zen4.dll'):
        (tmp_path / n).write_text(n)
    for _ in range(2):
        exe = llm.simple(str(tmp_path / 'llama-server.exe'))
    assert os.path.basename(exe) == 'llama-server.exe' and sorted(os.listdir(os.path.dirname(exe))) == ['ggml-cpu-haswell.dll', 'ggml-cpu-x64.dll', 'llama-server.exe', 'llama.dll']


def test_every_element_id_on_the_page_is_unique():
    html = (Path(check.__file__).parent / 'ui.html').read_text(encoding='utf-8')
    ids = re.findall(r'\sid="?([\w-]+)', html)
    assert ids and sorted(ids) == sorted(set(ids))
