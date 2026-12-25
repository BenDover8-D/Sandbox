"""Обратный случай: заказчик это партнёр, а экспедитор мы. Поручение готовится от имени партнёра, файл XML он загружает в свой Контур, проверяет и подписывает сам."""
import re

import epe
import pachka
import uliki
from check import to_date
from pamyat import core
from spisok import number_key


class Unknown(Exception):
    """Текст показывается сотруднику."""


BUYERS = ('клиент', 'заказчик', 'покупатель', 'грузоотправитель', 'грузополучатель')  # так договор называет того, кто платит: это не наш случай
NUMBER = lambda word, digits: re.compile(rf'(?i)(?<![а-я]){word}(?![а-яё])[^\d\n]{{0,40}}({digits})(?!\d)')
INN, KPP, OGRN, PAIR = NUMBER('ИНН', r'\d{12}|\d{10}'), NUMBER('КПП', r'\d{9}'), NUMBER('ОГРН(?:ИП)?', r'\d{15}|\d{13}'), re.compile(r'(?i)ИНН\s*/\s*КПП[^\d\n]{0,20}(\d{10}|\d{12})\s*/\s*(\d{9})')
NAMED = re.compile(rf'(?:{uliki.FORM}|(?i:{"|".join(x for _, x in uliki.LONG)}))\s*[«"“]\s*([^»"”\n]{{3,80}})')
PLACE = re.compile(r'(?i)(?:адрес\s+(?:регистрации|места\s+нахождения|\(место\s+нахождения\))|юридический\s+адрес|юр\.\s*адрес|место\s+нахождения|(?<!почтовый )(?<!фактический )(?<!электронный )\bадрес(?=\s*:))[^:\w\n]{0,4}[:–—-]?\s*([^\n]{12,300})')


def titled(texts, name):
    """Название с формой собственности, как в договоре: «ПАО «Ромашка»»."""
    name = re.sub(rf'^{uliki.FORM}\s+(?=\S)', '', name.strip()).strip(' «»"“”')
    rx = r'\s+'.join(re.escape(x) for x in name.split())
    for text in texts:
        if m := re.search(rf'({uliki.FORM})\s*[«"“]\s*{rx}\s*[»"”]', text):
            return f'{m[1]} «{name}»'
        for short, long in uliki.LONG:
            if re.search(rf'(?i:{long})\s*[«"“]\s*{rx}\s*[»"”]', text):
                return f'{short} «{name}»'
    return name


def requisites(docs, name):
    """Реквизиты компании из договора одной строкой. В договоре они бывают столбиком: название, ОГРН, ИНН, адрес, а ниже то же о второй стороне."""
    key, best = core(name), {}
    for _, text in docs:
        lines = text.split('\n')
        for i, line in enumerate(lines):
            if len(key) < 4 or key not in core(line):
                continue
            got, at = {}, line.lower().replace('ё', 'е').find(name.lower().replace('ё', 'е').split('«')[-1].strip(' »"')[:12])
            near = [line[max(at, 0):], *lines[i + 1:i + 16]]
            cells = line.split('|')
            col = next((c for c, x in enumerate(cells) if key in core(x)), 0)
            if len(cells) > 1 and any(c != col and NAMED.search(x) for c, x in enumerate(cells)):  # реквизиты сторон двумя столбцами: берём только свой
                head = not NAMED.search(cells[0])  # первый столбец с подписями «ИНН / КПП», «Адрес»
                near = [cells[col]]
                for x in lines[i + 1:i + 16]:
                    if (row := x.split('|')) and len(row) == len(cells):
                        near.append((row[0].strip() + ': ' if head and col else '') + row[col].strip())
                    elif '|' in x or NAMED.search(x):
                        break
            for j, x in enumerate(near):
                stranger = next((m for m in NAMED.finditer(x) if (c := core(m[1])) and c not in key and key not in c), None)  # дальше речь о другой компании
                x = x[:stranger.start()] if stranger else x
                if m := PAIR.search(x):
                    now = {'ИНН': m[1], 'КПП': m[2]}
                else:
                    now = {k: m[1] for k, rx in (('ИНН', INN), ('КПП', KPP), ('ОГРН', OGRN)) if (m := rx.search(x))}
                if any(k in got and got[k] != v for k, v in now.items()):  # пошли реквизиты другой стороны
                    break
                got.update(now)
                if 'адрес' not in got and 'ИНН' in got | now and (m := PLACE.search(x)) and '@' not in m[1]:
                    where = m[1]
                    if j + 1 < len(near) and re.search(r'(?:,|\b(?:г|ул|обл|д|пер|пр|пос|р-н|стр|корп|оф)\.)\s*$', where) and not re.match(r'\W*(?:ИНН|ОГРН|КПП|адрес|тел|\w+:)', near[j + 1], re.I):  # строка перенесена
                        where += ' ' + near[j + 1]
                    where = NAMED.split(where)[0]
                    where = re.split(r'(?i)[,;.]?\s*\b(?:ИНН|ОГРН|КПП|именуем|р/с|тел\b|телефон|в лице|далее|\(далее)', where)[0].lstrip(' :')
                    got['адрес'] = re.sub(r'^(?:Российская Федерация|Россия|РФ)\s*,\s*', '', where.strip(' []()')).strip(' ,;.[]')
                if stranger:
                    break
            if 'ИНН' in got and len(got) > len(best):
                best = got
    return ', '.join([titled([t for _, t in docs], name), *(f'{k} {best[k]}' for k in ('ИНН', 'КПП', 'ОГРН') if k in best), *([f'адрес: {best["адрес"]}'] if 'адрес' in best else [])]) if best else ''


TERM = re.compile(r'(?i)(?:окончание\s+действия|действу\w+|действителен|срок\s+действия)[^.\d]{0,80}?(?:до|по|:)\s*«?(\d{1,2}[.\s»]+(?:\d{1,2}|[а-я]{3,8})[.\s]+\d{4})')
LONGER = re.compile(r'(?i)пролонг|автоматически\s+продл|продл[её]н\w*\s+на')


def terms(docs):
    """Только фразы о сроке договора, чтобы после ответа не держать сами документы."""
    return [(n, '\n'.join(m[0] for m in TERM.finditer(t))) for n, t in docs if not LONGER.search(t) and TERM.search(t)]


def expired(docs, date):
    """Договор закончился раньше, чем выписано поручение, а о продлении в нём ни слова: дата окончания."""
    day = to_date(date or '')
    for _, text in docs:
        if day and not LONGER.search(text):
            for m in TERM.finditer(text):
                if (end := to_date(re.sub('[»«]', '', m[1]))) and end < day:
                    return f'{end:%d.%m.%Y}'
    return ''


def client(docs, company):
    """Кто в документах наш заказчик: вторая сторона договора, где экспедитор мы, а без договора «Заказчик: …» в заявке. docs: [(имя, текст)]"""
    ours = pachka.known(company)
    deals = [f for f in pachka.families([(n, t) for n, t in docs if pachka.kind(t, n) == 'договор'], ours) if f['name'] and f['ours'] not in BUYERS]
    names = {f['who']: f['name'] for f in deals}
    if not names:
        said = [m[1].strip(' «»"') for _, t in docs for m in re.finditer(r'(?im)^\W*(?:заказчик|клиент)\s*[:|—–-]\s*([^\n|,]{3,120})', t)]
        names = {core(x): x for x in said if len(core(x)) > 3 and not mine(x, company)}
    if len(names) != 1:
        raise Unknown('В документах названо несколько заказчиков. Впишите партнёра в поле «Партнёр».' if names else 'Не нашёл в документах, кто заказчик. Впишите партнёра в поле «Партнёр» или добавьте договор с ним.')
    return titled([t for _, t in docs], next(iter(names.values())))


def sells(docs, company):
    """Во всех договорах экспедитор мы: тогда поручение выписывает партнёр"""
    ours = pachka.known(company) if company else []
    deals = pachka.families([(n, t) for n, t in docs if pachka.kind(t, n) == 'договор'], ours) if ours else []
    return bool(deals) and all(f['ours'] in pachka.SELLERS for f in deals)


def mine(name, company):
    """Наша ли это компания"""
    ours, name = [x for x in pachka.known(company) if len(x) > 3], core(name or '')
    return bool(name) and any(x == name or x in name or name in x for x in ours)


def deal_number(docs, values):
    deal = epe.split_contract((values or {}).get('contract', ''))
    m = None if deal else pachka.DEAL.search('\n'.join(t for _, t in docs).lower())
    return deal[1] if deal else m[1] if m else ''


def who(typed, docs, company, saved=None, past=(), values=None):
    """Заказчик с реквизитами. Ищет по порядку: что вписал человек, вторая сторона готового поручения, договор среди документов, сохранённый договор с тем же номером, прошлые поручения по этому договору."""
    if typed and epe.split_party(typed).get('inn'):
        return typed
    number = deal_number(docs, values)
    stored = list(saved('', number)) if saved and number else []
    same = [p for p in reversed(list(past)) if p.get('client') and not mine(p['client'], company) and (deal := epe.split_contract(p.get('contract', ''))) and number_key(deal[1]) == number_key(number)]
    if not typed:
        sides = [x for k in ('client', 'forwarder_details') if (x := (values or {}).get(k)) and not mine(x, company)]
        if sides:
            return sides[0]
        for these in (docs, stored):
            try:
                typed = client(these, company)
                break
            except Unknown as e:
                why = e
        else:
            if same:
                return same[0]['client']
            raise Unknown(f'Не нашёл, кто заказчик по договору № {number}. Впишите партнёра с ИНН или добавьте договор с ним.') if number and values else why
    for these in (docs, stored):
        if full := requisites(these, typed):
            return full
    return next((p['client'] for p in (*same, *reversed(list(past))) if core(p.get('client', '')) == core(typed)), typed)


class View:
    """Память для поручений одного клиента: своё не попадает в поручения партнёра, а его реквизиты и ставки в наши."""
    def __init__(self, memory, company, partner=None):
        self.memory, self.company, self.partner = memory, company, partner

    def fits(self, name):
        if self.partner:
            return bool(name) and core(name) == core(self.partner)
        return not name or not self.company or mine(name, self.company)

    def past(self):
        own = lambda p: bool(self.partner) or not mine(p.get('forwarder_details') or p.get('forwarder_name', ''), self.company)  # где экспедитор мы, не образец для наших поручений
        return [p for p in self.memory.past() if self.fits(p.get('client', '')) and own(p)]

    def correct(self, found, docs=(), last=True):
        import uchyoba
        uchyoba.apply([f for f in self.memory.fixes if self.fits(f.get('client', ''))], found, docs, last)
