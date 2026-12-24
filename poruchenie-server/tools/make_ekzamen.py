"""Экзамен для ИИ: вымышленные комплекты, где часть полей надо не списать, а вывести, как это делает опытный сотрудник. Нужен LibreOffice.
Запуск: make_ekzamen.py ВРЕМЕННАЯ_ПАПКА [n|k|z|v|w|x …], без букв пересоздаются все комплекты.
n1..n6 для настройки. k1..k6 и z1..z6 были контрольными до 24.12.2026, потом их ошибки разобраны. v1..v6 и w1..w6 написаны до этого разбора; x1..x6 написаны до разбора ошибок в w и остаются контрольными: в них смотрят только на итог.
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

    def word(self, name, lines, table=None, pdf=False, scan=False, grid=False, after=()):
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

    def answer(self, f, memory=(), company='ООО «Наша Логистика Тест»', **fields):
        x = F[f]
        k = {'k': 'память'} if memory else {}
        base = {'number': NO, 'date': NO, 'client': {**words('нашалогистикатест', US_INN), **k}, 'forwarder_name': {**words(check.squash(x['name'])[3 if x['name'].startswith('ООО') else 2:]), **k},
                'forwarder_details': {**words(check.squash(x['name'])[3 if x['name'].startswith('ООО') else 2:], x['inn']), **k}, 'forwarder_inn': {**d(x['inn']), **k},
                'contract': {**words(check.squash(x['contract']), check.squash(x['date'])), **k}, 'registry_number': {**words(check.squash(x['reg'])), **k}, 'empty': d('Нет')}
        want = {**base, **fields}
        assert set(want) == set(FIELDS), (self.name, set(FIELDS) ^ set(want))
        with open(os.path.join(self.dir, 'otvet.json'), 'w', encoding='utf-8') as out:
            json.dump({'company': company, 'fields': {key: want[key] for key in FIELDS}, 'pamyat': list(memory)}, out, ensure_ascii=False, indent=1)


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
         delivery_to=think(ot='16.09.2027', do='19.09.2027'), cargo=words('motor|электродвигател'), gng=think('85015200'), tnved=d('8501523000'), origin=d('Китай'), places=d('96'), net_kg=d('21600'), gross_kg=d('22848'), containers=think('1'),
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
         cargo=words('плиты', 'osb|осб'), gng=think('44101200'), tnved=d('4410121000'), origin=think('Россия'), places=think('240'), net_kg=think('259000'), gross_kg=think('263000'), containers=d('10'), tare_kg=NO, rate=d('187900'), service=words('охрана', 'провознаяплата'))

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
         route=words('мерсин', 'новороссийск', 'ростов'), destination=words('rostov|ростов'), ready_from=think('14.09.2027'), ready_to=think('14.09.2027'), delivery_from=ANY, delivery_to=ANY, cargo=words('taps|fittings|смесител|арматур'), gng=think('84818000'), tnved=d('8481801900'),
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
         route=words('абакан', 'наушки', 'уланбатор'), destination=words('уланбатор', k='додумать'), ready_from=think('27.09.2027'), ready_to=think('27.09.2027'), delivery_from=NO, delivery_to=NO, cargo=words('гречнев', 'круп'), gng=think('11042900'), tnved=d('1104299000'), origin=think('Россия'),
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

subprocess.run(['soffice', '--headless', '--convert-to', 'pdf', '--outdir', TMP, *[p for p, _ in pdfs + scans]], check=True, capture_output=True)
for p, to in pdfs:
    shutil.move(p[:-4] + 'pdf', to)
for p, to in scans:
    im = pypdfium2.PdfDocument(p[:-4] + 'pdf')[0].render(scale=200 / 72).to_pil().convert('L').rotate(-0.5, fillcolor=255).filter(ImageFilter.GaussianBlur(0.6))
    im.crop((0, 0, im.width, im.height // 2)).save(to, quality=70)
print(len(glob.glob(OUT + '/*/*')), 'файлов')
