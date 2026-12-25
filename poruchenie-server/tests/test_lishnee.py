"""Посторонняя фраза в письме: телефон, штраф, прошлая отправка, чужая заявка, цена конкурента. Верный ответ ИИ от неё меняться не должен.
Здесь каждая фраза стоит в нескольких письмах из pisma.json, а все 96 фраз во всех письмах это около двадцати минут счёта."""
import json
import os
import re
from datetime import datetime, timedelta

import pytest

from test_app import ROOT  # noqa: F401
import uliki
import um
from check import squash

HERE = os.path.dirname(__file__)
US = 'ООО «Наша Логистика Тест», ИНН 9900001010'
with open(os.path.join(HERE, 'lishnee.json'), encoding='utf-8') as f:
    PHRASES = json.load(f)
with open(os.path.join(HERE, 'pisma.json'), encoding='utf-8') as f:
    LETTERS = [(name, [tuple(x) for x in docs], answer) for name, (docs, answer) in json.load(f).items() if any(not uliki.deal(t) for _, t in docs)]
CASES = [(phrase, *LETTERS[(i * 7 + j * 19) % len(LETTERS)]) for i, phrase in enumerate(PHRASES) for j in range(3)]
MONTHS = 'января февраля марта апреля мая июня июля августа сентября октября ноября декабря'.split()


def dated(phrase, answer):
    """«{-3}» это дата за три дня до погрузки, «{+14с}» две недели спустя словами"""
    ready = datetime.strptime(next((answer[k] for k in ('ready_from', 'ready_to') if answer.get(k)), '15.06.2027'), '%d.%m.%Y')
    show = lambda d, words: f'{d.day} {MONTHS[d.month - 1]}' if words else f'{d:%d.%m.%Y}'
    return re.sub(r'\{([+-]?\d+)(с?)\}', lambda m: show(ready + timedelta(int(m[1])), m[2]), phrase)


def agree(key, a, b):
    return a == b if key in ('rate', 'places', 'net_kg', 'gross_kg', 'containers', 'tare_kg') else squash(b) in squash(a) or bool(squash(a)) and squash(a) in squash(b)


@pytest.mark.parametrize('phrase, name, docs, answer', CASES, ids=[f'{i}' for i in range(len(CASES))])
def test_other_words_change_nothing(phrase, name, docs, answer):
    at = next(i for i, (_, t) in enumerate(docs) if not uliki.deal(t))
    lines = docs[at][1].rstrip('\n').split('\n')
    end = next((i for i, x in enumerate(lines) if i and x.lstrip().startswith('>')), len(lines))  # перед цитатами прежних писем
    more = [*docs[:at], (docs[at][0], '\n'.join([*lines[:end], dated(phrase, answer), *lines[end:]])), *docs[at + 1:]]
    fields = um.rules(dict(answer), more, US, [], None)['fields']
    assert {k: fields[k]['value'] for k, v in answer.items() if not agree(k, fields[k]['value'], v)} == {}, f'{name}: {phrase}'


@pytest.mark.parametrize('text, left', [
    ('Груз: плита, 3 контейнера. Предыдущая отправка: 4 контейнера, 88 мест.', 'Груз: плита, 3 контейнера.'), ('Просим 3 контейнера. В следующем месяце планируем ещё 5 контейнеров.', 'Просим 3 контейнера.'),
    ('Груз готов 12.02.2027. Следующая партия будет готова 30.03.2027.', 'Груз готов 12.02.2027.'), ('Last shipment was 4 containers. Now we need 2 x 40HC.', 'Now we need 2 x 40HC.'),
    ('Прошу не путать с заявкой № 118 на 7 контейнеров.', ''), ('Всего в этом году отгрузили 120 контейнеров.', ''), ('Параллельно везём ещё 2 контейнера другим экспедитором.', ''),
    *((x, x) for x in ('Везём то же самое. В прошлый раз было 4 контейнера, 88 мест.', 'В прошлый раз отправляли 4 контейнера, а теперь нужно 5.', 'Следующая партия будет готова 30 марта, 4 контейнера.', 'Груз как в прошлый раз, 4 контейнера.',
                       'Прошлая отправка 3 контейнера уехала 5 мая, эта будет готова 12 мая, 2 контейнера.', 'В прошлой заявке ошибка: нетто 52 300 кг.', 'Ожидаем, что груз будет готов 10 мая, позже сообщим ещё точное время.',
                       'В следующем месяце планируем 5 контейнеров мебели, погрузка 10 марта.', 'Отгрузили 3 контейнера, доставка в этом месяце.'))])
def test_only_this_shipment_is_left(text, left):
    assert uliki._alone(text) == left
