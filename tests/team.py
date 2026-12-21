"""Run the team launcher with temporary homes, fake logins and no model turns."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class Team(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.bin = self.home/'.claude/bin'
        self.bin.mkdir(parents=True)
        self.project = self.home/'sample project'
        (self.project/'src').mkdir(parents=True)
        self.env = dict(HOME=str(self.home), PATH=str(self.bin), WEZTERM_PANE='23')
        self.launch = self.home/'launch'
        self.stub('cc-spawn', """printf '%s\\n' "$@" > "$HOME/launch" """)

    def stub(self, name, body):
        path = self.bin/name
        path.write_text('#!/bin/sh\nset -eu\n' + body + '\n')
        path.chmod(0o700)

    def team(self, *args, fail=False, cwd=None):
        result = subprocess.run([sys.executable, ROOT/'bin/cc-team', *args],
                                env=self.env, cwd=cwd or self.project,
                                capture_output=True, text=True, timeout=7)
        self.assertEqual(result.returncode != 0, fail, result.stderr)
        self.assertNotIn('PRIVATE', result.stderr + result.stdout)
        return result.stdout

    def claude(self):
        self.stub('claude', """[ "$*" = "auth status --json" ]
echo '{"loggedIn":true,"email":"PRIVATE"}'""")

    def codex(self):
        self.stub('codex', """[ "$*" = "login status" ]
echo 'Logged in using PRIVATE' >&2""")

    def test_login_changes_without_a_cache(self):
        self.assertIn('No confirmed login', self.team())
        self.team('chat', fail=True)
        self.claude()
        self.assertIn('chat claude\nlead claude\nworker claude', self.team())
        self.codex()
        self.assertIn('chat codex\nlead claude\nworker codex', self.team())
        (self.bin/'claude').unlink()
        self.assertIn('chat codex\nlead codex\nworker codex', self.team())
        self.assertFalse(self.launch.exists())

    def test_exact_selection_and_brief(self):
        self.claude()
        self.team('chat', '--provider', 'codex', fail=True)
        self.assertFalse(self.launch.exists())
        self.team('chat', '--ask')
        base = ['--tab', '--from', '23', '--cwd', str(self.project), '--name']
        self.assertEqual(self.launch.read_text().splitlines(),
                         base + ['sample-project-chat', '--ask', '--interactive'])
        self.codex()
        self.team('lead', '--provider', 'codex', '--name', 'review', '--',
                  '--ask', 'check the layout')
        self.assertEqual(self.launch.read_text().splitlines(),
                         base + ['review', '--codex', '--', '--ask', 'check the layout'])

    def test_project_preferences_and_explicit_override(self):
        self.claude()
        self.codex()
        (self.bin/'git').symlink_to('/usr/bin/git')
        def git(*args):
            subprocess.run(['git', *args], cwd=self.project, env=self.env, check=True)
        git('init', '-q')
        git('config', 'fleet.chat', 'claude')
        git('config', 'fleet.lead', 'codex')
        self.assertIn('chat claude\nlead codex', self.team(cwd=self.project/'src'))
        self.team('lead', '--provider', 'claude')
        self.assertNotIn('--codex', self.launch.read_text())
        self.launch.unlink()
        git('config', 'fleet.provider', 'claude')
        self.assertIn('codex disabled', self.team())
        self.team('worker')
        self.assertNotIn('--codex', self.launch.read_text())
        self.launch.unlink()
        (self.bin/'claude').unlink()
        self.team('lead', fail=True)
        git('config', '--unset', 'fleet.provider')
        git('config', 'fleet.lead', 'typo')
        self.team('lead', fail=True)
        self.assertFalse(self.launch.exists())

    def test_no_launch_on_ambiguous_or_missing_logins(self):
        self.stub('claude', """echo '{"loggedIn":false}'; exit 1""")
        self.stub('codex', 'echo "Not logged in" >&2; exit 1')
        self.assertIn('claude signed out | codex signed out', self.team())
        self.stub('claude', 'echo PRIVATE')
        self.stub('codex', 'echo PRIVATE >&2; exit 2')
        self.assertIn('claude unknown | codex unknown', self.team())
        self.team('lead', fail=True)
        self.assertFalse(self.launch.exists())

    def test_project_account_selection(self):
        self.env['CLAUDE_CONFIG_DIR'] = '/wrong'
        self.stub('cc-account', """[ "$*" = "env --new" ]
echo 'CLAUDE_CONFIG_DIR=/project profile'""")
        self.stub('claude', """
[ "${CLAUDE_CONFIG_DIR:-/project profile}" = "/project profile" ]
echo '{"loggedIn":true}'""")
        self.assertIn('claude signed in', self.team())
        self.stub('cc-account', "printf '%s\\n' -u CLAUDE_CONFIG_DIR")
        self.assertIn('claude signed in', self.team())
        self.stub('cc-account', 'echo PRIVATE; exit 1')
        self.assertIn('claude unknown', self.team())

    def test_slow_probe_does_not_block_other_provider(self):
        self.stub('claude', 'exec /bin/sleep 10')
        self.codex()
        self.team('lead')
        self.assertIn('--codex', self.launch.read_text())


if __name__ == '__main__':
    unittest.main(verbosity=2)
