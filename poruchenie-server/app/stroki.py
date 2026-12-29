"""Строки для «Списка договоров»: из документов собирается строка, человек её проверяет, программа записывает её и раскладывает файлы по папкам."""
import contextlib
import os
import threading
import time

import dogovor
import llm
import popravki
import reader
import shapka
import spisok
import zhurnal
from check import squash, to_date

CONTRACT, SHEET, OTHER = 'contract', 'sheet', 'other'
ALTS = ('number', 'date', 'title')  # эти поля в договоре и в листе согласования бывают разными


class Rows:
    """Строки, предложенные одному человеку. До записи его документы только в памяти."""

    def __init__(self, app, book=None):
        self.app, self.book, self.items, self.last, self.count = app, book or self, [], None, 0
        self.raw, self.texts_of = {}, {}  # {номер предложенной строки: [(имя, содержимое файла)]} и тексты этих файлов

    @property
    def ours(self):
        """Наши названия и то, о чём человек сказал: это не контрагент."""
        return ';'.join(filter(None, (self.app.company, popravki.never(self.app.memory.rows))))

    def add_sheet(self, name, data, text, one=False):
        found, people = dogovor.sheet(name, data, text, self.ours)
        found['sheet'] = {'value': '+', 'status': 'ok', 'note': 'программа положит лист в папку договора', 'line': ''}
        return self._propose(name, data, found, people, '', SHEET, text, one)

    def read_contract(self, name, text, progress, cancelled):
        return dogovor.contract(self.app.engine, self.app.engine.model(), name, text, self.app.company, progress, cancelled, popravki.never(self.app.memory.rows))

    def add_contract(self, name, data, text, progress, cancelled):
        return self.put_contract(name, data, text, *self.read_contract(name, text, progress, cancelled))

    def put_contract(self, name, data, text, found, hint, one=False):
        return self._propose(name, data, found, [], hint, OTHER if hint else CONTRACT, text, one)

    def gather(self, files, progress, cancelled, one=False):
        """Все документы сразу: сначала договоры, к ним листы согласования, потом приложения. files: [(имя, содержимое, текст)], one: человек сказал, что договор один.
        Возвращает (предложенные строки, [(имя, почему не вышло)])."""
        read, bad, touched = [], [], {}
        for name, data, text in files:
            try:
                if dogovor.is_sheet(text):
                    read.append((1, name, data, text, None))
                elif not self.app.engine.model():
                    raise llm.AIError('договор читает ИИ, а на компьютере компании он ещё не подключён')
                else:
                    found, hint = self.read_contract(name, text, progress, cancelled)
                    read.append((2 if hint else 0, name, data, text, (found, hint)))
            except llm.AIError as e:
                bad.append((name, str(e)))
            except Exception as e:
                zhurnal.fault('список договоров, чтение')
                bad.append((name, f'внутренняя ошибка {type(e).__name__}'))
        for kind, name, data, text, got in sorted(read, key=lambda x: x[0]):
            try:
                x = self.add_sheet(name, data, text, one) if kind == 1 else self.put_contract(name, data, text, *got, one)
                touched[x['id']] = x
            except Exception as e:
                zhurnal.fault('список договоров, строка')
                bad.append((name, f'внутренняя ошибка {type(e).__name__}'))
        for x in list(touched.values()):  # приложение или счёт без контрагента строкой быть не может
            if x['kinds'] == [OTHER] and not x['found']['partner']['value']:
                bad.append((x['files'][0], 'не похоже на договор, строку из него не делаю'))
                self.skip(x['id'])
                del touched[x['id']]
        return list(touched.values()), bad

    def _fits(self, x, found, kind, text):
        """Насколько документ подходит к уже собранной строке: 0 это другой договор, 3 точно тот же."""
        a, b = ({k: f[k]['value'] for k in ('partner', 'number', 'date')} for f in (x['found'], found))
        if spisok.same_contract(a, b):
            return 3
        if kind in x['kinds'] and kind != OTHER or kind == CONTRACT and SHEET not in x['kinds']:
            return 0  # два договора или два листа с разными реквизитами
        na, nb = spisok.number_key(a['number']), spisok.number_key(b['number'])
        if na and nb and na != nb:
            return 0
        if not a['partner'] or not b['partner']:
            return 1
        inside = lambda name, texts: bool(spisok.words(name)) and any(all(w in squash(t) for w in spisok.words(name)) for t in texts)
        return 2 if spisok.similar(a['partner'], b['partner']) or inside(b['partner'], self.texts_of.get(x['id'], ())) or inside(a['partner'], [text]) else 0

    def _propose(self, name, data, found, people, hint, kind, text='', one=False):
        """Договор, его лист согласования и приложения сводятся в одну строку. one: человек сказал, что договор один."""
        with self.app.lock:
            fits = sorted(((self._fits(x, found, kind, text), x['id']) for x in self.items), reverse=True)
            best = [id for n, id in fits if n and n == fits[0][0]]
            if one and self.items:
                best = [self.items[-1]['id']]
            if len(best) == 1:
                x = next(x for x in self.items if x['id'] == best[0])
                self._merge(x, found, kind, text)
                x['files'].append(name)
                x['kinds'].append(kind)
                x['people'], x['hint'] = people or x['people'], '' if CONTRACT in x['kinds'] or SHEET in x['kinds'] else hint or x['hint']
            else:
                self.count += 1
                x = {'id': self.count, 'files': [name], 'kinds': [kind], 'found': found, 'people': people, 'hint': hint, 'alts': {}}
                self.items.append(x)
            if kind != OTHER:
                for k in ALTS:
                    x['alts'].setdefault(k, {})[kind] = found[k]['value']
            popravki.apply(self.app.memory.rows, x['found'])
            self.texts_of.setdefault(x['id'], []).append(text)
            self.raw.setdefault(x['id'], []).append((name, data))
            self.match(x)
        return x

    def _merge(self, x, found, kind, text):
        """О самом договоре точнее говорит договор, о согласовании лист из 1С, приложение только дополняет пустое."""
        known = x['found']
        if kind == OTHER or kind == CONTRACT and x['kinds'] == [OTHER]:
            top, low_ = (known, found) if kind == OTHER else (found, known)
            x['found'] = {k: top[k] if top.get(k, {}).get('value') else low_.get(k) or top[k] for k in {**top, **low_}}
            return
        first, second = (found, known) if kind == SHEET else (known, found)
        texts = [text] if kind == CONTRACT else self.texts_of.get(x['id'], [])
        for k in {**first, **second}:
            a, b = (second, first) if k in dogovor.AI_FIELDS else (first, second)
            if a.get(k) and b.get(k) and k in dogovor.AI_FIELDS:
                va, vb = a[k]['value'], b[k]['value']
                if k == 'partner' and (dogovor.better(vb, va) or va and vb and a[k]['status'] == 'check' and b[k]['status'] == 'ok' and not spisok.similar(va, vb)):
                    a, b = b, a
                elif k == 'number' and not spisok.number_key(va) and spisok.number_key(vb):
                    a, b = b, a
                elif k in ALTS and va and vb and squash(va) != squash(vb):
                    want = popravki.source(self.app.memory.rows, k)
                    if want == SHEET:
                        a, b = b, a
                    if k == 'date':
                        a = {**a, k: {**a[k], 'status': 'check', 'note': f'в {"договоре" if want == SHEET else "листе согласования"} стоит {b[k]["value"]}, сверьте'}}
            known[k] = a[k] if a.get(k, {}).get('value') else b.get(k) or a[k]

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
        offered = {k: v for k, _, v, _, _ in self.plan(x, row, {})}
        was = self.app.memory.filed(self.book.table.rows.get(row, {})) if row else None

        def fresh(table):
            if row and table.rows.get(row) != seen:
                raise spisok.ListError('Пока вы проверяли, эту строку в списке кто-то изменил. Показаны свежие данные, проверьте ещё раз.')
            if not row and not force and (hit := spisok.match(table, values)[0]):
                raise spisok.ListError(f'Пока вы проверяли, этот договор уже появился в списке, строка № {spisok.label(table, hit)}. Проверьте ещё раз.')
            saved.append(spisok.keep(self.book.folder, {**table.rows.get(row, {}), **{k: v for k, v in values.items() if v}}, self.raw[id], (was or {}).get('folder', '')))
        try:
            target, copy = spisok.save(self.book.path, row, values, fresh)
        finally:
            self.book.reload()
        with self.app.lock:
            self.items.remove(x)
            del self.raw[id]
            self.texts_of.pop(id, None)
            self.last = {'row': target, 'no': spisok.label(self.book.table, target) if self.book.table else target, 'new': not row, 'partner': values.get('partner', ''), 'number': values.get('number', ''),
                         'copy': copy, 'folder': saved[0]}
        self.app.memory.file(self.book.table.rows.get(target, values) if self.book.table else values, saved[0], x['alts'], was)
        self.last['lessons'] = self.app.memory.lesson({k: offered.get(k, '') for k in values}, values, self.book.table, x['alts'])
        return self.last

    def skip(self, id):
        with self.app.lock:
            self.items = [x for x in self.items if x['id'] != id]
            self.raw.pop(id, None)
            self.texts_of.pop(id, None)

    def folder_of(self, row):
        """Папка с файлами этой строки или ''"""
        was = self.app.memory.filed(row)
        path = was['folder'] if was and os.path.isdir(was['folder']) else self.book.folder and spisok.folder(self.book.folder, row)
        return path if path and os.path.isdir(path) else ''

    def files_of(self, row):
        out, path = [], self.folder_of(row)
        for name in sorted(os.listdir(path))[:20] if path else ():
            with contextlib.suppress(OSError):
                if not name.startswith(('.', '~$')) and not name.endswith('.part'):
                    with open(os.path.join(path, name), 'rb') as f:
                        out.append((name, f.read()))
        return out

    def complete(self, label, files, progress, cancelled):
        """Дополняет записанную строку по документам: заполняет пустое и исправляет то, что точно неверно. Возвращает ({столбец: (было, стало)}, [(имя, почему не прочитан)], был ли лист согласования)."""
        aside, bad = Rows(self.app, self.book), []
        docs = []
        for name, data in files:
            try:
                doc = self.app.read(name, data)
                docs.append((name, data, doc.get('raw', doc['text'])))
            except reader.ReadError as e:
                bad.append((name, str(e)))
        got, more = aside.gather(docs, progress, cancelled, True)
        if not got:
            return {}, bad + more, False
        found, row = got[0]['found'], self.book.row_of(label)
        old = self.book.table.rows[row]
        day = to_date(old.get('date', ''))
        wrong = {k for k, bad_ in (('partner', old.get('partner') and shapka.ours(old['partner'], self.ours)), ('date', day and day.year < dogovor.OLDEST)) if bad_}
        new = {k: found[k]['value'] for k in self.book.table.titles if k in found and found[k]['value'] and (not old.get(k) or k in wrong or k == 'number' and not spisok.number_key(old[k]) or k == 'status' and found[k]['value'] != old[k])}
        new = {k: v for k, v in new.items() if v != old.get(k)}
        if self.book.folder:
            spisok.keep(self.book.folder, {**old, **new}, files, self.folder_of(old))
        if new:
            self.book.set(label, new, got[0]['alts'])
        return {k: (old.get(k, ''), v) for k, v in new.items()}, bad + more, SHEET in got[0]['kinds']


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

    def row_of(self, label):
        """Строка файла по её номеру «№ п/п»"""
        rows = [r for r in self.table.rows if str(spisok.label(self.table, r)) == str(label)] if self.table else []
        if len(rows) != 1:
            raise spisok.ListError(f'Строк с номером {label} в списке несколько, непонятно какая.' if rows else f'Строки № {label} в списке нет.')
        return rows[0]

    def set(self, label, values, alts=None):
        """Меняет записанную строку"""
        row = self.row_of(label)
        old, folder = dict(self.table.rows[row]), self.folder_of(self.table.rows[row])
        was = self.app.memory.filed(old)

        def fresh(table):
            if table.rows.get(row) != old:
                raise spisok.ListError('Пока я исправлял, список изменил кто-то другой. Повторите, пожалуйста.')
        try:
            spisok.save(self.path, row, values, fresh)
        finally:
            self.reload()
        if folder:
            self.app.memory.file({**old, **values}, folder, alts or (was or {}).get('alts'), was)

    def drop(self, label):
        """Удаляет строку. Файлы договора остаются в его папке."""
        row = self.row_of(label)
        old = self.table.rows[row]

        def make(data):
            if spisok.Table(data).rows.get(row) != old:
                raise spisok.ListError('Пока я исправлял, список изменил кто-то другой. Повторите, пожалуйста.')
            return spisok.cut(data, row), row
        try:
            spisok.change(self.path, make)
        finally:
            self.reload()
        return old

    def replace(self, data, seen):
        """Ставит другой файл вместо списка. seen: содержимое, которое человек видел последним."""
        new = spisok.Table(data)

        def make(old):
            if old != seen:
                raise spisok.ListError('Пока вы смотрели, список изменился. Пришлите файл ещё раз, я сравню заново.')
            return data, new
        try:
            spisok.change(self.path, make)
        finally:
            self.reload()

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
