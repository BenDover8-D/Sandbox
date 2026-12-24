"""Ложный Контур для проверок: вход и черновики так, как описано в документации API Диадока. Настоящая сеть и ключи не нужны."""
import base64
import http.server
import json
import os
import threading
import urllib.parse
import uuid

from lxml import etree

# официальная схема ФНС, взята с https://developer.kontur.ru/doc/diadoc-api/xsd/
RULES = etree.parse(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tests', 'ON_POREXPKLT_1_958_05_05_01_01.xsd'))
SCHEMA, SCH, USCH = etree.XMLSchema(RULES), '{http://purl.oclc.org/dsdl/schematron}', 'http://www.unisoftware.ru/schematron-extensions'


def problems(xml, name):
    """Что в файле не так по официальной схеме: сначала она сама, потом условия «поле обязательно, если…», которые записаны в ней отдельно."""
    x = etree.fromstring(xml)
    SCHEMA.validate(x)
    found = [e.message for e in SCHEMA.error_log]
    functions = {(USCH, 'getFileName'): lambda c: name, (USCH, 'iif'): lambda c, test, yes, no: yes if test else no}
    for rule in RULES.iter(SCH + 'rule'):
        for test in rule.iter(SCH + 'assert'):
            ok = etree.XPath(test.get('test'), namespaces={'usch': USCH}, extensions=functions)
            found += [' '.join(''.join(test.itertext()).split()) for y in x.iter(rule.get('context')) if not ok(y)]
    return found


def org(name, inn, kpp, **more):
    box = uuid.uuid4()
    return {'OrgId': str(uuid.uuid4()), 'Inn': inn, 'Kpp': kpp, 'FullName': name, 'ShortName': name, 'JoinedDiadocTreaty': True, 'IsTest': False, 'IsRoaming': False, 'ReadyForEpdStatus': 'Ready',
            'Boxes': [{'BoxId': f'{box.hex}@diadoc.ru', 'BoxIdGuid': str(box), 'Title': name}], 'FnsParticipantId': f'2BM-{inn}-{kpp}-202401010000000000000', **more}


class Kontur:
    def __init__(self):
        self.client, self.secret = 'proba', 'a+b/c= d'  # в настоящем секрете тоже бывают + / =
        self.answer, self.access, self.refresh = 'authorization_pending', '', ''  # answer: что ответить, пока человек не нажал «Разрешить»
        self.mine, self.others = [org('ООО «Наша Логистика Тест»', '9900001010', '990001011')], [org('АО «Магистраль-Тест»', '9900002021', '990001022')]
        self.drafts, self.done, self.calls, self.fail = {}, {}, [], []  # drafts: {номер: черновик}, fail: ответы, которые надо дать вместо настоящих
        fake = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, code, body, **headers):
                body = (body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)).encode()
                self.send_response(code)
                for k, v in {**headers, 'Content-Length': str(len(body))}.items():
                    self.send_header(k.replace('_', '-'), v)
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self.handle_api({})

            def do_POST(self):
                body = self.rfile.read(int(self.headers['Content-Length'])).decode()
                if self.path.startswith('/connect/'):
                    assert self.headers['Content-Type'] == 'application/x-www-form-urlencoded'
                    return self.reply(*fake.login(self.path, dict(urllib.parse.parse_qsl(body))))
                self.handle_api(json.loads(body))

            def handle_api(self, body):
                url = urllib.parse.urlsplit(self.path)
                fake.calls.append((url.path, body))
                if fake.fail:
                    code, text, headers = fake.fail.pop(0)
                    return self.reply(code, text, **headers)
                if self.headers['Authorization'] != f'Bearer {fake.access}' or not fake.access:
                    return self.reply(401, 'Invalid auth token')
                self.reply(*getattr(fake, url.path.rpartition('/')[2])(dict(urllib.parse.parse_qsl(url.query)), body))
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.daemon_threads = True
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()

    # так отвечает вход Контура
    def login(self, path, p):
        if (p['client_id'], p['client_secret']) != (self.client, self.secret):
            return 400, {'error': 'invalid_client'}
        if path == '/connect/deviceauthorization':
            assert {'offline_access', 'Diadoc.PublicAPI'} <= set(p['scope'].split())
            return 200, {'device_code': 'device', 'user_code': 'BDWPHQPK', 'verification_uri': self.url + '/device', 'verification_uri_complete': self.url + '/device?user-code=BDWPHQPK',
                         'interval': 0.2, 'expires_in': 300}
        if p['grant_type'] == 'refresh_token':
            if p['refresh_token'] != self.refresh:
                return 400, {'error': 'invalid_grant'}
        elif p['grant_type'] != 'urn:ietf:params:oauth:grant-type:device_code' or p['device_code'] != 'device' or self.answer:
            return 400, {'error': self.answer or 'invalid_grant'}
        self.access, self.refresh = 'access-' + uuid.uuid4().hex, 'refresh-' + uuid.uuid4().hex  # старый ключ обновления больше не действует
        return 200, {'access_token': self.access, 'refresh_token': self.refresh, 'token_type': 'Bearer', 'expires_in': 86400}

    # так отвечает Диадок
    def GetMyOrganizations(self, q, body):
        assert q == {'autoRegister': 'false'}
        return 200, {'Organizations': self.mine}

    def GetOrganizationsByInnKpp(self, q, body):
        return 200, {'Organizations': [o for o in self.mine + self.others if o['Inn'] == q['inn'] and q.get('kpp', o['Kpp']) == o['Kpp']]}

    def PostMessage(self, q, body):
        if q['operationId'] in self.done:
            return 200, self.done[q['operationId']]
        assert body['IsDraft'] is True and not body.get('DelaySend') and 'LockDraft' not in body, 'настоящая отправка'
        doc, = body['DocumentAttachments']
        assert {k: doc[k] for k in ('TypeNamedId', 'Function', 'Version')} == {'TypeNamedId': 'LogisticsForwardingOrder', 'Function': 'default', 'Version': 'kl_porek_wt3_05_02_01'}
        assert list(doc['SignedContent']) == ['Content']  # подписи нет
        boxes = {o['Boxes'][0]['BoxId']: o for o in self.mine + self.others}
        if boxes.get(body['FromBoxId']) not in self.mine:
            return 403, 'Access to Box is denied'
        if body.get('ToBoxId') and boxes[body['ToBoxId']].get('Sociability') == 'CounteragentsOnly':
            return 409, 'Организация принимает документы только от контрагентов'
        xml = base64.b64decode(doc['SignedContent']['Content'])
        name = etree.fromstring(xml).get('ИдФайл')
        bad = problems(xml, name)
        if body.get('StrictDraftValidation', True) and bad:
            return 400, 'XML не соответствует схеме: ' + bad[0]
        id, entity = str(uuid.uuid4()), str(uuid.uuid4())
        if old := body.get('FromDraftId'):
            if old not in self.drafts:
                return 404, 'Черновик не найден'
            if self.drafts[old]['gone'] or self.drafts[old]['entity'] != doc['FromDraftDocumentId']:
                return 409, 'Исходный черновик уже утилизирован'
            self.drafts[old]['gone'], entity = True, doc['FromDraftDocumentId']
        self.drafts[id] = {'xml': xml, 'entity': entity, 'to': body.get('ToBoxId'), 'from': body['FromBoxId'], 'gone': False, 'problems': bad}
        self.done[q['operationId']] = {'MessageId': id, 'MessageType': 'Draft', 'IsDraft': True, 'FromBoxId': body['FromBoxId'], 'ToBoxId': body.get('ToBoxId', ''),
                                       'Entities': [{'EntityType': 'Attachment', 'EntityId': entity, 'ParentEntityId': '', 'AttachmentType': 'LogisticsForwardingOrder',
                                                     'FileName': name + '.xml'}]}
        return 200, self.done[q['operationId']]

    @property
    def live(self):
        """Черновики, которые сейчас видит человек."""
        return [d for d in self.drafts.values() if not d['gone']]
