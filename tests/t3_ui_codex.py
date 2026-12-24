"""The T3 UI with the real Codex, its model a script on loopback: no login, no network, no tokens.
What only Codex tells T3 of a permission. python3 -B tests/t3_ui_codex.py, about 40s"""
import json
import os
import time
import unittest

from t3_server import Case, Server, enter, wait_until
from t3_client import T3Error  # noqa: E402


class Both(Server):
    codex = True


class Permissions(Case):
    @classmethod
    def setUpClass(cls):
        if not os.environ['T3_TEST_CODEX']:
            raise unittest.SkipTest('no Codex here')
        cls.server = Both()
        cls.addClassCleanup(cls.server.close)
        cls.server.codex_model()

    def asks(self, words, title):
        t = self.server.start(words, title, codex=True, mode='approval-required')
        self.assertTrue(wait_until(t.pending, 30))
        u = self.ui(t.id)
        u.until('↑↓ to move')
        return t, u

    def test_the_change_to_a_file_is_shown(self):
        notes = self.server.repo/'notes.txt'
        notes.write_text('one\ntwo\nthree\n')
        t, u = self.asks('patch', 'Changes')
        u.until('-two')
        text = u.screen.text()
        for want in ('Change a file', '+zwei', '+first', 'new.txt', '1. Allow once'):
            self.assertIn(want, text)
        self.assertEqual(notes.read_text(), 'one\ntwo\nthree\n')
        u.send('1')
        self.assertTrue(wait_until(lambda: u.pump(.02) or not t.active(), 15))
        self.assertEqual(notes.read_text(), 'one\nzwei\nthree\n')

    def test_an_mcp_tool_is_allowed_or_not(self):
        code = 'js text(JSON.stringify(await tools.mcp__t3_code__t3_thread_update(' \
            '{action: "rename", title: "%s"})))'
        t, u = self.asks(code % 'Named so', 'Asks')
        text = u.screen.text()
        for want in ('MCP server t3-code', 'run tool "t3_thread_update"?', 'title: Named so',
                     '1. Approve', '3. Always allow in this project', '4. Decline', '5. Cancel'):
            self.assertIn(want, text)
        u.send('4')
        self.assertTrue(wait_until(lambda: u.pump(.02) or not t.active(), 15))
        self.assertEqual(t.thread['title'], 'Asks')
        u.send(code % 'Named twice' + '\r')
        u.until('title: Named twice')
        u.until('↑↓ to move')
        u.send('1')
        self.assertTrue(wait_until(lambda: u.pump(.02) or t.thread['title'] == 'Named twice', 15))

    def test_what_may_be_said_next(self):
        t = self.server.start('hint', 'Hints', codex=True, mode='approval-required')
        self.assertTrue(wait_until(lambda: t.runs and not t.active() and not t.queued(), 30))
        u = self.ui(t.id)
        u.until('❯ check the tests')
        u.send('\x1b[C\r')
        u.until('Echo: check the tests')
        u.until('❯ Message')

    def test_back_to_before_a_message_and_a_fork_from_there(self):
        t = self.server.start('hello', 'Gears', codex=True, mode='approval-required')
        self.assertTrue(wait_until(lambda: t.runs and not t.active() and not t.queued(), 30))
        u = self.ui(t.id)
        u.until('Echo: hello')
        for text in ('second', 'third'):
            u.send(text + '\r')
            u.until('Echo: ' + text)
            self.assertTrue(wait_until(lambda: u.pump(.02) or not t.active()))
        log = self.server.home/'fake-openai.log'

        def given():
            """What the model had of these in its last request"""
            asked = json.loads([x for x in log.read_text().splitlines() if '"users"' in x][-1])
            return [x for x in asked['users'] if x.split()[0] in ('hello', 'second', 'third')]
        self.assertEqual(given(), ['hello', 'second', 'third'])
        v = self.ui(t.id)
        v.until('Echo: third')
        v.send('/rewind\r')
        v.until('Go back')
        v.send('\x1b[A\t')
        v.until('@gears-2 is the fork')
        v.until('❯ third')
        time.sleep(.7)  # an enter right after the text came was meant for something else
        v.send(' again\r')
        v.until('Echo: third again')
        self.assertEqual(given(), ['hello', 'second', 'third again'])
        u.send('/rewind\r')
        u.until('Go back')
        u.send('\x1b[A\x1b[A\r')
        u.until("2 of your messages and 2 of the agent's go")
        time.sleep(.8)
        u.send('\r')
        u.until('Back to before that message')
        u.until('❯ second')
        self.assertNotIn('Echo: second', u.screen.text())
        time.sleep(.7)
        u.send(' try\r')
        u.until('Echo: second try')
        self.assertEqual(given(), ['hello', 'second try'])


def spawn(name, words):
    return ['collaboration.spawn_agent', dict(task_name=name, message=words, fork_turns='none')]


WAIT = ['collaboration.wait_agent', dict(timeout_ms=30000)]


class Subagents(Case):
    """Codex's own, by its collaboration tools"""
    @classmethod
    def setUpClass(cls):
        if not os.environ['T3_TEST_CODEX']:
            raise unittest.SkipTest('no Codex here')
        cls.server = Both()
        cls.addClassCleanup(cls.server.close)
        cls.server.codex_model()

    def begin(self, title, *calls):
        self.t = self.server.start('call ' + json.dumps(calls), title, codex=True,
                                   mode='approval-required')
        return self.ui(self.t.id, size=(36, 110))

    def go(self, name):
        (self.server.home/name).touch()

    def test_two_the_turn_waits_for(self):
        u = self.begin('Two', spawn('mill', 'hold mill'), spawn('barn', 'hold barn'), WAIT, WAIT)
        u.until(lambda s: '◌ 2 subagents · /root/mill · /root/barn' in s and '● working' in s)
        self.go('mill')
        u.until(lambda s: '● Agent /root/mill  Echo: hold mill' in s and '\n◌ /root/barn' in s)
        self.go('barn')
        u.until(lambda s: '● Agent /root/barn  Echo: hold barn' in s and '● idle' in s)
        self.assertEqual(u.screen.unknown, [])

    def test_one_goes_on_after_the_turn_and_again(self):
        u = self.begin('Back', spawn('mill', 'hold one'))
        u.until(lambda s: '\n◌ /root/mill' in s and '● parked' in s)
        u.send('/rewind\r')
        u.until('Something of it still runs in the background')
        self.go('one')
        u.until(lambda s: '● Subagent "/root/mill" finished' in s and '● idle' in s)
        u.send('call ' + json.dumps([['collaboration.followup_task', dict(
            target='/root/mill', message='hold two')]]) + '\r')
        u.until(lambda s: '\n◌ /root/mill' in s and '● parked' in s)
        self.go('two')
        u.until(lambda s: '● Agent /root/mill  Echo: hold two' in s and
                s.count('● Subagent "/root/mill" finished') == 2 and '● idle' in s)

    def test_archived_while_one_works(self):
        # T3 then hears nothing of it, till a turn takes the session up again
        u = self.begin('Shelf', spawn('mill', 'hold shelf'))
        u.until(lambda s: '\n◌ /root/mill' in s and '● parked' in s)
        for kind in 'archive', 'unarchive':
            self.server.client.command(f'thread.{kind}', threadId=self.t.id)
        u.until('● idle')
        u.send('hello\r')
        u.until(lambda s: 'Echo: hello' in s and '● parked' in s)
        self.go('shelf')
        self.assertTrue(wait_until(lambda: u.pump(.02) or [
            i['status'] for i in self.t.turnItems.values() if i['type'] == 'subagent'] == ['completed']))
        # T3's list goes on calling it running, so its row does too. The thread is not parked
        u.until('● idle')

    def test_one_of_a_subagent_asks(self):
        file = self.server.repo/'danger'
        u = self.begin('Chief', spawn('mill', 'call ' + json.dumps(
            [spawn('wheel', 'run touch danger'), WAIT])), WAIT)
        # Codex does not say which of them it is
        u.until(lambda s: '◌ 2 subagents · /root/mill' in s and 'Permission · Command' in s)
        u.until('↑↓ to move')
        u.send('\t')
        u.until('tab to answer')
        u.send('\x10')
        u.until(lambda s: '└ /root/mill ' in s and '└ /root/mill/wheel' in s)
        u.send('mill\r')
        u.until(lambda s: '/root/mill · subagent of @chief' in s and
                '◌ Agent /root/mill/wheel' in s and '? Chief asks' in s)
        u.send('\x07')
        u.until(lambda s: '◌ Agent /root/mill' in s and 'touch danger' in s)
        # Once more where Codex's sandbox does not start, as in here
        end = time.time() + 15
        while not file.exists() and time.time() < end:
            u.until(lambda s: file.exists() or '↑↓ to move' in s or 'tab to answer' in s)
            if '↑↓ to move' in u.screen.text():
                u.send('1')
            elif not file.exists():
                u.send('\t')
            pause = time.time() + .5
            while time.time() < pause:
                u.pump(.02)
        self.assertTrue(file.exists())
        u.until(lambda s: '● Agent /root/mill ' in s and '● idle' in s, 15)

    def test_one_is_stopped_alone(self):
        u = self.begin('Alone', spawn('mill', 'hold never'), spawn('barn', 'hold lone'), WAIT)
        u.until(lambda s: '◌ 2 subagents · /root/mill · /root/barn' in s)
        u.send('\x10mill\r')
        u.until('subagent of @alone')
        u.until('ctrl-g back · ctrl-p threads')
        for _ in range(2):
            u.send('\x1b')
            u.until("T3 cannot stop one of Codex's own · esc in @alone stops it with its turn")
            time.sleep(.8)
        self.assertNotIn('esc twice', u.screen.text())
        u.send('\x07')
        u.until(lambda s: '◌ Agent /root/mill' in s and '◌ Agent /root/barn' in s)
        # Should T3 learn to, the window can offer it
        kid = next(i for i in self.t.turnItems.values() if i['type'] == 'subagent')
        with self.assertRaisesRegex(T3Error, 'cannot be stopped on this run'):
            self.server.client.command('subagent.stop', threadId=self.t.id, runId=kid['runId'],
                                       subagentId=kid['subagentId'])
        u.send('\x1b')
        u.until(lambda s: '■ Agent /root/mill  stopped' in s and '● idle' in s)

    def test_stopped_with_its_turn(self):
        u = self.begin('Stops', spawn('mill', 'hold never'), WAIT)
        u.until('◌ /root/mill')
        u.send('\x1b')
        u.until(lambda s: '■ Agent /root/mill  stopped' in s and '● idle' in s and '◌' not in s)


if __name__ == '__main__':
    enter()
    unittest.main()
