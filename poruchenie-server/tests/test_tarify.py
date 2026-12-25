"""Строка тарифа по маршруту заявки: разные виды договоров, разные способы сказать, откуда и куда, и ответ ИИ верный, пустой или списанный с чужой строки.
И «как в прошлый раз», когда в договоре с тем же экспедитором тарифы на другие пути."""
import os

import pytest

from test_app import ROOT  # noqa: F401
import proshlye
import uliki
import um
import vyvod

WAYS = [('Новодвинск', 'Достык', 'Сиань', 69000, 41000, 'Новодвинска'), ('Новодвинск', 'Забайкальск', 'Сямынь', 83900, 52300, 'Новодвинска'),
        ('Кемерово', 'Наушки', 'Улан-Батор', 93500, 61200, 'Кемерово'), ('Ворсино', 'Алашанькоу', 'Чэнду', 117400, 75100, 'Ворсино')]
DEAL = ('Договор транспортной экспедиции № МТ-204 от 18.05.2026\nООО «Наша Логистика Тест», ИНН 9900001010, именуемое «Клиент», и АО «Магистраль-Тест», ИНН 9900002021, именуемое «Экспедитор», заключили договор.\n')
NEW = DEAL + 'Приложение № 2 от 01.12.2026 к договору\n'
sp = lambda n: f'{n:,}'.replace(',', ' ')
rows = lambda head, line, start=NEW: start + head + '\n' + '\n'.join(line(i, *w[:5]) for i, w in enumerate(WAYS, 1))
TARIFFS = {
    'фразы': rows('', lambda i, a, b, c, n, m: f'Ставка Экспедитора за контейнер 40 футов по маршруту {a} - {b} - {c} составляет {sp(n)} рублей, НДС 0%.'),
    'маршрут в столбце': rows('Маршрут | Ставка за контейнер 40 футов, руб.', lambda i, a, b, c, n, m: f'{a} – {b} – {c} | {sp(n)}'),
    'станции в столбцах': rows('Станция отправления | Погранпереход | Станция назначения | Ставка, руб. за контейнер', lambda i, a, b, c, n, m: f'{a} | {b} | {c} | {sp(n)}'),
    'два размера': rows('№ | Откуда | Через | Куда | 20 фут, руб. | 40 фут, руб.', lambda i, a, b, c, n, m: f'{i} | {a} | {b} | {c} | {sp(m)} | {sp(n)}'),
    'список': rows('Ставки по маршрутам, НДС 0%:', lambda i, a, b, c, n, m: f'{i}. {a} – {b} – {c}: {sp(n)} руб. за контейнер 40 футов, {sp(m)} руб. за контейнер 20 футов.'),
    'размеры строками': rows('Станция отправления | Погранпереход | Станция назначения | Тип | Ставка, руб.', lambda i, a, b, c, n, m: f'{a} | {b} | {c} | 20 фут | {sp(m)}\n{a} | {b} | {c} | 40 фут | {sp(n)}'),
    'маршрут объединён на две строки': rows('Маршрут | Тип контейнера | Ставка, руб.', lambda i, a, b, c, n, m: f'{a} – {b} – {c} | 20DC | {sp(m)}\n | 40HC | {sp(n)}'),
    'пустое примечание': rows('Маршрут | Ставка за контейнер 40 футов, руб. | Примечание', lambda i, a, b, c, n, m: f'{a} – {b} – {c} | {sp(n)}' + ' | без охраны' * (i == 2)),
    'порожние рядом': rows('Маршрут | Гружёный 40 фут, руб. | Порожний 40 фут, руб.', lambda i, a, b, c, n, m: f'{a} – {b} – {c} | {sp(n)} | {sp(m)}'),
    'старое и новое приложение': rows('Маршрут | Ставка за контейнер 40 футов, руб.', lambda i, a, b, c, n, m: f'{a} – {b} – {c} | {sp(n - 4000)}', DEAL + 'Приложение № 1 от 18.05.2026 к договору\n')
    + '\n' + rows('Приложение № 2 от 01.12.2026 к договору\nМаршрут | Ставка за контейнер 40 футов, руб.', lambda i, a, b, c, n, m: f'{a} – {b} – {c} | {sp(n)}', ''),
    'срок действия в столбце': rows('Маршрут | Ставка за 40 футов, руб. | Срок действия', lambda i, a, b, c, n, m: f'{a} – {b} – {c} | {sp(n - 5000)} | до 31.12.2026\n{a} – {b} – {c} | {sp(n)} | с 01.01.2027 по 31.03.2027'),
}
ASKS = {
    'подписи': lambda w: f'Заявка от 12.01.2027\nСтанция отправления: {w[0]}\nСтанция назначения: {w[2]}\nКартон, 2 контейнера 40 футов\nГотовность 20.01.2027',
    'из в': lambda w: f'Письмо от 12.01.2027\nДобрый день! Нужно отправить картон из {w[5]} в {w[2]}, 2 контейнера 40 футов. Груз готов 20 января.',
    'по маршруту': lambda w: f'Письмо от 12.01.2027\nПросим отправить 2 контейнера 40 футов с картоном по маршруту {w[0]} - {w[2]}. Груз готов 20 января.',
    'весь путь': lambda w: f'Письмо от 12.01.2027\nМаршрут: {w[0]} – {w[1]} – {w[2]}. Картон, 2 контейнера 40 футов. Груз готов 20 января.',
}


@pytest.mark.parametrize('said', ASKS)
@pytest.mark.parametrize('tariff', TARIFFS)
def test_row_of_the_tariff(tariff, said):
    for i, w in enumerate(WAYS):
        other = WAYS[(i + 1) % 4]
        for answer in ({'route': f'{w[0]} - {w[2]}'}, {}, {'route': ' - '.join(other[:3]), 'rate': str(other[3])}):
            r = um.rules({'forwarder_name': 'АО «Магистраль-Тест»', 'containers': '2', 'cargo': 'Картон', 'ready_from': '20.01.2027', **answer},
                         [('заявка.txt', ASKS[said](w)), ('договор.docx', TARIFFS[tariff])])['fields']
            assert (vyvod.stations(r['route']['value']), r['rate']['value']) == (list(w[:3]), str(w[3])), answer


OLD = proshlye.read(open(os.path.join(ROOT, 'primer', 'proshlye', 'Поручение 41.pdf'), 'rb').read())[1]
AGAIN = 'Письмо от 11.01.2027\nНужно снова отправить целлюлозу для Demo Paper Import Co., Ltd, всё как в прошлый раз. 3 контейнера 40 футов, готовность 25 января.'
WAY, AWAY = 'Новодвинск-Тестовая - Достык (эксп.) - Сиань', 'Кемерово - Наушки - Улан-Батор'
OTHER = DEAL + 'Приложение № 5 от 01.12.2026 к договору\nМаршрут | Ставка за контейнер 40 футов, руб.\nКемерово – Наушки – Улан-Батор | 93 500'


class Ai:
    def __init__(self, answer):
        self.answer = answer

    def extract(self, model, docs, company, progress, cancelled, *more):
        return {} if more else self.answer


@pytest.mark.parametrize('ask,deal,answer,way,rate', [
    (AGAIN, OTHER, {}, WAY, '69000'), (AGAIN, OTHER, {'route': AWAY, 'rate': '93500'}, WAY, '69000'),
    (AGAIN, OTHER + '\nНоводвинск-Тестовая – Достык (эксп.) – Сиань | 71 200', {}, WAY, '71200'),
    (AGAIN.replace('всё как в прошлый раз', 'в Улан-Батор'), OTHER, {'destination': 'Улан-Батор'}, AWAY, '93500')])
def test_route_of_the_past_order(ask, deal, answer, way, rate):
    answer = {'receiver_name': 'Demo Paper Import Co., Ltd', 'containers': '3', 'cargo': 'Целлюлоза', **answer}
    r = um.rules(answer, [('письмо.txt', ask), ('договор.docx', deal)], past=[OLD])['fields']
    assert (r['route']['value'], r['rate']['value']) == (way, rate)
    if 'rate' not in answer:  # договор лежит в папке программы, в документах его нет
        r = um.fill(Ai(answer), None, [('письмо.txt', ask)], '', lambda *a: None, lambda: False, past=[OLD], library=lambda *a: [('МТ-204: договор.docx', deal)])['fields']
        assert (r['route']['value'], r['rate']['value']) == (way, rate)


def test_station_in_a_phrase():
    import re
    seen = lambda name, text: bool(re.search(uliki.root(name), text))
    assert seen('Новодвинск-Тестовая', 'из новодвинска в сиань') and seen('Улан-Батор', 'до улан-батора') and seen('Ростов-на-Дону', 'из ростова-на-дону')
    assert not seen('Улан-Батор', 'в улан-удэ') and not seen('Омск', 'из томска') and not seen('Сиань', 'в сямынь')
