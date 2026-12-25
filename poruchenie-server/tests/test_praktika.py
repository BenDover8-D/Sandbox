"""Письма, заявки, накладные, переписка и договоры в непривычном виде (tests/praktika.json, всё вымышлено).
Каждый случай проверяется дважды: ИИ ничего не нашёл, и поля выводит программа; ИИ ответил верно, и программа не должна его испортить."""
import json
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'app'))
import uliki
import um
from check import squash

US = 'ООО «Наша Логистика Тест»'
with open(os.path.join(HERE, 'praktika.json'), encoding='utf-8') as f:
    CASES = json.load(f)


# «!» в начале названия: без ответа ИИ поле остаётся пустым, проверяется только то, что программа не портит верный ответ
PAIRS = [(c, mode) for c in CASES for mode in (('верно',) if c['name'][0] == '!' else ('пусто', 'верно'))]


@pytest.mark.parametrize('case, mode', PAIRS, ids=[f'{c["name"]}-{mode}' for c, mode in PAIRS])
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


@pytest.mark.parametrize('name, text, want', [
    ('д.docx', "Ставка 402.000 руб. за 40', 101'000 р. за 20'", "Ставка 402 000 руб. за 40', 101 000 руб. за 20'"),
    ('д.docx', 'Вес 24.500 т, с 12.05.2027 по 13.06.2027, код 8516.79.7000', 'Вес 24.500 т, с 12.05.2027 по 13.06.2027, код 8516.79.7000'),
    ('п.txt', 'Мест 1.582, брутто 77.400 кг', 'Мест 1 582, брутто 77 400 кг'),
    ('в.xlsx', 'Вес, т | 31.160', 'Вес, т | 31.160'),
    ('п.txt', '186,5 т.р. за контейнер', '186,5 тыс. руб. за контейнер'),
    ('п.txt', 'Склад на берегу р. Волга, д. 5', 'Склад на берегу р. Волга, д. 5'),
    ('п.txt', '2\u00a0ктк  40 фут., 43\u202f100 кг', '2 контейнер 40 фут., 43 100 кг'),
    ('п.txt', 'ООО «КТК Транс Тест»', 'ООО «КТК Транс Тест»'),
    ('п.txt', 'Контейнер\tМест\n1\t410\n2\t410', 'Контейнер | Мест\n1 | 410\n2 | 410'),
    ('п.txt', 'А;Б;В\n1;2;3', 'А | Б | В\n1 | 2 | 3'),
    ('п.txt', 'груз: чай; кофе; вода', 'груз: чай; кофе; вода'),
    ('п.txt', 'Заявка N 41 к договору N ВЭ-3', 'Заявка № 41 к договору № ВЭ-3'),
])
def test_tidy(name, text, want):
    """Числа, рубли, таблицы и номера в непривычном оформлении приводятся к одному виду, а даты, коды и тонны остаются как были."""
    assert uliki.tidy(name, text) == want


def test_row_without_first_cell_after_sum():
    """Строка таблицы с пустой первой ячейкой сразу после суммы в тексте не роняет разбор ставок."""
    text = 'ДОГОВОР № 5 от 01.02.2027\n1 500 руб. в сутки за простой\n | 20 футов | 40 футов\nВорсино – Достык | 150 000 | 210 000'
    assert {r['sum'] for r in uliki.rates([('д.docx', text)]) if not r['dead']} <= {150000, 210000}


@pytest.mark.parametrize('before, after', [
    ('Состояние контейнера: ☐ порожний ☒ гружёный', 'Состояние контейнера: гружёный'), ('Порожний ☐ Гружёный ☒', 'Гружёный'), ('Опасный груз: [ ] да [x] нет, погрузка 5 мая', 'Опасный груз: нет, погрузка 5 мая'),
    ('☐ порожний\n☒ гружёный\nМест: 5', 'гружёный\nМест: 5'), ('Тип: [ ] 20DC [x] 40HC [ ] 45HC', 'Тип: 40HC'), ('☐ Опасный груз', '☐ Опасный груз'), ('Погрузка [ ] утро [ ] вечер', 'Погрузка [ ] утро [ ] вечер'),
    ('■ Груз: чай\n□ Мест: 5\n□ Вес: 100 кг', '■ Груз: чай\n□ Мест: 5\n□ Вес: 100 кг'), ('✓ Груз: чай\n✓ Мест: 5', '✓ Груз: чай\n✓ Мест: 5')])
def test_ticked(before, after):
    """В бланке с галочками остаётся только отмеченное."""
    assert uliki.ticked(before) == after


def test_wrong_letter_is_corrected_by_the_document():
    text = 'Груз: кирпич огнеупорный, код 6902209900\nВезём фанеру берёзовую, 40 листов'
    of = lambda cargo: (f := fill({'cargo': cargo}, text)['cargo'])['value'] + '/' + f['status']
    assert of('кирпир огнеупорный, код 6902209900') == 'кирпич огнеупорный, код 6902209900/ok' and of('Киприч огнеупорный') == 'Кирпич огнеупорный/ok'
    assert of('Фанера берёзовая') == 'Фанера берёзовая/check' and of('фанера') == 'фанера/check'  # другой падеж это не ошибка
    text = 'Груз: ткпнь полиэфирная в рулонах'
    assert of('ткань полиэфирная в рулонах') == 'ткань полиэфирная в рулонах/check'  # ошибся тот, кто писал письмо: таких слов не бывает


PAST = {'number': '71', 'date': '20.12.2027', 'client': US, 'forwarder_name': 'ООО «ПортЛайн Тест»', 'sender_name': 'АО «Фанера Тест»', 'cargo': 'Фанера берёзовая', 'route': 'Парфино – Алматы-1', 'receiver_name': 'ТОО «Алма Тест»',
        'rate': '163000', 'service': '163 000 рублей за контейнер 40 футов, включая платформу и тариф', 'empty': 'Нет', 'containers': '3', 'places': '54', 'net_kg': '64800'}


@pytest.mark.parametrize('said, number', [('по поручению № 71', '72'), ('как в поручении 71', '72'), ('Повторите, пожалуйста, поручение № 71', '72'), ('Поручение экспедитору № 80', '80')])
def test_number_of_an_earlier_order_is_not_ours(said, number):
    docs = [('письмо.docx', f'Письмо от 02.02.2028\nПовторите перевозку фанеры. {said}. Контейнеров нужно два. Погрузка 21 февраля 2028 года.')]
    invented = {'osnovanie': 'Приложение 1, п. 2.1', 'znachenie': 'Ставка экспедитора за один контейнер составляет 21 000 рублей'}
    f = um.rules({'number': re.search(r'\d+', said)[0], 'containers': '2', 'cargo': 'Фанера'}, docs, US, [PAST], {'service': invented})['fields']
    assert f['number']['value'] == number
    if number == '72':
        assert (f['rate']['value'], f['service']['value'], f['places']['value']) == ('163000', PAST['service'], '36')


def test_our_company_is_not_the_receiver_by_itself():
    letter = 'Письмо от 02.02.2028\nПросим вас отправить плиту, 2 контейнера 40HC, погрузка 21 февраля.'
    f = fill({'receiver_name': US}, f'{US}\n{letter}')
    assert f['receiver_name']['status'] == 'check' and 'наша компания' in f['receiver_name']['note']
    assert fill({'receiver_name': US}, f'{letter}\nГрузополучатель: {US}')['receiver_name']['status'] == 'ok'
