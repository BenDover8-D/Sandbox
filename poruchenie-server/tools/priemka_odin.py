"""Приёмка одного файла для Windows: программа собирает установщик с переносом, её удаляют и ставят заново уже из него. Всё вымышленное."""
import http.client
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
B = os.path.join(ROOT, 'build')
LOCAL = os.environ['LOCALAPPDATA']
APP, RUN = os.path.join(LOCAL, 'Programs', 'Poruchenie'), os.path.join(LOCAL, 'Poruchenie', 'zapushcheno.json')
SETUP, ONE, OLD, NEW = os.path.join(B, 'Poruchenie-Setup.exe'), os.path.join(B, 'Один файл с переносом.exe'), os.path.join(B, 'прежний'), os.path.join(B, 'новый')


def wait(what, ready, seconds=90):
    t = time.time()
    while not (r := ready()):
        assert time.time() - t < seconds, what
        time.sleep(0.5)
    return r


def program():
    """Ждёт открытую программу и возвращает её функцию вызова."""
    wait('программа не открылась', lambda: os.path.exists(RUN) and os.path.getsize(RUN))
    time.sleep(1)
    url = urllib.parse.urlsplit(json.load(open(RUN))['url'])

    def call(path, body=None, name=''):
        c = http.client.HTTPConnection('127.0.0.1', url.port, timeout=300)
        data = body if isinstance(body, bytes) else json.dumps(body or {}).encode()
        c.request('POST' if path != '/api/state' else 'GET', path, data if path != '/api/state' else None,
                  {'Cookie': f'k{url.port}=' + urllib.parse.parse_qs(url.query)['k'][0], 'X-Poruchenie': '1', 'X-Name': urllib.parse.quote(name)})
        r = c.getresponse()
        out = r.read()
        assert r.status == 200, (path, r.status, out.decode(errors='replace'))
        return json.loads(out or b'{}')
    return call


def install(file, *more):
    t = time.time()
    code = subprocess.run([file, '/VERYSILENT', '/SUPPRESSMSGBOXES', r'/LOG=C:\setup-odin.log', *more]).returncode
    print(f'{os.path.basename(file)}: код {code}, {time.time() - t:.0f} с, {os.path.getsize(file)} байт')
    assert not code, open(r'C:\setup-odin.log', encoding='utf-8', errors='replace').read()[-3000:]


def leave(call):
    call('/api/quit')
    wait('программа не закрылась', lambda: not os.path.exists(RUN))
    time.sleep(3)
    subprocess.run([os.path.join(APP, 'unins000.exe'), '/VERYSILENT', '/SUPPRESSMSGBOXES'])
    wait('программа не удалилась', lambda: not os.path.exists(APP) and not os.path.exists(os.path.dirname(RUN)))  # сам удаляющий файл исчезает последним, до этого новая установка назвала бы свой по-другому
    time.sleep(3)


for d in (OLD, NEW):
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
install(SETUP, '/proba=1')
call = program()
assert call('/api/state')['gift'] is None, 'в обычном установщике нашёлся перенос'
LIST = os.path.join(OLD, 'Список договоров.xlsx')
shutil.copyfile(os.path.join(ROOT, 'primer', 'spisok', 'Список договоров.xlsx'), LIST)
os.makedirs(os.path.join(OLD, 'Договоры', 'ООО «Пример» № 1'))
paper = os.urandom(3_000_000)
open(os.path.join(OLD, 'Договоры', 'ООО «Пример» № 1', 'договор.pdf'), 'wb').write(paper)
call('/api/company', {'company': 'ООО «Вымышленная»'})
call('/api/list/path', {'path': LIST})
r = call('/api/move/save', {'path': ONE, 'setup': SETUP})
print('собрано:', r)
assert r['path'] == ONE and r['files'] == 1 and r['list']
assert open(ONE, 'rb').read(os.path.getsize(SETUP)) == open(SETUP, 'rb').read()
leave(call)

install(ONE, '/proba=1')
call = program()
gift = call('/api/state')['gift']
print('пришло с программой:', gift)
assert gift and gift['path'].lower() == ONE.lower() and gift['files'] == 1 and gift['list']
done = call('/api/move/load', {'path': gift['path'], 'folder': NEW})
print('поставлено:', done)
s = call('/api/state')
assert s['company'] == 'ООО «Вымышленная»' and s['gift'] is None and s['list']['path'].lower() == os.path.join(NEW, 'Список договоров.xlsx').lower(), s['list']
assert open(os.path.join(NEW, 'Список договоров.xlsx'), 'rb').read() == open(LIST, 'rb').read()
assert open(os.path.join(NEW, 'Договоры', 'ООО «Пример» № 1', 'договор.pdf'), 'rb').read() == paper
leave(call)
assert os.path.exists(os.path.join(NEW, 'Список договоров.xlsx')), 'договоры удалились вместе с программой'
print('один файл: собран, установлен, данные на месте')
