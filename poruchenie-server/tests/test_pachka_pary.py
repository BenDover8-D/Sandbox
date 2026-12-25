"""Документы двух перевозок одной пачкой: письма из pisma.json по два. Каждое письмо должно попасть в своё поручение, а документы одной перевозки не должны делиться на два."""
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'app'))
import pachka
import uliki

with open(os.path.join(os.path.dirname(__file__), 'pisma.json'), encoding='utf-8') as f:
    LETTERS = [(name, [tuple(x) for x in docs]) for name, (docs, _) in json.load(f).items()]
US = 'ООО «Наша Логистика Тест», ИНН 9900001010'
STEPS = 5, 17


@pytest.fixture(autouse=True)
def words(monkeypatch):
    """Слова «Тест» и «Demo» стоят во всех вымышленных документах, в настоящих их нет."""
    monkeypatch.setattr(pachka, 'DULL', pachka.DULL | {pachka.stem(x) for x in 'demo test тест тестов тестовая тестовый sample пробный пробная'.split()})


def lay(docs):
    return pachka.split([{'name': n, 'folder': '', 'text': t, 'past': None} for n, t in docs], US)


def numbers(docs):
    return {x for _, t in docs for x in re.findall(r'[A-Z]{4}\d{7}', t)}


@pytest.mark.parametrize('name, docs', LETTERS, ids=[n for n, _ in LETTERS])
def test_one_shipment_stays_whole(name, docs):
    assert len(lay(docs)['units']) == 1


@pytest.mark.parametrize('at', range(len(LETTERS)), ids=[n for n, _ in LETTERS])
@pytest.mark.parametrize('step', STEPS)
def test_two_shipments(at, step):
    (first, one), (second, two) = LETTERS[at], LETTERS[(at * step + 5) % len(LETTERS)]
    if first == second or numbers(one) & numbers(two):  # один и тот же контейнер в двух перевозках сразу не едет, это совпадение вымышленных номеров
        return
    docs = [(f'{side} {n}', t) for side, x in (('А', one), ('Б', two)) for n, t in x]
    own = [n for n, t in docs if pachka.kind(uliki.tidy(n, t), n) != 'договор']  # договоры и приложения могут быть общими
    plan = lay(docs)
    units = [{n[0] for n, _ in u['docs'] if n in own} for u in plan['units']]
    assert not [x for x in units if len(x) > 1], 'документы двух перевозок попали в одно поручение'
    assert plan['loose'] or sorted(''.join(x) for x in units) == ['А', 'Б'], 'перевозка пропала или разделилась'
