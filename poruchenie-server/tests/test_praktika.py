"""Письма, заявки, накладные, переписка и договоры в непривычном виде (tests/praktika.json, всё вымышлено).
Каждый случай проверяется дважды: ИИ ничего не нашёл, и поля выводит программа; ИИ ответил верно, и программа не должна его испортить."""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'app'))
import um
from check import squash

US = 'ООО «Наша Логистика Тест»'
with open(os.path.join(HERE, 'praktika.json'), encoding='utf-8') as f:
    CASES = json.load(f)


@pytest.mark.parametrize('mode', ['пусто', 'верно'])
@pytest.mark.parametrize('case', CASES, ids=[c['name'] for c in CASES])
def test_letter(case, mode):
    answer = {} if mode == 'пусто' else {k: v for k, v in case['want'].items() if isinstance(v, str)} | case.get('ideal', {})
    fields = um.rules(answer, [tuple(d) for d in case['docs']], US, [], None)['fields']
    # список: слова, которые должны быть в поле, «Кыргыз|Киргиз» значит любое из двух
    right = lambda got, want: got == want if isinstance(want, str) else all(any(squash(x) in squash(got) for x in w.split('|')) for w in want)
    wrong = {k: (fields[k]['value'], want, fields[k]['note']) for k, want in case['want'].items() if not right(fields[k]['value'], want)}
    assert not wrong


def fill(answer, *texts):
    return um.rules(answer, [(f'{i}.docx', t) for i, t in enumerate(texts)], US, [], None)['fields']


LETTER = '''Дата: 20.05.2028
Груз: {goods}, 3 контейнера 40HC, 540 мест, вес нетто 61 200 кг, брутто 62 800 кг
Грузоотправитель: ООО «{name}», ИНН 9900012121, 443000, г. Самара, ул. {street}, 40
Погрузка 5–7 июня, доставить до 30 июня.'''


@pytest.mark.parametrize('goods, name, street', [
    ('автозапчасти', 'Волга Тест', 'Складская'), ('труба профильная 40х20х2', 'Волга Тест', 'Складская'), ('уголок 45х45', 'Волга Тест', 'Складская'),
    ('весы напольные', 'Вес и Мера Тест', '8 Марта'), ('известь гашёная', '1 Мая Тест', '40 лет Октября'), ('тара пластиковая', 'Контейнер Сервис 40 Тест', '26 Бакинских Комиссаров'),
    ('часы настенные', 'Доставка 24 Тест', 'Доставочная'), ('местные сувениры', 'Ставка Плюс Тест', '3-я Складская'), ('ценники', 'Тариф Тест', '9 Января'), ('спорттовары', 'Порт Тест', '1 Мая')])
def test_words_inside_names_do_not_confuse(goods, name, street):
    f = {k: x['value'] for k, x in fill({}, LETTER.format(goods=goods, name=name, street=street)).items()}
    assert [f[k] for k in ('containers', 'places', 'net_kg', 'gross_kg', 'ready_from', 'ready_to', 'delivery_to', 'empty', 'sender_inn', 'rate', 'tare_kg')] == \
        ['3', '540', '61200', '62800', '05.06.2028', '07.06.2028', '30.06.2028', 'Нет', '9900012121', '', '']


def test_container_number_with_a_space_is_not_a_customs_code():
    f = fill({}, 'Груз: плиты, ГНГ 44111400, ТН ВЭД 4411149000. Контейнер TCNU 123456 0, 40HC')
    assert (f['tnved']['value'], f['gng']['value']) == ('4411149000', '44111400')


def test_price_of_the_right_forwarder_stays_when_its_name_was_not_found():
    deal = '''ДОГОВОР ТРАНСПОРТНОЙ ЭКСПЕДИЦИИ № СТ-5 от 05.05.2027
ТОО «Степь Транс Тест», именуемое в дальнейшем «Экспедитор», и ООО «Наша Логистика Тест», ИНН 9900001010, именуемое в дальнейшем «Клиент», заключили договор.
2. Стоимость перевозки контейнера 40 футов: 268 000 рублей.'''
    f = fill({'rate': '268000', 'service': 'Перевозка контейнера 40 футов, 268 000 рублей'}, deal)
    assert f['rate']['value'] == '268000' and '268 000' in f['service']['value'] and 'Степь Транс' in f['forwarder_name']['value']
