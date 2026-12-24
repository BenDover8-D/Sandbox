"""Прогоняет настоящую модель по вымышленным комплектам. Запуск: proba.py [путь к .gguf]. Без пути берёт установленную модель."""
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.environ.get('PORUCHENIE_APP') or os.path.join(ROOT, 'app'))
import check  # noqa: E402
import llm  # noqa: E402
import reader  # noqa: E402

model = {'title': sys.argv[1], 'path': sys.argv[1]} if len(sys.argv) > 1 else llm.find_model()
engine, worst = llm.Engine(), 1
for s in ('a', 'b'):
    P = os.path.join(ROOT, 'primer', s)
    want = json.load(open(os.path.join(P, 'otvet.json'), encoding='utf-8'))
    docs = [(n, reader.read(n, open(os.path.join(P, n), 'rb').read())[0]) for n in sorted(os.listdir(P)) if n != 'otvet.json']
    marks, t0 = {}, time.time()
    answer = engine.extract(model, docs, want['company'], lambda stage, part: marks.setdefault(stage, time.time() - t0), lambda: False)
    fields = check.fields(answer, docs)
    print(f'== комплект {s}: {time.time() - t0:.0f} с', {k: round(v) for k, v in marks.items()}, 'потоков', engine.threads())
    good = 0
    for k in fields:
        a, b = want['fields'].get(k, ''), fields[k]['value']
        same = check.squash(a) == check.squash(b) or check.COUNTRIES.get(a.lower(), 1) == check.COUNTRIES.get(b.lower(), 2)
        good += same
        if not same:
            print(f'  {k} [{fields[k]["status"]}]: ждали {a!r}, получили {b!r} {fields[k]["note"]}')
    print(f'  совпало {good} из {len(fields)}')
    print('  замечания:', check.other_rates(fields['rate']['value'], docs) + check.remarks({k: f['value'] for k, f in fields.items()}, check.containers(docs)))
    worst = min(worst, good / len(fields))
engine.stop()
sys.exit(worst < 0.7)
