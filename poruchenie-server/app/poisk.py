"""Поиск документов по содержанию в папках, которые выбрал человек: share, share_moscow и любых других. Название файла может ни о чём не говорить.
Файлы только читаются. Что в них написано, хранится рядом с настройками в poisk.sqlite: это рабочая копия текста, она удаляется вместе с программой."""
import calendar
import ctypes
import datetime
import json
import math
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
import zlib

import chtenie
import kitai
import llm
import slova
import spisok
from reader import MAIL, SUPPORTED, ReadError

KINDS = {  # вид документа: как он назван в самом документе (в начале) и как его называют в просьбе
    'счёт-фактура': r'сч[её]т[аеуы]?[ -]*фактур|сч\.?[ -]*ф\b|\bсф\b',
    'УПД': r'универсальн\w+ передаточн|\bупд\b',
    'акт сверки': r'акт\w*\s+(?:взаимо)?сверк|\bсверк[аиуе]\b',
    'акт': r'\bакт(?:а|у|ом|е|ы|ов|ик)?\b|certificate of (?:completion|acceptance)',
    'платёжное поручение': r'плат[её]жн\w+ поручен|\bплат[её]ж\w*|\bпп\b|(?<!на )\bоплат[аыуе]\b',
    'поручение экспедитору': r'поручени\w+ экспедитор',
    'дополнительное соглашение': r'доп\w*\.?\s*соглашени|\bдопник\w*',
    'приложение': r'приложени[еяюй]\b|спецификаци',
    'инвойс': r'инвойс|commercial invoice|proforma|проформ|\binvoice\b',
    'упаковочный лист': r'упаковочн\w+ лист|packing list|\bпакинг',
    'накладная': r'накладн|\bтн\b|\bттн\b|торг-?12|\bcmr\b|\bсмгс\b|коносамент|bill of lading|waybill',
    'декларация': r'деклараци|\bгтд\b|\bдт\b',
    'доверенность': r'доверенност',
    'лист согласования': r'лист\w* согласовани',
    'заявка': r'заявк|transport order|\border\b',
    'счёт': r'\bсч[её]т(?:а|у|ом|е|ов|ик\w*)?\b(?: на оплату)?|\bсчет-договор',
    'договор': r'договор|\bдог\b\.?|контракт|contract|agreement',
    'письмо': r'\bписьм[оаеу]\b|^\s*(?:от|кому|from|to|тема|subject):',
    'справка': r'справк',
}
KIND = {k: re.compile(v, re.I | re.M) for k, v in KINDS.items()}
ASK = re.compile('|'.join(f'(?:{v})\\w*' for v in KINDS.values()), re.I)
FAMILY = [{'счёт', 'счёт-фактура', 'УПД', 'инвойс'}, {'акт', 'УПД'}, {'договор', 'дополнительное соглашение', 'приложение'}, {'заявка', 'поручение экспедитору'}]
SKIP = re.compile(r'^(?:~\$|\.|thumbs\.db$|desktop\.ini$)|\.(?:tmp|part|lnk|url|exe|dll|msi|iso|mp4|avi|mp3)$', re.I)
SKIP_DIRS = re.compile(r'^(?:\$recycle\.bin|system volume information|\.|node_modules$|windows$|program files)', re.I)
HEAD = 1500
MOST = 100  # столько документов показывается, если просят список
PARTY = re.compile(r'(?:\b(?:ООО|О\.О\.О\.|АО|ОАО|ПАО|ЗАО|ТОО|ИП|LLC|LLP|JSC|обществ\w+ с ограниченной ответственностью|акционерн\w+ обществ\w+|индивидуальн\w+ предпринимател\w+)\s*[«"“][^»"”\n]{2,80}[»"”]?'
                   r'|\b(?:ИП|IE|индивидуальн\w+ предпринимател\w+)\s+[А-ЯЁA-Z][\w.-]+(?:\s+[А-ЯЁA-Z][\w.]*){0,2}|(?:[A-Z][\w.&-]*,?\s+){1,7}(?:Co\b|Ltd|LLC|LLP|JSC|Inc|GmbH|Corp|Limited))')  # названия компаний в документе важнее остальных слов
WORDS = 1  # растёт, когда меняется то, как из текста получаются слова
NAMED, READ, SCAN, BAD = 0, 1, 2, 3  # известно только название; прочитан; скан ждёт распознавания; не читается


TITLE = re.compile('|'.join(f'(?P<t{i}>{v})' for i, v in enumerate(v for v in {  # заголовок документа; порядок важен: «счёт-фактура» раньше «счёта»
    'счёт-фактура': r'(?:сч[её]т[ -]*фактур[аы]|корректировочн\w+ сч[её]т[ -]*фактур\w*)(?=\s*(?:№|n\b|от\b|$))',
    'УПД': r'универсальн\w+ передаточн\w+ документ|упд\b',
    'акт сверки': r'акт\s+(?:взаимо)?сверки',
    'акт': r'акт\b(?!\s+сверки)|certificate of (?:completion|acceptance)',
    'платёжное поручение': r'плат[её]жн\w+ поручение|payment order',
    'поручение экспедитору': r'поручение экспедитору',
    'дополнительное соглашение': r'дополнительное\s+соглашение|supplementary agreement|addendum',
    'приложение': r'приложение\s*(?:№|n\b|\d)|спецификация',
    'инвойс': r'инвойс|(?:commercial |proforma |pro forma )?invoice',
    'упаковочный лист': r'упаковочный лист|packing list',
    'накладная': r'(?:товар\w+|транспортн\w+|железнодорожн\w+|международн\w+|расходн\w+|приходн\w+|авто\w+)[\w\s-]*накладная|накладная|коносамент|bill of lading|waybill|cmr\b|смгс\b',
    'декларация': r'декларация',
    'доверенность': r'доверенность',
    'лист согласования': r'лист согласования',
    'заявка': r'заявка|transport order',
    'счёт': r'сч[её]т(?:-договор| на оплату)?(?=\s*(?:№|n\b|на\b|от\b|$))',
    'договор': r'(?:договор|контракт|contract|agreement)\b',
    'письмо': r'(?:от|from|тема|subject|кому|to):',
    'справка': r'справка',
}.values())), re.I)


def inside(path, root):
    return os.path.normcase(path).startswith(os.path.normcase(root.rstrip(os.sep) + os.sep))


def allowed(path):
    """Можно ли этому человеку открыть файл сейчас: доступ к папке могли закрыть уже после чтения. Пропавшая сеть это не запрет."""
    try:
        with open(path, 'rb'):
            return True
    except PermissionError:
        return False
    except OSError:
        return True


def kind_of(name, text):
    """Вид документа по его заголовку: строке в начале, которая с него начинается. Если заголовка нет, по названию файла."""
    for line in text[:HEAD].split('\n')[:25]:
        if m := TITLE.match(line.strip(' «"“*#|-—№\t')):
            return list(KINDS)[int(m.lastgroup[1:])]
        if k := kitai.kind(line):
            return k
    text = re.sub(r'\s+', ' ', text[:HEAD])  # сканы: заголовок разорван или стоит не в начале строки
    if (seen := [m for m in TITLE.finditer(text) if m[0].isupper() and len(m[0]) > 2]):
        return list(KINDS)[int(seen[0].lastgroup[1:])]
    return kitai.kind(os.path.splitext(name)[0].replace('_', ' ')) or next((k for k, r in KIND.items() if r.search(name.lower().replace('_', ' '))), '')


def title_of(text):
    """Строка с заголовком и номером документа."""
    return next((x.strip()[:140] for x in text[:HEAD].split('\n')[:25] if (TITLE.match(x.strip(' «"“*#|-—№\t')) or kitai.kind(x)) and re.search(r'\d', x)), '')


def date_of(text, kind=''):
    """Дата самого документа: первая после «от» или просто первая в начале. У акта сверки это конец периода, а не дата договора."""
    text = kitai.simple(text[:HEAD])
    if kind == 'акт сверки':
        if (till := period(text[:HEAD])[1]):
            return till
        if kitai.has(text) and (found := slova.dates(text.lower())):
            return '%d-%02d-%02d' % max(found)
        if m := re.search(r'(?i)\b(?:по|на)\s+(?=[«"]?\d)', text[:HEAD]):
            if found := slova.dates(text[m.end():m.end() + 30].lower()):
                return '%d-%02d-%02d' % found[0]
    head = text[:HEAD].lower().replace('ё', 'е')
    m = re.search(r'(?:\bот|\bdated?|дата\S*)\s*[«"]?\s*(?=\d)', head)
    found = m and slova.dates(head[m.end():m.end() + 30]) or slova.dates(head)
    return '%d-%02d-%02d' % found[0] if found else ''


class Index:
    def __init__(self, path):
        self.lock, self.path = threading.RLock(), path
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript('''PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; PRAGMA secure_delete=ON;
            CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY, path TEXT UNIQUE, root TEXT, name TEXT, size INT, mtime REAL, state INT, kind TEXT DEFAULT '', date TEXT DEFAULT '', same TEXT DEFAULT '', text BLOB);
            CREATE INDEX IF NOT EXISTS by_state ON files(state, mtime); CREATE INDEX IF NOT EXISTS by_same ON files(same);
            CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(name, party, head, body, tokenize="unicode61");
            CREATE VIRTUAL TABLE IF NOT EXISTS vocab USING fts5vocab(words, 'row');''')
        if self.db.execute('PRAGMA user_version').fetchone()[0] != WORDS:  # прежняя версия не понимала иероглифов: файлы читаются заново
            with self.db:
                self.db.execute('UPDATE files SET size = -1')
                self.db.execute(f'PRAGMA user_version = {WORDS}')

    # Чтение папок

    def scan(self, root, stop=lambda: False):
        """Сверяет список файлов папки с тем, что уже известно. Возвращает, сколько новых или изменённых."""
        with self.lock:
            known = {p: (i, s, m) for i, p, s, m in self.db.execute('SELECT id, path, size, mtime FROM files WHERE root = ?', (root,))}
        fresh, seen, todo, complete = 0, set(), [root], True
        while todo:
            if stop():
                return fresh
            folder = todo.pop()
            try:
                entries = list(os.scandir(folder))
            except OSError:  # нет доступа или сеть отвалилась: известное из этой папки не забываем
                complete = False
                seen.update(p for p in known if p.startswith(folder + os.sep))
                continue
            for e in entries:
                try:
                    if e.is_dir(follow_symlinks=False):
                        if not SKIP_DIRS.search(e.name):
                            todo.append(e.path)
                    elif e.is_file() and not SKIP.search(e.name):
                        st = e.stat()
                        seen.add(e.path)
                        if known.get(e.path, (0, 0, 0))[1:] != (st.st_size, st.st_mtime):
                            self.name(root, e.path, st.st_size, st.st_mtime)
                            fresh += 1
                except OSError:
                    seen.add(e.path)
        gone = [known[p][0] for p in known.keys() - seen]
        if gone and (complete or len(seen) > 1):
            with self.lock, self.db:
                self.db.executemany('DELETE FROM words WHERE rowid = ?', [(i,) for i in gone])
                self.db.executemany('DELETE FROM files WHERE id = ?', [(i,) for i in gone])
        return fresh

    def _words(self, i, path, text):
        folders = ' '.join(os.path.normpath(path).split(os.sep)[-4:-1])
        name = ' '.join(slova.keys(re.sub(r'[_]+', ' ', os.path.splitext(os.path.basename(path))[0]) + ' ' + folders))
        self.db.execute('DELETE FROM words WHERE rowid = ?', (i,))
        self.db.execute('INSERT INTO words(rowid, name, party, head, body) VALUES(?, ?, ?, ?, ?)', (i, name, ' '.join(slova.keys(' ; '.join(m[0] for m in PARTY.finditer(text[:6000])) + ' ; ' + ' '.join(kitai.names(text[:6000]) if kitai.has(text[:6000]) else ()))), ' '.join(slova.keys(text[:HEAD])), ' '.join(slova.keys(text[HEAD:]))))

    def name(self, root, path, size, mtime):
        """Файл нашёлся: пока известно только название."""
        base = os.path.basename(path)
        with self.lock, self.db:
            self.db.execute('INSERT INTO files(path, root, name, size, mtime, state) VALUES(?, ?, ?, ?, ?, 0) ON CONFLICT(path) DO UPDATE SET size = excluded.size, mtime = excluded.mtime, state = 0', (path, root, base, size, mtime))
            i = self.db.execute('SELECT id FROM files WHERE path = ?', (path,)).fetchone()[0]
            self.db.execute('UPDATE files SET kind = ? WHERE id = ?', (kind_of(base, ''), i))
            self._words(i, path, '')

    def put(self, i, path, text):
        """Файл прочитан."""
        text = text[:300_000]
        same = '%08x%d' % (zlib.crc32(re.sub(r'\W', '', text).encode()), len(text)) if len(text) > 80 else ''
        with self.lock, self.db:
            self.db.execute('UPDATE files SET state = ?, kind = ?, date = ?, same = ?, text = ? WHERE id = ?', (READ, kind := kind_of(os.path.basename(path), text), date_of(text, kind), same, zlib.compress(text.encode()), i))
            self._words(i, path, text)

    def mark(self, i, state):
        with self.lock, self.db:
            self.db.execute('UPDATE files SET state = ? WHERE id = ?', (state, i))

    def text(self, i):
        with self.lock:
            r = self.db.execute('SELECT text FROM files WHERE id = ?', (i,)).fetchone()
        return zlib.decompress(r[0]).decode() if r and r[0] else ''

    def next(self):
        """Какой файл читать следующим: сначала обычные, потом сканы; новые раньше старых."""
        with self.lock:
            for state in (NAMED, SCAN):
                if r := self.db.execute('SELECT id, path, state FROM files WHERE state = ? ORDER BY mtime DESC LIMIT 1', (state,)).fetchone():
                    return r

    def counts(self):
        with self.lock:
            n = dict(self.db.execute('SELECT state, count(*) FROM files GROUP BY state'))
        return {'all': sum(n.values()), 'read': n.get(READ, 0), 'scans': n.get(SCAN, 0), 'bad': n.get(BAD, 0)}

    def keep(self, roots):
        """Забывает файлы папок, которые человек убрал."""
        with self.lock, self.db:
            gone = [(i,) for i, r in self.db.execute('SELECT id, root FROM files') if r not in roots]
            self.db.executemany('DELETE FROM words WHERE rowid = ?', gone)
            self.db.executemany('DELETE FROM files WHERE id = ?', gone)
        if gone:  # чтобы текст убранной папки не остался в файле базы
            with self.lock:
                with self.db:
                    self.db.execute("INSERT INTO words(words) VALUES('optimize')")
                self.db.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchall()

    def path_of(self, i):
        with self.lock:
            r = self.db.execute('SELECT path FROM files WHERE id = ?', (int(i),)).fetchone()
        return r and r[0]

    # Поиск

    def _near(self, key, total):
        """Слова из документов, которыми могло быть это слово: {слово: насколько похоже}. Название в запросе и в документе пишут по-разному."""
        out, body = {}, key[1:]
        rows = self.db.execute('SELECT term, doc FROM vocab WHERE term >= ? AND term < ? AND length(term) BETWEEN ? AND ?', (key[:2], key[:2] + '~', min(6, len(key) - 2), len(key) + 9)).fetchall() if len(body) > 2 else []
        rows += self.db.execute('SELECT term, doc FROM vocab WHERE term = ?', (key,)).fetchall() if not rows else []
        most = 0 if len(body) < 4 else 1 if len(body) < 7 else 2
        for term, n in rows:
            if term == key:
                out[term] = 1, n
            elif len(term) > 5 and key.startswith(term):  # «мебельщики» и «Мебель», «Янтарьфрахт» и «Янтарь»
                out[term] = 0.6, n
            elif len(body) > 3 and term.startswith(key):
                out[term] = 0.85 if len(term) - len(key) < 4 else 0.6, n
            elif most and (d := slova.far(body, term[1:], most)) <= most:
                out[term] = 0.8 if d == 1 and len(body) > 5 else 0.55, n
        return out

    def find(self, query, limit=10, more=(), today=None, roots=None):
        """Документы, подходящие к просьбе, лучшие сверху. more: другие написания названий от ИИ, [(слово, вес)]."""
        return self.search(query, more, today, roots)[0][:limit]

    def search(self, query, more=(), today=None, roots=None):
        """(документы, лучшие сверху; сколько первых подходят полностью, если просили список, иначе 0). roots: искать только в этих папках"""
        query = kitai.request(query)
        query, last, many = mended(query), bool(LAST.search(query)), bool(MANY.search(query))
        since, till, rest = period(query, today)
        kinds = asked(query)
        for rx, group in GROUPS:
            if re.search(rx, query, re.I):
                kinds |= group
                rest = re.sub(rx, ' ', rest, flags=re.I)
        if since and 'акт сверки' not in kinds:  # в акте сверки период написан в самом документе, эти слова помогают
            query = rest
        query = re.sub(r'(?i)\bв (?:адрес|пользу)\b', ' ', SURE.sub(' ', LAST.sub(' ', query)))
        rest = ASK.sub(' ', query) if kinds else query
        terms = {k: 1.0 for k in slova.keys(rest, query=True)}
        for word, weight in more:
            for k in slova.keys(word):
                terms.setdefault(k, weight)
        months = {k[1:] for k in terms if len(k) == 3 and k[0] == 'm'}  # месяц без года
        terms = {k: w for k, w in terms.items() if k[1:] not in months or k[0] != 'm'}
        with self.lock:
            total = self.db.execute('SELECT count(*) FROM files').fetchone()[0] or 1
            points, hits, own = {}, {}, {}  # own: какие слова стоят в названиях компаний документа
            for key, weight in terms.items():
                near = self._near(key, total) if key[0] == 'w' else {t: (1, n) for t, n in self.db.execute('SELECT term, doc FROM vocab WHERE term = ?', (key,))}
                if key[0] == 'h' and (sound := slova.sound(kitai.latin(key[1:]))):  # 大连 в просьбе, Dalian в документе
                    near |= {t: (0.85, n) for t, n in self.db.execute('SELECT term, doc FROM vocab WHERE term = ?', ('w' + sound,))}
                if not near:
                    continue
                exact = near.get(key, (0, 0))[1]
                got, inner = {}, set()
                for term, (like, n) in sorted(near.items(), key=lambda x: -x[1][0])[:40]:
                    if exact and like < 0.8 and exact > 2:
                        continue
                    rare = math.log(1 + total / (n + 0.5)) * like * weight * {'n': 1.3 if len(key) > 4 else 1, 'b': 2, 'd': 1.2, 'm': 0.7}.get(key[0], 1)
                    for col, share in (('party', 1.3), ('head', 1), ('name', 0.6), ('body', 0.6)):
                        for (i,) in self.db.execute('SELECT rowid FROM words WHERE words MATCH ?', (f'{col}:"{term}"',)):
                            if col == 'party' and like >= 0.8:
                                inner.add(i)
                            if rare * share > got.get(i, 0):
                                got[i] = rare * share
                for i, p in got.items():
                    points[i] = points.get(i, 0) + p
                    hits.setdefault(i, []).append(key)
                    if i in inner:
                        own[i] = own.get(i, 0) + 1
            if not points and kinds:  # «все доверенности»
                points = {i: 0.1 for i, in self.db.execute(f'SELECT id FROM files WHERE kind IN ({",".join("?" * len(kinds))})', tuple(kinds))}
            if roots is not None:
                mine = {i for i, in self.db.execute(f'SELECT id FROM files WHERE root IN ({",".join("?" * len(roots))})', tuple(roots))}
                points = {i: p for i, p in points.items() if i in mine}
            best = sorted(points, key=lambda i: -points[i])[:400]
            if last or many:  # список: сначала всё, что подходит полностью, новое раньше, иначе в большом архиве оно не попало бы в лучшие 400
                put, args = [], []
                if kinds:
                    put, args = [f'kind IN ({",".join("?" * len(kinds))})'], [*kinds]
                if since:
                    put, args = [*put, 'date BETWEEN ? AND ?'], [*args, since, till]
                if months:
                    put, args = [*put, f'substr(date, 6, 2) IN ({",".join("?" * len(months))})'], [*args, *months]
                fit = [i for i, in self.db.execute(f'SELECT id FROM files WHERE {" AND ".join(put) or 1} ORDER BY date DESC', args) if i in points and set(hits.get(i, ())) >= terms.keys()]
                best = list(dict.fromkeys(fit[:400] + best))
            rows = {r[0]: r for r in self.db.execute(f'SELECT id, path, name, kind, date, mtime, state, same, size FROM files WHERE id IN ({",".join(map(str, best))})')}
        out = []
        for i in best:
            _, path, name, kind, date, mtime, state, same, size = rows[i]
            p = points[i] * (0.6 + 0.4 * len(hits.get(i, ())) / max(1, len(terms)))
            if kinds:
                p *= 1.6 if kind in kinds else 1.1 if any(kind in f and f & kinds for f in FAMILY) else 0.7 if kind else 0.9
            if months:
                p *= 1.5 if date[5:7] in months else 0.7
            if since:
                p *= 1.5 if since <= date <= till else 0.9 if not date or till < date <= str(datetime.date.fromisoformat(till) + datetime.timedelta(days=45)) else 0.5
            out.append({'id': i, 'path': path, 'name': name, 'kind': kind, 'date': date, 'mtime': mtime, 'state': state, 'same': same, 'size': size, 'points': p, 'hits': hits.get(i, []), 'full': set(hits.get(i, ())) >= terms.keys() and (not kinds or kind in kinds) and (not months or date[5:7] in months) and (not since or since <= date <= till), 'own': own.get(i, 0)})
        out.sort(key=lambda x: (-round(x['points'], 2), -(int(x['date'].replace('-', '') or 0)), -x['mtime']))
        seen, clean = {}, []
        for x in out:  # одинаковые копии в разных папках показываются одной строкой
            if x['same'] and x['same'] in seen:
                seen[x['same']]['copies'].append(x['path'])
                continue
            x['copies'] = []
            seen[x['same'] or x['path']] = x
            clean.append(x)
        same = [x for x in clean if (not kinds or x['kind'] in kinds) and set(x['hits']) >= terms.keys() and (not since or since <= x['date'] <= till) and (not months or x['date'][5:7] in months)] if (last or many) and (terms or kinds) and not more else []
        if same and (last or len(same) > 1):  # просили список или самый новый: подходящие полностью идут по дате
            same.sort(key=lambda x: x['date'], reverse=True)
            clean = same + [x for x in clean if x not in same]
        return clean, len(same) if many and not last and len(same) > 1 else 0

    def excerpt(self, i, query, width=220):
        """Строка документа, по которой видно, что он подходит."""
        keys, best = set(slova.keys(kitai.request(query), query=True)), (0, 0, '')
        for n, line in enumerate(self.text(i).split('\n')[:3000]):
            have = {k for k in slova.keys(line)}
            score = sum(1 for k in keys if k in have or k[0] == 'w' and any(slova.far(k, h, 1) < 2 for h in have if h[0] == 'w' and len(k) > 5))
            if score > best[0]:
                best = score, -n, line.strip()
        return best[2][:width] + ('…' if len(best[2]) > width else '')


# просьба не об одном документе, а о списке: «все акты…», «счета Дельты за октябрь»
MANY = re.compile(r'\b(?:все|всех|какие|список|перечень|закрывающи\w*|первичк\w*|счета(?:[- ]фактуры)?|акты|договор[ыа]|накладные|плат[её]жки|плат[её]жные|инвойсы|доверенности|письма|заявки|допники|сверки|упд)\b', re.I)
SURE = re.compile(r'\b(?:все|всех|какие|список|перечень|закрывающи\w*|первичк\w*)\b', re.I)
GROUPS = ((r'закрывающи\w*(?:\s+документ\w*)?', {'акт', 'УПД', 'счёт-фактура'}), (r'первичк\w*|первичн\w+\s+документ\w*', {'акт', 'УПД', 'счёт-фактура', 'накладная', 'счёт'}))
LAST = re.compile(r'\b(?:последн|свеж|актуальн|самы\w*\s+нов|нов(?:ый|ая|ое|ого|ую)\b)\w*', re.I)
QUARTER = re.compile(r'(?:\b(?:за|в|по)\s+)?\b([1-4]|i{1,3}|iv|перв\w+|втор\w+|трет\w+|четв[её]рт\w+)[- ]?(?:й|м|ый|ий)?\s*(?:кв\b\.?|квартал\w*)(?:\s+(20\d\d))?(?:\s*(?:г\b\.?|год\w*))?', re.I)
HALF = re.compile(r'(?:\b(?:за|в)\s+)?\b(1|2|перв\w+|втор\w+)[- ]?(?:е|ое|м|ом)?\s+полугоди\w*(?:\s+(20\d\d))?(?:\s*(?:г\b\.?|год\w*))?', re.I)
YEAR = re.compile(r'\b(?:за|в|от)\s+(20\d\d)(?:\s*(?:г\b\.?|год\w*))?(?![\d./-])', re.I)
AGO = re.compile(r'(?:\b(?:за|в|на)\s+)?\b(прошл\w+|предыдущ\w+|эт\w+|текущ\w+)\s+(недел\w+|месяц\w*|квартал\w*|год\w*)|\b(сегодня\w*|вчера\w*)', re.I)


def period(query, today=None):
    """За какое время просят документы: (с, по, просьба без этих слов). Месяц по названию понимает slova."""
    today = today or datetime.date.today()

    def months(y, a, b):
        y, a, b = (y - 1, a + 12, b + 12) if a < 1 else (y, a, b)
        return f'{y}-{a:02}-01', f'{y}-{b:02}-{calendar.monthrange(y, b)[1]}'
    order = lambda x: {'i': 1, '1': 1, 'п': 1, 'ii': 2, '2': 2, 'в': 2, 'iii': 3, '3': 3, 'т': 3, 'iv': 4, '4': 4, 'ч': 4}.get(x.lower()) or {'п': 1, 'в': 2, 'т': 3, 'ч': 4}[x[0].lower()]
    for rx, size in ((QUARTER, 3), (HALF, 6)):
        if m := rx.search(query):
            n = order(m[1]) * size
            y = int(m[2] or (today.year if n - size + 1 <= today.month else today.year - 1))
            return *months(y, n - size + 1, n), query[:m.start()] + ' ' + query[m.end():]
    if m := AGO.search(query):
        back, what, rest = not re.match('эт|тек', (m[1] or '').lower()), (m[2] or m[3]).lower(), query[:m.start()] + ' ' + query[m.end():]
        if m[3]:
            day = str(today - datetime.timedelta(days=what.startswith('вчера')))
            return day, day, rest
        if what.startswith('нед'):
            first = today - datetime.timedelta(days=today.weekday() + 7 * back)
            return str(first), str(first + datetime.timedelta(days=6)), rest
        if what.startswith('год'):
            return *months(today.year - back, 1, 12), rest
        if what.startswith('мес'):
            return *months(today.year, today.month - back, today.month - back), rest
        q = (today.month - 1) // 3 - back
        return *months(today.year, q * 3 + 1, q * 3 + 3), rest
    if (m := YEAR.search(query)) and not slova.MONTHLY.search(query[:m.start()][-12:].lower()):
        return *months(int(m[1]), 1, 12), query[:m.start()] + ' ' + query[m.end():]
    return None, None, query


def asked(query):
    """Какие виды документов названы в просьбе."""
    out, low = [], query.lower()
    for k, r in KIND.items():
        if m := r.search(low):
            out.append(k)
            low = low[:m.start()] + ' ' * (m.end() - m.start()) + low[m.end():]
    return set(out)


def plain(query):
    """Просьба без названия компании: вид документа, номера, суммы и время."""
    query = kitai.request(query)
    kinds = ' '.join(m[0] for m in ASK.finditer(query))
    rest, when = ASK.sub(' ', query), []
    for rx in (QUARTER, HALF, AGO, LAST, slova.MONTHLY, YEAR):
        if m := rx.search(rest.lower()):
            when.append(m[0])
            rest = rest[:m.start()] + ' ' + rest[m.end():]
    return ' '.join([kinds, *re.findall(r'\S*\d\S*', rest), *when])


def mended(query):
    """Опечатка в названии вида документа: «договр», «накладня»."""
    def fix(m):
        w = m[0].lower()
        return next((k for k in ('договор', 'накладная', 'доверенность', 'декларация', 'инвойс', 'платежка', 'сверка', 'заявка') if w[0] == k[0] and w != k and len(w) > 4 and slova.far(w, k, 1) == 1), m[0])
    return query if asked(query) else re.sub(r'[а-яё]{5,}', fix, query, flags=re.I)


NAMES = """Бухгалтер ищет документ. В документах компания может быть названа иначе, чем в просьбе: по-русски, по-английски, по-китайски, в переводе.
Ответь, как ещё может быть написано название компании из просьбы. Вид документа, номера, суммы и даты не пиши, форму собственности тоже.
- ru: название в переводе на русский. «Pacific Stevedoring» это «Тихоокеанская Стивидорная», «Green Field» это «Зелёное Поле».
- en: название в переводе на английский. «Зелёное Поле» это «Green Field».
Если слово переводится по-разному, дай до трёх вариантов через запятую: «Green Spring» это «Зелёная Весна, Зелёный Родник, Зелёная Пружина».
- sound: то же название, записанное другим алфавитом по звучанию. «Green Field» это «Грин Филд».
- zh: название по-китайски, упрощёнными иероглифами. «Green Field» это «绿田». Китайский город или имя пиши его настоящими иероглифами. Если просьба на китайском, поле оставь пустым, а ru, en и sound заполни.
- words: если компания описана, а не названа, до четырёх коротких слов из её возможного названия через запятую. «мебельщики» это «мебель, мебельный, furniture».
Если поле не подходит, оставь его пустым."""

SEARCHERS = ('accountant', 'lawyer', 'admin')  # роли, которым в боте доступен поиск


class Search:
    """Поиск на странице: папки, чтение файлов в стороне от основной работы и сами просьбы."""

    def __init__(self, engine, busy=lambda: False):
        self.engine, self.busy, self.file = engine, busy, os.path.join(llm.data_dir(), 'poisk.json')
        try:
            with open(self.file, encoding='utf-8') as f:
                saved = json.load(f)
            self.roots = [str(x) for x in saved['folders']]
            told = saved.get('telegram', {})  # раньше папка отмечалась сразу для всех, у кого был поиск
            told = told if isinstance(told, dict) else {r: SEARCHERS for r in told}
            self.shared = {r: [x for x in SEARCHERS if x in told[r]] for r in self.roots if told.get(r)}  # {папка: роли, которым бот отдаёт из неё документы}
        except (OSError, ValueError, KeyError, TypeError):
            self.roots, self.shared = [], {}
        self.index, self.stopped, self.wake, self.now, self.lost = None, False, threading.Event(), '', {}
        self.job = None
        if self.roots:
            self.open()

    def open(self):
        if not self.index:
            self.index = Index(os.path.join(llm.data_dir(), 'poisk.sqlite'))
            threading.Thread(target=self._work, daemon=True).start()

    def save(self):
        self.shared = {r: x for r, x in self.shared.items() if x and r in self.roots}
        with open(self.file, 'w', encoding='utf-8') as f:
            json.dump({'folders': self.roots, 'telegram': self.shared}, f, ensure_ascii=False)

    def share(self, folder, role, on):
        """Разрешает или запрещает роли искать в папке через бота. Права Windows бот не видит, поэтому папки для него отмечают отдельно."""
        if folder not in self.roots or role not in SEARCHERS:
            raise spisok.ListError('Такой папки или роли нет.')
        self.shared[folder] = [x for x in SEARCHERS if (on if x == role else x in self.shared.get(folder, ()))]
        self.save()

    def folders(self, role):
        """В каких папках бот ищет для этой роли. Админ видит всё, что отмечено хоть кому-то."""
        return [r for r in self.roots if self.shared.get(r) and (role == 'admin' or role in self.shared[r])]

    def add(self, folder):
        folder = os.path.abspath(os.path.expanduser(folder.strip().strip('"')))
        if not os.path.isdir(folder):
            raise spisok.ListError(f'Такой папки нет или она недоступна: {folder}')
        if any(inside(folder + os.sep, r) for r in self.roots):
            raise spisok.ListError('В этой папке программа уже ищет.')
        self.roots = [r for r in self.roots if not inside(r + os.sep, folder)] + [folder]
        self.save()
        self.open()
        self.index.keep(self.roots)
        self.wake.set()

    def remove(self, folder):
        self.roots = [r for r in self.roots if r != folder]
        self.save()
        if self.index:
            self.index.keep(self.roots)

    def state(self):
        out = {'folders': [{'path': r, 'lost': r in self.lost, 'shared': self.shared.get(r, [])} for r in self.roots], 'now': self.now, 'job': self.job and {k: self.job[k] for k in ('query', 'total', 'stage', 'results', 'why', 'error', 'ai')}}
        return {**out, **(self.index.counts() if self.index else {'all': 0, 'read': 0, 'scans': 0, 'bad': 0})}

    def stop(self):
        self.stopped = True
        self.wake.set()

    # Чтение файлов

    def _work(self):
        looked = 0
        if os.name == 'nt':  # общий сервер: чтение архива уступает процессор и диск людям
            ctypes.windll.kernel32.SetThreadPriority(ctypes.windll.kernel32.GetCurrentThread(), 0x10000)
        while not self.stopped:
            if time.time() - looked > 1800 or self.wake.is_set():
                self.wake.clear()
                for root in list(self.roots):
                    self.now = f'Смотрю, что лежит в папке {root}'
                    if os.path.isdir(root):
                        self.lost.pop(root, None)
                        self.index.scan(root, lambda: self.stopped or root not in self.roots)
                    else:
                        self.lost[root] = True
                looked = time.time()
            if self.busy():  # поручение важнее
                self.wake.wait(3)
                continue
            i, path, state = self.index.next() or (0, '', 0)
            if not i:
                self.now = ''
                self.wake.wait(60)
                continue
            self.now = ('Распознаю скан ' if state == SCAN else 'Читаю ') + os.path.basename(path)
            try:
                self.index.put(i, path, chtenie.read(path, scans=state == SCAN))
            except chtenie.Scan:
                self.index.mark(i, SCAN)
            except (ReadError, OSError):
                self.index.mark(i, BAD)
            except Exception:  # один странный файл не должен остановить чтение остальных
                self.index.mark(i, BAD)

    # Просьба

    def ask(self, query):
        query = query.strip()[:500]
        if not self.index:
            raise spisok.ListError('Сначала добавьте папку, в которой искать.')
        if not query:
            raise spisok.ListError('Напишите, какой документ нужен.')
        if self.job:
            self.job['cancel'] = True
        found, total = self.look(query)
        self.job = job = {'query': query, 'total': total, 'stage': '', 'results': [self.show(x, query) for x in found], 'why': '', 'error': '', 'ai': False, 'cancel': False}
        if not total and not (found and found[0]['full']) and (model := self.engine.model()):  # если всё из просьбы нашлось, ИИ не нужен
            job['stage'] = 'ИИ подбирает другие названия'
            threading.Thread(target=self._pick, args=(job, model, query, found), daemon=True).start()

    def look(self, query, roots=None):
        """(найденное, сколько документов в списке, если просили список). roots: только эти папки"""
        found, total = self.index.search(query, roots=roots)
        found = [x for x in found[:max(24, min(total, MOST))] if allowed(x['path'])]
        total = min(total, len(found))
        return found[:total or 8], total

    def show(self, x, query):
        root = next((r for r in self.roots if inside(x['path'], r)), '')
        return {'id': x['id'], 'name': x['name'], 'folder': os.path.dirname(x['path']), 'short': os.path.join(os.path.basename(root.rstrip(os.sep)), os.path.relpath(os.path.dirname(x['path']), root)).removesuffix(os.sep + '.') if root else os.path.dirname(x['path']),
                'kind': x['kind'], 'date': x['date'], 'line': ' · '.join(dict.fromkeys(t for t in (title_of(self.index.text(x['id'])), self.index.excerpt(x['id'], query)) if t)), 'copies': len(x['copies']), 'read': x['state'] == READ, 'best': False}

    def other(self, model, query, found, progress, cancelled, roots=None):
        """ИИ подсказывает, как ещё может называться компания, а выбирает документы сама программа. (документы под другим названием, какое название помогло)"""
        text = {'type': 'string', 'maxLength': 120}
        a = self.engine.ask(model, NAMES, f'Просьба: {query}', {'ru': text, 'en': text, 'sound': text, 'zh': text, 'words': text}, progress, cancelled)
        frame, seen, out, known = plain(query), set(), [], {x['id'] for x in found if x['full']}
        own = {x['id']: x['own'] for x in found}  # «Далянь Blue Whale»: город уже совпал, перевод названия его не отменяет
        for name in (x for k in ('ru', 'en', 'sound', 'zh', 'words') for x in re.split('[,，、]', a.get(k, ''))):
            keys = tuple(slova.keys(name))
            if not keys or keys in seen:
                continue
            seen.add(keys)
            for x in self.look(f'{frame} {name}', roots)[0]:
                if x['full'] and x['own'] and x['id'] not in known:
                    known.add(x['id'])
                    out.append((x['own'] / len(keys) + own.get(x['id'], 0) / 2, x['points'], name.strip(' «»"'), x))
        out.sort(key=lambda x: (-x[0], -x[1]))
        return [x for *_, x in out][:8], out[0][2] if out else ''

    def _pick(self, job, model, query, found):
        try:
            new, name = self.other(model, query, found, lambda stage, _: job.update(stage='ИИ занят другим документом, пока показано то, что нашлось без него' if 'занят' in stage else 'ИИ подбирает другие названия'), lambda: job['cancel'] or self.stopped)
            if job['cancel']:
                return
            ids = {x['id'] for x in new}
            job['results'] = [{**self.show(x, query), 'best': i == 0 and bool(new)} for i, x in enumerate([*new, *(x for x in found if x['id'] not in ids)][:8])]
            job['why'], job['ai'] = f'В документах это может быть «{name}».' if new else '', True
        except llm.AIError as e:
            job['error'] = f'ИИ не ответил, показано то, что нашлось без него. {e}'
        finally:
            job['stage'] = ''

    def fetch(self, i, roots):
        """Файл для бота: только документ и только из отмеченных папок. (название, содержимое)"""
        path = self.index and self.index.path_of(i)
        real = path and os.path.realpath(path)
        if not path or not any(inside(path, r) and inside(real, os.path.realpath(r)) for r in roots):
            raise spisok.ListError('Этого файла в поиске уже нет.')
        if os.path.splitext(path)[1].lower() not in (*SUPPORTED, *MAIL, '.zip'):
            raise spisok.ListError(f'Такие файлы я не присылаю. Он лежит здесь: {path}')
        try:
            if os.path.getsize(path) > 49_000_000:
                raise spisok.ListError(f'Файл больше 50 МБ, Telegram не даёт мне его отправить. Он лежит здесь: {path}')
            with open(path, 'rb') as f:
                return os.path.basename(path), f.read()
        except OSError as e:
            raise spisok.ListError('Файл сейчас не открывается: его перенесли, удалили или папка недоступна.') from e

    def reveal(self, i, folder=False):
        """Открывает файл или папку, где он лежит, с выделенным файлом. Открыть можно только то, что нашёл сам поиск."""
        path = self.index and self.index.path_of(i)
        if not path or not any(inside(path, r) for r in self.roots):
            raise spisok.ListError('Этого файла в поиске уже нет.')
        if not os.path.exists(path):
            raise spisok.ListError('Файл перенесли или удалили. Повторите поиск через несколько минут.')
        folder = folder or os.path.splitext(path)[1].lower() not in (*SUPPORTED, *MAIL, '.zip')  # программы и сценарии поиск не запускает, только показывает
        if os.name == 'nt':
            subprocess.Popen(f'explorer /select,"{path}"') if folder else os.startfile(path)
        elif sys.platform == 'darwin':
            subprocess.run(['open', *(['-R'] if folder else []), path])
