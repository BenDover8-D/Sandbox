"""Программа «Поручение экспедитору». Открывает страницу в браузере; страница доступна только на этом компьютере и только по ключу."""
import ctypes
import http.server
import io
import itertools
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import zipfile

if os.name == 'nt':
    import msvcrt
else:
    import fcntl

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot  # noqa: E402
import epe  # noqa: E402
import kitai  # noqa: E402
import komputer  # noqa: E402
import gotovyj  # noqa: E402
import kontur  # noqa: E402
import llm  # noqa: E402
import output  # noqa: E402
import partner  # noqa: E402
import pachka  # noqa: E402
import pamyat  # noqa: E402
import perenos  # noqa: E402
import poisk  # noqa: E402
import proshlye  # noqa: E402
import proverka  # noqa: E402
import reader  # noqa: E402
import remote  # noqa: E402
import spisok  # noqa: E402
import stroki  # noqa: E402
import sverka  # noqa: E402
import um  # noqa: E402
import voprosy  # noqa: E402
import zapusk  # noqa: E402
import zhurnal  # noqa: E402
from fields import FIELDS, LONG, OPTIONAL  # noqa: E402

VERSION = '0.16'
MAX_BODY, MAX_DOCS = 200 * 1024 * 1024, 100  # архив может быть больше одного файла
QUIT_SECONDS = 10 * 60  # страницу закрыли, программа завершается сама
FORGET_SECONDS = 10 * 60  # поручение выдано, документы и ответ забываются
HERE = os.path.dirname(os.path.abspath(__file__))


class App:
    def __init__(self):
        self.token, self.seen, self.lock = secrets.token_urlsafe(24), time.time(), threading.RLock()
        self.engine, self.download = llm.Engine(remote.Remote()), llm.Download()
        self.version = VERSION
        self.settings_path = os.path.join(llm.data_dir(), 'nastroiki.json')
        try:
            with open(self.settings_path, encoding='utf-8') as f:
                saved = json.load(f)
        except (OSError, ValueError):
            saved = {}
        self.company, self.signer, self.transport = (str(saved.get(k, d)) for k, d in (('company', ''), ('signer', ''), ('transport', '4')))
        self.cancel, self.memory, self.numbers = False, pamyat.Memory(), itertools.count()
        self.reset()
        self.contracts = stroki.Contracts(self, str(saved.get('list', '')), str(saved.get('folder', '')))
        self.kontur, self.bot, self.exam = kontur.Kontur(), bot.Bot(self), proverka.Exam(self.engine)
        self.search = poisk.Search(self.engine, lambda: bool(self.job or self.contracts.now or self.exam.now))
        self.gift_path = os.path.join(llm.data_dir(), 'perenos.txt')  # откуда поставили программу: в установщике может лежать перенос с другого компьютера
        if '--perenos' in sys.argv[:-1]:
            with open(self.gift_path, 'w', encoding='utf-8') as f:
                f.write(sys.argv[sys.argv.index('--perenos') + 1])
        try:
            with open(self.gift_path, encoding='utf-8') as f:
                self.gift = perenos.brought(f.read())
        except (OSError, ValueError):
            self.gift = None
        if not self.gift:
            self.unpacked()

    def unpacked(self):
        self.gift = None
        if os.path.exists(self.gift_path):
            os.remove(self.gift_path)

    def reset(self):
        self.docs, self.orders, self.job, self.error, self.issued = [], [], None, '', 0  # orders: поручения по этим документам
        self.partner = None  # кто заказчик. None: программа определит сама, False: мы, строка: партнёр, пустая строка: искать его в документах
        self.where, self.deals, self.single, self.grouped = {}, {}, False, (None, None)  # как человек велел разложить документы, какой договор к какой перевозке и как всё разложено

    def forget(self):
        """Документы хранятся только в памяти, и то недолго: после выдачи поручения они больше не нужны."""
        with self.lock:
            if self.issued and not self.job and time.time() - self.issued > FORGET_SECONDS:
                self.reset()

    def state(self, id=''):
        """Всё, что показывает страница. id: какое поручение на ней открыто."""
        model, spare = self.engine.model(), llm.find_model()
        d, o = self.download, next((o for o in self.orders if o['id'] == id), None) or self.order()
        if o:
            o['seen'] = True
        return {'version': VERSION, 'startup': zapusk.state(), 'docs': [{'name': x['name'], 'folder': x['folder'], 'scan': x['scan'], 'past': bool(x['past']), 'ready': x in self.finished(self.docs)} for x in self.docs],
                'forget': self.issued and max(1, round((self.issued + FORGET_SECONDS - time.time()) / 60)),
                'company': self.company, 'partner': self.partner, 'signer': self.signer, 'transport': self.transport, 'transports': epe.TRANSPORT, 'job': self.job, 'error': self.error,
                'plan': self.layout(), 'orders': [self.brief(x) for x in self.orders] if len(self.orders) > 1 else [], 'open': o['id'] if o else '', 'result': o and o['result'], 'edit': o and o['edit'], 'asks': [{**q, 'options': [x[0] for x in q['options']]} for q in self.asks(o)],
                'model': model and model['title'], 'spare': spare and spare['title'], 'ai': self.engine.remote.state(), 'data': llm.data_dir(), 'models_dir': llm.models_dir(),
                'free_gb': round(shutil.disk_usage(llm.data_dir()).free / 1e9),
                'models': [{k: m[k] for k in ('id', 'title', 'about', 'size', 'url', 'file')} for m in llm.MODELS],
                'download': {'active': d.active, 'done': d.done, 'total': d.total, 'error': d.error, 'stage': d.stage},
                'fields': [{'key': k, 'section': s, 'name': n, 'long': k in LONG, 'free': k in OPTIONAL} for k, (s, n, _) in FIELDS.items()],
                'list': self.contracts.state(), 'bot': self.bot.state(), 'kontur': self.kontur.state(), 'draft': bool(o and o['place'].get('draft')), 'memory': self.memory.state(), 'exam': self.exam.state(), 'gift': self.gift, 'find': self.search.state()}

    def add(self, name, data, folder=''):
        if len(self.docs) >= MAX_DOCS:
            raise reader.ReadError(f'уже {MAX_DOCS} файлов, больше не поместится.')
        doc = self.read(name, data)
        with self.lock:
            while any(x['name'] == name for x in self.docs):
                name = '(ещё один) ' + name
            self.docs.append({'no': next(self.numbers), 'name': name, 'folder': folder, **doc})

    def remove(self, name):
        with self.lock:
            self.docs = [x for x in self.docs if x['name'] != name]
            self.where.pop(name, None)

    def group(self):
        """Какие документы к какой перевозке относятся. Считается заново, когда изменились документы или решения человека."""
        with self.lock:
            key = (self.company, self.partner, self.single, [x['no'] for x in self.docs], dict(self.where), dict(self.deals))
            if self.grouped[0] != key:
                self.grouped = key, pachka.whole(self.docs) if self.single else pachka.lay(self.docs, side := self._side(), self.where, self.deals, partner.View(self.memory, self.company, side if side != self.company else None).past())
            return self.grouped[1]

    def _side(self):
        """Чьими глазами смотреть на пачку документов: клиент в поручениях"""
        try:
            return self.customer([(x['name'], x['text']) for x in self.docs if not x['past']], self.partner) or self.company
        except partner.Unknown:
            return self.company

    def customer(self, docs, side):
        """Название партнёра, если заказчик он, а экспедитор мы. None: клиент наша компания. side: что выбрал человек, как в self.partner; None: видно по договору."""
        if side is False or side is None and not partner.sells(docs, self.company):
            return None
        return partner.who(side or '', docs, self.company, self.contracts.saved, self.memory.past()).split(', ИНН')[0]

    def finished(self, docs):
        """Готовые поручения в XML, если кроме них дали только договоры: тогда ИИ не нужен, данные берутся из файла."""
        ready = [x for x in docs if x.get('xml')]
        return ready if ready and all(x['past'] or pachka.kind(x['text'], x['name']) == 'договор' for x in docs) else []

    def rework(self, x, docs, side):
        """Поручение из готового файла. Если заказчик партнёр, он становится клиентом, а мы экспедитором. docs: договоры к нему, side: см. customer"""
        old, them = x['past'], None
        numbers, r = gotovyj.boxes(x['xml']), gotovyj.result(old, x['name'])
        r['containers'] = numbers
        theirs = side is not False and (side is not None or partner.mine(old.get('forwarder_details'), self.company) or partner.sells(docs, self.company))  # экспедитор в файле или в договоре мы: значит, заказчик партнёр
        if theirs:
            put = lambda k, v, note, status='ok': r['fields'][k].update(value=v, status=status if v else 'missing', note=note, line='', file='')
            us = next((old[k] for k in ('forwarder_details', 'client') if partner.mine(old.get(k), self.company)), self.company)
            put('forwarder_name', us.split(', ИНН')[0], 'экспедитор мы')
            put('forwarder_details', us, 'экспедитор мы')
            put('forwarder_inn', epe.split_party(us).get('inn', ''), 'экспедитор мы')
            try:
                them = partner.who(side or '', docs, self.company, self.contracts.saved, self.memory.past(), old)
                put('client', them, 'заказчик это партнёр, сверьте реквизиты', 'ok' if epe.split_party(them).get('inn') else 'check')
            except partner.Unknown as e:
                put('client', '', str(e))
        values = {k: f['value'] for k, f in r['fields'].items()}
        r['remarks'] = [*gotovyj.doubts(x['xml'], values), *um.check.remarks(values, numbers)]
        return {**r, 'partner': (them or 'партнёр').split(', ИНН')[0] if theirs else None, 'seconds': 0}

    def swap(self, id):
        """Человек просит поменять клиента и экспедитора местами в готовом поручении. Если оба это мы, второй стороной становится партнёр."""
        o = self.order(id)
        if not o:
            return
        now = current(o)
        new = self.swapped(o['result'], now['values'], self.partner, o.get('deal') or o['docs'])
        self.remarks(o['id'], {**now['values'], **new}, now['containers'])

    def swapped(self, result, v, side, docs):
        """Новые значения полей, в которых записаны стороны. В result они сразу отмечаются как просьба человека."""
        fields, note = result['fields'], ''
        client, seller = v.get('client', ''), v.get('forwarder_details') or v.get('forwarder_name', '')
        inn = lambda s: epe.split_party(s).get('inn', '')
        if partner.mine(client, self.company) and partner.mine(seller, self.company) or client and inn(client) == inn(seller) != '':
            try:
                client, seller = partner.who(side or '', docs, self.company, self.contracts.saved, self.memory.past(), v), seller
            except partner.Unknown as e:
                client, note = '', str(e)
        else:
            client, seller = seller, client
        new = {'client': client, 'forwarder_details': seller, 'forwarder_name': re.split(r',\s*(?:ИНН|БИН|КПП|ОГРН|адрес)', seller)[0], 'forwarder_inn': inn(seller), 'registry_number': ''}
        for k, x in new.items():  # это просьба, а не исправление ошибки ИИ: учиться на ней нечему
            fields[k].update(value=x, status='ok' if x else 'missing', note=note if k == 'client' and note else 'стороны поменяны по вашей просьбе', file='', line='')
        result['partner'] = (client or 'партнёр').split(', ИНН')[0] if partner.mine(seller, self.company) else None
        return new

    def layout(self):
        """Раскладка для страницы. where: {документ: номера перевозок по порядку}, todo: сколько поручений ещё не готово."""
        plan = self.group()
        return {'units': [{k: u[k] for k in ('key', 'title', 'deal', 'ask')} for u in plan['units']], 'deals': plan['deals'], 'extra': plan['extra'], 'loose': plan['loose'], 'broken': plan.get('broken', ''), 'single': self.single, 'chosen': dict(self.where), 'agreed': dict(self.deals),
                'where': {x['name']: [i for i, u in enumerate(plan['units']) if any(n == x['name'] for n, _ in u['docs'])] for x in self.docs if not x['past']},
                'todo': sum(not any(o['state'] == 'ready' and o['docs'] == u['docs'] for o in self.orders) for u in plan['units'])}

    def order(self, id=''):
        """Готовое поручение по его номеру в программе, без номера первое готовое."""
        return next((o for o in self.orders if o['state'] == 'ready' and (not id or o['id'] == id)), None)

    def brief(self, o):
        """Строка в списке поручений: что с ним и сколько полей проверить."""
        out = {k: o[k] for k in ('id', 'title', 'state', 'error', 'issued')}
        if o['state'] == 'ready':
            fields, now = o['result']['fields'], current(o)['values']
            out |= {'number': now.get('number', ''), 'missing': sum(not now.get(k) for k in fields), 'check': sum(f['status'] == 'check' and now.get(k) == f['value'] for k, f in fields.items())}
        return out

    def read(self, name, data):
        """Текст документа. Готовое поручение из Контура не читается как заявка: программа его запоминает и берёт за основу."""
        if old := proshlye.sample(name, data):
            self.memory.add(*old)
            return {'text': '', 'scan': False, 'past': old[1], 'xml': data if name.lower().endswith('.xml') else None}
        text, scan = reader.read(name, data)
        return {'text': kitai.russian(text), 'raw': text, 'scan': scan, 'past': None}  # raw: договору для списка нужен текст как есть

    def learn(self, name, data):
        """Прошлые поручения из Контура, по одному или архивом: только в память программы."""
        files, bad = reader.unpack(name, data)
        added = 0
        for name, content, _ in files:
            try:
                self.memory.add(*proshlye.read(content))
                added += 1
            except reader.ReadError as e:
                bad.append(f'{name}: {e}')
        return {'added': added, 'bad': bad}

    def compare(self, id, data):
        """Чем поручение, заполненное программой, отличается от готового, которое человек сделал в Контуре. Готовое здесь не запоминается."""
        o = self.order(id)
        if not o:
            raise reader.ReadError('сначала заполните поручение по документам.')
        return sverka.compare(o['result']['fields'], proshlye.read(data)[1], self.memory.past())

    def infer(self, model, docs, progress, cancelled, samples=(), batch=(), note='', client=None):
        """Поручение по документам одной перевозки из программы или бота: ИИ, выводы, память и сохранённые договоры. samples: поручения за образец, batch: поля других поручений пачки, note: сомнение в экспедиторе."""
        self.engine.by.names = []
        r = um.fill(self.engine, model, docs, client or self.company, progress, cancelled, memory=partner.View(self.memory, self.company, client), samples=samples, library=self.contracts.saved, batch=batch, note=note)
        f = r['fields']
        if client and partner.mine(f['client']['value'], self.company):  # ИИ перепутал стороны
            them = partner.who(client, docs, self.company, self.contracts.saved, self.memory.past())
            f['client'].update(value=them, status='ok' if epe.split_party(them).get('inn') else 'check', note='заказчик партнёр, сверьте реквизиты', file='', line='')
        if client and not partner.mine(f['forwarder_details']['value'] or f['forwarder_name']['value'], self.company):  # заказчик партнёр, а договора с ним не прислали: экспедитор всё равно мы
            known = (p[k] for p in reversed(self.memory.past()) for k in ('client', 'forwarder_details') if partner.mine(p.get(k), self.company) and epe.split_party(p[k]).get('inn'))
            us = partner.requisites(docs, self.company) or next(known, None) or partner.who(self.company, docs, self.company, self.contracts.saved, self.memory.past())
            inn = epe.split_party(us).get('inn', '')
            for k, v in (('forwarder_name', re.split(r',\s*(?:ИНН|БИН|КПП|ОГРН|адрес)', us)[0]), ('forwarder_details', us), ('forwarder_inn', inn)):
                f[k].update(value=v, status='thought' if inn else 'check' if v else 'missing', note='заказчик партнёр, поэтому экспедитор мы', file='', line='')
        for k, inn in (('sender_name', 'sender_inn'), ('receiver_name', '')):  # ИНН просит Контур, а в заявках его часто нет
            name, land = f[k]['value'], epe.COUNTRIES.get(f[k.replace('name', 'country')]['value'].lower())
            if land == '643' and not {'inn', 'other'} & epe.split_party(name).keys() and not (inn and f[inn]['value']) and (known := self.memory.inn(name)):
                f[inn or k].update(value=known if inn else f'{name}, ИНН {known}', status='thought', note='ИНН этой компании взят из ваших прошлых ответов и поручений')
        reserve = [n for n in self.engine.by.names if n != model['title']]
        return {**r, 'ai': ' и '.join(dict.fromkeys(self.engine.by.names)), 'reserve': reserve and f'{self.engine.remote.problem} Работала запасная модель {reserve[0]} на этом компьютере.' or ''}

    def set_company(self, company):
        self.company = ' '.join(company.split())[:200]
        self.save_settings()

    def save_settings(self):
        with open(self.settings_path, 'w', encoding='utf-8') as f:
            json.dump({'company': self.company, 'signer': self.signer, 'transport': self.transport, 'list': self.contracts.path, 'folder': self.contracts.chosen}, f, ensure_ascii=False)

    def xml(self, values, numbers, signer, transport, o=None):
        """Файл поручения для Контура. Кто подписывает и транспорт запоминаются до следующего раза."""
        self.remember(signer, transport)
        return self._built(values, numbers, self.signer, self.transport, o)

    def _built(self, values, numbers, signer, transport, o):
        x = o and o.get('xml')
        r = epe.build(values, numbers, signer, transport, {**self.memory.facts['members'], **(gotovyj.members(x) if x else {})} or None, VERSION, base=(x, o['source'], gotovyj.boxes(x)) if x else None, unsigned=bool(o and o['result'].get('partner')))
        return {k: r[k] for k in ('name', 'xml', 'stop', 'notes')}

    def partner_xml(self, values, numbers, signer, transport, o=None):
        """Файл поручения для партнёра: подписывает его сотрудник, поэтому нашего подписанта программа не меняет."""
        r = self._built(values, numbers, ' '.join(signer.split())[:200], transport if transport in epe.TRANSPORT else '4', o)
        if partner.mine(values.get('client', ''), self.company):
            r = {'name': '', 'xml': None, 'stop': ['Клиент: здесь стоит наша компания, а нужен партнёр', *r['stop']], 'notes': []}
        elif self.company and values.get('forwarder_details') and not partner.mine(values['forwarder_details'], self.company):
            r['notes'].insert(0, 'Экспедитором в поручении стоит не наша компания, проверьте.')
        return r

    def draft(self, place, values, numbers, signer, transport):
        """Черновик поручения сразу в Контуре."""
        self.remember(signer, transport)
        return self.kontur.draft(place, values, numbers, self.signer, self.transport, VERSION)

    def issue(self, o, data):
        """Человек проверил поручение и забирает его: поля запоминаются для похожих перевозок. Когда забраны все, идёт отсчёт до забывания документов."""
        if o:
            o.update(issued=True, edit={**(o['edit'] or {}), **{k: data[k] for k in ('values', 'containers', 'remarks') if k in data}})
            self.memory.add(o['id'], data['values'], None if o.get('xml') else o['result']['fields'], o['docs'])  # правка готового файла не ошибка ИИ, учиться на ней нечему
        if all(x['issued'] for x in self.orders if x['state'] == 'ready'):
            self.issued = time.time()

    def asks(self, o):
        """Вопросы к сотруднику по открытому поручению. Ответ может снять вопрос, поэтому они каждый раз считаются заново."""
        return voprosy.ask(o, current(o)['values'], o.get('deal') or o['docs'], self.memory.facts) if o and o['state'] == 'ready' and o['result'] else []

    def answer(self, id, question, reply):
        o = self.order(id)
        q = next((x for x in self.asks(o) if x['id'] == question), None)
        if q:
            now = current(o)
            change, fact = voprosy.answer(q, reply, now['values'])
            if fact:
                self.memory.note(fact)
            self.remarks(o['id'], {**now['values'], **change}, now['containers'])
            o['answered'].add(question)

    def remarks(self, id, values, numbers):
        """Замечания после исправления. Исправленное держит программа, поэтому между поручениями пачки можно переходить."""
        self.issued = self.issued and time.time()  # черновик ещё правят, отсчёт начинается заново
        o = self.order(id)
        out = [*gotovyj.doubts(o['xml'], values), *um.check.remarks(values, numbers)] if o and o.get('xml') else um.remarks(o and o['result']['fields'], values, numbers, o['docs'] if o else [], o and o['result'].get('partner') or self.company, o['result']['notes'] if o else ())
        if o:
            o['edit'] = {'values': values, 'containers': numbers, 'remarks': out}
        return out

    def bundle(self):
        """Все готовые поручения одним архивом. Запоминаются только те, которые человек открывал."""
        out, names = io.BytesIO(), set()
        with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
            for o in [o for o in self.orders if o['state'] == 'ready']:
                now, name = current(o), output.file_name(current(o)['values'], o['title'])
                name = next(x for x in itertools.chain([name], (f'{name} ({i})' for i in itertools.count(2))) if x not in names)
                names.add(name)
                z.writestr(name + '.xlsx', output.excel(now['values'], now['containers'], now['remarks'], o['result']['fields']))
                if o['seen']:
                    self.issue(o, now)
                o['issued'] = True
        self.issued = time.time()
        return out.getvalue()

    def remember(self, signer, transport):
        self.signer, self.transport = ' '.join(signer.split())[:200], transport if transport in epe.TRANSPORT else '4'
        self.save_settings()

    def fill(self, again=''):
        """Готовит поручения. В пачке готовые остаются, кроме того, которое просят прочитать заново."""
        with self.lock:
            if (ready := self.finished(self.docs)) and not self.job:
                deal = [(y['name'], y['text']) for y in self.docs if not y['past']]
                self.orders = [{'id': secrets.token_hex(8), 'title': f'Поручение № {x["past"].get("number", "")}', 'docs': [], 'note': '', 'state': 'ready', 'result': self.rework(x, deal, self.partner), 'error': '', 'edit': None,
                                'place': {}, 'issued': False, 'seen': False, 'xml': x['xml'], 'source': x['past'], 'deal': deal} for x in ready]
                self.error, self.issued = '', 0
                return
            model, units = self.engine.model(), self.group()['units'] or [{'title': '', 'docs': [], 'note': ''}]  # без документов: только прошлое поручение за образец
            if self.job or not self.docs or not model:
                return
            orders = []
            for u in units:
                old = len(units) > 1 and next((o for o in self.orders if o['docs'] == u['docs']), None) or {}
                fresh = {'id': old.get('id') or secrets.token_hex(8), 'title': u['title'], 'docs': u['docs'], 'note': u['note'], 'state': 'wait', 'result': None, 'error': '', 'edit': None,
                         'place': old.get('place') or {}, 'issued': False, 'seen': False}  # place: черновик этого поручения в Контуре
                orders.append(old if old.get('state') == 'ready' and old['id'] != again else fresh)
            self.orders, self.error, self.cancel, self.issued = orders, '', False, 0
            self.job = {'stage': 'Запускаю ИИ', 'part': 0, 'started': time.time(), 'no': 1, 'of': 1}
            samples = [x['past'] for x in self.docs if x['past']] if len(units) == 1 else []  # в пачке каждое поручение само ищет похожее в памяти
        threading.Thread(target=self._fill, args=(model, orders, samples), daemon=True).start()

    def _fill(self, model, orders, samples):
        def progress(stage, part):
            if self.job:
                self.job.update(stage=stage, part=round(part, 3))
        todo, failed = [o for o in orders if o['state'] == 'wait'], 0
        for i, o in enumerate(todo, 1):
            start, o['state'] = time.time(), 'now'
            self.job.update(stage='Запускаю ИИ', part=0, no=i, of=len(todo))
            try:
                batch = [current(x)['values'] for x in orders if x['state'] == 'ready']
                them = self.customer(o['docs'], self.partner)
                result = {**self.infer(model, o['docs'], progress, lambda: self.cancel, samples, batch, o['note'], them), 'partner': them, 'seconds': round(time.time() - start)}
                with self.lock:
                    o['result'], o['state'], failed = result, 'ready', 0
            except Exception as e:
                if not isinstance(e, (llm.AIError, partner.Unknown)):
                    zhurnal.fault('поручение')
                text = str(e) if isinstance(e, (llm.AIError, partner.Unknown)) else f'Внутренняя ошибка: {type(e).__name__}. Попробуйте ещё раз.'
                failed += 1
                o['state'], o['error'] = ('wait', '') if self.cancel else ('error', text)
                if len(orders) == 1 or self.cancel or failed > 1:  # два раза подряд: дело не в документах
                    self.error = text
                    break
        self.job = None


def current(o):
    """Поля, контейнеры и замечания готового поручения вместе с исправлениями человека."""
    r = o['result']
    return {'values': {k: f['value'] for k, f in r['fields'].items()}, 'containers': r['containers'], 'remarks': r['remarks'], **(o['edit'] or {})}


class Handler(http.server.BaseHTTPRequestHandler):
    server_version, sys_version = 'Poruchenie', ''
    app = None

    def log_message(self, *a):
        pass

    def reply(self, body, kind='application/json; charset=utf-8', status=200, headers=()):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        for k, v in (('Content-Type', kind), ('Content-Length', str(len(body))), ('Cache-Control', 'no-store'),
                     ('X-Content-Type-Options', 'nosniff'), ('X-Frame-Options', 'DENY'), ('Referrer-Policy', 'no-referrer'), *headers):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        """На общем сервере чужой сотрудник тоже может обратиться к этому порту, поэтому нужен ключ."""
        if self.headers.get('Host') != f'127.0.0.1:{self.server.server_port}':
            return False
        cookies = dict(c.strip().partition('=')[::2] for c in (self.headers.get('Cookie') or '').split(';'))
        return secrets.compare_digest(cookies.get(f'k{self.server.server_port}', '').encode(), self.app.token.encode())

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        key = urllib.parse.parse_qs(url.query).get('k', [''])[0]
        if url.path == '/' and secrets.compare_digest(key.encode(), self.app.token.encode()):
            return self.reply(b'', status=303, headers=[('Location', '/'), (
                'Set-Cookie', f'k{self.server.server_port}={self.app.token}; HttpOnly; SameSite=Strict; Path=/')])
        if not self.allowed():
            return self.reply('Откройте программу значком «Поручение экспедитору».'.encode(), 'text/plain; charset=utf-8', 403)
        self.app.seen = time.time()
        if url.path == '/':
            with open(os.path.join(HERE, 'ui.html'), 'rb') as f:
                return self.reply(f.read(), 'text/html; charset=utf-8', headers=[(
                    'Content-Security-Policy', "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; img-src data:; form-action 'none'")])
        if url.path == '/api/state':
            return self.reply(self.app.state(urllib.parse.parse_qs(url.query).get('o', [''])[0]))
        if url.path == '/api/list/file':
            try:
                return self.reply(spisok.load(self.app.contracts.path), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
            except spisok.ListError as e:
                return self.reply({'error': str(e)}, status=409)
        self.reply({'error': 'нет такой страницы'}, status=404)

    def do_POST(self):
        size = int(self.headers.get('Content-Length') or 0)
        # X-Poruchenie браузер не даст отправить с чужого сайта
        if not self.allowed() or not self.headers.get('X-Poruchenie'):
            return self.reply({'error': 'нет доступа'}, status=403)
        if size > MAX_BODY:
            self.close_connection = True
            return self.reply({'error': f'файл больше {MAX_BODY // 1024 ** 2} МБ'}, status=413)
        app, body = self.app, self.rfile.read(size)
        app.seen = time.time()
        path = self.path
        try:
            name = urllib.parse.unquote(self.headers.get('X-Name', ''))
            if path == '/api/memory/add':
                return self.reply(app.learn(name, body))
            if path == '/api/compare':
                return self.reply(app.compare(self.headers.get('X-Order', ''), body))
            if path in ('/api/file', '/api/list/add'):
                files, bad = reader.unpack(name, body)
                for name, content, folder in files:
                    try:
                        app.add(name, content, folder) if path == '/api/file' else app.contracts.add(name, content)
                    except reader.ReadError as e:
                        if len(files) + len(bad) == 1:
                            raise
                        bad.append(f'{name}: {e}')
                return self.reply({'bad': bad})  # что не прочиталось из архива
            data = json.loads(body or b'{}')
            if path == '/api/remove':
                app.remove(data['name'])
            elif path == '/api/where':
                app.where = {**{k: v for k, v in app.where.items() if k != data['name']}, **({data['name']: data['to']} if data['to'] else {})}
            elif path == '/api/deal':
                app.deals = {**{k: v for k, v in app.deals.items() if k != data['order']}, **({data['order']: data['to']} if data['to'] else {})}
            elif path == '/api/single':
                app.single, app.where, app.deals = bool(data['on']), {}, {}
            elif path == '/api/company':
                app.set_company(data['company'])
            elif path == '/api/partner':
                if not app.job:
                    app.partner = {'мы': False, 'партнёр': ' '.join(str(data.get('name') or '').split())[:300]}.get(data.get('who'))
            elif path == '/api/answer':
                try:
                    app.answer(data.get('order', ''), data['question'], data['reply'])
                except voprosy.Wrong as e:
                    return self.reply({'error': str(e)}, status=422)
            elif path == '/api/swap':
                app.swap(data.get('order', ''))
            elif path == '/api/fill':
                app.fill(data.get('order', ''))
            elif path == '/api/cancel':
                app.cancel = True
            elif path == '/api/reset':
                if not app.job:
                    app.reset()
            elif path == '/api/remarks':
                return self.reply(app.remarks(data.get('order', ''), data['values'], data['containers']))
            elif path == '/api/issue':
                app.issue(app.order(data.get('order', '')), data)
            elif path == '/api/memory/clear':
                app.memory.clear()
                app.bot.issued.clear()
            elif path == '/api/memory/learned':
                return self.reply(app.memory.learned())
            elif path == '/api/memory/forget':
                app.memory.forget(str(data.get('uid', '')))
                return self.reply(app.memory.learned())
            elif path == '/api/excel':
                o = app.order(data.get('order', ''))
                app.issue(o, data)
                return self.reply(output.excel(data['values'], data['containers'], data['remarks'], o and o['result']['fields']),
                                  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
            elif path == '/api/bundle':
                return self.reply(app.bundle(), 'application/zip')
            elif path == '/api/xml':
                o = app.order(data.get('order', ''))
                r = (app.partner_xml if o and o['result'].get('partner') else app.xml)(data['values'], data['containers'], data['signer'], data['transport'], o)
                if r['xml']:
                    app.issue(app.order(data.get('order', '')), data)
                return self.reply({**r, 'xml': r['xml'] and r['xml'].decode()})
            elif path == '/api/draft':
                o = app.order(data.get('order', ''))
                if o and o['result'].get('partner'):
                    return self.reply({'error': 'Это поручение партнёра. Скачайте XML и отправьте ему: черновик в нашем Контуре здесь не подходит.'}, status=409)
                r = app.draft(o['place'] if o else {}, data['values'], data['containers'], data['signer'], data['transport'])
                app.issue(o, data)
                return self.reply(r)
            elif path == '/api/kontur/on':
                app.kontur.connect(data.get('client', ''), data.get('secret', ''))
            elif path == '/api/kontur/orgs':
                app.kontur.load()
            elif path == '/api/kontur/org':
                app.kontur.choose(data['box'])
            elif path == '/api/kontur/off':
                app.kontur.disconnect()
            elif path == '/api/exam':
                app.exam.start()
            elif path == '/api/exam/stop':
                app.exam.cancel = True
            elif path == '/api/log':
                return self.reply({'text': zhurnal.read()})
            elif path == '/api/computer':
                return self.reply(komputer.look())
            elif path == '/api/move/save':
                one = bool(data.get('one') or data.get('setup'))
                to = data.get('path') or choose('Куда сохранить файл для переноса', kind='exe' if one else 'zip', save=perenos.name(one))
                if not to:
                    return self.reply({})
                setup = data.get('setup') or one and perenos.installer(VERSION) or ''
                done = perenos.save(app, to, VERSION, setup)
                if setup and not data.get('setup'):
                    os.remove(setup)  # он уже внутри собранного файла
                return self.reply(done)
            elif path == '/api/move/load':
                file = data.get('path') or choose('Выберите файл «Перенос программы»', kind='zip')
                if not file:
                    return self.reply({})
                need = any('/' not in n for n in perenos.look(file)[2]) and not app.contracts.path
                folder = data.get('folder') or need and choose('Выберите папку, куда положить список договоров и сами договоры', folder=True) or ''
                if need and not folder:
                    return self.reply({})
                done = perenos.load(app, file, folder)
                app.unpacked()
                return self.reply(done)
            elif path == '/api/find':
                app.search.ask(data['query'])
            elif path == '/api/find/add':
                if folder := data.get('path') or choose('Выберите папку, в которой искать документы', folder=True):
                    app.search.add(folder)
            elif path == '/api/find/remove':
                app.search.remove(data['path'])
                app.bot.closed_folder(data['path'])
            elif path == '/api/find/share':
                app.search.share(data['path'], data.get('role', ''), bool(data.get('on')))
            elif path == '/api/find/open':
                app.search.reveal(data['id'], data.get('folder'))
            elif path == '/api/move/skip':
                app.unpacked()
            elif path == '/api/ai/check':
                app.engine.remote.check(data['url'], data.get('key', ''), data.get('model', ''))
            elif path == '/api/ai/on':
                app.engine.remote.turn_on()
            elif path == '/api/ai/off':
                app.engine.remote.turn_off(data.get('forget', False))
            elif path == '/api/download':
                app.download.start(next(m for m in llm.MODELS if m['id'] == data['id']))
            elif path == '/api/download-stop':
                app.download.stop()
            elif path == '/api/list/choose':
                if chosen := choose('Выберите файл «Список договоров»'):
                    app.contracts.set_path(chosen)
            elif path == '/api/list/choose-folder':
                if chosen := choose('Выберите папку, где хранить договоры', folder=True):
                    app.contracts.set_folder(chosen)
            elif path == '/api/list/folder':
                app.contracts.set_folder(data['path'])
            elif path == '/api/list/path':
                app.contracts.set_path(data['path'])
            elif path == '/api/list/write':
                app.contracts.write(data['id'], data['row'], data['values'], data['seen'], data['force'])
            elif path == '/api/list/skip':
                app.contracts.skip(data['id'])
            elif path == '/api/list/cancel':
                app.contracts.cancel = True
            elif path == '/api/bot/on':
                app.bot.turn_on(data.get('token', ''))
            elif path == '/api/bot/off':
                app.bot.turn_off(data.get('forget', False))
            elif path == '/api/bot/allow':
                app.bot.allow(int(data['id']), data.get('name', ''), data.get('role', ''))
            elif path == '/api/bot/role':
                app.bot.let(int(data['id']), data.get('role', ''), bool(data.get('sure')))
            elif path == '/api/bot/switch':
                app.bot.switch(int(data['id']), data.get('what', ''), bool(data.get('on')))
            elif path == '/api/bot/folder':
                app.bot.open_folder(int(data['id']), data.get('path', ''), bool(data.get('on')))
            elif path == '/api/bot/remove':
                app.bot.remove(int(data['id']), bool(data.get('sure')))
            elif path == '/api/startup':
                zapusk.set(bool(data.get('on')))
            elif path == '/api/quit':
                self.reply({})
                return threading.Thread(target=self.server.shutdown).start()
            else:
                return self.reply({'error': 'нет такой команды'}, status=404)
            self.reply({})
        except reader.ReadError as e:
            self.reply({'error': str(e)}, status=422)
        except (spisok.ListError, bot.BotError, kontur.KonturError, llm.AIError) as e:
            self.reply({'error': str(e)}, status=409)
        except (KeyError, ValueError, TypeError, StopIteration):
            self.reply({'error': 'неверный запрос'}, status=400)


def message(text):
    if os.name == 'nt':
        ctypes.windll.user32.MessageBoxW(None, text, 'Поручение экспедитору', 0x40)
    elif sys.platform == 'darwin':
        subprocess.run(['osascript', '-e', 'on run a', '-e', 'display dialog (item 1 of a) buttons {"OK"} default button 1', '-e', 'end run', text])
    else:
        print(text, flush=True)


def choose(title, folder=False, kind='xlsx', save=''):
    """Обычное окно выбора файла Excel (или архива) либо папки. save: имя нового файла, тогда это окно «Сохранить как». Пустая строка: человек передумал."""
    if sys.platform == 'darwin':
        types = {'xlsx': '"org.openxmlformats.spreadsheetml.sheet", "org.openxmlformats.spreadsheetml.sheet.macroenabled"', 'zip': '"public.zip-archive", "com.microsoft.windows-executable"'}.get(kind)
        what = (f'folder with prompt "{title}"' if folder else f'file name with prompt "{title}" default name "{save}"' if save else f'file with prompt "{title}" of type {{{types}}}')
        return subprocess.run(['osascript', '-e', 'activate', '-e', f'POSIX path of (choose {what})'], capture_output=True, text=True).stdout.strip()
    if os.name != 'nt':
        return ''
    P, D, W = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_wchar_p

    class OpenFileName(ctypes.Structure):
        _fields_ = [('size', D), ('owner', P), ('instance', P), ('filter', P), ('custom', P), ('max_custom', D), ('filter_index', D), ('file', P),
                    ('max_file', D), ('file_title', P), ('max_title', D), ('folder', P), ('title', W), ('flags', D),
                    ('offset', ctypes.c_uint16), ('extension', ctypes.c_uint16), ('default', P), ('data', P), ('hook', P), ('template', P),
                    ('reserved', P), ('reserved2', D), ('flags_ex', D)]

    class BrowseInfo(ctypes.Structure):
        _fields_ = [('owner', P), ('root', P), ('name', P), ('title', W), ('flags', D), ('callback', P), ('data', P), ('image', ctypes.c_int)]
    session = D()
    ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(session))
    if not session.value:  # программу запустил планировщик, окно открылось бы там, где его никто не видит
        raise spisok.ListError('Программа запущена без экрана, поэтому окно выбора не откроется. Впишите путь вручную.')
    u, shell, ole = ctypes.windll.user32, ctypes.windll.shell32, ctypes.windll.ole32
    u.CreateWindowExW.restype = shell.SHBrowseForFolderW.restype = P
    # невидимое окно поверх остальных: иначе окно выбора может открыться позади браузера
    owner = u.CreateWindowExW(0x88, 'Static', '', 0x80000000, u.GetSystemMetrics(0) // 4, u.GetSystemMetrics(1) // 5, 0, 0, None, None, None, None)
    u.SetForegroundWindow(P(owner))
    path = ctypes.create_unicode_buffer(4096)
    ole.OleInitialize(None)
    try:
        if folder:
            item = shell.SHBrowseForFolderW(ctypes.byref(BrowseInfo(owner=owner, name=ctypes.cast(path, P), title=title, flags=0x51)))
            path.value = ''
            if item:
                shell.SHGetPathFromIDListW(P(item), path)
                ole.CoTaskMemFree(P(item))
            return path.value
        kinds = ctypes.create_unicode_buffer('Программа\0*.exe\0\0' if kind == 'exe' else 'Архив ZIP\0*.zip\0\0' if save else 'Файл переноса\0*.zip;*.exe\0\0' if kind == 'zip' else 'Excel\0*.xlsx;*.xlsm\0\0')
        path.value, end = save, ctypes.create_unicode_buffer('exe' if kind == 'exe' else 'zip')
        o = OpenFileName(size=ctypes.sizeof(OpenFileName), owner=owner, filter=ctypes.cast(kinds, P), file=ctypes.cast(path, P), max_file=4096, default=ctypes.cast(end, P) if save else None,
                         title=title, flags=0x8080E if save else 0x8180C)  # файл должен существовать, а при сохранении спросить о замене; рабочую папку не менять
        return path.value if (ctypes.windll.comdlg32.GetSaveFileNameW if save else ctypes.windll.comdlg32.GetOpenFileNameW)(ctypes.byref(o)) else ''
    finally:
        ole.OleUninitialize()
        u.DestroyWindow(P(owner))


def open_browser(url):
    if '--no-browser' in sys.argv:
        return
    if sys.platform == 'darwin':
        return subprocess.run(['open', url])
    if os.name != 'nt':
        return print(url, flush=True)
    for base in ('ProgramFiles(x86)', 'ProgramFiles', 'LOCALAPPDATA'):
        for exe in (r'Microsoft\Edge\Application\msedge.exe', r'Google\Chrome\Application\chrome.exe',
                    r'Yandex\YandexBrowser\Application\browser.exe', r'Mozilla Firefox\firefox.exe'):
            p = os.path.join(os.environ.get(base, ''), exe)
            if os.path.exists(p):
                return subprocess.Popen([p, url])
    try:
        os.startfile(url)
    except OSError:
        message('Не нашёлся браузер. Нужен Edge, Chrome или Firefox.')


def only_copy():
    """Занимает файл, пока программа работает. None: копия уже запущена. Если программа упадёт, Windows освободит файл сама."""
    f = open(os.path.join(llm.data_dir(), 'zapusk.lock'), 'a+b')
    try:
        if os.name == 'nt':
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except OSError:
        f.close()


def working_url(run_file):
    """Адрес уже открытой программы, если она отвечает."""
    try:
        with open(run_file, encoding='utf-8') as f:
            url = json.load(f)['url']
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor())
        with opener.open(url, timeout=5) as r:
            return url if r.headers.get('Server', '').startswith('Poruchenie') and r.status == 200 else None
    except (OSError, ValueError, KeyError):
        return None


def main():
    run_file, stop = os.path.join(llm.data_dir(), 'zapushcheno.json'), time.time() + 60
    while not (lock := only_copy()):  # на значок нажали ещё раз, пока программа открыта, открывается или закрывается
        if url := working_url(run_file):
            return open_browser(url)
        if time.time() > stop:
            return message('Программа уже запущена, но не отвечает. Выйдите из Windows и войдите снова.')
        time.sleep(0.5)
    if os.name == 'nt':  # по этой метке установщик понимает, что программа открыта
        ctypes.windll.kernel32.CreateMutexW(None, False, 'PoruchenieEkspeditoru')
    zhurnal.watch()
    zhurnal.note(f'программа {VERSION} открыта, {sys.platform}')
    zapusk.mend()
    app = Handler.app = App()
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    server.daemon_threads = True
    url = f'http://127.0.0.1:{server.server_port}/?k={app.token}'
    with open(run_file, 'w', encoding='utf-8') as f:
        json.dump({'url': url}, f)
    open_browser(url)

    def watch():
        while time.time() - app.seen < QUIT_SECONDS or app.job or app.contracts.now or app.download.active or app.exam.now or app.bot.on:
            app.forget()
            time.sleep(10)
        server.shutdown()
    threading.Thread(target=watch, daemon=True).start()
    if app.bot.on:
        app.bot.start()
    try:
        server.serve_forever()
    finally:
        app.bot.stop()
        app.search.stop()
        app.engine.stop()
        os.remove(run_file)
        zhurnal.note('программа закрыта')
        lock.close()


if __name__ == '__main__':
    zapusk.guard() if '--fon' in sys.argv else main()
