"""Ненастоящий сервер с ИИ для проверок: Ollama или API в формате OpenAI. Отвечает по словарю answers, документы никуда не уходят."""
import http.server
import json
import threading
import time


class Server:
    """kind: ollama или openai. key: какой ключ нужен. dislikes: на какие поля запроса сервер отвечает ошибкой 400. thinks: рассуждает перед ответом. fail: код ошибки на каждый вопрос."""

    def __init__(self, kind='openai', models=('qwen4:35b',), key='', dislikes=(), thinks='', schema=True, prefix='/v1', context=40960, answers=None, port=0):
        self.kind, self.models, self.key, self.dislikes, self.thinks, self.schema, self.prefix, self.context = kind, list(models), key, dislikes, thinks, schema, prefix, context
        self.answers, self.fail, self.wait, self.asked, self.loaded = answers or {}, 0, 0, [], 0
        me = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, body, status=200):
                body = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
                self.send_response(status)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def closed(self):
                if me.key and self.headers.get('Authorization') != f'Bearer {me.key}':
                    self.reply({'error': {'message': 'Unauthorized'}}, 401)
                    return True

            def do_GET(self):
                if self.closed():
                    return
                if me.kind == 'ollama' and self.path == '/api/tags':
                    return self.reply({'models': [{'name': m, 'model': m, 'size': 1} for m in me.models]})
                if me.kind == 'ollama' and self.path == '/api/ps':
                    return self.reply({'models': [{'name': m, 'model': m, 'context_length': me.loaded} for m in me.models] if me.loaded else []})
                if self.path == me.prefix + '/models':
                    return self.reply({'object': 'list', 'data': [{'id': m, 'object': 'model', 'owned_by': 'vllm'} for m in me.models]})
                self.reply(b'<html>', 200 if me.prefix == '/api' else 404)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                if self.closed():
                    return
                me.asked.append(body)
                if self.path != ('/api/chat' if me.kind == 'ollama' else me.prefix + '/chat/completions') or body['model'] not in me.models:
                    return self.reply({'error': 'model not found'}, 404)
                if me.fail:
                    return self.reply({'error': 'внутри бывает кусок документа'}, me.fail)
                if bad := [k for k in me.dislikes if k in body]:
                    return self.reply({'error': {'message': f'unknown field {bad[0]}'}}, 400)
                size = sum(len(m['content']) for m in body['messages']) // 3
                if size > (body['options']['num_ctx'] if me.kind == 'ollama' else me.context):
                    return self.reply({'error': {'message': "This model's maximum context length is 40960 tokens"}}, 400)
                schema = body.get('format') or (body.get('response_format') or {}).get('json_schema', {}).get('schema')
                keys = schema['properties'] if schema and me.schema else {}
                said = '\n'.join(m['content'] for m in body['messages'])
                if 'gruz' in said and 'Заявка № 7' in said:
                    text = json.dumps({'gruz': 'целлюлоза', 'konteynerov': '3'}, ensure_ascii=False)
                else:
                    text = json.dumps({k: me.answers.get(k, {} if v['type'] == 'object' else '') for k, v in keys.items()} if keys else me.answers, ensure_ascii=False)
                text = text if schema and me.schema else 'Вот ответ:\n```json\n' + text + '\n```'
                self.send_response(200)
                self.end_headers()
                stop = time.time() + me.wait
                while time.time() < stop:
                    time.sleep(0.05)
                limit = body['options']['num_predict'] if me.kind == 'ollama' else body['max_tokens']
                short = bool(me.thinks) and limit < 10000
                parts = ([(me.thinks, True)] if me.thinks and not short else []) + [(text[i:i + 40], False) for i in range(0, len(text), 40)]
                for part, thought in [(me.thinks, True)] if short else parts:
                    delta = {'reasoning_content' if me.kind == 'openai' else 'thinking' if thought else 'content': part} if thought else {'content': part}
                    self.send({'message': delta, 'done': False} if me.kind == 'ollama' else {'choices': [{'delta': delta}]})
                end = 'length' if short else 'stop'
                self.send({'message': {'content': ''}, 'done': True, 'done_reason': end} if me.kind == 'ollama' else {'choices': [{'delta': {}, 'finish_reason': end}]})
                if me.kind == 'openai':
                    self.wfile.write(b'data: [DONE]\n\n')

            def send(self, x):
                x = json.dumps(x, ensure_ascii=False).encode()
                self.wfile.write(x + b'\n' if me.kind == 'ollama' else b'data: ' + x + b'\n\n')
                self.wfile.flush()
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', port), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f'http://127.0.0.1:{self.server.server_port}'

    def close(self):
        self.server.shutdown()
        self.server.server_close()
