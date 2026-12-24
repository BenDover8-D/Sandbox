"""Подключение к ИИ на сервере. Сервер ненастоящий, см. tools/lozhnyj_ii.py."""
import json
import os
import socket
import stat
import sys
import threading
import time

import pytest

from test_app import ROOT, load, server  # noqa: F401
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import llm  # noqa: E402
import remote  # noqa: E402
from lozhnyj_ii import Server  # noqa: E402

SPARE = {'id': '4b', 'title': 'Запасная', 'path': 'x'}


@pytest.fixture
def make(monkeypatch, tmp_path):
    monkeypatch.setenv('PORUCHENIE_DATA', str(tmp_path))
    monkeypatch.setattr(llm, 'find_model', lambda: SPARE)
    servers = []

    def start(*a, **k):
        servers.append(Server(*a, **k))
        return servers[-1]
    yield start
    for s in servers:
        s.close()


def ask(engine, fields=None, cancelled=lambda: False, stages=None):
    return engine.ask(engine.model(), 'правила', 'документ', fields or {'a': {'type': 'string'}}, lambda stage, share: stages.append(stage) if stages is not None else None, cancelled)


@pytest.mark.parametrize('text,first', [
    ('http://10.0.0.5:11434', 'http://10.0.0.5:11434'), (' 10.0.0.5:8000/ ', 'http://10.0.0.5:8000'), ('http://ai:8000/v1', 'http://ai:8000'), ('https://ai.company.kz/api/chat', 'https://ai.company.kz'),
    ('ai:3000/ollama/api/tags', 'http://ai:3000'), ('https://ai.company.kz/qwen/v1/chat/completions', 'https://ai.company.kz/qwen'), ('ai-server', 'http://ai-server:11434'), ('[::1]:8000', 'http://[::1]:8000')])
def test_address(text, first):
    assert remote.address(text)[0] == first and len(remote.address(text)) == (len(remote.PORTS) if text == 'ai-server' else 1)


@pytest.mark.parametrize('text', ['', 'ftp://x', 'http://', 'http://имя:пароль@ai:80', 'http://ai:99999', 'два слова'])
def test_wrong_address(text):
    with pytest.raises(llm.AIError, match='не похоже на адрес'):
        remote.address(text)


@pytest.mark.parametrize('kind,more,way', [
    ('ollama', {}, 0), ('ollama', {'dislikes': ('think',)}, 1), ('openai', {}, 0), ('openai', {'dislikes': ('reasoning_effort',)}, 1), ('openai', {'dislikes': ('reasoning_effort', 'chat_template_kwargs')}, 2),
    ('openai', {'dislikes': ('response_format',)}, 3), ('openai', {'prefix': '/api', 'key': 'sk-1'}, 0), ('openai', {'schema': False}, 0)])
def test_any_server(make, kind, more, way):
    """Серверы понимают разное. Программа сама находит способ, на который сервер отвечает как надо, и дальше пользуется им."""
    s = make(kind, **more, answers={'a': 'ответ', 'b': {'osnovanie': 'x', 'znachenie': '5'}})
    engine = llm.Engine(remote.Remote())
    assert engine.model() is SPARE
    engine.remote.check(s.url, s.key)
    assert not engine.remote.on and engine.remote.state()['trial']['model'] == 'qwen4:35b' and engine.remote.trial['way'] == way
    engine.remote.turn_on()
    asked = len(s.asked)
    assert ask(engine, {'a': {'type': 'string'}, 'b': {'type': 'object'}}) == {'a': 'ответ', 'b': {'osnovanie': 'x', 'znachenie': '5'}} and len(s.asked) == asked + 1 and engine.by.names == ['qwen4:35b']
    again = remote.Remote()  # после перезапуска подключение сохраняется, ключ виден только этому пользователю
    assert again.on and again.now == engine.remote.now and (os.name == 'nt' or stat.S_IMODE(os.stat(again.path).st_mode) == 0o600)
    assert 'sk-1' not in json.dumps(again.state())


def test_ollama_keeps_loaded_size(make):
    """Другой размер заставил бы Ollama загружать модель заново."""
    s = make('ollama')
    r = remote.Remote()
    r.check(s.url, '')
    assert s.asked[-1]['options']['num_ctx'] == 40960 and s.asked[-1]['think'] is False
    s.loaded = 65536
    r.check(s.url, '')
    assert s.asked[-1]['options']['num_ctx'] == 65536
    s.loaded = 4096
    r.check(s.url, '')
    assert s.asked[-1]['options']['num_ctx'] == 40960
    with pytest.raises(llm.AIError, match='слишком длинные'):
        r._ask(r.trial, 'x', '1' * 90000, {}, lambda *a: None, lambda: False, ())


@pytest.mark.parametrize('kind', ['ollama', 'openai'])
def test_thinking_model(make, kind):
    s = make(kind, thinks='Так, посмотрим на заявку. ' * 20, answers={'a': 'да'})
    engine = llm.Engine(remote.Remote())
    engine.remote.check(s.url, '')
    assert engine.remote.trial['thinks']
    engine.remote.turn_on()
    stages = []
    assert ask(engine, stages=stages) == {'a': 'да'} and 'ИИ на сервере рассуждает' in stages


def test_choice_of_model(make):
    s = make('ollama', models=['nomic-embed-text', 'llama3:8b', 'Qwen3:8b', 'Qwen-4:35b'])
    r = remote.Remote()
    r.check(s.url, '')
    assert r.trial['model'] == 'Qwen-4:35b' and r.state()['trial']['models'] == s.models
    r.check(s.url, '', 'llama3:8b')
    r.turn_on()
    r.check(s.url, '')
    assert r.trial['model'] == 'llama3:8b'  # уже выбранная человеком


def test_errors(make):
    s, r = make('openai', key='sk-1'), remote.Remote()
    for key, text in (('', 'просит ключ'), ('sk-2', 'не принял этот ключ')):
        with pytest.raises(llm.AIError, match=text):
            r.check(s.url, key)
    r.check(s.url, 'sk-1')
    r.turn_on()
    r.check(s.url, '')  # сохранённый ключ второй раз вписывать не нужно
    with socket.socket() as free:
        free.bind(('127.0.0.1', 0))
        port = free.getsockname()[1]
    with pytest.raises(llm.AIError, match='ничего не запущено'):
        r.check(f'127.0.0.1:{port}', '')
    with pytest.raises(llm.AIError, match='это не ИИ'):
        r.check(make('openai', prefix='/другое', models=[]).url, '')
    s.context = 10
    with pytest.raises(llm.AIError, match='слишком длинные'):
        r.ask(r.card(), 'x' * 100, 'y', {}, lambda *a: None, lambda: False)
    s.context, s.fail = 40960, 500
    with pytest.raises(llm.Down) as e:
        r.ask(r.card(), 'x', 'y', {}, lambda *a: None, lambda: False)
    assert 'кусок документа' not in str(e.value)
    r.turn_off(forget=True)
    assert json.load(open(r.path)) == {} and not remote.Remote().on


def test_reserve(make, monkeypatch):
    """Сервер пропал: документ читает модель на этом компьютере, и человек об этом узнаёт."""
    s = make('ollama', answers={'a': 'сервер'})
    engine = llm.Engine(remote.Remote())
    monkeypatch.setattr(engine, '_ask', lambda model, *a: {'a': model['title']})
    engine.remote.check(s.url, '')
    engine.remote.turn_on()
    assert ask(engine) == {'a': 'сервер'} and not engine.remote.problem
    s.fail = 503
    assert ask(engine) == {'a': 'Запасная'} and 'вернул ошибку 503' in engine.remote.problem and engine.by.names == ['qwen4:35b', 'Запасная']
    s.fail = 0
    assert ask(engine) == {'a': 'сервер'} and not engine.remote.problem
    s.close()
    assert ask(engine) == {'a': 'Запасная'} and 'недоступен' in engine.remote.problem
    monkeypatch.setattr(llm, 'find_model', lambda: None)
    with pytest.raises(llm.AIError, match='недоступен'):
        ask(engine)


def test_stop_while_server_is_silent(make):
    s = make('openai', answers={'a': 'да'})
    engine, stop = llm.Engine(remote.Remote()), []
    engine.remote.check(s.url, '')
    engine.remote.turn_on()
    s.wait = 30
    threading.Timer(0.3, lambda: stop.append(1)).start()
    t = time.time()
    with pytest.raises(llm.AIError, match='Остановлено'):
        ask(engine, cancelled=lambda: bool(stop))
    assert time.time() - t < 5


def test_outside(monkeypatch):
    for ip, far in (('10.1.2.3', False), ('100.70.1.1', False), ('127.0.0.1', False), ('192.168.0.9', False), ('8.8.8.8', True)):
        monkeypatch.setattr(remote.socket, 'getaddrinfo', lambda *a: [(2, 1, 6, '', (ip, 0))])
        assert remote.outside('http://ai:80') is far


def test_order_through_server(server, make, monkeypatch):  # noqa: F811
    app, call = server
    want, files, _ = load('b')
    s = make('openai', answers=want['fields'])
    post = lambda path, body=None, **h: call('POST', path, body or {}, h)
    status, body = post('/api/ai/check', {'url': 'http://127.0.0.1:1'})
    assert status == 409 and 'айтишник' in json.loads(body)['error']
    assert post('/api/ai/on')[0] == 409 and post('/api/ai/check', {'url': s.url})[0] == 200 and post('/api/ai/on')[0] == 200
    state = lambda: json.loads(call('GET', '/api/state')[1])
    assert state()['model'] == 'qwen4:35b' and state()['ai']['on'] and state()['spare'] == 'Запасная'
    name, data = next(iter(files.items()))
    call('POST', '/api/file', data, {'X-Name': '1.docx'})
    post('/api/fill')
    while not (x := state())['result'] and not x['error']:
        time.sleep(0.05)
    assert x['result']['ai'] == 'qwen4:35b' and not x['result']['reserve'] and x['result']['fields']['forwarder_inn']['value'] == ''  # ИНН в этом документе нет
    assert post('/api/ai/off')[0] == 200 and state()['model'] == 'Запасная'
