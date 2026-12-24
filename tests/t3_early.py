"""Keys typed while a window restarts, at the moments that are hard to hit.
python3 -B tests/t3_early.py [Class.test]"""
import os
import signal
import sys
import termios
import time
import unittest
from pathlib import Path

from t3_server import REPO, Case, Terminal, enter, wait_until


class Gap(Case):
    def setUp(self):
        super().setUp()
        # A test before this one may have had T3 down
        self.assertTrue(self.server.client.link_up.wait(20))

    def gap(self, u):
        """One version has gone and the next has not taken the terminal yet"""
        def there():
            u.pump(0)
            mode = termios.tcgetattr(u.fd)[3]
            return not mode & termios.ECHO and termios.tcgetattr(u.fd)[1] & termios.OPOST
        self.assertTrue(wait_until(there, 20, .001))

    def begin(self, name, **kw):
        t = self.server.start('hello', name)
        u = self.ui(t.id, size=(30, 100), **kw)
        u.until('Echo: hello')
        self.assertTrue(wait_until(lambda: not t.active()))
        return t, u

    def restart(self, name):
        t, u = self.begin(name)
        u.send('/restart\r')
        self.gap(u)
        return t, u

    def last(self, t, u, runs=2):
        self.assertTrue(wait_until(lambda: u.pump(.02) or len(t.runs) == runs and not t.active(), 15),
                        u.screen.text())
        return self.server.prompts(t.sid())[-1]

    def test_ctrl_c(self):
        t, u = self.restart('Break')
        u.send('\x03')
        time.sleep(.3)
        u.send('goes on\r')
        self.assertEqual(self.last(t, u), 'goes on')

    def test_ctrl_s(self):
        t, u = self.restart('Aside')
        u.send('one\x13two\r')
        self.assertEqual(self.last(t, u), 'two')

    def test_a_long_paste(self):
        t, u = self.begin('Paste')
        text = '\n'.join(f'row {n} of the paste' for n in range(1500))
        u.send('/restart\r')
        self.gap(u)
        u.send('\x1b[200~' + text[:9000])
        u.pump(1.5)
        u.send(text[9000:] + '\x1b[201~')
        u.pump(1)
        u.send('\r')
        self.assertEqual(self.last(t, u), text)

    def test_a_paste_that_begins_before(self):
        t, u = self.begin('Early paste')
        text = '\n'.join(f'row {n} of the paste' for n in range(1500))
        u.send('/restart\r\x1b[200~' + text[:9000])
        u.pump(3)
        u.send(text[9000:] + '\x1b[201~')
        u.pump(3)
        u.send('\r')
        self.assertEqual(self.last(t, u), text)

    def shell(self, name, *command):
        t = self.server.start('hello', name)
        self.assertTrue(wait_until(lambda: t.runs and not t.active()))
        u = Terminal(size=(30, 100), command=['bash', '--norc', '--noprofile', '+m', '-i'])
        self.addCleanup(lambda: u.code is None and u.fd is not None and u.close(signal.SIGKILL))
        u.pump(.5)
        u.send(' '.join(command).replace('ID', t.id) + '\r')
        u.until('Echo: hello')
        return t, u

    def after(self, u, mark):
        """What a shell does with it, and the terminal it gets back. The window's screen does
        not know a shell's output, so by files"""
        wait_until(lambda: u.pump(.02) or mark.exists(), 4)
        ran = mark.exists()
        now = self.server.repo/'stty-now'
        u.send(f'\x15stty -a >{now}\r')
        self.assertTrue(wait_until(lambda: u.pump(.02) or now.exists() and now.stat().st_size, 5),
                        'the shell does not answer')
        said = now.read_text().replace('\n', ' ')
        for word in (' icrnl', ' isig', ' ixon', ' opost'):
            self.assertIn(word, said)
        self.assertFalse(ran, 'the shell ran what was typed for the agent')

    def test_t3_goes_down_in_it(self):
        t, u = self.shell('Down', f'bash {REPO}/bin/cc-t3-ui ID')
        pid = self.window(t)
        u.send('/restart\r')
        self.gap(u)
        os.kill(pid, signal.SIGSTOP)
        self.server.down()
        self.addCleanup(self.server.up)
        mark = self.server.repo/'ran-1'
        u.send(f'touch {mark}\r')
        os.kill(pid, signal.SIGCONT)
        u.pump(3)
        u.send('\x03')
        self.after(u, mark)

    def test_t3_comes_back(self):
        t, u = self.begin('Back')
        u.send('/restart\r')
        self.gap(u)
        os.kill(u.pid, signal.SIGSTOP)
        self.server.down()
        u.send('typed while down\r')
        os.kill(u.pid, signal.SIGCONT)
        u.pump(3)
        u.send('and more')
        self.server.up()
        u.until(lambda s: 'and more' in s and 'Restarting' not in s, 25)
        self.assertIn('typed while down', '\n'.join([u.screen.text(), *self.server.prompts(t.sid())]))

    def window(self, t):
        for p in os.listdir('/proc'):
            if p.isdigit():
                try:
                    line = Path(f'/proc/{p}/cmdline').read_text()
                except OSError:
                    continue
                if 't3_ui.py' in line and t.id in line and 'python' in line:
                    return int(p)

    def test_a_replace_that_fails(self):
        code = self.server.repo/'fails.py'
        code.write_text(f'''
import os, sys, time
sys.path.insert(0, {str(REPO/'fleet')!r})
import t3_ui
def no(*a):
    time.sleep(2)
    raise OSError('no such thing')
os.execv = no
sys.argv[0] = {str(REPO/'fleet/t3_ui.py')!r}
t3_ui.main()
''')
        t, u = self.shell('Fails', f'{sys.executable} -B {code} ID')
        u.send('/restart\r')
        self.gap(u)
        mark = self.server.repo/'ran-2'
        u.send(f'touch {mark}\r')
        u.pump(3)
        self.after(u, mark)


if __name__ == '__main__':
    enter()
    unittest.main()
