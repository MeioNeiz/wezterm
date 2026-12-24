"""Which T3 project a folder runs in, and which is added. No T3.
python3 -B tests/t3_projects.py"""
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent/'fleet'))
import t3_new  # noqa: E402
import t3_spawn  # noqa: E402

T3 = '''#!/bin/bash
[[ -e $HOME/t3.fails ]] && { echo "T3 says no" >&2; exit 1; }
printf '%s\\n' "${@: -1}" >>"$HOME/added"
'''


class Projects(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()/'me'
        self.repo = self.home/'code/api'
        self.wt = self.home/'.trees/deep/er/api-fix'
        for d in (self.repo/'src', self.home/'notes', self.wt.parent):
            d.mkdir(parents=True)
        git = ['git', '-C', self.repo, '-c', 'user.name=x', '-c', 'user.email=x@example.invalid']
        for args in (['init', '-q'], ['commit', '-q', '--allow-empty', '-m', 'x'],
                     ['worktree', 'add', '-q', self.wt]):
            subprocess.run([*git, *args], check=True, capture_output=True)
        (self.home/'t3').write_text(T3)
        (self.home/'t3').chmod(0o755)
        change = mock.patch.dict(os.environ, HOME=str(self.home))
        change.start()
        self.addCleanup(change.stop)
        self.client = types.SimpleNamespace(t3=str(self.home/'t3'), base='/base')
        self.known = []

    def read(self):
        path = self.home/'added'
        roots = [*self.known, *(path.read_text().split('\n')[:-1] if path.exists() else ())]
        return types.SimpleNamespace(projects={
            str(r): {'id': str(r), 'workspaceRoot': str(r)} for r in roots})

    def root(self, cwd):
        return t3_spawn.project(t3_spawn.added(self.client, self.read, cwd), cwd)[1]

    def test_a_repository_is_its_own(self):
        self.known = [self.home]
        for cwd in (self.repo, self.repo/'src', self.wt):
            self.assertEqual(self.root(cwd), self.repo)
        self.assertEqual((self.home/'added').read_text(), f'{self.repo}\n')

    def test_a_worktree_under_a_known_home(self):
        self.known = [self.home, self.repo]
        self.assertEqual(self.root(self.wt), self.repo)
        self.assertFalse((self.home/'added').exists())

    def test_any_other_folder_is_the_home_one(self):
        self.assertEqual(self.root(self.home/'notes'), self.home)
        self.assertEqual(self.root(self.home), self.home)
        self.assertEqual((self.home/'added').read_text(), f'{self.home}\n')
        self.assertEqual(json.loads((self.home/'t3.json').read_text()),
                         {'ignoreRepositories': ['.']})

    def test_his_own_t3_json_stays(self):
        (self.home/'t3.json').write_text('{}')
        self.root(self.home)
        self.assertEqual((self.home/'t3.json').read_text(), '{}')

    def test_a_project_around_a_repository_stays_its_project(self):
        self.known = [self.home/'code']
        self.assertEqual(self.root(self.repo), self.home/'code')

    def test_outside_home(self):
        other = self.home.parent/'mnt'
        other.mkdir()
        for cwd in (other, self.home.parent, Path('/')):
            self.assertEqual(self.root(cwd), self.home)
        self.assertEqual((self.home/'added').read_text(), f'{self.home}\n')
        repo = other/'api'
        subprocess.run(['git', 'init', '-q', repo], check=True)
        self.assertEqual(self.root(repo), repo)

    def test_t3_refuses(self):
        (self.home/'t3.fails').touch()
        with self.assertRaisesRegex(t3_spawn.No, 'T3 says no'):
            self.root(self.repo)
        self.known = [self.home]
        self.assertEqual(self.root(self.repo), self.home)

    def git(self, folder, *args):
        subprocess.run(['git', '-C', folder, '-c', 'user.name=x', '-c', 'user.email=x@example.invalid',
                        '-c', 'protocol.file.allow=always', *args], check=True, capture_output=True)

    def test_a_worktree_inside_another_project(self):
        other = self.home/'code/web'
        other.mkdir()
        self.git(other, 'init', '-q')
        self.git(self.repo, 'worktree', 'add', '-q', other/'tmp/api-2')
        for known in ([other], [self.home, other], [other, self.repo]):
            self.known = known
            self.assertEqual(self.root(other/'tmp/api-2'), self.repo, known)

    def test_a_project_on_part_of_a_repository(self):
        self.known = [self.repo, self.repo/'src', self.wt]
        self.assertEqual(self.root(self.repo/'src'), self.repo/'src')
        self.assertEqual(self.root(self.wt), self.wt)

    def test_a_submodule_is_in_the_project_around_it(self):
        whole = self.home/'code/whole'
        whole.mkdir()
        self.git(whole, 'init', '-q')
        self.git(whole, 'submodule', 'add', '-q', self.repo, 'lib/api')
        self.known = [self.home]
        self.assertEqual(self.root(whole/'lib/api'), whole)

    def test_a_repository_around_the_home_folder(self):
        self.git(self.home.parent, 'init', '-q')
        self.assertEqual(self.root(self.home/'notes'), self.home)
        self.assertEqual(self.root(self.repo), self.repo)

    def test_a_home_that_cannot_be_written(self):
        with mock.patch.object(Path, 'write_text', side_effect=PermissionError('read-only')), \
                self.assertRaisesRegex(t3_spawn.No, 'read-only'):
            self.root(self.home/'notes')

    def starts(self, signed_in=True):
        """What a launch and a typed `claude` find at T3"""
        model = dict(instance='claudeAgent', model='claude-opus-5-6', name='Opus', options=[])
        config = dict(providers=[dict(instanceId='claudeAgent', enabled=signed_in)])
        self.client.models = lambda: [model]
        self.client.call = lambda name, body: config
        self.client.command = mock.Mock()
        for module in (t3_spawn, t3_new):
            soon = mock.patch.object(module, 'wait_until', lambda what, *a: what())
            soon.start()
            self.addCleanup(soon.stop)

    def launch(self, **options):
        test = self

        class T3:
            client = self.client

            @property
            def shell(self):
                return types.SimpleNamespace(projects=test.read().projects, rows=lambda: [
                    dict(id='thread:abcdef', title='held')])
        given = dict(provider='claude', cwd=str(self.repo), home='', name='', model='', effort='',
                     worktree=None, base='', access='full-access')
        return t3_spawn.make(T3(), types.SimpleNamespace(**{**given, **options}))

    def typed(self):
        app = mock.Mock(client=self.client)
        app.accounts.new.return_value = ''
        app.accounts.homes = {}
        app.shell = types.SimpleNamespace(projects={}, threads={})

        def shell(client):
            return types.SimpleNamespace(projects=self.read().projects, threads={})
        args = types.SimpleNamespace(new='claude', account='', model='', effort='', thread='')
        with mock.patch.object(t3_new, 'shell', shell), \
                mock.patch.object(Path, 'cwd', lambda: self.repo/'src'):
            return t3_new.prepare(app, args), app

    def test_a_start_that_fails_leaves_no_project(self):
        self.starts()
        for wrong in (dict(name='held'), dict(model='gone'), dict(worktree='a b')):
            with self.assertRaises(t3_spawn.No):
                self.launch(**wrong)
        self.starts(signed_in=False)
        with self.assertRaises(t3_spawn.No):
            self.launch()
        self.assertIn('not signed in', self.typed()[0])
        self.assertFalse((self.home/'added').exists())

    def test_a_start_is_in_the_project_just_made(self):
        self.starts()
        self.client.call = mock.Mock(side_effect=self.client.call)
        self.launch(worktree='new')
        asked = self.client.call.call_args.args[1]
        self.assertEqual((asked['projectId'], asked['workspaceStrategy']['worktreePath']),
                         (str(self.repo), str(self.repo/'.claude/worktrees/new')))
        (self.home/'added').unlink()
        why, app = self.typed()
        self.assertEqual(why, '')
        found = app.open_new.call_args.args[0]
        self.assertEqual((found['project'], found['folder']), (str(self.repo), str(self.repo/'src')))


if __name__ == '__main__':
    unittest.main()
