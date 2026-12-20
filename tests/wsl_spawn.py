"""Run cc-spawn against a private Linux WezTerm mux with no GUI or real agents."""
import json
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SERVER = Path('/usr/bin/wezterm-mux-server')

# cli list reports the active pane *within each tab*. Ask the mux itself
# which tab the user would see, including while a launch is in progress.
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
        # stall: the first open outlives wzcli's deadline and its pane appears late
        stub('wezterm', '''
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
        b, sid = self.launch('--print-sid', '--name', 'narrow').split('\t')  # 80 cols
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


if __name__ == '__main__':
    unittest.main()
