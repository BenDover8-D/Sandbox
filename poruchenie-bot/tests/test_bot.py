import io
import json
import os
import sys
from datetime import date

import docx
import httpx
import openpyxl
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import ai  # noqa: E402
import bot  # noqa: E402
import order  # noqa: E402
import reader  # noqa: E402

PRIMER = os.path.join(ROOT, 'primer')
ANSWER = open(os.path.join(PRIMER, 'otvet.json'), encoding='utf-8').read()
FILES = {n: open(os.path.join(PRIMER, n), 'rb').read() for n in sorted(os.listdir(PRIMER)) if n != 'otvet.json'}


@pytest.fixture(scope='module')
def docs():
    return [(n, reader.read(n, d)) for n, d in FILES.items()]


class FakeTelegram:
    def __init__(self, files=None):
        self.files, self.texts, self.sent = files or {}, [], {}

    def call(self, method, files=None, **p):
        if method == 'sendMessage':
            assert len(p['text']) <= 4096
            self.texts.append(p['text'])
        if method == 'sendDocument':
            name, data = files['document']
            self.sent[name] = data

    def download(self, file_id):
        return self.files[file_id]


def msg(user=1, chat='private', **kw):
    return {'chat': {'id': user, 'type': chat}, 'from': {'id': user}, **kw}


@pytest.fixture
def yandex(monkeypatch):
    """Вместо Яндекса отвечает заготовка, запросы запоминаются."""
    monkeypatch.setenv('YANDEX_API_KEY', 'k')
    monkeypatch.setenv('YANDEX_FOLDER_ID', 'f')
    seen = []

    def post(url, json=None, headers=None, timeout=None):
        seen.append((json, headers))
        return httpx.Response(200, json={'choices': [{'finish_reason': 'stop', 'message': {'content': ANSWER}}]},
                              request=httpx.Request('POST', url))
    monkeypatch.setattr(ai.httpx, 'post', post)
    return seen


def test_whole_path(yandex):
    tg = FakeTelegram(FILES)
    b = bot.Bot(tg, {1})
    for name in FILES:
        b.handle(msg(document={'file_id': name, 'file_name': name}))
    b.handle(msg(text=bot.FILL))
    assert set(tg.sent) == {'Поручение.pdf', 'Поручение.xlsx'}
    assert tg.sent['Поручение.pdf'].startswith(b'%PDF')
    body, headers = yandex[0]
    assert headers['x-data-logging-enabled'] == 'false'
    assert 'ТЭ-01/27' in body['messages'][1]['content']
    report = tg.texts[-1]
    for part in ('Номер поручения', 'страна не совпадает с адресом', 'расходятся в первых 6 знаках', 'TSTU0000057', '21 000'):
        assert part in report
    assert 'Не смог подтвердить' not in report

    ws = openpyxl.load_workbook(io.BytesIO(tg.sent['Поручение.xlsx']), data_only=True)['Поручение']
    got = {ws.cell(r, 1).value: ws.cell(r, 2).value for r in range(1, 40)}
    assert got['Доставка груза'] == '01.02.2027 - 05.02.2027'
    assert got['Стоимость всего, руб. (справочно)'] == 100000
    assert 'НЕ НАЙДЕНО' in got['Адрес пункта назначения']


def test_stranger_is_refused(yandex):
    tg = FakeTelegram(FILES)
    b = bot.Bot(tg, {1})
    b.handle(msg(user=2, document={'file_id': '1-zayavka.docx', 'file_name': 'a.docx'}))
    b.handle(msg(user=1, chat='group', text=bot.FILL))
    assert len(tg.texts) == 1 and 'нет в списке' in tg.texts[0]
    assert not b.chats


def test_empty_answer_gives_no_invented_values(docs):
    xlsx, _, text = order.build({'fields': {}, 'container_numbers': [], 'conflicts': []}, docs)
    wb = openpyxl.load_workbook(io.BytesIO(xlsx), data_only=True)
    cells = [str(c.value) for row in wb['Поручение'].iter_rows() for c in row if c.value is not None]
    assert not [c for c in cells if '1899' in c or '1900' in c]
    assert '0 из 33' in text


def test_invented_value_is_flagged(docs):
    a = ai.parse(ANSWER)
    a['fields']['rate']['value'] = '19000'
    a['fields']['route'] = {'value': 'Москва-Пекин', 'quote': 'Маршрут Москва-Пекин', 'file': 'x'}
    _, _, doubtful = order.prepare(a, docs)
    assert len(doubtful) == 2


def test_document_text_cannot_become_formula(tmp_path):
    p = str(tmp_path / 'x.xlsx')
    order.fill({'route': '=HYPERLINK("http://x")'}, [], p)
    reader.soffice(p, 'xlsx', str(tmp_path / 'o'))
    assert openpyxl.load_workbook(tmp_path / 'o' / 'x.xlsx', data_only=True)['Перевозки']['L5'].value.startswith('=HYPER')


@pytest.mark.parametrize('s,n', [('18 000', 18000), ('18000,00', 18000), ('229 400 кг', 229400), ('3,7', 3.7),
                                 ('1,234,567', 1234567), ('50 614 руб.', 50614), ('около 5', None)])
def test_numbers(s, n):
    assert order.to_number(s) == n


def test_dates():
    assert order.to_date('29.11.2026') == date(2026, 11, 29)
    assert order.to_date('31.02.2026') is None
    assert order._date_in(date(2026, 11, 29), 'готов 29 ноября 2026 г.')
    assert not order._date_in(date(2026, 11, 29), '30.11.2026')


def test_bad_files():
    for name, data in (('a.exe', b'1'), ('a.pdf', b'broken'), ('a.docx', b'broken'), ('a.txt', b' ')):
        with pytest.raises(reader.ReadError):
            reader.read(name, data)


def test_scan_goes_to_ocr(yandex, monkeypatch):
    def handler(req):
        assert json.loads(req.content)['mimeType'] == 'JPEG'
        return httpx.Response(200, json={'result': {'textAnnotation': {'fullText': 'Заявка 7'}}})
    real = httpx.Client
    monkeypatch.setattr(reader.httpx, 'Client', lambda **k: real(transport=httpx.MockTransport(handler), **k))
    assert reader.read('x.jpg', b'123') == 'Заявка 7'


def test_ai_garbage():
    for text in ('', 'извините', '{"fields": 1}', '{"a": '):
        with pytest.raises(ai.AIError):
            ai.parse(text)


def test_word_table():
    d = docx.Document()
    t = d.add_table(rows=1, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = 'Ставка', '100'
    b = io.BytesIO()
    d.save(b)
    assert 'Ставка | 100' in reader.read('a.docx', b.getvalue())


def test_model_without_schema_and_with_reasoning(yandex, monkeypatch, docs):
    calls = []

    def post(url, json=None, headers=None, timeout=None):
        calls.append('response_format' in json)
        req = httpx.Request('POST', url)
        if calls[-1]:
            return httpx.Response(400, request=req)
        text = '<think>{не ответ}</think>```json\n' + ANSWER + '\n```'
        return httpx.Response(200, json={'choices': [{'message': {'content': text}}]}, request=req)
    monkeypatch.setattr(ai.httpx, 'post', post)
    assert ai.extract(docs)['fields']['rate']['value'] == '20000'
    assert calls == [True, False]


def test_own_server_gets_no_yandex_data(yandex, monkeypatch, docs):
    monkeypatch.setenv('AI_URL', 'http://10.0.0.5:8000/v1/')
    monkeypatch.setenv('AI_MODEL', 'qwen')
    assert ai.endpoint() == ('http://10.0.0.5:8000/v1/chat/completions', 'qwen', {})
    ai.extract(docs)
    assert yandex[0][0]['model'] == 'qwen' and yandex[0][1] == {}
