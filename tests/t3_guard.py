"""Run with python3 tests/t3_guard.py. Scratch HOME, planted registry, fake cc-t3 and mux."""
import json
import os
from pathlib import Path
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
        self.env = dict(HOME=str(self.home), PATH='/usr/bin:/bin:/usr/sbin:/sbin', LANG='en_GB.UTF-8')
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

    def test_a_torn_file_hides_no_other(self):
        pid = self.live()
        put(self.cc/'sessions/1.json', '{"sessionId":"' + self.sid)
        self.session(pid, procStart=lstart(pid))
        self.assertEqual(self.ask()[0], 2)

    def test_registered_once(self):
        text = (REPO/'setup.sh').read_text()
        prog = text.split('jq --arg home "$HOME" \'', 1)[1].split('\n\' "$settings"', 1)[0]
        out = '{}'
        for _ in range(2):
            out = subprocess.run(['jq', '--arg', 'home', str(self.home), prog], input=out,
                                 capture_output=True, text=True, check=True).stdout
            groups = json.loads(out)['hooks']['UserPromptSubmit']
            mine = [h for g in groups for h in g['hooks'] if 'cc-t3-guard' in h['command']]
            self.assertEqual(mine, [dict(
                type='command', command='"$HOME/.claude/hooks/cc-t3-guard.sh"', timeout=5)])


if __name__ == '__main__':
    unittest.main()
