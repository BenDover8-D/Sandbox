"""Сборка программы для Mac с процессором Apple (M1 и новее). Запускать на Mac: python3 build_mac.py. Нужны tesseract и dylibbundler из Homebrew."""
import hashlib
import io
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BUILD = os.path.join(ROOT, 'build')
APP = os.path.join(BUILD, 'Поручение экспедитору.app')
R = os.path.join(APP, 'Contents', 'Resources')
PYTHON = ('https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.12.16%2B20261215-aarch64-apple-darwin-install_only_stripped.tar.gz',
          '608715a9847420a9928bdf8d2fb8138b85fdd688880a5f957c25513160597255')
LLAMA = ('https://github.com/ggml-org/llama.cpp/releases/download/b13685/llama-b13685-bin-macos-arm64.tar.gz', None)
TESSDATA = 'https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/87416418657359cb625c412a48b6e1d6d41c29bd/'


def get(url, sha=None):
    data = urllib.request.urlopen(url, timeout=120).read()
    got = hashlib.sha256(data).hexdigest()
    print(url.rsplit('/', 1)[1], len(data), got)
    if sha and got != sha:
        sys.exit('контрольная сумма не совпала')
    return data


def run(*a):
    subprocess.run(a, check=True)


shutil.rmtree(BUILD, ignore_errors=True)
os.makedirs(R)
os.makedirs(os.path.join(APP, 'Contents', 'MacOS'))
tarfile.open(fileobj=io.BytesIO(get(*PYTHON))).extractall(R, filter='tar')
run(f'{R}/python/bin/python3.12', '-m', 'pip', 'install', '-q', '--no-compile', '-r', f'{ROOT}/requirements.txt')
for d in ('test', 'idlelib', 'tkinter', 'ensurepip', 'turtledemo'):
    shutil.rmtree(f'{R}/python/lib/python3.12/{d}', ignore_errors=True)
shutil.copytree(f'{ROOT}/app', f'{R}/app', ignore=shutil.ignore_patterns('__pycache__', '*.ico'))

tarfile.open(fileobj=io.BytesIO(get(*LLAMA))).extractall(BUILD, filter='tar')
src = next(d for d in os.listdir(BUILD) if d.startswith('llama-'))
os.mkdir(f'{R}/llama')
for n in os.listdir(f'{BUILD}/{src}'):
    if n in ('llama-server', 'LICENSE') or n.endswith('.dylib'):
        shutil.copy2(f'{BUILD}/{src}/{n}', f'{R}/llama/{n}', follow_symlinks=False)
shutil.rmtree(f'{BUILD}/{src}')

os.makedirs(f'{R}/tesseract/tessdata')
exe = f'{R}/tesseract/tesseract'
shutil.copy(os.path.realpath(shutil.which('tesseract')), exe)
os.chmod(exe, 0o755)
run('dylibbundler', '-of', '-cd', '-b', '-x', exe, '-d', f'{R}/tesseract/libs', '-p', '@executable_path/libs/')
for lang in ('rus', 'eng', 'chi_sim'):
    with open(f'{R}/tesseract/tessdata/{lang}.traineddata', 'wb') as f:
        f.write(get(f'{TESSDATA}{lang}.traineddata'))

os.mkdir(f'{R}/licenses')
for name, url in (('llama.cpp', 'https://raw.githubusercontent.com/ggml-org/llama.cpp/b13685/LICENSE'),
                  ('tesseract', 'https://raw.githubusercontent.com/tesseract-ocr/tesseract/5.5.0/LICENSE')):
    with open(f'{R}/licenses/{name}-LICENSE.txt', 'wb') as f:
        f.write(get(url))

from PIL import Image  # noqa: E402  значок тот же, что для Windows
icon = Image.open(f'{ROOT}/app/icon.ico')
icon.size = max(icon.ico.sizes())
icon.convert('RGBA').resize((512, 512), Image.LANCZOS).save(f'{R}/icon.icns')
version = re.search(r"VERSION = '(.+?)'", open(f'{ROOT}/app/main.py', encoding='utf-8').read())[1]
with open(f'{APP}/Contents/Info.plist', 'wb') as f:
    plistlib.dump({'CFBundleName': 'Поручение экспедитору', 'CFBundleDisplayName': 'Поручение экспедитору', 'CFBundleExecutable': 'Poruchenie',
                   'CFBundleIdentifier': 'local.poruchenie', 'CFBundlePackageType': 'APPL', 'CFBundleShortVersionString': version,
                   'CFBundleVersion': version, 'CFBundleIconFile': 'icon', 'LSUIElement': True, 'LSMinimumSystemVersion': '14.0',
                   'LSArchitecturePriority': ['arm64']}, f)
run('clang', '-O2', '-arch', 'arm64', '-mmacosx-version-min=14.0', '-o', f'{APP}/Contents/MacOS/Poruchenie', f'{HERE}/mac_zapusk.c')
run('codesign', '--force', '--deep', '-s', '-', APP)
run('codesign', '--verify', '--deep', '--strict', APP)
out = f'{BUILD}/Poruchenie-mac.zip'
run('ditto', '-c', '-k', '--keepParent', APP, out)
print('готово', os.path.getsize(out), hashlib.sha256(open(out, 'rb').read()).hexdigest())
