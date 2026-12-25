"""Список договоров: верный ответ ИИ о договоре программа не портит, а типичные ошибки ИИ исправляет или помечает. Все договоры вымышленные."""
import json
import os
import re
import textwrap

import pytest

from test_app import ROOT  # noqa: F401
import dogovor
import shapka
from strany import low

US = 'ООО «Наша Логистика Тест»'
CASES = json.load(open(os.path.join(os.path.dirname(__file__), 'dogovory.json'), encoding='utf-8'))
MONTHS = 'января февраля марта апреля мая июня июля августа сентября октября ноября декабря'.split()
WAYS = {
    'скан: № как Ne': lambda t: re.sub(r'№\s?', 'Ne ', t), '№ как N°': lambda t: re.sub(r'№\s?', 'N° ', t), 'номер словом': lambda t: re.sub(r'№\s?', 'номер ', t),
    'строки по 50 знаков': lambda t: '\n'.join(y for x in t.split('\n') for y in (textwrap.wrap(x, 50, break_long_words=False, break_on_hyphens=False) or [''])),
    'даты словами': lambda t: re.sub(r'(?<![\d./-])(\d\d)\.(\d\d)\.(20\d\d)(?![\d.])', lambda m: f'«{m[1]}» {MONTHS[int(m[2]) - 1]} {m[3]} года', t),
    'даты цифрами': lambda t: re.sub(rf'«?(?<!\d)(\d\d?)»? ({"|".join(MONTHS)}) (20\d\d)', lambda m: f'{int(m[1]):02}.{MONTHS.index(m[2]) + 1:02}.{m[3]}', t),
    'день подчёркнут': lambda t: re.sub(rf'«(\d\d?)» ({"|".join(MONTHS)}) ', r'«_\1_» _\2_ ', t),
    'отметка входящего': lambda t: 'Лист 1 из 8\nРегистрационный № 5512 от 20.12.2026 (входящий)\n' + t,
    'отметка о доверенности': lambda t: t + '\n\nПроект согласован 28.11.2026, доверенность № 77 от 15.01.2026 действительна до 14.01.2029',
    'приложение со ставками': lambda t: t + '\n\nПриложение № 1\nк Договору\nСтавки действуют до 28.02.2027\n1 контейнер | 250 000 руб.',
    'прописными': str.upper}


def checked(name, text=None, **wrong):
    source, want = CASES[name]
    answer = {'kind': 'договор', **want, **({'number': ''} if want['number'] == 'б/н' else {}), **wrong}
    return dogovor.checked(answer, text or source, US), want


@pytest.mark.parametrize('name', CASES)
def test_right_answer_survives(name):
    f, want = checked(name)
    assert {k: x['value'] for k, x in f.items()} == want
    assert {k for k, x in f.items() if x['status'] != 'ok'} == ({'number'} if want['number'] == 'б/н' else set()), f


@pytest.mark.parametrize('way', WAYS)
def test_right_answer_survives_in_other_notation(way):
    plain = lambda x: re.sub(r'[\s«»"“”]', '', x).lower()
    bad = [(name, k, x['value']) for name in CASES for f, want in [checked(name, WAYS[way](CASES[name][0]))] for k, x in f.items() if plain(x['value']) != plain(want[k])]
    assert not bad


def mistakes(name):
    """Как ошибаются модели: наша компания вместо контрагента, номер и дата доверенности, конец срока вместо даты договора, прошлый год, продление."""
    text, want = CASES[name]
    end = (re.findall(r'\d\d\.\d\d\.\d{4}', want['term']) or [''])[0]
    dates = {f'{d:%d.%m.%Y}' for _, _, d in shapka.days(low(text))}
    yield 'partner', US
    if 'Nasha' in text:
        yield 'partner', 'Nasha Logistika Test LLC'
    for x in re.findall(r'доверенности\s*(?:от\s*[\d.]+\s*)?№\s*(\S+)', text) + re.findall(r'(?:ИНН|БИН|ОГРНИП)\s*(\d+)', text)[:1]:
        yield 'number', x.strip(',.')
    for x in sorted(dates - {want['date']}) + [want['date'][:-1] + '7']:
        yield 'date', x
    yield 'title', 'Договор подряда'
    if end:
        for x in sorted(dates - {end}) + [end[:-1] + str(int(end[-1]) - 1)]:
            yield 'term', want['term'].replace(end, x)
        yield 'term', f'до {end}' if 'пролонг' in want['term'] else f'{end} с автопролонгацией на год'


@pytest.mark.parametrize('name', CASES)
def test_typical_mistake_is_never_silent(name):
    silent = []
    for key, wrong in mistakes(name):
        f, want = checked(name, **{key: wrong})
        if f[key]['value'] != want[key] and f[key]['status'] == 'ok':
            silent.append((key, wrong, f[key]))
    assert not silent


def test_most_mistakes_are_corrected():
    done = [f[key]['value'] == want[key] for name in CASES for key, wrong in mistakes(name) if key != 'title' for f, want in [checked(name, **{key: wrong})]]
    assert sum(done) / len(done) > 0.95 and len(done) > 250


def test_misread_number_in_a_scan_is_not_replaced():
    text = 'ДОГОВОР № К7-2026/118 от 05.12.2026\nООО «Степь Тест» и ООО «Наша Логистика Тест» заключили договор'
    of = lambda number: dogovor.checked({'kind': 'договор', 'partner': 'ООО «Степь Тест»', 'number': number, 'date': '05.12.2026', 'title': 'Договор', 'term': ''}, text, US)['number']
    assert of('KZ-2026/118')['value'] == 'KZ-2026/118' and of('KZ-2026/118')['status'] == 'check'  # буква и цифра похожи: ошибся скан
    assert of('К7-2026/119')['value'] == 'К7-2026/118' and of('К7-2026/118')['status'] == 'ok'  # другая цифра это ошибка ИИ


def test_empty_answers_are_filled():
    f = dogovor.checked(dict.fromkeys(('kind', *CASES['обычный, дата словами'][1]), ''), CASES['обычный, дата словами'][0], US)
    want = CASES['обычный, дата словами'][1]
    assert {k: f[k]['value'] for k in ('partner', 'number', 'date', 'term')} == {k: want[k] for k in ('partner', 'number', 'date', 'term')}
    assert all(f[k]['status'] == 'check' and f[k]['note'] for k in ('partner', 'number', 'date', 'term'))
