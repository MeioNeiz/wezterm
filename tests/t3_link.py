"""A pane that shows a T3 thread, as the fleet sees it. python3 -B tests/t3_link.py [Class]

Disk, Safe: planted links from stand-ins for cc-t3-ui, in a fake mux. Lua: the save and restore of
wezterm.lua. Live: cc-t3-ui itself on the isolated T3 of t3_server.py."""
import json
import os
import pty
import signal
import subprocess
import sys
import time
import unittest
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO/'tests'), str(REPO/'fleet')]
import fleet  # noqa: E402
from fleet import put  # noqa: E402

UI = '''
import json, os, sys, threading, types
sys.path.insert(0, sys.argv[1])
if os.environ.get('OWN_TTY') != 'no': os.environ['SSH_TTY'] = os.ttyname(0)
import t3_link
up = threading.Event(); up.set()
client = types.SimpleNamespace(link_up=up, base=os.environ['HOME'] + '/.t3')
p = t3_link.Pane(client, want=sys.argv[2] if len(sys.argv) > 2 else None)
print('ready', flush=True)
for line in sys.stdin:
    r = json.loads(line)
    if 'up' in r: (up.set if r['up'] else up.clear)()
    t = types.SimpleNamespace(loaded=True, ended=None, id=r['thread'], sid=lambda: r['sid'],
        driver=lambda: r['driver'], state=lambda: r['state'], ran=lambda: r['ran'],
        thread=dict(title=r['title'], worktreePath=r['cwd'], projectId='p'))
    p.show(t if r['thread'] else None)
    if r.get('leave'): p.close(); break
    p.wake.set()
print('left', flush=True)
sys.stdin.readline()
'''


def until(test, seconds=6):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(.03)
    return False


class Stand:
    """cc-t3-ui's part: a process with a terminal of its own and a t3_link.Pane"""

    def __init__(self, case, pane, thread=None, want=None, own=True, **env):
        self.case, self.pane = case, pane
        self.path = case.f.cc/f'fleet/t3-panes/{pane}.json'
        self.pid, self.fd = pty.fork()
        if not self.pid:
            os.execve('/usr/bin/python3', ['python3', '-B', '-c', UI, str(REPO/'fleet'),
                                           *([want] if want else [])],
                      {**case.f.env, 'WEZTERM_PANE': str(pane), 'OWN_TTY': 'yes' if own else 'no',
                       **env})
        case.addCleanup(self.kill)
        seen = b''
        while b'ready' not in seen:
            seen += os.read(self.fd, 4096)
        self.now = dict(thread=thread, sid=None, driver='claudeAgent', state='idle',
                        ran=int(time.time()), title='Fix the Board', cwd=str(case.f.home))

    def show(self, wait=True, **change):
        self.now.update(change)
        os.write(self.fd, (json.dumps(self.now) + '\n').encode())
        state = 'unknown' if not self.now.get('up', True) else None

        def there():
            r = self.link()
            return r and r['thread'] == self.now['thread'] and r['sid'] == self.now['sid'] and (
                state is None or r['state'] == state) and r['name'] == self.now['title']
        if wait:
            self.case.assertTrue(until(there), self.link())
        return self

    def link(self):
        try:
            return json.loads(self.path.read_text())
        except (OSError, ValueError):
            return None

    def edit(self, **change):
        put(self.path, {**self.link(), **change})

    def kill(self, sig=signal.SIGKILL):
        if self.pid:
            os.kill(self.pid, sig)
            os.waitpid(self.pid, 0)
            os.close(self.fd)
            self.pid = None


class Base(unittest.TestCase):
    def setUp(self):
        self.f = fleet.Fleet()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        self.sid, self.thread = str(uuid.uuid4()), 'mcp:' + str(uuid.uuid4())
        put(self.f.cc/'projects/test'/f'{self.sid}.jsonl',
            '{"type":"user","message":{"content":"look at the board"}}\n')

    def ui(self, pane=13, **kw):
        return Stand(self, pane, self.thread, **kw).show(sid=self.sid)

    def cmd(self, *a, **kw):
        return self.f.cmd(*a, **kw)

    def wz(self, *a, **kw):
        return self.f.cmd(REPO/'bin/wz', *a, **kw)

    def row(self, target='fix-the-board'):
        return self.cmd('cc-roster', '--row', target).rstrip('\n').split('\t')

    def digest(self):
        self.cmd('cc-roster', '--digest')
        rows = [x.split('\t') for x in (self.f.cc/'cache/fleet-digest').read_text().splitlines()]
        return {r[0]: r for r in rows if r[0].isdigit()}

    def t3_claude(self, status='busy', name='A name of its own'):
        """T3's own Claude: registered, no terminal"""
        p = subprocess.Popen(['/usr/bin/python3', '-c', 'import ctypes,time;'
                              'ctypes.CDLL(None).prctl(15,b"claude",0,0,0);time.sleep(60)'],
                             start_new_session=True)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        time.sleep(.3)
        put(self.f.cc/'sessions'/f'{p.pid}.json', dict(
            pid=p.pid, sessionId=self.sid, name=name, status=status, entrypoint='t3-code',
            statusUpdatedAt=int(time.time()*1000), startedAt=1234, cwd=str(self.f.home)))
        return p


class Disk(Base):
    def test_found_by_name_session_and_pane(self):
        self.ui()
        for target in ('fix-the-board', 'Fix the Board', self.sid, '13'):
            r = self.row(target)
            self.assertEqual((r[0], r[1], r[2], r[4], r[5]),
                             (self.sid, 'fix-the-board', 'idle', '13', str(self.f.home)))
        self.assertEqual(self.cmd('cc-roster', '--t3', 'fix-the-board').strip(), self.thread)
        self.cmd('cc-roster', '--t3', 'green', fail=True)
        self.assertIn('fix-the-board', self.cmd('cc-peers', '--tsv'))
        self.assertIn('fix-the-board\tidle', self.cmd('cc-fleet', '--fresh', '--tsv'))
        self.assertIn('fix-the-board\tidle', self.cmd('cc-board', '--tsv', '--all'))
        self.assertEqual(self.digest()['13'][5:], ['t3', 'fix-the-board', str(self.f.home), self.thread])

    def test_whose_state_counts(self):
        u = self.ui().show(state='working')
        self.assertTrue(until(lambda: u.link()['state'] == 'busy'))
        self.assertEqual(self.row()[2], 'busy')
        p = self.t3_claude('idle')
        self.assertEqual(self.row()[2:5], ['idle', '', '13'], 'the registry wins while it lives')
        self.assertEqual(self.row('a-name-of-its-own')[0], self.sid)
        p.kill()
        p.wait()
        u.show(state='asking')
        self.assertTrue(until(lambda: self.row()[2] == 'waiting'))
        u.show(state='idle')
        self.assertTrue(until(lambda: self.row()[2] == 'idle'), 'listed after T3 let it go')

    def test_unknown_when_t3_or_the_ui_has_gone_quiet(self):
        u = self.ui().show(up=False)
        self.assertEqual(self.row()[2], 'unknown')
        u.show(up=True)
        self.assertTrue(until(lambda: self.row()[2] == 'idle'))
        os.kill(u.pid, signal.SIGSTOP)
        u.edit(at=int((time.time() - 300) * 1000))
        self.assertEqual(self.row()[2], 'unknown')
        os.kill(u.pid, signal.SIGCONT)

    def test_two_panes_one_thread(self):
        a = self.ui(13)
        b = self.ui(14)
        for _ in range(3):
            self.assertEqual(self.row()[4], '13')
        self.assertEqual([self.digest()[p][1] for p in ('13', '14')], [self.sid] * 2)
        a.show(leave=True, wait=False)
        self.assertTrue(until(lambda: not a.path.exists()))
        self.assertEqual(self.row()[4], '14')
        b.kill()
        self.cmd('cc-roster', '--row', 'fix-the-board', fail=True)

    def test_switching_and_leaving(self):
        u = self.ui()
        other = str(uuid.uuid4())
        u.show(thread='mcp:other', sid=other, title='Another')
        self.assertEqual(self.row('another')[0], other)
        self.cmd('cc-roster', '--row', 'fix-the-board', fail=True)
        u.show(thread=None, wait=False)
        self.assertTrue(until(lambda: not u.path.exists()))
        self.assertNotIn('13', self.digest())

    def test_the_pane_takes_its_sessions_colour(self):
        painted = self.f.cc/'cache/cc-tint-painted/13'

        def colour():
            return painted.exists() and painted.read_text().split('\t')[0]
        u = self.ui()
        self.assertTrue(until(lambda: colour() == self.sid))
        other = str(uuid.uuid4())
        u.show(thread='mcp:other', sid=other, title='Another')
        self.assertTrue(until(lambda: colour() == other))

    def test_a_dead_ui_and_a_reused_pane(self):
        u = self.ui()
        u.kill()
        self.assertTrue(u.path.exists())
        self.cmd('cc-roster', '--row', '13', fail=True)
        self.f.add_claude(13, 'newcomer')
        self.assertEqual(self.row('13')[1], 'newcomer')
        Stand(self, 14)
        self.assertTrue(until(lambda: not u.path.exists()), 'the next UI clears it away')

    def test_a_ui_that_outlived_its_pane(self):
        """Same pid, same start, no terminal: what a hung-up pseudo-terminal leaves"""
        self.ui().kill()
        path = self.f.cc/'fleet/t3-panes/13.json'
        code = ("import os,sys,time;sys.path.insert(0,sys.argv[1]);import codex_fleet as c;"
                "print(c.process(os.getpid())['start'],flush=True);time.sleep(60)")
        p = subprocess.Popen(['python3', '-B', '-c', code, str(REPO/'fleet')], text=True,
                             env=self.f.env, stdout=subprocess.PIPE, start_new_session=True)
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        put(path, {**json.loads(path.read_text()), 'pid': p.pid,
                   'start': p.stdout.readline().strip(), 'at': int(time.time() * 1000)})
        self.cmd('cc-roster', '--row', '13', fail=True)

    def test_a_ui_run_inside_an_agents_pane_claims_nothing(self):
        """Its WEZTERM_PANE is the agent's, its terminal its own"""
        for env in (dict(SSH_TTY='/dev/pts/9999'), {}):
            u = Stand(self, 12, self.thread, own=False, **env)
            u.show(sid=self.sid, wait=False)
            time.sleep(1.2)
            self.assertFalse(u.path.exists(), env)
            u.kill()
        self.assertEqual(self.row('12')[1], 'green')

    def test_a_terminal_on_the_same_session_keeps_the_row(self):
        native = self.f.add_claude(12, 'holder')
        u = Stand(self, 13, self.thread).show(sid=native)
        self.assertEqual((self.row('holder')[4], self.row(native)[4]), ('12', '12'))
        self.assertEqual(self.digest()['13'][5], 't3')
        u.kill()

    def test_no_session_yet(self):
        Stand(self, 13, self.thread).show(sid=None)
        self.assertNotIn('fix-the-board', self.cmd('cc-roster'))
        self.assertEqual(self.digest()['13'][8], self.thread)

    def test_waiting_for_t3_after_a_restart(self):
        self.ui().kill()
        Stand(self, 14, want=self.thread)
        self.assertTrue(until(lambda: (self.f.cc/'fleet/t3-panes/14.json').exists()))
        self.assertEqual(self.row()[2:5], ['unknown', '', '14'])

    def test_codex_thread(self):
        self.ui().show(driver='codex', state='working')
        self.assertTrue(until(lambda: self.row()[2] == 'busy'))
        self.assertEqual(self.cmd('cc-roster', '--provider', 'fix-the-board').strip(), 'codex')
        put(self.f.cc/f'fleet/t3-threads/{self.sid}.json', dict(
            thread=self.thread, sid=self.sid, driver='codex', name='x', cwd='/'))
        for flag in ([], ['--native']):  # T3 does not run here
            self.cmd('cc-handover', 'fix-the-board', '--new', '--no-note', *flag, fail=True)
            self.assertIn('goes to another T3 thread only', self.f.last_err)
        self.assertFalse(self.f.log())


class Safe(Base):
    """Nothing trips over the link, types into the pane or starts a second writer"""

    def test_the_link_is_no_terminal(self):
        import t3_safety
        self.ui()
        self.assertIsNone(t3_safety.holder(self.sid, self.f.home))
        t3_safety.check(self.sid, 'claudeAgent', 'completed', time.time(), self.f.home)
        guard = subprocess.run([REPO/'hooks/cc-t3-guard.sh'], text=True, capture_output=True,
                               input=json.dumps(dict(session_id=self.sid, prompt='x')),
                               env={**self.f.env, 'CLAUDE_CODE_ENTRYPOINT': 't3-code'}, timeout=10)
        self.assertEqual((guard.returncode, guard.stderr), (0, ''))

    def test_nothing_is_typed_into_it(self):
        u = self.ui()
        self.wz('key', 'fix-the-board', 'enter', fail=True)
        self.wz('key', '--force', 'fix-the-board', 'enter', fail=True)
        self.assertIn("Jacob's draft", self.f.last_err)
        for flag in ('--paste', '--idle'):
            self.wz('send', flag, 'fix-the-board', 'hello', fail=True)
        for mode in ('message', 'force'):
            self.cmd('cc-codex', 'send', '13', self.sid, mode, 'submit', 'hello', fail=True)
        for mode in ('message', 'to', 'key', 'submit', 'compose'):
            self.cmd('cc-codex', 'guard', '13', self.sid, mode, fail=True)
        self.cmd('ccx', '--give-name', '13', self.sid, 'fix-the-board', fail=True)
        # T3 is not running here: refused, and still nothing typed
        self.wz('send', 'fix-the-board', 'hello', fail=True)
        self.assertIn('T3 Code is not running', self.f.last_err)
        self.cmd('cc-handover', 'green', '--to', 'fix-the-board', fail=True)
        self.assertFalse(self.f.log())
        self.cmd('cc-codex', 'guard', '13', self.sid, 'close', fail=True)
        self.cmd('cc-codex', 'guard', '13', self.sid, 'source')
        u.show(state='working')
        self.assertTrue(until(lambda: self.row()[2] == 'busy'))
        self.cmd('cc-codex', 'guard', '13', self.sid, 'source', fail=True)

    def test_never_resumed_natively(self):
        u = self.ui()
        args = ('cc-spawn', '--resume', self.sid, '--cwd', self.f.home, '--dry-run')
        for extra in ((), ('--cache-checked',)):
            self.cmd(*args, *extra, fail=True)
            self.assertIn('T3 thread in pane 13', self.f.last_err)
        self.cmd('cc-account', 'switch', 'fix-the-board', '--to', 'x', fail=True)
        self.assertIn('T3 thread', self.f.last_err)
        u.kill()
        self.cmd(*args, fail=True)
        self.assertIn(f'cc-t3-ui {self.thread}', self.f.last_err)
        self.cmd(*args, '--cache-checked')
        self.assertFalse(self.f.log())

    def test_never_resumed_when_no_ui_ever_showed_it(self):
        args = ('cc-spawn', '--resume', self.sid, '--cwd', self.f.home, '--dry-run')
        log = self.f.cc/'projects/test'/f'{self.sid}.jsonl'
        put(log, '{"type":"user","entrypoint":"cli"}\n{"type":"user","entrypoint":"t3-code"}\n')
        self.cmd(*args, fail=True)
        self.assertIn('T3 owns this conversation', self.f.last_err)
        # Taken out of T3 since, so it is a terminal's
        put(log, '{"type":"user","entrypoint":"t3-code"}\n{"type":"user","entrypoint":"cli"}\n')
        self.assertIn('--resume', self.cmd(*args))

    def test_cc_restore(self):
        u = self.ui()
        self.cmd('cc-restore', '--run', '100', '--save', '13=test', '12=test')
        row = next(r for r in (self.f.cc/'fleet/restore/100.tsv').read_text().splitlines()
                   if r.startswith(self.sid)).split('\t')
        self.assertEqual(row[2], 't3=' + self.thread)
        self.assertIn('skipped, live', self.cmd('cc-restore', 'resume', '--run', '100', '--all'))
        u.kill()
        self.assertIn('fix-the-board | T3 thread | T3', self.cmd('cc-restore', '--run', '100'))
        path = self.f.cc/'fleet/restore/100.tsv'
        for cold in (row[6], '1'):
            put(path, path.read_text().replace(row[6], cold))
            out = self.cmd('cc-restore', 'resume', '--run', '100', 'fix-the-board', '--dry-run')
            self.assertIn(f'cc-t3-ui {self.thread}', out)
            self.assertNotIn('claude', out.replace(str(self.f.cc), ''))

    def test_the_account_is_the_one_t3_says(self):
        self.ui()
        fake = self.f.bin/'cc-t3'
        fake.unlink(missing_ok=True)

        def says(account):
            put(fake, f'#!/bin/sh\nprintf "%s\\t" {self.thread} {self.sid} fix-the-board idle {account}\n')
            fake.chmod(0o755)
        says('work')
        self.assertEqual(self.cmd('cc-account', 'of', 'fix-the-board').strip(), 'work')
        # T3 is not there: no answer, rather than the UI process's own
        put(fake, '#!/bin/sh\nexit 6\n')
        self.cmd('cc-account', 'of', 'fix-the-board', fail=True)
        self.assertIn('does not say', self.f.last_err)

    def test_spawn_the_ui(self):
        self.cmd('cc-spawn', '--t3-ui', self.thread, '--cwd', self.f.home, '--right', '--squeeze')
        log = self.f.log()
        self.assertIn(f'cc-t3-ui {self.thread}', log)
        self.assertNotIn('--resume', log)
        for bad in (('--name', 'x'), ('--resume', self.sid), ('--codex',), ('a prompt',)):
            self.cmd('cc-spawn', '--t3-ui', self.thread, *bad, fail=True)

    def test_handover_of_a_claude_thread(self):
        self.ui()
        out = self.cmd('cc-handover', 'fix-the-board')
        self.assertIn(f'cc-t3-ui {self.thread}', out)
        self.assertNotIn('claude --resume', out)
        out = self.cmd('cc-handover', 'fix-the-board', '--new', '--no-note', '--claude', '--dry-run')
        self.assertIn('--name fix-the-board-next', out)

    def test_ccx_closes_the_pane_once_handed_over(self):
        self.ui()
        put(self.f.cc/'wezterm-sessions/13', str(uuid.uuid4()) + '\n')
        put(self.f.cc/'fleet/gathered/12', f'13\t{self.sid}\tfix-the-board\t{int(time.time())}\n')
        put(self.f.cc/'fleet/gathered/12.receiver', self.f.claude)
        put(self.f.cc/'fleet/gathered/12.confirmed', self.f.claude)
        left = ('import sys; sys.path.insert(0, sys.argv[1]); import agent_mail as m\n'
                'who = lambda kind, i: dict(kind=kind, id=i, name=i, host=m.host())\n'
                'm.put(dict(v=1, id=sys.argv[2], at=1, to=who("claude", sys.argv[3]), reply_to=None,\n'
                '           text="left for you", **{"from": who("user", "user")}))')
        subprocess.run([sys.executable, '-B', '-c', left, REPO/'fleet', str(uuid.uuid4()), self.sid],
                       env=self.f.env, check=True)
        self.assertIn('ccx closed 1: fix-the-board', self.cmd('ccx', WEZTERM_PANE='12'))
        self.assertIn('left for you', self.cmd('cc-mail', 'read', '--all', CLAUDE_CODE_SESSION_ID=self.f.claude))
        self.assertEqual(self.f.log().strip(), 'kill-pane --pane-id 13')

    def test_mail_goes_to_the_thread(self):
        self.ui()
        self.cmd('cc-mail', 'send', 'fix-the-board', 'hello', fail=True)
        self.assertIn('belongs to T3', self.f.last_err)


@unittest.skipUnless(Path('/usr/bin/wezterm').exists(), 'needs Linux WezTerm')
class Switch(unittest.TestCase):
    def test_what_the_file_says(self):
        import contextlib
        import importlib.util
        import io
        import tempfile
        from unittest import mock

        # By path: this file has the same name
        spec = importlib.util.spec_from_file_location('link', REPO/'fleet/t3_link.py')
        t3_link = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(t3_link)
        with tempfile.TemporaryDirectory() as home:
            path = Path(home)/'t3-send'
            for text, want, said in (
                    (None, 'step', ''), ('', 'step', ''), ('# bundle\n\n', 'step', ''),
                    ('bundle', 'bundle', ''), ('Bundle  Anna ben # tonight', 'bundle', ''),
                    ('turn thread:1', 'turn', ''), ('bundle ben', 'step', ''),
                    ('turn anna\nbundle', 'turn', ''), ('bundle\nturn anna', 'turn', ''),
                    ('soon anna\nturn', 'turn', "'soon' is none of"), (b'\xff\xfe', 'step', 'so step')):
                if text is not None:
                    path.write_bytes(text if isinstance(text, bytes) else text.encode())
                err = io.StringIO()
                with self.subTest(text), mock.patch.object(t3_link, 'SWITCH', path), \
                        contextlib.redirect_stderr(err):
                    self.assertEqual(t3_link.how('thread:1', 'anna'), want)
                    self.assertEqual(bool(err.getvalue()), bool(said))
                    self.assertIn(said, err.getvalue())


class Lua(Base):
    def test_saved_and_restored_as_the_ui(self):
        self.ui()
        # a session that ended in this pane before the UI opened there
        put(self.f.cc/'wezterm-sessions/13', str(uuid.uuid4()) + '\n')
        self.digest()
        lua = (REPO/'wezterm.lua').read_text()

        def cut(start, end):
            return lua[lua.index(start):lua.index(end, lua.index(start))]
        nl = chr(10)
        for windows in ('false', 'true'):
            snippet = f'''
local real = require("wezterm")
local is_windows, POSIX = {windows}, true
local calls, sent = {{}}, {{}}
local home = "{self.f.home}"
local wezterm = setmetatable({{ home_dir = home, GLOBAL = {{}},
	log_error = function(m) error(m) end, glob = function() return {{}} end,
	background_child_process = function() end,
	time = {{ call_after = function(_, f) table.insert(calls, f) end }} }}, {{ __index = real }})
local session_map_dir = home .. "/.claude/wezterm-sessions"
local pane_state_dir = home .. "/.claude/wezterm-state"
local context_dir = home .. "/.claude/cache/context"
local digest_path = home .. "/.claude/cache/fleet-digest"
local brief_script, CACHE_TTL, AUTO_TITLE_MARK = "brief", 3600, "*"
local digest = {{ read_at = 0, epoch = 0, rows = {{}} }}
local resurrect = {{ state_manager = {{ save_state_dir = home .. "/" }}, window_state = {{}} }}
{cut('local function digest_rows()', '---Every window calls this')}
{cut('local function is_claude(', '-- tab bar, attention counts')}
local function memo_per_second(f) return f end
{cut('local read_session_id =', 'function closed_ws.read_lines(')}
function closed_ws.read_lines() return {{}} end
function closed_ws.write_lines() end
function closed_ws.wsl_lost() return false end
function closed_ws.roster() end
function digest.homes() return {{}} end
{cut('---@return string|nil the folder of the Claude session in a pane', nl + 'end' + nl)}
end
{cut('local function save_all_workspaces()', '---statusUpdatedAt (s) per session id')}
{cut('---statusUpdatedAt (s) per session id', 'function closed_ws.is_live(')}

-- pane 13 shows the thread, 12 a native Claude, 14 an unlinked cc-t3-ui on Linux
local function pane(id, argv)
	return {{ pane_id = function() return id end, get_title = function() return "t" end,
		get_foreground_process_info = function()
			return {{ argv = argv, start_time = 1, name = "n", cwd = "/", executable = "x" }} end }}
end
local ui = {{ "python3", "-B", "/gone/scratch/bin/../fleet/t3_ui.py", "--pick", "mcp:late-1" }}
local shown = is_windows and {{ "wsl.exe" }} or {{ "python3", "/gone/fleet/t3_ui.py" }}
local panes = {{ {{ left = 0, top = 0, pane = pane(13, shown) }},
	{{ left = 50, top = 0, pane = pane(12, is_windows and {{ "wsl.exe" }} or {{ "claude" }}) }},
	{{ left = 99, top = 0, pane = pane(14, ui) }} }}
local tab = {{ tab_id = function() return 1 end, panes_with_info = function() return panes end }}
local win = {{ get_workspace = function() return "test" end, tabs = function() return {{ tab }} end,
	tabs_with_info = function() return {{ {{ tab = tab }} }} end }}
wezterm.mux = {{ all_windows = function() return {{ win }} end, get_active_workspace = function() return "test" end,
	get_workspace_names = function() return {{ "test" }} end }}
local function node(i)
	local p = panes[i]
	return {{ left = p.left, top = 0, cwd = "/", alt_screen_active = true,
		process = not is_windows and p.pane.get_foreground_process_info() or nil }}
end
local tree = node(1)
tree.right = node(2)
tree.right.right = node(3)
local saved
resurrect.window_state.get_window_state = function()
	return {{ tabs = {{ {{ title = "", pane_tree = tree }} }} }} end
resurrect.state_manager.save_state = function(s) saved = s end
save_all_workspaces()
local got = saved.window_states[1].tabs[1].pane_tree
assert(got.t3_thread == "{self.thread}", "thread not saved")
assert(got.claude_session == nil, "T3 pane tagged as Claude")
assert(table.concat(got.process.argv, " ") == "cc-t3-ui {self.thread}")
assert(got.right.claude_session == "{self.f.claude}", "native pane lost " .. real.json_encode(got))
if not is_windows then
	assert(table.concat(got.right.right.process.argv, " ") == "cc-t3-ui mcp:late-1")
end
-- through JSON, as the state file is
got = real.json_parse(real.json_encode(got))
got.pane = {{ get_dimensions = function() return {{ cols = 9, viewport_rows = 9 }} end,
	get_lines_as_text = function() return "$ " end,
	get_foreground_process_name = function() return "/usr/bin/zsh" end,
	send_text = function(_, t) table.insert(sent, t) end }}
on_pane_restore(got)
while #calls > 0 do table.remove(calls, 1)() end
assert(#sent == 1, "sent " .. #sent)
assert(sent[1]:match("^ cc%-t3%-ui ") and sent[1]:find("{self.thread}", 1, true) and sent[1]:sub(-1) == "\\r", sent[1])
assert(not sent[1]:find("claude") and not sent[1]:find("codex"), sent[1])
real.log_info("restored as the ui")
return {{}}
'''
            config = self.f.home/f'restore-{windows}.lua'
            put(config, snippet)
            r = subprocess.run(['/usr/bin/wezterm', '--config-file', config, 'ls-fonts'],
                               env=self.f.env, cwd=self.f.home, capture_output=True, text=True,
                               timeout=15)
            self.assertIn('restored as the ui', r.stderr, r.stderr[-1500:])

    def test_unknown_is_not_idle_in_the_tab_bar(self):
        u = self.ui().show(up=False)
        self.digest()
        lua = (REPO/'wezterm.lua').read_text()
        start = lua.index('local function pane_status(')
        body = lua[start:lua.index('\nend\n', start) + 5]
        put(self.f.home/'s.lua', f'''
local wezterm = require("wezterm")
local function digest_rows() return {{ ["13"] = {{ sid = "{self.sid}", t3 = "x", detail = "",
	status = STATUS, seen = os.time() }} }} end
STATUS = "unknown"
local function read_pane_state() return {{ state = "errored", at = os.time(), detail = "", sid = "" }} end
local function read_context() return {{}} end
local rate = {{ resume_at = function() end }}
local FRESH_SECONDS, PARKED_MAX, PARKED_MONITOR_MAX, CACHE_TTL = 90, 1, 1, 3600
{body}
assert(pane_status({{ pane_id = 13 }}, false) == "unknown")
STATUS = "waiting"
assert(pane_status({{ pane_id = 13 }}, false) == "asking")
STATUS = "busy"
assert(pane_status({{ pane_id = 13 }}, false) == "working")
wezterm.log_info("states read")
return {{}}
''')
        r = subprocess.run(['/usr/bin/wezterm', '--config-file', self.f.home/'s.lua', 'ls-fonts'],
                           env=self.f.env, cwd=self.f.home, capture_output=True, text=True, timeout=15)
        self.assertIn('states read', r.stderr, r.stderr[-1500:])
        u.kill()


def live():
    """cc-t3-ui on the isolated T3, whose HOME gets the fleet's scripts and a fake mux"""
    from t3_server import Case, Terminal, wait_until

    class Live(Case):
        @classmethod
        def setUpClass(cls):
            super().setUpClass()
            h = cls.home = cls.server.home
            b = h/'.claude/bin'
            b.mkdir(parents=True)
            for src in (REPO/'bin').iterdir():
                if src.name != 'wzcli':
                    (b/src.name).symlink_to(src)
            put(b/'wzcli', '#!/bin/bash\n[[ $1 == list ]] && cat "$HOME/panes" || '
                'echo "$@" >>"$HOME/actions"\n')
            (b/'wzcli').chmod(0o755)
            put(h/'panes', [dict(pane_id=p, workspace='test', tab_id=1, window_id=1, title='x',
                                 cwd=h.as_uri(), size=dict(rows=40, cols=160)) for p in (21, 22)])

        def pane(self, n, *args):
            t = Terminal(command=['bash', '-c', 'SSH_TTY=$(tty) exec bash "$0" "$@"',
                                  str(REPO/'bin/cc-t3-ui'), *args], env={'WEZTERM_PANE': str(n)})
            self.addCleanup(lambda: t.code is None and t.close(signal.SIGKILL))
            return t

        def sh(self, *args, rc=0, **env):
            r = subprocess.run([self.home/'.claude/bin'/args[0], *args[1:]], text=True,
                               capture_output=True, timeout=40, stdin=subprocess.DEVNULL,
                               env={**os.environ, **env})
            self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
            return r.stdout + r.stderr

        def state(self, name):
            r = subprocess.run([self.home/'.claude/bin/cc-roster', '--row', name], text=True,
                               capture_output=True, timeout=40)
            return (r.stdout.split('\t') + [''] * 5)[2]

        def test_sent_as_one_turn_with_the_draft_left_alone(self):
            t = self.server.start('hello', 'Send here')
            self.assertTrue(wait_until(lambda: t.runs and not t.active(), 15))
            u = self.pane(21, t.id)
            u.until('Echo: hello')
            u.send('my own draft')
            u.until('my own draft')
            self.assertTrue(wait_until(lambda: self.state('send-here') == 'idle', 10, .3))
            self.assertIn('as a turn', self.sh('wz', 'send', 'send-here', 'one two'))
            u.until('one two')
            self.assertTrue(wait_until(lambda: not t.active(), 15))
            self.assertIn('my own draft', u.screen.text())
            self.assertEqual([p for p in self.server.prompts() if 'one two' in p], ['one two'])
            self.assertFalse((self.home/'actions').exists())
            u.close(signal.SIGTERM)
            self.assertFalse((self.home/'.claude/fleet/t3-panes/21.json').exists())

        def test_busy_queues_and_a_question_stays_open(self):
            t = self.server.start('ask', 'Asking one')
            self.assertTrue(wait_until(t.pending, 15))
            u = self.pane(22, t.id)
            u.until('Which colour?')
            self.assertTrue(wait_until(lambda: self.state('asking-one') != '', 10, .3))
            self.assertIn('queued', self.sh('wz', 'send', '--receipt', 'asking-one', 'Red'))
            time.sleep(1)
            self.assertTrue(t.pending(), 'the message answered the question')
            self.assertEqual(len(t.queued()), 1)
            self.assertEqual([p for p in self.server.prompts() if p == 'Red'], [])

        def test_now_is_read_in_the_turn_it_is_on(self):
            t = self.server.start('hello', 'Now here')
            self.assertTrue(wait_until(lambda: t.runs and not t.active(), 15))
            self.assertIn('as a turn', self.sh('wz', 'send', '--now', t.id, 'slower'))
            self.assertTrue(wait_until(lambda: any(
                'part 1.' in (i.get('text') or '') for i in t.items()), 15))
            self.assertIn('the turn it is on', self.sh('wz', 'send', '--now', '--receipt', t.id,
                                                         'stop that'))
            self.assertTrue(wait_until(lambda: any(
                'stop that' in p for p in self.server.prompts()), 5))
            self.assertEqual((t.active()['ordinal'], t.queued()), (2, []))
            for other in ('--idle', '--force', '--paste'):
                self.assertIn('no other option but --receipt',
                              self.sh('wz', 'send', '--now', other, t.id, 'no', rc=1))

        def test_now_is_read_by_a_turn_that_only_just_began(self):
            t = self.server.start('slower', 'Now early')
            self.assertIn('the turn it is on', self.sh('wz', 'send', '--now', t.id, 'stop early'))
            self.assertTrue(wait_until(lambda: any(
                'stop early' in p for p in self.server.prompts()), 10))
            self.assertEqual((t.active()['ordinal'], t.queued()), (1, []))

        def test_refusals_say_so(self):
            t = self.server.start('hello', 'Refuses')
            self.assertTrue(wait_until(lambda: t.runs and not t.active(), 15))
            self.pane(21, t.id).until('Echo: hello')
            self.assertTrue(wait_until(lambda: self.state('refuses') == 'idle', 10, .3))
            hold = self.home/'.claude/fleet/hold'/t.sid()
            put(hold, 'x')
            self.assertIn('on hold', self.sh('wz', 'send', 'refuses', 'no', rc=1))
            self.assertIn('on hold', self.sh('wz', 'send', '--force', 'refuses', 'no', rc=1))
            hold.unlink()
            code = ('import sys,time;sys.path.insert(0,sys.argv[1]);import t3_safety as s;'
                    'now=time.time();s.time.time=lambda: now+7200;import codex_fleet;'
                    "codex_fleet.main(['t3','send',*sys.argv[2:]])")
            r = subprocess.run([sys.executable, '-B', '-c', code, REPO/'fleet', t.id, t.sid(),
                                'refuses', 'message', 'no'], capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn('cold', r.stderr)
            self.assertEqual([p for p in self.server.prompts() if p == 'no'], [])

        def test_listed_after_t3_lets_claude_go(self):
            t = self.server.start('hello', 'Quiet one')
            self.assertTrue(wait_until(lambda: t.runs and not t.active(), 15))
            self.pane(22, t.id).until('Echo: hello')
            for f in (self.home/'.claude/sessions').glob('*.json'):
                f.unlink()
            self.assertTrue(wait_until(lambda: self.state('quiet-one') == 'idle', 10, .3))
            self.assertIn('T3 thread in pane 22', self.sh(
                'cc-spawn', '--resume', t.sid(), '--cwd', self.home, '--dry-run', rc=1))

        def test_zz_t3_down_after_a_restart(self):
            t = self.server.start('hello', 'Came back')
            self.assertTrue(wait_until(lambda: t.runs and not t.active(), 15))
            u = self.pane(21, t.id)
            u.until('Echo: hello')
            self.assertTrue(wait_until(lambda: self.state('came-back') == 'idle', 10, .3))
            u.close(signal.SIGKILL)
            self.server.down()
            u = self.pane(21, t.id)
            u.until('Waiting for it')
            self.assertTrue(wait_until(lambda: self.state('came-back') == 'unknown', 10, .3))
            self.assertIsNone(u.code)
            self.server.up()
            u.until('Echo: hello', 30)
            self.assertTrue(wait_until(lambda: self.state('came-back') == 'idle', 10, .3))
    return Live


if __name__ == '__main__':
    if 'Live' in ' '.join(sys.argv[1:]):
        from t3_server import enter
        enter()
        Live = live()
    unittest.main()
