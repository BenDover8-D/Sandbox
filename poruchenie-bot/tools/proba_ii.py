"""Проверка настоящего ИИ на вымышленных документах из primer/. Документы вымышленные, поэтому результат можно печатать."""
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import ai  # noqa: E402
import order  # noqa: E402
import reader  # noqa: E402

if not ai.connected():
    print('ИИ не подключён: нет ключа, проверять нечего')
    sys.exit()
P = os.path.join(ROOT, 'primer')
docs = [(n, reader.read(n, open(os.path.join(P, n), 'rb').read())) for n in sorted(os.listdir(P)) if n != 'otvet.json']
want = ai.parse(open(os.path.join(P, 'otvet.json'), encoding='utf-8').read())
start = time.time()
try:
    got = ai.extract(docs)
except ai.AIError as e:
    sys.exit(f'Ошибка ИИ: {e}')
except Exception as e:  # ответ сервиса без ключа и заголовков
    r = getattr(e, 'response', None)
    sys.exit(f'Сбой: {type(e).__name__} {r.status_code if r is not None else ""} {r.text[:500] if r is not None else ""}')
print(f'ответил за {time.time() - start:.0f} с')
same = 0
for k in ai.FIELDS:
    a, b = (x['fields'].get(k, {}).get('value', '') for x in (want, got))
    ok = order.squash(a) == order.squash(b)
    same += ok
    if not ok:
        print(f'{k}: ждали {a!r}, получили {b!r}')
print(f'совпало полей: {same} из {len(ai.FIELDS)}')
print('контейнеры:', json.dumps(got['container_numbers'], ensure_ascii=False), 'ждали', json.dumps(want['container_numbers'], ensure_ascii=False))
print(order.build(got, docs)[2])
