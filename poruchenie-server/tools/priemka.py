"""Приёмка установленной программы на Windows и Mac: запуск, скачивание модели, поручение, список договоров, закрытие. Документы вымышленные."""
import ctypes
import glob
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import threading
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
TASK = '--planirovshchik' in sys.argv


def launch():
    if MAC:
        subprocess.run(['open', APP, '--args', '--no-browser'], check=True)
    else:
        subprocess.Popen([APP + r'\python\pythonw.exe', APP + r'\app\main.py', '--no-browser'], cwd=APP)


def planned():
    """Запуск планировщиком Windows без входа пользователя, как после перезагрузки сервера: сеанс 0, экрана нет, переменных сборочной машины тоже."""
    subprocess.run(['powershell', '-NoProfile', '-c', f"""$ErrorActionPreference = 'Stop'
$a = New-ScheduledTaskAction -Execute '{APP}\\python\\pythonw.exe' -Argument '"{APP}\\app\\main.py" --no-browser' -WorkingDirectory '{APP}'
$p = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType S4U
Register-ScheduledTask Poruchenie -Action $a -Principal $p -Settings (New-ScheduledTaskSettingsSet -ExecutionTimeLimit 0) -Force | Out-Null
Start-ScheduledTask Poruchenie"""], check=True)


def running(name):
    if MAC:
        return len(subprocess.run(['pgrep', '-f', name], capture_output=True).stdout.split())
    out = subprocess.run(['tasklist', '/FI', f'IMAGENAME eq {name}', '/FO', 'CSV', '/NH'], capture_output=True).stdout
    return out.count(name.encode())


t, start = time.time(), planned if TASK else launch
if os.path.exists(RUN):  # осталось от аварийного закрытия
    old = open(RUN).read()
    start()
    while open(RUN).read() == old:
        assert time.time() - t < 60, 'программа не запустилась после аварийного закрытия'
        time.sleep(0.2)
else:
    start()
while not os.path.exists(RUN):
    assert time.time() - t < 60, 'программа не запустилась'
    time.sleep(0.2)
print(f'программа открылась за {time.time() - t:.1f} с')
if TASK:
    session = subprocess.run(['powershell', '-NoProfile', '-c', '(Get-Process pythonw).SessionId'], capture_output=True, text=True).stdout.split()
    print('запустил планировщик, сеанс', session)
    assert session == ['0']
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

net, stop = set(), threading.Event()


def watch():
    """Раз в секунду смотрит, с кем связаны программа, ИИ и распознавание сканов: (свой адрес, чужой адрес)."""
    text = lambda *a: subprocess.run(a, capture_output=True).stdout.decode(errors='replace')
    while not stop.wait(1):
        if MAC:
            pids = re.findall(r'(\d+) .*\.app/Contents/Resources/(?:python|llama|tesseract)/', text('ps', '-axo', 'pid=,comm='))
            pairs = [x.split()[8].split('->') for x in text('lsof', '-nP', '-i', '-a', '-p', ','.join(pids) or '0').split('\n')[1:] if len(x.split()) > 8]
        else:
            tasks = '\n'.join(text('tasklist', '/FI', f'IMAGENAME eq {name}', '/FO', 'CSV', '/NH') for name in (PROGRAM, AI, 'tesseract.exe'))
            pids = set(re.findall(r'(?m)^"[^"]+","(\d+)"', tasks))  # второй столбец; дальше стоит номер сеанса, у планировщика он 0, а с номером 0 netstat показывает чужие закрытые соединения
            pairs = [x.split()[1:3] for x in text('netstat', '-ano').split('\n') if x.split() and x.split()[-1] in pids]
        net.update(tuple(a.rpartition(':')[0] for a in p) for p in pairs)


threading.Thread(target=watch, daemon=True).start()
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

# список договоров: договор читает ИИ, лист согласования добавляет статус, строка записывается в файл
P = os.path.join(ROOT, 'primer', 'spisok')
LIST = os.path.join(ROOT, 'build', 'Список договоров.xlsx')
shutil.copyfile(os.path.join(P, 'Список договоров.xlsx'), LIST)


def dialog():
    """Нажимает за человека в обычном окне выбора файла Windows."""
    u, stop = ctypes.windll.user32, time.time() + 30
    for f in (u.FindWindowW, u.FindWindowExW):
        f.restype = ctypes.c_void_p
    while not (window := u.FindWindowW(None, 'Выберите файл «Список договоров»')):
        assert time.time() < stop, 'окно выбора файла не открылось'
        time.sleep(0.2)
    time.sleep(2)
    h = window
    for kind in ('ComboBoxEx32', 'ComboBox', 'Edit'):
        h = u.FindWindowExW(ctypes.c_void_p(h), None, kind, None)
        assert h, kind
    u.SendMessageW(ctypes.c_void_p(h), 0xC, 0, ctypes.c_wchar_p(LIST))
    u.PostMessageW(ctypes.c_void_p(window), 0x111, 1, 0)


if TASK:  # окно открылось бы там, где его никто не видит
    status, body = call('POST', '/api/list/choose')
    print('окно выбора файла без экрана:', json.loads(body)['error'])
    assert status == 409
if MAC or TASK or os.environ.get('CONTAINER'):
    assert call('POST', '/api/list/path', {'path': LIST})[0] == 200
else:
    t = threading.Thread(target=dialog)
    t.start()
    status, body = call('POST', '/api/list/choose')
    t.join()
    assert status == 200, body.decode()
    print('файл выбран в окне Windows')
lst = lambda: state()['list']
assert lst()['path'] == LIST and len(lst()['rows']) == 5
t = time.time()
for n in ('1-dogovor.docx', '1-list-soglasovaniya.pdf', '3-list-ne-soglasovan.pdf'):
    status, body = call('POST', '/api/list/add', open(os.path.join(P, n), 'rb').read(), n)
    assert status == 200, body.decode()
while lst()['now']:
    time.sleep(1)
assert not lst()['failed'], lst()['failed']
want = json.load(open(os.path.join(P, 'otvet.json'), encoding='utf-8'))['contracts']['1-dogovor.docx']
new = next(x for x in lst()['items'] if '1-dogovor.docx' in x['files'])
bad = {k: (v, new['found'][k]['value'], new['found'][k]['status']) for k, v in want.items() if new['found'][k]['value'] != v}
print(f'договор прочитан за {time.time() - t:.0f} с, отличий {len(bad)}: {json.dumps(bad, ensure_ascii=False)}')
assert not {'number', 'date'} & set(bad) and new['found']['status']['value'] == 'согласован' and len(new['files']) == 2 and new['row'] == 0


def write(x):
    return call('POST', '/api/list/write', {'id': x['id'], 'row': x['row'], 'values': {k: f['value'] for k, f in x['found'].items()},
                                            'seen': lst()['rows'].get(str(x['row'])), 'force': False})


if not MAC:  # Excel держит открытый файл так же: другим можно только читать
    k = ctypes.windll.kernel32
    k.CreateFileW.restype = ctypes.c_void_p
    h = k.CreateFileW(LIST, 0xC0000000, 1, None, 3, 0x80, None)
    status, body = write(new)
    assert status == 409 and 'открыт' in body.decode(), body.decode()
    k.CloseHandle(ctypes.c_void_p(h))
    print('пока список открыт в другой программе:', json.loads(body)['error'])
for x in lst()['items']:
    status, body = write(x)
    assert status == 200, body.decode()
rows = lst()['rows']
assert rows['8']['number'] == want['number'] and rows['8']['status'] == 'согласован' and rows['6']['status'] == 'не согласован' and rows['6']['notes']
assert call('GET', '/api/list/file')[1] == open(LIST, 'rb').read()
print('в список записано:', json.dumps(rows['8'], ensure_ascii=False))

# поиск документов: папка с файлами разных видов, просьба своими словами, название компании латиницей
find, t = lambda: state()['find'], time.time()
assert call('POST', '/api/find/add', {'path': os.path.join(ROOT, 'primer', 'ekzamen')})[0] == 200
while (f := find())['now'] or not f['all'] or f['read'] + f['bad'] < f['all']:
    assert time.time() - t < 900, f
    time.sleep(1)
print(f'поиск прочитал файлов {f["read"]} за {time.time() - t:.0f} с')
for query, name in (('договор с Portline', 'Договор 117-ТЭО.pdf'), ('приложение, где едут в Улугбек', 'Приложение 15.docx')):
    t = time.time()
    assert call('POST', '/api/find', {'query': query})[0] == 200
    quick = [x['name'] for x in find()['job']['results']]
    while find()['job']['stage']:
        assert time.time() - t < 600
        time.sleep(1)
    j = find()['job']
    print(f'поиск «{query}»: сразу {quick[:2]}, с ИИ за {time.time() - t:.0f} с {[x["name"] for x in j["results"][:2]]}, {j["why"] or j["error"]}')
    assert name in quick[:3] and not j['error'] and name in [x['name'] for x in j['results'][:3]]
call('POST', '/api/find/remove', {'path': os.path.join(ROOT, 'primer', 'ekzamen')})
assert find()['all'] == 0
stop.set()
print('сетевые соединения за всё время (свой адрес, чужой адрес):', sorted(net))
local = {'127.0.0.1', '[::1]'}
assert net and all(p[0] in local and p[-1] in local | {'0.0.0.0', '[::]', '*'} for p in net), 'есть связь не с этим компьютером'

for _ in range(3):  # повторные нажатия на значок не должны оставить вторую копию
    launch()
t = time.time()
while (n := running(PROGRAM)) != 1 or time.time() - t < 3:
    assert time.time() - t < 60, f'лишние копии: {n}'
    time.sleep(0.5)
print(f'три лишних нажатия на значок: через {time.time() - t:.0f} с осталась одна копия')
assert call('GET', '/api/state')[0] == 200
def traces():
    """Файлы программы, в которых есть слова из документов."""
    out = []
    for p in glob.glob(os.path.join(DATA, '**', '*'), recursive=True):
        if os.path.isfile(p) and not p.endswith(('.gguf', '.lock')):
            raw = open(p, 'rb').read()
            if any(x.encode() in raw for x in ('Северный Картон', 'Магистраль', 'МТ-118')):
                out.append(os.path.basename(p))
    return out


assert traces() == ['pamyat.json'] and state()['memory']['orders'] == 1, traces()  # на диск попадают только поля выданного поручения
call('POST', '/api/memory/clear')
assert not traces(), traces()
print('на диске были только поля выданного поручения, кнопка очистки их убрала')
if '--quit' in sys.argv:
    call('POST', '/api/quit')
else:  # аварийное закрытие
    subprocess.run(['pkill', '-9', '-f', PROGRAM] if MAC else ['taskkill', '/F', '/IM', PROGRAM], capture_output=True)
t = time.time()
while running(AI) or running(PROGRAM):
    assert time.time() - t < 30, f'не закрылось: программа {running(PROGRAM)}, ИИ {running(AI)}'
    time.sleep(0.5)
print(f'после закрытия всё остановилось за {time.time() - t:.0f} с')
