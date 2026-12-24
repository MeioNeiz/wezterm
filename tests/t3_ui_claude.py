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


if __name__ == '__main__':
    enter()
    unittest.main()
