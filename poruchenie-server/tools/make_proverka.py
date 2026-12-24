"""Собирает app/proverka.json: вымышленные комплекты, на которых программа сама проверяет подключённый ИИ, и результаты известных моделей на них.
Запуск: make_proverka.py z1 z4 z6 --log ЖУРНАЛЫ_ЭКЗАМЕНА"""
import json
import os
import sys

sys.argv, given = sys.argv[:1], sys.argv[1:]
import ekzamen  # noqa: E402
from proverka import FILE, mark  # noqa: E402

names, logs = given[:given.index('--log')], given[given.index('--log') + 1:]
sets = []
for n in names:
    want, docs = ekzamen.load(n)
    sets.append({'name': n, 'company': want['company'], 'docs': docs, 'pamyat': want.get('pamyat', []), 'fields': want['fields']})
said = [json.loads(x.split('##', 1)[1]) for p in logs for x in open(p, encoding='utf-8') if '##{' in x]
known = []
for id, title in (('4b', 'малая модель Qwen3.5 4B'), ('35b', 'большая модель Qwen3.6 35B')):
    marks = [m for s in sets for m in mark(s, next(x['fields'] for x in said if (x['model'], x['set']) == (id, s['name'])))]
    known.append({'id': id, 'title': title, 'percent': round(100 * sum(m[2] == 'верно' for m in marks) / len(marks))})
with open(FILE, 'w', encoding='utf-8') as f:
    json.dump({'komplekty': sets, 'bylo': known}, f, ensure_ascii=False, indent=1)
print(known, os.path.getsize(FILE), 'байт')
