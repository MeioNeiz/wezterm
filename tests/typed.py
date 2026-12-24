"""shell/agents.zsh: what a typed claude or codex starts, with a stand-in for every program.
python3 -B tests/typed.py"""
import os
import pty
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FILE = REPO/'shell/agents.zsh'
STUB = '#!/bin/bash\n{ printf %s "${0##*/}"; printf "|%s" "$@"; echo; } >>"$HOME/ran"\n'
ZSH = shutil.which('zsh')


@unittest.skipUnless(ZSH, 'needs zsh')
class Typed(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.bin = self.home/'.claude/bin'
        self.bin.mkdir(parents=True)
        for name in ('claude', 'codex', 'cc-codex'):
            self.stub(name, STUB)
        self.ui(0)
        self.stub('cc-account', '#!/bin/bash\n[[ $2 == broken ]] && exit 1\n'
                                'printf "%s\\n" -u GONE "ACCOUNT=${2/--cwd/folder}"\n')
        self.stub('claude', STUB + 'echo "env|$ACCOUNT|$TERM_PROGRAM|${GONE-unset}" >>"$HOME/ran"\n')
        self.put('.claude/accounts', 'one ~/.claude\ntwo ~/.claude-two\nbroken x\n')
        self.default('claude codex')

    def put(self, name, text):
        path = self.home/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def stub(self, name, text):
        self.put(f'.claude/bin/{name}', text)
        (self.bin/name).chmod(0o755)

    def ui(self, code):
        self.stub('cc-t3-ui', STUB + f'exit {code}\n')

    def default(self, text):
        self.put('.config/wezterm/t3-default', text + '\n')

    def run_(self, line, tty=True, **env):
        (self.home/'ran').unlink(missing_ok=True)
        env = dict(HOME=str(self.home), PATH=f'{self.bin}:/usr/bin:/bin', GONE='here',
                   TERM='xterm', **env)
        ends = pty.openpty() if tty else ()
        out = ends[1] if tty else subprocess.PIPE
        # stderr by itself: these functions have nothing to complain about
        r = subprocess.run([ZSH, '-f', '-c', f'source {FILE}\n{line}'], env=env, cwd=self.home,
                           stdin=out if tty else subprocess.DEVNULL, stdout=out,
                           stderr=subprocess.PIPE, text=True, timeout=20)
        for fd in ends:
            os.close(fd)
        self.err, self.code = r.stderr, r.returncode
        ran = self.home/'ran'
        return ran.read_text().splitlines() if ran.exists() else []

    def native(self, line, *args, account='folder', **kw):
        self.assertEqual(self.run_(line, **kw), [
            '|'.join(('claude', '--dangerously-skip-permissions', *args)),
            f'env|{account}|kitty|unset'], line)
        self.assertEqual(self.err, '')

    def test_into_t3(self):
        for line, want in (
                ('claude', 'claude'),
                ('codex', 'codex'),
                ('claude --codex', 'codex'),
                ('claude --model codex', 'codex'),
                ('claude --account codex', 'codex'),
                ('claude --two', 'claude|--account|two'),
                ('claude --account two --effort high', 'claude|--account|two|--effort|high'),
                ('claude --model opus "do this now"', 'claude|--model|opus|--|do this now'),
                ('codex "do this; and \\$that"', 'codex|--|do this; and $that')):
            self.assertEqual(self.run_(line), ['cc-t3-ui|--new|' + want], line)
            self.assertEqual((self.err, self.code), ('', 0), line)

    def test_flags_t3_does_not_know_stay_native(self):
        self.native('claude --resume abc', '--resume', 'abc')
        self.native('claude -p "say hi there"', '-p', 'say hi there')
        self.native('claude mcp list', 'mcp', 'list')
        self.native('claude update', 'update')
        self.native('claude --two --resume abc', '--resume', 'abc', account='two')
        self.native('claude --model opus --resume abc', '--model', 'opus', '--resume', 'abc')
        self.assertEqual(self.run_('codex exec "a b"'), ['codex|exec|a b'])
        self.assertEqual(self.run_('codex resume abc'), ['cc-codex|run|resume|abc'])

    def test_native_when_asked(self):
        self.native('claude --native')
        self.native('claude --native "do this now"', 'do this now')
        self.assertEqual(self.run_('codex --native'), ['cc-codex|run'])
        self.assertEqual(self.run_('claude --native --codex --effort low'),
                         ['cc-codex|run|-c|model_reasoning_effort=low'])

    def test_the_switch(self):
        self.default('claude, handover')
        self.assertEqual(self.run_('codex'), ['cc-codex|run'])
        self.assertEqual(self.run_('claude'), ['cc-t3-ui|--new|claude'])
        self.default('handover')
        self.native('claude')
        (self.home/'.config/wezterm/t3-default').unlink()
        self.native('claude')

    def test_an_agents_shell_or_a_pipe_is_native(self):
        for key in ('CLAUDECODE', 'CODEX_THREAD_ID', 'T3CODE_THREAD_ID'):
            self.native('claude', **{key: '1'})
        self.native('claude', tty=False)

    def test_only_3_goes_on_to_a_native_one(self):
        self.ui(3)
        ran = self.run_('claude "do this now"')
        self.assertEqual(ran[:2], ['cc-t3-ui|--new|claude|--|do this now',
                                   'claude|--dangerously-skip-permissions|do this now'])
        self.ui(1)
        self.assertEqual(self.run_('claude "do this now"'),
                         ['cc-t3-ui|--new|claude|--|do this now'])

    def test_no_accounts_file(self):
        (self.home/'.claude/accounts').unlink()
        self.assertEqual(self.run_('claude'), ['cc-t3-ui|--new|claude'])
        self.assertEqual(self.err, '')
        self.native('claude --native')

    def test_refusals_start_nothing(self):
        self.assertEqual(self.run_('claude --native --codex --account two'), [])
        self.assertEqual(self.code, 2)
        self.assertEqual(self.run_('claude --native --model'), [])
        self.assertEqual(self.code, 2)
        self.assertEqual(self.run_('claude --native --broken'), [])
        self.assertEqual(self.code, 1)

    def test_sourcing_it_starts_nothing(self):
        self.assertEqual((self.run_('true'), self.err, self.code), ([], '', 0))


if __name__ == '__main__':
    unittest.main()
