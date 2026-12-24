"""Экзамен ИИ на вымышленных комплектах: сколько полей поручения верны, сколько пусты, сколько выдуманы и сколько ошибок программа не пометила.
Запуск: ekzamen.py МОДЕЛЬ КОМПЛЕКТ [КОМПЛЕКТ …], например ekzamen.py 4b n1 k1 b. Строки с «##» это ответы целиком: по ним счёт повторяется без ИИ командой ekzamen.py --log ФАЙЛ."""
import json
import os
import re
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'app'))
import check  # noqa: E402
import llm  # noqa: E402
import reader  # noqa: E402
from fields import DATES, DIGITS, FIELDS, NUMBERS  # noqa: E402

PRIMER = os.path.join(ROOT, 'primer')
OTHERS = {'9b': 'unsloth/Qwen3.5-9B-GGUF/Qwen3.5-9B-Q4_K_M.gguf'}  # модели только для сравнения, в программе их нет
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
            docs.append((n, reader.read(n, f.read())[0]))
    return want, docs


def right(spec, value):
    if spec['k'] == 'пусто':
        return not value
    if not value:
        return False
    if 'ot' in spec:
        d = check.to_date(value)
        return bool(d) and check.to_date(spec['ot']) <= d <= check.to_date(spec['do'])
    if 'est' in spec:
        same = lambda s: check.COUNTRIES.get(s.lower(), s.lower())
        return same(value) in map(same, spec['est'])
    v = check.squash(value)
    return all(any(x in v for x in w.split('|')) for w in spec['slova']) and not any(x in v for x in spec.get('net', ()))


def mark(want, found):
    """[(поле, откуда ответ, итог, значение, помечено ли)]: верно, пусто, ошибка, выдумка"""
    out = []
    for k, spec in want['fields'].items():
        value, status = found[k]['value'], found[k]['status']
        if spec['k'] == 'не важно' or k == 'date' and spec['k'] == 'пусто' and status != 'ok':  # сегодняшняя дата с пометкой не ошибка
            continue
        good = right(spec, value)
        out.append((k, spec['k'], 'верно' if good else 'выдумка' if spec['k'] == 'пусто' else 'ошибка' if value else 'пусто', value, status != 'ok'))
    return out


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
        everything.setdefault((model, 'контрольные' if name[0] == 'k' else 'для настройки' if name[0] == 'n' else 'прежние a, b, c'), []).extend(marks)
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
    model = {'id': name, 'file': file, 'size': f['size'], 'sha256': f['lfs']['sha256'], 'url': f'https://huggingface.co/{repo}/resolve/{info["sha"]}/{file}'}
    print(json.dumps(model))
    return model


def main():
    if sys.argv[1] == '--log':
        lines = [json.loads(x.split('##', 1)[1]) for p in sys.argv[2:] for x in open(p, encoding='utf-8') if '##{' in x]
        return report([(x['model'], x['set'], x['fields']) for x in lines], quiet='k')
    model = next((m for m in llm.MODELS if m['id'] == sys.argv[1]), None) or other(sys.argv[1])
    model['path'] = os.path.join(llm.models_dir(), model['file'])
    if not os.path.exists(model['path']):
        llm.Download()._fetch(model)
    llm.Engine.threads = lambda self: os.cpu_count()  # здесь машина не общая
    engine, results = llm.Engine(), []
    for name in sys.argv[2:]:
        want, docs = load(name)
        CACHE[name] = (want, None)
        t, more = time.time(), {}
        try:
            try:
                import um
            except ImportError:
                answer = engine.extract(model, docs, want['company'], lambda *a: None, lambda: False)
                r = check.order(answer, docs)
            else:
                r = um.fill(engine, model, docs, want['company'], lambda *a: None, lambda: False, past=want.get('pamyat', []), log=more)
                answer = more.pop('answer', {})
        except llm.AIError as e:
            print(f'{name}: {e}')
            continue
        seconds = round(time.time() - t)
        print('##' + json.dumps({'model': model['id'], 'set': name, 'seconds': seconds, 'answer': answer, 'fields': r['fields'], 'remarks': r['remarks'], **more}, ensure_ascii=False), flush=True)
        print(f'{model["id"]} {name}: {seconds} с', flush=True)
        results.append((model['id'], name, r['fields']))
    engine.stop()
    report(results, quiet='k')


if __name__ == '__main__':
    main()
