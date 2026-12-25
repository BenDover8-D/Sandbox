"""Проверка ИИ на вымышленных комплектах: сколько полей поручения он заполняет верно. Комплекты с ответами лежат в proverka.json, настоящих документов там нет.
Этим же счётом пользуется экзамен tools/ekzamen.py."""
import json
import os
import re
import threading
import time

import check
import llm
import um

FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'proverka.json')


def right(spec, value):
    """spec: k (откуда ответ: документ, додумать, память, пусто), est (одно из значений), slova (все слова, «а|б» значит любое), net (этих слов быть не должно), ot/do (дата в промежутке)."""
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


class Exam:
    """Проверка того ИИ, который сейчас читает документы. Идёт в очереди с остальными, её можно остановить."""

    def __init__(self, engine):
        with open(FILE, encoding='utf-8') as f:
            self.sets, self.known, self.blank = (lambda x: (x['komplekty'], x['bylo'], x['bez_ii']))(json.load(f))
        self.engine, self.now, self.result, self.error, self.cancel = engine, None, None, '', False

    def state(self):
        return {'now': self.now, 'result': self.result, 'error': self.error, 'sets': len(self.sets)}

    def start(self):
        model = self.engine.model()
        if model and not self.now:
            self.now, self.result, self.error, self.cancel = {'part': 0, 'stage': ''}, None, '', False
            threading.Thread(target=self._run, args=({**model, 'strict': True},), daemon=True).start()

    def _run(self, model):
        marks, started = [], time.time()
        try:
            for i, s in enumerate(self.sets):
                progress = lambda stage, share, i=i: self.now.update(stage=f'Поручение {i + 1} из {len(self.sets)}: {stage}', part=round((i + share) / len(self.sets), 3))
                found = um.fill(self.engine, model, [tuple(d) for d in s['docs']], s['company'], progress, lambda: self.cancel, past=s['pamyat'])['fields']
                marks += [(*m, i + 1) for m in mark(s, found)]
            good = sum(m[2] == 'верно' for m in marks)
            percent = round(100 * good / len(marks))
            self.result = {'title': model['title'], 'right': good, 'of': len(marks), 'percent': percent, 'known': self.known, 'blank': self.blank, 'fit': percent >= min(k['percent'] for k in self.known) - 3, 'seconds': round((time.time() - started) / len(self.sets)),
                           'silent': sum(m[2] in ('ошибка', 'выдумка') and not m[4] for m in marks), 'wrong': [{'order': n, 'key': k, 'value': v[:80]} for k, _, r, v, _, n in marks if r != 'верно']}
        except llm.AIError as e:
            self.error = '' if self.cancel else str(e)
        except Exception as e:
            self.error = f'Внутренняя ошибка: {type(e).__name__}.'
        finally:
            self.now = None
