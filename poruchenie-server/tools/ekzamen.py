"""Экзамен ИИ на вымышленных комплектах: сколько полей поручения верны, сколько пусты, сколько выдуманы и сколько ошибок программа не пометила.
Запуск: ekzamen.py МОДЕЛЬ КОМПЛЕКТ [КОМПЛЕКТ …], например ekzamen.py 4b n1 k1 b. Запись n1+n2+k1 это документы трёх комплектов вперемешку: программа сама раскладывает их по перевозкам. Вместо модели можно дать адрес сервера с ИИ, программа подключится к нему так же, как во вкладке «Настройки». Строки с «##» это ответы целиком: по ним счёт повторяется без ИИ командой ekzamen.py --log ФАЙЛ."""
import json
import os
import random
import re
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'app'))
import check  # noqa: E402
import llm  # noqa: E402
import pachka  # noqa: E402
import reader  # noqa: E402
import remote  # noqa: E402
import um  # noqa: E402
from fields import DATES, DIGITS, FIELDS, NUMBERS  # noqa: E402
from proverka import mark  # noqa: E402

PRIMER = os.path.join(ROOT, 'primer')
OTHERS = {  # модели только для сравнения, в программе их нет
    '9b': 'unsloth/Qwen3.5-9B-GGUF/Qwen3.5-9B-Q4_K_M.gguf',
    '4b-q8': 'unsloth/Qwen3.5-4B-GGUF/Qwen3.5-4B-Q8_0.gguf',
    'gemma': 'unsloth/gemma-4-12B-it-qat-GGUF/gemma-4-12B-it-qat-UD-Q4_K_XL.gguf'}
OPEN = ('number', 'date', 'destination', 'gng', 'delivery_from', 'delivery_to', 'sender_inn', 'origin')  # в старых комплектах пусты, но их можно и вывести


def load(name):
    folder = os.path.join(PRIMER, name if os.path.isdir(os.path.join(PRIMER, name)) else os.path.join('ekzamen', name))
    with open(os.path.join(folder, 'otvet.json'), encoding='utf-8') as f:
        want = json.load(f)
    if not isinstance(next(iter(want['fields'].values())), dict):  # комплекты a, b, c: значение целиком
        exact = DATES + NUMBERS + DIGITS + ('empty', 'sender_country', 'receiver_country', 'origin')
        plain = lambda k, v: re.sub(r'^(Казахстан|КНР|Китай|Россия),\s*', '', v) if k.endswith('_address') else v  # страна в поручении стоит отдельно
        want['fields'] = {k: {'k': 'документ', **({'est': [v, *(['Китай'] if name == 'a' and k == 'receiver_country' else [])]} if k in exact else {'slova': [check.squash(plain(k, v))]})} if (v := want['fields'].get(k)) else {'k': 'не важно' if k in OPEN else 'пусто'} for k in FIELDS}
    files = [n for n in sorted(os.listdir(folder)) if n != 'otvet.json']
    docs = []
    for n in files:
        with open(os.path.join(folder, n), 'rb') as f:
            docs += [(title, reader.read(title, got)[0]) for title, got, _ in reader.unpack(n, f.read())[0]]
    return want, docs


def tasks(name):
    """[(подпись, комплект, документы, правильные ответы)]. Из смеси n1+n2 получается столько поручений, сколько перевозок увидела программа."""
    if '+' not in name:
        want, docs = load(name)
        return [('', name, docs, want)]
    docs, owner, wants = [], {}, {}
    for s in name.split('+'):
        wants[s], its = load(s)
        for n, text in its:
            while n in owner:
                n = '(ещё один) ' + n
            owner[n] = s
            docs.append({'name': n, 'folder': '', 'text': text, 'past': None})
    random.Random(0).shuffle(docs)
    plan = pachka.split(docs, wants[s]['company'], past=[p for w in wants.values() for p in w.get('pamyat', [])])
    print(f'{name}: перевозок {len(plan["units"])} из {len(wants)}, вопросов к человеку {len(plan["loose"])}', flush=True)
    return [(' пачкой', owner[u['key']], u['docs'], wants[owner[u['key']]]) for u in plan['units']]


def total(marks):
    n = lambda *w: sum(m[2] in w for m in marks)
    silent = sum(m[2] in ('ошибка', 'выдумка') and not m[4] for m in marks)
    return f'верно {n("верно")} из {len(marks)} ({100 * n("верно") / max(1, len(marks)):.0f}%), пусто {n("пусто")}, ошибок {n("ошибка")}, выдумано {n("выдумка")}, из них без пометки {silent}'


def report(results, quiet=()):
    """results: [(модель, комплект, поля)]. quiet: по этим комплектам только итог, чтобы не подгонять под них правила."""
    everything = {}
    for model, name, found in results:
        want, _ = load(name) if name not in CACHE else CACHE[name]
        CACHE[name] = (want, None)
        marks = mark(want, found)
        everything.setdefault((model, {'n': 'для настройки', 'k': 'разобранные', 'z': 'разобранные', 'v': 'разобранные', 'w': 'разобранные', 'x': 'разобранные', 'y': 'разобранные', 'u': 'разобранные', 't': 'разобранные', 's': 'закрытые'}.get(name[0], 'прежние a, b, c')), []).extend(marks)
        print(f'{model} {name}: {total(marks)}')
        if name[0] not in quiet:
            for k, kind, result, value, flagged in marks:
                if result != 'верно':
                    print(f'    {result}{" (помечено)" if flagged and value else ""} | {kind} | {k} | {value[:110]}')
    for (model, group), marks in sorted(everything.items()):
        print(f'ИТОГ {model}, {group}: {total(marks)}')
        for kind in ('документ', 'додумать', 'память', 'пусто'):
            some = [m for m in marks if m[1] == kind]
            if some:
                print(f'    {kind}: {total(some)}')


CACHE = {}


def other(name):
    repo, _, file = OTHERS[name].rpartition('/')
    with urllib.request.urlopen(f'https://huggingface.co/api/models/{repo}?blobs=true', timeout=60) as r:
        info = json.load(r)
    f = next(x for x in info['siblings'] if x['rfilename'] == file)
    model = {'id': name, 'title': name, 'file': file, 'size': f['size'], 'sha256': f['lfs']['sha256'], 'url': f'https://huggingface.co/{repo}/resolve/{info["sha"]}/{file}'}
    print(json.dumps(model))
    return model


def main():
    if sys.argv[1] == '--log':
        lines = [json.loads(x.split('##', 1)[1]) for p in sys.argv[2:] for x in open(p, encoding='utf-8') if '##{' in x]
        return report([(x['model'], x['set'], x['fields']) for x in lines], quiet='s')
    if far := sys.argv[1].startswith('http'):
        server = remote.Remote()
        server.check(sys.argv[1], '')
        print('связь:', {k: v for k, v in server.trial.items() if k != 'key'}, flush=True)
        server.turn_on()
        engine, model = llm.Engine(server), {**server.card(), 'id': server.now['model'], 'strict': True}
    else:
        model = next((m for m in llm.MODELS if m['id'] == sys.argv[1]), None) or other(sys.argv[1])
        model['path'] = os.path.join(llm.models_dir(), model['file'])
        if not os.path.exists(model['path']):
            llm.Download()._fetch(model)
        llm.Engine.threads = lambda self: os.cpu_count()  # здесь машина не общая
        engine = llm.Engine()
    if sys.argv[2:] == ['замечания']:
        import ekzamen_zamechaniy
        ekzamen_zamechaniy.run(engine, model)
        return engine.stop()
    if sys.argv[2:] == ['список']:
        import ekzamen_spiska
        ekzamen_spiska.run(engine, model)
        return engine.stop()
    results = []
    for how, name, docs, want in (t for x in sys.argv[2:] for t in tasks(x)):
        CACHE[name] = (want, None)
        t, more = time.time(), {}
        try:
            r = um.fill(engine, model, docs, want['company'], lambda *a: None, lambda: False, past=want.get('pamyat', []), log=more)
        except llm.AIError as e:
            print(f'{name}: {e}')
            continue
        seconds = round(time.time() - t)
        text = ''.join(t for _, t in docs)
        if not far:
            c, answer = engine._http('POST', '/tokenize', {'content': text})
            print(f'{name}: знаков {len(text)}, из них цифр {sum(x.isdigit() for x in text)}, токенов {len(json.loads(answer.read())["tokens"])}', flush=True)
            c.close()
        print('##' + json.dumps({'model': model['id'] + how, 'set': name, 'seconds': seconds, 'fields': r['fields'], 'remarks': r['remarks'], **more}, ensure_ascii=False), flush=True)
        print(f'{model["id"]}{how} {name}: {seconds} с', flush=True)
        results.append((model['id'] + how, name, r['fields']))
    engine.stop()
    report(results, quiet='s')


if __name__ == '__main__':
    main()
