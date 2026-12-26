"""Документы сразу по нескольким перевозкам: программа раскладывает их по поручениям. Одна заявка это одно поручение, к ней прикладываются её инвойс, строки выгрузки из 1С,
список контейнеров и договор с экспедитором. Связь видна по папке, номерам, контейнерам, ИНН, названиям, датам и городам. Если связи не видно, решает человек."""
import collections
import itertools
import re

import check
import dogovor
import sroki
import uliki
import zhurnal
from check import squash
from fields import FIELDS
from pamyat import AGAIN, core, similar
from spisok import number_key
from strany import ABROAD, CHINA, EXACT, STEMS, cities, low

NEW, ALL, NOBODY = 'новое', 'всем', 'никому'  # что человек может решить о документе, кроме ключа поручения
MAX_UNITS = 60
CONTRACT = re.compile(r'\W*(?:договор(?!\W{0,3}заявк|\w*\s*:)|контракт(?!\w*\s*:)|дополнительное соглашение|доп\.? ?соглашение|приложени[ея]|протокол|соглашение|дс \d|contract|agreement|annex|appendix|addendum|(?:коммерческ|ценов|тарифн)\w+ предложени[ея]|котировка|commercial offer|quotation)\b')
PARTIES = re.compile(r'именуем\w+\s+(?:в дальнейшем|дал[ие]е|как\b)|именуем\w+\s*[«"“]|\(\s*(?:в )?дал(?:[ие]е|ьнейшем)\b|\bдал[ие]е\W{1,4}(?:экспедитор|клиент|заказчик|исполнитель|перевозчик)\b|с одной стороны|предмет договора|hereinafter|referred to as|[»"”]\s*\(\W*(?:экспедитор|клиент|заказчик|исполнитель|перевозчик)\W*\)')
REQUEST = re.compile(r'\W*(?:транспортн\w+ |отгрузочн\w+ |погрузочн\w+ |shipping |transport(?:ation)? |delivery |(?:договор|письмо)\W{0,3})?(?:разнарядк[аи]|заявк[аи]|заказ(?!чик| клиент| покупател| поставщик)|поручение|инструкци[яи]|запрос на|форма (?:на |для )?(?:перевоз|заяв|достав)|докладная|служебная записка|'
                     r'обращение|request|order|booking|instructions?|si \d)')
PAPER = re.compile(r'\W*(?:commercial |proforma |pro-forma |про?форма[- ])?(?:invoice|inv\b|ci \w*\d|pl \w*\d|packing|proforma|pro-forma|инвойс|упаковочн|сч[её]т|накладн|смгс|cmr|сертификат|certificate|декларац|declaration|паспорт|реестр|список|'
                   r'перечень|выгрузк|отч[её]т|номера|контейнер(?:ы|ов)?\b|containers?\b|спецификаци|specification|waybill|bill of lading|коносамент|реализация|1с\b|1c\b|tdsheet)')
AFTER = re.compile(r'\bк (?:\w+ ){0,2}(?:письм|сообщени|заявк|предыдущ|прошл|вчераш|ранее)|\bк нему\b')  # «Уточнение к письму от 1 марта»
AGO = re.compile(r'\b(?:изменени|поправк|уточнени|дополнени|корректиров)\w*\s+к\s+(?:\w+\s+){0,2}(?:письм|сообщени|заявк|предыдущ|прошл|вчераш|ранее)')
AMEND = re.compile(r'\W*(?:изменени|поправк|уточнени|дополнени|корректиров|отмена|amendment|change)')
TYPES = re.compile(r'\W*(?:договор|приложени|заявк|инвойс|invoice|1с|1c|выгруз|сч[её]т|контейнер|документ|скан|прочее|разное|переписк|почта|письм)')
ASKS = re.compile(r'\b(?:прошу|просим|просит|просьба|повторя(?:ем|ю)|повтори(?:м|ть|те)|нужн[оаы]|нужен|надо|необходимо|требуется|хотим|планируем|предстоит|подтверждаем|please|kindly|need)\b[^.!?]{0,120}?'
                  r'(?:перевоз|перевез|отправ|отгру[зж]|организ|привез|привоз|вывез|вывоз|увез|увоз|достав|забрать|погруз|груз|везти|парти|вагон|контейнер|рейс|оформ|поручени|ship|transport|arrange|deliver|pick ?up)'
                  r'|\b(?:забрать|отправить|перевезти|привезти|вывезти|отгрузить|доставить|довезти|везти)\b[^.!?]{0,40}\b(?:нужно|надо|необходимо|просим|прошу|хотим|планируем)\b|\b(?:готовим|собираем|формируем)\b[^.!?]{0,60}(?:парти|отправк|отгрузк)|\bвезем\b|\bвозвра(?:щаем|т) порожни|\bдавай(?:те)?\b[^.!?]{0,60}(?:контейнер|сороков|двадцат|отправ|перевоз)')
WHO = r'\W{1,3}(?:сп )?(?:ооо|оао|зао|пао|ао|тоо|ип|осоо|чп)\b'
SIDES = (rf'отправител|\bг/?о\b|\bотпр\b|\bсда(?:ет|ющ)|\bот(?: кого)?{WHO}|погрузк|откуда|забрать|вывоз|вывез|отгру[зж]|отправляе|грузим|shipper|seller|loading|pick ?up', rf'получа[тею]|\bполуч\b|\bг/?п\b|\bbuyer|\b(?:sold|ship|bill) to\b|принимающ|\b(?:кому|для){WHO}|куда|достав|назначени|прибыти|выгрузк|принимает|consignee|deliver|destination|drop ?off',
         r'груз(?!о)|товар|наименование|goods|cargo|commodity|тн ?вэд|hs code')
NUMBER = r'(?:№|no\b\.?|n\b\.?|#|:)?\W{0,3}((?:[a-zа-я]{1,6}[/-]?)?\d[\w/-]*)(?![.,]\d)'
ORDER = re.compile(r'(?<![а-яa-z])(?:заявк\w*|заказ(?!чик)\w*(?: клиента| покупателя)?|поручени\w*|order|booking|request|instructions?)\W{0,15}(?:на (?:перевозку|транспортировку|отправку|организацию перевозки)\W{0,15})?' + NUMBER)
KINDS = {k: re.compile(rx) for k, rx in (('упаковочный', r'упаковочн\w+(?: лист\w*)?\b|packing ?list'), ('инвойс', r'инвойс|\binvoice'), ('спецификация', 'спецификаци'), ('накладная', r'накладн\w+|\bсмгс\b|waybill|коносамент'), ('букинг', r'букинг|\bbooking'),
                                               ('выгрузка', r'выгрузк\w+ (?:из )?[1i][cс]\b|(?<!\w)1[cс]\b|спис(?:ок|ке|ком)\s+(?:номеров\s|контейнеров|прил|во\s+влож|отдельн)|(?:прилож|прилаг|вложенн|отдельн)\w+\s+(?:спис|файл|таблиц)|номера\s+(?:контейнеров\s+)?(?:прил|во\s+влож|отдельн|в\s+файле|в\s+списке)'))}
MOVED = re.compile(rf'\bс (\d{{1,2}})(?:-?(?:го|е|ое))?(?:\s+[а-я]+)?\s+на (\d{{1,2}})(?:-?(?:го|е|ое))?(?:\s+{sroki.MONTH}|\.(\d\d)\b)')  # «переносим с 14 на 16 апреля»
SHORT = re.compile(r'(?<![а-яa-z])(?:инвойс\w*|invoice|спецификаци\w*|накладн\w*)\s*(?:№|no\b\.?)?\s*(\d{1,2})(?![\w/.,-])')
REF = re.compile(r'(?<![а-яa-z])(?:ref|исх|si)\b\.?\s*' + NUMBER)
DEAL = re.compile(r'(?<![а-яa-z])(?:договор\w*|contract)\b(?:[^\n№]{0,60}?(?:№|no\b\.?)\s*|\s*\|\s*)([\w/-]*\d[\w/-]*)')
BILL = re.compile(r'(?<![а-яa-z])(?:инвойс\w*|invoice|proforma|packing list|спецификаци\w*|накладн\w*|сч[её]т\w*|парти[яи])\b[^\n\d№]{0,30}(?:№|no\b\.?)?\s*([\w/-]*\d[\w/-]{2,})')
DATE = re.compile(rf'(?<![\d.,/])(\d{{1,2}})[./](\d{{1,2}})(?:[./]\d{{2,4}})?(?![\d/]|[.,]\d)|(?<!\d)(\d{{1,2}})(?:\s*[-–—]\s*(\d{{1,2}}))?\s+{sroki.MONTH}')
PROPER = re.compile(r'(?<=[а-яёa-z,|:–—-] )[А-ЯЁA-Z][а-яёa-z]{3,}')  # имя собственное посреди фразы: «из Онеги»
RATES = re.compile(r'\W*(?:спецификаци|перечень|таблица|лист|реестр)[^\n]{0,60}(?:\bставок|\bтариф|к (?:\w+ ){0,2}договор)')
WORD, ENDING = re.compile('[а-яa-z]{4,}'), re.compile('(?:ами|ями|ов|ев|ах|ях|ам|ям|ом|ем|ой|ей|ую|ая|ое|ые|ие|ых|их|ый|ий|[аяоеыиуюь])$')
ROLES = {squash(x) for x in 'клиент экспедитор заказчик исполнитель перевозчик сторона стороны договор грузоотправитель грузополучатель forwarder client customer contractor carrier party parties contract agreement'.split()}
SELLERS = ('экспедитор', 'исполнитель', 'перевозчик')  # так договор называет того, кому платят


def stem(word):
    return re.sub('[aeiouy]+$', '', word)[:6] if word.isascii() else ENDING.sub('', word).translate(dogovor.TRANSLIT)[:6]  # Astara и «из Астары»


# слова, которые есть почти в любой заявке: они ничего не связывают
DULL = {stem(x) for x in '''груз груза грузовых грузоотправитель грузополучатель отправитель получатель контейнер наименование количество прошу просим отправить отправка отправляет перевозка перевозку организовать
доставка доставить погрузка загрузка выгрузка отгрузка отгрузить товар товара услуги тонн нетто брутто размер вагон платформа фитинговая железнодорожный железная транспорт станция станции порожний порожние адрес
страна происхождение готовность готов заказчик заявка договор договору склад одного каждый каждом футов футовый сутки примечание назначения января февраля марта апреля июня июля августа сентября октября ноября декабря
года срок сроки дата нужно нужны весом места мест день добрый всего уважением коллеги пожалуйста вложении спасибо подтверждаем цена стоимость рублей ставка поставщик покупатель масса тара номер документ сумма итого
goods cargo description commodity country origin code date with from container containers weight total name address shipper consignee seller buyer invoice packing list order net gross loading ready june july august china russia kazakhstan китай китая россия россии казахстан казахстана область республика улица
road street avenue district province city limited company area trading import export'''.split()}


# разные названия одного города; китайские пары уже есть в goroda.txt
SAME = '''moscow москва санкт-петербург петербург petersburg петербург спб петербург togliatti тольятти yekaterinburg екатеринбург zabaikalsk забайкальск улаанбаатар улан-батор ulaanbaatar улан-батор ulanbaatar улан-батор
ulan-bator улан-батор ulanbator улан-батор нур-султан астана nur-sultan астана алма-ата алматы toshkent ташкент samarqand самарканд buxoro бухара hamburg гамбург duisburg дуйсбург warsaw варшава warszawa варшава
vilnius вильнюс klaipeda клайпеда seoul сеул busan пусан istanbul стамбул yerevan ереван'''.split()
SAME = dict(zip(SAME[::2], SAME[1::2]))
PROVINCES = {x.translate(dogovor.TRANSLIT)[:6] for x in 'гуандун шаньдун чжэцзян цзянсу фуцзянь хэбэй хэнань хубэй хунань шэньси шаньси сычуань аньхой ляонин цзилинь хэйлунцзян гуанси хайнань юньнань гуйчжоу ганьсу цинхай синьцзян цзянси нинся тибет'.split()}
LATIN = {n.translate(dogovor.TRANSLIT): n for n, c in [*EXACT.items(), *((n, c) for c, n in STEMS.values())] if len(n) > 3 and not n.isascii() and c in ('Россия', 'Казахстан', 'Беларусь', 'Узбекистан', 'Киргизия')}  # Tver, Chelyabinsk


def towns(text):
    """{короткий знак города: его название}. По-русски и по-английски знак один."""
    names = [n for _, _, n in cities(text)] + [LATIN[w] for w in re.findall('[a-z]{4,}', low(text)) if w in LATIN]
    names = [SAME.get(n) or CHINA.get(n) or ABROAD.get(n, n) for n in names]
    return {n.translate(dogovor.TRANSLIT)[:6]: n for n in names}


def ways(text):
    """Пары городов из одной строки: так в приложении к договору пишут маршрут и ставку."""
    rows = [towns(x) for x in text.split('\n')]
    return {frozenset(x) for row in rows if 1 < len(row) < 7 for x in itertools.combinations(row, 2)}


def lines(text):
    return [x.strip() for x in text.split('\n') if x.strip() and not x.startswith('Лист «')]


def titles(text):
    """Строки, похожие на заголовок: первые три, а дальше набранные прописными или с номером. Середина фразы, перенесённая на новую строку, сюда не попадает."""
    rows = [re.sub(r'^\W*\d{1,2}[.)]\s+(?=\D)', '', x) for x in lines(text)[:9]]  # «1. Уточнение к письму»
    loud = sum(x.isupper() for x in rows) > len(rows) / 2  # весь документ прописными
    return [low(x) for i, x in enumerate(rows) if i < 3 or x.isupper() and not loud or re.search(r'№\s*\S*\d', x)]


def table(text):
    rows = lines(text)
    return sum(' | ' in x or x.count(';') > 1 for x in rows) > len(rows) / 2


def data(text):
    """Список контейнеров или таблица по контейнерам, а не бланк заявки."""
    rows, box = lines(text), re.compile(r'[A-Z]{4}[ -]?\d{6}[ -]?\d')
    return sum(any(box.fullmatch(c) for c in uliki._cells(x) or [x.strip(' ,;')]) for x in rows) > 0 and table(text) or len(box.findall(text)) > 1 and len(box.sub('', text)) < 80


def score(text):
    """Насколько текст похож на просьбу перевезти груз: сама просьба, откуда, куда, что и в чём."""
    text = text[:4000]
    t = low(text)
    return 2 * bool(ASKS.search(t)) + sum(bool(re.search(rx, t)) for rx in SIDES) + bool(counts(text)) + (len(towns(text)) > 1)


def story(text):
    """В документе вся перевозка: кто отправляет, кто получает, что, сколько контейнеров и откуда куда. Так бывает и в черновике накладной, и в выгрузке из 1С, а заявки к ним нет."""
    t = low(text[:4000])
    return (all(re.search(rx, t) for rx in SIDES) or len(uliki.sides([('', text[:4000])])) == 2) and bool(counts(text[:4000])) and len(towns(text[:4000])) > 1


OFFER = re.compile(rf'{uliki.NUMBER}\s*(?:,00\s*)?(?:тыс\w*\.?\s*)?(?:руб\w*|₽|р\.|usd|\$|долл\w*|cny|юан\w*)[^\n]{{0,40}}?(?:\bза|/)\s*(?:1\s|один\s|кажд\w+\s)?(?:контейнер|ктк|конт|40|20)|\bставк\w+[^.\n]{{0,120}}\d{{2,3}} ?\d{{3}} ?(?:руб|₽|р\.)|(?:порожн|гружен)\w+ \d\d\w{{0,3}}[^\n\d]{{0,20}}\d{{2,3}} ?\d{{3}} ?(?:руб|₽|р\.)')
SAID = re.compile(r'подтверждаем (?:ставк|стоимост|цен)|по (?:вашему )?запросу|по договору|в рамках договора|предлагаем|предложить|\bв (?:ставк|стоимост|цен)\w+ (?:вход|включ|наш)|ставк\w+[^.\n]{0,60}(?:действу|меня)|действу\w+ (?:до|с)\b|\bндс 0')
WANTS = re.compile(r'\bпросим\b|\bпрошу\b|\bзабрать\b|готов\w* к (?:отгрузк|погрузк|отправк)|груз (?:будет )?готов|нетто|брутто|\bнуж(?:ен|но|ны)\b')


REPLY = r'(?:(?:re|fw|fwd|отв|ответ|на|пер)(?:\[\d+\])?\s*[:_-]+\s*|(?:re|fw|fwd)(?:\[\d+\])?\s+)'
CHANGE = re.compile(r'без изменений|перен[оё]с|переносит|перенест|сдвига|сдвинул|\bвместо\b|уточн|исправл|поправк|измен(?:ил|ени|яет)|\bне \d[^\n]{0,40}, а \d')


def topic(name, text):
    """(тема письма без «Re:», это ответ). Без темы берётся имя файла."""
    m = re.search(r'(?im)^тема:[ \t]*(.+)$', text[:1500])
    said = low(m[1] if m else re.sub(r'\.\w{2,5}$', '', name)).strip()
    bare = re.sub(rf'^(?:{REPLY})+', '', said)
    return re.sub(r'[^а-яa-z0-9]+', ' ', bare).strip(), bare != said


def offer(text):
    """Письмо экспедитора о ставке: «по вашему запросу 40HC 221 000 руб. за контейнер, НДС 0%». Это приложение к договору, а не заявка."""
    t = low(text[:4000])
    return bool(OFFER.search(t) and SAID.search(t)) and not WANTS.search(t)


def blank(text):
    """Пустой бланк заявки, который приложили к договору или прислали за образец."""
    return len(re.findall(r'_{4,}|\.{8,}|…{3,}', text)) > 3 and not DATE.search(low(text)) and not check.containers([('', text)])


def kind(text, name=''):
    """заявка, договор, бумага (инвойс, выгрузка из 1С, список контейнеров) или письмо: просьба или уточнение, по которым трудно судить. Пусто: читать нечего."""
    if not text.strip() or dogovor.is_sheet(text):
        return ''
    heads, points = titles(text), score(text)
    file = ' '.join(re.split(r'[\s_.()-]+', low(re.sub(r'\.\w{2,5}$', '', name.split('/')[-1]))))
    asks = lambda: 'бумага' if data(text) and not story(text) and points < 4 or blank(text) else 'заявка' if points > table(text) else 'бумага' if table(text) else 'письмо'
    for i, x in enumerate(heads):
        if AMEND.match(x) and (ORDER.search(x) or AFTER.search(x) or re.search(r'остальн\w+ (?:без|в силе|как|то же|те же|прежн)', low(text))) or AGO.search(x[:200]):
            return 'письмо'
        if CONTRACT.match(x) and not uliki._cells(x):
            return asks() if any(REQUEST.match(y) for y in heads[i + 1:]) else 'договор'
        if RATES.match(x) and re.search(r'\bставк|\bтариф', low(text[:1500])):  # «Спецификация № 8 к договору № СЭ-12. Ставки Экспедитора»
            return 'договор'
        if PAPER.match(x) and not re.match(r'\W*контейнер\w*\s*(?:№\s*)?\d', x):  # «Контейнер № 1: ковры, 210 рулонов»
            return 'бумага'
        if REQUEST.match(x) and not (len(uliki._cells(x)) > 2 and not re.search(r'\d', x)):  # «Заявка | Контейнер | Нетто» это столбцы таблицы
            return asks()
    if PARTIES.search(low(text)) or CONTRACT.match(file) or offer(text):
        return 'договор'
    if PAPER.match(file) or data(text) and not story(text):
        return 'бумага'
    if points > 2 - story(text) and (ASKS.search(low(text[:4000])) or story(text) or all(re.search(rx, low(text[:4000])) for rx in SIDES[:2])) or REQUEST.match(file) and points:
        return 'заявка'
    return 'бумага' if table(text) or not WORD.search(low(text)) else 'письмо'


def pieces(text):
    """Несколько заявок в одном файле: каждая на своём листе Excel или одна за другой. Иначе весь текст одним куском."""
    starts, known = [], set()
    for m in re.finditer(r'(?m)^.+$', text):
        if REQUEST.match(low(m[0])) and (id := ORDER.search(low(m[0]))) and number_key(id[1]) not in known:
            known.add(number_key(id[1]))
            starts.append(m.start())
    cuts = [0, *starts[1:], len(text)]
    for out in (re.split(r'(?m)^(?=Лист «)', text), [text[a:b] for a, b in zip(cuts, cuts[1:])]):
        out = [x.strip() for x in out if x.strip()]
        if len(out) > 1 and all(kind(x) == 'заявка' for x in out):
            return out
    return [text]


def own(text, name=''):
    """Номер самой заявки: из заголовка или из имени файла."""
    file = low(re.sub(r'\.\w{2,5}$', '', name.split('/')[-1]))
    for x in titles(text):
        if REQUEST.match(x) and (m := ORDER.search(x)):
            return number_key(m[1])
    m = next(filter(None, map(REF.search, (*titles(text), file))), None) or ORDER.search(file)
    return number_key(m[1]) if m else ''


def totals(text):
    """Суммы по столбцам таблицы: вес по контейнерам в сумме равен весу из заявки."""
    out, columns, heads = set(), {}, []
    for line in [*text.split('\n'), '']:
        cells = uliki._cells(line)
        if columns and len(cells) != len(columns):
            for i, x in columns.items():
                if len(x) < 2 or x == list(range(1, len(x) + 1)) or re.search(r'\bтар[аы]|\btare|собственн|№|п/п', heads[i]):  # номера строк и вес пустых контейнеров
                    continue
                out.add(n := round(sum(x), 3))
                if n < 1000 and (re.search(r'\bтн?\b|тонн|\bmt\b|\btons?\b', heads[i]) or any(y % 1 for y in x)) and not re.search(r'м3|м³|об[ъь]?ем|cbm|цена|сумма|price|amount|руб|usd', heads[i]):
                    out.add(n * 1000)
            columns = {}
        if cells and not re.match(r'\W*(итог|всего|total|сумма)', low(' '.join(cells))):
            heads = heads if columns else [low(c) for c in cells]
            columns = columns or {i: [] for i in range(len(cells))}
            for i, c in enumerate(cells):
                if (n := check.to_number(c)) is not None:
                    columns[i].append(n)
    return out


def counts(text, final=False):
    """Сколько контейнеров может ехать по этому документу. final: без числа, которое в нём же исправили («будет 4, а не 3»)."""
    t, said, found = low(text), uliki.boxes([('', text)]), len(check.containers([('', text)]))
    t = re.sub(r'(?<![а-яa-z])(?:ктк|конт|cntrs?)(?![а-яa-z])\.?', 'контейнер', t)
    t = re.sub(r'\b(?:в|во|на|за|по)\s+(?:(?:одн|кажд|1)[а-я]*\s+)?контейнер(?:е|а|у)?\b', ' ', t)  # «в одном контейнере 40 рулонов», «по восемь связок в контейнер»
    near = re.findall(rf'контейнер\w*(?:[^\w\n]{{0,6}}|\s+(?:будет|всего)\s+)(\d{{1,3}})(?!\d|[.,]\d|\s*(?:фут|ф\b|кг|т\b|тонн|мест|%|dc|dv|gp|hc|hq|ot|rf|\x27))|(?<![\w№./-]){uliki.SOME}(?:\s+(?!контейнер)[а-я]+){{0,3}}\s+(?:контейнер|двадцатк|сороковк|вагон)|'
                      rf'(?<![\w№./-]){uliki.SOME}\s*(?:шт\.?|ед\.?|единиц\w*)?\s*(?:по|[xх×*])?\s*(?:20|40|45)(?!\d|[.,]\d)|(?<![\w№./-]){uliki.SOME}\s+(?:сорока|двадцати)фут', t)
    if 'контейнер' in t:
        near.append(re.findall(rf'(?<![\w№./-]){uliki.SOME}\s*(?:единиц|ед\.)', t))
    fixed = re.findall(r'контейнер\w*[^.\n\d]{0,20}(\d{1,3}),?\s+(?:а не|вместо)\s+(\d{1,3})(?!\d|[.,]\d|\s*(?:фут|ф\b|кг|т\b|тонн|мест|%))', t)  # «контейнеров будет 4, а не 3»
    near += fixed
    words = {x for row in near for x in row if x}
    return ({said[0]} if said else set()) | ({found} if found else set()) | {n for x in words if 0 < (n := int(x) if x.isdigit() else uliki.COUNT.get(x, 0)) < 200} - {int(x[1]) for x in fixed if final}


def weights(text, sizes):
    """Веса и суммы: «24,5 т» как 24 500, вес одного контейнера ещё и на все контейнеры."""
    tare = bool(re.search(r'\bтар[аыеу]\b|\btare\b|собственн\w+ (?:вес|масс)', low(text)))  # пустые контейнеры весят почти одинаково
    out = {n for n in check.numbers_in(re.sub(r'(?i)[a-zа-я]{4} ?\d{6} ?\d|\bкод\w*\W{0,3}\d{5,6}\b|(?<!\d)\d{6}(?=,\s*[а-яёa-z])', ' ', text)) if 1000 <= n < 10 ** 7 and not 1990 <= n <= 2100 and not (tare and 1800 <= n <= 5000)}
    out |= {round(n * 1000) for m in re.finditer(r'(\d+(?:[.,]\d+)?)\s*(?:т|тн|тонн\w*|mt|tons?|tonnes?)(?![а-яa-z])', low(text)) if (n := check.to_number(m[1])) and n < 10000}
    return {f'{x:.0f}' for n in out | {n for n in totals(text) if n >= 1000} for x in (n, *(n * k for k in sizes if 1 < k and n <= 40000))}


def named(text):
    """Названия в кавычках и латиницей."""
    return re.findall(r'[«"“„]([^«»"“”„\n]{3,60})[»"”]', text) + [m[0] for m in dogovor.LATIN.finditer(text)]


def signs(text, ours=(), name=''):
    """{примета: вес}: то, что повторяется в документах одной перевозки. ours: названия и ИНН нашей компании, они есть везде."""
    text = re.sub(r'(?m)^Лист «.*$', '', re.sub(r'(?<=\w)-\n(?=\w)', '-', text))  # перенос: «СЭ-», на следующей строке «12»
    bare = re.sub(r'\b[A-Z]{4}[ -]?\d{6}[ -]?\d\b', ' ', text)  # буквы номера контейнера у одного владельца одинаковые
    file = low(re.sub(r'\.\w{2,5}$', '', name.split('/')[-1]))
    t, out, sizes = re.sub(r'(?<!\d)(\d{4})-(\d\d)-(\d\d)(?!\d)', r'\3.\2.\1', re.sub(r'[«"“„](\d{1,2})[»"”](?=\s*(?:на|-|–|—|[а-я]))', r'\1', low(text))), {}, counts(text)
    add = lambda kind, values, weight: out.update({f'{kind} {v}': weight for v in values if v})
    add('слово', {stem(x) for x in WORD.findall(low(bare))} - DULL, 0.7)
    add('особое', {stem(low(x)) for x in PROPER.findall(text)} - DULL, 0.7)
    add('контейнеров', sizes, 1.5)
    add('число', weights(text, sizes), 1.5)
    add('город', towns(text), 1.5)
    days = [(d, int(m[2] or sroki._month(m[5]))) for m in DATE.finditer(t + '\n' + file.replace('-', '.')) for d in (m[1] or m[3], m[4]) if d]
    add('дата', {f'{int(d)}.{mon}' for d, mon in days if 0 < int(d) < 32 and mon < 13}, 1.5)
    add('дата', {f'{int(d)}.{int(m[m.lastindex]) if m[m.lastindex].isdigit() else sroki._month(m[3])}' for m in MOVED.finditer(t) for d in (m[1], m[2])}, 1.5)
    add('месяц', {str(mon) for _, mon in days if mon < 13}, 0.7)
    itself = {k for k, rx in KINDS.items() if rx.search(file) or any(rx.search(x) and len(x) < 90 for x in titles(text)[:3])} | ({'выгрузка'} if data(text) else set())
    add('лист', itself, 3)
    add('вид', {k for k, rx in KINDS.items() if rx.search(t)} - itself, 3)  # «насосы по упаковочному листу», а упаковочный лист в пачке один
    add('номер', set(re.findall(r'(?<![\w/-])\d{8,12}(?![\w/-])', t)) | {x.replace(' ', '') for x in re.findall(r'(?<!\d)\d{4} \d{2} \d{3} \d(?!\d)', t)}, 4)
    names = [core(x) for x in named(text)]
    add('имя', {x.translate(dogovor.TRANSLIT) for x in names if len(x) > 3 and x not in ROLES}, 5)
    papers = [m[1] for x in titles(text) for rx in (REF, ORDER, BILL) for m in rx.finditer(x)] + re.findall(r'[\w/-]*\d{3,}[\w/-]*', file)
    add('цифры', {d for x in papers if len(d := re.sub(r'\D', '', x)) > 2} - {str(y) for y in range(1990, 2100)}, 4)
    for where in (t, file):
        add('бумага', {number_key(m[1]) for m in BILL.finditer(where)}, 6)
        add('бумага', {m[1] for m in SHORT.finditer(where)}, 5)  # «контейнер под инвойс 77»
        add('договор', {number_key(m[1]) for m in DEAL.finditer(where)}, 8)
        add('заявка', {number_key(m[1]) for m in ORDER.finditer(where)}, 8)
    add('контейнер', {c['number'] for c in check.containers([('', text)])}, 10)
    return {k: w for k, w in out.items() if not (k.startswith(('имя ', 'номер ')) and k.split(' ', 1)[1] in ours)}


def facing(signs):
    """Приметы, с какими сравнивают другой документ. Письмо зовёт инвойс и ждёт сам инвойс, а два инвойса друг друга не ждут."""
    out = {k: w for k, w in signs.items() if not k.startswith(('вид ', 'лист '))}
    return {**out, **{'лист ' + k[4:]: w for k, w in signs.items() if k.startswith('вид ') and 'лист ' + k[4:] not in signs}, **{'вид ' + k[5:]: w for k, w in signs.items() if k.startswith('лист ')}}


def ties(units, mine):
    """[насколько документ связан с каждой перевозкой]: чем больше у них общего, чего нет у других перевозок, тем сильнее."""
    out, units = [], [facing(u) for u in units]
    for u in units:
        total = 0
        for k, w in u.items():
            if k in mine and (n := sum(k in x for x in units)) < len(units):
                total += w / n
        out.append(total)
    return out


def best(scores, least=1.4):
    """Номер самой связанной перевозки, если она заметно впереди остальных."""
    a, *rest = sorted(scores, reverse=True)
    return scores.index(a) if a >= least and (not rest or a >= 1.4 * rest[0]) else None


def rows(text, units, ours):
    """Выгрузка из 1С сразу по нескольким заявкам: ({номер перевозки: её строки}, [номера заявок, для которых документов нет]). Если таблица не делится, то (None, [])."""
    out, common, extra, column, now = collections.defaultdict(list), [], [], None, None
    for line in text.split('\n'):
        cells = uliki._cells(line)
        if len(cells) > 1 and not re.search(r'\d{3}', line) and (at := [i for i, c in enumerate(cells) if re.search('заявк|заказ(?!чик)|order', low(c))]):
            column = at[0]
            common.append(line)
            continue
        mine = {k: w for k, w in signs(line, ours).items() if k.startswith(('заявка ', 'бумага ', 'имя ', 'номер ', 'контейнер '))}  # одинаковый вес или тара ещё не связь
        if column is not None and len(cells) > column and re.search(r'\d', cells[column]):
            mine['заявка ' + number_key(re.sub(r'(?i)^\W*(заявка|заказ\w*)\W*|\s+от\s.*', '', cells[column]))] = 8
        ids, i = {k for k in mine if k.startswith('заявка ')}, best(ties(units, mine), 4)
        if i is None and ids:  # строка чужой заявки
            now, _ = None, extra.extend(k.split(' ', 1)[1] for k in ids)
        elif i is not None:
            now = i
            out[i].append(line)
        elif now is not None and re.search(r'\d', line):  # строки под заголовком «Заявка 118»
            out[now].append(line)
        elif not out and not extra:
            common.append(line)
    if len(out) + bool(extra) < 2:
        return None, []
    return {i: '\n'.join([*common, *x]) for i, x in out.items()}, list(dict.fromkeys(extra))


ENGLISH = {'client': 'клиент', 'customer': 'заказчик', 'forwarder': 'экспедитор', 'contractor': 'исполнитель', 'carrier': 'перевозчик', 'agent': 'агент'}


def our_role(text, ours):
    """Кем договор называет нашу компанию: «клиент», «экспедитор» … или пусто."""
    text, start = low(text), 0
    for m in re.finditer(r'\(\s*(?:в\s+)?дал(?:[ие]е|ьнейшем)\s*(?:по тексту\s*)?[–—:-]?\s*(\w+)\s*\)|(?:именуем\w+|\(\s*(?:в |именуем\w+ )?дал[ие]е|\bдал[ие]е(?=\W{1,4}(?:экспедитор|клиент|заказчик|исполнитель|перевозчик)\b)|referred to as|hereinafter)[^«"“]{0,40}[«"“](\w+)', text):
        if any(len(x) > 3 and x in squash(text[start:m.start()]) for x in ours):
            return ENGLISH.get(m[1] or m[2], m[1] or m[2])
        start = m.end()
    for m in re.finditer(r'\b(?:ооо|ао|пао|зао|тоо|ип|осоо)\s+([^()\n]{3,60}?)\s*\(\W*(экспедитор|клиент|заказчик|исполнитель|перевозчик)\W*\)', text):  # «ООО «Наша» (Клиент)»
        if any(len(x) > 3 and x in squash(m[1]) for x in ours):
            return m[2]
    for m in re.finditer(r'(?m)^\W*(?:\w+\s*/\s*)?(клиент|заказчик|экспедитор|исполнитель)\b\W{0,4}([^\n]*(?:\n[^\n]*)?)', text):  # подписи в конце: «Клиент:», под ним наша компания
        if any(len(x) > 3 and x in squash(m[2]) for x in ours):
            return m[1]
    return ''


def to_us(text, ours):
    """Поручение или заявка, где экспедитор это мы: «к договору с ООО «Наша»», «Экспедитор: ООО «Наша»»."""
    return any(len(x) > 3 and x in squash(m[1]) for m in re.finditer(r'(?:\bэкспедитор\w*|\bисполнител\w*|\bперевозчик\w*|\bкому|\bto|\bforwarder|\bс)\b\W{1,6}(?=([^|;\n]{3,90}))', low(text)) for x in ours)


def families(contracts, ours):
    """Договор вместе с его приложениями и соглашениями: [{'id', 'title', 'who', 'name', 'docs', 'signs', 'ways', 'ours'}]. title: как назвать его человеку, who и name: с кем он."""
    out, whole = {}, dict(uliki.joined(contracts))
    for name, source in contracts:
        text = whole[name]  # PDF режет названия сторон на строки
        head = low(re.sub(r'(?<=\w)-\n(?=\w)', '-', text[:1500]))
        base = re.search(r'к договору[^\n]{0,60}?(?:№|\bn\b|\bno\b\.?)\s*([\w/-]*\d[\w/-]*)', head) or DEAL.search(head)
        id = number_key(base[1]) if base else name
        f = out.setdefault(id, {'id': id, 'title': f'№ {base[1].upper()}' if base else name, 'who': '', 'docs': [], 'signs': {}, 'ways': set(), 'ours': '', 'name': ''})
        f['docs'].append((name, source))
        f['signs'].update(signs(text, ours, name))
        f['ways'] |= ways(text)
        f['ours'] = f['ours'] or our_role(text, ours)
        if not f['who'] and (PARTIES.search(low(text)) or offer(text)) and (who := next((x for x in named(text[:3000]) if (k := core(x)) and len(k) > 3 and k not in ROLES and not {k, k.translate(dogovor.TRANSLIT)} & set(ours)), '')):
            f['who'], f['name'] = core(who), ' '.join(who.split())
            f['title'] += ', ' + ' '.join(who.split())
    for id, f in list(out.items()):  # письмо о ставке без номера договора: договор с этим экспедитором уже есть
        if all(offer(whole[n]) for n, _ in f['docs']) and len(old := [g for g in out.values() if g is not f and g['who'] and g['who'] == f['who']]) == 1:
            old[0]['docs'] += f['docs']
            old[0]['signs'].update(f['signs'])
            old[0]['ways'] |= f['ways']
            del out[id]
    return list(out.values())


def rivals(found):
    """Договоры с разными компаниями? Старый и новый договор с одним экспедитором спора не создают."""
    return len({f['who'] or f['id'] for f in found}) > 1


def payees(docs, company):
    """Договоры с разными экспедиторами в документах одной перевозки: ([каждый одним именем файла], тот из них, на который прямо указывают остальные документы, или None)."""
    ours, contracts = known(company), [(n, t) for n, t in docs if kind(t, n) == 'договор']
    found, rest = [f for f in families(contracts, ours) if f['ours'] and f['ours'] not in SELLERS], [d for d in docs if d not in contracts]
    if not rivals(found):
        return [], None
    f, note = pick({'docs': rest, 'signs': {k: w for n, t in rest for k, w in signs(t, ours, n).items()}}, found)
    return [x['docs'][0][0] for x in found], None if note else f


def pick(u, deals, past=()):
    """По какому из договоров с разными экспедиторами эта перевозка: (договор или None, замечание для человека). Замечания нет, если это видно прямо: по номеру, названию или ставке на тот же маршрут."""
    sure = lambda s: {k: w for k, w in s.items() if k.split(' ')[0] in ('договор', 'имя', 'номер', 'бумага', 'заявка', 'контейнер')}
    if (i := best(ties([sure(f['signs']) for f in deals], sure(u['signs'])), 3)) is not None:
        return deals[i], ''
    here = towns('\n'.join(t for _, t in u['docs']))
    if len(fit := [f for f in deals if any(way <= here.keys() for way in f['ways'])]) == 1:
        return fit[0], ''
    start = 'По документам не видно, с каким экспедитором эта перевозка. '
    if old := past and similar({k: {'value': ''} for k in FIELDS}, u['docs'], past):
        name, number = old[0].get('forwarder_name', ''), re.search(r'№\s*(\S+)', old[0].get('contract', ''))
        marks = {f'имя {core(name).translate(dogovor.TRANSLIT)}', *([f'договор {number_key(number[1])}'] if number else [])}
        if name:
            return next((f for f in deals if marks & set(f['signs'])), None), f'{start}Взял того же, что в похожем прошлом поручении: {name}.'
    ends = [set().union(*f['ways']) & here.keys() for f in deals]
    ends = [x - set().union(*ends[:i], *ends[i + 1:]) for i, x in enumerate(ends)]  # города, которые есть только в одном договоре
    if sum(map(bool, ends)) == 1:
        i = next(i for i, x in enumerate(ends) if x)
        return deals[i], f'{start}Взял договор {deals[i]["title"]}: только в нём есть маршрут через {", ".join(sorted(here[x].title() for x in ends[i]))}. Проверьте экспедитора и ставку.'
    return None, f'{start}Договор не выбран: впишите экспедитора, договор и ставку сами.'


def known(company):
    """Названия и ИНН нашей компании так, как их пишут приметы."""
    names = [x for x in re.split(r'\s*;\s*', uliki.names(company.strip())) if x]
    return {y for x in names for y in (core(x), core(x).translate(dogovor.TRANSLIT), *re.findall(r'\d{10,12}', x))}


def title(name, text, folder=''):
    """Как назвать поручение человеку: «Заявка № 118 от 14.01.2027», папка или имя файла."""
    for line in lines(text)[:12]:
        if REQUEST.match(low(line)) and ORDER.search(low(line)):
            return re.sub(r'[\s|]+', ' ', re.split(r'\s+к договору|\.\s', line.strip())[0]).strip(' .,:')[:70]
    return folder[:70] or re.sub(r'\.\w{2,5}$', '', name)


def folders(docs, kinds):
    """{имя файла: папка его перевозки}. Папки по видам документов («Договоры», «Заявки») не считаются."""
    paths = {x['name']: [p for p in x['folder'].split(' / ') if p] for x in docs}
    while len({p[0] if p else '' for p in paths.values()}) == 1 and all(paths.values()):
        paths = {n: p[1:] for n, p in paths.items()}
    homes = collections.defaultdict(list)
    for n, p in paths.items():
        if p:
            homes[p[0]].append(n)
    homes = {f: names for f, names in homes.items() if any(kinds[n] != 'договор' for n in names)}
    asks = [sum(kinds[n] == 'заявка' for n in names) for names in homes.values()]
    if len(homes) < 2 or any(TYPES.match(low(f)) for f in homes) or max(asks) > 1 and not min(asks):
        return {}
    return {n: f for f, names in homes.items() for n in names}


def whole(docs, key='', title=''):
    """Все документы об одной перевозке."""
    docs = [(x['name'], x['text']) for x in docs if not x['past']]
    return {'units': [{'key': key, 'title': title, 'docs': docs, 'deal': '', 'ask': False, 'note': ''}] if docs else [], 'loose': [], 'extra': [], 'deals': []}


def split(docs, company='', where=None, deals=None, past=()):
    """Раскладывает документы. docs: [{'name', 'folder', 'text', 'past'}], company: наша компания, where: решения человека {имя файла: ключ поручения, NEW, ALL или NOBODY},
    deals: его же решения о договоре {ключ поручения: договор или NOBODY}, past: поля прошлых поручений.
    Возвращает {'units': [{'key', 'title', 'docs': [(имя, текст)], 'deal': договор с экспедитором, 'ask': его должен выбрать человек, 'note': почему в экспедиторе можно сомневаться}],
    'loose': [имена, для которых связи не видно], 'extra': [номера заявок из 1С без документов], 'deals': [{'id', 'title', 'docs'}], если договоры с разными экспедиторами}."""
    where, deals, ours = where or {}, deals or {}, known(company)
    docs = [{**x, 'text': uliki.tidy(x['name'], x['text'])} for x in docs if not x['past'] and where.get(x['name']) != NOBODY]
    kinds = {x['name']: 'заявка' if where.get(x['name']) == NEW else 'бумага' if x['name'] in where else kind(x['text'], x['name']) for x in docs}
    homes, units = folders([x for x in docs if kinds[x['name']]], kinds), []
    known_by = lambda s: {k for k in s if k.startswith(('имя ', 'номер ', 'контейнер ', 'заявка ', 'бумага '))}
    sides = {k for x in docs if kinds[x['name']] == 'договор' for k in known_by(signs(x['text'], ours, x['name']))}  # экспедитора называют в документах разных перевозок

    def give(u, name, text, learn=True):
        u['docs'].append((name, text))
        if learn:
            u['signs'].update(signs(text, ours, name))

    def unit(x, text, key):
        """Новая перевозка или ещё один документ уже известной."""
        mine, number, home, new = signs(text, ours, x['name']), own(text, x['name']), homes.get(x['name'], ''), where.get(x['name']) == NEW
        for u in () if new else units:
            if home != u['home'] or number and u['own'] and number != u['own']:
                continue
            shared = {k.split(' ')[0] for k in mine if k in u['signs'] and k not in sides}
            strangers = not shared & {'имя', 'номер'} and all(any(k.startswith(('имя ', 'номер ')) for k in s) for s in (mine, u['signs']))  # одинаковые номера бывают и у разных заказчиков
            if home or number and number == u['own'] and not strangers or 'контейнер' in shared or shared & {'имя', 'номер'} and len(shared & {'дата', 'число', 'контейнеров'}) > 1:
                return give(u, x['name'], text)
        units.append({'key': key, 'title': title(x['name'], text, home), 'docs': [(x['name'], text)], 'signs': mine, 'own': number, 'home': home})

    of = lambda s, what: {k for k in s if k.startswith(what)} - sides

    def foreign(a, u):
        """Документы точно о разных перевозках: и города, и названия у них свои, а веса не совпадают."""
        b = u['signs']
        if (known_by(a) & known_by(b) | of(a, 'число ') & of(b, 'число ')) - sides:
            return False
        one, two = (x - {f'город {p}' for p in PROVINCES} or x for x in (of(a, 'город '), of(b, 'город ')))
        if one & two:  # один город общий, а стороны другие или контейнеров другое число: «в Тяньцзинь» и «из Тяньцзиня»
            apart = [x and y and not x & y for x, y in ((of(a, k), of(b, k)) for k in ('имя ', 'контейнеров ', 'номер '))]
            return bool(len(one) > 1 and one - two and two - one and (any(apart[1:]) or apart[0] and len(one & two) < 2))
        if one and two:
            return True
        if of(a, 'имя ') and of(b, 'имя '):
            return not of(a, 'имя ') & of(b, 'имя ')
        return not two and not of(b, 'имя ') and bool(AGAIN.search(low(u['docs'][0][1])))  # «всё как в поручении № 12»: своих городов и названий в просьбе нет

    def kin(a, b):
        """Насколько неполная заявка похожа на продолжение другого документа: «букинг во вложении, из Хайфона в Селятино»."""
        if of(a, 'имя ') and of(b, 'имя ') and not of(a, 'имя ') & of(b, 'имя '):
            return 0
        b = facing(b)
        return sum(min(w, b[k]) for k, w in a.items() if k in b and k not in sides and not k.startswith(('слово ', 'особое ', 'месяц ', 'контейнеров ')))

    place = {x['name']: i for i, x in enumerate(docs)}
    for x in sorted((x for x in docs if kinds[x['name']] == 'заявка'), key=lambda x: not story(x['text']) and where.get(x['name']) != NEW):  # сначала полные заявки
        parts = pieces(x['text'])
        if len(parts) == 1 and not story(x['text']) and where.get(x['name']) != NEW and x['name'] not in homes:
            mine, number = signs(x['text'], ours, x['name']), own(x['text'], x['name'])
            repeats = lambda u: any(AGAIN.search(low(t)) for t in (x['text'], u['docs'][0][1])) and not {k for k in mine if k in u['signs'] and k.startswith(('заявка ', 'бумага ', 'контейнер '))}  # «ещё одна партия, всё как в прошлый раз» это новая перевозка
            near = [0 if u['home'] or number and u['own'] and number != u['own'] or repeats(u) else kin(mine, u['signs']) for u in units]
            hollow = not {k for k in mine if k.startswith(('имя ', 'номер ', 'контейнер', 'заявка ', 'бумага ', 'город '))} - sides  # «погрузка переносится на 11 апреля, остальное без изменений»: своей перевозки в письме нет
            about, answer = topic(x['name'], x['text'])
            thread = [u for u in units if answer and len(about) > 3 and any(topic(n, t)[0] == about for n, t in u['docs'])]
            if not number and CHANGE.search(low(x['text'])) and (len(thread) == 1 or hollow and len(units) == 1):
                give((thread or units)[0], x['name'], x['text'])
                continue
            if near and (i := best(near, 4.5)) is not None:
                give(units[i], x['name'], x['text'])
                continue
        for i, text in enumerate(parts):
            unit(x, text, x['name'] + (f'#{i + 1}' if len(parts) > 1 else ''))
    for home in dict.fromkeys(homes.values()):  # в папке перевозки заявки может и не быть
        if not any(u['home'] == home for u in units):
            main = max((x for x in docs if homes.get(x['name']) == home and kinds[x['name']] != 'договор'), key=lambda x: score(x['text']))
            unit(main, main['text'], main['name'])
    for x in sorted((x for x in docs if kinds[x['name']] in ('бумага', 'письмо') and x['name'] not in where and x['name'] not in homes and story(x['text'])), key=lambda x: -score(x['text'])):
        mine = known_by(signs(x['text'], ours, x['name'])) - sides  # черновик накладной, а заявки к нему нет: это своя перевозка
        nameless = [u['signs'] for u in units if not {k for k in u['signs'] if k.startswith('имя ')} - sides]  # «примите к перевозке насосы по упаковочному листу»: сторон в письме нет
        if mine and not any(mine & u['signs'].keys() for u in units) and max(ties([*nameless, {}], signs(x['text'], ours, x['name'])), default=0) < 1.4 and not (units and table(x['text']) and rows(x['text'], [u['signs'] for u in units], ours)[0]):
            unit(x, x['text'], x['name'])
    taken = {n for u in units for n, _ in u['docs']}
    strays = {x['name']: signs(x['text'], ours, x['name']) for x in docs if kinds[x['name']] in ('бумага', 'письмо') and x['name'] not in {*where, *homes, *taken}}
    for x in sorted((x for x in docs if x['name'] in strays), key=lambda x: (kinds[x['name']] == 'бумага', -score(x['text']))):
        mine = strays[x['name']]  # «Едет партия велосипедов из Тяньцзиня в Казань, вышло два 40HC»: слова «просим» нет, а перевозка есть
        told = kinds[x['name']] == 'письмо' and counts(x['text']) or any(kin(mine, s) >= 3 for n, s in strays.items() if n != x['name'])  # или о ней говорят сразу два документа: письмо и инвойс
        told = told or counts(x['text']) and len(of(mine, 'имя ')) > 1 and all(of(u['signs'], 'имя ') for u in units)  # или в инвойсе названы обе стороны, и обе чужие
        if told and score(x['text']) > 2 and all(foreign(mine, u) for u in units):
            unit(x, x['text'], x['name'])
    units.sort(key=lambda u: (place[u['docs'][0][0]]))
    if len(units) < 2:
        return whole(docs, *((units[0]['key'], units[0]['title']) if units else ()))

    units, contracts, rest, extra = units[:MAX_UNITS], [], [], []
    placed = {n for u in units for n, _ in u['docs']}
    for x in docs:
        name, text = x['name'], x['text']
        if name in placed or not kinds[name]:
            continue
        near = [u for u in units if u['home'] and u['home'] == homes.get(name)]
        if where.get(name) == ALL:
            for u in units:
                give(u, name, text, False)
        elif u := next((u for u in units if u['key'] == where.get(name)), None):
            give(u, name, text)
        elif kinds[name] == 'договор':
            contracts.append((name, text))
            if len(near) == 1:
                give(near[0], name, text, False)
        elif len(near) == 1:
            give(near[0], name, text)
        else:
            rest.append(x)
    marks = {x['name']: signs(x['text'], ours, x['name']) for x in rest}
    while rest:  # сначала то, что связано крепче: после этого у перевозки больше примет
        found, seen = [], [{k: 1.5 if k in sides else w for k, w in u['signs'].items()} for u in units]  # имя экспедитора стоит в бумагах всех его перевозок
        for x in rest:
            mine, parts, others = marks[x['name']], None, []
            scores, asked = ties(seen, mine), {k.split(' ', 1)[1] for k in mine if k.startswith('заявка ')}
            for i, u in enumerate(units):
                if homes.get(x['name']) and homes[x['name']] != u['home']:
                    scores[i] = 0
                if asked and u['own'] and u['own'] not in asked:  # в документе назван номер другой заявки
                    scores[i] *= 0.3
            if table(x['text']):
                parts, others = rows(x['text'], seen, ours)
            found.append((100 if parts else max(scores), parts or ({i: x['text']} if (i := best(scores)) is not None and any(not k.startswith('контейнеров ') for k in mine if k in facing(seen[i])) else {}), others))
        at = max(range(len(rest)), key=lambda i: (bool(found[i][1]), found[i][0]))
        if not found[at][1]:
            break
        x = rest.pop(at)
        extra += found[at][2]
        for n, text in found[at][1].items():
            give(units[n], x['name'], text)
    lists = {x['name']: len(n) for x in rest if (n := check.containers([('', x['text'])])) and not any(k.startswith('имя ') for k in marks[x['name']])}  # список контейнеров без других примет: подходит число контейнеров или больше некому
    while lists:
        free = {i: counts('\n'.join(t for _, t in u['docs']), True) for i, u in enumerate(units) if not any(k.startswith('контейнер ') for k in u['signs'])}
        fits = {n: [i for i, said in free.items() if size in said] or [i for i, said in free.items() if not said] for n, size in lists.items()}
        sure = next((n for n, at in fits.items() if len(at) == 1 and sum(at[0] in x for x in fits.values()) == 1), None)
        if not sure:
            break
        x = next(x for x in rest if x['name'] == sure)
        rest.remove(x)
        del lists[sure]
        give(units[fits[sure][0]], sure, x['text'])

    groups = families(contracts, ours)
    theirs = [f for f in groups if f['ours'] not in SELLERS]  # договоры, по которым мы платим
    routes = [towns('\n'.join(t for _, t in u['docs'])).keys() for u in units]
    only = {n: at for n, t in contracts if offer(t) and (at := [i for i, r in enumerate(routes) if len(r & towns(t).keys()) > 1])}  # письмо о ставке на маршрут одной из перевозок
    everything = groups, theirs
    for i, u in enumerate(units):
        groups, theirs = ([f for f in x if any(i in only.get(n, [i]) for n, _ in f['docs'])] for x in everything)
        have, u['ask'], u['note'] = {n for n, _ in u['docs']}, False, ''
        told = [f for f in groups if sum(w for k, w in u['signs'].items() if k in f['signs'] and k.split(' ')[0] in ('договор', 'имя', 'номер') and (len(groups) == 1 or sum(k in g['signs'] for g in groups) < len(groups))) >= 4]
        mine = [f for f in theirs if f in told or have & {n for n, _ in f['docs']}]
        if u['key'] in deals:
            mine, told = [f for f in theirs if f['id'] == deals[u['key']]], [f for f in told if f not in theirs]
            u['note'] = '' if mine else 'Договор с экспедитором не выбран: впишите экспедитора, договор и ставку сами.'
        elif theirs and not mine and not any(where.get(n) and kind(t, n) == 'договор' for n, t in u['docs']):  # договор мог приложить сам человек
            f, note = pick(u, theirs, past)
            if rivals(theirs):
                mine, u['ask'], u['note'] = [f] if f else [], not f and 'не выбран' in note, note
            elif f or 'не выбран' in note or not AGAIN.search(low(' '.join(t for _, t in u['docs']))):
                mine = theirs
            else:  # договор один, но просят как в прошлый раз, а тогда был другой экспедитор
                u['note'] = note
        u['deal'] = mine[0]['id'] if mine else ''
        for f in [*mine, *(f for f in told if f not in mine)]:
            u['docs'] += [d for d in f['docs'] if d[0] not in have and i in only.get(d[0], [i])]
    theirs = everything[1]
    used = {n for u in units for n, _ in u['docs']}
    chosen = {n for f in theirs for n, _ in f['docs']} if rivals(theirs) else set()  # о договорах с разными экспедиторами спрашивают отдельно, для каждой перевозки
    return {'units': [{k: u[k] for k in ('key', 'title', 'docs', 'deal', 'ask', 'note')} for u in units], 'extra': list(dict.fromkeys(extra)),
            'loose': [x['name'] for x in docs if x['name'] not in used and kinds[x['name']] and x['name'] not in chosen],
            'deals': [{'id': f['id'], 'title': f['title'], 'docs': [n for n, _ in f['docs']]} for f in theirs] if rivals(theirs) else []}


def lay(docs, company='', where=None, deals=None, past=()):
    """То же, что split, но на необычных документах программа не останавливается: всё идёт в одно поручение, и об этом сказано в broken."""
    try:
        return split(docs, company, where, deals, past)
    except Exception as e:
        zhurnal.fault('раскладка')
        return {**whole([x for x in docs if (where or {}).get(x['name']) != NOBODY]), 'broken': f'Разложить документы по перевозкам не получилось ({type(e).__name__}), поэтому все они пойдут в одно поручение. Если перевозок несколько, пришлите документы каждой отдельно.'}
