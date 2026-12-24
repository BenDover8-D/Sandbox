"""Приёмка установленной программы на Windows и Mac: запуск, скачивание модели, заполнение поручения, закрытие. Документы вымышленные."""
import glob
import http.client
import json
import os
import subprocess
import sys
import time
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAC = sys.platform == 'darwin'
if MAC:
    APP = os.path.expanduser('~/Applications/Поручение экспедитору.app')
    DATA = os.path.expanduser('~/Library/Application Support/Poruchenie')
    PROGRAM, AI = 'Resources/app/main.py', 'Resources/llama/llama-server'
else:
    APP = os.path.join(os.environ['LOCALAPPDATA'], 'Programs', 'Poruchenie')
    DATA = os.path.join(os.environ['LOCALAPPDATA'], 'Poruchenie')
    PROGRAM, AI = 'pythonw.exe', 'llama-server.exe'
RUN = os.path.join(DATA, 'zapushcheno.json')


def launch():
    if MAC:
        subprocess.run(['open', APP, '--args', '--no-browser'], check=True)
    else:
        subprocess.Popen([APP + r'\python\pythonw.exe', APP + r'\app\main.py', '--no-browser'], cwd=APP)


def running(name):
    if MAC:
        return len(subprocess.run(['pgrep', '-f', name], capture_output=True).stdout.split())
    out = subprocess.run(['tasklist', '/FI', f'IMAGENAME eq {name}', '/FO', 'CSV', '/NH'], capture_output=True).stdout
    return out.count(name.encode())


t = time.time()
if os.path.exists(RUN):  # осталось от аварийного закрытия
    old = open(RUN).read()
    launch()
    while open(RUN).read() == old:
        assert time.time() - t < 60, 'программа не запустилась после аварийного закрытия'
        time.sleep(0.2)
else:
    launch()
while not os.path.exists(RUN):
    assert time.time() - t < 60, 'программа не запустилась'
    time.sleep(0.2)
print(f'программа открылась за {time.time() - t:.1f} с')
url = urllib.parse.urlsplit(json.load(open(RUN))['url'])
cookie = f'k{url.port}={urllib.parse.parse_qs(url.query)["k"][0]}'


def call(method, path, body=None, name=None, cookie=cookie):
    c = http.client.HTTPConnection('127.0.0.1', url.port, timeout=300)
    data = body if isinstance(body, bytes) else json.dumps(body or {}).encode()
    c.request(method, path, data if method == 'POST' else None, {'Cookie': cookie, 'X-Poruchenie': '1', 'X-Name': urllib.parse.quote(name or '')})
    r = c.getresponse()
    return r.status, r.read()


state = lambda: json.loads(call('GET', '/api/state')[1])
assert call('GET', '/api/state', cookie='')[0] == 403
s = state()
print('диск, свободно ГБ:', s['free_gb'], '| модель:', s['model'])
if not s['model']:
    t = time.time()
    call('POST', '/api/download', {'id': os.environ.get('MODEL', '4b')})
    time.sleep(5)
    call('POST', '/api/download-stop')  # обрыв и продолжение
    while state()['download']['active']:
        time.sleep(0.5)
    print('остановлено на', state()['download']['done'], state()['download']['error'])
    call('POST', '/api/download', {'id': os.environ.get('MODEL', '4b')})
    while (s := state())['download']['active']:
        time.sleep(2)
    assert s['model'], s['download']
    print(f'модель скачана программой за {time.time() - t:.0f} с')
P = os.path.join(ROOT, 'primer', 'b')
want = json.load(open(os.path.join(P, 'otvet.json'), encoding='utf-8'))
for n in sorted(os.listdir(P)):
    if n != 'otvet.json':
        status, body = call('POST', '/api/file', open(os.path.join(P, n), 'rb').read(), n)
        assert status == 200, body.decode()
print('скан прочитан:', [d for d in state()['docs'] if d['scan']])
call('POST', '/api/company', {'company': want['company']})
call('POST', '/api/fill')
stages = set()
while (s := state())['job']:
    stages.add(s['job']['stage'])
    if s['job']['stage'] == 'ИИ заполняет поля' and 'memory' not in locals():
        memory = subprocess.run(['ps', '-axo', 'rss,nice,command'] if MAC else [
            'powershell', '-c', 'Get-Process llama-server | select WorkingSet64,PriorityClass,@{n="Threads";e={$_.Threads.Count}} | fl'],
            capture_output=True, text=True).stdout
        memory = [x[:60] for x in memory.split('\n') if 'llama-server' in x] if MAC else memory.split()
        print('llama-server:', memory)
    time.sleep(1)
assert s['result'], s['error']
r = s['result']
bad = {k: (want['fields'].get(k, ''), f['value'], f['status']) for k, f in r['fields'].items() if f['value'] != want['fields'].get(k, '')}
print(f'поручение за {r["seconds"]} с, этапы {stages}, отличий {len(bad)}: {json.dumps(bad, ensure_ascii=False)}')
print('замечания:', r['remarks'])
assert r['fields']['rate']['value'] == '71500', 'ставка не та'
status, x = call('POST', '/api/excel', {'values': {k: f['value'] for k, f in r['fields'].items()}, 'containers': r['containers'], 'remarks': r['remarks']})
assert status == 200 and x[:2] == b'PK'
open(os.path.join(ROOT, 'build', 'proba.xlsx'), 'wb').write(x)
for _ in range(3):  # повторные нажатия на значок не должны оставить вторую копию
    launch()
t = time.time()
while (n := running(PROGRAM)) != 1 or time.time() - t < 3:
    assert time.time() - t < 60, f'лишние копии: {n}'
    time.sleep(0.5)
print(f'три лишних нажатия на значок: через {time.time() - t:.0f} с осталась одна копия')
assert call('GET', '/api/state')[0] == 200
for p in glob.glob(os.path.join(DATA, '**', '*'), recursive=True):  # тексты документов на диск попадать не должны
    if os.path.isfile(p) and not p.endswith(('.gguf', '.lock')):
        raw = open(p, 'rb').read()
        assert 'Северный Картон'.encode() not in raw and 'Магистраль'.encode() not in raw, p
if '--quit' in sys.argv:
    call('POST', '/api/quit')
else:  # аварийное закрытие
    subprocess.run(['pkill', '-9', '-f', PROGRAM] if MAC else ['taskkill', '/F', '/IM', PROGRAM], capture_output=True)
t = time.time()
while running(AI) or running(PROGRAM):
    assert time.time() - t < 30, f'не закрылось: программа {running(PROGRAM)}, ИИ {running(AI)}'
    time.sleep(0.5)
print(f'после закрытия всё остановилось за {time.time() - t:.0f} с')
