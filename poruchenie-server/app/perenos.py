"""Перенос на другой компьютер одним файлом: настройки, память о поручениях, люди бота, список договоров и сами договоры. Файл лежит только там, куда его положил человек.
Токен бота, ключи Контура и сервера с ИИ в него не попадают: их вписывают на новом компьютере заново."""
import datetime
import json
import os
import re
import shutil
import sys
import zipfile

import spisok
from spisok import ListError

LIST, BOOKS = 'Список договоров', 'Договоры'


def _refuse(what, e):
    raise ListError(f'{what} ' + (spisok.PRIVACY if isinstance(e, PermissionError) and sys.platform == 'darwin' else 'Проверьте, что папка доступна и на диске есть место.')) from e


def save(app, path, version):
    """Складывает всё в один файл. Возвращает, что в него вошло."""
    path = os.path.abspath(os.path.expanduser(path.strip().strip('"')))
    if os.path.isdir(path):
        path = os.path.join(path, name())
    path += '' if path.lower().endswith('.zip') else '.zip'
    book, files = app.contracts, []
    try:
        root = book.folder if book.path else ''
        for folder, dirs, names in os.walk(root) if root else ():
            dirs.sort()
            files += [os.path.join(folder, n) for n in sorted(names) if not n.startswith(('.', '~$', 'Перенос программы ')) and not n.endswith('.part')]
        with zipfile.ZipFile(path + '.part', 'w', zipfile.ZIP_DEFLATED, strict_timestamps=False) as z:
            z.writestr('perenos.json', json.dumps({
                'program': 'Поручение экспедитору', 'version': version, 'made': f'{datetime.datetime.now():%d.%m.%Y %H:%M}', 'company': app.company, 'signer': app.signer, 'transport': app.transport,
                'orders': app.memory.orders, 'fixes': app.memory.fixes, 'people': {str(k): v for k, v in app.bot.people.items()}}, ensure_ascii=False))
            if book.path:
                z.writestr(LIST + os.path.splitext(book.path)[1].lower(), spisok.load(book.path))
            for f in files:
                z.write(f, '/'.join([BOOKS, *os.path.relpath(f, root).split(os.sep)]))
        os.replace(path + '.part', path)
    except OSError as e:
        _refuse(f'Не удалось собрать файл «{path}».', e)
    return {'path': path, 'size': os.path.getsize(path), 'orders': len(app.memory.orders), 'people': len(app.bot.people), 'rows': len(book.table.rows) if book.table else 0, 'files': len(files), 'list': bool(book.path)}


def name():
    return f'Перенос программы {datetime.date.today():%d.%m.%Y}.zip'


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
        raise ListError('Это не файл переноса. Он называется «Перенос программы …zip» и делается на прежнем компьютере кнопкой «Собрать файл для переноса».') from e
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
    out.update(orders=app.memory.join(about.get('orders', []), about.get('fixes', [])), people=app.bot.join(about.get('people', {})))
    return out
