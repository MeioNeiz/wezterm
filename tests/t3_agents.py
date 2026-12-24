"""Agents inside T3 as part of the fleet: they run the scripts themselves, on an isolated T3
with a real Codex (its model a script), a fake claude and a fake mux. One server for all of
them, and each test a thread of its own, as most of their time is waiting.
python3 -B tests/t3_agents.py [part of a test's name]..."""
import json
import os
import pty
import signal
import subprocess
import sys
import threading
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from t3_server import REPO, Case, Server, Terminal, enter, wait_until

WZCLI = r'''#!/bin/bash
case $1 in
list) cat "$HOME/panes" ;;
get-text) echo "screen of $*" ;;
spawn | split-pane) echo "$*" >>"$HOME/mux.log"; echo 77 ;;
*) echo "$*" >>"$HOME/mux.log"
   [[ $1 == kill-pane && -f $HOME/pid-$3 ]] && kill "$(<"$HOME/pid-$3")"
   exit 0 ;;
esac
'''


class Both(Server):
    codex = True


class Agents(Case):
    setUpClass = classmethod(lambda cls: None)

    @classmethod
    def begin(cls):
        cls.server.codex_model()
        cls.home, cls.repo = cls.server.home, cls.server.repo
        b = cls.home/'.claude/bin'
        b.mkdir(parents=True)
        for src in (REPO/'bin').iterdir():
            if src.name != 'wzcli':
                (b/src.name).symlink_to(src)
        (b/'wzcli').write_text(WZCLI)
        (b/'wzcli').chmod(0o755)
        (cls.home/'panes').write_text(json.dumps([dict(
            pane_id=p, workspace='shop', tab_id=p, window_id=1, title='x', tab_title='',
            left_col=0, top_row=0, is_zoomed=False, tty_name=None, cwd=cls.repo.as_uri(),
            size=dict(rows=40, cols=400)) for p in range(21, 41)]))

    def mux(self, word):
        """What was asked of wezterm with that word in it"""
        path = self.home/'mux.log'
        lines = path.read_text().splitlines() if path.exists() else []
        return '\n'.join(x for x in lines if word in x)

    def agent(self, title, codex=False, text='hello'):
        t = self.server.start(text, title, codex=codex)
        if text == 'hello':
            self.done(t)
        return t

    def done(self, t, seconds=60):
        self.assertTrue(wait_until(lambda: t.runs and not t.active() and not t.queued(), seconds))
        return t

    def pane(self, n, t):
        u = Terminal(command=['bash', '-c', 'SSH_TTY=$(tty) exec bash "$0" "$@"',
                              str(REPO/'bin/cc-t3-ui'), '--pick', t.id], env={'WEZTERM_PANE': str(n)})
        self.addCleanup(lambda: u.code is None and u.close(signal.SIGKILL))
        path = self.home/f'.claude/fleet/t3-panes/{n}.json'

        def linked():
            u.pump(0)
            try:
                return json.loads(path.read_text())['sid'] == t.sid()
            except (OSError, ValueError):
                return False
        self.assertTrue(wait_until(linked, 15))
        return u

    def said(self, t):
        return [i['text'] for i in t.items() if i['type'] == 'assistant_message' and i.get('text')]

    def heard(self, t):
        return [m['text'] for m in t.messages.values() if m.get('role') == 'user']

    def does(self, t, command):
        """What the agent's own shell printed"""
        mid = os.urandom(8).hex()
        self.server.client.command('message.dispatch', threadId=t.id, messageId=mid,
                                   text=f'run export PATH=$HOME/.claude/bin:$PATH; {{ {command}; }} '
                                   '2>&1; echo "rc $?"', attachments=[], createdBy='user',
                                   dispatchMode={'type': 'queue_after_active'}, creationSource='web')

        def reply():
            run = next((r for r in t.runs.values() if r.get('userMessageId') == mid), {})
            return run.get('completedAt') and [
                i['text'] for i in t.items() if i.get('runId') == run['id'] and i.get('text') and
                i['type'] == 'assistant_message']
        self.assertTrue(wait_until(reply, 45), command)
        return reply()[-1]

    def sh(self, *args, rc=0, **env):
        r = subprocess.run([self.home/'.claude/bin'/args[0], *args[1:]], text=True,
                           capture_output=True, timeout=60, stdin=subprocess.DEVNULL, cwd=self.repo,
                           env={**os.environ, 'PATH': f"{self.home}/.claude/bin:{os.environ['PATH']}",
                                **env})
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return r.stdout + r.stderr


class Spawn(Agents):
    def leads(self, codex, n):
        kind = 'Codex' if codex else 'Claude'
        t = self.agent(f'{kind} Lead', codex)
        ui = self.pane(n, t)
        # As the guidance words it
        out = self.does(t, 'cc-spawn --tab --from "$WEZTERM_PANE" --cwd "$PWD" --t3 '
                        f'--name {kind.lower()}-worker -- "job one"')
        self.assertIn('rc 0', out)
        self.assertRegex(self.mux(f'{kind.lower()}-worker'),
                         rf'(split-pane --pane-id {n} |spawn --new-window --workspace __cc_spawn_)')
        want = f'[from {kind.lower()}-worker] finished: Echo: job one'
        self.assertTrue(wait_until(lambda: want in self.heard(t), 20), self.heard(t))
        # A second job by message is told of as well, and nobody answers an answer
        self.assertIn(f'{kind.lower()}-worker: given to T3',
                      self.does(t, f'wz send {kind.lower()}-worker "job two"'))
        self.assertTrue(wait_until(lambda: any('job two' in x for x in self.heard(t)), 20))
        time.sleep(3)
        told = [x for x in self.heard(t) if x.startswith('[from ')]
        self.assertEqual(told, [want, f'[from {kind.lower()}-worker] finished: Echo: '
                                f'[from {kind.lower()}-lead] job two'])
        ui.close(signal.SIGTERM)
        # With no pane of its own any more: the workspace that has the repository open
        out = self.does(t, f'cc-spawn --tab --from "$WEZTERM_PANE" --t3 --name {kind.lower()}-two -- hi')
        self.assertIn('workspace shop', out)
        self.assertRegex(self.mux(f'{kind.lower()}-two'), r'^(split-pane --pane-id|spawn) ')

    def test_codex_leads(self):
        self.leads(True, 21)

    def test_claude_leads(self):
        self.leads(False, 22)

    def test_a_native_worker_is_not_taken_for_its_t3_starter(self):
        t = self.agent('Starts native')
        self.pane(23, t)
        self.assertIn('rc 0', self.does(t, 'cc-spawn --right --squeeze --native --codex --name nat -- hi'))
        log = self.mux(' nat ')
        self.assertIn('split-pane --pane-id 23', log)
        for name in ('T3CODE_THREAD_ID', 'CLAUDE_CODE_TASK_LIST_ID', 'CODEX_SESSION_ID'):
            self.assertIn(f'-u {name}', log)
        self.assertIn(f'CC_CODEX_PARENT={t.sid()}', log)


class Talk(Agents):
    def test_every_way_round(self):
        c, x = self.agent('The Claude'), self.agent('The Codex', True)
        self.pane(24, c)
        self.pane(25, x)
        for a, b, me, to in ((c, x, 'the-claude', 'the-codex'), (x, c, 'the-codex', 'the-claude')):
            out = self.does(a, f'wz send --receipt {to} "over to you"')
            self.assertIn(f'{to}: given to T3 as a turn', out)
            self.assertTrue(wait_until(lambda: f'[from {me}] over to you' in self.heard(b), 10))
            self.done(b)
            self.assertIn('finished\n', self.does(a, f'wz wait {to} --state finished --timeout 20') + '\n')
            out = self.does(a, f'wz last {to}')
            self.assertIn('turn finished', out)
            self.assertIn(f'Echo: [from {me}] over to you', out)
            self.assertIn('screen of get-text', self.does(a, f'wz read {to}'))
            self.assertIn(to, self.does(a, 'cc-peers'))
            self.assertEqual([m for m in self.heard(a) if m.startswith(f'[from {to}] finished')], [],
                             'only a starter is told')
            got = json.loads(self.sh('wz', 'last', '--json', to))
            self.assertEqual((got['sid'], got['turn_finished'], got['name']), (b.sid(), True, to))
        self.assertEqual(self.mux('send-text'), '')


class Closed(Agents):
    def test_in_mid_turn(self):
        for codex, n, kind in ((False, 26, 'claude'), (True, 27, 'codex')):
            t = self.agent(f'Shut {kind}', codex)
            u = self.pane(n, t)
            peer = self.agent(f'Peer {kind}')
            u.send(f'hold go-{kind}\r')
            self.assertTrue(wait_until(t.active, 10))
            u.close(signal.SIGKILL)
            name = f'shut-{kind}'
            self.assertIn('queued as its next turn', self.sh('wz', 'send', '--later', name, 'one more'))
            self.assertIn(f'{name}  busy', self.sh('wz', 'last', name))
            self.assertIn('on no screen', self.sh('wz', 'read', name))
            (self.home/f'go-{kind}').touch()
            self.assertIn('finished', self.sh('wz', 'wait', name, '--state', 'finished', '--timeout', '40'))
            self.assertIn('Echo: one more', self.sh('wz', 'last', name))
            self.assertEqual(self.heard(t).count('one more'), 1)
            # What it says itself still carries its name
            self.does(t, f'wz send peer-{kind} "from the dark"')
            self.assertTrue(wait_until(
                lambda: f'[from {name}] from the dark' in self.heard(peer), 10), self.heard(peer))

    def test_a_thread_no_pane_ever_showed(self):
        x, c = self.agent('Never Shown', True), self.agent('Hears it')
        self.does(x, 'wz send hears-it hi')
        self.assertTrue(wait_until(lambda: '[from never-shown] hi' in self.heard(c), 10), self.heard(c))
        self.assertIn('given to T3', self.sh('wz', 'send', 'never-shown', 'back'))
        self.done(x)
        self.assertIn('given to T3', self.sh('wz', 'send', x.sid(), 'by session'))

    def test_refusals(self):
        x = self.agent('Held one', True)
        self.agent('Twin', True)
        self.agent('Twin', True)
        hold = self.home/'.claude/fleet/hold'/x.sid()
        hold.parent.mkdir(parents=True, exist_ok=True)
        hold.write_text('x')
        self.assertIn('on hold', self.sh('wz', 'send', 'held-one', 'no', rc=1))
        self.assertIn('names 2 threads', self.sh('wz', 'send', 'twin', 'no', rc=1))
        self.assertIn('no T3 thread', self.sh('wz', 'send', 'nobody', 'no', rc=1))
        self.assertIn('--paste and --idle', self.sh('wz', 'send', '--paste', 'held-one', 'no', rc=1))
        self.assertEqual(self.heard(x), ['hello'])


class Duties(Agents):
    def test_note_and_handover(self):
        c, x = self.agent('Notes Claude'), self.agent('Notes Codex', True)
        self.pane(28, c)
        self.pane(29, x)
        for t, name in ((c, 'notes-claude'), (x, 'notes-codex')):
            self.assertIn('rc 0', self.does(t, 'cc-note status "half way"'))
            self.assertRegex(self.sh('cc-note', 'list', '--json').replace('\n', ' '),
                             rf'(?s){t.sid()}.*half way')
        project = self.home/'.claude/projects/x'
        project.mkdir(parents=True, exist_ok=True)
        (project/f'{c.sid()}.jsonl').write_text('{"type":"user","message":{"content":"a task"}}\n')
        out = self.does(c, 'cc-handover --new --no-note --dry-run')
        self.assertIn('T3 thread', out)
        self.assertIn('titled notes-claude-next', out)
        self.assertIn('of pane 28', out)
        out = self.does(c, 'cc-handover --new --native --no-note --dry-run')
        self.assertIn('--name notes-claude-next', out)
        out = self.does(x, 'cc-handover --new --native --no-note')
        self.assertIn('goes to another T3 thread only: --new --t3', out)
        self.assertEqual(self.mux('notes-'), '')


NATIVE = """import ctypes,os,subprocess,sys
from pathlib import Path
name=sys.argv[1]
ctypes.CDLL(None).prctl(15,name.encode(),0,0,0)
for line in sys.stdin:
    r=subprocess.run([Path.home()/'.claude/bin/cc-codex','hook'],input=line,capture_output=True,text=True)
    out=Path.home()/f"reply-{os.environ['WEZTERM_PANE']}"
    out.with_suffix('.part').write_text(r.stdout+r.stderr)
    os.replace(out.with_suffix('.part'), out)
"""
FULL = '--dangerously-skip-permissions'


class Handover(Agents):
    """Into a real T3, from every kind of source. Native ones are faked as in tests/fleet.py"""

    def terminal(self, n, name, title, *flags):
        rd, wr = os.pipe()
        pid, fd = pty.fork()
        if not pid:
            os.close(wr)
            os.dup2(rd, 0)
            os.chdir(self.repo)
            os.execve(sys.executable, [name, '-c', NATIVE, name, *flags],
                      {**os.environ, 'WEZTERM_PANE': str(n), 'CC_CODEX_NAME': title})
        os.close(rd)
        # A closed pane's process has to be gone, not a zombie of this one
        end = threading.Thread(target=os.waitpid, args=(pid, 0))
        end.start()
        (self.home/f'pid-{n}').write_text(str(pid))
        self.addCleanup(lambda: (os.close(wr), end.join(), os.close(fd)))
        return pid, wr

    def codex(self, n, name):
        sid = str(uuid.uuid4())
        _, wr = self.terminal(n, 'codex', name, '--yolo')
        path = self.home/f'.codex/sessions/2026/12/24/rollout-test-{sid}.jsonl'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(dict(type='session_meta', payload=dict(id=sid))) + '\n')

        def hook(event, **kw):
            reply = self.home/f'reply-{n}'
            reply.unlink(missing_ok=True)
            os.write(wr, (json.dumps(dict(kw, hook_event_name=event, session_id=sid,
                                          cwd=str(self.repo), transcript_path=str(path))) + '\n').encode())
            self.assertTrue(wait_until(reply.exists, 15))
            return reply.read_text()
        hook('SessionStart')
        hook('UserPromptSubmit', prompt='build the shed', turn_id='one')
        return sid, hook

    def claude(self, n, name, *flags):
        sid = str(uuid.uuid4())
        pid, _ = self.terminal(n, 'claude', name, *flags)
        path = self.home/'.claude/sessions'/f'{pid}.json'
        began = int(time.time()*1000)

        def status(word):
            path.parent.mkdir(parents=True, exist_ok=True)
            # Whole at every moment: a reader that finds it empty finds no session
            new = path.with_suffix('.new')
            new.write_text(json.dumps(dict(pid=pid, sessionId=sid, name=name, status=word, startedAt=began,
                                            statusUpdatedAt=int(time.time()*1000), cwd=str(self.repo))))
            new.replace(path)
        for place, text in ((f'wezterm-sessions/{n}', sid + '\n'),
                            (f'projects/test/{sid}.jsonl', json.dumps(dict(
                                type='user', message=dict(content='paint the fence')), separators=(',', ':')) + '\n')):
            (self.home/'.claude'/place).parent.mkdir(parents=True, exist_ok=True)
            (self.home/'.claude'/place).write_text(text)
        status('busy')
        return sid, status

    def entry(self, sid):
        path = self.home/f'.codex/fleet/transfers/{sid}'
        return json.loads(path.read_text()) if path.exists() else {}

    def titled(self, name):
        out = subprocess.run([sys.executable, '-B', '-c', 'import sys; sys.path.insert(0, sys.argv[1])\n'
                              'from t3_link import asking\nwith asking() as t3:\n'
                              ' print(*(t["id"] for t in t3.shell.rows() if t["title"] == sys.argv[2]))',
                              str(REPO/'fleet'), name], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout.split()

    def log(self):
        path = self.home/'.codex/fleet/into-t3.log'
        return path.read_text() if path.exists() else ''

    def note(self, text):
        path = self.home/f'note-{os.urandom(4).hex()}'
        path.write_text(text)
        return str(path)

    def accepted(self, sid):
        self.assertTrue(wait_until(lambda: self.entry(sid).get('state') == 'accepted', 100),
                        (self.entry(sid), self.log()))
        e = self.entry(sid)
        t = self.server.watch(e['thread'])
        self.assertEqual(e['receiver'], t.sid())
        return e, t, Path(e['path']).read_text()

    def named(self, name, thread):
        self.assertTrue(wait_until(lambda: self.titled(name) == [thread], 100, 0.5),
                        (self.titled(name), self.log(), self.sh('cc-roster')))

    def test_handover_native_codex(self):
        sid, hook = self.codex(31, 'shed')
        # In mid-turn: nothing starts, nothing is frozen
        self.assertIn('as soon as its turn ends', self.sh(
            'cc-handover', sid, '--new', '--t3', '--codex', '--model', self.server.offer,
            '--effort', 'medium', '--name', 'shed-t3', '--note', self.note('the roof comes next')))
        time.sleep(5)
        self.assertEqual((self.entry(sid), self.titled('shed-t3')), ({}, []))
        hook('Stop', last_assistant_message='ready', turn_id='one')
        e, t, brief = self.accepted(sid)
        self.assertEqual(self.titled('shed-t3'), [t.id])
        chosen = t.thread['modelSelection']
        self.assertEqual((chosen['model'], [o['value'] for o in chosen['options'] if 'ffort' in o['id']]),
                         (self.server.offer, ['medium']))
        self.assertIn('the roof comes next', brief)
        self.assertIn('build the shed', brief)
        # The source is open, and takes no more work
        self.assertIn('"block"', hook('UserPromptSubmit', prompt='go on', turn_id='two'))
        self.sh('cc-codex', 'accept', e['token'], rc=1, WEZTERM_PANE='31', CODEX_THREAD_ID=sid)
        time.sleep(4)
        self.assertNotIn('--pane-id 31', self.mux('kill-pane'))

    def test_handover_native_claude(self):
        sid, status = self.claude(33, 'fence', FULL)
        self.assertIn('as soon as its turn ends', self.sh(
            'cc-handover', '--new', '--t3', '--tab', '--note', self.note('two coats'), WEZTERM_PANE='33',
            CLAUDE_CODE_SESSION_ID=sid))
        self.sh('cc-mail', 'send', 'fence', 'mind the gate')
        status('idle')
        e, t, brief = self.accepted(sid)
        self.assertEqual(t.driver(), 'claudeAgent')
        self.assertTrue(wait_until(lambda: 'mind the gate' in self.heard(t), 60), self.log())
        self.assertEqual(t.thread['runtimeMode'], 'full-access')
        self.assertIn('split-pane --pane-id 33 --right', self.mux('fence-next'))
        self.assertIn('two coats', brief)
        self.assertIn('paint the fence', brief)
        self.assertTrue(wait_until(lambda: '--pane-id 33' in self.mux('kill-pane'), 60), self.log())
        self.named('fence', t.id)
        # Its messages and its toasts find the new one
        self.pane(40, t)
        self.assertEqual(self.sh('wz', 'successor', sid).split(), ['40', t.sid(), 'fence'])

    def test_handover_while_a_message_comes_in(self):
        sid, status = self.claude(39, 'hedge', FULL)
        status('idle')
        path = self.home/f'.claude/projects/test/{sid}.jsonl'

        def late():
            # Frozen, so cc-hold.sh blocks it, and Claude moves its clock all the same
            if not wait_until(lambda: self.entry(sid) or handed.is_set(), 90) or not self.entry(sid):
                return
            now = datetime.now(timezone.utc).isoformat()
            with path.open('a') as f:
                for row in (dict(type='queue-operation', operation='enqueue', content='READY: a late patch'),
                            dict(type='system', subtype='informational', promptSubmitEnding=dict(ending=dict(kind='blocked_by_hook')))):
                    f.write(json.dumps(dict(row, timestamp=now)) + '\n')
            status('idle')
            sent.set()
        handed, sent = threading.Event(), threading.Event()
        sender = threading.Thread(target=late)
        with path.open('a') as f:
            f.write(json.dumps(dict(type='system', timestamp='2026-01-01T00:00:00Z')) + '\n')
        sender.start()
        try:
            self.sh('cc-handover', sid, '--new', '--t3', '--no-note')
        finally:
            handed.set()
            sender.join()
        self.assertTrue(sent.is_set(), 'never frozen, so no message was sent')
        e, t, _ = self.accepted(sid)
        registered = json.loads(next(p for p in (self.home/'.claude/sessions').glob('*.json')
                                     if sid in p.read_text()).read_text())
        self.assertNotEqual(str(registered['statusUpdatedAt']), e['origins'][sid][1])
        self.assertTrue(wait_until(lambda: any('READY: a late patch' in json.dumps(i) for i in t.items()), 10))
        # The watcher still closes the source and moves the name
        self.named('hedge', t.id)

    def test_handover_of_a_closed_session(self):
        # As cc-restore hands over a cold one
        sid = str(uuid.uuid4())
        path = self.home/f'.claude/projects/test/{sid}.jsonl'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"type":"user","message":{"content":"mend the net"}}\n')
        self.sh('cc-handover', sid, '--new', '--t3', '--no-note', '--in', '38')
        e, t, brief = self.accepted(sid)
        self.assertIn('mend the net', brief)
        self.named(f'claude-{sid[-6:]}', t.id)

    def test_handover_keeps_to_the_access_of_the_source(self):
        sid, status = self.claude(34, 'gate')
        status('idle')
        self.sh('cc-handover', sid, '--new', '--t3', '--codex', '--note', self.note('leave it unaccepted'))
        e = self.entry(sid)
        t = self.server.watch(e['thread'])
        self.assertEqual((t.driver(), t.thread['runtimeMode'], e['names'][sid]),
                         ('codex', 'approval-required', 'gate'))

    def from_t3(self, title, codex, *more):
        """It hands itself over from inside its own turn, into T3 without being told"""
        t = self.agent(title, codex)
        ui = self.pane(35 + codex, t)
        self.addCleanup(lambda: ui.code is None and ui.close(signal.SIGKILL))
        out = self.does(t, f'cc-handover --new --no-note {" ".join(more)}')
        self.assertIn('as soon as its turn ends', out)
        sid, name = t.sid(), title.lower()
        e, new, brief = self.accepted(sid)
        # Claude's transcript has the rest: the brief quotes only what was asked last
        self.assertIn('hello' if codex else 'cc-handover --new', brief)
        self.assertEqual(e['threads'], {sid: t.id})
        self.named(name, new.id)
        # Archived, so T3 no longer lists it, and it takes no more
        self.assertEqual(self.titled(title) + self.titled(name + '-old'), [])
        self.assertIn(f'--pane-id {35 + codex}', self.mux('kill-pane'))
        return t, new

    def test_handover_t3_claude(self):
        _, new = self.from_t3('Pond', False)
        self.assertEqual(new.driver(), 'claudeAgent')

    def test_handover_t3_codex_to_claude(self):
        _, new = self.from_t3('Well', True, '--claude')
        self.assertEqual(new.driver(), 'claudeAgent')

    def test_handover_not_accepted(self):
        sid, hook = self.codex(32, 'barn')
        hook('Stop', last_assistant_message='ready', turn_id='one')
        # A model T3 has not got: refused before anything
        self.sh('cc-handover', sid, '--new', '--t3', '--codex', '--model', 'nope', '--name', 'barn-x',
                '--no-note', rc=1)
        self.assertEqual((self.entry(sid), self.titled('barn-x')), ({}, []))
        self.sh('cc-handover', sid, '--new', '--t3', '--note', self.note('leave it unaccepted'))
        e = self.entry(sid)
        self.assertEqual(e['state'], 'pending')
        # Another thread's agent, or the source, cannot take it
        self.sh('cc-codex', 'accept', e['token'], rc=1, T3CODE_THREAD_ID='thread:other',
                CODEX_THREAD_ID=str(uuid.uuid4()))
        self.assertTrue(wait_until(lambda: not self.entry(sid), 100), self.log())
        self.assertTrue(wait_until(lambda: not self.titled('barn-next'), 60))
        self.assertIn('barn still has the work', self.log())
        self.assertNotIn('"block"', hook('UserPromptSubmit', prompt='go on', turn_id='two'))
        self.assertNotIn('--pane-id 32', self.mux('kill-pane'))

    def test_handover_not_accepted_closes_its_pane(self):
        # It stands in the source's own tab
        t = self.agent('Porch Next')
        self.pane(30, t)
        sid, token = str(uuid.uuid4()), str(uuid.uuid4())
        path = self.home/f'.codex/fleet/transfers/{sid}'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(dict(
            token=token, source=sid, sources=[sid], state='pending', receiver='', provider='claude',
            thread=t.id, names={sid: 'porch'}, created=int(time.time()),
            into='t3', pane='30', origins={sid: ['30', '']})))
        subprocess.run([sys.executable, '-B', REPO/'fleet/t3_handover.py', 'watch', token],
                       timeout=40, capture_output=True)
        self.assertEqual(self.entry(sid), {})
        self.assertEqual(self.mux('--pane-id 30'), 'kill-pane --pane-id 30')


class Stop(Agents):
    """wz send --stop"""

    def busy(self, title, codex):
        t = self.agent(title, codex)
        self.say(t, f'hold {title}')
        return t

    def say(self, t, text, by='user'):
        self.server.client.command('message.dispatch', threadId=t.id, messageId=str(uuid.uuid4()),
                                   text=text, attachments=[], createdBy=by, creationSource='web',
                                   dispatchMode={'type': 'queue_after_active'})
        self.assertTrue(wait_until(lambda: any(text in x for x in self.heard(t)), 60))

    def texts(self, t):
        """What it was given, turn by turn"""
        return ['+'.join(m['text'] for m in t.messages.values()
                         if m.get('role') == 'user' and m.get('runId') == r['id'])
                for r in sorted(t.runs.values(), key=lambda r: r.get('startedAt') or 'z')]

    def stops(self, codex):
        name = 'tower' if codex else 'field'
        t = self.busy(name, codex)
        self.assertTrue(wait_until(lambda: (r := t.active()) and r['status'] == 'running', 60))
        run = t.active()['id']
        self.sh('wz', 'send', '--later', name, 'waits')
        out = self.sh('wz', 'send', '--stop', 'wrong branch', name, 'go to main')
        self.assertIn('turn stopped, and this starts the next one', out)
        if not codex:
            self.assertEqual(t.runs[run]['status'], 'interrupted')
        self.done(t)
        want = 'I stopped your turn: wrong branch\n\ngo to main'
        self.assertEqual([self.heard(t).count(x) for x in (want, 'waits')], [1, 1])
        turns = self.texts(t)
        at = next(i for i, x in enumerate(turns) if want in x)
        self.assertLess(at, max(i for i, x in enumerate(turns) if x == 'waits'), turns)
        self.assertNotIn('let go', self.said(t))
        self.assertIn('it was on none to stop', self.sh('wz', 'send', '--stop', 'x', name, 'late'))
        self.assertTrue(wait_until(lambda: 'I meant to stop you, but your turn had ended: x\n\nlate'
                                   in self.heard(t), 60))

    def test_claude(self):
        self.stops(False)

    def test_codex(self):
        self.stops(True)

    def test_as_a_turn_begins_or_ends(self):
        for i in range(5):
            t = self.agent(f'Quick {i}')
            self.say(t, 'hello there')
            time.sleep(i * 0.2)
            out = self.sh('wz', 'send', '--stop', 'x', f'quick-{i}', f'soon {i}')
            self.assertRegex(out, 'turn stopped|just ended|on none')
            self.assertTrue(wait_until(lambda: any(f'soon {i}' in x for x in self.heard(t)), 60))
            self.done(t)
            self.assertEqual(sum(f'soon {i}' in x for x in self.heard(t)), 1)

    def test_refused(self):
        def no(name, why, *more):
            self.assertIn(why, self.sh('wz', 'send', '--stop', 'x', *more, name, 'hm', rc=1))
        t = self.agent('Asker')
        self.say(t, 'ask')
        self.assertTrue(wait_until(t.pending, 60))
        no('asker', 'waits for an answer')
        self.assertTrue(t.pending())
        self.assertIn('needs a reason', self.sh('wz', 'send', '--stop', ' ', 'asker', 'hm', rc=1))
        for other in ('--force', '--later', '--now', '--idle', '--receipt'):
            no('asker', 'no other option', other)
        u = self.busy('Mover', False)
        self.assertTrue(wait_until(u.active, 60))
        run = u.active()['id']
        path = self.home/f'.codex/fleet/into-t3/{u.sid()}.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{}')
        no('mover', 'handing over')
        path.unlink()
        hold = self.home/f'.claude/fleet/hold/{u.sid()}'
        hold.parent.mkdir(parents=True, exist_ok=True)
        hold.touch()
        no('mover', 'on hold')
        hold.unlink()
        self.assertEqual((u.active() or {}).get('id'), run)
        (self.home/'Mover').touch()
        self.done(u)
        self.assertFalse([x for x in self.heard(t) + self.heard(u) if 'hm' in x])
        self.assertIn('that is yourself', self.does(self.agent('Self'), 'wz send --stop x self hm'))

    def test_the_starter_hears_only_of_the_turn_after(self):
        t = self.agent('Chief')
        self.does(t, 'cc-spawn --tab --cwd "$PWD" --t3 --name hand -- "hold hand-go"')
        w = self.server.watch(self.sh('cc-codex', 't3', 'find', 'hand').split()[0])
        self.assertTrue(wait_until(w.active, 60))
        self.assertIn('turn stopped', self.does(t, 'wz send --stop "no need" hand "do that"'))
        self.assertTrue(wait_until(lambda: any('do that' in x for x in self.heard(t)), 60))
        time.sleep(4)
        told = [x for x in self.heard(t) if x.startswith('[from hand]')]
        self.assertEqual(len(told), 1, told)


class Later(Agents):
    """What waits for one agent is one turn"""

    def busy(self, title, codex=False):
        t = self.agent(title, codex)
        self.say(t, f'hold {title}')
        self.assertTrue(wait_until(t.active, 60))
        return t

    def say(self, t, text):
        self.server.client.command('message.dispatch', threadId=t.id, messageId=str(uuid.uuid4()),
                                   text=text, attachments=[], createdBy='user', creationSource='web',
                                   dispatchMode={'type': 'queue_after_active'})
        self.assertTrue(wait_until(lambda: any(text in x for x in self.heard(t)), 60))

    def turns(self, t):
        """What it was given, in order"""
        return ['+'.join(m['text'] for m in t.messages.values()
                         if m.get('role') == 'user' and m.get('runId') == r['id'])
                for r in sorted(t.runs.values(), key=lambda r: r.get('startedAt') or 'z')]

    def one_turn(self, title, codex):
        t, name = self.busy(title, codex), title.lower()

        def later(text):
            return self.sh('wz', 'send', '--later', name, text)
        self.assertIn('queued as its next turn', later('[from anna] one'))
        many = [f'[from anna] more {i}' for i in range(8)]
        with ThreadPoolExecutor(8) as pool:
            for out in pool.map(later, many):
                self.assertIn('added to the message that waits', out)
        self.say(t, "Jacob's own")
        self.assertIn('queued as its next turn', later('[from anna] after him'))
        self.assertIn('queued as its next turn', later('/compact now'))
        self.assertIn('queued as its next turn', later('[from anna] after that'))
        self.assertIn('added to', later('[from anna] and this'))
        (self.home/title).touch()
        self.done(t, 90)
        turns = self.turns(t)[2:]
        self.assertEqual(sorted(turns[0].split('\n\n')), sorted(['[from anna] one', *many]))
        self.assertEqual(turns[1:], ["Jacob's own", '[from anna] after him', '/compact now',
                                     '[from anna] after that\n\n[from anna] and this'])

    def test_later_from_a_shell_stays_apart(self):
        t = self.busy('Sofa')
        want = ['[from anna] one', "Jacob's, from a shell", 'and one more', '[from anna] two']
        for text in want:
            self.assertIn('queued as its next turn', self.sh('wz', 'send', '--later', 'sofa', text))
        (self.home/'Sofa').touch()
        self.done(t, 90)
        self.assertEqual(self.turns(t)[2:], want)

    def test_later_claude(self):
        self.one_turn('Desk', False)

    def test_later_codex(self):
        self.one_turn('Bench', True)

    def test_later_by_the_switch(self):
        path = self.home/'.config/wezterm/t3-send'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('turn alone-c alone-x\nbundle joint-c joint-x\n')
        self.addCleanup(path.unlink)
        for title in ('Alone-c', 'Alone-x', 'Joint-c', 'Joint-x'):
            t, name = self.busy(title, title[-1] == 'x'), title.lower()
            alone = title.startswith('Alone')
            for text in ('one', 'two'):
                out = self.sh('wz', 'send', name, f'[from anna] {text}')
                self.assertRegex(out, 'queued as|added to')
            self.assertIn('queued as' if alone else 'added to',
                          self.sh('wz', 'send', '--later', name, '[from anna] three'))
            self.sh('wz', 'send', '--later', name, '[from anna] four')
            # Unsigned, as from Jacob's shell or the Mac, does not follow it
            soon = ['--now', name, '[from anna] soon'] if title[-1] == 'c' else [name, 'soon']
            self.assertIn('given to the turn it is on', self.sh('wz', 'send', *soon))
            (self.home/title).touch()
            self.done(t)
            turns = [x.replace('[from anna] ', '') for x in self.turns(t)][1:]
            want = ['one', 'two', 'three\n\nfour'] if alone else ['one\n\ntwo\n\nthree\n\nfour']
            self.assertEqual(turns[:len(want) + 1], [f'hold {title}+soon', *want])

    def test_later_reports_of_several_workers(self):
        t = self.agent('Foreman')
        for i in range(3):
            self.does(t, f'cc-spawn --tab --cwd "$PWD" --t3 --name hand{i} -- "hold hands-go"')
        self.say(t, 'hold foreman-go')
        self.assertTrue(wait_until(t.active, 60))
        (self.home/'hands-go').touch()

        def told():
            return [x for x in self.heard(t) if '[from hand' in x]
        self.assertTrue(wait_until(lambda: ''.join(told()).count('[from hand') == 3, 60), told())
        self.assertEqual(len(told()), 1, told())
        (self.home/'foreman-go').touch()
        self.done(t)

    def test_later_jobs_have_one_end(self):
        t = self.agent('Chief')
        self.does(t, 'cc-spawn --tab --cwd "$PWD" --t3 --name mate -- "hold mate-go"')
        w = self.server.watch(self.sh('cc-codex', 't3', 'find', 'mate').split()[0])
        self.assertTrue(wait_until(w.active, 60))
        self.sh('wz', 'send', '--later', 'mate', '[from another] hello')
        self.assertIn('added to', self.does(t, 'wz send --later mate "job two"'))
        self.assertIn('added to', self.does(t, 'wz send --later mate "job three"'))
        (self.home/'mate-go').touch()

        def told():
            return [x for x in self.heard(t) if '[from mate]' in x]
        self.assertTrue(wait_until(lambda: any('job three' in x for x in told()), 60), told())
        time.sleep(4)
        self.assertEqual(''.join(told()).count('[from mate]'), 2, told())


class Names(Agents):
    def test_renamed_with_no_pane(self):
        t, peer = self.agent('Before'), self.agent('Listens')
        self.pane(37, t).close(signal.SIGTERM)
        self.server.client.command('thread.metadata.update', threadId=t.id, title='After')
        self.does(t, 'wz send listens "who am I"')
        self.assertTrue(wait_until(lambda: '[from after] who am I' in self.heard(peer), 10),
                        self.heard(peer))

    def test_a_job_held_behind_a_stopped_turn(self):
        t = self.agent('Boss')
        self.does(t, 'cc-spawn --tab --cwd "$PWD" --t3 --name crew -- "hold crew-go"')
        w = self.server.watch(self.sh('cc-codex', 't3', 'find', 'crew').split()[0])
        self.assertTrue(wait_until(w.active, 15))
        self.does(t, 'wz send --later crew "job two"')
        self.assertTrue(wait_until(w.queued, 10))
        self.server.client.command('run.interrupt', threadId=w.id, runId=w.active()['id'],
                                   reason='test', holdQueue=True)
        want = '[from crew] was stopped, and your job is held'
        self.assertTrue(wait_until(lambda: any(x.startswith(want) for x in self.heard(t)), 30),
                        (self.heard(t), w.runs))
        time.sleep(4)
        self.assertEqual(sum(x.startswith(want) for x in self.heard(t)), 1)


def main():
    words = sys.argv[1:]
    tests = [cls(name) for cls in (Spawn, Talk, Closed, Duties, Handover, Stop, Later, Names)
             for name in unittest.defaultTestLoader.getTestCaseNames(cls)
             if not words or any(w in f'{cls.__name__}.{name}' for w in words)]

    def run(test):
        result = unittest.TestResult()
        test.run(result)
        return result

    with closing(Both()) as Agents.server:
        Agents.begin()
        with ThreadPoolExecutor(8) as pool:
            results = list(pool.map(run, tests))
    bad = [x for r in results for x in r.errors + r.failures]
    for test, text in bad:
        print(f'FAIL: {test}\n{text}')
    print(f'Ran {len(tests)} tests, {len(bad)} failed')
    sys.exit(bool(bad))


if __name__ == '__main__':
    enter()
    main()
