"""T3 Code's own server API for a local terminal client. Standard library only.

T3 stays the only writer: every change is one of its orchestration commands. The RPC is the
one its web app uses, and is not a promised interface: check VERIFIED after an update."""
import base64
import collections
import hashlib
import json
import os
import socket
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from urllib.parse import quote, urlsplit

# T3 updates itself at a restart of its own: the one that runs and the one that is next
VERIFIED = '0.1.18-nightly.20261222.6627', '0.1.18-nightly.20261224.6733'
# T3 answers 426 to any other, so an incompatible update fails here and not midway
PROTOCOL = 2
LOOPBACK = ('127.0.0.1', 'localhost', '::1')
MAX_FRAME = 256 * 1024 * 1024
RUNTIME = ('approval-required', 'auto-accept-edits', 'auto', 'full-access')
INTERACTION = ('default', 'plan')
GONE_IN = 'is not queued.'  # the end of T3's no to moving up a message a turn already has


class T3Error(Exception):
    """The server answered no, or could not be asked"""


class Unsent(T3Error):
    """Nothing reached T3, so sending again is safe"""


class Uncertain(T3Error):
    """The command may have been accepted. Only the same command id may be sent again"""


def new_id(kind=''):
    return f'{kind}{uuid.uuid4()}'


def runtime(base):
    """The running server's record. The file outlives a crash, so connecting is the test"""
    path = Path(base)/'userdata/server-runtime.json'
    try:
        record = json.loads(path.read_text())
        origin = record['origin']
    except (OSError, ValueError, KeyError):
        raise Unsent('T3 Code is not running') from None
    # The token goes to this address, so nothing but this machine will do
    if urlsplit(origin).scheme != 'http' or urlsplit(origin).hostname not in LOOPBACK:
        raise Unsent(f'T3 is not on a loopback address: {origin}')
    return record


class Socket:
    """RFC 6455 client, text only, no extensions"""

    def __init__(self, url, timeout=10):
        u = urlsplit(url)
        self.sock = socket.create_connection((u.hostname, u.port or 80), timeout)
        self.lock = threading.Lock()
        self.buffer = b''
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f'GET {u.path}?{u.query} HTTP/1.1\r\nHost: {u.netloc}\r\n'
                           'Upgrade: websocket\r\nConnection: Upgrade\r\n'
                           f'Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n').encode())
        while b'\r\n\r\n' not in self.buffer:
            self._fill()
        head, self.buffer = self.buffer.split(b'\r\n\r\n', 1)
        want = base64.b64encode(hashlib.sha1(
            (key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest())
        if b' 101 ' not in head.split(b'\r\n')[0] or want not in head:
            self.close()
            if b' 426 ' in head.split(b'\r\n')[0]:
                raise Unsent(f'this T3 no longer speaks protocol {PROTOCOL}: t3_client.py needs '
                             'updating')
            raise Unsent('T3 refused the connection: '
                         + head.split(b'\r\n')[0].decode('latin-1'))
        self.sock.settimeout(None)

    def _fill(self):
        chunk = self.sock.recv(262144)
        if not chunk:
            raise ConnectionError('T3 closed the connection')
        self.buffer += chunk

    def _take(self, n):
        if len(self.buffer) < n:
            parts, have = [self.buffer], len(self.buffer)
            while have < n:
                chunk = self.sock.recv(262144)
                if not chunk:
                    raise ConnectionError('T3 closed the connection')
                parts.append(chunk)
                have += len(chunk)
            self.buffer = b''.join(parts)
        out, self.buffer = self.buffer[:n], self.buffer[n:]
        return out

    def frame(self, op, body=b''):
        mask = os.urandom(4)
        n = len(body)
        size = (bytes([0x80 | n]) if n < 126 else b'\xfe' + struct.pack('>H', n) if n < 65536
                else b'\xff' + struct.pack('>Q', n))
        pad = (mask * (n // 4 + 1))[:n]
        masked = (int.from_bytes(body, 'big') ^ int.from_bytes(pad, 'big')).to_bytes(n, 'big')
        with self.lock:
            self.sock.sendall(bytes([0x80 | op]) + size + mask + masked)

    def receive(self):
        parts = []
        while True:
            a, b = self._take(2)
            n = b & 127
            if n > 125:
                n, = struct.unpack('>H' if n == 126 else '>Q', self._take(2 if n == 126 else 8))
            if n > MAX_FRAME:
                raise ConnectionError('oversized message from T3')
            body = self._take(n)
            op = a & 15
            if op == 8:
                raise ConnectionError('T3 closed the connection')
            if op == 9:
                self.frame(10, body)
            elif op in (0, 1, 2):
                parts.append(body)
                if a & 0x80:
                    return b''.join(parts).decode()

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()


class Client:
    """One bearer session, one socket. `on_event(name, value)` runs on the reader thread:
    names are the subscriptions' own, plus 'link' with True or an error text"""

    def __init__(self, base=None, t3='t3', on_event=None, label='cc-t3-ui'):
        self.base = str(base or os.getenv('T3CODE_HOME') or Path.home()/'.t3')
        self.t3 = t3
        self.label = label
        self.on_event = on_event or (lambda *a: None)
        self.token = self.session = None
        self.socket = None
        self.version = ''
        self.waiting = {}
        self.streams = {}
        self.wanted = collections.OrderedDict()
        self.lock = threading.RLock()
        self.counter = 0
        self.closed = threading.Event()
        self.link_up = threading.Event()
        self.thread = None

    # the session

    def _t3(self, *args):
        try:
            done = subprocess.run([self.t3, 'auth', 'session', *args, '--base-dir', self.base],
                                  capture_output=True, text=True, timeout=30,
                                  stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise Unsent(f't3 auth session failed: {error}') from None
        if done.returncode:
            # Never the output: it can hold a token
            raise Unsent(f't3 auth session {args[0]} exited {done.returncode}')
        return done.stdout

    def _login(self):
        issued = json.loads(self._t3('issue', '--scope', 'orchestration:read', '--scope',
                                     'orchestration:operate', '--ttl', '12h', '--label',
                                     self.label, '--json'))
        self.token, self.session = issued['token'], issued['sessionId']

    def _http(self, method, path):
        origin = runtime(self.base)['origin']
        request = urllib.request.Request(origin + path, b'' if method == 'POST' else None,
                                         {'Authorization': 'Bearer ' + self.token}, method=method)
        # No proxy: the address is this machine
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request, timeout=15) as reply:
            return json.loads(reply.read())

    def _connect(self):
        record = runtime(self.base)
        self.version = record.get('serverVersion', '')
        for attempt in (0, 1):
            if not self.token:
                self._login()
            try:
                ticket = self._http('POST', '/api/auth/websocket-ticket')['ticket']
                break
            except urllib.error.HTTPError as error:
                if error.code != 401 or attempt:
                    raise Unsent(f'T3 refused the session ({error.code})') from None
                self.token = None
        origin = urlsplit(record['origin'])
        return Socket(f'ws://{origin.netloc}/ws?orchestrationProtocol={PROTOCOL}'
                      f'&wsTicket={quote(ticket)}')

    # the socket

    def start(self):
        """Connects once here so a failure is the caller's, then keeps the link up"""
        try:
            self.socket = self._connect()
        except (OSError, ValueError, KeyError, T3Error) as error:
            self.close()
            if isinstance(error, T3Error):
                raise
            raise Unsent(f'T3 Code is not answering: {error}') from None
        self.link_up.set()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        return self

    def _run(self):
        delay = 0.5
        while not self.closed.is_set():
            try:
                if self.socket is None:
                    self.socket = self._connect()
                    self.link_up.set()
                    for name, (tag, payload) in list(self.wanted.items()):
                        self._subscribe(name, tag, payload)
                self.on_event('link', True)
                delay = 0.5
                while True:
                    socket = self.socket  # close() may take it away at any moment
                    if socket is None:
                        raise OSError('closed')
                    self._message(json.loads(socket.receive()))
            except (OSError, ValueError, KeyError, T3Error) as error:
                self._drop()
                if self.closed.is_set():
                    return
                self.on_event('link', str(error) or type(error).__name__)
                self.closed.wait(delay)
                delay = min(delay * 2, 10)

    def _drop(self):
        self.link_up.clear()
        with self.lock:
            if self.socket:
                self.socket.close()
                self.socket = None
            pending, self.waiting = self.waiting, {}
            self.streams = {}
        for box in pending.values():
            box['error'] = Uncertain('the connection to T3 dropped before it answered')
            box['done'].set()

    def _message(self, message):
        for m in message if isinstance(message, list) else [message]:
            tag, rid = m.get('_tag'), m.get('requestId')
            if tag == 'Ping':
                self._send({'_tag': 'Pong'})
            elif tag == 'Chunk':
                name = self.streams.get(rid)
                self._send({'_tag': 'Ack', 'requestId': rid})
                if name:
                    for value in m['values']:
                        self.on_event(name, value)
            elif tag == 'Exit':
                self._exit(rid, m['exit'])
            elif tag == 'Defect':
                raise ConnectionError('T3 could not read a request')

    def _exit(self, rid, result):
        ok = result.get('_tag') == 'Success'
        with self.lock:
            box = self.waiting.pop(rid, None)
            name = self.streams.pop(rid, None)
        if box:
            if ok:
                box['value'] = result.get('value')
            else:
                box['error'] = T3Error(reason(result))
            box['done'].set()
        elif name and name in self.wanted and not interrupted(result):
            # It stays wanted: a reconnect asks again, and T3 says so again if it is gone
            self.on_event(name, {'kind': 'ended', 'error': None if ok else reason(result)})

    def _send(self, message):
        s = self.socket
        if s is None:
            raise Unsent('not connected to T3')
        s.frame(1, json.dumps(message, ensure_ascii=False).encode('utf-8', 'surrogatepass'))

    def _request(self, tag, payload, register):
        with self.lock:
            self.counter += 1
            rid = str(self.counter)
            register(rid)
        self._send({'_tag': 'Request', 'id': rid, 'tag': tag, 'payload': payload, 'headers': []})
        return rid

    # what callers use

    def call(self, tag, payload, timeout=30):
        box = {'done': threading.Event()}
        if not self.link_up.is_set():
            raise Unsent('not connected to T3')
        try:
            rid = self._request(tag, payload, lambda r: self.waiting.__setitem__(r, box))
        except OSError as error:
            raise Uncertain(f'the connection to T3 dropped: {error}') from None
        if not box['done'].wait(timeout):
            self.waiting.pop(rid, None)
            raise Uncertain(f'T3 has not answered in {timeout}s')
        if 'error' in box:
            raise box['error']
        return box['value']

    def command(self, kind, command_id=None, **fields):
        command_id = command_id or new_id('cc-t3-ui:')
        return self.call('orchestration.dispatchCommand',
                         {'type': kind, 'commandId': command_id, **fields})

    def models(self):
        """What a thread can run on, usable ones only: [{instance, driver, provider, model,
        name, options: [{id, label, type, values, default}]}]. T3 takes any model name we
        send it, so a choice has to come from here"""
        out = []
        for p in self.call('server.getConfig', {})['providers']:
            if not p.get('enabled') or p.get('installed') is False or p.get('status') == 'error':
                continue
            for m in p.get('models') or []:
                options = (m.get('capabilities') or {}).get('optionDescriptors') or []
                out.append({
                    'instance': p['instanceId'], 'driver': p['driver'],
                    'provider': p.get('displayName') or p['instanceId'], 'model': m['slug'],
                    'name': m.get('name') or m['slug'], 'options': [
                        {'id': o['id'], 'label': o.get('label') or o['id'], 'type': o.get('type'),
                         'values': [v['id'] for v in o.get('options') or []],
                         'default': next((v['id'] for v in o.get('options') or []
                                          if v.get('isDefault')), o.get('currentValue'))}
                        for o in options]})
        return out

    @staticmethod
    def selection(instance, model, **options):
        return {'instanceId': instance, 'model': model,
                'options': [{'id': k, 'value': v} for k, v in options.items()]}

    def launch(self, project, title, selection, command_id, text=None, runtime='full-access',
               interaction='default', folder=''):
        """A new thread's id, in the project's own folder or a `folder` in it or a worktree
        of it. Without `text` nothing runs yet.
        `command_id` is the caller's, for asking again after a lost reply"""
        first = {'initialMessage': {'messageId': command_id.split(':')[-1], 'text': text,
                                    'attachments': []}} if text else {}
        return self.call('orchestration.launchThread', {
            'commandId': command_id, 'projectId': project, 'title': title,
            'creationSource': 'web', 'modelSelection': selection, 'runtimeMode': runtime,
            'interactionMode': interaction, 'workspaceStrategy': {
                'type': 'existing_worktree', 'worktreePath': folder} if folder else
            {'type': 'root'},
            **first})['threadId']

    def set_model(self, tid, selection):
        """The whole selection: an option left out goes back to its default"""
        return self.command('thread.model-selection.set', threadId=tid, modelSelection=selection)

    def rename(self, tid, title=''):
        """Without a title T3 writes one from what was said"""
        return self.command('thread.metadata.update', threadId=tid,
                            **({'title': title} if title else {'regenerateTitle': True}))

    def set_runtime(self, tid, mode):
        return self.command('thread.runtime-mode.set', threadId=tid, runtimeMode=mode)

    def set_interaction(self, tid, mode):
        return self.command('thread.interaction-mode.set', threadId=tid, interactionMode=mode)

    def diff(self, tid, start, end):
        """[(repository path, unified diff)] between two checkpoints, which are the turns'
        `ordinal`s: 0 is before the first. '' is the thread's own folder. T3Error for a
        checkpoint T3 has not taken: a turn's comes about a second after it ends"""
        got = self.call('orchestration.getTurnDiff', {
            'threadId': tid, 'fromTurnCount': start, 'toTurnCount': end,
            'ignoreWhitespace': False})
        nested = got.get('repositories') or []
        return [('', got['diff'])] + [(r['repositoryPath'], r['diff']) for r in nested]

    def projection(self, tid):
        """A thread's state as it is now, in the shape a subscription's snapshot has. Not its
        history: T3 leaves out old items here and does not say so"""
        return {'kind': 'snapshot', 'snapshotSequence': 0, 'projection':
                self.call('orchestration.getThreadProjection', {'threadId': tid})}

    def persist(self, tid, mid, images):
        """[(name, type, picture)] as attachments for the message with that id. Asked again T3
        gives the same ones. Each in its own request, which is large enough"""
        out = []
        for name, kind, data in images:
            out += self.call('assets.persistChatAttachments', {
                'threadId': tid, 'messageId': mid, 'attachments': [{
                    'type': 'image', 'name': name, 'mimeType': kind, 'sizeBytes': len(data),
                    'dataUrl': f'data:{kind};base64,{base64.b64encode(data).decode()}'}]
            }, timeout=60)['attachments']
        return out

    def attachment(self, aid, seconds=20):
        """What a message was sent with, in that time or not at all"""
        end, parts = time.monotonic() + seconds, []
        path = self.call('assets.createUrl', {
            'resource': {'_tag': 'attachment', 'attachmentId': aid}}, seconds)['relativeUrl']
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(runtime(self.base)['origin'] + path,
                             timeout=max(end - time.monotonic(), 0.1)) as reply:
                while part := reply.read1(1 << 20):
                    parts.append(part)
                    if time.monotonic() > end:
                        raise TimeoutError('it takes too long')
                data, whole = b''.join(parts), reply.headers.get('Content-Length')
                if whole and len(data) != int(whole):
                    raise OSError('it broke off')  # read1() just ends
        except OSError as error:
            raise T3Error(f'T3 did not give an image back: {error}') from None
        return data

    def _subscribe(self, name, tag, payload):
        self._request(tag, payload, lambda r: self.streams.__setitem__(r, name))

    def subscribe(self, name, tag, payload):
        self.unsubscribe(name)
        self.wanted[name] = (tag, payload)
        try:
            self._subscribe(name, tag, payload)
        except (OSError, T3Error):
            pass

    def unsubscribe(self, name):
        self.wanted.pop(name, None)
        with self.lock:
            old = [r for r, n in self.streams.items() if n == name]
            for r in old:
                self.streams.pop(r)
        for r in old:
            try:
                self._send({'_tag': 'Interrupt', 'requestId': r})
            except (OSError, T3Error):
                pass

    def close(self):
        self.closed.set()
        self._drop()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(2)
        if self.session:
            session, self.session, self.token = self.session, None, None
            try:
                self._t3('revoke', session)
            except T3Error:
                return False
        return True


def message(client, tid, mid, text, command_id, mode=None, by='agent', attachments=(), **more):
    """Give a thread one message: as its next turn, or as `mode` says. The same `command_id`
    again is the same message to T3, so a lost reply may be asked for once more"""
    return client.command('message.dispatch', command_id, threadId=tid, messageId=mid, text=text,
                          attachments=list(attachments), createdBy=by, creationSource='web',
                          dispatchMode=mode or {'type': 'queue_after_active'}, **more)


def interrupted(result):
    """A server going down ends its streams this way before it drops the link"""
    cause = result.get('cause')
    parts = cause if isinstance(cause, list) else [cause]
    return bool(parts) and all(isinstance(p, dict) and p.get('_tag') == 'Interrupt'
                               for p in parts)


def reason(result):
    """The first message in an Effect exit"""
    stack = [result.get('cause', result)]
    while stack:
        item = stack.pop(0)
        if isinstance(item, dict):
            text = item.get('detail') or item.get('message')
            if isinstance(text, str) and text:
                return ' '.join(text.split())
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return 'T3 refused without a reason'


def wait_until(test, timeout=10, step=0.05):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = test()
        if value:
            return value
        time.sleep(step)
    return test()
