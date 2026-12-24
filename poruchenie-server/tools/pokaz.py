"""Показ настоящей работы: открывает программу в браузере и проходит путь сотрудника. ИИ настоящий, документы вымышленные, вместо Контура отвечает ложный сервер.
Запуск: pokaz.py ПАПКА_С_ДОКУМЕНТАМИ ПАПКА_ДЛЯ_РЕЗУЛЬТАТА [название нашей компании]. Нужны playwright и Chrome."""
import json
import os
import subprocess
import sys
import time

from playwright.sync_api import sync_playwright

import lozhnyj_kontur

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'app'))
import check  # noqa: E402
import epe  # noqa: E402

src, out = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
want = os.path.join(src, 'otvet.json')
want = json.load(open(want, encoding='utf-8')) if os.path.exists(want) else {}
company = sys.argv[3] if len(sys.argv) > 3 else want.get('company', '')
os.makedirs(out, exist_ok=True)
kontur = lozhnyj_kontur.Kontur()
if want:  # в Контуре состоит клиент из этих документов
    us = epe.split_party(want['fields']['client'])
    kontur.mine = [lozhnyj_kontur.org(us['name'], us['inn'], us['kpp'])]
app = subprocess.Popen([sys.executable, os.path.join(ROOT, 'app', 'main.py')], stdout=subprocess.PIPE, text=True, env={**os.environ, 'KONTUR_API': kontur.url, 'KONTUR_LOGIN': kontur.url})
url = app.stdout.readline().strip()
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.environ.get('CHANNEL') or None, executable_path=os.environ.get('CHROME') or None)
        page = browser.new_page(viewport={'width': 1120, 'height': 860}, device_scale_factor=2, accept_downloads=True, bypass_csp=True)
        page.goto(url)
        page.wait_for_function('S.version')
        if page.is_visible('#modelCard'):
            page.click('#modelList button >> nth=0')
            page.wait_for_function('S.model', timeout=1_200_000)
        page.set_input_files('#file', [os.path.join(src, n) for n in sorted(os.listdir(src)) if n != 'otvet.json'])
        page.wait_for_function(f'S.docs.length == {len([n for n in os.listdir(src) if n != "otvet.json"])} && !busy', timeout=300_000)
        page.fill('#company', company)
        page.click('#fill')
        page.wait_for_function("S.result || S.error || S.job && S.job.stage == 'ИИ заполняет поля' && S.job.part > 0.3", timeout=1_800_000)
        page.screenshot(path=f'{out}/1-ii-rabotaet.png')
        page.wait_for_function('S.result || S.error', timeout=1_800_000)
        state = page.evaluate('S')
        if state['error']:
            sys.exit(state['error'])
        page.wait_for_timeout(1500)
        page.locator('#resultCard').screenshot(path=f'{out}/2-poruchenie.png')
        page.pdf(path=f'{out}/pechat.pdf', format='A4', prefer_css_page_size=True)
        with page.expect_download() as d:
            page.click('#xlsx')
        d.value.save_as(f'{out}/Poruchenie.xlsx')
        page.click('#xml')
        page.wait_for_selector('#kBad')
        missing = page.locator('#kBad li').all_inner_texts()
        page.locator('#resultCard').screenshot(path=f'{out}/3-chego-ne-hvataet.png')
        for i, v in (('#f_number', '35'), ('#f_date', '24.12.2026'), ('#kWho', 'Петров Пётр Петрович')):
            page.fill(i, v)
        page.click('#xml')
        page.wait_for_function("!$('kOk').hidden || $('kBad').innerText != %s" % json.dumps('\n'.join(['Файла пока нет. Впишите или исправьте:', *missing]), ensure_ascii=False))
        if page.is_visible('#kOk'):
            with page.expect_download() as d:
                page.click('#xml')
            d.value.save_as(f'{out}/Poruchenie.xml')
        page.wait_for_timeout(500)
        xml = page.locator('#kOk:visible, #kBad:visible').all_inner_texts()
        page.locator('#resultCard').screenshot(path=f'{out}/4-xml.png')
        page.click('#t4')
        page.screenshot(path=f'{out}/5-kontur.png')
        page.fill('#cId', kontur.client)
        page.fill('#cKey', kontur.secret)
        page.click('#cAdd')
        page.wait_for_function('S.kontur.ask')
        page.screenshot(path=f'{out}/6-kontur-dostup.png')
        kontur.answer = ''  # человек нажал «Разрешить» на странице Контура
        page.wait_for_function('S.kontur.on')
        page.screenshot(path=f'{out}/7-kontur-podklyuchen.png')
        page.click('#t1')
        drafts = []
        for number, wait in (('', 'создан,'), ('35', 'обновлён,')):
            page.fill('#f_number', number)
            page.click('#draft')
            page.wait_for_function(f"!$('kErr').hidden || !$('kOk').hidden && $('kOk').innerText.includes('{wait}')")
            drafts += page.locator('#kOk:visible, #kBad:visible, #kErr:visible').all_inner_texts()
            page.locator('#resultCard').screenshot(path=f'{out}/{9 if number else 8}-chernovik.png')
        assert len(kontur.live) == 1 and len(kontur.drafts) == 2, (drafts, kontur.drafts)
        with open(f'{out}/Chernovik.xml', 'wb') as f:
            f.write(kontur.live[0]['xml'])
        page.click('#quit')
        app.wait(30)
finally:
    app.kill()
with open(f'{out}/otvet-ii.json', 'w', encoding='utf-8') as f:
    json.dump({'model': state['model'], **state['result']}, f, ensure_ascii=False, indent=1)
if want:
    bad = [(k, want['fields'].get(k, ''), f['value'], f['status']) for k, f in state['result']['fields'].items()
           if check.squash(f['value']) != check.squash(want['fields'].get(k, ''))]
    print(f'{os.path.basename(src)}: {state["model"]}, {state["result"]["seconds"]} с, совпало {33 - len(bad)} из 33')
    for x in bad:
        print('  ', *x, sep=' | ')
print('\n'.join(state['result']['remarks']))
print('XML, сначала не хватало:', *missing, sep='\n   ')
print('XML потом:', *xml, sep='\n')
print('Черновик в Контуре, без номера поручения и с ним:', *drafts, 'По официальной схеме: ' + ('; '.join(kontur.live[0]['problems']) or 'возражений нет'), sep='\n')
