"""Вымышленные файлы для вкладки «Список договоров»: сам список, договоры и листы согласования, как их печатает 1С. Нужны LibreOffice и reportlab."""
import json
import os
import subprocess
import sys

import docx
import openpyxl
import pdfplumber
from docx.shared import Pt
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from PIL import Image, ImageFilter
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'app'))
import check  # noqa: E402

OUT = os.path.join(ROOT, 'primer', 'spisok')
NOTE = 'ВЫМЫШЛЕННЫЙ ДОКУМЕНТ ДЛЯ ПРОВЕРКИ ПРОГРАММЫ'
US = 'ООО «Наша Логистика Тест»'
inn = lambda s: next(s + d for d in '0123456789' if check.inn_ok(s + d))
os.makedirs(OUT, exist_ok=True)

# ---------- список
HEAD = ['№ п/п', 'Наименование контрагента', 'Номер договора', 'Дата договора', 'Наименование договора', ' Срок действия договора',
        'Наличие учредительных документов', 'Наличие контрагента в 1С ДО', 'Добавление в 1С ДО', 'Статус согласования    (на согласовании  /  согласован)',
        'Направление итогов согласования ответственным лицам и юристу', 'Добавление листа согласования в папку с  договором', 'Примечания']
D = lambda s: check.to_date(s)
AUTO = '31.12.2026 с автопролонгацией на год'
ROWS = [('ТОО «Пример Агро»', 'ПА-12/2026', D('12.02.2026'), 'Договор транспортной экспедиции', AUTO, 'да', '+', '+', 'согласован', '+', '+', None),
        ('Sample Grain Trading Ltd', 'SG-2026/04', D('03.04.2026'), 'Контракт на организацию перевозок', 'до 31.12.2027', 'да', '+', '+', 'согласован', '+', '+', None),
        ('ООО «Склад Условный»', 'б/н', '-', 'Договор на оказание услуг', 'до исполнения обязательств', 'нет', '+', None, 'не согласован', None, None,
         'Нет приложения с тарифами, контрагент должен прислать новую редакцию'),
        ('АО «Контейнер-Проба»', 'КП-77/26', D('09.09.2026'), 'Договор транспортной экспедиции', 'до 31.12.2027', 'да', '+', '+', 'на согласовании', None, None, None),
        ('ООО «Терминал Образец»', '15-ТО', D('20.10.2026'), 'Договор аренды контейнеров', AUTO, 'да', '+', '+', 'согласован', '+', '+', None)]
wb = openpyxl.Workbook()
ws = wb.active
ws.title = 'Лист1'
thin = Side(style='thin')
for c, (h, w) in enumerate(zip(HEAD, (4.9, 29.4, 16.3, 16.4, 22.1, 14.6, 15.6, 13, 13, 19.3, 15.1, 27.6, 51.4)), 1):
    x = ws.cell(2, c, h)
    x.font, x.fill = Font(name='Cambria', size=10, bold=True), PatternFill('solid', fgColor='DDEBF7')
    ws.column_dimensions[x.column_letter].width = w
for r, row in enumerate(ROWS, 3):
    for c, v in enumerate((r - 2, *row), 1):
        ws.cell(r, c, v).font = Font(name='Calibri', size=11)
    ws.cell(r, 4).number_format = 'mm-dd-yy'
    ws.row_dimensions[r].height = 60
for r in range(2, 21):
    for c in range(1, 14):
        ws.cell(r, c).border = Border(thin, thin, thin, thin)
        if r < 3 + len(ROWS):
            ws.cell(r, c).alignment = Alignment('center', 'center', wrap_text=True)
ws.row_dimensions[2].height = 76.5
wb.save(f'{OUT}/Список договоров.xlsx')


# ---------- листы согласования: «Комментарий» не помещается на страницу и печатается на соседней, длинная строка обрезана краем листа
FONTS = '/usr/share/fonts/truetype/liberation/LiberationSans-'
pdfmetrics.registerFont(TTFont('N', FONTS + 'Regular.ttf'))
pdfmetrics.registerFont(TTFont('B', FONTS + 'Bold.ttf'))
COLS, H, LINE = [28, 39, 145, 271, 376, 441, 503, 569], 841.92, 9.2


def wrap(text, width, font='N', size=8):
    """Как в 1С: по словам, а слово длиннее колонки рвётся без дефиса."""
    lines = ['']
    for word in text.split():
        for ch in ([' '] if lines[-1] else []) + [word]:
            if pdfmetrics.stringWidth(lines[-1] + ch, font, size) <= width:
                lines[-1] += ch
            elif ch != ' ':
                lines.append('')
                for c in ch:
                    if pdfmetrics.stringWidth(lines[-1] + c, font, size) > width:
                        lines.append('')
                    lines[-1] += c
    return [x.strip() for x in lines if x.strip()]


def approval(name, doc, people, frame=True):
    pdf = canvas.Canvas(f'{OUT}/{name}', (595.32, H))
    pdf.setTitle(NOTE)
    title = wrap(f'Внутренний документ "{doc}', 455, 'B', 10)
    rows = [(['Должность', 'Подразделение', 'ФИО', 'Результат', 'Дата', 'Комментарий'], 11)]
    for p in people:
        cells = [wrap(x, COLS[i + 2] - COLS[i + 1] - 3) for i, x in enumerate(p)]
        rows.append((cells, max(20, LINE * max(map(len, cells)) + 1)))

    def page(first, top, shift):
        """first: с какой строки начать; shift: 0 левая половина, 474 правая"""
        y, i = top, first
        if not first:
            pdf.setFont('B', 16)
            pdf.drawString(202 - shift, H - 46, 'Лист согласования')
            pdf.setFont('B', 10)
            for n, x in enumerate(title):
                pdf.drawCentredString(271 - shift, H - 65 - 12 * n, x)
        while i < len(rows) and (y + rows[i][1] < H - 20 or i == first):
            cells, high = rows[i]
            for c in range(6):
                x0, x1 = COLS[c + 1] - shift, COLS[c + 2] - shift
                if x1 <= 29:
                    continue
                pdf.rect(x0, H - y - high, x1 - x0, high)
                if (c == 5) == bool(shift):
                    pdf.setFont('N' if i else 'B', 8)
                    if i:
                        for n, t in enumerate(cells[c]):
                            pdf.drawString(x0 + 1.3, H - y - 8.5 - LINE * n, t)
                    else:
                        pdf.drawCentredString((x0 + x1) / 2, H - y - 8.5, cells[c])
            y += high
            i += 1
        if frame:  # рамка вокруг листа
            pdf.rect(29 if shift else 28, H - y, 538 if shift else 541, y - 29)
        pdf.setFont('N', 6)
        pdf.drawString(40, H - 20, NOTE)
        pdf.showPage()
        return i

    i = 0
    while i < len(rows):
        top = 29 if i else 90
        page(i, top, 0)
        i = page(i, top, 474)
    pdf.save()


LONG = ('В п. 2.4 исключить штраф за простой контейнера свыше 10 суток. В п. 3.1 указать, что Экспедитор несёт ответственность за привлечённых третьих лиц '
        'в полном объёме, а не только в пределах должной осмотрительности. ')
LAWYER = LONG + 'Дополнить п. 5.2 обязанностью предоставлять документы для валютного контроля. ' * 14
approval('1-list-soglasovaniya.pdf', 'Договор №МТ-118/26 от 14.12.2026" АО Магистраль-Тест', [
    ('Менеджер по комплаенс', 'Отдел комплаенс', 'Тестов Тест Тестович', 'Согласовано', '15.12.2026 09:12', ''),
    ('Юрисконсульт', 'Юридический отдел', 'Пробная Анна Ивановна', 'Согласовано', '15.12.2026 16:40', 'Замечаний нет'),
    ('Главный бухгалтер', 'Бухгалтерия', 'Условная Вера Петровна', 'Согласовано', '16.12.2026 11:05', '')])
approval('2-list-s-zamechaniyami.pdf', 'Договор №DR/2026-77 от 09.12.2026" Demo Rail Chongqing Supply Ch...', [
    ('Менеджер по комплаенс', 'Отдел комплаенс', 'Тестов Тест Тестович', 'Согласовано', '10.12.2026 08:46', ''),
    ('Юрисконсульт', 'Юридический отдел', 'Пробная Анна Ивановна', 'Согласовано с замечаниями', '10.12.2026 17:21', LAWYER),
    ('Главный бухгалтер', 'Бухгалтерия', 'Условная Вера Петровна', 'Согласовано с замечаниями', '11.12.2026 11:11', 'С учётом замечаний юрисконсульта, валюта платежа: китайские юани'),
    ('Начальник отдела', 'Отдел перевозок в сообщении с Китаем', 'Примеров Пётр Петрович', 'Согласовано', '14.12.2026 12:01', '')])
REFUSAL = 'Не указан лимит ответственности экспедитора, ставка в приложении не совпадает с заявкой. Вернуть контрагенту на доработку.'
approval('3-list-ne-soglasovan.pdf', 'Договор №КП-77/26 от 09.09.2026" АО Контейнер-Проба', [
    ('Менеджер по комплаенс', 'Отдел комплаенс', 'Тестов Тест Тестович', 'Согласовано', '15.09.2026 10:30', ''),
    ('Юрисконсульт', 'Юридический отдел', 'Пробная Анна Ивановна', 'Не согласовано', '16.09.2026 15:02', REFUSAL),
    ('Главный бухгалтер', 'Бухгалтерия', 'Условная Вера Петровна', 'Согласовано с замечаниями', '16.09.2026 17:45', 'Уточнить порядок зачёта аванса')], frame=False)
approval('5-list-soglasovaniya.pdf', 'Договор №SZ/2026-15 от 16.12.2026" ООО Шэньчжэнь Демо Экзампл Сапп...', [
    ('Менеджер по комплаенс', 'АУП', 'Тестов Тест Тестович', 'Согласовано', '17.12.2026 09:30', ''),
    ('Юрисконсульт', 'Группа перевозок', 'Пробная Анна Ивановна', 'Согласовано с замечаниями', '17.12.2026 14:05', LONG),
    ('Начальник отдела', 'Юридический отдел', 'Образцов Олег Олегович', 'Согласовано с замечаниями', '18.12.2026 10:12', 'Учесть замечания юрисконсульта'),
    ('Главный бухгалтер', 'Бухгалтерия', 'Условная Вера Петровна', 'Согласовано', '18.12.2026 11:40', '')])

# ---------- договоры
FILL = ['Экспедитор обязуется за вознаграждение и за счёт Клиента организовать перевозку грузов в контейнерах железнодорожным транспортом.',
        'Клиент передаёт поручение не позднее чем за 5 рабочих дней до даты погрузки и указывает в нём вес, код груза, станции и ставку.',
        'Экспедитор вправе привлекать третьих лиц и отвечает за их действия как за свои собственные.',
        'Клиент отвечает за достоверность сведений о грузе и возмещает расходы, вызванные неверными сведениями.',
        'Стоимость услуг согласуется в приложениях. Оплата производится в течение 10 рабочих дней после получения счёта.',
        'За просрочку оплаты начисляются пени 0,1 % от суммы долга за каждый день, но не более 10 % от суммы долга.',
        'Простой контейнера сверх нормативного срока оплачивается по тарифам, указанным в приложении.',
        'Стороны обязуются не раскрывать условия договора третьим лицам, кроме случаев, предусмотренных законом.',
        'Споры решаются переговорами, претензия рассматривается в течение 30 дней, затем спор передаётся в суд.',
        'Сторона, для которой наступили обстоятельства непреодолимой силы, сообщает об этом в течение 5 дней.']
EN = ['The Forwarder shall arrange carriage of the goods in containers by rail for a fee and at the expense of the Client.',
      'The Client shall submit the order at least 5 business days before loading and state weight, cargo code, stations and rate.',
      'The Forwarder may engage third parties and shall be liable for them as for itself.',
      'The Client is responsible for the accuracy of the cargo data and shall reimburse the costs caused by incorrect data.',
      'The price is agreed in the annexes. Payment is due within 10 business days after the invoice is received.',
      'A penalty of 0.1 % of the debt per day applies to late payment, but not more than 10 % of the debt.',
      'Container detention beyond the free time is paid at the rates stated in the annex.',
      'The Parties shall not disclose the terms to third parties unless required by law.',
      'Disputes are settled by negotiation, a claim is considered within 30 days, then the dispute is referred to court.',
      'The Party affected by force majeure shall give notice within 5 days.']


def document(paragraphs, table=()):
    d = docx.Document()
    d.styles['Normal'].font.name, d.styles['Normal'].font.size = 'Liberation Serif', Pt(11)
    for x in paragraphs:
        d.add_paragraph(x)
    if table:
        t = d.add_table(rows=0, cols=2)
        t.style = 'Table Grid'
        for row in table:
            for c, x in zip(t.add_row().cells, row):
                c.text = x
    return d


def to_pdf(d, name):
    d.save(f'{OUT}/{name}.docx')
    subprocess.run(['soffice', '--headless', '--convert-to', 'pdf', '--outdir', OUT, f'{OUT}/{name}.docx'], check=True, capture_output=True)
    os.remove(f'{OUT}/{name}.docx')


FWD = f'Акционерное общество «Магистраль-Тест» (АО «Магистраль-Тест»), ИНН {inn("000000303")}'
document([NOTE, 'ДОГОВОР ТРАНСПОРТНОЙ ЭКСПЕДИЦИИ № МТ-118/26', 'г. Москва\t\t\t\t\t\t\t«14» декабря 2026 г.',
          f'{FWD}, именуемое в дальнейшем «Экспедитор», в лице директора Примерова П. П., действующего на основании доверенности № 5 от 11.01.2026, с одной стороны, и '
          f'{US}, именуемое в дальнейшем «Клиент», в лице директора Условного И. И., действующего на основании Устава, с другой стороны, заключили настоящий договор.',
          *[f'{1 + i // 2}.{1 + i % 2}. {x}' for i, x in enumerate(FILL)],
          '6.1. Договор вступает в силу с даты подписания и действует по 31 декабря 2027 года.',
          '6.2. Если за 30 дней до окончания срока ни одна из Сторон не заявит об отказе от договора, он продлевается на каждый следующий календарный год на тех же условиях.',
          '7. Реквизиты сторон', FWD, f'{US}, ИНН {inn("000000101")}']).save(f'{OUT}/1-dogovor.docx')

pairs = [('ДОГОВОР № DR/2026-77\nоб организации железнодорожных перевозок', 'CONTRACT No. DR/2026-77\nfor the organization of rail transportation'),
         ('г. Чунцин, 09.12.2026', 'Chongqing, 09.12.2026'),
         (f'Компания Demo Rail Chongqing Supply Chain Co., Ltd (КНР), далее «Экспедитор», и {US} (Россия), далее «Клиент», заключили настоящий Договор.',
          'Demo Rail Chongqing Supply Chain Co., Ltd (PRC), hereinafter the Forwarder, and Our Logistics Test LLC (Russia), hereinafter the Client, have concluded this Contract.')]
for part in range(1, 7):
    pairs += [(f'{part}.{i + 1}. {a}', f'{part}.{i + 1}. {b}') for i, (a, b) in enumerate(zip(FILL, EN))]
pairs += [('7.1. Настоящий Договор вступает в силу с момента подписания и действует до 31.12.2027, а в части расчётов до полного исполнения обязательств.',
           '7.1. This Contract enters into force upon signing and is valid until 31.12.2027, and with regard to payments until full performance of obligations.'),
          ('7.2. Изменения действительны, если они подписаны обеими Сторонами.', '7.2. Amendments are valid if signed by both Parties.')]
pairs += [(f'8.{i + 1}. {a}', f'8.{i + 1}. {b}') for i, (a, b) in enumerate(zip(FILL, EN))]
to_pdf(document([NOTE], pairs), '2-dogovor-ru-en')

# китайская компания: в начале договора только иероглифы, английское название один раз в реквизитах
CN, CN_EN = '深圳示例供应链有限公司', 'Shenzhen Demo Example Supply Chain Co., Ltd'
ZH = ['货运代理人受委托人委托，以集装箱方式组织铁路货物运输。', '委托人应在装货日前至少五个工作日提交委托书，并注明重量、货物代码、车站和运价。', '货运代理人有权委托第三方，并对其行为负责。',
      '委托人对货物信息的准确性负责，并赔偿因信息错误而产生的费用。', '服务价格以附件约定为准，收到发票后十个工作日内付款。']
pairs = [('ДОГОВОР ТРАНСПОРТНОЙ ЭКСПЕДИЦИИ\n№ SZ/2026-15', '货运代理合同\n编号 SZ/2026-15'), ('г. Шэньчжэнь, 16.12.2026', '深圳，2026年12月16日'),
         (f'{CN} (КНР), именуемая в дальнейшем «Экспедитор», и {US} (Россия), именуемое в дальнейшем «Клиент», заключили настоящий Договор.',
          f'{CN}（中国，以下简称“货运代理人”）与 {US}（俄罗斯，以下简称“委托人”）签订本合同。')]
for part in range(1, 9):
    pairs += [(f'{part}.{i + 1}. {a}', f'{part}.{i + 1}. {b}') for i, (a, b) in enumerate(zip(FILL, ZH))]
pairs += [('9.1. Договор вступает в силу с даты подписания и действует до 31.12.2027.', '9.1. 本合同自签字之日起生效，有效期至2027年12月31日。'),
          (f'Экспедитор: {CN}\n{CN_EN}\nAddress: Demo Road 8, Shenzhen, China\nBank: Demo Example Bank Co., Ltd', f'货运代理人：{CN}\n地址：中国深圳市示例路8号'),
          (f'Клиент: {US}\nNasha Logistika Test LLC\nМосква, ул. Примерная, д. 10', f'委托人：{US}\n地址：俄罗斯莫斯科')]
to_pdf(document([NOTE], pairs), '5-dogovor-ru-cn')

to_pdf(document([NOTE, 'ДОГОВОР', 'оказания складских услуг', 'г. Новосибирск\t\t\t\t\t\t20 декабря 2026 г.',
                 f'Индивидуальный предприниматель Образцова Мария Тестовна, именуемая в дальнейшем «Исполнитель», и {US}, именуемое в дальнейшем «Заказчик», заключили договор о нижеследующем.',
                 '1. Исполнитель принимает на хранение и выдаёт грузы Заказчика, производит погрузку и разгрузку контейнеров.',
                 '2. Услуги оплачиваются по счетам в течение 5 рабочих дней.',
                 '3. Договор вступает в силу с даты подписания и действует до полного исполнения Сторонами своих обязательств.',
                 'Исполнитель: ИП Образцова М. Т.', f'Заказчик: {US}']), 'skan')
with pdfplumber.open(f'{OUT}/skan.pdf') as pdf:  # распечатали и отсканировали
    page = pdf.pages[0].to_image(resolution=200).original.convert('L')
os.remove(f'{OUT}/skan.pdf')
page = page.rotate(0.7, Image.BICUBIC, fillcolor=255).filter(ImageFilter.GaussianBlur(0.6))
page.save(f'{OUT}/4-dogovor-skan.pdf', 'PDF', resolution=200, quality=60)

with open(f'{OUT}/otvet.json', 'w', encoding='utf-8') as f:
    json.dump({'company': US, 'contracts': {
        '1-dogovor.docx': {'partner': 'АО «Магистраль-Тест»', 'number': 'МТ-118/26', 'date': '14.12.2026', 'title': 'Договор транспортной экспедиции',
                           'term': '31.12.2027 с автопролонгацией на год'},
        '2-dogovor-ru-en.pdf': {'partner': 'Demo Rail Chongqing Supply Chain Co., Ltd', 'number': 'DR/2026-77', 'date': '09.12.2026',
                                'title': 'Договор об организации железнодорожных перевозок', 'term': 'до 31.12.2027'},
        '5-dogovor-ru-cn.pdf': {'partner': CN_EN, 'number': 'SZ/2026-15', 'date': '16.12.2026', 'title': 'Договор транспортной экспедиции', 'term': 'до 31.12.2027'},
        '4-dogovor-skan.pdf': {'partner': 'ИП Образцова Мария Тестовна', 'number': 'б/н', 'date': '20.12.2026', 'title': 'Договор оказания складских услуг',
                               'term': 'до исполнения обязательств'}},
        'sheets': {'1-list-soglasovaniya.pdf': 'согласован', '2-list-s-zamechaniyami.pdf': 'согласован', '3-list-ne-soglasovan.pdf': 'не согласован',
                   '5-list-soglasovaniya.pdf': 'согласован'},
        'refusal': REFUSAL, 'lawyer': LAWYER.strip()}, f, ensure_ascii=False, indent=1)
