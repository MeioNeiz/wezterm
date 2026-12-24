"""Run cc-spawn against a private Linux WezTerm mux with no GUI or real agents."""
import json
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'fleet'))
import t3_handover  # noqa: E402
SERVER = Path('/usr/bin/wezterm-mux-server')

# cli list reports the active pane *within each tab*. Ask the mux itself
# which tab the user would see, including while a launch is in progress.
# The reply of WezTerm 2025 to a spawn past sshd's MaxSessions, taken from a private sshd.
# printf %q stands in for Rust's Debug quoting: both escape the quotes of what they echo.
REFUSE = r'''
left=$(cat "$HOME/refuse" 2>/dev/null || echo 0)
if [[ $3 == spawn || $3 == split-pane ]] && ((left > 0)); then
    echo $((left - 1)) >"$HOME/refuse"
    echo refused >>"$HOME/refusals"
    at=""
    [[ $3 == spawn ]] && at="Spawning in domain \`cap\`: args: [$(printf '%q ' "$@")] cwd=None: spawn: "
    printf '07:45:47.143  ERROR  wezterm > unexpected response Ok(ErrorResponse(ErrorResponse { reason: "Error: %srequest ssh pty: RequestDenied: Channel opening failure: channel 44 error (2) open failed" })); terminating\r\n' "$at" >&2
    exit 1
fi
if [[ $3 == spawn && -f $HOME/lookalike ]]; then
    echo lookalike >>"$HOME/refusals"
    printf '07:45:47.143  ERROR  wezterm > unexpected response Ok(ErrorResponse(ErrorResponse { reason: "Error: Spawning in domain `cap`: args: [%s] cwd=None: spawn: request ssh pty: Timeout" })); terminating\n' "$(printf '%q ' "$@")" >&2
    [[ -s $HOME/lookalike ]] && cat "$HOME/lookalike" >&2
    exit 1
fi
'''

CONFIG = r'''
local w = require("wezterm")
local home = os.getenv("HOME")
w.on("mux-startup", function()
    local function sample()
        local out = assert(io.open(home .. "/focus", "a"))
        for _, win in ipairs(w.mux.all_windows()) do
            local tab = win:active_tab()
            if tab and tab:active_pane() then
                out:write(win:get_workspace(), " ", tab:active_pane():pane_id(), "\n")
            end
        end
        out:close()
        w.time.call_after(0.01, sample)
    end
    w.time.call_after(0.01, sample)
end)
return {unix_domains={{name="fixture", socket_path=home .. "/sock"}}}
'''


@unittest.skipUnless(SERVER.exists(), 'needs Linux WezTerm')
class BackgroundTab(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = h = Path(tmp.name)
        self.bin = b = h / '.claude/bin'
        b.mkdir(parents=True)
        self.env = dict(HOME=str(h), XDG_RUNTIME_DIR=str(h), WEZTERM_UNIX_SOCKET=str(h/'sock'),
                        PATH=f'{b}:/usr/bin:/bin', SHELL='/bin/bash', LANG='C.UTF-8')
        for script in ('cc-account', 'wzcli'):
            (b/script).symlink_to(ROOT/'bin'/script)

        def stub(name, body):
            path = b/name
            path.write_text('#!/bin/bash\n' + body + '\n')
            path.chmod(0o755)

        stub('cc-roster', 'exit 0')
        stub('wz', 'echo "$@" >>"$HOME/notices"')
        for agent in ('cc-codex', 'claude'):
            stub(agent, 'if [[ $1 == native ]]; then exit 0; fi\n'
                 'echo "${CLAUDE_CODE_DISABLE_TERMINAL_TITLE:-unset}" '
                 '>"$HOME/title-$WEZTERM_PANE"\n'
                 'echo "$@" >"$HOME/started-$WEZTERM_PANE"\nexec /bin/sleep 30')
        self.stub = stub
        # stall: the first open outlives wzcli's deadline and its pane appears late
        stub('wezterm', REFUSE + '''
if [[ $3 == list && -f $HOME/slow-list ]]; then
    echo "${WZCLI_TIMEOUT:-5}" >>"$HOME/list-attempts"
    if [[ ! -s $HOME/slow-list ]]; then
        echo first >"$HOME/slow-list"
        sleep 2
        exit 1
    fi
fi
if [[ $3 == spawn ]]; then echo spawn >>"$HOME/spawns"; fi
if [[ $3 == move-pane-to-new-tab && -f $HOME/fail ]]; then
    sleep .1
    exit 1
fi
if [[ $3 == spawn || $3 == split-pane ]] && [[ -f $HOME/stall ]]; then
    rm "$HOME/stall"
    ( sleep 1.5; /usr/bin/wezterm -n "$@" >>"$HOME/late" ) </dev/null 2>/dev/null &
    sleep 30 >/dev/null 2>&1 </dev/null
    exit 1
fi
exec /usr/bin/wezterm -n "$@"
''')
        (h/'config.lua').write_text(CONFIG)
        server = subprocess.Popen([SERVER, '--config-file', h/'config.lua', '--', '/bin/sleep', '30'],
                                  cwd=h, env=self.env, stdout=subprocess.DEVNULL)
        self.addCleanup(server.wait, timeout=5)
        self.addCleanup(server.terminate)
        self.until(lambda: (h/'sock').is_socket() and (h/'focus').exists() and
                   'default 0' in (h/'focus').read_text())

    def until(self, ready):
        for _ in range(150):
            if ready():
                return
            time.sleep(.02)
        self.fail('fixture did not become ready')

    def cli(self, *args):
        return subprocess.check_output([self.bin/'wzcli', *args], env=self.env,
                                       cwd=self.home, text=True, timeout=6).strip()

    def launch(self, *args, fail=False, env=None):
        p = subprocess.run([ROOT/'bin/cc-spawn', '--from', '0', '--cwd', self.home,
                            *args, '--', 'private brief'], env=env or self.env,
                           cwd=self.home, capture_output=True, text=True, timeout=20)
        self.assertEqual(p.returncode != 0, fail, p.stderr)
        self.assertFalse(list((self.home/'.claude').glob('.spawn.*')))
        self.assertFalse((self.home/'.claude/fleet/actions.d').exists())
        return p.stdout.strip()

    def test_team_tab_has_no_injected_brief(self):
        (self.bin/'cc-spawn').symlink_to(ROOT/'bin/cc-spawn')
        cli = self.bin/'claude'
        script = cli.read_text()
        cli.write_text(script.replace('#!/bin/bash', '#!/bin/bash\n'
            """if [ "$*" = 'auth status --json' ]; then
    echo '{"loggedIn":true}'
    exit 0
fi"""))
        for role, brief in [('chat', []), ('lead', ['--', 'check fixtures'])]:
            cmd = [ROOT/'bin/cc-team', role, *brief]
            pane = subprocess.check_output(cmd, cwd=self.home, text=True,
                                           env=dict(self.env, WEZTERM_PANE='0'),
                                           timeout=10).strip()
            path = self.home/f'started-{pane}'
            self.until(path.exists)
            args = path.read_text().strip()
            self.assertIn('--name ' + self.home.name.lower() + '-' + role, args)
            if brief:
                self.assertTrue(args.endswith(' -- check fixtures'), args)
            else:
                self.assertNotIn(' -- ', args)

    def test_agent_tabs(self):
        # The user has left the caller's tab. A direct spawn selects pane 1.
        self.assertEqual(self.cli('spawn', '--pane-id', '0', '--', '/bin/sleep', '30'), '1')
        self.cli('spawn', '--new-window', '--workspace', 'other', '--', '/bin/sleep', '30')
        focus = self.home/'focus'
        self.until(lambda: 'default 1' in focus.read_text() and 'other 2' in focus.read_text())
        start = focus.stat().st_size
        a = self.launch('--tab', '--codex', '--name', 'review')
        b, sid, name = self.launch('--print-sid', '--name', 'narrow').split('\t')
        self.assertEqual(name, 'narrow')
        c = self.launch('--workspace', 'other', '--codex', '--name', 'remote')
        self.assertEqual(len(sid), 36)
        for pane in (a, b, c):
            path = self.home/f'started-{pane}'
            self.until(path.exists)
            self.assertIn('private brief', path.read_text())
        panes = json.loads(self.cli('list', '--format', 'json'))
        self.assertEqual((self.home/f'title-{b}').read_text().strip(), '1')
        self.assertEqual((self.home/f'title-{a}').read_text().strip(), 'unset')
        titles = {str(p['pane_id']): p['title'] for p in panes}
        self.assertEqual(titles[b], 'narrow')
        self.assertEqual({str(p['pane_id']): p['workspace'] for p in panes},
                         {'0':'default', '1':'default', '2':'other', a:'default', b:'default', c:'other'})
        seen = focus.read_text()[start:].splitlines()
        self.assertEqual({x for x in seen if not x.startswith('__cc_spawn_')}, {'default 1', 'other 2'})
        notices = (self.home/'notices').read_text().splitlines()
        self.assertEqual(len(notices), 3)
        for line, pane, name in zip(notices, (a, b, c), ('review', 'narrow', 'remote')):
            self.assertIn(f'notify --quiet --pane {pane} ', line)
            self.assertIn(name, line)
            self.assertNotIn('private brief', line)

    def panes(self):
        return {p['pane_id']: p for p in json.loads(self.cli('list', '--format', 'json'))}

    def front(self):
        """The pane the user is in, per workspace"""
        time.sleep(.1)
        return dict(x.split() for x in (self.home/'focus').read_text().splitlines()[-12:]
                    if not x.startswith('__cc'))

    def sleeper(self, *args):
        return int(self.cli(*args, '--', '/bin/sleep', '60'))

    def into_t3(self, source, lead=False, provider='claude', fail=False, **asked):
        """Handover's own command, with a native agent for the T3 thread"""
        o = dict(dict.fromkeys(('where', 'anchor', 'ws', 'provider', 'account', 'model', 'effort'), ''),
                 **asked)
        src = SimpleNamespace(pane=str(source), cwd=str(self.home), access='full-access',
                              provider=provider, thread=None)
        cmd = t3_handover.command(o, src, 'next', lead, '12345678-1234-1234-1234-123456789abc')
        cmd = [ROOT/'bin/cc-spawn', *('--native' if x == '--t3' else x for x in cmd[1:])]
        p = subprocess.run([*cmd, '--', 'private brief'], env=self.env, cwd=self.home,
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode != 0, fail, p.stderr)
        return None if fail else int(p.stdout.split('\t')[0])

    def placed(self, *args, **asked):
        new = self.into_t3(*args, **asked)
        return self.panes()[new]

    def test_handover_stands_in_its_sources_place(self):
        # A tab on either side, the user in the last
        source = self.sleeper('spawn', '--pane-id', '0')
        user = self.sleeper('spawn', '--pane-id', '0')
        order = [p['tab_id'] for p in self.panes().values()]
        for where in ('--tab', '', '--right'):
            tab = self.panes()[source]['tab_id']
            new = self.into_t3(source, where=where)
            self.assertEqual(self.front()['default'], str(user))
            now = self.panes()
            self.assertEqual((now[new]['tab_id'], now[source]['is_active']), (tab, True))
            self.cli('kill-pane', '--pane-id', str(source))
            now = self.panes()
            self.assertEqual((now[new]['size']['cols'], now[new]['is_active']), (80, True))
            self.assertEqual([p['tab_id'] for p in now.values()], order)
            self.assertEqual(self.front()['default'], str(user))
            source = new

    def test_handover_between_neighbours(self):
        a = 0
        b = self.sleeper('split-pane', '--pane-id', str(a), '--right')
        c = self.sleeper('split-pane', '--pane-id', str(b), '--right')
        for at, zoomed in ((0, False), (1, False), (2, False), (2, True)):
            user = (a, b, c)[at]
            self.cli('activate-pane', '--pane-id', str(user))
            if zoomed:
                self.cli('zoom-pane', '--pane-id', str(user), '--zoom')
            start = (self.home/'focus').stat().st_size
            new = self.into_t3(b, where='--tab')
            now = self.panes()
            self.assertEqual({p['tab_id'] for p in now.values()}, {now[a]['tab_id']})
            self.assertEqual(sorted(now, key=lambda p: now[p]['left_col']), [a, b, new, c])
            self.assertEqual(([p for p in now if now[p]['is_active']], now[user]['is_zoomed']),
                             ([user], zoomed))
            self.assertEqual(self.front()['default'], str(user))
            seen = (self.home/'focus').read_text()[start:].splitlines()
            print('away for', sum(x == f'default {new}' for x in seen), 'samples of 10ms')
            with patch.object(t3_handover, 'run', lambda _, *args: self.cli(*args)):
                t3_handover.make_way(str(b), str(new))
            self.cli('kill-pane', '--pane-id', str(b))
            self.assertEqual(self.front()['default'], str(new if user == b else user))
            b = new

    def test_a_split_gives_focus_and_zoom_back(self):
        b = self.sleeper('split-pane', '--pane-id', '0', '--right')
        for user, zoomed in ((0, False), (b, False), (b, True)):
            for form in (['--name', 'beside'], ['--shell'], ['--codex', '--name', 'other', '--bottom']):
                self.cli('activate-pane', '--pane-id', str(user))
                if zoomed:
                    self.cli('zoom-pane', '--pane-id', str(user), '--zoom')
                new = int(self.launch('--squeeze', *form))
                now = self.panes()
                self.assertEqual(now[new]['tab_id'], now[0]['tab_id'])
                self.assertEqual(([p for p in now if now[p]['is_active']], now[user]['is_zoomed']),
                                 ([user], zoomed), form)
                self.assertEqual(self.front()['default'], str(user))
                self.cli('kill-pane', '--pane-id', str(new))

    def test_a_split_in_a_tab_at_the_back(self):
        user = self.sleeper('spawn', '--pane-id', '0')
        new = int(self.launch('--squeeze', '--name', 'behind'))
        now = self.panes()
        self.assertEqual((now[0]['is_active'], now[new]['is_active']), (True, False))
        self.assertEqual(self.front()['default'], str(user))

    def test_replace_leaves_focus_in_the_successor(self):
        self.stub('cc-codex', 'exit 0') # its guard says yes
        sid = '12345678-1234-1234-1234-123456789abc'
        b = self.sleeper('split-pane', '--pane-id', '0', '--right')
        new = int(self.launch('--from', str(b), '--replace', str(b), '--resume', sid))
        self.assertEqual((sorted(self.panes()), self.front()['default']), ([0, new], str(new)))
        # Elsewhere in the tab when it happens: stays there
        self.cli('activate-pane', '--pane-id', '0')
        last = int(self.launch('--from', str(new), '--replace', str(new), '--resume', sid))
        self.assertEqual((sorted(self.panes()), self.front()['default']), ([0, last], '0'))

    def shell_tab(self):
        user = self.sleeper('spawn', '--pane-id', '0')
        start = (self.home/'focus').stat().st_size
        p = subprocess.run([ROOT/'bin/cc-spawn', '--from', '0', '--cwd', self.home, '--shell',
                            '--new-tab'], env=self.env, cwd=self.home, capture_output=True,
                           text=True, timeout=20)
        self.assertEqual(p.returncode, 0, p.stderr)
        new = int(p.stdout)
        self.assertEqual(self.panes()[new]['workspace'], 'default')
        self.front()
        seen = (self.home/'focus').read_text()[start:].splitlines()
        staged = {x.split()[0] for x in seen if x.startswith('__cc_spawn_')}
        self.assertEqual({x for x in seen if not x.startswith('__cc_spawn_')}, {f'default {user}'})
        self.assertFalse([x for x in staged if len(x) != len('__cc_spawn_') + 10])
        queued = list((self.home/'.claude/fleet/actions.d').iterdir())
        self.assertEqual([x.read_text() for x in queued], [f'tabbeside\t{new}\t0\n'])
        return new

    def test_a_shell_tab(self):
        self.shell_tab()
        self.assertFalse((self.home/'notices').exists())
        self.assertFalse(list((self.home/'.claude').glob('.spawn.*')))

    def test_a_tab_without_the_windows_bridge(self):
        # As on macOS: the same mux through a wezterm that is only on PATH
        plain = self.home/'plain'
        plain.mkdir()
        (self.bin/'wezterm').rename(plain/'wezterm')
        self.env['PATH'] = f'{plain}:' + self.env['PATH']
        self.shell_tab()
        (self.home/'fail').touch()
        p = subprocess.run([ROOT/'bin/cc-spawn', '--from', '0', '--cwd', self.home, '--new-tab',
                            '--name', 'stuck', '--', 'private brief'], env=self.env,
                           cwd=self.home, capture_output=True, text=True, timeout=20)
        self.assertEqual((p.returncode, p.stdout), (1, ''))
        self.until(lambda: not [x for x in self.panes().values()
                                if x['workspace'].startswith('__cc')])

    def test_handover_from_another_workspace(self):
        far = self.sleeper('spawn', '--new-window', '--workspace', 'other')
        self.sleeper('spawn', '--pane-id', str(far))
        before = self.front()
        new = self.into_t3(far, where='--tab')
        now = self.panes()
        self.assertEqual((now[new]['tab_id'], now[new]['workspace']), (now[far]['tab_id'], 'other'))
        self.assertEqual(self.front(), before)

    def test_handover_placed_as_asked(self):
        other = self.sleeper('spawn', '--pane-id', '0')
        self.sleeper('spawn', '--new-window', '--workspace', 'far')
        tabs = {p['tab_id'] for p in self.panes().values()}
        at = self.placed(0, where='--new-tab')
        self.assertNotIn(at['tab_id'], tabs)
        at = self.placed(0, where='--window')
        self.assertEqual((at['workspace'], at['tab_id'] in tabs), ('default', False))
        at = self.placed(0, where='--window', ws='far')
        self.assertEqual((at['workspace'], at['tab_id'] in tabs), ('far', False))
        at = self.placed(0, where='--bottom', anchor=str(other))
        self.assertEqual(at['tab_id'], self.panes()[other]['tab_id'])
        # A source that stays, in a tab too narrow for two
        for asked in (dict(lead=True), dict(provider='codex')):
            at = self.placed(0, where='--tab', **asked)
            self.assertNotIn(at['tab_id'], tabs)
        # Its pane is gone, or was never there
        self.cli('spawn', '--new-window', '--workspace', self.home.name, '--', '/bin/sleep', '60')
        at = self.placed('-', where='--tab')
        self.assertEqual(at['workspace'], self.home.name)

    def test_handover_that_fails_leaves_the_tab(self):
        b = self.sleeper('split-pane', '--pane-id', '0', '--right')
        self.cli('activate-pane', '--pane-id', '0')

        def tab():
            return [(p['pane_id'], p['left_col'], p['size']['cols'], p['is_active'])
                    for p in self.panes().values()]
        before = tab()
        # The pane opens and its start never comes through
        self.stub('timeout', '[[ ${!#} == */sending ]] && exit 1; exec /usr/bin/timeout "$@"')
        self.into_t3(b, where='--tab', fail=True)
        self.until(lambda: tab() == before)
        self.assertFalse(list(self.home.glob('started-*')))
        self.into_t3(999, where='--tab', fail=True)
        self.assertEqual(tab(), before)

    def test_resume_title(self):
        sid = '12345678-1234-1234-1234-123456789abc'
        memo = self.home/'.claude/cache/titles'/sid
        memo.parent.mkdir(parents=True)
        for row, expected in [('sl\x1f42\x1freview', '1'),
                              ('sl\x1f42\x1fbad\x07title', 'unset'),
                              ('20\x1f42\x1funtitled', 'unset')]:
            memo.write_text(row+'\n')
            pane = self.launch('--tab', '--resume', sid)
            path = self.home/f'started-{pane}'
            self.until(path.exists)
            self.assertNotIn('--name', path.read_text())
            self.assertIn('--resume '+sid, path.read_text())
            self.assertEqual((self.home/f'title-{pane}').read_text().strip(), expected)
            if expected == '1':
                panes = json.loads(self.cli('list', '--format', 'json'))
                titles = {str(p['pane_id']): p['title'] for p in panes}
                self.assertEqual(titles[pane], 'review')

    def test_stalled_tab_lookup(self):
        (self.home/'slow-list').touch()
        token = '12345678-1234-1234-1234-123456789abc'
        result = self.launch('--tab', '--name', 'successor', '--transfer-id', token,
                             '--model', 'claude-opus-5-6', '--effort', 'medium',
                             env=dict(self.env, WZCLI_TIMEOUT='0.25'))
        pane, sid, name = result.split('\t')
        self.assertEqual(name, 'successor')
        self.assertEqual((self.home/'list-attempts').read_text().split(), ['0.25', '20'])
        self.assertEqual((self.home/'spawns').read_text().split(), ['spawn'])
        started = self.home/f'started-{pane}'
        self.until(started.exists)
        self.assertIn('--session-id '+sid, started.read_text())
        self.assertIn('--effort medium --model claude-opus-5-6', started.read_text())

    def test_missing_source_window(self):
        self.launch('--tab', '--from', '999', '--name', 'missing', fail=True)
        self.assertFalse((self.home/'spawns').exists())
        self.assertFalse(list(self.home.glob('started-*')))

    def test_stalled_open(self):
        # The retry opens the agent once; the first call's pane, opened after its
        # deadline, exits without running it
        env = dict(self.env, WZCLI_TIMEOUT='1')
        late = self.home/'late'
        for form in (['--tab'], ['--window', '--workspace', 'w'], []):
            for f in [*self.home.glob('started-*'), late]:
                f.unlink(missing_ok=True)
            (self.home/'stall').touch()
            p = subprocess.run([ROOT/'bin/cc-spawn', '--from', '0', '--cwd', self.home, *form,
                                '--codex', '--name', 'stalled', '--', 'private brief'],
                               env=env, cwd=self.home, capture_output=True, text=True,
                               timeout=20)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn('trying once more', p.stderr)
            pane = p.stdout.strip()
            self.until((self.home/f'started-{pane}').exists)
            self.until(lambda: late.exists() and late.read_text().strip())
            late_pane = late.read_text().split()[-1]
            self.assertNotEqual(late_pane, pane)
            self.until(lambda: late_pane not in {str(x['pane_id']) for x in
                                                 json.loads(self.cli('list', '--format', 'json'))})
            time.sleep(.3)
            self.assertEqual([f.name for f in self.home.glob('started-*')], [f'started-{pane}'])
            self.assertFalse(list((self.home/'.claude').glob('.spawn.*')))

    def test_failed_move(self):
        (self.home/'fail').touch()
        self.assertFalse(self.launch('--tab', '--codex', '--name', 'cancelled', fail=True))
        self.until(lambda: len(json.loads(self.cli('list', '--format', 'json'))) == 1)
        self.assertFalse(list(self.home.glob('started-*')))
        self.assertFalse((self.home/'notices').exists())

    # A prompt quoting the refusal whole, to be echoed back by whatever fails
    FORGED = ('spawn: request ssh pty: RequestDenied: Channel opening failure: channel 44 '
              'error (2) open failed" })); terminating')
    LAST = 'cc-spawn: ssh-session-refused nothing-started attempts='

    def attempt(self, *args, prompt='private brief', **env):
        p = subprocess.run([ROOT/'bin/cc-spawn', '--from', '0', '--cwd', self.home,
                            '--codex', '--name', 'capacity', *args, '--', prompt],
                           env=dict(self.env, **env), cwd=self.home, capture_output=True,
                           text=True, timeout=40)
        self.assertNotIn('private', p.stderr)
        self.assertNotIn('RequestDenied', p.stderr)
        self.assertFalse(list((self.home/'.claude').glob('.spawn.*')))
        return p

    def count(self, name):
        path = self.home/name
        return len(path.read_text().split()) if path.exists() else 0

    def started(self):
        return list(self.home.glob('started-*'))

    def refused_then_free(self, times, *form):
        (self.home/'refuse').write_text(str(times))
        p = self.attempt(*form, CC_SPAWN_CAPACITY_WAIT='16')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stderr.count('ssh-session-refused waiting'), 1)
        self.assertNotIn('nothing-started', p.stderr)
        self.assertEqual(self.count('refusals'), times)
        self.until((self.home/f'started-{p.stdout.strip()}').exists)
        time.sleep(.3)
        self.assertEqual(len(self.started()), 1)

    def test_refused_tab_starts_once(self):
        self.refused_then_free(2, '--tab')

    def test_refused_window_starts_once(self):
        self.refused_then_free(1, '--window', '--workspace', 'w')

    def test_refused_split_starts_once(self):
        self.refused_then_free(1, '--squeeze')

    def test_refusal_expires(self):
        (self.home/'refuse').write_text('99')
        for wait, attempts in (('0', 1), ('2', 2)):
            p = self.attempt('--tab', prompt=self.FORGED, CC_SPAWN_CAPACITY_WAIT=wait)
            self.assertEqual((p.returncode, p.stdout), (75, ''), p.stderr)
            self.assertEqual(p.stderr.splitlines()[-1], self.LAST + str(attempts))
            self.assertEqual('waiting' in p.stderr, wait != '0')
        self.assertFalse(self.started())

    def test_ambiguous_attempt_is_never_a_refusal(self):
        # Timed out first, refused from then on
        (self.home/'stall').touch()
        (self.home/'refuse').write_text('0')
        real = (self.bin/'wezterm').read_text()
        self.stub('wezterm', real.replace('    rm "$HOME/stall"',
                                          '    rm "$HOME/stall"; echo 99 >"$HOME/refuse"'))
        p = self.attempt('--tab', WZCLI_TIMEOUT='1', CC_SPAWN_CAPACITY_WAIT='1')
        self.assertEqual((p.returncode, p.stdout), (1, ''), p.stderr)
        self.assertNotIn('nothing-started', p.stderr)
        time.sleep(1.5)
        self.assertFalse(self.started())
        # Refused first, then a pane that opened but could not be placed
        (self.home/'refuse').write_text('1')
        (self.home/'fail').touch()
        p = self.attempt('--tab', CC_SPAWN_CAPACITY_WAIT='1')
        self.assertEqual((p.returncode, p.stdout), (1, ''), p.stderr)
        self.assertNotIn('nothing-started', p.stderr)
        self.assertFalse(self.started())

    def test_echoed_refusal_text(self):
        look = self.home/'lookalike'
        for extra in ('', self.FORGED + '\n', 'ERROR wezterm > ' + self.FORGED + '\n'):
            for prompt in (self.FORGED, 'one\n' + self.FORGED + '\n'):
                look.write_text(extra)
                (self.home/'refusals').unlink(missing_ok=True)
                p = self.attempt('--tab', prompt=prompt, CC_SPAWN_CAPACITY_WAIT='1')
                self.assertEqual((p.returncode, p.stdout), (1, ''), p.stderr)
                self.assertNotIn('ssh-session-refused', p.stderr)
                self.assertEqual(self.count('refusals'), 2)

    def test_interrupted_handshake_is_not_retried(self):
        # The start got through, then the writer's deadline fired
        self.stub('timeout', '/usr/bin/timeout "$@"; rc=$?\n'
                  '[[ ${!#} == */sending ]] && exit 124\nexit $rc')
        p = self.attempt('--tab')
        self.assertEqual((p.returncode, p.stdout), (1, ''), p.stderr)
        self.assertIn('may have started', p.stderr)
        self.assertEqual(self.count('spawns'), 1)
        self.until(self.started)
        self.assertEqual(len(self.started()), 1)

    def test_wait_stops_when_unwanted(self):
        (self.home/'refuse').write_text('1')
        self.stub('cc-codex', '[[ $1 != check-launch ]] || { echo "$2" >"$HOME/asked"; exit 1; }')
        token = '12345678-1234-1234-1234-123456789abc'
        p = self.attempt('--tab', '--transfer-id', token)
        self.assertEqual(p.returncode, 75, p.stderr)
        self.assertEqual((self.home/'asked').read_text().strip(), token)
        self.assertFalse((self.home/'spawns').exists())
        # The caller is killed mid-wait: its launcher must not open a pane later
        (self.home/'refuse').write_text('1')
        (self.home/'refusals').unlink()
        parent = subprocess.Popen(['/bin/bash', '-c', '"$@"; exit', 'sh', ROOT/'bin/cc-spawn',
                                   '--from', '0', '--cwd', self.home, '--codex', '--name', 'orphan',
                                   '--tab', '--', 'x'], env=self.env, cwd=self.home,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.until(lambda: self.count('refusals'))
        parent.send_signal(signal.SIGKILL)
        parent.wait()
        self.until(lambda: not list((self.home/'.claude').glob('.spawn.*')))
        time.sleep(6)
        self.assertFalse((self.home/'spawns').exists())
        self.assertFalse(self.started())


if __name__ == '__main__':
    unittest.main()
