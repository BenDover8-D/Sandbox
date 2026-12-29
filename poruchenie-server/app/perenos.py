"""Перенос на другой компьютер одним файлом: настройки, память о поручениях, люди бота, список договоров и сами договоры. Файл лежит только там, куда его положил человек.
Его можно дописать в конец установщика для Windows: архиву ZIP и установщику это не мешает, и на новом компьютере открывают один файл.
Токен бота, ключи Контура и сервера с ИИ в него не попадают: их вписывают на новом компьютере заново."""
import datetime
import json
import os
import re
import shutil
import ssl
import sys
import urllib.request
import zipfile

import certifi

import llm
import spisok
from spisok import ListError

LIST, BOOKS = 'Список договоров', 'Договоры'
OURS = 'Перенос программы ', 'Установка с переносом '
RELEASE = 'https://api.github.com/repos/BenDover8-D/Sandbox/releases/tags/poruchenie-'
BIGGEST = 3_900_000_000  # программу больше 4 ГБ Windows не откроет


def _refuse(what, e):
    raise ListError(f'{what} ' + (spisok.PRIVACY if isinstance(e, PermissionError) and sys.platform == 'darwin' else 'Проверьте, что папка доступна и на диске есть место.')) from e


def installer(version):
    """Установщик программы той же версии для Windows: скачивается со страницы выпуска, контрольная сумма сверяется."""
    trust = ssl.create_default_context()
    trust.load_verify_locations(certifi.where())
    try:
        with urllib.request.urlopen(urllib.request.Request(RELEASE + version, headers={'User-Agent': 'curl/8'}), timeout=60, context=trust) as r:
            a = next(x for x in json.load(r)['assets'] if x['name'] == 'Poruchenie-Setup.exe')
        file = {'file': os.path.join(llm.data_dir(), f'Poruchenie-Setup-{version}.exe'), 'size': a['size'], 'sha256': a['digest'].removeprefix('sha256:'), 'url': a['browser_download_url']}
        if not file['url'].startswith('https://github.com/BenDover8-D/Sandbox/releases/'):
            raise ValueError
        llm.Download()._fetch(file)
        return file['file']
    except llm.AIError as e:
        raise ListError(f'Установщик для Windows не скачался. {e}') from e
    except (OSError, ValueError, KeyError, StopIteration) as e:
        raise ListError(f'Установщик версии {version} для Windows не скачался, проверьте интернет. Можно скачать его самому и указать ниже, в «Указать путь вручную».') from e


def save(app, path, version, setup='', light=False):
    """Складывает всё в один файл. light: только память и настройки, без списка договоров и самих договоров. setup: установщик для Windows, тогда данные дописываются к нему. Возвращает, что вошло."""
    setup, end = os.path.abspath(os.path.expanduser(setup.strip().strip('"'))) if setup.strip() else '', '.exe' if setup.strip() else '.zip'
    if setup and (not os.path.isfile(setup) or open(setup, 'rb').read(2) != b'MZ' or zipfile.is_zipfile(setup)):
        raise ListError(f'«{setup}» не установщик программы. Нужен файл Poruchenie-Setup.exe, каким он был скачан.')
    path = os.path.abspath(os.path.expanduser(path.strip().strip('"')))
    if os.path.isdir(path):
        path = os.path.join(path, name(bool(setup)))
    path += '' if path.lower().endswith(end) else end
    book, files = app.contracts, []
    try:
        root = book.folder if book.path and not light else ''
        for folder, dirs, names in os.walk(root) if root else ():
            dirs.sort()
            files += [os.path.join(folder, n) for n in sorted(names) if not n.startswith(('.', '~$', *OURS)) and not n.endswith('.part')]
        if setup and os.path.getsize(setup) + sum(map(os.path.getsize, files)) > BIGGEST:
            raise ListError('Договоры занимают больше 3,8 ГБ, в один файл с программой они не поместятся. Соберите отдельный файл для переноса.')
        if setup:
            shutil.copyfile(setup, path + '.part')
        with zipfile.ZipFile(path + '.part', 'a' if setup else 'w', zipfile.ZIP_DEFLATED, strict_timestamps=False) as z:
            z.writestr('perenos.json', json.dumps({
                'program': 'Поручение экспедитору', 'version': version, 'made': f'{datetime.datetime.now():%d.%m.%Y %H:%M}', 'company': app.company, 'signer': app.signer, 'transport': app.transport,
                'orders': app.memory.orders, 'fixes': app.memory.fixes, 'scores': app.memory.scores, 'facts': app.memory.facts, 'rows': app.memory.rows, 'issued': list(app.bot.issued.items.values()), 'people': {str(k): v for k, v in app.bot.people.items()}, 'roles': {str(k): app.bot.role(k) for k in app.bot.people}, 'own': {str(k): v['may'] for k, v in app.bot.own.items() if v['may']}}, ensure_ascii=False))
            if book.path and not light:
                z.writestr(LIST + os.path.splitext(book.path)[1].lower(), spisok.load(book.path))
            for f in files:
                z.write(f, '/'.join([BOOKS, *os.path.relpath(f, root).split(os.sep)]))
        os.replace(path + '.part', path)
    except OSError as e:
        _refuse(f'Не удалось собрать файл «{path}».', e)
    return {'path': path, 'size': os.path.getsize(path), 'orders': len(app.memory.orders), 'people': len(app.bot.people), 'rows': len(book.table.rows) if book.table else 0, 'files': len(files), 'list': bool(book.path)}


def name(one=False):
    return f'{OURS[one]}{datetime.date.today():%d.%m.%Y}' + ('.exe' if one else '.zip')


def brought(path):
    """Что пришло вместе с программой: установщик передаёт ей свой адрес. None, если переноса в нём нет или его уже разобрали."""
    try:
        path, about, names = look(path)
    except ListError:
        return None
    size = lambda k: len(about[k]) if isinstance(about.get(k), (list, dict)) else 0
    return {'path': path, 'made': str(about.get('made', '')), 'orders': size('orders'), 'people': size('people'), 'files': sum('/' in n for n in names), 'list': any('/' not in n for n in names)}


def look(path):
    """Что лежит в файле переноса. Чужой архив не принимается."""
    path = os.path.abspath(os.path.expanduser(path.strip().strip('"')))
    try:
        with zipfile.ZipFile(path) as z:
            about = json.loads(z.read('perenos.json'))
            names = [i.filename for i in z.infolist() if not i.is_dir() and i.filename != 'perenos.json']
    except OSError as e:
        _refuse(f'Не удалось открыть файл «{path}».', e)
    except (zipfile.BadZipFile, KeyError, ValueError) as e:
        raise ListError('Это не файл переноса. Он называется «Перенос программы» или «Установка с переносом» и делается на прежнем компьютере в «Настройках».') from e
    parts = [n.split('/') for n in names]
    if not isinstance(about, dict) or any(len(p) == 1 and not re.fullmatch(LIST + r'\.xls[xm]', p[0]) or len(p) > 1 and p[0] != BOOKS or any(x in ('', '.', '..') or re.search(r'[\\:]', x) for x in p) for p in parts):
        raise ListError('Этот файл переноса повреждён или изменён.')
    return path, about, names


def load(app, path, folder=''):
    """Ставит всё из файла переноса. folder: куда положить список и договоры. Уже выбранный в этой программе список не меняется."""
    path, about, names = look(path)
    book, table = app.contracts, next((n for n in names if '/' not in n), None)
    out = {'made': str(about.get('made', '')), 'list': '', 'files': 0, 'kept': bool(table and book.path)}
    if table and not book.path:
        folder = os.path.abspath(os.path.expanduser(folder.strip().strip('"')))
        if not os.path.isdir(folder):
            raise ListError(f'Такой папки нет: {folder}')
        target = os.path.join(folder, table)
        if os.path.exists(target) or os.path.isdir(os.path.join(folder, BOOKS)):
            raise ListError(f'В папке «{folder}» уже есть «{LIST}» или папка «{BOOKS}». Выберите другую папку, чтобы ничего не перезаписать.')
        try:
            with zipfile.ZipFile(path) as z:
                if shutil.disk_usage(folder).free < sum(i.file_size for i in z.infolist()) + 10 ** 8:
                    raise ListError('На этом диске не хватает места. Выберите папку на другом.')
                for n in sorted(names, key=lambda n: n == table):  # список последним: если копирование оборвётся, половина договоров не будет выглядеть готовой
                    to = os.path.join(folder, *n.split('/'))
                    os.makedirs(os.path.dirname(to), exist_ok=True)
                    with z.open(n) as a, open(to + '.part', 'wb') as b:
                        shutil.copyfileobj(a, b, 1 << 20)
                    os.replace(to + '.part', to)
        except (OSError, zipfile.BadZipFile) as e:
            _refuse(f'Не удалось скопировать договоры в папку «{folder}».', e)
        book.set_path(target)
        out.update(list=target, files=len(names) - 1)
    app.company, app.signer = app.company or str(about.get('company', '')), app.signer or str(about.get('signer', ''))
    app.remember(app.signer, str(about.get('transport', '4')))
    app.memory.recall(about.get('facts'))
    app.bot.issued.join(about.get('issued', []))
    out.update(orders=app.memory.join(about.get('orders', []), about.get('fixes', []), about.get('scores', []), about.get('rows', [])), people=app.bot.join(about.get('people', {}), about.get('roles', {}), about.get('own', {})))
    return out
