"""Сборка установщика. Запускать на Windows: python build.py. Всё скачивается с официальных адресов и сверяется по суммам, где они известны."""
import glob
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
W = os.path.join(ROOT, 'build', 'files')
LLAMA = ('https://github.com/ggml-org/llama.cpp/releases/download/b13685/llama-b13685-bin-win-cpu-x64.zip',
         'd8545d76f1a1fd14005ea7b368d3ff04a48c6d7bbbf50f27487a6bb252f3f8ba')
PYTHON = 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip'
TESSDATA = 'https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/87416418657359cb625c412a48b6e1d6d41c29bd/'


def get(url, sha=None):
    for wait in 5, 20, 60, 0:  # сайт может попросить подождать
        try:
            data = urllib.request.urlopen(url, timeout=120).read()
            break
        except OSError as e:
            if not wait:
                raise
            print(url, e, f'жду {wait} с', flush=True)
            time.sleep(wait)
    got = hashlib.sha256(data).hexdigest()
    print(url.rsplit('/', 1)[1], len(data), got)
    if sha and got != sha:
        sys.exit('контрольная сумма не совпала')
    return data


def unzip(data, to):
    zipfile.ZipFile(io.BytesIO(data)).extractall(to)


shutil.rmtree(os.path.dirname(W), ignore_errors=True)
os.makedirs(W)
unzip(get(PYTHON), f'{W}/python')
with open(f'{W}/python/python312._pth', 'w') as f:
    f.write('python312.zip\n.\n..\\app\n..\\lib\n')
subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', '--target', f'{W}/lib', '--python-version', '3.12', '--platform', 'win_amd64',
                '--only-binary=:all:', '-r', f'{ROOT}/requirements.txt'], check=True)
shutil.copytree(f'{ROOT}/app', f'{W}/app', ignore=shutil.ignore_patterns('__pycache__'))

unzip(get(*LLAMA), f'{W}/llama_all')
os.mkdir(f'{W}/llama')
server = glob.glob(f'{W}/llama_all/**/llama-server.exe', recursive=True)[0]
for p in glob.glob(os.path.dirname(server) + '/*'):
    if p.endswith('.dll') or os.path.basename(p) == 'llama-server.exe' or 'LICENSE' in p.upper():
        shutil.copy(p, f'{W}/llama')
shutil.rmtree(f'{W}/llama_all')
# Команды AMX новых процессоров Intel в Windows Server 2019 не работают, а llama.cpp этого не проверяет и закрывается при запуске.
os.remove(f'{W}/llama/ggml-cpu-sapphirerapids.dll')
print('наборы команд процессора:', *(os.path.basename(p)[9:-4] for p in sorted(glob.glob(f'{W}/llama/ggml-cpu-*.dll'))))
# Библиотеки Visual C++ кладём рядом: на сервере их может не быть, а ставить их пользователь не может.
crt = sorted(glob.glob(r'C:\Program Files\Microsoft Visual Studio\2022\*\VC\Redist\MSVC\*\x64\Microsoft.VC143.CRT'))[-1]
for n in ('msvcp140.dll', 'vcruntime140.dll', 'vcruntime140_1.dll'):
    shutil.copy(os.path.join(crt, n), f'{W}/llama')

T = r'C:\Program Files\Tesseract-OCR'
os.makedirs(f'{W}/tesseract/tessdata')
for p in glob.glob(T + r'\*.dll') + [T + r'\tesseract.exe']:
    shutil.copy(p, f'{W}/tesseract')
for lang in ('rus', 'eng', 'chi_sim'):
    with open(f'{W}/tesseract/tessdata/{lang}.traineddata', 'wb') as f:
        f.write(get(f'{TESSDATA}{lang}.traineddata'))

os.mkdir(f'{W}/licenses')
for p in glob.glob(f'{W}/lib/*.dist-info/**/*', recursive=True):
    if os.path.isfile(p) and re.search(r'licen[cs]e|copying|notice', os.path.basename(p), re.I):
        shutil.copy(p, f'{W}/licenses/{os.path.basename(os.path.dirname(p) if "licenses" not in os.path.dirname(p) else os.path.dirname(os.path.dirname(p)))}-{os.path.basename(p)}')
shutil.copy(f'{W}/python/LICENSE.txt', f'{W}/licenses/python-LICENSE.txt')
for name, url in (('llama.cpp', 'https://raw.githubusercontent.com/ggml-org/llama.cpp/b13685/LICENSE'),
                  ('tesseract', 'https://raw.githubusercontent.com/tesseract-ocr/tesseract/5.5.0/LICENSE')):
    with open(f'{W}/licenses/{name}-LICENSE.txt', 'wb') as f:
        f.write(get(url))
shutil.copy(f'{HERE}/o-programme.txt', W)
with open(f'{HERE}/avtozapusk.ps1', encoding='utf-8') as f, open(f'{W}/avtozapusk.ps1', 'w', encoding='utf-8-sig', newline='\r\n') as g:  # Windows PowerShell читает русский текст только с меткой
    g.write(f.read())
version = re.search(r"VERSION = '(.+?)'", open(f'{ROOT}/app/main.py', encoding='utf-8').read())[1]
for p in ('installer/poruchenie.iss', 'installer/o-programme.txt'):  # Inno понимает русский текст только с меткой UTF-8
    raw = open(f'{ROOT}/{p}', encoding='utf-8-sig').read()
    open(f'{ROOT}/build/{os.path.basename(p)}', 'w', encoding='utf-8-sig').write(raw)
shutil.copy(f'{ROOT}/build/o-programme.txt', W)
subprocess.run([r'C:\Program Files (x86)\Inno Setup 6\ISCC.exe', '/Q', f'/DVersion={version}', f'/DSrc={W}', f'/DOut={ROOT}\\build',
                f'{ROOT}/build/poruchenie.iss'], check=True)
out = f'{ROOT}/build/Poruchenie-Setup.exe'
print('готово', os.path.getsize(out), hashlib.sha256(open(out, 'rb').read()).hexdigest())
