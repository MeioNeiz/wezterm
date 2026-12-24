"""The T3 UI with the real Codex, its model a script on loopback: no login, no network, no tokens.
What only Codex tells T3 of a permission. python3 -B tests/t3_ui_codex.py, about 20s"""
import json
import os
import time
import unittest

from t3_server import Case, Server, enter, wait_until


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


if __name__ == '__main__':
    enter()
    unittest.main()
