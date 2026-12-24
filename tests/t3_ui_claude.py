"""The T3 UI with the real Claude Code, its model a script on loopback: no login, no network,
no tokens. python3 -B tests/t3_ui_claude.py, about 40s. t3_link.unread trusts what Claude does
with a message that waits as its turn is stopped: run this after an update of either"""
import json
import os
import sys
import time
import unittest

from t3_server import REPO, Case, Server, enter, wait_until


class Stopped(Case):
    @classmethod
    def setUpClass(cls):
        if not os.environ['T3_TEST_CLAUDE']:
            raise unittest.SkipTest('no Claude Code here')
        cls.server = Server(claude=True)
        cls.addClassCleanup(cls.server.close)

    def asked(self):
        """What the model was given for the last answer, without Claude Code's own"""
        return [text for text in [r for r in self.server.requests() if r.get('main') and
                                  not r['said'][-1].startswith('[SUGGESTION')][-1]['said']
                if not text.startswith('<')]

    def writing(self, u, *texts):
        """A long reply, and these given to it: Claude reads them once it is done"""
        u.send('slower\r')
        self.assertTrue(wait_until(lambda: self.asked()[-1] == 'slower', 15))
        u.until('part 3.')
        for text in texts:
            u.send(text + '\r')
        self.assertTrue(wait_until(lambda: u.pump(.02) or sorted(texts) == sorted(
            i['text'] for i in self.t.turnItems.values()
            if i.get('text') in texts and i['status'] == 'pending')))

    def empty_box(self, u):
        """Also once the transcript has been looked at"""
        end = time.time() + 3.5
        while time.time() < end:
            u.pump(.05)
        self.assertIn('❯ Message', u.screen.text())

    def test_what_waits_is_read_once(self):
        # As root, which this looks like, Claude refuses to skip permissions
        t = self.t = self.server.start('hello', 'Real', mode='approval-required')
        self.assertTrue(wait_until(lambda: t.runs and not t.active() and not t.queued(), 30))
        u = self.ui(t.id)
        u.until('Echo: hello')
        self.writing(u, 'first', 'second')
        u.send('\x1b')
        u.until('Not answered: the turn was stopped first')
        self.empty_box(u)
        u.send('what now\r')
        u.until('Echo: what now')
        said = '\n'.join(self.asked()).split('\n')
        self.assertEqual(said[-3:], ['first', 'second', 'what now'])
        self.assertEqual(said.count('first'), 1)

        self.writing(u, 'third')
        u.send('fourth\x18\x13')
        u.until('Echo: fourth')
        self.empty_box(u)
        said = '\n'.join(self.asked()).split('\n')
        self.assertEqual(said[-2:], ['third', 'fourth'])
        self.assertEqual(said.count('third'), 1)

    def test_an_mcp_server_asks(self):
        (self.server.home/'.claude.json').write_text(json.dumps({'mcpServers': {'tickets': {
            'command': sys.executable, 'args': [str(REPO/'tests/fixtures/mcp_tickets.py')]}}}))
        t = self.server.start('hello', 'Asked', mode='approval-required')
        self.assertTrue(wait_until(lambda: t.runs and not t.active() and not t.queued(), 30))
        u = self.ui(t.id)
        u.until('Echo: hello')
        u.send('mcp__tickets__close\r')
        u.until('↑↓ to move')  # Claude's own permission to use the tool
        u.send('1')
        u.until('MCP server tickets')
        u.until('Close ticket 7?')
        u.until('↑↓ to move')
        u.send('1')
        self.assertTrue(wait_until(lambda: u.pump(.02) or not t.active(), 15))
        self.assertEqual([(r['kind'], r['decision']) for r in t.runtimeRequests.values()][-1],
                         ('mcp-elicitation', 'accept'))
        log = '\n'.join(p.read_text() for p in self.server.home.glob('.claude/projects/*/*.jsonl'))
        self.assertIn(r'It said {\"action\": \"accept', log)

    def test_what_may_be_said_next(self):
        t = self.server.start('hello', 'Hints', mode='approval-required')
        self.assertTrue(wait_until(lambda: t.runs and not t.active() and not t.queued(), 30))
        u = self.ui(t.id)
        u.until('Echo: hello')
        u.send('hint\r')
        u.until('❯ check the tests')
        u.until('tab takes the suggestion')
        # Not by enter alone, as in Claude Code, and there in a window that opens later
        u.send('\r')
        v = self.ui(t.id)
        v.until('❯ check the tests')
        self.assertEqual(len(t.runs), 2)
        v.send('\t now\r')
        v.until('Echo: check the tests now')
        self.assertEqual(self.asked()[-2:], ['hint', 'check the tests now'])
        u.until('Echo: check the tests now')
        u.until('❯ Message')
        # Gone with the turn it was for
        u.send('hint again\r')
        u.until(lambda s: 'Echo: hint again' in s and 'tab takes the suggestion' in s)
        u.send('/rewind\r')
        u.until('Go back')
        u.send('\x1b[A\r')
        u.until('Enter again')
        time.sleep(.8)
        u.send('\r')
        u.until('❯ hint again')
        u.send('\x03')
        u.until('❯ Message')

    def test_back_to_before_a_message_and_a_fork_from_there(self):
        t = self.server.start('hello', 'Gears', mode='approval-required')
        self.assertTrue(wait_until(lambda: t.runs and not t.active() and not t.queued(), 30))
        u = self.ui(t.id)
        u.until('Echo: hello')
        for text in ('second', 'third', 'fourth'):
            u.send(text + '\r')
            u.until('Echo: ' + text)
            self.assertTrue(wait_until(lambda: u.pump(.02) or not t.active()))
        sid, asked = t.sid(), len(self.server.requests())

        def esc_esc():
            for key, pause in ('', .9), ('\x1b', .25), ('\x1b', 0):
                u.send(key)
                end = time.time() + pause
                while time.time() < end:
                    u.pump(.02)
            u.until('Go back')
        esc_esc()
        u.send('x')
        u.until('❯ x')
        self.assertNotIn('Go back', u.screen.text())
        u.send('\x7f')
        u.until('❯ Message')
        # A fork from before the third
        esc_esc()
        u.send('\x1b[A\x1b[A\t')
        u.until('@gears-2 is the fork')
        u.until('❯ third')
        u.until(lambda s: 'Echo: second' in s and 'Echo: third' not in s)
        time.sleep(.7)  # an enter right after the text came was meant for something else
        self.assertEqual(len(self.server.requests()), asked)
        u.send(' again\r')
        u.until('Echo: third again')
        self.assertEqual(self.asked()[-3:], ['hello', 'second', 'third again'])
        # The source is as it was, and goes back to before the second, here with vim keys
        settings = self.server.home/'.claude/settings.json'
        settings.write_text('{"editorMode": "vim"}')
        self.addCleanup(settings.unlink)
        v = self.ui(t.id)
        v.until('Echo: fourth')
        for pause in .25, .25, 0:
            v.send('\x1b')
            end = time.time() + pause
            while time.time() < end:
                v.pump(.02)
        v.until('Go back')
        v.send('\x1b[A\x1b[A\x1b[A\r')
        v.until("3 of your messages and 3 of the agent's go")
        time.sleep(.8)
        asked = len(self.server.requests())
        v.send('\r')
        v.until('Back to before that message')
        v.until('❯ second')
        self.assertIn('Echo: hello', v.screen.text())
        self.assertNotIn('Echo: second', v.screen.text())
        self.assertEqual(len(self.server.requests()), asked)
        time.sleep(.7)
        v.send('A try\r')
        v.until('Echo: second try')
        self.assertEqual(self.asked()[-2:], ['hello', 'second try'])
        self.assertEqual(t.sid(), sid)
        # By this go_before() knows after a lost answer that T3 has it
        self.assertTrue(t.thread['rollbackRequestId'].startswith('cc-t3-ui:'))

    def test_a_command_of_his_reaches_it_with_the_message(self):
        t = self.server.start('hello', 'Shelled', mode='approval-required')
        u = self.ui(t.id)
        u.until('Echo: hello')
        self.assertTrue(wait_until(lambda: u.pump(.02) or not t.active(), 15))
        u.send('!echo from here\r')
        u.until('goes with your next message')
        u.send('what now\r')
        u.until('Echo: ')
        self.assertTrue(wait_until(lambda: self.server.requests()[-1] and any(
            '<bash-stdout>from here</bash-stdout>' in x and x.endswith('what now')
            for r in self.server.requests() for x in r.get('said', [])), 15))

    def test_a_fork_leaves_out_a_turn_that_was_stopped(self):
        t = self.server.start('hello', 'Cut', mode='approval-required')
        self.assertTrue(wait_until(lambda: t.runs and not t.active() and not t.queued(), 30))
        u = self.ui(t.id)
        u.until('Echo: hello')
        u.send('slower\r')
        u.until('part 1.')
        u.send('\x1b')
        self.assertTrue(wait_until(lambda: u.pump(.02) or not t.active(), 15))
        self.assertTrue(wait_until(lambda: u.pump(.02) or not t.left_over(), 15))
        u.send('/branch\r')
        u.until('without the last turn, not finished')
        u.send('further\r')
        u.until('Echo: further')
        self.assertEqual(self.asked(), ['hello', 'further'])
        # One that ended after it brings it along
        v = self.ui(t.id)
        v.until('part 1.')
        v.send('next\r')
        v.until('Echo: next')
        self.assertTrue(wait_until(lambda: v.pump(.02) or not t.active()))
        said = []

        def answered(screen):
            said.append(screen.splitlines()[-1].strip())
            return 'is the fork' in said[-1] or said[-1].startswith(('T3 has not confirmed', 'A turn is'))
        for _ in range(5):  # refused until this window knows that the turn is over
            v.send('/branch\r')
            try:
                v.until(answered)
            except AssertionError:
                self.fail(list(dict.fromkeys(said)))
            if 'is the fork' in said[-1]:
                break
            time.sleep(1)
        self.assertIn('@cut-3 is the fork', said[-1])
        v.send('more\r')
        v.until('Echo: more')
        said = self.asked()
        self.assertEqual([said[0], said[1], *said[-2:]], ['hello', 'slower', 'next', 'more'])


def call(*calls):
    """To the scripted model: use these tools, in one go"""
    return 'call ' + json.dumps(calls)


def agent(name, prompt, **more):
    return ['Agent', dict(description=name, prompt=prompt, subagent_type='general-purpose', **more)]


def bash(command, about, **more):
    return ['Bash', dict(command=command, description=about, **more)]


class Subagents(Case):
    """Claude Code's own. Unasked it puts one in the background, and its turn is over at once"""
    @classmethod
    def setUpClass(cls):
        if not os.environ['T3_TEST_CLAUDE']:
            raise unittest.SkipTest('no Claude Code here')
        cls.server = Server(claude=True)
        cls.addClassCleanup(cls.server.close)

    def begin(self, title, *calls):
        self.addCleanup(os.environ.pop, 'WEZTERM_PANE', None)
        os.environ['WEZTERM_PANE'] = '77'
        self.t = self.server.start(call(*calls), title, mode='approval-required')
        return self.ui(self.t.id, size=(36, 110))

    def go(self, name):
        (self.server.home/name).touch()

    def rests(self, u):
        """The screens until nothing of it runs, for what is only there for a moment"""
        seen, end = [], time.time() + 15
        while time.time() < end and not (
                self.t.state() == 'idle' and '● idle' in u.screen.text()):
            u.pump(.02)
            seen.append(u.screen.text())
        self.assertIn('● idle', u.screen.text())
        return seen

    def record(self):
        return json.loads((self.server.home/'.claude/fleet/t3-panes/77.json').read_text())['state']

    def test_two_go_on_after_the_turn(self):
        u = self.begin('Two', agent('mill', 'hold mill'), agent('barn', 'hold barn'))
        u.until(lambda s: '◌ 2 subagents · mill · barn' in s and '● parked' in s)
        self.assertTrue(wait_until(lambda: self.record() == 'shell'))
        # One opened: the pane is its parent's, and as busy
        u.send('\x10barn')
        u.until('└ barn')
        u.send('\r')
        u.until(lambda s: 'subagent of @two' in s and '● working' in s and 'hold barn' in s)
        end = time.time() + 1.5
        while time.time() < end:
            u.pump(.05)
            self.assertEqual(self.record(), 'shell')
        u.send('\x07')
        u.until(lambda s: '◌ Agent barn' in s and '● parked' in s)
        u.send('/rewind\r')
        u.until('Something of it still runs in the background')
        u.send('and you\r')
        u.until('Echo: and you')
        for name, left in ('mill', '◌ barn'), ('barn', None):
            self.go(name)
            seen = []
            u.until(lambda s: seen.append(s) or f'● Subagent "{name}" finished' in s and
                    f'● Agent {name}  Echo: hold {name}' in s and (
                        left in s if left else '● idle' in s), 15)
            for text in seen:
                self.assertNotIn('In the background', text)
                self.assertNotIn('Background task completed', text)
        self.assertTrue(wait_until(lambda: self.record() == 'idle'))
        self.assertEqual(u.screen.unknown, [])

    def test_who_asks_for_a_permission(self):
        u = self.begin('Boss', agent('mill', call(bash('touch a.txt', 'Make a'))),
                       agent('barn', call(bash('touch b.txt', 'Make b'))))
        u.until(lambda s: 'Permission · Command' in s and '(1 more after it)' in s)
        done = []
        for _ in range(2):
            u.until('↑↓ to move')
            text = u.screen.text()
            name, file = ('mill', 'a.txt') if 'touch a.txt\n' in text else ('barn', 'b.txt')
            self.assertIn(f'Permission · Command · {name} asks', text)
            self.assertFalse((self.server.repo/file).exists())
            u.send('1')
            self.assertTrue(wait_until(lambda: u.pump(.02) or (self.server.repo/file).exists()))
            done.append(name)
        self.assertEqual(sorted(done), ['barn', 'mill'])
        self.rests(u)

    def test_one_of_a_subagent(self):
        u = self.begin('Chief', agent('mill', call(agent('wheel', call(bash('touch c.txt', 'Make c'))))))
        # T3 has both under the thread itself, and so does ours
        u.until(lambda s: '◌ 2 subagents · mill' in s and 'Permission · Command · wheel asks' in s)
        u.until('↑↓ to move')
        u.send('1')
        self.rests(u)
        u.send('\x10')
        u.until(lambda s: '└ mill' in s and '└ wheel' in s)
        u.send('wheel\r')
        # What it ran T3 does not keep, only what it said
        u.until(lambda s: 'wheel · subagent of @chief' in s and '● Echo: ' in s)
        u.send('\x07')
        u.until('● Agent wheel')

    def test_one_the_turn_waits_for_is_stopped_with_it(self):
        u = self.begin('Waits', agent('mill', 'hold never', run_in_background=False))
        u.until(lambda s: '◌ Agent mill' in s and '◌ mill' in s and '● working' in s)
        u.send('\x1b')
        u.until(lambda s: '■ Stopped' in s and '● idle' in s and '◌' not in s)
        u.send('hello\r')
        u.until('Echo: hello')

    def stops_one(self, title, **more):
        u = self.begin(title, agent('mill', 'slower', **more))
        u.until('◌ Agent mill')
        u.send('\x10mill\r')
        u.until('esc twice stops it')
        # What it writes T3 only has once it is whole
        self.assertTrue(wait_until(lambda: any(
            r.get('main') and r['said'][-1:] == ['slower'] for r in self.server.requests()), 15))
        time.sleep(.5)
        before = [r for r in self.server.requests() if r.get('cut')]
        u.send('\x1b')
        u.until('esc again stops this subagent')
        time.sleep(.8)
        u.send('\x1b')
        u.until('is told')
        self.assertTrue(wait_until(
            lambda: len([r for r in self.server.requests() if r.get('cut')]) > len(before), 5))
        u.send('\x07')
        self.rests(u)
        return u

    def test_one_the_turn_waits_for_is_stopped_alone(self):
        self.stops_one('Alone', run_in_background=False)
        self.assertEqual([r['status'] for r in self.t.runs.values()], ['completed'])

    def test_one_in_the_background_is_stopped_alone(self):
        self.stops_one('Behind')
        self.assertEqual([i['status'] for i in self.t.turnItems.values()
                          if i['type'] == 'subagent'], ['cancelled'])
        self.assertTrue(any('was stopped by user' in text for r in self.server.requests()
                            for text in r.get('said', [])))

    def test_one_is_written_to_again(self):
        u = self.begin('Again', agent('mill', 'hello'))
        u.until('● Agent mill  Echo: hello')
        self.rests(u)
        key = next(i for i in self.t.turnItems.values() if i['type'] == 'subagent')[
            'nativeItemRef']['nativeId']
        u.send(call(['SendMessage', dict(to=key, summary='more', message='and more')]) + '\r')
        u.until(lambda s: '→ mill\n  and more' in s and s.count('"mill" finished') == 2, 15)
        self.assertNotIn('→ @', u.screen.text())

    def test_what_ends_without_its_answer(self):
        go = self.server.repo/'doze-go'
        os.mkfifo(go)
        self.addCleanup(go.unlink)
        u = self.begin('Ends', agent('mill', 'refuse'), bash('cat doze-go', 'Doze', run_in_background=True))
        u.until(lambda s: '✗ Agent mill' in s and '✗ Subagent "mill" failed' in s, 15)
        if '↑↓ to move' in u.screen.text() or 'You can answer' in u.screen.text():
            u.until('↑↓ to move')
            u.send('1')
        # Not before that turn is over: of two that end close together T3 may keep only the first
        self.assertTrue(wait_until(lambda: u.pump(.02) or len(self.t.runs) == 2 and all(
            r['status'] == 'completed' for r in self.t.runs.values()), 15))
        os.close(os.open(go, os.O_WRONLY | os.O_NONBLOCK))
        u.until('● Command "Doze" finished', 15)


if __name__ == '__main__':
    enter()
    unittest.main()
