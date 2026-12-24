"""Показ бота с настоящим ИИ на вымышленных документах. Вместо Telegram и Контура отвечают ложные серверы на этом же компьютере, токен и ключ не нужны.
Запуск: pokaz_bot.py ПАПКА_ДЛЯ_РЕЗУЛЬТАТА [номер модели на странице: 0 большая, 1 малая]. Нужны playwright и Chrome. WRAP: как в pokaz_spisok.py."""
import json
import os
import shutil
import subprocess
import sys
import time

from playwright.sync_api import sync_playwright

import lozhnyj_kontur
import lozhnyj_telegram

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'app'))
import bot  # noqa: E402

src, out, who = os.path.join(ROOT, 'primer'), os.path.abspath(sys.argv[1]), 111111
want = json.load(open(os.path.join(src, 'spisok', 'otvet.json'), encoding='utf-8'))
os.makedirs(out, exist_ok=True)
path = os.path.join(out, 'Список договоров.xlsx')
shutil.copyfile(os.path.join(src, 'spisok', 'Список договоров.xlsx'), path)
tg, kontur = lozhnyj_telegram.Telegram(), lozhnyj_kontur.Kontur()
app = subprocess.Popen([*os.environ.get('WRAP', '').split(), sys.executable, os.path.join(ROOT, 'app', 'main.py')], stdout=subprocess.PIPE, text=True,
                       env={**os.environ, 'TELEGRAM_API': tg.url, 'KONTUR_API': kontur.url, 'KONTUR_LOGIN': kontur.url})
url, log = app.stdout.readline().strip(), []


def say(text):
    log.append(text)
    print(text, flush=True)


def send(folder, names):
    for n in names:
        say(f'СОТРУДНИК: [файл {n}]')
        tg.write(who, file=(n, open(os.path.join(src, folder, n), 'rb').read()), group='g' + folder + names[0])


def answer(test, seconds=1200):
    t = time.time()
    m = tg.wait(who, test, seconds)
    say(f'БОТ (через {time.time() - t:.0f} с): ' + (f'[файл {m["file"]}] ' if m['file'] else '') + m['text'] + ''.join(f'\n   [ {b} ]' for b in m['buttons']) + '\n')
    return m


def press(text):
    say('СОТРУДНИК: ' + text)
    tg.write(who, text)


try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=os.environ.get('CHANNEL') or None, executable_path=os.environ.get('CHROME') or None)
        page = browser.new_page(viewport={'width': 1120, 'height': 900}, device_scale_factor=2, bypass_csp=True)
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(url)
        page.wait_for_function('S.version')
        if page.is_visible('#modelCard'):
            page.click(f'#modelList button >> nth={sys.argv[2] if len(sys.argv) > 2 else 0}')
            page.wait_for_function('S.model', timeout=1_200_000)
        page.fill('#company', want['company'])
        page.press('#company', 'Tab')
        page.click('#t2')
        page.click('#p2 summary')
        page.fill('#lPath', path)
        page.click('#lSet')
        page.wait_for_function('S.list.titles')
        page.click('#t4')
        page.fill('#cId', kontur.client)
        page.fill('#cKey', kontur.secret)
        page.click('#cAdd')
        page.wait_for_function('S.kontur.ask')
        kontur.answer = ''  # человек нажал «Разрешить» на странице Контура
        page.wait_for_function('S.kontur.on')
        page.click('#t3')
        page.screenshot(path=f'{out}/1-bot-ne-podklyuchen.png')
        page.fill('#bKey', tg.token)
        page.click('#bAdd')
        page.wait_for_function('S.bot.on')
        tg.write(who, '/start')
        page.wait_for_selector('#bAsks button')
        assert not tg.sent  # пока доступ не открыт, бот молчит
        page.screenshot(path=f'{out}/2-prosit-dostup.png')
        page.click('#bAsks button')
        answer('Вам открыли доступ')
        files = [n for n in sorted(os.listdir(os.path.join(src, 'b'))) if n != 'otvet.json']
        send('b', files)
        answer(f'документов: {len(files)}')
        press(bot.FILL)
        answer(lambda m: m['file'])
        answer('Документы я забыл')
        answer('создан в Контуре')
        press('Номер поручения: 35\nПодписывает: Петров Пётр Петрович')
        answer('в Контуре обновлён')
        draft, = kontur.live
        say('ЧЕРНОВИК ПО ОФИЦИАЛЬНОЙ СХЕМЕ: ' + ('; '.join(draft['problems']) or 'возражений нет') + '\n')
        with open(f'{out}/Chernovik.xml', 'wb') as f:
            f.write(draft['xml'])
        send('spisok', ['5-dogovor-ru-cn.pdf', '5-list-soglasovaniya.pdf'])
        answer('документов: 2')
        press(bot.LIST)
        row = answer(lambda m: 'Записать в список' in m['buttons'])
        say('СОТРУДНИК: [ Записать в список ]')
        tg.press(who, row, 'Записать в список')
        answer('✅')
        press(bot.GET)
        got = answer(lambda m: m['file'] == 'Список договоров.xlsx')
        assert got['data'] == open(path, 'rb').read()
        page.wait_for_timeout(3500)
        page.screenshot(path=f'{out}/3-bot-rabotaet.png')
        model = page.evaluate('S.model')
        page.click('#bOff')
        page.wait_for_function('!S.bot.on')
        page.click('#quit')
        app.wait(30)
        assert not errors, errors
finally:
    app.kill()
say('модель: ' + model)
with open(f'{out}/perepiska.txt', 'w', encoding='utf-8') as f:
    f.write('\n'.join(log) + '\n')
