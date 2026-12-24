"""Agent mail between two machines, over any two-way stream. docs/notes/t3-ui.md

Both ends run this same code: one starts a command (ssh, later) and talks to its stdin and
stdout, the other is that command. Lines of JSON. The files of agent_mail are the queue:
what has no receipt yet is sent again on the next link, and everything on disk is written
once by id, so repeats and lost replies change nothing. Nothing is typed into a pane."""
import collections
import fcntl
import json
import os
import queue
import random
import subprocess
import sys
import threading
import time

import agent_mail as mail
import t3_safety
from t3_client import T3Error, Uncertain
from t3_view import clean, shell_state

VERSION = 1
LINE = 4 * 1024 * 1024
TICK, PING, SILENT, DIRECTORY = 0.5, 10, 45, 30
# A turn nobody expects any more is not started by a link that comes back
STALE = 86400


class LinkDown(Exception):
    pass


class Relay:
    def __init__(self, peer, reader, writer):
        self.me, self.peer = mail.host(), peer
        self.reader, self.writer = reader, writer
        self.inbound, self.outbound = queue.SimpleQueue(), queue.SimpleQueue()
        self.work = queue.SimpleQueue()
        self.sent, self.settled = set(), set()
        self.link = None
        self.closed = threading.Event()
        self.seen, self.open = {}, []

    # the stream. Reading and writing have threads of their own: two ends that both write
    # with nobody reading would wait for each other for good

    def read(self):
        try:
            while True:
                line = self.reader.readline(LINE)
                if not line or not line.endswith(b'\n'):
                    break
                self.inbound.put(line)
        except (OSError, ValueError):
            pass
        self.inbound.put(None)

    def write(self):
        try:
            # A login shell may have printed something without ending the line
            self.writer.write(b'\n')
            while (value := self.outbound.get()) is not None:
                self.writer.write(json.dumps(value).encode() + b'\n')
                self.writer.flush()
        except (OSError, ValueError):
            self.inbound.put(None)

    def say(self, kind, **fields):
        self.outbound.put({'t': kind, **fields})

    def receive(self, timeout):
        line = self.inbound.get(timeout=timeout)
        if line is None:
            raise LinkDown('closed')
        if isinstance(line, Exception):
            raise LinkDown(f'stopped here: {line!r}')
        try:
            value = json.loads(line)
        except (ValueError, RecursionError):
            return {}
        return value if isinstance(value, dict) else {}

    def greet(self):
        self.say('hello', v=VERSION, host=self.me)
        deadline = time.monotonic() + 20
        # A login shell may print before our command does
        while True:
            try:
                hello = self.receive(max(0.01, deadline - time.monotonic()))
            except queue.Empty:
                raise LinkDown('no answer') from None
            if hello.get('t') == 'hello':
                break
        if hello.get('v') != VERSION:
            raise LinkDown(f"{self.peer} speaks version {hello.get('v')}, this is {VERSION}")
        if hello.get('host') != self.peer:
            raise LinkDown(f"that is {clean(str(hello.get('host')))[:40]}, not {self.peer}")

    def run(self):
        for job in (self.read, self.write):
            threading.Thread(target=job, daemon=True).start()
        self.greet()
        threading.Thread(target=self.errands, daemon=True).start()
        for m in mail.messages():
            # Not yet arrived: killed before it could say so. It comes again, with its age
            if self.incoming(m) and m['to']['kind'] == 't3':
                had = mail.receipts(m['id'])
                if 'arrived' in had and not {'accepted', 'blocked', 'moved'} & set(had):
                    self.work.put(m)
        heard = pinged = time.monotonic()
        while True:
            try:
                self.handle(self.receive(TICK))
                heard = time.monotonic()
            except queue.Empty:
                pass
            now = time.monotonic()
            if now - heard > SILENT:
                raise LinkDown(f'silent for {SILENT}s')
            if now - pinged > PING:
                self.say('ping')
                pinged = now
            if self.inbound.empty():
                self.outgoing()

    # what goes out

    def incoming(self, m):
        return m['from']['host'] == self.peer and m['to']['host'] == self.me

    def changed(self, folder):
        """Asked before reading it. Twice a second over thousands of unread messages is too
        much to list them all. A change just now is not trusted to be the last in its tick"""
        try:
            at = os.stat(folder).st_mtime_ns
        except FileNotFoundError:
            at = 0
        if self.seen.get(folder) == at:
            return False
        if time.time_ns() - at > 2e9:
            self.seen[folder] = at
        return True

    def outgoing(self):
        boxes = mail.root()/'box'
        if any([self.changed(f) for f in (boxes, *boxes.glob('*'))]):
            self.open = mail.messages()
        self.open = [m for m in self.open if m['id'] not in self.settled]
        for m in self.open:
            mid = m['id']
            if m['from']['host'] == self.me and m['to']['host'] == self.peer:
                if not {'arrived', 'refused'} & set(mail.receipts(mid)):
                    # By this clock, as the other's may be days off
                    self.say('message', message=m, age=max(0, time.time() - m['at']))
                self.settled.add(mid)
            elif self.incoming(m):
                if not self.changed(mail.root()/'receipts'/mid):
                    continue
                for event, r in mail.receipts(mid).items():
                    if (mid, event) not in self.sent and not self.marker(mid, event).exists():
                        self.say('receipt', receipt=r)
                    self.sent.add((mid, event))
                    if event in ('read', 'accepted', 'moved'):
                        self.settled.add(mid)
            else:
                self.settled.add(mid)

    def marker(self, mid, event):
        """The other machine has this receipt"""
        return mail.root()/'relayed'/self.peer/f'{mid}.{event}.json'

    # what comes in. The other end is checked like any stranger: it names files here

    def handle(self, value):
        kind = value.get('t')
        if kind == 'message':
            self.message(value.get('message'), value.get('age'))
        elif kind == 'receipt':
            self.receipt(value.get('receipt'))
        elif kind == 'refused':
            self.keep(value.get('id'), 'refused', {'reason': value.get('reason')})
        elif kind == 'ack' and mail.ID.fullmatch(str(value.get('id'))) \
                and value.get('event') in mail.EVENTS:
            mail.write_once(self.marker(value['id'], value['event']), {'at': time.time()})
        elif kind == 'directory' and isinstance(value.get('agents'), list):
            mail.save_peer(self.peer, value['agents'])

    def message(self, m, age=0):
        mid = str(m.get('id')) if isinstance(m, dict) else ''
        if not mail.ID.fullmatch(mid):
            return
        try:
            if not mail.valid(m):
                raise mail.MailError('malformed, or from a newer version')
            if not self.incoming(m):
                raise mail.MailError(f'not from {self.peer} to {self.me}')
            if len(m['text']) > mail.LIMIT:
                raise mail.MailError(f'over {mail.LIMIT} characters')
            old = mail.by_id(mid)
            if old and old != m:
                raise mail.MailError('another message already has that id')
            mail.put(m)
        except mail.MailError as error:
            self.say('refused', id=mid, reason=str(error))
            return
        age = age if type(age) in (int, float) and 0 <= age < 1e10 else 0
        if mail.receipt(m, 'arrived', age=age) and (m['to']['kind'] == 't3' or mail.heir(m['to'])):
            self.work.put(m)
        # Said again for a repeat: the first may be what got lost
        self.say('receipt', receipt=mail.receipts(mid)['arrived'])

    def receipt(self, r):
        if isinstance(r, dict) and self.keep(r.get('message'), r.get('event'), r):
            self.say('ack', id=r['message'], event=r['event'])

    def keep(self, mid, event, given):
        """Only about what went from here to there. True when it need not be said again"""
        if not mail.ID.fullmatch(str(mid)) or event not in mail.EVENTS:
            return False
        m = mail.by_id(mid)
        if m and m['from']['host'] == self.me and m['to']['host'] == self.peer:
            more = {k: mail.plain(given[k]) for k in ('by', 'reason')
                    if isinstance(given.get(k), str)}
            mail.receipt(m, event, **{**more, 'host': self.peer})
        return True

    # errands: slow, so not on the thread that keeps the link alive

    def errands(self):
        try:
            due, unsure = 0, []
            while not self.closed.is_set():
                if time.monotonic() >= due:
                    try:
                        self.say('directory', agents=self.directory())
                    except (ValueError, KeyError, T3Error, mail.MailError) as error:
                        print(f'cc-mail: no list for {self.peer}: {error}', file=sys.stderr)
                    for m in unsure:
                        self.work.put(m)
                    due, unsure = time.monotonic() + DIRECTORY, []
                try:
                    m = self.work.get(timeout=max(0.01, due - time.monotonic()))
                except queue.Empty:
                    continue
                if m and not self.closed.is_set() and not self.deliver(m):
                    unsure.append(m)
        except Exception as error:  # the link must not look healthy without this thread
            self.inbound.put(error)
        finally:
            if self.link:
                self.link.client.close()

    def t3(self):
        """One connection for as long as this runs, or None without a T3"""
        if self.link is None:
            try:
                self.link = mail.Link().__enter__()
            except T3Error:
                return None
        return mail.Link(self.link.client, self.link.shell)

    def directory(self):
        link = self.t3()
        rows = []
        for r in mail.local_recipients(link and link.shell):
            rows.append({'id': r['target'].removeprefix('t3:'),
                         **{k: r[k] for k in ('kind', 'name', 'state', 'where')}})
        return rows

    def deliver(self, m):
        """False when T3 may have it: the same command is asked again later, which T3 takes
        once. Any other no is final here, and for someone there: cc-mail flush"""
        arrived = mail.receipts(m['id']).get('arrived', {})
        age = arrived.get('age', 0) + time.time() - arrived.get('at', 0)
        try:
            if new := mail.heir(m['to']):
                mail.follow(m['to']['id'], new, self.t3())
                return True
            mail.deliver(m, m.get('force') is True, self.t3(),
                         'over a day old' if age > STALE else None)
        except Uncertain:
            return False
        except (mail.MailError, T3Error, t3_safety.Refused) as error:
            mail.receipt(m, 'blocked', reason=mail.plain(error))
        return True

    def close(self):
        self.closed.set()
        self.work.put(None)
        self.outbound.put(None)


def only_one(peer):
    mail.folder(mail.root())
    lock = (mail.root()/f'relay-{peer}.lock').open('w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        raise mail.MailError(f'a relay with {peer} is already running') from None
    return lock


def session(peer, reader, writer):
    relay = Relay(peer, reader, writer)
    try:
        relay.run()
    except LinkDown as error:
        return str(error)
    except Exception as error:  # a full disk, say: what was not confirmed is sent again
        return f'stopped here: {error!r}'
    finally:
        relay.close()


def main(peer, command):
    if not mail.HOST.fullmatch(peer) or peer == mail.host():
        raise mail.MailError(f'relay with another machine, this is {mail.host()}')
    # Inboxes go by the machine's name, so under a new one the old mail is out of sight
    old = {m['to']['host'] for m in mail.messages()
           if mail.host() not in (m['from']['host'], m['to']['host'])}
    if old:
        raise mail.MailError(f"this machine is {mail.host()} now, but has mail as "
                             f"{' or '.join(sorted(old))}: go back to that name")
    lock = only_one(peer)
    if not command:
        # Ours alone: anything else that prints must not end up in the stream
        out = os.fdopen(os.dup(1), 'wb')
        os.dup2(2, 1)
        print(f'cc-mail: {peer}: {session(peer, sys.stdin.buffer, out)}', file=sys.stderr)
        # The reader may still sit in a read that never returns
        sys.stderr.flush()
        os._exit(0)
    waits = collections.deque([1, 2, 5, 15, 60])
    while True:
        while not lock:
            time.sleep(1)
            try:
                lock = only_one(peer)
            except (mail.MailError, OSError):
                pass  # the other machine has dialled us meanwhile, or the disk is full
        began = time.monotonic()
        child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            why = session(peer, child.stdout, child.stdin)
        finally:
            child.terminate()
            try:
                child.wait(5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        if time.monotonic() - began > 60:
            waits = collections.deque([1, 2, 5, 15, 60])
        # Free and uneven, or two machines that dial each other would refuse each other for good
        lock.close()
        lock = None
        wait = (waits.popleft() if len(waits) > 1 else waits[0]) * random.uniform(0.7, 1.3)
        print(f'cc-mail: {peer}: {why}, again in {wait:.0f}s', file=sys.stderr, flush=True)
        time.sleep(wait)
