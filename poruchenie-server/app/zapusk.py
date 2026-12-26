"""Запуск программы вместе с компьютером, чтобы бот отвечал и после перезагрузки. Выключен, пока человек не включит его на странице.
Windows: строка в автозапуске этого пользователя, права администратора не нужны. Mac: файл в его папке LaunchAgents."""
import contextlib
import os
import plistlib
import subprocess
import sys
import time

MAIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'main.py')
NAME, KEY = 'PoruchenieEkspeditoru', r'Software\Microsoft\Windows\CurrentVersion\Run'
AGENT = os.path.expanduser('~/Library/LaunchAgents/local.poruchenie.plist')
PAUSES = (10, 30, 60, 300)  # программа упала: через сколько секунд открыть её снова, дальше каждые пять минут


def _want():
    """Что должно быть записано в автозапуске. None: эта копия программы не установлена, записывать нечего."""
    if os.name == 'nt':
        return f'"{os.path.join(os.path.dirname(sys.executable), "pythonw.exe")}" "{MAIN}" --fon'
    app = MAIN.partition('/Contents/Resources/')[0]
    return ['/usr/bin/open', '-g', app, '--args', '--no-browser'] if sys.platform == 'darwin' and app.endswith('.app') else None


def _now():
    if os.name == 'nt':
        import winreg
        with contextlib.suppress(OSError), winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY) as k:
            return winreg.QueryValueEx(k, NAME)[0]
    elif sys.platform == 'darwin':
        with contextlib.suppress(OSError, ValueError, plistlib.InvalidFileException), open(AGENT, 'rb') as f:
            return plistlib.load(f).get('ProgramArguments')


def state():
    return {'can': _want() is not None, 'on': _now() is not None, 'windows': os.name == 'nt'}


def set(on):
    want = _want()
    if want is None:
        return
    if os.name == 'nt':
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY) as k:
            if on:
                winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, want)
            else:
                with contextlib.suppress(FileNotFoundError):
                    winreg.DeleteValue(k, NAME)
    elif on:
        os.makedirs(os.path.dirname(AGENT), exist_ok=True)
        with open(AGENT, 'wb') as f:
            plistlib.dump({'Label': 'local.poruchenie', 'ProgramArguments': want, 'RunAtLoad': True, 'AssociatedBundleIdentifiers': ['local.poruchenie']}, f)
    else:
        with contextlib.suppress(FileNotFoundError):
            os.remove(AGENT)


def mend():
    """Программу переставили в другую папку: автозапуск должен открывать её там, где она теперь."""
    with contextlib.suppress(OSError):
        if (now := _now()) is not None and now != _want():
            set(True)


def guard(run=lambda: subprocess.run([sys.executable, MAIN, '--no-browser']).returncode, sleep=time.sleep, clock=time.time):
    """Держит программу открытой: если она упала, открывает снова. Закрыли её обычным образом: больше не открывает."""
    fails = 0
    while True:
        start = clock()
        if not run():
            return
        fails = 1 if clock() - start > 3600 else fails + 1
        sleep(PAUSES[min(fails, len(PAUSES)) - 1])
