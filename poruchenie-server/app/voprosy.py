"""Вопросы сотруднику. Программа всё делает сама, а спрашивает, только если чего-то нет в документах и вывести это нельзя или данные противоречат друг другу. Постоянные ответы она запоминает."""
import re

import epe
import gotovyj
import partner
from check import DATES, inn_ok, normal
from fields import FIELDS, NAMES
from pamyat import core
from spisok import number_key

HINT = {'client': 'Например: ООО «Партнёр», ИНН 0000000000', 'number': 'Например: 35', 'contract': 'Договор транспортной экспедиции № 5 от 01.02.2026',
        **dict.fromkeys(('date', 'ready_from', 'ready_to'), 'ДД.ММ.ГГГГ')}
MEMBER = re.compile(r'2[A-Z]{2}-(\d{12}|\d{10})(?:-[\w@.-]+)?')


class Wrong(Exception):
    """Ответ не подошёл. Текст показывается сотруднику."""


def spaced(n):
    return f'{n:,}'.replace(',', ' ')


def deal_key(values):
    deal = epe.split_contract(values.get('contract', ''))
    return number_key(deal[1]) if deal else ''


def ask(o, values, docs, facts):
    """Что ещё нужно спросить, по порядку: [{'id', 'text', 'options': [(подпись, {поле: значение}, что запомнить)], 'hint': подсказка, если ответ надо вписать}]"""
    done, xml, out = o.setdefault('answered', set()), o.get('xml'), []

    def add(id, text, options=(), hint=''):
        if id not in done:
            out.append({'id': id, 'text': text, 'options': list(options), 'hint': hint})
    client = epe.split_party(values.get('client', ''))
    if o['result'].get('partner') and not client.get('inn') and 'other' not in client:
        deal = epe.split_contract(values.get('contract', ''))
        add('поле client', 'Кто заказчик' + (f' по договору № {deal[1].lstrip("№ ")}' if deal else '') + '? ' + (f'В документах нашлось только название «{client["name"]}». ' if client['name'] else '') + 'Впишите название и ИНН или добавьте договор с ним.', hint=HINT['client'])
    us = epe.split_party(values.get('forwarder_details', ''))
    if o['result'].get('partner') and us.get('name') and not us.get('inn') and 'other' not in us:
        add('поле forwarder_details', f'В документах нет реквизитов экспедитора, {us["name"]}. Напишите их одной строкой, я запомню.', hint='Например: ООО «Компания», ИНН 0000000000, КПП 000000000, адрес: 000000, г. Москва, ул. Примерная, д. 1')
    if xml and (bad := gotovyj.weights(xml, values)):
        gross, cargo, count, tare = bad
        add('вес', f'Вес партии {spaced(gross)} кг' + (f' равен весу пустых контейнеров ({count} по {spaced(tare)} кг)' if tare else '') + f', а по контейнерам выходит {spaced(cargo)} кг. Какой вес верный?',
            ((f'{spaced(cargo)} кг', {'net_kg': str(cargo), 'gross_kg': str(cargo)}, None), (f'{spaced(gross)} кг', {}, None)))
    route = values.get('route', '')
    if xml and (better := re.sub(r'\s*[(9]эксп\.?\)?', ' (эксп.)', route)) != route and (route.count('(') != route.count(')') or '9эксп' in route):
        add('маршрут', f'В маршруте похоже на опечатку: «{route}». Исправить на «{better}»?', (('Исправить', {'route': better}, None), ('Оставить как есть', {}, None)))
    key = deal_key(values)
    if (end := partner.expired(docs, values.get('date'))) and key not in facts['prolonged']:
        add('срок', f'Договор действовал до {end}, а поручение от {values["date"]}. Договор продлён?', (('Да, продлён', {}, ('prolonged', key)), ('Нет или не знаю', {}, None)))
    left = epe.build(values, [], 'Проверка Проверка Проверка', unsigned=True)['stop']
    for k in FIELDS:
        if NAMES[k] in left and not values.get(k) and not (k == 'client' and o['result'].get('partner')):
            add(f'поле {k}', f'Не нашёл в документах: {NAMES[k][0].lower() + NAMES[k][1:]}. Впишите, пожалуйста.', hint=HINT.get(k, ''))
    for k, who in (('sender_name', 'грузоотправителя'), ('receiver_name', 'грузополучателя')):
        if f'{NAMES[k]}: ИНН' in left:
            add(f'инн {k}', f'В документах нет ИНН {who}, {epe.split_party(values[k])["name"]}, а Контур его требует. Напишите ИНН, я запомню.', hint='10 или 12 цифр')
    if (inn := client.get('inn')) and o['result'].get('partner') and inn not in {**(gotovyj.members(xml) if xml else {}), **facts['members']}:
        add('идентификатор', f'Какой идентификатор в ЭДО у компании {client["name"]}? Его видно в карточке контрагента в Диадоке, начинается с 2BM. Спрошу один раз и запомню.', (('Не знаю, поставить временный', {}, None),), hint=f'2BM-{inn}-…')
    return out


def answer(question, reply, values):
    """({поле: новое значение}, что запомнить). reply: номер варианта или вписанный текст."""
    if isinstance(reply, int):
        if not 0 <= reply < len(question['options']):
            raise Wrong('Такого варианта нет.')
        return question['options'][reply][1:]
    text, id = ' '.join(str(reply).split())[:1000], question['id']
    if not text or not question['hint'] and question['options']:
        raise Wrong('Впишите ответ.')
    if id == 'идентификатор':
        inn = epe.split_party(values['client'])['inn']
        if not (m := MEMBER.fullmatch(text)) or m[1] != inn:
            raise Wrong(f'Не похоже на идентификатор: он начинается с 2BM-{inn}.')
        return {}, ('members', inn, text)
    if id.startswith('инн '):
        k, inn = id[4:], re.sub(r'(?i)^\W*(?:инн|inn)\W*|\s', '', text)
        if not re.fullmatch(r'\d{10}|\d{12}', inn) or not inn_ok(inn):
            raise Wrong('В ИНН должно быть 10 или 12 цифр, и контрольная цифра должна сходиться. Проверьте, нет ли опечатки.')
        return {'sender_inn': inn} if k == 'sender_name' else {k: f'{values[k]}, ИНН {inn}'}, ('inns', core(values[k]), inn)
    k = id.removeprefix('поле ')
    if k in ('client', 'forwarder_details') and not ((inn := epe.split_party(text).get('inn')) and inn_ok(inn)):
        raise Wrong('Нужны название и ИНН из 10 или 12 цифр, контрольная цифра должна сходиться.')
    if k == 'number' and not re.search(r'\d', text):
        raise Wrong('Нужен номер.')
    if k == 'forwarder_details':
        return {k: text, 'forwarder_name': re.split(r',\s*(?:ИНН|КПП|ОГРН|адрес)', text)[0], 'forwarder_inn': inn}, None
    if (value := normal(k, text)) is None:
        raise Wrong('Нужна дата в виде ДД.ММ.ГГГГ.' if k in DATES else 'Нужно число.')
    return {k: value}, None
