"""Count real Codex OSC title writes during a pending, loopback-only request."""
import os
from pathlib import Path
import re
import shutil
import socket
import tempfile
import time
import unittest

from windows_typing import codex_home, read, ready, terminal

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('codex'), 'needs a local Codex TUI')
class Titles(unittest.TestCase):
    def capture(self, windows):
        with tempfile.TemporaryDirectory() as tmp, socket.socket() as listener:
            home = Path(tmp)
            codex_home(home)
            listener.bind(('127.0.0.1', 0))
            listener.listen()
            port = listener.getsockname()[1]
            cfg = home / 'config.toml'
            cfg.write_text(cfg.read_text().replace(':1/v1', f':{port}/v1'))
            tools = home / '.claude/bin'
            tools.mkdir(parents=True)
            (tools / 'codex').symlink_to(shutil.which('codex'))
            if windows:
                (tools / 'wezterm').symlink_to('/bin/false')
            argv = ['/usr/bin/env', 'WEZTERM_PANE=99999999',
                    str(ROOT / 'bin/cc-codex'), 'run']
            with terminal(home, argv) as fd:
                ready(fd, True)
                os.write(fd, b'fixture')
                time.sleep(.4)  # Let the TUI finish grouping pasted characters.
                os.write(fd, b'\r')
                data = b''
                until = time.monotonic() + 3
                while time.monotonic() < until:
                    data += read(fd, .1)
                self.assertIn(b'state=working:app=codex', data)
                return re.findall(rb'\x1b\][02];([^\x07\x1b]*)', data)

    def test_working(self):
        default, quiet = self.capture(False), self.capture(True)
        print('Title writes in 3s, default', len(default), 'WSL', len(quiet))
        self.assertGreater(len(default), 5)
        self.assertLessEqual(len(quiet), 2)
        self.assertTrue(any(b'fixture' in title for title in quiet))


if __name__ == '__main__':
    unittest.main()
