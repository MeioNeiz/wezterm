"""The T3 UI with the real Claude Code, its model a script on loopback: no login, no network,
no tokens. python3 -B tests/t3_ui_claude.py, about 15s. t3_link.unread trusts what Claude does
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


if __name__ == '__main__':
    enter()
    unittest.main()
