"""Экзамен для ИИ: вымышленные комплекты, где часть полей надо не списать, а вывести, как это делает опытный сотрудник. Нужен LibreOffice.
Запуск: make_ekzamen.py ВРЕМЕННАЯ_ПАПКА [n|k|z …], без букв пересоздаются все комплекты.
n1..n6 для настройки, k1..k6 контрольные: по ним правила не подгоняются, в них смотрят только на итог. z1..z6 написаны после настройки, их прогоняют один раз.
В otvet.json у каждого поля: k (откуда ответ: документ, додумать, память, пусто) и что считать верным: est (одно из значений), slova (все слова, «а|б» значит любое), net (этих слов быть не должно), ot/do (дата в промежутке)."""
import glob
import json
import os
import shutil
import subprocess
import sys

import docx
import openpyxl
import pypdfium2
from PIL import ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'app'))
import check  # noqa: E402
from fields import FIELDS  # noqa: E402

OUT, TMP = os.path.join(ROOT, 'primer', 'ekzamen'), sys.argv[1]
NOTE = 'ВЫМЫШЛЕННЫЙ ДОКУМЕНТ ДЛЯ ПРОВЕРКИ ПРОГРАММЫ'
inn = lambda s: next(s + d for d in '0123456789' if check.inn_ok(s + d))
box = lambda n: next(f'TSTU{n:06}{d}' for d in range(10) if check.container_ok(f'TSTU{n:06}{d}'))
boxes = lambda start, n: [box(start + i * 7) for i in range(n)]
pdfs, scans = [], []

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

    def word(self, name, lines, table=None, pdf=False, scan=False):
        doc = docx.Document()
        for x in [NOTE, *lines]:
            doc.add_paragraph(x)
        if table:
            t = doc.add_table(rows=0, cols=len(table[0]))
            for row in table:
                for c, v in zip(t.add_row().cells, row):
                    c.text = v
        if pdf or scan:
            p = os.path.join(TMP, f'{self.name}__{name}.docx')
            (scans if scan else pdfs).append((p, os.path.join(self.dir, name + ('.jpg' if scan else '.pdf'))))
        else:
            p = os.path.join(self.dir, name + '.docx')
        doc.save(p)

    def excel(self, name, rows):
        wb = openpyxl.Workbook()
        for r in [[NOTE], *rows]:
            wb.active.append(r)
        wb.save(os.path.join(self.dir, name + '.xlsx'))

    def text(self, name, text, code='utf-8'):
        with open(os.path.join(self.dir, name), 'w', encoding=code, newline='') as f:
            f.write(NOTE + '\n' + text.strip() + '\n')

    def answer(self, f, memory=(), **fields):
        x = F[f]
        k = {'k': 'память'} if memory else {}
        base = {'number': NO, 'date': NO, 'client': {**words('нашалогистикатест', US_INN), **k}, 'forwarder_name': {**words(check.squash(x['name'])[3 if x['name'].startswith('ООО') else 2:]), **k},
                'forwarder_details': {**words(check.squash(x['name'])[3 if x['name'].startswith('ООО') else 2:], x['inn']), **k}, 'forwarder_inn': {**d(x['inn']), **k},
                'contract': {**words(check.squash(x['contract']), check.squash(x['date'])), **k}, 'registry_number': {**words(check.squash(x['reg'])), **k}, 'empty': d('Нет')}
        want = {**base, **fields}
        assert set(want) == set(FIELDS), (self.name, set(FIELDS) ^ set(want))
        with open(os.path.join(self.dir, 'otvet.json'), 'w', encoding='utf-8') as out:
            json.dump({'company': 'ООО «Наша Логистика Тест»', 'fields': {key: want[key] for key in FIELDS}, 'pamyat': list(memory)}, out, ensure_ascii=False, indent=1)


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
         ready_from=think('28.01.2027'), ready_to=think('31.01.2027'), delivery_from=ANY, delivery_to=d('05.03.2027'), cargo=words('lathe|станк'), gng=think('84581100'), tnved=d('8458112000'), origin=d('Китай'),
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
         ready_from=d('15.02.2027'), ready_to=d('15.02.2027'), delivery_from=ANY, delivery_to=think('25.02.2027'), cargo=words('мукапшеничная'), gng=think('11010000'), tnved=d('1101001500'), origin=think('Казахстан'),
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
         delivery_from=think(ot='04.04.2027', do='07.04.2027'), delivery_to=think(ot='09.04.2027', do='12.04.2027'), cargo=words('крафтлайнер'), gng=think('48041100'), tnved=d('4804111900'), origin=think('Россия'),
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
         delivery_from=think(ot='17.05.2027', do='19.05.2027'), delivery_to=think('19.05.2027'), cargo=words('концентратугольный'), gng=think('27011200'), tnved=d('2701121000'), origin=think('Россия'),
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
         delivery_to=think('20.07.2027'), cargo=words('подшипник'), gng=think('84821000'), tnved=d('8482109008'), origin=think('Россия'), places=think('96'), net_kg=think('72000'), gross_kg=think('74400'), containers=d('4'),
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
         delivery_from=think('27.07.2027'), delivery_to=think('29.07.2027'), cargo=words('карбамид'), gng=think('31021000'), tnved=d('3102101000'), origin=think('Россия'), places=think('1440'), net_kg=think('72000'), gross_kg=think('72144'),
         containers=d('3'), tare_kg=d('2210'), rate=d('74900'), service=words('74900', 'подачуподвыгрузку|подачаподвыгрузку'))

subprocess.run(['soffice', '--headless', '--convert-to', 'pdf', '--outdir', TMP, *[p for p, _ in pdfs + scans]], check=True, capture_output=True)
for p, to in pdfs:
    shutil.move(p[:-4] + 'pdf', to)
for p, to in scans:
    im = pypdfium2.PdfDocument(p[:-4] + 'pdf')[0].render(scale=200 / 72).to_pil().convert('L').rotate(-0.5, fillcolor=255).filter(ImageFilter.GaussianBlur(0.6))
    im.crop((0, 0, im.width, im.height // 2)).save(to, quality=70)
print(len(glob.glob(OUT + '/*/*')), 'файлов')
