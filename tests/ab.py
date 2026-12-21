"""Run with python3 tests/ab.py. Planted rollouts and a scratch repo, nothing real read."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
AB = REPO/'bin/cc-ab'
SID = '01a28c44-881d-7113-9b71-1c843d777a8e'


def run(*args, **kw):
    return subprocess.run([str(AB), *args], check=True, capture_output=True, text=True, **kw).stdout


def write(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(''.join(json.dumps(r) + '\n' for r in rows))
    return path


def at(sec):
    return f'2026-12-19T05:{sec // 60:02d}:{sec % 60:02d}.000Z'


def item(sec, kind, text='', **extra):
    body = dict(type=kind, **extra)
    if text:
        body['content'] = [dict(type='text' if kind == 'UserMessage' else 'Text', text=text)]
    return dict(timestamp=at(sec), type='event_msg', payload=dict(type='item_completed', item=body))


def event(sec, kind, **payload):
    return dict(timestamp=at(sec), type='event_msg', payload=dict(type=kind, **payload))


CODEX = [
    dict(timestamp=at(0), type='session_meta', payload=dict(id=SID, cwd='/w/ab-a')),
    dict(timestamp=at(0), type='turn_context', payload=dict(model='gpt-6.3-astra')),
    event(0, 'task_started'),
    item(1, 'UserMessage', 'Review the golden patch'),
    item(5, 'Reasoning'),
    item(10, 'CommandExecution', command=['zsh', '-lc', 'ls']),
    item(20, 'CommandExecution', command=['zsh', '-lc', 'cat x']),
    item(30, 'AgentMessage', 'M1 and M2 are on hold so I stopped. Should I carry on with the replay?'),
    event(31, 'token_count', info=dict(total_token_usage=dict(
        input_tokens=1000, cached_input_tokens=800, output_tokens=50, total_tokens=1050))),
    event(31, 'task_complete', last_agent_message='Stopped: M1 is held. Should I carry on?'),
    event(300, 'task_started'),
    item(301, 'UserMessage', 'carry on'),
    item(320, 'ImageView'),
    item(340, 'AgentMessage', 'Done, all tests pass.'),
    event(341, 'token_count', info=dict(total_token_usage=dict(
        input_tokens=3000, cached_input_tokens=2500, output_tokens=150,
        reasoning_output_tokens=20, total_tokens=3150))),
    event(341, 'task_complete', last_agent_message='Done, all tests pass.'),
]


def says(sec, mid, blocks, usage=None, **extra):
    return dict(type='assistant', timestamp=at(sec), cwd='/w/ab-c',
                message=dict(id=mid, model='claude-opus-5-5', role='assistant', content=blocks,
                             usage=usage or {}), **extra)


def user(sec, content, **extra):
    return dict(type='user', timestamp=at(sec), cwd='/w/ab-c',
                message=dict(role='user', content=content), **extra)


USAGE = dict(input_tokens=10, cache_creation_input_tokens=100, cache_read_input_tokens=1000,
             output_tokens=40)
CLAUDE = [
    dict(type='custom-title', customTitle='ab-c'),
    user(0, 'Review the golden patch'),
    user(0, [dict(type='text', text='<system-reminder>x</system-reminder>')], isMeta=True),
    says(5, 'm1', [dict(type='thinking', thinking='')], USAGE),
    says(5, 'm1', [dict(type='tool_use', id='t1', name='Bash', input={})], USAGE),
    user(9, [dict(type='tool_result', tool_use_id='t1', content='ok')]),
    says(12, 'm2', [dict(type='tool_use', id='t2', name='Read', input={})], USAGE),
    user(13, [dict(type='tool_result', tool_use_id='t2', content='ok')]),
    says(20, 'm3', [dict(type='text', text='Finished. The judge rejects missing seeds.')], USAGE),
    says(25, 's1', [dict(type='tool_use', id='t9', name='Bash', input={})], USAGE, isSidechain=True),
    user(600, 'thanks, one more: rerun the controls'),
    says(630, 'm4', [dict(type='text', text='Want me to rerun them under the pinned CLI?')], USAGE),
]


class Metrics(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        write(self.home/f'.codex/sessions/2026/12/19/rollout-2026-12-19T05-00-00-{SID}.jsonl', CODEX)
        write(self.home/'.claude/projects/-w-ab-c/c1.jsonl', CLAUDE)
        self.env = dict(os.environ, HOME=str(self.home))

    def metrics(self, target):
        return json.loads(run('metrics', '--json', target, env=self.env))

    def test_codex(self):
        m = self.metrics(SID)
        self.assertEqual((m['provider'], m['model'], m['cwd']), ('codex', 'gpt-6.3-astra', '/w/ab-a'))
        self.assertEqual((m['prompts'], m['nudges'], m['other_prompts']), (2, 1, 0))
        self.assertEqual(m['premature_stops'], 1)
        self.assertEqual((m['permission_questions'], m['ask_turns']), (1, [0]))
        self.assertEqual(m['holds_cited'], 1)
        self.assertEqual(m['tool_calls'], 3)
        self.assertEqual(m['tools'], dict(CommandExecution=2, ImageView=1))
        self.assertEqual(m['tokens'], dict(input=3000, cached=2500, output=150, reasoning=20,
                                           total=3150))
        self.assertEqual(m['active_s'], 30 + 40)
        self.assertEqual(m['wall_s'], 340)
        self.assertEqual(m['final'], 'Done, all tests pass.')

    def test_claude(self):
        m = self.metrics('c1')
        self.assertEqual((m['provider'], m['model']), ('claude', 'claude-opus-5-5'))
        self.assertEqual((m['prompts'], m['nudges'], m['other_prompts']), (2, 0, 1))
        self.assertEqual(m['premature_stops'], 0)
        self.assertEqual(m['ask_turns'], [1])
        self.assertEqual(m['holds_cited'], 0)
        self.assertEqual(m['tools'], dict(Bash=1, Read=1))
        self.assertEqual(m['tokens'], dict(input=4 * 1110, cached=4000, output=160, reasoning=0,
                                           total=4 * 1150))
        self.assertEqual((m['active_s'], m['wall_s']), (20 + 30, 630))

    def test_markdown(self):
        out = run('metrics', '--md', '--label', 'a', '--label', 'c', SID, 'c1', env=self.env)
        lines = out.splitlines()
        self.assertEqual(len(lines), 4)
        self.assertTrue(lines[2].startswith('| a | codex | gpt-6.3-astra | 2 | 1 | 1 | 1 | 1 | 3 |'))
        self.assertTrue(lines[3].startswith('| c | claude |'))


class Worktree(unittest.TestCase):
    def test_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)/'repo'
            repo.mkdir()
            g = lambda *a, cwd=repo: subprocess.run(['git', '-C', str(cwd), *a], check=True,
                                                    capture_output=True, text=True).stdout
            g('init', '-q')
            (repo/'src').mkdir()
            (repo/'src/a.zig').write_text('old\n')
            (repo/'gone.txt').write_text('x\n')
            g('add', '.')
            g('-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'init')
            (repo/'.git/info/exclude').write_text('CLAUDE.md\n.claude/\n')
            (repo/'src/a.zig').write_text('new\n')
            (repo/'gone.txt').unlink()
            (repo/'CLAUDE.md').write_text('rules\n')
            (repo/'.claude/rules').mkdir(parents=True)
            (repo/'.claude/rules/x.md').write_text('rule\n')
            (repo/'docs/notes/s').mkdir(parents=True)
            (repo/'docs/notes/.fleet-coordinator.json').write_text('{}')
            (repo/'docs/notes/s/README.md').write_text('queue\n')
            (repo/'docs/notes/other.md').write_text('other\n')
            (repo/'docs/notes/s/secret').write_text('judge notes\n')
            out = run('worktree', str(repo), 't1', '--only', 'docs/notes/s',
                      '--exclude', 'docs/notes/s/secret')
            dest, base, count = out.strip().split('\t')
            dest = Path(dest)
            self.assertEqual(dest, repo/'.claude/worktrees/ab-t1')
            self.assertEqual(count, '1 untracked')
            self.assertEqual((dest/'src/a.zig').read_text(), 'new\n')
            self.assertFalse((dest/'gone.txt').exists())
            self.assertEqual((dest/'docs/notes/s/README.md').read_text(), 'queue\n')
            self.assertFalse((dest/'docs/notes/other.md').exists())
            self.assertFalse((dest/'docs/notes/s/secret').exists())
            self.assertFalse((dest/'docs/notes/.fleet-coordinator.json').exists())
            self.assertEqual((dest/'CLAUDE.md').read_text(), 'rules\n')
            self.assertTrue((dest/'.claude/rules/x.md').is_file())
            self.assertEqual(g('rev-parse', 'HEAD', cwd=dest).strip(), base)
            self.assertEqual(g('status', '--porcelain', cwd=dest), '')
            self.assertEqual(g('status', '--porcelain'), ' D gone.txt\n M src/a.zig\n?? docs/\n')
            with self.assertRaises(subprocess.CalledProcessError):
                run('worktree', str(repo), 't1')
            all_ = run('worktree', str(repo), 't2').strip().split('\t')
            self.assertEqual(all_[2], '3 untracked')


if __name__ == '__main__':
    unittest.main()
