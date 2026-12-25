"""Сверка с готовым поручением: программа заполнила поручение по документам, а человек когда-то сделал его сам в Контуре. Так видна точность на настоящих документах.
Считается на этом компьютере. В память программы готовое поручение отсюда не попадает: иначе она подсказала бы себе ответы."""
import re

from check import squash, to_date, to_number
from fields import FIELDS
from pamyat import PAST, core
from strany import country, low
from vyvod import same, stations

OUR_OWN = ('number', 'date')  # свой номер и дату поручения заявка и договор не знают
DATES = ('ready_from', 'ready_to', 'delivery_from', 'delivery_to')
COUNTS = ('containers', 'tare_kg', 'places', 'net_kg', 'gross_kg', 'rate')
COMPANIES = ('client', 'forwarder_name', 'forwarder_details', 'sender_name', 'receiver_name')
PLAIN = re.compile(r'\b(улиц|город|област|район|провинц|республик|проспект|переул|шоссе|корпус|строени|помещени|комнат|офис|литер|этаж|станц|контейнер|штук|транспортн|экспедиционн|услуг|включа|перевозк)\w*')


def _inn(text):
    return set(re.findall(r'(?<!\d)(?:\d{12}|\d{10})(?!\d)', text))


def _company(a, b):
    if _inn(a) and _inn(b):
        return bool(_inn(a) & _inn(b))
    a, b = core(a), core(b)
    return len(min(a, b, key=len)) > 2 and (a in b or b in a)


def _contract(text):
    """(номер, дата) самого договора, даже если записано «Приложение № 7 к договору № …»"""
    m = [*re.finditer(r'(?:договор|контракт)\w*[^№]{0,80}№\s*№?\s*(\S+)', text, re.I)][-1:] or [*re.finditer(r'№\s*№?\s*(\S+)', text)][:1]
    return squash(m[0][1]) if m else squash(text), re.findall(r'\d\d\.\d\d\.\d{4}', text[m[0].end():] if m else text)[:1]


def _text(a, b, share):
    """Свободный текст: в коротком из двух почти все слова и числа есть и в длинном, а суммы все."""
    words = lambda s: {w[:5] for w in re.findall(r'[а-яa-z]{4,}', PLAIN.sub(' ', low(s)))}
    numbers = lambda s: {n.lstrip('0') for n in re.findall(r'\d+', s)}
    sums = lambda s: {n for n in (re.sub(r'\D', '', x) for x in re.findall(r'(?<![\d.])\d{1,3}(?:[ \u00a0\u202f]\d{3})+|(?<![\d.])\d{4,}', s)) if not re.fullmatch('20[2-4]\\d', n)}
    for part, need in ((words, share), (numbers, 0.5), (sums, 1)):
        small, big = sorted((part(a), part(b)), key=len)
        if small and len(small & big) < need * len(small):
            return False
    return bool(words(a) & words(b) or numbers(a) & numbers(b))


def agrees(key, a, b):
    """Одно ли и то же записано, если не придираться к оформлению."""
    if squash(a) == squash(b):
        return True
    if key in DATES:
        return bool(to_date(a)) and to_date(a) == to_date(b)
    if key in COUNTS:
        a, b = to_number(a), to_number(b)
        return a is not None and b is not None and abs(a - b) < 0.5  # граммы люди округляют
    if key in COMPANIES:
        return _company(a, b)
    if key.endswith('country') or key == 'origin':
        a, b = country(a), country(b)
        return bool(a and b) and a[0] == b[0]
    if key in ('gng', 'tnved'):
        a, b = sorted((re.sub(r'\D', '', a), re.sub(r'\D', '', b)), key=len)
        return len(a) >= 6 and b.startswith(a)
    if key == 'contract':
        (a, day), (b, other) = _contract(a), _contract(b)
        return a == b and (not day or not other or day == other)
    if key == 'route':
        a, b = stations(a), stations(b)
        return len(a) == len(b) and all(map(same, a, b))
    return key in ('sender_address', 'receiver_address', 'destination', 'cargo', 'service') and _text(a, b, 0.5 if key == 'service' else 0.6 if key == 'cargo' else 0.7)


def compare(found, done, past=()):
    """found: поля, как их заполнила программа, до правок человека. done: готовое поручение. past: память программы.
    rows: поля, которые заполнены в готовом: state same, differs или empty. extra: что программа заполнила сверх готового. known: это поручение уже лежит в памяти."""
    rows, extra = [], []
    for k in FIELDS:
        ours, theirs, status = found[k]['value'], done.get(k, ''), found[k]['status']
        if k in OUR_OWN or not ours and not theirs:
            continue
        if not theirs:
            extra.append({'key': k, 'ours': ours})
        else:
            rows.append({'key': k, 'state': 'empty' if not ours else 'same' if agrees(k, ours, theirs) else 'differs', 'ours': ours, 'theirs': theirs, 'asked': status == 'check', 'past': status == PAST})
    twin = any(squash(p.get('number', '')) == squash(done['number']) and p.get('date') == done['date'] and core(p.get('forwarder_name', '')) == core(done['forwarder_name']) for p in past)
    return {'rows': rows, 'extra': extra, 'known': twin, 'title': f'№ {done["number"]} от {done["date"]}'}
