"""Поиск документов: одинаковое по-разному записанное, чтение папок, открытие файлов, выбор ИИ."""
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'app'))
import poisk  # noqa: E402
import slova  # noqa: E402
import spisok  # noqa: E402


def test_same_thing_written_differently():
    for a, b in (('Евросиб', 'Eurosib'), ('Шанхай', 'Shanghai'), ('Ханчжоу', 'Hangzhou'), ('12 марта 2026', '12.03.26'), ('1 250 000,00', '1250000'), ('№ ТЭО-45/26', 'тэо 45/26'), ('TKRU 123456-7', 'tkru1234567'), ('416,000.00', '416 000')):
        assert set(slova.keys(a)) & set(slova.keys(b)), (a, b)


@pytest.mark.parametrize('text, kind', [('СЧЕТ-ФАКТУРА № 5 от 01.02.2026', 'счёт-фактура'), ('Банк получателя\nСчёт на оплату № 7 от 1 мая 2026 г.', 'счёт'), ('Акт сверки взаимных расчётов', 'акт сверки'), ('ДОГОВОР № 1\nСчёт выставляется', 'договор'),
                                        ('COMMERCIAL INVOICE No. 5', 'инвойс'), ('Просто текст', '')])
def test_kind(text, kind):
    assert poisk.kind_of('scan1.pdf', text) == kind


class NoAI:
    def model(self):
        return None


def wait(ready):
    t = time.time()
    while not ready():
        assert time.time() - t < 20
        time.sleep(0.05)


@pytest.fixture
def share(tmp_path, monkeypatch):
    monkeypatch.setenv('PORUCHENIE_DATA', str(tmp_path / 'data'))
    (tmp_path / 'data').mkdir()
    d = tmp_path / 'share'
    (d / 'Обмен').mkdir(parents=True)
    (d / 'Обмен' / 'scan1.txt').write_text('Акт № 5 от 03.02.2026\nИсполнитель: ООО «Дельта Трейд Тест»\nИтого: 120 000,00', encoding='utf-8')
    (d / 'Дельта.txt').write_text('Счёт на оплату № 9 от 04.02.2026\nПоставщик: ООО «Кедр Мебель Тест»\nИтого: 7 000,00', encoding='utf-8')
    (d / 'run.bat').write_text('echo')
    s = poisk.Search(NoAI())
    s.add(str(d))
    wait(lambda: s.state()['read'] == 2 and not s.now)
    yield d, s
    s.stop()


def test_finds_by_what_is_inside(share):
    d, s = share
    s.ask('акт от delta trade')
    top = s.state()['job']['results'][0]
    assert top['name'] == 'scan1.txt' and top['short'] == os.path.join('share', 'Обмен') and 'Дельта' in top['line']


def test_follows_changes(share):
    d, s = share
    os.remove(d / 'Дельта.txt')
    (d / 'новый.txt').write_text('Доверенность № 3 от 05.02.2026 выдана ООО «Парус Брокер Тест»', encoding='utf-8')
    s.wake.set()
    wait(lambda: s.state()['read'] == 2 and s.index.find('доверенность парус', 1) and not s.index.find('кедр мебель', 1))


def test_opens_only_what_it_found(share, monkeypatch):
    d, s = share
    ran = []
    monkeypatch.setattr(poisk.sys, 'platform', 'darwin')
    monkeypatch.setattr(poisk.subprocess, 'run', lambda a: ran.append(a))
    ids = {os.path.basename(p): i for i, p in s.index.db.execute('SELECT id, path FROM files')}
    s.reveal(ids['scan1.txt'])
    s.reveal(ids['run.bat'])  # сценарий не запускается, показывается папка
    assert ran == [['open', str(d / 'Обмен' / 'scan1.txt')], ['open', '-R', str(d / 'run.bat')]]
    with pytest.raises(spisok.ListError):
        s.reveal(999)
    s.remove(str(d))
    with pytest.raises(spisok.ListError):
        s.reveal(ids['scan1.txt'])


def test_removed_folder_leaves_no_text(share):
    d, s = share
    word = next(k for k in slova.keys('Дельта') if k[0] == 'w').encode()
    there = lambda: any(word in open(s.index.path + e, 'rb').read() for e in ('', '-wal') if os.path.exists(s.index.path + e))
    assert there()
    s.remove(str(d))
    assert not there() and s.state()['all'] == 0


def test_file_closed_for_this_person_is_not_shown(share, monkeypatch):
    d, s = share
    monkeypatch.setattr(poisk, 'allowed', lambda p: 'scan1' not in p)
    s.ask('акт от delta trade')
    assert all(r['name'] != 'scan1.txt' for r in s.state()['job']['results'])


def test_folder_that_disappeared_is_not_forgotten(share):
    d, s = share
    os.rename(d, str(d) + '2')
    s.wake.set()
    wait(lambda: s.state()['folders'][0]['lost'])
    assert s.state()['read'] == 2


class AI:
    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def model(self):
        return {'title': 'x'}

    def ask(self, model, system, user, fields, progress, cancelled, more=()):
        self.asked.append(user)
        return self.answers.pop(0)


def test_ai_gives_other_names(share):
    d, s = share
    s.engine = AI({'ru': 'Дельта Торговля', 'en': 'Delta Trade', 'sound': '', 'words': 'Дельта'})
    s.ask('акт от Треугольной торговли')
    wait(lambda: not s.state()['job']['stage'])
    j = s.state()['job']
    assert j['ai'] and 'Delta Trade' in j['why'] and j['results'][0]['name'] == 'scan1.txt' and j['results'][0]['best']
    s.ask('акт от дельта трейд')  # всё нашлось по словам, ИИ не нужен
    assert not s.state()['job']['stage'] and len(s.engine.asked) == 1


def test_period_last_and_lists(tmp_path):
    import datetime
    day = datetime.date(2026, 12, 25)
    for query, want in (('акты за 3 квартал', ('2026-07-01', '2026-09-30')), ('счета за IV кв. 2025', ('2025-10-01', '2025-12-31')), ('акты за первое полугодие', ('2026-01-01', '2026-06-30')), ('счета за 2025 год', ('2025-01-01', '2025-12-31')),
                        ('счета за прошлый месяц', ('2026-11-01', '2026-11-30')), ('акт за вчера', ('2026-12-24', '2026-12-24')), ('счета за прошлый квартал', ('2026-07-01', '2026-09-30')), ('акт за октябрь 2025', (None, None)), ('акт от 12.10.2025', (None, None))):
        assert poisk.period(query, day)[:2] == want, query
    assert poisk.period('счета за прошлый месяц', datetime.date(2027, 1, 9))[0] == '2026-12-01'
    index = poisk.Index(str(tmp_path / 'p.sqlite'))
    for i, (kind, who, date) in enumerate((('СЧЁТ', 'Дельта Трейд', '05.10.2026'), ('СЧЁТ', 'Дельта Трейд', '07.12.2026'), ('СЧЁТ', 'Дельта Трейд', '02.08.2026'), ('АКТ', 'Дельта Трейд', '06.10.2026'), ('СЧЁТ', 'Омега Сервис', '09.10.2026')), 1):
        index.name('а' if i < 5 else 'б', f'/{i}.pdf', 1, i)
        index.put(i, f'/{i}.pdf', f'{kind} № {i} от {date}\nИсполнитель: ООО «{who} Тест»\nУслуги оказаны полностью и в срок, претензий нет, сумма указана с НДС')
    ids = lambda q, **k: [x['id'] for x in index.search(q, today=day, **k)[0][:index.search(q, today=day, **k)[1] or 1]]
    assert ids('последний счёт Дельта Трейд') == [2] and ids('счета Дельта Трейд за 4 квартал') == [2, 1] and ids('все счета за октябрь') == [5, 1] and ids('все счета за октябрь', roots=['а']) == [1]
