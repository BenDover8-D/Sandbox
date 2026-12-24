import copy
import json
import os
import re
import sys
from datetime import datetime

import pytest
from lxml import etree

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'app'))
import epe  # noqa: E402

WHO = 'Петров Пётр Петрович'
NOW = datetime(2026, 12, 24, 18, 5, 9)


def order(s, **more):
    with open(os.path.join(ROOT, 'primer', s, 'otvet.json'), encoding='utf-8') as f:
        return {**json.load(f)['fields'], 'number': '35', 'date': '24.12.2026', **more}


def make(values, numbers=(), signer=WHO, **more):
    return epe.build(values, list(numbers), signer, version='0.7', now=NOW, **more)


@pytest.fixture(scope='module')
def schema():
    """Схема XSD из таблиц приказа: проверяет готовый файл отдельно от программы, в том числе порядок элементов."""
    def simple(form, values):
        m = re.fullmatch(r'([TN])\((=?)(\d+)(?:([-.])(\d*))?\)', form)
        if m[1] == 'N':
            rules = f'<xs:totalDigits value="{m[3]}"/><xs:fractionDigits value="{m[5] or 0}"/>'
        else:
            rules = f'<xs:minLength value="{m[3]}"/><xs:maxLength value="{m[3] if m[2] else m[5]}"/>'
        listed = ''.join(f'<xs:enumeration value="{v}"/>' for v in values)
        return f'<xs:simpleType><xs:restriction base="xs:{"decimal" if m[1] == "N" else "string"}">{rules}{listed}</xs:restriction></xs:simpleType>'

    def element(code, sign, inner, kind='', free=False):
        return (f'<xs:element name="{code}" minOccurs="{0 if free or sign[0] != "О" else 1}" maxOccurs="{"unbounded" if "М" in sign else 1}"'
                + (f' type="{kind}"/>' if kind else f'>{inner}</xs:element>'))
    types = ''
    for table, rules in epe.FORMAT.items():
        inner, attrs = '', ''
        for code, (kind, form, sign, ref, values) in rules.items():
            free = code in epe.ONE_OF.get(table, ())
            if kind == 'А':
                attrs += f'<xs:attribute name="{code}" use="{"optional" if free or sign[0] != "О" or "У" in sign else "required"}">{simple(form, values)}</xs:attribute>'
            else:
                inner += element(code, sign, '' if kind == 'С' else simple(form, values), f't{ref}' if kind == 'С' else '', free or 'У' in sign)
        types += f'<xs:complexType name="t{table}"><xs:sequence>{inner}</xs:sequence>{attrs}</xs:complexType>'
    return etree.XMLSchema(etree.fromstring(f'<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">{types}<xs:element name="Файл" type="t5.1"/></xs:schema>'))


def read(r, schema):
    assert not r['stop'], r['stop']
    x = etree.fromstring(r['xml'])
    assert schema.validate(x), schema.error_log
    return x


def test_loaded_containers(schema):
    r = make(order('b'), [{'number': n, 'cargo_kg': '26520'} for n in ('TSTU1234505', 'TSTU1234510', 'TSTU1234526')])
    x = read(r, schema)
    assert x.get('ИдФайл') == r['name'] and re.fullmatch(r'ON_POREXPKLT_2BM-9900002021-990001022_2BM-9900001010-990001011_0_20261224_[0-9a-f-]{36}', r['name'])
    assert x.xpath('string(//@НомДок)') == '35' and x.xpath('string(//@ДатаДок)') == '24.12.2026' and x.xpath('string(//ПодпИнфКлнт/ФИО/@Фамилия)') == 'Петров'
    assert x.xpath('string(//СвКлнт//@НаимОрг)') == 'ООО «Наша Логистика Тест»' and x.xpath('string(//СвЭксп//@ИННЮЛ)') == '9900002021'
    assert dict(x.find('.//ДогТрЭксп').attrib) == {'РеквНаимДок': 'Договор транспортной экспедиции', 'РеквНомерДок': 'МТ-204', 'РеквДатаДок': '18.05.2026'}
    assert [(c.findtext('ИдКонтейнМежд'), c.get('СумВесГруз'), c.get('ВесТара')) for c in x.iter('СвКонтейн')] == [
        ('TSTU1234505', '26520', '3800'), ('TSTU1234510', '26520', '3800'), ('TSTU1234526', '26520', '3800')]
    assert '71 500 рублей' in x.xpath('string(//СвУсл/@НаимУсл)')
    assert x.xpath('string(//СвГП//@КодСтр)') == '156' and any('временные' in n for n in r['notes'])


def test_real_participant_ids_go_into_the_name(schema):
    r = make(order('b'), ids={'9900001010': '2BM-aaa', '9900002021': '2BM-bbb'})
    read(r, schema)
    assert r['name'].startswith('ON_POREXPKLT_2BM-bbb_2BM-aaa_0_') and not any('временные' in n for n in r['notes'])


def test_missing_data_is_named_and_nothing_is_made():
    r = make({**order('b'), 'number': '', 'date': '', 'net_kg': ''}, signer='')
    assert r['xml'] is None and r['stop'] == ['Номер поручения', 'Дата поручения', 'Вес нетто, кг', 'Кто подписывает: фамилия, имя и отчество полностью']
    assert make(order('b', date='скоро'))['stop'] == ['Дата поручения «скоро» не подходит, нужно ДД.ММ.ГГГГ']
    assert make(order('b', gross_kg='много'))['stop'] == ['Вес брутто, кг «много» не подходит, нужно число']
    assert make(order('b', contract='без номера'))['stop'][0].startswith('Договор с экспедитором: нужны номер и дата')
    assert make(order('b', origin='Кения'))['stop'][0].startswith('Страна происхождения груза: программа не знает кода')
    assert 'не подходит' in make(order('b', client=order('b')['client'].replace('9900001010', '0000001010')))['stop'][0]


def test_rate_is_in_the_text(schema):
    r = make(order('c'))  # ставка стоит в таблице договора, в тексте услуги её нет
    assert 'Ставка экспедитора 88700 руб. за контейнер.' in etree.tostring(read(r, schema), encoding='unicode') and any('88700' in n for n in r['notes'])
    assert make(order('b', rate='95000'))['stop'] == ['Услуга экспедитора: в тексте другая сумма, а в поле «Ставка экспедитора за контейнер, руб.» стоит 95000. Исправьте то, что неверно']


def test_empty_containers_are_the_cargo(schema):
    r = make(order('b', empty='Да', cargo='Контейнеры 40HC, ГНГ 99310000', gng='99310000', tnved=''))
    x = read(r, schema)
    boxes = list(x.iter('СвКонтейн'))
    assert len(boxes) == 3 and {(c.get('ИспКонтейн'), c.get('ПредКонтейн'), c.get('ВесТара')) for c in boxes} == {('1', '1', '3800')}
    assert x.xpath('string(//@ПрзПрвз)') == '2' and 'Порожний контейнер. ' in etree.tostring(x, encoding='unicode')
    assert make(order('b', empty='Да', tare_kg=''))['stop'] == ['Тара одного контейнера, кг']


def test_parties(schema):
    assert epe.split_party('ООО «Ромашка», ИНН/КПП 7700000001/770001001, ОГРН 1020000000001, 101000, г. Москва, ул. Мира, д. 1') == {
        'name': 'ООО «Ромашка»', 'inn': '7700000001', 'kpp': '770001001', 'ogrn': '1020000000001', 'address': '101000, г. Москва, ул. Мира, д. 1'}
    assert epe.split_party('ТОО «Пример Агро», БИН 000000000404')['other'] == '000000000404'
    assert epe.split_party('АО «Образец», 101000, г. Москва, ул. Мира, д. 1, ИНН 7700000001')['address'] == '101000, г. Москва, ул. Мира, д. 1'
    assert epe.split_contract('Договор ТЭО № 15/ТЭ от 01.02.2026 г.')[:2] == ('Договор ТЭО', '15/ТЭ') and not epe.split_contract('Договор № 5')
    x = read(make(order('b', sender_name='ИП Образцова Мария Тестовна, ИНН 990000000165')), schema)
    assert x.xpath('string(//СвГО//СвИП/@ИННФЛ)') == '990000000165' and x.xpath('string(//СвГО//ФИО/@Имя)') == 'Мария'
    x = read(make(order('c')), schema)
    assert x.xpath('string(//СвГО//СвИнНеУч/@Идентиф)') == '000000000404' and x.xpath('string(//СвГО//СвИнНеУч/@КодСтр)') == '398'


def test_own_check_agrees_with_the_schema(schema):
    """errors() и схема построены по одним таблицам, но проверяют по-разному: на испорченных данных обе должны возразить."""
    good = make(order('b'))
    for old, new in (('ВерсФорм="5.01"', 'ВерсФорм="5.02"'), ('НомДок="35"', ''), ('КНД="1110486"', 'КНД="111"')):
        assert old in good['xml'].decode()
        assert not schema.validate(etree.fromstring(good['xml'].decode().replace(old, new).encode()))
    data = {'ИдФайл': 'x', 'ВерсПрог': 'y', 'ВерсФорм': '5.02', 'Документ': {}}
    before = copy.deepcopy(data)
    assert {'Файл/ВерсФорм', 'Файл/Документ/КНД'} <= {'/'.join(('Файл', *p)) for p, _, _ in epe.errors(data)} and data == before
