"""Похожие буквы и цифры: распознавание и люди путают алфавиты, а программа должна видеть слово целиком. Все данные вымышленные."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'app'))

import bukvy
import um
import vyvod

US = 'ООО «Наша Логистика Тест»'


@pytest.mark.parametrize('was, now', [
    ('Cтавка 100 000 рублей', 'Ставка 100 000 рублей'),
    ('OOO «Рога Тест»', 'ООО «Рога Тест»'),
    ('г. Аlmaty, Demo Street, 5', 'г. Almaty, Demo Street, 5'),
    ('Груз: экскаватор CAT 320, цемент CEMEX', 'Груз: экскаватор CAT 320, цемент CEMEX'),  # чужие слова из похожих букв остаются
    ('котёл МТ-204, контейнер 40HC, 2 x 20DC', 'котёл МТ-204, контейнер 40HC, 2 x 20DC'),
    ('Shanghai Demo Co., Ltd', 'Shanghai Demo Co., Ltd')])
def test_one_alphabet_in_a_word(was, now):
    assert bukvy.words(was) == now


@pytest.mark.parametrize('was, now', [
    ('2 контейнера 40НС и 200С', '2 контейнера 40HC и 20DC'),
    ('нетто 24 500 kr', 'нетто 24 500 кг'),
    ('к договору № T30-27/045 от 10.01.2027', 'к договору № ТЭО-27/045 от 10.01.2027'),
    ('Qingdao Demo Co., Ца', 'Qingdao Demo Co., Ltd'),
    ('MHH 9900001010', 'ИНН 9900001010'),
    ('Вес брутто, т | 119;25', 'Вес брутто, т | 119,25'),
    ('1 | 07. 06. 2027 | 74, 3 | 72; 5', '1 | 07.06.2027 | 74,3 | 72,5')])
def test_words_and_numbers_of_a_scan(was, now):
    assert bukvy.scanned(was) == now


@pytest.mark.parametrize('was, now', [
    ('TSTU41O2O20', 'TSTU4102020'), ('TSTU 410202 0', 'TSTU4102020'), ('TST04102020', 'TSTU4102020'),
    ('15104102014, TSTU4102020', 'TSTU4102014, TSTU4102020'),  # буквы такие же, как у соседа
    ('15104102014', '15104102014'), ('тел. 89101234567', 'тел. 89101234567'),  # без соседа это просто число
    ('TSTU41O2O21', 'TSTU41O2O21')])  # контрольная цифра не сходится
def test_box_number_of_a_scan(was, now):
    assert bukvy.scanned(was) == now


@pytest.mark.parametrize('mine, theirs, better', [
    ('394000, г. Воронеж, ул. Лесная, 3', '394000, г. Воронех, ул. Лесная, 3', True),
    ('ООО «Наманган Ип Тест»', 'ООО «Наманган Un Тест»', True),
    ('Уси - Забайкальск', 'Yen - Забайкальск', True),
    ('ООО «Рога Тест»', 'ООО «Копыта Тест»', False),
    ('ТОО «Арман Трейд Тест»', 'ТОО «Arman Trade Тест»', False),  # ИИ перевёл название, а его надо списать
    ('г. Самара, ул. Мира, 1', 'г. Сызрань, ул. Мира, 1', False)])
def test_word_spoiled_by_the_scan(mine, theirs, better):
    assert bukvy.mended(mine, theirs) == better


def rules(text, **answer):
    return um.rules(answer, [('Заявка.pdf', text)], US, [], None)['fields']


def test_answer_keeps_the_town_the_scan_has_spoiled():
    f = rules('Грузоотправитель: ООО «Шкаф Тест», 394000, г. Воронех, ул. Лесная, 3', sender_name='ООО «Шкаф Тест»', sender_address='394000, г. Воронеж, ул. Лесная, 3')
    assert (f['sender_address']['value'], f['sender_address']['status']) == ('394000, г. Воронеж, ул. Лесная, 3', 'check') and 'Воронех' in f['sender_address']['note']


@pytest.mark.parametrize('said', ['117000', '1170000', ''])
def test_weight_that_lost_its_comma(said):
    f = rules('Контейнеры | 5 x 20DC\nВес нетто, т | 1170\nВес брутто, т | 119,25', containers='5', net_kg=said, gross_kg='119250')
    assert (f['net_kg']['value'], f['net_kg']['status'], f['gross_kg']['value']) == ('117000', 'check', '119250') and 'запятая' in f['net_kg']['note']
