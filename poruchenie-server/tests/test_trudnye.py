"""Ошибки самых трудных комплектов экзамена, каждая в нескольких формулировках. ИИ здесь не нужен: его ответ задан."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'app'))
import check
import strany
import uliki
import um

US = 'ООО «Наша Логистика Тест»'


def fill(answer, *texts, names=()):
    docs = [(names[i] if i < len(names) else f'{i}.docx', t) for i, t in enumerate(texts)]
    fields = um.rules(answer, docs, US, [], None)['fields']
    return {k: f['value'] for k, f in fields.items()}


@pytest.mark.parametrize('text, right', [
    ('двадцать две паллеты по полторы тонны', '22 паллеты по 1,5 тонны'), ('сто пятьдесят шесть тонн', '156 тонн'), ('тысяча двести мешков', '1200 мешков'), ('21 тысяча килограммов', '21000 килограммов'),
    ('36 тыс. шт.', '36000 шт.'), ('двадцать одна тонна', '21 тонна'), ('пять сороковок', '5 сороковок'), ('полтонны', '0,5 тонны'), ('три тысячи кг', '3000 кг'), ('по одной тонне', 'по 1 тонне'),
    ('в одном контейнере', 'в одном контейнере'), ('вес одной связки', 'вес одной связки'), ('30 тыс. руб', '30 тыс. руб'), ('четыре дня', 'четыре дня'), ('в два яруса', 'в два яруса')])
def test_words_to_digits(text, right):
    assert check.digits(text) == right


BOX3 = 'Контейнеры: 3 x 40HC. '


@pytest.mark.parametrize('text, net, gross', [
    ('Количество: 12 шт., по 4 шт. в контейнере. Вес одной единицы: нетто 1 720 кг, брутто 1 790 кг.', 20640, 21480),
    ('Quantity: 12 pcs, 4 pcs per container. Weight per unit: net 1,720 kg, gross 1,790 kg.', 20640, 21480),
    ('Всего 12 ящиков, по четыре ящика в контейнере. Нетто одного ящика 1 720 кг, брутто 1 790 кг.', 20640, 21480),
    ('Мотоциклы, 12 штук. Масса одной штуки: нетто 1 720 кг, брутто 1 790 кг.', 20640, 21480),
    ('Масса без упаковки, кг | 36480\nМасса с упаковкой, кг | 41040', 36480, 41040),
    ('Вес без упаковки: 36 480 кг, вес с упаковкой: 41 040 кг', 36480, 41040),
    ('Нетто тридцать шесть тонн, брутто сорок одна тонна', 36000, 41000),
    ('Net weight per unit: 20,000 kg, gross weight per unit: 21,000 kg.', 60000, 63000)])
def test_weights(text, net, gross):
    got = fill({'containers': '3', 'cargo': 'станки'}, BOX3 + '\n' + text)
    assert (got['net_kg'], got['gross_kg']) == (str(net), str(gross))


def test_ton_bags_are_not_multiplied():
    got = fill({'containers': '6', 'net_kg': '156000', 'places': '156', 'cargo': 'соль'}, 'Всего отгружаем 156 тонн в биг-бэгах по одной тонне, в двадцатифутовый контейнер ставим по 26 биг-бэгов. Контейнеров шесть.')
    assert got['net_kg'] == '156000' and got['places'] == '156' and got['containers'] == '6'


@pytest.mark.parametrize('text, right', [
    ('Готовим ноябрьскую партию: пять сороковок. Грузим по два контейнера в день, последний уйдёт 10-го.', 5), ('Нужны десять двадцаток, подаём по три контейнера в смену', 10), ('Отправляем 4 сорокафутовых контейнера, выставляем по 2 контейнера в сутки', 4),
    ('Двадцать контейнеров 40 футов', 20), ('Двадцать два контейнера под рапс', 22)])
def test_containers(text, right):
    assert uliki.boxes([('a.docx', text)])[0] == right


@pytest.mark.parametrize('text, right', [
    ('Код THI / ЕТСНГ | 47032100 / 431056', {'gng': '47032100', 'etsng': '431056'}), ('ЕТСНГ / ГНГ | 091069 / 44071200', {'gng': '44071200', 'etsng': '091069'}), ('Код ТН ВЭД/ГНГ | 4703210000/47032100', {'tnved': '4703210000', 'gng': '47032100'}),
    ('ТН ВЭД / ЕТСНГ: 4703210000 / 431056', {'tnved': '4703210000', 'etsng': '431056'}), ('ИНН / КПП | 9900001010 / 990001011', {})])
def test_codes_in_pairs(text, right):
    assert {k: next(iter(v)) for k, v in uliki.codes([('a', text)]).items() if v} == right


def test_pieces_are_places():
    got = fill({'containers': '3', 'places': '3', 'cargo': 'шины'}, 'Количество шин | 2 550 шт. в 3 контейнерах 40HC\nОбщий вес | 21 930 кг, упаковки нет')
    assert got['places'] == '2550' and got['containers'] == '3'


H = 'Заявка № 12 от 18.10.2027\n'


@pytest.mark.parametrize('text, right', [
    ('Выставим груз к погрузке 8 ноября, грузим по два контейнера в день, последний уйдёт 10-го.', ('08.11.2027', '10.11.2027', '', '')),
    ('Вывозить можно с 6 декабря, последний контейнер отдадим 9 декабря.', ('06.12.2027', '09.12.2027', '', '')),
    ('Первые два контейнера погрузим 8 ноября, последний 12-го.', ('08.11.2027', '12.11.2027', '', '')),
    ('Отгрузку начинаем 3 ноября 2027 года, заканчиваем 7-го. Доставить до 20 декабря.', ('03.11.2027', '07.11.2027', '20.12.2027', '20.12.2027')),
    ('Погрузка 8 ноября, последний срок доставки 20 декабря.', ('08.11.2027', '08.11.2027', '20.12.2027', '20.12.2027')),
    ('Погрузка с 28 декабря 2027 года по 3 января, доставить до 1 февраля.', ('28.12.2027', '03.01.2028', '01.02.2028', '01.02.2028'))])
def test_last_container(text, right):
    got = fill({}, H + text)
    assert tuple(got[k] for k in ('ready_from', 'ready_to', 'delivery_from', 'delivery_to')) == right


@pytest.mark.parametrize('text', ['Отправить хотят 22 ноября, на месте груз должен быть к 5 декабря.', 'Погрузка 22 ноября, доставка до 5 декабря.'])
def test_one_pair_for_both(text):
    """ИИ записал «22 ноября – 5 декабря» и в готовность, и в доставку"""
    got = fill({'ready_from': '22.11.2027', 'ready_to': '05.12.2027', 'delivery_from': '22.11.2027', 'delivery_to': '05.12.2027'}, H + text)
    assert (got['ready_from'], got['ready_to'], got['delivery_from'], got['delivery_to']) == ('22.11.2027', '22.11.2027', '05.12.2027', '05.12.2027')


def test_arrival_at_a_port_on_the_way():
    booking = 'BOOKING CONFIRMATION\nPort of Loading: Haiphong\nPort of Discharge: Vladivostok\nPlace of Delivery: Selyatino, Moscow region\nETD Haiphong: 08 Dec 2027\nETA Vladivostok: 20 Dec 2027'
    got = fill({'route': 'Хайфон – Владивосток – Селятино'}, booking, 'Дата: 29.11.2027\nГруз нужен нам до 1 февраля.')
    assert got['delivery_to'] == '01.02.2028' and got['destination'] == 'Selyatino, Moscow region'


DEAL = f'Договор транспортной экспедиции № ТЛ-31 от 18.06.2027\n{US}, ИНН 9900001010, именуемое «Клиент», и ООО «ТаёжЛогистик Тест», ИНН 9900034344, именуемое «Экспедитор», заключили договор.\n3. Ставки согласуются в приложениях и дополнительных соглашениях к договору.\n'
WHO = {'forwarder_name': 'ООО «ТаёжЛогистик Тест»', 'forwarder_inn': '9900034344', 'contract': 'Договор № ТЛ-31 от 18.06.2027'}
TARIFF = ('Приложение № 2 от 12.10.2027 к договору № ТЛ-31 от 18.06.2027, ООО «ТаёжЛогистик Тест»\nСтавки, рублей за гружёный контейнер:\nМаршрут | 20DC | 40HC\nКиров-Котласский – Забайкальск – Сиань | 176 000 | 228 000\nКиров-Котласский – Достык – Сиань | 189 000 | 241 500\n'
          'Киров-Котласский – Достык – Чэнду | 193 000 | 247 000\nСтавки сквозные: платформа, тариф по РФ, Казахстану и Китаю, контейнер.')


@pytest.mark.parametrize('answer', [{}, {'rate': '189000'}, {'rate': '193000', 'route': 'Киров-Котласский – Достык – Сиань'}, {'route': 'Киров-Котласский – Забайкальск – Сиань', 'rate': '228000'},
                                    {'service': 'Ставки согласуются в приложениях и дополнительных соглашениях к договору.'}, {'service': 'Ставки сквозные: платформа, тариф по РФ, Казахстану и Китаю, контейнер.'}])
@pytest.mark.parametrize('ask', ['Готовим партию в Сиань, пять сороковок. Идём через Достык, как и в прошлый раз.', 'Перевозка из Кирова в Сиань через Достык, 5 контейнеров 40 футов.'])
def test_the_border_named_in_the_request(answer, ask):
    got = fill(WHO | answer, H + ask, DEAL, TARIFF, names=('письмо.txt', 'договор.docx', 'приложение.docx'))
    assert got['route'] == 'Киров-Котласский - Достык - Сиань' and got['rate'] == '241500'
    assert '241 500' in got['service'] and 'платформа' in got['service'] and 'согласуются' not in got['service']


def test_latin_route_takes_russian_names():
    tariff = 'Приложение № 12 от 22.10.2027 к договору № ТЛ-31 от 18.06.2027, ООО «ТаёжЛогистик Тест»\nСтоимость услуг, рублей за контейнер:\nНаправление | 20DC | 40HC\nХайфон – Владивосток – Селятино | 372 000 | 505 000\nВладивосток – Селятино | 214 000 | 298 000\nВ стоимость включены морской фрахт, платформа и железнодорожный тариф.'
    got = fill(WHO | {'route': 'Haiphong-Vladivostok-Selyatino'}, 'Port of Loading: Haiphong\nPlace of Delivery: Selyatino\nEquipment: 2 x 40HC', DEAL, tariff, names=('booking.pdf', 'договор.docx', 'приложение.docx'))
    assert got['route'] == 'Хайфон - Владивосток - Селятино' and got['rate'] == '505000' and '505 000' in got['service'] and 'фрахт' in got['service']


@pytest.mark.parametrize('a, b, right', [('Haiphong', 'Хайфон', True), ('Selyatino', 'Селятино', True), ("Xi'an", 'Сиань', True), ('Khabarovsk', 'Хабаровск', True), ('Yekaterinburg', 'Екатеринбург', True), ('Zabaikalsk', 'Забайкальск', True), ('Bely Rast', 'Белый Раст', True),
                                         ('Omsk', 'Томск', False), ('Tomsk', 'Омск', False), ('Moscow', 'Минск', False), ('Shanghai', 'Шэньчжэнь', False), ('Hanoi', 'Хайфон', False), ('Омск', 'Омск', False)])
def test_alike(a, b, right):
    assert strany.alike(a, b) is right


def test_address_without_the_tax_number():
    got = fill({'receiver_name': 'ООО «Дачный Мир Тест», ИНН 9900059596'}, 'Consignee: OOO "Dachny Mir Test", INN 9900059596, 142000, Moscow region, Domodedovo, Sadovaya-Testovaya St., 7, Russia')
    assert got['receiver_address'].startswith('142000')


def test_second_answer_cannot_overload_a_container():
    """ИИ на второй вопрос умножил вес всей партии на число контейнеров"""
    docs = [('a.docx', 'Контейнеры: 3 x 40HC\nСоглашение о весе: нетто 36 480 кг')]
    found = um.rules({'containers': '3', 'net_kg': '36480', 'cargo': 'станки'}, docs, US, [], {'net_kg': {'osnovanie': 'нетто 36 480 кг на контейнер', 'znachenie': '3*36480'}})['fields']
    assert found['net_kg']['value'] == '36480'
