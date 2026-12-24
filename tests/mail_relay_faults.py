"""Faults of the relay between two machines: kills, full disks, silence, wrong clocks, a
hostile other end. Each test says what must hold, so a failing one is a bug.
python3 -B tests/mail_relay_faults.py [Kill|Disk|Silent|Hostile|Size|Leaks|Turns]"""
import importlib.util
import json
import os
import signal
import subprocess
import sys
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

from t3_server import REPO, Case, enter, wait_until

import agent_mail as mail
import mail_relay
from agent_mail_fixture import A, B
from mail_relay import Relay, session

# tests/mail_relay.py has the name of the module it tests
spec = importlib.util.spec_from_file_location('relay_tests', REPO/'tests/mail_relay.py')
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
Machine, ALPHA, BETA = base.Machine, base.ALPHA, base.BETA

MOUNTS = 'MAIL_FAULTS_MOUNTS'
# cc-mail with one fault. FAULT is python run after the imports
INJECT = f'''
import os, signal, sys, time
sys.path.insert(0, {str(REPO/'fleet')!r})
import agent_mail as mail, mail_relay as relay
from t3_client import Client, Uncertain
def die(): os.kill(os.getpid(), signal.SIGKILL)
def nth(owner, name, n, when):
    real, seen = getattr(owner, name), [0]
    def fake(*a, **k):
        seen[0] += 1
        if seen[0] == n and when == 'before': die()
        out = real(*a, **k)
        if seen[0] == n and when == 'after': die()
        return out
    setattr(owner, name, fake)
exec(os.environ['FAULT'])
sys.exit(mail.main())
'''


class Faulty(Machine):
    fault = ''

    def command(self, *args):
        if not self.fault or args[0] != 'relay':
            return super().command(*args)
        return ['env', *(f'{k}={v}' for k, v in self.env.items()), f'FAULT={self.fault}',
                sys.executable, '-B', '-c', INJECT, *args]


class Pair(base.Pair):
    def setUp(self):
        super().setUp()
        self.pc, self.mac = (Faulty(m.name, m.home) for m in (self.pc, self.mac))
        self.addCleanup(self.pc.stop)
        self.addCleanup(self.mac.stop)

    def know(self):
        """As if they had linked before"""
        for m, other, kind, sid, name in ((self.pc, 'mac', 'codex', B, 'beta'),
                                          (self.mac, 'pc', 'claude', A, 'alpha')):
            (m.home/'mail/peers').mkdir(parents=True, exist_ok=True)
            (m.home/f'mail/peers/{other}.json').write_text(json.dumps(
                {'host': other, 'at': 1, 'agents': [{'kind': kind, 'id': sid, 'name': name,
                                                     'state': '', 'where': ''}]}))

    def crossing(self):
        self.know()
        return (self.pc.cli('send', 'beta@mac', 'there', **ALPHA).split()[0],
                self.mac.cli('send', 'alpha@pc', 'back', **BETA).split()[0])

    def settled(self, there, back):
        self.until(lambda: self.pc.status(there) == 'on mac, unread'
                   and self.mac.status(back) == 'on pc, unread', 40)
        self.assertEqual(self.pc.boxes(), sorted(f'{m}.json' for m in (there, back)))
        self.assertEqual(self.pc.boxes(), self.mac.boxes())


class Peer:
    """The far end as a process, and this test as whoever dialled it"""

    def __init__(self, case, machine, name='pc', hello=True):
        self.p = subprocess.Popen(machine.command('relay', name), stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        case.addCleanup(self.end)
        self.heard = []
        if hello:
            threading.Thread(target=self.read, daemon=True).start()
            self.say(t='hello', v=1, host=name)

    def read(self):
        for line in self.p.stdout:
            try:
                self.heard.append(json.loads(line))
            except ValueError:
                pass  # the relay ends whatever a login shell printed with an empty line

    def say(self, **value):
        self.raw(json.dumps(value).encode() + b'\n')

    def raw(self, data):
        self.p.stdin.write(data)
        self.p.stdin.flush()

    def got(self, kind, timeout=15):
        return wait_until(lambda: [h for h in list(self.heard) if h['t'] == kind], timeout)

    def end(self):
        self.p.kill()
        self.p.wait()
        for f in (self.p.stdout, self.p.stderr):
            f.close()
        try:
            self.p.stdin.close()
        except OSError:
            pass


def message(**over):
    return {'v': 1, 'id': str(uuid.uuid4()), 'at': time.time(), 'reply_to': None, 'text': 'x',
            'from': {'kind': 'claude', 'id': A, 'name': 'alpha', 'host': 'pc'},
            'to': {'kind': 'codex', 'id': B, 'name': 'beta', 'host': 'mac'}, **over}


def mail_reason(far, m):
    return [h['receipt'].get('reason') for h in far.heard if h['t'] == 'receipt'
            and h['receipt']['message'] == m['id'] and h['receipt'].get('reason')]


class Kill(Pair):
    def killed(self, victim, fault):
        there, back = self.crossing()
        victim.fault = fault
        p = self.pc.relay(self.mac)
        if victim is self.pc:
            self.assertTrue(wait_until(lambda: p.poll() is not None, 25), 'never killed')
        else:
            self.assertIn(b'again in', p.stderr.readline())
        self.pc.stop()
        victim.fault = ''
        self.pc.relay(self.mac)
        self.settled(there, back)

    def test_at_each_step(self):
        """write_once: the message, its receipt, then the receipt or marker of the other"""
        for name in ('pc', 'mac'):
            for fault in ("nth(os, 'link', 1, 'before')", "nth(os, 'link', 1, 'after')",
                          "nth(mail, 'write_once', 2, 'before')",
                          "nth(mail, 'write_once', 2, 'after')",
                          "nth(mail, 'write_once', 3, 'before')",
                          "nth(mail, 'write_once', 3, 'after')"):
                with self.subTest(victim=name, fault=fault):
                    try:
                        self.killed(getattr(self, name), fault)
                    finally:
                        # Or the next one fails on what this one left
                        self.pc.stop()
                        for m in (self.pc, self.mac):
                            m.fault = ''
                            subprocess.run(['rm', '-r', m.home/'mail'], check=True)

    def test_written_to_a_dead_mac(self):
        """The pipe breaks under a line on its way there, before the link is seen to end"""
        there, back = self.crossing()
        self.mac.fault = "nth(os, 'link', 1, 'before')"
        lines = base.CUT.splitlines()
        lines[-1:] = [lines[-1].replace('carry(', 'pass_on('), "print('dead', file=sys.stderr, flush=True)",
                      'upward.join(20)', 'p.kill(); os._exit(0)']
        with mock.patch.object(base, 'CUT', '\n'.join(lines)):
            p = self.pc.relay(self.mac)
        self.assertEqual(p.stderr.readline(), b'dead\n')
        late = self.pc.cli('send', 'beta@mac', 'late', **ALPHA).split()[0]
        self.assertIn(b'again in', p.stderr.readline())
        self.pc.stop()
        self.mac.fault = ''
        self.pc.relay(self.mac)
        self.until(lambda: [self.pc.status(there), self.pc.status(late), self.mac.status(back)]
                   == ['on mac, unread'] * 2 + ['on pc, unread'], 40)
        self.assertEqual(self.pc.boxes(), sorted(f'{m}.json' for m in (there, back, late)))
        self.assertEqual(self.pc.boxes(), self.mac.boxes())

    def test_half_a_line(self):
        far = Peer(self, self.mac)
        self.assertTrue(far.got('directory'))
        far.raw(json.dumps({'t': 'message', 'message': message()}).encode())
        far.p.stdin.close()
        self.assertEqual(far.p.wait(15), 0)
        self.assertEqual(self.mac.boxes(), [])


class Disk(Pair):
    def mount(self, machine):
        path = machine.home/'mail'
        path.mkdir(exist_ok=True)
        subprocess.run(['mount', '-t', 'tmpfs', '-o', 'size=256k', 'tmpfs', path], check=True)
        self.addCleanup(subprocess.run, ['umount', '-l', path], check=True)
        return path

    def outage(self, machine, begin, end):
        path = self.mount(machine)
        self.link()
        begin(path)
        sender, target, who = ((self.mac, 'alpha@pc', BETA) if machine is self.pc else
                               (self.pc, 'beta@mac', ALPHA))
        mid = sender.cli('send', target, 'during', **who).split()[0]
        time.sleep(4)
        waiting = sender.status(mid)
        end(path)
        self.assertEqual(waiting, f'waiting for {machine.name}', 'arrived, but not stored')
        self.until(lambda: sender.status(mid) == f'on {machine.name}, unread', 30)

    def fill(self, path):
        with (path/'filler').open('wb', buffering=0) as f:
            try:
                while True:
                    f.write(b'x' * 4096)
            except OSError:
                pass

    def test_full_at_the_far_end(self):
        self.outage(self.mac, self.fill, lambda p: (p/'filler').unlink())

    def test_full_at_the_dialling_end(self):
        self.outage(self.pc, self.fill, lambda p: (p/'filler').unlink())

    def test_read_only_at_the_dialling_end(self):
        """Between tries, when the lock is taken again. It has to be there afterwards"""
        path = self.mount(self.pc)
        p = subprocess.Popen(self.pc.command('relay', 'mac', '--', 'false'),
                             stdin=subprocess.DEVNULL, stderr=subprocess.PIPE,
                             start_new_session=True)
        self.pc.running.append(p)
        self.assertIn(b'again in', p.stderr.readline())

        def ro():
            return not subprocess.run(['mount', '-o', 'remount,bind,ro', path],
                                      stderr=subprocess.DEVNULL).returncode
        self.assertTrue(wait_until(ro, 20, 0.02))
        self.assertFalse(wait_until(lambda: p.poll() is not None, 6), 'the relay ended')

    def order(self, m, linked=False):
        """What was made and synced before the relay said arrived"""
        os.environ.update(self.mac.env)
        log, real = [], {n: getattr(os, n) for n in ('mkdir', 'fsync')}
        if linked:
            path = mail.box(m['to'])/f"{m['id']}.json"
            mail.folder(path.parent)
            path.write_text(json.dumps(m, ensure_ascii=False))

        def fsync(fd):
            log.append(('fsync', os.readlink(f'/proc/self/fd/{fd}')))
            return real['fsync'](fd)

        def mkdir(path, *a, **k):
            log.append(('mkdir', str(path)))
            return real['mkdir'](path, *a, **k)
        relay = Relay('pc', None, None)
        try:
            os.fsync, os.mkdir = fsync, mkdir
            relay.handle({'t': 'message', 'message': m})
        finally:
            os.fsync, os.mkdir = real['fsync'], real['mkdir']
        self.assertEqual(relay.outbound.get()['receipt']['event'], 'arrived')
        return log

    def test_new_folders_are_synced_too(self):
        """Power cut: a file's folder is synced, but not the name of that folder"""
        before = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(before)))
        log = self.order(message())
        synced = {p for kind, p in log if kind == 'fsync'}
        lost = [p for kind, p in log if kind == 'mkdir' and str(Path(p).parent) not in synced]
        self.assertEqual(lost, [])

    def test_a_repeat_syncs_what_the_first_did_not(self):
        """Killed between link and fsync: the repeat finds the name and says arrived"""
        before = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(before)))
        m = message()
        log = self.order(m, linked=True)
        self.assertIn(('fsync', str(mail.box(m['to']))), log)


class Silent(Pair):
    quick = 'relay.SILENT, relay.PING = 4, 1'

    def test_far_end_lets_go_of_a_silent_link(self):
        """Nothing said, nothing read and nothing closed, with its writer stuck in a full pipe"""
        self.know()
        for i in range(3):
            self.mac.cli('send', 'alpha@pc', 'x' * 90_000, **BETA)
        self.mac.fault = self.quick
        far = Peer(self, self.mac, hello=False)
        far.say(t='hello', v=1, host='pc')
        self.assertTrue(wait_until(lambda: far.p.poll() is not None, 20), 'holds its lock')
        self.mac.fault = ''
        self.link()

    def test_and_when_nobody_reads_its_errors_either(self):
        self.know()
        self.mac.cli('send', 'alpha@pc', 'x' * 90_000, **BETA)
        self.mac.fault = self.quick
        far = Peer(self, self.mac, hello=False)
        far.p.stderr.close()
        far.say(t='hello', v=1, host='pc')
        self.assertTrue(wait_until(lambda: far.p.poll() is not None, 20), 'holds its lock')

    def test_a_frozen_far_end_comes_back(self):
        self.pc.fault = self.mac.fault = self.quick
        self.know()
        p = self.pc.relay(self.mac)
        lock = self.mac.home/'mail/relay-pc.lock'
        held = ['flock', '-n', lock, 'true']
        self.until(lambda: lock.exists() and subprocess.run(held).returncode)
        inode = str(lock.stat().st_ino)
        self.until(lambda: any(r.split()[5].endswith(':' + inode)
                               for r in Path('/proc/locks').read_text().splitlines()))
        pid = next(int(r.split()[4]) for r in Path('/proc/locks').read_text().splitlines()
                   if r.split()[5].endswith(':' + inode))
        os.kill(pid, signal.SIGSTOP)
        mid = self.pc.cli('send', 'beta@mac', 'x', **ALPHA).split()[0]
        self.assertIn(b'silent', p.stderr.readline())
        os.kill(pid, signal.SIGCONT)
        self.until(lambda: self.pc.status(mid) == 'on mac, unread', 40)

    def test_both_machines_dial(self):
        there, back = self.crossing()
        self.pc.relay(self.mac)
        self.mac.relay(self.pc)
        self.settled(there, back)
        for _ in range(2):
            self.pc.stop()
            self.mac.stop()
            mid = self.pc.cli('send', 'beta@mac', 'x', **ALPHA).split()[0]
            self.mac.relay(self.pc)
            self.pc.relay(self.mac)
            self.until(lambda: self.pc.status(mid) == 'on mac, unread', 40)

    def test_a_banner_without_a_line_end(self):
        """A shell's rc that sets a title or uses printf"""
        there, back = self.crossing()
        far = ['sh', '-c', 'printf "\\033]0;mac\\007"; exec "$@"', 'sh',
               *self.mac.command('relay', 'pc')]
        p = subprocess.Popen(self.pc.command('relay', 'mac', '--', *far),
                             stdin=subprocess.DEVNULL, stderr=subprocess.PIPE,
                             start_new_session=True)
        self.pc.running.append(p)
        self.settled(there, back)


class Hostile(Pair):
    def survives(self, *values, raw=None):
        far = Peer(self, self.mac)
        self.assertTrue(far.got('directory'))
        for v in values:
            far.say(**v)
        if raw:
            far.raw(raw)
        good = message()
        far.say(t='message', message=good)
        said = wait_until(lambda: [h for h in far.heard if h['t'] == 'receipt'
                                   and h['receipt']['message'] == good['id']], 8)
        self.assertTrue(said, 'the relay ended: ' + (
            far.p.stderr.read().decode()[-200:] if far.p.poll() is not None else 'it hangs'))

    def test_a_reason_that_cannot_be_written(self):
        self.know()
        mid = self.mac.cli('send', 'alpha@pc', 'x', **BETA).split()[0]
        self.survives({'t': 'refused', 'id': mid, 'reason': '\ud800'})

    def test_deep_nesting(self):
        self.survives(raw=b'[' * 200_000 + b'\n')

    def test_a_date_that_is_none(self):
        """Stored for good, so one of these must not block the whole inbox"""
        for at in (float('nan'), float('inf'), 1e18, -1e18, 10**400):
            with self.subTest(at=str(at)[:8]):
                far = Peer(self, self.mac)
                far.say(t='message', message=message(at=at, text='bad'))
                far.say(t='message', message=message(text='good'))
                self.assertTrue(far.got('receipt'))
                self.until(lambda: len(far.got('receipt')) + len(
                    [h for h in far.heard if h['t'] == 'refused']) >= 2)
                far.end()
                try:
                    self.assertIn('good', self.mac.cli('read', '--all', **BETA))
                finally:
                    subprocess.run(['rm', '-r', self.mac.home/'mail'], check=True)

    def test_only_the_text_is_limited(self):
        far = Peer(self, self.mac)
        big = message()
        big['from']['name'] = 'n' * 500_000
        far.say(t='message', message=big)
        self.assertTrue(far.got('refused', 8), 'stored a name of 500,000 characters')

    def test_nothing_outside_the_folder(self):
        far = Peer(self, self.mac)
        self.assertTrue(far.got('directory'))
        before = sorted(p for p in self.mac.home.rglob('*') if 'mail' not in p.parts)
        up = '../../../../out'
        far.say(t='message', message=message(id=up))
        far.say(t='message', message=message(to={'kind': 'codex', 'id': up, 'name': up,
                                                 'host': 'mac'}))
        far.say(t='ack', id=str(uuid.uuid4()), event=up)
        far.say(t='receipt', receipt={'message': up, 'event': 'read'})
        far.say(t='directory', agents=[{'kind': 'codex', 'id': up, 'name': up, 'state': '',
                                        'where': ''}])
        far.say(t='message', message=message())
        self.until(lambda: len(far.got('receipt')) >= 2)
        self.assertEqual(sorted(p for p in self.mac.home.rglob('*')
                                if 'mail' not in p.parts), before)
        self.assertEqual(list(self.mac.home.parent.glob('out*')), [])


class Size(Pair):
    def test_the_largest_texts_both_ways_at_once(self):
        """12 bytes a character on the wire"""
        self.know()
        text = '\U0001f600' * mail.LIMIT
        mids = []
        for m, to, who in ((self.pc, 'beta@mac', ALPHA), (self.mac, 'alpha@pc', BETA)):
            for _ in range(3):
                r = subprocess.run(m.command('send', to, '-'), input=text, text=True,
                                   capture_output=True, env={**os.environ, **who}, timeout=40)
                self.assertEqual(r.returncode, 0, r.stderr)
                mids.append((m, r.stdout.split()[0]))
        self.pc.relay(self.mac)
        self.until(lambda: all('unread' in m.status(i) for m, i in mids), 60)

    def test_thousands_kept(self):
        before = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(before)))
        os.environ.update(self.mac.env)
        for i in range(3000):
            m = message(at=float(i))
            path = mail.box(m['to'])/f"{m['id']}.json"
            mail.folder(path.parent)
            path.write_text(json.dumps(m))
            path = mail.root()/'receipts'/m['id']/'arrived.json'
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({'event': 'arrived', 'message': m['id']}))
        relay = Relay('pc', None, None)
        relay.outgoing()
        t = time.process_time()
        for _ in range(5):
            relay.outgoing()
        pass_ = (time.process_time() - t) / 5
        t = time.process_time()
        for _ in range(5):
            relay.handle({'t': 'message', 'message': message()})
        one = (time.process_time() - t) / 5
        print(f'\n3000 kept, unread: {pass_ * 1000:.0f}ms CPU a pass, '
              f'{pass_ / (pass_ + mail_relay.TICK):.0%} of a core idle; '
              f'{one * 1000:.0f}ms to take one more')
        self.assertLess(pass_ / (pass_ + mail_relay.TICK), 0.05)


class Leaks(Pair):
    def test_a_reconnect_leaves_nothing_running(self):
        before = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(before)))
        os.environ.update(self.mac.env, T3CODE_HOME=str(self.mac.home/'none'))
        had = threading.active_count()
        for _ in range(5):
            r, w = os.pipe()
            os.write(w, json.dumps({'t': 'hello', 'v': 1, 'host': 'pc'}).encode() + b'\n')
            os.close(w)
            with open(r, 'rb') as reader, open(os.devnull, 'wb') as writer:
                self.assertEqual(session('pc', reader, writer), 'closed')
        self.assertTrue(wait_until(lambda: threading.active_count() <= had, 40),
                        f'{threading.active_count() - had} threads left by 5 links')


class Turns(Case):
    """The Mac's T3, isolated. The PC is this test"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.mac = Faulty('mac', cls.server.home)
        cls.mac.env['T3CODE_HOME'] = str(cls.server.base)

    def setUp(self):
        self.mac.fault = ''
        self.t = self.server.start('hello', 'T ' + self.id().rsplit('_', 1)[1])
        self.assertTrue(wait_until(lambda: self.t.runs and not self.t.active()))

    def to_t3(self, text, **over):
        return message(text=text, to={'kind': 't3', 'id': self.t.id, 'name': 't',
                                      'host': 'mac'}, **over)

    def turns(self, text):
        return len([p for p in self.server.prompts(self.t.sid()) if text in p])

    def events(self, far, m):
        return {h['receipt']['event'] for h in list(far.heard)
                if h['t'] == 'receipt' and h['receipt']['message'] == m['id']}

    def offer(self, m):
        far = Peer(self, self.mac)
        self.assertTrue(far.got('directory', 30))
        far.say(t='message', message=m)
        return far

    def test_killed_around_the_command(self):
        for when in ('before', 'after'):
            with self.subTest(when):
                m = self.to_t3(f'kill-{when}')
                self.mac.fault = f"nth(Client, 'command', 1, '{when}')"
                far = self.offer(m)
                self.assertEqual(far.p.wait(30), -signal.SIGKILL)
                self.mac.fault = ''
                far = self.offer(m)
                self.assertTrue(wait_until(lambda: 'accepted' in self.events(far, m), 30))
                time.sleep(2)
                self.assertEqual(self.turns(f'kill-{when}'), 1)
                far.end()

    def test_an_answer_that_is_lost(self):
        """Asked again under the same id, whether or not T3 took the first"""
        for took in (True, False):
            with self.subTest(took=took):
                self.mac.fault = f'''
relay.DIRECTORY = 3
real, seen = Client.command, []
def lost(*a, **k):
    seen.append(1)
    if len(seen) > 1 or {took}:
        real(*a, **k)
    if len(seen) == 1:
        raise Uncertain('the connection to T3 dropped before it answered')
Client.command = lost'''
                m = self.to_t3(f'lost-{took}')
                far = self.offer(m)
                self.assertTrue(wait_until(
                    lambda: {'accepted', 'blocked'} & self.events(far, m), 30))
                time.sleep(2)
                self.assertNotIn('blocked', self.events(far, m))
                self.assertEqual(self.turns(f'lost-{took}'), 1)
                far.end()

    def test_a_disk_that_fills_after_the_command(self):
        """T3 has it, the receipt fails: the link drops, and the next one says accepted"""
        self.mac.fault = '''
real = mail.receipt
def full(m, event, **k):
    if event == 'accepted': raise OSError(28, 'No space left on device')
    return real(m, event, **k)
mail.receipt = full'''
        m = self.to_t3('disk-filled')
        far = self.offer(m)
        self.assertEqual(far.p.wait(30), 0)
        self.assertEqual(self.events(far, m), {'arrived'})
        self.mac.fault = ''
        far = self.offer(m)
        self.assertTrue(wait_until(lambda: 'accepted' in self.events(far, m), 30))
        time.sleep(2)
        self.assertEqual(self.turns('disk-filled'), 1)

    def test_killed_between_storing_and_arrived(self):
        """The next link finds it stored with no receipt, and the repeat is a moment late"""
        m = self.to_t3('stored-only')
        self.mac.fault = "nth(os, 'link', 1, 'after')"
        # The list of agents comes first and is not written with os.link
        far = self.offer(m)
        self.assertEqual(far.p.wait(30), -signal.SIGKILL)
        self.mac.fault = ''
        far = Peer(self, self.mac)
        self.assertTrue(far.got('directory', 30))
        time.sleep(3)
        far.say(t='message', message=m, age=1)
        self.assertTrue(wait_until(lambda: {'accepted', 'blocked'} & self.events(far, m), 30))
        self.assertNotIn('blocked', self.events(far, m), mail_reason(far, m))

    def test_age_by_the_clock_of_the_sender(self):
        for text, at, age, event in (('clock-behind', -2 * 86400, 1, 'accepted'),
                                     ('clock-ahead', 2 * 86400, 1, 'accepted'),
                                     ('really-old', 0, 2 * 86400, 'blocked')):
            with self.subTest(text):
                m = self.to_t3(text, at=time.time() + at)
                far = Peer(self, self.mac)
                self.assertTrue(far.got('directory', 30))
                far.say(t='message', message=m, age=age)
                self.assertTrue(wait_until(
                    lambda: {'accepted', 'blocked'} & self.events(far, m), 30))
                self.assertIn(event, self.events(far, m))
                far.end()

    def test_a_bad_date_does_not_stop_the_rest(self):
        far = self.offer(self.to_t3('bad-date', at=10**400))
        good = self.to_t3('good-date')
        far.say(t='message', message=good)
        self.assertTrue(wait_until(lambda: 'accepted' in self.events(far, good), 20),
                        'nothing reaches T3 any more, and the link looks up')

    def test_a_link_that_drops_while_it_waits(self):
        """T3 is well. The dialling end takes the message, then the link goes"""
        roster = self.mac.home/'.claude/bin/cc-roster'
        text = roster.read_text()
        self.addCleanup(roster.write_text, text)
        before = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(before)))
        os.environ.update(self.mac.env)
        self.addCleanup(setattr, mail_relay, 'DIRECTORY', mail_relay.DIRECTORY)
        mail_relay.DIRECTORY = 1
        r, w = os.pipe()
        back, out = os.pipe()
        m = self.to_t3('dropped')

        def other():
            os.write(w, json.dumps({'t': 'hello', 'v': 1, 'host': 'pc'}).encode() + b'\n')
            with open(back, 'rb') as heard:
                for line in heard:
                    if line.strip() and json.loads(line)['t'] == 'directory':
                        break
                roster.write_text(text.replace('#!/bin/bash', '#!/bin/bash\nsleep 1', 1))
                time.sleep(1.5)
                os.write(w, json.dumps({'t': 'message', 'message': m}).encode() + b'\n')
                wait_until(lambda: 'arrived' in mail.receipts(m['id']))
                os.close(w)
                heard.read()
        threading.Thread(target=other, daemon=True).start()
        with open(r, 'rb') as reader, open(out, 'wb') as writer:
            session('pc', reader, writer)
            time.sleep(6)
        self.assertNotIn('blocked', mail.receipts(m['id']),
                         mail.receipts(m['id']).get('blocked', {}).get('reason'))


if __name__ == '__main__':
    enter()
    if not os.getenv(MOUNTS):
        os.execvpe('unshare', ['unshare', '-m', sys.executable, '-B', *sys.argv],
                   {**os.environ, MOUNTS: '1'})
    unittest.main()
