"""Check local Codex discovery in a disposable repository without a model turn."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
SKILL = Path('.agents/skills/wezterm-fleet')


@unittest.skipUnless(shutil.which('codex'), 'local Codex CLI needed')
class Instructions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = home = Path(temp.name)
        self.repo = repo = home/'repo'
        (repo/'.git').mkdir(parents=True)
        (repo/'bin').mkdir()
        (home/'.codex').mkdir()
        (home/'.codex/AGENTS.md').write_text('personal-marker')
        (home/'.codex/config.toml').write_text(
            'project_doc_fallback_filenames = ["CLAUDE.md"]\n')
        (repo/'CLAUDE.md').write_text('claude-marker')
        (repo/'bin/AGENTS.md').write_text('bin-marker')
        shutil.copy(REPO/'AGENTS.md', repo)
        shutil.copytree(REPO/SKILL, repo/SKILL)

    def prompt(self, cwd):
        env = dict(HOME=str(self.home), CODEX_HOME=str(self.home/'.codex'),
                   PATH=os.environ['PATH'])
        result = subprocess.run(['codex', 'debug', 'prompt-input'], env=env,
                                cwd=cwd, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        return '\n'.join(part.get('text', '') for item in json.loads(result.stdout)
                         for part in item.get('content', []) if isinstance(part, dict))

    def test_start_directory_and_fallback(self):
        for cwd in (self.repo, self.repo/'bin'):
            prompt = self.prompt(cwd)
            self.assertIn('personal-marker', prompt)
            self.assertIn((REPO/'AGENTS.md').read_text().strip(), prompt)
            self.assertEqual('bin-marker' in prompt, cwd.name == 'bin')
            self.assertNotIn('claude-marker', prompt)
            self.assertIn('wezterm-fleet/SKILL.md', prompt)
        (self.repo/'AGENTS.md').unlink()
        self.assertIn('claude-marker', self.prompt(self.repo))

    def test_personal_skill_link(self):
        link = self.home/SKILL
        link.parent.mkdir(parents=True)
        link.symlink_to(self.repo/SKILL, target_is_directory=True)
        other = self.home/'other'
        (other/'.git').mkdir(parents=True)
        self.assertIn('wezterm-fleet/SKILL.md', self.prompt(other))
        link.unlink()
        self.assertNotIn('wezterm-fleet/SKILL.md', self.prompt(other))


if __name__ == '__main__':
    unittest.main(verbosity=2)
