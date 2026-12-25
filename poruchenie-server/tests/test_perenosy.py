"""PDF режет предложение на строки там, где кончилась ширина листа. Верные ответы от этого портиться не должны. Все данные вымышленные."""
import json
import os
import sys
import textwrap

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'app'))

import um
import uliki
from check import squash

US = 'ООО «Наша Логистика Тест»'
with open(os.path.join(os.path.dirname(__file__), 'pisma.json'), encoding='utf-8') as f:
    LETTERS = json.load(f)


def cut(text, width):
    return '\n'.join(y for x in text.split('\n') for y in ([x] if ' | ' in x or len(x) <= width else textwrap.wrap(x, width, break_long_words=False)))


@pytest.mark.parametrize('width', [54, 90])
def test_letters_cut_at_any_width(width):
    bad = []
    for name, (docs, answer) in LETTERS.items():
        found = um.rules(dict(answer), [(n.rsplit('.', 1)[0] + '.pdf', cut(t, width)) for n, t in docs], US, [], None)['fields']
        for k, v in answer.items():
            now = found[k]['value']
            if now != v and (k in ('rate', 'places', 'net_kg', 'gross_kg', 'containers') or not squash(v) or squash(v) not in squash(now) and (not squash(now) or squash(now) not in squash(v))):
                bad.append((name, k, v, now))
    assert not bad


@pytest.mark.parametrize('was, now', [
    ('Просим подать контейнеры на станцию, везём 5\nконтейнеров', 'Просим подать контейнеры на станцию, везём 5 контейнеров'),
    ('ставка по направлению Челябинск-Грузовой\n– Достык – Чунцин за 40HC меняется', 'ставка по направлению Челябинск-Грузовой – Достык – Чунцин за 40HC меняется'),
    ('Кемерово-Сортировочное – Локоть –\nАламедин, 20 футов: 102 500 рублей.', 'Кемерово-Сортировочное – Локоть – Аламедин, 20 футов: 102 500 рублей.'),
    ('Документы:\n– Инвойс\n– Упаковочный лист', 'Документы:\n– Инвойс\n– Упаковочный лист'),
    ('Номера контейнеров и пломбы, которые мы получили сегодня\nTSTU4102014 пломба 1\nTSTU4102020 пломба 2', 'Номера контейнеров и пломбы, которые мы получили сегодня\nTSTU4102014 пломба 1\nTSTU4102020 пломба 2')])
def test_lines_of_one_sentence(was, now):
    assert uliki.paragraphs(was) == now


@pytest.mark.parametrize('was, number', [('ставка по 247\n000 рублей за контейнер', '247 000 рублей'), ('Вес брутто, кг: 19\n900', 'кг: 19 900'), ('gross 18\n700 kg', '18 700 kg')])
def test_number_cut_in_two(was, number):
    assert number in uliki.tidy('Письмо.pdf', was)


def test_containers_in_a_form():
    rows = 'Контейнер № 1 | ковры, 210 рулонов, нетто 10 500 кг, брутто 10 920 кг\nКонтейнер № 2 | дорожки, 180 рулонов, нетто 9 900 кг, брутто 10 260 кг'
    assert uliki.tables([('Заявка.docx', rows)])[0]['sums'] == {'net_kg': 20400, 'gross_kg': 21180, 'places': 390}
