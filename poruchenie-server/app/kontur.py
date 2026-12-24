"""Черновик поручения в Контуре через официальный API Диадока, https://developer.kontur.ru/doc/diadoc-api
Программа только создаёт черновики в ящике своей организации. Подписывать и отправлять она не умеет, экспедитор черновика не видит."""
import base64
import http.client
import json
import os
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

import certifi

import epe
import llm

API = os.environ.get('KONTUR_API', 'https://diadoc-api.kontur.ru')
LOGIN = os.environ.get('KONTUR_LOGIN', 'https://identity.kontur.ru')
WEB = 'https://diadoc.kontur.ru'
SCOPE = 'openid profile offline_access Diadoc.PublicAPI'
KIND = {'TypeNamedId': 'LogisticsForwardingOrder', 'Function': 'default', 'Version': 'kl_porek_wt3_05_02_01'}
KEEP = ('client', 'secret', 'access', 'refresh', 'until', 'org')
READY = {'Ready': 0, 'UndefinedEpdStatus': 1, 'NotReady': 3}  # какой из ящиков экспедитора выбрать
OFFLINE = 'С этого компьютера нет связи с Контуром. Проверьте интернет, а если включён VPN, попробуйте без него.'
AGAIN = 'Контур просит войти заново. Откройте вкладку «Контур» и нажмите «Подключить».'
LOGIN_WHY = {'invalid_client': 'Контур не узнал ключ. Проверьте, что Client ID и Client Secret скопированы целиком, а в интеграции выбран способ «Device».',
             'unauthorized_client': 'Для этой интеграции выбран другой способ входа. Создайте новую со способом «Device».',
             'invalid_scope': 'Эта интеграция создана не для Диадока. Создайте новую и выберите сервис «Диадок».',
             'access_denied': 'На странице Контура доступ не разрешили.', 'expired_token': 'Время на подтверждение вышло. Нажмите «Подключить» ещё раз.'}


class KonturError(Exception):
    """Текст ошибки показывается на странице программы и в чате."""


class ApiError(KonturError):
    def __init__(self, code, text):
        super().__init__({0: OFFLINE, 400: f'Контур не принял поручение: {text}', 402: 'Для этого ящика не оплачен доступ к API Контура.',
                          403: f'Контур не дал доступа к ящику. У сотрудника, под которым подключена программа, должно быть право создавать документы. {text}',
                          **dict.fromkeys((204, 429), 'Контур просит подождать. Попробуйте ещё раз через минуту.')}.get(code, f'Контур ответил ошибкой {code}. {text}').strip())
        self.code, self.text = code, text


class _Stay(urllib.request.HTTPRedirectHandler):
    """Ключ не должен уйти на другой адрес вслед за перенаправлением."""

    def redirect_request(self, *a):
        return None


def _org(o):
    return {'box': o['Boxes'][0]['BoxId'], 'name': o.get('ShortName') or o['FullName'], 'inn': o['Inn'], 'kpp': o.get('Kpp') or '', 'member': o.get('FnsParticipantId') or '',
            'test': bool(o.get('IsTest') or o.get('JoinedDiadocTreaty') is False), 'ready': o.get('ReadyForEpdStatus') or '',
            'closed': bool(o.get('LiquidationDate') or o.get('DisconnectionFromOperatorDate'))}


class Kontur:
    def __init__(self):
        self.path = os.path.join(llm.data_dir(), 'kontur.json')
        try:
            with open(self.path, encoding='utf-8') as f:
                saved = json.load(f)
        except (OSError, ValueError):
            saved = {}
        self.client, self.secret, self.access, self.refresh = (str(saved.get(k) or '') for k in KEEP[:4])
        self.until, self.org = saved.get('until') or 0, saved.get('org')  # until: когда обновить доступ, org: наша организация и её ящик
        self.orgs, self.ask, self.problem, self.lock = [], None, '', threading.RLock()  # ask: ждём, пока человек разрешит доступ на сайте Контура
        trust = ssl.create_default_context()
        trust.load_verify_locations(certifi.where())
        self.open = urllib.request.build_opener(urllib.request.HTTPSHandler(context=trust), _Stay()).open

    @property
    def on(self):
        return bool(self.access and self.org)

    def state(self):
        return {'on': self.on, 'key': bool(self.client), 'org': self.org and {k: self.org[k] for k in ('box', 'name', 'inn', 'test')}, 'problem': self.problem, 'web': WEB,
                'orgs': [{k: o[k] for k in ('box', 'name', 'inn', 'test')} for o in self.orgs], 'ask': self.ask and {k: self.ask[k] for k in ('url', 'code')}}

    def save(self):
        part = self.path + '.new'
        with open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w', encoding='utf-8') as f:  # ключ виден только этому пользователю
            json.dump({k: getattr(self, k) for k in KEEP}, f, ensure_ascii=False)
        os.replace(part, self.path)

    def _http(self, url, body, headers):
        try:
            with self.open(urllib.request.Request(url, body, headers), timeout=60) as r:
                return r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            try:
                return e.code, e.headers, e.read()
            except (OSError, http.client.HTTPException):
                return e.code, {}, b''
        except (OSError, http.client.HTTPException):
            return 0, {}, b''

    # Вход. Пароль программа не видит: человек входит на сайте Контура и разрешает ей доступ

    def _login(self, path, client, secret, **form):
        status, _, data = self._http(f'{LOGIN}/connect/{path}', urllib.parse.urlencode({'client_id': client, 'client_secret': secret, **form}).encode(),
                                     {'Content-Type': 'application/x-www-form-urlencoded'})
        try:
            r = json.loads(data)
        except ValueError:
            r = None
        return status, r if isinstance(r, dict) else {}

    def connect(self, client='', secret=''):
        client, secret = client.strip() or self.client, secret.strip() or self.secret
        if not client or not secret:
            raise KonturError('Впишите и Client ID, и Client Secret.')
        status, r = self._login('deviceauthorization', client, secret, scope=SCOPE)
        if status != 200:
            raise KonturError(LOGIN_WHY.get(r.get('error')) or (f'Контур ответил на вход ошибкой {status}.' if status else OFFLINE))
        url = r.get('verification_uri_complete') or r['verification_uri']
        if not url.startswith(LOGIN + '/'):
            raise KonturError('Контур прислал незнакомый адрес для входа, программа его не открывает.')
        self.problem, self.ask = '', {'url': url, 'code': r.get('user_code', ''), 'device': r['device_code'], 'every': float(r.get('interval') or 5),
                                      'stop': time.time() + int(r.get('expires_in') or 300), 'client': client, 'secret': secret}
        threading.Thread(target=self._wait, args=(self.ask,), daemon=True).start()

    def _wait(self, ask):
        why = 'expired_token'
        while time.time() < ask['stop']:
            time.sleep(ask['every'])
            status, r = self._login('token', ask['client'], ask['secret'], grant_type='urn:ietf:params:oauth:grant-type:device_code', device_code=ask['device'], scope=SCOPE)
            if self.ask is not ask:  # подключение начали заново или отменили
                return
            if status == 200:
                self.client, self.secret = ask['client'], ask['secret']
                self._keep(r)
                try:
                    self.load()
                except KonturError as e:
                    self.problem = str(e)
                self.ask = None
                return
            if r.get('error') == 'slow_down':
                ask['every'] += 5
            elif status and r.get('error') != 'authorization_pending':
                why = r.get('error')
                break
        if self.ask is ask:
            self.problem, self.ask = LOGIN_WHY.get(why, 'Контур не дал доступ. Нажмите «Подключить» ещё раз.'), None

    def _keep(self, r):
        """Доступ живёт сутки и обновляется через половину срока. Каждый раз Контур присылает новый ключ обновления, старый больше не действует."""
        self.access, self.refresh = r['access_token'], r.get('refresh_token') or ''
        self.until = time.time() + int(r.get('expires_in') or 3600) / 2
        self.save()

    def _token(self, renew=False):
        with self.lock:
            if renew or time.time() > self.until:
                status, r = self._login('token', self.client, self.secret, grant_type='refresh_token', refresh_token=self.refresh)
                if status == 200:
                    self._keep(r)
                elif not status or status >= 500:
                    raise ApiError(0, '')
                else:
                    self.access = self.refresh = ''
                    self.save()
            if not self.access:
                self.problem = AGAIN
                raise KonturError(AGAIN)
            return self.access

    def disconnect(self):
        self.ask, self.org, self.orgs, self.problem = None, None, [], ''
        self.client = self.secret = self.access = self.refresh = ''
        self.until = 0
        self.save()

    # Работа с ящиком

    def _api(self, path, body=None):
        data, renewed = body and json.dumps(body).encode(), False
        for attempt in range(6):
            status, headers, got = self._http(API + path, data, {'Authorization': 'Bearer ' + self._token(attempt and status == 401), 'Accept': 'application/json',
                                                                 **({'Content-Type': 'application/json; charset=utf-8'} if data else {})})
            if status == 200:
                return json.loads(got)
            if status == 401 and not renewed:
                renewed = True
            elif status in (204, 429):  # ещё не готово или запросов слишком много
                time.sleep(min(int(headers.get('Retry-After') or 1), 10))
            elif status or attempt > 1:
                break
        raise ApiError(status, ' '.join(re.sub(r'<[^>]*>', ' ', got.decode('utf-8', 'replace')).split())[:700])

    def load(self):
        """Организации, где состоит сотрудник, под которым подключена программа."""
        got = self._api('/GetMyOrganizations?autoRegister=false')  # без autoRegister=false Контур может сам записать его в организацию
        self.orgs = [_org(o) for o in got.get('Organizations') or [] if o.get('Boxes')]
        if not self.orgs:
            raise KonturError('Сотрудник, под которым вы вошли, не состоит ни в одной организации в Диадоке.')
        self.choose(self.orgs[0]['box'] if len(self.orgs) == 1 else self.org and self.org['box'])

    def choose(self, box):
        self.org = next((o for o in self.orgs if o['box'] == box), None)
        self.save()

    def _find(self, inn, kpp):
        """Ящики экспедитора, первым тот, где готовы принимать перевозочные документы."""
        for q in ([{'inn': inn, 'kpp': kpp}] if kpp else []) + [{'inn': inn}]:
            try:
                got = [_org(o) for o in self._api('/GetOrganizationsByInnKpp?' + urllib.parse.urlencode(q)).get('Organizations') or [] if o.get('Boxes')]
            except ApiError as e:
                if e.code not in (400, 404):
                    raise
                got = []  # такого ИНН Контур не знает
            if got := [o for o in got if not o['closed'] and o['test'] == self.org['test']]:
                return sorted(got, key=lambda o: READY.get(o['ready'], 2))
        return []

    def draft(self, place, values, numbers, signer, transport, version):
        """Создаёт черновик поручения из всего, что известно. place['draft']: прежний черновик этого же поручения, он заменяется новым.
        Возвращает stop: чего в черновике не хватает, notes: что проверить, again: обновлён ли прежний."""
        if not self.on:
            raise KonturError(self.problem or 'Контур ещё не подключён, это делается на вкладке «Контур».')
        us, client, them, notes = self.org, epe.split_party(values.get('client')), epe.split_party(values.get('forwarder_details')), []
        if us['test'] or not client.get('inn'):
            values = {**values, 'client': ', '.join(x for x in (us['name'], 'ИНН ' + us['inn'], us['kpp'] and 'КПП ' + us['kpp'], client['address']) if x)}
            notes.append(f'Клиентом поставлена организация из Контура: {us["name"]}, ИНН {us["inn"]}.')
        elif client['inn'] != us['inn']:
            raise KonturError(f'В поручении клиент с ИНН {client["inn"]}, а в Контуре подключена организация {us["name"]}, ИНН {us["inn"]}. Исправьте поле «Клиент» или смените организацию на вкладке «Контур».')
        inn = them.get('inn') or values.get('forwarder_inn') or ''
        boxes = self._find(inn, them.get('kpp')) if re.fullmatch(r'\d{10}|\d{12}', inn) else []
        r = epe.build(values, numbers, signer, transport, {us['inn']: us['member'], **{inn: b['member'] for b in boxes[:1]}}, version, gaps=True)
        doc = {**KIND, 'SignedContent': {'Content': base64.b64encode(r['xml']).decode()}}
        message = {'FromBoxId': us['box'], 'IsDraft': True, 'DocumentAttachments': [doc]}  # без IsDraft это была бы отправка
        if r['stop']:  # с пропусками Контур принимает черновик, только если попросить не проверять формат
            message['StrictDraftValidation'] = False
        if last := place.get('draft'):
            message['FromDraftId'], doc['FromDraftDocumentId'] = last['id'], last['doc']
        if boxes:
            message['ToBoxId'] = boxes[0]['box']
        try:
            got = self._post(message)
        except ApiError as e:
            if last and e.code in (404, 409):
                place['draft'] = None
                raise KonturError('Прежний черновик этого поручения в Контуре уже исправили, отправили или удалили, поэтому программа его не тронула. '
                                  'Если нужен ещё один черновик, нажмите кнопку ещё раз.') from None
            if not boxes or e.code != 409:
                raise
            del message['ToBoxId']  # экспедитор не принимает документы от нас напрямую, черновик можно создать и без получателя
            got, boxes = self._post(message), []
            notes.append(f'Контур не дал поставить получателем экспедитора: {e.text}')
        place['draft'] = {'id': got['MessageId'], 'doc': next(e['EntityId'] for e in got['Entities'] if not e.get('ParentEntityId'))}
        if not boxes:
            notes.append('Получатель в черновике не указан: ящик экспедитора в Контуре не подошёл или не нашёлся. Выберите получателя при отправке.')
        elif len(boxes) > 1 or boxes[0]['ready'] != 'Ready':
            notes.append(f'Получатель: {boxes[0]["name"]}, ИНН {inn}. ' + (f'Ящиков у экспедитора {len(boxes)}, проверьте, что выбран нужный.' if len(boxes) > 1 else
                                                                          'Контур не знает, готов ли этот ящик принимать электронные поручения, уточните у экспедитора.'))
        return {'stop': r['stop'], 'notes': notes + r['notes'], 'org': us['name'], 'to': boxes[0]['name'] if boxes else '', 'again': bool(last)}

    def _post(self, message):
        got = self._api(f'/V3/PostMessage?operationId={uuid.uuid4()}', message)  # повтор с тем же номером не создаст второй черновик
        if got.get('MessageType') != 'Draft' and not got.get('IsDraft'):
            raise KonturError('Контур ответил, что создал не черновик. Откройте Диадок и проверьте раздел «Исходящие».')
        return got
