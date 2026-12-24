"""Telegram-бот: сотрудники присылают документы в чат, а читает их ИИ этой же программы на этом компьютере.
Отвечает только людям из списка. Присланное держит в памяти и забывает после ответа; договоры сохраняются вместе со строкой списка."""
import collections
import contextlib
import ctypes
import html
import http.client
import json
import os
import re
import ssl
import subprocess
import sys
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
import reader
import spisok
from check import squash
from fields import NAMES
from stroki import Rows

API = os.environ.get('TELEGRAM_API', 'https://api.telegram.org')
MAX_FILE, MAX_DOCS = 20 * 1024 * 1024, 100  # больше 20 МБ Telegram ботам не отдаёт
FORGET_SECONDS = 60 * 60
FILL, LIST, GET, RESET = 'Заполнить поручение', 'Добавить в список договоров', 'Получить список договоров', 'Начать заново'
KEYS = {'keyboard': [[{'text': FILL}], [{'text': LIST}], [{'text': GET}], [{'text': RESET}]], 'resize_keyboard': True, 'is_persistent': True}
HELLO = (f'Пришлите документы: PDF, Word, Excel, скан, фото или архив ZIP с ними. Потом нажмите кнопку внизу.\n\n«{FILL}»: по заявке, договору и выгрузке из 1С '
         f'пришлю поручение экспедитору в Excel, а потом сделаю из него черновик для Контура.\n\n«{LIST}»: прочитаю договор или лист согласования из 1С и предложу строку.\n\n«{GET}»: пришлю текущий файл.\n\n'
         'Документы читает ИИ внутри компании. После ответа я их забываю, в этом чате всё остаётся. Поля проверенных поручений программа помнит, чтобы заполнять похожие перевозки. Договоры и листы согласования сохраняются вместе со списком.')
# как сотрудник может назвать столбец, когда исправляет строку
COLUMN = (('in_do', '^наличие|1сдо'), ('added', '^добавлениев|^добавленв'), ('founding', 'учредительн'), ('sheet', '^лист|листасогл'), ('sent', '^направл'), ('notes', '^примечани'),
          ('status', '^статус'), ('term', '^срок'), ('date', '^дата'), ('number', '^номер'), ('title', '^наименованиедог|^названи|^договор$'), ('partner', '^контрагент|контрагента$|^компания'))

# как сотрудник может назвать поле поручения: так же, как в Excel, можно без «кг» и «руб.»
FIELD = {squash(x): k for k, name in NAMES.items() for x in (name, name.split(',')[0])} | {'подписывает': 'signer', 'ктоподписывает': 'signer'}
DRAFT, XML, EXCEL, RIGHT = 'Черновик в Контуре', 'XML для Контура', 'Excel с исправлениями', 'Всё верно, запомнить'
CODE = {DRAFT: 'k', XML: 'x', EXCEL: 'e', RIGHT: 'm'}
FIX = 'Исправить поле: пришлите его название, двоеточие и значение, например «Вес нетто, кг: 78000». Можно несколько, каждое с новой строки.'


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


class Chat:
    """Переписка с одним сотрудником. Его документы другим не видны."""

    def __init__(self, bot, tg, id):
        self.bot, self.app, self.tg, self.id = bot, bot.app, tg, id
        self.guard, self.todo, self.busy, self.used = threading.Lock(), collections.deque(), False, time.time()
        self.clear()

    def clear(self):
        self.docs, self.rows, self.shown = [], Rows(self.app, self.app.contracts), {}  # shown: {номер строки: что показано в чате}
        self.group, self.note, self.order = None, None, None  # order: последнее поручение, из него делается файл для Контура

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
                self.sorry(f'Не получилось, внутренняя ошибка {type(e).__name__}. Попробуйте ещё раз.')
            self.used = time.time()

    def sorry(self, text):
        with contextlib.suppress(TelegramError):  # нет связи или человек остановил бота
            self.say(text)

    def call(self, method, **params):
        if self.id not in self.bot.people:  # доступ закрыли, пока готовился ответ
            raise TelegramError(403, 'нет доступа')
        return self.tg.call(method, chat_id=self.id, **params)

    def say(self, text, **more):
        while len(text) > 4000:  # длиннее Telegram не принимает
            cut = text.rfind('\n', 2000, 4000) + 1 or 4000
            self.call('sendMessage', text=text[:cut], reply_markup=KEYS)
            text = text[cut:]
        return self.call('sendMessage', text=text, **{'reply_markup': KEYS, **more})['message_id']

    def send(self, name, data, caption):
        self.call('sendDocument', files={'document': (name, data)}, wait=180, caption=caption[:1000], reply_markup=KEYS)

    def message(self, m):
        text = (m.get('text') or '').strip()
        if text in ('/start', '/help'):
            self.say(HELLO)
        elif text == RESET:
            self.clear()
            self.say('Забыл всё, что вы присылали, в чате это остаётся. Можно присылать новые документы.')
        elif text == GET:
            self.send_list()
        elif text == FILL:
            self.fill()
        elif text == LIST:
            self.to_list()
        elif text:
            if (self.docs or not self.fix(text)) and not self.correct(text, m.get('reply_to_message', {}).get('message_id')):
                if self.order and not self.docs and re.fullmatch(r'[^:\n]{1,60}:[^\n]*', text):
                    raise BotError('Не понял, что исправить. ' + FIX)
                if self.shown and not self.docs:
                    raise BotError('Не понял. Строка выше ждёт ответа: нажмите кнопку под ней или пришлите исправление, например «Номер: 15-А».')
                self.remark(text)
                self.say(f'Записал как уточнение к поручению. Когда всё пришлёте, нажмите «{FILL}».')
        else:
            if m.get('caption'):
                self.remark(m['caption'])
            self.take(m)

    def remark(self, text):
        self.docs.append({'name': f'Уточнение сотрудника {len(self.docs) + 1}', 'data': None, 'text': text, 'scan': False, 'folder': '', 'past': None})

    def take(self, m):
        f = m.get('document') or (m.get('photo') or [None])[-1]
        if not f:
            raise BotError('Это я прочитать не могу. Пришлите файл, фото или текст.')
        name = reader.file_name(f.get('file_name') or f'фото {len(self.docs) + 1}.jpg')
        if f.get('file_size', 0) > MAX_FILE:
            raise BotError(f'{name}: файл больше 20 МБ, Telegram не даёт мне его скачать. '
                           + ('Разделите архив на части или' if name.lower().endswith('.zip') else 'Уменьшите его или') + ' загрузите прямо в программу на компьютере компании.')
        try:
            files, bad = reader.unpack(name, self.tg.download(f['file_id']))
        except reader.ReadError as e:
            raise BotError(f'{name}: {e}') from e
        if len(files) > 3:
            self.say(f'Открыл архив, файлов: {len(files)}. Читаю их, сканы занимают больше времени.')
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
                          '', 'Прислали всё? Нажмите нужную кнопку внизу.'])
        group = m.get('media_group_id')
        if group and group == self.group:  # несколько файлов одним сообщением: один общий ответ
            self.call('editMessageText', message_id=self.note, text=text[:4000])
        else:
            self.group, self.note = group, self.say(text)

    def wait_text(self, text):
        return lambda ahead: self.say(f'Перед вами в очереди: {ahead}. Напишу, когда будет готово.' if ahead else text)

    def fill(self):
        if not self.docs:
            raise BotError('Сначала пришлите заявку, договор и выгрузку из 1С. Документы старше часа я забываю.')
        if not (model := self.app.engine.model()):
            raise BotError('На компьютере компании ещё не подключён ИИ.')
        docs, start = list(self.docs), time.time()
        with self.bot.line.place(self.wait_text('Заполняю поручение, обычно это минута или две.')):
            r = self.app.infer(model, docs, lambda *a: None, lambda: False)
        seconds, values = time.time() - start, {k: f['value'] for k, f in r['fields'].items()}
        self.order = {'id': uuid.uuid4().hex[:8], 'values': values, 'found': r['fields'], 'containers': r['containers'], 'signer': '', 'asked': ''}  # asked: что из него уже просили сделать
        full = sum(bool(v) for v in values.values())
        self.send_excel(r['remarks'], f'Черновик поручения. Заполнено {full} полей из {len(values)} за {max(1, round(seconds / 60))} мин. ' + r['reserve'])
        name = NAMES.get
        points = lambda status: '\n'.join(f'• {name(k)}: {f["value"][:150]}\n   {f["note"]}' for k, f in r['fields'].items() if f['status'] == status)
        missing = [name(k).lower() for k, f in r['fields'].items() if f['status'] == 'missing']
        self.docs = []
        past = f'Взял из прошлого раза, похожее {r["base"]}:' if r['base'] else 'Взял из прошлых поручений:'
        self.say('\n\n'.join(x for x in (*(f'{title}\n{text}' for title, text in (('Проверьте:', points('check')), ('Додумал сам:', points('thought')), (past, points('past'))) if text),
                                          'Не нашёл, впишите сами: ' + ', '.join(missing) + '.' if missing else '',
                                          'Замечания:\n' + '\n'.join('• ' + x for x in r['remarks']) if r['remarks'] else '',
                                          FIX + ' Документы я забыл, поля поручения помню ещё час.') if x), reply_markup=self.next(DRAFT if self.app.kontur.on else XML, RIGHT))
        if self.app.kontur.on:
            self.issue('k')

    def next(self, *titles):
        """Кнопки под сообщением: что сделать с последним поручением."""
        return {'inline_keyboard': [[{'text': t, 'callback_data': f'{CODE[t]}:{self.order["id"]}'}] for t in titles]}

    def send_excel(self, remarks, caption):
        number = re.sub(r'[^\w-]+', '_', self.order['values']['number'])
        self.send(f'Поручение {number}'.strip() + '.xlsx', output.excel(self.order['values'], self.order['containers'], remarks, self.order['found']), caption)

    def keep(self):
        """Человек посмотрел поручение: нажал под ним кнопку или исправил его. Поля запоминаются для похожих перевозок."""
        self.app.memory.add(self.order['id'], self.order['values'], {k: f['value'] for k, f in self.order['found'].items()})

    def issue(self, what):
        """Черновик в Контуре или файл для него."""
        o = self.order
        o['asked'] = what
        r = (self.app.xml if what == 'x' else lambda *a: self.app.draft(o, *a))(o['values'], o['containers'], o['signer'] or self.app.signer, self.app.transport)
        points = lambda x: '\n'.join('• ' + y for y in x)
        example = [x for x, sign in (('Номер поручения: 35', NAMES['number']), ('Подписывает: Иванов Иван Иванович', 'Кто подписывает')) if any(y.startswith(sign) for y in r['stop'])]
        lack = r['stop'] and 'Не хватает:\n' + points(r['stop']) + '\n\n' + ('Пришлите одним сообщением, например:\n' + '\n'.join(example) if example else FIX)
        other = 'Подписывает другой человек? Пришлите «Подписывает: Фамилия Имя Отчество».'
        if what == 'x' and lack:
            self.say(lack)
        elif what == 'x':
            self.send(r['name'] + '.xml', r['xml'], f'Поручение для Контура, подписывает {self.app.signer}.')
            self.say('Проверьте в файле:\n' + points(r['notes']) + f'\n\n{other}\n\nВ Контур.Логистике откройте «Новый документ», «Поручение экспедитору», '
                     '«За свою организацию» и нажмите «Загрузить XML». Проверьте все поля и только потом подписывайте.')
        else:
            number = o['values']['number'] and ' № ' + o['values']['number']
            self.say('\n\n'.join(x for x in (
                f'Черновик поручения{number} в Контуре обновлён.' if r['again'] else f'Черновик поручения{number} создан в Контуре, организация {r["org"]}.',
                lack and lack + '\n\nЯ обновлю черновик. Можно дописать и прямо в Контуре.', '' if r['again'] else 'Проверьте:\n' + points(r['notes']),
                f'Проверить и подписать: {kontur.WEB}, раздел «Черновики».', '' if lack or r['again'] else other) if x))

    def fix(self, text):
        """«Вес нетто, кг: 78000» исправляет последнее поручение. Возвращает False, если текст не об этом."""
        found = {}
        for line in filter(str.strip, text.split('\n')):
            head, colon, value = line.partition(':')
            key, value = colon and FIELD.get(squash(head)), value.strip()
            if not key or not self.order:
                return False
            found[key] = value if key == 'signer' or not value else check.normal(key, value)
            if found[key] is None:
                raise BotError(f'{NAMES[key]}: «{value[:80]}» не подходит, нужн{"а дата ДД.ММ.ГГГГ" if key in check.DATES else "о число"}.')
        o = self.order
        o['signer'] = found.pop('signer', o['signer'])
        o['values'].update(found)
        self.keep()
        if o['asked']:
            self.issue(o['asked'])
        else:
            self.say('Исправил. ' + FIX, reply_markup=self.next(DRAFT if self.app.kontur.on else XML, EXCEL, RIGHT))
        return True

    def send_list(self):
        book = self.app.contracts
        if not book.path:
            raise BotError('Файл «Список договоров» ещё не выбран в программе на компьютере компании.')
        book.reload()
        self.send(os.path.basename(book.path), spisok.load(book.path), f'Договоров в списке: {len(book.table.rows)}' if book.table else book.problem)

    def to_list(self):
        if not any(x['data'] and not x['past'] for x in self.docs):
            raise BotError('Сначала пришлите договор или лист согласования из 1С. Документы старше часа я забываю.')
        book = self.app.contracts
        if not book.path:
            raise BotError('Файл «Список договоров» ещё не выбран в программе на компьютере компании.')
        book.reload()
        if not book.table:
            raise BotError(book.problem)
        docs, self.docs, told, touched, bad = [x for x in self.docs if x['data'] and not x['past']], [], False, {}, []
        for x in sorted(docs, key=lambda x: dogovor.is_sheet(x['text'])):
            try:
                if dogovor.is_sheet(x['text']):
                    row = self.rows.add_sheet(x['name'], x['data'], x['text'])
                elif spisok.is_list(x['name'], x['data']):
                    raise BotError('это сам список договоров, его добавлять не нужно')
                elif not self.app.engine.model():
                    raise BotError('договор читает ИИ, а на компьютере компании он ещё не подключён')
                else:
                    with self.bot.line.place((lambda ahead: None) if told else self.wait_text('Читаю договор, обычно это меньше минуты.')):
                        told = True
                        row = self.rows.add_contract(x['name'], x['data'], x['text'], lambda *a: None, lambda: False)
                touched[row['id']] = row
            except (BotError, llm.AIError) as e:
                bad.append(f'{x["name"]}: {e}')
            except Exception as e:
                bad.append(f'{x["name"]}: внутренняя ошибка {type(e).__name__}')
        for row in touched.values():
            self.show(row)
        if bad:
            self.say('Не добавил:\n' + '\n'.join(bad))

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
            text += ['', *(f'⚠️ {e(t, 300)}' for t in (x['hint'], '' if row else x['match']) if t), 'Исправить: пришлите, например, «Номер: 15-А» или «Срок: до 31.12.2027».']
            text = '\n'.join(text)
            if len(text) < 4000:
                break
        other = 0 if row else x['row'] or x['near']
        keys = [[{'text': 'Дополнить строку в списке' if row else 'Записать в список', 'callback_data': f'w:{x["id"]}'}],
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
            key = next((k for k, rx in COLUMN if colon and k in titles and re.search(rx, squash(head))), None)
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
        what, id, *more = q['data'].split(':')
        if what in CODE.values():
            known = self.order and self.order['id'] == id
            self.tg.call('answerCallbackQuery', callback_query_id=q['id'], **({} if known else {'text': 'Это поручение я уже забыл. Пришлите документы ещё раз.', 'show_alert': True}))
            if known:
                self.keep()
                if what == 'm':
                    return self.say('Запомнил. В похожей перевозке подставлю стороны, договор, маршрут и коды сам.')
                if what != 'e':
                    return self.issue(what)
                self.send_excel(check.remarks(self.order['values'], self.order['containers']), 'Черновик поручения с вашими исправлениями.')
            return
        x = next((x for x in self.rows.items if x['id'] == int(id)), None)
        shown = self.shown.get(int(id))
        if not x or not shown or shown['message'] != q['message']['message_id']:
            return self.tg.call('answerCallbackQuery', callback_query_id=q['id'], text='Эта строка уже записана, исправлена ниже или забыта.', show_alert=True)
        self.tg.call('answerCallbackQuery', callback_query_id=q['id'])
        if what == 'r':
            return self.show(x, edit=True, row=int(more[0]))
        if what == 's':
            self.rows.skip(x['id'])
            del self.shown[x['id']]
            return self.close(shown, 'Не записано. Документы забыты.')
        values = {k: value for k, _, value, _, _ in self.rows.plan(x, shown['row'], shown['edits'])}
        try:
            last = self.rows.write(x['id'], shown['row'], values, shown['seen'], shown['force'])
        except spisok.ListError as e:
            if str(e).startswith('Пока вы проверяли'):  # список изменился, показывается заново
                self.show(x)
            raise
        del self.shown[x['id']]
        self.close(shown, f'✅ {"Добавлена" if last["new"] else "Дополнена"} строка № {last["no"]}: '
                          f'{last["partner"]}, {last["number"]}\nФайлы сохранены в папку «{os.path.basename(last["folder"])}».')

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
        self.asks, self.chats, self.problem, self.run, self.offset, self.tg = {}, {}, '', None, None, None
        self.line, self.reading = Line(), threading.Semaphore(2)

    def save(self):
        with open(os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w', encoding='utf-8') as f:  # токен виден только этому пользователю
            json.dump({'token': self.token, 'name': self.name, 'on': self.on, 'people': self.people}, f, ensure_ascii=False)

    def state(self):
        return {'on': self.on, 'token': bool(self.token), 'name': self.name, 'problem': self.problem, 'busy': sum(c.busy for c in list(self.chats.values())),
                'people': [{'id': k, 'name': v} for k, v in self.people.items()], 'asks': [{'id': k, 'name': v} for k, v in list(self.asks.items())]}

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

    def allow(self, id, name):
        self.people[id] = ' '.join((name or self.asks.get(id) or '').split())[:80] or f'Номер {id}'
        self.asks.pop(id, None)
        self.save()
        if self.tg:
            threading.Thread(target=self._greet, args=(self.tg, id), daemon=True).start()

    def join(self, people):
        """Люди с другого компьютера. Возвращает, сколько добавилось."""
        new = {int(k): str(v)[:80] for k, v in people.items() if int(k) not in self.people}
        self.people.update(new)
        self.save()
        return len(new)

    def _greet(self, tg, id):
        with contextlib.suppress(TelegramError):  # человек ещё не писал боту, тогда поздороваться нельзя
            tg.call('sendMessage', chat_id=id, text='Вам открыли доступ.\n\n' + HELLO, reply_markup=KEYS)

    def remove(self, id):
        self.people.pop(id, None)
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
                    self.problem, fails = '', 0
                except TelegramError as e:
                    if run is not self.run:
                        return
                    fails += 1
                    self.problem = self._explain(e, fails)
                    if e.code == 401:
                        self.on, self.run = False, None
                        return self.save()
                    time.sleep(min(3 * fails, 60))
                    continue
                for u in updates:
                    if run is not self.run:
                        return
                    with contextlib.suppress(KeyError, TypeError):  # незнакомый вид сообщения
                        self._update(tg, u)
                    self.offset = u['update_id'] + 1
                self._forget()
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

    def _forget(self):
        for id, c in list(self.chats.items()):
            if not c.busy and time.time() - c.used > FORGET_SECONDS:
                self.chats.pop(id, None)
                if c.docs or c.rows.items:
                    with contextlib.suppress(TelegramError):
                        c.say('Прошёл час, поэтому присланные документы я забыл. Если они ещё нужны, перешлите их сюда снова.')


def _keep_awake():
    """Пока бот включён, компьютер не засыпает сам. Ноутбук с закрытой крышкой всё равно уснёт."""
    if sys.platform == 'darwin':
        return subprocess.Popen(['/usr/bin/caffeinate', '-i', '-w', str(os.getpid())])
    if os.name == 'nt':
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)  # действует, пока жив этот поток
