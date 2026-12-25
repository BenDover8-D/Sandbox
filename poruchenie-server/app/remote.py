"""ИИ на сервере компании: программа подключается по адресу к модели, которая там уже работает. Подходит Ollama и любой сервер с API в формате OpenAI: vLLM, SGLang, llama.cpp, LM Studio, Open WebUI.
Текст документов тогда уходит на этот сервер, поэтому подключает его только человек. Ключ лежит в файле, который открыт только ему, и в ошибки не попадает."""
import contextlib
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import threading
import time
import urllib.parse

import certifi

import llm
from llm import ANSWER, CONTEXT, AIError, Down

PORTS = (11434, 8000, 8080, 30000, 1234, 3000, 80)  # Ollama, vLLM, llama.cpp, SGLang, LM Studio, Open WebUI
THINKING = 16000  # токенов на ответ, если модель сначала рассуждает
# Просьбы отвечать по схеме и без рассуждений серверы понимают по-разному. При проверке связи берётся первый способ, на который сервер ответил как надо.
WAYS = {'openai': (('schema', 'template', 'effort'), ('schema', 'template'), ('schema',), ('template',), ()), 'ollama': (('schema', 'think'), ('schema',), ())}
SAMPLE = ('Заявка № 7. Груз: целлюлоза. Количество контейнеров: 3. Станция назначения: Достык.', {'gruz': {'type': 'string'}, 'konteynerov': {'type': 'string'}})


def address(text):
    """Адрес сервера, как его пишут люди: «10.0.0.5», «http://ai:8000/v1», ссылка на API целиком. Возвращает адреса, которые нужно попробовать."""
    try:
        u = urllib.parse.urlsplit(text.strip() if '://' in text else 'http://' + text.strip())
        host, port = u.hostname, u.port
        if u.scheme not in ('http', 'https') or not re.fullmatch(r'[\w.:-]+', host or '') or '@' in u.netloc:
            raise ValueError
    except ValueError:
        raise AIError('Это не похоже на адрес сервера. Он выглядит так: http://10.0.0.5:11434. Его знает айтишник.') from None
    host, path = f'[{host}]' if ':' in host else host, re.sub(r'/(ollama|v1|api)(/.*)?$', '', u.path.rstrip('/'))
    if port or path or u.scheme == 'https':
        return [f'{u.scheme}://{host}{f":{port}" if port else ""}{path}']
    return [f'http://{host}:{p}' for p in PORTS]


def outside(url):
    """Адрес не из внутренней сети: документы ушли бы в интернет."""
    try:
        ips = {ipaddress.ip_address(x[4][0].split('%')[0]) for x in socket.getaddrinfo(urllib.parse.urlsplit(url).hostname, None)}
    except (OSError, ValueError):
        return False
    return any(not (ip.is_private or ip.is_loopback or ip.is_link_local or ip in ipaddress.ip_network('100.64.0.0/10')) for ip in ips if ip.version == 4) or any(
        ip.version == 6 and ip.is_global for ip in ips)


def reason(e):
    if isinstance(e, ssl.SSLError):
        return 'сертификат сервера не прошёл проверку'
    if isinstance(e, socket.gaierror):
        return 'такого адреса в сети нет'
    if isinstance(e, TimeoutError):
        return 'сервер не отвечает'
    return 'на этом адресе ничего не запущено' if isinstance(e, ConnectionRefusedError) else 'связь оборвалась'


def tokens(text):
    """Примерная длина текста для ИИ, с запасом: цифра и иероглиф это отдельные токены."""
    alone = sum(c.isdigit() or c > '\u2e80' for c in text)
    return alone + int((len(text) - alone) / 2.3)


class Lost(Down):
    """С сервером нет связи."""


def title(model):
    """Как показать модель человеку: llama.cpp вместо названия отдаёт путь к файлу."""
    return re.sub(r'(-\d{5}-of-\d{5})?\.gguf$', '', re.split(r'[\\/]', model)[-1]) if model.endswith('.gguf') else model


class Remote:
    def __init__(self):
        self.path = os.path.join(llm.data_dir(), 'ii.json')
        try:
            with open(self.path, encoding='utf-8') as f:
                self.now = json.load(f)
        except (OSError, ValueError):
            self.now = {}
        self.trial, self.problem = None, ''  # trial: проверенное, но ещё не включённое подключение

    @property
    def on(self):
        return bool(self.now.get('on'))

    def save(self):
        with open(os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w', encoding='utf-8') as f:
            json.dump(self.now, f, ensure_ascii=False)

    def card(self):
        """То же, что llm.find_model для модели на этом компьютере."""
        return {'id': 'server', 'title': title(self.now['model']), 'remote': self.now}

    def state(self):
        show = lambda t: t and {'title': title(t.get('model') or ''), 'titles': [title(m) for m in t.get('models') or []], **{k: t.get(k) for k in ('url', 'model', 'models', 'kind', 'seconds', 'outside')}, 'key': bool(t.get('key'))}
        return {'on': self.on, 'now': show(self.now if self.now.get('url') else None), 'trial': show(self.trial), 'problem': self.problem}

    # Подключение

    def check(self, url, key, model=''):
        """Проверка связи: находит сервер и его модели и задаёт пробный вопрос по вымышленной заявке."""
        self.trial = None
        if not key.strip() and url.strip() and self.now.get('url') and self.now['url'] in address(url):
            key = self.now.get('key', '')
        urls, found, wrong = address(url), {}, {}

        def look(u):
            try:
                found[u] = self._look({'url': u, 'key': key.strip()})
            except (AIError, OSError, http.client.HTTPException) as e:
                wrong[u] = e
        crowd = [threading.Thread(target=look, args=(u,), daemon=True) for u in urls]
        for t in crowd:
            t.start()
        for t in crowd:
            t.join()
        t = next((found[u] for u in urls if u in found), None)
        if not t:
            e = next((wrong[u] for u in urls if isinstance(wrong[u], AIError)), wrong[urls[0]])
            where = urls[0] if len(urls) == 1 else urllib.parse.urlsplit(urls[0]).hostname
            raise e if isinstance(e, AIError) else AIError(f'С этого компьютера не получилось связаться с {where}: {reason(e)}. Покажите это сообщение айтишнику.')
        likes = lambda m: (m == self.now.get('model'), 'qwen4' in m.lower().replace('-', '').replace('_', ''), 'qwen' in m.lower(), not re.search('embed|bge|rerank|whisper|ocr|vl', m.lower()))
        t['model'] = model if model in t['models'] else max(t['models'], key=likes)
        started, wrong = time.time(), None
        for way in range(len(WAYS[t['kind']])):
            t['way'], t['thinks'] = way, False
            try:
                a = self._ask(t, 'Заполни поля по документу. Ответ: только JSON, где ключи это коды полей, а значения строки.\nПоля:\n- gruz: наименование груза\n- konteynerov: сколько контейнеров',
                              f'<документ имя="проба">\n{SAMPLE[0]}\n</документ>', SAMPLE[1], lambda *a: None, lambda: False, (), 300)
            except Lost:
                raise
            except AIError as e:
                wrong = wrong or e
                continue
            if 'целлюлоз' in a['gruz'].lower() and '3' in a['konteynerov']:
                break
            wrong = AIError(f'Модель {title(t["model"])} отвечает, но не справилась с пробной заявкой. Попробуйте другую модель.')
        else:
            raise wrong
        t.update(seconds=round(time.time() - started, 1), outside=outside(t['url']))
        self.trial = t

    def _look(self, t):
        """Что за сервер и какие на нём модели."""
        closed = False
        for kind, prefix, path, key, name in (('ollama', '', '/api/tags', 'models', 'name'), ('openai', '/v1', '/models', 'data', 'id'), ('openai', '/api', '/models', 'data', 'id')):
            c, r = self._http(t, 'GET', prefix + path, timeout=15)
            try:
                body = r.read(1 << 20)
            finally:
                c.close()
            closed = closed or r.status in (401, 403)
            with contextlib.suppress(ValueError, KeyError, TypeError, AttributeError):
                items = json.loads(body)[key] if r.status == 200 else []
                if models := [str(x[name]) for x in items]:
                    return {**t, 'kind': kind, 'prefix': prefix, 'models': models, 'llama': items[0].get('owned_by') == 'llamacpp'}
        if closed:
            raise AIError('Сервер с ИИ просит ключ.' if not t['key'] else 'Сервер с ИИ не принял этот ключ.')
        raise AIError('По этому адресу что-то отвечает, но это не ИИ. Проверьте адрес и порт.')

    def turn_on(self):
        if self.trial:
            self.now, self.trial, self.problem = {**self.trial, 'on': True}, None, ''
        elif self.now.get('url'):
            self.now['on'] = True
        else:
            raise AIError('Сначала проверьте связь.')
        self.save()

    def turn_off(self, forget=False):
        self.now, self.trial, self.problem = {} if forget else {**self.now, 'on': False}, None, ''
        self.save()

    # Вопрос

    def ask(self, model, system, user, fields, progress, cancelled, more=()):
        a = self._ask(model['remote'], system, user, fields, progress, cancelled, more)
        self.problem = ''
        return a

    def _http(self, t, method, path, body=None, timeout=1800):
        u = urllib.parse.urlsplit(t['url'])
        if u.scheme == 'https':
            trust = ssl.create_default_context()
            trust.load_verify_locations(certifi.where())
            c = http.client.HTTPSConnection(u.hostname, u.port, timeout=10, context=trust)
        else:
            c = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
        try:
            c.connect()  # напрямую, мимо прокси: сервер стоит внутри компании
            c.sock.settimeout(timeout)
            c.request(method, u.path + path, None if body is None else json.dumps(body, ensure_ascii=False).encode(),
                      {'Content-Type': 'application/json', **({'Authorization': f'Bearer {t["key"]}'} if t['key'] else {})})
            c.line = c.sock
            return c, c.getresponse()
        except BaseException:
            c.close()
            raise

    def _context(self, t, size):
        """Сколько текста просить у Ollama. Если модель уже загружена и текст в неё помещается, берётся её размер: другой заставил бы Ollama загружать модель заново и мешал бы коллегам."""
        need = size + ANSWER + 200
        with contextlib.suppress(OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
            c, r = self._http(t, 'GET', '/api/ps', timeout=10)
            try:
                loaded = next((m['context_length'] for m in json.loads(r.read())['models'] if t['model'] in (m.get('name'), m.get('model'))), 0)
            finally:
                c.close()
            if loaded >= need:
                return loaded
        return CONTEXT if need <= CONTEXT else 2 * CONTEXT

    def _ask(self, t, system, user, fields, progress, cancelled, more, timeout=1800):
        way, limit = WAYS[t['kind']][t['way']], THINKING if t.get('thinks') else ANSWER
        messages = [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}, *({'role': ('assistant', 'user')[i % 2], 'content': x} for i, x in enumerate(more))]
        schema = {'type': 'object', 'additionalProperties': False, 'required': list(fields), 'properties': fields}
        size = tokens(system + user + ''.join(more))
        if t['kind'] == 'ollama':
            if size > 2 * CONTEXT - limit - 200:
                raise AIError(llm.TOO_LONG)
            path, body = '/api/chat', {'model': t['model'], 'messages': messages, 'stream': True, 'truncate': False, 'options': {'temperature': 0, 'num_ctx': self._context(t, size), 'num_predict': limit},
                                       **({'format': schema} if 'schema' in way else {}), **({'think': False} if 'think' in way else {})}
        else:
            path, body = t['prefix'] + '/chat/completions', {
                'model': t['model'], 'messages': messages, 'stream': True, 'temperature': 0, 'max_tokens': limit,
                **({'response_format': {'type': 'json_schema', 'json_schema': {'name': 'otvet', 'strict': True, 'schema': schema}}} if 'schema' in way else {}),
                **({'chat_template_kwargs': {'enable_thinking': False}} if 'template' in way else {}), **({'reasoning_effort': 'none'} if 'effort' in way else {}),
                **({'return_progress': True, 'cache_prompt': True} if t.get('llama') else {})}
        progress('ИИ на сервере читает документы', 0)
        done = threading.Event()
        try:
            c, r = self._http(t, 'POST', path, body, timeout)
        except (OSError, http.client.HTTPException) as e:
            raise Lost(f'Сервер с ИИ недоступен: {reason(e)}.') from None

        def stop():  # пока сервер молчит, чтение не прервать, поэтому при остановке закрывается само соединение
            while not done.wait(0.5):
                if cancelled():
                    with contextlib.suppress(OSError):
                        c.line.shutdown(socket.SHUT_RDWR)
                    return
        threading.Thread(target=stop, daemon=True).start()
        try:
            if r.status != 200:
                raise self._refusal(r.status, r.read(5000).decode(errors='replace'))
            text, finish, thoughts = '', None, 0
            for line in r:
                if cancelled():
                    raise AIError('Остановлено.')
                line = line.strip()
                if t['kind'] == 'openai':
                    finish = finish or line[5:].strip() == b'[DONE]' and 'stop' or None
                    if not line.startswith(b'data:') or line[5:].strip() == b'[DONE]':
                        continue
                    line = line[5:]
                if not line.strip():
                    continue
                event = json.loads(line)
                if event.get('error'):
                    raise self._refusal(500, json.dumps(event['error'], ensure_ascii=False))
                if p := event.get('prompt_progress'):
                    progress('ИИ на сервере читает документы', p['processed'] / max(1, p['total']))
                if t['kind'] == 'ollama':
                    delta, finish = event.get('message') or {}, event.get('done_reason') or event.get('done') and 'stop' or finish
                else:
                    choice = (event.get('choices') or [{}])[0]
                    delta, finish = choice.get('delta') or {}, choice.get('finish_reason') or finish
                text += delta.get('content') or ''
                thoughts += len(delta.get('reasoning_content') or delta.get('reasoning') or delta.get('thinking') or '')
                if text and '</think>' not in text and text.lstrip().startswith('<think>') or thoughts and not text:
                    progress('ИИ на сервере рассуждает', 0)
                elif text:
                    progress('ИИ на сервере заполняет поля', sum(f'"{k}"' in text for k in fields) / len(fields))
            if not finish:
                raise ConnectionError
        except (OSError, http.client.HTTPException, ValueError) as e:
            raise AIError('Остановлено.') if cancelled() else Lost(f'Сервер с ИИ недоступен: {reason(e)}.') from None
        finally:
            done.set()
            c.close()
        if (thoughts or '</think>' in text) and not t.get('thinks'):
            t['thinks'] = True  # модель рассуждает, несмотря на просьбу: в следующий раз ей нужно больше места
            if finish == 'length':
                return self._ask(t, system, user, fields, progress, cancelled, more, timeout)
        if finish == 'length':
            raise AIError('Ответ ИИ не поместился. Уберите лишние файлы и попробуйте ещё раз.')
        return llm.parse(text, fields)

    def _refusal(self, status, body):
        """Ответ сервера человеку не показывается: в нём бывает кусок документа."""
        text = body.lower()
        if status in (400, 413, 422, 500) and re.search(r'context|too long|exceed|maximum.{0,20}(length|token)', text):
            return AIError(llm.TOO_LONG)
        if status in (401, 403):
            return Down('Сервер с ИИ не принял ключ.')
        if status == 404:
            return Down('На сервере больше нет этой модели. Проверьте связь ещё раз и выберите другую.')
        return AIError(f'Сервер с ИИ вернул ошибку {status}.') if status in (400, 422) else Down(f'Сервер с ИИ вернул ошибку {status}.')
