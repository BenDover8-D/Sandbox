"""Готовое поручение в XML, где нужно поменять стороны или поправить несколько полей. ИИ не нужен: данные берутся из файла как есть, а всё, чего человек не трогал, остаётся в нём дословно."""
import re
import xml.etree.ElementTree as ET

import epe
from check import to_number
from fields import FIELDS

WHOLE = ('ИдСв', 'Адрес', 'СвКлнт', 'СвЭксп', 'СвГО', 'СвГП', 'ДогТрЭксп', 'АдрГруз', 'АдрПунктНазн', 'СвУсл')  # меняются только целиком


def tree(data):
    """Файл в том же виде, в каком его собирает epe."""
    if b'<!DOCTYPE' in data or b'<!ENTITY' in data:
        raise ValueError

    def walk(x, table):
        out = {k: v.strip() for k, v in x.attrib.items()}
        for k, r in epe.FORMAT[table].items():
            if r[0] != 'А' and (found := x.findall(k)):
                got = [walk(y, r[3]) if r[0] == 'С' else (y.text or '').strip() for y in found]
                out[k] = got if 'М' in r[2] else got[0]
        return out
    return walk(ET.fromstring(data), '5.1')


def keep(old, was, now, key=''):
    """old: что стояло в файле, was: что собрала бы программа из его полей, now: что собрала из полей после правок."""
    if was == now:
        return old
    if key not in WHOLE and all(isinstance(x, dict) for x in (old, was, now)):
        out = {k: keep(old.get(k), was.get(k), now.get(k), k) for k in {**old, **now}}
        return {k: v for k, v in out.items() if v is not None}
    if key not in WHOLE and all(isinstance(x, list) for x in (old, was, now)) and len(old) == len(was) == len(now):
        return [keep(*x) for x in zip(old, was, now)]
    return now


def members(data):
    """Идентификаторы участников в ЭДО из имени файла: {ИНН: идентификатор}. Временные без последней части не считаются."""
    name = tree(data).get('ИдФайл', '')
    return {m[2]: m[1] for m in re.finditer(r'(?<=_)(2[A-Z]{2}-(\d{12}|\d{10})-[\w.@-]*?\d{15,})(?=_)', name)}


def result(values, file):
    """Поля поручения из готового файла, в том же виде, что и ответ программы по документам."""
    v = {k: values.get(k) or '' for k in FIELDS}
    fields = {k: {'value': x, 'status': 'ok' if x else 'missing', 'file': file if x else '', 'line': 'готовое поручение' if x else '', 'note': '' if x else 'в готовом файле этого нет'} for k, x in v.items()}
    return {'fields': fields, 'containers': [], 'notes': [], 'base': '', 'reserve': ''}


def boxes(data):
    """Номера контейнеров из файла и вес груза в каждом."""
    load = tree(data)['Документ']['СодИнфКлнт']['СвГруз']
    rows = (load[0] if isinstance(load, list) else load).get('СвКонтейн', [])
    out = [{'number': x.get('ИдКонтейнМежд') or x.get('ИдКонтейнНест') or '', 'cargo_kg': x.get('СумВесГруз') or ''} for x in rows]
    return out if all(x['number'] for x in out) else []


def weights(data, values):
    """Вес партии не сходится с весом по контейнерам: (в партии, по контейнерам, сколько контейнеров, тара, если вписан вес пустых)."""
    load = tree(data)['Документ']['СодИнфКлнт']['СвГруз']
    rows = (load[0] if isinstance(load, list) else load).get('СвКонтейн', [])
    gross, tare, cargo = to_number(values.get('gross_kg') or ''), to_number(values.get('tare_kg') or ''), [to_number(x.get('СумВесГруз') or '') for x in rows]
    if rows and all(cargo) and gross and sum(cargo) != gross:
        return gross, sum(cargo), len(rows), tare if tare and tare * len(rows) == gross else 0


def doubts(data, values):
    """На что посмотреть в самом файле. Программа ничего из этого не исправляет."""
    load, out, inn = tree(data)['Документ']['СодИнфКлнт']['СвГруз'], [], lambda s: epe.split_party(s or '').get('inn')
    rows = (load[0] if isinstance(load, list) else load).get('СвКонтейн', [])
    if inn(values.get('client')) and inn(values.get('client')) == inn(values.get('forwarder_details')):
        out.append('Клиент и экспедитор в файле одна и та же компания. Если заказчик партнёр, выберите это под документами и заполните заново')
    if rows and not any(x.get('ИдКонтейнМежд') or x.get('ИдКонтейнНест') for x in rows):
        out.append(f'Номера контейнеров в файле не указаны, стоят порядковые от 1 до {len(rows)}')
    route = values.get('route') or ''
    same = lambda s: re.sub(r'[^а-яa-z0-9]', '', re.sub(r'китайская народная республика|кнр', '', (s or '').lower()))
    if (last := [x.strip() for x in re.split(r'\s[–—-]\s', re.sub(r'\([^)]*\)', '', route)) if x.strip()][-1:]) and values.get('destination') and same(values['destination']) == same(values.get('receiver_address')) and same(last[0]) not in same(values['destination']):
        out.append(f'Маршрут заканчивается на станции «{last[0]}», а адрес выдачи груза тот же, что адрес получателя. Проверьте, туда ли едет груз')
    return out
