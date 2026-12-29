"""Ложный Telegram для проверок: отвечает боту на этом же компьютере, настоящая сеть и токен не нужны."""
import http.server
import json
import os
import re
import threading
import time

TOKEN = '100200300:' + 'A' * 35


class Telegram:
    def __init__(self):
        self.updates, self.sent, self.files, self.alerts = [], [], {}, []  # sent: [{id, chat, text, buttons, file, data}] как их видит человек
        self.token, self.webhook, self.fail, self.count, self.calls, self.lock = TOKEN, '', None, 0, [], threading.Condition()
        self.lost, self.refuse, fake = {}, {}, self  # lost: {метод: сколько раз оборвать связь}, refuse: {метод: (код, текст) отказа}

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *a):
                pass

            def answer(self, body, status=200):
                self.send_response(status)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self.answer(fake.files[self.path.rpartition('/')[2]])

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get('Content-Length') or 0))
                _, bot, method = self.path.split('/')
                if fake.lost.get(method):
                    fake.lost[method] -= 1
                    self.close_connection = True
                    return
                if fake.fail or method in fake.refuse or bot != 'bot' + fake.token:
                    code, text = fake.fail or fake.refuse.get(method) or (401, 'Unauthorized')
                    return self.answer(json.dumps({'ok': False, 'error_code': code, 'description': text}).encode(), code)
                kind = self.headers['Content-Type']
                params, files = (json.loads(body or b'{}'), {}) if 'json' in kind else form(body, kind.partition('boundary=')[2])
                with fake.lock:
                    fake.calls.append(method)
                if method == 'editMessageText' and any(x['id'] == params['message_id'] and x['fixed'] for x in fake.sent):  # так отвечает настоящий: сообщение с кнопками внизу экрана не исправить
                    return self.answer(json.dumps({'ok': False, 'error_code': 400, 'description': "Bad Request: message can't be edited"}).encode(), 400)
                self.answer(json.dumps({'ok': True, 'result': getattr(fake, method)(params, files)}, ensure_ascii=False).encode())
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.daemon_threads = True
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def number(self):
        self.count += 1
        return self.count

    # так отвечает Telegram
    def getMe(self, p, f):
        return {'id': 1, 'is_bot': True, 'username': 'proba_bot'}

    def getWebhookInfo(self, p, f):
        return {'url': self.webhook}

    def getUpdates(self, p, f):
        stop = time.time() + min(p.get('timeout', 0), 1)
        with self.lock:
            self.updates = [u for u in self.updates if u['update_id'] >= (p.get('offset') or 0)]
            while not self.updates and time.time() < stop:
                self.lock.wait(0.1)
            return list(self.updates)

    def sendMessage(self, p, f, file=None):
        assert len(p.get('text', '')) <= 4096 and (p.get('parse_mode') != 'HTML' or p['text'].count('<b>') == p['text'].count('</b>'))
        keys = p.get('reply_markup') or {}
        m = {'id': self.number(), 'chat': int(p['chat_id']), 'text': re.sub('</?b>', '', p.get('text') or p.get('caption') or ''),
             'buttons': {b['text']: b['callback_data'] for row in keys.get('inline_keyboard', []) for b in row}, 'fixed': 'keyboard' in keys, 'file': file and file[0], 'data': file and file[1]}
        with self.lock:
            self.sent.append(m)
            self.lock.notify_all()
        return {'message_id': m['id']}

    def sendDocument(self, p, f):
        stem, ext = os.path.splitext(f['document'][0])
        return {**self.sendMessage(p, {}, f['document']), 'document': {'file_name': stem[:64] + ext}}  # длинные имена он может сократить

    def editMessageText(self, p, f):
        with self.lock:
            m = next(x for x in self.sent if x['id'] == p['message_id'])
            m.update(text=re.sub('</?b>', '', p['text']), buttons={b['text']: b['callback_data'] for row in (p.get('reply_markup') or {}).get('inline_keyboard', []) for b in row})
            self.lock.notify_all()
        return {'message_id': m['id']}

    def answerCallbackQuery(self, p, f):
        self.alerts.append(p.get('text', ''))
        return True

    def getFile(self, p, f):
        return {'file_path': 'documents/' + p['file_id']}

    # так действует человек
    def write(self, who, text=None, file=None, reply=None, chat='private', group=None, press=None):
        with self.lock:
            n, user = self.number(), {'id': who, 'is_bot': False, 'first_name': f'Сотрудник {who}'}
            m = {'message_id': n, 'from': user, 'chat': {'id': who, 'type': chat}}
            if press:
                u = {'callback_query': {'id': str(n), 'from': user, 'data': press[1], 'message': {'message_id': press[0]['id'], 'chat': m['chat'], 'from': {'id': 1, 'is_bot': True}}}}
            else:
                if text:
                    m['text'] = text
                if file:
                    self.files[f'f{n}'] = file[1]
                    m['document'] = {'file_id': f'f{n}', 'file_name': file[0], 'file_size': len(file[1])}
                if reply:
                    m['reply_to_message'] = {'message_id': reply, 'from': {'id': 1, 'is_bot': True}}
                if group:
                    m['media_group_id'] = group
                u = {'message': m}
            self.updates.append({'update_id': n, **u})
            self.lock.notify_all()

    def press(self, who, message, button):
        self.write(who, press=(message, message['buttons'][button]))

    def wait(self, who, test, seconds=20):
        """Ждёт сообщение, которое подходит: test это часть текста или функция."""
        ok = test if callable(test) else lambda m: test in m['text']
        with self.lock:
            assert self.lock.wait_for(lambda: any(m['chat'] == who and ok(m) for m in self.sent), seconds), [m['text'][-300:] for m in self.sent][-4:]
            return [m for m in self.sent if m['chat'] == who and ok(m)][-1]


def form(body, mark):
    params, files = {}, {}
    for part in body.split(b'--' + mark.encode())[1:-1]:
        head, _, data = part.partition(b'\r\n\r\n')
        name, file = re.search(r'name="(.+?)"', head.decode())[1], re.search(r'filename="(.*?)"', head.decode())
        if file:
            files[name] = file[1], data[:-2]
        else:
            params[name] = data[:-2].decode()
            if name == 'reply_markup':
                params[name] = json.loads(params[name])
    return params, files
