"""Run with python3 -B tests/workflows.py. No model turns or real user state."""
import json
import os
from pathlib import Path
import runpy
import select
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
INSTALL = REPO/'wsl/codex-workflows'
SKILLS = REPO/'.agents/skills'
MANUAL = {'diagnose', 'retro', 'grill'}
AUTOMATIC = {'context-review', 'context-layers', 'wezterm-fleet', 'josearch'}


class Workflows(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = home = Path(temp.name)
        self.guide = home/'.codex/AGENTS.md'
        self.guide.parent.mkdir()
        self.guide.write_bytes(b'Personal rules\r\nNo final newline')
        self.guide.chmod(0o640)
        self.links = home/'.agents/skills'
        self.repo = home/'another checkout'
        self.repo.mkdir()
        self.env = dict(HOME=str(home), CODEX_HOME=str(home/'.codex'),
                        PATH=os.environ['PATH'])
        self.command('git', 'init', '-q')

    def command(self, *args, fail=False, cwd=None):
        result = subprocess.run(args, cwd=cwd or self.repo, env=self.env, text=True,
                                capture_output=True, timeout=15)
        self.assertEqual(bool(result.returncode), fail, result.stderr)
        return result.stdout

    def test_round_trip(self):
        before = self.guide.read_bytes()
        self.command(INSTALL)
        self.assertEqual(self.guide.read_bytes(), before)
        self.assertFalse(self.links.exists())
        self.command(INSTALL, '--install')
        installed = self.guide.read_bytes()
        self.assertTrue(installed.startswith(before))
        self.assertEqual(self.guide.stat().st_mode & 0o777, 0o640)
        self.assertEqual({p.name for p in self.links.iterdir()}, MANUAL | AUTOMATIC)
        for link in self.links.iterdir():
            self.assertEqual(link.readlink(), SKILLS/link.name)
        self.command(INSTALL, '--install')
        self.assertEqual(self.guide.read_bytes(), installed)
        self.guide.write_bytes(installed + b'\nLater addition')
        self.command(INSTALL, '--remove')
        self.command(INSTALL, '--remove')
        self.assertEqual(self.guide.read_bytes(), before + b'\nLater addition')
        self.assertEqual(list(self.links.iterdir()), [])

    def test_preflight_conflicts(self):
        before = self.guide.read_bytes()
        self.links.mkdir(parents=True)
        conflict = self.links/'wezterm-fleet'
        conflict.symlink_to('/missing-target')
        self.command(INSTALL, '--install', fail=True)
        self.assertEqual(list(self.links.iterdir()), [conflict])
        self.assertEqual(self.guide.read_bytes(), before)
        conflict.unlink()
        override = self.guide.with_name('AGENTS.override.md')
        override.write_text('override')
        self.command(INSTALL, '--install', fail=True)
        override.unlink()
        self.guide.rename(override)
        self.guide.symlink_to(override)
        self.command(INSTALL, '--remove', fail=True)
        self.assertEqual(override.read_bytes(), before)
        self.assertFalse(list(self.links.iterdir()))

    def test_preserve_changes_inside_managed_files(self):
        self.command(INSTALL, '--install')
        before = self.guide.read_bytes()
        edited = before.replace(b'<!-- wezterm-workflows -->', b'<!-- edited -->')
        self.guide.write_bytes(edited)
        self.command(INSTALL, '--remove', fail=True)
        self.assertEqual(self.guide.read_bytes(), edited)
        self.guide.write_bytes(before)
        changed = self.links/'retro'
        changed.unlink()
        changed.mkdir()
        self.command(INSTALL, '--remove', fail=True)
        self.assertTrue(changed.is_dir())
        self.assertEqual(self.guide.read_bytes(), before)
        self.assertEqual(len(list(self.links.iterdir())), 7)

    def test_guide_write_failure_rolls_back_links(self):
        main = runpy.run_path(str(INSTALL))['main']
        before = self.guide.read_bytes()
        with patch.dict(os.environ, self.env, clear=True), \
                patch('sys.argv', [str(INSTALL), '--install']), \
                patch('os.replace', side_effect=OSError('fixture write failure')):
            with self.assertRaisesRegex(OSError, 'fixture write failure'):
                main()
        self.assertEqual(list(self.links.iterdir()), [])
        self.assertEqual(self.guide.read_bytes(), before)

    def test_rule_selection(self):
        self.command(INSTALL, '--install')
        script = self.links/'context-layers/scripts/rules.py'
        shutil.copytree(REPO/'.claude/rules', self.repo/'.claude/rules')

        def rules(*paths):
            output = self.command('python3', script, *paths)
            return {Path(p).stem for p in output.splitlines()}

        fallback = self.command('python3', '-S', script, 'bin/cc-board')
        self.assertIn('shell-scripts.md', fallback)
        self.assertIn('screen.md', fallback)
        if self.command('python3', '-c', 'import importlib.util as u; '
                        'print(u.find_spec("yaml") is not None)').strip() != 'True':
            self.skipTest('PyYAML needed for selective matching')
        self.assertEqual(rules('bin/cc-board'), {'screen', 'shell-scripts'})
        self.assertEqual(rules('wezterm.lua'), {'screen', 'wezterm-lua'})
        self.assertEqual(rules('toast/cc-toast.swift'), {'screen', 'toast'})
        self.assertEqual(rules('setup-windows.ps1'), {'wezterm-lua'})
        self.assertFalse(rules('docs/INDEX.md'))
        nested = self.repo/'bin/.claude/rules'
        nested.mkdir(parents=True)
        (nested/'read.md').write_text('---\npaths: ["**/*.py"]\n---\n')
        (nested/'all.md').write_text('Always')
        self.assertEqual(rules('bin/child/a.py', 'bin/b.py'), {'shell-scripts', 'read', 'all'})
        self.assertEqual(rules('bin/cc-fleet'), {'shell-scripts', 'screen', 'all'})
        self.command('python3', script, '../outside', fail=True)

    def test_missing_reference_and_incomplete_skill(self):
        self.command(INSTALL, '--install')
        script = self.links/'context-review/scripts/check.py'
        page = self.repo/'AGENTS.md'
        page.write_text('[Notes](docs/notes.md#next)\n```\n[Example](missing)\n```\n')
        skill = self.repo/'.agents/skills/local/SKILL.md'
        skill.parent.mkdir(parents=True)
        skill.write_text('---\nname: local\n---\n')
        output = self.command('python3', script, fail=True)
        self.assertIn('AGENTS.md:1', output)
        self.assertIn('missing description', output)
        (self.repo/'docs').mkdir()
        (self.repo/'docs/notes.md').write_text('# Next\n')
        skill.write_text('---\nname: local\ndescription: Read notes\n---\n')
        self.assertIn('2 Codex pages checked, 0 findings', self.command('python3', script))

    @unittest.skipUnless(shutil.which('codex'), 'Codex CLI needed')
    def test_native_discovery(self):
        self.command(INSTALL, '--install')
        for cwd in (self.repo, REPO):
            prompt = self.command('codex', 'debug', 'prompt-input', cwd=cwd)
            for name in AUTOMATIC:
                self.assertEqual(prompt.count('/'+name+'/SKILL.md'), 1, name)
            for name in MANUAL:
                self.assertNotIn('/'+name+'/SKILL.md', prompt)
            style = (REPO/'fleet/working-style.md').read_text()
            self.assertEqual(prompt.count(json.dumps(style)[1:-1]), 1)
        with subprocess.Popen(['codex', 'app-server'], env=self.env, cwd=self.repo,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, bufsize=0) as server:
            def request(i, method, params):
                message = dict(jsonrpc='2.0', method=method, params=params)
                if i is not None:
                    message['id'] = i
                server.stdin.write((json.dumps(message)+'\n').encode())
                if i is None:
                    return
                while select.select([server.stdout], [], [], 8)[0]:
                    reply = json.loads(server.stdout.readline())
                    if reply.get('id') == i:
                        self.assertNotIn('error', reply)
                        return reply['result']
                self.fail(f'No response to {method}')

            try:
                request(0, 'initialize', dict(clientInfo=dict(name='fixture', version='1')))
                request(None, 'initialized', {})
                data, = request(1, 'skills/list', dict(cwds=[str(self.repo)]))['data']
                self.assertFalse(data['errors'])
                self.assertEqual({s['name'] for s in data['skills']
                                  if s['scope'] == 'user' and s['enabled']},
                                 MANUAL | AUTOMATIC)
            finally:
                server.terminate()


if __name__ == '__main__':
    unittest.main(verbosity=2)
