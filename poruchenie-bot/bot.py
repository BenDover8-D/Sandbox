"""Telegram-бот: принимает документы, возвращает заполненное поручение экспедитору."""
import json
import os
import re
import sys
import time

import httpx

import ai
import order
import reader

HERE = os.path.dirname(os.path.abspath(__file__))
FILL, RESET, DEMO = 'Заполнить поручение', 'Начать заново', 'Показать пример'
KEYBOARD = {'keyboard': [[{'text': FILL}], [{'text': DEMO}, {'text': RESET}]], 'resize_keyboard': True}
MAX_FILE = 20 * 1024 * 1024  # больше Telegram ботам не отдаёт
MAX_DOCS = 20
KEEP_SECONDS = 2 * 60 * 60
HELLO = ('Я заполняю поручение экспедитору по документам.\n\n'
         f'Пришлите заявку, договор и данные из 1С (PDF, Word, Excel или фото), затем нажмите «{FILL}».\n\n'
         f'Чтобы увидеть, как это работает, нажмите «{DEMO}»: документы в примере вымышленные.')


def log(text):
    """Журнал запуска на GitHub открыт всем: сюда нельзя писать имена, тексты и названия файлов."""
    print(time.strftime('%H:%M:%S'), text, flush=True)


class Telegram:
    def __init__(self, token):
        self.token, self.http = token, httpx.Client(timeout=90)

    def call(self, method, files=None, **params):
        url = f'https://api.telegram.org/bot{self.token}/{method}'
        for attempt in range(3):
            r = self.http.post(url, data=params, files=files) if files else self.http.post(url, json=params)
            data = r.json()
            if data.get('ok'):
                return data['result']
            if r.status_code != 429 or attempt == 2:
                raise RuntimeError(f'Telegram {method}: {r.status_code}')
            time.sleep(min(data.get('parameters', {}).get('retry_after', 3), 30))

    def download(self, file_id):
        path = self.call('getFile', file_id=file_id)['file_path']
        r = self.http.get(f'https://api.telegram.org/file/bot{self.token}/{path}')
        r.raise_for_status()
        return r.content


class Bot:
    def __init__(self, tg, allowed):
        self.tg, self.allowed, self.chats = tg, allowed, {}

    def say(self, chat, text):
        for i in range(0, len(text), 4000):
            self.tg.call('sendMessage', chat_id=chat, text=text[i:i + 4000], reply_markup=KEYBOARD)

    def send_file(self, chat, name, data):
        self.tg.call('sendDocument', files={'document': (name, data)}, chat_id=str(chat))

    def forget_old(self):
        for chat in [c for c, s in self.chats.items() if time.time() - s['used'] > KEEP_SECONDS]:
            del self.chats[chat]

    def handle(self, msg):
        chat, user = msg['chat'], msg.get('from', {}).get('id')
        if chat['type'] != 'private':
            return
        chat, text = chat['id'], (msg.get('text') or '').strip()
        if text in ('/start', '/help'):
            hello = HELLO
            if user not in self.allowed:
                hello += f'\n\nСвои документы пока присылать нельзя: вас нет в списке сотрудников. Ваш номер для списка: {user}'
            elif not ai.connected():
                hello += '\n\nИИ ещё не подключён, пока работает только пример.'
            return self.say(chat, hello)
        if text in (DEMO, '/primer'):
            return self.demo(chat)
        if user not in self.allowed:
            return self.say(chat, f'Вас нет в списке сотрудников. Ваш номер для списка: {user}')
        if text in (RESET, '/zanovo'):
            self.chats.pop(chat, None)
            return self.say(chat, 'Документы удалил из своей памяти. Можно присылать новые. В самой переписке файлы остаются.')
        if not ai.connected():
            return self.say(chat, f'ИИ ещё не подключён. Пока можно посмотреть «{DEMO}».')
        state = self.chats.setdefault(chat, {'docs': [], 'used': 0})
        state['used'] = time.time()
        if text in (FILL, '/zapolnit'):
            return self.fill(chat, state['docs'])
        if text:
            state['docs'].append((f'Уточнение сотрудника {len(state["docs"]) + 1}', text))
            return self.say(chat, f'Записал. Когда всё пришлёте, нажмите «{FILL}».')
        self.take_file(chat, state['docs'], msg)

    def take_file(self, chat, docs, msg):
        if 'document' in msg:
            f = msg['document']
            name = re.sub(r'[<>"\r\n]', '', f.get('file_name') or 'файл')
        elif 'photo' in msg:
            f = msg['photo'][-1]
            name = f'фото {len(docs) + 1}.jpg'
        else:
            return self.say(chat, 'Это я прочитать не могу. Пришлите файл, фото или текст.')
        if f.get('file_size', 0) > MAX_FILE:
            return self.say(chat, f'{name}: файл больше 20 МБ, Telegram не даёт мне его скачать.')
        if len(docs) >= MAX_DOCS:
            return self.say(chat, f'Уже {MAX_DOCS} документов, больше не поместится. Нажмите «{FILL}» или «{RESET}».')
        try:
            text = reader.read(name, self.tg.download(f['file_id']))
        except reader.ReadError as e:
            return self.say(chat, f'{name}: {e}')
        while any(n == name for n, _ in docs):
            name = '(ещё один) ' + name
        docs.append((name, text))
        self.say(chat, f'Прочитал: {name}. Всего документов: {len(docs)}.\nЕщё что-нибудь или «{FILL}»?')

    def fill(self, chat, docs):
        if not docs:
            return self.say(chat, 'Сначала пришлите документы.')
        self.say(chat, 'Заполняю, это займёт минуту или две.')
        try:
            answer = ai.extract(docs)
        except ai.AIError as e:
            return self.say(chat, str(e))
        self.result(chat, answer, docs)

    def result(self, chat, answer, docs):
        xlsx, pdf, text = order.build(answer, docs)
        self.send_file(chat, 'Поручение.pdf', pdf)
        self.send_file(chat, 'Поручение.xlsx', xlsx)
        self.say(chat, text)

    def demo(self, chat):
        folder, docs = os.path.join(HERE, 'primer'), []
        self.say(chat, 'Пример на вымышленных документах. Вот что «прислал сотрудник»:')
        for name in sorted(os.listdir(folder)):
            if name.endswith('.json'):
                continue
            with open(os.path.join(folder, name), 'rb') as f:
                data = f.read()
            docs.append((name, reader.read(name, data)))
            self.send_file(chat, name, data)
        with open(os.path.join(folder, 'otvet.json'), encoding='utf-8') as f:
            answer = ai.parse(f.read())
        self.say(chat, 'А вот что возвращает бот. В примере ответ ИИ подготовлен заранее, а проверки и файл настоящие.')
        self.result(chat, answer, docs)

    def run(self, seconds):
        stop, offset, fails = time.time() + seconds, None, 0
        while time.time() < stop:
            try:
                updates = self.tg.call('getUpdates', timeout=50, allowed_updates=['message'], **({'offset': offset} if offset else {}))
                fails = 0
            except (httpx.HTTPError, RuntimeError, json.JSONDecodeError) as e:
                fails += 1
                log(f'нет связи с Telegram: {type(e).__name__}')
                if fails > 20:
                    raise SystemExit('Telegram недоступен слишком долго')
                time.sleep(min(5 * fails, 60))
                continue
            for u in updates:
                offset = u['update_id'] + 1
                if 'message' not in u:
                    continue
                try:
                    self.handle(u['message'])
                    log('сообщение обработано')
                except Exception as e:  # один плохой файл не должен останавливать бота
                    log(f'ошибка: {type(e).__name__}')
                    try:
                        self.say(u['message']['chat']['id'], 'Не получилось, у меня ошибка. Попробуйте ещё раз через минуту.')
                    except Exception as e2:
                        log(f'не смог ответить: {type(e2).__name__}')
            self.forget_old()
        if offset:  # подтвердить последние сообщения, чтобы не отвечать на них при следующем запуске
            self.tg.call('getUpdates', offset=offset, timeout=0)


def main():
    token = os.environ.get('TELEGRAM_BOT_TOKEN', '').strip()
    if not token:
        sys.exit('Не задан TELEGRAM_BOT_TOKEN')
    allowed = {int(x) for x in re.findall(r'\d+', os.environ.get('ALLOWED_USERS', ''))}
    minutes = int(os.environ.get('RUN_MINUTES') or 120)
    tg = Telegram(token)
    try:
        tg.call('getMe')
    except Exception as e:
        sys.exit(f'Telegram не принял токен или недоступен: {type(e).__name__}')
    log(f'бот работает, остановится через {minutes} мин; ИИ {"подключён" if ai.connected() else "не подключён"}')
    # Только количество: сами номера в открытый журнал не пишем.
    odd = sum(not 6 <= len(str(i)) <= 12 for i in allowed)
    started = 0
    for i in allowed:
        try:
            tg.call('getChat', chat_id=i)
            started += 1
        except Exception:
            pass  # человек ещё не нажал «Старт»
    log(f'в списке: {len(allowed)}, странной длины: {odd}, уже нажали «Старт»: {started}')
    if '--check' in sys.argv:
        return
    Bot(tg, allowed).run(minutes * 60)
    log('время вышло, бот остановлен')


if __name__ == '__main__':
    main()
