"""Программа «Поручение экспедитору». Открывает страницу в браузере; страница доступна только на этом компьютере и только по ключу."""
import ctypes
import http.server
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

if os.name == 'nt':
    import msvcrt
else:
    import fcntl

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check  # noqa: E402
import dogovor  # noqa: E402
import llm  # noqa: E402
import output  # noqa: E402
import reader  # noqa: E402
import spisok  # noqa: E402
from fields import FIELDS, LONG  # noqa: E402

VERSION = '0.4'
MAX_FILE, MAX_DOCS = 50 * 1024 * 1024, 20
QUIT_SECONDS = 10 * 60  # страницу закрыли, программа завершается сама
FORGET_SECONDS = 10 * 60  # поручение выдано, документы и ответ забываются
HERE = os.path.dirname(os.path.abspath(__file__))


class App:
    def __init__(self):
        self.token, self.seen, self.lock = secrets.token_urlsafe(24), time.time(), threading.RLock()
        self.engine, self.download = llm.Engine(), llm.Download()
        self.settings_path = os.path.join(llm.data_dir(), 'nastroiki.json')
        try:
            with open(self.settings_path, encoding='utf-8') as f:
                saved = json.load(f)
        except (OSError, ValueError):
            saved = {}
        self.company = str(saved.get('company', ''))
        self.cancel = False
        self.reset()
        self.contracts = Contracts(self, str(saved.get('list', '')), str(saved.get('folder', '')))

    def reset(self):
        self.docs, self.job, self.result, self.error, self.issued = [], None, None, '', 0

    def forget(self):
        """Документы хранятся только в памяти, и то недолго: после выдачи поручения они больше не нужны."""
        with self.lock:
            if self.issued and not self.job and time.time() - self.issued > FORGET_SECONDS:
                self.reset()

    def state(self):
        model = llm.find_model()
        d = self.download
        return {'version': VERSION, 'docs': [{'name': x['name'], 'chars': len(x['text']), 'scan': x['scan']} for x in self.docs],
                'forget': self.issued and max(1, round((self.issued + FORGET_SECONDS - time.time()) / 60)),
                'company': self.company, 'job': self.job, 'error': self.error, 'result': self.result,
                'model': model and model['title'], 'data': llm.data_dir(), 'models_dir': llm.models_dir(),
                'free_gb': round(shutil.disk_usage(llm.data_dir()).free / 1e9),
                'models': [{k: m[k] for k in ('id', 'title', 'about', 'size', 'url', 'file')} for m in llm.MODELS],
                'download': {'active': d.active, 'done': d.done, 'total': d.total, 'error': d.error, 'stage': d.stage},
                'fields': [{'key': k, 'section': s, 'name': n, 'long': k in LONG} for k, (s, n, _) in FIELDS.items()],
                'list': self.contracts.state()}

    def add(self, name, data):
        name = file_name(name)
        if len(self.docs) >= MAX_DOCS:
            raise reader.ReadError(f'уже {MAX_DOCS} файлов, больше не поместится.')
        text, scan = reader.read(name, data)
        with self.lock:
            while any(x['name'] == name for x in self.docs):
                name = '(ещё один) ' + name
            self.docs.append({'name': name, 'text': text, 'scan': scan})

    def set_company(self, company):
        self.company = ' '.join(company.split())[:200]
        self.save_settings()

    def save_settings(self):
        with open(self.settings_path, 'w', encoding='utf-8') as f:
            json.dump({'company': self.company, 'list': self.contracts.path, 'folder': self.contracts.chosen}, f, ensure_ascii=False)

    def fill(self):
        with self.lock:
            model = llm.find_model()
            if self.job or not self.docs or not model:
                return
            self.job, self.result, self.error, self.cancel = {'stage': 'Запускаю ИИ', 'part': 0, 'started': time.time()}, None, '', False
            self.issued = 0
            docs = [(x['name'], x['text']) for x in self.docs]
        threading.Thread(target=self._fill, args=(model, docs), daemon=True).start()

    def _fill(self, model, docs):
        def progress(stage, part):
            if self.job:
                self.job.update(stage=stage, part=round(part, 3))
        try:
            answer = self.engine.extract(model, docs, self.company, progress, lambda: self.cancel)
            fields, numbers = check.fields(answer, docs), check.containers(docs)
            values = {k: f['value'] for k, f in fields.items()}
            result = {'fields': fields, 'containers': numbers, 'seconds': round(time.time() - self.job['started']),
                      'remarks': check.other_rates(values['rate'], docs) + check.remarks(values, numbers)}
            with self.lock:
                self.result = result
        except llm.AIError as e:
            self.error = str(e)
        except Exception as e:
            self.error = f'Внутренняя ошибка: {type(e).__name__}. Попробуйте ещё раз.'
        finally:
            self.job = None


class Contracts:
    """Вкладка «Список договоров». Каждый документ превращается в строку, которую человек проверяет до записи в файл.
    Сам документ до этого только в памяти, а вместе со строкой сохраняется в папку договора."""

    def __init__(self, app, path, chosen):
        self.app, self.path, self.chosen, self.table, self.problem = app, path, chosen, None, ''
        self.jobs, self.now, self.failed, self.items, self.last, self.count = [], None, [], [], None, 0
        self.raw = {}  # {номер строки на странице: [(имя, содержимое файла)]}
        self.cancel = False
        if path:
            threading.Thread(target=self.reload, daemon=True).start()  # сетевая папка может отвечать долго

    @property
    def folder(self):
        return self.chosen or self.path and os.path.join(os.path.dirname(self.path), 'Договоры')

    def set_folder(self, path):
        path = os.path.abspath(os.path.expanduser(path.strip().strip('"')))
        if not os.path.isdir(path):
            raise spisok.ListError(f'Такой папки нет: {path}')
        self.chosen = path
        self.app.save_settings()

    def state(self):
        t = self.table
        return {'path': self.path, 'folder': self.folder, 'problem': self.problem, 'titles': t and t.titles, 'rows': t.rows if t else {},
                'next_no': t and t.next_no, 'waiting': [x['name'] for x in self.jobs], 'now': self.now, 'failed': self.failed, 'items': self.items, 'last': self.last,
                'statuses': list(dogovor.STATUS.values())}

    def reload(self):
        try:
            self.table, self.problem = spisok.Table(spisok.load(self.path)), ''
        except spisok.ListError as e:
            self.table, self.problem = None, str(e)
        with self.app.lock:
            for x in self.items:
                self._match(x)

    def set_path(self, path):
        path = os.path.abspath(os.path.expanduser(path.strip().strip('"')))
        spisok.Table(spisok.load(path))
        self.path = path
        self.app.save_settings()
        self.reload()

    def _match(self, x):
        values = {k: x['found'][k]['value'] for k in ('partner', 'number', 'date')}
        x['row'], x['match'] = spisok.match(self.table, values) if self.table else (0, '')

    def add(self, name, data):
        name = file_name(name)
        text, _ = reader.read(name, data)
        if dogovor.is_sheet(text):
            found, people = dogovor.sheet(name, data, text)
            found['sheet'] = {'value': '+', 'status': 'ok', 'note': 'программа положит лист в папку договора', 'line': ''}
            return self._propose(name, data, found, people, '', True)
        if name.lower().endswith(('.xlsx', '.xlsm')):
            try:
                spisok.Table(data)
            except spisok.ListError:
                pass
            else:
                raise reader.ReadError('это сам список договоров. Укажите его выше кнопкой «Выбрать файл».')
        if not llm.find_model():
            raise reader.ReadError('договор читает ИИ, а его файл ещё не скачан.')
        with self.app.lock:
            self.jobs.append({'name': name, 'text': text, 'data': data})
            if not self.now:
                self.now = {'name': name, 'stage': 'Запускаю ИИ', 'part': 0, 'started': time.time()}
                threading.Thread(target=self._work, daemon=True).start()

    def _work(self):
        while True:
            with self.app.lock:
                if not self.jobs:
                    self.now = None
                    return
                job, self.cancel = self.jobs.pop(0), False
                self.now = {'name': job['name'], 'stage': 'Запускаю ИИ', 'part': 0, 'started': time.time()}
            try:
                found, hint = dogovor.contract(self.app.engine, llm.find_model(), job['name'], job['text'], self.app.company,
                                               lambda stage, part: self.now.update(stage=stage, part=round(part, 3)), lambda: self.cancel)
                self._propose(job['name'], job['data'], found, [], hint, False)
            except llm.AIError as e:
                self.failed.append({'name': job['name'], 'error': str(e)})
            except Exception as e:
                self.failed.append({'name': job['name'], 'error': f'внутренняя ошибка {type(e).__name__}, попробуйте ещё раз.'})

    def _propose(self, name, data, found, people, hint, is_sheet):
        """Договор и его лист согласования сводятся в одну строку."""
        values = {k: found[k]['value'] for k in ('partner', 'number', 'date')}
        with self.app.lock:
            for x in self.items:
                if spisok.same_contract({k: x['found'][k]['value'] for k in values}, values):
                    first, second = (found, x['found']) if is_sheet else (x['found'], found)  # о самом договоре точнее говорит договор
                    for k in {**first, **second}:
                        a, b = (second, first) if k in dogovor.AI_FIELDS else (first, second)
                        x['found'][k] = a[k] if a.get(k, {}).get('value') else b.get(k) or a[k]
                    x['files'].append(name)
                    x['people'], x['hint'] = people or x['people'], hint or x['hint']
                    break
            else:
                self.count += 1
                x = {'id': self.count, 'files': [name], 'found': found, 'people': people, 'hint': hint}
                self.items.append(x)
            self.raw.setdefault(x['id'], []).append((name, data))
            self._match(x)

    def write(self, id, row, values, seen, force):
        x, saved = next(x for x in self.items if x['id'] == id), []

        def fresh(table):
            if row and table.rows.get(row) != seen:
                raise spisok.ListError('Пока вы проверяли, эту строку в списке кто-то изменил. Показаны свежие данные, проверьте ещё раз.')
            if not row and not force and (hit := spisok.match(table, values)[0]):
                raise spisok.ListError(f'Пока вы проверяли, этот договор уже появился в списке, строка {hit}. Проверьте ещё раз.')
            saved.append(spisok.keep(self.folder, {**table.rows.get(row, {}), **{k: v for k, v in values.items() if v}}, self.raw[id]))
        try:
            target, copy = spisok.save(self.path, row, values, fresh)
        finally:
            self.reload()
        with self.app.lock:
            self.items.remove(x)
            del self.raw[id]
            self.last = {'row': target, 'new': not row, 'partner': values.get('partner', ''), 'number': values.get('number', ''), 'copy': copy,
                         'folder': saved[0]}

    def skip(self, id):
        with self.app.lock:
            self.items = [x for x in self.items if x['id'] != id]
            self.raw.pop(id, None)


def file_name(name):
    return ''.join(ch for ch in os.path.basename(name.replace('\\', '/')) if ch not in '<>"\r\n')[:150] or 'файл'


class Handler(http.server.BaseHTTPRequestHandler):
    server_version, sys_version = 'Poruchenie', ''
    app = None

    def log_message(self, *a):
        pass

    def reply(self, body, kind='application/json; charset=utf-8', status=200, headers=()):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        for k, v in (('Content-Type', kind), ('Content-Length', str(len(body))), ('Cache-Control', 'no-store'),
                     ('X-Content-Type-Options', 'nosniff'), ('X-Frame-Options', 'DENY'), ('Referrer-Policy', 'no-referrer'), *headers):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        """На общем сервере чужой сотрудник тоже может обратиться к этому порту, поэтому нужен ключ."""
        if self.headers.get('Host') != f'127.0.0.1:{self.server.server_port}':
            return False
        cookies = dict(c.strip().partition('=')[::2] for c in (self.headers.get('Cookie') or '').split(';'))
        return secrets.compare_digest(cookies.get(f'k{self.server.server_port}', '').encode(), self.app.token.encode())

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        key = urllib.parse.parse_qs(url.query).get('k', [''])[0]
        if url.path == '/' and secrets.compare_digest(key.encode(), self.app.token.encode()):
            return self.reply(b'', status=303, headers=[('Location', '/'), (
                'Set-Cookie', f'k{self.server.server_port}={self.app.token}; HttpOnly; SameSite=Strict; Path=/')])
        if not self.allowed():
            return self.reply('Откройте программу значком «Поручение экспедитору».'.encode(), 'text/plain; charset=utf-8', 403)
        self.app.seen = time.time()
        if url.path == '/':
            with open(os.path.join(HERE, 'ui.html'), 'rb') as f:
                return self.reply(f.read(), 'text/html; charset=utf-8', headers=[(
                    'Content-Security-Policy', "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; img-src data:; form-action 'none'")])
        if url.path == '/api/state':
            return self.reply(self.app.state())
        if url.path == '/api/list/file':
            try:
                return self.reply(spisok.load(self.app.contracts.path), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
            except spisok.ListError as e:
                return self.reply({'error': str(e)}, status=409)
        self.reply({'error': 'нет такой страницы'}, status=404)

    def do_POST(self):
        size = int(self.headers.get('Content-Length') or 0)
        # X-Poruchenie браузер не даст отправить с чужого сайта
        if not self.allowed() or not self.headers.get('X-Poruchenie'):
            return self.reply({'error': 'нет доступа'}, status=403)
        if size > MAX_FILE:
            self.close_connection = True
            return self.reply({'error': 'файл больше 50 МБ'}, status=413)
        app, body = self.app, self.rfile.read(size)
        app.seen = time.time()
        path = self.path
        try:
            if path == '/api/file':
                app.add(urllib.parse.unquote(self.headers.get('X-Name', '')), body)
                return self.reply({})
            if path == '/api/list/add':
                app.contracts.add(urllib.parse.unquote(self.headers.get('X-Name', '')), body)
                return self.reply({})
            data = json.loads(body or b'{}')
            if path == '/api/remove':
                app.docs = [x for x in app.docs if x['name'] != data['name']]
            elif path == '/api/company':
                app.set_company(data['company'])
            elif path == '/api/fill':
                app.fill()
            elif path == '/api/cancel':
                app.cancel = True
            elif path == '/api/reset':
                if not app.job:
                    app.reset()
            elif path == '/api/remarks':
                docs = [(x['name'], x['text']) for x in app.docs]
                app.issued = app.issued and time.time()  # черновик ещё правят, отсчёт начинается заново
                return self.reply(check.other_rates(data['values'].get('rate'), docs) + check.remarks(data['values'], data['containers']))
            elif path == '/api/excel':
                app.issued = time.time()
                return self.reply(output.excel(data['values'], data['containers'], data['remarks']),
                                  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
            elif path == '/api/download':
                app.download.start(next(m for m in llm.MODELS if m['id'] == data['id']))
            elif path == '/api/download-stop':
                app.download.stop()
            elif path == '/api/list/choose':
                if chosen := choose('Выберите файл «Список договоров»'):
                    app.contracts.set_path(chosen)
            elif path == '/api/list/choose-folder':
                if chosen := choose('Выберите папку, где хранить договоры', folder=True):
                    app.contracts.set_folder(chosen)
            elif path == '/api/list/folder':
                app.contracts.set_folder(data['path'])
            elif path == '/api/list/path':
                app.contracts.set_path(data['path'])
            elif path == '/api/list/write':
                app.contracts.write(data['id'], data['row'], data['values'], data['seen'], data['force'])
            elif path == '/api/list/skip':
                app.contracts.skip(data['id'])
            elif path == '/api/list/cancel':
                app.contracts.cancel = True
            elif path == '/api/quit':
                self.reply({})
                return threading.Thread(target=self.server.shutdown).start()
            else:
                return self.reply({'error': 'нет такой команды'}, status=404)
            self.reply({})
        except reader.ReadError as e:
            self.reply({'error': str(e)}, status=422)
        except spisok.ListError as e:
            self.reply({'error': str(e)}, status=409)
        except (KeyError, ValueError, TypeError, StopIteration):
            self.reply({'error': 'неверный запрос'}, status=400)


def message(text):
    if os.name == 'nt':
        ctypes.windll.user32.MessageBoxW(None, text, 'Поручение экспедитору', 0x40)
    elif sys.platform == 'darwin':
        subprocess.run(['osascript', '-e', 'on run a', '-e', 'display dialog (item 1 of a) buttons {"OK"} default button 1', '-e', 'end run', text])
    else:
        print(text, flush=True)


def choose(title, folder=False):
    """Обычное окно выбора файла Excel или папки. Пустая строка: человек передумал."""
    if sys.platform == 'darwin':
        what = f'folder with prompt "{title}"' if folder else (f'file with prompt "{title}" of type {{"org.openxmlformats.spreadsheetml.sheet", '
                                                               '"org.openxmlformats.spreadsheetml.sheet.macroenabled"}')
        return subprocess.run(['osascript', '-e', 'activate', '-e', f'POSIX path of (choose {what})'], capture_output=True, text=True).stdout.strip()
    if os.name != 'nt':
        return ''
    P, D, W = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_wchar_p

    class OpenFileName(ctypes.Structure):
        _fields_ = [('size', D), ('owner', P), ('instance', P), ('filter', P), ('custom', P), ('max_custom', D), ('filter_index', D), ('file', P),
                    ('max_file', D), ('file_title', P), ('max_title', D), ('folder', P), ('title', W), ('flags', D),
                    ('offset', ctypes.c_uint16), ('extension', ctypes.c_uint16), ('default', P), ('data', P), ('hook', P), ('template', P),
                    ('reserved', P), ('reserved2', D), ('flags_ex', D)]

    class BrowseInfo(ctypes.Structure):
        _fields_ = [('owner', P), ('root', P), ('name', P), ('title', W), ('flags', D), ('callback', P), ('data', P), ('image', ctypes.c_int)]
    u, shell, ole = ctypes.windll.user32, ctypes.windll.shell32, ctypes.windll.ole32
    u.CreateWindowExW.restype = shell.SHBrowseForFolderW.restype = P
    # невидимое окно поверх остальных: иначе окно выбора может открыться позади браузера
    owner = u.CreateWindowExW(0x88, 'Static', '', 0x80000000, u.GetSystemMetrics(0) // 4, u.GetSystemMetrics(1) // 5, 0, 0, None, None, None, None)
    u.SetForegroundWindow(P(owner))
    path = ctypes.create_unicode_buffer(4096)
    ole.OleInitialize(None)
    try:
        if folder:
            item = shell.SHBrowseForFolderW(ctypes.byref(BrowseInfo(owner=owner, name=ctypes.cast(path, P), title=title, flags=0x51)))
            path.value = ''
            if item:
                shell.SHGetPathFromIDListW(P(item), path)
                ole.CoTaskMemFree(P(item))
            return path.value
        kinds = ctypes.create_unicode_buffer('Excel\0*.xlsx;*.xlsm\0\0')
        o = OpenFileName(size=ctypes.sizeof(OpenFileName), owner=owner, filter=ctypes.cast(kinds, P), file=ctypes.cast(path, P), max_file=4096,
                         title=title, flags=0x81808 | 0x4)  # файл должен существовать, рабочую папку не менять
        return path.value if ctypes.windll.comdlg32.GetOpenFileNameW(ctypes.byref(o)) else ''
    finally:
        ole.OleUninitialize()
        u.DestroyWindow(P(owner))


def open_browser(url):
    if '--no-browser' in sys.argv:
        return
    if sys.platform == 'darwin':
        return subprocess.run(['open', url])
    if os.name != 'nt':
        return print(url, flush=True)
    for base in ('ProgramFiles(x86)', 'ProgramFiles', 'LOCALAPPDATA'):
        for exe in (r'Microsoft\Edge\Application\msedge.exe', r'Google\Chrome\Application\chrome.exe',
                    r'Yandex\YandexBrowser\Application\browser.exe', r'Mozilla Firefox\firefox.exe'):
            p = os.path.join(os.environ.get(base, ''), exe)
            if os.path.exists(p):
                return subprocess.Popen([p, url])
    try:
        os.startfile(url)
    except OSError:
        message('Не нашёлся браузер. Нужен Edge, Chrome или Firefox.')


def only_copy():
    """Занимает файл, пока программа работает. None: копия уже запущена. Если программа упадёт, Windows освободит файл сама."""
    f = open(os.path.join(llm.data_dir(), 'zapusk.lock'), 'a+b')
    try:
        if os.name == 'nt':
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except OSError:
        f.close()


def working_url(run_file):
    """Адрес уже открытой программы, если она отвечает."""
    try:
        with open(run_file, encoding='utf-8') as f:
            url = json.load(f)['url']
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor())
        with opener.open(url, timeout=5) as r:
            return url if r.headers.get('Server', '').startswith('Poruchenie') and r.status == 200 else None
    except (OSError, ValueError, KeyError):
        return None


def main():
    run_file, stop = os.path.join(llm.data_dir(), 'zapushcheno.json'), time.time() + 60
    while not (lock := only_copy()):  # на значок нажали ещё раз, пока программа открыта, открывается или закрывается
        if url := working_url(run_file):
            return open_browser(url)
        if time.time() > stop:
            return message('Программа уже запущена, но не отвечает. Выйдите из Windows и войдите снова.')
        time.sleep(0.5)
    if os.name == 'nt':  # по этой метке установщик понимает, что программа открыта
        ctypes.windll.kernel32.CreateMutexW(None, False, 'PoruchenieEkspeditoru')
    app = Handler.app = App()
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    server.daemon_threads = True
    url = f'http://127.0.0.1:{server.server_port}/?k={app.token}'
    with open(run_file, 'w', encoding='utf-8') as f:
        json.dump({'url': url}, f)
    open_browser(url)

    def watch():
        while time.time() - app.seen < QUIT_SECONDS or app.job or app.contracts.now or app.download.active:
            app.forget()
            time.sleep(10)
        server.shutdown()
    threading.Thread(target=watch, daemon=True).start()
    try:
        server.serve_forever()
    finally:
        app.engine.stop()
        os.remove(run_file)
        lock.close()


if __name__ == '__main__':
    main()
