"""A Codex thread in T3 that hands its work over: what reaches it while it is frozen, what it
still has to do, and a handover cut short. A real T3 and a real Codex, its model a script, with
the fleet's hook as Codex has it: trusted, in the one process T3 runs all threads in.
python3 -B tests/t3_codex_frozen.py [Class.test], up to a minute each"""
import contextlib
import base64
import fcntl
import io
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

from t3_agents import Both, Handover as Base
from t3_server import enter, wait_until
import blocked
import codex_fleet
import t3_left
from t3_ui import Drafts

PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAA'
                       'AABJRU5ErkJggg==')
COMMAND = '"$HOME/.claude/bin/cc-codex" hook'


class Hooked(Both):
    def with_codex(self):
        super().with_codex()
        (self.home/'.codex/hooks.json').write_text(json.dumps({'hooks': {'UserPromptSubmit': [
            {'hooks': [dict(type='command', command=COMMAND, timeout=10)]}]}}))
        # Trusted by its hash, which only Codex can tell
        with subprocess.Popen(['codex', 'app-server'], stdin=subprocess.PIPE, text=True, cwd=self.repo,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as p:
            def ask(n, method, params):
                p.stdin.write(json.dumps(dict(id=n, method=method, params=params)) + '\n')
                p.stdin.flush()
                return next(m for m in map(json.loads, p.stdout) if m.get('id') == n)['result']
            ask(1, 'initialize', {'clientInfo': {'name': 't', 'version': '1'}})
            hook, = ask(2, 'hooks/list', {'cwds': [str(self.repo)]})['data'][0]['hooks']
            p.kill()
        with (self.home/'.codex/config.toml').open('a') as f:
            f.write(f'[hooks.state."{hook["key"]}"]\ntrusted_hash = "{hook["currentHash"]}"\n')


class Codex(Base):
    @classmethod
    def setUpClass(cls):
        if not os.environ['T3_TEST_CODEX']:
            raise unittest.SkipTest('no Codex here')
        Base.server = cls.server = Hooked()
        cls.addClassCleanup(cls.server.close)
        cls.begin()
        if sqlite := os.environ['T3_TEST_SQLITE']:  # cc-t3's, for a thread no window has shown
            (cls.server.bin/'sqlite3').symlink_to(sqlite)

    def say(self, t, text, *pictures):
        """As T3's own app and its tools do, which ask none of our guards"""
        mid = str(uuid.uuid4())
        files = self.server.client.persist(t.id, mid, [(n, 'image/png', p) for n, p in pictures])
        self.server.client.command('message.dispatch', threadId=t.id, messageId=mid,
                                   text=text, attachments=files, createdBy='user', creationSource='web',
                                   dispatchMode={'type': 'queue_after_active'})

    def hand(self, t, note, *more):
        return self.sh('cc-handover', t.sid(), '--new', '--t3', '--note', self.note(note), '--model',
                       self.server.offer, *more)

    def frozen(self, t, note, *more):
        self.hand(t, note, *more)
        self.assertEqual(self.entry(t.sid())['state'], 'pending')

    def kept(self, t):
        path = self.home/f'.codex/fleet/frozen/{t.sid()}'
        return [json.loads(x)['text'] for x in path.read_text().splitlines()] if path.exists() else []

    def blocked(self, t, text):
        self.say(t, text)
        self.assertTrue(wait_until(lambda: text in self.kept(t), 30), self.said(t))
        self.done(t)
        self.assertNotIn('Echo: ' + text, self.said(t))

    def times(self, t, text):
        return sum(text in x for x in self.heard(t))


class Frozen(Codex):
    def test_a_message_goes_to_the_successor(self):
        t = self.agent('Mill', True)
        self.frozen(t, 'accept after mill-go', '--keep')
        self.blocked(t, 'mind the gap')
        self.blocked(t, '[from anna] the patch is ready')
        self.assertIn('handed over', self.sh('wz', 'send', 'mill', 'by wz', rc=1))
        (self.home/'mill-go').touch()
        _, new, _ = self.accepted(t.sid())
        self.done(new)
        for text in ('mind the gap', 'From anna to mill', '| [from anna] the patch is ready'):
            self.assertTrue(any(text in x for x in self.said(new)), self.said(new))
        # The source stays for ten minutes, and nobody would look in it
        self.say(t, 'later still')
        self.say(t, '[from anna] another one')
        self.assertTrue(wait_until(lambda: self.times(new, 'another one'), 60), self.log())
        time.sleep(4)
        self.assertEqual([self.times(new, x) for x in ('later still', 'another one', 'mind the gap')],
                         [1, 1, 0])
        self.assertTrue(any(x.startswith('[from anna] another one') for x in self.heard(new)))
        self.assertEqual(self.kept(t), [])

    def test_a_picture_goes_with_its_words(self):
        """T3 names the file it saved in the prompt, so the kept text leads to it"""
        t = self.agent('Kiln', True)
        self.frozen(t, 'accept after kiln-go', '--keep')
        pictures = [PNG + bytes([n]) for n in range(3)]
        for n, words in enumerate(('as in this one', '')):
            self.say(t, words, (f'{n}.png', pictures[n]))
            self.assertTrue(wait_until(lambda: len(self.kept(t)) == n + 1, 30), self.said(t))
            self.done(t)
        (self.home/'kiln-go').touch()
        _, new, _ = self.accepted(t.sid())
        self.done(new)
        self.say(t, 'and this one', ('2.png', pictures[2]))
        self.assertTrue(wait_until(lambda: self.times(new, 'and this one'), 60), self.log())
        self.done(new)
        self.server.client.command('thread.archive', threadId=t.id)
        time.sleep(2)
        for heard, names in ((self.said(new), '01'), (self.heard(new), '2')):
            for n in names:
                found = re.search(rf'"{n}\.png" is saved at: ([^\]\n]+)\]', '\n'.join(heard))
                self.assertTrue(found, heard)
                self.assertEqual(Path(found[1]).read_bytes(), pictures[int(n)])

    def test_a_handover_nobody_takes_gives_it_back(self):
        t = self.agent('Forge', True)
        self.frozen(t, 'leave it unaccepted')
        self.blocked(t, 'mind the step')
        self.sh('cc-mail', 'send', 't3:' + t.id, 'by mail', rc=3)
        self.assertTrue(wait_until(lambda: not self.entry(t.sid()), 60), self.log())
        self.assertTrue(wait_until(lambda: 'Echo: mind the step' in self.said(t), 60), self.log())
        self.assertTrue(wait_until(lambda: any('by mail' in x for x in self.said(t)), 30), self.heard(t))
        self.assertEqual(self.times(t, 'mind the step'), 2)
        self.assertEqual(self.kept(t), [])

    def test_real_work_in_the_source_still_refuses(self):
        t = self.agent('Quay', True)
        self.frozen(t, 'accept after quay-go')
        entry = self.home/f'.codex/fleet/transfers/{t.sid()}'
        saved = entry.read_text()
        entry.unlink()
        self.say(t, 'got through')
        self.assertTrue(wait_until(lambda: 'Echo: got through' in self.said(t), 30))
        entry.write_text(saved)
        self.blocked(t, 'one more')
        (self.home/'quay-go').touch()
        self.assertTrue(wait_until(lambda: 'quay still has the work' in self.log(), 60), self.log())
        self.assertIn('was not blocked', self.log())

    def test_what_was_typed_in_its_window(self):
        t = self.agent('Loft', True)
        u = self.pane(21, t)
        (self.home/'pid-21').write_text(str(u.pid))
        self.frozen(t, 'accept after loft-go')
        u.send('do not lose me\r')
        u.until('not sent: this session has been handed over')
        u.until('❯ do not lose me')
        time.sleep(1)
        (self.home/'loft-go').touch()
        _, new, _ = self.accepted(t.sid())
        self.assertTrue(wait_until(lambda: u.pump(0) or '--pane-id 21' in self.mux('kill-pane'), 60),
                        self.log())
        self.named('loft', new.id)
        v = self.pane(22, new)
        v.until('up brings back what was not sent')
        v.send('\x1b[A')
        v.until('❯ do not lose me')
        self.assertEqual(self.times(new, 'do not lose me'), 0)


class Busy(Codex):
    def status(self, t):
        return next((x for x in self.sh('cc-codex', 'status').splitlines()
                     if x.startswith(t.sid()) and 'goes to T3' in x), '')

    def test_it_waits_for_a_subagent(self):
        for kind, call in (('delegate', ['mcp__t3_code_direct.delegate_task', dict(
                task='hold delegate-go', title='Helper')]), ('agent', ['collaboration.spawn_agent', dict(
                    task_name='helper', fork_turns='none', message='hold agent-go')])):
            with self.subTest(kind):
                t = self.agent(f'Boss {kind}', True)
                self.say(t, 'call ' + json.dumps([call]))
                self.assertTrue(wait_until(lambda: any(i['type'] == 'subagent' for i in t.items()), 30))
                self.done(t)
                time.sleep(1)
                self.assertIn('as soon as its turn ends', self.hand(t, 'after the subagent'))
                time.sleep(5)
                self.assertEqual(self.entry(t.sid()), {})
                self.assertIn('a subagent still works', self.status(t))
                (self.home/f'{kind}-go').touch()
                e, _, _ = self.accepted(t.sid())
                # Its result was read by whoever asked for it
                self.assertEqual(self.kept(t), [])
                self.assertGreater(int(e['origins'][t.sid()][1].split()[1]), 2)

    def test_a_queue_is_worked_off_first(self):
        t = self.agent('Yard', True)
        for text in ('hold yard-go', 'second', 'third'):
            self.say(t, text)
        self.assertTrue(wait_until(lambda: len(t.queued()) == 2, 30))
        self.assertIn('as soon as its turn ends', self.hand(t, 'after the queue'))
        (self.home/'yard-go').touch()
        self.accepted(t.sid())
        for text in ('second', 'third'):
            self.assertIn('Echo: ' + text, self.said(t))

    def test_a_held_queue_is_named(self):
        t = self.agent('Shed', True)
        self.say(t, 'hold shed-go')
        self.say(t, 'waits')
        self.assertTrue(wait_until(lambda: t.queued() and t.active(), 30))
        self.server.client.command('run.interrupt', threadId=t.id, runId=t.active()['id'],
                                   reason='test', holdQueue=True)
        self.assertTrue(wait_until(lambda: not t.active() and t.queued(), 30))
        self.hand(t, 'after it')
        self.assertIn('1 message waits in its queue', self.status(t))
        self.server.client.command('queue.resume', threadId=t.id)
        self.accepted(t.sid())
        self.assertIn('Echo: waits', self.said(t))


class CutShort(Codex):
    @staticmethod
    def spawning(token):
        out = subprocess.run(['ps', '-axww', '-o', 'args='], capture_output=True, text=True).stdout
        return any('cc-spawn' in x and token in x for x in out.splitlines())

    def test_a_launch_that_was_killed_goes_on(self):
        t = self.agent('Pier', True)
        with subprocess.Popen([self.home/'.claude/bin/cc-handover', t.sid(), '--new', '--t3', '--no-note',
                               '--model', self.server.offer],
                              stdin=subprocess.DEVNULL, start_new_session=True, cwd=self.repo,
                              env={**os.environ, 'PATH': f"{self.home}/.claude/bin:{os.environ['PATH']}"}) as p:
            self.assertTrue(wait_until(lambda: self.entry(t.sid()).get('launcher'), 60, 0.01))
            token = self.entry(t.sid())['token']
            self.assertTrue(wait_until(lambda: self.spawning(token), 20, 0.01))
            os.kill(self.entry(t.sid())['launcher'], signal.SIGKILL)
            p.wait(30)
        # Whether the new thread has the brief by then or not, the source does not stay frozen
        self.assertTrue(wait_until(lambda: self.entry(t.sid()).get('state') in (None, 'accepted'), 90),
                        (self.entry(t.sid()), self.log()))
        if not self.entry(t.sid()):
            self.say(t, 'go on then')
            self.assertTrue(wait_until(lambda: 'Echo: go on then' in self.said(t), 30))

    def status_text(self):
        return subprocess.run([self.home/'.claude/bin/cc-codex', 'status'], capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=60).stdout

    def reserved(self, t, name, **more):
        """As a launch leaves it that ended before it could say how it went"""
        gone = subprocess.Popen(['true'])
        gone.wait()
        sid, token, brief = t.sid(), str(uuid.uuid4()), self.home/f'brief-{name}'
        brief.write_text(f'accept after {name}-go')
        path = self.home/f'.codex/fleet/transfers/{sid}'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(dict(
            token=token, source=sid, sources=[sid], state='dispatching', receiver='', provider='codex',
            names={sid: name}, created=int(time.time()), into='t3', launcher=gone.pid, path=str(brief),
            title=f'{name}-next', threads={sid: t.id}, stays=False, keep=False, newname='',
            cwd=str(self.repo), origins={sid: ['-', 't3 1 completed']}, **more)))
        return sid, token, brief

    def test_a_thread_that_has_the_brief_is_found(self):
        t = self.agent('Weir', True)
        sid, token, brief = self.reserved(t, 'weir')
        new = self.server.start(f'Read the explicit handover brief at {brief}. Then run cc-codex accept '
                                f'{token} there.', 'weir-next', codex=True)
        self.assertIn('Taken up again', self.status_text())
        self.assertTrue(wait_until(lambda: self.entry(sid).get('state') == 'pending', 60), self.log())
        self.blocked(t, 'one for the road')
        (self.home/'weir-go').touch()
        _, heir, _ = self.accepted(sid)
        self.assertEqual(heir.id, new.id)
        self.named('weir', new.id)

    def test_its_launcher_has_a_pid_of_another(self):
        t = self.agent('Slip', True)
        sid, *_ = self.reserved(t, 'slip')
        path = self.home/f'.codex/fleet/transfers/{sid}'
        path.write_text(json.dumps(dict(json.loads(path.read_text()), launcher=os.getpid())))
        self.say(t, 'still there')
        self.assertTrue(wait_until(lambda: 'Echo: still there' in self.said(t), 60), self.log())
        self.assertEqual(self.entry(sid), {})

    def test_what_it_was_sent_when_the_launch_is_refused_or_cancelled(self):
        t = self.agent('Berth', True)
        path = self.home/f'.codex/fleet/transfers/{t.sid()}'
        path.parent.mkdir(parents=True, exist_ok=True)
        for how in ('refused', 'cancelled'):
            with self.subTest(how):
                # As its own launch holds it
                with (self.home/'.codex/fleet/transfer.lock').open('a') as launch:
                    fcntl.flock(launch, fcntl.LOCK_EX)
                    sid, token, _ = self.reserved(t, 'berth')
                    self.blocked(t, 'while it was ' + how)
                    if how == 'refused':
                        subprocess.run([sys.executable, '-B', '-c', 'import json, sys, t3_handover as h; '
                                        'h.release(json.load(sys.stdin))'], input=path.read_bytes(),
                                       env={**os.environ, 'HOME': str(self.home)}, check=True,
                                       cwd=Path(blocked.__file__).parent, timeout=30)
                        self.assertFalse(path.exists())
                if how == 'cancelled':
                    env = {k: v for k, v in os.environ.items()
                           if k not in ('CODEX_THREAD_ID', 'CLAUDE_CODE_SESSION_ID')}
                    subprocess.run([self.home/'.claude/bin/cc-codex', 'cancel', token], env=env,
                                   stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
                self.assertTrue(wait_until(lambda: f'Echo: while it was {how}' in self.said(t), 60),
                                self.log())
                self.assertEqual((self.entry(sid), self.kept(t)), ({}, []))

    def test_nobody_was_launched(self):
        t = self.agent('Dock', True)
        sid, *_ = self.reserved(t, 'dock')
        # As after a reboot: the first word to it finds that nothing sees to it
        self.say(t, 'anybody there')
        self.assertTrue(wait_until(lambda: 'Echo: anybody there' in self.said(t), 60), self.log())
        self.assertEqual(self.entry(sid), {})
        self.assertTrue(wait_until(lambda: 'dock still has the work' in self.log(), 10), self.log())


class Kept(unittest.TestCase):
    def test_a_line_cut_short_and_one_from_before(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(blocked, 'KEPT', Path(d)):
            blocked.keep('s', 'old')
            since = blocked.kept('s')[0]['at']
            time.sleep(0.01)
            with (Path(d)/'s').open('a') as f:
                f.write('{"at": 17, "te')
            blocked.keep('s', 'on the same line')
            blocked.keep('s', 'after')
            found = [k['text'] for k in blocked.kept('s', since)]
            self.assertEqual(len(found), 2)
            self.assertIn('on the same line', found[0])
            self.assertEqual([x for _, x in blocked.missed('s', since, 2)], found[:1])
            blocked.drop('s', 3, since)
            self.assertFalse((Path(d)/'s').exists())
            self.assertIn('old', (Path(d)/'s.unread').read_text())

    def test_the_whole_of_a_long_one(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(blocked, 'KEPT', Path(d)/'f'), \
                mock.patch.object(codex_fleet, 'ROOT', Path(d)):
            text = 'long ' * 4000 + 'its end'
            blocked.keep('s', text)
            said = io.StringIO()
            with contextlib.redirect_stdout(said):
                codex_fleet.show_missed(dict(token='k', created=0, names={'s': 'mill'},
                                             origins={'s': ['-', 't3 1 completed']}, threads={'s': 't'}))
            whole, = (Path(d)/'briefs').iterdir()
            self.assertEqual(whole.read_text(), text)
            self.assertIn(str(whole), said.getvalue())
            self.assertEqual(blocked.kept('s'), [])

    def test_words_of_a_window_nobody_opened_go_on(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, XDG_CACHE_HOME=d):
            t3 = mock.Mock()
            t3.client.base = 'b'
            one, two = (Drafts('b', x) for x in ('one', 'two'))
            one.save(dict(draft='typed in one', sending=[]))
            one.close(), two.close()
            t3_left.leave_words(t3, 'one', 'two')
            t3_left.leave_words(t3, 'two', 'three')
            three = Drafts('b', 'three')
            three.close()
            self.assertEqual(json.loads(three.path.with_suffix('.left').read_text()), ['typed in one'])
            self.assertFalse(two.path.with_suffix('.left').exists())

    def test_a_text_that_waits_while_the_file_goes(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(blocked, 'KEPT', Path(d)):
            blocked.keep('s', 'one')
            with (Path(d)/'s').open() as f:
                fcntl.flock(f, fcntl.LOCK_EX)
                late = threading.Thread(target=blocked.keep, args=('s', 'two'))
                late.start()
                time.sleep(0.3)
                (Path(d)/'s').unlink()
            late.join(5)
            self.assertEqual([k['text'] for k in blocked.kept('s')], ['two'])
            blocked.drop('s', 1)
            self.assertFalse((Path(d)/'s').exists())


if __name__ == '__main__':
    enter()
    # Those it inherits run in t3_agents
    for cls in (Codex, Frozen, Busy, CutShort):
        for name in dir(Base):
            if name.startswith('test_'):
                setattr(cls, name, None)
    unittest.main()
