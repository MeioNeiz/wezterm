"""cc-t3 send and start on an isolated T3 with a real Codex, whose model is a script.
python3 -B tests/t3_send_real.py"""
import json
import os
import re
import subprocess
import sys
import unittest

from t3_server import REPO, Case, Server, Terminal, enter, wait_until

if __name__ == '__main__':
    enter()


class Both(Server):
    codex = True


class Send(Case):
    @classmethod
    def setUpClass(cls):
        cls.server = Both()
        cls.addClassCleanup(cls.server.close)
        b = cls.server.home/'.claude/bin'
        b.mkdir(parents=True)
        for name in ('cc-t3', 'cc-account'):
            (b/name).symlink_to(REPO/'bin'/name)
        # The isolated PATH leaves out a sqlite3 in ~/bin
        if os.getenv('T3_TEST_SQLITE'):
            (b/'sqlite3').symlink_to(os.environ['T3_TEST_SQLITE'])

    def cc_t3(self, *args):
        r = subprocess.run([self.server.home/'.claude/bin/cc-t3', *args], text=True, timeout=60,
                           capture_output=True, stdin=subprocess.DEVNULL, cwd=self.server.repo)
        return r.returncode, r.stdout + r.stderr

    def idle(self, t):
        self.assertTrue(wait_until(lambda: t.runs and not t.active() and not t.queued(), 40))

    def heard(self, t, text):
        return any(m['text'] == text for m in t.messages.values() if m.get('role') == 'user')

    def past_the_welcome(self, term, want):
        """Codex shows its news first, other news with each version, and drops early keys"""
        for _ in range(20):
            try:
                term.until(want, 1.5)
                return
            except AssertionError:
                if re.search(r'enter\S* (confirm|continue)', term.screen.text()):
                    term.send('\r')
        self.fail(term.screen.text())

    def test_codex_open_in_a_terminal(self):
        t = self.server.start('hello', 'shed', codex=True)
        self.idle(t)
        rc, said = self.cc_t3('send', 'shed', 'before')
        self.assertEqual(rc, 0, said)
        self.assertTrue(wait_until(lambda: self.heard(t, 'before'), 20))
        self.idle(t)
        with (self.server.home/'.codex/config.toml').open('a') as f:
            f.write(f'\n[projects."{self.server.repo}"]\ntrust_level = "trusted"\n')
        term = Terminal(command=['codex', '-C', str(self.server.repo), 'resume', t.sid(),
                                 '--dangerously-bypass-approvals-and-sandbox'], size=(40, 110))
        try:
            # On screen it is the same conversation, not only a command line
            self.past_the_welcome(term, 'before')
            for more in ((), ('--force',)):
                rc, said = self.cc_t3('send', 'shed', 'while open', *more)
                self.assertEqual(rc, 3, said)
                self.assertIn(f'pid {term.pid}', said)
        finally:
            term.close(9)
        self.assertFalse(self.heard(t, 'while open'))
        rc, said = self.cc_t3('send', 'shed', 'after')
        self.assertEqual(rc, 0, said)
        self.assertTrue(wait_until(lambda: self.heard(t, 'after'), 20))
        self.assertFalse(self.heard(t, 'while open'))

    def test_start_with_the_long_context_in_settings(self):
        (self.server.home/'.claude/settings.json').write_text(json.dumps({'model': 'opus[1m]'}))
        rc, said = self.cc_t3('start', '--name', 'long', 'hello')
        self.assertEqual(rc, 0, said)
        t = self.server.watch(said.split('\t')[0])
        self.assertRegex(t.thread['modelSelection']['model'], r'^claude-opus-\d')
        self.idle(t)
        rc, said = self.cc_t3('start', '--name', 'older', '--model', 'claude-opus-4-6[1m]', 'hello')
        self.assertEqual(rc, 0, said)
        picked = self.server.watch(said.split('\t')[0]).thread['modelSelection']
        self.assertEqual(picked['model'], 'claude-opus-4-6')
        self.assertIn({'id': 'contextWindow', 'value': '1m'}, picked['options'])


if __name__ == '__main__':
    unittest.main(argv=[sys.argv[0], *sys.argv[1:]])
