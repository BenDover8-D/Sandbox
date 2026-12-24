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
import bot  # noqa: E402
import epe  # noqa: E402
import komputer  # noqa: E402
import kontur  # noqa: E402
import llm  # noqa: E402
import output  # noqa: E402
import pamyat  # noqa: E402
import perenos  # noqa: E402
import proshlye  # noqa: E402
import proverka  # noqa: E402
import reader  # noqa: E402
import remote  # noqa: E402
import spisok  # noqa: E402
import stroki  # noqa: E402
import um  # noqa: E402
from fields import FIELDS, LONG  # noqa: E402

VERSION = '0.8'
MAX_BODY, MAX_DOCS = 200 * 1024 * 1024, 100  # архив может быть больше одного файла
QUIT_SECONDS = 10 * 60  # страницу закрыли, программа завершается сама
FORGET_SECONDS = 10 * 60  # поручение выдано, документы и ответ забываются
HERE = os.path.dirname(os.path.abspath(__file__))


class App:
    def __init__(self):
        self.token, self.seen, self.lock = secrets.token_urlsafe(24), time.time(), threading.RLock()
        self.engine, self.download = llm.Engine(remote.Remote()), llm.Download()
        self.settings_path = os.path.join(llm.data_dir(), 'nastroiki.json')
        try:
            with open(self.settings_path, encoding='utf-8') as f:
                saved = json.load(f)
        except (OSError, ValueError):
            saved = {}
        self.company, self.signer, self.transport = (str(saved.get(k, d)) for k, d in (('company', ''), ('signer', ''), ('transport', '4')))
        self.cancel, self.memory = False, pamyat.Memory()
        self.reset()
        self.contracts = stroki.Contracts(self, str(saved.get('list', '')), str(saved.get('folder', '')))
        self.kontur, self.bot, self.exam = kontur.Kontur(), bot.Bot(self), proverka.Exam(self.engine)

    def reset(self):
        self.docs, self.job, self.result, self.error, self.issued, self.place = [], None, None, '', 0, {}  # place: черновик этого поручения в Контуре
        self.order = ''  # номер этого поручения в памяти программы

    def forget(self):
        """Документы хранятся только в памяти, и то недолго: после выдачи поручения они больше не нужны."""
        with self.lock:
            if self.issued and not self.job and time.time() - self.issued > FORGET_SECONDS:
                self.reset()

    def state(self):
        model, spare = self.engine.model(), llm.find_model()
        d = self.download
        return {'version': VERSION, 'docs': [{'name': x['name'], 'folder': x['folder'], 'scan': x['scan'], 'past': bool(x['past'])} for x in self.docs],
                'forget': self.issued and max(1, round((self.issued + FORGET_SECONDS - time.time()) / 60)),
                'company': self.company, 'signer': self.signer, 'transport': self.transport, 'transports': epe.TRANSPORT, 'job': self.job, 'error': self.error, 'result': self.result,
                'model': model and model['title'], 'spare': spare and spare['title'], 'ai': self.engine.remote.state(), 'data': llm.data_dir(), 'models_dir': llm.models_dir(),
                'free_gb': round(shutil.disk_usage(llm.data_dir()).free / 1e9),
                'models': [{k: m[k] for k in ('id', 'title', 'about', 'size', 'url', 'file')} for m in llm.MODELS],
                'download': {'active': d.active, 'done': d.done, 'total': d.total, 'error': d.error, 'stage': d.stage},
                'fields': [{'key': k, 'section': s, 'name': n, 'long': k in LONG} for k, (s, n, _) in FIELDS.items()],
                'list': self.contracts.state(), 'bot': self.bot.state(), 'kontur': self.kontur.state(), 'draft': bool(self.place.get('draft')), 'memory': self.memory.state(), 'exam': self.exam.state()}

    def add(self, name, data, folder=''):
        if len(self.docs) >= MAX_DOCS:
            raise reader.ReadError(f'уже {MAX_DOCS} файлов, больше не поместится.')
        doc = self.read(name, data)
        with self.lock:
            while any(x['name'] == name for x in self.docs):
                name = '(ещё один) ' + name
            self.docs.append({'name': name, 'folder': folder, **doc})

    def read(self, name, data):
        """Текст документа. Готовое поручение из Контура не читается как заявка: программа его запоминает и берёт за основу."""
        if old := proshlye.sample(name, data):
            self.memory.add(*old)
            return {'text': '', 'scan': False, 'past': old[1]}
        text, scan = reader.read(name, data)
        return {'text': text, 'scan': scan, 'past': None}

    def learn(self, name, data):
        """Прошлые поручения из Контура, по одному или архивом: только в память программы."""
        files, bad = reader.unpack(name, data)
        added = 0
        for name, content, _ in files:
            try:
                self.memory.add(*proshlye.read(content))
                added += 1
            except reader.ReadError as e:
                bad.append(f'{name}: {e}')
        return {'added': added, 'bad': bad}

    def infer(self, model, docs, progress, cancelled):
        """Поручение по документам из программы или бота: ИИ, выводы, память и сохранённые договоры."""
        self.engine.by.names = []
        r = um.fill(self.engine, model, [(x['name'], x['text']) for x in docs if not x['past']], self.company, progress, cancelled, memory=self.memory,
                    samples=[x['past'] for x in docs if x['past']], library=self.contracts.saved)
        reserve = [n for n in self.engine.by.names if n != model['title']]
        return {**r, 'ai': ' и '.join(dict.fromkeys(self.engine.by.names)), 'reserve': reserve and f'{self.engine.remote.problem} Работала запасная модель {reserve[0]} на этом компьютере.' or ''}

    def set_company(self, company):
        self.company = ' '.join(company.split())[:200]
        self.save_settings()

    def save_settings(self):
        with open(self.settings_path, 'w', encoding='utf-8') as f:
            json.dump({'company': self.company, 'signer': self.signer, 'transport': self.transport, 'list': self.contracts.path, 'folder': self.contracts.chosen}, f, ensure_ascii=False)

    def xml(self, values, numbers, signer, transport):
        """Файл поручения для Контура. Кто подписывает и транспорт запоминаются до следующего раза."""
        self.remember(signer, transport)
        return epe.build(values, numbers, self.signer, self.transport, version=VERSION)

    def draft(self, place, values, numbers, signer, transport):
        """Черновик поручения сразу в Контуре."""
        self.remember(signer, transport)
        return self.kontur.draft(place, values, numbers, self.signer, self.transport, VERSION)

    def issue(self, data):
        """Человек проверил поручение и забирает его: с этой минуты идёт отсчёт до забывания документов, а поля запоминаются для похожих перевозок."""
        self.issued = time.time()
        if self.result and self.order:
            self.memory.add(self.order, data['values'], {k: f['value'] for k, f in self.result['fields'].items()})

    def remember(self, signer, transport):
        self.signer, self.transport = ' '.join(signer.split())[:200], transport if transport in epe.TRANSPORT else '4'
        self.save_settings()

    def fill(self):
        with self.lock:
            model = self.engine.model()
            if self.job or not self.docs or not model:
                return
            self.job, self.result, self.error, self.cancel = {'stage': 'Запускаю ИИ', 'part': 0, 'started': time.time()}, None, '', False
            self.issued, self.place, self.order = 0, {}, secrets.token_hex(8)
            docs = list(self.docs)
        threading.Thread(target=self._fill, args=(model, docs), daemon=True).start()

    def _fill(self, model, docs):
        def progress(stage, part):
            if self.job:
                self.job.update(stage=stage, part=round(part, 3))
        try:
            result = {**self.infer(model, docs, progress, lambda: self.cancel), 'seconds': round(time.time() - self.job['started'])}
            with self.lock:
                self.result = result
        except llm.AIError as e:
            self.error = str(e)
        except Exception as e:
            self.error = f'Внутренняя ошибка: {type(e).__name__}. Попробуйте ещё раз.'
        finally:
            self.job = None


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
        if size > MAX_BODY:
            self.close_connection = True
            return self.reply({'error': f'файл больше {MAX_BODY // 1024 ** 2} МБ'}, status=413)
        app, body = self.app, self.rfile.read(size)
        app.seen = time.time()
        path = self.path
        try:
            name = urllib.parse.unquote(self.headers.get('X-Name', ''))
            if path == '/api/memory/add':
                return self.reply(app.learn(name, body))
            if path in ('/api/file', '/api/list/add'):
                files, bad = reader.unpack(name, body)
                for name, content, folder in files:
                    try:
                        app.add(name, content, folder) if path == '/api/file' else app.contracts.add(name, content)
                    except reader.ReadError as e:
                        if len(files) + len(bad) == 1:
                            raise
                        bad.append(f'{name}: {e}')
                return self.reply({'bad': bad})  # что не прочиталось из архива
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
                app.issued = app.issued and time.time()  # черновик ещё правят, отсчёт начинается заново
                return self.reply(um.remarks(app.result and app.result['fields'], data['values'], data['containers'], [(x['name'], x['text']) for x in app.docs]))
            elif path == '/api/issue':
                app.issue(data)
            elif path == '/api/memory/clear':
                app.memory.clear()
            elif path == '/api/excel':
                app.issue(data)
                return self.reply(output.excel(data['values'], data['containers'], data['remarks'], app.result and app.result['fields']),
                                  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
            elif path == '/api/xml':
                r = app.xml(data['values'], data['containers'], data['signer'], data['transport'])
                if r['xml']:
                    app.issue(data)
                return self.reply({**r, 'xml': r['xml'] and r['xml'].decode()})
            elif path == '/api/draft':
                r = app.draft(app.place, data['values'], data['containers'], data['signer'], data['transport'])
                app.issue(data)
                return self.reply(r)
            elif path == '/api/kontur/on':
                app.kontur.connect(data.get('client', ''), data.get('secret', ''))
            elif path == '/api/kontur/orgs':
                app.kontur.load()
            elif path == '/api/kontur/org':
                app.kontur.choose(data['box'])
            elif path == '/api/kontur/off':
                app.kontur.disconnect()
            elif path == '/api/exam':
                app.exam.start()
            elif path == '/api/exam/stop':
                app.exam.cancel = True
            elif path == '/api/computer':
                return self.reply(komputer.look())
            elif path == '/api/move/save':
                to = data.get('path') or choose('Куда сохранить файл для переноса', save=perenos.name())
                return self.reply(perenos.save(app, to, VERSION) if to else {})
            elif path == '/api/move/load':
                file = data.get('path') or choose('Выберите файл «Перенос программы»', kind='zip')
                if not file:
                    return self.reply({})
                need = any('/' not in n for n in perenos.look(file)[2]) and not app.contracts.path
                folder = data.get('folder') or need and choose('Выберите папку, куда положить список договоров и сами договоры', folder=True) or ''
                return self.reply(perenos.load(app, file, folder) if folder or not need else {})
            elif path == '/api/ai/check':
                app.engine.remote.check(data['url'], data.get('key', ''), data.get('model', ''))
            elif path == '/api/ai/on':
                app.engine.remote.turn_on()
            elif path == '/api/ai/off':
                app.engine.remote.turn_off(data.get('forget', False))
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
            elif path == '/api/bot/on':
                app.bot.turn_on(data.get('token', ''))
            elif path == '/api/bot/off':
                app.bot.turn_off(data.get('forget', False))
            elif path == '/api/bot/allow':
                app.bot.allow(int(data['id']), data.get('name', ''))
            elif path == '/api/bot/remove':
                app.bot.remove(int(data['id']))
            elif path == '/api/quit':
                self.reply({})
                return threading.Thread(target=self.server.shutdown).start()
            else:
                return self.reply({'error': 'нет такой команды'}, status=404)
            self.reply({})
        except reader.ReadError as e:
            self.reply({'error': str(e)}, status=422)
        except (spisok.ListError, bot.BotError, kontur.KonturError, llm.AIError) as e:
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


def choose(title, folder=False, kind='xlsx', save=''):
    """Обычное окно выбора файла Excel (или архива) либо папки. save: имя нового файла, тогда это окно «Сохранить как». Пустая строка: человек передумал."""
    if sys.platform == 'darwin':
        types = {'xlsx': '"org.openxmlformats.spreadsheetml.sheet", "org.openxmlformats.spreadsheetml.sheet.macroenabled"', 'zip': '"public.zip-archive"'}[kind]
        what = (f'folder with prompt "{title}"' if folder else f'file name with prompt "{title}" default name "{save}"' if save else f'file with prompt "{title}" of type {{{types}}}')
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
    session = D()
    ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(session))
    if not session.value:  # программу запустил планировщик, окно открылось бы там, где его никто не видит
        raise spisok.ListError('Программа запущена без экрана, поэтому окно выбора не откроется. Впишите путь вручную.')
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
        kinds = ctypes.create_unicode_buffer('Архив ZIP\0*.zip\0\0' if save or kind == 'zip' else 'Excel\0*.xlsx;*.xlsm\0\0')
        path.value, end = save, ctypes.create_unicode_buffer('zip')
        o = OpenFileName(size=ctypes.sizeof(OpenFileName), owner=owner, filter=ctypes.cast(kinds, P), file=ctypes.cast(path, P), max_file=4096, default=ctypes.cast(end, P) if save else None,
                         title=title, flags=0x8080E if save else 0x8180C)  # файл должен существовать, а при сохранении спросить о замене; рабочую папку не менять
        return path.value if (ctypes.windll.comdlg32.GetSaveFileNameW if save else ctypes.windll.comdlg32.GetOpenFileNameW)(ctypes.byref(o)) else ''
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
        while time.time() - app.seen < QUIT_SECONDS or app.job or app.contracts.now or app.download.active or app.exam.now or app.bot.on:
            app.forget()
            time.sleep(10)
        server.shutdown()
    threading.Thread(target=watch, daemon=True).start()
    if app.bot.on:
        app.bot.start()
    try:
        server.serve_forever()
    finally:
        app.bot.stop()
        app.engine.stop()
        os.remove(run_file)
        lock.close()


if __name__ == '__main__':
    main()
