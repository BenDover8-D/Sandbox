import copy
import json
import os
import re
import sys
from datetime import datetime

from lxml import etree

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, 'app'), os.path.join(ROOT, 'tools')]
import epe  # noqa: E402
from lozhnyj_kontur import problems  # noqa: E402

WHO = 'Петров Пётр Петрович'
NOW = datetime(2026, 12, 24, 18, 5, 9)


def order(s, **more):
    with open(os.path.join(ROOT, 'primer', s, 'otvet.json'), encoding='utf-8') as f:
        return {**json.load(f)['fields'], 'number': '35', 'date': '24.12.2026', **more}


def make(values, numbers=(), signer=WHO, **more):
    return epe.build(values, list(numbers), signer, version='0.7', now=NOW, **more)


def read(r):
    """Разбирает готовый файл и сверяет его с официальной схемой ФНС, той же, что даёт Контур."""
    assert not r['stop'], r['stop']
    assert not (bad := problems(r['xml'], r['name'])), bad
    return etree.fromstring(r['xml'])


def test_loaded_containers():
    r = make(order('b'), [{'number': n, 'cargo_kg': '26520'} for n in ('TSTU1234505', 'TSTU1234510', 'TSTU1234526')])
    x = read(r)
    assert x.get('ИдФайл') == r['name'] and re.fullmatch(r'ON_POREXPKLT_2BM-9900002021-990001022_2BM-9900001010-990001011_0_20261224_[0-9a-f-]{36}', r['name'])
    assert x.xpath('string(//@НомДок)') == '35' and x.xpath('string(//@ДатаДок)') == '24.12.2026' and x.xpath('string(//ПодпИнфКлнт/ФИО/@Фамилия)') == 'Петров'
    assert x.xpath('string(//СвКлнт//@НаимОрг)') == 'ООО «Наша Логистика Тест»' and x.xpath('string(//СвЭксп//@ИННЮЛ)') == '9900002021'
    assert dict(x.find('.//ДогТрЭксп').attrib) == {'РеквНаимДок': 'Договор транспортной экспедиции', 'РеквНомерДок': 'МТ-204', 'РеквДатаДок': '18.05.2026'}
    assert [(c.findtext('ИдКонтейнМежд'), c.get('СумВесГруз'), c.get('ВесТара')) for c in x.iter('СвКонтейн')] == [
        ('TSTU1234505', '26520', '3800'), ('TSTU1234510', '26520', '3800'), ('TSTU1234526', '26520', '3800')]
    assert [e.text for e in x.iter('НомКонтейн')] == ['1', '2', '3']  # груз привязан к контейнерам, иначе Контур файл не примет
    assert '71 500 рублей' in x.xpath('string(//СвУсл/@НаимУсл)')
    assert x.xpath('string(//СвГП//@КодСтр)') == '156' and any('временные' in n for n in r['notes'])


def test_real_participant_ids_go_into_the_name():
    r = make(order('b'), ids={'9900001010': '2BM-aaa', '9900002021': '2BM-bbb'})
    read(r)
    assert r['name'].startswith('ON_POREXPKLT_2BM-bbb_2BM-aaa_0_') and not any('временные' in n for n in r['notes'])


def test_missing_data_is_named_and_nothing_is_made():
    r = make({**order('b'), 'number': '', 'net_kg': ''}, signer='')
    assert r['xml'] is None and r['stop'] == ['Номер поручения', 'Вес нетто, кг', 'Кто подписывает: фамилия, имя и отчество полностью']
    r = make(order('b', date=''))
    assert read(r).xpath('string(//@ДатаДок)') == '24.12.2026' and 'сегодняшняя' in r['notes'][0]
    assert make(order('b', date='скоро'))['stop'] == ['Дата поручения «скоро» не подходит, нужно ДД.ММ.ГГГГ']
    assert make(order('b', gross_kg='много'))['stop'] == ['Вес брутто, кг «много» не подходит, нужно число']
    assert make(order('b', contract='без номера'))['stop'][0].startswith('Договор с экспедитором: нужны номер и дата')
    assert make(order('b', origin='Кения'))['stop'][0].startswith('Страна происхождения груза: программа не знает кода')
    assert 'не подходит' in make(order('b', client=order('b')['client'].replace('9900001010', '0000001010')))['stop'][0]


def test_rate_is_in_the_text():
    r = make(order('c'))  # ставка стоит в таблице договора, в тексте услуги её нет
    assert 'Ставка экспедитора 88700 руб. за контейнер.' in etree.tostring(read(r), encoding='unicode') and any('88700' in n for n in r['notes'])
    assert make(order('b', rate='95000'))['stop'] == ['Услуга экспедитора: в тексте другая сумма, а в поле «Ставка экспедитора за контейнер, руб.» стоит 95000. Исправьте то, что неверно']


def test_empty_containers_are_the_cargo():
    r = make(order('b', empty='Да', cargo='Контейнеры 40HC, ГНГ 99310000', gng='99310000', tnved=''))
    x = read(r)
    boxes = list(x.iter('СвКонтейн'))
    assert len(boxes) == 3 and {(c.get('ИспКонтейн'), c.get('ПредКонтейн'), c.get('ВесТара')) for c in boxes} == {('1', '1', '3800')}
    assert x.xpath('string(//@ПрзПрвз)') == '2' and 'Порожний контейнер. ' in etree.tostring(x, encoding='unicode')
    assert make(order('b', empty='Да', tare_kg=''))['stop'] == ['Тара одного контейнера, кг']


def test_parties():
    assert epe.split_party('ООО «Ромашка», ИНН/КПП 7700000001/770001001, ОГРН 1020000000001, 101000, г. Москва, ул. Мира, д. 1') == {
        'name': 'ООО «Ромашка»', 'inn': '7700000001', 'kpp': '770001001', 'ogrn': '1020000000001', 'address': '101000, г. Москва, ул. Мира, д. 1'}
    assert epe.split_party('ТОО «Пример Агро», БИН 000000000404')['other'] == '000000000404'
    assert epe.split_party('АО «Образец», 101000, г. Москва, ул. Мира, д. 1, ИНН 7700000001')['address'] == '101000, г. Москва, ул. Мира, д. 1'
    assert epe.split_contract('Договор ТЭО № 15/ТЭ от 01.02.2026 г.')[:2] == ('Договор ТЭО', '15/ТЭ') and not epe.split_contract('Договор № 5')
    x = read(make(order('b', sender_name='ИП Образцова Мария Тестовна, ИНН 990000000165')))
    assert x.xpath('string(//СвГО//СвИП/@ИННФЛ)') == '990000000165' and x.xpath('string(//СвГО//ФИО/@Имя)') == 'Мария'
    x = read(make(order('c')))
    assert x.xpath('string(//СвГО//СвИнНеУч/@Идентиф)') == '000000000404' and x.xpath('string(//СвГО//СвИнНеУч/@КодСтр)') == '398'


def test_draft_with_gaps():
    """Черновик, который допишут в Контуре: всё, что известно, в нём есть, негодных значений нет, а пропуски названы."""
    r = make(order('b', number='', net_kg='', contract='', forwarder_details='', forwarder_inn='', tnved='12'), signer='', gaps=True)
    assert {'Номер поручения', 'Вес нетто, кг', 'Договор с экспедитором', 'Код ТН ВЭД «12» не подходит'} <= set(r['stop']), r['stop']
    x = etree.fromstring(r['xml'])
    assert not x.xpath('//@НомДок | //@ВесНетто | //ДогТрЭксп | //@КодТовНом | //СвЭксп') and x.xpath('string(//СвКлнт//@ИННЮЛ)') == '9900001010'
    assert make(order('b'), gaps=True)['stop'] == [] and make({}, signer='', gaps=True)['xml']


def leaves(x, path=()):
    for k, v in x.items():
        for i, y in enumerate(v) if isinstance(v, list) else [(None, v)]:
            yield from leaves(y, (*path, (k, i))) if isinstance(y, dict) else [(*path, (k, i))]


def test_own_check_misses_nothing_the_schema_forbids():
    """Программа проверяет файл сама, чтобы назвать поле простыми словами. Портим файл по одному месту: всё, против чего возражает официальная схема, должна заметить и она."""
    seen = 0
    for good in (order('b'), order('c', sender_name='ИП Образцова Мария Тестовна, ИНН 990000000165'), order('b', empty='Да', cargo='Контейнеры 40HC, ГНГ 99310000', gng='99310000', tnved='')):
        data = []
        keep, epe.text = epe.text, lambda x: data.append(x) or keep(x)
        try:
            name = make(good)['name']
        finally:
            epe.text = keep
        for path in leaves(data[0]):
            for new in (None, 'x' * 2100, '0', '9'):
                bad = copy.deepcopy(data[0])
                at = bad
                for k, i in path[:-1]:
                    at = at[k] if i is None else at[k][i]
                k, i = path[-1]
                if new is None:
                    del at[k]
                elif i is None:
                    at[k] = new
                else:
                    at[k][i] = new
                if why := problems(epe.text(bad), bad.get('ИдФайл', name)):
                    seen += 1
                    assert epe.errors(bad), (path, new and new[:9], why)
    assert seen > 300


def test_same_contents_as_an_order_exported_from_kontur():
    """Из заявки и договора выходит поручение того же состава, что выгружает Контур: срок в сутках, вес в каждом контейнере, адреса сторон по частям."""
    v = order('b', containers='4', places='88', net_kg='84000', gross_kg='84000', tare_kg='2300', delivery_days='19', delivery_from='', delivery_to='',
              client='ООО «Наша Логистика Тест», ИНН 9900001010, КПП 990001011, адрес: 000001, г. Санкт-Петербург, вн.тер.г. муниципальный округ Пробный, ш. Образцовое, д. 7, корп. 3, этаж 4, офис 41')
    r = make(v)
    x = read(r)
    assert x.xpath('string(//УказКлнт/@СрокДостГр)') == '19' and len(x.xpath('//СвКонтейн[@СумВесГруз="21000"][@ВесТара="2300"]')) == 4
    assert any('поровну: 21000 кг' in n for n in r['notes'])
    assert dict(x.find('.//СвКлнт/Адрес/АдрРФ').attrib) == {'Индекс': '000001', 'КодРегион': '78', 'НаимРегион': 'г. Санкт-Петербург', 'Район': 'вн.тер.г. муниципальный округ Пробный',
                                                          'Улица': 'ш. Образцовое', 'Дом': 'д. 7', 'Корпус': 'корп. 3', 'Кварт': 'этаж 4, офис 41', 'ИныеСвед': '-'}
    import proshlye
    back = proshlye.from_xml(r['xml'])
    assert back['delivery_days'] == '19' and back['client'].endswith('д. 7, корп. 3, этаж 4, офис 41')
    assert not read(make({**v, 'gross_kg': '84001', 'net_kg': '84001', 'delivery_days': ''})).xpath('//@СумВесГруз | //@СрокДостГр')  # поровну не делится: не выдумываем


def test_address_in_parts_or_as_it_is():
    import adresa
    for s in ('г. Москва, Тестовый бизнес-центр, ул. Мира, 5', 'а/я 15, г. Уфа', 'Республика Казахстан, г. Астана, ул. Пробная, д. 1', 'ст. Безымянка (000001)', 'г. Неведомск, ул. Мира, д. 1', ''):
        assert adresa.split(s) is None, s
    for s, code in (('Томская область, г. Томск, ул. Мира, 1', '70'), ('Омская обл., г. Омск, ул. Мира, 1', '55'), ('Санкт-Петербург, пр-кт Мира, 5', '78'), ('г. Казань, ул. Мира, д. 7, корп. 2', '16')):
        got = adresa.split(s)
        assert got['КодРегион'] == code
        for word in re.findall(r'[А-Яа-я-]{4,}|\d+', s.replace('обл.', '')):
            assert any(word in y for y in got.values()), (s, word)


def test_latin_labels():
    p = epe.split_party('LLC «Romashka Test», INN 9900103037, KPP 990001001, OGRN 1239900000017, 601900, Kovrov, ul. Lesnaya 1')
    assert (p['name'], p['inn'], p['kpp'], p['ogrn'], p['address']) == ('LLC «Romashka Test»', '9900103037', '990001001', '1239900000017', '601900, Kovrov, ul. Lesnaya 1')
    import check
    for a, b in (('INN/KPP 9900103037/990001001', 'ИНН/КПП 9900103037/990001001'), ('Inn No. 9900103037', 'ИНН No. 9900103037'), ('BIN: 990140000015', 'БИН: 990140000015'),
                 ('HOLIDAY INN 25', 'HOLIDAY INN 25'), ('INN 99001030371234', 'INN 99001030371234'), ('INN | 9900103037', 'ИНН | 9900103037')):
        assert check.labels(a) == b


def test_company_from_kazakhstan_can_be_the_client():
    r = make(order('b', client='ТОО «Наш Холдинг Тест», БИН 990140000015, 010000, г. Астана, ул. Учебная-Тестовая, д. 3'))
    x = read(r)
    assert x.xpath('string(//СвКлнт//СвИнНеУч/@КодСтр)') == '398' and x.xpath('string(//СвКлнт//СвИнНеУч/@Идентиф)') == '990140000015' and any('не из России' in n for n in r['notes'])
