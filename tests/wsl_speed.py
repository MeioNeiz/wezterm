"""WSL speed regression checks. Only synthetic files, panels and timers."""
from pathlib import Path
import subprocess
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]


class Speed(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.env = dict(HOME=tmp.name, PATH='/usr/bin:/bin', LANG='C.UTF-8')

    def test_shell(self):
        rc = self.home / '.zshrc'
        before = '''export NVM_DIR="$HOME/.nvm"
[[ -s $NVM_DIR/nvm.sh ]] && source "$NVM_DIR/nvm.sh"
if [[ -n ~/.zcompdump(#qN.mh+24) ]]; then compinit; else compinit -C; fi
source /usr/share/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh 2>/dev/null
export LOCAL_CUSTOMISATION=kept
'''
        rc.write_text(before)
        installer = ROOT / 'wsl/install-fleet-zsh'
        def install(*args, check=True):
            return subprocess.run([installer, '--speed', *args], cwd=self.home, env=self.env,
                                  check=check, capture_output=True, text=True)
        install('--dry-run')
        self.assertEqual(rc.read_text(), before)
        install()
        after = rc.read_text()
        install()
        self.assertEqual(rc.read_text(), after)
        backup, = self.home.glob('.zshrc.before-speed-*')
        self.assertEqual(backup.read_text(), before)
        nvm = self.home / '.nvm'
        (nvm / 'alias/lts').mkdir(parents=True)
        (nvm / 'alias/default').write_text('lts/*\n')
        (nvm / 'alias/lts/*').write_text('lts/krypton\n')
        (nvm / 'alias/lts/krypton').write_text('v24.1.0\n')
        (nvm / 'nvm.sh').write_text('loaded=${1:-auto}\nnvm() { print -r -- "$loaded $*" }\n')
        node = nvm / 'versions/node/v24.1.0/bin/node'
        node.parent.mkdir(parents=True)
        node.touch(mode=0o755)
        def shell(code):
            return subprocess.check_output(['zsh', '-fc', '''
typeset -A _comps
compinit() { print unexpected }
source ~/.zshrc
''' + code], cwd=self.home, env=self.env, text=True)
        self.assertEqual(shell('print ${loaded:-lazy} $commands[node] $LOCAL_CUSTOMISATION; nvm use default'),
                         f'lazy {node} kept\n--no-use use default\n')
        # A stub makes the highlighter's dynamic PATH scope observable even
        # on machines without the Ubuntu plugin. Never execute a Windows tool.
        lookup = after[after.index('# Only the highlighter'):after.index('export LOCAL_CUSTOMISATION')]
        self.assertEqual(shell('''
_zsh_highlight_main__type() { print -r -- "$PATH" }
path=(/usr/bin "/mnt/c/Program Files" /bin)
''' + lookup + '''
_zsh_highlight_main__type pow
_zsh_highlight_main__type powershell.exe
print -r -- "$PATH"
'''), '/usr/bin:/bin\n' + '/usr/bin:/mnt/c/Program Files:/bin\n' * 2)
        (nvm / 'alias/default').write_text('node\n')
        self.assertEqual(shell('print $loaded'), 'auto\n')
        rc.write_text('custom shell')
        self.assertNotEqual(install(check=False).returncode, 0)
        self.assertEqual(rc.read_text(), 'custom shell')

    def test_windows(self):
        cc = self.home / '.claude'
        actions = cc / 'fleet/actions.d'
        actions.mkdir(parents=True)
        (cc / 'cache').mkdir()
        (cc / 'session-colours').write_text('test\tblue\n')
        for name in ('rate-limits', 'rate-limits-work', 'rate-limits.123'):
            (cc / 'cache' / name).write_text('limits\n')
        (actions / 'a.tmp').touch()
        (actions / 'b.taken.42').touch()
        snap = cc / 'cache/share-snap'
        writer = subprocess.Popen([ROOT / 'bin/cc-share-snap'], env=self.env, cwd=self.home)
        try:
            for case, expected in [('empty', b'0'), ('action', b'1'), ('legacy', b'1')]:
                if case == 'action':
                    (actions / 'new').write_text('command-body')
                if case == 'legacy':
                    (cc / 'fleet/actions').write_text('legacy-body')
                    (actions / 'new').unlink()
                for _ in range(100):
                    if snap.exists():
                        data = snap.read_bytes()
                        if b'\x01@poll\x02' + expected in data:
                            break
                    time.sleep(.02)
                else:
                    self.fail('missing queue hint for ' + case)
                self.assertNotIn(b'-body', data)
                self.assertNotIn(b'rate-limits.123', data)
                (self.home / case).write_bytes(data)
                snap.unlink()
        finally:
            writer.terminate()
            writer.wait(timeout=3)
        engine = Path('/usr/bin/wezterm')
        if not engine.exists():
            self.skipTest('requires Linux WezTerm')
        lua = (ROOT / 'wezterm.lua').read_text()
        def block(start, end):
            pos = lua.index(start)
            return lua[pos:lua.index(end, pos)]
        pieces = [
            block('local windows_snap', 'local wz_script'),
            block('local function drain_actions(', "-- wz's poke"),
            block('local rate = {', '---The first line of a rate file'),
            block('local function fast_tick()', 'fast_tick_start = function'),
            block('-- wezterm reruns this for every tab', '-- Claude: address another session'),
        ]
        config = self.home / 'test.lua'
        config.write_text((ROOT / 'tests/wsl_speed.lua').read_text().replace('-- INSERT', '\n'.join(pieces)))
        result = subprocess.run([engine, '--config-file', config, 'ls-fonts'], cwd=self.home,
                                env=self.env, capture_output=True, text=True, timeout=10)
        self.assertIn('speed fixtures passed', result.stderr, result.stderr)
        self.assertNotIn('ERROR', result.stderr, result.stderr)


if __name__ == '__main__':
    unittest.main()
