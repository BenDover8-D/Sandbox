"""Замечания сотрудника к готовому поручению обычными словами: «вес брутто неверный, должно быть 43 500». ИИ только понимает, о каком поле речь и что там должно стоять,
а программа ставит это, если новое значение действительно есть в сообщении или в документах. Здесь же память о выданных поручениях, чтобы замечание можно было написать и позже."""
import json
import os
import re
import threading
import time

import check
import llm
import uchyoba
from check import squash, to_number
from fields import DATES, DIGITS, NAMES, NUMBERS
from pamyat import GROUPS, PAST, core
from strany import low

DAYS, MOST = 30, 300  # столько хранятся выданные поручения
WRONG, RIGHT, OTHER = 'ошибка', 'верно', 'другое'
SOUNDS = re.compile(r'(?i)\b(?:ошиб|неверн|не верн|неправ|не прав|не\s?та[мк]?\b|не то\b|не тот|не те\b|не так|должн?[оаы]?\b|должен|исправ|поправ|перепут|замен|вместо|а не\b|лишн|забыл|не хватает|пропустил|убери|измени|поменяй)')
SWAPPED = re.compile(r'(?i)(клиент|заказчик)\w*.{1,40}экспедитор\w*.{0,60}(мест|перепут|наоборот)|(мест|перепут)\w*.{0,40}(клиент|заказчик)\w*.{1,40}экспедитор|экспедитор\w*.{1,40}(клиент|заказчик)\w*.{0,60}(мест|перепут|наоборот)')
LEAD = re.compile(r'(?i)^\W*(?:(?:там|тут|здесь|это|оно)\s+)?(?:долж(?:ен|н\w*)\s+(?:быть|стоять)|надо|нужно|правильно|верно|будет)\b[\s:,—–-]*')
EMPTY = ('пусто', 'ничего', 'пустое', 'оставьпустым', 'убрать', 'убери')

PROMPT = '''Ты помощник отдела перевозок. Программа заполнила поручение экспедитору, сотрудник его посмотрел и написал сообщение. Определи, что он сообщил.
vid:
- «ошибка»: сотрудник говорит, что в поручении что-то неверно, пропущено или должно быть другим, либо просто называет, каким должно быть поле или какая на самом деле эта перевозка.
- «верно»: сотрудник говорит, что всё правильно, или просто благодарит.
- «другое»: сообщение не об этом поручении, например просьба о новой перевозке или вопрос.
pravki: только при «ошибка», по одной записи на каждое неверное поле.
- pole: код поля из списка ниже. Бери только те поля, о которых сотрудник сказал.
- znachenie: каким поле должно быть, целиком. Бери его из сообщения. Если сотрудник назвал не число, а строку документа, возьми число из этой строки. Если правильное значение нигде не названо, оставь пустым и ничего не придумывай.
Вес пиши в килограммах, даты ДД.ММ.ГГГГ, страны по-русски. Если отправитель и получатель перепутаны, запиши оба поля.

Поля поручения и что в них сейчас:
{fields}'''


def _named(key, spots, text):
    """Числа документов, строку которых сотрудник назвал: «брутто берите с поддонами». Одного названия поля мало: «вес неверный» не говорит, какой верный."""
    own = {w[:5] for w in re.findall('[а-яa-z]{4,}', low(NAMES[key]))}
    return [x for x in spots if any(w[:5] in low(text) for w in re.findall('[а-яa-z]{4,}', low(f'{x[1]} {x[2]}')) if w[:5] not in own)]


def _said(key, value, text, o, spots):
    """Есть ли новое значение в сообщении, в документах или в другом поле этого поручения. Иначе ИИ его придумал."""
    if key in NUMBERS:
        n = float(to_number(value))
        told = check.numbers_in(text)
        told |= {round(x * 1000, 3) for x in told if key in uchyoba.WEIGHTS}  # «60,4 т»
        return n in told or any(x[0] == n for x in _named(key, spots, text))
    if key in DATES:
        day = uchyoba._value(key, value)
        return any(x[0] == day for x in uchyoba.spots(key, [('', text)]) + _named(key, spots, text)) or value in text
    if key in DIGITS:
        return value in re.sub(r'\D', '', text) or any(value in re.sub(r'\D', '', v or '') for k, v in o['values'].items() if k != key)
    if key == 'empty':
        return bool(re.search('порожн|пуст|груж', low(text)))
    whole = low(text)
    if key in check.COUNTRY:
        return low(value)[:4] in whole or any(low(value)[:5] in low(v or '') for k, v in o['values'].items() if k != key) or check.normal(key, text) == value
    words = [w for w in re.findall(r'[а-яa-z]{4,}|\d{2,}', low(value))]
    have = whole + ' ' + low(' '.join(v or '' for v in o['values'].values()))  # «станция Алтынколь, не Достык»: остальное в маршруте прежнее
    return squash(value) in squash(text) or bool(words) and any(w[:5] in whole or squash(value) in squash(v or '') for w in words for v in o['values'].values()) and sum(w[:5] in have for w in words) >= .7 * len(words)


def _kilos(tons):
    return str(to_number(f'{float(tons.replace(",", ".")) * 1000:.3f}'))


def value(key, raw):
    """Ответ на вопрос «каким должно быть это поле»: значение, '' если поле нужно очистить, None если так записать нельзя."""
    raw = LEAD.sub('', raw).strip(' .\n')
    if squash(raw) in EMPTY:
        return ''
    if key in uchyoba.WEIGHTS and (m := re.fullmatch(r'(\d+(?:[.,]\d+)?)\s*т(?:н|онн\w*)?', low(raw))):
        return check.normal(key, _kilos(m[1]))
    out = check.normal(key, raw) if raw else None
    if out is None and key in NUMBERS:  # «должно быть примерно так: 43 500 кг»
        found = {to_number(m[1]) for m in uchyoba.NUMBER.finditer(raw)}
        return str(found.pop()) if len(found) == 1 else None
    return out


def read(engine, model, text, o, cancelled=lambda: False):
    """Что сотрудник написал о поручении: (вид, {поле: новое значение}, {поле, для которого верное значение не названо: (что похожее есть в документах, в какой строке) или None})."""
    now = o['values']
    listed = '\n'.join(f'- {k}: {NAMES[k]}. Сейчас: {" ".join(str(now.get(k) or "пусто").split())[:160]}' for k in NAMES)
    seen = dict.fromkeys(f'{" / ".join(filter(None, x[2:4]))}: {x[0]:.12g}{" т" if x[1] else ""}' for x in (o['places'] or {}).get('числа', []) if any(x[2:4]) and not x[8])
    seen = list(seen) if len(seen) < 80 else [x for x in seen if any(w[:5] in x for w in re.findall('[а-я]{4,}', low(text)))][:80]
    fields = {'vid': {'type': 'string', 'enum': [WRONG, RIGHT, OTHER]},
              'pravki': {'type': 'array', 'maxItems': 10, 'items': {'type': 'object', 'additionalProperties': False, 'required': ['pole', 'znachenie'],
                                                                    'properties': {'pole': {'type': 'string', 'enum': list(NAMES)}, 'znachenie': {'type': 'string'}}}}}
    user = ('Числа в документах, по которым составлено поручение:\n' + '\n'.join(seen) + '\n\n' if seen else '') + f'Сообщение сотрудника:\n{text}'
    a = engine.ask(model, PROMPT.format(fields=listed), user, fields, lambda *x: None, cancelled)
    if a.get('vid') != WRONG:
        return (a.get('vid') if a.get('vid') == RIGHT else OTHER), {}, {}
    change, ask = {}, {}
    for x in a.get('pravki') or []:
        key, raw = (str(x.get(k) or '').strip() for k in ('pole', 'znachenie')) if isinstance(x, dict) else ('', '')
        if key not in NAMES or key in change or key in ask:
            continue
        new = value(key, raw) if raw else None
        if new and key in uchyoba.WEIGHTS and re.search(rf'(?<![\d.,]){re.escape(new)}(?![\d.])', low(text).replace(',', '.')) and .5 < 1000 * to_number(new) / (to_number(str(now.get(key) or '')) or 1e9) < 2:  # «нетто 60,4»: это тонны
            new = _kilos(new)
        if new and squash(new) == squash(str(now.get(key) or '')):  # ИИ назвал поле, но оставил прежнее значение
            new = None
        spots = uchyoba.spots(key, o['places']) if o['places'] and key in uchyoba.COUNTS + DATES else []
        if new and _said(key, new, text, o, spots):
            change[key] = new
        else:
            there = next((x for x in spots if new and x[0] == uchyoba._value(key, new)), None)
            ask[key] = [new, ' / '.join(filter(None, there[1:3]))] if there else None
    return WRONG, change, ask


def stale(change, values):
    """Исправили название компании, а её ИНН, адрес и страна остались от прежней."""
    out = []
    for main in ('sender_name', 'receiver_name', 'forwarder_name'):
        if main in change and core(change[main]) != core(values.get(main, '')):
            out += [k for k in GROUPS[main] if k not in change and values.get(k) and k != 'destination']
    return out


class Issued:
    """Поручения, которые бот выдал: только поля, без документов. По ним через час без замечаний поручение записывается как выполненное, а замечание можно написать и на другой день."""
    KEYS = ('id', 'title', 'values', 'containers', 'signer', 'asked', 'messages', 'other', 'at', 'state')

    def __init__(self):
        self.path, self.lock = os.path.join(llm.data_dir(), 'vydano.json'), threading.Lock()
        try:
            with open(self.path, encoding='utf-8') as f:
                self.items = {x['id']: x for x in json.load(f)}
        except (OSError, ValueError, KeyError, TypeError):
            self.items = {}

    def _save(self):
        part = self.path + '.part'
        with open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w', encoding='utf-8') as f:
            json.dump(list(self.items.values()), f, ensure_ascii=False)
        os.replace(part, self.path)

    def keep(self, chat, orders):
        """Запоминает, что изменилось. Поручения из готового XML сюда не попадают: их заполнял не ИИ."""
        with self.lock:
            changed = False
            for o in orders:
                if o.get('xml') or not o['messages']:
                    continue
                now = json.loads(json.dumps({**{k: o[k] for k in self.KEYS}, 'chat': chat, 'answered': sorted(o['answered']), 'partner': o['result']['partner'],
                                             'found': {k: {**{x: f[x] for x in ('value', 'status', 'note', 'fix', 'hint') if x in f}, 'file': '', 'line': ''} for k, f in o['found'].items()}}))
                if self.items.get(o['id']) != now:
                    self.items[o['id']], changed = now, True
            old = time.time() - DAYS * 86400
            if changed:
                self.items = {k: x for k, x in list(self.items.items())[-MOST:] if x['at'] > old}
                self._save()

    def of(self, chat):
        with self.lock:
            return [x for x in self.items.values() if x['chat'] == chat]

    def order(self, x):
        """То же поручение снова в работе. Документов уже нет, поэтому откуда взято число, не узнать."""
        x = json.loads(json.dumps(x))
        return {**{k: x[k] for k in self.KEYS}, 'found': x['found'], 'places': None, 'deal': [], 'answered': set(x['answered']), 'result': {'partner': x['partner'], 'fields': x['found']}}

    def due(self, before):
        with self.lock:
            return [x for x in self.items.values() if x['state'] == 'wait' and x['at'] < before]

    def close(self, id):
        with self.lock:
            if id in self.items:
                self.items[id]['state'] = 'quiet'
                self._save()

    def join(self, items):
        """Выданные на прежнем компьютере: бот тот же, поэтому на его старые сообщения можно ответить замечанием и после переноса."""
        with self.lock:
            self.items = {**{x['id']: x for x in items if isinstance(x, dict) and {*self.KEYS, 'chat', 'found', 'answered', 'partner'} <= x.keys()}, **self.items}
            self._save()

    def clear(self):
        with self.lock:
            self.items = {}
            self._save()
