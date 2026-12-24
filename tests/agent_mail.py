"""The inbox between agents. python3 -B tests/agent_mail.py [Class], about 20s: Disk needs
no server, Bridge runs a real isolated T3 with a fake claude"""
import json
import os
import subprocess
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from unittest import mock

from t3_server import REPO, Case, enter, wait_until

import agent_mail as mail
from agent_mail_fixture import A, B, machine
from t3_client import T3Error
from t3_view import Shell


def fixture(case, home):
    os.environ.update(HOME=str(home), CC_MAIL_HOME=str(home/'mail'), CC_MAIL_HOST='pc')
    for name in ('T3CODE_THREAD_ID', 'CLAUDE_CODE_SESSION_ID', 'CODEX_THREAD_ID'):
        os.environ.pop(name, None)
    machine(home)
    case.home = home


def cli(*args, rc=0, stdin='', **env):
    r = subprocess.run(['bash', REPO/'bin/cc-mail', *args], input=stdin, text=True,
                       capture_output=True, timeout=40, env={**os.environ, **env})
    assert r.returncode == rc, (args, r.returncode, r.stdout, r.stderr)
    return r.stderr if rc else r.stdout


class Disk(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        fixture(self, Path(tmp.name))

    def tearDown(self):
        self.assertFalse((self.home/'touched').exists(), 'something used a pane')

    def test_native_to_native_and_back(self):
        mid = cli('send', 'beta', '-', stdin='two\nlines', CLAUDE_CODE_SESSION_ID=A).split()[0]
        beta = {'CODEX_THREAD_ID': B}
        self.assertEqual(cli('status', mid[:8]).split('\t')[1], 'unread\n')
        self.assertIn('\tunread\talpha\ttwo lines', cli('inbox', **beta))
        # Looking is not reading, whoever looks
        cli('inbox', '--of', 'beta')
        self.assertEqual(cli('status', mid).split('\t')[1], 'unread\n')
        self.assertIn('two\nlines', cli('read', '--all', **beta))
        self.assertEqual(cli('status', mid).split('\t')[1], 'read\n')
        self.assertEqual(cli('read', '--all', **beta), 'nothing unread\n')
        cli('reply', mid[:8], 'done', **beta)
        self.assertIn(f'(answers {mid[:8]})\ndone', cli('read', '--all', CLAUDE_CODE_SESSION_ID=A))

    def test_only_the_recipient_reads(self):
        mid = cli('send', 'beta', 'x').split()[0]
        self.assertIn('not sent to you', cli('read', mid, rc=1, CLAUDE_CODE_SESSION_ID=A))
        self.assertIn('not sent to you', cli('reply', mid, 'y', rc=1, CLAUDE_CODE_SESSION_ID=A))
        self.assertEqual(mail.receipts(mid), {})

    def test_refusals_leave_nothing(self):
        self.assertIn('no live native', cli('send', 'gamma', 'x', rc=1))
        self.assertIn('no relay to mac', cli('send', 'beta@mac', 'x', rc=1))
        self.assertIn('empty', cli('send', 'beta', ' \n', rc=1))
        self.assertIn('itself', cli('send', 'beta', 'x', rc=1, CODEX_THREAD_ID=B))
        self.assertIn('over', cli('send', 'beta', '-', stdin='x' * 100_001, rc=1))
        (self.home/'.claude/sessions/1.json').write_text(json.dumps(
            {'sessionId': A, 'pid': 1, 'entrypoint': 't3-code'}))
        self.assertIn('belongs to T3', cli('send', 'alpha', 'x', rc=1))
        self.assertEqual(mail.messages(), [])

    def test_unread_follows_a_handover(self):
        read, late = (cli('send', 'beta', x, CLAUDE_CODE_SESSION_ID=A).split()[0] for x in ('old', 'new'))
        cli('read', read, CODEX_THREAD_ID=B)
        # A try that was killed after the copy, under the successor's first name
        alpha = {'kind': 'claude', 'id': A, 'name': 'alpha-next', 'host': 'pc'}
        with mock.patch.object(mail, 'receipt', side_effect=KeyboardInterrupt):
            self.assertRaises(KeyboardInterrupt, mail.follow, B, alpha)
        self.assertIn('1 unread message came', cli('follow', B, A))
        self.assertEqual(cli('follow', B, A), '')
        self.assertEqual(cli('status', late).split('\t')[1], 'handed on to alpha\n')
        self.assertEqual(cli('read', '--all', CODEX_THREAD_ID=B), 'nothing unread\n')
        said = cli('read', '--all', CLAUDE_CODE_SESSION_ID=A)
        self.assertEqual((said.count('\nnew\n'), 'old' in said), (1, False), said)
        self.assertEqual(cli('status', read).split('\t')[1], 'read\n')

    def transfer(self, source, state='accepted', **more):
        path = self.home/'.codex/fleet/transfers'/source
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(dict(state=state, stays=True, names={source: 'beta'}, newname='',
                                        **more)))

    def test_mail_to_a_frozen_source(self):
        self.transfer(B, 'pending', provider='claude', receiver=A)
        self.assertTrue(cli('send', 'beta', 'before').endswith('\tunread\n'))
        self.transfer(B, provider='claude', receiver=A)
        # What waited goes along
        mid, told = cli('send', 'beta', 'after').strip().split('\t')
        self.assertEqual(told, 'handed on to alpha')
        self.assertEqual(cli('send', 'beta', 'after', '--id', mid).strip().split('\t')[1], told)
        said = cli('read', '--all', CLAUDE_CODE_SESSION_ID=A)
        self.assertEqual((said.count('\nbefore\n'), said.count('\nafter\n')), (1, 1), said)
        self.assertIn('handed its work over to you', cli('send', 'beta', 'x', rc=1, CLAUDE_CODE_SESSION_ID=A))
        # The one that took over has handed over too
        last = str(uuid.uuid4())
        self.transfer(A, provider='claude', receiver=last)
        cli('send', 'beta', 'to the last')
        self.assertEqual([m['text'] for m in mail.unread(dict(kind='claude', id=last, host='pc'))],
                         ['to the last'])

    def test_repeats_and_races_leave_one(self):
        mid = str(uuid.uuid4())
        for _ in range(2):
            cli('send', 'beta', 'x', '--id', mid)
        self.assertIn('already has', cli('send', 'beta', 'other', '--id', mid, rc=1))
        self.assertEqual([m['text'] for m in mail.messages()], ['x'])
        m = dict(mail.messages()[0], id=str(uuid.uuid4()))
        won = []
        path = mail.box(m['to'])/f"{m['id']}.json"
        threads = [threading.Thread(target=lambda: won.append(mail.write_once(path, m)))
                   for _ in range(16)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sum(won), 1)
        self.assertEqual(list(path.parent.glob('.*')), [])

    def test_a_copied_store_adds_up_the_same(self):
        """What a relay would do: the files of two machines, in any order, twice"""
        cli('send', 'beta', 'one', CLAUDE_CODE_SESSION_ID=A)
        cli('send', 'beta', 'two', CLAUDE_CODE_SESSION_ID=A)
        other = self.home/'other'
        copy = ['cp', '-r', '--update=none', f'{self.home}/mail/.', other]
        other.mkdir()
        subprocess.run(copy, check=True)
        cli('read', '--all', CODEX_THREAD_ID=B, CC_MAIL_HOME=str(other))
        for _ in range(2):
            subprocess.run(['cp', '-r', '--update=none', f'{other}/.', self.home/'mail'], check=True)
            subprocess.run(copy, check=True)
        self.assertEqual(cli('read', '--all', CODEX_THREAD_ID=B), 'nothing unread\n')

    def test_damaged_files_and_modes(self):
        cli('send', 'beta', 'fine')
        for path in (self.home/'mail').rglob('*'):
            self.assertEqual(path.stat().st_mode & 0o077, 0, path)
        folder = mail.box(mail.messages()[0]['to'])
        (folder/f'{uuid.uuid4()}.json').write_text('{"v": 1')
        (folder/f'{uuid.uuid4()}.json').write_text(json.dumps(mail.messages()[0]))
        self.assertEqual(len(mail.messages()), 1)

    def test_recipients_leave_out_what_t3_owns(self):
        self.assertEqual([(r['name'], r['kind'], r['state'], r['where']) for r in mail.recipients()],
                         [('alpha', 'claude', 'idle', 'w'), ('beta', 'codex', 'blocked', 'w')])
        (self.home/'.claude/sessions/1.json').write_text(json.dumps(
            {'sessionId': A, 'pid': 1, 'entrypoint': 't3-code'}))
        self.assertEqual([r['name'] for r in mail.recipients()], ['beta'])

    def test_the_ledger_holds_both_directions(self):
        cli('send', 'beta', 'one', CLAUDE_CODE_SESSION_ID=A)
        cli('send', 'beta', 'not mine')
        cli('read', '--all', CODEX_THREAD_ID=B)
        cli('send', 'alpha', 'two', CODEX_THREAD_ID=B)
        self.assertEqual([(m['text'], m['state']) for m in mail.ledger({'kind': 'claude', 'id': A})],
                         [('one', 'read'), ('two', 'unread')])

    def test_control_sequences_do_not_print(self):
        cli('send', 'beta', 'a\x1b]2;x\x07\x1b[2Jb')
        self.assertIn('\nab\n', cli('read', '--all', CODEX_THREAD_ID=B))

    def test_the_hook_mentions_and_never_marks(self):
        def hook(sid=B, event='UserPromptSubmit', **env):
            return cli('hook', stdin=json.dumps({'session_id': sid, 'hook_event_name': event}), **env)
        self.assertEqual(hook(), '')
        mid = cli('send', 'beta', 'secret words', CLAUDE_CODE_SESSION_ID=A).split()[0]
        said = json.loads(hook())['hookSpecificOutput']['additionalContext']
        self.assertIn('1 unread agent message from alpha', said)
        self.assertNotIn('secret', said)
        self.assertEqual(mail.receipts(mid), {})
        self.assertEqual(hook(event='Stop') + hook(sid=A) + hook(T3CODE_THREAD_ID='x'), '')
        hold = self.home/'.claude/fleet/hold'/B
        hold.parent.mkdir(parents=True)
        hold.touch()
        self.assertEqual(hook(), '')
        self.assertEqual(cli('hook', stdin='not json'), '')


class Bridge(Case):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        fixture(cls, cls.server.home)
        cls.addClassCleanup(lambda: cls.assertFalse(
            cls(), (cls.server.home/'touched').exists(), 'something used a pane'))

    def runTest(self):
        pass

    def idle(self, text, title):
        t = self.server.start(text, title)
        assert wait_until(lambda: t.runs and (t.pending() or not t.active()))
        return t

    def got(self, t):
        return [p for p in self.server.prompts(t.sid()) if '[from' in p]

    def test_there_and_back_between_native_and_t3(self):
        t = self.idle('hello', 'Bridge one')
        mid = cli('send', 't3:bridge-one', 'please check', CLAUDE_CODE_SESSION_ID=A).split()[0]
        self.assertTrue(wait_until(lambda: 'completed' in cli('status', mid)))
        prompt, = self.got(t)
        self.assertTrue(prompt.startswith('[from alpha] please check\n'))
        self.assertIn(f'not the user. To answer: {REPO}/bin/cc-mail reply {mid[:8]}', prompt)
        # The agent answers from its own shell
        self.server.client.command(
            'message.dispatch', threadId=t.id, messageId=str(uuid.uuid4()), attachments=[],
            text=f'run env CC_MAIL_HOME={self.home}/mail CC_MAIL_HOST=pc '
                 f'bash {REPO}/bin/cc-mail reply {mid[:8]} all good',
            dispatchMode={'type': 'queue_after_active'}, createdBy='user', creationSource='web')
        alpha = {'kind': 'claude', 'id': A, 'host': 'pc'}
        self.assertTrue(wait_until(lambda: mail.unread(alpha), 15),
                        [i.get('text') for i in t.items()])
        said = cli('read', '--all', CLAUDE_CODE_SESSION_ID=A)
        self.assertIn('from Bridge one (t3)', said)
        self.assertIn('all good', said)

    def test_the_last_six_of_an_id_are_an_address(self):
        a, b = self.idle('hello', 'Bridge same'), self.idle('hello', 'Bridge same')
        alpha = {'CLAUDE_CODE_SESSION_ID': A}
        err = cli('send', 't3:bridge-same', 'x', rc=1, **alpha)
        self.assertIn(a.id, err)
        self.assertIn(b.id, err)
        self.assertIn('no T3 thread', cli('send', 't3:' + b.id[-5:], 'x', rc=1, **alpha))
        mid = cli('send', 't3:' + b.id[-6:], 'by tail', **alpha).split()[0]
        self.assertTrue(wait_until(lambda: self.got(b)))
        self.assertEqual((len(self.got(b)), self.got(a)), (1, []))
        self.assertEqual(mail.find(mid)['to']['id'], b.id)

    def test_a_question_is_not_answered(self):
        t = self.idle('ask', 'Bridge asking')
        cli('send', 't3:' + t.id, 'Blue', CLAUDE_CODE_SESSION_ID=A)
        self.assertTrue(wait_until(t.queued))
        self.assertEqual((len(t.pending()), self.got(t)), (1, []))

    def test_no_second_turn_when_the_receipt_was_lost(self):
        t = self.idle('hello', 'Bridge twice')
        mid = cli('send', 't3:' + t.id, 'once', CLAUDE_CODE_SESSION_ID=A).split()[0]
        self.assertTrue(wait_until(lambda: self.got(t)))
        (self.home/'mail/receipts'/mid/'accepted.json').unlink()
        cli('flush')
        self.assertEqual(cli('status', mid).split('\t')[1].split(',')[0], 'accepted by T3')
        self.assertTrue(wait_until(lambda: not t.active()))
        self.assertEqual((len(self.got(t)), len(t.runs)), (1, 2))

    def test_held_waits_and_flush_gives_it(self):
        t = self.idle('hello', 'Bridge held')
        path = self.home/'.claude/sessions/1.json'
        path.write_text(json.dumps({'pid': os.getpid(), 'sessionId': t.sid(), 'entrypoint': 'cli'}))
        err = cli('send', 't3:' + t.id, 'later', rc=3, CLAUDE_CODE_SESSION_ID=A)
        self.assertIn('kept but T3 has not been given it: open in a terminal', err)
        self.assertIn('still waiting', cli('flush', rc=3))
        self.assertEqual(self.got(t), [])
        path.unlink()
        self.assertIn('accepted by T3', cli('flush'))
        self.assertTrue(wait_until(lambda: len(self.got(t)) == 1))

    def test_mail_to_a_frozen_source_is_a_turn(self):
        old, new = self.idle('hello', 'Bridge was'), self.idle('hello', 'Bridge is')
        for source, threads in ((B, {}), (old.sid(), {old.sid(): old.id})):
            path = self.home/'.codex/fleet/transfers'/source
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(dict(state='accepted', stays=True, provider='claude', threads=threads,
                                            receiver=new.sid(), thread=new.id, newname='Bridge is')))
            self.addCleanup(path.unlink)
        self.assertIn('handed on to Bridge is', cli('send', 'beta', 'to a native one', CLAUDE_CODE_SESSION_ID=A))
        self.assertIn('handed on to Bridge is', cli('send', 't3:' + old.id, 'to a thread', CLAUDE_CODE_SESSION_ID=A))
        self.assertTrue(wait_until(lambda: len(self.got(new)) == 2, 20), self.got(new))
        self.assertEqual(self.got(old), [])

    def test_t3_to_t3_is_t3s_own(self):
        t = self.idle('hello', 'Bridge itself')
        self.assertIn('t3_thread_send', cli('send', 't3:' + t.id, 'x', rc=1,
                                            T3CODE_THREAD_ID='another'))

    def test_a_ui_sends_between_threads_on_its_own_connection(self):
        a, b = self.idle('hello', 'Bridge from'), self.idle('hello', 'Bridge to')
        shell = Shell()
        shell.apply({'kind': 'snapshot', 'snapshot': dict(self.server.shell, threads=[
            {**t.thread, 'id': t.id} for t in (a, b)])})
        link = mail.Link(self.server.client, shell)
        me = {'kind': 't3', 'id': a.id, 'name': 'Bridge from'}
        self.assertEqual([r['target'] for r in mail.recipients(shell, a.id) if r['on'] == 't3'],
                         ['t3:' + b.id])
        mid = str(uuid.uuid4())
        for _ in range(2):
            m = mail.send(me, 't3:' + b.id, 'over to you', mid=mid, link=link)
            self.assertNotIn('waiting', m)
        self.assertTrue(wait_until(lambda: self.got(b) and not b.active()))
        self.assertEqual(len(b.runs), 2)
        prompt, = self.got(b)
        self.assertTrue(prompt.startswith('[from Bridge from] over to you\n'))
        self.assertIn(f't3_thread_send to {a.id}', prompt)
        self.assertEqual([m['state'] for m in mail.ledger(me)], ['accepted by T3'])
        self.assertTrue(self.server.client.link_up.is_set())

    def test_from_the_ui(self):
        t = self.idle('hello', 'Bridge UI')
        u = self.ui(t.id)
        u.until('Echo: hello')
        u.send('/mail nobody hi\r')
        u.until('not left')
        self.assertIn('❯ /mail nobody hi', u.screen.text())
        u.send('\x03/mail alpha hi there\r')
        u.until("left in alpha's inbox")
        self.assertIn('from Bridge UI (t3)', cli('read', '--all', CLAUDE_CODE_SESSION_ID=A))


class Diffs(Case):
    def test_one_turn_and_the_whole_thread(self):
        (self.server.repo/'a.txt').write_text('one\n')
        t = self.server.start('run echo two >>a.txt', 'Diffs')
        self.assertTrue(wait_until(lambda: t.runs and not t.active()))
        self.server.client.command(
            'message.dispatch', threadId=t.id, messageId=str(uuid.uuid4()), attachments=[],
            text='run echo new >b.txt', dispatchMode={'type': 'queue_after_active'},
            createdBy='user', creationSource='web')

        def diff(*turns):
            try:
                return self.server.client.diff(t.id, *turns)
            except T3Error:
                return None
        self.assertTrue(wait_until(lambda: diff(1, 2)))
        (where, last), = diff(1, 2)
        (_, whole), = diff(0, 2)
        self.assertEqual(where, '')
        self.assertIn('new file', last)
        self.assertNotIn('+two', last)
        self.assertIn('+two', whole)
        self.assertIn('+new', whole)


if __name__ == '__main__':
    enter()
    unittest.main()
