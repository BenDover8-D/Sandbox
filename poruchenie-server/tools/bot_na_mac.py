"""Управляет ботом в уже открытой программе на Mac. Имена файлов, строки списка и людей не печатает, только числа и «да/нет».
Запуск: "$HOME/Applications/Поручение экспедитору.app/Contents/Resources/python/bin/python3.12" bot_na_mac.py zakryt | sostoyanie | vklyuchit
Для «vklyuchit» токен подаётся на вход, а не в командной строке, и нигде не печатается."""
import http.client
import json
import os
import sys
import time
import urllib.parse

data = os.environ.get('PORUCHENIE_DATA') or os.path.expanduser('~/Library/Application Support/Poruchenie')
try:
    url = urllib.parse.urlsplit(json.load(open(os.path.join(data, 'zapushcheno.json')))['url'])
    http.client.HTTPConnection('127.0.0.1', url.port, timeout=5).connect()
except (OSError, ValueError):
    sys.exit('Программа не открыта.')
cookie = f'k{url.port}={urllib.parse.parse_qs(url.query)["k"][0]}'


def call(method, path, body=None):
    c = http.client.HTTPConnection('127.0.0.1', url.port, timeout=120)
    c.request(method, path, json.dumps(body or {}) if method == 'POST' else None, {'Cookie': cookie, 'X-Poruchenie': '1'})
    r = c.getresponse()
    return r.status, json.loads(r.read())


def show():
    s, yes = call('GET', '/api/state')[1], lambda x: 'да' if x else 'нет'
    print(f'версия {s["version"]} | файл ИИ: {yes(s["model"])} | наша компания вписана: {yes(s["company"])} | список выбран: {yes(s["list"].get("titles"))} | '
          f'ИИ сейчас занят: {yes(s["job"] or s["list"].get("now"))} | документов в поручении: {len(s["docs"])} | строк ждут подтверждения: {len(s["list"].get("items", []))}')
    m, rows = s.get('memory') or {}, s['list'].get('rows') or {}
    print(f'в памяти поручений: {m.get("orders", 0)} | правок: {m.get("fixes", 0)} | строк в списке договоров: {len(rows)}')
    if b := s.get('bot'):
        print(f'бот включён: {yes(b["on"])} | имя: @{b["name"]} | замечание: {b["problem"] or "нет"} | доступ открыт людям: {len(b["people"])} | из них админ: {sum(x.get("role") == "admin" for x in b["people"])} | просят доступ: {len(b["asks"])}')
    return s


what = sys.argv[1]
show()
if what == 'zakryt':
    call('POST', '/api/quit')
    for _ in range(100):
        try:
            http.client.HTTPConnection('127.0.0.1', url.port, timeout=2).connect()
            time.sleep(0.3)
        except OSError:
            sys.exit(print('программа закрыта'))
    sys.exit('Программа не закрылась.')
if what == 'vklyuchit':
    status, answer = call('POST', '/api/bot/on', {'token': sys.stdin.read().strip()})
    print('бот принят' if status == 200 else f'ОШИБКА: {answer["error"]}')
    time.sleep(30)  # за это время бот дважды спросит Telegram о новых сообщениях
    show()
