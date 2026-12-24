"""Run with python3 tests/t3_guard.py. Scratch HOME, planted registry, fake cc-t3 and mux."""
import json
import os
import pty
from pathlib import Path
import re
import select
import subprocess
import tempfile
import time
import unittest
import uuid

REPO = Path(__file__).resolve().parents[1]


def put(p, value, mode=None):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(value if isinstance(value, str) else json.dumps(value))
    if mode:
        p.chmod(mode)


def lstart(pid, tz=None):
    env = dict(os.environ, LC_ALL='C', **({'TZ': tz} if tz else {}))
    if Path('/proc/self/stat').exists():
        return Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[19]
    return ' '.join(subprocess.check_output(['ps', '-o', 'lstart=', '-p', str(pid)],
                                            env=env, text=True).split())


class Scratch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.cc = self.home/'.claude'
        self.bin = self.cc/'bin'
        self.bin.mkdir(parents=True)
        self.env = dict(HOME=str(self.home), PATH='/usr/bin:/bin:/usr/sbin:/sbin', LANG='en_GB.UTF-8',
                        TMPDIR=str(self.home))
        self.sid = str(uuid.uuid4())

    def live(self):
        p = subprocess.Popen(['sleep', '60'])
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        return p.pid

    def session(self, pid, sid=None, **fields):
        put(self.cc/f'sessions/{pid}.json', dict(
            pid=pid, sessionId=sid or self.sid, entrypoint='cli', name='green', **fields))


class Guard(Scratch):
    def ask(self, entry='t3-code', payload=None):
        env = dict(self.env, **({'CLAUDE_CODE_ENTRYPOINT': entry} if entry else {}))
        if payload is None:
            payload = json.dumps(dict(session_id=self.sid, prompt='hi "session_id":"x"'))
        r = subprocess.run([REPO/'hooks/cc-t3-guard.sh'], input=payload, env=env,
                           capture_output=True, text=True, timeout=5)
        self.assertEqual(r.stdout, '')
        return r.returncode, r.stderr

    def passes(self, **kw):
        self.assertEqual(self.ask(**kw), (0, ''))

    def test_open_in_a_terminal(self):
        pid = self.live()
        for start in (lstart(pid), lstart(pid, 'UTC')):
            self.session(pid, procStart=start)
            code, why = self.ask()
            self.assertEqual(code, 2)
            self.assertIn('Not sent', why)
            self.assertIn('green', why)

    def test_names_the_tab(self):
        pid = self.live()
        self.session(pid, procStart=lstart(pid))
        tty = subprocess.check_output(['ps', '-o', 'tty=', '-p', str(pid)], text=True).strip()
        panes = [dict(tab_id=t, window_id=1, workspace='main', tty_name=n)
                 for t, n in ((4, '/dev/other'), (9, f'/dev/{tty}'))]
        put(self.bin/'wzcli', "#!/bin/bash\ncat <<'X'\n" + json.dumps(panes) + "\nX\n", 0o755)
        code, why = self.ask()
        self.assertEqual(code, 2)
        if any(c.isdigit() for c in tty):
            self.assertIn('WezTerm, workspace main, tab 2', why)

    def test_other_sessions_are_silent(self):
        pid = self.live()
        self.session(pid, procStart=lstart(pid))
        for entry in ('cli', 'sdk-cli', None):
            self.passes(entry=entry)

    def test_dead_reused_and_own(self):
        self.passes()
        dead = subprocess.Popen(['true'])
        dead.wait()
        self.session(dead.pid, procStart='Tue Dec 22 09:49:00 2026')
        self.passes()
        pid = self.live()
        self.session(pid, procStart='Tue Dec 22 09:49:00 2020')
        self.passes()
        self.session(pid)  # nothing to compare, and a sleep is no claude
        self.passes()
        self.session(pid, procStart=lstart(pid), sid=str(uuid.uuid4()), formerSid=self.sid)
        self.passes()
        put(self.cc/f'sessions/{pid}.json', dict(pid=pid, sessionId=self.sid,
            entrypoint='t3-code', procStart=lstart(pid)))
        self.passes()

    def test_broken_input(self):
        pid = self.live()
        self.session(pid, procStart=lstart(pid))
        for payload in ('', 'not json', '{}', '{"session_id":7}'):
            self.passes(payload=payload)
        put(self.cc/f'sessions/{pid}.json', '{"sessionId":"' + self.sid)
        self.passes()

    def test_ends_t3s_own_process_once_idle(self):
        self.session(term := self.live(), procStart=lstart(term))
        t3 = subprocess.Popen(['sleep', '60'])
        self.addCleanup(t3.wait)
        self.addCleanup(t3.kill)
        own = dict(procStart=lstart(t3.pid))
        put(self.cc/f'sessions/{t3.pid}.json', dict(
            own, pid=t3.pid, sessionId=self.sid, entrypoint='t3-code', status='busy'))
        self.assertEqual(self.ask()[0], 2)
        with self.assertRaises(subprocess.TimeoutExpired):
            t3.wait(2)
        put(self.cc/f'sessions/{t3.pid}.json', dict(
            own, pid=t3.pid, sessionId=self.sid, entrypoint='t3-code', status='idle'))
        self.assertEqual(t3.wait(5), -15)
        os.kill(term, 0)

    def test_a_torn_file_hides_no_other(self):
        pid = self.live()
        put(self.cc/'sessions/1.json', '{"sessionId":"' + self.sid)
        self.session(pid, procStart=lstart(pid))
        self.assertEqual(self.ask()[0], 2)

    def test_registered_once(self):
        text = (REPO/'setup.sh').read_text()
        prog = text.split('jq --arg home "$HOME" --arg os "$(uname)" \'', 1)[1].split(
            '\n\' "$settings"', 1)[0]
        for system, guards in (('Linux', 0), ('Darwin', 1)):
            out = '{}'
            for _ in range(2):
                out = subprocess.run(['jq', '--arg', 'home', str(self.home), '--arg', 'os', system,
                                      prog], input=out, capture_output=True, text=True,
                                     check=True).stdout
                groups = json.loads(out)['hooks']['UserPromptSubmit']
                mine = [h for g in groups for h in g['hooks'] if 'cc-t3-guard' in h['command']]
                self.assertEqual(mine, [dict(
                    type='command', command='"$HOME/.claude/hooks/cc-t3-guard.sh"', timeout=5)])
                self.assertEqual(out.count('cc-pkill-guard'), guards)


class Board(Scratch):
    """Pane 5 holds one session; the rest is what cc-t3 says."""

    def setUp(self):
        super().setUp()
        for name in ('cc-board', 'cc-colour'):
            (self.bin/name).symlink_to(REPO/'bin'/name)
        self.proj = self.home/'proj'
        self.proj.mkdir()
        put(self.home/'panes', [dict(pane_id=5, workspace='main', tab_id=1, window_id=1, title='zsh',
            cwd=self.proj.as_uri() + '/', size=dict(rows=40, cols=160))])
        put(self.bin/'wzcli', """#!/bin/bash
case $1 in list) cat "$HOME/panes" ;; get-text) ;; *) echo "$@" >>"$HOME/actions" ;; esac
""", 0o755)
        self.roster = [['main', '1', '1', '5', 'in-pane', 'idle', '', '60', '1', 'proj', 'In pane', self.sid]]
        put(self.cc/'wezterm-sessions/5', self.sid + '\n')
        put(self.bin/'cc-fleet', '#!/bin/bash\ncat "$HOME/roster"\n', 0o755)
        self.threads = []

    def thread(self, name, state='idle', age=60, sid=None, cwd=None):
        row = [f'mcp:{name}', sid or str(uuid.uuid4()), name, state, 'work',
               str(cwd or self.proj), str(int(time.time()) - age)]
        self.threads.append(row)
        return row

    def write(self, rc=0, opens='echo 9'):
        put(self.home/'roster', ''.join('\t'.join(r) + '\n' for r in self.roster))
        put(self.home/'threads', ''.join('\t'.join(r) + '\n' for r in self.threads))
        put(self.home/'.t3/userdata/server-runtime.json', '{}')
        put(self.bin/'cc-t3', f"""#!/bin/bash
echo "$@" >>"$HOME/calls"
case $1 in
list) cat "$HOME/threads"; (({rc})) && echo "cc-t3: says why" >&2; exit {rc} ;;
open) {opens} ;;
esac
""", 0o755)

    def board(self, *args, size='40x160'):
        r = subprocess.run([self.bin/'cc-board', *args], env=dict(self.env, CC_BOARD_SIZE=size),
                           capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
        self.err = r.stderr
        return re.sub(r'\x1b\[[0-9;?]*[A-Za-z]', '', r.stdout)

    def test_rows(self):
        self.thread('released')
        self.thread('older', age=4*86400)
        self.thread('older-busy', 'busy', age=4*86400)
        self.thread('open-in-pane', sid=self.sid)
        live = self.thread('live-idle')
        self.roster.append(['-', '-', '-', '-', 'live-idle', 'idle', '', '-1', '0', 'proj', 'Live idle', live[1]])
        self.write()
        for view in ('--rows', '--grid'):
            out = self.board('--once', '--all', view)
            self.assertEqual(self.err, '')
            self.assertIn('4 chats', out)
            self.assertIn('T3 · released', out)
            self.assertIn('T3 · older-busy', out)
            self.assertIn('T3 · Live idle', out)
            self.assertNotIn('open-in-pane', out)
            self.assertNotRegex(out, r'older +\d')
            for size in ('14x30', '24x44', '40x96', '24x180'):
                lines = self.board('--once', '--all', view, size=size).rstrip('\n').split('\n')
                h, w = map(int, size.split('x'))
                self.assertLessEqual(len(lines), h)
                self.assertLessEqual(max(map(len, lines)), w)
        self.assertNotIn('T3', self.board('--tsv', '--all'))

    def test_workspace_by_folder(self):
        self.thread('here')
        self.thread('below', cwd=self.proj/'sub')
        self.thread('elsewhere', cwd=self.home/'project-two')
        self.thread('at-home', cwd=self.home)
        self.write()
        out = self.board('--once', 'main')
        self.assertIn('T3 · here', out)
        self.assertIn('T3 · below', out)
        self.assertNotIn('elsewhere', out)
        self.assertNotIn('at-home', out)

    def test_nothing_without_t3(self):
        self.thread('gone')
        self.write()
        (self.home/'.t3/userdata/server-runtime.json').unlink()
        plain = self.board('--once', '--all')
        self.assertFalse((self.home/'calls').exists())
        self.write(rc=6)
        self.assertEqual(self.board('--once', '--all'), plain)
        self.assertEqual(self.err, '')
        self.write(rc=1)
        self.assertEqual(self.board('--once', '--all'), plain)
        self.assertIn('says why', self.err)

    def drive(self, steps):
        """steps: (text to wait for, keys to send then). Returns everything drawn."""
        pid, fd = pty.fork()
        if not pid:
            try:
                os.execve(self.bin/'cc-board', ['cc-board', '--all', '--rows'],
                          dict(self.env, CC_BOARD_SIZE='30x120', TERM='xterm-256color'))
            finally:
                os._exit(1)
        seen = ''
        try:
            for want, keys in steps:
                part, end = '', time.time() + 8
                while want not in part:
                    self.assertLess(time.time(), end, f'no {want!r} in {part[-1500:]!r}')
                    if select.select([fd], [], [], 0.2)[0]:
                        part += re.sub(r'\x1b\[[0-9;?]*[A-Za-z]', '', os.read(fd, 65536).decode(errors='replace'))
                seen += part
                os.write(fd, keys)
        finally:
            os.kill(pid, 9)  # the board's TERM trap cleans up and carries on
            os.close(fd)  # first: macOS holds a dead child until its output is read
            os.waitpid(pid, 0)
        return seen

    def test_enter_shows_the_refusal(self):
        self.thread('chatty')
        self.write(opens='echo "cc-t3: T3 is mid-turn on chatty" >&2; exit 4')
        self.drive([('T3 · chatty', b'G'), ('T3 thread, enter opens it', b'm'),
                    ('no pane to move', b'\r'), ('T3 is mid-turn on chatty', b'q')])
        self.assertIn('open mcp:chatty --synced --new-tab', (self.home/'calls').read_text())
        self.assertFalse((self.home/'actions').exists())

    def test_enter_opens_and_jumps(self):
        self.thread('first', age=30)
        self.thread('second', age=90)
        self.write()
        self.drive([('T3 · second', b'G'), ('second · ', b'\r'), ('opening second', b''),
                    ('enter jump', b'')])
        self.assertIn('open mcp:second --synced --new-tab', (self.home/'calls').read_text())
        self.assertEqual((self.home/'actions').read_text(), 'activate-pane --pane-id 9\n')


class Pace(Scratch):
    """The default account is work; its statusLine figures are 20 min old, at 10%."""

    def setUp(self):
        super().setUp()
        self.now = int(time.time())
        self.week = self.now + 3*86400
        (self.bin/'cc-account').symlink_to(REPO/'bin/cc-account')
        put(self.cc/'accounts', 'work ~/.claude me@work.example *\n')
        put(self.cc/'account-limits', '')
        put(self.home/'.t3/userdata/server-runtime.json', dict(pid=self.live()))
        self.cache(1200)

    def cache(self, age):
        put(self.cc/'cache/rate-limits',
            f'{self.now - age}\t10\t{self.now + 7200}\t20\t{self.week}\t-\n')

    def account(self, email='Me@work.example', used=40.6, age=60, week=None, driver='claudeAgent'):
        def iso(t):
            return time.strftime('%Y-%m-%dT%H:%M:%S.123Z', time.gmtime(t))
        return dict(driver=driver, email=email, limits=dict(checkedAt=iso(self.now - age), windows=[
            dict(id='five_hour', usedPercent=used, resetsAt=iso(self.now + 7200)),
            dict(id='seven_day', usedPercent=50, resetsAt=iso(week or self.week))]))

    def pace(self, *accounts):
        put(self.home/'.local/bin/t3', "#!/bin/bash\necho \"$@\" >>\"$HOME/calls\"\ncat <<'X'\n"
            + json.dumps(dict(accounts=accounts)) + '\nX\n', 0o755)
        r = subprocess.run([REPO/'bin/cc-pace', self.home, '-v'], env=self.env,
                           capture_output=True, text=True, timeout=10)
        self.assertEqual(r.stderr, '')
        return r.stdout

    def test_each_account_against_its_own_window(self):
        put(self.cc/'accounts', 'work ~/.claude me@work.example *\nhome ~/.claude-home h@h.example\n')
        put(self.cc/'account-limits', 'work * 5h 90\n')
        # 60% of the window is gone
        def line(work, home, *args, left=7200):
            for name, used in (('', work), ('-home', home)):
                put(self.cc/f'cache/rate-limits{name}',
                    f'{self.now}\t{used}\t{self.now + left}\t20\t{self.week}\t-\n')
            r = subprocess.run([REPO/'bin/cc-pace', self.home, *args], env=self.env,
                               capture_output=True, text=True, timeout=10)
            self.assertEqual(r.stderr, '')
            return r.stdout
        self.assertEqual(line(78, 80), '')
        self.assertIn('home 80/100%, target 80, on target', line(78, 80, '-v'))
        out = line(82, 18)
        self.assertIn('work 82/90%, target 80, over: start nothing new', out)
        self.assertIn('home 18/100%, target 80, under: room for 62', out)
        out = line(90, 88, left=3600)
        self.assertIn('work 90/90%, target 90, spent', out)
        self.assertIn('home 88/100%, target 100, under: room for 12', out)
        self.assertIn('target 20, under: room for 20 (not started', line(50, 50, left=-60))

    def test_newer_t3_figures(self):
        out = self.pace(self.account())
        self.assertIn('work 40/100%', out)
        self.assertIn('by T3', out)
        self.assertEqual((self.home/'calls').read_text(), 'usage limits\n')

    def test_left_as_it_is(self):
        other = self.week + 86400
        for why, accounts in dict(
            unknown=[self.account('someone@else.example')], codex=[self.account(driver='codex')],
            older=[self.account(age=1800)], another_plan=[self.account(week=other)],
            two_plans=[self.account(), self.account(week=other)], none=[],
            no_email=[self.account(None)], no_window=[dict(self.account(), limits=dict(
                checkedAt=None, windows=[]))]).items():
            with self.subTest(why):
                out = self.pace(*accounts)
                self.assertIn('work 10/100%', out)
                self.assertNotIn('T3', out)

    def test_t3_not_asked(self):
        self.cache(60)
        self.assertIn('work 10/100%', self.pace(self.account()))
        self.cache(1200)
        dead = subprocess.Popen(['true'])
        dead.wait()
        put(self.home/'.t3/userdata/server-runtime.json', dict(pid=dead.pid))
        self.assertIn('work 10/100%', self.pace(self.account()))
        (self.home/'.t3/userdata/server-runtime.json').unlink()
        self.assertIn('work 10/100%', self.pace(self.account()))
        self.assertFalse((self.home/'calls').exists())


if __name__ == '__main__':
    unittest.main()
