"""Agent mail between two machines: two homes and a pipe where ssh would be. Both have
agents with the same names and ids, so only the host tells them apart.
python3 -B tests/mail_relay.py [Link|Stranger|Turns]. Turns runs an isolated T3 as the Mac"""
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path

from t3_server import REPO, Case, enter, wait_until

import agent_mail as mail
import mail_relay
from agent_mail_fixture import A, B, machine

ALPHA, BETA = {'CLAUDE_CODE_SESSION_ID': A}, {'CODEX_THREAD_ID': B}
# ssh that dies: passes N lines each way (0: any number), then drops both ends
CUT = r'''
import subprocess, sys, threading, os
up, down = int(sys.argv[1]), int(sys.argv[2])
p = subprocess.Popen(sys.argv[3:], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
def pass_on(a, b, limit):
    for n, line in enumerate(iter(a.readline, b''), 1):
        if limit and n > limit: break
        b.write(line); b.flush()
def carry(a, b, limit):
    try:
        pass_on(a, b, limit)
    except BrokenPipeError:
        # Its last lines may still be on their way: the other direction ends this
        if b is p.stdin: return
    p.kill(); os._exit(0)
upward = threading.Thread(target=carry, args=(sys.stdin.buffer, p.stdin, up), daemon=True)
upward.start()
print('Welcome to the Mac', flush=True)
carry(p.stdout, sys.stdout.buffer, down)
'''


class Machine:
    def __init__(self, name, home):
        self.name, self.home = name, Path(home)
        machine(self.home)
        self.env = {'HOME': str(home), 'CC_MAIL_HOME': f'{home}/mail', 'CC_MAIL_HOST': name}
        self.running = []

    def command(self, *args):
        return ['env', *(f'{k}={v}' for k, v in self.env.items()), 'bash',
                f'{REPO}/bin/cc-mail', *args]

    def cli(self, *args, rc=0, **env):
        r = subprocess.run(self.command(*args), text=True, capture_output=True, timeout=40,
                           stdin=subprocess.DEVNULL, env={**os.environ, **env})
        assert r.returncode == rc, (args, r.returncode, r.stdout, r.stderr)
        return r.stderr if rc else r.stdout

    def relay(self, other, up=0, down=0):
        p = subprocess.Popen(
            self.command('relay', other.name, '--', sys.executable, '-c', CUT, str(up), str(down),
                         *other.command('relay', self.name)),
            stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, start_new_session=True)
        self.running.append(p)
        return p

    def stop(self):
        for p in self.running:
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGTERM)
            p.wait(10)
            p.stderr.close()
        self.running = []

    def status(self, mid):
        return self.cli('status', mid).rstrip('\n').split('\t')[1]

    def boxes(self):
        return sorted(p.name for p in self.home.glob('mail/box/*/*.json'))


class Pair(unittest.TestCase):
    def setUp(self):
        for name in ('T3CODE_THREAD_ID', 'CLAUDE_CODE_SESSION_ID', 'CODEX_THREAD_ID'):
            os.environ.pop(name, None)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pc, self.mac = (Machine(n, Path(tmp.name)/n) for n in ('pc', 'mac'))
        self.addCleanup(self.pc.stop)

    def tearDown(self):
        for m in (self.pc, self.mac):
            self.assertFalse((m.home/'touched').exists(), 'something used a pane')

    def until(self, test, timeout=25):
        self.assertTrue(wait_until(test, timeout, 0.2))

    def link(self):
        p = self.pc.relay(self.mac)
        self.until(lambda: 'mac' in self.pc.cli('peers') and 'pc' in self.mac.cli('peers'))
        return p


class Link(Pair):
    def test_there_read_and_back(self):
        self.link()
        mid = self.pc.cli('send', 'beta@mac', 'please check', **ALPHA).split()[0]
        self.until(lambda: self.pc.status(mid) == 'on mac, unread')
        # The PC has a beta with that very id
        self.assertEqual(self.pc.cli('inbox', **BETA), '')
        self.assertIn('from alpha@pc (claude)', self.mac.cli('read', '--all', **BETA))
        self.until(lambda: self.pc.status(mid) == 'read')
        back = self.mac.cli('reply', mid[:8], 'done', **BETA).split()[0]
        self.until(lambda: self.mac.status(back) == 'on pc, unread')
        self.assertIn('done', self.pc.cli('read', '--all', **ALPHA))

    def test_sent_while_the_mac_is_away(self):
        self.link()
        self.pc.stop()
        mids = [self.pc.cli('send', 'beta@mac', f'n{i}', **ALPHA).split()[0] for i in range(3)]
        self.assertEqual(self.pc.status(mids[0]), 'waiting for mac')
        self.assertIn('3 waiting', self.pc.cli('peers'))
        self.pc.relay(self.mac)
        self.until(lambda: all(self.pc.status(m) == 'on mac, unread' for m in mids))
        self.assertEqual(self.mac.boxes(), sorted(m + '.json' for m in mids))

    def test_addresses_are_refused_and_not_guessed(self):
        self.assertIn('no relay to mac has run yet', self.pc.cli('send', 'beta@mac', 'x', rc=1))
        mail_home = self.pc.home/'mail/peers'
        mail_home.mkdir(parents=True)
        row = {'kind': 't3', 'name': 'Same', 'state': 'idle', 'where': 'w'}
        (mail_home/'mac.json').write_text(json.dumps({'host': 'mac', 'at': 1, 'agents': [
            {**row, 'id': 'thread:1:aaaaaa'}, {**row, 'id': 'thread:1:bbbbbb'},
            {**row, 'id': 'thread:1:cccccc', 'name': 'aaaaaa'}]}))
        for want in ('beta@mac', 't3:same@mac', 't3:aaaaaa@mac', 't3:bbbbb@mac', 'x@../../etc'):
            self.pc.cli('send', want, 'x', rc=1)
        self.assertEqual(self.pc.boxes(), [])
        self.assertEqual(self.pc.status(self.pc.cli('send', 't3:bbbbbb@mac', 'x').split()[0]),
                         'waiting for mac')

    def test_a_link_that_dies_after_every_line(self):
        """Cut at each point of the exchange in turn, then a good one: one copy, all known"""
        self.link()
        self.pc.stop()
        mid = self.pc.cli('send', 'beta@mac', 'once', **ALPHA).split()[0]
        back = self.mac.cli('send', 'alpha@pc', 'and back', **BETA).split()[0]
        for up, down in ((1, 0), (2, 0), (0, 1), (0, 2), (0, 3)):
            p = self.pc.relay(self.mac, up, down)
            self.assertIn(b'again in', p.stderr.readline())
            self.pc.stop()
        self.pc.relay(self.mac)
        self.until(lambda: self.pc.status(mid) == 'on mac, unread'
                   and self.mac.status(back) == 'on pc, unread')
        self.assertEqual(self.mac.boxes(), self.pc.boxes())
        self.assertEqual(len(self.mac.boxes()), 2)
        self.assertEqual(self.mac.cli('read', '--all', **BETA).count('once'), 1)

    def test_one_relay_and_the_right_machine(self):
        self.link()
        self.assertIn('already running', self.pc.cli('relay', 'mac', '--', 'false', rc=1))
        self.assertIn('another machine', self.pc.cli('relay', 'pc', '--', 'false', rc=1))
        wrong = self.pc.command('relay', 'laptop', '--', *self.mac.command('relay', 'pc'))
        self.pc.stop()
        p = subprocess.Popen(wrong, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                             start_new_session=True)
        self.pc.running.append(p)
        lines = [p.stderr.readline() for _ in range(2)]
        self.assertIn(b'that is mac, not laptop', b''.join(lines))


    def test_a_renamed_machine_does_not_lose_mail_quietly(self):
        self.pc.cli('send', 'beta', 'x', **ALPHA)
        self.pc.env['CC_MAIL_HOST'] = 'desk'
        self.assertIn('has mail as pc', self.pc.cli('relay', 'mac', '--', 'false', rc=1))


class Stranger(Pair):
    """What the other end says is not believed: straight into one Relay, no processes"""

    def setUp(self):
        super().setUp()
        before = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(before)))
        os.environ.update(self.pc.env)
        self.relay = mail_relay.Relay('mac', io.BytesIO(), io.BytesIO())
        mail.save_peer('mac', [{'kind': 'codex', 'id': B, 'name': 'beta', 'state': '', 'where': ''}])
        self.sender = {'kind': 'claude', 'id': A, 'name': 'alpha'}

    def said(self):
        out = []
        while not self.relay.outbound.empty():
            out.append(self.relay.outbound.get())
        return out

    def given(self, **over):
        return {'v': 1, 'id': str(uuid.uuid4()), 'at': time.time(), 'reply_to': None, 'text': 'x',
                'from': {'kind': 'codex', 'id': B, 'name': 'beta', 'host': 'mac'},
                'to': {'kind': 'claude', 'id': A, 'name': 'alpha', 'host': 'pc'}, **over}

    def test_messages_that_are_refused(self):
        good = self.given()
        self.relay.handle({'t': 'message', 'message': good})
        self.assertEqual([s['t'] for s in self.said()], ['receipt'])
        other = dict(good['from'], host='laptop')
        for bad in (dict(good, text='other words'), self.given(v=2), self.given(text='x' * 100_001),
                    self.given(text='\ud800'), self.given(**{'from': other}),
                    self.given(to=dict(good['to'], host='mac')), self.given(at='now'),
                    self.given(reply_to='../x')):
            self.relay.handle({'t': 'message', 'message': bad})
            self.assertEqual([s['t'] for s in self.said()], ['refused'], bad['id'])
        for junk in (None, [], {'id': '../../x'}, {'id': 7}):
            self.relay.handle({'t': 'message', 'message': junk})
        self.assertEqual(self.said(), [])
        self.assertEqual([m['text'] for m in mail.messages()], ['x'])

    def test_receipts_only_for_what_went_there(self):
        mine = mail.send(self.sender, 'beta@mac', 'x')
        local = mail.send(self.sender, 'beta', 'x')
        for m, event in ((mine, '../../x'), (local, 'read')):
            self.relay.handle({'t': 'receipt', 'receipt': {'message': m['id'], 'event': event}})
        self.assertEqual((mail.state(mine), mail.state(local)), ('waiting for mac', 'unread'))
        self.relay.handle({'t': 'ack', 'id': '../../../x', 'event': 'read'})
        self.relay.handle({'t': 'refused', 'id': mine['id'], 'reason': 'no\x1b[2J room'})
        self.assertEqual(mail.state(mine), 'refused by mac: no room')
        self.said()
        # Final: a new link does not offer it again
        self.relay.outgoing()
        self.assertEqual(self.said(), [])
        self.assertEqual([p for p in self.pc.home.rglob('x*')], [])

    def test_a_repeat_goes_where_the_first_went(self):
        """The name now means someone else, on another machine or here"""
        row = {'kind': 'codex', 'name': 'beta', 'state': '', 'where': ''}
        mid = str(uuid.uuid4())
        first = mail.send(self.sender, 'beta@mac', 'x', mid=mid)
        self.assertEqual(first.get('state'), 'waiting for mac')
        mail.save_peer('mac', [{**row, 'id': A}])
        for want in ('beta@mac', 'beta', 'gone@mac', 'x@laptop'):
            again = mail.send(self.sender, want, 'x', mid=mid)
            self.assertEqual((again['to'], again['at']), (first['to'], first['at']), want)
        for sender, text in ((self.sender, 'y'), (dict(self.sender, id=B), 'x')):
            with self.assertRaises(mail.MailError):
                mail.send(sender, 'beta@mac', text, mid=mid)
        self.assertEqual(len(mail.messages()), 1)
        with self.assertRaises(mail.MailError):
            mail.put(dict(mail.messages()[0], to=dict(first['to'], id=A)))

    def test_a_broken_list_is_harmless(self):
        self.relay.handle({'t': 'directory', 'agents': [None, {'kind': 'claude'}, {
            'kind': 'claude', 'id': A, 'name': 'n' * 999, 'state': '', 'where': ''}]})
        self.assertEqual([len(a['name']) for a in mail.peer('mac')['agents']], [300])
        row, = [r for r in mail.recipients() if r['host'] == 'mac']
        self.assertEqual((row['target'], row['on']), (A + '@mac', 'pane'))
        self.assertAlmostEqual(row['seen'], time.time(), delta=5)


class Turns(Case):
    """The PC writes to threads of a T3 on the Mac"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.mac = Machine('mac', cls.server.home)
        cls.mac.env['T3CODE_HOME'] = str(cls.server.base)
        # No T3 of its own: without this the PC would reach the Mac's
        cls.pc = Machine('pc', Path(tmp.name)/'pc')
        cls.pc.env['T3CODE_HOME'] = tmp.name + '/none'
        cls.addClassCleanup(cls.pc.stop)
        cls.free = cls.server.start('hello', 'Far one')
        cls.held = cls.server.start('hello', 'Far held')
        assert wait_until(lambda: all(t.runs and not t.active() for t in (cls.free, cls.held)))
        cls.pc.relay(cls.mac)
        assert wait_until(lambda: 'heard' in cls.pc.cli('peers'), 25)

    def got(self, t):
        return [p for p in self.server.prompts(t.sid()) if '[from' in p]

    def until(self, test):
        self.assertTrue(wait_until(test, 25, 0.2))

    def test_a_turn_on_the_mac_and_its_answer(self):
        mid = self.pc.cli('send', f't3:{self.free.id[-6:]}@mac', 'go', **ALPHA).split()[0]
        self.until(lambda: self.pc.status(mid) == 'accepted by T3')
        self.until(lambda: self.got(self.free))
        prompt, = self.got(self.free)
        self.assertTrue(prompt.startswith('[from alpha@pc] go\n'))
        self.assertIn(f'cc-mail reply {mid[:8]}', prompt)
        self.mac.cli('reply', mid[:8], 'went', T3CODE_THREAD_ID=self.free.id)
        self.until(lambda: 'went' in self.pc.cli('inbox', **ALPHA))
        self.assertIn('from Far one@mac (t3)', self.pc.cli('read', '--all', **ALPHA))

    def test_held_there_says_why_and_waits_for_someone_there(self):
        path = self.mac.home/'.claude/sessions/1.json'
        path.write_text(json.dumps({'pid': os.getpid(), 'sessionId': self.held.sid(),
                                    'entrypoint': 'cli'}))
        mid = self.pc.cli('send', 't3:far-held@mac', 'later', **ALPHA).split()[0]
        self.until(lambda: 'not given to T3: open in a terminal' in self.pc.status(mid))
        path.unlink()
        time.sleep(1.5)
        self.assertEqual(self.got(self.held), [])
        self.mac.cli('flush')
        self.until(lambda: self.pc.status(mid) == 'accepted by T3')
        self.assertTrue(wait_until(lambda: len(self.got(self.held)) == 1))


if __name__ == '__main__':
    enter()
    unittest.main()
