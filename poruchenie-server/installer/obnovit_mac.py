"""Кладёт свежие файлы app/ в уже собранную на Mac программу. Работает на Linux: остальное внутри (Python, llama.cpp, Tesseract) не меняется.
Запуск: obnovit_mac.py Poruchenie-mac.zip. Нужен rcodesign (подпись без сертификата, как codesign -s -)."""
import hashlib
import os
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
src, work = sys.argv[1], 'mac'
CHINESE = 'https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/87416418657359cb625c412a48b6e1d6d41c29bd/chi_sim.traineddata'
CHINESE_SHA = 'a5fcb6f0db1e1d6d8522f39db4e848f05984669172e584e8d76b6b3141e1f730'
shutil.rmtree(work, ignore_errors=True)
with zipfile.ZipFile(src) as z:
    for i in z.infolist():
        name = i.filename if i.flag_bits & 0x800 else i.filename.encode('cp437').decode('utf-8')
        path, mode = os.path.join(work, name), i.external_attr >> 16
        if '__MACOSX' in name:
            continue
        if name.endswith('/'):
            os.makedirs(path, exist_ok=True)
            continue
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if stat.S_ISLNK(mode):
            os.symlink(z.read(i).decode(), path)
        else:
            with open(path, 'wb') as f:
                f.write(z.read(i))
            os.chmod(path, stat.S_IMODE(mode) or 0o644)
app = os.path.join(work, next(d for d in os.listdir(work) if d.endswith('.app')))
files = os.path.join(app, 'Contents', 'Resources', 'app')
shutil.rmtree(files)
shutil.copytree(os.path.join(ROOT, 'app'), files, ignore=shutil.ignore_patterns('__pycache__', '*.ico'))
tessdata = os.path.join(app, 'Contents', 'Resources', 'tesseract', 'tessdata', 'chi_sim.traineddata')
if not os.path.exists(tessdata):  # в принятой основе китайского для сканов ещё не было
    data = urllib.request.urlopen(CHINESE, timeout=120).read()
    if hashlib.sha256(data).hexdigest() != CHINESE_SHA:
        sys.exit('chi_sim.traineddata не тот')
    with open(tessdata, 'wb') as f:
        f.write(data)
info = os.path.join(app, 'Contents', 'Info.plist')
with open(info, 'rb') as f:
    plist = plistlib.load(f)
version = re.search(r"VERSION = '(.+?)'", open(os.path.join(ROOT, 'app', 'main.py'), encoding='utf-8').read())[1]
plist['CFBundleShortVersionString'] = plist['CFBundleVersion'] = version
with open(info, 'wb') as f:
    plistlib.dump(plist, f)
subprocess.run(['rcodesign', 'sign', app], check=True)
os.remove(src)
with zipfile.ZipFile(src, 'w', zipfile.ZIP_DEFLATED) as z:
    for folder, dirs, names in os.walk(work):
        for n in sorted(names) + [d for d in dirs if os.path.islink(os.path.join(folder, d))]:
            path = os.path.join(folder, n)
            i = zipfile.ZipInfo(os.path.relpath(path, work), (2026, 12, 24, 0, 0, 0))
            i.create_system, i.compress_type = 3, zipfile.ZIP_DEFLATED
            i.external_attr = os.lstat(path).st_mode << 16
            z.writestr(i, os.readlink(path) if os.path.islink(path) else open(path, 'rb').read())
print(version, os.path.getsize(src), sum(len(f) for _, _, f in os.walk(work)), 'файлов')
