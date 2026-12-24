"""Проба в уже открытой программе на Mac: загружает вымышленные документы, ждёт ИИ, записывает строки в вымышленный список, печатает, что получилось,
и убирает следы пробы из программы. Если в программе есть что-то, кроме вымышленных документов, ничего не делает.
Запуск: "$HOME/Applications/Поручение экспедитору.app/Contents/Resources/python/bin/python3.12" proba_okno.py "папка «Вымышленные документы»" [--zakryt]
С ключом --zakryt только закрывает программу, например перед обновлением."""
import http.client
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse

folder = os.path.abspath(sys.argv[1])
data = os.environ.get('PORUCHENIE_DATA') or os.path.expanduser('~/Library/Application Support/Poruchenie')
OUR, OURS = 'ООО «Наша Логистика Тест»', {n for _, _, files in os.walk(folder) for n in files}
url = urllib.parse.urlsplit(json.load(open(os.path.join(data, 'zapushcheno.json')))['url'])
cookie = f'k{url.port}={urllib.parse.parse_qs(url.query)["k"][0]}'


def call(method, path, body=None, name=''):
    c = http.client.HTTPConnection('127.0.0.1', url.port, timeout=600)
    data = body if isinstance(body, bytes) else json.dumps(body or {}).encode()
    c.request(method, path, data if method == 'POST' else None, {'Cookie': cookie, 'X-Poruchenie': '1', 'X-Name': urllib.parse.quote(name)})
    r = c.getresponse()
    text = r.read()
    if r.status != 200:
        print('ОШИБКА', path, name, text.decode())
    return json.loads(text) if path == '/api/state' else r.status


net, stop = set(), threading.Event()


def watch():
    """Раз в полсекунды смотрит, с кем связаны программа, ИИ и распознавание сканов."""
    while not stop.is_set():
        ps = subprocess.run(['ps', '-axo', 'pid=,comm='], capture_output=True).stdout.decode(errors='replace')
        pids = re.findall(r'(\d+) .*\.app/Contents/Resources/(?:python|llama|tesseract)/', ps)
        out = subprocess.run(['lsof', '-nP', '-i', '-a', '-p', ','.join(pids) or '0'], capture_output=True).stdout.decode(errors='replace')
        net.update((x.split()[0], x.split()[7], x.split()[8].split('->')[-1].rpartition(':')[0]) for x in out.split('\n')[1:] if len(x.split()) > 8)
        stop.wait(0.5)


state = lambda: call('GET', '/api/state')
s = state()
print('версия', s['version'], '| модель', s['model'])
if not (all(d['name'] in OURS for d in s['docs']) and all(n in OURS for x in s['list']['items'] for n in x['files'])
        and (not s['list']['path'] or s['list']['path'].startswith(folder + os.sep)) and s['company'] in ('', OUR)):
    sys.exit('В программе уже данные пользователя, ничего не трогаю.')


def close():
    call('POST', '/api/quit')
    for _ in range(100):
        try:
            http.client.HTTPConnection('127.0.0.1', url.port, timeout=2).connect()
            time.sleep(0.3)
        except OSError:
            return print('программа закрыта')
    sys.exit('Программа не закрылась.')


if '--zakryt' in sys.argv:
    close()
    sys.exit()
call('POST', '/api/reset')
for x in s['list']['items']:
    call('POST', '/api/list/skip', {'id': x['id']})
threading.Thread(target=watch, daemon=True).start()
part = os.path.join(folder, 'Для поручения')
for n in sorted(os.listdir(part)):
    if not n.startswith('.'):
        call('POST', '/api/file', open(os.path.join(part, n), 'rb').read(), n)
call('POST', '/api/company', {'company': OUR})
call('POST', '/api/fill')
while (s := state())['job']:
    time.sleep(1)
r = s['result']
print('ошибка:', s['error'] or 'нет')
if r:
    print('поручение за', r['seconds'], 'с:', json.dumps({k: [f['value'], f['status']] for k, f in r['fields'].items()}, ensure_ascii=False))
    print('замечания:', r['remarks'])
part = os.path.join(folder, 'Для списка договоров')
names = [n for n in sorted(os.listdir(part)) if not n.startswith('.')]
table = next(n for n in names if n.endswith('.xlsx'))
if call('POST', '/api/list/path', {'path': os.path.join(part, table)}) != 200:
    sys.exit('Список не открылся. Если Mac спрашивает о доступе к папке, это решает пользователь.')
t = time.time()
for n in names:
    if n != table:
        call('POST', '/api/list/add', open(os.path.join(part, n), 'rb').read(), n)
while (s := state()['list'])['now']:
    time.sleep(1)
print(f'договоры прочитаны за {time.time() - t:.0f} с, ошибки: {s["failed"]}')
for x in s['items']:
    print(x['files'], 'строка', x['row'] or 'новая', json.dumps({k: [f['value'], f['status']] for k, f in x['found'].items()}, ensure_ascii=False))
for x in s['items']:  # записывает строки, как это сделал бы человек кнопкой
    l = state()['list']
    status = call('POST', '/api/list/write', {'id': x['id'], 'row': x['row'], 'values': {k: f['value'] for k, f in x['found'].items()},
                                              'seen': l['rows'].get(str(x['row'])), 'force': False})
    if status == 200:
        last = state()['list']['last']
        same = [open(os.path.join(last['folder'], n), 'rb').read() == open(os.path.join(part, n), 'rb').read() for n in x['files']]
        print('записано: строка', last['row'], '| папка', os.path.relpath(last['folder'], part), '|', len(same), 'файл(а), совпали с исходными:', all(same))
        os.remove(last['copy'])
print('строк в списке:', len(state()['list']['rows']))
stop.set()
print('сетевые адреса за всё время:', sorted(net))
print('интернет во время работы:', 'НЕТ' if net and all(a in ('127.0.0.1', '[::1]') for _, _, a in net) else 'ПРОВЕРИТЬ')
call('POST', '/api/reset')
close()
settings = os.path.join(data, 'nastroiki.json')
if folder in json.load(open(settings, encoding='utf-8'))['list']:
    os.remove(settings)
    print('настройки пробы убраны, программу можно открыть заново')
