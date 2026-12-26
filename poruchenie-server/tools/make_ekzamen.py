"""Экзамен для ИИ: вымышленные комплекты, где часть полей надо не списать, а вывести, как это делает опытный сотрудник. Нужен LibreOffice.
Запуск: make_ekzamen.py ВРЕМЕННАЯ_ПАПКА [n|k|z|v|w|x|y|u|t|s …], без букв пересоздаются все комплекты.
n1..n6 для настройки. k1..k6 и z1..z6 были контрольными до 24.12.2026, потом их ошибки разобраны. v1..v6 и w1..w6 написаны до этого разбора; x1..x6 написаны до разбора ошибок в w, y1..y12 до разбора ошибок в x, u1..u12 до разбора ошибок в y, t1..t12 после того, как правила версии 0.9 закреплены, s1..s12 после того, как закреплены правила версии 0.9.1; последняя группа остаётся контрольной: в ней смотрят только на итог.
В otvet.json у каждого поля: k (откуда ответ: документ, додумать, память, пусто) и что считать верным: est (одно из значений), slova (все слова, «а|б» значит любое), net (этих слов быть не должно), ot/do (дата в промежутке)."""
import datetime
import glob
import json
import os
import re
import shutil
import subprocess
import sys
from email.message import EmailMessage

import docx
import openpyxl
import pypdfium2
from openpyxl.styles import Font
from PIL import ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'app'))
import check  # noqa: E402
from fields import FIELDS, OWN  # noqa: E402

OUT, TMP = os.path.join(ROOT, 'primer', 'ekzamen'), sys.argv[1]
NOTE = 'ВЫМЫШЛЕННЫЙ ДОКУМЕНТ ДЛЯ ПРОВЕРКИ ПРОГРАММЫ'
inn = lambda s: next(s + d for d in '0123456789' if check.inn_ok(s + d))
box = lambda n: next(f'TSTU{n:06}{d}' for d in range(10) if check.container_ok(f'TSTU{n:06}{d}'))
boxes = lambda start, n: [box(start + i * 7) for i in range(n)]
pdfs, scans, olds, mails = [], [], [], []

US_INN = inn('990000101')
US = f'ООО «Наша Логистика Тест», ИНН {US_INN}, КПП 990001011, адрес: 000001, г. Москва, ул. Примерная, д. 10, офис 5'
F = {k: {'name': n, 'inn': inn(i), 'kpp': kpp, 'address': a, 'contract': c, 'date': d, 'reg': r} for k, n, i, kpp, a, c, d, r in (
    ('МТ', 'АО «Магистраль-Тест»', '990000202', '990001022', '000002, г. Санкт-Петербург, пр. Учебный, д. 7', 'МТ-204', '18.05.2026', 'GL-0001-00001-01/00000001'),
    ('СЭ', 'ООО «Степной Экспресс Тест»', '990000404', '990001044', '000004, г. Оренбург, ул. Степная-Тестовая, д. 21', 'СЭ-12', '02.09.2026', 'GL-0002-00002-02/00000002'),
    ('ВК', 'ООО «ВостокКонтейнер Демо»', '990000505', '990001055', '000005, г. Владивосток, ул. Причальная-Тестовая, д. 3', 'ВК-77', '10.11.2026', 'GL-0003-00003-03/00000003'))}


def d(s, k='документ', **more):
    return {'k': k, **more, **({'est': [s]} if isinstance(s, str) else {'est': s} if s else {})}


think = lambda s=None, **more: d(s, 'додумать', **more)
past = lambda s=None, **more: d(s, 'память', **more)
words = lambda *w, k='документ', net=(): {'k': k, 'slova': list(w), **({'net': list(net)} if net else {})}
NO, ANY = {'k': 'пусто'}, {'k': 'не важно'}


def contract(f, extra=(), long=False):
    x = F[f]
    filler = ('Стороны несут ответственность за неисполнение или ненадлежащее исполнение обязательств в соответствии с законодательством. '
              'Экспедитор вправе привлекать третьих лиц. Клиент обязан своевременно предоставлять полную и достоверную информацию о грузе. '
              'Сверхнормативный простой контейнера оплачивается Клиентом по ставке 1 500 рублей в сутки. ')
    return [f'Договор транспортной экспедиции № {x["contract"]} от {x["date"]}', 'г. Москва',
            f'{US}, именуемое в дальнейшем «Клиент», и {x["name"]}, ИНН {x["inn"]}, КПП {x["kpp"]}, адрес: {x["address"]}, именуемое в дальнейшем «Экспедитор», заключили настоящий договор.',
            '1. Экспедитор за вознаграждение и за счёт Клиента организует перевозку грузов в контейнерах железнодорожным транспортом по поручениям Клиента.',
            f'2. Экспедитор включён в реестр уведомлений о транспортно-экспедиционной деятельности, номер {x["reg"]}.',
            '3. Ставки согласуются в приложениях и дополнительных соглашениях к договору.', *extra,
            *[f'{i}. {filler}' for i in range(4, 14 if long else 6)]]


class Set:
    def __init__(self, name):
        self.name, self.dir = name, os.path.join(OUT if not sys.argv[2:] or name[0] in sys.argv[2:] else TMP, name)
        shutil.rmtree(self.dir, ignore_errors=True)
        os.makedirs(self.dir)

    def word(self, name, lines, table=None, pdf=False, scan=False, grid=False, after=(), old=''):
        doc = docx.Document()
        for x in [NOTE, *lines]:
            doc.add_paragraph(x)
        if table:
            t = doc.add_table(rows=0, cols=len(table[0]), style='Table Grid' if grid else None)
            for row in table:
                for c, v in zip(t.add_row().cells, row):
                    c.text = v
            for x in after:
                doc.add_paragraph(x)
        if old:  # старый Word или RTF
            p = os.path.join(TMP, f'{self.name}__{name}.docx')
            olds.append((p, os.path.join(self.dir, f'{name}.{old}'), old))
        elif pdf or scan:
            p = os.path.join(TMP, f'{self.name}__{name}.docx')
            (scans if scan else pdfs).append((p, os.path.join(self.dir, name + ('.jpg' if scan else '.pdf'))))
        else:
            p = os.path.join(self.dir, name + '.docx')
        doc.save(p)

    def excel(self, name, rows, old='', struck=()):
        wb = openpyxl.Workbook()
        for r in [[NOTE], *rows]:
            wb.active.append(r)
        for r in struck:  # зачёркнутые строки
            for c in wb.active[r]:
                c.font = Font(strike=True)
        p = os.path.join(TMP, f'{self.name}__{name}.xlsx') if old else os.path.join(self.dir, name + '.xlsx')
        if old:
            olds.append((p, os.path.join(self.dir, f'{name}.{old}'), old))
        wb.save(p)

    def mail(self, name, sender, date, about, files=()):
        """Письмо .eml. files: какие файлы комплекта лежат внутри письма, а не рядом с ним."""
        mails.append((self.dir, name, sender, date, about, files))

    def text(self, name, text, code='utf-8'):
        with open(os.path.join(self.dir, name), 'w', encoding=code, newline='') as f:
            f.write(NOTE + '\n' + text.strip() + '\n')

    def answer(self, f, memory=(), company='ООО «Наша Логистика Тест»', **fields):
        x = F[f]
        k = {'k': 'память'} if memory else {}
        base = {'number': NO, 'date': NO, 'client': {**words('нашалогистикатест', US_INN), **k}, 'forwarder_name': {**words(check.squash(x['name'])[3 if x['name'].startswith('ООО') else 2:]), **k},
                'forwarder_details': {**words(check.squash(x['name'])[3 if x['name'].startswith('ООО') else 2:], x['inn']), **k}, 'forwarder_inn': {**d(x['inn']), **k},
                'contract': {**words(check.squash(x['contract']), check.squash(x['date'])), **k}, 'registry_number': {**words(check.squash(x['reg'])), **k}, 'empty': d('Нет')}
        want = {**base, **fields}
        assert set(want) - set(OWN) == set(FIELDS) - set(OWN), (self.name, set(FIELDS) ^ set(want))
        with open(os.path.join(self.dir, 'otvet.json'), 'w', encoding='utf-8') as out:
            json.dump({'company': company, 'fields': {key: want[key] for key in FIELDS if key in want}, 'pamyat': list(memory)}, out, ensure_ascii=False, indent=1)


def party(name, number, kpp=''):
    return f'{name}, ИНН {number}' + (f', КПП {kpp}' if kpp else '')


# n1: экспорт. Стран нет, только города и ИНН, вес и места на один контейнер в тоннах, ставку надо выбрать из таблицы, срок доставки в сутках
s, me = Set('n1'), inn('990000606')
s.word('Заявка 41', ['Заявка № 41 от 12.02.2027', f'Заказчик и грузоотправитель: {party("ООО «Вологодская Фанера Тест»", me, "990001066")}'], table=[
    ('Груз', 'Фанера берёзовая марки ФК, ТН ВЭД 4412 33 000 0'), ('Погрузка', 'г. Череповец, ул. Тестовая, 4, склад заказчика'),
    ('Получатель', 'Qingdao Demo Timber Trading Co., Ltd, Demo Road 15, Huangdao District, Qingdao'), ('Парк', '4х40HC'),
    ('Загрузка одного контейнера', '22 пакета, нетто 26,5 т, брутто 27,1 т'), ('Готовность', '24–26 февраля'), ('Ставка для заказчика', '142 000 руб. за контейнер')])
s.word('Договор ВК-77', contract('ВК', long=True), pdf=True)
s.word('Приложение 2 к договору ВК-77', ['Приложение № 2 от 01.02.2027 к договору № ВК-77 от 10.11.2026', 'Стороны согласовали ставки Экспедитора за один контейнер, руб., НДС 0%:'], table=[
    ('Маршрут', 'Тип', 'Ставка'), ('Череповец-2 – Забайкальск (эксп.) – Циндао', '20 фут.', '96 500'), ('Череповец-2 – Забайкальск (эксп.) – Циндао', '40 фут. HC', '128 400'),
    ('Череповец-2 – Достык (эксп.) – Чэнду', '40 фут. HC', '135 900'), ('Условия', 'В ставку включено', 'предоставление контейнера и платформы, провозная плата до станции назначения. Транзитное время 25–30 суток с даты отправления')])
s.excel('1С контейнеры', [['Контейнер', 'Тип', 'Тара, кг'], *[[b, '40HC', 3850] for b in boxes(410001, 4)]])
s.answer('ВК', sender_name=words('вологодскаяфанератест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('череповец', 'тестовая'),
         receiver_name=words('qingdaodemotimber'), receiver_country=think('Китай'), receiver_address=words('demoroad15', 'qingdao'),
         route=words('череповец', 'забайкальск', 'циндао', net=['достык', 'чэнду']), destination=words('qingdao|циндао', k='додумать'),
         ready_from=think('24.02.2027'), ready_to=think('26.02.2027'), delivery_from=think(ot='21.03.2027', do='23.03.2027'), delivery_to=think(ot='26.03.2027', do='28.03.2027'),
         cargo=words('фанераберезовая'), gng=think('44123300'), tnved=d('4412330000'), origin=think('Россия'), places=think('88'), net_kg=think('106000'), gross_kg=think('108400'),
         containers=d('4'), tare_kg=d('3850'), rate=d('128400'), service=words('предоставлениеконтейнера', 'провознаяплата'))

# n2: импорт из Китая, инвойс по-английски, два вида станков без строки «итого»
s, me = Set('n2'), inn('990000707')
s.text('Письмо.txt', f'''
От: ООО «Точные Станки Тест»
Дата: 15.01.2027
Добрый день! Нужно привезти станки от нашего поставщика из Сианя, детали в инвойсе. Груз будет готов в конце января, с 28 по 31 число.
Нужны два контейнера 40HC. Доставить на наш склад в Калугу до 5 марта 2027 года. Станция назначения Ворсино.
С уважением, отдел закупок, ИНН {me}''')
s.excel('Invoice and packing list', [['COMMERCIAL INVOICE & PACKING LIST No. XD-2701 dated 2027-01-12'], ['Seller', "Xi'an Demo Machinery Co., Ltd"], ['Address', "No. 9 Sample Avenue, Xi'an, Shaanxi, P.R. China"],
                                     ['Consignee', 'OOO "Tochnye Stanki Test", 3 Primernaya Str., Kaluga, 000006'], ['Description of goods', 'HS code', 'Wooden cases', 'N.W., KGS', 'G.W., KGS'],
                                     ['CNC lathe CK6150', '8458112000', 4, 8600, 9150], ['CNC lathe CK6180', '8458112000', 6, 11400, 12050], ['Country of origin: China']])
s.word('Договор МТ-204', contract('МТ'), pdf=True)
s.word('ДС 5 к МТ-204', ['Дополнительное соглашение № 5 от 20.01.2027 к договору № МТ-204 от 18.05.2026',
                         'Стороны согласовали ставку Экспедитора по маршруту Сиань – Забайкальск – Ворсино: 318 000 рублей за контейнер 40 футов, НДС 0%. В ставку входит железнодорожный тариф по территории КНР и РФ, предоставление контейнера и терминальная обработка в Ворсино.'])
s.answer('МТ', sender_name=words('demomachinery'), sender_inn=NO, sender_country=d('Китай'), sender_address=words('sampleavenue'), receiver_name=words('tochnyestankitest|точныестанкитест'),
         receiver_country=think('Россия'), receiver_address=words('kaluga|калуг'), route=words('сиань', 'забайкальск', 'ворсино'), destination=words('ворсино|калуг|kaluga', k='додумать'),
         ready_from=think('28.01.2027'), ready_to=think('31.01.2027'), delivery_from=ANY, delivery_to=d('05.03.2027'), cargo=words('lathe|станк'), gng=think('84581120'), tnved=d('8458112000'), origin=d('Китай'),
         places=think('10'), net_kg=think('20000'), gross_kg=think('21200'), containers=d('2'), tare_kg=NO, rate=d('318000'), service=words('318000', 'терминальнаяобработка'))

# n3: порожние контейнеры. Вес это тара всех контейнеров, мест столько же, сколько контейнеров
s, me = Set('n3'), inn('990000808')
s.word('Письмо о возврате порожних', ['Исх. № 88 от 25.02.2027', f'Просим организовать возврат порожних контейнеров 40 футов со станции Ворсино в Чэнду. Количество 12 единиц, собственный вес контейнера 3 900 кг.',
                                      f'Грузоотправитель: {party("ООО «Калужский Терминал Тест»", me)}, Калужская обл., Боровский р-н, д. Примерная, 1.', 'Вывоз с 5 по 10 марта 2027 года.',
                                      'Получатель: Chengdu Demo Container Depot Ltd, Test Street 7, Qingbaijiang District, Chengdu.'])
s.word('Договор СЭ-12', contract('СЭ', ['3.1. Ставка Экспедитора за перевозку порожнего контейнера 40 футов по маршруту Ворсино – Достык (эксп.) – Чэнду составляет 41 300 рублей, гружёного 139 000 рублей, НДС 0%. В ставку включены предоставление платформы, железнодорожный тариф и терминальные операции.']))
s.text('Список контейнеров.csv', 'Номер;Тип\n' + '\n'.join(f'{b};40HC' for b in boxes(420003, 12)), 'cp1251')
s.answer('СЭ', sender_name=words('калужскийтерминалтест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('калужская', 'примерная'), receiver_name=words('chengdudemo'),
         receiver_country=think('Китай'), receiver_address=words('teststreet7', 'chengdu'), route=words('ворсино', 'достык', 'чэнду'), destination=words('chengdu|чэнду', k='додумать'),
         ready_from=d('05.03.2027'), ready_to=d('10.03.2027'), delivery_from=NO, delivery_to=NO, cargo=words('порожн', 'контейнер'), gng=ANY, tnved=ANY, origin=ANY, empty=d('Да'), places=think('12'),
         net_kg=think('46800'), gross_kg=think('46800'), containers=d('12'), tare_kg=d('3900'), rate=d('41300'), service=words('порожн', 'предоставлениеплатформы'))

# n4: мука из Казахстана. Ставку изменило второе допсоглашение, вес в выгрузке в тоннах по контейнерам
s, me = Set('n4'), inn('990000909')
s.word('Заявка 7-К', ['Заявка № 7-К от 03.02.2027 к договору на перевозку', 'Грузоотправитель: ТОО «Костанай Мука Тест», БИН 990240000018, г. Костанай, ул. Мельничная-Тестовая, 2',
                      f'Грузополучатель: {party("ООО «Хлебный Дом Тест»", me)}, г. Екатеринбург, ул. Пекарей-Тестовая, 8', 'Груз: мука пшеничная в мешках по 50 кг, код ТН ВЭД ЕАЭС 1101001500',
                      'Станция отправления Костанай, станция назначения Екатеринбург-Товарный. Контейнеры 20 футов.', 'Готовность к отгрузке 15.02.2027. Срок доставки 10 суток с даты отгрузки.'], pdf=True)
s.word('Договор СЭ-12', contract('СЭ'))
s.word('ДС 1', ['Дополнительное соглашение № 1 от 25.12.2026 к договору № СЭ-12 от 02.09.2026', 'Ставка Экспедитора по маршруту Костанай – Екатеринбург-Товарный 64 000 рублей за контейнер 20 футов. В ставку включены тариф и предоставление контейнера.'])
s.word('ДС 2', ['Дополнительное соглашение № 2 от 01.02.2027 к договору № СЭ-12 от 02.09.2026', 'С 01.02.2027 ставка Экспедитора по маршруту Костанай – Екатеринбург-Товарный составляет 69 500 рублей за контейнер 20 футов, прежняя ставка 64 000 рублей не применяется. В ставку включены тариф, предоставление контейнера и охрана.'])
s.excel('1С выгрузка', [['Заявка 7-К'], ['Контейнер', 'Мешков', 'Нетто, т', 'Брутто, т', 'Тара, т'], *[[b, 480, 24, 24.12, 2.25] for b in boxes(430005, 6)]])
s.answer('СЭ', sender_name=words('костанаймукатест'), sender_inn={'k': 'не важно'}, sender_country=think('Казахстан'), sender_address=words('костанай', 'мельничная'), receiver_name=words('хлебныйдомтест'),
         receiver_country=think('Россия'), receiver_address=words('екатеринбург', 'пекарей'), route=words('костанай', 'екатеринбург'), destination=words('екатеринбург', k='додумать'),
         ready_from=d('15.02.2027'), ready_to=d('15.02.2027'), delivery_from=ANY, delivery_to=think('25.02.2027'), cargo=words('мукапшеничная'), gng=think('11010015'), tnved=d('1101001500'), origin=think('Казахстан'),
         places=think('2880'), net_kg=think('144000'), gross_kg=think('144720'), containers=think('6'), tare_kg=think('2250'), rate=d('69500'), service=words('69500', 'охрана'))


def order(f, number, date, **fields):
    """Прошлое поручение в памяти программы"""
    x = F[f]
    return {'number': number, 'date': date, 'client': US, 'forwarder_name': x['name'], 'forwarder_details': f'{x["name"]}, ИНН {x["inn"]}, КПП {x["kpp"]}, адрес: {x["address"]}', 'forwarder_inn': x['inn'],
            'contract': f'Договор транспортной экспедиции № {x["contract"]} от {x["date"]}', 'registry_number': x['reg'], 'empty': 'Нет', **fields}


SND = inn('990000303')
PULP = dict(sender_name=party('ООО «Северный Картон Тест»', SND, '990001033'), sender_inn=SND, sender_country='Россия', sender_address='000003, Архангельская обл., г. Новодвинск, ул. Фабричная, д. 1',
            origin='Россия', cargo='Целлюлоза сульфатная беленая', gng='47032100', tnved='4703210000', receiver_name='Demo Paper Import Co., Ltd', receiver_country='Китай', receiver_address="No. 88 Demo Street, Xi'an, Shaanxi",
            destination="No. 88 Demo Street, Xi'an, Shaanxi", route='Новодвинск-Тестовая - Достык (эксп.) - Сиань', rate='71500',
            service='Ставка Экспедитора составляет 71 500 рублей за 1 (один) контейнер 40 футов, НДС 0%. В ставку включено: предоставление контейнера; предоставление фитинговой платформы; железнодорожный тариф до станции назначения.')
BOARD = {**PULP, 'cargo': 'Картон тарный', 'gng': '48051900', 'tnved': '4805199000', 'receiver_name': 'Xiamen Demo Board Trading Ltd', 'receiver_address': '3 Harbour Demo Road, Xiamen', 'destination': '3 Harbour Demo Road, Xiamen',
         'route': 'Новодвинск-Тестовая - Забайкальск (эксп.) - Сямынь', 'rate': '83900', 'service': 'Ставка Экспедитора составляет 83 900 рублей за контейнер 40 футов, НДС 0%. В ставку включено: предоставление контейнера и железнодорожный тариф.'}
FLOUR = dict(sender_name='ТОО «Костанай Мука Тест», БИН 990240000018', sender_inn='', sender_country='Казахстан', sender_address='г. Костанай, ул. Мельничная-Тестовая, 2', origin='Казахстан', cargo='Мука пшеничная', gng='11010000', tnved='1101001500',
             receiver_name=party('ООО «Хлебный Дом Тест»', inn('990000909')), receiver_country='Россия', receiver_address='г. Екатеринбург, ул. Пекарей-Тестовая, 8', destination='г. Екатеринбург, ул. Пекарей-Тестовая, 8',
             route='Костанай - Екатеринбург-Товарный', rate='69500', service='Ставка 69 500 рублей за контейнер 20 футов.')

# n5: короткое письмо «как в прошлый раз», остальное берётся из прошлых поручений
s = Set('n5')
s.text('Письмо.txt', '''
От: ООО «Северный Картон Тест»
Дата: 01.03.2027
Коллеги, добрый день! Просим повторить отправку целлюлозы в Сиань на тех же условиях, получатель прежний.
В этот раз 2 контейнера 40HC, нетто по 26 тонн, брутто по 26,52 тонны, в каждом 104 кипы. Груз будет готов 15 марта.''')
memory = [order('СЭ', '8', '10.02.2027', **FLOUR, ready_from='15.02.2027', ready_to='15.02.2027', delivery_from='25.02.2027', delivery_to='25.02.2027', containers='6', places='2880', net_kg='144000', gross_kg='144720', tare_kg='2250'),
          order('МТ', '35', '15.01.2027', **PULP, ready_from='25.01.2027', ready_to='27.01.2027', delivery_from='15.02.2027', delivery_to='20.02.2027', containers='3', places='312', net_kg='78000', gross_kg='79560', tare_kg='3800'),
          order('МТ', '36', '22.01.2027', **BOARD, ready_from='01.02.2027', ready_to='03.02.2027', delivery_from='01.03.2027', delivery_to='05.03.2027', containers='2', places='60', net_kg='50000', gross_kg='50900', tare_kg='3900')]
s.answer('МТ', memory, number=past('37'), sender_name=words('северныйкартонтест'), sender_inn=past(SND), sender_country=past('Россия'), sender_address=words('новодвинск', 'фабричная', k='память'),
         receiver_name=words('demopaperimport', k='память'), receiver_country=past('Китай'), receiver_address=words('demostreet', k='память'), route=words('новодвинск', 'достык', 'сиань', k='память'),
         destination=words('demostreet|сиань', k='память'), ready_from=think('15.03.2027'), ready_to=think('15.03.2027'), delivery_from=ANY, delivery_to=ANY, cargo=words('целлюлоз'), gng=past('47032100'),
         tnved=past('4703210000'), origin=past('Россия'), places=think('208'), net_kg=think('52000'), gross_kg=think('53040'), containers=d('2'), tare_kg=ANY, rate=past('71500'), service=words('71500', 'фитинговойплатформы', k='память'))

# n6: противоречия. В 1С вес тары подписан как «вес», страна получателя не сходится с адресом, есть ставка заказчика и вес вместе с тарой
s, me = Set('n6'), inn('990001111')
s.word('Заявка заказчика', ['Заявка № 19 от 05.03.2027 к договору № КЛ-8/26 от 11.06.2026', f'Заказчик: {party("ООО «Сибирский Крафт Тест»", me)}. Экспедитор: ООО «Наша Логистика Тест».'], table=[
    ('Грузоотправитель', party('ООО «Сибирский Крафт Тест»', me)), ('Адрес погрузки', 'Иркутская обл., г. Братск, ул. Целлюлозная-Тестовая, 5'), ('Грузополучатель', 'Xiamen Sample Packaging Co., Ltd'),
    ('Адрес получателя', '18 Port Sample Road, Xiamen, Fujian'), ('Груз', 'Крафт-лайнер в рулонах, ТН ВЭД 4804111900'), ('Количество', '5 контейнеров 40HC, 250 рулонов'), ('Вес груза', 'нетто 120 000 кг, брутто 122 500 кг'),
    ('Готовность', '15.03.2027 – 18.03.2027'), ('Ставка', '151 000 руб. за контейнер')])
s.excel('1С реализация', [['Заказ клиента 19', 'Страна получателя', 'Россия', 'Цена продажи, руб.', 151000], ['Контейнер', 'Тара, кг', 'Вес с тарой, кг'], *[[b, 3900, 28400] for b in boxes(440007, 5)], ['Итого вес', 19500, 142000]])
s.word('Договор МТ-204', contract('МТ', long=True), pdf=True)
s.word('Приложение 7 к МТ-204', ['Приложение № 7 от 01.03.2027 к договору № МТ-204 от 18.05.2026', 'Маршрут: Братск – Забайкальск (эксп.) – Сямынь.',
                                 'Ставка Экспедитора 118 700 рублей за контейнер 40 футов, НДС 0%. В ставку входит: предоставление контейнера, платформы и железнодорожный тариф. Срок доставки 20–25 суток.'], pdf=True)
s.answer('МТ', sender_name=words('сибирскийкрафттест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('братск', 'тестовая'), receiver_name=words('xiamensample'), receiver_country=think('Китай'),
         receiver_address=words('portsampleroad', 'xiamen'), route=words('братск', 'забайкальск', 'сямынь'), destination=words('xiamen|сямынь', k='додумать'), ready_from=d('15.03.2027'), ready_to=d('18.03.2027'),
         delivery_from=think(ot='04.04.2027', do='07.04.2027'), delivery_to=think(ot='09.04.2027', do='12.04.2027'), cargo=words('крафтлайнер'), gng=think('48041119'), tnved=d('4804111900'), origin=think('Россия'),
         places=d('250'), net_kg=d('120000'), gross_kg=d('122500'), containers=d('5'), tare_kg=d('3900'), rate=d('118700'), service=words('118700', 'платформ'))

# k1: Беларусь, УНП вместо ИНН, заявка таблицей Excel, протокол ставок
s = Set('k1')
s.excel('Заявка на перевозку', [['Заявка на перевозку', '55/М', 'дата', '18.03.2027'], ['Отправитель груза', 'ОАО «Минский Картон Тест», УНП 990000101'], ['Адрес склада', 'г. Борисов, ул. Лесная-Тестовая, 17'],
                                ['Покупатель и получатель', 'Xiamen Sample Paper Ltd., 22 Harbour Sample Rd, Xiamen'], ['Товар', 'Картон макулатурный', 'код ТН ВЭД', '4805240000'], ['Контейнеры', '3 шт. по 40 футов'],
                                ['В одном контейнере', '40 рулонов', '25,2 т нетто', '25,6 т брутто'], ['Когда готов груз', 'первая неделя апреля, 1–7 числа'], ['Доставить не позднее', '15.05.2027']])
s.word('Договор ВК-77 и протокол ставок', [*contract('ВК', long=True), 'Протокол согласования ставок № 4 от 15.03.2027 к договору № ВК-77 от 10.11.2026', 'Маршрут: Колядичи – Алтынколь – Сямынь.',
                                           'Стоимость услуг Экспедитора: контейнер 20 футов 101 000 рублей, контейнер 40 футов 164 200 рублей. Включено: предоставление контейнера, тариф до станции назначения, слежение.'], pdf=True)
s.text('Контейнеры.txt', 'Контейнеры под погрузку, тара каждого 3 880 кг:\n' + ', '.join(boxes(510001, 3)))
s.answer('ВК', sender_name=words('минскийкартонтест'), sender_inn=ANY, sender_country=think('Беларусь'), sender_address=words('борисов', 'лесная'), receiver_name=words('xiamensamplepaper'), receiver_country=think('Китай'),
         receiver_address=words('harboursample', 'xiamen'), route=words('колядичи', 'алтынколь', 'сямынь'), destination=words('xiamen|сямынь', k='додумать'), ready_from=think('01.04.2027'), ready_to=think('07.04.2027'),
         delivery_from=ANY, delivery_to=d('15.05.2027'), cargo=words('картонмакулатурный'), gng=think('48052400'), tnved=d('4805240000'), origin=think('Беларусь'), places=think('120'), net_kg=think('75600'),
         gross_kg=think('76800'), containers=d('3'), tare_kg=d('3880'), rate=d('164200'), service=words('164200', 'слежение'))

# k2: из Китая в Узбекистан, инвойс PDF по-английски
s = Set('k2')
s.word('Commercial invoice', ['COMMERCIAL INVOICE YW-0327 / 26 March 2027', 'Shipper: Yiwu Demo Home Goods Co., Ltd., 5 Sample Street, Yiwu, Zhejiang', "Consignee: OOO \"Toshkent Savdo Test\", Test ko'chasi 12, Tashkent",
                              'Goods: plastic household articles, HS code 3924900000, origin PRC', 'Quantity 1,240 CTNS, N.W. 14,880 KGS, G.W. 16,120 KGS, container 1x40HQ'], pdf=True)
s.word('Письмо клиента', ['29.03.2027', 'Добрый день! Просим организовать доставку хозтоваров из Иу в Ташкент по инвойсу YW-0327. Погрузка 10 апреля, прибытие на станцию Чукурсай ждём 5–10 мая. Ставка для нас 455 000 рублей, как договорились.'])
s.word('Договор СЭ-12 и ДС 3', [*contract('СЭ'), 'Дополнительное соглашение № 3 от 25.03.2027 к договору № СЭ-12 от 02.09.2026',
                                'Вознаграждение Экспедитора за один контейнер 40HQ по маршруту Иу – Хоргос – Чукурсай составляет 402 000 рублей, включая железнодорожный тариф, оформление транзитной декларации и выгрузку.'])
s.answer('СЭ', sender_name=words('yiwudemo'), sender_inn=NO, sender_country=think('Китай'), sender_address=words('samplestreet', 'yiwu'), receiver_name=words('toshkentsavdo'), receiver_country=think('Узбекистан'),
         receiver_address=words('tashkent|ташкент'), route=words('иу', 'хоргос', 'чукурсай'), destination=words('tashkent|ташкент|чукурсай', k='додумать'), ready_from=think('10.04.2027'), ready_to=think('10.04.2027'),
         delivery_from=think('05.05.2027'), delivery_to=think('10.05.2027'), cargo=words('household|хозтовар|хозяйствен'), gng=think('39249000'), tnved=d('3924900000'), origin=d('Китай'), places=d('1240'), net_kg=d('14880'),
         gross_kg=d('16120'), containers=d('1'), tare_kg=NO, rate=d('402000'), service=words('402000', 'выгрузк'))

# k3: порожние, заявка сканом, ставка в приложении по типам
s, me = Set('k3'), inn('990001212')
s.word('Заявка', ['Заявка № 3 от 20.04.2027', 'Просим отправить порожний парк: контейнеры 20 футов, 15 единиц, тара 2 230 кг.', 'Станция отправления Хабаровск-2, станция назначения Далянь.',
                  f'Грузоотправитель: {party("ООО «Амурский Порт Тест»", me)}, г. Хабаровск, ул. Портовая-Тестовая, 3', 'Грузополучатель: Dalian Demo Depot Co., Ltd, 4 Sample Bay, Dalian', 'Готовность 26.04.2027.'], scan=True)
s.word('Договор МТ-204', contract('МТ'), pdf=True)
s.word('Приложение 9', ['Приложение № 9 от 10.04.2027 к договору № МТ-204 от 18.05.2026', 'Маршрут Хабаровск-2 – Гродеково (эксп.) – Далянь, порожние контейнеры.',
                        'Ставка Экспедитора: контейнер 20 футов 28 600 рублей, контейнер 40 футов 39 900 рублей, НДС 0%. В ставку включены тариф и подача платформ.'])
s.answer('МТ', sender_name=words('амурскийпорттест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('хабаровск', 'портовая'), receiver_name=words('daliandemodepot'), receiver_country=think('Китай'),
         receiver_address=words('samplebay', 'dalian'), route=words('хабаровск', 'гродеково', 'далянь'), destination=words('dalian|далянь', k='додумать'), ready_from=d('26.04.2027'), ready_to=d('26.04.2027'),
         delivery_from=NO, delivery_to=NO, cargo=words('порожн'), gng=ANY, tnved=ANY, origin=ANY, empty=d('Да'), places=think('15'), net_kg=think('33450'), gross_kg=think('33450'), containers=d('15'), tare_kg=d('2230'),
         rate=d('28600'), service=words('28600', 'подачаплатформ'))

# k4: Монголия, выгрузка CSV с разным весом, три соглашения о ставке
s, me = Set('k4'), inn('990001313')
s.word('Заявка', ['Заявка на транспортировку № 77/05 от 22.04.2027', f'Отправитель {party("ООО «Сибирский Уголь Тест»", me)}, Кемеровская обл., г. Кемерово, пр. Шахтёрский-Тестовый, 1.',
                  'Получатель Ulaanbaatar Demo Energy LLC, 9 Sample Ave, Khan-Uul District, Ulaanbaatar.', 'Концентрат угольный в биг-бэгах, ТН ВЭД 2701121000, контейнеры 20 футов, список и вес в выгрузке из 1С.',
                  'Отгрузка 3–5 мая 2027 г., в пути 14 дней.'])
rows = [(20, 25.4, 25.46), (20, 25.1, 25.16), (21, 25.9, 25.96), (20, 25.3, 25.36), (20, 25.2, 25.26), (21, 26.0, 26.06), (20, 25.5, 25.56), (20, 25.4, 25.46)]
s.text('выгрузка 1С.csv', 'Контейнер;Биг-бэгов;Нетто, т;Брутто, т\n' + '\n'.join(f'{b};{a};{n:.2f};{g:.2f}'.replace('.', ',') for b, (a, n, g) in zip(boxes(540001, 8), rows)), 'cp1251')
s.word('Договор ВК-77', contract('ВК'))
for i, (when, sum_, start) in enumerate((('15.01.2027', '88 000', '15.01.2027'), ('01.03.2027', '91 000', '01.03.2027'), ('20.04.2027', '93 500', '01.05.2027')), 1):
    s.word(f'ДС {i} о ставке', [f'Дополнительное соглашение № {i} от {when} к договору № ВК-77 от 10.11.2026',
                                f'Для отправок с {start} по маршруту Кемерово-Сортировочное – Наушки (эксп.) – Улан-Батор ставка Экспедитора {sum_} рублей за контейнер 20 футов. Включено: платформа, тариф, раскредитование.'])
s.answer('ВК', sender_name=words('сибирскийугольтест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('кемерово', 'тестовый'), receiver_name=words('ulaanbaatardemo'), receiver_country=think('Монголия'),
         receiver_address=words('sampleave', 'ulaanbaatar'), route=words('кемерово', 'наушки', 'улан'), destination=words('ulaanbaatar|уланбатор', k='додумать'), ready_from=d('03.05.2027'), ready_to=d('05.05.2027'),
         delivery_from=think(ot='17.05.2027', do='19.05.2027'), delivery_to=think('19.05.2027'), cargo=words('концентратугольный'), gng=think('27011210'), tnved=d('2701121000'), origin=think('Россия'),
         places=think(str(sum(r[0] for r in rows))), net_kg=think(str(round(sum(r[1] for r in rows) * 1000))), gross_kg=think(str(round(sum(r[2] for r in rows) * 1000))), containers=think('8'), tare_kg=NO,
         rate=d('93500'), service=words('93500', 'раскредитование'))

# k5: «по образцу поручения № 12», в памяти есть похожие
s = Set('k5')
s.word('Служебная записка', ['12.04.2027', 'Прошу оформить поручение по образцу № 12 для ВостокКонтейнер Демо: всё то же самое, только контейнеров 4 вместо 2, загрузка каждого прежняя. Отгрузка 10–12 мая.'])
s.text('Контейнеры.txt', '\n'.join(boxes(550001, 4)))
KRAFT = {**BOARD, 'cargo': 'Крафт-лайнер в рулонах', 'gng': '48041100', 'tnved': '4804111900', 'receiver_name': 'Tianjin Demo Board Ltd', 'receiver_address': '6 Sample Quay, Tianjin', 'destination': '6 Sample Quay, Tianjin',
         'route': 'Новодвинск-Тестовая - Забайкальск (эксп.) - Тяньцзинь', 'rate': '97300', 'service': 'Ставка 97 300 рублей за контейнер 40 футов, НДС 0%. Включено: предоставление контейнера, тариф, экспедирование в порту.'}
memory = [order('ВК', '11', '20.02.2027', **BOARD, ready_from='25.02.2027', ready_to='26.02.2027', delivery_from='20.03.2027', delivery_to='25.03.2027', containers='1', places='30', net_kg='25000', gross_kg='25450', tare_kg='3900'),
          order('ВК', '12', '05.03.2027', **KRAFT, ready_from='10.03.2027', ready_to='12.03.2027', delivery_from='05.04.2027', delivery_to='10.04.2027', containers='2', places='100', net_kg='48000', gross_kg='49000', tare_kg='3900'),
          order('МТ', '20', '09.04.2027', **PULP, ready_from='15.04.2027', ready_to='16.04.2027', delivery_from='05.05.2027', delivery_to='10.05.2027', containers='3', places='312', net_kg='78000', gross_kg='79560', tare_kg='3800')]
s.answer('ВК', memory, number=past('13'), sender_name=words('северныйкартонтест', k='память'), sender_inn=past(SND), sender_country=past('Россия'), sender_address=words('новодвинск', k='память'), receiver_name=words('tianjindemo', k='память'),
         receiver_country=past('Китай'), receiver_address=words('samplequay', k='память'), route=words('новодвинск', 'забайкальск', 'тяньцзинь', k='память'), destination=words('samplequay|тяньцзинь', k='память'),
         ready_from=think('10.05.2027'), ready_to=think('12.05.2027'), delivery_from=ANY, delivery_to=ANY, cargo=words('крафтлайнер', k='память'), gng=past('48041100'), tnved=past('4804111900'), origin=past('Россия'),
         places=past('200'), net_kg=past('96000'), gross_kg=past('98000'), containers=d('4'), tare_kg=ANY, rate=past('97300'), service=words('97300', 'экспедированиевпорту', k='память'))

# k6: в заявке вес с контейнером, итог по таре, чужая ставка, Казахстан по адресу
s, me = Set('k6'), inn('990001414')
s.word('Заявка заказчика', ['Заявка 204-Х от 14 мая 2027 года', f'Груз отправляет {party("ООО «Дзержинская Химия Тест»", me)}, Нижегородская обл., г. Дзержинск, ул. Химиков-Тестовая, 6.',
                            'Груз получает ТОО «Алматы Полимер Тест», БИН 990340000027, г. Алматы, ул. Складская-Тестовая, 9.', 'Смола эпоксидная собственного производства в бочках, код ТН ВЭД 3907300009, 2 контейнера 20 футов, по 32 бочки.',
                            'Каждый контейнер: нетто груза 25 600 кг, вес брутто вместе с контейнером 28 250 кг, тара контейнера 2 250 кг.', 'Груз готов 20 мая. Срок доставки до 5 июня. Ставка перевозки 98 000 рублей за контейнер.'], pdf=True)
s.excel('1С', [['Заявка 204-Х', 'Продажа', 98000, 'руб.'], ['Контейнер', 'Тара'], *[[b, 2250] for b in boxes(560001, 2)], ['Вес итого', 4500]])
s.word('Договор СЭ-12', contract('СЭ', long=True))
s.word('Приложение 6', ['Приложение № 6 от 12.05.2027 к договору № СЭ-12 от 02.09.2026', 'Маршрут: Дзержинск – Озинки – Алматы-1.',
                        'Стоимость услуг Экспедитора 76 300 рублей за каждый контейнер 20 футов. В стоимость входят тариф, контейнер и терминал в Алматы.'])
s.answer('СЭ', sender_name=words('дзержинскаяхимиятест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('дзержинск', 'химиков'), receiver_name=words('алматыполимертест'), receiver_country=think('Казахстан'),
         receiver_address=words('алматы', 'складская'), route=words('дзержинск', 'озинки', 'алматы'), destination=words('алматы', k='додумать'), ready_from=think('20.05.2027'), ready_to=think('20.05.2027'), delivery_from=ANY,
         delivery_to=think('05.06.2027'), cargo=words('смолаэпоксидная'), gng=think('39073000'), tnved=d('3907300009'), origin=think('Россия'), places=think('64'), net_kg=think('51200'), gross_kg=think('52000'), containers=d('2'),
         tare_kg=d('2250'), rate=d('76300'), service=words('76300', 'терминал'))

# z1: заявка по-английски, даты словами по-английски, ставки таблицей со столбцами по размерам контейнера
s, me = Set('z1'), inn('990001515')
s.word('Booking request', ['BOOKING REQUEST No. BR-118 / 28 May 2027', f'Shipper: LLC "Amur Soya Test", INN {me}, 4 Demonstratsionnaya str., Blagoveshchensk, Amur region, Russia',
                           'Consignee: Harbin Demo Oil & Fat Co., Ltd., 77 Example Road, Daoli District, Harbin', "Commodity: soybean meal in big bags, HS code 2304000001", "Equipment: 6 x 20'DC",
                           'Per container: 21 big bags, net 21,000 kg, gross 21,126 kg', 'Cargo ready: June 7-9, 2027', 'Delivery to Harbin not later than July 1, 2027', 'Our buying rate for you: RUB 175,000 per container'], pdf=True)
s.word('Договор ВК-77', contract('ВК'), pdf=True)
s.word('Приложение 5 тарифы', ['Приложение № 5 от 25.05.2027 к договору № ВК-77 от 10.11.2026', 'Тарифы Экспедитора за единицу оборудования, рублей, без НДС (0%):'], table=[
    ('Направление', "20'DC", "40'HC"), ('Благовещенск – Забайкальск (эксп.) – Харбин', '132 600', '171 900'), ('Благовещенск – Гродеково (эксп.) – Далянь', '139 000', '183 400'),
    ('В тариф входит', 'провозная плата, контейнер, охрана', 'провозная плата, контейнер, охрана')])
s.answer('ВК', sender_name=words('amursoyatest|амурсоятест|амурскаясоятест'), sender_inn=d(me), sender_country=d('Россия'), sender_address=words('blagoveshchensk|благовещенск', 'demonstratsionnaya|демонстрационная'),
         receiver_name=words('harbindemooil'), receiver_country=think('Китай'), receiver_address=words('exampleroad', 'harbin'), route=words('благовещенск', 'забайкальск', 'харбин', net=['гродеково', 'далянь']),
         destination=words('harbin|харбин', k='додумать'), ready_from=think('07.06.2027'), ready_to=think('09.06.2027'), delivery_from=ANY, delivery_to=think('01.07.2027'), cargo=words('soybean|соев|шротсо'),
         gng=think('23040000'), tnved=d('2304000001'), origin=think('Россия'), places=think('126'), net_kg=think('126000'), gross_kg=think('126756'), containers=d('6'), tare_kg=NO, rate=d('132600'), service=words('охрана'))

# z2: импорт электроники, итоги в инвойсе, срок «до конца месяца», тара в выгрузке, у заказчика своя ставка
s, me = Set('z2'), inn('990001616')
s.text('Переписка.txt', f'''
02.06.2027, отдел закупок ООО «Ногинск Электро Тест» (ИНН {me}):
Здравствуйте! Поставщик в Шэньчжэне подтвердил отгрузку, забрать груз можно 14 июня. Инвойс во вложении.
Конечная станция Электроугли, оттуда машиной на наш склад: Московская обл., г. Ногинск, ул. Складская-Тестовая, 15.
Груз нужен нам на складе до 31 июля. Вашу цену 498 000 рублей согласовали.''')
s.word('Invoice SZ-5521', ['COMMERCIAL INVOICE SZ-5521, 1 June 2027', 'Seller: Shenzhen Demo Electronics Ltd., Block 6, Sample Industrial Park, Shenzhen, Guangdong', f'Buyer: OOO Noginsk Elektro Test, Skladskaya-Testovaya 15, Noginsk'],
       table=[('Item', 'HS code', 'Cartons', 'Net, kg', 'Gross, kg'), ('LED panel 600x600', '9405110090', '420', '5040', '5460'), ('LED driver', '9405990008', '440', '4420', '4860'), ('TOTAL', '', '860', '9460', '10320')], pdf=True)
s.excel('1С заявка 5521', [['Заявка покупателя', 'ЗП-5521'], ['Контейнер', 'Тип', 'Собственный вес, кг'], [box(570001), '40HC', 3860]])
s.word('Договор МТ-204', contract('МТ', long=True), pdf=True)
s.word('ДС 11', ['Дополнительное соглашение № 11 от 31.05.2027', 'к договору транспортной экспедиции № МТ-204 от 18.05.2026', 'Клиент поручает, а Экспедитор принимает к исполнению перевозки по маршруту Шэньчжэнь – Достык – Электроугли.',
                 'Цена услуг Экспедитора: 356 500 рублей за один 40-футовый контейнер, в том числе вывоз со склада поставщика и железнодорожный тариф.'])
s.answer('МТ', sender_name=words('shenzhendemo'), sender_inn=NO, sender_country=think('Китай'), sender_address=words('sampleindustrialpark', 'shenzhen'), receiver_name=words('ногинскэлектротест|noginskelektrotest'),
         receiver_country=think('Россия'), receiver_address=words('ногинск|noginsk', 'складская|skladskaya'), route=words('шэньчжэнь', 'достык', 'электроугли'), destination=words('ногинск|noginsk|электроугли', k='додумать'),
         ready_from=think('14.06.2027'), ready_to=think('14.06.2027'), delivery_from=ANY, delivery_to=think('31.07.2027'), cargo=words('led|светильник|панел|светодиод'), gng=ANY, tnved=ANY, origin=think('Китай'),
         places=d('860'), net_kg=d('9460'), gross_kg=d('10320'), containers=think('1'), tare_kg=d('3860'), rate=d('356500'), service=words('356500', 'вывозсосклада'))

# z3: порожние словами «парк», масса тары в тоннах, срок промежутком, ставка в самом договоре
s, me = Set('z3'), inn('990001717')
s.word('Обращение', ['ООО «Уральский Терминал Тест»', f'ИНН {me}, Свердловская обл., г. Березовский, ул. Контейнерная-Тестовая, 2', '17.06.2027', 'Прошу вернуть собственнику 20 порожних сорокафутовых контейнеров.',
                     'Отправка с нашей станции Екатеринбург-Товарный в период 21–25 июня, выгрузка на терминале в Чэнду.', 'Получает Chengdu Sample Containers Ltd, 12 Depot Demo Road, Qingbaijiang, Chengdu.', 'Масса тары одного контейнера 3,85 т.'], pdf=True)
s.word('Договор СЭ-12', contract('СЭ', ['3.1. За каждый порожний 40-футовый контейнер на направлении Екатеринбург-Товарный – Достык (эксп.) – Чэнду Клиент платит Экспедитору 37 800 рублей, за гружёный 144 600 рублей. Цена включает платформу и тариф.']), pdf=True)
s.text('Номера.txt', '; '.join(boxes(580001, 20)))
s.answer('СЭ', sender_name=words('уральскийтерминалтест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('березовский', 'контейнерная'), receiver_name=words('chengdusample'), receiver_country=think('Китай'),
         receiver_address=words('depotdemo', 'chengdu'), route=words('екатеринбург', 'достык', 'чэнду'), destination=words('chengdu|чэнду', k='додумать'), ready_from=think('21.06.2027'), ready_to=think('25.06.2027'), delivery_from=NO, delivery_to=NO,
         cargo=words('порожн'), gng=ANY, tnved=ANY, origin=ANY, empty=d('Да'), places=think('20'), net_kg=think('77000'), gross_kg=think('77000'), containers=d('20'), tare_kg=think('3850'), rate=d('37800'), service=words('37800', 'платформ'))

# z4: Киргизия, в переписке поправка: контейнеров стало больше
s, me = Set('z4'), inn('990001818')
s.text('Переписка с заказчиком.txt', f'''
21.06.2027 10:12 ООО «Подшипник Тест», ИНН {me}, г. Саратов, пр. Энтузиастов-Тестовый, 64
Просим организовать доставку подшипников (код 8482109008) в Бишкек, получатель ОсОО «Бишкек Механик Тест», ул. Фрунзе-Тестовая, 300. Нужны 3 контейнера по 20 футов, в каждом 24 ящика, нетто 18 тонн, брутто 18,6 тонны.
Готовы грузить 1 июля, доставить просим не позднее 20 июля.

21.06.2027 15:40 ООО «Подшипник Тест»
Поправка к утреннему письму: контейнеров будет 4, а не 3. Остальное без изменений.''')
s.word('Договор СЭ-12', contract('СЭ'))
s.word('Протокол цен', ['Протокол согласования договорной цены № 9 от 18.06.2027 к договору № СЭ-12 от 02.09.2026', 'Саратов-2 – Озинки – Аламедин', 'Экспедитору за контейнер 20 футов: 88 400 рублей. Включено: тариф, контейнер, раскредитование.'], pdf=True)
s.answer('СЭ', sender_name=words('подшипниктест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('саратов', 'энтузиастов'), receiver_name=words('бишкекмеханиктест'), receiver_country=think('Кыргызстан'),
         receiver_address=words('фрунзе'), route=words('саратов', 'озинки', 'аламедин'), destination=words('бишкек|фрунзе|аламедин', k='додумать'), ready_from=think('01.07.2027'), ready_to=think('01.07.2027'), delivery_from=ANY,
         delivery_to=think('20.07.2027'), cargo=words('подшипник'), gng=think('84821090'), tnved=d('8482109008'), origin=think('Россия'), places=think('96'), net_kg=think('72000'), gross_kg=think('74400'), containers=d('4'),
         tare_kg=NO, rate=d('88400'), service=words('раскредитование'))

# z5: повтор прошлой перевозки, но груз на контейнер другой
s = Set('z5')
s.text('Письмо.txt', '''
От кого: Северный Картон Тест
Когда: 05.07.2027
Добрый день. Нужна ещё одна партия картона в Сямынь для Xiamen Demo Board Trading Ltd, условия те же, что и раньше.
Отгружаем 5 контейнеров с 19 по 21 июля. В контейнер теперь входит 34 места, 24,5 тонны нетто и 24,9 тонны брутто.''')
memory = [order('ВК', '14', '01.06.2027', **BOARD, ready_from='07.06.2027', ready_to='09.06.2027', delivery_from='05.07.2027', delivery_to='10.07.2027', containers='2', places='60', net_kg='50000', gross_kg='50900', tare_kg='3900'),
          order('МТ', '58', '20.06.2027', **PULP, ready_from='25.06.2027', ready_to='27.06.2027', delivery_from='15.07.2027', delivery_to='20.07.2027', containers='3', places='312', net_kg='78000', gross_kg='79560', tare_kg='3800'),
          order('СЭ', '31', '28.06.2027', **FLOUR, ready_from='01.07.2027', ready_to='01.07.2027', delivery_from='11.07.2027', delivery_to='11.07.2027', containers='6', places='2880', net_kg='144000', gross_kg='144720', tare_kg='2250')]
s.answer('ВК', memory, number=past('15'), sender_name=words('северныйкартонтест'), sender_inn=past(SND), sender_country=past('Россия'), sender_address=words('новодвинск', k='память'), receiver_name=words('xiamendemoboard'),
         receiver_country=past('Китай'), receiver_address=words('harbourdemo', k='память'), route=words('новодвинск', 'забайкальск', 'сямынь', k='память'), destination=words('harbourdemo|сямынь', k='память'), ready_from=think('19.07.2027'),
         ready_to=think('21.07.2027'), delivery_from=ANY, delivery_to=ANY, cargo=words('картон'), gng=past('48051900'), tnved=past('4805199000'), origin=past('Россия'), places=think('170'), net_kg=think('122500'),
         gross_kg=think('124500'), containers=d('5'), tare_kg=ANY, rate=past('83900'), service=words('83900', k='память'))

# z6: вес в выгрузке вместе с тарой, в 1С вместо груза стоит масса контейнеров, ставка изменилась, срок в днях от погрузки
s, me = Set('z6'), inn('990001919')
s.word('Заявка на июль', ['Заявка № 312 от 08.07.2027', 'Наименование груза: карбамид марки Б в мешках, код ТН ВЭД ЕАЭС 3102101000', f'Кто отправляет: {party("ООО «Пермские Удобрения Тест»", me)}, г. Пермь, ул. Промышленная-Тестовая, 96',
                          'Кому: ТОО «Караганда Агро Тест», БИН 990540000036', 'Куда: г. Караганда, ул. Элеваторная-Тестовая, 5', '3 контейнера 20 футов, в каждом 480 мешков', 'Погрузка 15 июля', 'Срок доставки 12–14 дней с даты погрузки',
                          'Вес груза в каждом контейнере: нетто 24 000 кг, брутто 24 048 кг'])
s.excel('Реализация 1С', [['Заявка 312'], ['Номер контейнера', 'Тара, кг', 'Масса с контейнером, кг'], *[[b, 2210, 26258] for b in boxes(590001, 3)], ['Итого, кг', 6630, 78774], ['Цена реализации, руб.', 101500]])
s.word('Договор МТ-204', contract('МТ'), pdf=True)
s.word('Приложения о ставках', ['Приложение № 12 от 01.04.2027 к договору № МТ-204 от 18.05.2026', 'Пермь-Сортировочная – Карталы – Караганда-Сортировочная: ставка Экспедитора 71 200 рублей за контейнер 20 футов.',
                                'Приложение № 14 от 01.07.2027 к договору № МТ-204 от 18.05.2026', 'Пермь-Сортировочная – Карталы – Караганда-Сортировочная: ставка Экспедитора 74 900 рублей за контейнер 20 футов, включая контейнер, тариф и подачу под выгрузку.'], pdf=True)
s.answer('МТ', sender_name=words('пермскиеудобрениятест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('пермь', 'промышленная'), receiver_name=words('карагандаагротест'), receiver_country=think('Казахстан'),
         receiver_address=words('караганда', 'элеваторная'), route=words('пермь', 'карталы', 'караганда'), destination=words('караганда', k='додумать'), ready_from=think('15.07.2027'), ready_to=think('15.07.2027'),
         delivery_from=think('27.07.2027'), delivery_to=think('29.07.2027'), cargo=words('карбамид'), gng=think('31021010'), tnved=d('3102101000'), origin=think('Россия'), places=think('1440'), net_kg=think('72000'), gross_kg=think('72144'),
         containers=d('3'), tare_kg=d('2210'), rate=d('74900'), service=words('74900', 'подачуподвыгрузку|подачаподвыгрузку'))

# v и w: графы заявок как в настоящих бланках перевозчиков, реквизиты сторон двумя колонками в конце договора, двуязычный договор, новые страны и экспедиторы
F.update({k: {'name': n, 'inn': inn(i), 'kpp': kpp, 'address': a, 'contract': c, 'date': d, 'reg': r} for k, n, i, kpp, a, c, d, r in (
    ('ТМ', 'ООО «ТрансМост Тест»', '990003030', '990003301', '630000, г. Новосибирск, ул. Мостовая-Тестовая, д. 8', 'ТЭО-27/045', '14.04.2027', 'GL-0004-00004-04/00000004'),
    ('ЕР', 'АО «Евразийский Рейл Тест»', '990003131', '990003311', '000007, г. Москва, Тестовый проезд, д. 12', 'ЕРТ-118/27', '03.03.2027', ''))})
OURS = ('ООО «Наша Логистика Тест»', f'ИНН {US_INN}, КПП 990001011', '000001, г. Москва, ул. Примерная, д. 10, офис 5', 'р/с 40702810000000000017, БИК 000000017')
HOLDING = ('ТОО «Наш Холдинг Тест»', 'БИН 990140000015', '010000, г. Астана, ул. Учебная-Тестовая, д. 3', 'IBAN KZ00TEST0000000000000017')
LAW = ['Экспедитор вправе привлекать к исполнению своих обязанностей третьих лиц, оставаясь ответственным за их действия перед Клиентом.', 'Клиент обязан предоставить Экспедитору достоверные сведения о свойствах груза, условиях его перевозки и иную информацию, необходимую для исполнения договора, не позднее чем за 5 рабочих дней до начала перевозки.',
       'За простой контейнера сверх 10 суток на территории станции назначения Клиент уплачивает 1 200 рублей за каждые сутки за один контейнер 20 футов и 1 800 рублей за один контейнер 40 футов.', 'Расчёты производятся на основании счетов Экспедитора в течение 7 банковских дней с даты выставления счёта. Датой оплаты считается дата поступления средств на расчётный счёт.',
       'Экспедитор отвечает за утрату, недостачу или повреждение груза в размере действительной стоимости груза, если не докажет, что они произошли вследствие обстоятельств, которые он не мог предотвратить.', 'Стороны освобождаются от ответственности за полное или частичное неисполнение обязательств, если оно вызвано обстоятельствами непреодолимой силы, о которых сторона уведомила другую сторону в течение 3 суток.',
       'Споры разрешаются путём переговоров, срок ответа на претензию 30 календарных дней. При недостижении согласия спор передаётся в арбитражный суд по месту нахождения истца.', 'Стороны обязуются не раскрывать третьим лицам условия договора и сведения, полученные в ходе его исполнения, в течение 3 лет после прекращения договора.',
       'Договор вступает в силу с даты подписания и действует до 31 декабря 2028 года. Если ни одна из сторон не заявит о прекращении договора за 30 дней до окончания срока, он продлевается на следующий календарный год.', 'Все изменения и дополнения действительны, если они совершены в письменной форме и подписаны уполномоченными представителями сторон. Документы, переданные по электронной почте, имеют силу до обмена оригиналами.']


def called(date):
    """«14 апреля 2027 года»: так пишут дату в настоящих договорах"""
    day, month, year = date.split('.')
    return f'{int(day)} {"января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()[int(month) - 1]} {year}'


def modern(f, pages=0, us=OURS):
    """Договор с датой словами и реквизитами двумя колонками в конце: (строки, таблица)"""
    x = F[f]
    lines = [f'ДОГОВОР ТРАНСПОРТНОЙ ЭКСПЕДИЦИИ № {x["contract"]}', f'г. Москва, {called(x["date"])} года',
             f'{x["name"]} (далее – «Экспедитор») в лице генерального директора Тестова Т.Т., действующего на основании Устава, с одной стороны, и {us[0]} (далее – «Клиент») в лице директора Примерова П.П., действующего на основании Устава, с другой стороны, заключили договор о нижеследующем:',
             '1.1. Экспедитор обязуется за вознаграждение и за счёт Клиента выполнить или организовать выполнение услуг, связанных с перевозкой грузов Клиента в контейнерах.',
             '1.2. Маршрут, сроки и стоимость услуг стороны согласуют в приложениях к договору либо в переписке по электронной почте.', *([f'1.3. Экспедитор включён в реестр экспедиторов, номер уведомления {x["reg"]}.'] if x['reg'] else []),
             *[f'{2 + i // 5}.{1 + i % 5}. {LAW[i * 7 % len(LAW)]}' for i in range(max(4, pages * 9))], 'РЕКВИЗИТЫ И ПОДПИСИ СТОРОН']
    return lines, list(zip(('Экспедитор:', x['name'], f'ИНН {x["inn"]}, КПП {x["kpp"]}', x['address'], 'р/с 40702810000000000025, БИК 000000025', '___________ Тестов Т.Т.'), ('Клиент:', *us, '___________ Примеров П.П.')))


def bilingual(f, us, english):
    x = F[f]
    return [f'CONTRACT / ДОГОВОР № {x["contract"]}', f'Moscow, March 3, 2027 / г. Москва, {called(x["date"])} г.',
            f'Eurasian Rail Test JSC, hereinafter referred to as the "Forwarder", and {english}, hereinafter referred to as the "Client", have concluded this Contract as follows:',
            f'{x["name"]}, именуемое в дальнейшем «Экспедитор», и {us[0]}, именуемое в дальнейшем «Клиент», заключили настоящий договор о нижеследующем:',
            '1. The Forwarder shall arrange carriage of the Client\'s cargo in containers by rail for a fee. / Экспедитор за вознаграждение организует перевозку грузов Клиента в контейнерах железнодорожным транспортом.',
            '2. Rates and routes are agreed in annexes hereto. / Ставки и маршруты согласуются в приложениях к договору.', '3. This Contract is valid until December 31, 2028. / Договор действует до 31 декабря 2028 года.',
            'DETAILS OF THE PARTIES / РЕКВИЗИТЫ СТОРОН'], list(zip(('Forwarder / Экспедитор', x['name'], f'ИНН {x["inn"]}, КПП {x["kpp"]}', x['address'], 'р/с 40702810000000000033'), ('Client / Клиент', *us)))


when = lambda f: words(check.squash(F[f]['contract']), check.squash(F[f]['date']) + '|' + check.squash(called(F[f]['date'])))

# v1: экспорт, бланк с пронумерованными графами, ОКПО, коды станции, ставка в таблице с НДС и без, срок действия заявки не срок доставки
s, me = Set('v1'), inn('990002020')
s.word('Заявка на перевозку 64', ['ЗАЯВКА № 64 от «12» июля 2027 года на перевозку груза железнодорожным транспортом'], table=[
    ('1. Станция, код станции, дорога отправления груза', 'Лена-Восточная, 928001, Восточно-Сибирская ж.д.'), ('2. Отправитель (наименование предприятия), ОКПО', f'ООО «Усть-Кутский Лес Тест», ИНН {me}, ОКПО 99000111'),
    ('3. Адрес отправителя', 'Иркутская обл., г. Усть-Кут, ул. Лесозаводская-Тестовая, 40'), ('4. Станция, дорога назначения', 'Путянь, Китайские железные дороги'), ('5. Получатель (наименование предприятия)', 'Zhengzhou Demo Wood Import Co., Ltd'),
    ('6. Адрес получателя', 'No. 120 Sample Ring Road, Zhengzhou, Henan'), ('7. Контактное лицо, телефон получателя', 'Mr. Li, +86 000 0000 0000'), ('8. Тип контейнера', '40HC'), ('9. Количество контейнеров', '8'),
    ('10. Наименование груза', 'Пиломатериалы хвойных пород обрезные, сосна'), ('11. Код груза по ЕТСНГ / ГНГ', '091069 / 44071200'), ('12. Количество мест и вес груза в одном контейнере', '16 пачек, нетто 25,8 т, брутто 26,2 т'),
    ('13. Дата загрузки', '26.07.2027 – 30.07.2027'), ('14. Плательщик железнодорожного тарифа', 'Экспедитор'), ('15. Срок действия заявки', '31.08.2027')])
lines, table = modern('ТМ')
s.word('Договор ТЭО-27-045', lines, table, pdf=True)
s.word('Приложение 3 ставки', ['Приложение № 3 от 09.07.2027 к договору транспортной экспедиции № ТЭО-27/045 от 14.04.2027', 'Стороны согласовали следующие ставки Экспедитора за 1 контейнер 40HC. В ставку включены предоставление контейнера и фитинговой платформы, провозная плата по территории РФ и КНР, охрана. Срок доставки 28 суток с даты отправления.'], table=[
    ('Станция отправления', 'Погранпереход', 'Станция назначения', 'Ставка без НДС, рублей', 'НДС 0%, рублей', 'Ставка с НДС, рублей'), ('Лена-Восточная', 'Забайкальск', 'Путянь (Чжэнчжоу)', '214 800', '0', '214 800'), ('Лена-Восточная', 'Забайкальск', 'Далянь', '207 300', '0', '207 300')])
s.answer('ТМ', contract=when('ТМ'), sender_name=words('устькутскийлестест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('усть', 'лесозаводская'), receiver_name=words('zhengzhoudemowood'), receiver_country=think('Китай'),
         receiver_address=words('sampleringroad', 'zhengzhou'), route=words('ленавосточная', 'забайкальск', 'путянь|чжэнчжоу', net=['далянь']), destination=words('zhengzhou|чжэнчжоу|путянь', k='додумать'), ready_from=d('26.07.2027'), ready_to=d('30.07.2027'),
         delivery_from=think(ot='22.08.2027', do='24.08.2027'), delivery_to=think(ot='26.08.2027', do='28.08.2027'), cargo=words('пиломатериалы'), gng=d('44071200'), tnved=NO, origin=think('Россия'), places=think('128'), net_kg=think('206400'),
         gross_kg=think('209600'), containers=d('8'), tare_kg=NO, rate=d('214800'), service=words('фитинговойплатформы', 'охрана'))

# v2: импорт морем и по железной дороге, бланк «Параметры поручения», ставку экспедитор подтвердил письмом
s, me = Set('v2'), inn('990002121')
s.word('Поручение клиента', ['Поручение от 19.07.2027 к договору № НЛ-31/27 от 02.02.2027', f'Клиент: ООО «Шинный Двор Тест», ИНН {me}. Исполнитель: ООО «Наша Логистика Тест».'], table=[
    ('Параметры поручения', 'Данные', 'Примечание'), ('Вид сообщения (транзит/экспорт/импорт)', 'импорт', ''), ('Страна отправления', 'КНР', ''), ('Пункт отправления (адрес погрузки, порт, станция)', 'порт Нинбо', 'FOB Ningbo'),
    ('Грузоотправитель (наименование, адрес)', 'Ningbo Demo Tyre Export Co., Ltd., 8 Sample Port Road, Beilun, Ningbo', ''), ('Страна назначения', 'Российская Федерация', ''),
    ('Пункт назначения (адрес выгрузки, станция)', 'ст. Селятино, далее автовывоз: Московская обл., г. Подольск, ул. Шинная-Тестовая, 18', ''), ('Грузополучатель (наименование, адрес)', 'ООО «Шинный Двор Тест», 142100, Московская обл., г. Подольск, ул. Шинная-Тестовая, 18', ''),
    ('Наименование груза, код ТН ВЭД, вид упаковки', 'Шины пневматические новые для легковых автомобилей, 4011100009', 'без поддонов'), ('Количество груза', '3 270 шт., нетто 29 430 кг, брутто 29 757 кг', 'на всю партию'), ('Количество и тип контейнеров', '3 x 40HC', 'COC'),
    ('Готовность груза', 'со 2 по 4 августа 2027', ''), ('Согласованная ставка', '505 000 руб./контейнер', 'включая автовывоз'), ('Срок действия согласованной ставки', 'до 31.08.2027', ''), ('Желаемая дата прибытия', 'не позднее 25 сентября', '')], pdf=True)
s.text('Ответ экспедитора.txt', """
От: ООО «ТрансМост Тест», отдел продаж
Дата: 20.07.2027
Тема: ставка Нинбо – Селятино
Добрый день! По договору № ТЭО-27/045 от 14.04.2027 подтверждаем для отправок августа:
Нинбо – Восточный – Селятино, контейнер 40HC: 412 000 руб. за контейнер, НДС 0%. В ставку включено: морской фрахт, терминальная обработка в порту Восточный, железнодорожный тариф до Селятино.
Контейнер 20DC на том же направлении: 296 000 руб.
С уважением, Тестова А.А., тел. 8 (000) 000-00-00""")
s.word('Договор ТЭО-27-045', *modern('ТМ', pages=1))
s.answer('ТМ', contract=when('ТМ'), sender_name=words('ningbodemotyre'), sender_inn=NO, sender_country=d('Китай'), sender_address=words('sampleportroad', 'ningbo'), receiver_name=words('шинныйдвортест'), receiver_country=d('Россия'),
         receiver_address=words('подольск', 'шинная'), route=words('нинбо', 'восточный', 'селятино'), destination=words('подольск|селятино'), ready_from=think('02.08.2027'), ready_to=think('04.08.2027'), delivery_from=ANY, delivery_to=think('25.09.2027'),
         cargo=words('шины'), gng=think('40111000'), tnved=d('4011100009'), origin=think('Китай'), places=d('3270'), net_kg=d('29430'), gross_kg=d('29757'), containers=d('3'), tare_kg=NO, rate=d('412000'), service=words('морскойфрахт', 'терминальнаяобработка'))

# v3: наша компания из Казахстана, двуязычный договор, медь связками: вес связки × связок × контейнеров
s = Set('v3')
s.excel('Заявка КАТ-09', [['Заявка на отправку', 'КАТ-09', 'от', '26.07.2027'], ['Грузоотправитель', 'ТОО «Балхаш Медь Тест», БИН 990640000022'], ['Адрес', 'Карагандинская обл., г. Балхаш, ул. Заводская-Тестовая, 1'],
                          ['Грузополучатель', 'Shanghai Demo Metals Co., Ltd., 300 Example Avenue, Pudong, Shanghai'], ['Станция отправления', 'Балхаш-1'], ['Станция назначения', 'Янпу (Шанхай)'], ['Груз', 'Катоды медные', 'Код ТН ВЭД', '7403110000'],
                          ['Контейнеры', 10, "20'DC"], ['Связок в контейнере', 8], ['Нетто одной связки, кг', 2500], ['Брутто одной связки, кг', 2510], ['Готовность груза', '09.08.2027'], ['Доставить до', '15.09.2027']])
s.word('Contract ERT-118', *bilingual('ЕР', HOLDING, 'Our Holding Test LLP'), pdf=True)
s.word('Приложение 3 к договору', ['Приложение № 3 от 20.07.2027 к договору № ЕРТ-118/27 от 03.03.2027', 'Маршрут: Балхаш-1 – Алтынколь – Янпу.', 'Ставка Экспедитора: 298 000 (двести девяносто восемь тысяч) рублей РФ за один контейнер 20 футов, НДС 0%. Ставка включает железнодорожный тариф по территории Казахстана и Китая, перегруз на станции Алтынколь и экспедирование.'])
s.text('1C контейнеры.csv', 'Контейнер;Тип;Тара, кг\n' + '\n'.join(f'{b};20DC;2180' for b in boxes(610001, 10)), 'cp1251')
s.answer('ЕР', company='ТОО «Наш Холдинг Тест»', client=words('нашхолдингтест', '990140000015'), contract=when('ЕР'), registry_number=NO, sender_name=words('балхашмедьтест'), sender_inn=ANY, sender_country=think('Казахстан'), sender_address=words('балхаш', 'заводская'),
         receiver_name=words('shanghaidemometals'), receiver_country=think('Китай'), receiver_address=words('exampleavenue', 'shanghai'), route=words('балхаш', 'алтынколь', 'янпу'), destination=words('shanghai|шанхай|янпу', k='додумать'),
         ready_from=d('09.08.2027'), ready_to=d('09.08.2027'), delivery_from=ANY, delivery_to=d('15.09.2027'), cargo=words('катодымедные'), gng=think('74031100'), tnved=d('7403110000'), origin=think('Казахстан'), places=think('80'), net_kg=think('200000'),
         gross_kg=think('200800'), containers=d('10'), tare_kg=d('2180'), rate=d('298000'), service=words('перегруз', 'экспедирование'))

# v4: внутри России, сообщение из мессенджера, получатель сам автор, кодов нет, ставка с НДС и без
s, a, b = Set('v4'), inn('990002222'), inn('990002323')
s.text('Сообщение.txt', f"""
[29.07.2027 11:05] Снабжение Дальневосточный Сад:
Здравствуйте! надо отвезти грунт для рассады из Воронежа в Хабаровск
грузит ООО «Воронежский Грунт Тест», ИНН {a}, г. Воронеж, ул. Складская-Тестовая, 77
получаем мы: ООО «Дальневосточный Сад Тест», ИНН {b}, г. Хабаровск, ул. Тепличная-Тестовая, 6
2 контейнера 40 фут, всего 3360 мешков, нетто 50,4 т, брутто 50,9 т
[29.07.2027 11:09] Снабжение Дальневосточный Сад:
забирать 11 августа, привезти к 10 сентября
по цене 239 000 за контейнер договорились""")
s.word('Договор СЭ-12', contract('СЭ', long=True), pdf=True)
s.word('Спецификация ставок 8', ['Спецификация № 8 от 28.07.2027 к договору № СЭ-12 от 02.09.2026', 'Ставки Экспедитора за один контейнер, рублей. В ставку входит предоставление контейнера, тариф и оформление документов на станции.'], table=[
    ('Маршрут', 'Контейнер', 'Без НДС', 'НДС 22%', 'С НДС'), ('Придача – Хабаровск-2', '20 футов', '121 000', '26 620', '147 620'), ('Придача – Хабаровск-2', '40 футов', '165 000', '36 300', '201 300')])
s.answer('СЭ', sender_name=words('воронежскийгрунттест'), sender_inn=d(a), sender_country=think('Россия'), sender_address=words('воронеж', 'складская'), receiver_name=words('дальневосточныйсадтест'), receiver_country=think('Россия'),
         receiver_address=words('хабаровск', 'тепличная'), route=words('придача', 'хабаровск'), destination=words('хабаровск', k='додумать'), ready_from=think('11.08.2027'), ready_to=think('11.08.2027'), delivery_from=ANY, delivery_to=think('10.09.2027'),
         cargo=words('грунт'), gng=NO, tnved=NO, origin=ANY, places=d('3360'), net_kg=think('50400'), gross_kg=think('50900'), containers=d('2'), tare_kg=NO, rate=d(['165000', '201300']), service=words('предоставлениеконтейнера', 'тариф'))

# v5: транзит из Польши в Китай, заявка по-английски, код из восьми цифр, срок в днях, цена заказчика в евро
s = Set('v5')
s.word('Transport order TO-2207', ['TRANSPORT ORDER TO-2207 dated 02/08/2027', 'Shipper: Demo Meble Sp. z o.o., ul. Testowa 14, 05-800 Pruszkow', 'Consignee: Chengdu Sample Furniture Import Co., Ltd., 66 Demo Street, Qingbaijiang, Chengdu', 'Terminal of departure: Malaszewicze. Terminal of destination: Chengdu.',
                                   "Cargo: wooden bedroom furniture, CN code 94035000", "Equipment: 2 x 40'HC", 'Each container: 310 cartons, N.W. 9 800 kg, G.W. 10 650 kg', 'Loading: 16 - 18 August 2027', 'Agreed freight: EUR 4 950 per container', 'Payment within 14 days after arrival'], pdf=True)
s.word('Договор ВК-77', contract('ВК', long=True))
s.word('Приложение 9 к ВК-77', ['Приложение № 9 от 30.07.2027 к договору № ВК-77 от 10.11.2026', 'Маршрут перевозки: Малашевичи – Брест – Достык – Чэнду. Транзитное время 16–18 суток с даты отправления.',
                                'Стоимость услуг Экспедитора 386 000 рублей за контейнер 40 футов, НДС 0%, включая перегруз в Бресте, тариф на всём пути следования и слежение.'], pdf=True)
s.answer('ВК', sender_name=words('demomeble'), sender_inn=NO, sender_country=think('Польша'), sender_address=words('testowa', 'pruszkow'), receiver_name=words('chengdusamplefurniture'), receiver_country=think('Китай'), receiver_address=words('demostreet', 'chengdu'),
         route=words('малашевичи', 'брест', 'достык', 'чэнду'), destination=words('chengdu|чэнду', k='додумать'), ready_from=think('16.08.2027'), ready_to=think('18.08.2027'), delivery_from=think(ot='31.08.2027', do='04.09.2027'), delivery_to=think(ot='03.09.2027', do='06.09.2027'),
         cargo=words('furniture|мебель'), gng=think('94035000'), tnved=d('94035000'), origin=think('Польша'), places=think('620'), net_kg=think('19600'), gross_kg=think('21300'), containers=d('2'), tare_kg=NO, rate=d('386000'), service=words('386000', 'перегруз'))

# v6: импорт, упаковочный лист Excel с датой 2027/8/3 и строками без итога, письмо покупателя без реквизитов
s, me = Set('v6'), inn('990002424')
s.excel('Packing list GZ2027-088', [['PACKING LIST'], ['No.:', 'GZ2027-088', '', 'Date:', '2027/8/3'], ['From:', 'Guangzhou Demo Lighting Factory, 7 Sample Town, Nansha District, Guangzhou'], ['To:', f'OOO "Svetoch Test", INN {me}, 9 Testovaya st., Samara, Russia'],
                                    ['Item', 'Description', 'HS CODE', 'PKGS', 'N.W. (KG)', 'G.W. (KG)', 'CBM'], ['SL-60', 'LED street lamp 60W', '9405410039', 220, 3300, 3740, 31.2], ['SL-90', 'LED street lamp 90W', '9405410039', 180, 2520, 2916, 28.4]])
s.text('Письмо покупателя.txt', """
От: ООО «Светоч Тест», закупки
Дата: 09.08.2027
Добрый день. Фабрика готова отдать груз 20 августа, это один 40HC, упаковочный во вложении. Везите до станции Безымянка, оттуда заберём сами. Надо успеть к 1 октября, открываем магазин.
Ставку 459 000 подтверждаем.""")
s.word('Договор МТ-204', contract('МТ', long=True), pdf=True)
s.word('ДС 15 к МТ-204', ['Дополнительное соглашение № 15 от 06.08.2027 к договору № МТ-204 от 18.05.2026', '1. По маршруту Гуанчжоу – Забайкальск – Безымянка ставка Экспедитора составляет: 371 400 рублей за контейнер 40HC, 289 000 рублей за контейнер 20DC, НДС 0%.',
                          '2. В ставку включено: предоставление контейнера, вывоз с фабрики, железнодорожный тариф.', '3. Остальные условия договора без изменений.'])
s.answer('МТ', sender_name=words('guangzhoudemolighting'), sender_inn=NO, sender_country=think('Китай'), sender_address=words('sampletown', 'guangzhou'), receiver_name=words('светочтест|svetochtest'), receiver_country=d('Россия'), receiver_address=words('testovaya|тестовая', 'samara|самара'),
         route=words('гуанчжоу', 'забайкальск', 'безымянка'), destination=words('безымянка|samara|самара', k='додумать'), ready_from=think('20.08.2027'), ready_to=think('20.08.2027'), delivery_from=ANY, delivery_to=think('01.10.2027'), cargo=words('lamp|светильник|фонар|ламп'),
         gng=think('94054100'), tnved=d('9405410039'), origin=think('Китай'), places=think('400'), net_kg=think('5820'), gross_kg=think('6656'), containers=think('1'), tare_kg=NO, rate=d('371400'), service=words('вывозсфабрики'))

# w1: экспорт бумаги, заявка сканом, в выгрузке 1С две заявки, ставка зависит от даты отправки
s, me = Set('w1'), inn('990002525')
s.word('Заявка 1207', ['Заявка № 1207 от 09.08.2027', f'Отправитель: АО «Пермская Бумага Тест», ИНН {me}', 'Адрес погрузки: Пермский край, г. Краснокамск, ул. Бумажников-Тестовая, 2', 'Получатель: Guangzhou Sample Print Co., Ltd., 45 Demo Avenue, Guangzhou',
                       'Груз: бумага офсетная в рулонах, ТН ВЭД 4802550000', 'Контейнеры: 4 шт. по 40 футов, вес в выгрузке из 1С', 'Погрузка 6–8 сентября 2027 г.'], scan=True)
s.excel('Выгрузка 1С', [['Заявка', 'Контейнер', 'Рулонов', 'Нетто, кг', 'Брутто, кг', 'Тара, кг'], *[['1206', b, 40, 25000, 25300, 3900] for b in boxes(620001, 2)], *[['1207', b, r, n, g, 3900] for b, (r, n, g) in zip(boxes(621001, 4), ((36, 25200, 25560), (36, 25150, 25510), (35, 24500, 24850), (36, 25250, 25610)))]])
s.word('Договор ЕРТ-118', *modern('ЕР', pages=1), pdf=True)
s.word('Приложение 7', ['Приложение № 7 от 25.05.2027 к договору № ЕРТ-118/27 от 03.03.2027', 'Маршрут: Менделеево – Забайкальск (эксп.) – Гуанчжоу, контейнер 40 футов.', 'Для отправок с 01.06.2027 по 31.08.2027 ставка Экспедитора 239 000 рублей за контейнер.',
                        'Для отправок с 01.09.2027 по 30.11.2027 ставка Экспедитора 251 500 рублей за контейнер.', 'Обе ставки включают предоставление контейнера, провозную плату и охрану груза по территории России.'])
s.answer('ЕР', contract=when('ЕР'), registry_number=NO, sender_name=words('пермскаябумагатест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('краснокамск', 'бумажников'), receiver_name=words('guangzhousampleprint'), receiver_country=think('Китай'),
         receiver_address=words('demoavenue', 'guangzhou'), route=words('менделеево', 'забайкальск', 'гуанчжоу'), destination=words('guangzhou|гуанчжоу', k='додумать'), ready_from=think('06.09.2027'), ready_to=think('08.09.2027'), delivery_from=NO, delivery_to=NO,
         cargo=words('бумагаофсетная'), gng=think('48025500'), tnved=d('4802550000'), origin=think('Россия'), places=think('143'), net_kg=think('100100'), gross_kg=think('101530'), containers=d('4'), tare_kg=d('3900'), rate=d('251500'), service=words('251500|включают', 'провознуюплату|провознаяплата'))

# w2: импорт, упаковочный лист на двух языках с иероглифами, срок доставки промежутком дней, ставка цифрами и прописью
s, me = Set('w2'), inn('990002626')
s.word('Packing list CQ-771', ['装箱单 PACKING LIST No. CQ-771', '发货人 Shipper: Chongqing Demo Motor Co., Ltd 重庆示例电机有限公司', '地址 Address: 21 Example Road, Yubei, Chongqing 重庆市渝北区示例路21号', f'收货人 Consignee: ООО «Мотор Сервис Тест», ИНН {me}, Московская обл., г. Чехов, ул. Моторная-Тестовая, 31',
                               '品名 Goods: electric motors 电动机, HS 8501523000', '件数 Packages: 96 wooden cases', '净重 Net weight: 21 600 KGS', '毛重 Gross weight: 22 848 KGS', '原产国 Country of origin: China'])
s.word('Заявка', ['В ООО «Наша Логистика Тест»', 'ЗАЯВКА № 88-И от 11.08.2027', 'Просим организовать доставку электродвигателей по упаковочному листу CQ-771 из Чунцина до станции Столбовая, один контейнер 40HC.', 'Груз будет готов 17–19 августа 2027 года.',
                  'Срок доставки до станции назначения 25–30 дней с даты отправления.', 'Стоимость 471 000 рублей за контейнер согласована.', 'ООО «Мотор Сервис Тест», отдел логистики'], pdf=True)
s.word('Договор ЕРТ-118', *bilingual('ЕР', OURS, 'Our Logistics Test LLC'))
s.word('Протокол 11', ['Протокол № 11 от 10.08.2027 согласования договорной цены к договору № ЕРТ-118/27 от 03.03.2027', 'Маршрут Чунцин – Достык – Столбовая. Цена услуг Экспедитора за 1 (один) контейнер 40HC: 367 200 (триста шестьдесят семь тысяч двести) рублей, НДС 0%.',
                       'Цена включает железнодорожный тариф, контейнер, раскредитование на станции назначения.'], pdf=True)
s.answer('ЕР', contract=when('ЕР'), registry_number=NO, sender_name=words('chongqingdemomotor'), sender_inn=NO, sender_country=think('Китай'), sender_address=words('exampleroad', 'chongqing'), receiver_name=words('моторсервистест'), receiver_country=think('Россия'),
         receiver_address=words('чехов', 'моторная'), route=words('чунцин', 'достык', 'столбовая'), destination=words('чехов|столбовая', k='додумать'), ready_from=think('17.08.2027'), ready_to=think('19.08.2027'), delivery_from=think(ot='10.09.2027', do='13.09.2027'),
         delivery_to=think(ot='16.09.2027', do='19.09.2027'), cargo=words('motor|электродвигател'), gng=think('85015230'), tnved=d('8501523000'), origin=d('Китай'), places=d('96'), net_kg=d('21600'), gross_kg=d('22848'), containers=think('1'),
         tare_kg=NO, rate=d('367200'), service=words('раскредитование'))

# w3: порожние из Узбекистана, тара у контейнеров разная
s = Set('w3')
s.word('Письмо 45-э', ['Исх. № 45/э от 16.08.2027', 'Просим принять к перевозке порожние контейнеры 40HC, 6 единиц, по маршруту Чукурсай – Сиань. Номера и вес тары указаны в приложенном списке.', 'Грузоотправитель: ООО «Ташкент Терминал Тест», ИНН 990770001, Узбекистан, г. Ташкент, ул. Вокзальная-Тестовая, 1',
                       "Грузополучатель: Xi'an Demo Box Leasing Ltd., 1 Sample Dryport Road, Xi'an", 'Контейнеры будут готовы к вывозу 25.08.2027.'], pdf=True)
s.excel('Список', [['№', 'Номер контейнера', 'Тара, кг'], *[[i, b, t] for i, (b, t) in enumerate(zip(boxes(630001, 6), (3800, 3820, 3900, 3880, 3800, 3900)), 1)]])
s.word('Договор СЭ-12', contract('СЭ'), pdf=True)
s.word('Приложение 10', ['Приложение № 10 от 12.08.2027 к договору № СЭ-12 от 02.09.2026', 'Ставки Экспедитора по маршруту Чукурсай – Алтынколь – Сиань за контейнер 40 футов:'], table=[('Состояние', 'Ставка, руб.', 'Включено'), ('Гружёный', '233 000', 'тариф, платформа, охрана'), ('Порожний', '52 600', 'тариф, платформа')])
s.answer('СЭ', sender_name=words('ташкенттерминалтест'), sender_inn=ANY, sender_country=d('Узбекистан'), sender_address=words('ташкент', 'вокзальная'), receiver_name=words('demoboxleasing'), receiver_country=think('Китай'), receiver_address=words('sampledryport'),
         route=words('чукурсай', 'сиань'), destination=words('xian|сиань', k='додумать'), ready_from=d('25.08.2027'), ready_to=d('25.08.2027'), delivery_from=NO, delivery_to=NO, cargo=words('порожн'), gng=ANY, tnved=ANY, origin=ANY, empty=d('Да'), places=think('6'),
         net_kg=think('23100'), gross_kg=think('23100'), containers=d('6'), tare_kg=ANY, rate=d('52600'), service=words('платформа'))

# w4: маршрут и груз как в прошлом поручении, получатель новый
s = Set('w4')
s.text('Письмо.txt', """
От: ООО «Северный Картон Тест»
Дата: 18.08.2027
Добрый день! Отправляем ещё целлюлозу в Сиань, всё по образцу поручения № 41, но получатель на этот раз другой:
Xi'an Sample Tissue Ltd., 9 Demo Park, Xi'an, China
Контейнеров два, загрузка каждого такая же, как тогда. Груз будет готов с 30 августа по 1 сентября.""")
memory = [order('МТ', '41', '20.07.2027', **PULP, ready_from='26.07.2027', ready_to='28.07.2027', delivery_from='16.08.2027', delivery_to='21.08.2027', containers='4', places='416', net_kg='104000', gross_kg='106080', tare_kg='3800'),
          order('МТ', '42', '02.08.2027', **BOARD, ready_from='09.08.2027', ready_to='11.08.2027', delivery_from='06.09.2027', delivery_to='10.09.2027', containers='2', places='60', net_kg='50000', gross_kg='50900', tare_kg='3900'),
          order('СЭ', '17', '10.08.2027', **FLOUR, ready_from='15.08.2027', ready_to='15.08.2027', delivery_from='25.08.2027', delivery_to='25.08.2027', containers='6', places='2880', net_kg='144000', gross_kg='144720', tare_kg='2250')]
s.answer('МТ', memory, number=past('43'), sender_name=words('северныйкартонтест'), sender_inn=past(SND), sender_country=past('Россия'), sender_address=words('новодвинск', k='память'), receiver_name=words('xiansampletissue'), receiver_country=d('Китай'),
         receiver_address=words('demopark'), route=words('новодвинск', 'достык', 'сиань', k='память'), destination=words('demopark|сиань|xian', k='додумать', net=['demostreet']), ready_from=think('30.08.2027'), ready_to=think('01.09.2027'), delivery_from=ANY, delivery_to=ANY,
         cargo=words('целлюлоз'), gng=past('47032100'), tnved=past('4703210000'), origin=past('Россия'), places=past('208'), net_kg=past('52000'), gross_kg=past('53040'), containers=think('2'), tare_kg=ANY, rate=past('71500'), service=words('71500', k='память'))

# w5: Азербайджан, договор на много страниц, вес одного биг-бэга, даты декадами
s, me = Set('w5'), inn('990002727')
s.text('Заявка.txt', f"""
Кому: ООО «Наша Логистика Тест»
23.08.2027
Просим принять к перевозке полипропилен (ТН ВЭД 3902100000) в биг-бэгах.
Отправитель: ООО «Тобольский Полимер Тест», ИНН {me}, Тюменская обл., г. Тобольск, промзона Тестовая, строение 5
Получатель: «Bakı Plastik Test» MMC, VÖEN 9900012345, г. Баку, ул. Промышленная-Тестовая, 44
Станция отправления Денисовка, станция назначения Баладжары
5 контейнеров 20 футов, в каждом 18 биг-бэгов. Нетто одного биг-бэга 1 000 кг, брутто 1 004 кг.
Отгрузка в первой декаде сентября, груз нужен до конца сентября.""")
s.word('Договор ТЭО-27-045', *modern('ТМ', pages=7), pdf=True)
s.word('Приложение 5', ['Приложение № 5 от 20.08.2027 к договору транспортной экспедиции № ТЭО-27/045 от 14.04.2027', 'По маршруту Денисовка – Самур (эксп.) – Баладжары ставка Экспедитора 126 700 рублей за один контейнер 20 футов, НДС 0%.', 'Включено: провозная плата, предоставление контейнера, оформление перевозочных документов.'])
s.answer('ТМ', contract=when('ТМ'), sender_name=words('тобольскийполимертест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('тобольск', 'промзона'), receiver_name=words('plastiktest'), receiver_country=think('Азербайджан'),
         receiver_address=words('баку', 'промышленная'), route=words('денисовка', 'самур', 'баладжары'), destination=words('баку|баладжары', k='додумать'), ready_from=think('01.09.2027'), ready_to=think('10.09.2027'), delivery_from=ANY, delivery_to=think('30.09.2027'),
         cargo=words('полипропилен'), gng=think('39021000'), tnved=d('3902100000'), origin=think('Россия'), places=think('90'), net_kg=think('90000'), gross_kg=think('90360'), containers=d('5'), tare_kg=NO, rate=d('126700'), service=words('126700|включено', 'оформление'))

# w6: Таджикистан, два договора с экспедиторами, позднее письмо меняет дату и вес
s, me = Set('w6'), inn('990002828')
s.word('Заявка 515', ['Заявка № 515 от 24.08.2027'], table=[('Грузоотправитель', party('АО «Башкирская Сода Тест»', me)), ('Адрес отправителя', 'Республика Башкортостан, г. Стерлитамак, ул. Содовая-Тестовая, 3'), ('Грузополучатель', 'ООО «Душанбе Стекло Тест»'),
    ('Адрес получателя', 'г. Душанбе, ул. Заводская-Тестовая, 10'), ('Груз', 'Сода кальцинированная марки А'), ('Код ТН ВЭД ЕАЭС', '2836200000'), ('Контейнеры', '6 х 20 футов'), ('В одном контейнере', '20 биг-бэгов, нетто 20 т, брутто 20,05 т'),
    ('Готовность груза', '06.09.2027 – 08.09.2027'), ('Доставить', 'до 15.10.2027'), ('Ставка для клиента', '178 000 рублей')], pdf=True)
s.text('Письмо 30 августа.txt', """
От: АО «Башкирская Сода Тест»
Дата: 30.08.2027
По заявке 515 уточнение: грузить будем позже, 13–15 сентября. В каждый контейнер теперь войдёт 21 биг-бэг, нетто 21 т, брутто 21,05 т. Остальное по заявке.""")
s.word('Договор ВК-77', contract('ВК'))
s.word('Приложение 12 к ВК-77', ['Приложение № 12 от 20.08.2027 к договору № ВК-77 от 10.11.2026', 'Ставка Экспедитора по маршруту Косяковка – Озинки – Душанбе-2: 143 000 рублей за контейнер 20 футов, включая тариф, контейнер и раскредитование в Душанбе.'])
s.word('Договор СЭ-12', contract('СЭ', ['3.1. Ставка Экспедитора по маршруту Косяковка – Достык – Урумчи составляет 120 500 рублей за контейнер 20 футов, включая тариф и контейнер.']), pdf=True)
s.answer('ВК', sender_name=words('башкирскаясодатест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('стерлитамак', 'содовая'), receiver_name=words('душанбестеклотест'), receiver_country=think('Таджикистан'), receiver_address=words('душанбе', 'заводская'),
         route=words('косяковка', 'озинки', 'душанбе', net=['урумчи']), destination=words('душанбе', k='додумать'), ready_from=think('13.09.2027'), ready_to=think('15.09.2027'), delivery_from=ANY, delivery_to=d('15.10.2027'), cargo=words('содакальцинированная'),
         gng=think('28362000'), tnved=d('2836200000'), origin=think('Россия'), places=think('126'), net_kg=think('126000'), gross_kg=think('126300'), containers=d('6'), tare_kg=NO, rate=d('143000'), service=words('143000', 'раскредитование'))

# x: последняя контрольная группа, написана до разбора ошибок в w. Таблицы в рамках, в том числе на скане, переписка новыми письмами вперёд, ставки столбцами по размеру контейнера
# x1: экспорт, заявка сканом с таблицей в рамке, протокол ставок в рамке
s, me = Set('x1'), inn('990003232')
s.word('Заявка 17-09', ['ЗАЯВКА № 17/09 на организацию перевозки', '«3» сентября 2027 г.'], table=[
    ('Заказчик', f'ООО «Братские Плиты Тест», ИНН {me}'), ('Наименование груза', 'Плиты OSB-3, толщина 18 мм'), ('Код ТН ВЭД', '4410121000'), ('Грузоотправитель, адрес', 'ООО «Братские Плиты Тест», Иркутская обл., г. Братск, ул. Плитная-Тестовая, 5'),
    ('Грузополучатель, адрес', 'Tianjin Demo Building Materials Co., Ltd, 30 Sample Harbour Road, Tianjin'), ('Станция отправления', 'Анзёби'), ('Станция назначения', 'Тяньцзинь'), ('Количество и тип КТК', '10 х 40HC'), ('Упаковка', '24 пачки в каждом контейнере'),
    ('Вес груза на контейнер', 'нетто 25 900 кг, брутто 26 300 кг'), ('Подача под погрузку', '15.09.2027 – 17.09.2027'), ('Срок доставки', '28 суток с даты отправления')], scan=True, grid=True, after=['Начальник отдела сбыта ____________ Плитнев А.А.'])
s.word('Договор ВК-77', *modern('ВК', pages=2), pdf=True)
s.word('Протокол ставок 4', ['Протокол согласования ставок № 4 от 30.08.2027 к договору транспортной экспедиции № ВК-77 от 10.11.2026'], table=[
    ('№', 'Направление', 'Тип КТК', 'Ставка Экспедитора, руб. за КТК', 'В ставку включено'), ('1', 'Анзёби – Гродеково (эксп.) – Суйфэньхэ', '40HC', '139 400', 'контейнер, платформа, провозная плата'),
    ('2', 'Анзёби – Забайкальск (эксп.) – Тяньцзинь', '20DC', '121 300', 'контейнер, платформа, провозная плата'), ('3', 'Анзёби – Забайкальск (эксп.) – Тяньцзинь', '40HC', '187 900', 'контейнер, платформа, провозная плата, охрана')], pdf=True, grid=True)
s.answer('ВК', contract=when('ВК'), sender_name=words('братскиеплитытест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('братск', 'плитная'), receiver_name=words('tianjindemobuilding'), receiver_country=think('Китай'), receiver_address=words('sampleharbour', 'tianjin'),
         route=words('анзеби', 'забайкальск', 'тяньцзинь', net=['гродеково']), destination=words('tianjin|тяньцзинь', k='додумать'), ready_from=d('15.09.2027'), ready_to=d('17.09.2027'), delivery_from=think(ot='12.10.2027', do='14.10.2027'), delivery_to=think(ot='14.10.2027', do='16.10.2027'),
         cargo=words('плиты', 'osb|осб'), gng=think('44101210'), tnved=d('4410121000'), origin=think('Россия'), places=think('240'), net_kg=think('259000'), gross_kg=think('263000'), containers=d('10'), tare_kg=NO, rate=d('187900'), service=words('охрана', 'провознаяплата'))

# x2: импорт из Турции через порт, инструкция по-английски, ставку прислал экспедитор письмом
s, me = Set('x2'), inn('990003333')
s.word('Shipping instructions', ['SHIPPING INSTRUCTIONS', 'Ref: MRS-0927/14, 06 September 2027', 'SHIPPER: Mersin Demo Armatur Sanayi A.S., Ornek Mah. Test Cad. No:12, 33100 Mersin, Turkiye',
                                 f'CONSIGNEE: LLC "Santehnika Test", INN {me}, 5 Vodoprovodnaya-Testovaya St., 344000 Rostov-on-Don, Russia', 'COMMODITY: sanitary taps and fittings, HS Code 8481801900', "1 x 40' HC, 1,150 cartons, NW 14,375.00 kgs, GW 15,640.00 kgs",
                                 'ETD Mersin: 14 Sep 2027', 'ETA Novorossiysk: 21 Sep 2027', "Final destination: Rostov-on-Don, consignee's warehouse"])
s.text('Письма.txt', """
От: АО «Евразийский Рейл Тест», отдел мультимодальных перевозок
Кому: ООО «Наша Логистика Тест»
Дата: 08.09.2027
Тема: Мерсин – Ростов, 1х40HC
Добрый день! Подтверждаем ставку в рамках договора № ЕРТ-118/27 от 03.03.2027.
Маршрут: Мерсин – Новороссийск – Ростов-Товарный
Стоимость: 287 500 руб. за контейнер, НДС 0%
В стоимость входит морской фрахт, перевалка в порту Новороссийск, железнодорожный тариф до станции Ростов-Товарный. Таможенное оформление оплачивается отдельно.

От: LLC "Santehnika Test"
Дата: 07.09.2027
Коллеги, инструкция поставщика во вложении. Нашу цену 341 000 рублей за контейнер под ключ подтверждаем.""")
s.word('Договор ЕРТ-118', *modern('ЕР', pages=1), pdf=True)
s.answer('ЕР', contract=when('ЕР'), registry_number=NO, sender_name=words('mersindemoarmatur'), sender_inn=NO, sender_country=d('Турция'), sender_address=words('testcad', 'mersin'), receiver_name=words('santehnikatest'), receiver_country=d('Россия'), receiver_address=words('vodoprovodnaya', 'rostov'),
         route=words('мерсин', 'новороссийск', 'ростов'), destination=words('rostov|ростов'), ready_from=think('14.09.2027'), ready_to=think('14.09.2027'), delivery_from=ANY, delivery_to=ANY, cargo=words('taps|fittings|смесител|арматур'), gng=think('84818019'), tnved=d('8481801900'),
         origin=think('Турция'), places=d('1150'), net_kg=d('14375'), gross_kg=d('15640'), containers=d('1'), tare_kg=NO, rate=d('287500'), service=words('морскойфрахт', 'перевалка'))

# x3: постоянная перевозка, контейнеров меньше, ставка с октября новая
s = Set('x3')
s.text('Письмо.txt', """
От: ТОО «Костанай Мука Тест»
Дата: 27.09.2027
Добрый день! Нужна ещё одна партия муки в Екатеринбург, тому же получателю, всё как в прошлый раз. На этот раз четыре контейнера. Отгрузим 5–6 октября.""")
s.word('ДС 3 к СЭ-12', ['Дополнительное соглашение № 3 от 24.09.2027 к договору № СЭ-12 от 02.09.2026', 'С 01.10.2027 ставка Экспедитора по маршруту Костанай – Екатеринбург-Товарный составляет 73 200 рублей за контейнер 20 футов.', 'Ставка включает тариф, предоставление контейнера и охрану груза.'])
memory = [order('СЭ', '17', '10.08.2027', **FLOUR, ready_from='15.08.2027', ready_to='15.08.2027', delivery_from='25.08.2027', delivery_to='25.08.2027', containers='6', places='2880', net_kg='144000', gross_kg='144720', tare_kg='2250'),
          order('МТ', '41', '20.07.2027', **PULP, ready_from='26.07.2027', ready_to='28.07.2027', delivery_from='16.08.2027', delivery_to='21.08.2027', containers='4', places='416', net_kg='104000', gross_kg='106080', tare_kg='3800')]
s.answer('СЭ', memory, number=past('18'), contract=words('сэ12', '02092026'), forwarder_name=words('степнойэкспресстест'), sender_name=words('костанаймукатест'), sender_inn=ANY, sender_country=past('Казахстан'), sender_address=words('костанай', k='память'), receiver_name=words('хлебныйдомтест', k='память'),
         receiver_country=past('Россия'), receiver_address=words('екатеринбург', k='память'), route=words('костанай', 'екатеринбург'), destination=words('екатеринбург', k='память'), ready_from=think('05.10.2027'), ready_to=think('06.10.2027'), delivery_from=ANY, delivery_to=ANY,
         cargo=words('мука', k='память'), gng=past('11010000'), tnved=past('1101001500'), origin=past('Казахстан'), places=past('1920'), net_kg=past('96000'), gross_kg=past('96480'), containers=think('4'), tare_kg=ANY, rate=d('73200'), service=words('73200|включает', 'охран'))

# x4: пряжа из Узбекистана, наша компания это ТОО, инвойс с таблицей в рамке и выгрузка по контейнерам
s, me = Set('x4'), inn('990003434')
s.word('Invoice UZ-31', ['INVOICE No. UZ-31 dated September 13, 2027', 'Seller: Namangan Demo Textile LLC, 18 Sample Street, Namangan, Uzbekistan', f'Buyer: ООО «Иваново Трикотаж Тест», ИНН {me}, 153000, г. Иваново, ул. Фабричная-Тестовая, д. 27'], table=[
    ('Description of goods', 'HS code', 'Bales', 'Net weight, kg', 'Gross weight, kg'), ('Cotton yarn, carded, Ne 30/1', '5205240000', '900', '45 000,0', '45 900,0'), ('Cotton yarn, carded, Ne 24/1', '5205240000', '540', '27 000,0', '27 540,0'), ('TOTAL', '', '1 440', '72 000,0', '73 440,0')],
    pdf=True, grid=True, after=['Country of origin: Uzbekistan', 'Terms of delivery: FCA Namangan'])
s.word('Заявка НТ-9', ['Заявка № НТ-9 от 14.09.2027', 'Просим ТОО «Наш Холдинг Тест» организовать перевозку хлопчатобумажной пряжи со станции Наманган до станции Иваново, 4 контейнера 40 футов.', 'Готовность к погрузке: с 20 по 24 сентября. Доставить не позднее 20 октября.', 'ООО «Иваново Трикотаж Тест», отдел снабжения'])
s.excel('1С контейнеры', [['Контейнер', 'Кип', 'Нетто, кг', 'Брутто, кг', 'Тара, кг'], *[[b, 360, 18000, 18360, 3870] for b in boxes(640001, 4)], ['Итого', 1440, 72000, 73440, 15480]])
s.word('Договор СЭ-12', *modern('СЭ', pages=3, us=HOLDING), pdf=True)
s.word('Приложение 11', ['Приложение № 11 от 10.09.2027 к договору № СЭ-12 от 02.09.2026', 'Маршрут: Наманган – Сарыагаш – Озинки – Иваново.', 'Ставка Экспедитора 204 600 рублей за контейнер 40 футов, НДС 0%. Ставка включает провозную плату по всем дорогам, контейнер и раскредитование.'])
s.answer('СЭ', company='ТОО «Наш Холдинг Тест»', contract=when('СЭ'), client=words('нашхолдингтест', '990140000015'), sender_name=words('namangandemotextile'), sender_inn=NO, sender_country=d('Узбекистан'), sender_address=words('samplestreet', 'namangan'), receiver_name=words('ивановотрикотажтест'),
         receiver_country=think('Россия'), receiver_address=words('иваново', 'фабричная'), route=words('наманган', 'озинки', 'иваново'), destination=words('иваново', k='додумать'), ready_from=think('20.09.2027'), ready_to=think('24.09.2027'), delivery_from=ANY, delivery_to=think('20.10.2027'),
         cargo=words('yarn|пряж'), gng=think('52052400'), tnved=d('5205240000'), origin=d('Узбекистан'), places=d('1440'), net_kg=d('72000'), gross_kg=d('73440'), containers=d('4'), tare_kg=d('3870'), rate=d('204600'), service=words('204600|включает', 'раскредитование'))

# x5: переписка, новые письма сверху: меняются число контейнеров и день погрузки. Ставку договора изменило соглашение
s, me = Set('x5'), inn('990003535')
s.text('Переписка.txt', f"""
От: ООО «Абаканская Крупа Тест», Гречкина О.
Дата: 16.09.2027 16:40
Тема: RE: RE: перевозка в Монголию
Добрый день! Покупатель увеличил заказ: нужно 7 контейнеров, а не 5. Загрузка каждого без изменений. И машины с завода придут позже, погрузим 27 сентября вместо 22-го. Остальное в силе.

От: ООО «Наша Логистика Тест»
Дата: 14.09.2027 10:12
Тема: RE: перевозка в Монголию
Заявку приняли, спасибо.

От: ООО «Абаканская Крупа Тест», Гречкина О.
Дата: 13.09.2027 09:05
Тема: перевозка в Монголию
Просим отправить гречневую крупу в мешках (ТН ВЭД 1104299000), 5 контейнеров по 20 футов. В каждом контейнере 880 мешков, нетто 22 т, брутто 22,1 т. Готовы грузить 22 сентября.
Отправитель: ООО «Абаканская Крупа Тест», ИНН {me}, Республика Хакасия, г. Абакан, ул. Элеваторная-Тестовая, 19
Получатель: Улаанбаатар Дэмо Трейд ХХК, Сонгинохайрхан, ул. Туршилт 4, г. Улан-Батор, Монголия
Станция отправления Абакан, станция назначения Улан-Батор.""")
s.word('Договор МТ-204', contract('МТ', ['3.1. Ставка Экспедитора по маршруту Абакан – Наушки – Улан-Батор составляет 99 000 рублей за контейнер 20 футов. Ставка включает контейнер и тариф.'], long=True), pdf=True)
s.word('ДС 6 к МТ-204', ['Дополнительное соглашение № 6 от 01.09.2027 к договору № МТ-204 от 18.05.2026', 'Стороны договорились изложить пункт 3.1 договора в следующей редакции:',
                         '«3.1. Ставка Экспедитора по маршруту Абакан – Наушки – Улан-Батор составляет 112 400 (сто двенадцать тысяч четыреста) рублей за контейнер 20 футов, НДС 0%. Ставка включает контейнер, тариф и перевозку по территории Монголии».', 'Соглашение вступает в силу с даты подписания.'], pdf=True)
s.answer('МТ', sender_name=words('абаканскаякрупатест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('абакан', 'элеваторная'), receiver_name=words('дэмотрейд'), receiver_country=d('Монголия'), receiver_address=words('туршилт', 'уланбатор'),
         route=words('абакан', 'наушки', 'уланбатор'), destination=words('уланбатор', k='додумать'), ready_from=think('27.09.2027'), ready_to=think('27.09.2027'), delivery_from=NO, delivery_to=NO, cargo=words('гречнев', 'круп'), gng=think('11042990'), tnved=d('1104299000'), origin=think('Россия'),
         places=think('6160'), net_kg=think('154000'), gross_kg=think('154700'), containers=d('7'), tare_kg=NO, rate=d('112400'), service=words('112400|включает', 'монголии'))

# x6: ферросплав из Казахстана в Корею через порт, заявка таблицей в рамке из трёх столбцов, ставки столбцами по размеру контейнера
s = Set('x6')
s.word('Заявка на перевозку', ['ТОО «Павлодар Сплав Тест»', 'Заявка на перевозку № 203 от 04.10.2027'], table=[
    ('№ п/п', 'Наименование', 'Сведения'), ('1', 'Наименование и код груза', 'Ферросилиций ФС75, ТН ВЭД 7202210000'), ('2', 'Отправитель, БИН, адрес', 'ТОО «Павлодар Сплав Тест», БИН 990340000019, г. Павлодар, Северная промзона, ул. Литейная-Тестовая, 2'),
    ('3', 'Получатель, адрес', 'Busan Demo Steel Co., Ltd., 88 Sample-ro, Saha-gu, Busan, Republic of Korea'), ('4', 'Станция отправления', 'Павлодар'), ('5', 'Порт назначения', 'Пусан'), ('6', 'Контейнеры', '8 единиц, 20 футов'),
    ('7', 'Загрузка контейнера', '18 биг-бэгов, 27 т нетто, 27,1 т брутто'), ('8', 'Срок предъявления груза', 'третья декада октября 2027 г.'), ('9', 'Срок прибытия в порт назначения', 'до 10.12.2027'), ('10', 'Стоимость для заказчика', '301 000 руб. за контейнер')], pdf=True, grid=True)
s.word('Договор ТЭО-27-045', *modern('ТМ', pages=2))
s.word('Приложение 8', ['Приложение № 8 от 01.10.2027 к договору транспортной экспедиции № ТЭО-27/045 от 14.04.2027', 'Ставки Экспедитора, рублей за контейнер:'], table=[('Маршрут', '20DC', '40HC'), ('Павлодар – Достык – Алашанькоу', '118 300', '164 900'), ('Павлодар – Владивосток – Пусан', '268 000', '341 500')],
       grid=True, after=['Ставка включает предоставление контейнера, железнодорожный тариф, терминальные услуги в порту и морской фрахт.'])
s.answer('ТМ', contract=when('ТМ'), sender_name=words('павлодарсплавтест'), sender_inn=ANY, sender_country=think('Казахстан'), sender_address=words('павлодар', 'литейная'), receiver_name=words('busandemosteel'), receiver_country=d(['Республика Корея', 'Южная Корея', 'Корея', 'Корея, Республика']), receiver_address=words('samplero', 'busan'),
         route=words('павлодар', 'владивосток', 'пусан', net=['алашанькоу']), destination=words('пусан|busan'), ready_from=think('21.10.2027'), ready_to=think('31.10.2027'), delivery_from=ANY, delivery_to=d('10.12.2027'), cargo=words('ферросилиций'), gng=think('72022100'), tnved=d('7202210000'), origin=think('Казахстан'),
         places=think('144'), net_kg=think('216000'), gross_kg=think('216800'), containers=d('8'), tare_kg=NO, rate=d('268000'), service=words('268000|включает', 'морскойфрахт'))

# y: контрольная группа, написана по графам чужих бланков из открытых источников до разбора ошибок в x: поручение с судном и коносаментом, запрос на поезд по контейнерам, графы заглавными буквами, договор-заявка, переписка с опечатками
F.update({k: {'name': n, 'inn': inn(i), 'kpp': kpp, 'address': a, 'contract': c, 'date': d, 'reg': r} for k, n, i, kpp, a, c, d, r in (
    ('ПЛ', 'ООО «ПортЛайн Тест»', '990003232', '990003321', '690000, г. Владивосток, ул. Морская-Тестовая, д. 14, каб. 6', '117-ТЭО/2027', '25.01.2027', 'GL-0005-00005-05/00000005'),
    ('ЗС', 'АО «Западно-Сибирский Контейнер Тест»', '990003333', '990003331', '644000, г. Омск, ул. Контейнерная-Тестовая, д. 40', '05/2027-К', '12.02.2027', 'GL-0006-00006-06/00000006'))})
FULL = {'ООО': 'Общество с ограниченной ответственностью', 'АО': 'Акционерное общество'}


def classic(f, extra=(), us=OURS):
    """Договор с полными названиями и реквизитами таблицей по строкам: (строки, таблица)"""
    x, full = F[f], lambda n: re.sub(r'^\w+', lambda m: FULL.get(m[0], 'Товарищество с ограниченной ответственностью'), n)
    lines = [f'ДОГОВОР № {x["contract"]}', 'на транспортно-экспедиционное обслуживание', f'г. Москва\t«{x["date"][:2]}» {called(x["date"]).split(" ", 1)[1]} г.',
             f'{full(us[0])}, именуемое в дальнейшем «Клиент», в лице Генерального директора Примерова Петра Петровича, действующего на основании Устава, с одной стороны, и {full(x["name"])}, именуемое в дальнейшем «Экспедитор», в лице Директора Тестова Тимофея Тимофеевича, действующего на основании Устава, с другой стороны, вместе именуемые «Стороны», заключили настоящий Договор о нижеследующем:',
             '1. ПРЕДМЕТ ДОГОВОРА', '1.1. Экспедитор обязуется за вознаграждение и за счёт Клиента оказать услуги, связанные с перевозкой грузов Клиента в контейнерах, а Клиент обязуется принять и оплатить эти услуги.',
             '1.2. Объём услуг по каждой перевозке определяется Поручением экспедитору, которое Клиент направляет не позднее чем за 5 (пять) рабочих дней до планируемой даты погрузки.', *([f'1.3. Запись Экспедитора в реестре уведомлений: {x["reg"]}.'] if x['reg'] else []),
             '2. СТОИМОСТЬ УСЛУГ И ПОРЯДОК РАСЧЁТОВ', '2.1. Стоимость услуг согласовывается Сторонами в приложениях к Договору. Вознаграждение Экспедитора отдельно не выделяется.', *extra,
             '2.9. Клиент оплачивает счёт в течение 5 (пяти) банковских дней с даты его получения. За просрочку начисляется пеня 0,1% от суммы долга за каждый день.', '3. ОТВЕТСТВЕННОСТЬ СТОРОН', *[f'3.{i}. {LAW[i]}' for i in range(1, 7)], '4. РЕКВИЗИТЫ СТОРОН']
    return lines, [('', 'Клиент', 'Экспедитор'), ('Наименование', us[0], x['name']), ('ИНН / КПП', us[1].replace('ИНН ', '').replace(', КПП ', ' / '), f'{x["inn"]} / {x["kpp"]}'), ('Адрес', us[2], x['address']), ('Расчётный счёт', '40702810000000000017', '40702810000000000041')]


# y1: импорт морем через Владивосток, поручение с судном и коносаментом, дата прихода судна это не готовность груза, ставка для клиента не наша
s, me = Set('y1'), inn('990004040')
nos = boxes(910000, 3)
s.word('Поручение 27-0915', ['ПОРУЧЕНИЕ ЭКСПЕДИТОРУ № 27/0915', 'к договору оказания услуг транспортной экспедиции с ООО «Наша Логистика Тест»'], table=[
    ('Наименование т/х / Рейс / Планируемая дата прибытия', 'TEST STAR / 2718E / 06.09.2027'), ('Вид сообщения', 'импорт, море + ж/д'), ('Коносамент / Контейнеры', 'TSTSHA270915 / ' + ', '.join(nos)), ('Страна отправления', 'КНР'), ('Пункт отправления', 'Нинбо'),
    ('Грузоотправитель', 'Ningbo Demo Kitchenware Co., Ltd, 66 Sample Harbour Rd, Beilun, Ningbo'), ('Страна назначения', 'РФ'), ('Пункт назначения', 'ст. Электроугли, далее автодоставка: Московская обл., г. Ногинск, ул. Складская-Тестовая, 4'),
    ('Грузополучатель', f'ООО «Кухонный Мир Тест», ИНН {me}, Московская обл., г. Ногинск, ул. Складская-Тестовая, 4'), ('Наименование груза, код по ТН ВЭД, вид упаковки', 'Посуда из нержавеющей стали, 7323930000, картонные коробки'),
    ('Количество груза', '1 860 коробок, вес брутто 37 200 кг, нетто 33 480 кг'), ('Вид перевозки', 'контейнерная'), ('Количество требуемых транспортных средств', '3 контейнера 40HC'), ('Согласованная ставка для клиента', '412 000 рублей за контейнер'), ('Срок действия согласованной ставки', '30.09.2027')], pdf=True, grid=True)
lines, table = classic('ПЛ')
s.word('Договор 117-ТЭО', lines, table, pdf=True, grid=True)
s.word('Приложение 4', ['Приложение № 4 от 16.08.2027 к Договору № 117-ТЭО/2027 от 25.01.2027', 'Стоимость услуг Экспедитора по направлению порт Владивосток – станция Электроугли:', 'контейнер 40HC весом брутто до 24 тонн – 318 500 рублей, НДС 0%;', 'контейнер 20DC весом брутто до 24 тонн – 251 000 рублей, НДС 0%.',
    'В стоимость услуг включено: терминальная обработка в порту, предоставление платформы, железнодорожный тариф, вознаграждение Экспедитора.'])
s.answer('ПЛ', contract=when('ПЛ'), sender_name=words('ningbodemokitchenware'), sender_inn=NO, sender_country=d('Китай'), sender_address=words('sampleharbour', 'ningbo'), receiver_name=words('кухонныймиртест'), receiver_country=d('Россия'), receiver_address=words('ногинск', 'складская'),
         route=words('владивосток', 'электроугли'), destination=words('электроугли|ногинск'), ready_from=ANY, ready_to=ANY, delivery_from=ANY, delivery_to=ANY, cargo=words('посуда'), gng=think('73239300'), tnved=d('7323930000'), origin=think('Китай'), places=d('1860'), net_kg=d('33480'), gross_kg=d('37200'),
         containers=d('3'), tare_kg=NO, rate=d('318500'), service=words('318500|включено', 'терминальная|платформ'))

# y2: запрос на поезд по-английски, вес у каждого контейнера свой, ставку экспедитор прислал письмом
s, me = Set('y2'), inn('990004141')
rows = [('Container 1', '40', 'HC', '26 150'), ('Container 2', '40', 'HC', '26 150'), ('Container 3', '40', 'HC', '26 080'), ('Container 4', '40', 'HC', '26 210')]
s.word('Booking request', ['EASTBOUND BOOKING REQUEST', 'Booking date: 2027-08-30', 'Customer reference: UMR-2708', 'To: Our Logistics Test LLC / ООО «Наша Логистика Тест»', 'DEPARTURE STATION: Yekaterinburg-Tovarny', 'FINAL DESTINATION: Chengdu (Chengxiang), China', 'CONTAINER AMOUNT: 4', 'FREIGHT TERM: DOOR - CY',
    f'SHIPPER / PICK UP ADDRESS: Ural Demo Magnesite JSC (АО «Уральский Демо Магнезит»), INN {me}, 7 Zavodskaya-Testovaya str., Satka, Chelyabinsk region, Russia', 'CONSIGNEE / DELIVERY ADDRESS: Chengdu Sample Refractories Co., Ltd, 15 Demo Furnace Road, Qingbaijiang District, Chengdu', 'Cargo ready at shipper: 13 September 2027',
    'Cargo: refractory magnesite bricks on pallets, HS code 6902100000, 22 pallets in each container'], table=[('', 'Size (ft)', 'Type', 'Gross weight (kgs)'), *rows], grid=True, after=['Empty pick up: SOC / COC - COC', 'Special remarks: please confirm the train departing on 20 September 2027.'])
s.text('Ответ экспедитора.txt', """
От: Отдел продаж <sales@example.test>
Дата: 01.09.2027 11:42
Тема: RE: Booking UMR-2708
Добрый день!
На сентябрь можем предложить Екатеринбург-Товарный – Забайкальск – Чэнсян (Чэнду) 298 000 руб. за 40HC, это с нашим контейнером, ж/д тарифом и платформой до станции назначения. Терминальные расходы в Китае не входят.
С уважением, АО «Евразийский Рейл Тест»
""")
s.word('Договор ЕРТ-118', *bilingual('ЕР', OURS, 'Our Logistics Test LLC'))
s.answer('ЕР', contract=when('ЕР'), registry_number=NO, sender_name=words('uraldemomagnesite|уральскийдемомагнезит'), sender_inn=d(me), sender_country=d('Россия'), sender_address=words('satka|сатка', 'zavodskaya|заводская'), receiver_name=words('chengdusamplerefractories'), receiver_country=think('Китай'),
         receiver_address=words('demofurnace'), route=words('екатеринбург|yekaterinburg', 'чэнду|чэнсян|chengdu|chengxiang'), destination=words('chengdu|чэнду|чэнсян'), ready_from=d('13.09.2027'), ready_to=think('13.09.2027'), delivery_from=ANY, delivery_to=ANY, cargo=words('magnesite|bricks|кирпич|магнезит|огнеупор'),
         gng=think('69021000'), tnved=d('6902100000'), origin=think('Россия'), places=think('88'), net_kg=NO, gross_kg=think('104590'), containers=d('4'), tare_kg=NO, rate=d('298000'), service=words('298000', 'тариф'))

# y3: Узбекистан, графы заглавными буквами, груз в мотках, вес в одной графе через запятую
s, me = Set('y3'), inn('990004242')
s.word('Заявка Метиз', ['ПОРУЧЕНИЕ ЭКСПЕДИТОРУ', 'от 08.09.2027 г.'], table=[('ГРУЗООТПРАВИТЕЛЬ', f'АО «Вологодский Метиз Тест», ИНН {me}, 162600, Вологодская обл., г. Череповец, ул. Метизная-Тестовая, 2'), ('ЗАКАЗЧИК', 'ООО «Наша Логистика Тест»'), ('ГРУЗОПОЛУЧАТЕЛЬ', 'ООО «Ташкент Профиль Тест», г. Ташкент, Сергелийский р-н, ул. Индустриальная-Тестовая, 17'),
    ('ЭКСПЕДИТОР', ''), ('МАРШРУТ', 'Череповец – Чукурсай'), ('УВЕДОМИТЬ СТОРОНУ О ПРИБЫТИИ ГРУЗА', 'грузополучатель, тел. +998 00 000-00-00'), ('СТРАНА ПРОИСХОЖДЕНИЯ ГРУЗА', 'Россия'), ('ГРУЗЫ, ГОТОВЫЕ К ОТПРАВКЕ', 'Проволока стальная низкоуглеродистая в мотках, ТН ВЭД 7217109000'), ('ГОТОВНОСТЬ', 'с 20.09.2027'),
    ('ВИД ТРАНСПОРТА', 'ж/д, контейнеры 20 футов – 7 шт.'), ('ПУНКТ НАЗНАЧЕНИЯ', 'склад получателя: г. Ташкент, ул. Индустриальная-Тестовая, 17'), ('КОЛИЧЕСТВО МЕСТ, ВИД УПАКОВКИ', '189 мотков, без упаковки'), ('ВЕС БРУТТО, НЕТТО, ОБЪЁМ, СТОИМОСТЬ', '182 700 кг, 181 440 кг, 21 м3, 14 515 200 руб.'), ('ДОКУМЕНТЫ', 'счёт-фактура, упаковочный лист, сертификат СТ-1'), ('ОСОБЫЕ ОТМЕТКИ', 'крепление по схеме отправителя')])
lines, table = classic('ЗС', ['2.2. Для маршрута Череповец – Озинки – Чукурсай с 01.09.2027 действует ставка 187 000 (сто восемьдесят семь тысяч) рублей за один контейнер 20 футов. Ставка включает железнодорожный тариф, контейнер Экспедитора и информирование о движении контейнера.', '2.3. Для маршрута Череповец – Озинки – Аблык с 01.09.2027 действует ставка 194 500 (сто девяносто четыре тысячи пятьсот) рублей за один контейнер 20 футов.'])
s.word('Договор 05-2027-К', lines, table, grid=True)
s.answer('ЗС', contract=when('ЗС'), sender_name=words('вологодскийметизтест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('череповец', 'метизная'), receiver_name=words('ташкентпрофильтест'), receiver_country=think('Узбекистан'), receiver_address=words('ташкент', 'индустриальная'), route=words('череповец', 'чукурсай', net=['аблык']),
         destination=words('индустриальная|чукурсай|ташкент'), ready_from=d('20.09.2027'), ready_to=ANY, delivery_from=ANY, delivery_to=ANY, cargo=words('проволока'), gng=think(['72171000', '72171090']), tnved=d('7217109000'), origin=d('Россия'), places=d('189'), net_kg=d('181440'), gross_kg=d('182700'), containers=d('7'), tare_kg=NO, rate=d('187000'),
         service=words('187000', 'тариф'))

# y4: внутри России, договор-заявка с датой и временем погрузки и разгрузки, вес без уточнения, одна сумма за всю перевозку
s = Set('y4')
s.word('Договор-заявка 88', ['ДОГОВОР-ЗАЯВКА № 88 от 02.09.2027', 'на организацию перевозки груза. ООО «Приморские Запчасти Тест» поручает, а ООО «Наша Логистика Тест» принимает на себя организацию перевозки груза.'], table=[('Маршрут', 'Владивосток – Екатеринбург'), ('Дата и время погрузки', '15.09.2027 с 09:00'), ('Наименование отправителя', 'ООО «Приморские Запчасти Тест»'),
    ('Адрес погрузки', 'г. Владивосток, ул. Снеговая-Тестовая, 71'), ('Контактное лицо, телефон', 'Олег, +7 000 000-00-00'), ('Дата и время разгрузки', '05.10.2027 с 10:00 до 17:00'), ('Наименование получателя', 'ООО «Уральский Автосклад Тест»'), ('Адрес выгрузки', 'г. Екатеринбург, ул. Шоферов-Тестовая, 11'), ('Наименование груза', 'Запчасти для легковых автомобилей, новые'),
    ('Вес и объём груза', '21,4 т, 62 м3'), ('Количество мест', '412'), ('Требования к транспорту', '1 контейнер 40HC, без повреждений'), ('Ставка за перевозку', '265 000 руб.'), ('Форма оплаты', 'безналичный расчёт, 7 б.д. по оригиналам документов'), ('Штраф за срыв погрузки', '20 000 руб.')], grid=True)
s.word('Договор ВК-77', contract('ВК'), pdf=True)
s.text('Ставка ВК.txt', """
От: ООО «ВостокКонтейнер Демо»
Дата: 03.09.2027
По договору ВК-77 подтверждаем: Владивосток (Первая Речка) - Екатеринбург-Товарный, 40HC, 208 000 рублей за контейнер, в том числе НДС 0%. В цене наш контейнер, автовывоз с вашего склада, погрузка на платформу и ж/д тариф. Автодоставка в Екатеринбурге отдельно, 24 000 рублей.""")
s.answer('ВК', sender_name=words('приморскиезапчаститест'), sender_inn=NO, sender_country=think('Россия'), sender_address=words('владивосток', 'снеговая'), receiver_name=words('уральскийавтосклад'), receiver_country=think('Россия'), receiver_address=words('екатеринбург', 'шоферов'), route=words('владивосток', 'екатеринбург'),
         destination=words('екатеринбург'), ready_from=d('15.09.2027'), ready_to=think('15.09.2027'), delivery_from=ANY, delivery_to=d('05.10.2027'), cargo=words('запчасти'), gng=NO, tnved=NO, origin=ANY, places=d('412'), net_kg=ANY, gross_kg=d('21400', k='додумать'), containers=d('1'), tare_kg=NO, rate=d('208000'),
         service=words('208000', 'автовывоз|тариф'))

# y5: наша компания из Казахстана сама заполнила поручение по бланку перевозчика, ставка стоит прямо в нём
s = Set('y5')
s.word('Поручение 31', ['Поручение № 31 от «28» сентября 2027 года', f'к договору № {F["ТМ"]["contract"]} от {F["ТМ"]["date"]}'], table=[('1. Станция, код станции, дорога отправления груза', 'Костанай, 684007, КТЖ'), ('2. Отправитель (наименование предприятия), железнодорожный код отправителя, ОКПО', 'ТОО «Костанай Лён Тест», БИН 990340000021, код 0000'),
    ('3. Адрес отправителя', 'г. Костанай, ул. Элеваторная-Тестовая, 6'), ('4. Станция, код станции, дорога назначения', 'Циндао, КЖД'), ('5. Получатель (наименование предприятия), железнодорожный код получателя, ОКПО', 'Qingdao Demo Seeds Trading Co., Ltd'), ('6. Адрес получателя', '28 Sample Port Avenue, Jiaozhou, Qingdao, Shandong'),
    ('7. Контактное лицо, телефон получателя', 'Ms. Wang, +86 000 0000 0000'), ('8. Тип контейнера', '20 фут.'), ('9. Количество контейнеров', '10'), ('10. Наименование груза', 'Семена льна масличного, насыпью в лайнер-бэгах'), ('11. Код груза по ЕТСНГ (ГНГ)', '542031 (12040090)'), ('12. Вес груза в одном контейнере нетто / брутто, т', '22,0 / 22,3'),
    ('13. Дата загрузки / Время подачи вагонов на станцию', '04–06 октября 2027 г. / с 8:00'), ('14. Стоимость услуг Экспедитора (ставка в рублях за контейнер)', '156 400'), ('15. Наличие подтверждения на приём груза к перевозке (ГУ-12)', '№ 0000123 от 22.09.2027'), ('16. Срок действия заявки (поручения)', '31.10.2027')], pdf=True, grid=True)
lines, table = modern('ТМ', us=HOLDING)
s.word('Договор ТЭО-27-045', lines, table)
s.answer('ТМ', company='ТОО «Наш Холдинг Тест»', number=ANY, date=ANY, client=words('нашхолдингтест', '990140000015'), contract=when('ТМ'), sender_name=words('костанайлёнтест|костанайлентест'), sender_inn=ANY, sender_country=think('Казахстан'), sender_address=words('костанай', 'элеваторная'),
         receiver_name=words('qingdaodemoseeds'), receiver_country=think('Китай'), receiver_address=words('sampleport', 'qingdao'), route=words('костанай', 'циндао'), destination=words('qingdao|циндао', k='додумать'), ready_from=d('04.10.2027'), ready_to=d('06.10.2027'), delivery_from=ANY, delivery_to=ANY,
         cargo=words('семенальна'), gng=d('12040090'), tnved=NO, origin=think('Казахстан'), places=ANY, net_kg=think('220000'), gross_kg=think('223000'), containers=d('10'), tare_kg=NO, rate=d('156400'), service=words('156400|экспедитор', k='додумать'))

# y6: переписка в мессенджере с опечатками и разговорными словами, уточнения веса, кода и даты
s, me = Set('y6'), inn('990004545')
s.text('Чат по шторам.txt', f"""
[02.09.2027, 10:14] Игорь ДомТекстиль: добрый день! нужно привезти две сороковки штор из Шаосина к нам в Иваново
[02.09.2027, 10:16] Игорь ДомТекстиль: код вроде 6303920000, вес примерно 18 тонн
[02.09.2027, 10:31] Наш менеджер: Добрый! Скиньте данные завода и готовность груза
[02.09.2027, 11:05] Игорь ДомТекстиль: завод Shaoxing Demo Curtain Factory, Keqiao Sample Industrial Zone 9, Shaoxing. готово будет 24 сентября
[02.09.2027, 11:07] Игорь ДомТекстиль: получатель мы, ООО «ДомТекстиль Тест», ИНН {me}, г. Иваново, ул. Ткацкая-Тестовая, 31. туда и везите
[06.09.2027, 09:48] Игорь ДомТекстиль: завод прислал точно: 920 мест, брутто 17 640 кг, нетто 16 100 кг, это на оба контенера
[06.09.2027, 09:50] Игорь ДомТекстиль: и код правильный 6303921000, прошлый не берите. Наименование: шторы готовые из полиэстера
[09.09.2027, 16:20] Игорь ДомТекстиль: готовность сдвинулась на 27 сентября((""")
s.word('Договор ЕРТ-118', *bilingual('ЕР', OURS, 'Our Logistics Test LLC'), pdf=True)
s.word('Приложение 6 к ЕРТ-118', ['Приложение № 6 от 01.09.2027 к договору № ЕРТ-118/27 от 03.03.2027', 'Ставки на импортные перевозки, рублей за контейнер 40HC (НДС 0%). Ставки включают перевозку по КНР, перегруз на границе и доставку до станции назначения.'], table=[('Направление', 'Сентябрь 2027', 'Октябрь 2027'), ('Шаосин – Забайкальск – Иваново', '402 000', '415 000'), ('Шаосин – Достык – Иваново', '421 000', '433 000'), ('Шаосин – Забайкальск – Тверь', '398 000', '409 000')], grid=True)
s.answer('ЕР', contract=when('ЕР'), registry_number=NO, sender_name=words('shaoxingdemocurtain'), sender_inn=NO, sender_country=think('Китай'), sender_address=words('keqiao'), receiver_name=words('домтекстильтест'), receiver_country=think('Россия'), receiver_address=words('иваново', 'ткацкая'), route=words('шаосин|shaoxing', 'иваново'),
         destination=words('иваново'), ready_from=think('27.09.2027'), ready_to=think('27.09.2027'), delivery_from=ANY, delivery_to=ANY, cargo=words('шторы'), gng=think(['63039200', '63039210']), tnved=d('6303921000'), origin=think('Китай'), places=d('920'), net_kg=d('16100'), gross_kg=d('17640'), containers=d('2'), tare_kg=NO,
         rate=ANY, service=ANY)

# y7: импорт из Ирана, инвойс по-английски, в реестре 1С вес в тоннах через запятую и тара у каждого контейнера
s, me = Set('y7'), inn('990004646')
nos = boxes(920000, 5)
data = [('24,750', '24,980', '2 200'), ('24,750', '24,980', '2 230'), ('24,500', '24,730', '2 200'), ('24,750', '24,980', '2 180'), ('24,250', '24,480', '2 230')]
s.excel('Реестр КТК', [('Реестр контейнеров к заявке 402 от 10.09.2027',), ('№ п/п', '№ КТК', 'Тип', 'Пломба', 'Наименование груза', 'Мест', 'Нетто, тн', 'Брутто, тн', 'Тара, кг'), *[(str(i + 1), n, '20DC', f'IR00{i}41', 'Полиэтилен низкой плотности', '990' if i != 4 else '970', *x) for i, (n, x) in enumerate(zip(nos, data))]])
s.word('Invoice 1406', ['COMMERCIAL INVOICE No. 1406', 'Date: 05.09.2027', 'Seller: Arak Demo Polymer Co. PJS, Km 5 Sample Petrochemical Road, Arak, Iran', f'Buyer: LLC TverPlast Test (ООО «ТверьПласт Тест»), INN {me}, 170000, Tver, Industrialnaya-Testovaya str., 3, Russia', 'Terms: FCA Astara (Incoterms 2020)', 'Country of origin: Iran'], table=[
    ('Description', 'HS Code', 'Quantity, bags', 'Net weight, kg', 'Price, RUB/kg', 'Amount, RUB'), ('Low density polyethylene LDPE 2420', '3901101000', '4 930', '123 000', '112.00', '13 776 000.00')], pdf=True, grid=True)
s.text('Письмо заказчика.txt', """
Дата: 10.09.2027
Коллеги, по заявке 402 просим забрать полиэтилен из Астары и привезти к нам на завод в Тверь. Отгрузка с 20 по 22 сентября. Ждём не позднее 15 октября.""")
s.word('Договор 117-ТЭО', *classic('ПЛ'), pdf=True, grid=True)
s.word('Доп соглашение 2', ['Дополнительное соглашение № 2 от 08.09.2027', 'к Договору № 117-ТЭО/2027 от 25.01.2027', '1. Стороны согласовали стоимость услуг Экспедитора по маршруту Астара – Самур – Тверь: 233 700 рублей за каждый контейнер 20 футов, гружёный до 27 тонн.', '2. Стоимость включает перевалку в Астаре, железнодорожный тариф и предоставление платформ. Охрана не включена.'])
s.answer('ПЛ', contract=when('ПЛ'), sender_name=words('arakdemopolymer'), sender_inn=NO, sender_country=d('Иран'), sender_address=words('arak|арак'), receiver_name=words('tverplast|тверьпласт'), receiver_country=d('Россия'), receiver_address=words('tver|тверь', 'industrialnaya|индустриальная'), route=words('астара', 'тверь'),
         destination=words('tver|тверь'), ready_from=think('20.09.2027'), ready_to=think('22.09.2027'), delivery_from=ANY, delivery_to=think('15.10.2027'), cargo=words('полиэтилен|polyethylene'), gng=think(['39011000', '39011010']), tnved=d('3901101000'), origin=d('Иран'), places=think('4930'), net_kg=think('123000'), gross_kg=think('124150'),
         containers=think('5'), tare_kg=ANY, rate=d('233700'), service=words('233700|включает', 'перевалк|тариф'))

# y8: порожний парк в Китай, номера одной строкой, тара в тоннах, ставка в письме для порожних и гружёных
s, me = Set('y8'), inn('990004747')
nos = boxes(930000, 12)
s.word('Письмо о возврате', ['Исх. № 214 от 14.09.2027', 'ООО «Наша Логистика Тест»', 'О возврате порожнего парка', f'Просим организовать возврат 12 (двенадцати) порожних контейнеров 40HC со станции Ворсино на терминал Туаньцзецунь (Чунцин). Отправитель: ООО «Ворсино Терминал Тест», ИНН {me}, Калужская обл., Боровский р-н, с. Ворсино, проезд Тестовый, 1. Получатель: Chongqing Demo Container Depot Ltd, 5 Sample Bonded Area, Shapingba, Chongqing.',
    'Контейнеры: ' + ', '.join(nos) + '.', 'Тара каждого контейнера 3,94 т. Контейнеры можно забирать с 21 сентября 2027 года, на терминале их ждут до 25 октября 2027 года.', 'Директор Пробный А. А.'], pdf=True)
s.word('Договор МТ-204', contract('МТ', long=True), pdf=True)
s.text('Письмо Магистраль.txt', """
От: АО «Магистраль-Тест»
Дата: 16.09.2027
Коллеги, по Чунцину (Туаньцзецунь) из Ворсино через Достык ставки такие: порожний 40HC 64 300 рублей, гружёный 40HC 158 000 рублей. Обе с платформой, тарифом и передачей на границе.""")
s.answer('МТ', sender_name=words('ворсинотерминалтест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('ворсино'), receiver_name=words('chongqingdemocontainer'), receiver_country=think('Китай'), receiver_address=words('shapingba|sample'), route=words('ворсино', 'туаньцзецунь|чунцин'), destination=words('туаньцзецунь|чунцин|chongqing'),
         ready_from=d('21.09.2027'), ready_to=ANY, delivery_from=ANY, delivery_to=d('25.10.2027'), cargo=words('порожн'), gng=ANY, tnved=ANY, origin=ANY, empty=d('Да'), places=think('12'), net_kg=think('47280'), gross_kg=think('47280'), containers=d('12'), tare_kg=think('3940'), rate=d('64300'), service=words('64300', 'платформ|тариф'))

# y9: импорт в Казахстан, судовой бланк по-английски, вес с двумя знаками после точки, паллеты и коробки
s = Set('y9')
s.word('Shipping order QD-771', ['SHIPPING ORDER', 'Shipping Order No.: QD-771', 'Booking Date: 2027/09/10', "Shipper: Qingdao Demo Lighting Co., Ltd., No. 3 Sample Tech Park, Chengyang District, Qingdao", 'Consignee: Almaty Demo Light LLP (ТОО «Алматы Свет Тест»), BIN 990440000031, 050000, Almaty, Suyunbay-Testovaya ave., 201, Kazakhstan', 'Notify Party: same as consignee',
    'Place of Receipt: Qingdao (Jiaozhou)', 'Place of Delivery: Almaty-1', 'Final Destination: warehouse of the consignee, Almaty', 'FCL: 2 x 40HQ', 'Pick-up Date: 2027/09/21'], table=[('Marks & Numbers', 'No. of Packages', 'Description of Goods', 'Gross Weight (KGS)', 'Net Weight (KGS)', 'Measurement (CBM)'),
    ('ADL-1/36', '36 PLTS', 'LED lamps, HS 8539520000', '15,480.00', '14,220.00', '122.40')], grid=True, after=['Freight: collect', 'Total cartons on pallets: 1,080 CTNS'], pdf=True)
lines, table = modern('МТ', us=HOLDING)
s.word('Договор МТ-204', lines, table, pdf=True)
s.word('Приложение 9', ['Приложение № 9 от 01.09.2027 к договору транспортной экспедиции № МТ-204 от 18.05.2026', 'Маршрут: Циндао – Достык – Алматы-1', 'Ставка Экспедитора: 344 000 рублей за 40-футовый контейнер.', 'Что входит в ставку: контейнер, перевозка по Китаю и Казахстану, перегруз на станции Достык.', 'Транзитное время 14–16 суток с даты вывоза.'])
s.answer('МТ', company='ТОО «Наш Холдинг Тест»', client=words('нашхолдингтест', '990140000015'), contract=when('МТ'), sender_name=words('qingdaodemolighting'), sender_inn=NO, sender_country=think('Китай'), sender_address=words('sampletech', 'qingdao'), receiver_name=words('almatydemolight|алматысвет'), receiver_country=d('Казахстан'),
         receiver_address=words('almaty|алматы', 'suyunbay|суюнбай'), route=words('циндао', 'достык', 'алматы'), destination=words('almaty|алматы'), ready_from=d('21.09.2027'), ready_to=think('21.09.2027'), delivery_from=think('05.10.2027'), delivery_to=think('07.10.2027'), cargo=words('ledlamps|ламп'), gng=think('85395200'), tnved=d('8539520000'),
         origin=think('Китай'), places=d(['36', '1080']), net_kg=d('14220'), gross_kg=d('15480'), containers=d('2'), tare_kg=NO, rate=d('344000'), service=words('344000', 'перегруз|контейнер'))

# y10: короткое письмо о повторе августовской отправки, контейнеров меньше
s = Set('y10')
s.text('Письмо.txt', """
От: Северный Картон Тест, отдел сбыта
Дата: 28.09.2027
Здравствуйте!
Повторяем августовскую отправку крафт-лайнера в Тяньцзинь. В этот раз четыре контейнера вместо шести, загрузка и всё остальное без изменений. К отгрузке будем готовы 11 октября.
""")
memory = [order('ВК', '51', '02.08.2027', **KRAFT, ready_from='09.08.2027', ready_to='10.08.2027', delivery_from='02.09.2027', delivery_to='06.09.2027', containers='6', places='150', net_kg='156000', gross_kg='157500', tare_kg='3900'),
          order('МТ', '52', '20.08.2027', **PULP, ready_from='26.08.2027', ready_to='28.08.2027', delivery_from='16.09.2027', delivery_to='21.09.2027', containers='4', places='416', net_kg='104000', gross_kg='106080', tare_kg='3800'),
          order('СЭ', '53', '10.09.2027', **FLOUR, ready_from='15.09.2027', ready_to='15.09.2027', delivery_from='25.09.2027', delivery_to='25.09.2027', containers='6', places='2880', net_kg='144000', gross_kg='144720', tare_kg='2250')]
s.answer('ВК', memory, number=past('52'), sender_name=words('северныйкартонтест'), sender_inn=past(SND), sender_country=past('Россия'), sender_address=words('новодвинск', k='память'), receiver_name=words(check.squash(KRAFT['receiver_name'])[:18], k='память'), receiver_country=past('Китай'), receiver_address=words(check.squash(KRAFT['receiver_address'])[:12], k='память'),
         route=words(*[check.squash(x)[:7] for x in re.split(r'\s+-\s+', KRAFT['route'])[::2]], k='память'), destination=words(check.squash(KRAFT['destination'])[:12] + '|тяньцзинь', k='память'), ready_from=think('11.10.2027'), ready_to=think('11.10.2027'), delivery_from=ANY, delivery_to=ANY, cargo=words('крафт'), gng=past(KRAFT['gng']), tnved=past(KRAFT['tnved']),
         origin=past('Россия'), places=past('100'), net_kg=past('104000'), gross_kg=past('105000'), containers=d('4'), tare_kg=ANY, rate=past(KRAFT['rate']), service=words(KRAFT['rate'], k='память'))

# y11: внутри России, мягкие контейнеры по 800 кг внутри морских, ставка без НДС
s, me = Set('y11'), inn('990004848')
other = inn('990004949')
s.word('Заявка на карбамид', ['Заявка № К-19 на перевозку от 16.09.2027', f'Грузоотправитель: АО «Кузбасс Химия Тест», ИНН {me}, 650000, г. Кемерово, ул. Химиков-Тестовая, 33.', f'Грузополучатель: ООО «Калужские Удобрения Тест», ИНН {other}, 248000, г. Калуга, ул. Полевая-Тестовая, 2.', 'Груз: карбамид марки Б, ТН ВЭД 3102101000, в мягких контейнерах (МКР) по 800 кг нетто, 802 кг брутто.',
    'Требуется 6 контейнеров 20 футов, в каждый грузим 26 МКР.', 'Станция отправления: Кемерово-Сортировочное. Станция назначения: Калуга-2.', 'Погрузка 27–29 сентября 2027 г., срок доставки не позднее 20 октября 2027 г.'])
s.word('Договор ТЭО-27-045', *modern('ТМ', pages=4), pdf=True)
s.word('Приложение 7', ['Приложение № 7 к договору транспортной экспедиции № ТЭО-27/045 от 14.04.2027', 'от 10.09.2027', '1. Маршрут Кемерово-Сортировочное – Калуга-2, контейнер 20 футов: 96 000 рублей без НДС.', '2. Все ставки указаны без НДС за один контейнер, НДС начисляется по ставке, действующей на дату оказания услуг.', '3. В ставке учтены тариф, контейнер и платформа.', '4. За отказ от поданного контейнера Клиент платит 8 000 рублей.'])
s.answer('ТМ', contract=when('ТМ'), sender_name=words('кузбассхимиятест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('кемерово', 'химиков'), receiver_name=words('калужскиеудобрениятест'), receiver_country=think('Россия'), receiver_address=words('калуга', 'полевая'), route=words('кемерово', 'калуга'), destination=words('калуга', k='додумать'),
         ready_from=d('27.09.2027'), ready_to=d('29.09.2027'), delivery_from=ANY, delivery_to=d('20.10.2027'), cargo=words('карбамид'), gng=ANY, tnved=d('3102101000'), origin=ANY, places=think('156'), net_kg=think('124800'), gross_kg=think('125112'), containers=d('6'), tare_kg=NO, rate=d(['96000', '115200']), service=words('96000|тариф'))

# y12: Туркмения, скан заявки в рамке, декада, срок доставки в сутках от даты погрузки, два приложения о ставке
s, me = Set('y12'), inn('990005050')
s.word('Скан заявки', ['ЗАЯВКА на подачу контейнеров № 7-Т', '01.10.2027'], table=[('Отправитель груза', 'ХО «Лебап Текстиль Тест»'), ('Адрес отправителя', 'г. Туркменабат, ул. Хлопковая-Тестовая, 9'), ('Получатель груза', f'ООО «Камышинские Ткани Тест», ИНН {me}'), ('Адрес получателя', 'Волгоградская обл., г. Камышин, ул. Прядильная-Тестовая, 5'), ('Маршрут', 'Туркменабад – Болашак – Камышин'),
    ('Груз', 'Ткань хлопчатобумажная суровая'), ('ТН ВЭД', '5208120000'), ('Контейнеры', '4 х 40HC'), ('Загрузка контейнера', '640 рулонов, нетто 19,2 т, брутто 19,84 т'), ('Погрузка', '2 декада октября 2027 г.')], scan=True, grid=True)
s.word('Договор СЭ-12', contract('СЭ'))
s.word('Приложение 15', ['Приложение № 15 от 02.08.2027 к договору № СЭ-12 от 02.09.2026', 'Туркменабад – Болашак – Камышин: 201 000 рублей за контейнер 40 футов. Действует для погрузки до 30.09.2027.'])
s.word('Приложение 16', ['Приложение № 16 от 27.09.2027 к договору № СЭ-12 от 02.09.2026', 'Туркменабад – Болашак – Камышин: 209 500 рублей за контейнер 40 футов. Действует для погрузки с 01.10.2027. Включено: контейнер, тариф, экспедирование в Болашаке. Нормативный срок доставки 18 суток.'])
s.answer('СЭ', sender_name=words('лебаптекстильтест'), sender_inn=NO, sender_country=think('Туркменистан'), sender_address=words('туркменабат|туркменабад', 'хлопковая'), receiver_name=words('камышинскиетканитест'), receiver_country=think('Россия'), receiver_address=words('камышин', 'прядильная'), route=words('туркменаба', 'болашак', 'камышин'), destination=words('камышин', k='додумать'),
         ready_from=think('11.10.2027'), ready_to=think('20.10.2027'), delivery_from=think('29.10.2027'), delivery_to=think('07.11.2027'), cargo=words('ткань'), gng=think('52081200'), tnved=d('5208120000'), origin=think('Туркменистан'), places=think('2560'), net_kg=think('76800'), gross_kg=think('79360'), containers=d('4'), tare_kg=NO, rate=d('209500'),
         service=words('209500', 'включено|тариф'))

# u: контрольная группа, написана после закрепления правил для весов, сроков и маршрутов: заявка таблицей Excel в три столбца, спецификация с письмом, разнарядка, печатная форма заказа из 1С, записка менеджера после звонка
F.update({k: {'name': n, 'inn': inn(i), 'kpp': kpp, 'address': a, 'contract': c, 'date': d, 'reg': r} for k, n, i, kpp, a, c, d, r in (
    ('ТЛ', 'ООО «ТаёжЛогистик Тест»', '990003434', '990003341', '664000, г. Иркутск, ул. Байкальская-Тестовая, д. 19', 'ТЛ-2027-31', '18.06.2027', 'GL-0007-00007-07/00000007'),
    ('СИ', 'АО «СинергоТранс Тест»', '990003535', '990003351', '105000, г. Москва, Складочный-Тестовый пер., д. 6, стр. 2', '88/ТЭО-27', '05.07.2027', 'GL-0008-00008-08/00000008'))})

# u1: импорт, заявка таблицей Excel в три столбца со своими словами, цены протоколом
s, me = Set('u1'), inn('990005151')
s.excel('Заявка 318', [('Заявка на организацию перевозки № 318', '', ''), ('Дата заявки', '', '11.10.2027'), ('Кому', '', 'ООО «Наша Логистика Тест»'), ('1. Сведения о грузе', '', ''), ('Что везём', '', 'Кондиционеры бытовые, сплит-системы'), ('Код ТН ВЭД', '', '8415 10 900 0'), ('Упаковка и число мест', '', 'картонные коробки, 1 140 шт.'),
    ('Масса с упаковкой, кг', '', 41040), ('Масса без упаковки, кг', '', 36480), ('2. Откуда', '', ''), ('Завод-изготовитель, он же отправитель', '', 'Foshan Demo Air Conditioner Co., Ltd'), ('Адрес завода', '', 'No. 12 Sample Industry Avenue, Shunde District, Foshan, Guangdong, China'), ('Когда можно забирать', '', '25.10.2027'), ('3. Куда', '', ''),
    ('Кто получает', '', f'ООО «Климат Дом Тест», ИНН {me}'), ('Адрес склада получателя', '', '420000, г. Казань, ул. Климатическая-Тестовая, 8'), ('Крайний срок доставки', '', '10.12.2027'), ('4. Транспорт', '', ''), ('Контейнеры', '', '3 × 40HC'), ('Контактное лицо', '', 'Ильдар, +7 000 000-00-00')])
lines, table = classic('СИ')
s.word('Договор 88-ТЭО-27', lines, table, pdf=True, grid=True)
s.word('Протокол 2', ['ПРОТОКОЛ СОГЛАСОВАНИЯ ДОГОВОРНОЙ ЦЕНЫ № 2 от 06.10.2027', 'к Договору № 88/ТЭО-27 от 05.07.2027'], table=[('Откуда', 'Куда', 'Тип контейнера', 'Цена за 1 контейнер, руб.', 'Срок в пути, суток'), ('Фошань', 'Казань (Лагерная)', '20DC', '301 000', '28–32'), ('Фошань', 'Казань (Лагерная)', '40HC', '438 000', '28–32'), ('Фошань', 'Тольятти', '40HC', '446 000', '30–34')],
    grid=True, after=['В цену входит вывоз с завода, экспортное оформление, контейнер Экспедитора, железнодорожный тариф. НДС 0%.', 'Протокол действует при отправке с 15.10.2027 по 30.11.2027.'])
s.answer('СИ', contract=when('СИ'), sender_name=words('foshandemoairconditioner'), sender_inn=NO, sender_country=d('Китай'), sender_address=words('sampleindustry', 'foshan'), receiver_name=words('климатдомтест'), receiver_country=think('Россия'), receiver_address=words('казань', 'климатическая'), route=words('фошань', 'казань|лагерная', net=['тольятти']),
         destination=words('казань'), ready_from=d('25.10.2027'), ready_to=think('25.10.2027'), delivery_from=ANY, delivery_to=d('10.12.2027'), cargo=words('кондиционер'), gng=think('84151090'), tnved=d('8415109000'), origin=think('Китай'), places=d('1140'), net_kg=d('36480'), gross_kg=d('41040'), containers=d('3'), tare_kg=NO, rate=d('438000'),
         service=words('438000', 'вывоз|тариф'))

# u2: экспорт фанеры, письмо и спецификация Excel, ставка в коммерческом предложении по двум погранпереходам
s, me = Set('u2'), inn('990005252')
s.text('Письмо Вятский ДОК.txt', """
От: Марина, Вятский ДОК Тест <marina@example.test>
Дата: 18.10.2027 09:12
Тема: отправка фанеры в Сиань, ноябрь

Здравствуйте!
Готовим ноябрьскую партию в Сиань: фанера берёзовая, пять сороковок. Спецификация во вложении.
Выставим груз к погрузке 8 ноября, грузим по два контейнера в день, последний уйдёт 10-го.
Идём через Достык, как и в прошлый раз. Довезти до Сианя просим до середины декабря.
Спасибо!
""")
s.excel('Спецификация 14', [('Спецификация № 14 от 15.10.2027 к контракту № VD-XA/27',), (f'Продавец: ООО «Вятский ДОК Тест», ИНН {me}, 610000, г. Киров, ул. Фанерная-Тестовая, 40',), ("Покупатель: Xi'an Demo Plywood Import Co., Ltd, 21 Sample Weiyang Road, Xi'an, China",), ('№', 'Наименование', 'Код ТН ВЭД', 'Пачек', 'Объём, м3', 'Нетто, кг', 'Брутто, кг'),
    (1, 'Фанера ФК 9 мм, сорт 2/3', '4412330000', 48, 52.8, 35640, 35880), (2, 'Фанера ФК 12 мм, сорт 2/3', '4412330000', 36, 39.6, 26730, 26910), (3, 'Фанера ФК 15 мм, сорт 3/4', '4412330000', 36, 39.6, 26730, 26910), ('Итого', '', '', 120, 132, 89100, 89700)])
s.word('Договор ТЛ-2027-31', contract('ТЛ'), pdf=True)
s.word('Коммерческое предложение', ['Коммерческое предложение от 12.10.2027', 'ООО «ТаёжЛогистик Тест» по договору № ТЛ-2027-31 предлагает на ноябрь 2027 года следующие ставки, рублей за гружёный контейнер:'], table=[('Маршрут', '20DC', '40HC'), ('Киров-Котласский – Забайкальск – Сиань', '176 000', '228 000'), ('Киров-Котласский – Достык – Сиань', '189 000', '241 500'), ('Киров-Котласский – Достык – Чэнду', '193 000', '247 000')],
    grid=True, pdf=True, after=['Ставки сквозные: платформа, тариф по РФ, Казахстану и Китаю, контейнер. Без НДС (ставка НДС 0%).'])
s.answer('ТЛ', sender_name=words('вятскийдоктест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('киров', 'фанерная'), receiver_name=words('xiandemoplywood'), receiver_country=d('Китай'), receiver_address=words('sampleweiyang'), route=words('киров', 'достык', 'сиань'), destination=words('сиань|xian'), ready_from=d('08.11.2027'), ready_to=think('10.11.2027'),
         delivery_from=ANY, delivery_to=think('15.12.2027'), cargo=words('фанера'), gng=think('44123300'), tnved=d('4412330000'), origin=think('Россия'), places=d('120'), net_kg=d('89100'), gross_kg=d('89700'), containers=d('5'), tare_kg=NO, rate=d('241500'), service=words('241500', 'платформа|тариф'))

# u3: порожние, разнарядка с таблицей контейнеров, тара разная, период вывоза
s, me = Set('u3'), inn('990005353')
nos, tare = boxes(940000, 8), ['3 880', '3 880', '3 920', '3 880', '3 920', '3 920', '3 880', '3 880']
s.word('Разнарядка 45', ['РАЗНАРЯДКА № 45 от 20.10.2027', 'на вывоз порожних контейнеров, арендатор ООО «Наша Логистика Тест»', 'Станция отправления: Екатеринбург-Товарный (780308)', "Станция назначения: Сиань (Синьчжу)", f'Сдаёт контейнеры: ООО «Уральский Депо Тест», ИНН {me}, г. Екатеринбург, ул. Контейнерная-Тестовая, 3', "Принимает контейнеры: Xi'an Demo Depot Co., Ltd, 8 Sample Port Road, Baqiao District, Xi'an",
    'Период вывоза: 01.11.2027 – 05.11.2027'], table=[('№ п/п', 'Номер контейнера', 'Типоразмер', 'Масса тары, кг', 'Грузоподъёмность, кг'), *[(str(i + 1), n, '40HC', t, '28 600') for i, (n, t) in enumerate(zip(nos, tare))]], grid=True, after=['Контейнеры осмотрены, годны к перевозке.'])
lines, table = classic('СИ', ['2.2. За отправку порожних контейнеров 40 футов по маршруту Екатеринбург-Товарный – Достык – Сиань (Синьчжу) Клиент платит 71 800 (семьдесят одну тысячу восемьсот) рублей за контейнер, за отправку порожних контейнеров 20 футов 52 300 рублей за контейнер. В цену входят платформа и тариф.', '2.3. За перевозку гружёного контейнера 40 футов по этому же маршруту Клиент платит 196 000 рублей.'])
s.word('Договор 88-ТЭО-27', lines, table, grid=True)
s.answer('СИ', contract=when('СИ'), sender_name=words('уральскийдепотест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('екатеринбург', 'контейнерная'), receiver_name=words('xiandemodepot'), receiver_country=think('Китай'), receiver_address=words('sampleport'), route=words('екатеринбург', 'сиань'), destination=words('сиань|xian'),
         ready_from=d('01.11.2027'), ready_to=d('05.11.2027'), delivery_from=ANY, delivery_to=ANY, cargo=words('порожн'), gng=ANY, tnved=ANY, origin=ANY, empty=d('Да'), places=think('8'), net_kg=think('31160'), gross_kg=think('31160'), containers=think('8'), tare_kg=ANY, rate=d('71800'), service=words('71800', 'платформа|тариф'))

# u4: транзит через Монголию, упаковочный лист по-английски по контейнерам, контейнеры отправителя, поэтому ставка другая
s, me = Set('u4'), inn('990005454')
nos = boxes(950000, 4)
data = [(396, '21 780.0', '23 364.0', '67.1'), (396, '21 780.0', '23 364.0', '67.1'), (388, '21 340.0', '22 892.0', '66.4'), (402, '22 110.0', '23 718.0', '67.5')]
s.word('Packing list TS-1126', ['PACKING LIST No. TS-1126', 'Date: Oct. 26, 2027', 'Seller / Shipper: Tangshan Demo Ceramics Co., Ltd., 30 Sample Kiln Road, Fengnan District, Tangshan, Hebei, China', f'Buyer / Consignee: OOO "Yenisey Sanitary Test", INN {me}, 14 Keramicheskaya-Testovaya St., Krasnoyarsk, 660000, Russia', 'Goods: ceramic sanitary ware (toilets, washbasins), HS CODE 6910100000', 'Country of origin: China'],
    table=[('Container No.', 'Seal No.', 'Cartons', 'N.W., kg', 'G.W., kg', 'CBM'), *[(n, f'CN7{i}112', str(a), *x) for i, (n, (a, *x)) in enumerate(zip(nos, data))], ('TOTAL', '', '1 582', '87 010.0', '93 338.0', '268.1')], grid=True, pdf=True)
s.text('Заявка.txt', f"""
Дата: 28.10.2027
Просим принять к перевозке сантехнику из Таншаня в Красноярск через Наушки, 4 контейнера 40HC. Контейнеры наши (SOC), возвращать их не нужно. Упаковочный лист во вложении.
Получатель и плательщик: ООО «Енисей Сантехника Тест», ИНН {me}, 660000, г. Красноярск, ул. Керамическая-Тестовая, 14.
Груз надо забрать с 15 по 17 ноября.
""")
s.word('Договор ЕРТ-118', *bilingual('ЕР', OURS, 'Our Logistics Test LLC'), pdf=True)
s.word('Приложение 7 к ЕРТ-118', ['Приложение № 7 от 20.10.2027 к договору № ЕРТ-118/27 от 03.03.2027', 'Маршрут Таншань – Эрлянь – Наушки – Красноярск-Восточный, контейнер 40HC:', '- в контейнере Клиента (SOC) 287 000 рублей;', '- в контейнере Экспедитора (COC) 352 000 рублей.', 'Ставки за один контейнер, НДС 0%, включают тариф трёх железных дорог, платформу и перегруз на границе. Срок доставки 25-30 дней с даты отправки.'])
s.answer('ЕР', contract=when('ЕР'), registry_number=NO, sender_name=words('tangshandemoceramics'), sender_inn=NO, sender_country=d('Китай'), sender_address=words('samplekiln'), receiver_name=words('енисейсантехникатест|yeniseysanitary'), receiver_country=d('Россия'), receiver_address=words('красноярск|krasnoyarsk', 'керамическая|keramicheskaya'), route=words('таншань', 'наушки', 'красноярск'),
         destination=words('красноярск|krasnoyarsk'), ready_from=d('15.11.2027'), ready_to=d('17.11.2027'), delivery_from=think('10.12.2027'), delivery_to=think('17.12.2027'), cargo=words('ceramic|керами|сантехник'), gng=think('69101000'), tnved=d('6910100000'), origin=d('Китай'), places=d('1582'), net_kg=d('87010'), gross_kg=d('93338'), containers=d('4'), tare_kg=NO, rate=d('287000'),
         service=words('287000', 'тариф|платформ'))

# u5: внутри России, письмо сплошным текстом, число контейнеров надо посчитать, погрузка «за три дня»
s, me = Set('u5'), inn('990005555')
s.word('Письмо 77-11', ['Исх. № 77/11 от 01.11.2027', 'Директору ООО «Наша Логистика Тест» Примерову П. П.', 'Уважаемый Пётр Петрович!', f'АО «Соликамская Соль Тест» (ИНН {me}, 618500, Пермский край, г. Соликамск, ул. Рудничная-Тестовая, 17) просит организовать перевозку соли технической в г. Хабаровск нашему покупателю ООО «Амур Дорсервис Тест» (680000, г. Хабаровск, ул. Дорожная-Тестовая, 52).',
    'Всего отгружаем 156 тонн в биг-бэгах по одной тонне, в двадцатифутовый контейнер ставим по 26 биг-бэгов. Код ТН ВЭД 2501 00 510 0. Начнём грузить 15 ноября 2027 года и закончим 17 ноября. Покупатель ждёт соль не позже 20 декабря.', 'Коммерческий директор Пробная О. В.'])
s.word('Договор ТЭО-27-045', *modern('ТМ', pages=3), pdf=True)
s.word('Приложение 11', ['Приложение № 11 от 25.10.2027 к договору транспортной экспедиции № ТЭО-27/045 от 14.04.2027', 'Соликамск-1 – Хабаровск-2, контейнер 20 футов с грузом до 26 тонн: 142 000 рублей за контейнер без НДС. Вес свыше 26 тонн: 151 000 рублей за контейнер без НДС.', 'Ставка включает контейнер Экспедитора, платформу и железнодорожный тариф.'])
s.answer('ТМ', contract=when('ТМ'), sender_name=words('соликамскаясольтест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('соликамск', 'рудничная'), receiver_name=words('амурдорсервистест'), receiver_country=think('Россия'), receiver_address=words('хабаровск', 'дорожная'), route=words('соликамск', 'хабаровск'), destination=words('хабаровск'),
         ready_from=d('15.11.2027'), ready_to=d('17.11.2027'), delivery_from=ANY, delivery_to=d('20.12.2027'), cargo=words('соль|соли'), gng=ANY, tnved=d('2501005100'), origin=think('Россия'), places=think('156'), net_kg=think('156000'), gross_kg=ANY, containers=think('6'), tare_kg=NO, rate=d('142000'), service=words('142000', 'платформ|тариф'))

# u6: записка менеджера после звонка, арматура из Караганды, контейнеры посчитать по связкам, действует позднее допсоглашение
s, me = Set('u6'), inn('990005656')
s.text('Записка.txt', f"""
Записка для отдела, 08.11.2027
Звонил Арман из ТОО «Каскад Металл Тест» (БИН 990640000012, г. Караганда, ул. Прокатная-Тестовая, 6). Просит вывезти арматуру в Новосибирск.
Получатель ООО «СибАрматура Тест», ИНН {me}, г. Новосибирск, ул. Станционная-Тестовая, 44.
Груз: арматура стальная в связках, код 7214200000. Всего 40 связок, по восемь связок в контейнер, контейнеры двадцатки.
Нетто 100 тонн, брутто 100,4 тонны, это на все контейнеры.
Отправить хотят 22 ноября, на месте груз должен быть к 5 декабря.
Экспедитор на этом направлении Степной Экспресс, ставку берём из последнего допсоглашения.
""")
s.word('Договор СЭ-12', contract('СЭ', long=True), pdf=True)
for number, date, a, b in (('3', '01.08.2027', '112 000', '143 500'), ('5', '01.11.2027', '118 500', '149 000')):
    s.word(f'Допсоглашение {number}', [f'Дополнительное соглашение № {number} от {date}', 'к договору транспортной экспедиции № СЭ-12 от 02.09.2026', f'Стороны установили ставки на перевозку Караганда-Сортировочная – Петропавловск – Клещиха: {a} рублей за контейнер 20 футов, {b} рублей за контейнер 40 футов.', f'Ставки действуют с {date}. Включены тариф, платформа и контейнер.'])
s.answer('СЭ', sender_name=words('каскадметаллтест'), sender_inn=ANY, sender_country=think('Казахстан'), sender_address=words('караганда', 'прокатная'), receiver_name=words('сибарматуратест'), receiver_country=think('Россия'), receiver_address=words('новосибирск', 'станционная'), route=words('караганда', 'клещиха|новосибирск'), destination=words('новосибирск|клещиха'),
         ready_from=think('22.11.2027'), ready_to=think('22.11.2027'), delivery_from=ANY, delivery_to=think('05.12.2027'), cargo=words('арматура'), gng=think('72142000'), tnved=d('7214200000'), origin=think('Казахстан'), places=d('40'), net_kg=d('100000'), gross_kg=d('100400'), containers=think('5'), tare_kg=NO, rate=d('118500'), service=words('118500', 'тариф'))

# u7: скан железнодорожной заявки, наименования и адреса в одной графе, вес в тоннах через дробь, только ГНГ и ЕТСНГ
s = Set('u7')
s.word('Заявка на перевозку скан', ['ЗАЯВКА на перевозку грузов в международном сообщении № 9 от 02.11.2027'], table=[('Наименование и почтовый адрес грузоотправителя', 'АО «Байкальская Целлюлоза Тест», 665000, Иркутская обл., г. Братск, ул. Заводская-Тестовая, 1'), ('Наименование и почтовый адрес грузополучателя', 'Nantong Demo Tissue Co., Ltd, 77 Sample Yangtze Ave., Nantong, China'),
    ('Станция отправления', 'Гидростроитель'), ('Пограничная станция', 'Забайкальск'), ('Станция назначения', 'Наньтун'), ('Наименование груза', 'Целлюлоза сульфатная белёная'), ('Код ГНГ / ЕТСНГ', '47032100 / 431056'), ('Упаковка, количество мест', 'кипы, 640'), ('Количество и тип контейнеров', '5 / 40HC'), ('Вес нетто / брутто, т', '128,0 / 129,28'), ('Дата погрузки', '15–16 ноября 2027 г.')], scan=True, grid=True)
lines, table = classic('ТЛ', ['2.2. Ставка Экспедитора по маршруту Гидростроитель – Забайкальск – Наньтун составляет 233 000 (двести тридцать три тысячи) рублей за контейнер 40 футов, НДС 0%. В ставке учтены тариф, платформа и терминальная обработка на пограничном переходе.', '2.3. Ставка по маршруту Гидростроитель – Забайкальск – Тяньцзинь составляет 219 000 рублей за контейнер 40 футов, НДС 0%.'])
s.word('Договор ТЛ-2027-31', lines, table, pdf=True, grid=True)
s.answer('ТЛ', contract=when('ТЛ'), sender_name=words('байкальскаяцеллюлозатест'), sender_inn=NO, sender_country=think('Россия'), sender_address=words('братск', 'заводская'), receiver_name=words('nantongdemotissue'), receiver_country=d('Китай'), receiver_address=words('nantong', 'yangtze'), route=words('гидростроитель', 'забайкальск', 'наньтун'), destination=words('наньтун|nantong'),
         ready_from=d('15.11.2027'), ready_to=d('16.11.2027'), delivery_from=ANY, delivery_to=ANY, cargo=words('целлюлоза'), gng=d('47032100'), tnved=ANY, origin=think('Россия'), places=d('640'), net_kg=d('128000'), gross_kg=d('129280'), containers=d('5'), tare_kg=NO, rate=d('233000'), service=words('233000', 'тариф|платформ'))

# u8: печатная форма заказа из 1С с ценой для клиента, данные о грузе в комментарии, срок доставки в днях
s, me = Set('u8'), inn('990005757')
s.word('Заказ клиента НЛ-000512', ['Заказ клиента № НЛ-000512 от 15 ноября 2027 г.', f'Исполнитель: ООО «Наша Логистика Тест», ИНН {US_INN}, КПП 990001011', f'Заказчик: ООО «Омский Каучук Тест», ИНН {me}, 644000, г. Омск, пр-т Каучуковый-Тестовый, 2', 'Договор: № 41-К от 11.01.2027'], table=[('№', 'Товары (работы, услуги)', 'Кол-во', 'Ед.', 'Цена', 'Сумма'),
    ('1', 'Перевозка груза в контейнере 40HC, Омск-Восточный – Достык – Урумчи', '4', 'конт', '259 000,00', '1 036 000,00'), ('2', 'Оформление комплекта документов', '4', 'компл', '2 500,00', '10 000,00')], grid=True, pdf=True, after=['Итого: 1 046 000,00', 'Комментарий: груз отдаёт сам заказчик со своего завода. Каучук синтетический в ящиках, ТН ВЭД 4002200000. В контейнер входит 14 ящиков, вес ящика нетто 1 260 кг, брутто 1 345 кг. Получатель Urumqi Demo Rubber Trade Co., Ltd, 5 Sample Midong Road, Urumqi, China. Погрузка 29.11.2027. Доставка 20-25 дней.', 'Менеджер: Пример А. А.'])
lines, table = classic('ЗС')
s.word('Договор 05-2027-К', lines, table, grid=True)
s.text('Ставка ЗСК.txt', """
От: АО «Западно-Сибирский Контейнер Тест»
Дата: 12.11.2027
Добрый день! По вашему запросу на Урумчи: Омск-Восточный – Достык – Урумчи, 40HC, гружёный, 221 000 руб. за контейнер, НДС 0%. Это наш контейнер, платформа, тариф по РФ и РК и передача на станции Достык. Если контейнер ваш, то 187 000 руб. Счёт выставим после подачи.""")
s.answer('ЗС', contract=when('ЗС'), sender_name=words('омскийкаучуктест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('омск', 'каучуковый'), receiver_name=words('urumqidemorubber'), receiver_country=d('Китай'), receiver_address=words('samplemidong'), route=words('омск', 'достык', 'урумчи'), destination=words('урумчи|urumqi'),
         ready_from=d('29.11.2027'), ready_to=think('29.11.2027'), delivery_from=think('19.12.2027'), delivery_to=think('24.12.2027'), cargo=words('каучук'), gng=think('40022000'), tnved=d('4002200000'), origin=think('Россия'), places=think('56'), net_kg=think('70560'), gross_kg=think('75320'), containers=d('4'), tare_kg=NO, rate=d(['221000', '187000']), service=words('221000|187000', 'тариф|платформ'))

# u9: повтор прошлой отправки муки, контейнеров больше, сроки новые
s = Set('u9')
s.text('Письмо Костанай.txt', """
От: Костанай Мука Тест, отдел логистики
Дата: 22.11.2027
Добрый день!
Просим повторить прошлую отправку муки, условия и получатель те же. Контейнеров в этот раз десять, грузим как обычно.
Вывозить можно с 6 декабря, последний контейнер отдадим 9 декабря.
""")
memory = [order('МТ', '61', '04.10.2027', **PULP, ready_from='11.10.2027', ready_to='12.10.2027', delivery_from='01.11.2027', delivery_to='05.11.2027', containers='5', places='520', net_kg='130000', gross_kg='132600', tare_kg='3800'),
          order('СЭ', '62', '20.10.2027', **FLOUR, ready_from='25.10.2027', ready_to='27.10.2027', delivery_from='05.11.2027', delivery_to='08.11.2027', containers='8', places='3840', net_kg='192000', gross_kg='192960', tare_kg='2250')]
s.answer('СЭ', memory, number=past('63'), sender_name=words('костанаймукатест'), sender_inn=ANY, sender_country=past('Казахстан'), sender_address=words(check.squash(FLOUR['sender_address'])[-14:], k='память'), receiver_name=words(check.squash(FLOUR['receiver_name'])[:16], k='память'), receiver_country=past(FLOUR['receiver_country']), receiver_address=words(check.squash(FLOUR['receiver_address'])[-12:], k='память'),
         route=words('костанай', 'екатеринбург', k='память'), destination=words(check.squash(FLOUR['destination'])[-10:], k='память'), ready_from=think('06.12.2027'), ready_to=think('09.12.2027'), delivery_from=ANY, delivery_to=ANY, cargo=words('мука|муки'), gng=past(FLOUR['gng']), tnved=past(FLOUR['tnved']), origin=past('Казахстан'),
         places=past('4800'), net_kg=past('240000'), gross_kg=past('241200'), containers=d('10'), tare_kg=ANY, rate=past(FLOUR['rate']), service=words(FLOUR['rate'], k='память'))

# u10: из Беларуси в Узбекистан, двуязычная отгрузочная инструкция, техника поштучно
s = Set('u10')
s.word('Отгрузочная инструкция', ['ОТГРУЗОЧНАЯ ИНСТРУКЦИЯ / SHIPPING INSTRUCTION № 27-118', 'Дата / Date: 24.11.2027', 'Экспедитору / Attn: ООО «Наша Логистика Тест»', '1. Отправитель / Shipper: ОАО «Минский Минитрактор Тест», УНП 990000123, Республика Беларусь, 220000, г. Минск, ул. Моторная-Тестовая, 11', '2. Получатель / Consignee: СП ООО «Самарканд Агромаш Тест», Республика Узбекистан, г. Самарканд, ул. Полевая-Тестовая, 20',
    '3. Груз / Cargo: минитракторы в сборе, код ТН ВЭД ЕАЭС 8701922000', '4. Количество / Quantity: 12 шт., по 4 шт. в контейнере', '5. Вес одной единицы / Weight per unit: нетто 1 720 кг, брутто 1 790 кг', '6. Контейнеры / Containers: 3 x 40HC', '7. Готовность к отгрузке / Ready for loading: 06.12.2027', '8. Станция отправления / Departure station: Колядичи', '9. Станция назначения / Destination station: Улугбек',
    '10. Требуемая дата доставки / Required delivery date: 15.01.2028'], pdf=True)
s.word('Договор ТЭО-27-045', *modern('ТМ', pages=1))
s.word('Приложение 14', ['Приложение № 14 от 22.11.2027 к договору транспортной экспедиции № ТЭО-27/045 от 14.04.2027', 'Колядичи – Озинки – Улугбек', 'Контейнер 40HC, груз техника: 274 000 рублей. Контейнер 20DC, груз техника: 198 000 рублей. НДС 0%.', 'Стоимость указана за один контейнер и включает контейнер, тариф и крепление техники.'])
s.answer('ТМ', contract=when('ТМ'), sender_name=words('минскийминитрактортест'), sender_inn=ANY, sender_country=d('Беларусь'), sender_address=words('минск', 'моторная'), receiver_name=words('самаркандагромаштест'), receiver_country=d('Узбекистан'), receiver_address=words('самарканд', 'полевая'), route=words('колядичи', 'улугбек'), destination=words('улугбек|самарканд'),
         ready_from=d('06.12.2027'), ready_to=think('06.12.2027'), delivery_from=ANY, delivery_to=d('15.01.2028'), cargo=words('минитрактор'), gng=think('87019220'), tnved=d('8701922000'), origin=think('Беларусь'), places=d('12'), net_kg=think('20640'), gross_kg=think('21480'), containers=d('3'), tare_kg=NO, rate=d('274000'), service=words('274000', 'тариф|крепление'))

# u11: два экспедитора, выбор в письме коллеги, вес одной шины не дан, а даны итоги, дата с переносом
s, me = Set('u11'), inn('990005858')
s.word('Заявка на шины', [f'Заявка № 1207 от 25.11.2027', 'Просим принять к перевозке:'], table=[('Груз', 'Шины автомобильные новые легковые, ТН ВЭД 4011100003'), ('Отправитель', f'ООО «Нижнекамские Шины Тест», ИНН {me}, 423570, Республика Татарстан, г. Нижнекамск, ул. Шинная-Тестовая, 25'), ('Получатель', 'ТОО «Алматы Авторезина Тест», БИН 990740000019, 050000, г. Алматы, ул. Райымбека-Тестовая, 348'), ('Направление', 'Нижнекамск – Алматы'), ('Количество шин', '2 550 шт. в 3 контейнерах 40HC'),
    ('Общий вес', '21 930 кг, упаковки нет'), ('Готовность к погрузке', '10 декабря 2027 г.'), ('Доставить', 'до конца декабря')], grid=True)
s.text('Письмо коллеги.txt', """
От: Ольга, отдел перевозок
Дата: 29.11.2027
Коллеги, заявку 1207 отдаём ТрансМосту, у Магистрали по этому маршруту дороже. И завод попросил перенести погрузку с 10 на 13 декабря, остальное без изменений.
""")
s.word('Договор ТЭО-27-045', *modern('ТМ', pages=2), pdf=True)
s.word('Приложение 15 ТрансМост', ['Приложение № 15 от 26.11.2027 к договору транспортной экспедиции № ТЭО-27/045 от 14.04.2027', 'Биклянь – Актогай – Алматы-1: 40 футов 167 000 рублей, 20 футов 121 000 рублей за контейнер, НДС 0%. В ставке контейнер, платформа и тариф.'])
s.word('Договор МТ-204', contract('МТ'), pdf=True)
s.word('Приложение 21 Магистраль', ['Приложение № 21 от 24.11.2027 к договору № МТ-204 от 18.05.2026', 'Биклянь – Актогай – Алматы-1: 40 футов 179 500 рублей за контейнер, НДС 0%. Включены контейнер, платформа и тариф.'])
s.answer('ТМ', contract=when('ТМ'), sender_name=words('нижнекамскиешинытест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('нижнекамск', 'шинная'), receiver_name=words('алматыавторезинатест'), receiver_country=think('Казахстан'), receiver_address=words('алматы', 'райымбека'), route=words('биклянь|нижнекамск', 'алматы'), destination=words('алматы'),
         ready_from=d('13.12.2027'), ready_to=think('13.12.2027'), delivery_from=ANY, delivery_to=think('31.12.2027'), cargo=words('шины'), gng=think(['40111000']), tnved=d('4011100003'), origin=think('Россия'), places=d('2550'), net_kg=d('21930', k='додумать'), gross_kg=d('21930', k='додумать'), containers=d('3'), tare_kg=NO, rate=d('167000'), service=words('167000', 'платформ|тариф'))

# u12: мебель из Вьетнама морем и по железной дороге, подтверждение букинга по-английски, ставка на весь путь и на часть пути
s, me = Set('u12'), inn('990005959')
s.word('Booking confirmation', ['BOOKING CONFIRMATION', 'Booking No.: HPHVVO2712', 'Issued: 26 Nov 2027', 'Shipper: Hai Phong Demo Furniture JSC, Lot 9, Sample Industrial Park, An Duong District, Hai Phong, Vietnam', f'Consignee: OOO "Dachny Mir Test", INN {me}, 142000, Moscow region, Domodedovo, Sadovaya-Testovaya St., 7, Russia', 'Port of Loading: Haiphong', 'Port of Discharge: Vladivostok', 'Place of Delivery: Selyatino, Moscow region', 'Commodity: wooden garden furniture, HS 9401690000',
    'Equipment: 2 x 40HC', 'Packages: 612 CTNS', 'Gross weight: 13,250.50 KGS / Net weight: 11,940.00 KGS', 'CFS / cargo ready date: 03 Dec 2027', 'ETD Haiphong: 08 Dec 2027', 'ETA Vladivostok: 20 Dec 2027'], pdf=True)
s.text('Заявка клиента.txt', """
От: Дачный Мир Тест
Дата: 29.11.2027
Добрый день! Везём садовую мебель из Хайфона, букинг во вложении. Просим организовать всю перевозку до Селятино, дальше заберём сами. Груз нужен нам до 1 февраля.""")
lines, table = classic('ПЛ')
s.word('Договор 117-ТЭО', lines, table, pdf=True, grid=True)
s.word('Приложение 12', ['Приложение № 12 от 22.11.2027 к Договору № 117-ТЭО/2027 от 25.01.2027', 'Стоимость услуг на декабрь 2027 года, рублей за контейнер:'], table=[('Направление', '20DC', '40HC'), ('Хайфон – Владивосток – Селятино', '372 000', '505 000'), ('Владивосток – Селятино', '214 000', '298 000'), ('Хошимин – Владивосток – Селятино', '381 000', '517 000')], grid=True, after=['В стоимость включены морской фрахт (если маршрут начинается во Вьетнаме), выгрузка в порту, платформа и железнодорожный тариф.'])
s.answer('ПЛ', contract=when('ПЛ'), sender_name=words('haiphongdemofurniture'), sender_inn=NO, sender_country=d('Вьетнам'), sender_address=words('sampleindustrial'), receiver_name=words('dachnymirtest|дачныймиртест'), receiver_country=d('Россия'), receiver_address=words('domodedovo|домодедово', 'sadovaya|садовая'), route=words('хайфон', 'владивосток', 'селятино'),
         destination=words('selyatino|селятино'), ready_from=d('03.12.2027'), ready_to=think('03.12.2027'), delivery_from=ANY, delivery_to=think('01.02.2028'), cargo=words('furniture|мебель'), gng=think('94016900'), tnved=d('9401690000'), origin=think('Вьетнам'), places=d('612'), net_kg=d('11940'), gross_kg=d(['13250.5', '13250,5', '13251']), containers=d('2'), tare_kg=NO, rate=d('505000'),
         service=words('505000', 'фрахт|тариф|платформ'))

# t: написаны 25.12.2026 после закрепления правил 0.9. Файлы приходят старым Word, RTF, .xls и письмами с вложениями, ответы выписаны до первого прогона.
# t1: письмо с вложенным бланком .doc, выбор отмечен галочками, чей контейнер решает ставку
s, me = Set('t1'), inn('990006060')
s.word('Заявка 88', ['ЗАЯВКА НА ПЕРЕВОЗКУ № 88 от 10.01.2028', 'Вид сообщения: ☐ внутреннее ☒ экспорт ☐ импорт ☐ транзит'], table=[
    ('Грузоотправитель', f'ООО «Липецкий Профиль Тест», ИНН {me}, КПП 990006006, 398000, г. Липецк, ул. Прокатная-Тестовая, 15'), ('Грузополучатель', 'ТОО «Астана Кровля Тест», БИН 990840000013, Республика Казахстан, г. Астана, ул. Кровельная-Тестовая, 9'),
    ('Станция отправления / назначения', 'Новолипецк / Сороковая'), ('Груз', 'Профилированный лист оцинкованный в пачках, ТН ВЭД 7210410000'), ('Тип контейнера', '☐ 20DC   ☒ 40HC   ☐ 45HC'), ('Состояние', '☐ порожний   ☒ гружёный'),
    ('Принадлежность контейнера', '☒ экспедитора   ☐ клиента'), ('Количество контейнеров', '3'), ('Количество мест', '36'), ('Масса нетто / брутто, кг', '77 040 / 77 760'), ('Дата готовности груза', '24.01.2028'), ('Срок доставки', 'не позднее 18.02.2028')], grid=True, old='doc')
s.mail('Заявка 88 на Астану', 'Елена Пробная <elena@profil-test.example>', '11.01.2028 09:20', """
Добрый день!

Направляю заявку № 88 во вложении, просим поставить контейнеры вовремя.

С уважением,
Елена Пробная
ООО «Липецкий Профиль Тест», тел. +7 000 000-00-00""", ['Заявка 88.doc'])
s.word('Договор МТ-204', contract('МТ', long=True), pdf=True)
s.word('Приложение 25', ['Приложение № 25 от 10.01.2028 к договору № МТ-204 от 18.05.2026', 'Новолипецк – Петропавловск – Сороковая, гружёные контейнеры, рублей за контейнер:'], table=[('Тип контейнера', 'Контейнер Экспедитора', 'Контейнер Клиента'), ('20DC', '128 000', '104 000'), ('40HC', '171 000', '139 000')], grid=True,
       after=['НДС 0%. Включены железнодорожный тариф и предоставление платформы.'])
s.answer('МТ', sender_name=words('липецкийпрофильтест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('липецк', 'прокатная'), receiver_name=words('астанакровлятест'), receiver_country=d('Казахстан'), receiver_address=words('астана', 'кровельная'), route=words('новолипецк', 'сороковая'), destination=words('сороковая|астана'),
         ready_from=d('24.01.2028'), ready_to=think('24.01.2028'), delivery_from=ANY, delivery_to=d('18.02.2028'), cargo=words('профилированный|профлист'), gng=think('72104100'), tnved=d('7210410000'), origin=think('Россия'), places=d('36'), net_kg=d('77040'), gross_kg=d('77760'), containers=d('3'), tare_kg=NO, rate=d('171000'),
         service=words('171000', 'тариф|платформ'))

# t2: письмо старым Word, вес одной коробки, контейнеры прописью, «до конца февраля» високосного года, приложение в RTF с тремя похожими станциями
s, me = Set('t2'), inn('990006161')
s.word('Письмо 14', ['Исх. № 14 от 17.01.2028', 'ООО «Наша Логистика Тест»', 'О перевозке пряжи', 'Уважаемые коллеги!', f'ООО «Ивановский Трикотаж Тест» (ИНН {me}, 153000, г. Иваново, ул. Ткацкая-Тестовая, 28) покупает хлопчатобумажную пряжу, код ТН ВЭД 5205 12 000 0, в Узбекистане и просит вас организовать её доставку до нашего склада.',
    'Пряжу отпускает СП ООО «Фергана Пряжа Тест»: Республика Узбекистан, г. Фергана, ул. Хлопковая-Тестовая, 3. Погрузка на станции Маргилан, выгрузка на станции Текстильный.', 'Отправка пойдёт двумя сорокафутовыми контейнерами повышенной вместимости, в каждый помещается 480 коробок. Одна коробка весит 45 кг нетто и 46,2 кг брутто.',
    'Груз будет готов 31 января 2028 года, в Иваново ждём его до конца февраля.', 'Директор Образцова Т. П.'], old='doc')
s.word('Договор СЭ-12', contract('СЭ'), pdf=True)
s.word('Приложение 9', ['Приложение № 9 от 14.01.2028', 'к договору транспортной экспедиции № СЭ-12 от 02.09.2026', 'Стоимость услуг Экспедитора за один контейнер 40 футов:', 'Маргилан – Текстильный 236 000 рублей;', 'Маргилан – Кунцево-2 229 000 рублей;', 'Маргилан – Силикатная 231 500 рублей.', 'НДС 0 процентов. Стоимость включает предоставление контейнера, тариф по всем дорогам следования и охрану в пути.'], old='rtf')
s.answer('СЭ', sender_name=words('ферганапряжатест'), sender_inn=NO, sender_country=d('Узбекистан'), sender_address=words('фергана', 'хлопковая'), receiver_name=words('ивановскийтрикотажтест'), receiver_country=think('Россия'), receiver_address=words('иваново', 'ткацкая'), route=words('маргилан', 'текстильный'), destination=words('иваново|текстильный'),
         ready_from=d('31.01.2028'), ready_to=think('31.01.2028'), delivery_from=ANY, delivery_to=think('29.02.2028'), cargo=words('пряжа|пряжу|пряжи'), gng=think('52051200'), tnved=d('5205120000'), origin=think('Узбекистан'), places=think('960'), net_kg=think('43200'), gross_kg=think('44352'), containers=d('2'), tare_kg=NO, rate=d('236000'),
         service=words('236000|включает', 'охран|тариф'))

# t3: Excel с перечнем контейнеров клиента, один зачёркнут, итогов нет, ставка зависит от того, чей контейнер
s, me = Set('t3'), inn('990006262')
nos, load = boxes(930000, 5), (24000, 24200, 24100, 23900, 24300)
s.excel('Заявка 31-ТР', [['Заявка № 31/ТР от 19.01.2028'], ['Клиент:', f'АО «Саткинский Огнеупор Тест», ИНН {me}'], ['Отправитель:', 'он же, 456910, Челябинская обл., г. Сатка, ул. Печная-Тестовая, 2'], ['Получатель:', 'АО «Бекабад Сталь Тест», Республика Узбекистан, г. Бекабад, ул. Сталеваров-Тестовая, 5'],
    ['Станция отправления:', 'Бердяуш'], ['Станция назначения:', 'Бекабад'], ['Груз:', 'кирпич огнеупорный, код 6902209900'], ['Погрузка:', '02.02.2028 – 04.02.2028'], [], ['№', 'Номер контейнера', 'Тип', 'Поддонов', 'Нетто, кг', 'Брутто, кг', 'Тара, кг'],
    *[[i + 1, n, '20DC', 20, x, x + 600, 2200] for i, (n, x) in enumerate(zip(nos, load))], [], ['Контейнеры наши (SOC). Третий не успеваем загрузить, вычеркнули.']], struck=[14])
lines, table = classic('ЗС')
s.word('Договор 05-2027-К', lines, table, grid=True)
s.word('Приложение 16', ['Приложение № 16 от 17.01.2028 к Договору № 05/2027-К от 12.02.2027', 'Маршрут: Бердяуш – Бекабад. Контейнер 20 футов, рублей за единицу:'], table=[('Условие', 'Ставка'), ('Контейнер Клиента, гружёный', '149 000'), ('Контейнер Экспедитора, гружёный', '188 000'), ('Возврат порожнего', '46 000')], grid=True, after=['Ставки без НДС (0%), в них входят платформа и железнодорожный тариф.'], pdf=True)
s.answer('ЗС', contract=when('ЗС'), sender_name=words('саткинскийогнеупортест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('сатка', 'печная'), receiver_name=words('бекабадстальтест'), receiver_country=d('Узбекистан'), receiver_address=words('бекабад', 'сталеваров'), route=words('бердяуш', 'бекабад'), destination=words('бекабад'),
         ready_from=d('02.02.2028'), ready_to=d('04.02.2028'), delivery_from=ANY, delivery_to=ANY, cargo=words('кирпич'), gng=think('69022099'), tnved=d('6902209900'), origin=think('Россия'), places=think('80'), net_kg=think('96400'), gross_kg=think('98800'), containers=think('4'), tare_kg=d('2200'), rate=d('149000'), service=words('149000', 'платформ|тариф'))

# t4: выгрузка чата WhatsApp, число контейнеров уточнили по ходу, упаковочный лист по-английски с итогом
s, me = Set('t4'), inn('990006363')
s.text('Чат WhatsApp.txt', f"""
[14.01.2028, 10:02:11] Марина ВелоТест: Добрый день! Едет партия велосипедов из Тяньцзиня в Казань, возьмётесь?
[14.01.2028, 10:05:40] Логистика: Да, сколько контейнеров и когда готово?
[14.01.2028, 10:09:03] Марина ВелоТест: сначала думали один, но по упаковочному вышло два 40HC
[14.01.2028, 10:09:30] Марина ВелоТест: забирать с завода можно 29 и 30 января
[14.01.2028, 10:15:52] Логистика: На кого оформляем?
[14.01.2028, 10:21:17] Марина ВелоТест: Получатель ООО «Казань Вело Тест», ИНН {me}, 420000, Казань, ул. Спортивная-Тестовая, 30
[14.01.2028, 10:22:08] Марина ВелоТест: Крайний срок у нас 10 марта, потом начинается сезон
[14.01.2028, 10:40:00] Логистика: Приняли. Повезём Тяньцзинь – Эрлянь – Лагерная
""")
s.word('Packing list TJ-28-07', ['PACKING LIST No. TJ-28-07', 'Date: 13 Jan 2028', 'Shipper: Tianjin Demo Cycle Co., Ltd., 18 Sample Wheel Road, Wuqing District, Tianjin, P.R. China', 'Buyer: OOO Kazan Velo Test', 'Country of origin: China'], table=[('No.', 'Description', 'HS code', 'Cartons', 'Pcs', 'N.W. (kg)', 'G.W. (kg)'),
    ('1', 'Mountain bicycles 26"', '8712003000', '420', '420', '6 300', '7 140'), ('2', 'City bicycles 28"', '8712003000', '310', '310', '4 805', '5 425'), ('3', 'Kids bicycles 16"', '8712003000', '275', '550', '4 950', '5 500'), ('TOTAL', '', '', '1 005', '1 280', '16 055', '18 065')], grid=True, pdf=True)
s.word('Договор ТЛ-2027-31', contract('ТЛ', long=True), pdf=True)
s.word('Приложение 6', ['Приложение № 6 от 12.01.2028 к договору транспортной экспедиции № ТЛ-2027-31 от 18.06.2027', 'Ставки на первый квартал 2028 года, маршрут Тяньцзинь – Эрлянь – Лагерная: 389 000 рублей за контейнер 40HC, 268 000 рублей за контейнер 20DC. Маршрут Тяньцзинь – Маньчжурия – Лагерная: 402 000 рублей за контейнер 40HC, 279 000 рублей за контейнер 20DC.', 'НДС 0%. Ставки включают контейнер, тариф по трём странам и перегруз на границе.'])
s.answer('ТЛ', sender_name=words('tianjindemocycle'), sender_inn=NO, sender_country=d('Китай'), sender_address=words('samplewheel'), receiver_name=words('казаньвелотест|kazanvelotest'), receiver_country=think('Россия'), receiver_address=words('казань', 'спортивная'), route=words('тяньцзинь', 'лагерная'), destination=words('казань|лагерная'),
         ready_from=d('29.01.2028'), ready_to=d('30.01.2028'), delivery_from=ANY, delivery_to=d('10.03.2028'), cargo=words('велосипед|bicycles'), gng=think('87120030'), tnved=d('8712003000'), origin=d('Китай'), places=d('1005'), net_kg=d('16055'), gross_kg=d('18065'), containers=d('2'), tare_kg=NO, rate=d('389000'), service=words('389000', 'тариф|контейнер'))

# t5: заказ из 1С старым .xls, вес на все контейнеры в тоннах, цена для клиента рядом, договор на двух языках
s = Set('t5')
s.excel('Заказ НЛ-000734', [['Заказ клиента НЛ-000734 от 20.01.2028 15:42:10'], ['Организация', 'ООО «Наша Логистика Тест»'], ['Клиент', 'ТОО «Тобол Агро Тест»'], ['БИН клиента', '990940000016'], ['Грузоотправитель', 'ТОО «Тобол Агро Тест», Костанайская обл., г. Рудный, ул. Элеваторная-Тестовая, 8'],
    ['Грузополучатель', "Xi'an Demo Oil Mill Co., Ltd, 40 Sample Grain Road, Xi'an, Shaanxi, China"], ['Маршрут', 'Железорудная – Алтынколь – Сиань'], ['Номенклатура', 'Семена льна масличного'], ['Код ТН ВЭД', '1204009000'], ['Количество контейнеров', 6], ['Тип контейнеров', '20DC'], ['Вес брутто на все контейнеры, т', 150.9],
    ['Вес нетто на все контейнеры, т', 150], ['Мест (мешки по 50 кг)', 3000], ['Начало погрузки', '07.02.2028'], ['Окончание погрузки', '09.02.2028'], ['Цена для клиента, руб. за контейнер', 265000], ['Комментарий', 'Экспедитор ЕвразияРейл, контейнеры его']], old='xls')
s.word('Договор ЕРТ-118', *bilingual('ЕР', OURS, 'Our Logistics Test LLC'), pdf=True)
s.word('Приложение 12 к ЕРТ-118', ['Приложение № 12 от 18.01.2028 к договору № ЕРТ-118/27 от 03.03.2027', 'Железорудная – Алтынколь – Сиань: 20DC 212 000 рублей, 40HC 301 000 рублей.', 'Железорудная – Достык – Сиань: 20DC 219 000 рублей, 40HC 309 000 рублей.', 'Ставки за контейнер, НДС 0%, включают контейнер Экспедитора, платформу и тариф до станции назначения.'], old='doc')
s.answer('ЕР', contract=when('ЕР'), registry_number=NO, sender_name=words('тоболагротест'), sender_inn=ANY, sender_country=think('Казахстан'), sender_address=words('рудный', 'элеваторная'), receiver_name=words('xiandemooilmill'), receiver_country=d('Китай'), receiver_address=words('samplegrain'), route=words('железорудная', 'алтынколь', 'сиань'),
         destination=words('сиань|xian'), ready_from=d('07.02.2028'), ready_to=d('09.02.2028'), delivery_from=ANY, delivery_to=ANY, cargo=words('льна|лен'), gng=think('12040090'), tnved=d('1204009000'), origin=think('Казахстан'), places=d('3000'), net_kg=d('150000'), gross_kg=d('150900'), containers=d('6'), tare_kg=NO, rate=d('212000'),
         service=words('212000', 'платформ|тариф'))

# t6: письмо на бланке в RTF, число контейнеров надо посчитать по рулонам, конец погрузки и срок доставки тоже
s, me = Set('t6'), inn('990006464')
s.word('Письмо Кондопога', ['АО «Кондопога Бумага Тест»', f'ИНН {me}, 186200, Республика Карелия, г. Кондопога, ул. Промышленная-Тестовая, 2', 'Исх. 41-С от 26.01.2028', 'Просим принять к перевозке бумагу газетную в рулонах (ТН ВЭД 4801000000) в адрес ООО «Баку Принт Тест», Азербайджан, г. Баку, ул. Типографская-Тестовая, 17.', 'Всего 90 рулонов, в один сорокафутовый контейнер грузим 18 рулонов. Масса рулона 1 150 кг нетто, 1 165 кг брутто.',
    'Начало погрузки 15 февраля 2028 г., на неё уйдёт три дня. Срок доставки 20 календарных дней с последнего дня погрузки.', 'Станция отправления Кондопога, станция назначения Кишлы.', 'Начальник сбыта Примерный Л. Д.'], old='rtf')
s.word('Договор 88-ТЭО-27', *modern('СИ', pages=1))
s.word('Приложение 3', ['Приложение № 3 от 24.01.2028 к договору № 88/ТЭО-27 от 05.07.2027'], table=[('Маршрут', '20 футов', '40 футов'), ('Кондопога – Самур – Кишлы', '163 000', '244 000'), ('Кондопога – Самур – Баладжары', '165 000', '247 500')], grid=True, pdf=True, after=['Ставки в рублях за контейнер, НДС 0%, с тарифом, платформой и контейнером Экспедитора.'])
s.answer('СИ', contract=when('СИ'), sender_name=words('кондопогабумагатест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('кондопога', 'промышленная'), receiver_name=words('бакупринттест'), receiver_country=d('Азербайджан'), receiver_address=words('баку', 'типографская'), route=words('кондопога', 'кишлы'), destination=words('кишлы|баку'),
         ready_from=d('15.02.2028'), ready_to=think('17.02.2028'), delivery_from=ANY, delivery_to=think('08.03.2028'), cargo=words('бумага|бумагу'), gng=think('48010000'), tnved=d('4801000000'), origin=think('Россия'), places=d('90'), net_kg=think('103500'), gross_kg=think('104850'), containers=think('5'), tare_kg=NO, rate=d('244000'),
         service=words('244000', 'тариф|платформ'))

# t7: порожние контейнеры, два письма без вложений, ставка порожняка среди других
s, me = Set('t7'), inn('990006565')
s.mail('Вернуть порожняк', 'ООО «Казань Терминал Тест» <stock@terminal-test.example>', '31.01.2028 16:05', f"""
Добрый день!

Нужно вернуть порожняк собственнику: 14 контейнеров 40HC стоят у нас на терминале в Казани, станция Лагерная. Владелец China Demo Box Leasing.
Сдать их надо в депо Shanghai Demo Container Yard Co., Ltd, 300 Sample Yangshan Road, Shanghai, станция Янпу.
Отправителем ставьте нас: ООО «Казань Терминал Тест», ИНН {me}, 420000, г. Казань, ул. Портовая-Тестовая, 12.
Вывоз с 14 по 18 февраля. Вес пустого контейнера 3 860 кг.

Диспетчер Пробный Илья""")
s.mail('Re Ставки на Янпу', 'АО «Западно-Сибирский Контейнер Тест» <rates@zsk-test.example>', '01.02.2028 11:30', """
Коллеги, добрый день!

По запросу Лагерная – Забайкальск – Янпу:
порожний 40HC 58 900 руб.
порожний 20DC 41 200 руб.
гружёный 40HC 214 000 руб.
Платформа и тариф включены, НДС 0%, действует до 31.03.2028.""")
lines, table = classic('ЗС')
s.word('Договор 05-2027-К', lines, table, pdf=True, grid=True)
s.answer('ЗС', contract=when('ЗС'), sender_name=words('казаньтерминалтест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('казань', 'портовая'), receiver_name=words('shanghaidemocontainer'), receiver_country=think('Китай'), receiver_address=words('sampleyangshan'), route=words('лагерная', 'янпу'), destination=words('янпу|шанхай|shanghai'),
         ready_from=d('14.02.2028'), ready_to=d('18.02.2028'), delivery_from=ANY, delivery_to=ANY, cargo=words('порожн'), gng=ANY, tnved=ANY, origin=ANY, empty=d('Да'), places=think('14'), net_kg=think('54040'), gross_kg=think('54040'), containers=d('14'), tare_kg=d('3860'), rate=d('58900'), service=words('58900', 'платформ|тариф'))

# t8: переписка в одном письме: сверху поправка числа контейнеров и получателя, внизу первая заявка
s, me = Set('t8'), inn('990006666')
s.mail('RE Заявка на стекло', 'Ольга Пробная <olga@steklo-test.example>', '25.01.2028 10:12', f"""
Коллеги, добрый день.
Завод подтвердил только четыре контейнера, пятый поедет в марте отдельно. И получатель теперь другой: ОсОО «Ош Стекло Тест», Кыргызская Республика, г. Ош, ул. Стекольная-Тестовая, 4, станция Ош-1. Остальное без изменений.
Ольга

> От: Ольга Пробная
> Отправлено: 20 января 2028 г. 11:05
> Тема: Заявка на стекло
>
> Добрый день! Прошу принять заявку: стекло листовое полированное (ТН ВЭД 7005293500), 5 контейнеров 20 футов.
> Отправитель АО «Саратовское Стекло Тест», ИНН {me}, 410000, г. Саратов, пр. Стекольщиков-Тестовый, 1.
> Получатель ОсОО «Бишкек Витраж Тест», г. Бишкек, ул. Чуйская-Тестовая, 90, станция Аламедин.
> В каждом контейнере 18 ящиков, 21 600 кг нетто, 22 500 кг брутто.
> Погрузка 7 февраля на станции Саратов-2, доставить до 3 марта.""")
s.word('Договор ТЭО-27-045', *modern('ТМ', pages=2), old='doc')
s.word('Приложение 17', ['Приложение № 17 от 19.01.2028 к договору транспортной экспедиции № ТЭО-27/045 от 14.04.2027', 'Саратов-2 – Озинки – Аламедин, 20 футов: 127 000 рублей.', 'Саратов-2 – Озинки – Ош-1, 20 футов: 139 000 рублей.', 'За один гружёный контейнер, НДС 0%. В стоимости железнодорожный тариф, платформа, контейнер Экспедитора.'], pdf=True)
s.answer('ТМ', contract=when('ТМ'), sender_name=words('саратовскоестеклотест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('саратов', 'стекольщиков'), receiver_name=words('ошстеклотест', net=('бишкек',)), receiver_country=d(['Кыргызстан', 'Киргизия', 'Кыргызская Республика']), receiver_address=words('ош', 'стекольная', net=('чуйская',)),
         route=words('саратов', 'ош', net=('аламедин',)), destination=words('ош'), ready_from=d('07.02.2028'), ready_to=think('07.02.2028'), delivery_from=ANY, delivery_to=d('03.03.2028'), cargo=words('стекло'), gng=think('70052935'), tnved=d('7005293500'), origin=think('Россия'), places=think('72'), net_kg=think('86400'), gross_kg=think('90000'),
         containers=d('4'), tare_kg=NO, rate=d('139000'), service=words('139000', 'тариф|платформ'))

# t9: повторить прошлое поручение по его номеру, но получатель другой и контейнеров меньше
s = Set('t9')
PLY = dict(sender_name='АО «Парфинская Фанера Тест», ' + 'ИНН ' + inn('990006767'), sender_inn=inn('990006767'), sender_country='Россия', sender_address='175130, Новгородская обл., рп. Парфино, ул. Фанерная-Тестовая, 6', cargo='Фанера берёзовая', gng='44123300', tnved='4412330000', origin='Россия', route='Парфино – Озинки – Алматы-1', destination='ст. Алматы-1',
           receiver_name='ТОО «Алма Мебель Тест», БИН 990350000011', receiver_country='Казахстан', receiver_address='050000, г. Алматы, ул. Сатпаева-Тестовая, 77', rate='163000', service='163 000 рублей за контейнер 40 футов, НДС 0%, включая платформу и железнодорожный тариф')
s.word('Письмо 9-02', ['Исх. № 9/02 от 02.02.2028', 'ООО «Наша Логистика Тест»', 'Просим повторить перевозку фанеры по поручению № 71: груз, упаковка и загрузка контейнера прежние.', 'Получатель на этот раз другой: ТОО «Жетысу Паркет Тест», БИН 990450000014, г. Алматы, ул. Толе би-Тестовая, 301.', 'Контейнеров нужно два вместо трёх. Погрузка 21 февраля 2028 года, доставка до 13 марта.', 'АО «Парфинская Фанера Тест», отдел сбыта'], old='doc')
memory = [order('ТМ', '45', '14.12.2027', **FLOUR, ready_from='20.12.2027', ready_to='21.12.2027', delivery_from='10.01.2028', delivery_to='12.01.2028', containers='4', places='1920', net_kg='96000', gross_kg='96480', tare_kg='2250'),
          order('ПЛ', '71', '20.12.2027', **PLY, ready_from='27.12.2027', ready_to='28.12.2027', delivery_from='', delivery_to='25.01.2028', containers='3', places='54', net_kg='64800', gross_kg='65610', tare_kg='3900')]
s.answer('ПЛ', memory, number=past('72'), sender_name=words('парфинскаяфанератест'), sender_inn=past(inn('990006767')), sender_country=past('Россия'), sender_address=words('парфино', 'фанерная', k='память'), receiver_name=words('жетысупаркеттест', net=('алмамебель',)), receiver_country=think('Казахстан'), receiver_address=words('толеби', net=('сатпаева',)),
         route=words('парфино', 'алматы', k='память'), destination=words('алматы', k='память'), ready_from=d('21.02.2028'), ready_to=think('21.02.2028'), delivery_from=ANY, delivery_to=d('13.03.2028'), cargo=words('фанера|фанеры'), gng=past('44123300'), tnved=past('4412330000'), origin=past('Россия'), places=past('36'), net_kg=past('43200'),
         gross_kg=past('43740'), containers=d('2'), tare_kg=ANY, rate=past('163000'), service=words('163000', k='память'))

# t10: бланк на казахском и русском, экспорт через порт, ставка с морским фрахтом и без него
s = Set('t10')
s.word('Өтінім 15', ['ӨТІНІМ / ЗАЯВКА № 15', '28.01.2028'], table=[('Жүк жөнелтуші / Грузоотправитель', 'ТОО «Аксу Сплав Тест», БИН 990550000017, Павлодарская обл., г. Аксу, ул. Заводская-Тестовая, 60'), ('Жүк алушы / Грузополучатель', 'Busan Demo Alloys Co., Ltd, 21 Sample Pier Road, Busan, Republic of Korea'),
    ('Жөнелту бекеті / Станция отправления', 'Аксу I'), ('Межелі бекет / Пункт назначения', 'порт Пусан'), ('Өткел / Порт перевалки', 'Находка-Восточная'), ('Жүктің атауы / Наименование груза', 'Ферросилиций в биг-бэгах'), ('СЭҚ ТН коды / Код ТН ВЭД', '7202210000'), ('Орын саны / Количество мест', '105'),
    ('Таза салмағы / Вес нетто, т', '105'), ('Жалпы салмағы / Вес брутто, т', '105,63'), ('Контейнер саны, түрі / Количество и тип контейнеров', '5 х 20DC'), ('Жүктеу күні / Дата погрузки', '16.02.2028'), ('Жеткізу мерзімі / Срок доставки', '31.03.2028')], grid=True, pdf=True)
lines, table = classic('ПЛ')
s.word('Договор 117-ТЭО', lines, table, pdf=True, grid=True)
s.word('Приложение 15', ['Приложение № 15 от 24.01.2028 к Договору № 117-ТЭО/2027 от 25.01.2027', '1. Аксу I – Находка-Восточная, без морского фрахта: 198 000 рублей за контейнер 20 футов.', '2. Аксу I – Находка-Восточная – порт Пусан, с морским фрахтом: 331 000 рублей за контейнер 20 футов.', 'НДС 0%. В обе ставки входят контейнер, платформа, тариф и выгрузка в порту.'])
s.answer('ПЛ', contract=when('ПЛ'), sender_name=words('аксусплавтест'), sender_inn=ANY, sender_country=think('Казахстан'), sender_address=words('аксу', 'заводская'), receiver_name=words('busandemoalloys'), receiver_country=d(['Республика Корея', 'Южная Корея', 'Корея']), receiver_address=words('samplepier'), route=words('аксу', 'находка', 'пусан'),
         destination=words('пусан|busan'), ready_from=d('16.02.2028'), ready_to=think('16.02.2028'), delivery_from=ANY, delivery_to=d('31.03.2028'), cargo=words('ферросилиций'), gng=think('72022100'), tnved=d('7202210000'), origin=think('Казахстан'), places=d('105'), net_kg=d('105000'), gross_kg=d('105630'), containers=d('5'), tare_kg=NO,
         rate=d('331000'), service=words('331000', 'фрахт|тариф'))

# t11: скан накладной СМГС на один контейнер и счёт поставщика, в накладной только масса брутто
s, me = Set('t11'), inn('990006868')
s.word('Накладная СМГС', ['Накладная СМГС / 国际货协运单 № 28001177'], table=[('1 Отправитель / 发货人', 'Zibo Demo Pump Co., Ltd, 9 Sample Foundry Street, Zibo, Shandong, China'), ('2 Станция отправления / 发站', 'Цзыбо'), ('4 Получатель / 收货人', f'ООО «Уфа Насос Тест», ИНН {me}, 450000, г. Уфа, ул. Гидравлическая-Тестовая, 11'), ('5 Станция назначения / 到站', 'Черниковка-Восточная'),
    ('6 Пограничные станции переходов', 'Алашанькоу / Достык'), ('15 Наименование груза / 货物名称', f'Насосы центробежные, HS 841370, контейнер {box(940100)}, 1 х 40HC'), ('16 Род упаковки', 'ящики деревянные'), ('17 Количество мест / 件数', '46'), ('18 Масса, кг / 重量', '19 320'), ('26 Дата заключения договора перевозки', '14.02.2028')], scan=True, grid=True)
s.word('Invoice ZB-0211', ['COMMERCIAL INVOICE No. ZB-0211', 'Date: 2028-02-11', 'Seller: Zibo Demo Pump Co., Ltd', 'Buyer: OOO Ufa Nasos Test', 'Terms: FCA Zibo'], table=[('Goods', 'HS code', 'Qty, pcs', 'Net weight, kg', 'Amount, CNY'), ('Centrifugal pumps', '8413708100', '92', '17 940', '644 000.00')], grid=True, after=['Country of origin: China'])
s.word('Договор МТ-204', contract('МТ'), pdf=True)
s.word('Приложение 27', ['Приложение № 27 от 07.02.2028 к договору № МТ-204 от 18.05.2026', 'Цзыбо – Достык – Черниковка-Восточная: 276 000 рублей за контейнер 40HC, НДС 0%. В ставке платформа, тариф, перегруз на станции Достык.', 'Цзыбо – Достык – Дёма: 274 500 рублей за контейнер 40HC, НДС 0%.'], old='doc')
s.answer('МТ', sender_name=words('zibodemopump'), sender_inn=NO, sender_country=d('Китай'), sender_address=words('samplefoundry'), receiver_name=words('уфанасостест'), receiver_country=think('Россия'), receiver_address=words('уфа', 'гидравлическая'), route=words('цзыбо', 'черниковка'), destination=words('уфа|черниковка'), ready_from=ANY, ready_to=ANY, delivery_from=ANY,
         delivery_to=ANY, cargo=words('насос|pumps'), gng=think('84137081'), tnved=d('8413708100'), origin=d('Китай'), places=d('46'), net_kg=d('17940'), gross_kg=d('19320'), containers=d('1'), tare_kg=NO, rate=d('276000'), service=words('276000', 'платформа|тариф'))

# t12: письмо поставщика по-английски, опасный груз, даты в китайском порядке, вес паллеты, ставка для 9 класса отдельной строкой
s = Set('t12')
s.mail('Shipment of batteries', 'Ningde Demo Energy <sales@demo-energy.example>', '09.02.2028 05:44', """
Dear partners,

Please arrange transport of our lithium-ion batteries to Almaty.
Shipper: Ningde Demo Energy Tech Co., Ltd, No. 2 Sample Xingang Road, Ningde, Fujian, China
Consignee: LLP "Almaty Solar Test", BIN 990650000010, 15 Demo Tole Bi street, Almaty, Kazakhstan
Commodity: lithium-ion batteries, HS code 8507600000, UN 3480, Class 9
Volume: 2 x 20DC, 10 pallets in each container
One pallet: net 1,020 kg, gross 1,080 kg
Cargo ready date: 2028-02-18
Latest arrival: 2028-04-05
Transport temperature must stay between +5 and +25 C.

Best regards,
Lin""")
s.word('Договор ВК-77', contract('ВК'), pdf=True)
s.word('Приложение 8', ['Приложение № 8 от 08.02.2028 к договору № ВК-77 от 10.11.2026', 'Маршрут Сямынь – Алтынколь – Алматы-1, контейнер 20 футов.', 'Обычный груз: 312 000 рублей за контейнер. Опасный груз 9 класса: 358 000 рублей за контейнер.', 'НДС 0%, включены контейнер, платформа, тариф, для опасного груза ещё согласование перевозки.'], old='rtf')
s.answer('ВК', sender_name=words('ningdedemoenergy'), sender_inn=NO, sender_country=d('Китай'), sender_address=words('samplexingang'), receiver_name=words('almatysolartest'), receiver_country=d('Казахстан'), receiver_address=words('almaty|алматы', 'tolebi|толеби'), route=words('сямынь', 'алматы'), destination=words('алматы|almaty'), ready_from=d('18.02.2028'), ready_to=think('18.02.2028'),
         delivery_from=ANY, delivery_to=d('05.04.2028'), cargo=words('batteries|аккумулятор|батаре'), gng=think('85076000'), tnved=d('8507600000'), origin=think('Китай'), places=think('20'), net_kg=think('20400'), gross_kg=think('21600'), containers=d('2'), tare_kg=NO, rate=d('358000'), service=words('358000', 'платформа|тариф'))

# s: написаны 25.12.2026 после закрепления правил 0.9.1, ответы выписаны до первого прогона.
# s1: экспорт, три товара с итогом, адрес погрузки он же адрес отправителя, ставка зависит от веса груза, високосный год
s, me = Set('s1'), inn('990007070')
s.word('Заявка 5-ЭК', ['ЗАЯВКА № 5-ЭК от 11.02.2028', f'ООО «Дубрава Мебель Тест», ИНН {me}, просит организовать перевозку своей продукции покупателю в Казахстан.', 'Покупатель и грузополучатель: ТОО «Караганда Интерьер Тест», БИН 991240000017, г. Караганда, пр. Мебельщиков-Тестовый, 46.',
                       'Адрес погрузки и он же адрес отправителя: 432000, г. Ульяновск, ул. Столярная-Тестовая, 18.'], table=[('Товар', 'Код ТН ВЭД', 'Упаковок', 'Нетто, кг', 'Брутто, кг'),
    ('Гарнитуры кухонные', '9403409000', '310', '6 200', '6 820'), ('Столы кухонные', '9403409000', '240', '5 760', '6 240'), ('Тумбы кухонные', '9403409000', '205', '3 280', '3 690'), ('Всего', '', '755', '15 240', '16 750')], grid=True,
       after=['Отгружаем одним контейнером 40HC. Погрузка 28 и 29 февраля.', 'Станции: Ульяновск-3 – Караганда-Сортировочная.'])
s.word('Договор МТ-204', contract('МТ', long=True), pdf=True)
s.word('Приложение 26', ['Приложение № 26 от 07.02.2028 к договору № МТ-204 от 18.05.2026', 'Маршрут Ульяновск-3 – Петропавловск – Караганда-Сортировочная, контейнер 40 футов.'], table=[('Вес груза в контейнере', 'Ставка за контейнер, рублей'), ('до 18 тонн', '112 500'), ('свыше 18 тонн', '127 000')], grid=True,
       after=['В ставку входят железнодорожный тариф, предоставление контейнера и платформы. НДС 0%.'])
s.answer('МТ', sender_name=words('дубравамебельтест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('ульяновск', 'столярная'), receiver_name=words('карагандаинтерьертест'), receiver_country=d('Казахстан'), receiver_address=words('караганда', 'мебельщиков'), route=words('ульяновск', 'караганда'), destination=words('караганда'),
         ready_from=think('28.02.2028'), ready_to=think('29.02.2028'), delivery_from=ANY, delivery_to=ANY, cargo=words('кухонн'), gng=think('94034090'), tnved=d('9403409000'), origin=think('Россия'), places=d('755'), net_kg=d('15240'), gross_kg=d('16750'), containers=d('1'), tare_kg=NO, rate=d('112500'), service=words('112500', 'тариф|платформ'))

# s2: импорт, письмо клиента и проформа с ценами в долларах, получатель «мы сами», похожая станция отправления в тарифе
s, me = Set('s2'), inn('990007171')
s.text('Письмо.txt', f"""
От: ООО «Лампа Юга Тест»
Дата: 16.02.2028
Здравствуйте! Забираем у поставщика настольные лампы, инвойс прикладываем. Груз уйдёт двумя контейнерами 40HC, завод отдаст его 6–8 марта.
Везите до станции Краснодар-Сортировочный, получатель мы сами: ИНН {me}, 350000, г. Краснодар, ул. Фонарная-Тестовая, 52. Ждём не позже 25 апреля.""")
s.excel('Proforma invoice ZS-208', [['PROFORMA INVOICE No. ZS-208 / 14 Feb 2028'], ['Seller', 'Zhongshan Demo Lighting Co., Ltd'], ['Address', '205 Sample Lantern Road, Zhongshan, Guangdong, China'], ['Buyer', 'OOO "Lampa Yuga Test"'], ['Item', 'HS code', 'Q-ty, pcs', 'Cartons', 'N.W., kg', 'G.W., kg', 'Unit price, USD', 'Amount, USD'],
    ['Table lamp TL-1', '9405210000', 12000, 1000, 9600, 11300, 3.4, 40800], ['Table lamp TL-5', '9405210000', 8400, 700, 7560, 8820, 4.1, 34440], ['Total', '', 20400, 1700, 17160, 20120, '', 75240], ['Origin: China']])
s.word('Договор ВК-77', contract('ВК'))
s.word('Приложение 14', ['Приложение № 14 от 10.02.2028 к договору № ВК-77 от 10.11.2026', 'Ставки за один контейнер, рублей, НДС 0%:'], table=[('Маршрут', '20DC', '40HC'), ('Чжуншань – Алтынколь – Краснодар-Сортировочный', '265 000', '388 500'), ('Шэньчжэнь – Алтынколь – Краснодар-Сортировочный', '259 000', '381 000')], grid=True, pdf=True,
       after=['Включены тариф по Китаю, Казахстану и России, контейнер и платформа.'])
s.answer('ВК', sender_name=words('zhongshandemolighting'), sender_inn=NO, sender_country=d('Китай'), sender_address=words('samplelantern'), receiver_name=words('лампаюгатест|lampayugatest'), receiver_country=think('Россия'), receiver_address=words('краснодар', 'фонарная'), route=words('чжуншань', 'краснодар'), destination=words('краснодар'),
         ready_from=think('06.03.2028'), ready_to=think('08.03.2028'), delivery_from=ANY, delivery_to=think('25.04.2028'), cargo=words('ламп|lamp'), gng=think('94052100'), tnved=d('9405210000'), origin=d('Китай'), places=d('1700'), net_kg=d('17160'), gross_kg=d('20120'), containers=d('2'), tare_kg=NO, rate=d('388500'), service=words('388500', 'тариф|платформ'))

# s3: порожние собственнику, число контейнеров словами, тара в тоннах, четыре похожие ставки
s, me = Set('s3'), inn('990007272')
s.word('Письмо о порожних', ['Дата: 21.02.2028', 'Тема: отправка порожнего парка', f'ООО «Новосибирск Порожний Парк Тест» (ИНН {me}, 630000, г. Новосибирск, ул. Толмачёвская-Тестовая, 71) просит отправить собственнику его порожние контейнеры 20 футов в количестве двадцати четырёх штук.',
                             'Собственник и получатель: Dalian Demo Container Leasing Co., Ltd, 8 Sample Quay, Dalian, China.', 'Тара одного контейнера 2,25 тонны. Отправка со станции Клещиха в период с 3 по 7 марта, станция назначения Далянь, переход Забайкальск.'])
s.word('Договор СЭ-12', contract('СЭ', long=True), pdf=True)
s.word('Приложение 10', ['Приложение № 10 от 15.02.2028 к договору № СЭ-12 от 02.09.2026', 'Ставки Экспедитора, рублей за контейнер:'], table=[('Маршрут', 'Гружёный 20DC', 'Порожний 20DC', 'Порожний 40HC'), ('Клещиха – Забайкальск – Далянь', '139 000', '38 400', '55 900'), ('Клещиха – Гродеково – Далянь', '145 000', '41 200', '58 300')], grid=True,
       after=['В ставку входит железнодорожный тариф и предоставление платформы.'])
s.answer('СЭ', sender_name=words('новосибирскпорожнийпарктест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('новосибирск', 'толмачевская'), receiver_name=words('daliandemocontainerleasing'), receiver_country=d('Китай'), receiver_address=words('samplequay'), route=words('клещиха', 'забайкальск', 'далянь'), destination=words('далянь|dalian'),
         ready_from=think('03.03.2028'), ready_to=think('07.03.2028'), delivery_from=ANY, delivery_to=ANY, cargo=words('порожн'), gng=ANY, tnved=ANY, origin=ANY, empty=d('Да'), places=think('24'), net_kg=think('54000'), gross_kg=think('54000'), containers=d('24'), tare_kg=think('2250'), rate=d('38400'), service=words('38400|порожн', 'тариф|платформ'))

# s4: транзит через Казахстан, заказ по-английски, вес и места по контейнерам без итога, договор на двух языках
s, me = Set('s4'), inn('990007373')
s.word('Transport order', ['TRANSPORT ORDER No. TO-2028-0222', 'Date: 22 February 2028', 'To: Our Logistics Test LLC', "Shipper: Xi'an Demo Auto Parts Co., Ltd, 300 Sample Motor Road, Xi'an, Shaanxi, China", f'Consignee: OOO "Avtodetal Tver Test", INN {me}, 170000, Tver, Motornaya-Test str. 25, Russia',
                           'Goods: car brake discs, HS code 8708309109', 'Containers: 4 x 20DC, numbers and weights are in the attached list', "Rail route: Xi'an - Altynkol - Elektrougli", 'Cargo pick-up: 10 March 2028', 'Required arrival: not later than 20 April 2028'], pdf=True)
s.excel('Container list', [['Container No.', 'Pallets', 'Net, kg', 'Gross, kg', 'Tare, kg'], *[[n, *x, 2180] for n, x in zip(boxes(960000, 4), ((18, 19800, 20340), (18, 19650, 20190), (17, 18900, 19410), (17, 18870, 19380)))]])
s.word('Договор ЕРТ-118', *bilingual('ЕР', OURS, 'Our Logistics Test LLC'), pdf=True)
s.word('Приложение 14 к ЕРТ-118', ['Приложение № 14 от 18.02.2028 к договору № ЕРТ-118/27 от 03.03.2027', 'Сиань – Алтынколь – Электроугли, транзит через Казахстан: 20DC 246 500 рублей, 40HC 352 000 рублей за контейнер.', 'Сиань – Эрлянь – Электроугли, транзит через Монголию: 20DC 251 000 рублей, 40HC 361 000 рублей за контейнер.', 'НДС 0%, включены тариф и платформа.'])
s.answer('ЕР', contract=when('ЕР'), registry_number=NO, sender_name=words('xiandemoautoparts'), sender_inn=NO, sender_country=d('Китай'), sender_address=words('samplemotor'), receiver_name=words('avtodetaltvertest'), receiver_country=d('Россия'), receiver_address=words('tver|тверь', 'motornaya|моторная'), route=words('сиань', 'алтынколь', 'электроугли'),
         destination=words('tver|тверь|электроугли|elektrougli'), ready_from=d('10.03.2028'), ready_to=think('10.03.2028'), delivery_from=ANY, delivery_to=d('20.04.2028'), cargo=words('brakediscs|тормозн'), gng=think('87083091'), tnved=d('8708309109'), origin=think('Китай'), places=think('70'), net_kg=think('77220'), gross_kg=think('79320'), containers=d('4'), tare_kg=d('2180'),
         rate=d('246500'), service=words('246500', 'тариф|платформ'))

# s5: заявка сканом, реквизиты отдельными строками
s, me = Set('s5'), inn('990007474')
s.word('Заявка 12-02', ['ЗАЯВКА № 12/02 от 24.02.2028 на перевозку груза в контейнерах'], table=[('Грузоотправитель', f'АО «Нижнекамский Каучук Тест», ИНН {me}'), ('Адрес отправителя', '423570, г. Нижнекамск, ул. Каучуковая-Тестовая, 1'), ('Грузополучатель', 'Guangzhou Demo Rubber Co., Ltd'), ('Адрес получателя', '27 Sample Latex Road, Guangzhou, China'),
    ('Груз', 'Каучук синтетический изопреновый'), ('Код ТН ВЭД', '4002600000'), ('Контейнеры', '3 х 40HC'), ('Количество мест', '54 паллеты'), ('Вес нетто, кг', '75 600'), ('Вес брутто, кг', '77 760'), ('Станция отправления', 'Нижнекамск'), ('Станция назначения', 'Гуанчжоу'), ('Погранпереход', 'Забайкальск'), ('Дата погрузки', '13.03.2028 - 15.03.2028')], grid=True, scan=True)
s.word('Договор 88-ТЭО-27', *modern('СИ', pages=1))
s.word('Приложение 5', ['Приложение № 5 от 21.02.2028 к договору № 88/ТЭО-27 от 05.07.2027'], table=[('Маршрут', '20 футов', '40 футов'), ('Нижнекамск – Забайкальск – Гуанчжоу', '133 000', '189 500'), ('Нижнекамск – Достык – Гуанчжоу', '129 000', '184 000')], grid=True, pdf=True, after=['Ставки в рублях за контейнер, с тарифом, контейнером Экспедитора и платформой.'])
s.answer('СИ', contract=when('СИ'), sender_name=words('нижнекамскийкаучуктест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('нижнекамск', 'каучуковая'), receiver_name=words('guangzhoudemorubber'), receiver_country=d('Китай'), receiver_address=words('samplelatex'), route=words('нижнекамск', 'забайкальск', 'гуанчжоу'), destination=words('гуанчжоу|guangzhou'),
         ready_from=d('13.03.2028'), ready_to=d('15.03.2028'), delivery_from=ANY, delivery_to=ANY, cargo=words('каучук'), gng=think('40026000'), tnved=d('4002600000'), origin=think('Россия'), places=d('54'), net_kg=d('75600'), gross_kg=d('77760'), containers=d('3'), tare_kg=NO, rate=d('189500'), service=words('189500', 'тариф|платформ'))

# s6: два письма из почты, во втором контейнеров стало меньше, а погрузка позже, вес назван за одну пачку
s, me = Set('s6'), inn('990007575')
s.mail('Заявка на гипсокартон', 'Роман Образцов <roman@gips-test.example>', '28.02.2028 10:15', f"""
Добрый день!

Прошу принять заявку:
- груз: листы гипсокартонные, ТН ВЭД 6809110000, в пачках
- 5 контейнеров 20 футов, по 16 пачек в каждом
- вес одной пачки нетто 1 350 кг, брутто 1 370 кг
- отправитель ООО «Гипс Волги Тест», ИНН {me}, 445000, г. Тольятти, ул. Гипсовая-Тестовая, 33
- получатель ООО «Самарканд Ремонт Тест», Узбекистан, г. Самарканд, ул. Устозлар-Тестовая, 12
- станции Жигулёвское Море – Улугбек
- погрузка 14 марта

С уважением, Роман Образцов""")
s.mail('Re Заявка на гипсокартон', 'Роман Образцов <roman@gips-test.example>', '01.03.2028 17:40', """
Добрый день! Покупатель уменьшил заказ: вместо пяти контейнеров везём четыре, загрузка каждого та же. И погрузку просим на 16 марта, раньше не успеем.

Роман Образцов""")
lines, table = classic('ПЛ')
s.word('Договор 117-ТЭО', lines, table, pdf=True, grid=True)
s.word('Приложение 15', ['Приложение № 15 от 25.02.2028 к Договору № 117-ТЭО/2027 от 25.01.2027', 'Жигулёвское Море – Озинки – Улугбек, контейнер 20 футов: 118 700 рублей. Контейнер 40 футов: 176 000 рублей.', 'Включено: железнодорожный тариф, платформа, охрана в пути. НДС 0%.'])
s.answer('ПЛ', contract=when('ПЛ'), sender_name=words('гипсволгитест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('тольятти', 'гипсовая'), receiver_name=words('самаркандремонттест'), receiver_country=d('Узбекистан'), receiver_address=words('самарканд', 'устозлар'), route=words('жигулевскоеморе', 'улугбек'), destination=words('самарканд|улугбек'),
         ready_from=think('16.03.2028'), ready_to=think('16.03.2028'), delivery_from=ANY, delivery_to=ANY, cargo=words('гипсокартон'), gng=think('68091100'), tnved=d('6809110000'), origin=think('Россия'), places=think('64'), net_kg=think('86400'), gross_kg=think('87680'), containers=think('4'), tare_kg=NO, rate=d('118700'), service=words('118700', 'тариф|платформ'))

# s7: выгрузка 1С в csv, вес на контейнер в тоннах, цена для клиента рядом, наша ставка стоит в самом договоре
s, me = Set('s7'), inn('990007676')
s.text('Заявка из 1С.csv', f"""
Реквизит;Значение
Номер заявки;НЛ-00412
Дата заявки;02.03.2028
Клиент;ООО «Казачий Рис Тест»
ИНН клиента;{me}
Грузоотправитель;ООО «Казачий Рис Тест», 353560, Краснодарский край, г. Славянск-на-Кубани, ул. Рисовая-Тестовая, 77
Грузополучатель;ТОО «Алматы Бакалея Тест», 050000, г. Алматы, ул. Бакалейная-Тестовая, 5
Номенклатура;Рис шлифованный в мешках
ТН ВЭД;1006309800
Тип контейнера;20DC
Количество контейнеров;7
Мешков в контейнере;520
Нетто на контейнер, т;26
Брутто на контейнер, т;26,13
Станция отправления;Протока
Станция назначения;Алматы-1
Дата погрузки с;20.03.2028
Дата погрузки по;24.03.2028
Цена клиенту за контейнер, руб.;128000""", 'cp1251')
s.word('Договор ТЛ-2027-31', contract('ТЛ', ['3.1. До подписания приложений действуют ставки: Протока – Озинки – Алматы-1, 20 футов, 103 400 рублей за контейнер; Протока – Озинки – Алматы-1, 40 футов, 151 000 рублей за контейнер. В ставку входят железнодорожный тариф и предоставление платформы.'], long=True), pdf=True)
s.answer('ТЛ', sender_name=words('казачийристест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('славянск', 'рисовая'), receiver_name=words('алматыбакалеятест'), receiver_country=think('Казахстан'), receiver_address=words('алматы', 'бакалейная'), route=words('протока', 'алматы'), destination=words('алматы'),
         ready_from=d('20.03.2028'), ready_to=d('24.03.2028'), delivery_from=ANY, delivery_to=ANY, cargo=words('рис'), gng=think('10063098'), tnved=d('1006309800'), origin=think('Россия'), places=think('3640'), net_kg=think('182000'), gross_kg=think('182910'), containers=d('7'), tare_kg=NO, rate=d('103400'), service=words('103400', 'тариф|платформ'))

# s8: ставка меняется с 1 апреля, а груз уходит в конце марта
s, me = Set('s8'), inn('990007777')
s.word('Заявка 19', ['Заявка № 19 от 14.03.2028', f'Грузоотправитель: ПАО «Череповец Труба Тест», ИНН {me}, 162600, г. Череповец, ул. Трубная-Тестовая, 4', 'Грузополучатель: АО «Атырау Монтаж Тест», БИН 991040000015, 060000, г. Атырау, ул. Монтажников-Тестовая, 31', 'Груз: трубы стальные электросварные, ТН ВЭД 7306309100, 126 связок',
                     'Вес: нетто 132 300 кг, брутто 133 560 кг', 'Подвижной состав: 6 контейнеров 40 футов', 'Маршрут: Череповец-2 – Аксарайская – Атырау', 'Срок отгрузки: 28.03.2028 – 30.03.2028', 'Срок доставки: 20.04.2028'], pdf=True)
s.word('Договор СЭ-12', contract('СЭ'))
s.word('ДС 4', ['Дополнительное соглашение № 4 от 15.12.2027 к договору № СЭ-12 от 02.09.2026', 'С 01.01.2028 по 31.03.2028 ставка Экспедитора по маршруту Череповец-2 – Аксарайская – Атырау составляет 97 600 рублей за контейнер 40 футов, включая тариф и платформу.'])
s.word('ДС 5', ['Дополнительное соглашение № 5 от 10.03.2028 к договору № СЭ-12 от 02.09.2026', 'С 01.04.2028 по 30.06.2028 ставка Экспедитора по маршруту Череповец-2 – Аксарайская – Атырау составляет 104 900 рублей за контейнер 40 футов, включая тариф и платформу.'])
s.answer('СЭ', sender_name=words('череповецтрубатест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('череповец', 'трубная'), receiver_name=words('атыраумонтажтест'), receiver_country=think('Казахстан'), receiver_address=words('атырау', 'монтажников'), route=words('череповец', 'аксарайская', 'атырау'), destination=words('атырау'),
         ready_from=d('28.03.2028'), ready_to=d('30.03.2028'), delivery_from=ANY, delivery_to=d('20.04.2028'), cargo=words('трубы'), gng=think('73063091'), tnved=d('7306309100'), origin=think('Россия'), places=d('126'), net_kg=d('132300'), gross_kg=d('133560'), containers=d('6'), tare_kg=NO, rate=d('97600'), service=words('97600', 'тариф|платформ'))

# s9: импорт из Узбекистана, вес одной коробки, «принимаем мы», срок в пути вместо даты доставки
s, me = Set('s9'), inn('990007878')
s.text('Заявка.txt', f"""
От: ООО «Сухофрукты Оптом Тест»
Дата: 20.03.2028
Просим перевезти изюм (ТН ВЭД 0806203000) из Узбекистана. Отгружает СП «Самарканд Дары Тест», г. Самарканд, ул. Боғишамол-Тестовая, 14. Принимаем мы: ИНН {me}, 140000, Московская обл., г. Люберцы, ул. Складская-Тестовая, 3.
Всего 3 600 коробок по 12,5 кг нетто, вес брутто коробки 13,1 кг. Грузим в два контейнера 40 футов поровну.
Готовность 3 апреля, станция Улугбек, в пути должно быть не больше 18 дней. Станция назначения Кунцево-2.""")
lines, table = classic('ЗС')
s.word('Договор 05-2027-К', lines, table, grid=True)
s.word('Приложение 18', ['Приложение № 18 от 15.03.2028 к Договору № 05/2027-К от 12.02.2027', 'Ставки за контейнер, рублей:'], table=[('Маршрут', '20DC', '40HC'), ('Улугбек – Озинки – Кунцево-2', '158 000', '224 000'), ('Улугбек – Озинки – Силикатная', '155 000', '219 500')], grid=True, pdf=True, after=['С учётом тарифа, платформы и охраны. НДС 0%.'])
s.answer('ЗС', contract=when('ЗС'), sender_name=words('самарканддарытест'), sender_inn=NO, sender_country=d('Узбекистан'), sender_address=words('самарканд'), receiver_name=words('сухофруктыоптомтест'), receiver_country=think('Россия'), receiver_address=words('люберцы', 'складская'), route=words('улугбек', 'кунцево'), destination=words('люберцы|кунцево'),
         ready_from=think('03.04.2028'), ready_to=think('03.04.2028'), delivery_from=ANY, delivery_to=think('21.04.2028'), cargo=words('изюм'), gng=think('08062030'), tnved=d('0806203000'), origin=think('Узбекистан'), places=d('3600'), net_kg=think('45000'), gross_kg=think('47160'), containers=d('2'), tare_kg=NO, rate=d('224000'), service=words('224000', 'тариф|платформ'))

# s10: импорт из Монголии, запрос по-английски с российским получателем, вес на контейнер
s, me = Set('s10'), inn('990007979')
s.word('Shipping request', ['SHIPPING REQUEST', 'Date: 24 March 2028', 'Exporter: Erdenet Demo Copper LLC, 5 Sample Mine Street, Erdenet, Mongolia', f'Importer: АО «Кольчугино Медь Тест», ИНН {me}, 601785, Владимирская обл., г. Кольчугино, ул. Медная-Тестовая, 2'], table=[
    ('Commodity', 'copper cathodes, HS 7403110000'), ('Equipment', '3 x 20DC'), ('Bundles per container', '10'), ('Net per container', '24,850 kg'), ('Gross per container', '24,900 kg'), ('Loading station', 'Erdenet'), ('Border crossing', 'Sukhbaatar / Naushki'), ('Unloading station', 'Kolchugino'), ('Cargo readiness', 'between April 10 and April 12, 2028')], grid=True)
s.word('Договор МТ-204', contract('МТ'), pdf=True)
s.word('Приложение 27', ['Приложение № 27 от 21.03.2028 к договору № МТ-204 от 18.05.2026', 'Эрдэнэт – Наушки – Кольчугино, 20 футов, 187 300 рублей за контейнер, НДС 0%. В ставку входят тариф по территории Монголии и России, платформа и охрана.', 'Эрдэнэт – Наушки – Владимир-Грузовой, 20 футов, 184 000 рублей за контейнер.'])
s.answer('МТ', sender_name=words('erdenetdemocopper'), sender_inn=NO, sender_country=d('Монголия'), sender_address=words('samplemine'), receiver_name=words('кольчугиномедьтест'), receiver_country=think('Россия'), receiver_address=words('кольчугино', 'медная'), route=words('эрдэнэт|эрдэнет', 'кольчугино'), destination=words('кольчугино|kolchugino'),
         ready_from=d('10.04.2028'), ready_to=d('12.04.2028'), delivery_from=ANY, delivery_to=ANY, cargo=words('copper|медь|медн|катод'), gng=think('74031100'), tnved=d('7403110000'), origin=think('Монголия'), places=think('30'), net_kg=think('74550'), gross_kg=think('74700'), containers=d('3'), tare_kg=NO, rate=d('187300'), service=words('187300', 'тариф|платформ'))

# s11: рефрижератор, рядом с весом груза стоит вес вместе с тарой, сухая и рефрижераторная ставка в одной строке
s, me = Set('s11'), inn('990008080')
s.word('Заявка реф', ['ЗАЯВКА НА РЕФРИЖЕРАТОРНЫЙ КОНТЕЙНЕР от 27.03.2028'], table=[('Отправитель', f'ООО «Птица Ставрополья Тест», ИНН {me}, 355000, г. Ставрополь, ул. Птичная-Тестовая, 60'), ('Получатель', 'Tianjin Demo Frozen Foods Co., Ltd, 9 Sample Cold Street, Tianjin, China'), ('Товар', 'Лапы куриные замороженные, ТН ВЭД 0207149100'),
    ('Контейнер', '40RF, 2 единицы, температура -18'), ('Коробок', '3 400'), ('Нетто товара', '51 000 кг'), ('Брутто товара', '53 720 кг'), ('VGM двух контейнеров вместе с тарой', '63 120 кг'), ('Тара контейнера', '4 700 кг'), ('Откуда и куда', 'станция Старомарьевская, станция Тяньцзинь, через Забайкальск'), ('Дата готовности', '17.04.2028'), ('Доставить не позднее', '25.05.2028')], grid=True, old='doc')
s.word('Договор ВК-77', contract('ВК', long=True), pdf=True)
s.word('Приложение 15', ['Приложение № 15 от 20.03.2028 к договору № ВК-77 от 10.11.2026', 'Старомарьевская – Забайкальск – Тяньцзинь, контейнер 40 футов: сухой 163 000 рублей, рефрижераторный 274 000 рублей.', 'В ставку включены тариф, платформа и сопровождение рефрижераторов. НДС 0%.'])
s.answer('ВК', sender_name=words('птицаставропольятест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('ставрополь', 'птичная'), receiver_name=words('tianjindemofrozenfoods'), receiver_country=d('Китай'), receiver_address=words('samplecold'), route=words('старомарьевская', 'забайкальск', 'тяньцзинь'), destination=words('тяньцзинь|tianjin'),
         ready_from=d('17.04.2028'), ready_to=think('17.04.2028'), delivery_from=ANY, delivery_to=d('25.05.2028'), cargo=words('лапыкуриные'), gng=think('02071491'), tnved=d('0207149100'), origin=think('Россия'), places=d('3400'), net_kg=d('51000'), gross_kg=d('53720'), containers=d('2'), tare_kg=d('4700'), rate=d('274000'), service=words('274000', 'тариф|платформ'))

# s12: в реестре 1С три заявки, письмо называет нужную, вес в тоннах на контейнер
s, me = Set('s12'), inn('990008181')
s.excel('Реестр заявок', [['№ заявки', 'Клиент', 'Груз', 'Контейнеры', 'Откуда', 'Куда', 'Готовность'], ['НЛ-511', 'ООО «Оконный Мир Тест»', 'Профиль ПВХ', '2 х 40HC', 'Ворсино', 'Сороковая', '10.04.2028'], ['НЛ-512', 'ООО «Соя Амура Тест»', 'Соевые бобы в биг-бэгах', '10 х 20DC', 'Белогорск', 'Суйфэньхэ', '18.04.2028'],
    ['НЛ-513', 'АО «Магнит Плюс Тест»', 'Ферросплавы', '4 х 20DC', 'Челябинск-Грузовой', 'Сиань', '21.04.2028']])
s.text('Письмо.txt', f"""
Дата: 31.03.2028
Коллеги, в работу идёт только НЛ-512, остальные заявки ждут предоплаты.
Отправитель ООО «Соя Амура Тест», ИНН {me}, 676850, Амурская обл., г. Белогорск, ул. Соевая-Тестовая, 9. Получатель Suifenhe Demo Grain Co., Ltd, 44 Sample Soy Avenue, Suifenhe, China.
В каждый контейнер ставим 22 биг-бэга, нетто 22 т, брутто 22,066 т. Код ТН ВЭД 1201900000. Погранпереход Гродеково.""")
lines, table = modern('ТМ')
s.word('Договор ТЭО-27-045', lines, table, pdf=True)
s.word('Приложение 9', ['Приложение № 9 от 27.03.2028 к договору транспортной экспедиции № ТЭО-27/045 от 14.04.2027', 'Ставки Экспедитора за контейнер, рублей, НДС 0%:'], table=[('Маршрут', 'Тип', 'Ставка'), ('Белогорск – Гродеково – Суйфэньхэ', '20DC', '74 800'), ('Белогорск – Забайкальск – Маньчжурия', '20DC', '91 000')], grid=True,
       after=['Включены тариф, контейнер Экспедитора и платформа.'])
s.answer('ТМ', contract=when('ТМ'), sender_name=words('сояамуратест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('белогорск', 'соевая'), receiver_name=words('suifenhedemograin'), receiver_country=d('Китай'), receiver_address=words('samplesoy'), route=words('белогорск', 'гродеково', 'суйфэньхэ'), destination=words('суйфэньхэ|suifenhe'),
         ready_from=d('18.04.2028'), ready_to=think('18.04.2028'), delivery_from=ANY, delivery_to=ANY, cargo=words('соевыебобы|соя|сои'), gng=think('12019000'), tnved=d('1201900000'), origin=think('Россия'), places=think('220'), net_kg=think('220000'), gross_kg=think('220660'), containers=d('10'), tare_kg=NO, rate=d('74800'), service=words('74800', 'тариф|платформ'))

# r: написаны 25.12.2026 для проверки программы на самом Mac, ответы выписаны до первого прогона.
# r1: экспорт полиэтилена, вес и места на один контейнер, ставка из таблицы по маршрутам, срок в пути в приложении
s, me = Set('r1'), inn('990008080')
s.word('Заявка 214', ['ЗАЯВКА № 214 от 20.03.2028 на организацию перевозки', 'к договору № МТ-204 от 18.05.2026'], table=[('Грузоотправитель', f'ООО «Тобольск Полимер Тест», ИНН {me}'), ('Адрес отправителя', '626150, Тюменская обл., г. Тобольск, ул. Полимерная-Тестовая, 6'),
    ('Грузополучатель', 'Chongqing Demo Plastics Co., Ltd'), ('Адрес получателя', '61 Sample Resin Avenue, Chongqing, China'), ('Наименование груза', 'Полиэтилен высокой плотности в гранулах'), ('Код ТН ВЭД', '3901209009'), ('Контейнеры', '6 х 40HC'),
    ('Загрузка одного контейнера', '20 паллет, нетто 25 000 кг, брутто 25 480 кг'), ('Станция отправления', 'Тобольск'), ('Станция назначения', 'Чунцин'), ('Пограничный переход', 'Достык (эксп.)'), ('Готовность груза', '3 апреля 2028 г.'), ('Просим доставить', 'до 10 мая 2028 г.')], grid=True)
s.word('Договор МТ-204', contract('МТ', long=True), pdf=True)
s.word('Приложение 31', ['Приложение № 31 от 15.03.2028 к договору № МТ-204 от 18.05.2026', 'Ставки Экспедитора за один контейнер, рублей, НДС 0%:'], table=[('Маршрут', '20 футов', '40 футов HC'), ('Тобольск – Достык – Чунцин', '148 000', '206 400'), ('Тобольск – Забайкальск – Чунцин', '161 000', '219 900')], grid=True, pdf=True,
       after=['В ставку включены железнодорожный тариф, предоставление контейнера и платформы, охрана в пути.'])
s.answer('МТ', sender_name=words('тобольскполимертест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('тобольск', 'полимерная'), receiver_name=words('chongqingdemoplastics'), receiver_country=d('Китай'), receiver_address=words('sampleresin'), route=words('тобольск', 'достык', 'чунцин'), destination=words('чунцин|chongqing'),
         ready_from=d('03.04.2028'), ready_to=think('03.04.2028'), delivery_from=ANY, delivery_to=d('10.05.2028'), cargo=words('полиэтилен'), gng=think('39012090'), tnved=d('3901209009'), origin=think('Россия'), places=think('120'), net_kg=think('150000'), gross_kg=think('152880'), containers=d('6'), tare_kg=NO, rate=d('206400'), service=words('206400', 'тариф|платформ'))

# r2: импорт кондиционеров, письмо клиента и упаковочный лист, получатель сам клиент
s, me = Set('r2'), inn('990008181')
s.text('Письмо клиента.txt', f"""
От: ООО «Климат Калуга Тест»
Дата: 22.03.2028
Добрый день! Просим привезти из Китая бытовые кондиционеры, упаковочный лист во вложении. Едут три контейнера 40HC от станции Циндао до станции Ворсино через Забайкальск.
Завод отгрузит товар 5 апреля, на складе ждём его не позднее 20 мая 2028 года.
Получатель: ООО «Климат Калуга Тест», ИНН {me}, 248000, г. Калуга, ул. Прохладная-Тестовая, 12.
С уважением, отдел снабжения""")
s.excel('Packing list QD-77', [['PACKING LIST No. QD-77 / 18 Mar 2028'], ['Shipper', 'Qingdao Demo Climate Co., Ltd'], ['Address', '19 Sample Breeze Road, Qingdao, China'], ['Consignee', 'OOO "Klimat Kaluga Test"'], ['Description', 'HS code', 'Cartons', 'Net weight, kg', 'Gross weight, kg'],
    ['Split air conditioner AC-09', '8415101000', 640, 19200, 21760], ['Split air conditioner AC-12', '8415101000', 420, 14700, 16380], ['TOTAL', '', 1060, 33900, 38140], ['Country of origin: China']])
s.word('Договор ВК-77', contract('ВК'))
s.word('Приложение 16', ['Приложение № 16 от 14.03.2028 к договору № ВК-77 от 10.11.2026', 'Циндао – Забайкальск – Ворсино: контейнер 20 футов 251 000 рублей, контейнер 40HC 364 700 рублей. НДС 0%.', 'В ставку входит тариф по Китаю и России, предоставление контейнера и платформы.'])
s.answer('ВК', sender_name=words('qingdaodemoclimate'), sender_inn=NO, sender_country=d('Китай'), sender_address=words('samplebreeze'), receiver_name=words('климаткалугатест|klimatkalugatest'), receiver_country=think('Россия'), receiver_address=words('калуга', 'прохладная'), route=words('циндао', 'забайкальск', 'ворсино'), destination=words('ворсино|калуга'),
         ready_from=d('05.04.2028'), ready_to=think('05.04.2028'), delivery_from=ANY, delivery_to=d('20.05.2028'), cargo=words('кондиционер|airconditioner'), gng=think('84151010'), tnved=d('8415101000'), origin=d('Китай'), places=d('1060'), net_kg=d('33900'), gross_kg=d('38140'), containers=d('3'), tare_kg=NO, rate=d('364700'), service=words('364700', 'тариф|платформ'))

# r3: переписка в почте: сначала заявка, потом ответ с новой датой погрузки, приложение сканом
s, me = Set('r3'), inn('990008282')
s.mail('Заявка на плитку', 'Ольга Образцова <olga@plitka-test.example>', '23.03.2028 11:05', f"""
Добрый день! Просим организовать перевозку керамической плитки в Казахстан.
Грузоотправитель: ООО «Керамика Волги Тест», ИНН {me}, 443000, г. Самара, ул. Глазурная-Тестовая, 27.
Грузополучатель: ТОО «Астана Плитка Тест», БИН 991140000013, г. Астана, ул. Строителей-Тестовая, 9.
Груз: плитка керамическая глазурованная, код ТН ВЭД 6907219009, 2 контейнера 20 футов, всего 48 паллет, нетто 43 200 кг, брутто 44 640 кг.
Маршрут: Безымянка – Петропавловск – Сороковая. Погрузка 6 апреля.
Ольга, отдел сбыта""")
s.mail('Re Заявка на плитку', 'Ольга Образцова <olga@plitka-test.example>', '27.03.2028 16:20', """
Здравствуйте! Погрузка переносится с 6 на 11 апреля, остальное без изменений.
Ольга, отдел сбыта""")
s.word('Договор СЭ-12', contract('СЭ', long=True), pdf=True)
s.word('Приложение 18', ['Приложение № 18 от 20.03.2028 к договору № СЭ-12 от 02.09.2026', 'Ставки Экспедитора за один контейнер:'], table=[('Маршрут', 'Контейнер 20 футов', 'Контейнер 40 футов'), ('Безымянка – Петропавловск – Сороковая', '84 300', '121 800'), ('Безымянка – Озинки – Сороковая', '88 100', '126 500')], grid=True, scan=True,
       after=['Ставки в рублях, НДС 0%. Включены железнодорожный тариф, контейнер и платформа.'])
s.answer('СЭ', sender_name=words('керамикаволгитест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('самара', 'глазурная'), receiver_name=words('астанаплиткатест'), receiver_country=d('Казахстан'), receiver_address=words('астана', 'строителей'), route=words('безымянка', 'петропавловск', 'сороковая'), destination=words('астана|сороковая'),
         ready_from=d('11.04.2028'), ready_to=think('11.04.2028'), delivery_from=ANY, delivery_to=ANY, cargo=words('плиткакерамическая|керамическаяплитка'), gng=think('69072190'), tnved=d('6907219009'), origin=think('Россия'), places=d('48'), net_kg=d('43200'), gross_kg=d('44640'), containers=d('2'), tare_kg=NO, rate=d('84300'), service=words('84300', 'тариф|платформ'))

# r4: выгрузка из 1С по контейнерам без итогов, ставка в новом допсоглашении выше прежней
s, me = Set('r4'), inn('990008383')
s.word('Заявка 9-А', ['ЗАЯВКА № 9-А от 24.03.2028', f'Отправитель: АО «Алтай Зерно Тест», ИНН {me}, 656000, г. Барнаул, ул. Элеваторная-Тестовая, 33.', 'Получатель: Tianjin Demo Grain Import Co., Ltd, 7 Sample Silo Street, Tianjin, China.', 'Груз: крупа гречневая в мешках, ТН ВЭД 1103199009, страна происхождения Россия.',
                      'Станция отправления Барнаул, пограничный переход Забайкальск, станция назначения Тяньцзинь.', 'Отгрузка с 12 по 14 апреля 2028 года. Номера и вес контейнеров в выгрузке 1С.'])
s.excel('1С контейнеры', [['Контейнер', 'Тип', 'Мешков', 'Нетто, кг', 'Брутто, кг', 'Тара, кг'], *[[n, '20DC', *x, 2200] for n, x in zip(boxes(970000, 4), ((880, 22000, 22130), (880, 22000, 22130), (860, 21500, 21630), (840, 21000, 21120)))]])
s.word('Договор МТ-204', contract('МТ'))
s.word('ДС 8', ['Дополнительное соглашение № 8 от 11.01.2028 к договору № МТ-204 от 18.05.2026', 'Барнаул – Забайкальск – Тяньцзинь, контейнер 20 футов: 137 500 рублей. НДС 0%.'], pdf=True)
s.word('ДС 11', ['Дополнительное соглашение № 11 от 21.03.2028 к договору № МТ-204 от 18.05.2026', 'С 01.04.2028 ставка Барнаул – Забайкальск – Тяньцзинь, контейнер 20 футов: 142 800 рублей. НДС 0%.', 'Включены железнодорожный тариф, контейнер, платформа. Дополнительное соглашение № 8 утрачивает силу.'], pdf=True)
s.answer('МТ', sender_name=words('алтайзернотест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('барнаул', 'элеваторная'), receiver_name=words('tianjindemograin'), receiver_country=d('Китай'), receiver_address=words('samplesilo'), route=words('барнаул', 'забайкальск', 'тяньцзинь'), destination=words('тяньцзинь|tianjin'),
         ready_from=d('12.04.2028'), ready_to=d('14.04.2028'), delivery_from=ANY, delivery_to=ANY, cargo=words('крупагречневая|гречневаякрупа'), gng=think('11031990'), tnved=d('1103199009'), origin=d('Россия'), places=think('3460'), net_kg=think('86500'), gross_kg=think('87010'), containers=think('4'), tare_kg=d('2200'), rate=d('142800'), service=words('142800', 'тариф|платформ'))

# h1–h3: документы на китайском. Значения в поручении должны быть по-русски, названия компаний латиницей или как в документе
CNY = '40英尺高箱'
s, me = Set('h1'), inn('990009191')
s.word('货运委托书', ['货运委托书 № 0405', '日期：2028年3月24日', '致：我们物流测试有限责任公司 (ООО «Наша Логистика Тест»)'], grid=True, table=[
    ('发货人', '大连蓝鲸电机有限公司'), ('发货人地址', '辽宁省大连市甘井子区示例路18号'), ('收货人', f'ООО «Тула Привод Тест», ИНН {me}'), ('收货人地址', '300000, г. Тула, ул. Приводная-Тестовая, 7'),
    ('货物名称', '三相交流电动机'), ('海关编码', '8501523000'), ('件数', '96木箱'), ('净重', '43200公斤'), ('毛重', '45696公斤'), ('箱型箱量', '2×40HC'), ('发站', '大连'), ('口岸', '满洲里'), ('到站', '沃尔西诺 (Ворсино)'),
    ('备货日期', '2028年4月5日至4月7日'), ('要求到货时间', '2028年5月20日之前'), ('原产国', '中国')])
s.word('Договор ВК-77', contract('ВК'))
s.word('Приложение 17', ['Приложение № 17 от 20.03.2028 к договору № ВК-77 от 10.11.2026', 'Далянь – Маньчжурия – Забайкальск – Ворсино: контейнер 20 футов 239 000 рублей, контейнер 40HC 341 500 рублей. НДС 0%.', 'В ставку входит тариф по Китаю и России, предоставление контейнера и платформы.'])
s.answer('ВК', sender_name=words('dalianlanjing|далянь|大连蓝鲸'), sender_inn=NO, sender_country=think('Китай'), sender_address=words('далянь|dalian|大连', '18'), receiver_name=words('тулаприводтест'), receiver_country=think('Россия'), receiver_address=words('тула', 'приводная'),
         route=words('далянь', 'ворсино'), destination=words('ворсино|тула'), ready_from=d('05.04.2028'), ready_to=d('07.04.2028'), delivery_from=ANY, delivery_to=d('20.05.2028'), cargo=words('двигател'), gng=think('85015230'), tnved=d('8501523000'), origin=d('Китай'),
         places=d('96'), net_kg=d('43200'), gross_kg=d('45696'), containers=d('2'), tare_kg=NO, rate=d('341500'), service=words('341500', 'тариф|платформ'))

# h2: заявка сканом, договор с экспедитором на двух языках, ставка в приложении на китайском
s, me = Set('h2'), inn('990009292')
s.word('scan0031', ['运输委托书', '编号：QD-88', '日期：2028年4月3日', '发货人：青岛绿田食品有限公司 Qingdao Green Field Foods Co., Ltd', '地址：山东省青岛市黄岛区样品路26号', f'收货人：ООО «Чайный Двор Тест», ИНН {me}', '收货人地址：г. Подольск, ул. Чайная-Тестовая, 3',
    '货物名称：绿茶', '海关编码：0902100001', '件数：1240箱', '净重：18600公斤', '毛重：20460公斤', '集装箱：1个40HC', '发站：青岛，到站：Электроугли', '装货日期：2028年4月17日'], scan=True)
s.word('Договор 合同 СЭ-12', ['货物运输代理合同 / ДОГОВОР ТРАНСПОРТНОЙ ЭКСПЕДИЦИИ № СЭ-12', '合同签订日期：2026年9月2日 / от 02.09.2026', f'委托人 / Клиент: {US}', f'货运代理人 / Экспедитор: {F["СЭ"]["name"]}, ИНН {F["СЭ"]["inn"]}, КПП {F["СЭ"]["kpp"]}, адрес: {F["СЭ"]["address"]}. Реестровый номер экспедитора {F["СЭ"]["reg"]}',
    '1. 货运代理人受委托人委托，以集装箱方式组织铁路货物运输。', '1. Экспедитор за вознаграждение организует перевозку грузов Клиента в контейнерах железнодорожным транспортом.', '2. 运费以附件约定为准。', '2. Ставки согласуются в приложениях.', '3. 本合同有效期至2029年12月31日。', '3. Договор действует до 31.12.2029.'], pdf=True)
s.word('附件4', ['第СЭ-12号合同附件4', '2028年3月30日', '双方商定货运代理人的运费如下（卢布，增值税0%）：'], grid=True, table=[('路线', '箱型', '运费'), ('青岛—后贝加尔斯克—Электроугли', '20英尺', '228 000'), ('青岛—后贝加尔斯克—Электроугли', CNY, '326 000')], after=('运费包括：铁路运费、集装箱和平板车的使用费。',))
s.answer('СЭ', sender_name=words('greenfieldfoods|青岛绿田'), sender_inn=NO, sender_country=think('Китай'), sender_address=words('циндао|qingdao|青岛', '26'), receiver_name=words('чайныйдвортест'), receiver_country=think('Россия'), receiver_address=words('подольск', 'чайная'),
         route=words('циндао', 'электроугли'), destination=words('электроугли|подольск'), ready_from=d('17.04.2028'), ready_to=think('17.04.2028'), delivery_from=NO, delivery_to=NO, cargo=words('чай'), gng=think('09021000'), tnved=d('0902100001'), origin=think('Китай'),
         places=d('1240'), net_kg=d('18600'), gross_kg=d('20460'), containers=d('1'), tare_kg=NO, rate=d('326000'), service=words('326000', 'тариф|платформ|контейнер'))

# h3: экспорт: заявка по-русски, получатель и упаковочный лист по-китайски
s, me = Set('h3'), inn('990009393')
s.text('Письмо.txt', f"""
От: ООО «Омск Масло Тест»
Дата: 05.04.2028
Здравствуйте! Просим отправить в Китай рапсовое масло в бутылках, два контейнера 20 футов со станции Омск-Восточный через Достык. Готовность 24 апреля 2028 года.
Получателя и упаковочный лист прислал покупатель, они на китайском, во вложении.
Грузоотправитель: ООО «Омск Масло Тест», ИНН {me}, г. Омск, ул. Маслозаводская-Тестовая, 9.""")
s.excel('装箱单', [['装箱单'], ['收货人', '西安晨星粮油有限公司'], ['地址', '陕西省西安市未央区测试大道5号'], ['到站', '西安'], ['品名', '海关编码', '箱数', '净重（公斤）', '毛重（公斤）'], ['菜籽油 1升', '1514191000', 1500, 20700, 22500], ['菜籽油 5升', '1514191000', 1100, 20240, 21780], ['合计', '', 2600, 40940, 44280], ['原产国：俄罗斯']])
s.word('Договор МТ-204', contract('МТ'), pdf=True)
s.word('ДС 11', ['Дополнительное соглашение № 11 от 01.04.2028 к договору № МТ-204 от 18.05.2026', 'Ставка Экспедитора по маршруту Омск-Восточный – Достык – Сиань: 187 000 рублей за контейнер 20 футов, 249 000 рублей за контейнер 40 футов, НДС 0%.', 'Ставка включает железнодорожный тариф, предоставление контейнера и платформы.'])
s.answer('МТ', sender_name=words('омскмаслотест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('омск', 'маслозаводская'), receiver_name=words('xianchenxing|сиань|西安晨星'), receiver_country=d('Китай'), receiver_address=words('сиань|xian|西安', '5'),
         route=words('омск', 'достык', 'сиань'), destination=words('сиань|xian|西安'), ready_from=d('24.04.2028'), ready_to=think('24.04.2028'), delivery_from=NO, delivery_to=NO, cargo=words('рапсовоемасло|маслорапсовое'), gng=think('15141910'), tnved=d('1514191000'), origin=d('Россия'),
         places=d('2600'), net_kg=d('40940'), gross_kg=d('44280'), containers=d('2'), tare_kg=NO, rate=d('187000'), service=words('187000', 'тариф|платформ'))

# q1–q6 написаны после всех правил версии 0.14 и на них не настраивались: первая же проверка даёт честную цифру.
# q1: таблица с нумерацией, загрузка и тара на один контейнер, срок доставки в сутках, цена в протоколе
s, me = Set('q1'), inn('990010101')
s.word('Заявка 311-К', ['ЗАЯВКА НА ОРГАНИЗАЦИЮ ПЕРЕВОЗКИ № 311-К', 'от 03 мая 2027 г.'], grid=True, table=[
    ('1', 'Грузоотправитель', f'АО «Содовый Комбинат Тест», ИНН {me}, КПП 990002101, юр. адрес: 453100, Республика Башкортостан, г. Стерлитамак, ул. Содовая-Тестовая, д. 9'), ('2', 'Станция погрузки', 'Косяковка'),
    ('3', 'Грузополучатель', 'Chengdu Demo Glass Works Co., Ltd, 512 Sample Furnace Street, Chengdu, Китай'), ('4', 'Маршрут следования', 'Косяковка – Алтынколь (эксп.) – Чэнду'),
    ('5', 'Груз', 'Сода кальцинированная в биг-бэгах, код ТН ВЭД 2836200000, ГНГ 28362000'), ('6', 'Парк', '18 х 20DC, собственность Экспедитора'), ('7', 'Загрузка 1 КТК', '20 биг-бэгов, нетто 20 000 кг, брутто 20 140 кг'),
    ('8', 'Масса тары КТК', '2 250 кг'), ('9', 'Дата предъявления груза к перевозке', '17.05.2027'), ('10', 'Нормативный срок доставки', '26 суток'), ('11', 'Страна происхождения', 'РФ')])
s.word('Договор МТ-204', contract('МТ', long=True), pdf=True)
s.word('Протокол согласования цены 5', ['Протокол № 5 от 05.05.2027 согласования договорной цены к договору № МТ-204 от 18.05.2026', 'Косяковка – Алтынколь (эксп.) – Чэнду, 20DC, сода кальцинированная: стоимость услуг Экспедитора 131 900 (сто тридцать одна тысяча девятьсот) рублей за КТК, НДС 0%.',
    'Цена включает: провозную плату по территории РФ и РК, предоставление контейнера и платформы. Срок действия с 10.05.2027 по 30.06.2027.'])
s.answer('МТ', sender_name=words('содовыйкомбинаттест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('стерлитамак', 'содовая'), receiver_name=words('chengdudemoglass'), receiver_country=d('Китай'), receiver_address=words('samplefurnace', '512'),
         route=words('косяковка', 'алтынколь', 'чэнду'), destination=ANY, ready_from=d('17.05.2027'), ready_to=think('17.05.2027'), delivery_from=ANY, delivery_to=think('12.06.2027'), cargo=words('содакальцинированная|кальцинированнаясода'), gng=d('28362000'), tnved=d('2836200000'), origin=d('Россия'),
         places=think('360'), net_kg=think('360000'), gross_kg=think('362520'), containers=d('18'), tare_kg=d('2250'), rate=d('131900'), service=words('131900', 'провозн|платформ'), delivery_days=d('26'))

# q2: переписка: число контейнеров поменяли в последнем письме, вес в тоннах на контейнер
s, me = Set('q2'), inn('990010202')
s.mail('Отгрузка гипсокартона в Алматы', 'Ольга Тестова <logist@gips-test.example>', '14.09.2027 09:12', f"""Коллеги, доброе утро!

По вчерашнему разговору: клиент просит не три, а пять контейнеров, остальное без изменений. Машины со склада подадим 27 сентября, за день управимся.

Ольга Тестова
ООО «Гипс-Комплект Тест», ИНН {me}
Челябинская область, г. Магнитогорск, ул. Гипсовая-Тестовая, 14

13 сентября 2027 г., 16:20 пользователь Ольга Тестова написал:
> Добрый день! Нужно отвезти гипсокартон 12,5 мм (код ТН ВЭД 6809110000) в Алматы. Три двадцатифутовых.
> В каждом 26 паллет, нетто 21,3 т, брутто 21,9 т. Едем со станции Магнитогорск-Грузовой до Алматы-1.
> Получает ТОО «АлмаСтрой Демо», БИН 990140001010, г. Алматы, пр. Райымбека-Тестового, 210.""")
s.word('Договор СЭ-12', contract('СЭ'))
s.excel('Тарифы Степной Экспресс осень', [['Приложение № 6 от 25.08.2027 к договору № СЭ-12 от 02.09.2026'], ['Действует с 01.09.2027 по 30.11.2027, рублей за контейнер, НДС 0%'], ['Откуда', 'Куда', '20 фут', '40 фут'], ['Магнитогорск-Грузовой', 'Астана', 71400, 98000], ['Магнитогорск-Грузовой', 'Алматы-1', 93600, 131200], ['Челябинск-Грузовой', 'Алматы-1', 95100, 133900],
    ['В цену входит: ж/д тариф, контейнер, платформа. Не входит: погрузка, выгрузка, хранение.']])
s.answer('СЭ', sender_name=words('гипскомплекттест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('магнитогорск', 'гипсовая'), receiver_name=words('алмастройдемо'), receiver_country=think('Казахстан'), receiver_address=words('алматы', 'райымбека'),
         route=words('магнитогорск', 'алматы'), destination=words('алматы'), ready_from=d('27.09.2027'), ready_to=think('27.09.2027'), delivery_from=NO, delivery_to=NO, cargo=words('гипсокартон'), gng=think('68091100'), tnved=d('6809110000'), origin=think('Россия'),
         places=think('130'), net_kg=think('106500'), gross_kg=think('109500'), containers=d('5'), tare_kg=NO, rate=d('93600'), service=words('93600', 'тариф|платформ'))

# q3: импорт морем и железной дорогой, инвойс с упаковочным на английском, ставка в допсоглашении с двумя портами
s, me = Set('q3'), inn('990010303')
s.excel('CI-PL 2027-118', [['COMMERCIAL INVOICE & PACKING LIST', '', 'No. HP-2027-118', 'Date: 02 Nov 2027'], ['Seller / Shipper:', 'Haiphong Demo Garment JSC, Lot 5, Test Industrial Zone, An Duong District, Hai Phong, Vietnam'], ['Consignee:', f'LLC "Trikotazh Test" (ООО «Трикотаж Тест»), INN {me}, 153000, Ivanovo, Tkatskaya-Testovaya st., 8, Russia'],
    ['Port of loading:', 'Hai Phong'], ['Port of discharge:', 'Vladivostok'], ['Final destination:', 'Novki-1 railway station, Russia'], ['Commodity', 'HS code', 'Cartons', 'N.W., kg', 'G.W., kg'], ["Men's knitted T-shirts, cotton", '6109100000', 860, 9460, 10750], ["Women's knitted dresses", '6104420000', 540, 5400, 6480], ['TOTAL', '', 1400, 14860, 17230], ['Container:', "1 x 40'HC"], ['Country of origin: Vietnam']])
s.text('Заявка на перевозку.txt', """
Заявка № 77-И от 05.11.2027
Просим организовать доставку одежды из Вьетнама по инвойсу HP-2027-118. Груз будет готов к отправке из порта Хайфон с 16 по 19 ноября 2027 года.
Дальше через порт Владивосток железной дорогой до станции Новки-1. Ждём на складе в Иванове не позднее 28 декабря.""")
s.word('Договор ВК-77', contract('ВК'))
s.word('ДС 21', ['Дополнительное соглашение № 21 от 01.11.2027 к договору № ВК-77 от 10.11.2026', 'Стороны согласовали сквозные ставки (фрахт, перевалка, железнодорожный тариф, предоставление контейнера и платформы), НДС 0%:'], table=[
    ('Порт отправления', 'Станция назначения', '20DC', '40HC'), ('Хайфон', 'Новки-1', '268 000 руб.', '389 400 руб.'), ('Хошимин', 'Новки-1', '274 000 руб.', '401 700 руб.')], grid=True)
s.answer('ВК', sender_name=words('haiphongdemogarment'), sender_inn=NO, sender_country=d('Вьетнам'), sender_address=words('testindustrial|anduong'), receiver_name=words('трикотажтест|trikotazhtest'), receiver_country=d('Россия'), receiver_address=words('иваново|ivanovo', 'ткацкая|tkatskaya'),
         route=words('хайфон|haiphong', 'владивосток|vladivostok', 'новки|novki'), destination=words('новки|novki|иванов'), ready_from=d('16.11.2027'), ready_to=d('19.11.2027'), delivery_from=ANY, delivery_to=d('28.12.2027'), cargo=words('футболк|трикотаж|платья|tshirts|одежд'), gng=ANY, tnved=ANY, origin=d('Вьетнам'),
         places=d('1400'), net_kg=d('14860'), gross_kg=d('17230'), containers=d('1'), tare_kg=NO, rate=d('389400'), service=words('389400', 'тариф|фрахт'))

# q4: возврат порожних контейнеров, груз это они сами
s, me = Set('q4'), inn('990010404')
s.word('Разнарядка 3', ['РАЗНАРЯДКА № 3', '18.01.2028', 'Прошу организовать отправку порожних контейнеров 40HC после выгрузки в количестве 12 (двенадцать) штук, вес тары одного контейнера 3 890 кг.', f'Отправляет: АО «Терминал Тест», ИНН {me}, 630000, Новосибирская область, г. Новосибирск, ул. Терминальная-Тестовая, 2.',
    'Принимает: Urumqi Demo Container Yard Co., Ltd, 88 Sample Depot Road, Urumqi, China.', 'Станция отправления Клещиха, погранпереход Достык, станция назначения Урумчи.', 'Вывоз с терминала 25–28 января 2028 года. Код ГНГ 99310000.'])
s.word('Договор СЭ-12', contract('СЭ', ['4. За перевозку порожних контейнеров 40 футов по маршруту Клещиха – Достык – Урумчи ставка Экспедитора 46 700 рублей за контейнер, НДС 0%, в ставку входит железнодорожный тариф и платформа.']))
s.answer('СЭ', empty=d('Да'), sender_name=words('терминалтест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('новосибирск', 'терминальная'), receiver_name=words('urumqidemocontainer'), receiver_country=d('Китай'), receiver_address=words('sampledepot', '88'),
         route=words('клещиха', 'достык', 'урумчи'), destination=words('урумчи|urumqi'), ready_from=d('25.01.2028'), ready_to=d('28.01.2028'), delivery_from=NO, delivery_to=NO, cargo=words('порожн', 'контейнер'), gng=words('9931'), tnved=ANY, origin=ANY,
         places=d('12'), net_kg=think('46680'), gross_kg=think('46680'), containers=d('12'), tare_kg=d('3890'), rate=d('46700'), service=words('46700', 'тариф|платформ'))

# q5: из Китая в Узбекистан через Казахстан, ставка меняется с нового года, вес только по контейнерам
s, me = Set('q5'), inn('990010505')
s.word('Transport order 5512', ['TRANSPORT ORDER / ЗАЯВКА № 5512 dd. 20.12.2027', 'Отправитель / Shipper: Yiwu Demo Toys Co., Ltd, 40 Sample Market Avenue, Yiwu, Zhejiang, P.R. China', 'Получатель / Consignee: ООО «Ташкент Игрушка Демо», ИНН 990300111, г. Ташкент, Сергелийский р-н, ул. Тестовая, 61, Узбекистан',
    'Груз / Cargo: игрушки пластмассовые, HS 9503003500, страна происхождения КНР', 'Станции: Иу – Алтынколь – Чукурсай', 'Груз готов / Ready: 10.01.2028. Желаемая дата прибытия: до 12.02.2028.', 'Упаковочный лист в отдельном файле.'], pdf=True)
s.excel('PL 5512', [['Container No.', 'Type', 'Cartons', 'Net, kg', 'Gross, kg'], *[[n, '40HC', *x] for n, x in zip(boxes(981000, 3), ((910, 8190, 9555), (905, 8145, 9500), (770, 6930, 8085)))]])
s.word('Договор МТ-204', contract('МТ'))
s.word('Приложение 19', ['Приложение № 19 от 01.12.2027 к договору № МТ-204 от 18.05.2026', 'Маршрут Иу – Алтынколь – Чукурсай, контейнер 40HC, НДС 0%:', 'с 01.12.2027 по 31.12.2027: 402 000 рублей;', 'с 01.01.2028 по 31.03.2028: 418 500 рублей.', 'Ставка включает железнодорожный тариф по Китаю, Казахстану и Узбекистану, контейнер и платформу.'])
s.answer('МТ', sender_name=words('yiwudemotoys'), sender_inn=NO, sender_country=d('Китай'), sender_address=words('samplemarket', '40'), receiver_name=words('ташкентигрушкадемо'), receiver_country=d('Узбекистан'), receiver_address=words('ташкент', '61'),
         route=words('иу|yiwu', 'алтынколь', 'чукурсай'), destination=words('чукурсай|ташкент'), ready_from=d('10.01.2028'), ready_to=think('10.01.2028'), delivery_from=ANY, delivery_to=d('12.02.2028'), cargo=words('игрушки'), gng=think('95030035'), tnved=d('9503003500'), origin=d('Китай'),
         places=think('2585'), net_kg=think('23265'), gross_kg=think('27140'), containers=think('3'), tare_kg=NO, rate=d('418500'), service=words('418500', 'тариф|платформ'))

# q6: скан заявки, два груза без итогов, в приложении рядом со ставкой отдельные платежи
s, me = Set('q6'), inn('990010606')
s.word('Скан заявки', ['Заявка № 6/2 от 02.03.2028', f'Заказчик-грузоотправитель: ООО «Уют Мебель Тест», ИНН {me}', 'Адрес: Пензенская область, г. Кузнецк, ул. Мебельная-Тестовая, 19', 'Грузополучатель: ТОО «Дом Мебели Демо», БИН 990140002020, г. Караганда, ул. Ермекова-Тестовая, 5', 'Груз: 1) шкафы, 140 мест, нетто 6 300 кг, брутто 6 860 кг;', '2) столы, 95 мест, нетто 2 850 кг, брутто 3 135 кг',
    'Контейнер 40HC, 1 шт.', 'Ст. Кузнецк – ст. Караганда-Сортировочная', 'Дата загрузки: 15.03.2028'], scan=True)
s.word('Договор СЭ-12', contract('СЭ'))
s.word('Приложение 9', ['Приложение № 9 от 28.02.2028 к договору № СЭ-12 от 02.09.2026', 'Кузнецк – Караганда-Сортировочная, контейнер 40 футов: вознаграждение и расходы Экспедитора составляют 118 200 рублей без НДС (НДС 0%).', 'Включено: провозная плата, предоставление контейнера и платформы.', 'Отдельно оплачиваются: охрана 4 100 рублей, заезд автомобиля 17 800 рублей.'])
s.answer('СЭ', sender_name=words('уютмебельтест'), sender_inn=d(me), sender_country=think('Россия'), sender_address=words('кузнецк', 'мебельная'), receiver_name=words('доммебелидемо'), receiver_country=think('Казахстан'), receiver_address=words('караганда', 'ермекова'),
         route=words('кузнецк', 'караганда'), destination=words('караганда'), ready_from=d('15.03.2028'), ready_to=think('15.03.2028'), delivery_from=NO, delivery_to=NO, cargo=words('шкаф', 'стол'), gng=NO, tnved=NO, origin=think('Россия'),
         places=think('235'), net_kg=think('9150'), gross_kg=think('9995'), containers=d('1'), tare_kg=NO, rate=d('118200'), service=words('118200', 'провозн|платформ'))

subprocess.run(['soffice', '--headless', '--convert-to', 'pdf', '--outdir', TMP, *[p for p, _ in pdfs + scans]], check=True, capture_output=True)
for p, to in pdfs:
    shutil.move(p[:-4] + 'pdf', to)
for p, to in scans:
    im = pypdfium2.PdfDocument(p[:-4] + 'pdf')[0].render(scale=200 / 72).to_pil().convert('L').rotate(-0.5, fillcolor=255).filter(ImageFilter.GaussianBlur(0.6))
    im.crop((0, 0, im.width, im.height * (3 if '/h' in to else 2) // 4)).save(to, quality=70)
for kind in sorted({k for *_, k in olds}):
    subprocess.run(['soffice', '--headless', '--convert-to', kind, '--outdir', TMP, *[p for p, _, k in olds if k == kind]], check=True, capture_output=True)
for p, to, kind in olds:
    shutil.move(os.path.splitext(p)[0] + '.' + kind, to)
for folder, name, sender, date, body, files in mails:
    m = EmailMessage()
    m['From'], m['To'], m['Subject'] = sender, 'ООО «Наша Логистика Тест» <zayavki@our-test.example>', name
    m['Date'] = datetime.datetime.strptime(date + ' +0300', '%d.%m.%Y %H:%M %z')
    m.set_content(NOTE + '\n\n' + body.strip() + '\n')
    for n in files:
        with open(os.path.join(folder, n), 'rb') as f:
            m.add_attachment(f.read(), maintype='application', subtype='octet-stream', filename=n)
        os.remove(os.path.join(folder, n))
    with open(os.path.join(folder, name + '.eml'), 'wb') as f:
        f.write(m.as_bytes())
print(len(glob.glob(OUT + '/*/*')), 'файлов')
