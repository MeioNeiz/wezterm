"""Launch-only account exclusions. Fake home, no mux, CLI dry runs only."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SID = '11111111-1111-4111-8111-111111111111'


class SpawnHold(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.env = dict(HOME=str(home), SHELL='/bin/bash', PATH='/usr/bin:/bin')
        self.project = home / 'project'
        self.tree = self.project / '.claude/worktrees/worker'
        self.tree.mkdir(parents=True)
        self.other = home / 'project-two'
        self.other.mkdir()
        account = home / '.claude'
        tools = account / 'bin'
        tools.mkdir(parents=True)
        (tools / 'cc-account').symlink_to(ROOT / 'bin/cc-account')
        for name in ('cc-codex', 'cc-roster', 'wzcli'):
            stub = tools / name
            stub.write_text('#!/bin/sh\nexit 0\n')
            if name == "wzcli":
                stub.write_text("#!/bin/sh\necho []\n")
            stub.chmod(0o755)
        (account / 'accounts').write_text(
            'personal ~/.claude - *\nwork ~/.claude-work - ~/project-two\n')
        (account / 'account-limits').write_text(
            'work ~/project no-spawn\nwork * 5h 99 90\n')

    def launch(self, folder, account, *args):
        return subprocess.run([ROOT / 'bin/cc-spawn', '--dry-run', '--window',
                               '--workspace', 'fixture',
                               '--cwd', folder, '--account', account, *args],
                              env=self.env, cwd=folder, text=True,
                              capture_output=True, timeout=6)

    def test_hold(self):
        for folder, args in [(self.project, ['--name', 'test', '--', 'hi']),
                             (self.tree, ['--resume', SID]),
                             (self.tree, ['--replace', '12', '--resume', SID])]:
            with self.subTest(folder=folder, args=args):
                result = self.launch(folder, 'work', *args)
                self.assertIn('new work sessions paused', result.stderr)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn('would spawn', result.stdout)

    def test_other_starts(self):
        for folder, account in [(self.other, 'work'), (self.tree, 'personal')]:
            result = self.launch(folder, account, '--name', 'test', '--', 'hi')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('would spawn', result.stdout)


if __name__ == '__main__':
    unittest.main()
