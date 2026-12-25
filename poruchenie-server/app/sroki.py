"""Сроки: когда груз готов, когда его ждут, сколько суток он в пути. Понимает «19–21 июля», «первая декада сентября», «до конца месяца мая», «June 7-9, 2027», «2027/8/3»."""
import calendar
import re
from datetime import date, timedelta

from check import MONTHS, to_date
from strany import ITEM, RUB, low

READY = r'(?<!под)готов|(?<!заявка )(?<!заявку )подготов(?!ил)|(?:упаку\w+|упакован\w*|соб[еи]р\w+|собран(?!и[еяюй])\w*|изготов\w+|произвед\w+|выпуст\w+|выпущен\w*|скомплект\w+|укомплект\w+|доступн\w*|\bналив\b|\bналь[её]м|затарим)(?:\s+[а-я]+)?\s*(?::\s*|\s(?:к|с|со|до|на|от)\s+|\s)(?=\d{1,2}(?:[.\s–-]|\sи\s))|(?:дат[ауы]|срок\w*)\s+(?:[а-я]+\s+)?(?:сдвиг|сдвин|перен[ео]с|смещ|смест)\w*|(?:сдвигаемся|переносимся)\s+на(?=\s+\d)|заявк\w*\s+на\s+(?=\d{1,2}(?:\s*[-–—]\s*\d{1,2})?[.\s][\dа-я])|(?:парти|отправк)[а-я]*(?:\s*[:–-]|\s+(?=\d{1,2}(?:\s*(?:и|,)\s*\d{1,2})?\s+[а-я]{3,8}))|подать\s+(?:[а-я\d]+\s+){0,4}(?:контейнер|вагон|платформ|машин|порожн|под погруз)|(?:вагон|машин|контейнер|платформ)\w* нуж|предъявл|сдач[а-я]*\s+(?:груз[а-я]*\s+|контейнер[а-я]*\s+)?(?:к|для)\s+(?:перевозк|отправк)|сда(?:дим|[её]м|ть|дут)\s+(?:груз|контейнер[а-я]*)\s+(?:к\s+перевозк|на\s+станци|на\s+терминал)|затарк|затарив|stuffing|dispatch|отгру[зж]|погру[зж]|грузи[мтл]|грузить|вывоз|вывез|подач|подад|загру[зж]к|загрузим|загружа|забра|забир|забер|забор\b|отправк|отправля|отправ(?:им|ить|ят)\b|отправлени|отда(?:ть|ст|дут|дим|ет|ют)\b|предоставлени\w* груз|постановк\w*(?: \w+)? под|(?:выход|уход|отход|отправлен)\w* (?:поезд|судн|состав)|(?:поезд|судно|состав) (?:уходит|уйдет|выходит|выйдет|отходит|отойдет)|лежит на складе|на складе с(?= \d)|ready|readiness|loading|shipment|pick ?-?up|\betd\b|\bcrd\b|departure|departs?\b|collect(?:ion|ed)|available from|ex-?works date'
ARRIVE = r'(?<!пре)достав|прибы(?!\w* (?:порожн|пуст))|прибуд|привез|привоз|довез|довоз|выгруз|разгруз|получить (?:груз|товар|надо|нужно|хо[тч]|должн)|приед|придет|(?:груз|товар|контейнер|их|его|получател|покупател|склад|терминал)[а-я]*\s+(?:[а-я]+\s+){0,2}(?:жд[еу]т|ожида[ею]т)|(?:жд[еу]т|ждем|ожида[ею]т|ожидаем)\s+(?:груз|товар|контейнер|их\b|его\b)|(?:жд[еу]т|ждем|ожида[ею]т|ожидаем)\s+(?:не поз[а-я]+|до|к|максимум)\s+(?=\d)(?![^.;]*(?:ответ|ставк|предложен|подтвержд|счет|документ|договор|котиров|заявк))|срок\w* поставки|поставить|груз нужен|получател\w* (?:[а-я]+ )?(?:прим[еу]т|принима|готов принять)|(?:на|встать на|под) выгрузк|груз\w* (?:[а-я]+ )?(?:был|будет|быть|быть должен|должен быть|нужен) (?:уже )?(?:у|в|на)\b|успеть|deliver|arriv|\beta\b|\brad\b|\breach\b|due date'
SOON = r'нуж[а-я]* (?:[а-я]+ ){0,3}(?:до|к) (?=\d|конц|начал)|получить|долж[а-я]+ быть|привезти'  # слабые слова: решают, если других нет
DAYS = r'(?:сут|дн|ден|day)'
MONTH = r'(январ|феврал|март|апрел|ма[йяе]|июн|июл|август|сентябр|октябр|ноябр|декабр)[а-я]*'
YEAR = r'(?:\s*(\d{4})(?!\d))?'
TO = r'\s*(?:г\w*\.?\s*)?(?:по|до|to|till|until|[-–—])\s*'
NUMERIC = r'(\d{1,2})[./](\d{1,2})(?:[./](\d{4}|\d{2}))?(?!\d|[./]\d|\s*(?:т\b|тн\b|тонн|кг|kg|м\b|м3|м³|куб|мм\b|см\b|%|руб|₽|час|литр|[xх×*]\s?\d))'
PERIODS = [  # в скобках: какие группы это день, месяц, год начала и конца
    (re.compile(NUMERIC + TO + NUMERIC), (1, 2, 3, 4, 5, 6)),
    (re.compile(rf'(?<![\d.,/])(\d{{1,2}})(?:\s*,\s*\d{{1,2}})*\s*(?:[-–—]|по|до|и|или|либо|,)\s*{NUMERIC}'), (1, 3, 4, 2, 3, 4)),
    (re.compile(rf'(\d{{1,2}})\s+{MONTH}{YEAR}{TO}(\d{{1,2}})\s+{MONTH}{YEAR}'), (1, 2, 3, 4, 5, 6)),
    (re.compile(rf'(\d{{1,2}}){TO}(\d{{1,2}})\s+{MONTH}{YEAR}'), (1, 3, 4, 2, 3, 4)),
    (re.compile(rf'{MONTH}{YEAR}[^.;|\d]{{0,20}}(\d{{1,2}}){TO}(\d{{1,2}})\s+числ'), (3, 1, 2, 4, 1, 2)),
    (re.compile(rf'(?<![\d.])(\d{{1,2}})(?:\s*,\s*\d{{1,2}})*\s*(?:,|или|либо|и)\s*(\d{{1,2}})\s+{MONTH}{YEAR}'), (1, 3, 4, 2, 3, 4)),  # «14, 16 и 18 августа», «20 или 21 сентября»
    (re.compile(rf'(\d{{1,2}})\s+{MONTH}{YEAR}'), (1, 2, 3, 1, 2, 3)),
    (re.compile(NUMERIC), (1, 2, 3, 1, 2, 3))]
CASES = 'января февраля марта апреля мая июня июля августа сентября октября ноября декабря'.split()
ENGLISH = r'\b(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\b\.?'
TH = r'(?:st|nd|rd|th)?'
PARTS = (  # часть месяца: первый и последний день, 0 это конец месяца
    (r'(?:перв\w+|1-?[яй]?|i) декад\w*', 1, 10), (r'(?:втор\w+|2-?[яй]?|ii) декад\w*', 11, 20), (r'(?:трет\w+|последн\w+|3-?[яй]?|iii) декад\w*', 21, 0), (r'перв\w+ половин\w*', 1, 15), (r'втор\w+ половин\w*', 16, 0),
    (r'перв\w+ недел\w*', 1, 7), (r'последн\w+ недел\w*', -6, 0), (r'начал[оеау]', 1, 10), (r'середин\w*', 11, 20), (r'кон(?:ец|це|ца|цу)', 21, 0), (r'течени[еи]', 1, 0))
FIX = re.compile(r'поправк|уточнен|уточняем|перенос|перенес|сдви[гн]|передви|отложи|изменил|изменени[яе] (?:к|по|в) (?:заяв|пись)|поменял|меняется|меняются|(?<![а-я])(?:по|из)?меня(?:ем|ю)\b|увеличи|уменьши|сократи|скорректир|исправ|вместо|теперь|а не \d|(?:прошл|прежн|стар)\w+ (?:[а-я]+ )?не (?:бер|счит|учит|смотр)|не берите|опечатк|ошибл[аи]?с|неверн|неправильн|правильн\w* (?:код|вес|дат|срок|адрес|номер|количеств|числ|так)|(?:код|вес|дат|срок|адрес|номер|количеств|числ)[а-я]* (?:[а-я]+ )?правильн|correction|revised|amend|updated|changed to|postpone|reschedul|instead of')
COUNT = {w: n for n, words in enumerate(('один одного одном одним', 'два двух две двумя', 'три трех тремя', 'четыре четырех четырьмя', 'пять пяти пятью', 'шесть шести шестью', 'семь семи семью', 'восемь восьми восемью',
                                         'девять девяти девятью', 'десять десяти десятью', 'одиннадцать одиннадцати', 'двенадцать двенадцати'), 1) for w in words.split()}
COUNT |= {w: n for n, w in enumerate('one two three four five six seven eight nine ten eleven twelve'.split(), 1)}
ANY = rf'(?:\d+(?:[ \u00a0]\d{{3}})*(?:[.,/]\d+)*(?:\s*[-–—]\s*\d+(?:[.,/]\d+)*)?(?:-?(?:го|ого|ое|е|й|х|ти|ми|му))?|{"|".join(sorted(COUNT, key=len, reverse=True))})(?![а-яa-z\d])'
THING = rf'{ANY}(?:\s*(?:контейнер\w*|ктк|шт\w*\.?|единиц\w*|мест\w*|мешк\w*|рулон\w*|пал+ет\w*|пакет\w*|короб\w*|ящик\w*|биг-?бэг\w*|боч[ек]\w*|пач\w*|кип\w*|{MONTH}|числ\w*|тонн\w*|т\b|кг|containers?|units?|\d{{4}}(?!\d)(?:\s*г\w*\.?)?))*'
OLD = [(re.compile(rx), new) for rx, new in (  # как люди пишут о переменах: прежнее значение убирается, остаётся новое
    (rf'\(\s*(?:ранее|раньше|прежде|было|был|была)\W{{1,3}}(?:[а-я]+\s+){{0,2}}{THING}\s*\)', ' '),
    (rf'\bне\s+{THING}\s*,?\s*а\s+(?=(?:уже\s+|на\s+)?{ANY})', ' '),
    (rf'\s*,?\s*\bа\s+не\s+(?:на\s+)?{THING}', ' '),
    (rf'\bвместо\s+(?:(?:прежн|заявленн|заказанн|запланированн|указанн|согласованн)\w+\s+|ранее\s+[а-я]+\s+)*{THING}', ' '),
    (rf'((?:перен[оеё]с|сдви[гн]|передви|отлож|поменя|меня[ею]|измен)[^.;|\d]{{0,60}}?)\bс[о]?\s+{THING}\s+(на)\s+(?={ANY})', r'\1'),
    (rf'((?:увелич|уменьш|сокра[тщ]|измен|поменя)[^.;|\d]{{0,60}}?)\bс[о]?\s+{THING}\s+(?:на|до)\s+(?={ANY})', r'\1'),
    (rf'\b(?:раньше\s+|ранее\s+)?был[оаи]?\s+(?:[а-я]+\s+)?{THING}\s*[,;–—-]*\s*(?:а\s+)?(?:стало|станет|теперь|будет|нужно|надо)\s+(?=(?:[а-я]+\s+)?{ANY})', ' '),
    (rf'(?<![а-я])(?:добав|прибав|убра|убав|сня)[а-я]*\s+(?:ещ[её]\s+)?{ANY}(\s+[а-я-]{{3,}})?\s*,?\s*(?:и\s+|а\s+|теперь\s+)*(?:стало|станет|итого|всего|будет|получ[а-я]+|выходит|осталось)\s+({ANY})(?!\s*[а-я])', r'\2\1'),  # «добавили 10 мешков, стало 902»
    (rf'(?<![а-я])(?:добав|прибав|убра|убав|сня)[а-я]*\s+(?:ещ[её]\s+)?{THING}\s*,?\s*(?:и\s+|а\s+|теперь\s+)*(?:стало|станет|итого|всего|получ[а-я]+|выходит|осталось)\s+(?={ANY})', ' '),  # «убрали 4 ящика, осталось 60 ящиков»
    (rf'{THING}\s*(?:→|->|=>)\s*(?={ANY})', ' '),
    (rf'\binstead\s+of\s+{THING}', ' '), (rf'\bnot\s+{THING},?\s*but\s+(?={ANY})', ' '), (rf',?\s*\bnot\s+{THING}', ' '),
    (rf'((?:chang|increas|mov|postpon|reduc|shift|reschedul|amend)[^.;|\d]{{0,60}}?)\bfrom\s+{THING}\s+to\s+(?={ANY})', r'\1'))]


NOUN = (r'(?P<n>(?:[а-я-]+(?:ых|их)\s+)?(?:контейнер[а-я]*|ктк|мест[а-я]*|мешк[а-я]*|рулон[а-я]*|пал+ет[а-я]*|пакет[а-я]*|короб[а-я]*|ящик[а-я]*|биг-?бэг[а-я]*|боч[ек][а-я]*|пач[а-я]*|кип[а-я]*|бухт[а-я]*|тонн[а-я]*|т|кг|kg|tons?|containers?|packages?|pallets?|bags?)(?![а-яa-z])'
        r'(?:\s*(?:по\s*)?(?:20|40|45)(?:\s?(?:hc|hq|dc|dv|gp)\b|[\s-]*(?:ти|х)?[\s-]*фут[а-я]*)?(?!\d))?)')
ASIDE = r'(?:(?!погруз|дат|числ|номер|ставк|цен|срок|вагон|платформ|рейс|парти|load|date)[а-яa-z-]+\s+){0,4}?'  # «просим подать только»
BARE = rf'(?P<b>{ANY})(?=\s*(?:[,;!)]|\.(?!\d)|$|\s(?:а|и|но|так как|потому)\s))'
CARRY = [(re.compile(rx), new) for rx, new in (  # «вместо пяти контейнеров везём четыре»: новое число стоит без слова, оно осталось у прежнего
    (rf'(?:\bвместо|\binstead\s+of)\s+(?:(?:прежн|заявленн|заказанн|запланированн|указанн|согласованн)\w+\s+|ранее\s+[а-я]+\s+)*{ANY}\s*{NOUN}(?P<g>\s*,?\s*{ASIDE}){BARE}', r'\g<g>\g<b> \g<n>'),
    (rf'\bне\s+{ANY}\s*{NOUN}\s*,?\s*а\s+(?P<g>{ASIDE}){BARE}', r'\g<g>\g<b> \g<n>'), (rf'\bnot\s+{ANY}\s*{NOUN}\s*,?\s*but\s+(?P<g>{ASIDE}){BARE}', r'\g<g>\g<b> \g<n>'),
    (rf'\b(?:раньше\s+|ранее\s+)?был[оаи]?\s+(?:[а-я]+\s+)?{ANY}\s*{NOUN}\s*[,;–—-]*\s*(?:а\s+)?(?P<g>(?:стало|станет|теперь|будет|нужно|надо)\s+{ASIDE}){BARE}', r'\g<g>\g<b> \g<n>'),
    (rf'{ANY}\s*{NOUN}\s+(?:меня|замен|исправ|измен|сокра|уменьш|увелич)[а-я]+\s+(?:на|до)\s+{BARE}', r'\g<b> \g<n>'),
    (rf'(?P<g>(?:увелич|уменьш|сокра[тщ]|измен|поменя)[^.;|\d]{{0,60}}?)\bс[о]?\s+{ANY}\s*{NOUN}\s+(?:на|до)\s+{BARE}', r'\g<g>\g<b> \g<n>'),
    (rf'(?P<g>(?:chang|increas|reduc|amend)[^.;|\d]{{0,60}}?)\bfrom\s+{ANY}\s*{NOUN}\s+to\s+{BARE}', r'\g<g>\g<b> \g<n>'),
    (rf'{ANY}\s*{NOUN}\s*(?:→|->|=>)\s*{BARE}', r'\g<b> \g<n>'),
    (rf'\bиз\s+{ANY}\s*{NOUN}\s*,?\s*(?P<g>(?:(?!сним|отмен|отказ|убир|убер|убра|исключ|не\s|без\s)[а-яa-z-]+\s+){{1,3}}?){BARE}', r'\g<g>\g<b> \g<n>'),  # «из пяти контейнеров поедут четыре»
    (rf'(?:\bв\s+(?:заявке|письме|заказе)|заявлено|заказывали|заказали|просили|планировали|писали)\s+(?P<w>(?:[а-я]+\s+){{0,2}}){ANY}\s*{NOUN}\s*[,;–—-]*\s*(?:а\s+|но\s+)?(?P<g>{ASIDE}){BARE}', r'\g<w>\g<g>\g<b> \g<n>'),  # «в заявке 5 контейнеров, а нужно 4»
    (rf'(?<!\d ){ANY}\s*{NOUN}\s+не\s+[а-я]+\s*,\s*(?:а\s+|но\s+)?(?P<g>{ASIDE}){BARE}', r'\g<g>\g<b> \g<n>'),  # «пять контейнеров не наберём, будет четыре»
    (rf'(?P<b>(?<![\d.,])(?<!\d ){ANY})\s*,?\s*(?:а\s+не|вместо|instead\s+of|not)\s+{ANY}\s*{NOUN}', r'\g<b> \g<n>'))]


def latest(t):
    """«7 контейнеров, а не 5», «с 22 на 27 сентября», «не 5, а 7»: остаётся только новое значение. t: строка маленькими буквами."""
    if re.search(r'\d|' + '|'.join(COUNT), t):
        for rx, new in CARRY:
            t = rx.sub(new, t)
        for rx, new in OLD:
            t = rx.sub(new, t)
    return t


ORDINALS = {w + e: n for n, w in enumerate('перв втор треть четверт пят шест седьм восьм девят десят одиннадцат двенадцат тринадцат четырнадцат пятнадцат шестнадцат семнадцат восемнадцат девятнадцат двадцат'.split(), 1) for e in ('ого', 'его', 'ое', 'ому', 'ым')} | {'тридцатого': 30, 'тридцатое': 30, 'тридцатому': 30}
ORDINAL = re.compile(rf'(?<![а-я])(?:(двадцать|тридцать)\s+)?({"|".join(sorted(ORDINALS, key=len, reverse=True))})\s+(?={MONTH})')

NTHS = {w: n for n, w in enumerate('first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth twenty-first twenty-second twenty-third twenty-fourth twenty-fifth twenty-sixth twenty-seventh twenty-eighth twenty-ninth thirtieth thirty-first'.split(), 1)}


def _month(word):
    return next(i for i, x in enumerate(MONTHS, 1) if word.startswith(x))


NAMES = re.compile(r'(\b(?:ООО|АО|ПАО|ЗАО|ОАО|ТОО|ИП|ОсОО|ЧП|ГУП|ФГУП|МУП)\s*)[«"“][^»"”\n]{1,80}[»"”]')  # ООО «1 Мая»
STREETS = re.compile(r'(\b(?:ул|улица|пр|пр-т|просп|проспект|пер|переулок|ш|шоссе|бул|бульвар|наб|набережная|пл|площадь|проезд|мкр|микрорайон)\b\.?\s*)(?:им\.?\s*)?(?:\d{1,3}(?:-?[а-я]{1,3})?\s+(?:лет\s+)?)?[А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)*')  # ул. 8 Марта


def plain(text):
    """Даты, записанные по-разному, приводятся к виду «7-9 июня 2027» или «03.08.2027». Буквы становятся строчными, названия компаний и улиц пропадают: в них бывают даты."""
    t = low(STREETS.sub(r'\1', NAMES.sub(r'\1«»', text)))
    t = re.sub(r'(\d[\s-]*фут)\.', r'\1', re.sub(r'(?<![а-я])ктк(?![а-я])', 'контейнер', t))
    t = ORDINAL.sub(lambda m: f'{ORDINALS[m[2]] + (20 if m[1] and m[1].startswith("двад") else 30 if m[1] else 0)} ', t)  # «первого июня», «двадцать пятого мая»
    t = re.sub(r'(?<![\d./-])(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})(?!\d)日?', lambda m: f'{int(m[3]):02}.{int(m[2]):02}.{m[1]}' if 1990 < int(m[1]) < 2100 and 0 < int(m[2]) < 13 else m[0], t)
    t = re.sub(rf'(?<!\d)(\d{{1,2}})-?(?:го|ого|е|ое)(?=(?:(?:\s*,|\s+и)\s*\d{{1,2}}(?:-?(?:го|ого|е|ое))?)+\s+{MONTH})', r'\1', t)  # «14-го, 15-го и 16-го августа»
    t = re.sub(rf'(?<!\d)(\d{{1,2}}\s+)({MONTH})({YEAR}[^.;|\d]{{0,40}}?\b(?:с|со|до|по|к)\s+\d{{1,2}})-?(?:го|ого|му|ому)\b(?!\s+(?:январ|феврал|март|апрел|ма|июн|июл|август|сентябр|октябр|ноябр|декабр))', r'\1\2\4 \2', t)  # «13 августа, с 14-го можно вывозить»
    t = re.sub(rf'(?<!\d)(?P<a>\d{{1,2}}\s+(?P<m>{MONTH})(?P<y>{YEAR})(?:(?!вместо|\bне\b)[^.;|\d]){{0,90}}?\s)(?P<b>\d{{1,2}})-?(?:го|ого|му|ому|е|ое)(?=\s*(?:[,.;!)]|$))', r'\g<a>\g<b> \g<m>\g<y>', t)  # «выставим груз 8 ноября, последний контейнер уйдёт 10-го»
    t = re.sub(rf'(?:\bв\s+)?(?:(?:начал|середин|конц|конец)[а-я]*\s+)?({MONTH}){YEAR}\s*[,(]?\s*((?:с\s+)?\d{{1,2}}\s*(?:по|до|[-–—])\s*\d{{1,2}})[\s-]*числ[а-я]*\)?', lambda m: f'{m[4]} {m[1]}{" " + m[3] if m[3] else ""}', t)  # «в конце января, с 28 по 31 число»
    t = re.sub(r'[«"“](\d{1,2})[»"”](?=\s+[а-я])|(?<!\d)(\d{1,2})-?(?:го|ого|е|ое|му|ому)\b(?=\s+(?:по|до|[а-я]{3,8}\b))', lambda m: m[1] or m[2], t)
    t = re.sub(r'(?<!\d)(\d{1,2})\s*[./ ]\s*(i{1,3}|iv|v|vi{1,3}|ix|x|xi{1,2})\s*[./ ]\s*(\d{4})(?!\d)', lambda m: f'{int(m[1]):02}.{"i ii iii iv v vi vii viii ix x xi xii".split().index(m[2]) + 1:02}.{m[3]}', t)  # «14.VIII.2027»
    if re.search(ENGLISH, t):
        t = re.sub(rf'\b(?:the\s+)?({"|".join(sorted(NTHS, key=len, reverse=True))})\s+(?:of\s+)?(?={ENGLISH})', lambda m: f'{NTHS[re.sub(r"[ -]+", "-", m[1])]} ', t)  # «on the fourteenth of June»
        t = re.sub(rf'({ENGLISH})\s+(?:the\s+)?({"|".join(sorted(NTHS, key=len, reverse=True))})\b', lambda m: f'{m[1]} {NTHS[re.sub(r"[ -]+", "-", m[3])]}', t)
        ru = lambda word: CASES['jan feb mar apr may jun jul aug sep oct nov dec'.split().index(word[:3])]
        year = lambda y: f' {y if len(y) == 4 else "20" + y}' if y else ''
        t = re.sub(rf'(?<!\d)(\d{{1,2}}){TH}\s*(?:[-–—]|to|and|till)\s*(\d{{1,2}}){TH}[\s-]+(?:of\s+)?{ENGLISH},?(?:[\s-]*(\d{{4}})(?!\d))?', lambda m: f'{m[1]}-{m[2]} {ru(m[3])}{year(m[4])}', t)
        t = re.sub(rf'(?<!\d)(\d{{1,2}}){TH}[\s-]+(?:of\s+)?{ENGLISH},?(?:[\s-]*(\d{{4}})(?!\d)|[\s-]?(\d{{2}})(?![\d:]|\s?[a-z]))?', lambda m: f'{m[1]} {ru(m[2])}{year(m[3] or m[4])}', t)
        t = re.sub(rf'{ENGLISH}\s*(\d{{1,2}}){TH}(?:\s*(?:[-–—]|to|and|till)\s*(\d{{1,2}}){TH})?(?!\d),?(?:\s*(\d{{4}})(?!\d))?', lambda m: f'{m[2]}{"-" + m[3] if m[3] else ""} {ru(m[1])}{year(m[4])}', t)
    t = re.sub(r'\b(перв|последн)\w+\s+числ\w*', lambda m: ('первой' if m[1] == 'перв' else 'последней') + ' неделе', t)
    if 'числ' not in t:
        for rx, first, last in PARTS:
            def days(m, first=first, last=last):
                end = calendar.monthrange(int(m[3] or 2028), _month(m[2]))[1]  # год ещё не известен: пусть будет 29 февраля, _day поправит
                a, b = (first if first > 0 else end + first), last or end
                return (f'до {1 if "начал" in m[0] else 15 if "середин" in m[0] else b} {CASES[_month(m[2]) - 1]}' if m[1] else f'{a}-{b} {CASES[_month(m[2]) - 1]}') + (f' {m[3]}' if m[3] else '')
            t = re.sub(rf'(?<![а-яa-z\d])((?:до|к|не позднее|не позже)\s+)?(?:{rx})\s+(?:месяца\s+)?{MONTH}{YEAR}', days, t)
    return t


def _day(year, month, day):
    """«Конец февраля» без года записан как 29-е, в обычном году это 28-е."""
    return date(year, month, 28 if (month, day) == (2, 29) and not calendar.isleap(year) else day)


def written(text):
    """Дата самого документа: по ней видно год, если в тексте только день и месяц."""
    out = []
    for line in plain(text[:3000]).split('\n')[:25]:
        for m in re.finditer(rf'(?<![\d.,/])(?:{NUMERIC}|(\d{{1,2}})\s+{MONTH}\s*(\d{{4}}))(?!\d)', line):
            before = line[max(0, m.start() - 80):m.start()]
            if (m[3] or m[6]) and not re.search(r'договор|contract|устав|доверенност|agreement', before):
                try:
                    day = date(int(m[3]) + (2000 if len(m[3]) == 2 else 0), int(m[2]), int(m[1])) if m[3] else date(int(m[6]), _month(m[5]), int(m[4]))
                except ValueError:
                    continue
                named = re.search(r'\b(?:от|дата|date|dated|когда|отправлено|sent)\b\W{0,4}$', before)
                if named or not re.search(f'{READY}|{ARRIVE}|действ|до |по ', line):
                    out.append((not named, day))
    return min(out, key=lambda x: x[0])[1] if out else None


STAMP = re.compile(r'\s*(?:\[\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?,?\s+\d{1,2}:\d{2}(?::\d{2})?\]\s*|\d{1,2}[./]\d{1,2}[./]\d{2,4},?\s+\d{1,2}:\d{2}(?::\d{2})?\s*[-–—]\s*(?=[^\n:]{2,40}:)'
                   r'|[А-ЯЁA-Z][^\n:\[\d]{1,40},?\s+\[\d{1,2}[./]\d{1,2}[./]\d{2,4},?\s+\d{1,2}:\d{2}(?::\d{2})?\]:?\s*)')  # «[12.02.2028, 10:15] Ольга:» в чате это время сообщения


def _kept(m, before):
    """Слово о погрузке из вырезанной середины: «21 июня начинаем отгружать картон, закончить должны 23 июня» → «21 июня - 23 июня отгружать»"""
    word = None if re.search(f'{READY}|{ARRIVE}', before) else re.search(READY, m.string[m.end(1):m.end()])
    return f' {word[0].strip()}' if word else ''


def _joined(m):
    """«готовы 28 сентября, срок вывоза 1 октября» → «28 сентября - 1 октября». Но не «заявка от 28 сентября» и не когда второй срок раньше первого."""
    a, b = (re.match(rf'(\d{{1,2}})(?:[./](\d{{1,2}})|\s+{MONTH})?(?:[./\s]+(\d{{2,4}}))?', x) for x in (m[1], m[2]))
    if not a or not b or not (a[2] or a[3]) or not (b[2] or b[3]):
        return m[0]
    when = lambda x: (int(x[2]) if x[2] else _month(x[3]), int(x[1]))
    before = re.split(r'[,;|]\s', m.string[:m.start()])[-1]
    if re.search(rf'(?:\bот|№\s*\S*|\bоплат\w*|письм\w*|\bсчет\w*)\W*$|{PAPERS}|\bоплат|\bплатеж', before) or re.search(ARRIVE, before) and re.search(TAKEN, m[0]) or a[4] and b[4] and int(a[4]) % 100 != int(b[4]) % 100 or when(b) < when(a) and not (when(a)[0] > 10 and when(b)[0] < 3):
        return m[0]
    return f'{m[1]} - {m[2]}' + _kept(m, before)


def _swapped(m):
    """«до 17 декабря, доступны с 13 декабря» → «13 декабря - 17 декабря», если первая дата и правда раньше второй"""
    def when(x):
        a = re.match(rf'(\d{{1,2}})(?:[./](\d{{1,2}})|\s+{MONTH})(?:[./\s]+(\d{{2,4}}))?', x)
        return a and (int(a[4] or 0) % 100, int(a[2]) if a[2] else _month(a[3]), int(a[1]))
    last, first = when(m[1]), when(m[2])
    return f'{m[2]} - {m[1]}' if last and first and first[0] == last[0] and first[1:] < last[1:] else m[0]


def _pieces(line):
    """Предложения, а в таблице пары «название | значение»."""
    line = STAMP.sub('', line, count=1) if STAMP.match(line) else line
    line = re.sub(r'^\W*(?:\d|1\d)(?:\.\d){1,3}\.?(?=\s+[^\W\d])|^\W*(?:\d|1\d)(?:\.\d{1,2}){1,3}\.(?=\s+[^\W\d])', '', line)  # «2.4. Клиент обязан» это номер пункта, а не дата
    line = re.sub(r'(?<=\d)\s*(?:г|года?)\.\s+(?=[А-ЯЁA-Z])', ' г\n', re.sub(r'(?<=[\w.,/)-]\d)\.\s+(?=[А-ЯЁA-Z][а-яёa-z]{3,})', '\n', line))  # «14 августа 2027 г. Срок доставки…» это два предложения
    t = BACK.sub(_swapped, CLOSE.sub(_joined, LATER.sub(_joined, BEFORE.sub(_joined, UNTIL.sub(_joined, LAST.sub(lambda m: f'{m[1]} - {m[3]}' + _kept(m, m.string[:m.start()]), SPAN.sub(r'\1 - \2', re.sub(r'(?<=\d)\s*(г|года?)\.', ' г', latest(plain(line))))))))))  # «начало 14.08.2027, конец 18.08.2027»
    out = ['']
    for cell in t.split(' | '):
        if re.search(r'\d', out[-1]) and not re.search(r'\d', cell):
            out.append('')
        out[-1] += ' | ' * bool(out[-1]) + cell
    return [x for part in out for x in re.split(r'(?:(?<=[а-яa-z»)])|(?<=\d{4}))[.;!]\s+|\n', part)]


CUT = re.compile(r'\s*[,;]\s+(?=\D)|\s+(?:а|но|и)\s+(?=[а-яa-z]{3,})|\s+[-–—/]\s+(?=[а-яa-z])|\s+and\s+(?=[a-z]{3,})')
FROM, TILL = r'(?:начал\w*|start\w*|begin\w*|(?<![а-яa-z])(?:с|после|не (?:ранее|раньше))|from)', r'(?:не (?:позднее|позже)|окончани\w*|кон(?:ец|ца|цом)|заверш\w*|крайн\w*|end\w*|finish\w*|(?<![а-яa-z])(?:по|до)|till|until|not? later than|\bto)'
ONE_DATE = r'(?:\d{1,2}[./]\d{1,2}(?:[./](?:\d{4}|\d{2}))?|\d{1,2}\s+[а-я]{3,8}(?:\s+\d{4})?)'
LAST = re.compile(rf'({ONE_DATE})(?:\s*г\w*\.?)?((?:(?!{ARRIVE}|срок|вместо)[^.;|\d]){{0,90}}?\b(?:последн|законч|заканч|заверш|last\b|latest\b)\w*(?:(?!{ARRIVE}|срок|вместо)[^.,;|\d]){{0,40}}?)\s({ONE_DATE})')  # «начнём грузить 6 декабря, последний контейнер отдадим 9 декабря»
WEEKDAY = r'(?:(?:в\s+)?(?:понедельник|вторник|сред|четверг|пятниц|суббот|воскресень)[а-я]*,?\s+|(?:пн|вт|ср|чт|пт|сб|вс)\.?,?\s+)?'
TAKEN = r'(?:(?:погруз|загруз|отгруз|груз[ия]|забор(?=а?(?![а-я]))|забра|забир|забер|вывез|вывоз|увез|увоз|отправ|уйти|уехать|уйд[её]т|освободи)[а-я]*|(?:pick|load|collect|ship|dispatch|remove)(?:ed)?(?:\s?-?up)?(?![a-z]))'
MUST = r'(?:нужно|надо|можно|необходимо|просим|просьба|следует|обязательно|должн[а-я]*(?:\s+быть)?|желательно|планируем|прошу|please|(?:must|should)(?: be)?|to be|(?:needs?|has|have) to(?: be)?)'
IT = r'(?:груз|товар|контейнер[а-я]*|его|их|всё|все|весь|всю партию|партию|со склада|с терминала|с завода|с площадки|it|them|(?:the\s+)?(?:goods|cargo|containers?))'
LATEST = rf'(?:(?:самый\s+)?крайн[а-я]+\s+(?:срок|день|дата|число)|последн[а-я]+\s+(?:срок|день|дата|число)|срок(?=\s+(?:{TAKEN}))|сам(?:ое|ый)\s+поздн[а-я]+(?:\s+(?:срок|день|дата))?|дедлайн|deadline|cut-?off|latest(?:\s+(?:date|shipment|loading|day))?|last\s+(?:date|day))(?:\s+(?:для\s+|of\s+|for\s+)?(?:{TAKEN}|shipment|loading|pick-?up))?'
UNTIL = re.compile(rf'({ONE_DATE})(?:\s*г\w*\.?)?(?:\s*[,;(]\s*|\s+[-–—]\s+)?(?:\s*(?:и|а|но)\s+)?(?:\s*(?:{MUST}|{IT})\s+){{0,3}}(?<![а-яa-z])(?:(?:{TAKEN})(?:\s+(?:{MUST}|{IT})){{0,3}}\s+(?:до|по|к|не позднее|не позже|by|until|till|before|not? later than)\s+|{LATEST}\s*[-–—:]?\s*(?:это\s+)?(?:(?:до|по|не позднее|не позже|is|by)\s+)?){WEEKDAY}({ONE_DATE})')  # «контейнеры подадим 17 мая, погрузка до 19 мая», «готовы 28 сентября, срок вывоза 1 октября»
BEFORE = re.compile(rf'({ONE_DATE})(?:\s*г\w*\.?)?\s*[,;(]\s*(?:и\s+|а\s+)?(?:до|не позднее|не позже)\s+{WEEKDAY}({ONE_DATE})(?:\s*г\w*\.?)?\s+(?:(?:{MUST}|{IT})\s+){{0,3}}(?:{TAKEN})(?![а-я])')  # «отгрузка 24 мая, до 26 мая контейнеры должны уйти»
CLOSE = re.compile(rf'({ONE_DATE})(?:\s*г\w*\.?)?\s*[,;(]\s*(?:и\s+|но\s+)?(?:не позднее|не позже|самое позднее|not? later than|at the latest|latest)\s+{WEEKDAY}({ONE_DATE})(?!(?:\s*г\w*\.?)?[\s,]*(?:[а-яa-z]+\s+){{0,3}}(?:{ARRIVE}|пришл|направ|сообщ|подтверд|оплат|документ|оригинал|сч[её]т|ответ))')  # «Loading: 11 August, not later than 13 August»
LATER = re.compile(rf'({ONE_DATE})(?:\s*г\w*\.?)?\s*[,;(]\s*(?:и\s+|а\s+|но\s+)?(?:позже|позднее|после|дольше|дольше чем до)\s+{WEEKDAY}({ONE_DATE})(?:\s*г\w*\.?)?\s+[^.;\d]{{0,40}}?(?:\bне\s+(?:смож|мож|получ|буд|держ|хран|успе|примут|прим)|нельзя|невозможн|поздно|некуда|негде|прост[оа]й|платн|закрыва|закрыт)')  # «заберёте 14 декабря, позже 15 декабря держать не сможем»
SPAN = re.compile(rf'({FROM}(?:\s+[а-я]+){{0,2}}\W{{0,4}}{ONE_DATE})(?:\s*г\w*\.?)?\W{{1,4}}(?:(?:и|но)\s+)?{TILL}(?:\s+[а-я]+){{0,2}}\W{{0,4}}({ONE_DATE})')

BACK = re.compile(rf'(?<![а-яa-z])(?:до|по|не (?:позднее|позже)|till|until)\s+({ONE_DATE})(?:\s*г\w*\.?)?\W{{1,4}}(?:(?!{ARRIVE})[а-я]+\s+){{0,3}}(?:с|со|не (?:ранее|раньше)|from)\s+({ONE_DATE})(?!\s+(?:до|по)\s+\d)')  # «забрать до 17 декабря, доступны с 13 декабря»


MONTHLY = re.compile(r'(кон(?:ец|це|ца|цу)|начал[оеау]|середин[а-я]*|(?:перв|втор|трет|последн)[а-я]+\s+(?:половин|декад|недел)[а-я]*)\s+(?:(этого|текущего|данного|сего|следующего|будущего)\s+(?:же\s+)?)?месяца(?!\s+(?:январ|феврал|март|апрел|ма[йя]|июн|июл|август|сентябр|октябр|ноябр|декабр))', re.I)


NEAR = re.compile(r'(?<![а-яё])(сегодня|завтра|послезавтра)(?![а-яё])', re.I)
BARE_DAY = re.compile(r'(?<![\d.,/№-])(\d{1,2})(?:-?(?:го|ого|му|ому|е|ое)(?![а-я])|\s+числ[оау]\b)(?!\s*(?:№|договор|приложени|контейнер|вагон|пункт|пут|этаж|склад|причал|заказ|поезд|цех|квартал|числ|дн|сут|груз|фут))')


SAME = re.compile(rf'(?<![\d.,/])(\d{{1,2}})(?:[./](\d{{1,2}})(?!\d)|\s+{MONTH}(?![а-яё]))(?:[./\s]+20\d\d)?(?:\s*г\.)?(?:[^\d.;|]|(?<=[а-я]{{3}})\.(?=\s[а-я])){{1,60}}?\s(?:позже|позднее|после|до|по|к)\s+(\d{{1,2}})(?:-?(?:го|ого|му|ому|е|ое)(?![а-я])|\s+числ[оау]\b)(?!\s*(?:№|договор|приложени|контейнер|вагон|пункт|пут|этаж|склад|причал|заказ|поезд|цех|квартал|числ|дн|сут|груз|фут))', re.I)


def _which(line, when):
    """«Груз готов 7 февраля, ждём его до конца месяца»: месяц виден из даты перед этими словами, а если её нет, из даты письма."""
    def month(m):
        seen = [int(a) if a else _month(b) for a, b in re.findall(rf'(?<![\d.,/])\d{{1,2}}(?:[./](\d{{1,2}})(?!\d)|\s+{MONTH})', low(line[:m.start()]))]
        n = when and when.month % 12 + 1 if low(m[2] or '') in ('следующего', 'будущего') else seen[-1] if seen else when and when.month
        return f'{m[1]} {CASES[n - 1]}' if n and 0 < n < 13 else m[0]

    def soon(m):  # «груз готов 22-го»: ближайшее 22-е после даты письма
        n = int(m[1])
        return f'{n} {CASES[(when.month - 1 + (n < when.day)) % 12]}' if 0 < n < 32 else m[0]
    def same(m):
        a, b = int(m[1]), int(m[4])
        n = int(m[2]) if m[2] else _month(low(m[3]))
        return m[0][:m.start(4) - m.start()] + f'{b} {CASES[(n - 1 + (b < a)) % 12]}' if 0 < n < 13 and 0 < b < 32 and (b - a) % 31 < 16 else m[0]
    if when and NEAR.search(low(line)):  # «груз готов завтра», но не «завтра пришлём договор»
        parts = re.split(r'((?<=[а-яё\d»)])[,;.!]\s+)', line)
        line = ''.join(NEAR.sub(lambda m: f'{(d := when + timedelta(days=("сегодня", "завтра", "послезавтра").index(low(m[1])))).day} {CASES[d.month - 1]}', x)
                       if re.search(READY + r'|забра|забир|забер|вывез|вывоз|груз', low(x)) and not re.search(PAPERS + r'|пришл|направ|сообщ|подтверд|ответ|уточн|ставк|данны|позвон', low(x)) else x for x in parts)
    if when and not re.search(rf'\d\s*[./]\s*\d|(?<![а-я]){MONTH}', low(line)):
        line = BARE_DAY.sub(soon, line)
    else:  # «заберёте 14 декабря, позже 15-го держать не сможем»
        line = SAME.sub(same, line)
    return MONTHLY.sub(month, line)


def _full(line):
    """Первая дата с годом: в документе без своей даты по ней виден год остальных. «Груз готов 31 января 2028 года, ждём до конца февраля»"""
    m = re.search(rf'(?<![\d.,/])(\d{{1,2}})(?:[./](\d{{1,2}})[./]|\s+{MONTH}\s*)(\d{{4}})(?!\d)', plain(line))
    try:
        return m and date(int(m[4]), int(m[2]) if m[2] else _month(m[3]), int(m[1]))
    except ValueError:
        return None


def _dated(s):
    return any(rx.search(s) for rx, _ in PERIODS)


PAPERS = r'\b(?:документ|оригинал|инвойс|сч[её]т(?!чик)|сертификат|деклараци|доверенност|пропуск|закрывающ|накладн|оплат[аыу]\b|предоплат|аванс)'
GOODS = r'груз|товар|контейнер|ктк|вагон|погру[зж]|загру[зж]|отгру[зж]|парти|порожн|готовност|доставк|прибыти|достав[ия]т'


def _about(part, words):
    """В одном предложении бывает и срок готовности, и срок доставки. Остаётся только кусок с датами, который относится к нужному слову."""
    marks = [(m.start(), m.end(), rx) for rx in (READY, ARRIVE) for m in re.finditer(rx, part)]
    if words not in (READY, ARRIVE):
        return part if re.search(words, part) else ''
    if not marks:
        return part if words == ARRIVE and re.search(SOON, part) else ''
    clauses, out, last = [c for c in CUT.split(part) if not (re.search(PAPERS, c) and not re.search(GOODS, c))], [], None  # «дату погрузки сообщим позже, документы будут 10 февраля»
    about = [{rx for rx in (READY, ARRIVE) if re.search(rx, c)} or ({ARRIVE} if re.search(SOON, c) else set()) for c in clauses]
    direct = any(a == {words} and _dated(c) for a, c in zip(about, clauses))
    for i, c in enumerate(clauses):
        mine = about[i] or last or (about[i + 1] if i + 1 < len(clauses) and len(re.findall('[а-яa-z]{3,}', c)) < 5 and not direct else set())
        if _dated(c):
            if len(mine) == 2:
                c = _nearest(c, words)
            elif mine != {words}:
                c = ''
            out += [c] if c else []
        last = about[i] or last
    return ', '.join(out)


def _nearest(part, words):
    """Без запятых: «погрузка 14 августа доставка 25 сентября», «10 марта вывоз 25 марта прибытие»"""
    marks = sorted([(m.start(), m.end(), rx) for rx in (READY, ARRIVE) for m in re.finditer(rx, part)])
    before = _dated(part[:marks[0][0]])  # дата стоит перед словом
    for i, (start, end, rx) in enumerate(marks):
        if rx == words:
            piece = part[marks[i - 1][1] if i else 0:start] if before else part[start:next((s for s, _, other in marks[i + 1:] if other != rx), len(part))]
            if _dated(piece):
                return piece
    return ''


MONEY = r'\bставк|' + RUB
DEAL = r'\W*(?:договор(?!\W{0,3}заявк|\s*[|:]|\w*\s+(?:поставк|купли|подряд|аренд|страхован|хранен))|(?:коммерческое|ценовое) предложение|дополнительное соглашение|протокол|тариф|(?:приложение|спецификация)(?![^\n]{0,40}\bк\s+(?:заявк|заказ|поручени|инвойс|накладн|упаковочн))(?!\s+(?:груза|товара)\b))\b'  # договор, приложение или тариф, а не заявка


def deal(text):
    """Договор, приложение или тариф, а не заявка. «Договор № 5 от…» отдельной строкой посреди письма это ссылка на договор."""
    t = low(text)
    if re.search('именуем', t):
        return True
    lines = [x for x in t.split('\n') if x.strip()]
    at = next((i for i, x in enumerate(lines) if re.match(DEAL, x)), None)
    asks = next((i for i, x in enumerate(lines) if re.match(r'\W*(?:заявк|запрос|заказ|поручени|перевозка\s+(?:груза\s+)?(?:№\s*)?\d|письмо|просьба|инструкци|отгрузочн|request|booking|shipping|order|re:|fw|тема|кому:|от:)', x)), None)
    if at and re.match(r'\W*договор', lines[at]) and any(re.match(r'\W*(?:дата\s*:|date\s*:|добр(?:ый|ое|ого)\b|здравствуй|уважаем|коллеги|привет|прос(?:им|ьба)|прошу|dear\b|hello|hi\b|good\s)', x) for x in lines[:at]):  # «Добрый день! … Договор № 5 от …» это письмо
        return False
    return at is not None and (asks is None or at < asks) and at < 12


def named(line):
    """Какие дни названы в строке: {(день, месяц)}. «2 700 рулонов, готовность 10 декабря» это только 10 декабря, а «письмо от 1 марта» не в счёт."""
    t, out = latest(plain(STAMP.sub('', line, count=1) if STAMP.match(line) else line)), set()  # время сообщения в чате это не срок
    t = re.sub(rf'\bот\s+(?:\d{{1,2}}[./]\d{{1,2}}(?:[./]\d{{2,4}})?|\d{{1,2}}\s+{MONTH}(?:\s+\d{{4}})?)', ' ', t)
    out |= {(int(a), int(b)) for a, b in re.findall(r'(?<![\d.,/])(\d{1,2})[./](\d{1,2})(?![\d/]|[.,](?![23]\d(?!\d))\d{1,2}(?!\d))(?:[./]\d{2,4})?', t)}
    for m in re.finditer(r'(?<![\d.,/])((?:\d{1,2}\s*(?:,|или|либо|и|-|–|—|по|до)\s*)+)\d{1,2}[./](\d{1,2})(?!\d)', t):  # «с 8 по 12.11»
        out |= {(int(x), int(m[2])) for x in re.findall(r'\d+', m[1]) if 0 < int(m[2]) < 13}
    for m in re.finditer(rf'(?<![\d.,/])((?:\d{{1,2}}(?:-?(?:го|е|ого|ое))?\s*(?:,|и|-|–|—|по|до)\s*(?:и\s+|с\s+)?)*\d{{1,2}})(?:-?(?:го|е|ого|ое))?\s+{MONTH}', t):
        out |= {(int(x), _month(m[2])) for x in re.findall(r'\d+', m[1])}
    return out


def _clause(part, m):
    """Часть предложения с этой датой: «Ставка 139 000 нас устраивает, отгружаем 1 марта» → «отгружаем 1 марта»"""
    left, right = part[:m.start()], part[m.end():]
    a = max(left.rfind(', '), left.rfind('; '))
    here = left[a + 1:] if a >= 0 and re.search('[а-яa-z]{4}', left[a + 1:]) else left
    b = re.search(r'[,;]\s', right)
    return here + part[m.start():m.end()] + (right[:b.start()] if b else right)


def stated(docs, day):
    """Где в письмах и заявках стоит эта дата, если это не дата самого документа, не срок тарифа и не про бумаги и оплату: (файл, строка) или None"""
    word = CASES[day.month - 1]
    rx = re.compile(rf'(?<![\d.,/-])0?{day.day}(?:\s*[-–—]\s*\d{{1,2}})?(?:[./]0?{day.month}(?!\d)|\s+{word})(?:[./\s]+(\d{{4}}|\d{{2}}(?![\d.:])))?|(?<![\d.,/])\d{{1,2}}\s*[-–—]\s*0?{day.day}(?:[./]0?{day.month}(?!\d)|\s+{word})(?:[./\s]+(\d{{4}}|\d{{2}}(?![\d.:])))?')
    for name, text in docs:
        for line in text.split('\n'):
            for part in _pieces(line):
                for m in rx.finditer(part):
                    year = m[1] or m[2]
                    if (not year or int(year) % 100 == day.year % 100) and (re.search(r'(?:сдвиг|сдвин|перен[ео]с|смещ|смест)\w*\s+(?:[а-я]+\s+){0,2}на\s*$', part[:m.start()]) or not re.search(r'(?:\bот|\bдата|\bdated?|№\s*\S*|\bsent|отправлено|\bна)\W{0,4}$', part[:m.start()])) and not re.search(f'{MONEY}|{PAPERS}|действ|договор|заявк|приложени|письм', _clause(part, m)):
                        return name, line
    return None


DAYS = r'^\W*(?:даты?(?: (?:отправки|перевозки|рейса))?|период(?: (?:отправки|перевозки))?|сроки|когда|when|dates?)\s*(?:[:|]|[-–—=]*>+|[-–—](?=\s))'  # «Даты: 15.11.2027 – 19.11.2027», а о погрузке и доставке ни слова


def _turned(text):
    """Столбец «Дата погрузки» с датой строкой ниже → «Дата погрузки: 07.06.2027»"""
    rows = [[c.strip() for c in x.split(' | ')] for x in text.split('\n')]
    return [f'{head}: {value}' for a, b in zip(rows, rows[1:]) if len(a) == len(b) > 2 and not any(re.search(r'\d{3}', c) for c in a)
            for head, value in zip(a, b) if re.search(f'{READY}|{ARRIVE}|дат', low(head)) and re.fullmatch(r'\d{1,2}[./]\d{1,2}[./]\d{2,4}(?:\s*[-–—]\s*\d{1,2}[./]\d{1,2}[./]\d{2,4})?', value)]


START = r'(?<!под)готов|доступн|изготов|упаков|собран|ready|readiness|available|начал'  # отсюда груз можно забирать


def periods(docs, words):
    """Сроки рядом с нужными словами: [(с, по, файл, строка, взят ли год из даты документа)]. «до 5 марта» это (None, дата)."""
    out, edges, late = [], [], []
    for name, text in docs:
        dated, paper = written(text), deal(text) or 'предмет договора' in low(text)
        for line in [*text.split('\n'), *([] if paper else _turned(text))]:
            when = dated or _full(line)
            for part in _pieces(_which(line, when)):
                priced = re.search(MONEY, part)
                if not (part := _about(part, words)) or re.search(MONEY, part) or priced and (paper or re.search(r'\bпри\b|\bдля\b|действ|услови', part)):
                    continue  # «ставка 139 000 на отгрузку до 1 марта» это срок тарифа, а «ставка устраивает, отгружаем 1 марта» это срок груза
                for rx, groups in PERIODS:
                    m = next((m for m in rx.finditer(part) if not re.search(r'(\bот|№\s*\S*)\s*$', part[:m.start()])), None)
                    if m:
                        break
                else:
                    continue
                end = m
                while (gap := re.match(r'\s*(?:г\.?\s*)?(?:,|;|(?:и|или|либо|and|or)\b|(?=\())\s*(?:(?:и|или|либо|and|or)\s+)?(?:\(?(?:возможно|можно|максимум|максимально|край|при необходимости|в крайнем случае|запасн\w+(?: день| дата| вариант)?|резервн\w+(?: день| дата)?|possibly|or)(?:\s+и)?\s*[-–—:]?\s*)?', part[end.end():])) and groups[:3] == groups[3:] and (more := rx.match(part, end.end() + gap.end())):
                    end = more  # «14 августа, 16 августа и 18 августа»: с первой даты по последнюю
                days, guessed = [], False
                for x, (d, mon, y) in ((m, groups[:3]), (end, groups[3:])):
                    month = int(x[mon]) if x[mon].isdigit() else _month(x[mon])
                    year = x[y] or end[groups[5]] or m[groups[2]]
                    guessed = guessed or not year
                    try:
                        if year:
                            days.append(date(int(year) + (2000 if len(year) == 2 else 0), month, int(x[d])))
                        elif when:
                            day = _day(when.year, month, int(x[d]))
                            days.append(day if (when - day).days < 60 else _day(when.year + 1, month, int(x[d])))
                    except ValueError:
                        pass
                if len(days) == 2 and days[1] < days[0] and m[groups[2]] and not end[groups[5]]:  # «с 25 декабря 2027 года по 5 января»
                    days[1] = days[1].replace(year=days[1].year + 1)
                elif len(days) == 2 and days[1] < days[0] and days[0].month > 10 and days[1].month < 3 and not m[groups[2]] and not end[groups[5]]:  # «груз готов 28 декабря, забрать до 5 января»
                    days[1] = _day(days[0].year + 1, days[1].month, days[1].day)
                if len(days) == 2 and days[0] <= days[1]:
                    after, before = part[end.end():], part[:m.start()]
                    limit = days[0] == days[1] and (re.search(r'(\bдо|не позднее|не позже|\bк|\bby|until|before|later than)\W*$', part[:m.start()]) or re.match(r'\W{0,3}(?:не поздн?ее|не позже|крайн|at the latest|latest)', after))
                    out.append((None if limit else days[0], days[1], name, line, guessed))
                    side = days[0] == days[1] and ('end' if re.search(r'(?:окончани|конец|конца|заверш|\bend\b|finish)[^|:]*[|:]?\W*$|(?:\bпо|\bto)\W*$', before) else 'start' if re.search(r'(?:начал|\bstart)[^|:]*[|:]?\W*$|(?:\bс|\bfrom)\W*$', before) else '')
                    edges.append(side or '')
                    late.append(bool(limit) or days[0] == days[1] and bool(re.search(rf'(?:{LATEST}|\bсрок\w*\s+{TAKEN})[^|:\d]{{0,25}}[|:]?\W*$', before)))
    if sorted(edges) == ['end', 'start']:  # «Готовность с: 14.08.2027», строкой ниже «Готовность по: 18.08.2027»
        first, last = out if edges[0] == 'start' else out[::-1]
        if first[0] and first[0] <= last[1]:
            out = [(first[0], last[1], *first[2:4], first[4] or last[4])]
    ready, last = ([x for x, y in zip(out, late) if y == z] if len(late) == len(out) else [] for z in (False, True))
    if words == READY and len({x[:2] for x in ready}) == 1 == len({x[1] for x in last}) and ready[0][0] == ready[0][1] and 0 < (last[0][1] - ready[0][0]).days <= 45 and (re.search(START, low(ready[0][3])) or re.search(TAKEN, low(last[0][3]))):
        out = [(ready[0][0], last[0][1], *ready[0][2:4], ready[0][4] or last[0][4])]  # «Готовность | 09.08.2027», строкой ниже «Крайний срок вывоза | 13.08.2027»
    places = [m and m[1] for x in out for m in [re.match(r'\W*(?:\d{1,2}[.)]\s*)?(погрузк|загрузк|отгрузк|забор|вывоз)[а-я]*\s+(?:груза\s+)?(?:со?|в|из|от|на)\s+(?=[а-я])', low(x[3]))]]
    if words == READY and len(out) > 1 and None not in places and len(set(places)) == 1 and len({x[3] for x in out}) == len(out) and len({x[2] for x in out}) == 1 and all(x[0] for x in out) and (max(x[1] for x in out) - min(x[0] for x in out)).days < 15:
        out = [(min(x[0] for x in out), max(x[1] for x in out), *out[0][2:4], any(x[4] for x in out))]
    items = [x for x in out if re.match(ITEM, low(x[3]))]
    if len(items) > 1 and len({x[2] for x in items}) == 1 and all(x[0] for x in items):  # «1-й контейнер: погрузка 15.02», «2-й контейнер: погрузка 16.02»
        out = [x for x in out if x not in items] + [(min(x[0] for x in items), max(x[1] for x in items), *items[0][2:4], any(x[4] for x in items))]
    return out


MANY = rf'(\d{{1,3}}|{"|".join(sorted(COUNT, key=len, reverse=True))})(?:\s*(?:[-–—]|до|to)\s*(\d{{1,3}}|{"|".join(sorted(COUNT, key=len, reverse=True))}))?(?![а-яa-z\d])(?:\s*\([^)\d]*\))?'
UNIT = r'(?:-?(?:ти|х|и))?\s*(?:календарн\w+ |полн\w+ |calendar )?(сут|дн|ден|day|недел|week)'
WAY = r'(?:транзит\w*|в пути|(?:срок\w*|врем\w+) (?:доставк|перевозк|транспортиров|следован|хода|движени)\w*|transit|\bt/t\b|доставк\w*|доставим|доставить|довез\w+|довоз\w*|доехать|доедет|доедут|дойд[её]т|дорог\w+|груз (?:идет|едет|придет)|ехать|delivery(?: time| period)?|lead time)'
TRANSIT = [re.compile(rx) for rx in (
    rf'{WAY}[^\d\n;]{{0,60}}?(?<![\d.,/№-]){MANY}\s*{UNIT}', rf'(?<![\d.,/№-]){MANY}\s*{UNIT}\w*\s+(?:в пути|в дороге|на дорогу|на доставку|на перевозку|транзит|transit|хода|от станции|от погрузки до)',
    rf'{WAY}[^\d\n;|:]{{0,25}}?(сут|дн|ден|day|недел|week)[^\d\n;|:]{{0,20}}[|:]\s*{MANY}\W*(?:$|\|)', rf'через\s+{MANY}\s*{UNIT}\w*\s+(?:после|с даты|со дня|с момента|от)\s+(?:даты\s+)?(?:отгруз|погруз|отправ|выезд|выход)')]
OTHER = r'просроч|\bпен[яи]|штраф|оплат|\bсчет|претензи|хранени|прост[оа][йя]|документ|(?:после|с момента|с даты) (?:доставк|прибыти|выгрузк)|уведомл|чем за|до начала|пользовани|возврат|банковск|рабочих дн|payment|invoice|free time|demurrage'  # другие сроки в сутках


def transit(docs):
    """(от, до, файл, строка): сколько суток груз в пути. Сказанное в заявке или приложении важнее общих слов договора."""
    out = []
    for name, text in docs:
        deal = bool(re.search(r'именуем|предмет договора|\(далее\W', low(text)))
        for line in text.split('\n'):
            t = re.sub(r'(?<=[а-я])\.(?=\s*[а-я\d|:)])', '', latest(low(line)))  # «ориент. 25 сут. в пути»
            for part in re.split(r'[.!]\s+(?=\D)', t):
                if re.search(OTHER, part) or not (m := next((m for rx in TRANSIT if (m := rx.search(part))), None)):
                    continue
                unit = next(x for x in m.groups() if x and re.fullmatch(r'сут|дн|ден|day|недел|week', x))
                a, b = [x for x in m.groups() if x != unit]
                days = [(int(x) if x.isdigit() else COUNT[x]) * (7 if unit in ('недел', 'week') else 1) for x in (a, b or a)]
                if 0 < days[0] <= days[1] <= 150:
                    out.append((deal, *days, name, line))
    return min(out, key=lambda x: x[0])[1:] if out else None


SPELL = r'(?:-?(?:ти|х|и))?\s*(?:календарн\w+ |полн\w+ |(рабоч)\w+ )?(сут|дн|ден|day|недел|week)'
LASTS = [re.compile(rx) for rx in (
    rf'(?:погруз|загруз|отгруз|грузи|затар|\bнее\b|\bнего\b|\bэто\b)[^.;|\d]{{0,40}}?(?:займ[её]т|займут|занимает|продлится|продолжится|длится|уйд[её]т|уходит|потребуется|понадобится|рассчитан[а-я]*|в течение|ид[её]т|будет идти)\s+(?:на\s+|около\s+|примерно\s+)?{MANY}\s*{SPELL}',
    rf'(?:погрузк|загрузк|отгрузк|грузи(?:м|ть|ться)\b)[а-я]*\s*(?:(?:будем|будут|планируем)\s+|[-–—:|]\s*)?{MANY}\s*{SPELL}',
    rf'\bна\s+(?:погрузку|загрузку|отгрузку)\s+(?:(?:нужно|надо|закладываем|планируем|дайте)\s+)?{MANY}\s*{SPELL}',
    rf'(?=.*(?:погруз|загруз|отгруз|грузи))(?!.*(?:достав|в пути|дорог|следован)).*?(?:займ[её]т|займут|занимает|продлится|продолжится|уйд[её]т)\s+(?:на\s+\w+\s+|около\s+|примерно\s+)?{MANY}\s*{SPELL}')]


def lasts(docs):
    """Сколько дней грузят: «начало погрузки 15 февраля, на неё уйдёт три дня» → (3, рабочие ли дни, файл, строка) или None"""
    for name, text in docs:
        for line in text.split('\n'):
            for part in map(low, re.split(r'[.!]\s+(?=[А-ЯЁA-Z])', line)):
                if re.search(OTHER.replace('|рабочих дн', '') + r'|после|с момента|через|бесплатн|свободн|норматив|льготн|сверх|законч|оконч|заверш', part) or not (m := next((m for rx in LASTS if (m := rx.search(part))), None)):
                    continue
                n = m[2] or m[1]
                n = (int(n) if n.isdigit() else COUNT[n]) * (7 if m[4] in ('недел', 'week') else 1)
                if 1 < n <= 31:
                    return n, bool(m[3]), name, line
    return None


def last_day(start, days, working=False):
    """Последний день погрузки: три дня с 15 февраля это 15, 16 и 17 февраля."""
    end = start
    while days > 1:
        end += timedelta(1)
        days -= not working or end.weekday() < 5
    return end


HEAD = re.compile(r'\W*(?:от|от кого|from)\s*:\s*\S')
META = re.compile(r'\W*(?:дата|date|sent|отправлено|когда|кому|to|cc|копия|тема|subject)\s*:')
WROTE = re.compile(r'(?:(?:на)?писал\(?а?\)?|(?:на)?писали|пишет|wrote)\s*:\s*$|^\W*-{2,}\s*(?:исходное|пересыла|original|forwarded)')
CHAT = re.compile(r'\s*\[?\s*(?:[^\n:\[\d]{2,40},?\s+\[?)?(\d{1,2})[./](\d{1,2})(?:[./](\d{4}|\d{2}))?,?\s+(?:в\s+)?\d{1,2}:\d{2}')


def letters(text):
    """Переписка по письмам или сообщениям чата, от старых к новым: [(дата или None, текст)]"""
    lines, cuts, chat = text.split('\n'), [], False
    quoted = [bool(re.match(r'\s*>', x)) for x in lines]
    lines = [re.sub(r'^\s*(?:>\s?)+', '', x) for x in lines]
    for i, line in enumerate(lines):
        t = low(line)
        if i and quoted[i] and not quoted[i - 1] and any(x.strip() for x in lines[:i]):  # «> 3 контейнера, погрузка 10 марта»: старое письмо под новым ответом
            cuts.append(i)
            continue
        if CHAT.match(line) and not META.match(t) and not HEAD.match(t):
            chat = True
            cuts.append(i)
        elif WROTE.search(t) or HEAD.match(t) and any(META.match(low(x)) for x in lines[i + 1:i + 5]):
            if not cuts or not all(META.match(low(x)) or HEAD.match(low(x)) or not x.strip() for x in lines[cuts[-1]:i]):  # «Пётр написал:» и сразу «От: …» это одно письмо
                cuts.append(i)
    out = []
    for a, b in zip([0, *cuts], [*cuts, len(lines)]):
        part = '\n'.join(lines[a:b])
        if part.strip():
            m, when = CHAT.match(lines[a]), written('\n'.join(lines[a:min(b, a + 7)]))
            if chat and m:
                try:
                    when = date(int(m[3]) + (2000 if len(m[3]) == 2 else 0) if m[3] else written(text).year, int(m[2]), int(m[1]))
                except (ValueError, AttributeError):
                    pass
            out.append((when, part))
    dates = [d for d, _ in out if d]
    return out[::-1] if len(dates) > 1 and dates[0] > dates[-1] or len(dates) < 2 and any(quoted) else out


REPLY = re.compile(r'(?m)^\W*(?:тема|subject)\s*[:|]\s*(?:re|отв|ответ)(?![а-яa-z])')


def corrections(docs, replies=''):
    """Поправки к заявке, новые впереди: [(имя, текст)]. Это письмо переписки или часть документа после слов «поправка», «уточнение», «вместо». Сказанное в них важнее того, что было раньше. replies: ответ на заявку отдельным письмом, где есть такие слова, тоже поправка."""
    out = []
    for name, text in docs:
        if re.search(r'именуем|предмет договора|реквизиты|(?m:^\W*(?:договор|приложение|дополнительное соглашение|протокол|спецификация)\b)', low(text)):
            continue
        parts = letters(text)
        for n, (when, part) in enumerate(parts):
            lines = part.split('\n')
            at = next((i for i, x in enumerate(lines) if FIX.search(low(x))), None)
            if at is None and n and not CHAT.match(lines[0]) and re.search(f'{READY}|{ARRIVE}|контейнер|нетто|брутто', low(part)):  # в переписке верно то, что сказано в последнем письме
                at = 0
            if at is None and not n and replies and len(docs) > 1 and REPLY.search(low(part[:600])) and re.search(replies, low(part)):
                at = 0
            if at is not None:
                when = when or written(text)
                out.append((when or date.min, n, name, (f'Дата: {when:%d.%m.%Y}\n' if when else '') + '\n'.join(lines[at if n == 0 else 0:])))
    return [(name, text) for *_, name, text in sorted(out, key=lambda x: x[:2], reverse=True)]


def span(text, when=None):
    """За какие дни действует условие: «для отправок с 01.06 по 31.08.2027», «на сентябрь 2027», «до 31.12.2027» → (с, по) или None. when: дата документа, по ней виден год."""
    t = plain(text)

    def day(d, mon, y):
        mon = int(mon) if mon.isdigit() else _month(mon)
        try:
            if y:
                return date(int(y) + (2000 if len(y) == 2 else 0), mon, int(d))
            return when and (x if (when - (x := _day(when.year, mon, int(d)))).days < 60 else _day(when.year + 1, mon, int(d)))
        except ValueError:
            return None
    one = rf'(\d{{1,2}})(?:\s+(?={MONTH})|[./](?=\d))(\d{{1,2}}|[а-я]+)(?:[./\s]+(\d{{4}}|\d{{2}}(?![\d.])))?(?!\d)'
    if m := re.search(rf'\bс\s+{one}(?:\s*г\w*\.?)?\s*(?:по|до|[-–—])\s*{one}', t):
        g = [x for x in m.groups()]
        d1, m1, y1, d2, m2, y2 = [x for i, x in enumerate(g) if i not in (1, 5)]
        a, b = day(d1, m1, y1 or y2), day(d2, m2, y2 or y1)
        return (a, b) if a and b and a <= b else None
    if m := re.search(rf'\b(с|после|от даты|начиная с|до|по|не позднее)\s+{one}', t):
        d = day(m[2], m[4], m[5])
        return d and ((None, d) if m[1] in ('до', 'по', 'не позднее') else (d, None))
    if m := re.search(rf'(?:\b(?:на|в|во|за)|отправо?к\w*|отгрузо?к\w*|период\w*|месяц\w*)\s+{MONTH}{YEAR}', t):
        mon = _month(m[1])
        y = int(m[2]) if m[2] else when and (when.year + (mon < when.month - 2))
        return y and (date(y, mon, 1), date(y, mon, calendar.monthrange(y, mon)[1]))
    return None
