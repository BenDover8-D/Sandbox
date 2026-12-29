"""Полный путь на Mac пользователя: поручения из вымышленных документов, пачка, исправление, список договоров, бот. Работает вторая копия установленной программы
со своей пустой папкой данных и ложным Telegram: настройки, список, память и бот человека не трогаются. Модель ИИ берётся та же, что стоит у человека.
Запуск: ".../Поручение экспедитору.app/Contents/Resources/python/bin/python3.12" -B put_na_mac.py ПАПКА_ДЛЯ_РЕЗУЛЬТАТА [комплекты через запятую] [поручения,пачка,правка,договор,бот,поиск]"""
import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.environ.get('PROGRAMMA') or os.path.expanduser('~/Applications/Поручение экспедитору.app/Contents/Resources')
MINE = os.environ.get('MOI_DANNYE') or os.path.expanduser('~/Library/Application Support/Poruchenie')
sys.path[:0] = [os.path.join(APP, 'app'), os.path.join(HERE, 'tools')]
import lozhnyj_telegram  # noqa: E402
from fields import FIELDS  # noqa: E402
from proverka import mark  # noqa: E402

out = os.path.abspath(os.path.expanduser(sys.argv[1]))
sets = (sys.argv[2] if len(sys.argv) > 2 else 'r1,r2,r3,r4').split(',')
parts = (sys.argv[3] if len(sys.argv) > 3 else 'поручения,партнёр,пачка,правка,договор,бот').split(',')
os.makedirs(out, exist_ok=True)
look = lambda: {n: (s.st_size, s.st_mtime) for n in os.listdir(MINE) if n not in ('models', 'ii.log') and (s := os.stat(os.path.join(MINE, n)))}
before = look()
data = tempfile.mkdtemp(prefix='poruchenie-proverka-')
os.symlink(os.path.join(MINE, 'models'), os.path.join(data, 'models'))
tg, who = lozhnyj_telegram.Telegram(), 111111
app = subprocess.Popen([sys.executable, '-B', os.path.join(APP, 'app', 'main.py'), '--no-browser'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       env={**os.environ, 'PORUCHENIE_DATA': data, 'TELEGRAM_API': tg.url, 'KONTUR_API': 'http://127.0.0.1:9', 'KONTUR_LOGIN': 'http://127.0.0.1:9'})
run = os.path.join(data, 'zapushcheno.json')
problems = []


def check(ok, text):
    print(('ДА   ' if ok else 'НЕТ  ') + text, flush=True)
    if not ok:
        problems.append(text)


def call(method, path, body=None, name='', order=''):
    c = http.client.HTTPConnection('127.0.0.1', url.port, timeout=600)
    raw = body if isinstance(body, bytes) else json.dumps(body or {}).encode()
    c.request(method, path, raw if method == 'POST' else None, {'Cookie': cookie, 'X-Poruchenie': '1', 'X-Name': urllib.parse.quote(name), 'X-Order': order})
    r = c.getresponse()
    return r.status, r.read()


state = lambda order='': json.loads(call('GET', '/api/state' + (f'?o={order}' if order else ''))[1])
files = lambda s: [n for n in sorted(os.listdir(os.path.join(HERE, 'primer', 'ekzamen', s))) if n != 'otvet.json']
want = lambda s: json.load(open(os.path.join(HERE, 'primer', 'ekzamen', s, 'otvet.json'), encoding='utf-8'))
raw = lambda s, n: open(os.path.join(HERE, 'primer', 'ekzamen', s, n), 'rb').read()


def load(*names):
    call('POST', '/api/reset')
    for s in names:
        for n in files(s):
            status, body = call('POST', '/api/file', raw(s, n), n)
            check(status == 200, f'прочитан файл «{n}»' + ('' if status == 200 else ': ' + body.decode()))


def fill():
    t = time.time()
    status, body = call('POST', '/api/fill')
    assert status == 200, body.decode()
    while (s := state())['job']:
        time.sleep(1)
    assert s['result'] or s['orders'], s['error']
    return s, time.time() - t


def show(name, fields, seconds=None):
    marks = mark(want(name), fields)
    good, bad = sum(m[2] == 'верно' for m in marks), [m for m in marks if m[2] != 'верно']
    print(f'     {name}: верно {good} из {len(marks)}' + (f', {seconds:.0f} с' if seconds else ''), flush=True)
    for k, _, result, value, flagged in bad:
        print(f'       {result}{", помечено" if flagged else ", НЕ помечено"}: {FIELDS[k][1]} = {value[:90]!r}')
    return good, len(marks), sum(bool(m[3]) and not m[4] for m in bad)


def give(folder, name, fields, containers, remarks):
    values = {k: f['value'] for k, f in fields.items()}
    status, x = call('POST', '/api/excel', {'values': values, 'containers': containers, 'remarks': remarks})
    check(status == 200 and x[:2] == b'PK', f'{name}: файл Excel')
    with open(os.path.join(folder, 'Поручение.xlsx'), 'wb') as f:
        f.write(x)
    status, x = call('POST', '/api/xml', {'values': {**values, 'number': values['number'] or '1'}, 'containers': containers, 'signer': 'Примеров Пример Примерович', 'transport': '4'})
    r = json.loads(x)
    check(status == 200 and bool(r.get('xml')), f'{name}: файл XML для Контура' + ('' if r.get('xml') else f', не хватает: {json.dumps({k: v for k, v in r.items() if k != "xml"}, ensure_ascii=False)[:300]}'))
    if r.get('xml'):
        with open(os.path.join(folder, 'Поручение для Контура.xml'), 'w', encoding='windows-1251', errors='replace') as f:
            f.write(r['xml'])


try:
    t = time.time()
    while not os.path.exists(run):
        assert app.poll() is None and time.time() - t < 60, 'вторая копия не запустилась'
        time.sleep(0.2)
    url = urllib.parse.urlsplit(json.load(open(run))['url'])
    cookie = f'k{url.port}={urllib.parse.parse_qs(url.query)["k"][0]}'
    s = state()
    print(f'версия программы {s["version"]}, модель {s["model"]}, документов у второй копии {len(s["docs"])}, поручений в её памяти {s["memory"]["orders"]}')
    assert s['data'] == data and not s['memory']['orders'] and not s['bot']['people'], 'вторая копия смотрит не в свою папку'
    call('POST', '/api/company', {'company': want(sets[0])['company']})

    if 'поручения' in parts:
        print('\nПОРУЧЕНИЯ ПО ОДНОМУ')
        total = [0, 0, 0]
        for name in sets:
            folder = os.path.join(out, f'Поручение {name}')
            shutil.rmtree(folder, ignore_errors=True)
            shutil.copytree(os.path.join(HERE, 'primer', 'ekzamen', name), os.path.join(folder, 'Документы'), ignore=shutil.ignore_patterns('otvet.json'))
            load(name)
            s, seconds = fill()
            total = [a + b for a, b in zip(total, show(name, s['result']['fields'], seconds))]
            give(folder, name, s['result']['fields'], s['result']['containers'], s['result']['remarks'])
            call('POST', '/api/memory/clear')  # иначе следующее поручение получит номер по порядку, а в ответах номера нет
        print(f'ИТОГ: верно {total[0]} полей из {total[1]} ({100 * total[0] / total[1]:.1f}%), ошибок без пометки {total[2]}')

    if 'партнёр' in parts:
        print('\nЗАКАЗЧИК ПАРТНЁР, ЭКСПЕДИТОР МЫ')  # те же документы глазами экспедитора: поручение должно выйти то же самое
        for name, us in {'r1': 'АО «Магистраль-Тест»', 'r2': 'АО «ВостокКонтейнер Демо»'}.items():
            call('POST', '/api/company', {'company': us})
            load(name)
            s, seconds = fill()
            check(bool(s['result'] and s['result']['partner'] and 'Наша Логистика' in s['result']['partner']), f'{name}: заказчик определён сам: {s["result"] and s["result"]["partner"]}')
            show(name, s['result']['fields'], seconds)
            print('     вопросы:', *(q['text'][:110] for q in s['asks']), sep='\n       ')
            values = {k: f['value'] for k, f in s['result']['fields'].items()}
            r = json.loads(call('POST', '/api/xml', {'order': s['open'], 'values': {**values, 'number': values['number'] or '1'}, 'containers': s['result']['containers'], 'signer': '', 'transport': '4'})[1])
            check(bool(r['xml']), f'{name}: файл XML для партнёра' + ('' if r['xml'] else f', не хватает: {r["stop"]}'))
            call('POST', '/api/memory/clear')
        call('POST', '/api/company', {'company': want(sets[0])['company']})

    if 'пачка' in parts:
        print('\nДВЕ ПЕРЕВОЗКИ ОДНОЙ ПАЧКОЙ')
        load(sets[0], sets[-1])
        s, seconds = fill()
        check(len(s['orders']) == 2, f'программа сама разложила документы на 2 поручения, вышло {len(s["orders"]) or 1}, {seconds:.0f} с')
        for o in s['orders']:
            fields = state(o['id'])['result']['fields']
            show(max((sets[0], sets[-1]), key=lambda n: sum(m[2] == 'верно' for m in mark(want(n), fields))), fields)

    if 'правка' in parts:
        print('\nПАМЯТЬ О ПРАВКЕ')
        load(sets[0])
        s, _ = fill()
        values = {k: f['value'] for k, f in s['result']['fields'].items()}
        right = values['sender_address'] + ', склад 4'
        call('POST', '/api/issue', {'order': s['open'], 'values': {**values, 'number': '901', 'sender_address': right}, 'containers': s['result']['containers'], 'remarks': []})
        load(sets[0])
        s, _ = fill()
        f = s['result']['fields']['sender_address']
        check(f['value'] == right and f['status'] != 'ok', f'исправленный адрес отправителя подставлен в следующий раз с пометкой «{f["note"]}»')

    if 'договор' in parts:
        print('\nСПИСОК ДОГОВОРОВ')
        P, book = os.path.join(HERE, 'primer', 'spisok'), os.path.join(out, 'Список договоров.xlsx')
        shutil.copyfile(os.path.join(P, 'Список договоров.xlsx'), book)
        assert call('POST', '/api/list/path', {'path': book})[0] == 200
        t = time.time()
        for n in ('1-dogovor.docx', '1-list-soglasovaniya.pdf'):
            check(call('POST', '/api/list/add', open(os.path.join(P, n), 'rb').read(), n)[0] == 200, f'принят файл {n}')
        while (x := state()['list'])['now']:
            time.sleep(1)
        true = json.load(open(os.path.join(P, 'otvet.json'), encoding='utf-8'))['contracts']['1-dogovor.docx']
        for i in x['items']:
            bad = {k: i['found'][k]['value'] for k, v in true.items() if i['found'][k]['value'] != v}
            check(not bad, f'строка договора за {time.time() - t:.0f} с, отличий {len(bad)} {json.dumps(bad, ensure_ascii=False) if bad else ""}')
            status, body = call('POST', '/api/list/write', {'id': i['id'], 'row': i['row'], 'values': {k: f['value'] for k, f in i['found'].items()}, 'seen': x['rows'].get(str(i['row'])), 'force': False})
            check(status == 200, 'строка записана в «Список договоров»' + ('' if status == 200 else ': ' + body.decode()))

    if 'поиск' in parts:
        print('\nПОИСК ДОКУМЕНТОВ (фирмы и просьбы, которых не было при настройке)')
        import arhiv
        docs, share, by = [*arhiv.corpus(7, firms=[*arhiv.NEW, *arhiv.LATE]), *arhiv.chinese(3, start=100000)], os.path.join(data, 'arhiv'), {}
        for d in docs:
            path = os.path.join(share, *d['path'].split('/')) + '.txt'
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8') as f:
                f.write(d['text'])
            by[os.path.relpath(os.path.dirname(path), share)] = d
        call('POST', '/api/find/add', {'path': share})
        t = time.time()
        while (f := state()['find'])['read'] < len(docs) and time.time() - t < 300:
            time.sleep(0.5)
        check(f['read'] == len(docs), f'прочитано документов: {f["read"]} из {len(docs)} за {time.time() - t:.0f} с')
        for title, asks in (('прежние просьбы', arhiv.ASKS), ('новые просьбы', [(q, k, f + len(arhiv.NEW)) for q, k, f in arhiv.LATE_ASKS]),
                            ('китайские документы', [(q, k, f + 100) for q, k, f in arhiv.CHINESE_ASKS])):
            words = ai = 0
            for query, kind, firm in asks:
                right = lambda x: (d := by[os.path.relpath(x['folder'], share)])['kind'] == kind and d['firm'] == firm
                t = time.time()
                call('POST', '/api/find', {'query': query})
                j = state()['find']['job']
                first, quick = bool(j['results']) and right(j['results'][0]), time.time() - t
                while (j := state()['find']['job'])['stage']:
                    time.sleep(0.3)
                top = bool(j['results']) and right(j['results'][0])
                words, ai = words + first, ai + top
                print(f'  {query}: словами {"да" if first else "нет"} ({quick:.1f} с), с ИИ {"да" if top else "НЕТ"} ({time.time() - t:.0f} с). {j["why"] or j["error"]}', flush=True)
            check(ai >= words, f'{title}, первым показан нужный документ: словами {words} из {len(asks)}, с ИИ {ai} из {len(asks)}')

    if 'правки' in parts:
        print('\nСПИСОК ДОГОВОРОВ В БОТЕ: замечания словами и исправленный файл')
        import bot
        P, book = os.path.join(HERE, 'primer', 'spisok'), os.path.join(out, 'Список договоров для бота.xlsx')
        shutil.copyfile(os.path.join(P, 'Список договоров.xlsx'), book)
        assert call('POST', '/api/list/path', {'path': book})[0] == 200
        assert call('POST', '/api/bot/on', {'token': tg.token})[0] == 200
        if not state()['bot']['people']:
            tg.write(who, '/start')
            t = time.time()
            while not state()['bot']['asks'] and time.time() - t < 30:
                time.sleep(0.5)
            call('POST', '/api/bot/allow', {'id': who, 'name': 'Сотрудник', 'role': 'admin'})
        for n in ('1-list-soglasovaniya.pdf', '1-dogovor.docx'):
            tg.write(who, file=(n, open(os.path.join(P, n), 'rb').read()), group='s1')
        tg.wait(who, 'документов: 2', 120)
        t = time.time()
        tg.write(who, bot.LIST)
        m = tg.wait(who, lambda m: 'Записать в список' in m['buttons'], 300)
        check(sum('Записать в список' in x['buttons'] for x in tg.sent) == 1 and 'Магистраль-Тест' in m['text'] and 'согласован' in m['text'], f'договор и лист согласования стали одной строкой за {time.time() - t:.0f} с')
        tg.press(who, m, 'Записать в список')
        tg.wait(who, '✅ Добавлена строка № 6', 60)
        for words, want in (('у контейнер-пробы дата договора 10.09.2026, и её уже согласовали', '→ «10.09.2026»'), ('срок в 6 строке до 31.12.2028', '→ «до 31.12.2028»'), ('Убери 3 строку и заполни 6 полностью', 'строка № 3 удалена')):
            t = time.time()
            tg.sent.clear()
            tg.write(who, words)
            r = tg.wait(who, lambda x: any(s in x['text'] for s in ('Извините', 'Не понял', 'Не смог', 'уточнение')), 300)
            check(want in r['text'], f'замечание «{words}» выполнено за {time.time() - t:.0f} с' if want in r['text'] else f'замечание «{words}» не понято: {r["text"][:300]}')
        tg.wait(who, 'Договоров в списке: 5', 60)
        tg.write(who, file=('Список договоров.xlsx', open(os.path.join(P, 'Список договоров.xlsx'), 'rb').read()))
        tg.press(who, tg.wait(who, 'Поставить его вместо текущего?', 60), 'Поставить вместо текущего')
        tg.wait(who, 'теперь это и есть список', 60)
        check(open(book, 'rb').read() == open(os.path.join(P, 'Список договоров.xlsx'), 'rb').read(), 'присланный файл стал текущим списком')

    if 'бот' in parts:
        print('\nБОТ (Telegram ложный, на этом компьютере)')
        import bot
        call('POST', '/api/reset')
        status, body = call('POST', '/api/bot/on', {'token': tg.token})
        check(status == 200, 'бот включился' + ('' if status == 200 else ': ' + body.decode()))
        tg.write(who, '/start')
        t = time.time()
        while not state()['bot']['asks'] and time.time() - t < 30:
            time.sleep(0.5)
        check(bool(state()['bot']['asks']), 'незнакомый человек попросил доступ')
        call('POST', '/api/bot/allow', {'id': who, 'name': 'Сотрудник', 'role': 'admin'})
        name = sets[1 % len(sets)]
        for n in files(name):
            tg.write(who, file=(n, raw(name, n)), group='g1')
        tg.wait(who, f'документов: {len(files(name))}', 120)
        t = time.time()
        tg.write(who, bot.FILL)
        m = tg.wait(who, lambda m: m['file'] and m['file'].endswith('.xlsx'), 1200)
        check(m['data'][:2] == b'PK', f'бот прислал заполненное поручение за {time.time() - t:.0f} с')
        with open(os.path.join(out, 'Поручение от бота.xlsx'), 'wb') as f:
            f.write(m['data'])
        for words, want in (('вес брутто неправильный, должно быть 64 680 кг', '→ 64680'), ('мест 77, а не столько', '→ 77')):  # замечания своими словами
            t = time.time()
            tg.sent.clear()
            tg.write(who, words, reply=m['id'])
            r = tg.wait(who, lambda x: any(s in x['text'] for s in ('Извините', 'Не понял', 'Не смог', 'Каким должно быть')), 300)
            check(want in r['text'], f'замечание «{words}» понято за {time.time() - t:.0f} с' if want in r['text'] else f'замечание «{words}» не понято: {r["text"][:200]}')
            if want in r['text']:
                check(tg.wait(who, lambda x: (x['file'] or '').endswith('.xlsx'), 60)['data'][:2] == b'PK', 'бот прислал исправленное поручение')
        check(state()['memory']['orders'] >= 1 and state()['memory']['fixes'] >= 1, 'бот запомнил замечания')
        tg.write(who, bot.RESET)
        tg.wait(who, 'Забыл всё')
        tg.sent.clear()
        for n in files(name):
            tg.write(who, file=(n, raw(name, n)), group='g2')
        tg.wait(who, f'документов: {len(files(name))}', 120)
        t, asked = time.time(), []
        tg.write(who, bot.PARTNER)
        while time.time() - t < 1200 and not any((m['file'] or '').endswith('.xml') for m in tg.sent):
            time.sleep(0.5)
            if ask := next((m for m in list(tg.sent) if any(v.startswith('q:') for v in m['buttons'].values()) and m['id'] not in asked), None):
                asked.append(ask['id'])
                word = 'Номер поручения: 12' if 'номер поручения' in ask['text'] else 'Дата поручения: 02.03.2028' if 'дата поручения' in ask['text'] else ''
                tg.write(who, word) if word else tg.press(who, ask, next(iter(ask['buttons'])))
            if any(m['text'].startswith('Не хватает') or 'Не хватает:' in m['text'] for m in tg.sent):
                break
        m = next((m for m in tg.sent if (m['file'] or '').endswith('.xml')), None)
        check(bool(m), f'бот прислал XML для партнёра за {time.time() - t:.0f} с, вопросов задал {len(asked)}' if m else 'бот не прислал XML для партнёра: ' + tg.sent[-1]['text'][:300])
        if m:
            with open(os.path.join(out, 'XML для партнёра от бота.xml'), 'wb') as f:
                f.write(m['data'])
        if 'поиск' in parts:
            call('POST', '/api/find/share', {'path': share, 'role': 'lawyer', 'on': True})
            tg.write(who, bot.STAFF)
            tg.wait(who, 'Сотрудники.', 30)
            other = 222222
            tg.write(other, '/start')
            t = time.time()
            while not state()['bot']['asks'] and time.time() - t < 30:
                time.sleep(0.5)
            tg.write(who, bot.STAFF)
            menu = tg.wait(who, '🆕', 30)
            tg.write(who, press=(menu, f'a:{other}:r:lawyer'))
            tg.wait(other, 'какой документ нужен', 30)
            check(True, 'админ впустил юриста кнопкой в боте, юристу включён только поиск')
            tg.write(other, bot.FILL)
            tg.wait(other, bot.CLOSED['order'], 30)
            may = lambda: next(x['may'] for x in state()['bot']['people'] if x['id'] == other)
            for on in (1, 0):
                tg.write(who, press=(menu, f'a:{other}:f:order:{on}'))
                t = time.time()
                while ('order' in may()) != bool(on) and time.time() - t < 30:
                    time.sleep(0.2)
            check(may() == ['find'], 'админ включил и снова выключил юристу поручения')
            admin, who = who, other
            tg.sent[:] = [menu]
            tg.write(who, 'последний акт от золотого колоса')
            found = tg.wait(who, 'Вот что нашлось', 60)
            tg.press(who, found, '1')
            m = tg.wait(who, lambda m: m['file'], 60)
            d = max((d for d in docs if d['kind'] == 'акт' and d['firm'] == 5), key=lambda d: d['m'])
            check(m['data'].decode() == d['text'], 'бот нашёл последний акт и прислал файл')
            tg.write(who, bot.GET)
            time.sleep(2)
            check(len([m for m in tg.sent if m['file']]) == 1, 'список договоров юристу бот не прислал')
            tg.write(admin, press=(menu, f'a:{other}:f:find:0'))
            time.sleep(2)
            tg.write(who, 'акт от золотого колоса')
            tg.wait(who, 'ничего не включено', 30)
            check(True, 'админ выключил поиск, и он перестал работать сразу')
        call('POST', '/api/bot/off', {'forget': True})
finally:
    if os.path.exists(run):
        try:
            call('POST', '/api/quit')
        except (OSError, NameError):
            pass
    try:
        app.wait(30)
    except subprocess.TimeoutExpired:
        app.kill()
    shutil.rmtree(data, ignore_errors=True)  # папка models в ней только ссылка: сама модель остаётся
    changed = [n for n in before.keys() | look().keys() if before.get(n) != look().get(n)]
    print()
    check(not changed, 'данные человека в программе не изменились' if not changed else f'в папке программы за это время изменилось файлов: {len(changed)} (человек или бот могли работать)')
print('\nВСЁ РАБОТАЕТ' if not problems else f'\nНЕ ПРОШЛО: {len(problems)}')
