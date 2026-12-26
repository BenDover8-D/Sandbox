"""Журнал работы: когда программа открылась и закрылась, когда пропадала связь, где случилась внутренняя ошибка. Нужен, чтобы разобраться на расстоянии.
В нём нет ни названий файлов, ни слов из документов, ни людей: от ошибки остаются только её вид и место в программе."""
import contextlib
import os
import sys
import threading
import time
import traceback

import llm

MOST = 200_000  # знаков, старое отрезается
_lock = threading.Lock()


def path():
    return os.path.join(llm.data_dir(), 'zhurnal.txt')


def note(text):
    with _lock, contextlib.suppress(OSError):
        with open(path(), 'a', encoding='utf-8') as f:
            f.write(f'{time.strftime("%d.%m.%Y %H:%M:%S")} {text}\n')
        if os.path.getsize(path()) > 2 * MOST:
            with open(path(), encoding='utf-8', errors='replace') as f:
                rest = f.read()[-MOST:]
            with open(path(), 'w', encoding='utf-8') as f:
                f.write(rest.partition('\n')[2])


def fault(where, e=None):
    """Внутренняя ошибка без её текста: в нём могли быть слова из документа."""
    e = e or sys.exc_info()[1]
    steps = [f'{os.path.basename(x.filename)}:{x.lineno}' for x in traceback.extract_tb(e.__traceback__)][-6:] if e else []
    note(f'ОШИБКА, {where}: {type(e).__name__} {" > ".join(steps)}')


def read():
    try:
        with open(path(), encoding='utf-8', errors='replace') as f:
            return f.read()[-MOST:]
    except OSError:
        return ''


def watch():
    """Ошибки, которые никто не поймал, тоже попадают в журнал."""
    was = sys.excepthook
    sys.excepthook = lambda kind, e, tb: (fault('программа', e), was(kind, e, tb))
    threading.excepthook = lambda x: x.exc_value and fault('поток', x.exc_value)
