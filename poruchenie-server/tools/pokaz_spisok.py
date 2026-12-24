"""Показ вкладки «Список договоров» с настоящим ИИ на вымышленных договорах и листах согласования.
Запуск: pokaz_spisok.py ПАПКА_ДЛЯ_РЕЗУЛЬТАТА [номер модели на странице: 0 большая, 1 малая]. Нужны playwright и Chrome.
В переменной WRAP можно передать команду, под которой запустить программу, например strace, чтобы увидеть все её обращения к сети."""
import json
import os
import shutil
import subprocess
import sys
import time

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'app'))
import check  # noqa: E402

src, out = os.path.join(ROOT, 'primer', 'spisok'), os.path.abspath(sys.argv[1])
want = json.load(open(os.path.join(src, 'otvet.json'), encoding='utf-8'))
os.makedirs(out, exist_ok=True)
path = os.path.join(out, 'Список договоров.xlsx')
shutil.copyfile(os.path.join(src, 'Список договоров.xlsx'), path)
app = subprocess.Popen([*os.environ.get('WRAP', '').split(), sys.executable, os.path.join(ROOT, 'app', 'main.py')], stdout=subprocess.PIPE, text=True)
url = app.stdout.readline().strip()
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.environ.get('CHANNEL') or None, executable_path=os.environ.get('CHROME') or None)
        page = browser.new_page(viewport={'width': 1120, 'height': 900}, device_scale_factor=2, accept_downloads=True, bypass_csp=True)
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(url)
        page.wait_for_function('S.version')
        page.click('#t2')
        if page.is_visible('#modelCard'):
            page.click(f'#modelList button >> nth={sys.argv[2] if len(sys.argv) > 2 else 0}')
            page.wait_for_function('S.model', timeout=1_200_000)
        page.click('#p2 summary')
        page.fill('#lPath', path)
        page.click('#lSet')
        page.wait_for_function('S.list.titles')
        page.fill('#company2', want['company'])
        page.press('#company2', 'Tab')
        page.wait_for_function('S.company')
        t = time.time()
        for n in want['contracts']:
            page.set_input_files('#file', os.path.join(src, n))
            page.wait_for_function('n => S.list.failed.length || S.list.items.some(x => x.files.includes(n))', arg=n, timeout=1_200_000)
            print(f'{n}: {time.time() - t:.0f} с')
            t = time.time()
        page.set_input_files('#file', [os.path.join(src, n) for n in want['sheets']])
        page.wait_for_function('names => names.every(n => S.list.items.some(x => x.files.includes(n)))', arg=list(want['sheets']), timeout=60_000)
        state = page.evaluate('S')
        for i, x in enumerate(state['list']['items']):
            for n in x['files']:
                for k, v in want['contracts'].get(n, {}).items():
                    f = x['found'][k]
                    if check.squash(f['value']) != check.squash(v):
                        print(f'  {n}, {k}: ждали «{v}», получили «{f["value"]}», отметка {f["status"]} {f["note"]}')
                if n in want['sheets'] and x['found']['status']['value'] != want['sheets'][n]:
                    print(f'  {n}: статус {x["found"]["status"]}')
            print(f'строка {i + 1}:', ', '.join(x['files']), '|', {k: f['value'] for k, f in x['found'].items()})
        page.wait_for_timeout(1500)
        page.screenshot(path=f'{out}/1-proverka-strok.png', full_page=True)
        for _ in state['list']['items']:
            left = page.evaluate('S.list.items.length')
            page.click('#lItems button.main >> nth=0')
            page.wait_for_function(f'S.list.items.length == {left - 1}', timeout=20_000)
        page.wait_for_timeout(1000)
        page.screenshot(path=f'{out}/2-zapisano.png')
        for folder, _, files in sorted(os.walk(os.path.join(out, 'Договоры'))):
            for n in sorted(files):
                print('сохранён:', os.path.relpath(os.path.join(folder, n), out))
                assert open(os.path.join(folder, n), 'rb').read() == open(os.path.join(src, n), 'rb').read(), n
        with page.expect_download() as d:
            page.click('#lGet')
        d.value.save_as(path)
        page.click('#quit')
        app.wait(30)
        assert not errors, errors
finally:
    app.kill()
print('модель:', state['model'], '| в списке строк:', len(state['list']['rows']))
