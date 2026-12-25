"""ИИ ошибся, а документы говорят другое: программа исправляет сама или помечает поле, но не пропускает молча. И наоборот: верный ответ ИИ она не портит. Письма вымышленные."""
import json
import re
import sys
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / 'app'))
import check  # noqa: E402
import sroki  # noqa: E402
import uliki  # noqa: E402
import um  # noqa: E402
import vesa  # noqa: E402
from check import squash  # noqa: E402

US = 'ООО «Наша Логистика Тест», ИНН 9900001010'
D = 'Договор транспортной экспедиции № РЖ-5 от 10.01.2027\nООО «Наша Логистика Тест», ИНН 9900001010, адрес: 000001, г. Москва, ул. Примерная, д. 10, именуемое «Клиент», и АО «Рельсы Плюс Тест», ИНН 9900077771, адрес: 000009, г. Самара, ул. Вокзальная-Тестовая, 2, именуемое «Экспедитор», заключили договор.\n'
A = {'client':'ООО «Наша Логистика Тест»','forwarder_name':'АО «Рельсы Плюс Тест»','contract':'Договор транспортной экспедиции № РЖ-5 от 10.01.2027'}
C = {}


def c(name, docs, **k):
    C[name] = [('Договор РЖ-5.txt', D), *docs], {**A, **k}


c('грузит терминал, а отправитель другой', [('Письмо.txt','Дата: 01.03.2027\nОтправитель: ООО «Мука Плюс Тест», г. Курск, ул. Мельничная, 1. Грузит ООО «Курский Терминал Тест» со своей площадки.\nПолучатель: ТОО «Нан Тест», г. Алматы, ул. Абая-Тестовая, 5.\n2 контейнера 20 футов, мука пшеничная, 800 мешков, нетто 40 000 кг, брутто 40 200 кг. Погрузка 15 марта 2027.'),
  ('Приложение 1.txt','Приложение № 1 от 01.02.2027 к договору № РЖ-5 от 10.01.2027\nКурск – Озинки – Алматы-1: 98 000 рублей за контейнер 20 футов.')],
  sender_name='ООО «Мука Плюс Тест»', receiver_name='ТОО «Нан Тест»', sender_address='г. Курск, ул. Мельничная, 1', receiver_address='г. Алматы, ул. Абая-Тестовая, 5', sender_country='Россия', receiver_country='Казахстан', containers='2', cargo='мука пшеничная', places='800', net_kg='40000', gross_kg='40200', ready_from='15.03.2027', ready_to='15.03.2027', route='Курск - Озинки - Алматы-1', rate='98000', empty='Нет')
c('продавец не отправитель', [('Письмо.txt','Дата: 05.04.2027\nПродаёт товар ООО «Торговый Дом Лес Тест», а отгружает его завод АО «Котласский Комбинат Тест», 165300, г. Котлас, ул. Заводская, 9.\nПокупатель Harbin Demo Wood Co., Ltd, а получает груз Suifenhe Demo Logistics Ltd, 8 Sample Border Road, Suifenhe, China.\nЧетыре контейнера 40HC, доска обрезная, 88 пакетов, нетто 96 000 кг, брутто 97 000 кг. Готовность 20 апреля 2027.'),
  ('Приложение 2.txt','Приложение № 2 от 01.04.2027 к договору № РЖ-5 от 10.01.2027\nКотлас-Южный – Гродеково – Суйфэньхэ: 187 000 рублей за контейнер 40 футов.')],
  sender_name='АО «Котласский Комбинат Тест»', receiver_name='Suifenhe Demo Logistics Ltd', sender_address='165300, г. Котлас, ул. Заводская, 9', receiver_address='8 Sample Border Road, Suifenhe, China', sender_country='Россия', receiver_country='Китай', containers='4', cargo='доска обрезная', places='88', net_kg='96000', gross_kg='97000', ready_from='20.04.2027', ready_to='20.04.2027', route='Котлас-Южный - Гродеково - Суйфэньхэ', rate='187000', empty='Нет')
c('мы получатель', [('Заявка.txt','Заявка от 10.05.2027\nГрузоотправитель: ООО «Стройдеталь Тест», г. Пенза, ул. Литейная-Тестовая, 4\nГрузополучатель: ООО «Наша Логистика Тест», г. Москва, ул. Примерная, д. 10\nГруз: стеллажи складские для нашего склада, 24 места, нетто 9 000 кг, брутто 9 400 кг, 1 контейнер 40 футов\nПогрузка: 20.05.2027\nМаршрут: Пенза-3 – Ховрино')],
  sender_name='ООО «Стройдеталь Тест»', receiver_name='ООО «Наша Логистика Тест»', sender_address='г. Пенза, ул. Литейная-Тестовая, 4', receiver_address='г. Москва, ул. Примерная, д. 10', sender_country='Россия', receiver_country='Россия', containers='1', cargo='стеллажи складские', places='24', net_kg='9000', gross_kg='9400', ready_from='20.05.2027', ready_to='20.05.2027', route='Пенза-3 - Ховрино', empty='Нет')
c('получатель и плательщик', [('Письмо.txt','Дата: 11.06.2027\nПросим принять к перевозке 3х20DC полипропилен.\nПлательщик ООО «Наша Логистика Тест». Получателем в накладной ставьте ООО «Химсклад Тест» (г. Уфа, ул. Складская-Тестовая, 7), фактически груз потом заберёт ООО «Пластмаш Тест».\nОтправитель Shandong Demo Polymers Co., Ltd, 12 Sample Chemical Park, Zibo, China\n1 500 мешков, нетто 37 500 кг, брутто 37 800 кг. Готовность груза 25-27 июня.'),
  ('Приложение 3.txt','Приложение № 3 от 01.06.2027 к договору № РЖ-5 от 10.01.2027\nЦзыбо – Забайкальск – Черниковка: 265 000 рублей за контейнер 20 футов.\nЦзыбо – Достык – Черниковка: 271 000 рублей за контейнер 20 футов.')],
  sender_name='Shandong Demo Polymers Co., Ltd', receiver_name='ООО «Химсклад Тест»', sender_address='12 Sample Chemical Park, Zibo, China', receiver_address='г. Уфа, ул. Складская-Тестовая, 7', sender_country='Китай', receiver_country='Россия', containers='3', cargo='полипропилен', places='1500', net_kg='37500', gross_kg='37800', ready_from='25.06.2027', ready_to='27.06.2027', route='Цзыбо - Достык - Черниковка', rate='271000', empty='Нет')
c('морем сами, от порта мы', [('Письмо.txt','Дата: 02.07.2027\nКонтейнеры идут морем из Циндао до Владивостока на судне заказчика, от Владивостока просим вас отвезти поездом в Казань.\nShipper: Qingdao Demo Tyre Co., Ltd, 3 Sample Road, Qingdao, China\nConsignee: ООО «Шинсервис Тест», г. Казань, ул. Шинная-Тестовая, 3\nPort of loading: Qingdao\n2 x 40HC, шины, 1 100 штук, нетто 21 000 кг, брутто 21 500 кг\nВ порту будут 20 июля.'),
  ('Приложение 4.txt','Приложение № 4 от 25.06.2027 к договору № РЖ-5 от 10.01.2027\nМаршрут | Ставка за 40HC\nЦиндао – Владивосток – Лагерная | 402 000 руб.\nВладивосток – Лагерная | 233 000 руб.')],
  sender_name='Qingdao Demo Tyre Co., Ltd', receiver_name='ООО «Шинсервис Тест»', sender_address='3 Sample Road, Qingdao, China', receiver_address='г. Казань, ул. Шинная-Тестовая, 3', sender_country='Китай', receiver_country='Россия', containers='2', cargo='шины', places='1100', net_kg='21000', gross_kg='21500', ready_from='20.07.2027', ready_to='20.07.2027', route='Владивосток - Лагерная', rate='233000', empty='Нет')
c('опасный и вес', [('Заявка.txt','Заявка № 88 от 03.08.2027\nОтправитель | АО «Лакокраска Тест», г. Ярославль, пр. Лаковый-Тестовый, 1\nПолучатель | ТОО «Бояу Тест», г. Астана, ул. Заводская-Тестовая, 2\nГруз | Краска водно-дисперсионная, не опасный груз\nКонтейнеры | 2 х 20 фут, вес груза в каждом 25 500 кг брутто, 24 900 кг нетто, 1 020 вёдер\nПогрузка | 16-18 августа 2027\nСтанции | Ярославль-Пасс. – Сороковая'),
  ('Приложение 5.txt','Приложение № 5 от 01.08.2027 к договору № РЖ-5 от 10.01.2027\nЯрославль – Петропавловск – Сороковая, контейнер 20 футов, вес груза до 24 тонн: 121 000 рублей.\nТот же маршрут, вес груза свыше 24 тонн: 134 000 рублей. Опасные грузы: 178 000 рублей.')],
  sender_name='АО «Лакокраска Тест»', receiver_name='ТОО «Бояу Тест»', sender_address='г. Ярославль, пр. Лаковый-Тестовый, 1', receiver_address='г. Астана, ул. Заводская-Тестовая, 2', sender_country='Россия', receiver_country='Казахстан', containers='2', cargo='Краска водно-дисперсионная', net_kg='49800', gross_kg='51000', ready_from='16.08.2027', ready_to='18.08.2027', route='Ярославль - Петропавловск - Сороковая', rate='134000', empty='Нет')
c('сдаёт порожние не депо', [('Письмо.txt','Дата: 09.09.2027\nПросим вывезти порожние контейнеры 40HC, 10 штук, со станции Ворсино на станцию Чэнду. Сдаёт контейнеры ООО «Ворсинский Сток Тест» (Калужская обл., с. Ворсино, ул. Стоковая, 5), в Чэнду их принимает Chengdu Sample Yard Ltd, 77 Demo Yard Road, Chengdu, China. Собственник Demo Leasing Asia.\nТара каждого 3 850 кг. Вывоз 20-24 сентября.'),
  ('Приложение 6.txt','Приложение № 6 от 05.09.2027 к договору № РЖ-5 от 10.01.2027\nВорсино – Достык – Чэнду, порожний 40HC: 61 000 рублей. Гружёный 40HC: 214 000 рублей.')],
  sender_name='ООО «Ворсинский Сток Тест»', receiver_name='Chengdu Sample Yard Ltd', sender_address='Калужская обл., с. Ворсино, ул. Стоковая, 5', receiver_address='77 Demo Yard Road, Chengdu, China', sender_country='Россия', receiver_country='Китай', containers='10', places='10', net_kg='38500', gross_kg='38500', tare_kg='3850', ready_from='20.09.2027', ready_to='24.09.2027', route='Ворсино - Достык - Чэнду', rate='61000', empty='Да')
c('партия для клиента', [('Письмо.txt','Дата: 01.10.2027\nСобираем партию для ООО «Наш Заказчик Тест», договор с ними у нас.\nГруз берём у ООО «Плитка Урала Тест», г. Екатеринбург, ул. Керамическая-Тестовая, 6, везём на объект: ТОО «Астана Билд Тест», г. Астана, пр. Строителей-Тестовый, 12.\nПлитка керамическая, 3 контейнера по 20 футов, 66 паллет, нетто 72 000 кг, брутто 73 500 кг. Погрузка с 11 по 13 октября.'),
  ('Приложение 7.txt','Приложение № 7 от 25.09.2027 к договору № РЖ-5 от 10.01.2027\nЕкатеринбург-Товарный – Петропавловск – Сороковая: 88 000 рублей за контейнер 20 футов.')],
  sender_name='ООО «Плитка Урала Тест»', receiver_name='ТОО «Астана Билд Тест»', sender_address='г. Екатеринбург, ул. Керамическая-Тестовая, 6', receiver_address='г. Астана, пр. Строителей-Тестовый, 12', sender_country='Россия', receiver_country='Казахстан', containers='3', cargo='Плитка керамическая', places='66', net_kg='72000', gross_kg='73500', ready_from='11.10.2027', ready_to='13.10.2027', route='Екатеринбург-Товарный - Петропавловск - Сороковая', rate='88000', empty='Нет')
c('ждём к дате другое', [('Письмо.txt','Дата: 04.11.2027\nЖдём до 6 ноября подтверждение ставки. Отгрузка с завода 15 ноября, на складе в Минске ждём не позднее 1 декабря.\nОтправитель ООО «Смоленский Лён Тест», г. Смоленск, ул. Льняная-Тестовая, 2; получатель ОАО «Минская Ткань Тест», г. Минск, ул. Ткацкая-Тестовая, 8.\nПолотно льняное, 1 контейнер 40HC, 320 рулонов, нетто 14 000 кг, брутто 14 600 кг.')],
  sender_name='ООО «Смоленский Лён Тест»', receiver_name='ОАО «Минская Ткань Тест»', sender_address='г. Смоленск, ул. Льняная-Тестовая, 2', receiver_address='г. Минск, ул. Ткацкая-Тестовая, 8', sender_country='Россия', receiver_country='Беларусь', containers='1', cargo='Полотно льняное', places='320', net_kg='14000', gross_kg='14600', ready_from='15.11.2027', ready_to='15.11.2027', delivery_from='01.12.2027', delivery_to='01.12.2027', empty='Нет')
c('получатель сменился на прежнего', [('Письмо.txt','Дата: 20.11.2027\nПолучатель теперь другой: ООО «Новый Склад Тест», г. Омск, ул. Новая-Тестовая, 1, вместо ООО «Старый Склад Тест».\nОтправитель прежний, АО «Бумага Тест», г. Пермь, ул. Бумажная-Тестовая, 3.\nБумага офисная, 2 контейнера 40HC, 44 паллеты, нетто 40 000 кг, брутто 41 000 кг. Погрузка 1 декабря 2027.')],
  sender_name='АО «Бумага Тест»', receiver_name='ООО «Новый Склад Тест»', sender_address='г. Пермь, ул. Бумажная-Тестовая, 3', receiver_address='г. Омск, ул. Новая-Тестовая, 1', sender_country='Россия', receiver_country='Россия', containers='2', cargo='Бумага офисная', places='44', net_kg='40000', gross_kg='41000', ready_from='01.12.2027', ready_to='01.12.2027', empty='Нет')

# Ещё письма, которых программа при настройке не видела: {название: [документы, верный ответ]}
C.update({k: ([tuple(x) for x in docs], answer) for k, (docs, answer) in json.loads((Path(__file__).parent / 'pisma.json').read_text('utf-8')).items()})

NUMBERS = ('rate', 'places', 'net_kg', 'gross_kg', 'tare_kg', 'containers')


def same(key, a, b):
    if key in NUMBERS or key == 'empty':
        return a == b
    a, b = squash(a), squash(b)
    return a == b if key == 'route' else bool(b) and (b in a or bool(a) and a in b)


def rules(answer, docs):
    return um.rules(dict(answer), docs, US, [], None)['fields']


@pytest.mark.parametrize('name', C)
def test_right_answer_is_kept(name):
    docs, answer = C[name]
    found = rules(answer, docs)
    assert {k: found[k]['value'] for k, v in answer.items() if not same(k, found[k]['value'], v)} == {}


def mistakes(a):
    """Ошибки, которые ИИ делал на экзаменах"""
    us, two = US.split(',')[0], ('name', 'address', 'country')
    yield 'стороны наоборот', {**{f'sender_{k}': a.get(f'receiver_{k}', '') for k in two}, **{f'receiver_{k}': a.get(f'sender_{k}', '') for k in two}}
    yield 'получатель мы', {'receiver_name': us}
    yield 'отправитель мы', {'sender_name': us}
    yield 'отправитель экспедитор', {'sender_name': a['forwarder_name']}
    yield 'получатель экспедитор', {'receiver_name': a['forwarder_name']}
    yield 'экспедитор мы', {'forwarder_name': us}
    yield 'прошлый год', {k: re.sub(r'\d{4}$', lambda m: str(int(m[0]) - 1), a[k]) for k in ('ready_from', 'ready_to', 'delivery_from', 'delivery_to') if k in a}
    yield 'нетто как брутто', {'net_kg': a['gross_kg']}
    yield 'порожние наоборот', {'empty': 'Нет' if a['empty'] == 'Да' else 'Да'}
    if a['containers'] != '1':
        yield 'один контейнер', {'containers': '1'}
        yield 'мест столько же, сколько контейнеров', {'places': a['containers']} if 'places' in a else {}
        yield 'вес одного контейнера', {k: str(int(a[k]) // int(a['containers'])) for k in ('net_kg', 'gross_kg')}


@pytest.mark.parametrize('name', [x for x in C if x != 'мы получатель'])
def test_mistake_is_not_missed(name):
    docs, answer = C[name]
    silent = []
    for kind, change in mistakes(answer):
        change = {k: v for k, v in change.items() if k in answer and not same(k, v, answer[k])}
        found = rules({**answer, **change}, docs)
        silent += [(kind, k, found[k]['value'], found[k]['note']) for k in change if found[k]['value'] and found[k]['status'] != 'check' and not same(k, found[k]['value'], answer[k])]
    assert silent == []


def test_dangerous_and_heavy_cargo_have_their_own_rates():
    docs, answer = C['опасный и вес']
    assert rules({**answer, 'rate': '121000'}, docs)['rate']['value'] == '134000'  # больше 24 тонн
    danger = [(n, t.replace('не опасный груз', 'опасный груз 3 класса, UN 1263')) for n, t in docs]
    assert rules({**answer, 'rate': '134000'}, danger)['rate']['value'] == '178000'


def test_route_leads_to_the_named_station():
    docs = [('Договор РЖ-5.txt', D), ('Приложение 8.txt', 'Приложение № 8 от 01.02.2027 к договору № РЖ-5 от 10.01.2027\nНаправление | 40HC\nКотлас-Южный – Забайкальск – Харбин | 171 900 руб.\nКотлас-Южный – Гродеково – Далянь | 183 400 руб.'),
            ('Booking.txt', 'BOOKING REQUEST\nCargo: plywood, 2 x 40HC\nDelivery to Harbin not later than July 1, 2027')]
    found = rules({**A, 'route': 'Котлас-Южный - Гродеково - Далянь', 'rate': '183400', 'containers': '2'}, docs)
    assert found['route']['value'] == 'Котлас-Южный - Забайкальск - Харбин' and found['rate']['value'] == '171900'


def test_two_ways_to_one_station_are_flagged_but_not_asked():
    docs, answer = C['получатель и плательщик']
    found = rules(answer, docs)
    assert found['route']['status'] == 'check' and 'Забайкальск' in found['route']['note'] and 'route' not in um.questions(found, docs)
    named = [(n, t + '\nВезём через Достык.') if n == 'Письмо.txt' else (n, t) for n, t in docs]
    assert rules(answer, named)['route']['status'] == 'ok' and rules({**answer, 'route': 'Цзыбо - Забайкальск - Черниковка'}, named)['route']['value'] == answer['route']


@pytest.mark.parametrize('text, sender, receiver', [
    ('Отправителем ставьте нас: ООО «Казань Терминал Тест», ИНН 9900065656', 'Казань', None),
    ('получаем мы: ООО «Сад Тест», г. Хабаровск', None, 'Сад'),
    ('Сдаёт контейнеры: ООО «Депо Тест», г. Пермь\nПринимает контейнеры: Demo Yard Co., Ltd, Xi\'an', 'Депо', 'Demo Yard'),
    ('Завод-изготовитель, он же отправитель | Foshan Demo Co., Ltd\nКто получает | ООО «Климат Тест»', 'Foshan', 'Климат'),
    ('2. Отправитель (наименование предприятия), код отправителя, ОКПО | ТОО «Лён Тест», БИН 990340000021', 'Лён', None),
    ('Наименование и почтовый адрес грузоотправителя | АО «Целлюлоза Тест», 665000, г. Братск', 'Целлюлоза', None),
    ('PACKING LIST\nFrom: | Demo Lighting Factory, 7 Sample Town\nTo: | OOO "Svetoch Test", Samara', 'Demo Lighting', 'Svetoch'),
    ('Грузоотправитель | он же, 456910, г. Сатка', None, None)])
def test_sides_named_in_many_ways(text, sender, receiver):
    docs = [('a.txt', text)]
    said = {**uliki.sides(docs), **uliki.labels(docs)}
    assert [x and x in said.get(k, ('',))[0] for k, x in (('sender_name', sender), ('receiver_name', receiver))] == [sender and True, receiver and True]
    assert sender or 'sender_name' not in said


def test_new_receiver_replaces_the_old_one():
    docs = [('a.txt', 'И получатель теперь другой: ОсОО «Ош Стекло Тест», г. Ош.\n> Получатель ОсОО «Бишкек Витраж Тест», г. Бишкек.')]
    assert 'Ош' in uliki.sides(docs)['receiver_name'][0]


def test_small_traps():
    assert not check.fields({'places': '500'}, [('a', 'Всего 1 500 мешков')])['places']['status'] == 'ok'
    assert list(vesa.packages([('a', 'Письмо\n3 контейнера по 20 футов, 66 паллет, нетто 72 000 кг')])) == [66]
    assert uliki.boxes([('a', 'BOOKING REQUEST\nCONTAINER AMOUNT: 4')])[0] == 4 and uliki.load('вес свыше 26 тонн') == (26.0, 99) and uliki.load('до 24 т') == (0, 24.0)
    assert [uliki.risky(x) for x in ('опасный груз 9 класса', 'обычный груз', 'un 3480, class 9', 'не опасный груз', 'мука')] == [True, False, True, False, None]
    first, last = sroki.periods([('a', 'Дата: 15.01.2027\nГруз будет готов в конце января, с 28 по 31 число.')], sroki.READY)[0][:2]
    assert (first.day, last - first) == (28, timedelta(3)) and sroki.periods([('a', 'Дата: 15.01.2027\nЖдём не позднее 15 февраля.')], sroki.ARRIVE)[0][1].month == 2
    assert not sroki.periods([('a', 'Дата: 15.01.2027\nЖдём до 20 января подтверждение ставки.')], sroki.ARRIVE)


def test_conditions_said_as_in_the_price():
    docs = [('Договор РЖ-5.txt', D), ('Приложение 9.txt', 'Приложение № 9 от 01.02.2027 к договору № РЖ-5 от 10.01.2027\nСаратов-2 – Озинки – Ош-1, 20 футов: 139 000 рублей.\nЗа один гружёный контейнер, НДС 0%. В стоимости железнодорожный тариф, платформа, контейнер Экспедитора.'),
            ('Заявка.txt', 'Заявка от 05.02.2027\nСтекло листовое, 4 контейнера 20 футов, Саратов-2 – Озинки – Ош-1')]
    service = rules({**A, 'route': 'Саратов-2 - Озинки - Ош-1', 'containers': '4'}, docs)['service']['value']
    assert '139 000' in service and 'тариф, платформа' in service
