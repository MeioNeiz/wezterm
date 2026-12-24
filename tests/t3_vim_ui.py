"""Vim mode by its real key bytes, in the UI on an isolated T3: python3 -B tests/t3_vim_ui.py"""
import json
import unittest

from t3_server import Case, enter, wait_until


class VimKeys(Case):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        path = cls.server.home/'.claude/settings.json'
        path.parent.mkdir(exist_ok=True)
        kept = json.loads(path.read_text()) if path.exists() else {}
        path.write_text(json.dumps(dict(kept, editorMode='vim')))

    def test_edit_send_and_stop_with_the_second_escape(self):
        t = self.server.start('hello', 'Vim one')
        self.assertTrue(wait_until(lambda: t.runs and not t.active(), 15))
        u = self.ui('vim-one')
        u.until('-- INSERT --')
        # Enter is refused while it loads
        u.until('Echo: hello')
        u.send('slow wrong word')
        u.until('❯ slow wrong word')
        u.send('\x1b')
        u.until('-- NORMAL --')
        u.send('bbdw')
        u.until('❯ slow word')
        u.send('u')
        u.until('❯ slow wrong word')
        u.send('.')
        u.until('❯ slow word')
        u.send('\r')
        self.assertTrue(wait_until(t.active))
        u.until('-- INSERT --')
        u.send('kept')
        u.until('❯ kept')
        u.send('\x1b')
        u.until('-- NORMAL --')
        self.assertTrue(t.active())
        u.send('\x1b')
        self.assertTrue(wait_until(lambda: not t.active()))
        u.until('❯ kept')
        u.send('v0')
        u.until('-- VISUAL --')
        u.send('d')
        u.until('❯ Message')
        u.send('k')
        u.until('❯ slow word')
        u.send('j')
        u.until('❯ Message')
        u.send('\x04')
        self.assertEqual(u.screen.unknown, [])
        self.assertEqual(u.close(), 0)

    def test_words_at_a_question_go_after_the_draft(self):
        t = self.server.start('approve', 'Vim asks')
        u = self.ui(t.id)
        u.until('You can answer in a moment')
        u.send('keep this')
        u.until('❯ keep this')
        u.send('\x1b')
        u.until('-- NORMAL --')
        u.send('\t')
        u.until('to move')
        for ch in ' add dd it':
            u.send(ch)
            u.pump(0.02)
        u.until('❯ keep this add dd it')
        u.until('-- INSERT --')
        self.assertEqual(len(t.pending()), 1)

    def test_the_first_message_of_a_new_thread(self):
        t = self.server.start('hello', 'Vim two')
        self.assertTrue(wait_until(lambda: t.runs and not t.active(), 15))
        u = self.ui(t.id)
        u.until('Echo: hello')
        u.send('/new\r')
        u.until('enter starts')
        u.send('say wrong hi')
        u.until('❯ say wrong hi')
        u.send('\x1b')
        u.until('-- NORMAL --')
        u.send('bbdw')
        u.until('❯ say hi')
        u.send('\r')
        u.until('Echo: say hi')
        u.until('-- INSERT --')
        self.assertEqual(u.screen.unknown, [])


if __name__ == '__main__':
    enter()
    unittest.main()
