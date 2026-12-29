"""Память программы: поля прошлых поручений и исправления человека. Лежит только на этом компьютере, в файле, который открыт только его владельцу.
Сами документы сюда не попадают. По прошлым поручениям программа заполняет похожую перевозку, а исправленное однажды больше не путает."""
import collections
import functools
import json
import os
import re
import threading
from datetime import date

import llm
import popravki
import uchyoba
from check import squash, to_date, to_number
from fields import FIELDS
from strany import country, low
from uliki import FORM, amount, human, root
from vyvod import THOUGHT, put, same, stations

PAST = 'past'
MAX_ORDERS = 3000
# поля, которые от перевозки к перевозке не меняются, пока те же стороны и груз
GROUPS = {'forwarder_name': ('forwarder_name', 'forwarder_details', 'forwarder_inn', 'contract', 'registry_number'), 'sender_name': ('sender_name', 'sender_inn', 'sender_country', 'sender_address'),
          'receiver_name': ('receiver_name', 'receiver_country', 'receiver_address', 'destination'), 'cargo': ('cargo', 'gng', 'tnved', 'origin'), 'route': ('route',), 'client': ('client',)}
STABLE = [k for keys in GROUPS.values() for k in keys]
AGAIN = re.compile(r'прошл\w+ (раз|поручени|отправк|перевозк|заявк)|в прошлом|как (раньше|прежде|обычно|всегда)|тех же условиях|так же|прежн|повтор|аналогич|опять|снова|ещ[её] раз|ещ[её] (одн|\d)|те же|тот же|та же|тому же|той же|того же')


@functools.lru_cache(20000)  # прошлых поручений бывают тысячи, а сравнивают их с каждой перевозкой
def core(name):
    """Название без формы собственности и реквизитов: «ООО «Ромашка», ИНН …» и «Ромашка» это одна компания."""
    name = re.split(r',|\bИНН\b|\bБИН\b', re.sub(r'(?i)(\w+ое )?акционерное общество|(общество|товарищество) с ограниченной ответственностью', '', name))[0]
    return squash(re.sub(rf'^\W*{FORM}\b|(?<=[\s»"”)]){FORM}\W*$|\b(co|ltd|llc|llp|inc|limited|gmbh)\b\.?', '', name, flags=re.I))  # в 1С пишут «Ромашка ООО»


@functools.lru_cache(20000)
def stems(text):
    return [w[:6] for w in re.findall('[а-яa-z]{5,}', low(re.sub(r'\(.*?\)|\b(ГНГ|ЕТСНГ|ТН ВЭД).*', '', text)))]


@functools.lru_cache(20000)
def _way(route):
    return [re.sub('[аеиойыьэюя]$', '', low(re.sub(r'\W.*', '', s)))[:7] for s in stations(route)]


def title(p):
    return f'поручение № {p.get("number") or "без номера"}' + (f' от {p["date"]}' if p.get('date') else '')


def when(p):
    return to_date(p.get('date') or '') or date.min


class Memory:
    def __init__(self):
        self.path, self.lock = os.path.join(llm.data_dir(), 'pamyat.json'), threading.Lock()
        try:
            with open(self.path, encoding='utf-8') as f:
                saved = json.load(f)
        except (OSError, ValueError):
            saved = {}
        self.orders, self.fixes, self.scores, self.rows, self.wrote = (list(saved.get(k, [])) for k in ('orders', 'fixes', 'scores', 'rows', 'wrote'))  # rows: чему научили исправления списка договоров, wrote: какие строки списка записала программа и где их файлы
        self.facts = {'members': {}, 'prolonged': [], 'inns': {}}  # постоянные ответы сотрудника: идентификаторы компаний в ЭДО по ИНН, ИНН компаний по названию и номера продлённых договоров
        self.recall(saved.get('facts'))

    def save(self):
        part = self.path + '.part'
        with open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w', encoding='utf-8') as f:
            json.dump({'orders': self.orders, 'fixes': self.fixes, 'scores': self.scores, 'facts': self.facts, 'rows': self.rows, 'wrote': self.wrote[-500:]}, f, ensure_ascii=False)
        os.replace(part, self.path)

    def recall(self, facts):
        facts = facts if isinstance(facts, dict) else {}
        self.facts = {'members': {**{str(k): str(v) for k, v in dict(facts.get('members') or {}).items()}, **self.facts['members']},
                      'prolonged': list(dict.fromkeys([*self.facts['prolonged'], *map(str, facts.get('prolonged') or [])])),
                      'inns': {**{str(k): str(v) for k, v in dict(facts.get('inns') or {}).items()}, **self.facts['inns']}}

    def note(self, fact):
        """Ответ, который не придётся давать второй раз."""
        with self.lock:
            if fact[0] in ('members', 'inns'):
                self.facts[fact[0]][fact[1]] = fact[2]
            elif fact[1] and fact[1] not in self.facts['prolonged']:
                self.facts['prolonged'].append(fact[1])
            self.save()

    def inn(self, name):
        """ИНН российской компании, который сотрудник уже называл или который стоит в прошлом поручении. '' если неизвестен"""
        if not (key := core(name)):
            return ''
        old = (m[1] for p in reversed(self.past()) if not p.get('quiet') for k in ('receiver_name', 'client', 'forwarder_details') if core(p.get(k) or '') == key and (m := re.search(r'ИНН\W{0,3}(\d{12}|\d{10})(?!\d)', p[k])))
        return self.facts['inns'].get(key) or next(old, '')

    def past(self):
        """Сначала поручения, о которых человек ничего не сказал: у остальных, проверенных, перевес."""
        return [{**o['fields'], 'quiet': True} for o in self.orders if o.get('quiet')] + [o['fields'] for o in self.orders if not o.get('quiet')]

    def state(self):
        last = max(self.past(), key=when, default=None)
        return {'orders': len(self.orders), 'fixes': len(self.fixes), 'last': last and title(last), 'quiet': sum(bool(o.get('quiet')) for o in self.orders)}

    def learned(self):
        """Чему программа научилась и как часто человек её исправляет: для страницы."""
        names = {k: n for k, (_, n, _) in FIELDS.items()}
        recent, earlier = self.scores[-10:], self.scores[-20:-10]
        share = lambda some: round(100 - 100 * sum(len(s['changed']) for s in some) / max(1, sum(s['all'] for s in some)), 1) if some else None
        often = collections.Counter(k for s in recent for k in s['changed']).most_common(3)
        return {'lessons': [uchyoba.told(f, names) for f in reversed(self.fixes[-200:])], 'count': len(recent), 'share': share(recent), 'before': share(earlier) if len(earlier) > 4 else None,
                'silent': sum(len(s['silent']) for s in recent), 'often': [names[k] for k, _ in often]}

    def forget(self, uid):
        """Человек увидел в списке лишнюю правку."""
        with self.lock:
            self.fixes = [f for f in self.fixes if f.get('uid', '') != uid]
            self.save()

    def add(self, id, values, before=None, docs=()):
        """Поручение, которое человек проверил и выдал. id: одно и то же поручение могли выгрузить несколько раз. before: что программа поставила сама, docs: из чего.
        Из документов запоминаются только подписи строк, из которых человек взял верное число."""
        values = {k: ' '.join(str(v).split()) for k, v in values.items() if str(v or '').strip()}
        with self.lock:
            twin = lambda o: o['id'] == id or values.get('number') and all(squash(o['fields'].get(k, '')) == squash(values.get(k, '')) for k in ('number', 'date', 'forwarder_inn'))
            self.orders = [o for o in self.orders if not twin(o)][-MAX_ORDERS + 1:] + [{'id': id, 'fields': values}]
            if before:
                self.fixes = uchyoba.learn(self.fixes, id, values, before, docs, STABLE, title(values))
                self.scores = [s for s in self.scores if s['id'] != id][-199:] + [{'id': id, **uchyoba.score(values, before)}]
            self.save()

    def silent(self, id, values, before):
        """Человек получил поручение и за час ничего не ответил. Оно записывается как выполненное, но молчание не проверка: сомнительные поля не запоминаются,
        правила на нём не крепнут, а в похожей перевозке взятое отсюда всегда с пометкой."""
        values = {k: ' '.join(str(v).split()) for k, v in values.items() if str(v or '').strip() and (k in ('number', 'date', 'forwarder_name', 'forwarder_inn') or before.get(k, {}).get('status') != 'check')}
        with self.lock:
            same = lambda o: o['id'] == id or values.get('number') and all(squash(o['fields'].get(k, '')) == squash(values.get(k, '')) for k in ('number', 'date', 'forwarder_inn'))
            if any(same(o) and not o.get('quiet') for o in self.orders):
                return
            self.orders = [o for o in self.orders if not same(o)][-MAX_ORDERS + 1:] + [{'id': id, 'fields': values, 'quiet': True}]
            self.save()

    def tell(self, id, keys, text, values):
        """Замечание, из которого не видно, откуда брать верное значение: в похожей перевозке программа напомнит о нём."""
        with self.lock:
            self.fixes = uchyoba.tell(self.fixes, id, keys, text, values, title(values))
            self.save()

    def undo(self, id):
        """Исправление отменили: ни поручения, ни того, чему оно научило."""
        with self.lock:
            self.orders = [o for o in self.orders if o['id'] != id]
            self.scores = [s for s in self.scores if s['id'] != id]
            self.fixes = uchyoba.without(self.fixes, id, True)
            self.save()

    def taught(self, id):
        """Чему научило это поручение, словами."""
        names = {k: n for k, (_, n, _) in FIELDS.items()}
        return [uchyoba.told(f, names) for f in self.fixes if id in f.get('ids', [])]

    def lesson(self, was, now, table=None, alts=None):
        """Человек исправил строку списка договоров. Возвращает новые уроки."""
        with self.lock:
            self.rows, fresh = popravki.learn(self.rows, was, now, table, alts)
            if fresh:
                self.save()
            return fresh

    def filed(self, row):
        """Что программа записала в список и в какой папке файлы: {partner, number, date, folder, alts} или None."""
        keys = ('partner', 'number', 'date')
        return next((x for x in reversed(self.wrote) if all(x.get(k, '') == row.get(k, '') for k in keys)), None)

    def file(self, row, folder, alts=None, was=None):
        with self.lock:
            entry = {**{k: row.get(k, '') for k in ('partner', 'number', 'date')}, 'folder': folder, 'alts': alts or {}}
            self.wrote = [x for x in self.wrote if x != entry and x is not was][-500:] + [entry]
            self.save()

    def join(self, orders, fixes, scores=(), rows=()):
        """Память с другого компьютера. Своё остаётся, одинаковое не повторяется. Возвращает, сколько поручений добавилось."""
        with self.lock:
            key = lambda f: tuple(squash(str(f.get(k, ''))) for k in ('number', 'date', 'forwarder_inn'))
            ids, known = {o['id'] for o in self.orders}, {key(o['fields']) for o in self.orders if o['fields'].get('number')}
            new = [{'id': str(o['id']), 'fields': {k: str(v) for k, v in o['fields'].items()}, **({'quiet': True} if o.get('quiet') else {})} for o in orders if o['id'] not in ids and key(o['fields']) not in known]
            sign = lambda f: (f['key'], *(squash(str(f.get(k, ''))) for k in ('was', 'good', 'bad', 'said', 'client')))
            mine, seen = {sign(f) for f in self.fixes}, {s['id'] for s in self.scores}
            self.orders = (new + self.orders)[-MAX_ORDERS:]
            self.fixes = ([f for f in fixes if f['key'] in FIELDS and ('now' in f or 'good' in f or 'said' in f) and sign(f) not in mine] + self.fixes)[-MAX_ORDERS:]
            self.scores = ([s for s in scores if s['id'] not in seen] + self.scores)[-200:]
            self.rows = ([x for x in rows if isinstance(x, dict) and x.get('kind') in ('name', 'never', 'same', 'usual', 'source') and x not in self.rows] + self.rows)[-500:]
            self.save()
            return len(new)

    def clear(self):
        with self.lock:
            self.rows, self.wrote = [], []
            self.orders, self.fixes, self.scores, self.facts = [], [], [], {'members': {}, 'prolonged': [], 'inns': {}}
            self.save()

    def correct(self, found, docs=(), last=True):
        """Ставит то, на что человек уже исправлял такое же значение в похожей перевозке."""
        uchyoba.apply(self.fixes, found, docs, last)


def earlier(number, docs):
    """«Повторите перевозку по поручению № 71»: это номер прошлого поручения, а не нового."""
    hits = [(m[1], t[max(0, m.start() - 60):m.start()]) for t in (low(t) for _, t in docs) for m in re.finditer(rf'поручени([а-я]*)\s*(?:экспедитору\s*)?(?:№|n\b|номер)?\s*{re.escape(low(number))}(?![\w/-])', t)]
    return bool(hits) and all(end in ('ю', 'и', 'ем') or re.search(r'(?:повтор|образц|копи|аналог|прошл|предыдущ|прежн|как (?:и |в |у )*)[^.\n]{0,40}$', before) for end, before in hits)


def similar(found, docs, past):
    """Похожее прошлое поручение: (поля, чем похоже) или None. Сравниваются и найденные поля, и сам текст документов: в коротком письме ИИ мог ничего не найти."""
    text = squash(' '.join(t for _, t in docs))
    words = low(' '.join(t for _, t in docs))
    value = lambda k: found[k]['value']
    again, called = AGAIN.search(words), set(re.findall(r'поручени\w*\s*(?:экспедитору\s*)?№?\s*([\w/.-]*\w)', words))
    best = None
    for p in past:
        why, score, named = [], 0, bool(p.get('number') and low(p['number']) in called)
        for key, about, points in (('sender_name', 'отправитель', 3), ('receiver_name', 'получатель', 3), ('forwarder_name', 'экспедитор', 2)):
            name = core(p.get(key, ''))
            if len(name) > 3 and (core(value(key)) == name or name in text):
                why.append(about)
                score += points
        cargo = stems(p.get('cargo', ''))
        if cargo and cargo[0] in words:
            why.append('груз')
            score += 1 + sum(s in words for s in cargo) / len(cargo)
        way = _way(p.get('route', ''))
        if len(way) > 1 and len(way[-1]) > 2 and way[-1] in words:
            why.append('куда')
            score += 1.5 + (len(way[0]) > 2 and way[0] in words)
        if named:
            why, score = ['оно названо в документе'], score + 10
        if named or score >= (2 if again else 4) and (again or len(why) > 1):
            best = max([best or (0, False, date.min, None, ''), (score, not p.get('quiet'), when(p), p, ', '.join(why) + (', его никто не подтвердил' if p.get('quiet') else ''))], key=lambda x: x[:3])
    return best and best[3:]


def doubt(found, base):
    """Взятое из поручения, о котором человек промолчал, всегда с пометкой: молчание не доказывает, что там всё верно."""
    if base and base[0].get('quiet'):
        for k, f in found.items():
            if f['status'] == PAST and title(base[0]) in f['note'] and k != 'number':
                f.update(status='check', note=f'{f["note"]}. То поручение никто не подтвердил, сверьте')


def _agrees(main, now, before):
    if main in ('forwarder_name', 'sender_name', 'receiver_name', 'client'):
        return core(now) == core(before)
    if main == 'cargo':
        a, b = set(stems(now)), set(stems(before))
        return bool(a & b)
    a, b = stations(now), stations(before)
    return bool(a and b) and same(a[0], b[0]) and same(a[-1], b[-1])


def _aside(found, p):
    """В заявке назван другой пункт назначения, не тот, куда ведёт маршрут прошлого поручения."""
    there, way = found['destination'], stations(p.get('route', ''))
    if not way or not there['value'] or there['status'] == PAST:
        return False
    here, before, end, words = country(there['value']), country(way[-1]), root(way[-1]), low(there['value'])
    return bool(here and before and here[0] != before[0] or re.search('[а-я]{4}', words) and re.search(end, low(p.get('destination', ''))) and not re.search(end, words))


def take(found, base):
    """Стороны, договор, груз с кодами и маршрут похожего поручения. Документы важнее: берётся только то, чего в них нет."""
    p, why = base
    note = f'как в прошлый раз, {title(p)}'
    for main, keys in GROUPS.items():
        now = found[main]['value']
        if now and not _agrees(main, now, p.get(main, '')):
            if not (found[main].get('guess') and p.get(main) and _agrees('receiver_name', found['receiver_name']['value'], p.get('receiver_name', ''))):
                continue
            put(found, main, p[main], note, PAST)  # в заявке этого нет, а в договоре с экспедитором бывают и другие маршруты
        if main == 'route' and not now and _aside(found, p):
            continue
        for k in keys:
            was = p.get(k, '')
            if was and (not found[k]['value'] or found[k]['status'] == 'check' and k != main or k in ('client', 'sender_name') and squash(found[k]['value']) != squash(was) and squash(found[k]['value']) in squash(was)):
                put(found, k, was, note, PAST)
    if p.get('empty') and not found['cargo']['value'] and found['empty']['status'] != 'ok':
        put(found, 'empty', p['empty'], note, PAST)


def rest(found, base, past, today=None, batch=()):
    """Последнее: ставка, количество на контейнер и срок в пути как в прошлый раз, следующий номер и сегодняшняя дата. batch: поручения этой же пачки, их номера уже заняты."""
    value = lambda k: found[k]['value']
    number = lambda k: to_number(value(k)) if value(k) else None
    if base:
        p, _ = base
        was, old = lambda k: to_number(p.get(k, '') or 'x'), title(p)
        alike = _agrees('forwarder_name', value('forwarder_name'), p.get('forwarder_name', '')) and _agrees('route', value('route'), p.get('route', '')) and value('empty') == p.get('empty', 'Нет')
        if alike and not value('rate') and p.get('rate'):
            put(found, 'rate', p['rate'], f'в документах ставки нет, взята из прошлого раза, {old}. Проверьте, что она ещё действует', PAST)
        if alike and (not value('service') or found['service'].get('guess')) and p.get('service') and value('rate') == p.get('rate'):
            put(found, 'service', p['service'], f'как в прошлый раз, {old}', PAST)
        count, before = number('containers'), was('containers')
        if count and before and _agrees('cargo', value('cargo'), p.get('cargo', '')):
            if not value('tare_kg') and p.get('tare_kg'):
                put(found, 'tare_kg', p['tare_kg'], f'как в прошлый раз, {old}', PAST)
            for k, unit in (('places', ' мест'), ('net_kg', ' кг'), ('gross_kg', ' кг')):
                if (not value(k) or found[k].get('guess') or k == 'places' and value(k) == value('containers') and found[k]['status'] == 'check') and was(k):
                    each = amount(str(round(was(k) / before, 3)))
                    put(found, k, amount(str(round(each * count, 3))), f'в прошлый раз было {human(each)}{unit} на контейнер × {human(count)}, {old}', PAST)
        first, last, a, b = (to_date(p.get(k, '')) for k in ('ready_from', 'ready_to', 'delivery_from', 'delivery_to'))
        start, end = (to_date(value(k)) if value(k) else None for k in ('ready_from', 'ready_to'))
        if alike and first and a and start and not value('delivery_from') and not value('delivery_to') and a >= first:
            put(found, 'delivery_from', f'{start + (a - first):%d.%m.%Y}', f'в прошлый раз груз шёл {(a - first).days} дней, {old}', PAST)
            put(found, 'delivery_to', f'{(end or start) + ((b or a) - (last or first)):%d.%m.%Y}', f'срок в пути как в прошлый раз, {old}', PAST)
    if not value('number') and value('forwarder_name'):
        theirs = lambda orders: [p for p in orders if core(p.get('forwarder_name', '')) == core(value('forwarder_name')) and re.search(r'\d+$', p.get('number', ''))]
        after = lambda n: re.sub(r'\d+$', lambda m: str(int(m[0]) + 1).zfill(len(m[0])), n)
        taken = {p['number'] for p in theirs(batch)}
        if mine := theirs(past) or theirs(batch):
            p = max(mine, key=lambda p: (when(p), int(re.search(r'\d+$', p['number'])[0])))
            free = after(p['number'])
            busy = free in taken
            while free in taken:
                free = after(free)
            put(found, 'number', free, f'следующий после последнего этому экспедитору, {title(p)}' + (', и после номеров этой пачки' if busy else ''), PAST)
    if not value('date'):
        put(found, 'date', f'{today or date.today():%d.%m.%Y}', 'сегодняшняя дата', THOUGHT)
