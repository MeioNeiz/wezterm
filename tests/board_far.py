"""The other machine's T3 agents on the board, with a stand-in for ssh and for wezterm.
python3 -B tests/board_far.py"""
import fcntl
import json
import os
import pty
import re
import select
import shutil
import struct
import subprocess
import tempfile
import termios
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
US = '\x1f'
SSH = r'''#!/bin/bash
printf '%s\n' "$*" >>"$HOME/ssh.log"
[[ -f $HOME/ssh.down ]] && { echo "ssh: connect to host box port 22: timed out" >&2; exit 255; }
[[ $* == *"cc-t3 list" ]] && cat "$HOME/far.tsv"
exit 0
'''
WZCLI = r'''#!/bin/bash
case $1 in
list) cat "$HOME/panes" ;;
get-text) ;;
*) echo "$*" >>"$HOME/mux.log"; [[ $1 == spawn ]] && echo 77 ;;
esac
exit 0
'''


class Far(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = h = Path(tmp.name).resolve()
        self.bin = h/'.claude/bin'
        self.bin.mkdir(parents=True)
        for d in ('.claude/sessions', '.claude/cache', '.config/wezterm', 'work'):
            (h/d).mkdir(parents=True)
        for src in (REPO/'bin').iterdir():
            if src.name != 'wzcli':
                (self.bin/src.name).symlink_to(src)
        self.script('ssh', SSH)
        self.script('wzcli', WZCLI)
        self.panes(None)
        self.far('pc box')
        now = int(time.time())
        rows = [('thread:aa-1', 'sid-1', 'orchard-one', 'busy', 'work', '/home/x/p', now),
                ('mcp:bb-2', '-', 'orchard-two', 'asking', '-', '/home/x/p', now - 9 * 86400),
                ('mcp:cc-3', '-', 'long-gone', 'idle', '-', '/home/x/p', now - 9 * 86400)]
        (h/'far.tsv').write_text(''.join('\t'.join(map(str, r)) + '\n' for r in rows))
        self.env = {'HOME': str(h), 'PATH': '/usr/bin:/bin:/usr/sbin:/sbin', 'LANG': 'C.UTF-8',
                    'TERM': 'xterm-256color', 'COLUMNS': '120', 'LINES': '40'}

    def script(self, name, text):
        (self.bin/name).write_text(text)
        (self.bin/name).chmod(0o755)

    def far(self, line):
        (self.home/'.config/wezterm/t3-far').write_text(line + '\n')

    def panes(self, tty):
        (self.home/'panes').write_text(json.dumps([dict(
            pane_id=n, workspace='shop', tab_id=n, window_id=1, title='zsh', tab_title='',
            left_col=0, top_row=0, is_zoomed=False, is_active=False, tty_name=t,
            cwd=(self.home/'work').as_uri(), size=dict(rows=40, cols=120))
            for n, t in ((5, None), (9, tty))]))

    def mux(self):
        path = self.home/'mux.log'
        return path.read_text() if path.exists() else ''

    def once(self, *args):
        r = subprocess.run([self.bin/'cc-board', '--once', *args], env=self.env, text=True,
                           capture_output=True, timeout=40, stdin=subprocess.DEVNULL)
        return re.sub(r'\x1b\[[0-9;?]*[A-Za-z]', '', r.stdout), r.stderr

    def test_listed_under_the_machines_name(self):
        out, err = self.once('--all')
        self.assertIn('orchard-one', out, err)
        self.assertIn('orchard-two', out)
        self.assertNotIn('long-gone', out)
        self.assertRegex(out, r'(?m)^\W*pc\b')

    def test_a_longer_row_from_a_newer_machine(self):
        path = self.home/'far.tsv'
        path.write_text(path.read_text().replace('\n', '\t4\tmore\n'))
        out, err = self.once('--all')
        self.assertIn('orchard-one', out, err)

    def test_unreachable_says_so_and_the_rest_stands(self):
        (self.home/'ssh.down').touch()
        out, err = self.once('--all')
        self.assertIn('pc not reached', err)
        self.assertIn('timed out', err)
        self.assertNotIn('orchard-one', out)

    def test_no_file_no_ssh(self):
        (self.home/'.config/wezterm/t3-far').unlink()
        self.once('--all')
        self.far('pc -oProxyCommand=x')
        self.once('--all')
        self.assertFalse((self.home/'ssh.log').exists())

    def test_without_the_file_the_board_is_as_before(self):
        """CC_BOARD_BEFORE: a cc-board from before this, to compare with"""
        before = os.getenv('CC_BOARD_BEFORE')
        if not before:
            self.skipTest('no CC_BOARD_BEFORE')
        (self.home/'.config/wezterm/t3-far').unlink()
        with_it = self.once('--all')
        (self.bin/'cc-board').unlink()
        (self.bin/'cc-board').symlink_to(before)
        clock = re.compile(r'\d\d:\d\d')
        self.assertEqual(*([clock.sub('', x) for x in got] for got in (with_it, self.once('--all'))))
        self.assertTrue(with_it[0].strip())

    def run_poll(self, steps):
        """The far half alone, with the clock and the outcome of each look given"""
        text = (REPO/'bin/cc-board').read_text()
        part = text[text.index('FAR_ROWS=""\n'):text.index('poll_t3() {')]
        script = ('set -u\nUS=$(printf "\\037"); NOW=1000; MESSAGE=""; work=$HOME\n'
                  'T3_FAR_FILE=$HOME/.config/wezterm/t3-far\n'
                  'show_t3() { :; }; set_clock() { CLOCK="Thu 24 Dec 04:12"; }\n' + part + steps)
        r = subprocess.run(['/bin/bash', '-c', script], env=self.env, text=True, capture_output=True)
        self.assertEqual((r.returncode, r.stderr), (0, ''))
        return r.stdout.split('\n')[:-1]

    def test_slower_pace_and_a_list_that_outlives_two_failures(self):
        look = ('look() { FAR_PENDING=true; : >"$work/far.err"; echo row >"$work/far"; '
                'echo "$1" >"$work/far.rc"; poll_far; '
                'echo "$((FAR_NEXT - SECONDS)) ${FAR_ROWS:--} $FAR_LABEL"; }\n')
        late = 'pc, not reached, as of 04:12'
        self.assertEqual(self.run_poll(look + 'look 0; look 255; look 255; look 255; look 255; '
                                       'look 255; look 0'),
                         ['15 row pc', f'30 row {late}', f'60 row {late}', f'120 - {late}',
                          f'240 - {late}', f'240 - {late}', '15 row pc'])

    def test_only_when_due_or_asked(self):
        got = self.run_poll('ssh() { :; }\ntry() { start_far $1; echo $FAR_PENDING; '
                            '[[ -n $FAR_PID ]] && wait "$FAR_PID"; FAR_PENDING=false; }\n'
                            'try ""; FAR_NEXT=$((SECONDS + 15)); try ""; try now')
        self.assertEqual(got, ['true', 'false', 'true'])

    def enter_on_the_first(self):
        pid, fd = pty.fork()
        if not pid:
            os.execve(self.bin/'cc-board', ['cc-board', '--all'], self.env)
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH', 40, 130, 0, 0))
        seen = b''

        def until(test, seconds=20):
            nonlocal seen
            end = time.monotonic() + seconds
            while time.monotonic() < end and not test():
                if select.select([fd], [], [], 0.1)[0]:
                    try:
                        seen += os.read(fd, 65536)
                    except OSError:
                        break
            return test()
        try:
            self.assertTrue(until(lambda: b'orchard-one' in seen), seen[-1500:])
            os.write(fd, b'/')
            until(lambda: False, 0.5)
            os.write(fd, b'orchard-one\r')
            until(lambda: False, 0.7)
            os.write(fd, b'\r')
            until(lambda: 'spawn' in self.mux() or 'activate-pane' in self.mux(), 10)
        finally:
            os.kill(pid, 9)
            os.waitpid(pid, 0)
            os.close(fd)
        return self.mux()

    def test_enter_opens_it_over_ssh_in_a_tab(self):
        mux = self.enter_on_the_first()
        self.assertRegex(mux, r'spawn .*/cc-far show thread:aa-1')

    def test_enter_goes_to_the_tab_that_has_it(self):
        self.script('ps', '#!/bin/bash\n[[ $* == *tty=* ]] && echo "pts/42 python3 /x/cc-far '
                          'show thread:aa-1"\n'
                          f'exec {shutil.which("ps", path="/usr/bin:/bin")} "$@"\n')
        self.panes('/dev/pts/42')
        mux = self.enter_on_the_first()
        self.assertNotIn('spawn', mux)
        self.assertIn('--pane-id 9', mux)


if __name__ == '__main__':
    unittest.main()
