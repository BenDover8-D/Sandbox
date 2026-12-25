"""Перенос на другой компьютер, проверка ИИ на вымышленных поручениях и проверка компьютера."""
import json
import os
import shutil
import time
import zipfile

import pytest

from test_app import ROOT, load, server  # noqa: F401
import komputer
import main
import perenos
import proverka
import spisok

LIST = os.path.join(ROOT, 'primer', 'spisok', 'Список договоров.xlsx')


def program(monkeypatch, folder):
    folder.mkdir()
    monkeypatch.setenv('PORUCHENIE_DATA', str(folder))
    return main.App()


@pytest.fixture
def old(monkeypatch, tmp_path):
    """Программа на прежнем компьютере: есть список, договоры, память, люди и секреты."""
    app = program(monkeypatch, tmp_path / 'old')
    home = tmp_path / 'Документы'
    (home / 'Договоры' / 'АО Пример, 15-А').mkdir(parents=True)
    shutil.copy(LIST, home / 'Список договоров.xlsx')
    (home / 'Договоры' / 'АО Пример, 15-А' / 'договор.docx').write_bytes(b'dogovor')
    (home / 'Договоры' / '.DS_Store').write_bytes(b'x')
    app.contracts.set_path(str(home / 'Список договоров.xlsx'))
    app.company = 'ООО «Наша»'
    app.remember('Примеров Пример Примерович', '2')
    app.memory.add('a1', {'number': '41', 'date': '20.11.2026', 'forwarder_inn': '9900002021', 'gng': '47032100'}, {'gng': '47032900'})
    app.bot.token, app.bot.name = '123456:' + 'S' * 35, 'secret_bot'
    app.bot.people = {111: 'Анна'}
    app.engine.remote.now = {'url': 'http://ai:1', 'key': 'sk-secret', 'model': 'm', 'on': True}
    app.kontur.saved = 'kontur-secret'
    return app


def test_everything_moves(old, monkeypatch, tmp_path):
    r = perenos.save(old, str(tmp_path / 'флешка.zip'), '0.8')
    assert (r['orders'], r['people'], r['files'], r['list']) == (1, 1, 1, True) and r['rows'] and not os.path.exists(r['path'] + '.part')
    with zipfile.ZipFile(r['path']) as z:
        assert sorted(z.namelist()) == ['perenos.json', 'Договоры/АО Пример, 15-А/договор.docx', 'Список договоров.xlsx']
        text = z.read('perenos.json').decode()
        assert not any(x in text for x in ('S' * 20, 'secret'))  # ни токена, ни ключей
    app, to = program(monkeypatch, tmp_path / 'new'), tmp_path / 'сервер'
    to.mkdir()
    app.memory.add('b1', {'number': '7', 'date': '01.12.2026', 'forwarder_inn': '9900004044'})
    done = perenos.load(app, r['path'], str(to))
    assert (done['orders'], done['people'], done['files'], done['kept']) == (1, 1, 1, False) and done['list'] == str(to / 'Список договоров.xlsx')
    assert (to / 'Договоры' / 'АО Пример, 15-А' / 'договор.docx').read_bytes() == b'dogovor' and spisok.load(done['list']) == spisok.load(LIST)
    again = main.App()  # всё это остаётся и после перезапуска
    assert (again.company, again.signer, again.transport) == ('ООО «Наша»', 'Примеров Пример Примерович', '2') and again.bot.people == {111: 'Анна'} and not again.bot.token
    assert again.contracts.path == done['list'] and again.contracts.folder == str(to / 'Договоры') and [p['number'] for p in again.memory.past()] == ['41', '7'] and again.memory.fixes[0]['now'] == '47032100'
    done = perenos.load(app, r['path'])  # второй раз ничего не повторяется и не затирается
    assert (done['orders'], done['people'], done['kept'], done['list']) == (0, 0, True, '')


def test_nothing_is_overwritten(old, monkeypatch, tmp_path):
    file = perenos.save(old, str(tmp_path), '0.8')['path']
    assert os.path.basename(file) == perenos.name()
    app = program(monkeypatch, tmp_path / 'new')
    with pytest.raises(spisok.ListError, match='уже есть'):
        perenos.load(app, file, os.path.dirname(old.contracts.path))
    with pytest.raises(spisok.ListError, match='Такой папки нет'):
        perenos.load(app, file, str(tmp_path / 'нет'))
    assert not app.contracts.path and not app.company


@pytest.mark.parametrize('names', [None, ['x.txt'], ['perenos.json', '../../x'], ['perenos.json', 'Договоры/../../x'], ['perenos.json', 'Договоры/C:\\x'], ['perenos.json', 'app/main.py'], ['perenos.json', '/etc/x']])
def test_foreign_archive(names, monkeypatch, tmp_path):
    app, file, to = program(monkeypatch, tmp_path / 'new'), tmp_path / 'x.zip', tmp_path / 'to'
    to.mkdir()
    if names is None:
        file.write_bytes(b'text')
    else:
        with zipfile.ZipFile(file, 'w') as z:
            for n in names:
                z.writestr(n, '{}')
    with pytest.raises(spisok.ListError, match='не файл переноса|повреждён'):
        perenos.load(app, str(file), str(to))
    assert not os.listdir(to) and not (tmp_path / 'x').exists()


def test_move_through_the_page(server, old, tmp_path, monkeypatch):  # noqa: F811
    app, call = server
    (tmp_path / 'к').mkdir()
    file = perenos.save(old, str(tmp_path / 'п.zip'), '0.8')['path']
    status, r = call('POST', '/api/move/load', {'path': file, 'folder': str(tmp_path / 'к')})
    assert status == 200 and json.loads(r)['files'] == 1 and app.contracts.table
    status, r = call('POST', '/api/move/save', {'path': str(tmp_path / 'ещё')})
    assert status == 200 and json.loads(r)['path'].endswith('ещё.zip')
    monkeypatch.setattr(main, 'choose', lambda *a, **k: '')  # человек закрыл окно выбора
    assert call('POST', '/api/move/load')[1] == call('POST', '/api/move/save')[1] == b'{}'


def test_exam(server, monkeypatch):  # noqa: F811
    app, call = server
    sets = app.exam.sets
    assert len(sets) >= 3 and all(s['docs'] and len(s['fields']) == 33 for s in sets) and [k['id'] for k in app.exam.known] == ['4b', '35b', 'Qwen4']
    assert app.exam.blank < 75 and all(k['percent'] >= 97 for k in app.exam.known)  # иначе проверка не отличит хороший ИИ от плохого
    monkeypatch.setattr(app.engine, 'model', lambda: {'title': 'Проба'})
    good = {k: (v.get('est') or [''])[0] for k, v in sets[0]['fields'].items()}
    monkeypatch.setattr(app.engine, 'extract', lambda *a: good if len(a) < 6 else {})
    state = lambda: json.loads(call('GET', '/api/state')[1])['exam']
    call('POST', '/api/exam')
    while (s := state())['now']:
        time.sleep(0.05)
    assert not s['error'] and s['result']['title'] == 'Проба' and 0 < s['result']['right'] < s['result']['of'] and s['result']['wrong'] and s['result']['fit'] is False
    app.exam.known[0]['percent'] = s['result']['percent'] + 3
    call('POST', '/api/exam')
    while (s := state())['now']:
        time.sleep(0.05)
    assert s['result']['fit'] is True and s['result']['blank'] == app.exam.blank
    app.exam.sets = sets[:1]
    fields = {k: {'value': v, 'status': 'ok'} for k, v in good.items()}
    marks = {m[0]: m[2] for m in proverka.mark(sets[0], fields)}
    assert marks['rate'] == 'верно' and all(v in ('верно', 'пусто') for v in marks.values())


def test_computer(monkeypatch):
    monkeypatch.setattr(komputer, 'site', lambda host: '' if 'telegram' in host else 'нет ответа')
    rows = komputer.look()
    assert [r['ok'] for r in rows[:4]] == [True, False, False, False] and 'порт 443' in rows[1]['text'] and rows[4]['name'] == 'Место на диске' and 'ядер' in rows[5]['text']
    monkeypatch.undo()
    assert komputer.site('127.0.0.1:1') == 'соединение закрыто сетью'


# Один файл: установщик, к которому дописан перенос

@pytest.fixture
def setup(tmp_path):
    file = tmp_path / 'Poruchenie-Setup.exe'
    file.write_bytes(b'MZ' + os.urandom(300_000) + b'PK\x03\x04' + os.urandom(5000))  # установщик сжат, случайная подпись ZIP внутри возможна
    return file


def test_one_file_is_both_a_program_and_a_parcel(old, setup, monkeypatch, tmp_path):
    r = perenos.save(old, str(tmp_path), '0.9.1', str(setup))
    assert os.path.basename(r['path']) == perenos.name(True) and r['files'] == 1 and not os.path.exists(r['path'] + '.part')
    with open(r['path'], 'rb') as f:
        assert f.read(setup.stat().st_size) == setup.read_bytes()  # сам установщик не изменился
    to = tmp_path / 'сервер'
    to.mkdir()
    monkeypatch.setattr('sys.argv', ['main.py', '--perenos', r['path']])
    app = program(monkeypatch, tmp_path / 'new')
    assert app.state()['gift'] == {'path': r['path'], 'made': app.gift['made'], 'orders': 1, 'people': 1, 'files': 1, 'list': True}
    monkeypatch.setattr('sys.argv', ['main.py'])
    app = main.App()  # закрыли, не поставив: предложит снова
    assert app.gift
    done = perenos.load(app, app.gift['path'], str(to))
    app.unpacked()
    assert (done['orders'], done['people'], done['files']) == (1, 1, 1) and app.company == 'ООО «Наша»' and not app.state()['gift'] and not main.App().gift


def test_plain_installer_brings_nothing(setup, monkeypatch, tmp_path):
    monkeypatch.setattr('sys.argv', ['main.py', '--perenos', str(setup)])
    app = program(monkeypatch, tmp_path / 'new')
    assert app.gift is None and not os.path.exists(app.gift_path)


def test_only_a_clean_installer_is_taken(old, setup, tmp_path):
    ready = perenos.save(old, str(tmp_path / 'раз.exe'), '0.9.1', str(setup))['path']
    (tmp_path / 'x.exe').write_bytes(b'hello')
    for wrong in (ready, str(tmp_path / 'x.exe'), str(tmp_path / 'нет.exe')):
        with pytest.raises(spisok.ListError, match='не установщик'):
            perenos.save(old, str(tmp_path / 'два.exe'), '0.9.1', wrong)


def test_installer_is_checked_when_downloaded(monkeypatch, tmp_path):
    import hashlib
    import io
    data = b'MZ' + os.urandom(5000)
    asset = {'name': 'Poruchenie-Setup.exe', 'size': len(data), 'digest': 'sha256:' + hashlib.sha256(data).hexdigest(), 'browser_download_url': 'https://github.com/BenDover8-D/Sandbox/releases/download/x/Poruchenie-Setup.exe'}

    class Answer(io.BytesIO):
        status = 200
    monkeypatch.setenv('PORUCHENIE_DATA', str(tmp_path))
    asked = []

    def fake(req, **k):
        asked.append(req.full_url)
        return Answer(json.dumps({'assets': [asset]}).encode() if 'api.github' in req.full_url else data)
    monkeypatch.setattr('urllib.request.urlopen', fake)
    assert open(perenos.installer('0.9.1'), 'rb').read() == data and asked[0].endswith('/poruchenie-0.9.1')
    os.remove(tmp_path / 'Poruchenie-Setup-0.9.1.exe')
    asset['digest'] = 'sha256:' + '0' * 64
    with pytest.raises(spisok.ListError, match='не скачался'):
        perenos.installer('0.9.1')
    asset['browser_download_url'] = 'https://example.com/x.exe'
    with pytest.raises(spisok.ListError, match='не скачался'):
        perenos.installer('0.9.1')
