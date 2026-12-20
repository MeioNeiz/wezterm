"""Run python3 tests/bridge-check.py from the checkout.

Each test uses a disposable home. The integration case runs the repository's
wzcli against a fake WezTerm and checks the exact command. All other probes
use a stub wzcli. Windows interop and the desktop GUI need a separate host
check with ./bin/cc-bridge-check in a normal authorised WSL shell.
"""
import fcntl
import os
from pathlib import Path
import runpy
import socket
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch


BIN = Path(__file__).resolve().parents[1] / 'bin'


class BridgeCheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.cli = self.home / '.claude/bin/wzcli'
        self.cache = self.home / '.claude/cache/fleet-live'
        self.cli.parent.mkdir(parents=True)
        self.cache.parent.mkdir()
        self.env = dict(HOME=tmp.name, PATH=f'{self.cli.parent}:/usr/bin:/bin',
                        WSL_DISTRO_NAME='fixture', XDG_RUNTIME_DIR=tmp.name,
                        TMPDIR=tmp.name, WZCLI_TIMEOUT='99')
        self.stub("""echo '[{"pane_id":0,"title":"private"}]'""")

    def stub(self, body):
        self.cli.write_text('''#!/bin/bash
printf '%s\\n' "$@" "$WZCLI_TIMEOUT" >> "$HOME/calls"
''' + body + '\n')
        self.cli.chmod(0o755)

    def check(self, *messages, status=1, called=True, args=()):
        result = subprocess.run([BIN / 'cc-bridge-check', *args], env=self.env,
                                cwd=self.home, capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, status, result)
        self.assertEqual(result.stderr, '')
        self.assertNotIn('private', result.stdout)
        for message in messages:
            self.assertIn(message, result.stdout)
        calls = self.home / 'calls'
        if called:
            self.assertEqual(calls.read_text().splitlines(), ['list', '--format', 'json', '2'])
            calls.unlink()
        else:
            self.assertFalse(calls.exists())

    def test_healthy_without_roster_or_inherited_socket(self):
        self.check('Healthy connection', 'fleet-live) is missing', status=0)

    def test_real_wzcli_with_fake_wezterm(self):
        self.cli.rename(self.cli.with_name('wezterm'))
        self.cli.symlink_to(BIN / 'wzcli')
        self.env['PATH'] = str(self.cli.parent)
        # Keep the watchdog from consulting the host process table.
        for name in ('sleep', 'ps'):
            self.cli.with_name(name).symlink_to('/bin/true')
        result = subprocess.run([BIN / 'cc-bridge-check'], env=self.env, cwd=self.home,
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result)
        self.assertEqual((self.home / 'calls').read_text().splitlines(),
                         ['cli', '--no-auto-start', 'list', '--format', 'json', '2'])

    def test_wsl_discovery_preserves_piped_enter(self):
        # WSL forwards stdin even to a Windows probe that never reads it.
        # Model a stale GUI socket after a restart and a cold interop cache.
        with socket.socket(socket.AF_UNIX) as interop:
            interop.bind(str(self.home / '1_interop'))
            for pid in (101, 202):
                (self.home / f'gui-sock-{pid}').touch()
            for name, body in (
                ('qwinsta.exe', "cat >/dev/null\necho '>console user 1'"),
                ('tasklist.exe', """cat >/dev/null\necho '"wezterm-gui.exe","202"'"""),
                ('wezterm.exe', '[[ $WEZTERM_UNIX_SOCKET == */gui-sock-202 ]] || exit 1\ncat'),
            ):
                exe = self.home / name
                exe.write_text('#!/bin/bash\n' + body + '\n')
                exe.chmod(0o755)
            wrapper = (BIN.parent / 'wsl/wezterm').read_text()
            for path in ('/mnt/c/Program Files/WezTerm', '/mnt/c/Windows/System32',
                         '/mnt/c/Users/*/.local/share/wezterm', '/run/WSL'):
                wrapper = wrapper.replace(path, str(self.home))
            for payload in (b'\r', b'\x1b[A'):
                result = subprocess.run(['bash', '-c', wrapper, 'wezterm', 'cli',
                                         'send-text', '--pane-id', '11', '--no-paste'],
                                        env=self.env, input=payload, capture_output=True, timeout=5)
                self.assertEqual(result.returncode, 0, result)
                self.assertEqual(result.stdout, payload)

    def test_wrapper_cache_is_private(self):
        memo = self.home / 'wezterm-interop-sessions'
        memo.write_text('original')
        self.stub('''memo="$XDG_RUNTIME_DIR/wezterm-interop-sessions"
[[ $(<"$memo") == original ]] || exit 1
echo update > "$memo"
echo '[]' ''')
        self.check('Healthy connection', status=0)
        self.assertEqual(memo.read_text(), 'original')
        self.assertEqual(set(os.listdir(self.home)), {'.claude', memo.name})

    def test_fresh_roster_does_not_prove_connectivity(self):
        self.cache.write_text('private\n')
        before = self.cache.stat().st_mtime_ns
        self.stub('echo "wezterm: no socket in /run/WSL runs Windows programs" >&2; exit 1')
        self.check('Windows interop unavailable', 'sandbox', 'authorised WSL shell',
                   'fresh', 'discovery only')
        self.assertEqual(self.cache.stat().st_mtime_ns, before)
        self.assertEqual(self.cache.read_text(), 'private\n')

    def test_sandbox_diagnosis_needs_both_signals(self):
        check = runpy.run_path(str(BIN / 'cc-bridge-check'))['check']
        self.stub('echo "wezterm: no socket in /run/WSL runs Windows programs" >&2; exit 1')
        self.env['CODEX_THREAD_ID'] = 'fixture'
        with patch.dict(os.environ, self.env, clear=True), patch.object(Path, 'read_text') as comm:
            comm.return_value = 'codex\n'
            self.assertIn('this Codex sandbox', check(self.cli))
            comm.return_value = 'init\n'
            self.assertNotIn('this Codex sandbox', check(self.cli))

    def test_stale_roster_does_not_mask_live_reply(self):
        self.cache.touch()
        then = int(time.time()) - 30
        os.utime(self.cache, (then, then))
        self.check('Healthy connection', 'stale', 'GUI digest', status=0)

    def test_missing_path(self):
        del self.env['PATH']
        self.check('PATH is missing', called=False)

    def test_minimal_path(self):
        self.env['PATH'] = '/usr/bin:/bin:/usr/sbin:/sbin'
        self.check('missing from PATH', 'Healthy connection', status=0)

    def test_missing_wzcli(self):
        self.cli.unlink()
        self.check('~/.claude/bin/wzcli', 'fleet links', called=False)

    def test_known_errors(self):
        for message, code, expected in (
            ('sort: command not found', 1, 'PATH'),
            ('WSL ERROR: UtilBindVsockAnyPort: socket failed', 1, 'Windows interop'),
            ('wezterm: no wezterm-gui running (no live gui-sock-*)', 1, 'Open WezTerm'),
            ('wezterm: no /mnt/c/Program Files/WezTerm/wezterm.exe', 127, 'installation'),
            ('private', 1, 'wzcli failed'),
            ('private', 124, 'did not respond'),
            ('private', 143, 'did not respond'),
        ):
            with self.subTest(message=message, code=code):
                self.stub(f'echo "{message}" >&2; exit {code}')
                self.check(expected)

    def test_invalid_success(self):
        for output in ('', 'private', '{}', '[{}]', '[{"pane_id":false}]'):
            with self.subTest(output=output):
                self.stub(f"echo '{output}'")
                self.check('Invalid pane list')

    def test_hung_child_is_stopped(self):
        # The wrapper and child share a lock. Killing only the wrapper leaks it.
        self.stub('''exec 9>"$HOME/lock"
flock 9 || exit 1
sleep 10 &
wait''')
        self.check('did not respond', 'GUI')
        with (self.home / 'lock').open() as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_arguments_never_reach_the_mux(self):
        self.check('Usage', 'under 30', 'authorised WSL shell', 'Exit codes',
                   called=False, args=('--help',), status=0)
        self.check('Usage', called=False, args=('spawn',), status=2)


if __name__ == '__main__':
    unittest.main()
