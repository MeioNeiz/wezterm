"""WSL switcher, including the path from a fresh pane to a real T3 test thread."""
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from t3_server import Case, REPO, Terminal, enter, wait_until
from studio import Studio, Row, frame, width, plain

CMD = [str(REPO/'bin/cc-studio')]
SID = '01010101-0000-4000-8000-123456789012'
LIVE = Row('Pane', SID, SID, 'review', 'busy', '/tmp/work', 123, '25')
CHAT = Row('T3', 'mcp:1', SID, 'chat', 'idle', '/tmp/work', 456)


class Unit(unittest.TestCase):
    def test_memory_order(self):
        a = Studio()
        a.data = [LIVE, replace(LIVE, rss=345), replace(LIVE, rss=125)]
        a.key('text','m')
        self.assertEqual([r.rss for r in a.rows()], [345,125,0])
        a.key('text','m')
        self.assertEqual(a.selected(), LIVE)

    def test_layout(self):
        a = Studio(True)
        a.load()
        a.data[0] = replace(LIVE, name='λ用'*58)
        for w,h in [(1,1),(29,9),(62,22),(84,20),(135,44)]:
            lines = frame(a,w,h)
            self.assertEqual(len(lines), h)
            self.assertTrue(all(width(s)<w for s in lines))

    def test_no_control_sequences(self):
        self.assertEqual(plain('a\x1b[35m\nb\x1b]0;bad\x07'), 'a b')

    def test_no_duplicate(self):
        a = Studio()
        with patch('studio.native',return_value=[LIVE]), patch(
                'studio.threads',return_value=[CHAT]):
            a.load()
            self.assertEqual(a.data,[LIVE])

    def test_missing_t3(self):
        a = Studio()
        with patch('studio.native',return_value=[LIVE]), patch(
                'studio.threads',side_effect=OSError()):
            a.load()
            self.assertEqual(a.data,[LIVE])
            self.assertIn('unavailable',a.notice)

    def test_focus_is_exact(self):
        a = Studio()
        a.data = [LIVE]
        with patch('studio.native',return_value=[replace(LIVE,sid='other')]), patch(
                'studio.read') as read:
            a.open()
            read.assert_not_called()
        with patch('studio.native',return_value=[LIVE]), patch('studio.read') as read:
            a.open()
            read.assert_called_once_with('wzcli','activate-pane','--pane-id','25')

    def test_open_revalidates(self):
        a = Studio()
        a.data = [CHAT]
        for live,chat in [([LIVE],CHAT),([],replace(CHAT,account='other')),
                          ([],replace(CHAT,sid='other'))]:
            with patch('studio.native',return_value=live), patch(
                    'studio.threads',return_value=[chat]):
                self.assertIsNone(a.open())

    def test_preview_archive(self):
        a = Studio()
        a.data = [replace(LIVE,kind='Archive')]
        a.page = 3
        with patch('studio.read') as read:
            a.open()
            read.assert_not_called()
            self.assertIn('--dry-run',a.notice)

    def test_demo(self):
        ui = Terminal(command=CMD+['--demo'])
        try:
            ui.until('meiosim-core')
            ui.send('/workspace\r')
            ui.until(lambda s: 'Review the workspace' in s and 'meiosim-core' not in s)
            ui.send('\x1b')
            ui.until('meiosim-core')
            ui.send('\t')
            ui.until(lambda s: 'meiosim-core' in s and 'meiosim-judge' not in s)
            ui.send('\t')
            ui.until('Enter   Open synced chat')
            ui.send('\t')
            ui.until('meiosim-data')
            self.assertFalse(ui.screen.unknown)
        finally:
            ui.send('q')
            ui.close()


class Integration(Case):
    def test_real_sync(self):
        s = self.server
        tools = s.home/'.claude/bin'
        tools.mkdir(exist_ok=True)
        sqlite = Path(__file__).resolve().parents[3] / 'bin/sqlite3'
        if sqlite.is_file():
            (tools/'sqlite3').symlink_to(sqlite)
        for name in ['cc-t3', 'cc-t3-ui', 'cc-account']:
            (tools/name).symlink_to(REPO/'bin'/name)
        roster = tools/'cc-roster'
        roster.write_text('#!/bin/sh\nexit 0\n')
        roster.chmod(0o755)
        t = s.start('tool','Review the workspace')
        self.assertTrue(wait_until(lambda:t.runs and not t.active()))
        u = self.ui(command=CMD,size=(29,106))
        u.until('review-the-workspace')
        u.send('\r')
        u.until('Listed the files.')
        u.send('hello\r')
        u.until('Echo: hello')
        u.send('\x04')
        u.until('review-the-workspace')
        u.send('q')
        self.assertEqual(u.close(),0)
        self.assertEqual(s.prompts().count('hello'),1)


if __name__ == '__main__':
    if 'Unit' not in sys.argv:
        enter()
    unittest.main()
