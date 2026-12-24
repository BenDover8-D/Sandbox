"""Проверка компьютера: хватает ли места и памяти и какие адреса открыты. Ничего не отправляет и не меняет, адреса только открывает."""
import concurrent.futures
import ctypes
import os
import shutil
import ssl
import subprocess
import sys
import urllib.error
import urllib.request

import certifi

import llm

SITES = (('api.telegram.org', 'Telegram-бот', 'без этого бот работать не будет'), ('identity.kontur.ru', 'Контур, вход', 'нужен для черновиков в Контуре'),
         ('diadoc-api.kontur.ru', 'Контур, черновики', 'нужен для черновиков в Контуре'), ('huggingface.co', 'Скачивание запасной модели ИИ', 'если ИИ подключён на сервере, можно обойтись без него'))


def memory():
    """(вся память, свободная) в байтах или (0, 0), если узнать не вышло."""
    try:
        if os.name == 'nt':
            class Status(ctypes.Structure):
                _fields_ = [('size', ctypes.c_uint32), ('load', ctypes.c_uint32), *((n, ctypes.c_uint64) for n in ('total', 'free', 'page', 'page_free', 'virtual', 'virtual_free', 'extended'))]
            s = Status(size=ctypes.sizeof(Status))
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
            return s.total, s.free
        if sys.platform == 'darwin':
            total = int(subprocess.run(['/usr/sbin/sysctl', '-n', 'hw.memsize'], capture_output=True).stdout)
            return total, total  # сколько свободно, macOS честно не говорит
        with open('/proc/meminfo') as f:
            x = {line.split(':')[0]: int(line.split()[1]) * 1024 for line in f}
        return x['MemTotal'], x['MemAvailable']
    except (OSError, ValueError, KeyError):
        return 0, 0


def site(host):
    """Пусто, если адрес открывается, иначе причина. Любой ответ сервера годится: важно, что до него можно дойти."""
    trust = ssl.create_default_context()
    trust.load_verify_locations(certifi.where())
    try:
        urllib.request.build_opener(urllib.request.HTTPSHandler(context=trust)).open(f'https://{host}/', timeout=15).close()
    except urllib.error.HTTPError as e:
        if e.code == 407:
            return 'прокси просит пароль'
    except urllib.error.URLError as e:
        r = e.reason
        return 'сертификат подменён или не проверяется' if isinstance(r, ssl.SSLError) else 'нет ответа' if isinstance(r, TimeoutError) else 'соединение закрыто сетью'
    except (OSError, ValueError):
        return 'соединение закрыто сетью'
    return ''


def look():
    """[(хорошо ли, что проверено, что это значит)]"""
    with concurrent.futures.ThreadPoolExecutor() as pool:
        sites = list(pool.map(site, [s[0] for s in SITES]))
    out = [(not bad, f'{title}: {host}', 'открывается' if not bad else f'{bad}, {why}. Айтишнику: нужен исходящий HTTPS, порт 443') for (host, title, why), bad in zip(SITES, sites)]
    free, (total, spare) = shutil.disk_usage(llm.data_dir()).free, memory()
    fits = [m['title'] for m in llm.MODELS if free > m['size'] + 2e9 and spare > m['size'] * 1.15 + 1e9]
    gb = lambda n: f'{n / 1e9:.0f} ГБ'
    out.append((free > 5e9, 'Место на диске', f'свободно {gb(free)}'))
    if total:
        out.append((bool(fits), 'Память и процессор', f'всего {gb(total)}, свободно {gb(spare)}, ядер {os.cpu_count()}. ' + (f'Своя модель поместится: {", ".join(fits)}' if fits else 'Для своей модели ИИ места мало, нужен ИИ на сервере')))
    return [{'ok': a, 'name': b, 'text': c} for a, b, c in out]
