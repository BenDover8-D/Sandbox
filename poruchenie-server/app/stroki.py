"""Строки для «Списка договоров»: из документов собирается строка, человек её проверяет, программа записывает её и раскладывает файлы по папкам."""
import os
import threading
import time

import dogovor
import llm
import reader
import spisok
import zhurnal


class Rows:
    """Строки, предложенные одному человеку. До записи его документы только в памяти."""

    def __init__(self, app, book=None):
        self.app, self.book, self.items, self.last, self.count = app, book or self, [], None, 0
        self.raw = {}  # {номер предложенной строки: [(имя, содержимое файла)]}

    def add_sheet(self, name, data, text):
        found, people = dogovor.sheet(name, data, text, self.app.company)
        found['sheet'] = {'value': '+', 'status': 'ok', 'note': 'программа положит лист в папку договора', 'line': ''}
        return self._propose(name, data, found, people, '', True)

    def add_contract(self, name, data, text, progress, cancelled):
        found, hint = dogovor.contract(self.app.engine, self.app.engine.model(), name, text, self.app.company, progress, cancelled)
        return self._propose(name, data, found, [], hint, False)

    def _propose(self, name, data, found, people, hint, is_sheet):
        """Договор и его лист согласования сводятся в одну строку."""
        values = {k: found[k]['value'] for k in ('partner', 'number', 'date')}
        with self.app.lock:
            for x in self.items:
                if spisok.same_contract({k: x['found'][k]['value'] for k in values}, values):
                    first, second = (found, x['found']) if is_sheet else (x['found'], found)  # о самом договоре точнее говорит договор
                    for k in {**first, **second}:
                        a, b = (second, first) if k in dogovor.AI_FIELDS else (first, second)
                        if k == 'partner' and dogovor.better(b[k]['value'], a[k]['value']):
                            a, b = b, a
                        x['found'][k] = a[k] if a.get(k, {}).get('value') else b.get(k) or a[k]
                    x['files'].append(name)
                    x['people'], x['hint'] = people or x['people'], hint or x['hint']
                    break
            else:
                self.count += 1
                x = {'id': self.count, 'files': [name], 'found': found, 'people': people, 'hint': hint}
                self.items.append(x)
            self.raw.setdefault(x['id'], []).append((name, data))
            self.match(x)
        return x

    def match(self, x):
        """Ищет в списке строку этого договора."""
        values = {k: x['found'][k]['value'] for k in ('partner', 'number', 'date')}
        x['row'], x['match'], x['near'] = spisok.match(self.book.table, values) if self.book.table else (0, '', 0)

    def plan(self, x, row, edits):
        """[(код, заголовок, что будет записано, отметка, пояснение)]. Уже записанное в списке не затирается, кроме статуса и названия иероглифами."""
        out, old = [], self.book.table.rows.get(row, {})
        for k, title in self.book.table.titles.items():
            if k == 'no':
                continue
            f, was = x['found'].get(k) or {'value': '', 'status': 'missing', 'note': ''}, old.get(k, '')
            value, mark, note = f['value'], f['status'], f['note']
            if was and not (value and (k == 'status' or k == 'partner' and dogovor.better(value, was))):
                mark, note = ('kept', '') if value in ('', was) else ('check', f'в списке уже записано другое, в документе: «{value}»')
                value = was
            elif was and was != value:
                note = f'сейчас в списке: «{was}»' + (f', {note}' if note else '')
            if k in edits:
                value, mark, note = edits[k], 'edited', ''
            out.append((k, title, value, mark, note))
        return out

    def write(self, id, row, values, seen, force):
        x, saved = next(x for x in self.items if x['id'] == id), []

        def fresh(table):
            if row and table.rows.get(row) != seen:
                raise spisok.ListError('Пока вы проверяли, эту строку в списке кто-то изменил. Показаны свежие данные, проверьте ещё раз.')
            if not row and not force and (hit := spisok.match(table, values)[0]):
                raise spisok.ListError(f'Пока вы проверяли, этот договор уже появился в списке, строка № {spisok.label(table, hit)}. Проверьте ещё раз.')
            saved.append(spisok.keep(self.book.folder, {**table.rows.get(row, {}), **{k: v for k, v in values.items() if v}}, self.raw[id]))
        try:
            target, copy = spisok.save(self.book.path, row, values, fresh)
        finally:
            self.book.reload()
        with self.app.lock:
            self.items.remove(x)
            del self.raw[id]
            self.last = {'row': target, 'no': spisok.label(self.book.table, target) if self.book.table else target, 'new': not row, 'partner': values.get('partner', ''), 'number': values.get('number', ''),
                         'copy': copy, 'folder': saved[0]}
        return self.last

    def skip(self, id):
        with self.app.lock:
            self.items = [x for x in self.items if x['id'] != id]
            self.raw.pop(id, None)


class Contracts(Rows):
    """Вкладка «Список договоров»: где лежит файл списка и папка с договорами, очередь документов и строки на проверке."""

    def __init__(self, app, path, chosen):
        super().__init__(app)
        self.path, self.chosen, self.table, self.problem = path, chosen, None, ''
        self.jobs, self.now, self.failed, self.cancel, self.texts = [], None, [], False, {}  # texts: прочитанные сохранённые договоры, чтобы не распознавать их каждый раз
        if path:
            threading.Thread(target=self.reload, daemon=True).start()  # сетевая папка может отвечать долго

    @property
    def folder(self):
        return self.chosen or self.path and os.path.join(os.path.dirname(self.path), 'Договоры')

    def saved(self, partner, number=''):
        """Тексты сохранённых договоров с этой компанией: [(имя, текст)]. Листы согласования и нечитаемые файлы пропускаются."""
        out = []
        for folder in spisok.saved(self.folder, partner, number):
            for name in sorted(os.listdir(folder))[:10]:
                path = os.path.join(folder, name)
                try:
                    now = os.path.getmtime(path), os.path.getsize(path)
                    if self.texts.get(path, (None,))[0] != now:
                        with open(path, 'rb') as f:
                            self.texts[path] = now, reader.read(name, f.read())[0]
                except (OSError, reader.ReadError):
                    self.texts[path] = None, ''
                if (text := self.texts[path][1]) and not dogovor.is_sheet(text):
                    out.append((f'{os.path.basename(folder)}: {name}', text))
        return out

    def set_folder(self, path):
        path = os.path.abspath(os.path.expanduser(path.strip().strip('"')))
        if not os.path.isdir(path):
            raise spisok.ListError(f'Такой папки нет: {path}')
        self.chosen = path
        self.app.save_settings()

    def state(self):
        t = self.table
        return {'path': self.path, 'folder': self.folder, 'problem': self.problem, 'titles': t and t.titles, 'rows': t.rows if t else {},
                'next_no': t and t.next_no, 'waiting': [x['name'] for x in self.jobs], 'now': self.now, 'failed': self.failed,
                'items': self.items, 'last': self.last, 'statuses': list(dict.fromkeys(dogovor.STATUS.values()))}

    def reload(self):
        try:
            self.table, self.problem = spisok.Table(spisok.load(self.path)), ''
        except spisok.ListError as e:
            self.table, self.problem = None, str(e)
        with self.app.lock:
            for x in self.items:
                self.match(x)

    def set_path(self, path):
        path = os.path.abspath(os.path.expanduser(path.strip().strip('"')))
        spisok.Table(spisok.load(path))
        self.path = path
        self.app.save_settings()
        self.reload()

    def add(self, name, data):
        text, _ = reader.read(name, data)
        if dogovor.is_sheet(text):
            return self.add_sheet(name, data, text)
        if spisok.is_list(name, data):
            raise reader.ReadError('это сам список договоров. Укажите его выше кнопкой «Выбрать файл».')
        if not self.app.engine.model():
            raise reader.ReadError('договор читает ИИ, а он ещё не подключён.')
        with self.app.lock:
            self.jobs.append({'name': name, 'text': text, 'data': data})
            if not self.now:
                self.now = {'name': name, 'stage': 'Запускаю ИИ', 'part': 0, 'started': time.time()}
                threading.Thread(target=self._work, daemon=True).start()

    def _work(self):
        while True:
            with self.app.lock:
                if not self.jobs:
                    self.now = None
                    return
                job, self.cancel = self.jobs.pop(0), False
                self.now = {'name': job['name'], 'stage': 'Запускаю ИИ', 'part': 0, 'started': time.time()}
            try:
                self.add_contract(job['name'], job['data'], job['text'], lambda stage, part: self.now.update(stage=stage, part=round(part, 3)), lambda: self.cancel)
            except llm.AIError as e:
                self.failed.append({'name': job['name'], 'error': str(e)})
            except Exception as e:
                zhurnal.fault('список договоров')
                self.failed.append({'name': job['name'], 'error': f'внутренняя ошибка {type(e).__name__}, попробуйте ещё раз.'})
