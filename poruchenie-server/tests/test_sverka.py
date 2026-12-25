"""Сверка с готовым поручением: одно и то же в разном оформлении совпадает, а настоящие отличия видны."""
import json
import os

import pytest

from test_app import ROOT, server  # noqa: F401
import epe
import main
import proshlye
import sverka

with open(os.path.join(ROOT, 'primer', 'proshlye', 'Поручение 41.pdf'), 'rb') as f:
    PDF = f.read()
DEAL = 'Договор № МТ-118/26 от 14.12.2026'
SAME = [('ready_from', '01.12.2026', '2026-12-01'), ('net_kg', '54 000', '54000.4'), ('rate', '120000', '120 000 руб.'), ('receiver_name', 'QINGDAO TEST CO., LTD', 'Qingdao Test Co Ltd'),
        ('sender_name', 'ООО «Ромашка», ИНН 7700000001', 'Общество с ограниченной ответственностью "Ромашка", ИНН 7700000001, КПП 770001001'), ('sender_country', 'КНР', 'Китай'),
        ('origin', 'Россия', 'Российская Федерация'), ('tnved', '440711', '4407119000'), ('contract', DEAL, 'Договор транспортной экспедиции № МТ-118/26 от 14.12.2026'),
        ('contract', DEAL, 'Приложение № 7 от 25.12.2026 к договору № МТ-118/26 от 14.12.2026'), ('route', 'Тучково - Железорудная - Достык', 'Тучково – Железорудная – Достык'),
        ('sender_address', '665708, Иркутская область, г. Братск, ул. Индустриальная, д. 12', 'Иркутская обл, Братск г, Индустриальная ул, 12'),
        ('cargo', 'Пиломатериалы хвойных пород, ГНГ 44071100', 'Пиломатериалы хвойные обрезные'), ('service', 'Перевозка порожних контейнеров, 118 000 руб. за контейнер', 'Порожние контейнеры, ставка 118 000 рублей')]
OTHER = [('ready_from', '01.12.2026', '02.12.2026'), ('net_kg', '54 001', '54 000'), ('sender_name', 'ООО «Ромашка»', 'ООО «Василёк»'), ('sender_name', 'ООО «Ромашка», ИНН 7700000001', 'ООО «Ромашка», ИНН 7700000002'),
         ('origin', 'Россия', 'Казахстан'), ('gng', '44071100', '44071200'), ('tnved', '4407', '4407119000'), ('contract', DEAL, 'Договор № МТ-118/25 от 14.12.2026'), ('contract', DEAL, 'Договор № МТ-118/26 от 15.12.2026'),
         ('route', 'Тучково - Достык', 'Тучково - Железорудная - Достык'), ('sender_address', 'г. Братск, ул. Индустриальная, 12', 'г. Братск, ул. Индустриальная, 14'), ('cargo', 'Картон макулатурный', 'Картон тарный'),
         ('service', 'Порожний контейнер, ставка 118 000 рублей', 'Порожний контейнер, ставка 119 000 рублей'), ('empty', 'Да', 'Нет'), ('sender_inn', '7700000001', '7700000002'), ('registry_number', 'GL-1', 'GL-2')]


@pytest.mark.parametrize('key,a,b,same', [(*x, True) for x in SAME] + [(*x, False) for x in OTHER])
def test_agrees(key, a, b, same):
    assert sverka.agrees(key, a, b) is same and sverka.agrees(key, b, a) is same


def found(values, **status):
    return {k: {'value': values.get(k, ''), 'status': status.get(k, 'ok' if values.get(k) else 'missing'), 'note': '', 'file': '', 'line': ''} for k in main.FIELDS}


def test_own_xml():
    """Поручение, которое программа сама отдала в Контур, при сверке совпадает целиком."""
    v = proshlye.read(PDF)[1]
    xml = epe.build(v, [{'number': '', 'cargo_kg': ''}] * int(v['containers']), 'Примеров Пример Примерович')['xml']
    rows = sverka.compare(found(v), proshlye.read(xml)[1])['rows']
    assert len(rows) > 20 and all(r['state'] == 'same' for r in rows)


def test_page(server):  # noqa: F811
    app, call = server
    check = lambda data, order='a': (lambda s, b: (s, json.loads(b)))(*call('POST', '/api/compare', data, {'X-Order': order}))
    assert check(PDF)[0] == 422  # сверять ещё нечего
    done = proshlye.read(PDF)[1]
    fields = found({**done, 'rate': '1', 'net_kg': '', 'number': '99'}, gross_kg='check')
    app.orders = [{'id': 'a', 'title': '', 'docs': [], 'note': '', 'state': 'ready', 'result': {'fields': fields, 'containers': [], 'remarks': [], 'notes': []}, 'error': '', 'place': {}, 'issued': False, 'seen': True,
                   'edit': {'values': done, 'containers': [], 'remarks': []}}]  # правки человека точность программы не меняют
    status, r = check(PDF)
    assert status == 200 and {x['key']: x['state'] for x in r['rows'] if x['state'] != 'same'} == {'rate': 'differs', 'net_kg': 'empty'} and '41' in r['title']
    assert [x['key'] for x in r['rows'] if x['asked']] == ['gross_kg'] and not r['extra']
    assert [x['key'] for x in sverka.compare(fields, {**done, 'gng': ''})['extra']] == ['gng']
    assert not r['known'] and not app.memory.past()  # готовое поручение не запомнилось
    app.learn('Поручение 41.pdf', PDF)
    assert check(PDF)[1]['known']
    assert check(b'%PDF-1.4')[0] == 422 and check('не то'.encode())[0] == 422
