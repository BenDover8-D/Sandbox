"""Собирает app/proverka.json: вымышленные комплекты, на которых программа сама проверяет подключённый ИИ, и результаты известных моделей на них.
Комплекты берите такие, где без ИИ программа справляется плохо, а с хорошим ИИ полностью: иначе проверка ничего не скажет об ИИ.
Запуск: make_proverka.py u2 u8 u10 --log ЖУРНАЛЫ_ЭКЗАМЕНА"""
import json
import os
import sys

sys.argv, given = sys.argv[:1], sys.argv[1:]
import ekzamen  # noqa: E402
import um  # noqa: E402
from proverka import FILE, mark  # noqa: E402

names, logs = given[:given.index('--log')], given[given.index('--log') + 1:]
sets = []
for n in names:
    want, docs = ekzamen.load(n)
    sets.append({'name': n, 'company': want['company'], 'docs': docs, 'pamyat': want.get('pamyat', []), 'fields': want['fields']})
said = [json.loads(x.split('##', 1)[1]) for p in logs for x in open(p, encoding='utf-8') if '##{' in x]


def percent(answers):
    """Сколько процентов полей верны, если сохранённые ответы ИИ пройдут через нынешние правила."""
    marks = [m for s in sets for x in [answers(s['name'])] for m in mark(s, um.rules(x.get('answer', {}), s['docs'], s['company'], s['pamyat'], x.get('second'))['fields'])]
    return round(100 * sum(m[2] == 'верно' for m in marks) / len(marks))


known = [{'id': id, 'title': title, 'percent': percent(lambda name: next(x for x in said if id in x['model'] and 'пачк' not in x['model'] and x['set'] == name))}
         for id, title in (('4b', 'малая модель Qwen3.5 4B'), ('35b', 'большая модель Qwen3.6 35B'), ('Qwen4', 'Qwen 4'))]
blank = percent(lambda name: {})
with open(FILE, 'w', encoding='utf-8') as f:
    json.dump({'komplekty': sets, 'bylo': known, 'bez_ii': blank}, f, ensure_ascii=False, indent=1)
print(known, 'без ИИ', blank, os.path.getsize(FILE), 'байт')
