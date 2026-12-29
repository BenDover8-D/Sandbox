"""Telegram-бот: сотрудники присылают документы в чат, а читает их ИИ этой же программы на этом компьютере.
Отвечает только людям из списка. Присланное держит в памяти и забывает после ответа; договоры сохраняются вместе со строкой списка."""
import collections
import contextlib
import ctypes
import html
import http.client
import hashlib
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid

import certifi

import check
import dogovor
import kontur
import llm
import output
import pachka
import partner
import perenos
import poisk
import popravki
import reader
import shapka
import spisok
import uchyoba
import voprosy
import zamechaniya
import zhurnal
from check import squash
from fields import NAMES, OPTIONAL
from stroki import Rows, SHEET

API = os.environ.get('TELEGRAM_API', 'https://api.telegram.org')
MAX_FILE, MAX_DOCS = 20 * 1024 * 1024, 100  # больше 20 МБ Telegram ботам не отдаёт
FORGET_SECONDS = 60 * 60
SILENCE = 60 * 60  # столько ждём замечаний к выданному поручению, потом оно записывается как выполненное
WAIT = 15  # через сколько секунд после последнего изменения сказать человеку о новых функциях
PAUSES = (2, 5, 10, 20, 30, *[60] * 20)  # пропала связь с Telegram: через сколько секунд пробовать снова, всего около двадцати минут
FILL, PARTNER, LIST, GET, RESET = 'Заполнить поручение', 'Сделать XML для партнёра', 'Добавить в список договоров', 'Получить список договоров', 'Начать заново'
FIND, MORE, STAFF = 'Найти документ', 'Показать ещё', 'Сотрудники'
KEYS = {'resize_keyboard': True, 'is_persistent': True}
WHAT = {'order': 'Поручения и XML для Контура', 'find': 'Поиск документов', 'list': 'Пополнять список договоров', 'get': 'Получать список договоров'}
ROLES = {  # вид сотрудника и что ему включено сразу; админ может включить или выключить любую функцию отдельному человеку
    'clerk': ('Делопроизводитель', {'list', 'get'}), 'manager': ('Менеджер контейнеров', {'order'}), 'accountant': ('Бухгалтер', {'order', 'find'}), 'lawyer': ('Юрист', {'find'}), 'admin': ('Админ', set(WHAT))}
OLD = {'work': 'manager', 'find': 'lawyer', 'all': 'accountant'}  # доступ до появления ролей: поручения, только поиск, поручения и поиск
FINDS = ('Напишите, какой документ нужен, обычными словами: вид документа, компания, номер, сумма или период. Например: «акт от Дельта Трейд за октябрь», «последний счёт на 184 500», «все акты сверки за 3 квартал».\n\n'
         'Я ищу по содержанию, название файла знать не нужно. Подходящий документ пришлю сюда.')
HELLO = (f'Пришлите документы: PDF, Word, Excel, письмо из почты, скан, фото или архив ZIP с ними. Потом нажмите кнопку внизу.\n\n«{FILL}»: по заявке, договору и выгрузке из 1С '
         f'пришлю поручение экспедитору в Excel, а потом сделаю из него черновик для Контура. Документы на несколько перевозок можно прислать сразу, я разложу их сам.\n\n«{PARTNER}»: то же, но заказчик партнёр, а экспедитор мы. Можно прислать готовое поручение в XML и договор, я поменяю стороны.')
LISTS = {'list': f'«{LIST}»: прочитаю договор и лист согласования из 1С и предложу строку. Ошибку в списке напишите словами, например «убери 15 строку», или пришлите исправленный файл списка, я поставлю его вместо текущего.', 'get': f'«{GET}»: пришлю текущий файл.'}
CLOSED = {'list': 'Пополнять список договоров вам не разрешено. Это включает админ.', 'get': 'Получать список договоров вам не разрешено. Это включает админ.',
          'order': 'Поручения вам не включены. Их включает админ.', 'find': 'Поиск документов вам не включён. Его включает админ.', 'staff': 'Сотрудниками управляет только админ.'}
MEMORY = ('Документы читает ИИ внутри компании. После ответа я их забываю, в этом чате всё остаётся. Поля поручений программа помнит, чтобы заполнять похожие перевозки и исправлять ошибки. '
          'Нашли в поручении ошибку? Ответьте на него и напишите своими словами, что не так: я исправлю и запомню. Если за час замечаний нет, записываю поручение как выполненное.')
# как сотрудник может назвать поле поручения: так же, как в Excel, можно без «кг» и «руб.»
FIELD = {squash(x): k for k, name in NAMES.items() for x in (name, name.split(',')[0])} | {'подписывает': 'signer', 'ктоподписывает': 'signer', 'заказчик': 'client'}
DRAFT, XML, EXCEL, RIGHT = 'Черновик в Контуре', 'XML для Контура', 'Excel с исправлениями', 'Всё верно, запомнить'
CODE = {DRAFT: 'k', XML: 'x', EXCEL: 'e', RIGHT: 'm'}
EDIT = 'Напишите, например: «убери 15 строку», «в 14 строке дата 12.10.2026», «заполни 14», или пришлите сюда исправленный файл списка.'
UNDO, ANEW = 'Вернуть как было', 'Это новая перевозка'
FOR, SWAP = 'XML для партнёра', 'Поменять местами клиента и экспедитора'
SKIP, ENOUGH = 'Пропустить', 'Остальное не спрашивать'
NOTHING = 'Ничего похожего не нашлось. Попробуйте назвать компанию, номер, сумму или месяц.'
NOTE = 'Уточнение сотрудника'
BUYER = re.compile(r'(?im)^\s*(?:заказчик|клиент)\s*:\s*(.{3,200})')
SIGNER = {'id': 'подписывает', 'text': 'Кто подписывает поручение?', 'options': [], 'hint': 'Например: Иванов Иван Иванович'}
ONE, AGAIN = 'Это одна перевозка', 'Попробовать ещё раз'
UNKNOWN = 'Не знаю, оставь пустым'
CHOICE = {'Отдельное поручение': pachka.NEW, 'Ко всем': pachka.ALL, 'Не нужен': pachka.NOBODY}  # куда ещё можно отнести документ, кроме перевозки по номеру
FIX = 'Нашли ошибку? Ответьте на это сообщение своими словами, например: «вес нетто должен быть 78 000 кг». Я исправлю и запомню. Можно и коротко, каждое поле с новой строки: «Вес нетто, кг: 78000».'
HOW = 'Напишите, какое поле неверно и что там должно быть, например: «вес нетто должен быть 78 000 кг».'


TAKEN = 'Сообщения этого бота забирает другой сервер: у него включён Serverless или webhook. Заведите в @BotFather нового бота и вставьте его токен.'


class BotError(Exception):
    """Текст ошибки показывается на странице программы."""


class TelegramError(Exception):
    """code 0: нет связи"""
    def __init__(self, code, text):
        super().__init__(f'{code} {text}')
        self.code, self.text = code, text


class Telegram:
    """Запросы к Telegram. Адрес запроса содержит токен, поэтому он не попадает ни в ошибки, ни в журналы."""

    def __init__(self, token):
        self.token, trust = token, ssl.create_default_context()
        trust.load_verify_locations(certifi.where())
        self.open = urllib.request.build_opener(urllib.request.HTTPSHandler(context=trust)).open

    def call(self, method, files=(), wait=60, **params):
        params = {k: v for k, v in params.items() if v is not None}
        if files:
            mark, body = uuid.uuid4().hex, b''
            for k, v in params.items():
                body += f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v if isinstance(v, str) else json.dumps(v)}\r\n'.encode()
            for k, (name, data) in files.items():
                body += f'--{mark}\r\nContent-Disposition: form-data; name="{k}"; filename="{reader.file_name(name)}"\r\n'.encode()
                body += b'Content-Type: application/octet-stream\r\n\r\n' + data + b'\r\n'
            body, kind = body + f'--{mark}--\r\n'.encode(), f'multipart/form-data; boundary={mark}'
        else:
            body, kind = json.dumps(params).encode(), 'application/json'
        for attempt in range(3):
            try:
                return json.loads(self._get(urllib.request.Request(f'{API}/bot{self.token}/{method}', body, {'Content-Type': kind}), wait))['result']
            except TelegramError as e:
                if e.code != 429 or attempt == 2:
                    raise
                time.sleep(3 * (attempt + 1))
            except (ValueError, KeyError):
                raise TelegramError(0, 'вместо Telegram отвечает другой сайт') from None

    def _get(self, request, wait):
        try:
            with self.open(request, timeout=wait) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            try:
                text = json.loads(e.read()).get('description', '')
            except (ValueError, OSError, AttributeError):
                text = ''
            raise TelegramError(e.code, text) from None
        except (OSError, http.client.HTTPException) as e:
            raise TelegramError(0, type(e).__name__) from None

    def download(self, file_id):
        return self._get(f'{API}/file/bot{self.token}/{self.call("getFile", file_id=file_id)["file_path"]}', 180)


class Line:
    """Очередь к ИИ: кто раньше нажал кнопку, тот раньше и получит ответ."""

    def __init__(self):
        self.turn, self.waiting = threading.Condition(), []

    @contextlib.contextmanager
    def place(self, tell):
        me = object()
        with self.turn:
            self.waiting.append(me)
            ahead = len(self.waiting) - 1
        try:
            tell(ahead)
            with self.turn:
                self.turn.wait_for(lambda: self.waiting[0] is me)
            yield
        finally:
            with self.turn:
                self.waiting.remove(me)
                self.turn.notify_all()


def keys(may):
    """Кнопки внизу чата: только те, что человеку включены."""
    names = [*([FIND] if 'find' in may else []), *([FILL, PARTNER] if 'order' in may else []), *([LIST] if 'list' in may else []), *([GET] if 'get' in may else []),
             *([RESET] if may & {'order', 'list'} else []), *([STAFF] if 'staff' in may else [])]
    return {**KEYS, 'keyboard': [[{'text': x}] for x in names]} if names else {'remove_keyboard': True}


def hello(may):
    if not may:
        return 'Сейчас вам ничего не включено. Функции включает админ.'
    if may == {'find'}:
        return FINDS
    reads = may & {'order', 'list'}
    return '\n\n'.join([*([HELLO] if 'order' in may else ['Пришлите договор или лист согласования из 1С: PDF, Word, скан, фото или архив ZIP. Потом нажмите кнопку внизу.'] if 'list' in may else []),
                        *(LISTS[x] for x in ('list', 'get') if x in may), *([f'«{FIND}»: найду документ в папках компании.'] if 'find' in may else []),
                        *([f'«{STAFF}»: кому и что включено.'] if 'staff' in may else []), *([MEMORY if 'order' in may else 'Документы читает ИИ внутри компании. После ответа я их забываю, в этом чате всё остаётся.'] if reads else [])])


def mark(path):
    return hashlib.sha256(path.encode()).hexdigest()[:10]


class Chat:
    """Переписка с одним сотрудником. Его документы другим не видны."""

    def __init__(self, bot, tg, id):
        self.bot, self.app, self.tg, self.id = bot, bot.app, tg, id
        self.guard, self.todo, self.busy, self.used = threading.Lock(), collections.deque(), False, time.time()
        self.clear()

    def clear(self):
        self.docs, self.rows, self.shown = [], Rows(self.app, self.app.contracts), {}  # shown: {номер строки: что показано в чате}
        self.group, self.note = None, None
        self.finding, self.seen = False, None  # finding: человек ищет документ, seen: что нашлось и сколько показано
        self.topic, self.batch, self.listed, self.last = '', [], {}, ''  # topic: 'list', пока говорим о списке договоров, batch: документы последнего пополнения и строки из них, listed: {сообщение: № строки}, last: № последней строки
        self.target, self.unsaid, self.incoming, self.undone, self.count = None, None, None, None, 0  # target: № строки, которую ждём дополнить, unsaid: о чём спросили, incoming: присланный список, undone: как вернуть прежний
        self.wrong = None  # замечание, в котором не названо верное значение: ждёт его
        self.queue, self.ask = [], None  # queue: поручения, о которых ещё есть вопросы, ask: вопрос, который ждёт ответа
        self.orders, self.alone, self.pack = {}, None, None  # orders: готовые поручения, alone: последнее, если оно было одно, pack: документы сразу на несколько перевозок

    @property
    def may(self):
        return self.bot.may(self.id)

    def can(self, what):
        return what in self.may

    def need(self, what):
        if not self.can(what):
            raise BotError(CLOSED[what])

    @property
    def working(self):
        return self.busy or bool(self.pack and self.pack['run'])

    def put(self, update):
        """Сообщения одного человека обрабатываются по порядку, разных людей одновременно."""
        with self.guard:
            self.used = time.time()
            self.todo.append(update)
            if self.busy:
                return
            self.busy = True
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self):
        while True:
            with self.guard:
                if not self.todo:
                    self.busy = False
                    return
                update = self.todo.popleft()
            try:
                if 'callback_query' in update:
                    self.press(update['callback_query'])
                else:
                    self.message(update['message'])
            except (reader.ReadError, spisok.ListError, llm.AIError, kontur.KonturError, BotError) as e:
                self.sorry(str(e)[:1].upper() + str(e)[1:])
            except TelegramError as e:
                self.sorry(f'Telegram не дал мне это сделать, ошибка {e.code}. Попробуйте ещё раз.')
            except Exception as e:  # один плохой файл не должен останавливать бота
                zhurnal.fault('бот, сообщение')
                self.sorry(f'Не получилось, внутренняя ошибка {type(e).__name__}. Попробуйте ещё раз.')
            self.record()
            self.used = time.time()

    def record(self):
        """Выданные поручения переживают и час молчания, и перезапуск программы."""
        try:
            self.bot.issued.keep(self.id, list(self.orders.values()))
        except Exception:
            zhurnal.fault('бот, запись поручений')

    def known(self, id='', reply=None):
        """Поручение по номеру или по сообщению, на которое ответили. Выданные раньше поднимаются из записей."""
        mine = lambda o: o['id'] == id or reply and reply in o['messages']
        if o := next((o for o in list(self.orders.values()) if mine(o)), None):
            return o
        if x := next((x for x in self.bot.issued.of(self.id) if mine(x)), None):
            o = self.orders[x['id']] = self.bot.issued.order(x)
            return o
        return None

    def sorry(self, text):
        with contextlib.suppress(TelegramError):  # нет связи или человек остановил бота
            self.say(text)

    def call(self, method, **params):
        if self.id not in self.bot.people:  # доступ закрыли, пока готовился ответ
            raise TelegramError(403, 'нет доступа')
        return self.patient(lambda: self.tg.call(method, chat_id=self.id, **params))

    def patient(self, ask):
        """Связь с Telegram бывает прерывается на несколько минут: готовое поручение из-за этого не должно пропасть."""
        for pause in (*PAUSES, None):
            try:
                return ask()
            except TelegramError as e:
                if e.code or not pause or self.bot.chats.get(self.id) is not self:  # Telegram ответил отказом или бота выключили
                    raise
                time.sleep(pause)

    def say(self, text, **more):
        while len(text) > 4000:  # длиннее Telegram не принимает
            cut = text.rfind('\n', 2000, 4000) + 1 or 4000
            self.call('sendMessage', text=text[:cut], reply_markup=keys(self.may))
            text = text[cut:]
        return self.call('sendMessage', text=text, **{'reply_markup': keys(self.may), **more})['message_id']

    def send(self, name, data, caption, **more):
        m = self.call('sendDocument', files={'document': (name, data)}, wait=180, caption=caption[:1000], **{'reply_markup': keys(self.may), **more})
        if name.endswith('.xml') and m.get('document', {}).get('file_name', name) != name:
            self.say(f'Telegram сократил имя файла. Если Контур его не примет, переименуйте файл так:\n\n{name}')
        return m['message_id']

    def message(self, m):
        text = (m.get('text') or '').strip()
        if text in ('/start', '/help'):
            self.finding = False
            return self.say(hello(self.may))
        if text == STAFF:
            self.need('staff')
            return self.staff('0')
        if text == FIND:
            self.need('find')
            self.finding = True
            return self.say(FINDS)
        if len(text) < 80 and re.search(r'(?i)спис\w*\s+договор|^(?:список|получить список)$', text):  # старая кнопка или то же словами
            self.need('list' if re.match('(?i)(?:добав|попол)', text) else 'get')
        if text in (FILL, PARTNER):
            self.need('order')
        if text == GET:
            self.finding = False
            return self.send_list()
        if not self.can('order') and not self.can('list'):
            if not self.can('find'):
                raise BotError(hello(self.may) if not self.may else f'Вам включено только одно: «{GET}».')
            if not text:
                raise BotError('Файлы вы присылать не можете, вам включён поиск документов. Напишите словами, что найти.')
            return self.search(text)
        if self.can('find') and self.finding and text and text not in (FILL, PARTNER, LIST, GET, RESET) and not m.get('reply_to_message'):
            return self.search(text)
        self.finding = False
        if text == RESET:
            self.record()
            self.clear()
            self.say('Забыл всё, что вы присылали, в чате это остаётся. Можно присылать новые документы. Замечание к готовому поручению по-прежнему можно написать: ответьте на его файл.')
        elif text == FILL:
            self.topic = ''
            self.fill()
        elif text == PARTNER:
            self.topic = ''
            self.fill('')
        elif text == LIST:
            self.to_list()
        elif text and not self.can('order'):  # делопроизводитель: словами можно только исправить список
            reply, self.topic = m.get('reply_to_message', {}).get('message_id'), 'list'
            if not self.correct(text, reply) and not self.list_talk(text, None if self.docs else reply):
                raise BotError(f'Не понял. Пришлите договор или лист согласования и нажмите «{LIST}». ' + EDIT)
        elif text:
            reply = m.get('reply_to_message', {}).get('message_id')
            about = self.known(reply=reply) if reply else None  # ответили на это поручение
            if self.wrong and reply in (None, self.wrong['message']) and not re.match(r'[^:\n«»"]{1,40}:', text) and not self.docs:
                return self.righted(text)
            if (p := self.waits()) and re.fullmatch(r'\d{1,3}', text, re.A) and 0 < int(text) <= p['options']:  # номер написали, а не нажали
                return self.choose(p, text, len(p['where']) + len(p['deals']))
            if self.told(text, reply):
                return
            if not about and (self.topic == 'list' and self.shown and self.correct(text, reply) or self.list_talk(text, reply)):
                return
            if reply and not about and m['reply_to_message'].get('from', {}).get('is_bot') and all(FIELD.get(squash(x.partition(':')[0])) for x in text.split('\n') if x.strip()) and not self.shown:
                raise BotError(f'Это поручение я уже забыл, помню их {zamechaniya.DAYS} дней. Исправьте поля прямо в файле или пришлите документы ещё раз.')
            if (self.docs and not about or not self.fix(text, about)) and not self.correct(text, reply) and not self.complaint(text, about):
                if self.orders and not self.docs and re.fullmatch(r'[^:\n]{1,60}:[^\n]*', text):
                    raise BotError('Не понял, что исправить. ' + FIX)
                if self.shown and not self.docs:
                    raise BotError('Не понял. Строка выше ждёт ответа: нажмите кнопку под ней или напишите, что в ней исправить, например «дата договора 12.10.2026».')
                self.remark(text)
                self.say(f'Записал как уточнение к поручению. Когда всё пришлёте, нажмите «{FILL}».')
        else:
            if m.get('caption') and self.can('order'):
                self.remark(m['caption'])
            self.wrong = None
            self.take(m)

    # ---------- поиск документов

    def search(self, text):
        find, model = self.app.search, self.app.engine.model()
        if not (roots := self.bot.folders(self.id)) or not find.index:
            raise BotError('Папки, в которых вам можно искать, ещё не отмечены в программе на компьютере компании.')
        found, total = find.look(text, roots=roots)
        if not self.can('get'):
            found = [x for x in found if not self.secret(x['path'])]
            total = min(total, len(found))
        self.seen = {'query': text, 'found': found, 'shown': 0, 'total': total}
        if found:
            self.more()
        if total or found and found[0]['full']:  # всё из просьбы нашлось, ИИ не нужен
            return
        if not model:
            return found or self.say(NOTHING)
        if not found:
            self.say('По этим словам не нашёл. ИИ подбирает другие названия, это несколько секунд.')
        try:
            with self.bot.line.place(lambda ahead: None):
                new, name = find.other(model, text, found, lambda *a: None, lambda: self.bot.chats.get(self.id) is not self, roots)
        except llm.AIError as e:
            return found or self.say(f'ИИ не ответил. {e}')
        if not self.can('find'):  # пока ИИ думал, поиск выключили
            return
        new = [x for x in new if self.can('get') or not self.secret(x['path'])]
        if new:
            self.seen = {'query': text, 'found': new, 'shown': 0, 'total': 0}
            self.more(f'В документах эта компания может называться «{name}». Нашёл под таким названием:')
        elif not found:
            self.say(NOTHING)

    def secret(self, path):
        """Сам файл «Список договоров»: он мог лежать в папке, где идёт поиск."""
        book = self.app.contracts.path
        return bool(book and path) and os.path.normcase(os.path.realpath(path)) == os.path.normcase(os.path.realpath(book))

    def about(self, x):
        head = ' от '.join(t for t in ((x['kind'] or 'документ').capitalize() if x['kind'] != 'УПД' else 'УПД', '.'.join(reversed(x['date'].split('-')))) if t)
        return '\n'.join(t for t in (head, x['line'] or ('' if x['read'] else 'Файл ещё не прочитан, нашёлся по названию.'), f'{x["name"]}, папка {x["short"]}') if t)

    def more(self, head='Вот что нашлось:'):
        """Следующие документы из найденного, у каждого своя кнопка с номером."""
        s, roots = self.seen, tuple(os.path.join(x, '') for x in self.bot.folders(self.id))
        s['found'] = [x for i, x in enumerate(s['found']) if i < s['shown'] or x['path'].startswith(roots)]  # папку могли закрыть, пока человек листал
        a, part = s['shown'], s['found'][s['shown']:s['shown'] + 8]
        s['shown'] += len(part)
        text = [f'{i}. {self.about(self.app.search.show(x, s["query"]))}' for i, x in enumerate(part, a + 1)]
        row = [{'text': str(i), 'callback_data': f'f:{x["id"]}'} for i, x in enumerate(part, a + 1)]
        left = len(s['found']) - s['shown']
        self.say('\n\n'.join([f'Подходящих документов: {s["total"] if s["total"] < poisk.MOST else "больше " + str(poisk.MOST)}, новые сверху.' if s['total'] and not a else head if not a else 'Дальше по списку:', *text,
                              'Нажмите номер, и я пришлю документ.']),
                 reply_markup={'inline_keyboard': [row, *([[{'text': f'{MORE}, осталось {left}', 'callback_data': 'f:0:more'}]] if left else [])]})

    def waits(self):
        """Документы, о которых бот спросил, к какой они перевозке, и ещё не получил ответа."""
        return self.pack if self.pack and self.pack['docs'] and not self.pack['run'] and not self.pack['done'] and not self.pack['left'] else None

    def back(self):
        """Вместо ответа прислали ещё документы: всё вместе раскладывается заново. То же с поручениями пачки, которые не получились."""
        if p := self.waits():
            self.pack, self.docs = None, p['docs'] + self.docs
        elif (p := self.pack) and p['left'] and not p['run']:
            names, p['left'] = {n for u in p['left'] for n, _ in u['docs']}, []
            self.docs, p['docs'] = [x for x in p['docs'] if x['name'] in names] + self.docs, []

    def remark(self, text):
        self.back()
        self.docs.append({'name': f'{NOTE} {len(self.docs) + 1}', 'data': None, 'text': text, 'scan': False, 'folder': '', 'past': None})

    def take(self, m):
        f = m.get('document') or (m.get('photo') or [None])[-1]
        if not f:
            raise BotError('Это я прочитать не могу. Пришлите файл, фото или текст.')
        name = reader.file_name(f.get('file_name') or f'фото {len(self.docs) + 1}.jpg')
        if f.get('file_size', 0) > MAX_FILE:
            raise BotError(f'{name}: файл больше 20 МБ, Telegram не даёт мне его скачать. '
                           + ('Разделите архив на части или' if name.lower().endswith('.zip') else 'Уменьшите его или') + ' загрузите прямо в программу на компьютере компании.')
        self.back()
        try:
            files, bad = reader.unpack(name, self.patient(lambda: self.tg.download(f['file_id'])))
        except reader.ReadError as e:
            raise BotError(f'{name}: {e}') from e
        if len(files) > 3:
            self.say(f'Открыл {"архив" if m["document"]["file_name"].lower().endswith(".zip") else "письмо"}, файлов: {len(files)}. Читаю их, сканы занимают больше времени.')
        if len(files) == 1 and self.can('list') and spisok.is_list(files[0][0], files[0][1]):  # исправленный список вместо нашего
            return self.offer_list(files[0][0], files[0][1])
        for name, data, folder in files:
            try:
                if len(self.docs) >= MAX_DOCS:
                    raise reader.ReadError(f'уже {MAX_DOCS} документов, больше не поместится.')
                with self.bot.reading:
                    doc = self.app.read(name, data)
            except reader.ReadError as e:
                if len(files) + len(bad) == 1:
                    raise BotError(f'{name}: {e}') from e
                bad.append(f'{name}: {e}')
                continue
            while any(x['name'] == name for x in self.docs):
                name = '(ещё один) ' + name
            self.docs.append({'name': name, 'data': data, 'folder': folder, **doc})
        text = '\n'.join([f'Прочитал, документов: {len(self.docs)}',
                          *(f'{i}. {x["name"]}' + (f', папка «{x["folder"]}»' if x['folder'] else '') + (' (скан, возможны ошибки чтения)' if x['scan'] else ' (прошлое поручение, возьму его за основу)' if x['past'] else '')
                            for i, x in enumerate(self.docs, 1)), *(['', 'Не прочитал:', *('• ' + x for x in bad)] if bad else []),
                          '', f'Это готовое поручение. Чтобы заказчиком стал партнёр, нажмите «{PARTNER}». Договор с ним тоже пришлите, если есть.' if self.can('order') and self.ready() else 'Прислали всё? Нажмите нужную кнопку внизу.'])
        group = m.get('media_group_id')
        if group and group == self.group:  # несколько файлов одним сообщением: один общий ответ
            try:
                return self.call('editMessageText', message_id=self.note, text=text[:4000])
            except TelegramError as e:
                if not e.code or e.code == 403:
                    raise
        self.group, self.note = group, self.say(text, **({'reply_markup': None} if group else {}))  # сообщение с кнопками внизу экрана Telegram исправить не даёт

    def wait_text(self, text):
        return lambda ahead: (ahead or text) and self.say(f'Перед вами в очереди: {ahead}. Напишу, когда будет готово.' if ahead else text)

    def fill(self, side=None):
        """side: '' если заказчик партнёр, None если это видно по документам."""
        if not self.docs and (p := self.waits()):  # кнопку нажали вместо ответа
            p['message'], p['side'] = None, side
            return self.offer(p)
        if not self.docs and (p := self.pack) and p['left'] and not p['run']:  # продолжить то, что не получилось
            return self.start(p, p['left'])
        if not self.docs and side == '' and self.alone:  # поручение уже готово, нужен только файл для партнёра
            return self.inquire(self.alone, 'x') if self.alone['result']['partner'] else self.swap(self.alone)
        if not self.docs and side == '' and self.orders:
            raise BotError(f'Поручений несколько. Нажмите «{SWAP}» под тем, которое нужно партнёру.')
        if not self.docs:
            raise BotError('Сначала пришлите заявку, договор и выгрузку из 1С. Документы старше часа я забываю.')
        if ready := self.ready():
            return self.finish(ready, side)
        if not self.app.engine.model():
            raise BotError('На компьютере компании ещё не подключён ИИ.')
        plan = self.lay(self.docs, {}, {}, side)
        if len(plan['units']) < 2:
            if plan.get('broken'):
                self.say(plan['broken'])
            return self.one(side)
        if self.pack and self.pack['run']:
            raise BotError(f'Я ещё готовлю прошлые поручения. Эти документы я сохранил, нажмите «{FILL}», когда закончу.')
        self.pack, self.docs = {'id': uuid.uuid4().hex[:8], 'docs': self.docs, 'where': {}, 'deals': {}, 'plan': plan, 'options': 0, 'message': None, 'run': False, 'left': [], 'done': [], 'made': {}, 'side': side}, []
        self.offer(self.pack)

    def ready(self):
        """Прислали готовые поручения в XML и к ним разве что договоры и «Заказчик: …»."""
        return self.app.finished([x for x in self.docs if x['data'] is not None or not BUYER.match(x['text'])])

    def customer(self, docs, side):
        """Партнёр, если заказчик он. «Заказчик: …» в уточнении сотрудника важнее того, что в документах. docs: [(имя, текст)]"""
        said = [m[1].strip() for n, t in docs if n.startswith(NOTE) and (m := BUYER.search(t))]
        if said and side is None and partner.mine(said[-1], self.app.company):
            return None
        return self.app.customer(docs, next((x for x in reversed(said) if not partner.mine(x, self.app.company)), side))

    def lay(self, docs, where, deals, side):
        """Какие документы к какой перевозке. Уточнение сотрудника, которое не подошло ни к одной, относится ко всем."""
        try:
            whose = self.customer([(x['name'], x['text']) for x in docs if not x['past']], side) or self.app.company
        except partner.Unknown:
            whose = self.app.company
        put = lambda where: pachka.lay(docs, whose, where, deals, self.app.memory.past())
        plan = put(where)
        own = {x['name']: pachka.ALL for x in docs if x['data'] is None and x['name'] in plan['loose']}
        return put({**own, **where}) if own else plan

    def offer(self, p):
        """Показывает, как документы разложились, и спрашивает о тех, для которых связи не видно, а потом о договорах. Когда вопросов нет, начинает заполнять."""
        units, loose, extra, deals = (p['plan'][k] for k in ('units', 'loose', 'extra', 'deals'))
        asks = [i for i, u in enumerate(units, 1) if u['ask']]
        short = lambda names: ', '.join(n if len(n) < 45 else n[:42] + '…' for n in names)
        key = lambda text, what: {'text': text, 'callback_data': f'b:{p["id"]}:{what}:{len(p["where"]) + len(p["deals"])}'}
        text = [f'Здесь документы на несколько перевозок, поручений будет {len(units)}:', '', *(f'{i}. {u["title"]}: {short(n for n, _ in u["docs"])}' for i, u in enumerate(units, 1))]
        if spare := [n for d in deals for n in d['docs'] if not any(n == x for u in units for x, _ in u['docs'])]:
            text += ['', f'Договоры, которые пока не отнёс ни к одной перевозке: {short(spare)}.']
        if extra:
            text += ['', f'В выгрузке из 1С есть ещё заявки {", ".join(extra)}, других документов по ним нет.']
        keys, p['options'] = [], len(units) if loose else len(deals) if asks else 0
        numbers = lambda head='', what='': [[key(f'{head}{i}', f'{what}{i}') for i in range(1, p['options'] + 1)][i:i + 8] for i in range(0, p['options'], 8)]
        if loose:
            text += ['', f'Не вижу, к какой перевозке относится «{loose[0]}». Нажмите её номер.']
            keys = numbers() + [[key(x, c)] for c, x in zip('nas', CHOICE)]
        elif asks:
            text += ['', f'По документам не видно, по какому договору пойдёт перевозка {asks[0]}. Нажмите номер договора:', *(f'{i}. {d["title"]}' for i, d in enumerate(deals, 1))]
            keys = numbers() + (numbers('Всем таким ', 'w') if len(asks) > 1 else []) + [[key(UNKNOWN, 'z')]]
        else:
            text += ['', 'Начинаю, пришлю каждое отдельно. Обычно это минута или две на поручение. Разложил неверно? Нажмите кнопку или «' + RESET + '».']
        text, more = '\n'.join(text), {'reply_markup': {'inline_keyboard': [*keys, [key(ONE, 'o')]]}}
        if len(text) > 4000:
            text = text[:2000] + '\n…\n' + text[-1900:]
        if p['message']:
            self.call('editMessageText', message_id=p['message'], text=text, **more)
        else:
            p['message'] = self.say(text, **more)
        if not p['options']:
            self.start(p, units)

    def choose(self, p, what, step):
        """Человек нажал кнопку под раскладкой."""
        if what == 'o':
            self.pack, self.docs = None, p['docs'] + self.docs
            return self.one(p['side'])
        if what == 'r':
            return p['run'] or self.start(p, p['left'])
        if p['run'] or p['done'] or int(step) != len(p['where']) + len(p['deals']):  # нажали второй раз
            return
        units, loose, asks = p['plan']['units'], p['plan']['loose'], [u['key'] for u in p['plan']['units'] if u['ask']]
        if loose:
            p['where'][loose[0]] = dict(zip('nas', CHOICE.values())).get(what) or units[int(what) - 1]['key']
        else:
            deal = pachka.NOBODY if what == 'z' else p['plan']['deals'][int(what.lstrip('w')) - 1]['id']
            p['deals'].update(dict.fromkeys(asks if what[0] == 'w' else asks[:1], deal))
        p['plan'] = self.lay(p['docs'], p['where'], p['deals'], p['side'])
        self.offer(p)

    def start(self, p, units):
        p['run'], self.alone = True, None
        threading.Thread(target=self._run, args=(p, units), daemon=True).start()

    def _run(self, p, units):
        """Заполняет поручения пачки по одному. В своём потоке, поэтому сотрудник может сразу исправлять готовые."""
        alive, start, total = lambda: self.pack is p and self.bot.chats.get(self.id) is self, time.time(), len(p['plan']['units'])
        bad, drafts, fresh, failed, busy, tell, p['left'] = [], [], [], 0, True, self.wait_text(None), list(units)

        def free():
            """Раньше последнего сообщения: в ответ на него сразу могут прислать ещё документ или нажать кнопку."""
            nonlocal busy
            if busy:
                p['run'] = busy = False
        try:
            for u in units:
                if not alive() or failed > 1:  # два раза подряд: дело не в документах
                    break
                no = next(i for i, x in enumerate(p['plan']['units'], 1) if x is u)
                try:
                    o, r = p['made'].get(u['key']) or self.make(u['docs'], p['side'], batch=[x['values'] for x in p['done']], title=u['title'], tell=tell, cancelled=lambda: not alive(), note=u['note'])
                    if not alive():  # пока ИИ дочитывал, человек начал заново
                        self.orders.pop(o['id'], None)
                        break
                    p['made'][u['key']] = o, r  # если файл не уйдёт, читать документы заново не придётся
                    o['messages'].append(self.send_excel(o, r['remarks'], self.brief(r, f'{no} из {total}. {u["title"]}'), reply_markup=self.next(o, SWAP, RIGHT)))
                    p['done'].append(o)
                    fresh.append(o)
                    p['left'].remove(u)
                    del p['made'][u['key']]
                    failed = 0
                except (llm.AIError, BotError) as e:
                    bad.append(f'{no}. {u["title"]}: {e}')
                    failed += 1
                else:
                    try:
                        if self.app.kontur.on and not o['result']['partner']:
                            self.issue(o, 'k')
                    except kontur.KonturError as e:
                        drafts.append(f'{no}. {u["title"]}: {e}')
                    self.record()
                tell, self.used = lambda ahead: None, time.time()
            if alive():
                free()
                again = {'reply_markup': {'inline_keyboard': [[{'text': AGAIN, 'callback_data': f'b:{p["id"]}:r:0'}]]}} if p['left'] else {}
                self.say('\n\n'.join(x for x in (
                    f'Готово, поручений: {len(p["done"])} из {total}, за {max(1, round((time.time() - start) / 60))} мин. Посмотрите каждое.' if p['done'] else '',
                    'Не получилось:\n' + '\n'.join(bad) if bad else '', 'Черновики в Контуре не создал:\n' + '\n'.join(drafts) if drafts else '', f'Ещё не начинал: {len(p["left"]) - len(bad)}.' if len(p['left']) > len(bad) else '', 'Нашли ошибку? Ответьте на файл нужного поручения своими словами, например: «вес нетто должен быть 78 000 кг». Я исправлю и запомню.' if p['done'] else '',
                    '' if p['left'] else 'Документы я забыл, поручения помню.') if x), **again)
                for o in fresh:  # файл для партнёра нужен сразу, поэтому о нём и вопросы
                    if o['result']['partner']:
                        self.inquire(o, 'x', first=False)
        except TelegramError as e:
            free()
            self.sorry(f'Telegram не дал мне это сделать, ошибка {e.code}. Попробуйте ещё раз.')
        except Exception as e:
            zhurnal.fault('бот, пачка')
            free()
            self.sorry(f'Не получилось, внутренняя ошибка {type(e).__name__}. Попробуйте ещё раз.')
        finally:
            free()
            self.record()
            self.used = time.time()
            if not p['left']:
                p['docs'] = []

    def make(self, docs, side, samples=(), batch=(), title='', tell=lambda ahead: None, cancelled=lambda: False, note=''):
        """Поручение по документам одной перевозки: ждёт своей очереди к ИИ и запоминает его, чтобы можно было исправить."""
        with self.bot.line.place(tell):
            if not (model := self.app.engine.model()):
                raise BotError('На компьютере компании ещё не подключён ИИ.')
            try:
                them = self.customer(docs, side)
                turn = False
            except partner.Unknown:  # заказчика в документах нет: например, заказчики мы сами, а файл нужен партнёру. Тогда стороны меняются в готовом поручении
                them, turn = None, True
            r = self.app.infer(model, docs, lambda *a: None, cancelled, samples, batch, note, them)
        o = self.order({**r, 'partner': them}, title, docs, uchyoba.places(docs))
        if turn:
            o['values'].update(self.app.swapped(o['result'], o['values'], o['other'], []))
        return o, r

    def order(self, r, title, docs, places, **more):
        """Запоминает поручение на час. От документов остаются только числа с подписями, чтобы учиться на исправлениях, срок договора и вторая сторона."""
        try:
            other = r['partner'] and r['fields']['client']['value'] or partner.who('', docs, self.app.company, self.app.contracts.saved, self.app.memory.past())
        except partner.Unknown:
            other = ''
        o = {'id': uuid.uuid4().hex[:8], 'title': title, 'values': {k: f['value'] for k, f in r['fields'].items()}, 'found': r['fields'], 'containers': r['containers'], 'signer': '', 'asked': '',
             'messages': [], 'places': places, 'result': {'partner': r['partner'], 'fields': r['fields']}, 'deal': partner.terms(docs), 'other': other, 'answered': set(), 'at': time.time(), 'state': 'wait', **more}  # asked: что из него уже просили сделать, state: wait ждёт замечаний, sure проверил человек, quiet за час никто не ответил
        self.orders[o['id']] = o
        return o

    def finish(self, ready, side):
        """Готовые поручения в XML: ИИ не нужен, меняются только стороны."""
        docs, made = [(x['name'], x['text']) for x in self.docs if not x['past']], []
        said = [m[1].strip() for x in self.docs if x['data'] is None and (m := BUYER.search(x['text']))]
        for x in ready:
            r, no = self.app.rework(x, docs, said[-1] if said else side), x['past'].get('number', '')
            o = self.order(r, f'Поручение № {no}' if no else x['name'], docs, [], xml=x['xml'], source=x['past'])
            made.append(o)
            o['messages'].append(self.say('\n\n'.join(t for t in (
                f'{o["title"]}, взял из готового файла.\n{self.sides(o)}', 'Замечания:\n' + '\n'.join('• ' + t for t in r['remarks']) if r['remarks'] else '',
                FIX + ' Файл я забыл, поля помню ещё час.') if t), reply_markup=self.next(o, SWAP)))
        self.docs, self.alone = [], made[0] if len(made) == 1 else None
        for o in made:
            if o['result']['partner']:
                self.inquire(o, 'x', first=False)

    def one(self, side=None):
        """Все документы об одной перевозке."""
        docs, start = list(self.docs), time.time()
        o, r = self.make([(x['name'], x['text']) for x in docs if not x['past']], side, [x['past'] for x in docs if x['past']], tell=self.wait_text('Заполняю поручение, обычно это минута или две.'))
        full = sum(bool(v) for v in o['values'].values())
        o['messages'].append(self.send_excel(o, r['remarks'], f'Черновик поручения. Заполнено {full} полей из {len(o["values"])} за {max(1, round((time.time() - start) / 60))} мин. ' + r['reserve']))
        self.docs, self.alone = [], o
        name = NAMES.get
        points = lambda status: '\n'.join(f'• {name(k)}: {f["value"][:150]}\n   {f["note"]}' for k, f in r['fields'].items() if f['status'] == status)
        missing = [name(k).lower() for k, f in r['fields'].items() if f['status'] == 'missing' and k not in OPTIONAL]
        past = f'Взял из прошлого раза, похожее {r["base"]}:' if r['base'] else 'Взял из прошлых поручений:'
        o['messages'].append(self.say('\n\n'.join(x for x in (
            self.sides(o), *(f'{title}\n{text}' for title, text in (('Проверьте:', points('check')), ('Додумал сам:', points('thought')), (past, points('past'))) if text),
            'Не нашёл, впишите сами: ' + ', '.join(missing) + '.' if missing else '',
            'Замечания:\n' + '\n'.join('• ' + x for x in r['remarks']) if r['remarks'] else '',
            FIX + ' Документы я забыл, поручение помню.') if x), reply_markup=self.next(o, SWAP, RIGHT)))
        if o['result']['partner']:
            self.inquire(o, 'x')
        elif self.app.kontur.on:
            self.issue(o, 'k')
        else:
            self.inquire(o)

    def sides(self, o):
        who = lambda k, *more: next((x.split(', ИНН')[0] for x in (o['values'].get(k) for k in (k, *more)) if x), 'пока не известен')
        return f'Клиент (заказчик): {who("client")}\nЭкспедитор: {who("forwarder_details", "forwarder_name")}'

    def swap(self, o):
        """Клиент и экспедитор меняются местами. Если заказчиком стал партнёр, сразу готовится файл для него."""
        o['values'].update(self.app.swapped(o['result'], o['values'], o['other'], []))
        o['answered'] -= {'поле client', 'идентификатор'}
        draft, o['asked'] = o['asked'] == 'k', ''
        o['messages'].append(self.say('\n\n'.join(x for x in (f'Поменял{", " + o["title"] if o["title"] else ""}.\n{self.sides(o)}', 'Черновик в Контуре остался с прежними сторонами, удалите его там.' if draft else '') if x),
                                      reply_markup=self.next(o, EXCEL, SWAP)))
        if o['result']['partner']:
            self.inquire(o, 'x')

    # ---------- вопросы по одному

    def questions(self, o):
        out = voprosy.ask(o, o['values'], o['deal'], self.app.memory.facts)
        sign = o['asked'] == 'x' and not o['result']['partner'] and not o['signer'] and not self.app.signer and SIGNER['id'] not in o['answered']
        return out + [SIGNER] * sign

    def inquire(self, o, what='', first=True):
        """Спрашивает о поручении то, чего нет в документах, а потом делает файл. what: что сделать, когда вопросов не останется."""
        o['asked'] = what or o['asked']
        o['go'] = bool(what)
        rest = [x for x in self.queue if x is not o]
        self.queue = [o, *rest] if first else [*rest, o]
        if first and self.ask:
            self.over('Спрошу ещё раз ниже.')
        if first or not self.ask:
            self.proceed()

    def proceed(self, told=''):
        """Следующий вопрос. По поручению, о котором всё известно, делает то, что просили."""
        self.ask = None
        while self.queue:
            o = self.queue[0]
            if asks := self.questions(o):
                q, id = asks[0], o['id']
                keys = [[{'text': x[0], 'callback_data': f'q:{id}:{i}'}] for i, x in enumerate(q['options'])]
                keys += [[{'text': SKIP, 'callback_data': f'q:{id}:s'}]] if not q['options'] else []
                keys += [[{'text': ENOUGH, 'callback_data': f'q:{id}:z'}]] if len(asks) > 1 else []
                text = '\n\n'.join(x for x in (told, (o['title'] + '. ' if o['title'] and len(self.orders) > 1 else '') + q['text'], '\n'.join(x for x in (q['hint'], 'Пришлите ответ сообщением.') if x) if q['hint'] or not q['options'] else '', f'Ещё вопросов: {len(asks) - 1}.' if len(asks) > 1 else '') if x)
                self.ask = {'order': o, 'q': q, 'text': text, 'message': self.say(text, reply_markup={'inline_keyboard': keys})}
                return
            self.queue.pop(0)
            if o.pop('go', False):
                o['talked'] = False
                self.issue(o, o['asked'])
            elif o.pop('talked', False) or told:
                o['messages'].append(self.say(f'{told} Вопросов больше нет.'.strip(), reply_markup=self.next(o, EXCEL, RIGHT)))
            told = ''

    def told(self, text, reply):
        """Ответ на вопрос, написанный сообщением. False: это не ответ."""
        a = self.ask
        if not a or reply and reply != a['message'] or not reply and (self.docs or re.match(r'[^:\n«»"]{1,40}:', text) or len(text) > 12 and (zamechaniya.SOUNDS.search(text) or a['q']['id'] == 'поле number' and len(re.findall('[а-яё]{4,}', text)) > 1)):  # «Груз: бумага» это исправление, а не ответ
            return False
        options = [i for i, x in enumerate(a['q']['options']) if squash(x[0]).startswith(squash(text)) and squash(text)]
        if a['q']['options'] and not a['q']['hint'] and len(options) != 1:
            raise BotError('Нажмите одну из кнопок под вопросом.')
        self.replied(options[0] if len(options) == 1 else text)
        return True

    def replied(self, reply):
        a, o = self.ask, self.ask['order']
        if a['q'] is SIGNER:
            o['signer'] = ' '.join(reply.split())[:200]
        else:
            try:
                change, fact = voprosy.answer(a['q'], reply, o['values'])
            except voprosy.Wrong as e:
                raise BotError(str(e)) from e
            if fact:
                self.app.memory.note(fact)
            o['values'].update(change)
            if change:
                self.keep(o)
        o['answered'].add(a['q']['id'])
        o['talked'] = True
        self.over(f'Ответ: {a["q"]["options"][reply][0] if isinstance(reply, int) else reply}')
        self.proceed()

    def over(self, text):
        """Убирает кнопки под вопросом, на который уже ответили."""
        with contextlib.suppress(TelegramError):
            self.call('editMessageText', message_id=self.ask['message'], text=f'{self.ask["text"]}\n\n{text}'[:4000])

    def brief(self, r, head):
        """Подпись под поручением из пачки: что проверить и чего нет. Откуда взято каждое поле, написано в самом файле."""
        of = lambda status: [(NAMES[k], f['value'], f['note']) for k, f in r['fields'].items() if f['status'] == status and not (status == 'missing' and k in OPTIONAL)]
        missing, check, guess = of('missing'), of('check'), len(of('thought')) + len(of('past'))
        return '\n'.join(x for x in (
            head, self.sides({'values': {k: f['value'] for k, f in r['fields'].items()}}), f'Заполнено {len(r["fields"]) - len(missing)} полей из {len(r["fields"])}' + (f', из них {guess} додумал или взял из прошлых поручений, в файле написано почему.' if guess else '.'), r['reserve'],
            'Не нашёл: ' + ', '.join(n.lower() for n, *_ in missing) + '.' if missing else '',
            'Проверьте:\n' + '\n'.join(f'• {n}: {v[:80]}' + (f' ({note[:90]})' if note else '') for n, v, note in check) if check else '',
            'Замечания:\n' + '\n'.join('• ' + x for x in r['remarks']) if r['remarks'] else '') if x)

    def next(self, o, *titles):
        """Кнопки под сообщением: что сделать с этим поручением. Первая всегда файл или черновик."""
        code = {**CODE, FOR: 'x', SWAP: 'c'}
        return {'inline_keyboard': [[{'text': t, 'callback_data': f'{code[t]}:{o["id"]}'}] for t in (FOR if o['result']['partner'] else DRAFT if self.app.kontur.on else XML, *titles)]}

    def send_excel(self, o, remarks, caption, **more):
        return self.send(output.file_name(o['values'], o['title']) + '.xlsx', output.excel(o['values'], o['containers'], remarks, o['found']), caption, **more)

    def keep(self, o):
        """Человек посмотрел поручение: нажал под ним кнопку или исправил его. Поля запоминаются для похожих перевозок."""
        self.app.memory.add(o['id'], o['values'], None if o.get('xml') else o['found'], o['places'])
        o['state'] = 'sure'

    def issue(self, o, what):
        """Черновик в Контуре или файл для него."""
        o['asked'], them = what, o['result']['partner']
        if them:
            r = self.app.partner_xml(o['values'], o['containers'], o['signer'], self.app.transport, o)
        elif what == 'x':
            r = self.app.xml(o['values'], o['containers'], o['signer'] or self.app.signer, self.app.transport, o)
        else:
            r = self.app.draft(o, o['values'], o['containers'], o['signer'] or self.app.signer, self.app.transport)
        points = lambda x: '\n'.join('• ' + y for y in x)
        example = [x for x, sign in (('Номер поручения: 35', NAMES['number']), ('Подписывает: Иванов Иван Иванович', 'Кто подписывает')) if any(y.startswith(sign) for y in r['stop'])]
        lack = r['stop'] and 'Не хватает:\n' + points(r['stop']) + '\n\n' + ('Пришлите одним сообщением, например:\n' + '\n'.join(example) if example else FIX)
        other = 'Подписывает другой человек? Пришлите «Подписывает: Фамилия Имя Отчество».'
        say, about = lambda text: o['messages'].append(self.say(text)), o['title'] and f'{o["title"]}. '  # на любое из этих сообщений можно ответить исправлением
        if what == 'x' and lack:
            say(about + lack)
        elif them:
            o['messages'].append(self.send(r['name'] + '.xml', r['xml'], f'{about}Поручение для партнёра.\n{self.sides(o)}'))
            say('Проверьте в файле:\n' + points(r['notes']) + '\n\nОтправьте файл партнёру. Он загрузит его в свой Контур, проверит все поля и подпишет.')
        elif what == 'x':
            o['messages'].append(self.send(r['name'] + '.xml', r['xml'], f'{about}Поручение для Контура, подписывает {self.app.signer}.'))
            say('Проверьте в файле:\n' + points(r['notes']) + f'\n\n{other}\n\nВ Контур.Логистике откройте «Новый документ», «Поручение экспедитору», '
                     '«За свою организацию» и нажмите «Загрузить XML». Проверьте все поля и только потом подписывайте.')
        else:
            number = o['values']['number'] and ' № ' + o['values']['number'] or o['title'] and f' ({o["title"]})'
            say('\n\n'.join(x for x in (
                f'Черновик поручения{number} в Контуре обновлён.' if r['again'] else f'Черновик поручения{number} создан в Контуре, организация {r["org"]}.',
                lack and lack + '\n\nЯ обновлю черновик. Можно дописать и прямо в Контуре.', '' if r['again'] else 'Проверьте:\n' + points(r['notes']),
                f'Проверить и подписать: {kontur.WEB}, раздел «Черновики».', '' if lack or r['again'] else other) if x))

    def fix(self, text, about=None):
        """«Вес нетто, кг: 78000» исправляет поручение: то, на которое ответили, или последнее, если оно было одно. Возвращает False, если текст не об этом."""
        found = {}
        for line in filter(str.strip, text.split('\n')):
            head, colon, value = line.partition(':')
            key, value = colon and FIELD.get(squash(head)), value.strip()
            if not key or not self.orders:
                return False
            found[key] = value if key == 'signer' or not value else check.normal(key, value)
            if found[key] is None:
                raise BotError(f'{NAMES[key]}: «{value[:80]}» не подходит, нужн{"а дата ДД.ММ.ГГГГ" if key in check.DATES else "о число"}.')
        o = about or self.alone
        if not o:
            raise BotError('Поручений несколько. Ответьте этим текстом на файл того поручения, которое нужно исправить.')
        o['signer'] = found.pop('signer', o['signer'])
        o['values'].update(found)
        self.keep(o)
        if o['asked'] == 'x':
            self.inquire(o, 'x')
        elif o['asked']:
            self.issue(o, o['asked'])
        else:
            if self.ask and self.ask['order'] is o and self.ask['q']['id'] not in [q['id'] for q in self.questions(o)]:  # поле из вопроса вписали сами
                self.over('Вписали сами.')
                return self.proceed(f'Исправил{", " + o["title"] if o["title"] else ""}.') or True
            o['messages'].append(self.say(f'Исправил{", " + o["title"] if o["title"] else ""}. ' + FIX, reply_markup=self.next(o, EXCEL, RIGHT)))
        return True

    # ---------- замечания своими словами

    def complaint(self, text, about):
        """Сотрудник написал, что в поручении не так. Возвращает False, если текст не об этом."""
        sounds, late = bool(zamechaniya.SOUNDS.search(text)), []
        if not about:
            if self.docs or len(text) > 500:  # это уточнение к новым документам или сама заявка
                return False
            if not self.orders and sounds:
                late = [self.bot.issued.order(x) for x in self.bot.issued.of(self.id)[-50:]]
            some = list(self.orders.values()) or late
            named = [o for o in some if (n := o['values'].get('number')) and re.search(rf'(?<![\w/-]){re.escape(n)}(?![\w/-])', text)]
            about = self.alone if self.alone in some and not named else named[0] if len(named) == 1 else some[0] if len(some) == 1 else None
            if not about:
                if some and sounds:
                    raise BotError('Поручений несколько. Ответьте этим текстом на файл того поручения, в котором ошибка.')
                return False
            self.orders.setdefault(about['id'], about)
            replied = False
        else:
            replied = True
        if zamechaniya.SWAPPED.search(text):
            self.say('Извините, перепутал стороны.')
            self.swap(about)
            return True
        if not (model := self.app.engine.model()):
            if replied or sounds:
                raise BotError('Не понял, что исправить, ИИ сейчас не подключён. Напишите поле и значение так: «Вес нетто, кг: 78000».')
            return False
        try:
            with self.bot.line.place(self.wait_text('Читаю замечание.' if replied or sounds else None)):
                kind, change, ask = zamechaniya.read(self.app.engine, model, text, about, lambda: self.bot.chats.get(self.id) is not self)
        except llm.AIError as e:
            if replied or sounds:
                raise BotError(f'Не смог разобрать замечание. {e} Можно написать поле и значение так: «Вес нетто, кг: 78000».') from e
            return False
        if kind == zamechaniya.RIGHT:
            self.keep(about)
            self.say('Спасибо, записал, что всё верно.')
            return True
        if not change and not ask:
            if kind == zamechaniya.OTHER and not replied:
                return False
            raise BotError('Не понял, что исправить. ' + HOW)
        self.amend(about, change, ask, text, replied)
        return True

    def amend(self, o, change, ask, text, replied=True):
        """Исправляет поручение, извиняется, сразу присылает исправленное и говорит, что запомнил."""
        about = f' в поручении № {o["values"]["number"]}' if o['values'].get('number') else f', {o["title"]}' if o['title'] else ''
        if change:
            before, was = dict(o['values']), o['state']
            stale = zamechaniya.stale(change, before)
            o['values'].update(change)
            self.keep(o)
            if not o.get('xml'):  # готовый файл заполнял не ИИ, учиться на нём нечему
                self.app.memory.tell(o['id'], list(change), text, o['values'])
            o['back'] = {'values': before, 'state': was, 'text': text}
            lessons = [x['text'] for x in self.app.memory.taught(o['id'])]
            name = lambda v: v[:120] or 'пусто'
            told = '\n\n'.join(x for x in (
                f'Извините, это моя ошибка{about}. Исправил:\n' + '\n'.join(f'• {NAMES[k]}: {name(before.get(k) or "")} → {name(v)}' for k, v in change.items()),
                'Остались прежними, проверьте их: ' + ', '.join(NAMES[k] for k in stale) + '.' if stale else '',
                'Запомнил на будущее:\n' + '\n'.join('• ' + x for x in lessons[:6]) + '\nВ похожей перевозке сначала покажу это с пометкой «сверьте».' if lessons else '') if x)
            keys = [[{'text': UNDO, 'callback_data': f'u:{o["id"]}'}], *([] if replied else [[{'text': ANEW, 'callback_data': f'n:{o["id"]}'}]])]
            o['messages'].append(self.say(told, reply_markup={'inline_keyboard': keys}))
        self.wrong = None
        if ask:
            k = next(iter(ask))
            (now, head), there = (o['values'].get(k) or '', '' if change else f'Извините за ошибку{about}. '), ask[k]
            m = self.say(f'{head}{NAMES[k]}: сейчас {f"«{now[:200]}»" if now else "пусто"}. Каким должно быть? ' + (f'В документах есть ещё {there[0]}, строка «{there[1]}». Если верно оно, ответьте «да», иначе пришлите' if there else 'Пришлите')
                         + ' верное значение. Если поле должно быть пустым, напишите «пусто».')
            o['messages'].append(m)
            self.wrong = {'order': o, 'ask': ask, 'text': text, 'message': m}
        elif o['asked'] == 'x':
            self.inquire(o, 'x')
        elif o['asked'] == 'k':
            self.issue(o, 'k')
        elif change:
            o['messages'].append(self.send_excel(o, check.remarks(o['values'], o['containers']), 'Исправленное поручение.', reply_markup=self.next(o, SWAP, RIGHT)))

    def righted(self, text):
        """Ответ на вопрос, каким должно быть поле из замечания."""
        w = self.wrong
        key, there = next(iter(w['ask'].items()))
        value = there[0] if there and re.fullmatch(r'(?i)\W*(да|верно|оно|ага|угу)\W*', text) else zamechaniya.value(key, text)
        if value is None:
            raise BotError(f'{NAMES[key]}: «{text[:80]}» не подходит, нужн{"а дата ДД.ММ.ГГГГ" if key in check.DATES else "о число"}.')
        self.amend(w['order'], {key: value}, {k: x for k, x in w['ask'].items() if k != key}, w['text'] if w['text'] == text else f'{w["text"]}. {text}')

    def restore(self, o, anew):
        """Исправление отменили: поручение и память как до него. anew: это была не ошибка, а просьба о новой перевозке."""
        back = o.pop('back')
        o['values'], o['state'], self.wrong = back['values'], back['state'], None
        self.app.memory.undo(o['id'])
        if o['state'] == 'sure':
            self.keep(o)
        else:
            o.update(state='wait', at=time.time())
        if anew:
            self.remark(back['text'])
            return self.say(f'Понял, вернул прежнее поручение как было. Ваш текст записал для нового. Когда всё пришлёте, нажмите «{FILL}».')
        o['messages'].append(self.say('Вернул как было и забыл это исправление. Прежний файл верный.', reply_markup=self.next(o, EXCEL, RIGHT)))

    def send_list(self):
        self.need('get')
        self.topic, book = 'list', self.app.contracts
        if not book.path:
            raise BotError('Файл «Список договоров» ещё не выбран в программе на компьютере компании.')
        book.reload()
        m = self.send(os.path.basename(book.path), spisok.load(book.path), (f'Договоров в списке: {len(book.table.rows)}. ' + ('Нашли ошибку? Напишите словами, что исправить, или пришлите исправленный файл.' if self.can('list') else '')).strip() if book.table else book.problem)
        self.listed[m] = self.last or ''

    def to_list(self):
        self.need('list')
        if not any(x['data'] and not x['past'] for x in self.docs):
            raise BotError('Сначала пришлите договор или лист согласования из 1С. Документы старше часа я забываю.')
        book = self.app.contracts
        if not book.path:
            raise BotError('Файл «Список договоров» ещё не выбран в программе на компьютере компании.')
        book.reload()
        if not book.table:
            raise BotError(book.problem)
        docs, words = [x for x in self.docs if x['data'] and not x['past']], ' '.join(x['text'] for x in self.docs if not x['data'])
        self.docs, self.topic, lists = [], 'list', [x for x in docs if spisok.is_list(x['name'], x['data'])]
        files = [(x['name'], x['data'], x.get('raw', x['text'])) for x in docs if x not in lists]
        rows, bad = self.sorted(files, bool(words and popravki.SAME.search(words))) if files else ([], [])
        self.batch = [{'id': x['id'], 'no': None, 'files': list(self.rows.raw[x['id']])} for x in rows]
        for x in rows:
            self.show(x, row=self.meant(x) if len(rows) == 1 else None)
        self.target = None
        if len(rows) > 1:
            self.say('Строк получилось несколько. Если это один и тот же договор, нажмите кнопку, и я сведу всё в одну строку.', reply_markup={'inline_keyboard': [[{'text': 'Это один договор', 'callback_data': 'l:j'}]]})
        if bad:
            self.say('Не добавил:\n' + '\n'.join(f'{n}: {e}' for n, e in bad))
        for x in lists:
            self.offer_list(x['name'], x['data'])

    def sorted(self, files, one=False, text='Читаю договор, обычно это меньше минуты.'):
        """Читает документы и складывает их в строки. Если ИИ не нужен, очередь не занимается."""
        if all(dogovor.is_sheet(t) for *_, t in files):
            return self.rows.gather(files, lambda *a: None, lambda: False, one)
        with self.bot.line.place(self.wait_text(text)):
            return self.rows.gather(files, lambda *a: None, lambda: self.bot.chats.get(self.id) is not self, one)

    def meant(self, x):
        """Строка, которую бот просил дополнить: присланное после этого относится к ней, если компания та же."""
        with contextlib.suppress(spisok.ListError):
            if self.target:
                row = self.app.contracts.row_of(self.target)
                a, b = self.app.contracts.table.rows[row]['partner'], x['found']['partner']['value']
                return row if not a or not b or spisok.similar(a, b) else None
        return None

    # ---------- замечания к списку договоров

    def table(self):
        book = self.app.contracts
        if not book.path:
            raise BotError('Файл «Список договоров» ещё не выбран в программе на компьютере компании.')
        book.reload()
        if not book.table:
            raise BotError(book.problem)
        return book.table

    def list_talk(self, text, reply):
        """Замечание к списку договоров своими словами. False: сообщение не о нём."""
        if not self.can('list') or len(text) > 700:
            return False
        sure = bool(popravki.ABOUT.search(text) or reply and reply in self.listed)
        if self.unsaid and reply in (None, self.unsaid['message']) and not sure and not self.docs:
            return self.list_told(text)
        if not sure and (self.topic != 'list' or self.docs or reply):
            return False
        table, waiting = self.table(), [x for x in self.rows.items if x['id'] in self.shown]
        if popravki.SAME.search(text) and self.together(text):
            return True
        labels = {str(spisok.label(table, r)): x for r, x in table.rows.items()}
        focus = self.listed.get(reply) or (self.last if not waiting else '') or ''
        focus = focus if focus in labels else ''
        if waiting and not popravki.ABOUT.search(text):  # речь о строке, которая ещё не записана
            return self.about_new(waiting, text, reply)
        ops, ask, kind = popravki.quick(text, focus), [], popravki.FIX
        if not ops and focus and (said := popravki.lines(text)):
            values = {k: popravki.value(k, v) if v else '' for k, v in said.items() if k in table.titles}
            if wrong := [k for k, v in values.items() if v is None]:
                raise BotError(f'{table.titles[wrong[0]]}: «{said[wrong[0]][:80]}» так записать нельзя.')
            ops = [(popravki.SET, focus, k, v) for k, v in values.items()]
        if not ops:
            if not sure and not popravki.SOUNDS.search(text) and self.can('order') and self.orders:
                return False
            if not (model := self.app.engine.model()):
                raise BotError('ИИ сейчас не подключён, поэтому понимаю только простое: «убери 15 строку», «заполни 14» или, ответом на строку, «Номер: 15-А».')
            with self.bot.line.place(self.wait_text('Читаю замечание.')):
                kind, ops, ask = popravki.read(self.app.engine, model, text, [(spisok.label(table, r), x) for r, x in table.rows.items()], focus, lambda: self.bot.chats.get(self.id) is not self)
        if kind == popravki.RIGHT:
            self.say('Спасибо, записал, что список верный.')
            return True
        if kind == popravki.OTHER and not ops:
            if self.can('order') and not sure:
                return False
            raise BotError('Не понял, что сделать со списком. ' + EDIT)
        if ask and ask[0][0].startswith('?'):
            raise BotError(f'Строки № {ask[0][0][1:]} в списке нет. Напишите номер из столбца «№ п/п».')
        if ask and not ask[0][0]:
            raise BotError('Не понял, о какой строке речь. Напишите её номер из столбца «№ п/п», например: «в 14 строке дата 12.10.2026».')
        if gone := [o[1] for o in ops if o[1] not in labels]:
            raise BotError(f'Строки № {", ".join(dict.fromkeys(gone))} в списке нет. Напишите номер из столбца «№ п/п».')
        if not ops and not ask:
            raise BotError('Не понял, что исправить в списке. ' + EDIT)
        if ops:
            self.mend(ops, labels)
        if ask:
            no, key = ask[0]
            now = labels[no].get(key, '')
            m = self.say(('' if ops else 'Извините за ошибку. ') + f'Строка № {no}, {table.titles.get(key, key)}: сейчас {f"«{now[:200]}»" if now else "пусто"}. Что там должно быть? Если ничего, напишите «пусто».')
            self.unsaid = {'ask': ask, 'message': m}
        return True

    def list_told(self, text):
        """Ответ на вопрос, что должно стоять в столбце."""
        (no, key), *rest = self.unsaid['ask']
        new = popravki.value(key, zamechaniya.LEAD.sub('', text))
        if new is None:
            raise BotError('Так записать нельзя' + (', нужна дата ДД.ММ.ГГГГ.' if key == 'date' else ', статус бывает таким: ' + ', '.join(dict.fromkeys(dogovor.STATUS.values())) + '.' if key == 'status' else '.'))
        self.unsaid = None
        table = self.table()
        self.mend([(popravki.SET, no, key, new)], {str(spisok.label(table, r)): x for r, x in table.rows.items()})
        if rest:
            no, key = rest[0]
            self.unsaid = {'ask': rest, 'message': self.say(f'Строка № {no}, {table.titles.get(key, key)}: что там должно быть?')}
        return True

    def about_new(self, waiting, text, reply):
        """Замечание к строке, которую бот предложил, но ещё не записал."""
        some = [x for x in waiting if self.shown[x['id']]['message'] == reply] or waiting
        if len(some) > 1:
            raise BotError('Строк на проверке несколько. Ответьте на сообщение с той строкой, которую нужно исправить.')
        x, model, table = some[0], self.app.engine.model(), self.app.contracts.table
        shown = self.shown[x['id']]
        if m := popravki.ALL.match(text):
            edits = popravki.DONE
        else:
            if not model:
                return False
            row = {k: value for k, _, value, _, _ in self.rows.plan(x, shown['row'], shown['edits'])}
            no = str(spisok.label(table, shown['row']) if shown['row'] else table.next_no)
            with self.bot.line.place(self.wait_text('Читаю замечание.')):
                kind, ops, ask = popravki.read(self.app.engine, model, text, [(no, row)], no, lambda: self.bot.chats.get(self.id) is not self)
            if any(o[0] == popravki.DELETE for o in ops):
                self.rows.skip(x['id'])
                del self.shown[x['id']]
                self.close(shown, 'Не записано.')
                return True
            edits = {o[2]: o[3] for o in ops if o[0] == popravki.SET}
            if not edits and ask:
                raise BotError(f'{table.titles.get(ask[0][1], "")}: напишите, что там должно быть.')
            if not edits:
                return False
        shown['edits'].update({k: v for k, v in edits.items() if k in table.titles})
        with contextlib.suppress(TelegramError):
            self.close(shown, 'Извините за ошибку. Исправлено, новый вид строки ниже.')
        self.show(x, row=shown['row'])
        return True

    def together(self, text):
        """«Это один и тот же договор»: последние присланные документы и записанные из них строки сводятся в одну."""
        batch = [b for b in self.batch if b['files']]
        numbers = [n for n in dict.fromkeys(re.findall(r'(?<![\d.])\d{1,4}(?![\d.])', text))]
        if len(batch) < 2 or len(numbers) > 1:
            return False
        for b in batch:
            self.rows.skip(b['id'])
            if shown := self.shown.pop(b['id'], None):
                with contextlib.suppress(TelegramError):
                    self.close(shown, 'Свожу в одну строку.')
        files, table = [], self.table()
        for b in batch:
            files += [f for f in b['files'] if f not in files]
        labels = {str(spisok.label(table, r)): x for r, x in table.rows.items()}
        there = [b['no'] for b in batch if b['no'] in labels]
        if there:  # строки уже в списке: остаётся та, что заполнена лучше
            best = max(there, key=lambda n: (bool(labels[n]['partner']) and not shapka.ours(labels[n]['partner'], self.rows.ours), sum(map(bool, labels[n].values()))))
            self.batch = [{'id': None, 'no': best, 'files': files}]
            self.mend([(popravki.FILL, best), *((popravki.DELETE, n) for n in dict.fromkeys(there) if n != best)], labels, files)
            return True
        rows, bad = self.sorted([(n, d, (doc := self.app.read(n, d)).get('raw', doc['text'])) for n, d in files], True)
        self.batch = [{'id': x['id'], 'no': None, 'files': files} for x in rows]
        for x in rows:
            self.show(x)
        return True

    def mend(self, ops, labels, files=()):
        """Исправляет записанный список, извиняется, показывает, что изменилось, и говорит, чему научился. files: документы, по которым дополнить строку, кроме тех, что уже в её папке."""
        book, titles = self.app.contracts, self.app.contracts.table.titles
        before, lessons = spisok.load(book.path), [list(self.app.memory.rows), list(self.app.memory.wrote)]
        said, fresh, need, bad, name = [], [], [], [], lambda v: f'«{v[:120]}»' if v else 'пусто'
        ops = [o for x in ops for o in ([(popravki.FILL, x[1]), (popravki.DELETE, x[2])] if x[0] == popravki.JOIN else [x])]
        gone = [o[1] for o in ops if o[0] == popravki.DELETE]
        try:
            for no in dict.fromkeys(o[1] for o in ops if o[0] == popravki.SET and o[1] not in gone):
                old, new = labels[no], {o[2]: o[3] for o in ops if o[0] == popravki.SET and o[1] == no and o[2] in titles}
                alts = (self.app.memory.filed(old) or {}).get('alts')
                new = {k: v for k, v in new.items() if v != old.get(k, '')}
                if not new:
                    said.append(f'строка № {no}: там это уже записано')
                    continue
                book.set(no, new)
                fresh += self.app.memory.lesson(old, {**old, **new}, book.table, alts)
                said += [f'строка № {no}, {titles[k]}: {name(old.get(k, ""))} → {name(v)}' for k, v in new.items()]
                self.last = no
            for no in dict.fromkeys(o[1] for o in ops if o[0] == popravki.FILL and o[1] not in gone):
                have = [*files]
                for n in (no, *(g for g in gone if not labels[g]['partner'] or shapka.ours(labels[g]['partner'], self.rows.ours) or spisok.similar(labels[g]['partner'], labels[no]['partner']))):
                    have += [f for f in self.rows.files_of(labels[n]) if f not in have]  # у лишней строки бывают документы от этого же договора
                changed, sheet = {}, False
                if have:
                    with self.bot.line.place(self.wait_text(f'Перечитываю документы строки № {no}, обычно это меньше минуты.')):
                        changed, wrong, sheet = self.rows.complete(no, have, lambda *a: None, lambda: self.bot.chats.get(self.id) is not self)
                    bad += [f'{n}: {e}' for n, e in wrong]
                said += [f'строка № {no}, {titles[k]}: {name(a)} → {name(b)}' for k, (a, b) in changed.items()]
                row = book.table.rows[book.row_of(no)]
                empty = [t for k, t in titles.items() if not row.get(k) and k not in ('no', 'notes')]
                if empty:
                    need.append(f'В строке № {no} ещё пусто: {"; ".join(empty)}. ' + (
                        'Документов этой строки у меня нет, пришлите договор и лист согласования.' if not have else 'В документах этого нет, напишите сами, например: «в 14 дата 12.10.2026» или «всё согласовано».'.replace('14 ', f'{no} ', 1) if sheet else
                        'Пришлите лист согласования из 1С, и я дополню эту строку. Можно и словами: «всё согласовано».'))
                    self.target = no
                elif not changed:
                    need.append(f'Строка № {no} уже заполнена целиком. Если в ней ошибка, напишите, что исправить.')
                self.last = no
            for no in sorted(gone, key=lambda n: -book.row_of(n)):
                old = book.drop(no)
                said.append(f'строка № {no} удалена' + (f': {old["partner"]}' if old['partner'] else ', она была пустая'))
                self.batch = [b for b in self.batch if b['no'] != no]
                self.last = '' if self.last == no else self.last
        finally:
            after = spisok.load(book.path)
            if after != before:
                self.count += 1
                self.undone = {'id': self.count, 'before': before, 'after': after, 'lessons': lessons}
        if after == before:
            return self.say('\n\n'.join([*(['Проверил: ' + '; '.join(said) + '.'] if said else []), *need, *(['Не прочитал:\n' + '\n'.join(bad)] if bad else [])]) or 'Менять нечего.')
        text = '\n\n'.join(x for x in ('Извините, это моя ошибка. Исправил список договоров:\n' + '\n'.join('• ' + x for x in said[:30]), '\n'.join(need), 'Не прочитал:\n' + '\n'.join(bad) if bad else '',
                                        self.taught(fresh)) if x)
        self.after(text)

    def taught(self, fresh):
        titles = self.app.contracts.table.titles if self.app.contracts.table else {}
        return 'Запомнил на будущее:\n' + '\n'.join('• ' + popravki.told(x, titles) for x in fresh[:6]) + '\nВ новой строке покажу это с пометкой «сверьте».' if fresh else ''

    def after(self, text):
        """Сообщение об исправленном списке, кнопка отмены и сам список."""
        self.topic = 'list'
        m = self.say(text, reply_markup={'inline_keyboard': [[{'text': UNDO, 'callback_data': f'l:u:{self.undone["id"]}'}]]})
        self.listed[m] = self.last or ''
        if self.can('get'):
            self.send_list()

    def offer_list(self, name, data):
        """Прислали исправленный список: бот показывает отличия и ставит его вместо своего."""
        if not self.can('get'):
            raise BotError(CLOSED['get'])
        old, new, path = self.table(), spisok.Table(data), self.app.contracts.path
        if os.path.splitext(name)[1].lower() != os.path.splitext(path)[1].lower():
            raise BotError(f'Список у меня в формате {os.path.splitext(path)[1]}, а вы прислали {os.path.splitext(name)[1]}. Сохраните файл в том же формате и пришлите ещё раз.')
        self.topic, cur = 'list', spisok.load(path)
        changed, gone, added = spisok.pairs(old, new)
        if not changed and not gone and not added:
            return self.say(f'Этот список такой же, как у меня, договоров: {len(new.rows)}. Менять нечего.')
        no, short = lambda t, r: spisok.label(t, r), lambda v: f'«{v[:60]}»' if v else 'пусто'
        about = lambda x: x['partner'] or x['title'] or 'пустая'
        text = [f'Это исправленный «Список договоров». Поставить его вместо текущего?\n\nДоговоров в нём {len(new.rows)}, сейчас в списке {len(old.rows)}.']
        text += [f'• № {no(new, q)}, {about(new.rows[q])}: ' + '; '.join(f'{t} {short(old.rows[r].get(k, ""))} → {short(new.rows[q].get(k, ""))}' for k, t in new.titles.items() if k != 'no' and old.rows[r].get(k, '') != new.rows[q].get(k, ''))
                 for r, q in changed if any(old.rows[r].get(k, '') != new.rows[q].get(k, '') for k in new.titles if k != 'no')][:15]
        text += [f'• новая строка № {no(new, q)}: {about(new.rows[q])}' for q in added[:15]] + [f'• строки № {no(old, r)} больше не будет: {about(old.rows[r])}' for r in gone[:15]]
        text = '\n'.join(text)
        m = self.say(text[:3900] + ('…' if len(text) > 3900 else ''), reply_markup={'inline_keyboard': [[{'text': 'Поставить вместо текущего', 'callback_data': 'l:p'}], [{'text': 'Не заменять', 'callback_data': 'l:o'}]]})
        self.incoming = {'data': data, 'seen': cur, 'message': m}

    def take_list(self):
        """Человек подтвердил: его файл становится списком, а отличия становятся уроками."""
        x, book, old = self.incoming, self.app.contracts, self.table()
        lessons = [list(self.app.memory.rows), list(self.app.memory.wrote)]
        new = spisok.Table(x['data'])
        folders = {r: (self.rows.folder_of(row), (self.app.memory.filed(row) or {}).get('alts')) for r, row in old.rows.items()}
        book.replace(x['data'], x['seen'])
        self.incoming, fresh = None, []
        changed, gone, _ = spisok.pairs(old, new)
        for r, q in changed:
            fresh += self.app.memory.lesson(old.rows[r], new.rows[q], new, folders[r][1])
            if folders[r][0]:
                self.app.memory.file(new.rows[q], *folders[r])
        for r in gone:  # строка с нашей компанией вместо контрагента: её человек просто убрал
            if old.rows[r]['partner'] and shapka.ours(old.rows[r]['partner'], self.app.company):
                fresh += self.app.memory.lesson(old.rows[r], {**old.rows[r], 'partner': 'другая компания'}, new)
        self.count += 1
        self.undone = {'id': self.count, 'before': x['seen'], 'after': spisok.load(book.path), 'lessons': lessons}
        self.batch, self.last, self.target = [], '', None
        text = '\n\n'.join(filter(None, (f'Готово, теперь это и есть список, договоров: {len(new.rows)}. Прежний сохранён в копиях.', self.taught(fresh))))
        with contextlib.suppress(TelegramError):
            self.close(x, 'Исправленный список принят.')
        m = self.say(text, reply_markup={'inline_keyboard': [[{'text': UNDO, 'callback_data': f'l:u:{self.undone["id"]}'}]]})
        self.listed[m] = ''

    def list_back(self):
        x, self.undone = self.undone, None

        def make(now):
            if now != x['after']:
                raise spisok.ListError('Список с тех пор уже меняли, поэтому вернуть как было не могу. Прежний файл лежит в копиях на компьютере компании.')
            return x['before'], None
        try:
            spisok.change(self.app.contracts.path, make)
        finally:
            self.app.contracts.reload()
        self.app.memory.rows, self.app.memory.wrote = x['lessons']
        self.app.memory.save()
        self.say('Вернул список как было и забыл это исправление.')

    def show(self, x, edit=False, row=None):
        """Показывает, что будет записано в список, и ждёт подтверждения."""
        old, table = self.shown.get(x['id'], {}), self.app.contracts.table
        if not table:
            raise BotError(self.app.contracts.problem)
        self.rows.match(x)
        row = x['row'] if row is None else row
        no, edits = lambda r: spisok.label(table, r), old.get('edits', {})
        plan, e = self.rows.plan(x, row, edits), lambda s, n=200: html.escape(s if len(s) <= n else s[:n] + '…')
        for size in (700, 200, 60):  # в одно сообщение помещается 4096 знаков
            text = [f'<b>{f"Дополнит строку № {no(row)}" if row else f"Новая строка № {table.next_no}"}</b>', 'Прочитано из: ' + e(', '.join(x['files'])), '']
            for k, title, value, mark, note in plan:
                if value:
                    text.append(f'{e(title)}: <b>{e(value, size)}</b>' + (f'\n   ⚠️ {e(note or "проверьте", size)}' if mark == 'check' else f'\n   {e(note, size)}' if note and mark == 'ok' and (row or k in dogovor.RULES) else ''))
            if empty := [title for k, title, value, _, _ in plan if not value and k != 'notes']:
                text += ['', 'Пусто: ' + e('; '.join(empty), 700) + '.' + ('' if x['people'] else ' Пришлите лист согласования из 1С, и я заполню остальное.')]
            text += ['', *(f'⚠️ {e(t, 300)}' for t in (x['hint'], x['match'] if not row or row == x['row'] else '') if t), 'Что-то не так? Напишите словами, например «дата договора 12.10.2026», или коротко: «Номер: 15-А».']
            if not next(v for k, _, v, _, _ in plan if k == 'partner'):
                text.insert(2, '⚠️ Контрагента в документах не нашёл. Напишите его, например: «Контрагент: ООО «Название»». Тогда появится кнопка записи.')
            text = '\n'.join(text)
            if len(text) < 4000:
                break
        other = 0 if row else x['row'] or x['near']
        keys = [*([[{'text': 'Дополнить строку в списке' if row else 'Записать в список', 'callback_data': f'w:{x["id"]}'}]] if next(v for k, _, v, _, _ in plan if k == 'partner') else []),
                *([[{'text': f'Это строка № {no(other)}, дополнить её', 'callback_data': f'r:{x["id"]}:{other}'}]] if other else []),
                *([[{'text': 'Это другой договор, нужна новая строка', 'callback_data': f'r:{x["id"]}:0'}]] if row else []),
                [{'text': 'Не записывать', 'callback_data': f's:{x["id"]}'}]]
        more = {'parse_mode': 'HTML', 'reply_markup': {'inline_keyboard': keys}}
        if edit and old:
            id = old['message']
            self.call('editMessageText', message_id=id, text=text, **more)
        else:
            id = self.say(text, **more)
        self.shown[x['id']] = {'message': id, 'row': row, 'edits': edits, 'seen': table.rows.get(row), 'force': bool(not row and x['row'])}

    def correct(self, text, reply):
        """«Номер: 15-А» исправляет предложенную строку. Возвращает False, если текст не об этом."""
        items = [x for x in self.rows.items if x['id'] in self.shown]
        if reply:
            items = [x for x in items if self.shown[x['id']]['message'] == reply] or items
        found, titles = {}, self.app.contracts.table.titles if self.app.contracts.table else {}
        for line in text.split('\n'):
            head, colon, value = line.partition(':')
            key = next((k for k, rx in popravki.COLUMN if colon and k in titles and re.search(rx, squash(head))), None)
            if not key:
                return False
            found[key] = value.strip()
        if not items or not found:
            return False
        if len(items) > 1:
            raise BotError('Строк на проверке несколько. Ответьте на сообщение с той строкой, которую нужно исправить.')
        statuses = list(dict.fromkeys(dogovor.STATUS.values()))
        if found.get('status', '').lower() not in ('', *statuses):
            raise BotError('Статус может быть таким: ' + ', '.join(statuses) + '.')
        shown = self.shown[items[0]['id']]
        shown['edits'].update(found)
        with contextlib.suppress(TelegramError):
            self.close(shown, 'Исправлено, новый вид строки ниже.')
        self.show(items[0], row=shown['row'])
        return True

    def press(self, q):
        def answer(**more):
            with contextlib.suppress(TelegramError):  # нажатие старше нескольких минут Telegram подтвердить не даёт, но выполнить его нужно
                self.tg.call('answerCallbackQuery', callback_query_id=q['id'], **more)

        what, id, *more = q['data'].split(':')
        if what == 'a':
            if not self.can('staff'):
                return answer(text=CLOSED['staff'], show_alert=True)
            try:
                done = self.manage(int(id), *more)
            except BotError as e:
                return answer(text=str(e)[:190], show_alert=True)
            answer(**({'text': done} if done else {}))
            return self.staff(id if int(id) in self.bot.people or int(id) in self.bot.asks else '0', *more, edit=q['message']['message_id'])
        need = 'find' if what == 'f' else 'list' if what in ('r', 's', 'w', 'l') else 'order'
        if not self.can(need):
            return answer(text=CLOSED[need], show_alert=True)
        if what == 'f':
            if more and not self.seen:
                return answer(text='Этот поиск я уже забыл. Напишите просьбу ещё раз.', show_alert=True)
            answer()
            if more:
                return self.more() if self.seen['shown'] < len(self.seen['found']) else None
            if not self.can('get') and self.secret(self.app.search.index.path_of(id) or ''):
                raise BotError(CLOSED['get'])
            name, data = self.app.search.fetch(int(id), self.bot.folders(self.id))
            return self.send(name, data, name)
        if what == 'l':
            live = self.undone and more and str(self.undone['id']) == more[0] if id == 'u' else len(self.batch) > 1 if id == 'j' else self.incoming and self.incoming['message'] == q['message']['message_id']
            answer(**({} if live else {'text': 'Это уже сделано или забыто. Пришлите ещё раз.', 'show_alert': True}))
            if live and id == 'u':
                return self.list_back()
            if live and id == 'j':
                return self.together('')
            if live and id == 'p':
                return self.take_list()
            if live:
                shown, self.incoming = self.incoming, None
                return self.close(shown, 'Список оставил прежний.')
            return
        if what in 'un':
            o = self.known(id)
            live = o and o.get('back')
            answer(**({} if live else {'text': 'Это исправление отменить уже нельзя. Напишите, что там должно быть.', 'show_alert': True}))
            return self.restore(o, what == 'n') if live else None
        if what in CODE.values():
            o = self.known(id)
            answer(**({} if o else {'text': 'Это поручение я уже забыл. Пришлите документы ещё раз.', 'show_alert': True}))
            if o:
                self.keep(o)
                if what == 'm':
                    return self.say(f'Запомнил{", " + o["title"] if o["title"] else ""}. В похожей перевозке подставлю стороны, договор, маршрут и коды сам.')
                if what == 'x':
                    return self.inquire(o, 'x')
                if what != 'e':
                    return self.issue(o, what)
                o['messages'].append(self.send_excel(o, check.remarks(o['values'], o['containers']), 'Черновик поручения с вашими исправлениями.'))
            return
        if what in 'cq':
            o = self.known(id)
            live = o and (what == 'c' or self.ask and self.ask['order'] is o and self.ask['message'] == q['message']['message_id'])
            answer(**({} if live else {'text': 'На этот вопрос вы уже ответили.' if o else 'Это поручение я уже забыл. Пришлите документы ещё раз.', 'show_alert': True}))
            if live and what == 'c':
                return self.swap(o)
            if live and more[0].isdigit():
                return self.replied(int(more[0]))
            if live:
                o['answered'].update(x['id'] for x in (self.questions(o) if more[0] == 'z' else [self.ask['q']]))
                o['talked'] = True
                self.over('Пропущено.')
                self.proceed()
            return
        if what == 'b':
            p = self.pack if self.pack and self.pack['id'] == id and self.pack['docs'] else None
            answer(**({} if p else {'text': 'Эти документы я уже забыл. Пришлите их ещё раз.', 'show_alert': True}))
            return p and self.choose(p, *more)
        x = next((x for x in self.rows.items if x['id'] == int(id)), None)
        shown = self.shown.get(int(id))
        if not x or not shown or shown['message'] != q['message']['message_id']:
            return answer(text='Эта строка уже записана, исправлена ниже или забыта.', show_alert=True)
        answer()
        if what == 'r':
            return self.show(x, edit=True, row=int(more[0]))
        if what == 's':
            self.rows.skip(x['id'])
            del self.shown[x['id']]
            return self.close(shown, 'Не записано.')
        values = {k: value for k, _, value, _, _ in self.rows.plan(x, shown['row'], shown['edits'])}
        try:
            last = self.rows.write(x['id'], shown['row'], values, shown['seen'], shown['force'])
        except spisok.ListError as e:
            if str(e).startswith('Пока вы проверяли'):  # список изменился, показывается заново
                self.show(x)
            raise
        del self.shown[x['id']]
        self.last = str(last['no'])
        self.listed[shown['message']] = self.last
        for b in self.batch:
            if b['id'] == x['id']:
                b['no'] = self.last
        empty = [t for k, t in self.app.contracts.table.titles.items() if not self.app.contracts.table.rows[last['row']].get(k) and k not in ('no', 'notes')] if self.app.contracts.table else []
        if empty and SHEET not in x['kinds']:
            self.target = self.last
        self.close(shown, '\n'.join(filter(None, (
            f'✅ {"Добавлена" if last["new"] else "Дополнена"} строка № {last["no"]}: {last["partner"]}, {last["number"]}', f'Файлы сохранены в папку «{os.path.basename(last["folder"])}».',
            f'Ещё пусто: {"; ".join(empty)}. ' + ('Напишите, что там должно быть.' if SHEET in x['kinds'] else 'Пришлите лист согласования из 1С, и я дополню эту строку.') if empty else '', self.taught(last['lessons'])))))

    # ---------- сотрудники: видит и меняет только админ

    def manage(self, id, do='', *more):
        """Нажатие в списке сотрудников. Кнопка несёт то, что должно получиться, поэтому второе нажатие ничего не портит."""
        bot = self.bot
        if do == 'r' and more:
            if id in bot.people:
                bot.let(id, more[0])
            else:
                if id not in bot.asks:
                    raise BotError('Этот человек больше не ждёт ответа.')
                bot.allow(id, '', more[0])
            return 'Готово'
        if do == 'f':
            bot.switch(id, more[0], more[1] == '1')
            return 'Включено' if more[1] == '1' else 'Выключено'
        if do == 'd':
            path = next((x['path'] for x in bot.places(id) if mark(x['path']) == more[0]), None)
            if not path:
                raise BotError('Этой папки в поиске уже нет.')
            bot.open_folder(id, path, more[1] == '1')
            return 'Папка открыта' if more[1] == '1' else 'Папка закрыта'
        if do == 'w':
            self.learned()
            return 'Файл отправлен'
        if do == 'z' and more:
            threading.Timer(1, bot.turn_off, (False,)).start()
            return 'Выключаю'
        if do == 'u' and more:
            bot.remove(id)
            return 'Доступ закрыт'

    def learned(self):
        """Админу в чат: память и настройки для другого компьютера, без договоров."""
        folder = tempfile.mkdtemp()
        try:
            done = perenos.save(self.app, folder, self.app.version, light=True)
            with open(done['path'], 'rb') as f:
                self.send(os.path.basename(done['path']), f.read(), f'Всё, чему программа научилась здесь: поручений {done["orders"]}, исправлений {len(self.app.memory.fixes)}, сотрудников {done["people"]}. '
                          'Списка договоров и самих договоров внутри нет, но есть названия клиентов, ИНН и ставки из прошлых поручений, поэтому никому его не пересылайте.\n\n'
                          'На другом компьютере: программа, «Настройки», «Перенос на другой компьютер», загрузить этот файл. Токен бота вписывается там отдельно, а здесь бота перед этим нужно выключить.')
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def staff(self, id, do='', *more, edit=None):
        bot, id = self.bot, int(id)
        key = lambda text, *data: [{'text': text[:60], 'callback_data': ':'.join(['a', *map(str, data)])}]
        name = bot.people.get(id) or bot.asks.get(id)
        kinds = [key(('● ' if id in bot.people and bot.role(id) == r else '') + title, id, 'r', r) for r, (title, _) in ROLES.items() if r != 'admin']
        back = key('← Все сотрудники', 0)
        if do == 'z' and more:
            text, rows = 'Бот на этом компьютере выключен. Включить его здесь снова можно только в самой программе.', []
        elif do == 'z':
            text, rows = 'Выключить бота на этом компьютере? Это нужно перед запуском на другом: в двух местах сразу он не работает. Включить его здесь снова можно будет только в самой программе.', [key('Да, выключить', 0, 'z', 1), back]
        elif not id:
            text = 'Сотрудники. Нажмите на человека, чтобы выбрать, что ему доступно.' + ('\n\n🆕 написали боту и ждут, пока вы их впустите.' if bot.asks else '')
            rows = [*(key(f'🆕 {n}', i) for i, n in bot.asks.items()), *(key(f'{n}: {ROLES[bot.role(i)][0].lower()}', i) for i, n in bot.people.items()),
                    key('💾 Прислать выученное файлом', 0, 'w'), key('⏻ Выключить бота здесь', 0, 'z')]
        elif id not in bot.people:
            text, rows = f'{name}, номер {id}. Кто это? Функции потом можно поменять.', [*kinds, back]
        elif bot.role(id) == 'admin':
            text, rows = f'{name}: админ. Вам доступно всё. Передать права админа можно только в программе на компьютере.', [back]
        elif do == 'r' and not more:
            text, rows = f'{name}: кто это? После выбора включатся обычные для этого вида функции, а отдельные изменения сбросятся.', [*kinds, key('← Назад', id)]
        elif do == 'u':
            text, rows = f'Закрыть доступ, {name}? Бот перестанет отвечать этому человеку.', [key('Да, закрыть доступ', id, 'u', 1), key('← Назад', id)]
        else:
            may, places = bot.may(id), bot.places(id)
            text = f'{name}, номер {id}\nВид: {ROLES[bot.role(id)][0].lower()}\n\nНажмите на функцию, чтобы включить или выключить её. Действует сразу.'
            rows = [key(('✅ ' if x in may else '⬜ ') + title, id, 'f', x, int(x not in may)) for x, title in WHAT.items()]
            if 'find' in may:
                text += '\n\n📁 папки, в которых этот человек может искать.' if any(x['on'] for x in places) else '\n\n📁 ни одна папка для поиска не открыта. Откройте хотя бы одну, иначе поиск ничего не найдёт.' if places else '\n\nПапок для поиска пока нет, их добавляют в программе на компьютере.'
                rows += [key(f'{"✅" if x["on"] else "⬜"} 📁 {os.path.basename(x["path"].rstrip("/" + chr(92))) or x["path"]}', id, 'd', mark(x['path']), int(not x['on'])) for x in places]
            rows += [key('Сменить вид сотрудника', id, 'r'), key('Закрыть доступ', id, 'u'), back]
        more = {'text': text, 'reply_markup': {'inline_keyboard': rows}}
        if not edit:
            return self.say(**more)
        with contextlib.suppress(TelegramError):  # ничего не изменилось
            self.call('editMessageText', message_id=edit, **more)

    def close(self, shown, text):
        self.call('editMessageText', message_id=shown['message'], text=text[:4000])


class Bot:
    def __init__(self, app):
        self.app, self.path = app, os.path.join(llm.data_dir(), 'bot.json')
        try:
            with open(self.path, encoding='utf-8') as f:
                saved = json.load(f)
        except (OSError, ValueError):
            saved = {}
        self.token, self.name, self.on = saved.get('token', ''), saved.get('name', ''), bool(saved.get('on'))
        self.people = {int(k): v for k, v in saved.get('people', {}).items()}  # {номер в Telegram: имя}
        self.roles = {int(k): v for k, v in saved.get('roles', {}).items() if v in ROLES and int(k) in self.people}
        if 'roles' not in saved:  # до ролей: поручения остаются у всех, у кого были, список договоров только у админа
            self.roles = {k: 'admin' if len(self.people) == 1 else OLD.get(saved.get('rights', {}).get(str(k)), 'manager') for k in self.people}
        self.own = {int(k): {'may': {x: bool(on) for x, on in v.get('may', {}).items() if x in WHAT}, 'folders': {str(x): bool(on) for x, on in v.get('folders', {}).items()}}
                    for k, v in saved.get('own', {}).items() if int(k) in self.people}  # что у человека иначе, чем у его вида
        self.later = {}  # {номер: таймер}: о новых функциях человеку пишется один раз, когда админ закончил
        self.asks, self.chats, self.problem, self.run, self.offset, self.tg = {}, {}, '', None, None, None
        self.line, self.reading, self.issued = Line(), threading.Semaphore(2), zamechaniya.Issued()

    def save(self):
        with open(os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w', encoding='utf-8') as f:  # токен виден только этому пользователю
            json.dump({'token': self.token, 'name': self.name, 'on': self.on, 'people': self.people, 'roles': self.roles, 'own': self.own}, f, ensure_ascii=False)

    def state(self):
        return {'on': self.on, 'token': bool(self.token), 'name': self.name, 'problem': self.problem, 'busy': sum(c.working for c in list(self.chats.values())),
                'what': WHAT, 'people': [{'id': k, 'name': v, 'role': self.role(k), 'may': [x for x in WHAT if x in self.may(k)], 'folders': self.places(k), 'own': k in self.own} for k, v in self.people.items()], 'asks': [{'id': k, 'name': v} for k, v in list(self.asks.items())]}

    def turn_on(self, token):
        token = token.strip() or self.token
        if not re.fullmatch(r'\d{5,}:[\w-]{30,}', token):
            raise BotError('Это не похоже на токен. Он выглядит так: 1234567890:AAExample… и приходит от @BotFather.')
        try:
            tg = Telegram(token)
            me, hook = tg.call('getMe', wait=20), tg.call('getWebhookInfo', wait=20)
        except TelegramError as e:
            raise BotError('С этого компьютера нет связи с Telegram.' if not e.code else 'Telegram не принял токен. Скопируйте его из @BotFather ещё раз.' if e.code in (401, 404)
                           else f'Telegram ответил ошибкой {e.code}.') from None
        if hook.get('url'):
            raise BotError(TAKEN)
        self.token, self.name = token, me['username']
        self.start()

    def turn_off(self, forget):
        self.stop()
        self.on = False
        if forget:
            self.token = self.name = ''
        self.save()

    def role(self, id):
        return self.roles.get(id, 'manager') if id in self.people else ''

    def may(self, id):
        """Что человеку можно сейчас. Спрашивается при каждом действии, поэтому выключенное перестаёт работать сразу."""
        role = self.role(id)
        if role == 'admin':
            return {*WHAT, 'staff'}
        own = self.own.get(id, {}).get('may', {})
        return {x for x in WHAT if own.get(x, x in ROLES[role][1])} if role in ROLES else set()

    def places(self, id):
        """Все папки поиска и открыты ли они этому человеку."""
        by_role, own = self.app.search.folders(self.role(id)), self.own.get(id, {}).get('folders', {}) if self.role(id) != 'admin' else {}
        return [{'path': x, 'on': own.get(x, x in by_role)} for x in self.app.search.roots]

    def folders(self, id):
        return [x['path'] for x in self.places(id) if x['on']] if 'find' in self.may(id) else []

    def _give(self, id, role):
        if role not in ROLES:
            raise BotError('Выберите, кто это: ' + ', '.join(x.lower() for x, _ in ROLES.values()) + '.')
        if role == 'admin' and (other := next((k for k, v in self.roles.items() if v == 'admin' and k != id and k in self.people), None)):
            raise BotError(f'Админ уже есть: {self.people[other]}. Сначала дайте этому человеку другой вид.')
        self.roles[id] = role
        self.own.pop(id, None)

    def _keep_admin(self, id, sure):
        if self.role(id) == 'admin' and not sure and list(self.roles.values()).count('admin') == 1:
            raise BotError('Это админ. Без него сотрудниками из Telegram управлять будет некому.')

    def allow(self, id, name, role):
        self._keep_admin(id, role == 'admin')
        self._give(id, role)
        self.people[id] = ' '.join((name or self.asks.get(id) or '').split())[:80] or f'Номер {id}'
        self.asks.pop(id, None)
        self.save()
        self._tell(id, 'Вам открыли доступ.', 0)

    def _known(self, id):
        if id not in self.people:
            raise BotError('Такого человека нет.')

    def let(self, id, role, sure=False):
        self._known(id)
        self._keep_admin(id, sure or role == 'admin')
        was = self.may(id)
        self._give(id, role)
        self._changed(id, was)

    def _own(self, id, part, key, on, usual):
        own = self.own.setdefault(id, {'may': {}, 'folders': {}})
        own[part].pop(key, None)
        if on != usual:
            own[part][key] = on
        if not own['may'] and not own['folders']:
            del self.own[id]

    def switch(self, id, what, on):
        """Включает или выключает одну функцию одному человеку."""
        self._known(id)
        if what not in WHAT:
            raise BotError('Такой функции нет.')
        if self.role(id) == 'admin':
            raise BotError('Админу всегда доступно всё.')
        was = self.may(id)
        self._own(id, 'may', what, on, what in ROLES[self.role(id)][1])
        self._changed(id, was)

    def open_folder(self, id, path, on):
        """Открывает или закрывает одному человеку папку для поиска."""
        self._known(id)
        if path not in self.app.search.roots:
            raise BotError('Такой папки в поиске нет.')
        if self.role(id) == 'admin':
            raise BotError('Папки админа отмечаются на вкладке «Поиск документов».')
        self._own(id, 'folders', path, on, path in self.app.search.folders(self.role(id)))
        self.save()

    def closed_folder(self, path):
        """Папку убрали из поиска: если её добавят снова, прежние разрешения не вернутся сами."""
        for id in [k for k, v in self.own.items() if path in v['folders']]:
            self._own(id, 'folders', path, False, False)
        self.save()

    def _changed(self, id, was):
        now = self.may(id)
        if was - now:  # что-то выключили: начатое по этой функции не продолжается
            self.chats.pop(id, None)
        self.save()
        if was != now:
            self._tell(id, 'Доступ изменился.', WAIT)

    def _tell(self, id, head, wait):
        """Пишет человеку, что ему доступно, и меняет кнопки. Несколько изменений подряд приходят одним сообщением."""
        if old := self.later.pop(id, None):
            old.cancel()
            head = head if head == 'Вам открыли доступ.' else getattr(old, 'head', head)
        if self.tg and id in self.people:
            t = self.later[id] = threading.Timer(wait, self._greet, args=(self.tg, id, head))
            t.head, t.daemon = head, True
            t.start()

    def join(self, people, roles=(), own=()):
        """Люди с другого компьютера вместе с их функциями. Папки там другие, их открывают заново. Возвращает, сколько добавилось."""
        new, roles, own = {int(k): str(v)[:80] for k, v in people.items() if int(k) not in self.people}, dict(roles), dict(own)
        self.people.update(new)
        for k in new:
            role = roles.get(str(k))
            self.roles[k] = role if role in ROLES and not (role == 'admin' and 'admin' in self.roles.values()) else 'manager'
            may = {x: bool(on) for x, on in own.get(str(k), {}).items() if x in WHAT}
            if may and self.roles[k] == role:
                self.own[k] = {'may': may, 'folders': {}}
        self.save()
        return len(new)

    def _greet(self, tg, id, head):
        self.later.pop(id, None)
        if id not in self.people:
            return
        with contextlib.suppress(TelegramError):  # человек ещё не писал боту, тогда поздороваться нельзя
            tg.call('sendMessage', chat_id=id, text=f'{head} Вы в списке как {ROLES[self.role(id)][0].lower()}.\n\n' + hello(self.may(id)), reply_markup=keys(self.may(id)))

    def remove(self, id, sure=False):
        self._keep_admin(id, sure)
        self.people.pop(id, None)
        self.roles.pop(id, None)
        self.own.pop(id, None)
        self.chats.pop(id, None)
        self.save()

    def start(self):
        self.stop()
        self.on, self.problem, self.run, self.tg = True, '', object(), Telegram(self.token)
        self.save()
        threading.Thread(target=self._poll, args=(self.run, self.tg), daemon=True).start()

    def stop(self):
        run, self.run, tg, self.tg, self.chats = self.run, None, self.tg, None, {}
        if run and self.offset:  # подтвердить полученное, чтобы после включения не отвечать на него ещё раз
            with contextlib.suppress(TelegramError):
                tg.call('getUpdates', wait=5, offset=self.offset, timeout=0)
        self.offset = None

    def _poll(self, run, tg):
        awake, fails = _keep_awake(), 0
        try:
            while run is self.run:
                try:
                    updates = tg.call('getUpdates', wait=45, offset=self.offset, timeout=25, allowed_updates=['message', 'callback_query'])
                    if fails > 2:
                        zhurnal.note('связь с Telegram вернулась')
                    self.problem, fails = '', 0
                except TelegramError as e:
                    if run is not self.run:
                        return
                    fails += 1
                    self.problem = self._explain(e, fails)
                    if fails == 3 or e.code == 401:
                        zhurnal.note(f'нет связи с Telegram, код {e.code or "нет"}')
                    if e.code == 401:
                        self.on, self.run = False, None
                        return self.save()
                    time.sleep(min(3 * fails, 60))
                    continue
                for u in updates:
                    if run is not self.run:
                        return
                    try:
                        self._update(tg, u)
                    except (KeyError, TypeError):  # незнакомый вид сообщения
                        pass
                    except Exception:
                        zhurnal.fault('бот, приём')
                    self.offset = u['update_id'] + 1
                try:
                    self._close(tg)
                    self._forget()
                except Exception:  # из-за одного чата бот не должен замолчать для всех
                    zhurnal.fault('бот, уборка')
        finally:
            if awake:
                awake.terminate()

    def _explain(self, e, fails):
        if not e.code:
            return 'Нет связи с Telegram, пробую снова.' if fails > 1 else ''
        if e.code == 401:
            return 'Telegram больше не принимает этот токен. Вставьте новый из @BotFather.'
        if e.code == 409:
            return TAKEN if 'webhook' in e.text.lower() else 'Этот бот уже запущен в другом месте.' if fails > 3 else ''
        return f'Telegram ответил ошибкой {e.code}, пробую снова.'

    def _update(self, tg, u):
        q = u.get('callback_query')
        m = q.get('message') if q else u.get('message')
        who = (q or m or {}).get('from') or {}
        if not m or m['chat']['type'] != 'private' or who.get('is_bot', True):
            return
        if who['id'] not in self.people:  # чужим бот не отвечает, но на странице программы видно, кто писал
            name = ' '.join(filter(None, (who.get('first_name'), who.get('last_name'), who.get('username') and '@' + who['username'])))
            if len(self.asks) < 30:
                self.asks[who['id']] = name[:80]
            return
        id = m['chat']['id']
        if id not in self.chats:
            self.chats[id] = Chat(self, tg, id)
        self.chats[id].put(u)

    def _close(self, tg):
        """Час без замечаний: поручение записывается как выполненное, но не как проверенное. Замечание можно написать и после этого."""
        done = {}
        for x in self.issued.due(time.time() - SILENCE):
            c = self.chats.get(x['chat'])
            if c and (c.working or c.wrong and c.wrong['order']['id'] == x['id']):
                continue
            self.app.memory.silent(x['id'], x['values'], x['found'])
            if c and x['id'] in c.orders:
                c.orders[x['id']]['state'] = 'quiet'
            self.issued.close(x['id'])
            done.setdefault(x['chat'], []).append(x)
        for id, some in done.items():
            if 'order' not in self.may(id):
                continue
            names = '\n'.join('• ' + (f'№ {x["values"]["number"]}' if x['values'].get('number') else x['title'] or 'без номера') for x in some[:20])
            with contextlib.suppress(TelegramError):
                tg.call('sendMessage', chat_id=id, disable_notification=True, text=(
                    f'Замечаний за час не было, записал поручения как выполненные:\n{names}\n\n' if len(some) > 1 else f'Замечаний за час не было, записал как выполненное поручение {names[2:]}.\n\n')
                    + 'Если найдёте ошибку позже, ответьте на файл поручения и напишите, что не так. Я исправлю и запомню.')

    def _forget(self):
        for id, c in list(self.chats.items()):
            if not c.working and time.time() - c.used > FORGET_SECONDS:
                self.chats.pop(id, None)
                if c.docs or c.rows.items or c.pack and c.pack['docs']:
                    with contextlib.suppress(TelegramError):
                        c.say('Прошёл час, поэтому присланные документы я забыл. Если они ещё нужны, перешлите их сюда снова.')


def _keep_awake():
    """Пока бот включён, компьютер не засыпает сам. Ноутбук с закрытой крышкой всё равно уснёт."""
    if sys.platform == 'darwin':
        return subprocess.Popen(['/usr/bin/caffeinate', '-i', '-w', str(os.getpid())])
    if os.name == 'nt':
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)  # действует, пока жив этот поток
