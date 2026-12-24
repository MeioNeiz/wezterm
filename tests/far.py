"""cc-far with a stand-in for ssh and for wezterm. python3 -B tests/far.py"""
import json
import os
import pty
import select
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SSH = r'''#!/bin/bash
printf '%s\n' "$*" >>"$HOME/ssh.log"
case $* in
*"-O check"*) [[ ! -e $HOME/apart ]] ;;
*-fN*) [[ -e $HOME/offline ]] || exec rm "$HOME/apart"; echo 'ssh: no route' >&2; exit 255 ;;
*"t3 panes"*) cat "$HOME/there" ;;
*"cc-t3 list"*) [[ -e $HOME/offline ]] || exec cat "$HOME/list"; echo 'ssh: no route' >&2; exit 255 ;;
*cc-t3-ui*)
	n=$(grep -c cc-t3-ui "$HOME/ssh.log")
	printf '\033[?1049h\033[?25lUI %s ' "$n"
	stty raw -echo 2>/dev/null
	((n < 3)) && exit 255
	exit 0 ;;
esac
'''
WZCLI = r'''#!/bin/bash
case $1 in
list) cat "$HOME/panes" ;;
spawn) echo "$*" >>"$HOME/mux.log"; n=$(grep -c . "$HOME/mux.log"); echo $((100 + n)) ;;
*) echo "$*" >>"$HOME/mux.log" ;;
esac
'''


def pane(n, workspace, tab, window=1, tty=None):
    return dict(pane_id=n, workspace=workspace, tab_id=tab, window_id=window, top_row=0,
                left_col=0, tty_name=tty)


class Far(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = h = Path(tmp.name).resolve()
        self.bin = h/'.claude/bin'
        self.bin.mkdir(parents=True)
        (h/'.config/wezterm').mkdir(parents=True)
        (h/'.config/wezterm/t3-far').write_text('pc box\n')
        (self.bin/'cc-far').symlink_to(REPO/'bin/cc-far')
        self.script('ssh', SSH)
        self.script('wzcli', WZCLI)
        self.script('ps', '#!/bin/bash\ncat "$HOME/ps" 2>/dev/null\nexit 0\n')
        self.there([('t:1', 7, 'one'), ('t:2', 8, 'two'), ('t:3', 9, 'three'), ('t:4', 99, 'gone')],
                   [pane(8, 'shop', 1), pane(7, 'shop', 2), pane(9, 'yard', 3, 2),
                    pane(5, 'bare', 4)])
        self.panes(pane(1, 'shop', 1, tty='/dev/pts/1'))
        self.env = {'HOME': str(h), 'PATH': f'{self.bin}:/usr/bin:/bin', 'LANG': 'C.UTF-8',
                    'TERM': 'xterm-256color'}

    def script(self, name, text):
        (self.bin/name).write_text(text)
        (self.bin/name).chmod(0o755)

    def there(self, links, panes, rc=0):
        (self.home/'there').write_text(''.join(
            f'{t}\tsid\tclaudeAgent\t{p}\t{name}\t/x\n' for t, p, name in links)
            + f'rc {rc}\n' + json.dumps(panes))

    def panes(self, *rows):
        (self.home/'panes').write_text(json.dumps(rows))

    def far(self, *args, rc=0):
        r = subprocess.run([self.bin/'cc-far', *args], env=self.env, text=True, timeout=30,
                           capture_output=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return r.stderr if rc else r.stdout

    def mux(self):
        path = self.home/'mux.log'
        return path.read_text().splitlines() if path.exists() else []

    def test_a_window_a_workspace_with_tabs_in_their_order(self):
        out = self.far()
        self.assertIn('3 opened, 0 open already', out)
        got = [x.split(' -- ')[0] + ' ' + x.rsplit(' ', 1)[1] for x in self.mux()]
        self.assertEqual(got, ['spawn --new-window --workspace pc-shop t:2',
                               'spawn --pane-id 101 t:1',
                               'spawn --new-window --workspace pc-yard t:3'])

    def test_dry_run_opens_nothing(self):
        out = self.far('--dry-run')
        self.assertEqual(out.splitlines(), ['pc-shop\ttwo', 'pc-shop\tone', 'pc-yard\tthree',
                                            '3 to open, 0 open already'])
        self.assertEqual(self.mux(), [])

    def test_the_list_as_it_is_there(self):
        rows = 't:1\tsid\tone\tidle\twork\t/x\t1790000000\n'
        (self.home/'list').write_text(rows)
        self.assertEqual(self.far('list'), rows)
        sent = (self.home/'ssh.log').read_text().splitlines()
        self.assertEqual(len(sent), 1)
        self.assertIn('BatchMode=yes', sent[0])
        self.assertTrue(sent[0].endswith(' box ~/.local/bin/cc-t3 list'), sent[0])
        (self.home/'offline').touch()
        self.assertEqual(self.far('list', rc=1), 'cc-far: ssh: no route\n')

    def test_again_opens_only_what_is_missing(self):
        self.panes(pane(1, 'shop', 1), pane(20, 'pc-shop', 2, 4, '/dev/pts/20'))
        (self.home/'ps').write_text('pts/20 python3 /h/.claude/bin/cc-far show t:2\n'
                                    'pts/21 python3 /h/.claude/bin/cc-far show t:1\n')
        self.assertIn('2 opened, 1 open already', self.far())
        self.assertRegex(self.mux()[0], r'^spawn --pane-id 20 -- .*show t:1$')
        self.assertEqual(self.far('open', 't:2'), '20\n')
        self.assertEqual(len(self.mux()), 2)

    def test_nothing_is_ever_closed(self):
        self.far()
        self.assertTrue(all(x.startswith('spawn ') for x in self.mux()))

    def test_refusals(self):
        self.assertEqual(self.far('open', '-x', rc=2), '')
        self.assertEqual(self.far('open', 'a;b', rc=2), '')
        self.there([], [], rc=1)
        self.assertIn('did not list', self.far(rc=1))
        for line in ('pc -oProxyCommand=x', 'pc', ''):
            (self.home/'.config/wezterm/t3-far').write_text(line)
            self.assertIn('cc-far: ', self.far(rc=1))
        self.assertEqual(self.mux(), [])

    def test_a_lost_connection_comes_back(self):
        pid, fd = pty.fork()
        if not pid:
            os.execve(self.bin/'cc-far', ['cc-far', 'show', 't:1'], self.env)
        seen, end = b'', time.monotonic() + 20
        while time.monotonic() < end:
            if select.select([fd], [], [], 0.2)[0]:
                try:
                    seen += os.read(fd, 4096)
                except OSError:
                    break
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), 0)
        os.close(fd)
        self.assertEqual(seen.count(b'Connection lost'), 2)
        for n in (1, 2, 3):
            self.assertIn(b'UI %d' % n, seen)
        self.assertIn(b'\x1b[?1049l', seen)
        sent = (self.home/'ssh.log').read_text()
        self.assertIn('XDG_CACHE_HOME=~/.cache/cc-far ~/.local/bin/cc-t3-ui t:1', sent)

    def logins(self):
        return (self.home/'ssh.log').read_text().count('-fN')

    def test_one_tab_makes_the_connection_for_all(self):
        (self.home/'apart').touch()
        tabs = [subprocess.Popen([self.bin/'cc-far', 'show', 't:1'], env=self.env,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
                for _ in range(4)]
        self.assertEqual([t.wait(30) for t in tabs], [0] * 4)
        self.assertEqual(self.logins(), 1)

    def test_offline_one_tries_and_all_say_why(self):
        for name in ('apart', 'offline'):
            (self.home/name).touch()
        files = [open(self.home/f'said-{n}', 'w+') for n in range(4)]
        tabs = [subprocess.Popen([self.bin/'cc-far', 'show', 't:1'], env=self.env, text=True,
                                 stdin=subprocess.DEVNULL, stdout=f) for f in files]
        words, began = 'Connection lost (ssh: no route)', time.time()
        end = began + 20
        while time.time() < end and not all(words in Path(f.name).read_text() for f in files):
            time.sleep(.05)
        tried, took = self.logins(), time.time() - began
        for t, f in zip(tabs, files):
            t.terminate()
            t.wait(10)
            f.close()
            self.assertIn(words, Path(f.name).read_text())
        self.assertLessEqual(tried, 4 * (1 + took // 2))  # each tab, again after 2 s
        self.assertIn('cc-far: ssh: no route', self.far(rc=1))

    def test_ssh_takes_the_options(self):
        sys.path.insert(0, str(REPO/'bin'))
        text = (REPO/'bin/cc-far').read_text()
        scope = {}
        exec(text[text.index('SSH = ['):text.index('# What the UI had')], scope)
        r = subprocess.run([*scope['SSH'], '-G', 'box'], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(r.stdout, r'controlpath \S*/\.ssh/far-[0-9a-f]{40}\n')


if __name__ == '__main__':
    unittest.main()
